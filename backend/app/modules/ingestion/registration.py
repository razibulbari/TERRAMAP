"""Registration: turn a validated run into catalogue rows.

Registration writes `draft` rows only. Publishing needs a separate curator
action with its own gates (Missions 006 and 008), so nothing here makes a
record visible.

Two invariants:

- a version label is unique per dataset: a new byte sequence needs a new label;
- an asset SHA-256 is unique: a retry re-uses the existing asset row instead of
  writing a second copy.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from geoalchemy2 import WKTElement
from sqlalchemy import select

from app.core.errors import AppError, ErrorCode, ValidationError
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, RasterProfile, ValidationReport
from app.modules.ingestion.pipeline import (
    IngestionRun,
    bbox_polygon,
    synthetic_environment_guard,
)
from app.modules.reference.models import Crs, License, Publisher

SESSION_PERMISSIONS_NOTE = (
    "Mission 009: registration produces draft rows only. No permission row is created "
    "and no publication step runs."
)


@dataclass(slots=True)
class DatasetSpec:
    slug: str
    title: str
    domain: str
    licence_code: str
    publisher: str | None
    description: str | None

    def describe(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "title": self.title,
            "domain": self.domain,
            "licence_code": self.licence_code,
            "publisher": self.publisher,
        }


@dataclass(slots=True)
class VersionSpec:
    label: str
    access_route: str
    crs_srid: int
    checksum_manifest: str
    spatial_extent: tuple[float, float, float, float] | None
    observation_start: Any = None
    observation_end: Any = None
    observation_precision: str = "unknown"
    publication_date: Any = None
    publication_precision: str = "unknown"
    temporal_kind: str = "unknown"
    source_url: str | None = None
    pilot_admission_id: Any = None
    quality_summary: dict[str, Any] | None = None

    def describe(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "status": "draft",
            "access_route": self.access_route,
            "crs_srid": self.crs_srid,
            "checksum_manifest": self.checksum_manifest,
            "spatial_extent": list(self.spatial_extent) if self.spatial_extent else None,
            "observation_start": self.observation_start.isoformat() if self.observation_start else None,
            "observation_end": self.observation_end.isoformat() if self.observation_end else None,
            "observation_precision": self.observation_precision,
            "publication_date": self.publication_date.isoformat() if self.publication_date else None,
            "temporal_kind": self.temporal_kind,
            "source_url": self.source_url,
            "pilot_admission_id": str(self.pilot_admission_id) if self.pilot_admission_id else None,
            "quality_summary": self.quality_summary,
        }


@dataclass(slots=True)
class AssetSpec:
    role: str
    filename: str
    format: str
    size_bytes: int
    sha256: str
    storage_key: str
    crs_srid: int
    crs_source: str
    geometry_type: str | None = None
    band_count: int | None = None
    tile_id: str | None = None
    source_reference: str | None = None
    spatial_extent: tuple[float, float, float, float] | None = None

    def describe(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "filename": self.filename,
            "format": self.format,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "crs_srid": self.crs_srid,
            "crs_source": self.crs_source,
        }


@dataclass(slots=True)
class ReportSpec:
    rule_code: str
    severity: str
    passed: bool
    message: str
    detail: dict[str, Any] | None = None

    def describe(self) -> dict[str, Any]:
        return {
            "rule_code": self.rule_code,
            "severity": self.severity,
            "passed": self.passed,
            "message": self.message,
        }


@dataclass(slots=True)
class RasterProfileSpec:
    width: int
    height: int
    dtype: str
    nodata: float | None
    transform: dict[str, Any]
    overview_levels: list[int]
    compression: str
    tile_size: int | None

    def describe(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "dtype": self.dtype,
            "nodata": self.nodata,
            "overview_levels": self.overview_levels,
            "compression": self.compression,
            "tile_size": self.tile_size,
        }


@dataclass(slots=True)
class RegistrationPlan:
    dataset: DatasetSpec
    version: VersionSpec
    assets: list[AssetSpec]
    reports: list[ReportSpec]
    raster_profile: RasterProfileSpec | None = None
    version_label: str = ""
    note: str = SESSION_PERMISSIONS_NOTE

    def describe(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset.describe(),
            "version": self.version.describe(),
            "assets": [asset.describe() for asset in self.assets],
            "reports": [report.describe() for report in self.reports],
            "raster_profile": self.raster_profile.describe() if self.raster_profile else None,
            "note": self.note,
        }


@dataclass(slots=True)
class RegistrationResult:
    dataset_id: uuid.UUID
    version_id: uuid.UUID
    asset_ids: list[uuid.UUID] = field(default_factory=list)
    report_count: int = 0
    dataset_created: bool = False
    asset_reused: bool = False

    @property
    def asset_count(self) -> int:
        return len(self.asset_ids)

    def describe(self) -> dict[str, Any]:
        return {
            "dataset_id": str(self.dataset_id),
            "version_id": str(self.version_id),
            "asset_ids": [str(item) for item in self.asset_ids],
            "report_count": self.report_count,
            "dataset_created": self.dataset_created,
            "asset_reused": self.asset_reused,
        }


def _crs_source(run: IngestionRun) -> str:
    if run.format in ("GEOTIFF", "GEOPACKAGE"):
        return "header"
    if run.descriptor.declared_crs:
        return "declared_only"
    return "header" if run.vector_validation and run.vector_validation.crs.srid else "unknown"


def plan_registration(run: IngestionRun) -> RegistrationPlan:
    descriptor = run.descriptor
    if run.transform is None or run.transform.source.srid is None:
        raise AppError(
            code=ErrorCode.CRS_UNKNOWN,
            message="registration needs an identified source CRS",
            status=422,
        )
    srid = int(run.transform.source.srid)

    reports = [
        ReportSpec(
            rule_code=check.rule_code,
            severity=check.severity,
            passed=check.passed,
            message=check.message,
            detail=check.detail,
        )
        for check in run.checks.items
    ]

    geometry_type = None
    if run.vector_validation is not None and run.vector_validation.geometry_types:
        families = sorted(run.vector_validation.geometry_types)
        geometry_type = families[0] if len(families) == 1 else "MIXED"

    asset = AssetSpec(
        role="raw",
        filename=descriptor.filename,
        format=run.format or "UNKNOWN",
        size_bytes=run.size_bytes or 0,
        sha256=run.sha256 or "",
        storage_key=run.bronze_key or "",
        crs_srid=srid,
        crs_source=_crs_source(run),
        geometry_type=geometry_type,
        band_count=(
            run.raster_validation.inspection.band_count if run.raster_validation else None
        ),
        tile_id=descriptor.tile_id,
        source_reference=descriptor.source_reference,
        spatial_extent=run.bbox_4326,
    )

    raster_profile = None
    if run.raster_validation is not None:
        inspection = run.raster_validation.inspection
        raster_profile = RasterProfileSpec(
            width=inspection.width,
            height=inspection.height,
            dtype=inspection.dtype,
            nodata=float(inspection.nodata) if _is_number(inspection.nodata) else None,
            transform={
                "origin": list(inspection.origin) if inspection.origin else None,
                "pixel_size": list(inspection.pixel_size) if inspection.pixel_size else None,
                "source": "ModelPixelScale+ModelTiepoint",
            },
            overview_levels=list(range(1, inspection.overview_count + 1)),
            compression=inspection.compression,
            tile_size=inspection.block_shape[0] if inspection.block_shape else None,
        )

    pilot_admission_id = None
    quality_summary = None
    if run.pilot_admission is not None and not descriptor.synthetic:
        admission = run.pilot_admission
        pilot_admission_id = admission.id
        candidate = getattr(run, "pilot_candidate", None)
        evidence = dict(getattr(candidate, "evidence", {}) or {}) if candidate else {}
        artifact = evidence.get("artifact") if isinstance(evidence.get("artifact"), dict) else {}
        source = evidence.get("source") if isinstance(evidence.get("source"), dict) else {}
        quality_summary = {
            "synthetic": False,
            "licence_code": admission.licence_code,
            "source_checksum_sha256": run.sha256,
            "pilot_admission": {
                "id": str(admission.id),
                "candidate_id": str(admission.candidate_id) if admission.candidate_id else None,
                "source_id": admission.source_id,
                "provider": admission.provider,
                "source_url": admission.source_url,
                "status": admission.status,
                "allowed_actions": list(admission.allowed_actions or []),
                "requested_by": str(admission.requested_by) if admission.requested_by else None,
                "requested_at": admission.requested_at.isoformat() if admission.requested_at else None,
                "decided_by": str(admission.decided_by) if admission.decided_by else None,
                "decided_at": admission.decided_at.isoformat() if admission.decided_at else None,
                "decision_note": admission.decision_note,
            },
            "source_lineage": {
                "snapshot_sha256": source.get("snapshot_sha256"),
                "source_url": source.get("source_url"),
                "acquisition_method": source.get("acquisition_method"),
                "acquisition_timestamp": source.get("acquisition_timestamp"),
            },
            "attribution": artifact.get("attribution"),
            "feature_ids": artifact.get("feature_ids"),
            "crs": artifact.get("crs"),
            "ingested_at": datetime.now(UTC).isoformat(),
            "original_feature_count": artifact.get("feature_count"),
        }

    return RegistrationPlan(
        dataset=DatasetSpec(
            slug=descriptor.slug,
            title=descriptor.title,
            domain=descriptor.domain,
            licence_code=descriptor.licence_code,
            publisher=descriptor.publisher,
            description=descriptor.description,
        ),
        version=VersionSpec(
            label=descriptor.version_label,
            access_route=descriptor.access_route,
            crs_srid=srid,
            checksum_manifest=run.sha256 or "",
            spatial_extent=run.bbox_4326,
            observation_start=descriptor.observation_start,
            observation_end=descriptor.observation_end,
            observation_precision=descriptor.observation_precision,
            publication_date=descriptor.publication_date,
            publication_precision=descriptor.publication_precision,
            temporal_kind=descriptor.temporal_kind,
            source_url=descriptor.source_url,
            pilot_admission_id=pilot_admission_id,
            quality_summary=quality_summary,
        ),
        assets=[asset],
        reports=reports,
        raster_profile=raster_profile,
        version_label=descriptor.version_label,
    )


def _is_number(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def ensure_crs_row(session: Any, srid: int) -> Crs:
    """Return the `crs` row for a SRID, creating it from PROJ metadata if absent.

    The row is reference data copied from PROJ, not a licence decision. A SRID
    that PROJ does not know is refused.
    """
    existing = session.get(Crs, srid)
    if existing is not None:
        return existing
    from app.modules.crs.service import identify

    info = identify(srid)
    if not info.identified:
        raise AppError(
            code=ErrorCode.CRS_UNKNOWN,
            message=info.reason or f"EPSG:{srid} is not a known CRS",
            status=422,
        )
    from pyproj import CRS as ProjCrs

    proj = ProjCrs.from_epsg(srid)
    # The column is varchar(16); PROJ spells these orders in up to 18 characters.
    axis_order = {
        "longitude,latitude": "lon,lat",
        "latitude,longitude": "lat,lon",
        "easting,northing": "east,north",
        "northing,easting": "north,east",
    }.get(info.axis_order or "", (info.axis_order or "")[:16])
    row = Crs(
        srid=srid,
        authority="EPSG",
        name=proj.name,
        proj4=proj.to_proj4(),
        wkt=proj.to_wkt(),
        is_geographic=bool(proj.is_geographic),
        is_compound=bool(proj.is_compound),
        axis_order=axis_order,
        unit=info.unit,
    )
    session.add(row)
    session.flush()
    return row


def _ensure_publisher(session: Any, name: str | None) -> uuid.UUID | None:
    if not name:
        return None
    existing = session.scalars(select(Publisher).where(Publisher.name == name)).first()
    if existing is not None:
        return existing.id
    publisher = Publisher(name=name)
    session.add(publisher)
    session.flush()
    return publisher.id


def register(session: Any, plan: RegistrationPlan, *, run: IngestionRun) -> RegistrationResult:
    """Write the plan into the catalogue as draft rows."""
    synthetic_environment_guard()

    licence = session.scalars(
        select(License).where(License.code == plan.dataset.licence_code)
    ).first()
    if licence is None:
        raise ValidationError(
            "the licence code is not in the reference table",
            [{"field": "licence_code", "message": plan.dataset.licence_code}],
        )

    ensure_crs_row(session, plan.version.crs_srid)

    dataset = session.scalars(select(Dataset).where(Dataset.slug == plan.dataset.slug)).first()
    dataset_created = False
    if dataset is None:
        dataset = Dataset(
            slug=plan.dataset.slug,
            title=plan.dataset.title,
            domain=plan.dataset.domain,
            license_id=licence.id,
            publisher_id=_ensure_publisher(session, plan.dataset.publisher),
            description=plan.dataset.description,
        )
        session.add(dataset)
        session.flush()
        dataset_created = True
    elif dataset.deleted_at is not None:
        raise AppError(
            code=ErrorCode.INGESTION_BLOCKED,
            message="the dataset is deleted; a new slug is required",
            status=409,
        )

    existing_version = session.scalars(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset.id,
            DatasetVersion.version_label == plan.version.label,
        )
    ).first()
    if existing_version is not None:
        raise AppError(
            code=ErrorCode.INGESTION_BLOCKED,
            message=(
                f"version '{plan.version.label}' already exists for this dataset; "
                "a version is immutable, so register a new label"
            ),
            status=409,
        )

    extent = None
    if plan.version.spatial_extent:
        extent = WKTElement(str(bbox_polygon(plan.version.spatial_extent)), srid=4326)

    version = DatasetVersion(
        dataset_id=dataset.id,
        version_label=plan.version.label,
        status="draft",
        access_route=plan.version.access_route,
        crs_srid=plan.version.crs_srid,
        spatial_extent=extent,
        checksum_manifest=plan.version.checksum_manifest,
        observation_start=plan.version.observation_start,
        observation_end=plan.version.observation_end,
        observation_precision=plan.version.observation_precision,
        publication_date=plan.version.publication_date,
        publication_precision=plan.version.publication_precision,
        temporal_kind=plan.version.temporal_kind,
        source_url=plan.version.source_url,
        pilot_admission_id=plan.version.pilot_admission_id,
        quality_summary=plan.version.quality_summary,
        acquired_at=datetime.now(UTC),
        ingested_at=datetime.now(UTC),
    )
    session.add(version)
    session.flush()

    asset_ids: list[uuid.UUID] = []
    asset_reused = False
    for spec in plan.assets:
        existing_asset = session.scalars(select(Asset).where(Asset.sha256 == spec.sha256)).first()
        if existing_asset is not None:
            asset_ids.append(existing_asset.id)
            asset_reused = True
            continue
        asset = Asset(
            dataset_version_id=version.id,
            role=spec.role,
            filename=spec.filename,
            format=spec.format,
            size_bytes=spec.size_bytes,
            sha256=spec.sha256,
            storage_key=spec.storage_key,
            crs_srid=spec.crs_srid,
            crs_source=spec.crs_source,
            geometry_type=spec.geometry_type,
            band_count=spec.band_count,
            tile_id=spec.tile_id,
            source_reference=spec.source_reference,
            spatial_extent=(
                WKTElement(str(bbox_polygon(spec.spatial_extent)), srid=4326)
                if spec.spatial_extent
                else None
            ),
            inspected_at=datetime.now(UTC),
            qualification_status="technically_qualified",
        )
        session.add(asset)
        session.flush()
        asset_ids.append(asset.id)

        if plan.raster_profile is not None:
            session.add(
                RasterProfile(
                    asset_id=asset.id,
                    width=plan.raster_profile.width,
                    height=plan.raster_profile.height,
                    dtype=plan.raster_profile.dtype,
                    nodata=plan.raster_profile.nodata,
                    transform=plan.raster_profile.transform,
                    overview_levels=plan.raster_profile.overview_levels,
                    compression=plan.raster_profile.compression,
                    tile_size=plan.raster_profile.tile_size,
                )
            )

    run_id = uuid.uuid4()
    for report in plan.reports:
        session.add(
            ValidationReport(
                dataset_version_id=version.id,
                asset_id=asset_ids[0] if asset_ids else None,
                rule_code=report.rule_code,
                severity=report.severity,
                passed=report.passed,
                message=report.message[:2000],
                detail=report.detail,
                run_id=run_id,
            )
        )
    session.flush()

    return RegistrationResult(
        dataset_id=dataset.id,
        version_id=version.id,
        asset_ids=asset_ids,
        report_count=len(plan.reports),
        dataset_created=dataset_created,
        asset_reused=asset_reused,
    )

