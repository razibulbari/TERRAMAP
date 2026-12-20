"""Dataset-version management: create, adopt a derived product, inspect, validate.

Rules:

- only a curator or admin may manage versions (`version:write`);
- a version starts as `draft` and carries no permission rows: deny stays the
  default;
- adoption needs a draft destination, a succeeded processing job, a validated
  derived product, a verified checksum and a validated artifact;
- adoption adds an asset with role `derived` and a `derived_adoption` row in one
  transaction, reverts the version to `draft` and writes an audit event;
- a published version is immutable at the database level and is refused here
  first with a clear error;
- adoption never copies a permission from the source version, so the licence
  ceiling is unchanged.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode, NotFoundError, ValidationError
from app.modules.audit.service import record_audit
from app.modules.catalog.completeness import (
    evaluate_completeness,
    validate_asset_manifest,
    version_lifecycle,
)
from app.modules.catalog.derived_validation import (
    DerivedReport,
    product_for_asset,
    validate_derived_product,
)
from app.modules.catalog.models import (
    ACCESS_ROUTES,
    Asset,
    Dataset,
    DatasetVersion,
    RasterProfile,
    ValidationReport,
    VersionPermission,
)
from app.modules.catalog.schemas import ValidationFindingOut
from app.modules.catalog.version_schemas import (
    AdoptResultOut,
    VersionAdoptionOut,
    VersionAssetOut,
    VersionCreateIn,
    VersionDetailOut,
    VersionHistoryOut,
    VersionFindingOut,
    ValidationRunOut,
    AssetManifestIn,
    manifest_payload,
)
from app.modules.iam.policy import (
    Actor,
    ApiAction,
    DataAction,
    effective_permissions,
    require,
)
from app.modules.processing.models import DerivedAdoption, DerivedProduct, Job
from app.modules.vector.models import VectorProfile
from app.modules.reference.models import License, LicensePermission
from app.modules.storage.base import StorageBackend
from app.modules.storage.factory import get_storage

VERSION_STATUSES_MODIFIABLE = ("draft",)
DERIVED_FILENAME = "{operation}-{job}.tif"


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _dataset(session: Session, slug: str) -> Dataset:
    dataset = session.scalars(
        select(Dataset).where(Dataset.slug == slug, Dataset.deleted_at.is_(None))
    ).first()
    if dataset is None:
        raise NotFoundError("dataset not found")
    return dataset


def _version(session: Session, version_id: uuid.UUID) -> tuple[DatasetVersion, Dataset]:
    version = session.get(DatasetVersion, version_id)
    if version is None:
        raise NotFoundError("version not found")
    dataset = session.get(Dataset, version.dataset_id)
    if dataset is None or dataset.deleted_at is not None:
        raise NotFoundError("dataset not found")
    return version, dataset


def _licence_defaults(session: Session, license_id: uuid.UUID | None) -> dict[str, bool]:
    if license_id is None:
        return {}
    return {
        row.action: row.allowed
        for row in session.scalars(
            select(LicensePermission).where(LicensePermission.license_id == license_id)
        ).all()
    }


def _overrides(session: Session, version_id: uuid.UUID) -> dict[str, bool]:
    return {
        row.action: row.allowed
        for row in session.scalars(
            select(VersionPermission).where(
                VersionPermission.dataset_version_id == version_id
            )
        ).all()
    }


def _parse_srid(crs: str | None) -> int | None:
    if crs is None or crs.strip() == "":
        return None
    value = crs.strip().upper()
    if value.startswith("EPSG:"):
        value = value[5:]
    if not value.isdigit():
        raise ValidationError(
            "crs must be an EPSG code such as EPSG:32646",
            [{"field": "crs", "message": "expected the form EPSG:<number>"}],
        )
    return int(value)


def create_version(
    session: Session,
    *,
    slug: str,
    payload: VersionCreateIn,
    actor: Actor,
    ip: str | None = None,
) -> DatasetVersion:
    """Create a draft version. Nothing is published and no permission is granted."""
    require(actor, ApiAction.VERSION_WRITE)
    dataset = _dataset(session, slug)
    if payload.access_route not in ACCESS_ROUTES:
        raise ValidationError(
            "unknown access route",
            [{"field": "access_route", "message": f"must be one of {', '.join(ACCESS_ROUTES)}"}],
        )
    existing = session.scalars(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset.id,
            DatasetVersion.version_label == payload.label,
        )
    ).first()
    if existing is not None:
        raise AppError(
            code=ErrorCode.JOB_CONFLICT,
            message=f"version label '{payload.label}' already exists for this dataset",
            status=409,
        )
    supersedes_id = None
    if payload.supersedes:
        previous = session.scalars(
            select(DatasetVersion).where(
                DatasetVersion.dataset_id == dataset.id,
                DatasetVersion.version_label == payload.supersedes,
            )
        ).first()
        if previous is None:
            raise NotFoundError("the version to supersede was not found")
        supersedes_id = previous.id

    version = DatasetVersion(
        dataset_id=dataset.id,
        version_label=payload.label,
        status="draft",
        access_route=payload.access_route,
        crs_srid=_parse_srid(payload.crs),
        vertical_datum=payload.vertical_datum,
        resolution_text=payload.resolution_text,
        observation_start=payload.observation_start,
        observation_end=payload.observation_end,
        observation_precision=payload.observation_precision,
        publication_date=payload.publication_date,
        publication_precision=payload.publication_precision,
        temporal_kind=payload.temporal_kind,
        ingested_at=_now(),
        supersedes_id=supersedes_id,
    )
    session.add(version)
    session.flush()
    record_audit(
        session,
        actor_id=actor.id,
        action="version.created",
        entity_type="dataset_version",
        entity_id=str(version.id),
        before=None,
        after={
            "dataset": dataset.slug,
            "label": version.version_label,
            "status": version.status,
            "crs": f"EPSG:{version.crs_srid}" if version.crs_srid else None,
            "supersedes": payload.supersedes,
        },
        ip=ip,
    )
    return version


def _source_context(session: Session, product: DerivedProduct) -> dict[str, Any]:
    source = session.get(Asset, product.source_asset_id)
    source_version = (
        session.get(DatasetVersion, source.dataset_version_id) if source else None
    )
    source_dataset = (
        session.get(Dataset, source_version.dataset_id) if source_version else None
    )
    return {
        "source_asset_id": str(source.id) if source else None,
        "source_version_id": str(source_version.id) if source_version else None,
        "source_version": source_version.version_label if source_version else None,
        "source_dataset_id": str(source_dataset.id) if source_dataset else None,
        "source_dataset": source_dataset.slug if source_dataset else None,
    }


def _asset_out(session: Session, asset: Asset) -> VersionAssetOut:
    product = product_for_asset(session, asset.id) if asset.role == "derived" else None
    derived: dict[str, Any] | None = None
    if product is not None:
        adoption = session.scalars(
            select(DerivedAdoption).where(DerivedAdoption.asset_id == asset.id)
        ).first()
        job = session.get(Job, product.job_id)
        derived = {
            "product_id": str(product.id),
            "job_id": str(product.job_id),
            "operation": product.operation,
            "operation_version": product.operation_version,
            "parameters": product.parameters,
            "backend": product.backend,
            "software_versions": product.software_versions,
            "source_asset_id": str(product.source_asset_id),
            "source": _source_context(session, product),
            "source_checksum": (
                session.get(Asset, product.source_asset_id).sha256
                if session.get(Asset, product.source_asset_id)
                else None
            ),
            "output_checksum": product.sha256,
            "crs": f"EPSG:{product.crs_srid}",
            "nodata": product.nodata,
            "created_at": product.created_at,
            "validation_passed": bool((product.validation or {}).get("passed")),
            "adopted_at": adoption.adopted_at if adoption else None,
            "job_status": job.status if job else None,
        }
    extent: list[float] | None = None
    if asset.spatial_extent is not None:
        envelope = session.scalar(
            text(
                "SELECT ST_AsGeoJSON(ST_Envelope(spatial_extent)) FROM asset WHERE id = :id"
            ),
            {"id": asset.id},
        )
        if envelope:
            import json

            ring = json.loads(envelope)["coordinates"][0]
            xs = [float(point[0]) for point in ring]
            ys = [float(point[1]) for point in ring]
            extent = [min(xs), min(ys), max(xs), max(ys)]
    return VersionAssetOut(
        asset_id=str(asset.id),
        role=asset.role,
        filename=asset.filename,
        format=asset.format,
        size_bytes=asset.size_bytes,
        sha256=asset.sha256,
        crs=f"EPSG:{asset.crs_srid}" if asset.crs_srid else None,
        band_count=asset.band_count,
        tile_id=asset.tile_id,
        qualification_status=asset.qualification_status,
        source_reference=asset.source_reference,
        extent=extent,
        derived=derived,
    )


def _adoption_out(session: Session, adoption: DerivedAdoption) -> VersionAdoptionOut:
    product = session.get(DerivedProduct, adoption.product_id)
    source = _source_context(session, product) if product else {}
    return VersionAdoptionOut(
        adoption_id=str(adoption.id),
        product_id=str(adoption.product_id),
        asset_id=str(adoption.asset_id),
        adopted_at=adoption.adopted_at,
        adopted_by=str(adoption.adopted_by) if adoption.adopted_by else None,
        note=adoption.note,
        operation=product.operation if product else None,
        operation_version=product.operation_version if product else None,
        job_id=str(product.job_id) if product else None,
        source_asset_id=source.get("source_asset_id"),
        source_version=source.get("source_version"),
        backend=product.backend if product else None,
        sha256=product.sha256 if product else "",
        validation_passed=bool((product.validation or {}).get("passed")) if product else False,
    )


def _persist_findings(
    session: Session,
    *,
    version_id: uuid.UUID,
    run_id: uuid.UUID,
    findings: list[VersionFindingOut],
) -> None:
    for finding in findings:
        session.add(
            ValidationReport(
                dataset_version_id=version_id,
                asset_id=uuid.UUID(finding.asset_id) if finding.asset_id else None,
                rule_code=finding.rule_code,
                severity=finding.severity,
                passed=finding.passed,
                message=finding.message,
                detail=finding.detail,
                run_id=run_id,
            )
        )


def _derived_findings(
    report: DerivedReport, *, asset_id: uuid.UUID | None
) -> list[VersionFindingOut]:
    return [
        VersionFindingOut(
            rule_code=item.rule_code,
            severity=item.severity,
            passed=item.passed,
            message=item.message,
            asset_id=str(item.asset_id) if item.asset_id else (
                str(asset_id) if asset_id else None
            ),
            detail=item.detail,
        )
        for item in report.findings
    ]


def adopt_product(
    session: Session,
    *,
    version_id: uuid.UUID,
    product_id: uuid.UUID,
    actor: Actor,
    note: str | None = None,
    ip: str | None = None,
    storage: StorageBackend | None = None,
) -> AdoptResultOut:
    """Adopt a completed derived product as a derived asset of a draft version."""
    require(actor, ApiAction.VERSION_WRITE)
    version, dataset = _version(session, version_id)
    if version.status == "published":
        raise AppError(
            code=ErrorCode.VERSION_IMMUTABLE,
            message="a published version is immutable; create a new version instead",
            status=409,
        )
    if version.status not in VERSION_STATUSES_MODIFIABLE:
        raise AppError(
            code=ErrorCode.VERSION_INELIGIBLE,
            message=(
                f"adoption needs a draft version; '{version.version_label}' is "
                f"{version.status}. A new draft version keeps the validated record intact."
            ),
            status=409,
        )
    product = session.get(DerivedProduct, product_id)
    if product is None:
        raise NotFoundError("derived product not found")

    existing_adoption = session.scalars(
        select(DerivedAdoption).where(DerivedAdoption.product_id == product_id)
    ).first()
    if existing_adoption is not None:
        if existing_adoption.destination_version_id != version.id:
            raise AppError(
                code=ErrorCode.ADOPTION_CONFLICT,
                message="this product is already adopted into another dataset version",
                status=409,
            )
        asset = session.get(Asset, existing_adoption.asset_id)
        if asset is None:  # pragma: no cover - guarded by the foreign key
            raise AppError(
                code=ErrorCode.ADOPTION_CONFLICT,
                message="the adoption record points to a missing asset",
                status=409,
            )
        return AdoptResultOut(
            adopted=True,
            already_adopted=True,
            version_id=str(version.id),
            version_label=version.version_label,
            asset=_asset_out(session, asset),
            adoption=_adoption_out(session, existing_adoption),
            verdict="valid",
        )

    if product.status != "draft":
        raise AppError(
            code=ErrorCode.ADOPTION_BLOCKED,
            message=f"the derived product status is {product.status}; only a draft can be adopted",
            status=409,
        )
    job = session.get(Job, product.job_id)
    if job is None or job.status != "succeeded":
        raise AppError(
            code=ErrorCode.ADOPTION_BLOCKED,
            message="the processing job did not succeed",
            status=409,
        )
    if job.input_asset_id != product.source_asset_id:
        raise AppError(
            code=ErrorCode.ADOPTION_BLOCKED,
            message="the processing job input does not match the product's source asset",
            status=409,
        )
    if not (product.validation or {}).get("passed"):
        raise AppError(
            code=ErrorCode.ADOPTION_BLOCKED,
            message="the processing run did not report a passing read-back check",
            status=409,
        )
    if version.crs_srid is None:
        raise AppError(
            code=ErrorCode.ADOPTION_BLOCKED,
            message=(
                "the destination version has no CRS; set the version CRS explicitly "
                "before adoption. It is never inferred from the artifact"
            ),
            status=409,
        )
    if version.crs_srid != product.crs_srid:
        raise AppError(
            code=ErrorCode.ADOPTION_BLOCKED,
            message=(
                f"the artifact CRS EPSG:{product.crs_srid} does not match the version "
                f"CRS EPSG:{version.crs_srid}"
            ),
            status=409,
        )

    backend = storage or get_storage()
    report = validate_derived_product(session, product, storage=backend)
    if report.verdict in ("invalid", "unsupported", "unable_to_verify"):
        codes = ", ".join(item.rule_code for item in report.blocking)
        raise AppError(
            code=ErrorCode.ADOPTION_BLOCKED,
            message=f"the derived artifact did not pass validation ({report.verdict}): {codes}",
            status=409,
            errors=[item.describe() for item in report.blocking],
        )

    is_vector = getattr(product, "kind", "raster") == "vector"
    asset = Asset(
        dataset_version_id=version.id,
        role="derived",
        filename=(
            f"{product.operation}-{str(product.job_id)[:8]}.geojson"
            if is_vector
            else DERIVED_FILENAME.format(
                operation=product.operation, job=str(product.job_id)[:8]
            )
        ),
        format="GEOJSON" if is_vector else "GEOTIFF",
        size_bytes=product.size_bytes,
        sha256=product.sha256,
        storage_key=product.storage_key,
        crs_srid=product.crs_srid,
        crs_source="header",
        band_count=product.bands,
        pixel_size_x=product.pixel_size_x,
        pixel_size_y=product.pixel_size_y,
        inspected_at=_now(),
        qualification_status="technically_qualified",
        source_reference=f"derived-product:{product.id}",
        is_immutable=True,
    )
    session.add(asset)
    try:
        session.flush()
    except IntegrityError as error:
        session.rollback()
        raise AppError(
            code=ErrorCode.ADOPTION_CONFLICT,
            message=(
                "an asset with this checksum or storage key already exists; "
                "adoption never overwrites an asset"
            ),
            status=409,
        ) from error

    transform: dict[str, Any] = {}
    if product.origin_x is not None and product.origin_y is not None:
        transform["origin"] = [product.origin_x, product.origin_y]
    if product.pixel_size_x is not None and product.pixel_size_y is not None:
        transform["pixel_size"] = [product.pixel_size_x, product.pixel_size_y]
    if is_vector:
        session.add(
            VectorProfile(
                asset_id=asset.id,
                feature_count=product.feature_count or 0,
                geometry_types=product.geometry_types or {},
                attribute_schema=product.attribute_schema or [],
                layer_name=product.source_layer,
            )
        )
    else:
        session.add(
            RasterProfile(
                asset_id=asset.id,
                width=product.width,
                height=product.height,
                dtype=product.dtype,
                nodata=product.nodata,
                transform=transform,
                overview_levels=[],
                compression=product.compression,
            )
        )
    run_id = uuid.uuid4()
    _persist_findings(
        session,
        version_id=version.id,
        run_id=run_id,
        findings=_derived_findings(report, asset_id=asset.id),
    )
    adoption = DerivedAdoption(
        product_id=product.id,
        asset_id=asset.id,
        destination_version_id=version.id,
        validation_run_id=run_id,
        note=note,
        adopted_by=uuid.UUID(actor.id) if _is_uuid(actor.id) else None,
    )
    session.add(adoption)
    previous_status = version.status
    version.status = "draft"
    session.flush()

    record_audit(
        session,
        actor_id=actor.id,
        action="adoption.asset_adopted",
        entity_type="dataset_version",
        entity_id=str(version.id),
        before={"status": previous_status},
        after={
            "dataset": dataset.slug,
            "version": version.version_label,
            "product_id": str(product.id),
            "asset_id": str(asset.id),
            "job_id": str(product.job_id),
            "source_asset_id": str(product.source_asset_id),
            "output_checksum": product.sha256,
            "validation_run_id": str(run_id),
            "verdict": report.verdict,
            "permissions_granted": False,
            "note": note,
        },
        ip=ip,
    )
    return AdoptResultOut(
        adopted=True,
        already_adopted=False,
        version_id=str(version.id),
        version_label=version.version_label,
        asset=_asset_out(session, asset),
        adoption=_adoption_out(session, adoption),
        verdict=report.verdict,
    )


def _latest_run(session: Session, version_id: uuid.UUID) -> ValidationRunOut | None:
    row = session.execute(
        text(
            "SELECT run_id, max(created_at) AS created_at FROM validation_report"
            " WHERE dataset_version_id = :version AND run_id IS NOT NULL"
            " GROUP BY run_id ORDER BY max(created_at) DESC LIMIT 1"
        ),
        {"version": version_id},
    ).first()
    if row is None:
        return None
    run_id, created_at = row
    findings = list(
        session.scalars(
            select(ValidationReport)
            .where(
                ValidationReport.dataset_version_id == version_id,
                ValidationReport.run_id == run_id,
            )
            .order_by(ValidationReport.rule_code)
        ).all()
    )
    blocking = [item for item in findings if not item.passed and item.severity == "blocking"]
    warnings = [item for item in findings if not item.passed and item.severity == "warning"]
    verdict = "valid"
    if blocking:
        unsupported = {"RASTER_COMPRESSION_UNSUPPORTED", "RASTER_DTYPE_UNSUPPORTED"}
        verdict = (
            "unsupported"
            if any((item.detail or {}).get("status") == "unsupported" for item in blocking)
            or any(item.rule_code in unsupported for item in blocking)
            else "invalid"
        )
    elif warnings:
        verdict = "valid_with_warnings"
    if any((item.detail or {}).get("status") == "unable_to_verify" for item in findings):
        verdict = "unable_to_verify"
    return ValidationRunOut(
        run_id=str(run_id),
        created_at=created_at,
        verdict=verdict,
        blocking_failures=len(blocking),
        warning_failures=len(warnings),
        findings=[
            VersionFindingOut(
                rule_code=item.rule_code,
                severity=item.severity,
                passed=item.passed,
                message=item.message,
                asset_id=str(item.asset_id) if item.asset_id else None,
                detail=item.detail,
            )
            for item in findings
        ],
    )


def _readiness(
    session: Session,
    *,
    version: DatasetVersion,
    dataset: Dataset,
    assets: list[Asset],
    latest: ValidationRunOut | None,
) -> tuple[list[dict[str, Any]], bool]:
    licence = session.get(License, dataset.license_id) if dataset.license_id else None
    approved = licence is not None and licence.review_status == "approved"
    permissions = effective_permissions(
        version_overrides=_overrides(session, version.id),
        licence_defaults=_licence_defaults(session, dataset.license_id),
    )
    derived_assets = [asset for asset in assets if asset.role == "derived"]
    derived_ok = all(
        product_for_asset(session, asset.id) is not None for asset in derived_assets
    )
    completeness = evaluate_completeness(session, version)
    manifest_ok = completeness["state"] in ("not_defined", "complete")
    manifest_qualified = completeness["state"] == "not_defined" or bool(
        completeness["technically_qualified"]
    )
    blocking = latest.blocking_failures if latest else None
    checks = [
        {
            "check": "licence_approved",
            "passed": approved,
            "detail": (
                f"licence {licence.code} is {licence.review_status}"
                if licence
                else "no licence is linked"
            ),
        },
        {
            "check": "version_validated",
            "passed": version.status == "validated",
            "detail": f"version status is {version.status}",
        },
        {
            "check": "validation_passing",
            "passed": blocking == 0,
            "detail": (
                "no validation run exists"
                if latest is None
                else f"{blocking} blocking finding(s), verdict {latest.verdict}"
            ),
        },
        {
            "check": "assets_present",
            "passed": bool(assets),
            "detail": f"{len(assets)} asset(s), {len(derived_assets)} derived",
        },
        {
            "check": "asset_manifest_complete",
            "passed": manifest_ok and manifest_qualified,
            "detail": (
                "no expected manifest is defined"
                if completeness["state"] == "not_defined"
                else f"completeness state {completeness['state']}; "
                f"technical qualification {'yes' if manifest_qualified else 'no'}"
            ),
        },
        {
            "check": "derived_assets_linked",
            "passed": derived_ok,
            "detail": (
                "every derived asset has an adoption record"
                if derived_ok
                else "a derived asset has no adoption record"
            ),
        },
        {
            "check": "internal_analysis_permitted",
            "passed": permissions[DataAction.INTERNAL_ANALYSIS.value].allowed,
            "detail": (
                f"source: {permissions[DataAction.INTERNAL_ANALYSIS.value].source}"
            ),
        },
        {
            "check": "public_view_permitted",
            "passed": permissions[DataAction.PUBLIC_VIEW.value].allowed,
            "detail": (
                f"source: {permissions[DataAction.PUBLIC_VIEW.value].source}; "
                "public visualization is separate from internal analysis"
            ),
        },
        {
            "check": "public_download_permitted",
            "passed": permissions[DataAction.PUBLIC_DOWNLOAD.value].allowed,
            "detail": (
                f"source: {permissions[DataAction.PUBLIC_DOWNLOAD.value].source}; "
                "download is separate from redistribution"
            ),
        },
        {
            "check": "redistribution_permitted",
            "passed": permissions[DataAction.REDISTRIBUTION.value].allowed,
            "detail": f"source: {permissions[DataAction.REDISTRIBUTION.value].source}",
        },
    ]
    mandatory = {"licence_approved", "version_validated", "validation_passing", "assets_present",
                 "derived_assets_linked", "asset_manifest_complete"}
    ready = all(item["passed"] for item in checks if item["check"] in mandatory)
    return checks, ready


def version_detail(
    session: Session, *, version_id: uuid.UUID, actor: Actor
) -> VersionDetailOut:
    require(actor, ApiAction.VERSION_WRITE)
    version, dataset = _version(session, version_id)
    assets = list(
        session.scalars(
            select(Asset)
            .where(Asset.dataset_version_id == version.id)
            .order_by(Asset.created_at)
        ).all()
    )
    adoptions = list(
        session.scalars(
            select(DerivedAdoption)
            .where(DerivedAdoption.destination_version_id == version.id)
            .order_by(DerivedAdoption.adopted_at)
        ).all()
    )
    latest = _latest_run(session, version.id)
    checks, ready = _readiness(
        session, version=version, dataset=dataset, assets=assets, latest=latest
    )
    completeness = evaluate_completeness(session, version)
    permissions = effective_permissions(
        version_overrides=_overrides(session, version.id),
        licence_defaults=_licence_defaults(session, dataset.license_id),
    )
    lifecycle = version_lifecycle(
        completeness=completeness,
        version=version,
        permissions=permissions,
        asset_count=len(assets),
    )
    history = [
        VersionHistoryOut(
            id=str(item.id),
            label=item.version_label,
            status=item.status,
            created_at=item.created_at,
            published=item.status == "published",
            supersedes=str(item.supersedes_id) if item.supersedes_id else None,
        )
        for item in session.scalars(
            select(DatasetVersion)
            .where(DatasetVersion.dataset_id == dataset.id)
            .order_by(DatasetVersion.created_at)
        ).all()
    ]
    runs = session.execute(
        text(
            "SELECT run_id, max(created_at) AS created_at,"
            " count(*) FILTER (WHERE NOT passed AND severity = 'blocking') AS blocking"
            " FROM validation_report WHERE dataset_version_id = :version"
            " AND run_id IS NOT NULL GROUP BY run_id"
            " ORDER BY max(created_at) DESC LIMIT 10"
        ),
        {"version": version.id},
    ).all()
    return VersionDetailOut(
        id=str(version.id),
        dataset=dataset.slug,
        dataset_title=dataset.title,
        label=version.version_label,
        status=version.status,
        access_route=version.access_route,
        crs=f"EPSG:{version.crs_srid}" if version.crs_srid else None,
        vertical_datum=version.vertical_datum,
        resolution_text=version.resolution_text,
        observation_start=version.observation_start,
        observation_end=version.observation_end,
        publication_date=version.publication_date,
        created_at=version.created_at,
        updated_at=version.updated_at,
        assets=[_asset_out(session, asset) for asset in assets],
        adoptions=[_adoption_out(session, item) for item in adoptions],
        validation=latest,
        validation_history=[
            {
                "run_id": str(row[0]),
                "created_at": row[1].isoformat() if row[1] else None,
                "blocking_failures": int(row[2] or 0),
            }
            for row in runs
        ],
        readiness=checks,
        publish_ready=ready,
        completeness=completeness,
        lifecycle=lifecycle,
        asset_manifest=version.asset_manifest,
        history=history,
        note=(
            "Publication is a separate curator action. A ready version still needs "
            "an approved licence, a passing validation run and the publish permission."
        ),
    )


def set_asset_manifest(
    session: Session,
    *,
    version_id: uuid.UUID,
    payload: AssetManifestIn,
    actor: Actor,
    ip: str | None = None,
) -> VersionDetailOut:
    """Curator action: declare the expected asset inventory for a draft version."""
    require(actor, ApiAction.VERSION_WRITE)
    version, dataset = _version(session, version_id)
    if version.status == "published":
        raise AppError(
            code=ErrorCode.VERSION_IMMUTABLE,
            message="a published version is immutable; create a new version instead",
            status=409,
        )
    normalised = validate_asset_manifest(manifest_payload(payload))
    before = None if version.asset_manifest is None else {
        "schema_version": version.asset_manifest.get("schema_version"),
        "expected_count": len(version.asset_manifest.get("expected_assets") or []),
    }
    previous_status = version.status
    version.asset_manifest = normalised
    if version.status == "validated":
        version.status = "draft"
    session.flush()
    record_audit(
        session,
        actor_id=actor.id,
        action="version.asset_manifest_set",
        entity_type="dataset_version",
        entity_id=str(version.id),
        before=before,
        after={
            "dataset": dataset.slug,
            "version": version.version_label,
            "status_before": previous_status,
            "status": version.status,
            "expected_count": len(normalised["expected_assets"]),
            "required_count": sum(
                1 for item in normalised["expected_assets"] if item["required"]
            ),
            "manifest": normalised,
        },
        ip=ip,
    )
    return version_detail(session, version_id=version.id, actor=actor)


def manifest_completeness(
    session: Session, *, version_id: uuid.UUID, actor: Actor
) -> dict[str, Any]:
    """Read-only completeness and separate lifecycle view for a curator."""
    require(actor, ApiAction.VERSION_WRITE)
    version, dataset = _version(session, version_id)
    completeness = evaluate_completeness(session, version)
    assets = session.scalar(
        select(func.count()).select_from(Asset).where(Asset.dataset_version_id == version.id)
    ) or 0
    permissions = effective_permissions(
        version_overrides=_overrides(session, version.id),
        licence_defaults=_licence_defaults(session, dataset.license_id),
    )
    return {
        "version_id": str(version.id),
        "completeness": completeness,
        "lifecycle": version_lifecycle(
            completeness=completeness,
            version=version,
            permissions=permissions,
            asset_count=int(assets),
        ),
        "asset_manifest": version.asset_manifest,
    }


def latest_validation(session: Session, *, version_id: uuid.UUID, actor: Actor) -> dict[str, Any]:
    require(actor, ApiAction.VERSION_WRITE)
    _version(session, version_id)
    latest = _latest_run(session, version_id)
    return {
        "version_id": str(version_id),
        "validation": latest.model_dump(mode="json") if latest else None,
    }


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except (ValueError, AttributeError):
        return False
    return True


def findings_from_report(report: DerivedReport) -> list[ValidationFindingOut]:
    """Adapter for the legacy validation result model."""
    return [
        ValidationFindingOut(
            rule_code=item.rule_code,
            severity=item.severity,
            passed=item.passed,
            message=item.message,
            asset_id=str(item.asset_id) if item.asset_id else None,
            detail=item.detail,
        )
        for item in report.findings
    ]


__all__ = [
    "adopt_product",
    "create_version",
    "latest_validation",
    "manifest_completeness",
    "set_asset_manifest",
    "version_detail",
]
