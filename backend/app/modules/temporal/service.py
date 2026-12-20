"""Temporal discovery, reproducible temporal jobs and pilot admission service.

Discovery uses the same licence gate as the catalogue and map registry: only
published versions the caller may view are listed, and a forbidden dataset
returns 404 rather than confirming its existence. Observation and publication
dates stay in separate fields; a requested observation is never silently
replaced by the latest version.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode, NotFoundError
from app.modules.audit.service import record_audit
from app.modules.catalog.models import (
    Asset,
    Dataset,
    DatasetVersion,
    RasterProfile,
    VersionPermission,
)
from app.modules.catalog.service import read_action, version_visible, visible_dataset_clause
from app.modules.iam.policy import (
    Actor,
    ApiAction,
    DataAction,
    effective_permissions,
    require,
)
from app.modules.processing.models import DerivedProduct, Job
from app.modules.processing.operations import SUPPORTED_DTYPES
from app.modules.publication.models import Layer
from app.modules.reference.models import License, LicensePermission, Publisher
from app.modules.storage.factory import get_storage
from app.modules.temporal.analysis import (
    TEMPORAL_ALGORITHM_VERSION,
    TemporalAnalysisError,
    check_raster_compatibility,
    normalise_class_schema,
    RasterMeta,
)
from app.modules.temporal.models import PilotAdmission, PilotCandidate
from app.modules.temporal.schemas import (
    ObservationDateQueryOut,
    PilotAdmissionCreateIn,
    PilotAdmissionOut,
    PilotCandidateCreateIn,
    PilotCandidateOut,
    PilotDecisionIn,
    PilotReadinessOut,
    PilotReadinessStageOut,
    TemporalAssetOut,
    TemporalDatasetDetailOut,
    TemporalDatasetSummaryOut,
    TemporalGapOut,
    TemporalJobCreateIn,
    TemporalLayerOut,
    TemporalObservationOut,
)

ALLOWED_ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)

TEMPORAL_OPERATIONS = {
    "continuous_difference": {
        "version": TEMPORAL_ALGORITHM_VERSION,
        "title": "Continuous raster difference",
        "description": "Later minus earlier, absolute difference, percentage change or a threshold change mask on one identical grid.",
        "minimum_inputs": 2,
        "maximum_inputs": 2,
        "parameters": {
            "mode": "difference | absolute_difference | percentage_change | threshold_change; default difference",
            "threshold": "non-negative number required for threshold_change",
            "output_nodata": "optional output NoData value; NaN is used for float outputs by default and 255 for threshold_change",
        },
        "crs": "inputs must share one CRS; no reprojection or resampling is performed",
        "nodata": "a pixel is excluded when either input is NoData or NaN; percentage_change also excludes earlier == 0",
        "resampling": "none",
        "outputs": "GeoTIFF difference raster and a structured JSON result, stored as an unpublished draft derived product",
    },
    "categorical_transition": {
        "version": TEMPORAL_ALGORITHM_VERSION,
        "title": "Categorical transition analysis",
        "description": "Changed/unchanged pixels, class transition matrix and transition raster using explicit class labels.",
        "minimum_inputs": 2,
        "maximum_inputs": 2,
        "parameters": {
            "class_schema": "required list of {code:int, label:str}; codes are labels, never subtracted",
            "resampling": "must be nearest when supplied; no resampling is performed on identical grids",
        },
        "crs": "inputs must share one CRS and pixel grid; no reprojection or resampling is performed",
        "nodata": "a pixel is excluded when either input is NoData or NaN; NoData cannot also be a class code",
        "outputs": "int32 transition-index GeoTIFF and a structured JSON result, stored as an unpublished draft derived product",
    },
    "land_cover_transition": {
        "version": TEMPORAL_ALGORITHM_VERSION,
        "title": "Land-cover transition and area balance",
        "description": "Class areas at A and B, persistence, gross gains/losses, net change, transition matrix and area reconciliation.",
        "minimum_inputs": 2,
        "maximum_inputs": 2,
        "parameters": {
            "class_schema": "required list of {code:int, label:str}; codes are labels, never subtracted",
            "resampling": "must be nearest when supplied; no resampling is performed on identical grids",
        },
        "crs": "inputs must share one CRS and pixel grid; areas use projected metre units or geodesic cell areas",
        "nodata": "a pixel is excluded when either input is NoData or NaN; excluded area is reported separately",
        "outputs": "int32 transition-index GeoTIFF and a structured JSON result with area balance, stored as an unpublished draft derived product",
    },
    "temporal_statistics": {
        "version": TEMPORAL_ALGORITHM_VERSION,
        "title": "Temporal statistics and trend",
        "description": "Observation count, min, max, mean, median where within budget, population standard deviation and an OLS trend on actual observation dates.",
        "minimum_inputs": 1,
        "maximum_inputs": 24,
        "parameters": {
            "band": "band index per input (0-based); the same band index must be used for all observations",
        },
        "crs": "inputs must share one CRS, origin, pixel size and shape; no reprojection or resampling is performed",
        "nodata": "NoData and NaN are excluded from every statistic",
        "resampling": "none",
        "outputs": "structured JSON result (no raster), stored as an unpublished draft temporal_table derived product",
    },
}


def operations_catalogue() -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "version": spec["version"],
            "title": spec["title"],
            "description": spec["description"],
            "minimum_inputs": spec["minimum_inputs"],
            "maximum_inputs": spec["maximum_inputs"],
            "parameters": spec["parameters"],
            "crs": spec["crs"],
            "nodata": spec["nodata"],
            "resampling": spec["resampling"],
            "outputs": spec["outputs"],
        }
        for name, spec in TEMPORAL_OPERATIONS.items()
    ]


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def _licence(session: Session, dataset: Dataset) -> License | None:
    if dataset.license_id is None:
        return None
    return session.get(License, dataset.license_id)


def _synthetic(licence: License | None) -> bool:
    return bool(licence and licence.code.upper().startswith("SYNTH"))


def _publisher_name(session: Session, dataset: Dataset) -> str | None:
    if dataset.publisher_id is None:
        return None
    publisher = session.get(Publisher, dataset.publisher_id)
    return publisher.name if publisher else None


def _attribution(session: Session, dataset: Dataset, licence: License | None) -> str | None:
    parts = []
    publisher = _publisher_name(session, dataset)
    if publisher:
        parts.append(publisher)
    if licence:
        parts.append(f"{licence.name} ({licence.code})")
    return " — ".join(parts) if parts else None


def _observation_end(version: DatasetVersion) -> date | None:
    if version.observation_end is not None:
        return version.observation_end
    if version.observation_start is None:
        return None
    precision = (version.observation_precision or "unknown").lower()
    start = version.observation_start
    if precision == "year":
        return date(start.year, 12, 31)
    if precision == "month":
        return date(start.year, start.month, calendar.monthrange(start.year, start.month)[1])
    if precision in ("day", "instant"):
        return start
    return None


def _has_temporal_metadata(version: DatasetVersion) -> bool:
    return bool(
        version.observation_start is not None
        or version.observation_end is not None
        or (version.observation_precision or "unknown") != "unknown"
        or (version.temporal_kind or "unknown") != "unknown"
    )


def _period_matches(version: DatasetVersion, start: date | None, end: date | None) -> bool:
    if start is None and end is None:
        return True
    v_start = version.observation_start
    v_end = _observation_end(version)
    if v_start is None and v_end is None:
        return False
    v_start = v_start or v_end
    v_end = v_end or v_start
    assert v_start is not None and v_end is not None
    if start is not None and v_end < start:
        return False
    if end is not None and v_start > end:
        return False
    return True


def _asset_out(session: Session, asset: Asset) -> TemporalAssetOut:
    profile = session.get(RasterProfile, asset.id)
    transform = profile.transform if profile and isinstance(profile.transform, dict) else {}
    return TemporalAssetOut(
        asset_id=str(asset.id),
        role=asset.role,
        format=asset.format,
        filename=asset.filename,
        sha256=asset.sha256,
        crs=f"EPSG:{asset.crs_srid}" if asset.crs_srid else None,
        band_count=asset.band_count or (profile and None),
        width=profile.width if profile else None,
        height=profile.height if profile else None,
        dtype=profile.dtype if profile else None,
        nodata=float(profile.nodata) if profile and profile.nodata is not None else None,
        origin=transform.get("origin") if transform else None,
        pixel_size=transform.get("pixel_size") if transform else None,
    )


def _observation_out(
    session: Session,
    version: DatasetVersion,
    assets: list[Asset],
    layers_by_asset: dict[uuid.UUID, list[Layer]],
    supersedes_label: str | None,
) -> TemporalObservationOut:
    layer_items: list[TemporalLayerOut] = []
    seen_layers: set[uuid.UUID] = set()
    for asset in assets:
        for layer in layers_by_asset.get(asset.id, []):
            if layer.id in seen_layers:
                continue
            seen_layers.add(layer.id)
            source_type = (
                "xyz"
                if layer.kind == "raster" and layer.tile_mode == "on_demand" and layer.tile_format == "png"
                else ("geojson" if layer.kind != "raster" and layer.tile_mode == "dynamic" else "mvt")
            )
            layer_items.append(
                TemporalLayerOut(
                    slug=layer.slug,
                    title=layer.title,
                    renderable=bool(layer.kind != "raster" or source_type == "xyz"),
                    source_type=source_type,
                    kind=layer.kind,
                )
            )
    return TemporalObservationOut(
        version_id=str(version.id),
        version_label=version.version_label,
        status=version.status,
        observation_start=version.observation_start,
        observation_end=version.observation_end,
        observation_precision=version.observation_precision,
        temporal_kind=version.temporal_kind,
        publication_date=version.publication_date,
        publication_precision=version.publication_precision,
        acquired_at=version.acquired_at,
        ingested_at=version.ingested_at,
        processed_at=version.processed_at,
        revised_at=version.revised_at,
        created_at=version.created_at,
        updated_at=version.updated_at,
        supersedes=supersedes_label,
        crs=f"EPSG:{version.crs_srid}" if version.crs_srid else None,
        assets=[_asset_out(session, asset) for asset in assets],
        layers=layer_items,
        quality_summary=version.quality_summary,
    )


def _visible_dataset_versions(
    session: Session,
    dataset: Dataset,
    actor: Actor | None,
    *,
    start: date | None = None,
    end: date | None = None,
) -> list[DatasetVersion]:
    action = read_action(actor)
    rows = list(
        session.scalars(
            select(DatasetVersion)
            .where(
                DatasetVersion.dataset_id == dataset.id,
                DatasetVersion.status == "published",
            )
            .order_by(
                DatasetVersion.observation_start.asc().nulls_last(),
                DatasetVersion.created_at.asc(),
            )
        ).all()
    )
    result = []
    for version in rows:
        if not version_visible(session, version, actor):
            continue
        if not _period_matches(version, start, end):
            continue
        result.append(version)
    return result


def _observations_for_versions(
    session: Session, versions: list[DatasetVersion]
) -> list[TemporalObservationOut]:
    if not versions:
        return []
    version_ids = [version.id for version in versions]
    assets = list(
        session.scalars(
            select(Asset).where(Asset.dataset_version_id.in_(version_ids)).order_by(Asset.created_at)
        ).all()
    )
    assets_by_version: dict[uuid.UUID, list[Asset]] = {}
    for asset in assets:
        assets_by_version.setdefault(asset.dataset_version_id, []).append(asset)
    all_asset_ids = [asset.id for asset in assets]
    layers = (
        list(
            session.scalars(
                select(Layer).where(
                    Layer.asset_id.in_(all_asset_ids),
                    Layer.status == "published",
                    Layer.deleted_at.is_(None),
                ).order_by(Layer.display_order)
            ).all()
        )
        if all_asset_ids
        else []
    )
    layers_by_asset: dict[uuid.UUID, list[Layer]] = {}
    for layer in layers:
        if layer.asset_id is not None:
            layers_by_asset.setdefault(layer.asset_id, []).append(layer)
    labels = {version.id: version.version_label for version in versions}
    dataset_version_ids = {version.id for version in versions}
    # Supersedes labels may refer to a hidden version; expose only the label
    # when that version is visible, never its status or id.
    supersedes_labels: dict[uuid.UUID, str | None] = {}
    for version in versions:
        label = None
        if version.supersedes_id in labels:
            label = labels[version.supersedes_id]
        elif version.supersedes_id:
            target = session.get(DatasetVersion, version.supersedes_id)
            if target is not None and version_visible(session, target, None):
                label = target.version_label
        supersedes_labels[version.id] = label
    return [
        _observation_out(
            session,
            version,
            assets_by_version.get(version.id, []),
            layers_by_asset,
            supersedes_labels.get(version.id),
        )
        for version in versions
        if version.id in dataset_version_ids
    ]


def _gaps(versions: list[DatasetVersion]) -> list[TemporalGapOut]:
    known = [version for version in versions if version.observation_start is not None]
    known.sort(key=lambda item: item.observation_start)
    gaps: list[TemporalGapOut] = []
    for previous, current in zip(known, known[1:]):
        assert previous.observation_start is not None and current.observation_start is not None
        previous_end = _observation_end(previous) or previous.observation_start
        if current.observation_start > previous_end + timedelta(days=1):
            days = (current.observation_start - previous_end).days
            missing_years: list[int] = []
            missing_months: list[str] = []
            precision_prev = (previous.observation_precision or "unknown").lower()
            precision_curr = (current.observation_precision or "unknown").lower()
            if precision_prev == "year" and precision_curr == "year":
                missing_years = list(range(previous_end.year + 1, current.observation_start.year))
            elif precision_prev == "month" and precision_curr == "month":
                year, month = previous_end.year, previous_end.month
                while True:
                    month += 1
                    if month > 12:
                        month = 1
                        year += 1
                    if (year, month) >= (current.observation_start.year, current.observation_start.month):
                        break
                    missing_months.append(f"{year:04d}-{month:02d}")
            note = (
                "No observation is recorded between these periods. Missing periods are not "
                "interpolated and no synthetic observation is created."
            )
            gaps.append(
                TemporalGapOut(
                    after=previous_end,
                    before=current.observation_start,
                    days=days,
                    missing_years=missing_years,
                    missing_months=missing_months,
                    note=note,
                )
            )
    return gaps


def _summary_for(
    session: Session,
    dataset: Dataset,
    versions_all: list[DatasetVersion],
    matched: list[DatasetVersion],
) -> TemporalDatasetSummaryOut:
    licence = _licence(session, dataset)
    observations = _observations_for_versions(session, matched)
    periods = [item.period_label for item in observations]
    starts = [v.observation_start for v in matched if v.observation_start is not None]
    ends = [_observation_end(v) for v in matched if v.observation_start is not None or v.observation_end is not None]
    return TemporalDatasetSummaryOut(
        slug=dataset.slug,
        title=dataset.title,
        domain=dataset.domain,
        synthetic=_synthetic(licence),
        licence=(
            {
                "code": licence.code,
                "name": licence.name,
                "attribution_required": licence.attribution_required,
                "share_alike": licence.share_alike,
            }
            if licence
            else None
        ),
        publisher=_publisher_name(session, dataset),
        temporal=any(_has_temporal_metadata(version) for version in versions_all),
        observation_count=len(versions_all),
        matched_observation_count=len(matched),
        first_observation=min(starts) if starts else None,
        last_observation=max(ends) if ends else None,
        period_labels=periods,
        attribution=_attribution(session, dataset, licence),
    )


def list_temporal_datasets(
    session: Session,
    actor: Actor | None,
    *,
    start: date | None = None,
    end: date | None = None,
    domain: str | None = None,
    q: str | None = None,
    include_unknown: bool = True,
) -> list[TemporalDatasetSummaryOut]:
    if start is not None and end is not None and end < start:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="end must not precede start",
            status=422,
        )
    action = read_action(actor)
    query = select(Dataset).where(
        Dataset.deleted_at.is_(None),
        visible_dataset_clause(action),
    )
    if domain:
        query = query.where(Dataset.domain == domain)
    if q:
        query = query.where(
            or_(Dataset.title.ilike(f"%{q}%"), Dataset.slug.ilike(f"%{q}%"))
        )
    result: list[TemporalDatasetSummaryOut] = []
    for dataset in session.scalars(query.order_by(Dataset.title)).all():
        versions_all = _visible_dataset_versions(
            session, dataset, actor, start=None, end=None
        )
        if not versions_all:
            continue
        has_temporal = any(_has_temporal_metadata(version) for version in versions_all)
        if not has_temporal and not include_unknown:
            continue
        matched = [
            version for version in versions_all if _period_matches(version, start, end)
        ]
        if (start is not None or end is not None) and not matched:
            continue
        result.append(_summary_for(session, dataset, versions_all, matched))
    return result


def temporal_dataset_detail(
    session: Session,
    slug: str,
    actor: Actor | None,
    *,
    start: date | None = None,
    end: date | None = None,
) -> TemporalDatasetDetailOut:
    action = read_action(actor)
    dataset = session.scalars(
        select(Dataset).where(
            Dataset.slug == slug,
            Dataset.deleted_at.is_(None),
            visible_dataset_clause(action),
        )
    ).first()
    if dataset is None:
        raise NotFoundError("dataset not found")
    versions_all = _visible_dataset_versions(session, dataset, actor)
    if not versions_all:
        raise NotFoundError("dataset not found")
    matched = [version for version in versions_all if _period_matches(version, start, end)]
    summary = _summary_for(session, dataset, versions_all, matched)
    observations = _observations_for_versions(session, matched)
    starts = [v.observation_start for v in matched if v.observation_start is not None]
    ends = [_observation_end(v) for v in matched]
    known_ends = [item for item in ends if item is not None]
    gaps = _gaps(matched)
    coverage = {
        "observation_count": len(matched),
        "unknown_date_count": sum(
            1 for item in matched if item.observation_start is None and item.observation_end is None
        ),
        "first_observation": min(starts).isoformat() if starts else None,
        "last_observation": max(known_ends).isoformat() if known_ends else None,
        "precisions": sorted({item.observation_precision for item in matched if item.observation_precision}),
        "complete_span_without_gaps": not gaps,
        "caveat": (
            "Coverage is derived only from published versions visible to this caller. "
            "A gap means no observation is recorded in TERRAMAP; it does not prove no "
            "physical observation exists."
        ),
    }
    return TemporalDatasetDetailOut(
        **summary.model_dump(),
        description=dataset.description,
        observations=observations,
        coverage=coverage,
        gaps=gaps,
        note=(
            "Observation periods are selected explicitly. Requesting a date returns all "
            "matching published versions; no latest version is substituted. Publication, "
            "acquisition, ingestion and processing timestamps are separate from observation time."
        ),
    )


def observations_on_date(
    session: Session,
    slug: str,
    on_date: date,
    actor: Actor | None,
) -> ObservationDateQueryOut:
    detail = temporal_dataset_detail(
        session, slug, actor, start=on_date, end=on_date
    )
    matches = [
        item
        for item in detail.observations
        if item.observation_start is not None
        and item.observation_start <= on_date
        and (_observation_end_by_values(item) or item.observation_start) >= on_date
    ]
    return ObservationDateQueryOut(
        dataset=slug,
        date=on_date,
        matches=matches,
        note=(
            "Every matching published version is returned. If the list is empty, no "
            "observation is recorded on that date; no observation is interpolated."
        ),
    )


def _observation_end_by_values(item: TemporalObservationOut) -> date | None:
    if item.observation_end is not None:
        return item.observation_end
    if item.observation_start is None:
        return None
    precision = (item.observation_precision or "unknown").lower()
    start = item.observation_start
    if precision == "year":
        return date(start.year, 12, 31)
    if precision == "month":
        return date(start.year, start.month, calendar.monthrange(start.year, start.month)[1])
    if precision in ("day", "instant"):
        return start
    return None


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


def _actor_uuid(actor: Actor) -> uuid.UUID:
    try:
        return uuid.UUID(actor.id)
    except ValueError:
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message="the actor identifier is not a job owner",
            status=403,
        ) from None


def _version_overrides(session: Session, version_id: uuid.UUID) -> dict[str, bool]:
    return {
        row.action: row.allowed
        for row in session.scalars(
            select(VersionPermission).where(VersionPermission.dataset_version_id == version_id)
        ).all()
    }


def _licence_defaults(session: Session, license_id: uuid.UUID | None) -> dict[str, bool]:
    if license_id is None:
        return {}
    return {
        row.action: row.allowed
        for row in session.scalars(
            select(LicensePermission).where(LicensePermission.license_id == license_id)
        ).all()
    }


def _analysis_allowed(session: Session, version: DatasetVersion, dataset: Dataset) -> bool:
    resolved = effective_permissions(
        version_overrides=_version_overrides(session, version.id),
        licence_defaults=_licence_defaults(session, dataset.license_id),
    )
    return resolved[DataAction.INTERNAL_ANALYSIS.value].allowed


def _resolve_input(
    session: Session,
    actor: Actor,
    raw_input: Any,
    *,
    operation: str,
) -> tuple[dict[str, Any], RasterMeta]:
    version = session.get(DatasetVersion, raw_input.version_id)
    dataset = None
    if version is not None:
        dataset = session.get(Dataset, version.dataset_id)
    if version is None or dataset is None or dataset.deleted_at is not None:
        raise NotFoundError("dataset version not found")
    # An unpublished or unauthorized version is not revealed to the caller.
    if not version_visible(session, version, actor):
        raise NotFoundError("dataset version not found")
    if not _analysis_allowed(session, version, dataset):
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message="the licence for this version does not allow internal analysis",
            status=403,
        )
    if version.observation_start is None:
        raise AppError(
            code="TEMPORAL_OBSERVATION_TIME_MISSING",
            message=(
                f"version '{version.version_label}' has no observation_start; temporal "
                "analysis needs an explicit observation time and never invents one"
            ),
            status=422,
        )
    asset = None
    if raw_input.asset_id is not None:
        asset = session.get(Asset, raw_input.asset_id)
        if asset is None or asset.dataset_version_id != version.id:
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message="the selected asset does not belong to the selected dataset version",
                status=422,
            )
    else:
        candidates = list(
            session.scalars(
                select(Asset)
                .join(RasterProfile, RasterProfile.asset_id == Asset.id)
                .where(Asset.dataset_version_id == version.id)
                .order_by(Asset.created_at)
            ).all()
        )
        if not candidates:
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message=f"version '{version.version_label}' has no raster asset to analyse",
                status=422,
            )
        priority = {"raw": 0, "primary": 1, "derived": 2}
        candidates.sort(key=lambda item: (priority.get(item.role, 9), item.created_at))
        asset = candidates[0]
    profile = session.get(RasterProfile, asset.id)
    if profile is None:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="the selected asset has no raster profile and cannot be analysed",
            status=422,
        )
    if str(asset.format).upper() not in ("GEOTIFF", "COG", "TIFF"):
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message=f"temporal analysis does not read {asset.format} assets",
            status=422,
        )
    if str(profile.dtype).lower() not in SUPPORTED_DTYPES:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message=f"the temporal pipeline does not support {profile.dtype} samples",
            status=422,
        )
    if asset.crs_srid is None:
        raise AppError(
            code=ErrorCode.CRS_UNKNOWN,
            message="the selected asset has no declared CRS; analysis never assumes one",
            status=422,
        )
    transform = profile.transform if isinstance(profile.transform, dict) else {}
    origin_raw = transform.get("origin")
    pixel_raw = transform.get("pixel_size")
    origin = (
        (float(origin_raw[0]), float(origin_raw[1]))
        if isinstance(origin_raw, (list, tuple)) and len(origin_raw) == 2
        else None
    )
    pixel_size = (
        (float(pixel_raw[0]), float(pixel_raw[1]))
        if isinstance(pixel_raw, (list, tuple)) and len(pixel_raw) == 2
        else None
    )
    meta = RasterMeta(
        asset_id=str(asset.id),
        version_id=str(version.id),
        crs_srid=int(asset.crs_srid),
        width=int(profile.width),
        height=int(profile.height),
        bands=int(asset.band_count or 0),
        dtype=str(profile.dtype).lower(),
        origin=origin,
        pixel_size=pixel_size,
        nodata=float(profile.nodata) if profile.nodata is not None else None,
    )
    resolved = {
        "dataset_slug": dataset.slug,
        "dataset_title": dataset.title,
        "version_id": str(version.id),
        "version_label": version.version_label,
        "asset_id": str(asset.id),
        "asset_role": asset.role,
        "sha256": asset.sha256,
        "format": asset.format,
        "band": int(raw_input.band),
        "observation_start": (
            version.observation_start.isoformat() if version.observation_start else None
        ),
        "observation_end": (
            version.observation_end.isoformat() if version.observation_end else None
        ),
        "observation_precision": version.observation_precision,
        "temporal_kind": version.temporal_kind,
        "publication_date": (
            version.publication_date.isoformat() if version.publication_date else None
        ),
        "crs_srid": int(asset.crs_srid),
        "transform": transform,
        "nodata": meta.nodata,
        "width": meta.width,
        "height": meta.height,
        "bands": meta.bands,
        "dtype": meta.dtype,
    }
    return resolved, meta


def _normalise_job_parameters(operation: str, raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="parameters must be an object",
            status=422,
        )
    if operation == "continuous_difference":
        allowed = {"mode", "threshold", "output_nodata"}
        unknown = sorted(set(raw) - allowed)
        if unknown:
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message=f"unsupported parameters for continuous_difference: {', '.join(unknown)}",
                status=422,
            )
        mode = str(raw.get("mode", "difference"))
        if mode not in (
            "difference",
            "absolute_difference",
            "percentage_change",
            "threshold_change",
        ):
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message="mode must be difference, absolute_difference, percentage_change or threshold_change",
                status=422,
            )
        threshold = raw.get("threshold")
        if mode == "threshold_change":
            if (
                isinstance(threshold, bool)
                or not isinstance(threshold, (int, float))
                or float(threshold) < 0
                or float(threshold) != float(threshold)
                or float(threshold) in (float("inf"), float("-inf"))
            ):
                raise AppError(
                    code=ErrorCode.VALIDATION_FAILED,
                    message="threshold_change needs a finite non-negative threshold",
                    status=422,
                )
            threshold = float(threshold)
        elif threshold is not None:
            threshold = float(threshold)
        output_nodata = raw.get("output_nodata")
        if output_nodata is not None:
            try:
                output_nodata = float(output_nodata)
            except (TypeError, ValueError):
                raise AppError(
                    code=ErrorCode.VALIDATION_FAILED,
                    message="output_nodata must be a number",
                    status=422,
                ) from None
            if mode == "threshold_change" and (
                output_nodata != int(output_nodata) or not 0 <= output_nodata <= 255
            ):
                raise AppError(
                    code=ErrorCode.VALIDATION_FAILED,
                    message="threshold_change output_nodata must be an integer 0..255",
                    status=422,
                )
        return {"mode": mode, "threshold": threshold, "output_nodata": output_nodata}
    if operation in ("categorical_transition", "land_cover_transition"):
        allowed = {"class_schema", "resampling"}
        unknown = sorted(set(raw) - allowed)
        if unknown:
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message=f"unsupported parameters for {operation}: {', '.join(unknown)}",
                status=422,
            )
        resampling = str(raw.get("resampling", "nearest"))
        if resampling != "nearest":
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message="categorical comparisons support nearest only and never resample in this operation",
                status=422,
            )
        try:
            schema = normalise_class_schema(raw.get("class_schema"))
        except TemporalAnalysisError as error:
            raise AppError(code=error.code, message=error.message, status=422, errors=[error.detail]) from None
        return {"class_schema": schema, "resampling": "nearest"}
    if operation == "temporal_statistics":
        allowed = set()
        unknown = sorted(set(raw) - allowed)
        if unknown:
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message=f"unsupported parameters for temporal_statistics: {', '.join(unknown)}",
                status=422,
            )
        return {}
    raise AppError(
        code="TEMPORAL_OPERATION_UNKNOWN",
        message=f"unknown temporal operation '{operation}'",
        status=422,
    )


def create_job(
    session: Session,
    *,
    actor: Actor,
    payload: TemporalJobCreateIn,
    settings: Settings | None = None,
) -> Job:
    require(actor, ApiAction.JOB_CREATE)
    settings = settings or get_settings()
    operation = payload.operation
    if operation not in TEMPORAL_OPERATIONS:
        raise AppError(
            code="TEMPORAL_OPERATION_UNKNOWN",
            message=f"unknown temporal operation '{operation}'",
            status=422,
        )
    spec = TEMPORAL_OPERATIONS[operation]
    count = len(payload.inputs)
    if count < int(spec["minimum_inputs"]) or (
        spec["maximum_inputs"] is not None and count > int(spec["maximum_inputs"])
    ):
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message=(
                f"{operation} needs {spec['minimum_inputs']}"
                + (
                    f"..{spec['maximum_inputs']}"
                    if spec["maximum_inputs"] is not None
                    else " or more"
                )
                + f" input(s); got {count}"
            ),
            status=422,
        )
    if operation == "temporal_statistics" and count > int(settings.temporal_max_observations):
        raise AppError(
            code="TEMPORAL_RESULT_LIMIT",
            message=f"at most {settings.temporal_max_observations} observations are allowed in one statistics job",
            status=422,
        )
    if payload.idempotency_key:
        existing = session.scalars(
            select(Job).where(Job.idempotency_key == payload.idempotency_key)
        ).first()
        if existing is not None:
            if existing.requested_by != _actor_uuid(actor) or existing.type != "temporal_process":
                raise AppError(
                    code=ErrorCode.JOB_CONFLICT,
                    message="the idempotency key belongs to another job",
                    status=409,
                )
            return existing
    parameters = _normalise_job_parameters(operation, payload.parameters)
    resolved: list[dict[str, Any]] = []
    metas: list[RasterMeta] = []
    for item in payload.inputs:
        entry, meta = _resolve_input(session, actor, item, operation=operation)
        resolved.append(entry)
        metas.append(meta)
    if operation in ("continuous_difference", "categorical_transition", "land_cover_transition"):
        earlier, later = resolved
        a_start = date.fromisoformat(earlier["observation_start"])
        b_start = date.fromisoformat(later["observation_start"])
        a_end = date.fromisoformat(earlier["observation_end"]) if earlier["observation_end"] else a_start
        b_end = date.fromisoformat(later["observation_end"]) if later["observation_end"] else b_start
        if (b_start, b_end) <= (a_start, a_end):
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message=(
                    "comparison inputs must be ordered earlier then later with a later "
                    "observation period; equal or reversed periods are refused"
                ),
                status=422,
                errors=[
                    {
                        "field": "inputs",
                        "message": (
                            f"first period {a_start}..{a_end}, second period {b_start}..{b_end}"
                        ),
                    }
                ],
            )
        try:
            check_raster_compatibility(
                metas[0],
                metas[1],
                band_earlier=earlier["band"],
                band_later=later["band"],
                categorical=operation != "continuous_difference",
                class_schema=parameters.get("class_schema"),
            )
        except TemporalAnalysisError as error:
            raise AppError(
                code=error.code,
                message=error.message,
                status=422,
                errors=[{"field": "inputs", "message": error.message, "detail": error.detail}],
            ) from None
    else:
        ordered = sorted(
            zip(resolved, metas), key=lambda pair: pair[0]["observation_start"]
        )
        resolved = [pair[0] for pair in ordered]
        metas = [pair[1] for pair in ordered]
        dates = [item["observation_start"] for item in resolved]
        if len(set(dates)) != len(dates):
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message=(
                    "temporal_statistics needs distinct observation periods; multiple "
                    "versions of one period are not independent time observations"
                ),
                status=422,
            )
        band = resolved[0]["band"]
        if any(item["band"] != band for item in resolved):
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message="all observations in temporal_statistics must use the same band index",
                status=422,
            )
        for meta in metas[1:]:
            try:
                check_raster_compatibility(
                    metas[0], meta, band_earlier=band, band_later=band, categorical=False
                )
            except TemporalAnalysisError as error:
                raise AppError(
                    code=error.code,
                    message=error.message,
                    status=422,
                    errors=[{"field": "inputs", "message": error.message, "detail": error.detail}],
                ) from None
    job = Job(
        type="temporal_process",
        target_type="asset",
        target_id=uuid.UUID(resolved[0]["asset_id"]),
        params={
            "operation": operation,
            "parameters": parameters,
            "resolved_inputs": resolved,
            "requested_inputs": [
                {
                    "version_id": str(item.version_id),
                    "asset_id": str(item.asset_id) if item.asset_id else None,
                    "band": item.band,
                }
                for item in payload.inputs
            ],
        },
        priority=100,
        status="queued",
        requested_by=_actor_uuid(actor),
        idempotency_key=payload.idempotency_key,
        operation=operation,
        input_asset_id=uuid.UUID(resolved[0]["asset_id"]),
        backend="numpy",
        progress=0,
        max_attempts=settings.processing_max_attempts,
    )
    session.add(job)
    session.flush()
    return job


def _visible_job(session: Session, actor: Actor, job_id: uuid.UUID) -> Job:
    job = session.get(Job, job_id)
    if job is None or job.type != "temporal_process":
        raise NotFoundError("temporal job not found")
    if not actor.has_role("admin") and str(job.requested_by) != actor.id:
        raise NotFoundError("temporal job not found")
    return job


def get_job(session: Session, *, actor: Actor, job_id: uuid.UUID) -> Job:
    return _visible_job(session, actor, job_id)


def list_jobs(
    session: Session,
    *,
    actor: Actor,
    status: str | None = None,
    operation: str | None = None,
    limit: int = 50,
) -> list[Job]:
    query = select(Job).where(Job.type == "temporal_process")
    if not actor.has_role("admin"):
        query = query.where(Job.requested_by == _actor_uuid(actor))
    if status is not None:
        if status not in ("queued", "running", "cancelling", "succeeded", "failed", "cancelled"):
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message="unknown job status filter",
                status=422,
            )
        query = query.where(Job.status == status)
    if operation is not None:
        query = query.where(Job.operation == operation)
    return list(
        session.scalars(
            query.order_by(Job.created_at.desc()).limit(max(1, min(limit, 200)))
        ).all()
    )


def cancel_job(session: Session, *, actor: Actor, job_id: uuid.UUID) -> Job:
    require(actor, ApiAction.JOB_CREATE)
    job = _visible_job(session, actor, job_id)
    if job.status in ("succeeded", "failed", "cancelled"):
        raise AppError(
            code=ErrorCode.JOB_CONFLICT,
            message=f"the job is already {job.status} and cannot be cancelled",
            status=409,
        )
    now = datetime.now(tz=UTC)
    if job.status == "queued":
        job.status = "cancelled"
        job.finished_at = now
        job.progress = 0
        job.cancel_requested_at = now
    else:
        job.status = "cancelling"
        job.cancel_requested_at = now
    session.flush()
    return job


def _product_for_job(session: Session, job_id: uuid.UUID) -> DerivedProduct | None:
    return session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job_id)
    ).first()


def derived_summary(session: Session, job_id: uuid.UUID) -> dict[str, Any] | None:
    product = _product_for_job(session, job_id)
    if product is None:
        return None
    return {
        "id": str(product.id),
        "operation": product.operation,
        "operation_version": product.operation_version,
        "kind": getattr(product, "kind", "raster"),
        "format": product.format,
        "sha256": product.sha256,
        "size_bytes": product.size_bytes,
        "width": product.width,
        "height": product.height,
        "bands": product.bands,
        "dtype": product.dtype,
        "crs": f"EPSG:{product.crs_srid}",
        "nodata": product.nodata,
        "backend": product.backend,
        "validation_passed": bool((product.validation or {}).get("passed")),
        "status": product.status,
        "unpublished": True,
        "result_sha256": product.result_sha256,
        "result_size_bytes": product.result_size_bytes,
        "created_at": product.created_at,
    }


def serialize_job(session: Session, job: Job) -> dict[str, Any]:
    params = job.params or {}
    return {
        "id": str(job.id),
        "status": job.status,
        "operation": job.operation,
        "asset_id": str(job.input_asset_id) if job.input_asset_id else None,
        "parameters": params.get("parameters") or {},
        "inputs": params.get("resolved_inputs") or [],
        "backend": job.backend,
        "progress": job.progress,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "cancel_requested_at": job.cancel_requested_at,
        "error": (
            {"code": job.error_code, "detail": job.error_detail}
            if job.error_code or job.error_detail
            else None
        ),
        "result": job.result,
        "derived": derived_summary(session, job.id),
        "can_cancel": job.status in ("queued", "running", "cancelling"),
    }


def job_result(session: Session, *, actor: Actor, job_id: uuid.UUID) -> dict[str, Any]:
    """Return the stored structured result after re-checking input permission."""
    job = _visible_job(session, actor, job_id)
    if job.status != "succeeded":
        raise AppError(
            code=ErrorCode.JOB_CONFLICT,
            message=f"the job is {job.status}; no result is available",
            status=409,
        )
    params = job.params or {}
    for item in params.get("resolved_inputs") or []:
        version = session.get(DatasetVersion, uuid.UUID(str(item["version_id"])))
        dataset = session.get(Dataset, version.dataset_id) if version else None
        if version is None or dataset is None or dataset.deleted_at is not None:
            raise AppError(
                code=ErrorCode.DATA_ACCESS_DENIED,
                message="access to an input dataset is no longer available",
                status=403,
            )
        if not _analysis_allowed(session, version, dataset) or not version_visible(session, version, actor):
            raise AppError(
                code=ErrorCode.DATA_ACCESS_DENIED,
                message="the licence no longer allows access to this temporal result",
                status=403,
            )
    product = _product_for_job(session, job.id)
    if product is None:
        raise NotFoundError("derived product not found")
    key = product.result_storage_key or product.storage_key
    expected_sha = product.result_sha256 or product.sha256
    if not key:
        raise NotFoundError("result artifact not found")
    raw = get_storage().read(key)
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha:
        raise AppError(
            code=ErrorCode.INTEGRITY_MISMATCH,
            message="the stored result artifact does not match its recorded checksum",
            status=409,
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise AppError(
            code=ErrorCode.STORAGE_ERROR,
            message=f"the stored result is not valid JSON: {type(error).__name__}",
            status=502,
        ) from error
    return {
        "job_id": str(job.id),
        "operation": job.operation or "",
        "result": payload,
        "derived": derived_summary(session, job.id),
        "result_sha256": digest,
        "result_size_bytes": len(raw),
        "note": (
            "This is an unpublished draft derived product. It does not copy or widen "
            "the permissions of its inputs."
        ),
    }


# ---------------------------------------------------------------------------
# Pilot admission
# ---------------------------------------------------------------------------


def _pilot_out(row: PilotAdmission) -> PilotAdmissionOut:
    return PilotAdmissionOut(
        id=str(row.id),
        candidate_id=str(row.candidate_id) if row.candidate_id else None,
        source_id=row.source_id,
        provider=row.provider,
        dataset_slug=row.dataset_slug,
        version_label=row.version_label,
        licence_code=row.licence_code,
        expected_sha256=row.expected_sha256,
        file_size_bytes=int(row.file_size_bytes),
        source_url=row.source_url,
        observation_start=row.observation_start,
        observation_end=row.observation_end,
        observation_precision=row.observation_precision,
        bbox=[row.bbox_west, row.bbox_south, row.bbox_east, row.bbox_north],
        allowed_actions=list(row.allowed_actions or []),
        status=row.status,
        requested_by=str(row.requested_by) if row.requested_by else None,
        requested_at=row.requested_at,
        decided_by=str(row.decided_by) if row.decided_by else None,
        decided_at=row.decided_at,
        decision_note=row.decision_note,
        qualification_evidence=row.qualification_evidence,
        created_at=row.created_at,
    )


def _candidate_checks(payload: PilotCandidateCreateIn) -> tuple[dict[str, Any], str]:
    """Evaluate technical qualification from declared evidence.

    The checks are recomputed from the submitted evidence and the candidate's
    exact metadata. They never consult or change licence review status.
    """
    evidence = dict(payload.evidence or {})
    if not evidence:
        return evidence, "pending"
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: Any) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    artifact = evidence.get("artifact") if isinstance(evidence.get("artifact"), dict) else {}
    source = evidence.get("source") if isinstance(evidence.get("source"), dict) else {}
    artifact_sha = artifact.get("sha256")
    add("artifact_sha256_matches", artifact_sha == payload.expected_sha256,
        {"declared": artifact_sha, "expected": payload.expected_sha256})
    artifact_size = artifact.get("size_bytes")
    add("artifact_size_matches",
        isinstance(artifact_size, int) and not isinstance(artifact_size, bool)
        and artifact_size == payload.file_size_bytes,
        {"declared": artifact_size, "expected": payload.file_size_bytes})
    feature_count = artifact.get("feature_count")
    add("feature_count_positive",
        isinstance(feature_count, int) and not isinstance(feature_count, bool) and feature_count > 0,
        {"feature_count": feature_count})
    invalid_count = artifact.get("invalid_geometry_count")
    geometry_valid = (
        artifact.get("geometry_valid") is True
        and isinstance(invalid_count, int)
        and not isinstance(invalid_count, bool)
        and invalid_count == 0
    )
    add("geometry_valid", geometry_valid,
        {"geometry_valid": artifact.get("geometry_valid"),
         "invalid_geometry_count": invalid_count})
    crs = artifact.get("crs")
    add("crs_epsg_4326", isinstance(crs, str) and crs.strip().upper() == "EPSG:4326",
        {"crs": crs})

    bbox_ok = False
    bbox_detail: dict[str, Any] = {"bbox": artifact.get("bbox"), "allowed_bbox": [
        payload.bbox_west, payload.bbox_south, payload.bbox_east, payload.bbox_north]}
    raw_bbox = artifact.get("bbox")
    if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4 and all(
        isinstance(value, (int, float)) and not isinstance(value, bool) for value in raw_bbox
    ):
        west, south, east, north = (float(value) for value in raw_bbox)
        tolerance = 1e-9
        bbox_ok = bool(
            west < east and south < north
            and west >= payload.bbox_west - tolerance
            and south >= payload.bbox_south - tolerance
            and east <= payload.bbox_east + tolerance
            and north <= payload.bbox_north + tolerance
        )
    add("extent_within_candidate_bbox", bbox_ok, bbox_detail)
    attribution = artifact.get("attribution")
    add("attribution_present",
        isinstance(attribution, str) and len(attribution.strip()) > 0,
        {"attribution": attribution})
    snapshot_sha = source.get("snapshot_sha256")
    add("source_snapshot_checksum",
        isinstance(snapshot_sha, str) and bool(re.fullmatch(r"[0-9a-f]{64}", snapshot_sha)),
        {"snapshot_sha256": snapshot_sha})
    source_url = source.get("source_url")
    method = source.get("acquisition_method")
    add("source_lineage_declared",
        isinstance(source_url, str) and source_url.lower().startswith(("http://", "https://"))
        and isinstance(method, str) and len(method.strip()) > 0,
        {"source_url": source_url, "acquisition_method": method,
         "acquisition_timestamp": source.get("acquisition_timestamp")})

    status = "qualified" if all(item["passed"] for item in checks) else "failed"
    evidence["technical_checks"] = checks
    evidence["technical_status"] = status
    evidence["technical_checked_at"] = datetime.now(tz=UTC).isoformat()
    return evidence, status


def _candidate_out(
    session: Session, row: PilotCandidate
) -> PilotCandidateOut:
    admission = session.scalars(
        select(PilotAdmission).where(PilotAdmission.candidate_id == row.id)
    ).first()
    return PilotCandidateOut(
        id=str(row.id),
        source_id=row.source_id,
        provider=row.provider,
        dataset_slug=row.dataset_slug,
        version_label=row.version_label,
        licence_code=row.licence_code,
        expected_sha256=row.expected_sha256,
        file_size_bytes=int(row.file_size_bytes),
        source_url=row.source_url,
        observation_start=row.observation_start,
        observation_end=row.observation_end,
        observation_precision=row.observation_precision,
        bbox=[row.bbox_west, row.bbox_south, row.bbox_east, row.bbox_north],
        allowed_actions=list(row.allowed_actions or []),
        qualification_evidence=row.qualification_evidence,
        evidence=dict(row.evidence or {}),
        technical_status=row.technical_status,
        technical_checked_at=row.technical_checked_at,
        admission_id=str(admission.id) if admission else None,
        admission_status=admission.status if admission else None,
        created_by=str(row.created_by) if row.created_by else None,
        created_at=row.created_at,
    )


def list_pilot_candidates(session: Session, actor: Actor) -> list[PilotCandidateOut]:
    require(actor, ApiAction.VERSION_WRITE)
    rows = session.scalars(
        select(PilotCandidate).order_by(PilotCandidate.created_at.desc())
    ).all()
    return [_candidate_out(session, row) for row in rows]


def register_pilot_candidate(
    session: Session,
    *,
    actor: Actor,
    payload: PilotCandidateCreateIn,
    ip: str | None = None,
) -> PilotCandidateOut:
    require(actor, ApiAction.VERSION_WRITE)
    licence = session.scalars(select(License).where(License.code == payload.licence_code)).first()
    if licence is None:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="the licence code is not in the reference table",
            status=422,
        )
    existing = session.scalars(
        select(PilotCandidate).where(
            PilotCandidate.dataset_slug == payload.dataset_slug,
            PilotCandidate.version_label == payload.version_label,
        )
    ).first()
    if existing is not None:
        raise AppError(
            code=ErrorCode.JOB_CONFLICT,
            message="a pilot candidate already exists for this dataset version",
            status=409,
        )
    evidence, status = _candidate_checks(payload)
    row = PilotCandidate(
        source_id=payload.source_id,
        provider=payload.provider,
        dataset_slug=payload.dataset_slug,
        version_label=payload.version_label,
        licence_code=payload.licence_code,
        expected_sha256=payload.expected_sha256,
        file_size_bytes=payload.file_size_bytes,
        source_url=payload.source_url,
        observation_start=payload.observation_start,
        observation_end=payload.observation_end,
        observation_precision=payload.observation_precision,
        bbox_west=payload.bbox_west,
        bbox_south=payload.bbox_south,
        bbox_east=payload.bbox_east,
        bbox_north=payload.bbox_north,
        allowed_actions=sorted(set(payload.allowed_actions)),
        qualification_evidence=payload.qualification_evidence,
        evidence=evidence,
        technical_status=status,
        technical_checked_at=datetime.now(tz=UTC) if payload.evidence else None,
        created_by=_actor_uuid(actor),
    )
    session.add(row)
    session.flush()
    record_audit(
        session,
        actor_id=actor.id,
        action="pilot.candidate_registered",
        entity_type="pilot_candidate",
        entity_id=str(row.id),
        before=None,
        after={
            "dataset_slug": row.dataset_slug,
            "version_label": row.version_label,
            "licence_code": row.licence_code,
            "expected_sha256": row.expected_sha256,
            "file_size_bytes": int(row.file_size_bytes),
            "technical_status": row.technical_status,
            "failed_checks": [
                item["name"] for item in evidence.get("technical_checks", []) if not item.get("passed")
            ],
        },
        ip=ip,
    )
    return _candidate_out(session, row)


def request_admission_from_candidate(
    session: Session,
    *,
    actor: Actor,
    candidate_id: uuid.UUID,
    ip: str | None = None,
) -> PilotAdmissionOut:
    require(actor, ApiAction.VERSION_WRITE)
    candidate = session.get(PilotCandidate, candidate_id)
    if candidate is None:
        raise NotFoundError("pilot candidate not found")
    if candidate.technical_status != "qualified":
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="the pilot candidate is not technically qualified; admission cannot be requested",
            status=409,
        )
    licence = session.scalars(
        select(License).where(License.code == candidate.licence_code)
    ).first()
    if licence is None:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="the candidate licence code is not in the reference table",
            status=422,
        )
    existing = session.scalars(
        select(PilotAdmission).where(
            or_(
                PilotAdmission.candidate_id == candidate.id,
                and_(
                    PilotAdmission.dataset_slug == candidate.dataset_slug,
                    PilotAdmission.version_label == candidate.version_label,
                ),
            )
        )
    ).first()
    if existing is not None:
        raise AppError(
            code=ErrorCode.JOB_CONFLICT,
            message="an admission already exists for this candidate or dataset version",
            status=409,
        )
    row = PilotAdmission(
        candidate_id=candidate.id,
        source_id=candidate.source_id,
        provider=candidate.provider,
        dataset_slug=candidate.dataset_slug,
        version_label=candidate.version_label,
        licence_code=candidate.licence_code,
        expected_sha256=candidate.expected_sha256,
        file_size_bytes=int(candidate.file_size_bytes),
        source_url=candidate.source_url,
        observation_start=candidate.observation_start,
        observation_end=candidate.observation_end,
        observation_precision=candidate.observation_precision,
        bbox_west=candidate.bbox_west,
        bbox_south=candidate.bbox_south,
        bbox_east=candidate.bbox_east,
        bbox_north=candidate.bbox_north,
        allowed_actions=list(candidate.allowed_actions or []),
        status="pending",
        requested_by=_actor_uuid(actor),
        qualification_evidence=candidate.qualification_evidence,
    )
    session.add(row)
    session.flush()
    record_audit(
        session,
        actor_id=actor.id,
        action="pilot.admission_requested",
        entity_type="pilot_admission",
        entity_id=str(row.id),
        before=None,
        after={
            "candidate_id": str(candidate.id),
            "source_id": row.source_id,
            "dataset_slug": row.dataset_slug,
            "version_label": row.version_label,
            "licence_code": row.licence_code,
            "expected_sha256": row.expected_sha256,
            "file_size_bytes": int(row.file_size_bytes),
            "bbox": [row.bbox_west, row.bbox_south, row.bbox_east, row.bbox_north],
            "allowed_actions": list(row.allowed_actions),
            "status": row.status,
        },
        ip=ip,
    )
    return _pilot_out(row)


def _stage(
    name: str, label: str, status: str, detail: str
) -> PilotReadinessStageOut:
    return PilotReadinessStageOut(name=name, label=label, status=status, detail=detail)


def pilot_candidate_readiness(
    session: Session,
    *,
    actor: Actor,
    candidate_id: uuid.UUID,
) -> PilotReadinessOut:
    require(actor, ApiAction.VERSION_WRITE)
    candidate = session.get(PilotCandidate, candidate_id)
    if candidate is None:
        raise NotFoundError("pilot candidate not found")
    licence = session.scalars(
        select(License).where(License.code == candidate.licence_code)
    ).first()
    permissions = _licence_defaults(session, licence.id) if licence else {}
    required_actions = sorted(
        {"internal_view", "internal_analysis", *list(candidate.allowed_actions or [])}
    )
    missing_permissions = [a for a in required_actions if not permissions.get(a, False)]
    admission = session.scalars(
        select(PilotAdmission).where(PilotAdmission.candidate_id == candidate.id)
    ).first()
    dataset = session.scalars(
        select(Dataset).where(
            Dataset.slug == candidate.dataset_slug, Dataset.deleted_at.is_(None)
        )
    ).first()
    version = None
    if dataset is not None and admission is not None:
        version = session.scalars(
            select(DatasetVersion).where(
                DatasetVersion.dataset_id == dataset.id,
                DatasetVersion.version_label == candidate.version_label,
                DatasetVersion.pilot_admission_id == admission.id,
            )
        ).first()

    stages: list[PilotReadinessStageOut] = []
    technical_ok = candidate.technical_status == "qualified"
    if technical_ok:
        stages.append(_stage(
            "technical_qualification", "Technical qualification", "complete",
            "Candidate artifact, CRS, geometry, extent, attribution and source lineage checks passed.",
        ))
    elif candidate.technical_status == "pending":
        stages.append(_stage(
            "technical_qualification", "Technical qualification", "pending",
            "No technical qualification evidence has been registered.",
        ))
    else:
        failed = [
            item.get("name") for item in candidate.evidence.get("technical_checks", [])
            if not item.get("passed")
        ]
        stages.append(_stage(
            "technical_qualification", "Technical qualification", "blocked",
            "Failed checks: " + (", ".join(str(name) for name in failed) or "unknown") + ".",
        ))

    licence_ok = licence is not None and licence.review_status == "approved"
    stages.append(_stage(
        "licence_review", "Licence review", "complete" if licence_ok else "blocked",
        (
            f"Licence {candidate.licence_code} is reviewed and approved."
            if licence_ok
            else f"Licence {candidate.licence_code} is {licence.review_status if licence else 'missing'}; a human curator must review it."
        ),
    ))
    permissions_ok = licence is not None and not missing_permissions
    stages.append(_stage(
        "permission_selection", "Permission selection", "complete" if permissions_ok else "blocked",
        (
            "Selected actions are allowed by the licence: " + ", ".join(required_actions) + "."
            if permissions_ok
            else "Licence permissions are not approved for: " + ", ".join(missing_permissions) + "."
        ),
    ))

    admission_status = admission.status if admission else None
    if admission is None:
        approval_stage = _stage(
            "curator_approval", "Curator approval", "not_started",
            "No admission request exists for this candidate.",
        )
    elif admission_status == "approved":
        approval_stage = _stage(
            "curator_approval", "Curator approval", "complete",
            f"Approved by a curator at {admission.decided_at.isoformat() if admission.decided_at else 'recorded time'}.",
        )
    elif admission_status == "pending":
        approval_stage = _stage(
            "curator_approval", "Curator approval", "pending",
            "Admission is pending a human curator decision.",
        )
    else:
        approval_stage = _stage(
            "curator_approval", "Curator approval", "blocked",
            f"Admission is {admission_status}.",
        )
    stages.append(approval_stage)

    base_gates = technical_ok and licence_ok and permissions_ok
    approval_ok = admission is not None and admission_status == "approved"
    if version is not None:
        ingest_stage = _stage(
            "ingestion_readiness", "Ingestion readiness", "complete",
            f"Already ingested as draft version {version.version_label} (status {version.status}) with admission provenance.",
        )
    elif base_gates and approval_ok:
        ingest_stage = _stage(
            "ingestion_readiness", "Ingestion readiness", "complete",
            "All gates are met. The exact package can be uploaded with this admission identifier.",
        )
    elif not base_gates or not approval_ok:
        ingest_stage = _stage(
            "ingestion_readiness", "Ingestion readiness", "blocked",
            "Ingestion stays denied until technical qualification, licence approval, permissions and a curator-approved admission all exist.",
        )
    else:  # pragma: no cover - exhaustive guard
        ingest_stage = _stage(
            "ingestion_readiness", "Ingestion readiness", "pending", "Awaiting gates."
        )
    stages.append(ingest_stage)

    public_allowed = bool(permissions.get("public_view", False))
    if version is None:
        publication_stage = _stage(
            "publication_readiness", "Publication readiness", "not_started",
            "No ingested version exists for this candidate.",
        )
        publication_ok = False
    elif version.status == "published" and public_allowed:
        publication_stage = _stage(
            "publication_readiness", "Publication readiness", "complete",
            "Version is validated, published and public_view is allowed.",
        )
        publication_ok = True
    else:
        reasons = []
        if version.status not in ("validated", "published"):
            reasons.append(f"version status is {version.status}; validation must pass")
        if not public_allowed:
            reasons.append("licence permission public_view is not allowed")
        publication_stage = _stage(
            "publication_readiness", "Publication readiness", "blocked",
            "; ".join(reasons) + ".",
        )
        publication_ok = False
    stages.append(publication_stage)

    blockers = [f"{stage.label}: {stage.detail}" for stage in stages if stage.status != "complete"]
    return PilotReadinessOut(
        candidate_id=str(candidate.id),
        dataset_slug=candidate.dataset_slug,
        version_label=candidate.version_label,
        technical_status=candidate.technical_status,
        admission_status=admission_status,
        stages=stages,
        blockers=blockers,
        ready_for_approval=base_gates and admission_status == "pending",
        ready_for_ingestion=base_gates and approval_ok,
        ready_for_publication=publication_ok,
    )


def list_pilot_admissions(session: Session, actor: Actor) -> list[PilotAdmissionOut]:
    require(actor, ApiAction.VERSION_WRITE)
    rows = session.scalars(select(PilotAdmission).order_by(PilotAdmission.created_at.desc())).all()
    return [_pilot_out(row) for row in rows]


def create_pilot_admission(
    session: Session,
    *,
    actor: Actor,
    payload: PilotAdmissionCreateIn,
    ip: str | None = None,
) -> PilotAdmissionOut:
    require(actor, ApiAction.VERSION_WRITE)
    licence = session.scalars(select(License).where(License.code == payload.licence_code)).first()
    if licence is None:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="the licence code is not in the reference table",
            status=422,
        )
    existing = session.scalars(
        select(PilotAdmission).where(
            PilotAdmission.dataset_slug == payload.dataset_slug,
            PilotAdmission.version_label == payload.version_label,
        )
    ).first()
    if existing is not None:
        raise AppError(
            code=ErrorCode.JOB_CONFLICT,
            message="a pilot admission already exists for this dataset version",
            status=409,
        )
    row = PilotAdmission(
        source_id=payload.source_id,
        provider=payload.provider,
        dataset_slug=payload.dataset_slug,
        version_label=payload.version_label,
        licence_code=payload.licence_code,
        expected_sha256=payload.expected_sha256,
        file_size_bytes=payload.file_size_bytes,
        source_url=payload.source_url,
        observation_start=payload.observation_start,
        observation_end=payload.observation_end,
        observation_precision=payload.observation_precision,
        bbox_west=payload.bbox_west,
        bbox_south=payload.bbox_south,
        bbox_east=payload.bbox_east,
        bbox_north=payload.bbox_north,
        allowed_actions=sorted(set(payload.allowed_actions)),
        status="pending",
        requested_by=_actor_uuid(actor),
        qualification_evidence=payload.qualification_evidence,
    )
    session.add(row)
    session.flush()
    record_audit(
        session,
        actor_id=actor.id,
        action="pilot.admission_requested",
        entity_type="pilot_admission",
        entity_id=str(row.id),
        before=None,
        after={
            "source_id": row.source_id,
            "dataset_slug": row.dataset_slug,
            "version_label": row.version_label,
            "licence_code": row.licence_code,
            "expected_sha256": row.expected_sha256,
            "bbox": [row.bbox_west, row.bbox_south, row.bbox_east, row.bbox_north],
            "allowed_actions": list(row.allowed_actions),
            "status": row.status,
        },
        ip=ip,
    )
    return _pilot_out(row)


def decide_pilot_admission(
    session: Session,
    *,
    actor: Actor,
    admission_id: uuid.UUID,
    payload: PilotDecisionIn,
    ip: str | None = None,
) -> PilotAdmissionOut:
    require(actor, ApiAction.PERMISSION_DECIDE)
    row = session.get(PilotAdmission, admission_id)
    if row is None:
        raise NotFoundError("pilot admission not found")
    before = {"status": row.status, "decision_note": row.decision_note}
    if payload.decision == "approved":
        if row.status != "pending":
            raise AppError(
                code=ErrorCode.JOB_CONFLICT,
                message=f"only a pending pilot admission can be approved; it is {row.status}",
                status=409,
            )
        licence = session.scalars(
            select(License).where(License.code == row.licence_code)
        ).first()
        if licence is None or licence.review_status != "approved":
            raise AppError(
                code=ErrorCode.LICENCE_NOT_APPROVED,
                message="the pilot licence must be reviewed and approved before pilot admission approval",
                status=409,
            )
        permissions = _licence_defaults(session, licence.id)
        missing = [
            action
            for action in ("internal_view", "internal_analysis", *row.allowed_actions)
            if not permissions.get(action, False)
        ]
        if missing:
            raise AppError(
                code=ErrorCode.OVERRIDE_WIDENS_LICENCE,
                message=(
                    "the licence does not allow the requested pilot actions: "
                    + ", ".join(sorted(set(missing)))
                ),
                status=409,
            )
        if row.candidate_id is not None:
            candidate = session.get(PilotCandidate, row.candidate_id)
            binding_ok = candidate is not None and (
                candidate.technical_status == "qualified"
                and candidate.dataset_slug == row.dataset_slug
                and candidate.version_label == row.version_label
                and candidate.licence_code == row.licence_code
                and candidate.expected_sha256 == row.expected_sha256
                and int(candidate.file_size_bytes) == int(row.file_size_bytes)
                and (candidate.bbox_west, candidate.bbox_south,
                     candidate.bbox_east, candidate.bbox_north)
                    == (row.bbox_west, row.bbox_south, row.bbox_east, row.bbox_north)
                and sorted(candidate.allowed_actions or [])
                    == sorted(row.allowed_actions or [])
            )
            if not binding_ok:
                raise AppError(
                    code=ErrorCode.VALIDATION_FAILED,
                    message="the linked pilot candidate is not technically qualified or no longer matches the admission",
                    status=409,
                )
        if not row.qualification_evidence:
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message="pilot approval needs a qualification evidence reference",
                status=422,
            )
        row.status = "approved"
    elif payload.decision == "rejected":
        if row.status != "pending":
            raise AppError(
                code=ErrorCode.JOB_CONFLICT,
                message=f"only a pending pilot admission can be rejected; it is {row.status}",
                status=409,
            )
        row.status = "rejected"
    else:  # revoked
        if row.status != "approved":
            raise AppError(
                code=ErrorCode.JOB_CONFLICT,
                message=f"only an approved pilot admission can be revoked; it is {row.status}",
                status=409,
            )
        row.status = "revoked"
    row.decided_by = _actor_uuid(actor)
    row.decided_at = datetime.now(tz=UTC)
    row.decision_note = payload.note
    session.flush()
    record_audit(
        session,
        actor_id=actor.id,
        action="pilot.admission_decided",
        entity_type="pilot_admission",
        entity_id=str(row.id),
        before=before,
        after={
            "status": row.status,
            "decision_note": row.decision_note,
            "dataset_slug": row.dataset_slug,
            "version_label": row.version_label,
            "licence_code": row.licence_code,
            "expected_sha256": row.expected_sha256,
        },
        ip=ip,
    )
    return _pilot_out(row)


__all__ = [
    "TEMPORAL_OPERATIONS",
    "cancel_job",
    "create_job",
    "create_pilot_admission",
    "decide_pilot_admission",
    "derived_summary",
    "get_job",
    "job_result",
    "list_jobs",
    "list_pilot_admissions",
    "list_pilot_candidates",
    "pilot_candidate_readiness",
    "register_pilot_candidate",
    "request_admission_from_candidate",
    "list_temporal_datasets",
    "observations_on_date",
    "operations_catalogue",
    "serialize_job",
    "temporal_dataset_detail",
]
