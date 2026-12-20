"""Execute reproducible temporal analysis jobs.

Every input is opened read-only and verified against the SHA-256 recorded when
the job was created. Writes go to a temporary file and then to `derived/`.
The source bytes are never modified. A successful job leaves a draft derived
product with full provenance; it never publishes anything.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import tempfile
import time
import tracemalloc
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.catalog.models import Asset, RasterProfile
from app.modules.ingestion.pixels import open_raster_stream
from app.modules.ingestion.raster_ops import band_statistics
from app.modules.processing.interface import ProcessingInput, open_processing_input
from app.modules.processing.models import DerivedProduct, Job, JobRun
from app.modules.processing.operations import ProcessingError
from app.modules.processing.runner import OutputRaster, _validate_output
from app.modules.processing.window import MergedBandStatistics
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter
from app.modules.storage.base import StorageBackend, StorageError
from app.modules.temporal.analysis import (
    CategoricalAccumulator,
    RasterMeta,
    TEMPORAL_ALGORITHM_VERSION,
    TemporalAnalysisError,
    check_raster_compatibility,
    class_summary,
    difference_window,
    geodesic_row_areas,
    linear_trend,
    normalise_class_schema,
    pixel_area_provider,
    reconcile_areas,
    valid_mask,
)
from app.modules.temporal.analysis import class_index_lookup

TERRAMAP_VERSION = "0.1.0"
OUTPUT_STRIP_ROWS = 64


def _now() -> datetime:
    return datetime.now(tz=UTC)


class _TempOutput:
    def __init__(self) -> None:
        handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed in finish
            prefix="terramap-temporal-", suffix=".tif", delete=False
        )
        self.path = Path(handle.name)
        self._handle = handle

    def finish(self) -> Path:
        self._handle.flush()
        self._handle.close()
        return self.path

    def discard(self) -> None:
        try:
            self._handle.close()
        except Exception:
            pass
        self.path.unlink(missing_ok=True)


def _software_versions() -> dict[str, Any]:
    return {
        "terramap": TERRAMAP_VERSION,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "backend": "numpy",
        "algorithm": TEMPORAL_ALGORITHM_VERSION,
    }


def _json_safe(value: Any) -> Any:
    """Convert numpy scalars and non-finite floats to strict JSON-safe values."""
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        if math.isnan(number):
            return "NaN"
        if math.isinf(number):
            return "Infinity" if number > 0 else "-Infinity"
        return number
    return value


def _put_json(storage: StorageBackend, key: str, payload: dict[str, Any]) -> Any:
    raw = json.dumps(
        _json_safe(payload), indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    return storage.put(key, raw, content_type="application/json")


def _record_failure(
    session: Session,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID | None,
    code: str,
    detail: str,
    retry: bool,
) -> str:
    job = session.get(Job, job_id)
    if job is None:
        return "failed"
    values: dict[str, Any] = {
        "error_code": code,
        "error_detail": detail[:2000],
        "locked_by": None,
        "lock_expires_at": None,
    }
    if retry and int(job.attempts) < int(job.max_attempts):
        values.update(status="queued", progress=0)
    else:
        values.update(status="failed", finished_at=_now())
    session.execute(update(Job).where(Job.id == job_id).values(**values))
    if run_id is not None:
        session.execute(
            update(JobRun)
            .where(JobRun.id == run_id)
            .values(finished_at=_now(), error_code=code, error_detail=detail[:2000])
        )
    session.commit()
    return "queued" if values["status"] == "queued" else "failed"


def _strict_positive_int(value: Any, name: str, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise TemporalAnalysisError(
            "TEMPORAL_INPUT_INVALID", f"{name} must be a positive integer"
        )
    return value


def _strip_rows(width: int, budget_bytes: int, working_copies: int = 3, itemsize: int = 8) -> int:
    """Rows that fit one window plus working copies inside the memory budget."""
    per_row = max(1, width * itemsize * max(2, working_copies))
    rows = max(1, min(512, budget_bytes // per_row))
    if rows * per_row > budget_bytes:
        raise TemporalAnalysisError(
            "TEMPORAL_RESULT_LIMIT",
            "one raster row plus its working copies exceeds the memory budget; "
            "the raster is too wide for bounded strip processing",
            {"width": width, "budget_bytes": budget_bytes},
        )
    return rows


def _open_input(
    session: Session,
    storage: StorageBackend,
    resolved: dict[str, Any],
) -> tuple[ProcessingInput, RasterMeta, RasterProfile]:
    asset_id = uuid.UUID(str(resolved["asset_id"]))
    asset = session.get(Asset, asset_id)
    if asset is None:
        raise ProcessingError(
            "TEMPORAL_INPUT_MISSING",
            f"input asset {asset_id} no longer exists",
            {"asset_id": str(asset_id)},
        )
    expected = str(resolved.get("sha256") or "")
    if asset.sha256 != expected:
        raise ProcessingError(
            "TEMPORAL_INPUT_CHANGED",
            f"input asset {asset_id} checksum differs from the job record",
            {"asset_id": str(asset_id)},
        )
    profile = session.get(RasterProfile, asset_id)
    if profile is None:
        raise ProcessingError(
            "TEMPORAL_INPUT_INVALID",
            f"input asset {asset_id} has no raster profile",
            {"asset_id": str(asset_id)},
        )
    inp = open_processing_input(
        storage,
        asset_id=str(asset.id),
        storage_key=asset.storage_key,
        crs_srid=int(asset.crs_srid or 0),
        transform=profile.transform,
        nodata=profile.nodata,
    )
    meta = RasterMeta(
        asset_id=str(asset.id),
        version_id=str(resolved["version_id"]),
        crs_srid=int(asset.crs_srid or 0),
        width=inp.width,
        height=inp.height,
        bands=inp.bands,
        dtype=inp.dtype,
        origin=inp.origin,
        pixel_size=inp.pixel_size,
        nodata=inp.nodata,
    )
    return inp, meta, profile


def _read_band(
    inp: ProcessingInput, column: int, row: int, width: int, height: int, band: int
) -> tuple[np.ndarray, float | None]:
    block = inp.read(column, row, width, height, bands=(band,))
    return block.data[:, :, 0], block.nodata


def _record_raster_product(
    session: Session,
    *,
    job: Job,
    run_id: uuid.UUID | None,
    resolved_inputs: list[dict[str, Any]],
    operation: str,
    parameters: dict[str, Any],
    storage_key: str,
    output_meta: Any,
    output: OutputRaster,
    origin: tuple[float, float],
    pixel_size: tuple[float, float],
    validation: dict[str, Any],
    result: dict[str, Any],
    result_key: str,
    result_meta: Any,
    metrics: dict[str, Any],
) -> None:
    safe_result = _json_safe(result)
    product = DerivedProduct(
        job_id=job.id,
        source_asset_id=uuid.UUID(str(resolved_inputs[0]["asset_id"])),
        operation=operation,
        operation_version=TEMPORAL_ALGORITHM_VERSION,
        parameters=_json_safe(
            {
                "parameters": parameters,
                "inputs": resolved_inputs,
                "alignment": result.get("alignment"),
                "resampling": "none",
                "nodata_policy": result.get("nodata_policy"),
            }
        ),
        backend="numpy",
        software_versions=_software_versions(),
        storage_key=storage_key,
        format="GEOTIFF",
        sha256=output_meta.sha256,
        size_bytes=output_meta.size,
        width=output.width,
        height=output.height,
        bands=output.bands,
        dtype=output.dtype,
        kind="raster",
        crs_srid=output.crs_srid,
        nodata=output.nodata,
        origin_x=origin[0],
        origin_y=origin[1],
        pixel_size_x=pixel_size[0],
        pixel_size_y=pixel_size[1],
        compression="NONE",
        result_storage_key=result_key,
        result_sha256=result_meta.sha256,
        result_size_bytes=result_meta.size,
        validation=_json_safe(validation),
        status="draft",
        created_by=job.requested_by,
    )
    session.add(product)
    session.flush()
    _add_lineage(session, product.id, resolved_inputs, run_id, operation)
    _finish_job(session, job, run_id, safe_result, metrics)


def _record_table_product(
    session: Session,
    *,
    job: Job,
    run_id: uuid.UUID | None,
    resolved_inputs: list[dict[str, Any]],
    operation: str,
    parameters: dict[str, Any],
    storage_key: str,
    product_meta: Any,
    crs_srid: int,
    validation: dict[str, Any],
    result: dict[str, Any],
    metrics: dict[str, Any],
) -> None:
    safe_result = _json_safe(result)
    product = DerivedProduct(
        job_id=job.id,
        source_asset_id=uuid.UUID(str(resolved_inputs[0]["asset_id"])),
        operation=operation,
        operation_version=TEMPORAL_ALGORITHM_VERSION,
        parameters=_json_safe(
            {
                "parameters": parameters,
                "inputs": resolved_inputs,
                "alignment": result.get("alignment"),
                "resampling": "none",
                "nodata_policy": result.get("nodata_policy"),
            }
        ),
        backend="numpy",
        software_versions=_software_versions(),
        storage_key=storage_key,
        format="JSON",
        sha256=product_meta.sha256,
        size_bytes=product_meta.size,
        width=None,
        height=None,
        bands=None,
        dtype=None,
        kind="temporal_table",
        crs_srid=crs_srid,
        nodata=None,
        compression="NONE",
        result_storage_key=storage_key,
        result_sha256=product_meta.sha256,
        result_size_bytes=product_meta.size,
        validation=_json_safe(validation),
        status="draft",
        created_by=job.requested_by,
    )
    session.add(product)
    session.flush()
    _add_lineage(session, product.id, resolved_inputs, run_id, operation)
    _finish_job(session, job, run_id, safe_result, metrics)


def _add_lineage(
    session: Session,
    product_id: uuid.UUID,
    resolved_inputs: list[dict[str, Any]],
    run_id: uuid.UUID | None,
    operation: str,
) -> None:
    for item in resolved_inputs:
        note = (
            f"temporal {operation} v{TEMPORAL_ALGORITHM_VERSION}; "
            f"version {item.get('version_label')} observation "
            f"{item.get('observation_start')}..{item.get('observation_end')}; "
            f"sha256 {item.get('sha256')}; no resampling"
        )
        session.execute(
            text(
                "INSERT INTO lineage (child_type, child_id, parent_type, parent_id, relation,"
                " job_run_id, transform_note) VALUES ('derived_product', :child, 'asset',"
                " :parent, 'derived_from', :run, :note)"
            ),
            {
                "child": product_id,
                "parent": uuid.UUID(str(item["asset_id"])),
                "run": run_id,
                "note": note,
            },
        )


def _finish_job(
    session: Session,
    job: Job,
    run_id: uuid.UUID | None,
    result: dict[str, Any],
    metrics: dict[str, Any],
) -> None:
    result = _json_safe(result)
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
        raise ProcessingError("TEMPORAL_JOB_CANCELLED", "the job was cancelled before completion")
    if run_id is not None:
        session.execute(
            update(JobRun).where(JobRun.id == run_id).values(finished_at=_now(), metrics=metrics)
        )
    session.commit()


def _metrics(started: float, windows: int, bytes_read: int, peak_bytes: int, duration_ms: float) -> dict[str, Any]:
    return {
        "duration_ms": round(duration_ms, 3),
        "window_count": windows,
        "bytes_read": bytes_read,
        "peak_memory_bytes": peak_bytes,
        "backend": "numpy",
        "algorithm_version": TEMPORAL_ALGORITHM_VERSION,
    }


def execute_temporal_job(
    session: Session,
    job_id: uuid.UUID,
    *,
    storage: StorageBackend,
    settings: Settings,
    worker_id: str,
) -> str:
    job = session.get(Job, job_id)
    if job is None or job.type != "temporal_process":
        return "failed"
    if job.status in ("succeeded", "failed", "cancelled"):
        return job.status
    existing = session.scalars(select(DerivedProduct).where(DerivedProduct.job_id == job.id)).first()
    if existing is not None:
        session.execute(
            update(Job)
            .where(Job.id == job.id, Job.status.in_(("running", "cancelling")))
            .values(status="succeeded", progress=100, finished_at=_now(), locked_by=None, lock_expires_at=None)
        )
        session.commit()
        return "succeeded"
    run = session.scalars(
        select(JobRun).where(JobRun.job_id == job.id, JobRun.attempt == job.attempts).limit(1)
    ).first()
    run_id = run.id if run else None
    params = job.params or {}
    operation = job.operation or ""
    request_parameters = dict(params.get("parameters") or {})
    resolved_inputs = list(params.get("resolved_inputs") or [])
    if operation not in (
        "continuous_difference",
        "categorical_transition",
        "land_cover_transition",
        "temporal_statistics",
    ) or not resolved_inputs:
        return _record_failure(
            session, job_id=job.id, run_id=run_id,
            code="TEMPORAL_INPUT_INVALID", detail="the temporal job has no valid operation or inputs",
            retry=False,
        )
    if job.backend != "numpy":
        return _record_failure(
            session, job_id=job.id, run_id=run_id,
            code="TEMPORAL_INPUT_INVALID", detail="temporal analysis currently supports the numpy backend only",
            retry=False,
        )
    if operation in ("continuous_difference", "categorical_transition", "land_cover_transition") and len(resolved_inputs) != 2:
        return _record_failure(
            session, job_id=job.id, run_id=run_id,
            code="TEMPORAL_INPUT_INVALID", detail=f"{operation} needs exactly two inputs",
            retry=False,
        )
    if operation == "categorical_transition" or operation == "land_cover_transition":
        if str(request_parameters.get("resampling", "nearest")) != "nearest":
            return _record_failure(
                session, job_id=job.id, run_id=run_id,
                code="TEMPORAL_INPUT_INVALID",
                detail="categorical comparisons require nearest and never resample in this operation",
                retry=False,
            )
    started = time.perf_counter()
    tracemalloc.start()
    opened: list[ProcessingInput] = []
    temporary: _TempOutput | None = None
    published_key: str | None = None
    metrics = {"windows": 0}
    try:
        metas: list[RasterMeta] = []
        for item in resolved_inputs:
            inp, meta, _profile = _open_input(session, storage, item)
            opened.append(inp)
            metas.append(meta)
        budget = int(settings.processing_memory_budget_mb) * 1024 * 1024
        if operation == "temporal_statistics":
            result, common_crs, output_bytes = _run_statistics(
                session, job, request_parameters, resolved_inputs, opened, metas, budget, metrics, settings
            )
            key = f"derived/{job.id}/statistics.json"
            output_meta = storage.put(key, output_bytes, content_type="application/json")
            published_key = key
            try:
                parsed = open_raster_stream
                validation = {
                    "reopened": True,
                    "json_parses": json.loads(output_bytes.decode("utf-8")).get("operation") == operation,
                }
                validation["passed"] = bool(validation["json_parses"])
            except Exception as error:  # pragma: no cover - defensive
                raise ProcessingError("TEMPORAL_OUTPUT_INVALID", str(error)) from error
            result["output"] = {
                "format": "JSON",
                "sha256": output_meta.sha256,
                "size_bytes": output_meta.size,
                "unpublished": True,
            }
            _record_table_product(
                session, job=job, run_id=run_id, resolved_inputs=resolved_inputs,
                operation=operation, parameters=request_parameters, storage_key=key,
                product_meta=output_meta, crs_srid=common_crs, validation=validation,
                result=result,
                metrics=_metrics(
                    started, metrics["windows"], sum(inp.bytes_read for inp in opened),
                    tracemalloc.get_traced_memory()[1], (time.perf_counter() - started) * 1000.0,
                ),
            )
            return "succeeded"
        if operation == "continuous_difference":
            temporary, output_spec, validation_call, result = _run_difference(
                session, job, request_parameters, resolved_inputs, opened, metas, budget, metrics
            )
        else:
            temporary, output_spec, validation_call, result = _run_categorical(
                session, job, operation, request_parameters, resolved_inputs, opened, metas, budget, metrics
            )
        path = temporary.finish()
        key = f"derived/{job.id}/{operation}.tif"
        with path.open("rb") as handle:
            output_meta = storage.put(key, handle, content_type="image/tiff")
        published_key = key
        output = OutputRaster(
            path=path,
            width=output_spec.width,
            height=output_spec.height,
            bands=output_spec.bands,
            dtype=output_spec.dtype,
            nodata=output_spec.nodata,
            crs_srid=output_spec.srid,
        )
        validation = _validate_output(storage, key, expected=output, sample_check=validation_call)
        result["output"] = {
            "format": "GEOTIFF",
            "width": output.width,
            "height": output.height,
            "bands": output.bands,
            "dtype": output.dtype,
            "nodata": output.nodata,
            "sha256": output_meta.sha256,
            "size_bytes": output_meta.size,
            "unpublished": True,
        }
        result_key = f"derived/{job.id}/result.json"
        result["job"] = {
            "id": str(job.id),
            "operation": operation,
            "operation_version": TEMPORAL_ALGORITHM_VERSION,
            "algorithm_version": TEMPORAL_ALGORITHM_VERSION,
            "backend": "numpy",
            "random_seed": None,
        }
        result_meta = _put_json(storage, result_key, result)
        _record_raster_product(
            session, job=job, run_id=run_id, resolved_inputs=resolved_inputs,
            operation=operation, parameters=request_parameters, storage_key=key,
            output_meta=output_meta, output=output, origin=output_spec.origin,
            pixel_size=output_spec.pixel_size, validation=validation, result=result,
            result_key=result_key, result_meta=result_meta,
            metrics=_metrics(
                started, metrics["windows"], sum(inp.bytes_read for inp in opened),
                tracemalloc.get_traced_memory()[1], (time.perf_counter() - started) * 1000.0,
            ),
        )
        return "succeeded"
    except ProcessingError as error:
        if temporary is not None:
            temporary.discard()
        if published_key:
            _cleanup(storage, published_key)
        return _record_failure(
            session, job_id=job.id, run_id=run_id, code=error.code, detail=error.message, retry=False
        )
    except TemporalAnalysisError as error:
        if temporary is not None:
            temporary.discard()
        if published_key:
            _cleanup(storage, published_key)
        return _record_failure(
            session, job_id=job.id, run_id=run_id,
            code=error.code,
            detail=error.message + (" " + json.dumps(error.detail, default=str) if error.detail else ""),
            retry=False,
        )
    except StorageError as error:
        if temporary is not None:
            temporary.discard()
        if published_key:
            _cleanup(storage, published_key)
        return _record_failure(
            session, job_id=job.id, run_id=run_id, code="STORAGE_ERROR", detail=str(error), retry=True
        )
    except Exception as error:  # noqa: BLE001 - the worker records rather than crashes
        session.rollback()
        if temporary is not None:
            temporary.discard()
        if published_key:
            _cleanup(storage, published_key)
        return _record_failure(
            session, job_id=job.id, run_id=run_id,
            code="TEMPORAL_INTERNAL_ERROR",
            detail=f"{type(error).__name__}: {error}",
            retry=False,
        )
    finally:
        for inp in opened:
            try:
                inp.close()
            except Exception:
                pass
        tracemalloc.stop()


def _cleanup(storage: StorageBackend, key: str) -> None:
    try:
        if storage.head(key) is not None:
            storage.delete(key)
    except Exception:
        pass


def _run_difference(
    session: Session,
    job: Job,
    parameters: dict[str, Any],
    resolved_inputs: list[dict[str, Any]],
    opened: list[ProcessingInput],
    metas: list[RasterMeta],
    budget: int,
    metrics: dict[str, Any],
) -> tuple[_TempOutput, GeoTiffSpec, Any, dict[str, Any]]:
    earlier, later = opened
    meta_a, meta_b = metas
    band_a = int(resolved_inputs[0].get("band", 0))
    band_b = int(resolved_inputs[1].get("band", 0))
    alignment = check_raster_compatibility(
        meta_a, meta_b, band_earlier=band_a, band_later=band_b, categorical=False
    )
    mode = str(parameters.get("mode", "difference"))
    threshold = parameters.get("threshold")
    output_nodata = parameters.get("output_nodata")
    if output_nodata is not None:
        output_nodata = float(output_nodata)
    out_dtype = "uint8" if mode == "threshold_change" else "float32"
    default_nodata = 255.0 if mode == "threshold_change" else math.nan
    nodata_value = default_nodata if output_nodata is None else output_nodata
    if mode == "threshold_change":
        if nodata_value != int(nodata_value) or not 0 <= nodata_value <= 255:
            raise TemporalAnalysisError(
                "TEMPORAL_INPUT_INVALID", "threshold_change output_nodata must be 0..255"
            )
        nodata_value = int(nodata_value)
    spec = GeoTiffSpec(
        width=meta_a.width,
        height=meta_a.height,
        bands=1,
        dtype=out_dtype,
        srid=meta_a.crs_srid,
        origin=(float(meta_a.origin[0]), float(meta_a.origin[1])),
        pixel_size=(float(meta_a.pixel_size[0]), float(meta_a.pixel_size[1])),
        nodata=float(nodata_value),
        strip_rows=max(1, min(OUTPUT_STRIP_ROWS, meta_a.height)),
    )
    rows_step = _strip_rows(meta_a.width, budget, working_copies=4)
    temporary = _TempOutput()
    writer = StreamingGeoTiffWriter(temporary._handle, spec)
    valid_total = 0
    excluded_total = 0
    value_sum = 0.0
    value_sumsq = 0.0
    value_min: float | None = None
    value_max: float | None = None
    changed_pixels = 0
    unchanged_pixels = 0
    for row in range(0, meta_a.height, rows_step):
        height = min(rows_step, meta_a.height - row)
        a_values, a_nodata = _read_band(earlier, 0, row, meta_a.width, height, band_a)
        b_values, b_nodata = _read_band(later, 0, row, meta_a.width, height, band_b)
        window, valid, excluded = difference_window(
            a_values,
            b_values,
            nodata_earlier=a_nodata if a_nodata is not None else meta_a.nodata,
            nodata_later=b_nodata if b_nodata is not None else meta_b.nodata,
            mode=mode,
            threshold=float(threshold) if threshold is not None else None,
            output_nodata=output_nodata,
        )
        valid_total += valid
        excluded_total += excluded
        if mode == "threshold_change":
            changed_pixels += int(np.count_nonzero(window == 1))
            unchanged_pixels += int(np.count_nonzero(window == 0))
            value_sum += float(np.count_nonzero(window == 1))
            value_sumsq += float(np.count_nonzero(window == 1))
        elif valid:
            mask = valid_mask(window, nodata_value)
            vals = window[mask].astype(np.float64)
            if vals.size:
                value_sum += float(vals.sum())
                value_sumsq += float(np.square(vals).sum())
                local_min = float(vals.min())
                local_max = float(vals.max())
                value_min = local_min if value_min is None else min(value_min, local_min)
                value_max = local_max if value_max is None else max(value_max, local_max)
        writer.write_rows(window[:, :, np.newaxis])
        metrics["windows"] += 1
        if not _still_running(session, job.id):
            raise ProcessingError("TEMPORAL_JOB_CANCELLED", "the job was cancelled")
    writer.close()
    total = meta_a.width * meta_a.height

    def validation_call(reader: Any) -> dict[str, Any]:
        return {"shape_matches": reader.width == meta_a.width and reader.height == meta_a.height}

    summary: dict[str, Any] = {
        "mode": mode,
        "valid_pixels": valid_total,
        "excluded_pixels": excluded_total,
        "total_pixels": total,
    }
    if mode == "threshold_change":
        summary["changed_pixels"] = changed_pixels
        summary["unchanged_pixels"] = unchanged_pixels
        summary["threshold"] = float(threshold) if threshold is not None else None
        summary["changed_fraction_of_valid"] = (
            changed_pixels / valid_total if valid_total else None
        )
    else:
        summary.update(
            {
                "minimum": value_min,
                "maximum": value_max,
                "mean": (value_sum / valid_total) if valid_total else None,
                "stddev_population": (
                    math.sqrt(max(0.0, value_sumsq / valid_total - (value_sum / valid_total) ** 2))
                    if valid_total
                    else None
                ),
                "units": "percent" if mode == "percentage_change" else "source units",
            }
        )
    result = {
        "operation": "continuous_difference",
        "operation_version": TEMPORAL_ALGORITHM_VERSION,
        "algorithm_version": TEMPORAL_ALGORITHM_VERSION,
        "inputs": _input_provenance(resolved_inputs, metas),
        "parameters": {
            "mode": mode,
            "threshold": float(threshold) if threshold is not None else None,
            "output_nodata": nodata_value if not (isinstance(nodata_value, float) and math.isnan(nodata_value)) else "NaN",
            "band_earlier": band_a,
            "band_later": band_b,
        },
        "crs": f"EPSG:{meta_a.crs_srid}",
        "alignment": alignment,
        "nodata_policy": (
            "a pixel is excluded when either input is NoData/NaN; "
            + (
                "percentage_change also excludes earlier == 0 because the change is undefined"
                if mode == "percentage_change"
                else "no other exclusion is applied"
            )
        ),
        "summary": summary,
    }
    return temporary, spec, validation_call, result


def _run_categorical(
    session: Session,
    job: Job,
    operation: str,
    parameters: dict[str, Any],
    resolved_inputs: list[dict[str, Any]],
    opened: list[ProcessingInput],
    metas: list[RasterMeta],
    budget: int,
    metrics: dict[str, Any],
) -> tuple[_TempOutput, GeoTiffSpec, Any, dict[str, Any]]:
    earlier, later = opened
    meta_a, meta_b = metas
    band_a = int(resolved_inputs[0].get("band", 0))
    band_b = int(resolved_inputs[1].get("band", 0))
    schema = normalise_class_schema(parameters.get("class_schema"))
    alignment = check_raster_compatibility(
        meta_a, meta_b, band_earlier=band_a, band_later=band_b,
        categorical=True, class_schema=schema,
    )
    spec = GeoTiffSpec(
        width=meta_a.width,
        height=meta_a.height,
        bands=1,
        dtype="int32",
        srid=meta_a.crs_srid,
        origin=(float(meta_a.origin[0]), float(meta_a.origin[1])),
        pixel_size=(float(meta_a.pixel_size[0]), float(meta_a.pixel_size[1])),
        nodata=0,
        strip_rows=max(1, min(OUTPUT_STRIP_ROWS, meta_a.height)),
    )
    rows_step = _strip_rows(meta_a.width, budget, working_copies=5, itemsize=8)
    provider = pixel_area_provider(meta_a)
    row_areas = geodesic_row_areas(meta_a) if provider["method"] == "geodesic" else None
    area_matrix = np.zeros((len(schema), len(schema)), dtype=np.float64)
    accumulator = CategoricalAccumulator(schema)
    temporary = _TempOutput()
    writer = StreamingGeoTiffWriter(temporary._handle, spec)
    for row in range(0, meta_a.height, rows_step):
        height = min(rows_step, meta_a.height - row)
        a_values, a_nodata = _read_band(earlier, 0, row, meta_a.width, height, band_a)
        b_values, b_nodata = _read_band(later, 0, row, meta_a.width, height, band_b)
        na = a_nodata if a_nodata is not None else meta_a.nodata
        nb = b_nodata if b_nodata is not None else meta_b.nodata
        # Validate schema on the window, then accumulate counts.
        valid = valid_mask(a_values, na) & valid_mask(b_values, nb)
        if valid.any():
            class_index_lookup(a_values[valid], schema)
            class_index_lookup(b_values[valid], schema)
        accumulator.add(a_values, b_values, nodata_earlier=na, nodata_later=nb)
        if row_areas is not None:
            for local_row in range(height):
                row_valid = valid[local_row]
                if not bool(row_valid.any()):
                    continue
                a_idx = class_index_lookup(a_values[local_row][row_valid], schema)
                b_idx = class_index_lookup(b_values[local_row][row_valid], schema)
                flat = a_idx * len(schema) + b_idx
                counts = np.bincount(flat, minlength=len(schema) ** 2).reshape(len(schema), len(schema))
                area_matrix += counts.astype(np.float64) * row_areas[row + local_row]
        transition = np.zeros(a_values.shape, dtype=np.int32)
        if valid.any():
            a_idx = class_index_lookup(a_values[valid], schema)
            b_idx = class_index_lookup(b_values[valid], schema)
            transition[valid] = a_idx * len(schema) + b_idx + 1
        writer.write_rows(transition[:, :, np.newaxis])
        metrics["windows"] += 1
        if not _still_running(session, job.id):
            raise ProcessingError("TEMPORAL_JOB_CANCELLED", "the job was cancelled")
    writer.close()
    total = meta_a.width * meta_a.height
    n = len(schema)

    def validation_call(reader: Any) -> dict[str, Any]:
        return {"shape_matches": reader.width == meta_a.width and reader.height == meta_a.height}

    counts_matrix = accumulator.matrix
    if operation == "land_cover_transition":
        if provider["method"] == "projected":
            summary = class_summary(
                accumulator, constant_pixel_area_m2=provider["pixel_area_m2"]
            )
        else:
            summary = class_summary(
                accumulator,
                area_matrix=area_matrix,
                area_method="geodesic_cell_area",
                area_unit="m2",
            )
        assert summary is not None
        area_array = np.asarray(summary["matrix_area_m2"], dtype=np.float64)
        reconciliation = reconcile_areas(
            total_pixels=total,
            matrix=counts_matrix,
            area_matrix=area_array,
            excluded_pixels=accumulator.excluded_pixels,
            valid_area_m2=summary["valid_area_m2"],
        )
        transitions = [
            {
                "from_code": schema[i]["code"],
                "from_label": schema[i]["label"],
                "to_code": schema[j]["code"],
                "to_label": schema[j]["label"],
                "pixels": int(counts_matrix[i, j]),
                "area_m2": float(area_array[i, j]),
            }
            for i in range(n)
            for j in range(n)
            if i != j and int(counts_matrix[i, j]) > 0
        ]
        result: dict[str, Any] = {
            "operation": operation,
            "operation_version": TEMPORAL_ALGORITHM_VERSION,
            "algorithm_version": TEMPORAL_ALGORITHM_VERSION,
            "inputs": _input_provenance(resolved_inputs, metas),
            "parameters": {
                "class_schema": schema,
                "band_earlier": band_a,
                "band_later": band_b,
                "resampling": "nearest",
                "transition_raster_encoding": "value = from_index * class_count + to_index + 1; 0 = NoData",
            },
            "crs": f"EPSG:{meta_a.crs_srid}",
            "alignment": alignment,
            "nodata_policy": "a pixel is excluded when either input is NoData/NaN; NoData codes are not classes",
            "classes": schema,
            "class_count": n,
            "matrix": {
                "row_axis": "earlier (from)",
                "column_axis": "later (to)",
                "row_codes": [item["code"] for item in schema],
                "column_codes": [item["code"] for item in schema],
                "row_labels": [item["label"] for item in schema],
                "column_labels": [item["label"] for item in schema],
                "counts": counts_matrix.astype(int).tolist(),
                "area_m2": area_array.tolist(),
            },
            "transitions": transitions,
            "summary": summary,
            "reconciliation": reconciliation,
            "valid_pixels": accumulator.valid_pixels,
            "excluded_pixels": accumulator.excluded_pixels,
            "changed_pixels": accumulator.changed_pixels,
            "unchanged_pixels": accumulator.valid_pixels - accumulator.changed_pixels,
            "total_pixels": total,
            "area_method": summary["area_method"],
            "area_provider": provider,
        }
    else:
        transitions = [
            {
                "from_code": schema[i]["code"],
                "from_label": schema[i]["label"],
                "to_code": schema[j]["code"],
                "to_label": schema[j]["label"],
                "pixels": int(counts_matrix[i, j]),
            }
            for i in range(n)
            for j in range(n)
            if i != j and int(counts_matrix[i, j]) > 0
        ]
        result = {
            "operation": operation,
            "operation_version": TEMPORAL_ALGORITHM_VERSION,
            "algorithm_version": TEMPORAL_ALGORITHM_VERSION,
            "inputs": _input_provenance(resolved_inputs, metas),
            "parameters": {
                "class_schema": schema,
                "band_earlier": band_a,
                "band_later": band_b,
                "resampling": "nearest",
                "transition_raster_encoding": "value = from_index * class_count + to_index + 1; 0 = NoData",
            },
            "crs": f"EPSG:{meta_a.crs_srid}",
            "alignment": alignment,
            "nodata_policy": "a pixel is excluded when either input is NoData/NaN; NoData codes are not classes",
            "classes": schema,
            "class_count": n,
            "matrix": {
                "row_axis": "earlier (from)",
                "column_axis": "later (to)",
                "row_codes": [item["code"] for item in schema],
                "column_codes": [item["code"] for item in schema],
                "row_labels": [item["label"] for item in schema],
                "column_labels": [item["label"] for item in schema],
                "counts": counts_matrix.astype(int).tolist(),
            },
            "transitions": transitions,
            "changed_pixels": accumulator.changed_pixels,
            "unchanged_pixels": accumulator.valid_pixels - accumulator.changed_pixels,
            "valid_pixels": accumulator.valid_pixels,
            "excluded_pixels": accumulator.excluded_pixels,
            "total_pixels": total,
        }
    return temporary, spec, validation_call, result


def _input_provenance(
    resolved_inputs: list[dict[str, Any]], metas: list[RasterMeta]
) -> list[dict[str, Any]]:
    result = []
    for item, meta in zip(resolved_inputs, metas):
        result.append(
            {
                "dataset": item.get("dataset_slug"),
                "version_id": item.get("version_id"),
                "version_label": item.get("version_label"),
                "asset_id": item.get("asset_id"),
                "sha256": item.get("sha256"),
                "observation_start": item.get("observation_start"),
                "observation_end": item.get("observation_end"),
                "observation_precision": item.get("observation_precision"),
                "publication_date": item.get("publication_date"),
                "band": int(item.get("band", 0)),
                "raster": meta.describe(),
            }
        )
    return result


def _run_statistics(
    session: Session,
    job: Job,
    parameters: dict[str, Any],
    resolved_inputs: list[dict[str, Any]],
    opened: list[ProcessingInput],
    metas: list[RasterMeta],
    budget: int,
    metrics: dict[str, int],
    settings: Settings,
) -> tuple[dict[str, Any], int, bytes]:
    first_meta = metas[0]
    for meta in metas[1:]:
        check_raster_compatibility(first_meta, meta, categorical=False)
    crs_srid = first_meta.crs_srid
    band = int(resolved_inputs[0].get("band", 0))
    for meta, item in zip(metas, resolved_inputs):
        if int(item.get("band", 0)) != band and len(metas) > 1:
            raise TemporalAnalysisError(
                "TEMPORAL_INPUT_INVALID",
                "temporal_statistics compares the same band index in every observation",
                {"expected_band": band, "actual_band": int(item.get("band", 0))},
            )
    rows_step = _strip_rows(first_meta.width, budget, working_copies=3, itemsize=16)
    median_limit = int(settings.temporal_max_median_samples)
    observations: list[dict[str, Any]] = []
    for index, (inp, meta, item) in enumerate(zip(opened, metas, resolved_inputs)):
        merged = MergedBandStatistics(band=band)
        collected: list[np.ndarray] = []
        collected_count = 0
        median_available = True
        for row in range(0, meta.height, rows_step):
            height = min(rows_step, meta.height - row)
            values, nodata = _read_band(inp, 0, row, meta.width, height, band)
            stat = band_statistics(
                values, band=band, nodata=nodata if nodata is not None else meta.nodata,
                ignore_nodata=True, backend=job.backend,
            )
            merged.add(
                total=stat.total, valid=stat.valid_count, minimum=stat.minimum,
                maximum=stat.maximum, mean=stat.mean, stddev=stat.stddev,
            )
            if median_available:
                valid = valid_mask(values, nodata if nodata is not None else meta.nodata)
                vals = values[valid].astype(np.float64)
                if collected_count + vals.size > median_limit:
                    median_available = False
                    collected = []
                elif vals.size:
                    collected.append(vals)
                    collected_count += int(vals.size)
            metrics["windows"] += 1
            if not _still_running(session, job.id):
                raise ProcessingError("TEMPORAL_JOB_CANCELLED", "the job was cancelled")
        described = merged.describe()
        median = None
        if median_available and collected:
            median = float(np.median(np.concatenate(collected)))
        stats = {
            "count": int(described["valid"]),
            "minimum": described["minimum"],
            "maximum": described["maximum"],
            "mean": described["mean"],
            "median": median,
            "median_available": bool(median_available),
            "median_method": (
                "exact median of all valid pixels"
                if median_available
                else f"median omitted: valid pixels exceed the {median_limit} sample budget"
            ),
            "population_stddev": described["stddev"],
            "total_pixels": int(described["total"]),
            "excluded_pixels": int(described["nodata"]),
        }
        observations.append(
            {
                "observation_index": index,
                "dataset": item.get("dataset_slug"),
                "version_id": item.get("version_id"),
                "version_label": item.get("version_label"),
                "asset_id": item.get("asset_id"),
                "sha256": item.get("sha256"),
                "observation_start": item.get("observation_start"),
                "observation_end": item.get("observation_end"),
                "observation_precision": item.get("observation_precision"),
                "publication_date": item.get("publication_date"),
                "band": band,
                "nodata": meta.nodata,
                "statistics": stats,
            }
        )
    points: list[tuple[date, float]] = []
    trend_missing_reason = None
    for observation in observations:
        start_raw = observation.get("observation_start")
        end_raw = observation.get("observation_end")
        mean = observation["statistics"].get("mean")
        if not start_raw or mean is None:
            trend_missing_reason = "one or more observations have no observation date or no valid mean"
            break
        start = date.fromisoformat(str(start_raw))
        if end_raw:
            end = date.fromisoformat(str(end_raw))
            start = start + timedelta(days=max(0, (end - start).days // 2))
        points.append((start, float(mean)))
    if trend_missing_reason:
        trend = {
            "estimated": True,
            "available": False,
            "reason": trend_missing_reason,
            "observation_count": len(observations),
            "minimum_observations": settings.temporal_trend_min_observations,
            "slope_per_year": None,
            "p_value": None,
            "statistically_significant": None,
        }
    else:
        trend = linear_trend(points)
        if len(points) < int(settings.temporal_trend_min_observations):
            trend = {
                **trend,
                "available": False,
                "reason": (
                    f"at least {settings.temporal_trend_min_observations} observations "
                    "are required by this deployment for a trend test"
                ),
            }
    result = {
        "operation": "temporal_statistics",
        "operation_version": TEMPORAL_ALGORITHM_VERSION,
        "algorithm_version": TEMPORAL_ALGORITHM_VERSION,
        "inputs": _input_provenance(resolved_inputs, metas),
        "parameters": {
            "band": band,
            "band_selection": "same band index in every observation",
            "statistics": ["count", "min", "max", "mean", "median", "population_stddev"],
            "median_sample_budget": median_limit,
            "minimum_trend_observations": settings.temporal_trend_min_observations,
        },
        "crs": f"EPSG:{crs_srid}",
        "alignment": {
            "decision": "native_grid_identical",
            "resampling": "none",
            "why": "all observation rasters share CRS, origin, pixel size and shape; no pixel was resampled",
        },
        "nodata_policy": "NoData and NaN are excluded from every statistic; excluded counts are reported per observation",
        "observation_count": len(observations),
        "observations": observations,
        "trend": trend,
        "definitions": {
            "observed_value": "source pixel values read from the immutable asset, with NoData/NaN excluded",
            "calculated_statistics": "count, min, max, mean, median and population standard deviation computed from the observed values",
            "estimated_trend": "ordinary least-squares slope on observation mean values against actual observation dates, with a two-sided t-test when at least the minimum number of observations is available",
            "missing_observations": "observation periods not supplied by the caller are not interpolated and do not appear in this result",
        },
    }
    raw = json.dumps(
        _json_safe(result), indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    return result, crs_srid, raw


def _still_running(session: Session, job_id: uuid.UUID) -> bool:
    status = session.execute(select(Job.status).where(Job.id == job_id)).scalar_one_or_none()
    return status == "running"


__all__ = ["execute_temporal_job", "TEMPORAL_ALGORITHM_VERSION"]
