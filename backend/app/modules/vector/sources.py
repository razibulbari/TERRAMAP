"""Staging of a raw vector asset into PostGIS (Mission 015, Workstreams A and H).

Staging is the normalisation step. It reads the immutable raw asset, checks the
layer selection and the CRS, and writes a separate derived representation:

- one `vector_source` row per (asset, layer);
- one `vector_source_feature` row per feature, in the source CRS.

Nothing is transformed, repaired or guessed here. A source with no declared,
identifiable CRS is refused. A GeoPackage with several layers must name the
layer. Original bytes and bronze objects are never written.

Features are inserted in batches through one JSON payload, so 100 000 features
do not become 100 000 round trips and the Python side never holds a second copy
of the whole document.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import tempfile
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode, NotFoundError, ValidationError
from app.modules.audit.service import record_audit
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
from app.modules.iam.policy import Actor, DataAction, resolve_data_permission, require, ApiAction
from app.modules.ingestion.vector import (
    Feature,
    read_geojson,
    read_geopackage,
    read_vector,
)
from app.modules.reference.models import LicensePermission
from app.modules.storage.base import StorageBackend, StorageError
from app.modules.storage.factory import get_storage
from app.modules.vector.models import VectorSource, VectorSourceFeature
from app.modules.vector.operations import VectorError

VECTOR_FORMATS = ("GEOJSON", "GEOPACKAGE")
MAX_FEATURE_REF = 120
MAX_ATTRIBUTE_COLUMNS = 200


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _analysis_allowed(session: Session, version: DatasetVersion) -> bool:
    overrides = {
        row.action: row.allowed
        for row in session.scalars(
            select(VersionPermission).where(
                VersionPermission.dataset_version_id == version.id
            )
        ).all()
    }
    defaults: dict[str, bool] = {}
    dataset = session.get(Dataset, version.dataset_id)
    if dataset is not None and dataset.license_id is not None:
        defaults = {
            row.action: row.allowed
            for row in session.scalars(
                select(LicensePermission).where(
                    LicensePermission.license_id == dataset.license_id
                )
            ).all()
        }
    return resolve_data_permission(
        DataAction.INTERNAL_ANALYSIS,
        version_overrides=overrides,
        licence_defaults=defaults,
    ).allowed


def analysis_allowed(session: Session, version: DatasetVersion) -> bool:
    """The effective `internal_analysis` decision for one version."""
    return _analysis_allowed(session, version)


def _read_asset(
    storage: StorageBackend, asset: Asset, layer: str | None, document_format: str
):
    payload = storage.read(asset.storage_key)
    if document_format == "GEOJSON":
        return read_geojson(payload)
    # The GeoPackage reader reads sqlite from a path; the bytes are written to a
    # temporary file outside the project and removed immediately.
    handle = tempfile.NamedTemporaryFile(prefix="terramap-vector-", suffix=".gpkg", delete=False)
    try:
        handle.write(payload)
        handle.flush()
        path = Path(handle.name)
        return read_geopackage(path, layer=layer)
    finally:
        handle.close()
        Path(handle.name).unlink(missing_ok=True)


def _property_schema(features: list[Feature]) -> list[dict[str, Any]]:
    """Attribute names with the JSON value types seen, in sorted order."""
    types: dict[str, set[str]] = {}
    counts: dict[str, int] = {}
    for feature in features:
        for key, value in feature.properties.items():
            if len(types) >= MAX_ATTRIBUTE_COLUMNS and key not in types:
                continue
            bucket = types.setdefault(key, set())
            counts[key] = counts.get(key, 0) + 1
            if value is None:
                bucket.add("null")
            elif isinstance(value, bool):
                bucket.add("boolean")
            elif isinstance(value, (int, float)):
                bucket.add("number")
            elif isinstance(value, str):
                bucket.add("string")
            else:
                bucket.add("other")
    return [
        {
            "name": name,
            "seen": counts[name],
            "types": sorted(item for item in types[name] if item != "null")
            or ["null"],
        }
        for name in sorted(types)
    ]


def _staged_features(features: list[Feature]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Encode the features that can be stored, with stable references."""
    from shapely import to_wkb

    staged: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    missing = 0
    empty = 0
    for feature in features:
        geometry = feature.geometry
        if geometry is None:
            missing += 1
            continue
        if geometry.is_empty:
            empty += 1
            continue
        ref = feature.source_fid or f"f{feature.index}"
        ref = ref[:MAX_FEATURE_REF]
        if ref in seen:
            seen[ref] += 1
            ref = f"{ref}#{feature.index}"[:MAX_FEATURE_REF]
        else:
            seen[ref] = 1
        staged.append(
            {
                "feature_ref": ref,
                "wkb_hex": to_wkb(geometry, hex=True),
                "properties": feature.properties,
            }
        )
    return staged, {"missing_geometry": missing, "empty_geometry": empty}


def _insert_batch(
    session: Session, *, source_id: uuid.UUID, srid: int, batch: list[dict[str, Any]]
) -> None:
    import json

    payload = [
        {
            "feature_ref": item["feature_ref"],
            "wkb_hex": item["wkb_hex"],
            "properties": json.dumps(item["properties"], default=str),
        }
        for item in batch
    ]
    session.execute(
        text(
            """
            INSERT INTO vector_source_feature (source_id, feature_ref, geom, properties)
            SELECT :source_id, item->>'feature_ref',
                   ST_Force2D(ST_SetSRID(
                       ST_GeomFromWKB(decode(item->>'wkb_hex', 'hex')), :srid)),
                   (item->>'properties')::jsonb
            FROM jsonb_array_elements(CAST(:payload AS jsonb)) AS item
            """
        ),
        {"source_id": str(source_id), "srid": srid, "payload": json.dumps(payload)},
    )


def _existing(session: Session, asset_id: uuid.UUID, layer: str | None) -> VectorSource | None:
    query = select(VectorSource).where(VectorSource.asset_id == asset_id)
    if layer is None:
        query = query.where(VectorSource.layer_name.is_(None))
    else:
        query = query.where(VectorSource.layer_name == layer)
    return session.scalars(query).first()


def stage_source(
    session: Session,
    *,
    asset_id: uuid.UUID,
    actor: Actor,
    layer: str | None = None,
    ip: str | None = None,
    storage: StorageBackend | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Stage one layer of a raw vector asset. Re-staging the same bytes is idempotent."""
    require(actor, ApiAction.ANALYSIS_RUN)
    settings = settings or get_settings()
    asset = session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    if asset.role != "raw":
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="only a raw source asset can be staged for vector processing",
            status=422,
        )
    document_format = str(asset.format).upper()
    if document_format not in VECTOR_FORMATS:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message=f"vector processing does not read {asset.format} assets",
            status=422,
        )
    version = session.get(DatasetVersion, asset.dataset_version_id)
    if version is None:
        raise NotFoundError("asset version not found")
    if not _analysis_allowed(session, version):
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message="the licence for this version does not allow internal analysis",
            status=403,
        )

    existing = _existing(session, asset.id, layer)
    if existing is not None:
        if existing.source_sha256 != asset.sha256:
            raise AppError(
                code=ErrorCode.JOB_CONFLICT,
                message=(
                    "a source was staged from different bytes; re-staging would replace "
                    "a derived representation that products already reference"
                ),
                status=409,
            )
        return describe_source(session, existing)

    backend = storage or get_storage()
    try:
        document = _read_asset(backend, asset, layer, document_format)
    except StorageError as error:
        raise AppError(
            code=ErrorCode.STORAGE_ERROR,
            message=f"the source object could not be read: {error}",
            status=502,
        ) from error
    except ValidationError:
        raise
    except VectorError:
        raise
    except Exception as error:  # noqa: BLE001 - a malformed file is a data verdict
        raise ValidationError(
            f"the vector source could not be read: {type(error).__name__}",
            [{"field": "file", "message": str(error)}],
        ) from error

    crs = document.crs_info
    if not crs.identified or crs.srid is None:
        raise AppError(
            code=ErrorCode.CRS_UNKNOWN,
            message=(
                "the source declares no identifiable CRS; staging never assumes WGS 84"
                + (f" ({document.note})" if document.note else "")
            ),
            status=422,
        )

    from app.modules.ingestion.vector import validate_vector

    validation = validate_vector(document)
    staged, counts = _staged_features(document.features)
    if not staged:
        raise ValidationError(
            "the source has no feature with a non-empty geometry",
            [{"field": "file", "message": "no storable feature"}],
        )

    source = VectorSource(
        asset_id=asset.id,
        layer_name=document.layer_name,
        format=document.format,
        crs_srid=int(crs.srid),
        source_sha256=asset.sha256,
        feature_count=len(staged),
        geometry_types=validation.geometry_types,
        attribute_schema=_property_schema(document.features),
        dimensions=validation.dimensions,
        validation={
            "staged_at": _now().isoformat(),
            "checks": validation.checks.describe(),
            "summary": validation.checks.summary(),
            "staging": counts,
            "layer": document.layer_name,
            "available_layers": document.available_layers,
            "declared_crs": document.declared_crs,
        },
        created_by=uuid.UUID(actor.id) if _is_uuid(actor.id) else None,
    )
    session.add(source)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raced = _existing(session, asset_id, layer)
        if raced is None:  # pragma: no cover - the unique index guarantees one
            raise
        return describe_source(session, raced)

    batch_size = max(1, settings.vector_staging_batch_size)
    for start in range(0, len(staged), batch_size):
        _insert_batch(
            session,
            source_id=source.id,
            srid=int(crs.srid),
            batch=staged[start : start + batch_size],
        )

    # Refresh planner statistics for the staging table after a bulk insert.
    # Mission 015's 100 000-feature join timed out because the planner had no
    # statistics for these rows and chose a plan that examined far more pairs
    # than needed. ANALYZE is cheap next to the insert and makes the join plans
    # stable; the evidence is in docs/quality/mission-016-plans.json.
    session.execute(text("ANALYZE vector_source_feature"))

    record_audit(
        session,
        actor_id=actor.id,
        action="vector.source_staged",
        entity_type="vector_source",
        entity_id=str(source.id),
        before=None,
        after={
            "asset_id": str(asset.id),
            "layer": document.layer_name,
            "format": document.format,
            "crs": f"EPSG:{crs.srid}",
            "feature_count": len(staged),
            "source_sha256": asset.sha256,
            "missing_geometry": counts["missing_geometry"],
            "empty_geometry": counts["empty_geometry"],
        },
        ip=ip,
    )
    session.flush()
    return describe_source(session, source)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except (ValueError, AttributeError):
        return False
    return True


def describe_source(session: Session, source: VectorSource) -> dict[str, Any]:
    spatial_index = bool(
        session.scalar(
            text(
                """
                SELECT 1 FROM pg_index i
                JOIN pg_class t ON t.oid = i.indrelid
                JOIN pg_class x ON x.oid = i.indexrelid
                JOIN pg_am am ON am.oid = x.relam
                WHERE t.relname = 'vector_source_feature' AND am.amname = 'gist'
                LIMIT 1
                """
            )
        )
    )
    return {
        "id": str(source.id),
        "asset_id": str(source.asset_id),
        "layer": source.layer_name,
        "format": source.format,
        "crs": f"EPSG:{source.crs_srid}",
        "crs_srid": source.crs_srid,
        "feature_count": source.feature_count,
        "geometry_types": source.geometry_types,
        "attribute_schema": source.attribute_schema,
        "dimensions": source.dimensions,
        "source_sha256": source.source_sha256,
        "spatial_index": spatial_index,
        "created_at": source.created_at,
        "validation": source.validation,
    }


def get_source(session: Session, source_id: uuid.UUID) -> VectorSource:
    source = session.get(VectorSource, source_id)
    if source is None:
        raise NotFoundError("vector source not found")
    return source


def list_sources(session: Session, *, limit: int = 50) -> list[VectorSource]:
    return list(
        session.scalars(
            select(VectorSource).order_by(VectorSource.created_at.desc()).limit(limit)
        ).all()
    )


def _source_version(
    session: Session, source: VectorSource
) -> DatasetVersion | None:
    asset = session.get(Asset, source.asset_id)
    if asset is None:
        return None
    return session.get(DatasetVersion, asset.dataset_version_id)


def visible_sources(
    session: Session, *, actor: Actor, limit: int = 50
) -> list[VectorSource]:
    """Staged sources the actor may read: `analysis:run` and internal analysis.

    A source whose licence forbids internal analysis is left out of the list.
    The list itself carries no counts or profiles for a denied source.
    """
    require(actor, ApiAction.ANALYSIS_RUN)
    visible: list[VectorSource] = []
    for source in list_sources(session, limit=limit):
        version = _source_version(session, source)
        if version is not None and _analysis_allowed(session, version):
            visible.append(source)
    return visible


def readable_source(
    session: Session, *, actor: Actor, source_id: uuid.UUID
) -> VectorSource:
    """One source, or not-found when the licence forbids internal analysis.

    The not-found answer is deliberate: a denied caller learns nothing about
    whether the source exists.
    """
    require(actor, ApiAction.ANALYSIS_RUN)
    source = get_source(session, source_id)
    version = _source_version(session, source)
    if version is None or not _analysis_allowed(session, version):
        raise NotFoundError("vector source not found")
    return source


def feature_count(session: Session, source_id: uuid.UUID) -> int:
    return int(
        session.scalar(
            text("SELECT count(*) FROM vector_source_feature WHERE source_id = :id"),
            {"id": str(source_id)},
        )
        or 0
    )


__all__ = [
    "VECTOR_FORMATS",
    "analysis_allowed",
    "describe_source",
    "readable_source",
    "visible_sources",
    "feature_count",
    "get_source",
    "list_sources",
    "stage_source",
]
