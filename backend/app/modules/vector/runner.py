"""Execute one vector-processing job in PostGIS.

The order of work is the raster runner's order, because the guarantees are the
same:

1. Check the staged source and the immutable source asset.
2. Run the operation in the database, in bounded batches.
3. Write an artifact to a temporary file, never to its final key.
4. Store the complete file under `derived/`, read it back, and check what it
   contains.
5. Register the product and finish the job in one transaction.

A failed or cancelled job leaves no product. A retry reuses the deterministic
key, and `derived_product.job_id` is unique, so a retry cannot register twice.
"""

from __future__ import annotations

import platform
import time
import tracemalloc
import uuid
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.catalog.models import Asset
from app.modules.processing.models import DerivedProduct, Job, JobRun
from app.modules.storage.base import StorageBackend, StorageError
from app.modules.vector.measurement import (
    geometry_column_sql,
    measurement_plan,
    measurement_sql,
)
from app.modules.vector.models import VectorSource
from app.modules.vector.operations import (
    VectorError,
    geometry_sql,
    get_operation,
    overlay_required,
    validate_parameters,
)
from app.modules.vector.products import (
    GEOJSON,
    VectorJobCancelled,
    inspect_artifact,
    write_geojson,
)

TERRAMAP_VERSION = "0.1.0"
OVERLAY = "ST_GeomFromText(:overlay, :srid)"


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _software_versions() -> dict[str, Any]:
    from app.modules.processing.runner import TERRAMAP_VERSION as version

    return {
        "terramap": version,
        "python": platform.python_version(),
        "backend": "postgis",
    }


def _set_progress(
    session: Session, job_id: uuid.UUID, progress: int, *, lock_seconds: int
) -> bool:
    session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status.in_(("running", "cancelling")))
        .values(
            progress=max(0, min(100, int(progress))),
            lock_expires_at=_now() + timedelta(seconds=lock_seconds),
        )
    )
    session.commit()
    status = session.execute(select(Job.status).where(Job.id == job_id)).scalar_one_or_none()
    return status == "running"


def _record_failure(
    session: Session,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID | None,
    code: str,
    detail: str,
    metrics: dict[str, Any],
    retry: bool,
) -> str:
    row = session.execute(
        select(Job.attempts, Job.max_attempts).where(Job.id == job_id)
    ).one_or_none()
    if row is None:
        return "failed"
    attempts, max_attempts = row
    will_retry = retry and int(attempts) < int(max_attempts)
    values: dict[str, Any] = {
        "error_code": code,
        "error_detail": detail[:2000],
        "locked_by": None,
        "lock_expires_at": None,
    }
    values.update(
        {"status": "queued", "progress": 0}
        if will_retry
        else {"status": "failed", "finished_at": _now()}
    )
    session.execute(update(Job).where(Job.id == job_id).values(**values))
    if run_id is not None:
        session.execute(
            update(JobRun)
            .where(JobRun.id == run_id)
            .values(
                finished_at=_now(),
                error_code=code,
                error_detail=detail[:2000],
                metrics=metrics,
            )
        )
    session.commit()
    return "queued" if will_retry else "failed"


def _record_cancelled(session: Session, *, job_id: uuid.UUID, run_id: uuid.UUID | None) -> None:
    session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status.in_(("running", "cancelling")))
        .values(
            status="cancelled",
            finished_at=_now(),
            locked_by=None,
            lock_expires_at=None,
            progress=0,
        )
    )
    if run_id is not None:
        session.execute(
            update(JobRun).where(JobRun.id == run_id).values(finished_at=_now())
        )
    session.commit()


def _delete_if_present(storage: StorageBackend, key: str) -> None:
    try:
        if storage.head(key) is not None:
            storage.delete(key)
    except Exception:
        # Cleanup never hides the original failure and never touches bronze.
        pass


def _overlay_wkt(parameters: dict[str, Any]) -> str | None:
    overlay = parameters.get("overlay")
    if overlay is None:
        return None
    from shapely import to_wkt
    from shapely.geometry import shape

    return to_wkt(shape(overlay))


def _query_params(
    source: VectorSource, parameters: dict[str, Any]
) -> tuple[dict[str, Any], str | None]:
    params: dict[str, Any] = {"source_id": str(source.id), "srid": source.crs_srid}
    for key in ("distance", "segments", "tolerance"):
        if parameters.get(key) is not None:
            params[key] = parameters[key]
    wkt = _overlay_wkt(parameters)
    if wkt is not None:
        params["overlay"] = wkt
    return params, wkt


def _spatial_batch(
    session: Session,
    *,
    source: VectorSource,
    operation: str,
    parameters: dict[str, Any],
    batch_size: int,
    offset: int,
) -> list[dict[str, Any]]:
    params, wkt = _query_params(source, parameters)
    expression = geometry_sql(operation, parameters)
    extra = ""
    # Only a selection may drop features that miss the overlay. A difference or
    # symmetric difference leaves a non-intersecting feature unchanged, so
    # filtering it out would change the declared result.
    if wkt is not None and operation in ("intersection", "clip"):
        extra = f" AND ST_Intersects(geom, {OVERLAY})"
    sql = f"""
        SELECT feature_ref, properties,
               CASE WHEN ST_IsEmpty({expression}) THEN NULL
                    ELSE ST_AsGeoJSON({expression}, 9) END AS geometry
        FROM vector_source_feature
        WHERE source_id = :source_id{extra}
        ORDER BY id
        LIMIT :limit OFFSET :offset
    """
    rows = session.execute(
        text(sql),
        {**params, "limit": batch_size, "offset": offset},
    ).all()
    return [
        {
            "feature_ref": row[0],
            "properties": row[1],
            "geometry": json.loads(row[2]) if row[2] is not None else None,
        }
        for row in rows
    ]


def _union_batch(
    session: Session, *, source: VectorSource, parameters: dict[str, Any]
) -> list[dict[str, Any]]:
    params, _wkt = _query_params(source, parameters)
    where = "source_id = :source_id"
    if parameters.get("overlay") is not None:
        where += f" AND ST_Intersects(geom, {OVERLAY})"
    row = session.execute(
        text(
            f"SELECT ST_AsGeoJSON(ST_Union(geom), 9) FROM vector_source_feature "  # noqa: S608
            f"WHERE {where}"
        ),
        params,
    ).one()
    if row[0] is None:
        return []
    return [{"feature_ref": "union", "properties": {"feature_count": None},
             "geometry": json.loads(row[0])}]


def _refuse_invalid_geometries(
    session: Session, *, source: VectorSource, operation: str
) -> None:
    """Enforce the declared invalid-input refusal for measuring operations.

    PostGIS area, length and distance happily return a number for a bow-tie or
    overlapping ring. Mission 018 found that the declared `VECTOR_GEOMETRY_INVALID`
    refusal was never enforced for these operations or for simplify.
    """
    invalid = int(
        session.scalar(
            text(
                "SELECT count(*) FROM vector_source_feature "
                "WHERE source_id = :source_id AND NOT ST_IsValid(geom)"
            ),
            {"source_id": str(source.id)},
        )
        or 0
    )
    if invalid:
        raise VectorError(
            "VECTOR_GEOMETRY_INVALID",
            f"{operation} refuses invalid input geometry; run repair_geometry first",
            {"invalid_count": invalid},
        )


def _measure(
    session: Session,
    *,
    source: VectorSource,
    operation: str,
    parameters: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    if operation in ("area", "length", "distance"):
        _refuse_invalid_geometries(session, source=source, operation=operation)
    plan = measurement_plan(
        source.crs_srid, require_projected=operation in ("buffer", "simplify")
    )
    params, _wkt = _query_params(source, parameters)

    if operation == "count_within":
        if parameters.get("overlay") is None:
            raise VectorError(
                "VECTOR_PARAMETER_INVALID", "count_within needs an overlay"
            )
        total = int(
            session.scalar(
                text(
                    f"SELECT count(*) FROM vector_source_feature WHERE source_id = :source_id "  # noqa: S608
                    f"AND ST_Within(geom, {OVERLAY})"
                ),
                params,
            )
            or 0
        )
        return {
            "operation": operation,
            "measurement": plan.describe(),
            "count": total,
        }

    if operation == "distance":
        if parameters.get("overlay") is None:
            raise VectorError("VECTOR_PARAMETER_INVALID", "distance needs an overlay")
        value = (
            f"ST_Distance({geometry_column_sql(plan)}, {OVERLAY})"
            if plan.mode == "planar"
            else f"ST_Distance({geometry_column_sql(plan)}, ({OVERLAY})::geography)"
        )
    else:
        value = measurement_sql(operation, plan)

    aggregate = session.execute(
        text(
            f"SELECT count(*), coalesce(sum({value}), 0), min({value}), "  # noqa: S608
            f"max({value}), avg({value}) FROM vector_source_feature "
            f"WHERE source_id = :source_id"
        ),
        params,
    ).one()
    limit = min(
        int(parameters.get("feature_limit", 100)), settings.vector_query_max_features
    )
    rows = session.execute(
        text(
            f"SELECT feature_ref, {value} FROM vector_source_feature "  # noqa: S608
            f"WHERE source_id = :source_id ORDER BY id LIMIT :limit"
        ),
        {**params, "limit": limit},
    ).all()
    return {
        "operation": operation,
        "measurement": plan.describe(),
        "feature_count": int(aggregate[0]),
        "total": float(aggregate[1] or 0.0),
        "minimum": float(aggregate[2]) if aggregate[2] is not None else None,
        "maximum": float(aggregate[3]) if aggregate[3] is not None else None,
        "mean": float(aggregate[4]) if aggregate[4] is not None else None,
        "features": [
            {"feature_ref": row[0], "value": float(row[1]) if row[1] is not None else None}
            for row in rows
        ],
        "note": plan.note,
    }


def _repair_metadata(session: Session, source: VectorSource) -> dict[str, Any]:
    row = session.execute(
        text(
            """
            SELECT count(*) FILTER (WHERE NOT ST_IsValid(geom)),
                   count(*) FILTER (WHERE GeometryType(geom) <> GeometryType(ST_MakeValid(geom))),
                   postgis_lib_version()
            FROM vector_source_feature WHERE source_id = :id
            """
        ),
        {"id": str(source.id)},
    ).one()
    return {
        "algorithm": "ST_MakeValid",
        "algorithm_version": row[2],
        "invalid_before": int(row[0]),
        "type_changes": int(row[1]),
        "note": (
            "a repaired geometry is not automatically scientifically equivalent "
            "to its source; the source asset and its checksum are unchanged"
        ),
    }


def _register_product(
    session: Session,
    *,
    job: Job,
    source: VectorSource,
    storage_key: str,
    metadata: Any,
    summary: Any,
    validation: dict[str, Any],
    parameters: dict[str, Any],
    result: dict[str, Any],
    run_id: uuid.UUID | None,
    metrics: dict[str, Any],
) -> None:
    product = DerivedProduct(
        job_id=job.id,
        source_asset_id=source.asset_id,
        operation=job.operation or "",
        operation_version=get_operation(job.operation or "").version,
        parameters=parameters,
        backend="postgis",
        software_versions=_software_versions(),
        storage_key=storage_key,
        format=GEOJSON,
        sha256=metadata.sha256,
        size_bytes=metadata.size,
        kind="vector",
        feature_count=summary.feature_count,
        geometry_types=summary.geometry_types,
        attribute_schema=summary.attribute_schema,
        source_layer=source.layer_name,
        crs_srid=source.crs_srid,
        validation=validation,
        status="draft",
        created_by=job.requested_by,
    )
    session.add(product)
    session.flush()
    session.execute(
        text(
            "INSERT INTO lineage (child_type, child_id, parent_type, parent_id, relation,"
            " job_run_id, transform_note) VALUES ('derived_product', :child, 'asset',"
            " :parent, 'derived_from', :run, :note)"
        ),
        {
            "child": product.id,
            "parent": source.asset_id,
            "run": run_id,
            "note": f"{job.operation} {get_operation(job.operation or '').version} in PostGIS",
        },
    )
    outcome = session.execute(
        update(Job)
        .where(Job.id == job.id, Job.status == "running")
        .values(
            status="succeeded",
            progress=100,
            finished_at=_now(),
            result=result,
            locked_by=None,
            lock_expires_at=None,
            error_code=None,
            error_detail=None,
        )
    )
    if outcome.rowcount != 1:
        session.rollback()
        raise VectorJobCancelled
    if run_id is not None:
        session.execute(
            update(JobRun).where(JobRun.id == run_id).values(finished_at=_now(), metrics=metrics)
        )
    session.commit()


def execute_vector_job(
    session: Session,
    job_id: uuid.UUID,
    *,
    storage: StorageBackend,
    settings: Settings,
    worker_id: str,
) -> str:
    """Run one attempt of a claimed vector job. Returns the resulting status."""
    job = session.get(Job, job_id)
    if job is None:
        raise VectorError("VECTOR_JOB_NOT_FOUND", "the job does not exist")
    if job.status in ("succeeded", "failed", "cancelled"):
        return job.status
    existing = session.execute(
        select(DerivedProduct.id).where(DerivedProduct.job_id == job.id)
    ).first()
    if existing is not None:
        session.execute(
            update(Job)
            .where(Job.id == job.id, Job.status.in_(("running", "cancelling")))
            .values(
                status="succeeded",
                progress=100,
                finished_at=_now(),
                locked_by=None,
                lock_expires_at=None,
            )
        )
        session.commit()
        return "succeeded"
    if job.operation is None or job.vector_source_id is None:
        return _record_failure(
            session,
            job_id=job.id,
            run_id=None,
            code="VECTOR_JOB_INVALID",
            detail="a vector job needs an operation and a staged source",
            metrics={},
            retry=False,
        )
    source = session.get(VectorSource, job.vector_source_id)
    if source is None:
        return _record_failure(
            session,
            job_id=job.id,
            run_id=None,
            code="VECTOR_SOURCE_MISSING",
            detail="the staged vector source no longer exists",
            metrics={},
            retry=False,
        )
    asset = session.get(Asset, source.asset_id)
    if asset is None or asset.sha256 != source.source_sha256:
        return _record_failure(
            session,
            job_id=job.id,
            run_id=None,
            code="VECTOR_SOURCE_CHANGED",
            detail=(
                "the source asset bytes no longer match the staged checksum; "
                "staging never reuses a representation of different bytes"
            ),
            metrics={},
            retry=False,
        )
    try:
        spec = get_operation(job.operation)
        parameters = validate_parameters(job.operation, job.params or {})
        if spec.output_kind == "features" and overlay_required(job.operation):
            if parameters.get("overlay") is None:
                raise VectorError("VECTOR_PARAMETER_INVALID", "an overlay is required")
        if job.operation in ("buffer", "simplify"):
            measurement_plan(source.crs_srid, require_projected=True)
        if job.operation == "buffer_geodesic" and measurement_plan(
            source.crs_srid
        ).mode != "geodesic":
            raise VectorError(
                "VECTOR_MEASUREMENT_MODE_UNSUPPORTED",
                "a geodesic buffer needs EPSG:4326",
                {"srid": source.crs_srid},
            )
    except VectorError as error:
        return _record_failure(
            session,
            job_id=job.id,
            run_id=None,
            code=error.code,
            detail=error.message,
            metrics={},
            retry=False,
        )

    run = session.execute(
        select(JobRun)
        .where(JobRun.job_id == job.id, JobRun.attempt == job.attempts)
        .limit(1)
    ).scalar_one_or_none()
    run_id = run.id if run else None
    started = time.perf_counter()
    tracemalloc.start()
    key = f"derived/{job.id}/{job.operation}.geojson"
    temporary: Path | None = None
    published = False
    metrics: dict[str, Any] = {}
    try:
        def progress(percent: int) -> bool:
            return _set_progress(
                session,
                job.id,
                percent,
                lock_seconds=settings.processing_lock_timeout_seconds,
            )

        if spec.output_kind == "result":
            result_payload = _measure(
                session,
                source=source,
                operation=job.operation,
                parameters=parameters,
                settings=settings,
            )
            result_payload.update(
                {
                    "source_id": str(source.id),
                    "source_sha256": source.source_sha256,
                    "operation_version": spec.version,
                    "crs": f"EPSG:{source.crs_srid}",
                }
            )
            metrics = {
                "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
                "peak_memory_bytes": tracemalloc.get_traced_memory()[1],
                "backend": "postgis",
            }
            outcome = session.execute(
                update(Job)
                .where(Job.id == job.id, Job.status == "running")
                .values(
                    status="succeeded",
                    progress=100,
                    finished_at=_now(),
                    result=result_payload,
                    locked_by=None,
                    lock_expires_at=None,
                )
            )
            if outcome.rowcount != 1:
                session.rollback()
                raise VectorJobCancelled
            if run_id is not None:
                session.execute(
                    update(JobRun)
                    .where(JobRun.id == run_id)
                    .values(finished_at=_now(), metrics=metrics)
                )
            session.commit()
            return "succeeded"

        repair = _repair_metadata(session, source) if job.operation == "repair_geometry" else None
        if job.operation == "simplify":
            _refuse_invalid_geometries(session, source=source, operation="simplify")

        def batches(limit: int, offset: int) -> list[dict[str, Any]]:
            try:
                if job.operation == "union":
                    return _union_batch(session, source=source, parameters=parameters) if offset == 0 else []
                return _spatial_batch(
                    session,
                    source=source,
                    operation=job.operation,
                    parameters=parameters,
                    batch_size=limit,
                    offset=offset,
                )
            except DBAPIError as error:
                raise VectorError(
                    "VECTOR_GEOMETRY_INVALID",
                    f"the database refused the geometry operation: {type(error).__name__}",
                    {"detail": str(error)[:500]},
                ) from error

        temporary, written, types, dropped = write_geojson(
            srid=source.crs_srid,
            batches=batches,
            batch_size=1024,
            progress=progress,
        )
        with temporary.open("rb") as handle:
            metadata = storage.put(key, handle, content_type="application/geo+json")
        published = True
        payload = storage.read(key)
        summary = inspect_artifact(payload, expected_srid=source.crs_srid)
        validation = {
            "reopened": True,
            "feature_count_match": summary.feature_count == written,
            "geometry_types_match": summary.geometry_types == types,
            "crs_member_present": summary.crs_member is not None,
            "geometry_valid": not summary.invalid_geometries,
            "empty_geometries": summary.empty_geometries,
            "passed": bool(
                summary.feature_count == written
                and summary.geometry_types == types
                and summary.crs_member is not None
                and not summary.invalid_geometries
            ),
        }
        if repair is not None:
            validation["repair"] = {**repair, "invalid_after": len(summary.invalid_geometries)}
            validation["note"] = repair["note"]
            if summary.invalid_geometries:
                validation["passed"] = False
        if not validation["passed"]:
            raise VectorError(
                "VECTOR_OUTPUT_INVALID",
                "the written artifact does not match the operation's declared output",
                validation,
            )
        metrics = {
            "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
            "peak_memory_bytes": tracemalloc.get_traced_memory()[1],
            "bytes_written": metadata.size,
            "feature_count": summary.feature_count,
            "backend": "postgis",
        }
        result = {
            "operation": spec.name,
            "operation_version": spec.version,
            "source_id": str(source.id),
            "source_layer": source.layer_name,
            "crs": f"EPSG:{source.crs_srid}",
            "features_in": source.feature_count,
            "features_out": summary.feature_count,
            "dropped_empty": dropped,
            "geometry_types": summary.geometry_types,
            "output": {
                "format": GEOJSON,
                "sha256": metadata.sha256,
                "size_bytes": metadata.size,
                "feature_count": summary.feature_count,
                "crs": f"EPSG:{source.crs_srid}",
            },
            "validation": validation,
        }
        _register_product(
            session,
            job=job,
            source=source,
            storage_key=key,
            metadata=metadata,
            summary=summary,
            validation=validation,
            parameters=parameters,
            result=result,
            run_id=run_id,
            metrics=metrics,
        )
        return "succeeded"
    except VectorJobCancelled:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        if published:
            _delete_if_present(storage, key)
        _record_cancelled(session, job_id=job.id, run_id=run_id)
        return "cancelled"
    except VectorError as error:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        if published:
            _delete_if_present(storage, key)
        return _record_failure(
            session,
            job_id=job.id,
            run_id=run_id,
            code=error.code,
            detail=error.message,
            metrics={
                **metrics,
                "peak_memory_bytes": tracemalloc.get_traced_memory()[1],
            },
            retry=False,
        )
    except StorageError as error:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        if published:
            _delete_if_present(storage, key)
        return _record_failure(
            session,
            job_id=job.id,
            run_id=run_id,
            code="STORAGE_ERROR",
            detail=str(error),
            metrics={},
            retry=True,
        )
    except Exception as error:  # noqa: BLE001 - the worker must record, not crash
        session.rollback()
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        if published:
            _delete_if_present(storage, key)
        return _record_failure(
            session,
            job_id=job.id,
            run_id=run_id,
            code="VECTOR_INTERNAL_ERROR",
            detail=f"{type(error).__name__}: {error}",
            metrics={},
            retry=True,
        )
    finally:
        tracemalloc.stop()


__all__ = ["execute_vector_job"]
