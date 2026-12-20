"""Execute one processing job.

Order of work for one attempt:

1. Open the source asset through the storage abstraction, without copying it.
2. Plan bounded windows, bounded further by the memory budget.
3. Run the operation, checking for cancellation between windows.
4. Write the output to a temporary file, never to its final key.
5. Move the complete output to `derived/`, validate it by reading it back, and
   register it together with the job transition in one transaction.

A failure or cancellation deletes the temporary file and never leaves a
registered product. A retry reuses the deterministic output key, and the unique
`derived_product.job_id` keeps a retry from registering a second product.
"""

from __future__ import annotations

import platform
import tempfile
import time
import tracemalloc
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import numpy as np
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.modules.catalog.models import Asset, RasterProfile
from app.modules.ingestion.pixels import PixelAccessError, open_raster_stream
from app.modules.ingestion.raster_ops import band_statistics, mask_statistics
from app.modules.processing.interface import ProcessingInput, open_processing_input
from app.modules.processing.models import DerivedAdoption, DerivedProduct, Job, JobRun  # noqa: F401
from app.modules.processing.mosaic import plan_mosaic, read_mosaic_window
from app.modules.processing.resample import plan_reprojection, reproject_window
from app.modules.processing.operations import (
    MASK_NODATA,
    OPERATIONS,
    ProcessingError,
    get_operation,
    mask_array,
    mask_rule,
    validate_parameters,
)
from app.modules.processing.window import (
    MergedBandStatistics,
    WindowPlanError,
    decode_shape,
    effective_window,
    plan_rect_windows,
)
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter, WriterError
from app.modules.storage.base import StorageBackend, StorageError

OUTPUT_STRIP_ROWS = 64
TERRAMAP_VERSION = "0.1.0"


class JobCancelled(Exception):
    """The job was asked to stop; it is not a failure."""


@dataclass(slots=True)
class JobMetrics:
    started: float = field(default_factory=time.perf_counter)
    windows: int = 0
    bytes_read: int = 0
    bytes_written: int = 0
    peak_memory_bytes: int = 0
    output_size: int | None = None
    window_size: int | None = None
    window_reason: str | None = None
    retry_overhead: int = 0

    def describe(self, duration_ms: float) -> dict[str, Any]:
        return {
            "duration_ms": round(duration_ms, 3),
            "peak_memory_bytes": self.peak_memory_bytes,
            "bytes_read": self.bytes_read,
            "bytes_written": self.bytes_written,
            "window_count": self.windows,
            "window_size": self.window_size,
            "window_note": self.window_reason,
            "output_size_bytes": self.output_size,
            "retry_overhead": self.retry_overhead,
        }


@dataclass(slots=True)
class OutputRaster:
    path: Path
    width: int
    height: int
    bands: int
    dtype: str
    nodata: float | None
    crs_srid: int = 0


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _software_versions(backend: str) -> dict[str, Any]:
    versions: dict[str, Any] = {
        "terramap": TERRAMAP_VERSION,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "backend": backend,
    }
    if backend == "rust":
        try:
            from app.modules.ingestion.accelerator import status

            versions["rust"] = status().version
        except Exception:  # the accelerator refuses to load; the job will fail earlier
            versions["rust"] = "unavailable"
    return versions


def _backend_import_check(backend: str) -> None:
    """Fail before any pixel work when an explicitly requested backend is absent."""
    if backend != "rust":
        return
    from app.modules.ingestion import accelerator

    if not accelerator.is_available():
        raise ProcessingError(
            "RASTER_ACCELERATOR_UNAVAILABLE",
            "the rust backend was requested explicitly but the extension is not installed",
            {"backend": "rust"},
        )


class _TempOutput:
    def __init__(self) -> None:
        handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed in finish
            prefix="terramap-processing-", suffix=".tif", delete=False
        )
        self.path = Path(handle.name)
        self._handle = handle

    def open(self, spec: GeoTiffSpec) -> StreamingGeoTiffWriter:
        return StreamingGeoTiffWriter(self._handle, spec)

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


def _set_progress(
    session: Session, job_id: uuid.UUID, progress: int, *, lock_seconds: int
) -> bool:
    """Update progress and extend the lock. Return False once cancellation is requested."""
    session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status.in_(("running", "cancelling")))
        .values(progress=max(0, min(100, int(progress))), lock_expires_at=_now() + timedelta(seconds=lock_seconds))
    )
    session.commit()
    status = session.execute(select(Job.status).where(Job.id == job_id)).scalar_one_or_none()
    return status == "running"


def _record_success(
    session: Session,
    *,
    job_id: uuid.UUID,
    run_id: uuid.UUID | None,
    asset_id: uuid.UUID,
    spec_name: str,
    spec_version: str,
    parameters: dict[str, Any],
    backend: str,
    software: dict[str, Any],
    storage_key: str,
    metadata: Any,
    output: OutputRaster,
    origin: tuple[float, float] | None,
    pixel_size: tuple[float, float] | None,
    validation: dict[str, Any],
    result: dict[str, Any],
    metrics: dict[str, Any],
    created_by: uuid.UUID | None,
    lineage_parents: list[tuple[str, str]] | None = None,
) -> None:
    """Register the product and complete the job in one transaction."""
    session.add(
        DerivedProduct(
            job_id=job_id,
            source_asset_id=asset_id,
            operation=spec_name,
            operation_version=spec_version,
            parameters=parameters,
            backend=backend,
            software_versions=software,
            storage_key=storage_key,
            format="GEOTIFF",
            sha256=metadata.sha256,
            size_bytes=metadata.size,
            width=output.width,
            height=output.height,
            bands=output.bands,
            dtype=output.dtype,
            crs_srid=output.crs_srid,
            nodata=output.nodata,
            origin_x=origin[0] if origin else None,
            origin_y=origin[1] if origin else None,
            pixel_size_x=pixel_size[0] if pixel_size else None,
            pixel_size_y=pixel_size[1] if pixel_size else None,
            compression="NONE",
            validation=validation,
            status="draft",
            created_by=created_by,
        )
    )
    session.flush()
    product_id = session.execute(
        select(DerivedProduct.id).where(DerivedProduct.job_id == job_id)
    ).scalar_one()
    parents = lineage_parents or [
        (str(asset_id), f"{spec_name} {spec_version} on the {backend} backend")
    ]
    for parent_id, note in parents:
        session.execute(
            text(
                "INSERT INTO lineage (child_type, child_id, parent_type, parent_id, relation,"
                " job_run_id, transform_note) VALUES ('derived_product', :child, 'asset',"
                " :parent, 'derived_from', :run, :note)"
            ),
            {
                "child": product_id,
                "parent": parent_id,
                "run": run_id,
                "note": note,
            },
        )
    outcome = session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == "running")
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
        raise JobCancelled
    if run_id is not None:
        session.execute(
            update(JobRun)
            .where(JobRun.id == run_id)
            .values(finished_at=_now(), metrics=metrics)
        )
    session.commit()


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
    job = session.execute(
        select(Job.attempts, Job.max_attempts).where(Job.id == job_id)
    ).one_or_none()
    if job is None:
        return "failed"
    attempts, max_attempts = job
    will_retry = retry and int(attempts) < int(max_attempts)
    values: dict[str, Any] = {
        "error_code": code,
        "error_detail": detail[:2000],
        "locked_by": None,
        "lock_expires_at": None,
    }
    if will_retry:
        values.update(status="queued", progress=0)
    else:
        values.update(status="failed", finished_at=_now())
    session.execute(update(Job).where(Job.id == job_id).values(**values))
    if run_id is not None:
        session.execute(
            update(JobRun)
            .where(JobRun.id == run_id)
            .values(finished_at=_now(), error_code=code, error_detail=detail[:2000], metrics=metrics)
        )
    session.commit()
    return "queued" if will_retry else "failed"


def _record_cancelled(
    session: Session, *, job_id: uuid.UUID, run_id: uuid.UUID | None, metrics: dict[str, Any]
) -> None:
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
            update(JobRun)
            .where(JobRun.id == run_id)
            .values(finished_at=_now(), metrics=metrics, error_code=None)
        )
    session.commit()


def _delete_output_if_present(storage: StorageBackend, key: str) -> None:
    try:
        if storage.head(key) is not None:
            storage.delete(key)
    except Exception:
        # Cleanup must never hide the original failure, and must never touch bronze.
        pass


def build_output_spec(
    inp: ProcessingInput, *, width: int, height: int, bands: int, dtype: str,
    nodata: float | None, origin: tuple[float, float] | None,
    strip_rows: int = OUTPUT_STRIP_ROWS,
) -> GeoTiffSpec:
    if origin is None or inp.pixel_size is None:
        raise ProcessingError(
            "PROCESSING_GEOREFERENCE_MISSING",
            "the source asset has no stored origin and pixel size, so an output "
            "cannot be georeferenced",
            {"asset_id": inp.asset_id},
        )
    if inp.crs_srid <= 0:
        raise ProcessingError(
            "PROCESSING_CRS_MISSING",
            "the source asset has no declared CRS; processing will not assume one",
            {"asset_id": inp.asset_id},
        )
    return GeoTiffSpec(
        width=width,
        height=height,
        bands=bands,
        dtype=dtype,
        srid=inp.crs_srid,
        origin=origin,
        pixel_size=inp.pixel_size,
        nodata=nodata,
        strip_rows=max(1, min(strip_rows, height)),
    )


def _validate_output(
    storage: StorageBackend,
    key: str,
    *,
    expected: OutputRaster,
    sample_check: Callable[[Any], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    handle = storage.get(key)
    reader = None
    try:
        reader = open_raster_stream(handle)
        validation: dict[str, Any] = {
            "reopened": True,
            "width": reader.width,
            "height": reader.height,
            "bands": reader.bands,
            "dtype": str(reader.dtype),
            "nodata": reader.nodata,
            "dimensions_match": reader.width == expected.width
            and reader.height == expected.height,
            "bands_match": reader.bands == expected.bands,
            "dtype_match": str(reader.dtype) == expected.dtype,
            "nodata_match": bool(
                reader.nodata == expected.nodata
                or (
                    reader.nodata is not None
                    and expected.nodata is not None
                    and bool(np.isnan(reader.nodata))
                    and bool(np.isnan(expected.nodata))
                )
            ),
        }
        if sample_check is not None:
            validation.update(sample_check(reader))
        validation["passed"] = bool(
            validation["dimensions_match"]
            and validation["bands_match"]
            and validation["dtype_match"]
            and validation["nodata_match"]
            and validation.get("sample_match", True)
        )
        if not validation["passed"]:
            raise ProcessingError(
                "PROCESSING_OUTPUT_INVALID",
                "the written output does not match the operation's declared output",
                {key: validation[key] for key in ("dimensions_match", "bands_match",
                                                  "dtype_match", "nodata_match")},
            )
        return validation
    finally:
        try:
            if reader is not None:
                reader.source.close()
        finally:
            handle.close()


def execute_job(
    session: Session,
    job_id: uuid.UUID,
    *,
    storage: StorageBackend,
    settings: Settings,
    worker_id: str,
) -> str:
    """Run one attempt of a claimed job. Returns the resulting job status."""
    job = session.get(Job, job_id)
    if job is None:
        raise ProcessingError("PROCESSING_JOB_NOT_FOUND", "the job does not exist")
    if job.status in ("succeeded", "failed", "cancelled"):
        return job.status
    existing_product = session.execute(
        select(DerivedProduct.id).where(DerivedProduct.job_id == job.id)
    ).first()
    if existing_product is not None:
        # A previous attempt registered the output but did not finish the job
        # transition (it cannot: both happen in one transaction). Reconcile.
        session.execute(
            update(Job)
            .where(Job.id == job.id, Job.status.in_(('running', 'cancelling')))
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
    if job.operation is None or job.input_asset_id is None:
        _record_failure(
            session,
            job_id=job.id,
            run_id=None,
            code="PROCESSING_JOB_INVALID",
            detail="a raster processing job needs an operation and an input asset",
            metrics={},
            retry=False,
        )
        return "failed"

    asset = session.get(Asset, job.input_asset_id)
    profile = session.get(RasterProfile, job.input_asset_id)
    if asset is None or profile is None:
        _record_failure(
            session,
            job_id=job.id,
            run_id=None,
            code="PROCESSING_INPUT_MISSING",
            detail="the input asset or its raster profile no longer exists",
            metrics={},
            retry=False,
        )
        return "failed"

    try:
        spec = get_operation(job.operation)
        parameters = validate_parameters(job.operation, job.params)
        _backend_import_check(job.backend)
    except ProcessingError as error:
        _record_failure(
            session,
            job_id=job.id,
            run_id=None,
            code=error.code,
            detail=error.message,
            metrics={},
            retry=False,
        )
        return "failed"

    run = session.execute(
        select(JobRun)
        .where(JobRun.job_id == job.id, JobRun.attempt == job.attempts)
        .limit(1)
    ).scalar_one_or_none()
    run_id = run.id if run else None
    metrics = JobMetrics(retry_overhead=max(0, int(job.attempts) - 1))
    output_key = f"derived/{job.id}/{job.operation}.tif"
    temporary: _TempOutput | None = None
    output_meta = None
    published = False
    additional_inputs: list[ProcessingInput] = []
    mosaic_lineage: list[tuple[str, str]] | None = None
    tracemalloc.start()
    try:
        inp = open_processing_input(
            storage,
            asset_id=str(asset.id),
            storage_key=asset.storage_key,
            crs_srid=int(asset.crs_srid or 0),
            transform=profile.transform,
            nodata=profile.nodata,
        )
        try:
            level = int(parameters.get("level", 0))
            level_width, level_height = inp.level_size(level)
            window_size, window_reason = effective_window(
                requested=settings.processing_window_size,
                bands=inp.bands,
                itemsize=inp.reader.dtype.itemsize,
                budget_bytes=settings.processing_memory_budget_mb * 1024 * 1024,
            )
            metrics.window_size = window_size
            metrics.window_reason = window_reason

            def progress(percent: int) -> None:
                if not _set_progress(
                    session, job.id, percent,
                    lock_seconds=settings.processing_lock_timeout_seconds,
                ):
                    raise JobCancelled

            result: dict[str, Any]
            validation: dict[str, Any] = {}
            actual = {"width": 0, "height": 0, "bands": 0, "dtype": "", "nodata": None}

            budget_bytes = settings.processing_memory_budget_mb * 1024 * 1024
            if spec.name == "summary_statistics":
                result = _run_statistics(inp, parameters, window_size, level, job.backend,
                                         progress, metrics, budget_bytes)
            elif spec.name == "masked_statistics":
                result = _run_masked_statistics(inp, parameters, window_size, level,
                                                job.backend, progress, metrics, budget_bytes)
            elif spec.name in ("range_mask", "window_extract"):
                temporary, output_spec, validation_call = _run_raster_operation(
                    inp, spec.name, parameters, window_size, level, progress, metrics,
                    budget_bytes,
                )
                actual = {
                    "width": output_spec.width,
                    "height": output_spec.height,
                    "bands": output_spec.bands,
                    "dtype": output_spec.dtype,
                    "nodata": output_spec.nodata,
                }
                path = temporary.finish()
                with path.open("rb") as handle:
                    output_meta = storage.put(output_key, handle, content_type="image/tiff")
                published = True
                output = OutputRaster(
                    path=path,
                    width=output_spec.width,
                    height=output_spec.height,
                    bands=output_spec.bands,
                    dtype=output_spec.dtype,
                    nodata=output_spec.nodata,
                    crs_srid=output_spec.srid,
                )
                metrics.output_size = output_meta.size
                metrics.bytes_written = output_meta.size
                validation = _validate_output(
                    storage, output_key, expected=output, sample_check=validation_call
                )
                result = {
                    "operation": spec.name,
                    "operation_version": spec.version,
                    "level": level,
                    "window_size": window_size,
                    "window_note": window_reason,
                    "output": {
                        "width": output_spec.width,
                        "height": output_spec.height,
                        "bands": output_spec.bands,
                        "dtype": output_spec.dtype,
                        "nodata": output_spec.nodata,
                        "crs": f"EPSG:{output_spec.srid}",
                        "sha256": output_meta.sha256,
                        "size_bytes": output_meta.size,
                    },
                    "validation": validation,
                }
            elif spec.name == "mosaic":
                (
                    temporary,
                    output_spec,
                    validation_call,
                    mosaic_lineage,
                    extra_result,
                ) = _run_mosaic(
                    session, inp, storage, parameters, progress, metrics, budget_bytes,
                    additional_inputs,
                )
                actual = {
                    "width": output_spec.width,
                    "height": output_spec.height,
                    "bands": output_spec.bands,
                    "dtype": output_spec.dtype,
                    "nodata": output_spec.nodata,
                }
                path = temporary.finish()
                with path.open("rb") as handle:
                    output_meta = storage.put(output_key, handle, content_type="image/tiff")
                published = True
                output = OutputRaster(
                    path=path,
                    width=output_spec.width,
                    height=output_spec.height,
                    bands=output_spec.bands,
                    dtype=output_spec.dtype,
                    nodata=output_spec.nodata,
                    crs_srid=output_spec.srid,
                )
                metrics.output_size = output_meta.size
                metrics.bytes_written = output_meta.size
                validation = _validate_output(
                    storage, output_key, expected=output, sample_check=validation_call
                )
                result = {
                    "operation": spec.name,
                    "operation_version": spec.version,
                    "window_size": window_size,
                    "window_note": window_reason,
                    "output": {
                        "width": output_spec.width,
                        "height": output_spec.height,
                        "bands": output_spec.bands,
                        "dtype": output_spec.dtype,
                        "nodata": output_spec.nodata,
                        "crs": f"EPSG:{output_spec.srid}",
                        "sha256": output_meta.sha256,
                        "size_bytes": output_meta.size,
                    },
                    "validation": validation,
                    **extra_result,
                }
            elif spec.name == "reproject":
                temporary, output_spec, validation_call, extra_result = _run_reproject(
                    inp, parameters, progress, metrics, budget_bytes
                )
                actual = {
                    "width": output_spec.width,
                    "height": output_spec.height,
                    "bands": output_spec.bands,
                    "dtype": output_spec.dtype,
                    "nodata": output_spec.nodata,
                }
                path = temporary.finish()
                with path.open("rb") as handle:
                    output_meta = storage.put(output_key, handle, content_type="image/tiff")
                published = True
                output = OutputRaster(
                    path=path,
                    width=output_spec.width,
                    height=output_spec.height,
                    bands=output_spec.bands,
                    dtype=output_spec.dtype,
                    nodata=output_spec.nodata,
                    crs_srid=output_spec.srid,
                )
                metrics.output_size = output_meta.size
                metrics.bytes_written = output_meta.size
                validation = _validate_output(
                    storage, output_key, expected=output, sample_check=validation_call
                )
                result = {
                    "operation": spec.name,
                    "operation_version": spec.version,
                    "window_size": window_size,
                    "window_note": window_reason,
                    "output": {
                        "width": output_spec.width,
                        "height": output_spec.height,
                        "bands": output_spec.bands,
                        "dtype": output_spec.dtype,
                        "nodata": output_spec.nodata,
                        "crs": f"EPSG:{output_spec.srid}",
                        "sha256": output_meta.sha256,
                        "size_bytes": output_meta.size,
                    },
                    "validation": validation,
                    **extra_result,
                }
            else:  # pragma: no cover - the registry and the dispatch are tested together
                raise ProcessingError(
                    "UNKNOWN_OPERATION", f"operation {spec.name!r} has no runner"
                )

            metrics.bytes_read = inp.bytes_read
            metrics.peak_memory_bytes = tracemalloc.get_traced_memory()[1]
            duration_ms = (time.perf_counter() - metrics.started) * 1000.0
            metric_values = metrics.describe(duration_ms)
            metric_values["backend"] = job.backend
            metric_values["peak_memory_bytes"] = metrics.peak_memory_bytes

            if spec.output_kind == "raster":
                _record_success(
                    session,
                    job_id=job.id,
                    run_id=run_id,
                    asset_id=asset.id,
                    spec_name=spec.name,
                    spec_version=spec.version,
                    parameters=parameters,
                    backend=job.backend,
                    software=_software_versions(job.backend),
                    storage_key=output_key,
                    metadata=output_meta,
                    output=output,
                    origin=output_spec.origin,
                    pixel_size=output_spec.pixel_size,
                    validation=validation,
                    result=result,
                    metrics=metric_values,
                    created_by=job.requested_by,
                    lineage_parents=mosaic_lineage,
                )
            else:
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
                    raise JobCancelled
                if run_id is not None:
                    session.execute(
                        update(JobRun)
                        .where(JobRun.id == run_id)
                        .values(finished_at=_now(), metrics=metric_values)
                    )
                session.commit()
            return "succeeded"
        finally:
            inp.close()
            for extra in additional_inputs:
                try:
                    extra.close()
                except Exception:  # noqa: BLE001 - cleanup must not hide the result
                    pass
    except JobCancelled:
        if temporary is not None:
            temporary.discard()
        if published:
            _delete_output_if_present(storage, output_key)
        metrics.bytes_read = 0
        metrics.peak_memory_bytes = tracemalloc.get_traced_memory()[1]
        _record_cancelled(
            session, job_id=job.id, run_id=run_id,
            metrics=metrics.describe((time.perf_counter() - metrics.started) * 1000.0),
        )
        return "cancelled"
    except (ProcessingError, PixelAccessError) as error:
        # A data or parameter fault is deterministic: retrying the same bytes
        # cannot succeed, so the job fails instead of burning the retry budget.
        if temporary is not None:
            temporary.discard()
        if published:
            _delete_output_if_present(storage, output_key)
        metrics.peak_memory_bytes = tracemalloc.get_traced_memory()[1]
        return _record_failure(
            session,
            job_id=job.id,
            run_id=run_id,
            code=getattr(error, "code", "PROCESSING_ERROR"),
            detail=str(error),
            metrics=metrics.describe((time.perf_counter() - metrics.started) * 1000.0),
            retry=False,
        )
    except (WindowPlanError, WriterError, ValueError) as error:
        if temporary is not None:
            temporary.discard()
        if published:
            _delete_output_if_present(storage, output_key)
        return _record_failure(
            session,
            job_id=job.id,
            run_id=run_id,
            code="PROCESSING_CONFIGURATION_INVALID",
            detail=str(error),
            metrics={},
            retry=False,
        )
    except StorageError as error:
        if temporary is not None:
            temporary.discard()
        if published:
            _delete_output_if_present(storage, output_key)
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
            temporary.discard()
        if published:
            _delete_output_if_present(storage, output_key)
        return _record_failure(
            session,
            job_id=job.id,
            run_id=run_id,
            code="PROCESSING_INTERNAL_ERROR",
            detail=f"{type(error).__name__}: {error}",
            metrics={},
            retry=True,
        )
    finally:
        tracemalloc.stop()


def _window_shape(
    inp: ProcessingInput, *, window_size: int, level: int, bands: int, budget_bytes: int
) -> tuple[int, int, str]:
    entry = inp.reader.levels[level]
    width, height = inp.level_size(level)
    return decode_shape(
        width=width,
        height=height,
        requested=window_size,
        block_width=entry.block_width,
        block_height=entry.block_height,
        bands=bands,
        itemsize=inp.reader.dtype.itemsize,
        budget_bytes=budget_bytes,
    )


def _run_statistics(
    inp: ProcessingInput,
    parameters: dict[str, Any],
    window_size: int,
    level: int,
    backend: str,
    progress: Callable[[int], None],
    metrics: JobMetrics,
    budget_bytes: int,
) -> dict[str, Any]:
    width, height = inp.level_size(level)
    bands = tuple(parameters.get("bands") or range(inp.bands))
    for band in bands:
        if band >= inp.bands:
            raise ProcessingError(
                "PROCESSING_BAND_NOT_FOUND",
                f"band {band} is outside the {inp.bands} band(s) of the raster",
                {"band": band},
            )
    rows_step, columns_step, window_note = _window_shape(
        inp, window_size=window_size, level=level, bands=len(bands), budget_bytes=budget_bytes
    )
    metrics.window_size = f"{rows_step}x{columns_step}"
    metrics.window_reason = window_note
    merged = {band: MergedBandStatistics(band=band) for band in bands}
    planned = [
        window
        for window in plan_rect_windows(width, height, columns_step, rows_step)
    ]
    total_windows = 0
    for window in planned:
        block = inp.read(
            window.column, window.row, window.width, window.height, level=level, bands=bands
        )
        for index, band in enumerate(bands):
            stat = band_statistics(
                block.data[:, :, index],
                band=band,
                nodata=block.nodata,
                ignore_nodata=bool(parameters.get("ignore_nodata", True)),
                backend=backend,
            )
            merged[band].add(
                total=stat.total,
                valid=stat.valid_count,
                minimum=stat.minimum,
                maximum=stat.maximum,
                mean=stat.mean,
                stddev=stat.stddev,
            )
        total_windows += 1
        metrics.windows += 1
        progress(min(99, int(100 * total_windows / max(1, len(planned)))))
    metrics.bytes_read = inp.bytes_read
    return {
        "operation": "summary_statistics",
        "operation_version": OPERATIONS["summary_statistics"].version,
        "level": level,
        "window_size": window_size,
        "window_shape": f"{rows_step}x{columns_step}",
        "window_note": window_note,
        "window_count": metrics.windows,
        "bands": [merged[band].describe() for band in bands],
    }


def _run_masked_statistics(
    inp: ProcessingInput,
    parameters: dict[str, Any],
    window_size: int,
    level: int,
    backend: str,
    progress: Callable[[int], None],
    metrics: JobMetrics,
    budget_bytes: int,
) -> dict[str, Any]:
    band = int(parameters["band"])
    if band >= inp.bands:
        raise ProcessingError(
            "PROCESSING_BAND_NOT_FOUND",
            f"band {band} is outside the {inp.bands} band(s) of the raster",
            {"band": band},
        )
    width, height = inp.level_size(level)
    rows_step, columns_step, window_note = _window_shape(
        inp, window_size=window_size, level=level, bands=1, budget_bytes=budget_bytes
    )
    metrics.window_size = f"{rows_step}x{columns_step}"
    metrics.window_reason = window_note
    merged = MergedBandStatistics(band=band)
    selected = 0
    excluded = 0
    planned = [
        window
        for window in plan_rect_windows(width, height, columns_step, rows_step)
    ]
    for window in planned:
        block = inp.read(
            window.column, window.row, window.width, window.height,
            level=level, bands=(band,),
        )
        outcome = mask_statistics(
            block.data[:, :, 0],
            mask_rule(parameters),
            nodata=block.nodata,
            band=band,
            backend=backend,
        )
        stats = outcome["statistics"]
        merged.add(
            total=stats["total"],
            valid=stats["valid"],
            minimum=stats["minimum"],
            maximum=stats["maximum"],
            mean=stats["mean"],
            stddev=stats["stddev"],
        )
        selected += int(outcome["selected"])
        excluded += int(outcome["excluded"])
        metrics.windows += 1
        progress(min(99, int(100 * metrics.windows / max(1, len(planned)))))
    metrics.bytes_read = inp.bytes_read
    return {
        "operation": "masked_statistics",
        "operation_version": OPERATIONS["masked_statistics"].version,
        "level": level,
        "window_size": window_size,
        "window_shape": f"{rows_step}x{columns_step}",
        "window_note": window_note,
        "window_count": metrics.windows,
        "band": band,
        "rule": {
            "minimum": parameters.get("minimum"),
            "maximum": parameters.get("maximum"),
            "outside": bool(parameters.get("outside", False)),
        },
        "selected": selected,
        "excluded": excluded,
        "statistics": merged.describe(),
    }


def _window_count(width: int, height: int, window: int) -> int:
    return ((width + window - 1) // window) * ((height + window - 1) // window)


def _run_raster_operation(
    inp: ProcessingInput,
    name: str,
    parameters: dict[str, Any],
    window_size: int,
    level: int,
    progress: Callable[[int], None],
    metrics: JobMetrics,
    budget_bytes: int,
) -> tuple[_TempOutput, GeoTiffSpec, Callable[[Any], dict[str, Any]] | None]:
    level_width, level_height = inp.level_size(level)
    if level != 0:
        raise ProcessingError(
            "PROCESSING_LEVEL_UNSUPPORTED_FOR_OUTPUT",
            "a raster output is written at full resolution only; level selection "
            "is available for statistics",
            {"level": level},
        )
    temp = _TempOutput()
    if name == "range_mask":
        band = int(parameters["band"])
        if band >= inp.bands:
            temp.discard()
            raise ProcessingError(
                "PROCESSING_BAND_NOT_FOUND",
                f"band {band} is outside the {inp.bands} band(s) of the raster",
                {"band": band},
            )
        block_height = inp.reader.levels[level].block_height or OUTPUT_STRIP_ROWS
        affordable = max(1, budget_bytes // max(1, level_width * inp.reader.dtype.itemsize * 2))
        strip_rows = max(1, min(max(1, block_height), affordable, 1024, level_height))
        output_spec = build_output_spec(
            inp,
            width=level_width,
            height=level_height,
            bands=1,
            dtype="uint8",
            nodata=MASK_NODATA,
            origin=inp.origin,
            strip_rows=strip_rows,
        )
        writer = temp.open(output_spec)
        rows_written = 0
        for row in range(0, level_height, strip_rows):
            rows = min(strip_rows, level_height - row)
            if row > 0:
                progress(min(99, int(100 * row / level_height)))
            block = inp.read(0, row, level_width, rows, level=level, bands=(band,))
            writer.write_rows(mask_array(block, parameters))
            rows_written += rows
            metrics.windows += 1
        writer.close()
        metrics.bytes_read = inp.bytes_read

        def sample_check(reader: Any) -> dict[str, Any]:
            # Recompute the first strip from the source and compare with the file.
            sample_rows = min(strip_rows, level_height)
            first = inp.read(0, 0, level_width, sample_rows, level=level, bands=(band,))
            decoded = reader.read_window(
                0, 0, level_width, sample_rows, level=0, bands=(0,)
            )
            expected = mask_array(first, parameters)
            matches = bool(np.array_equal(decoded.data, expected))
            return {
                "sample_rows": int(expected.shape[0]),
                "sample_match": matches,
                "sample_mismatches": int(np.count_nonzero(decoded.data != expected)),
            }

        return temp, output_spec, sample_check

    # window_extract
    column = int(parameters["column"])
    row = int(parameters["row"])
    width = int(parameters["width"])
    height = int(parameters["height"])
    if column + width > level_width or row + height > level_height:
        temp.discard()
        raise ProcessingError(
            "PROCESSING_WINDOW_OUT_OF_BOUNDS",
            "the requested window is not fully inside the raster; the pipeline "
            "does not pad or clip an explicit extraction",
            {
                "column": column,
                "row": row,
                "width": width,
                "height": height,
                "level_width": level_width,
                "level_height": level_height,
            },
        )
    origin = None
    if inp.origin is not None and inp.pixel_size is not None:
        origin = (
            inp.origin[0] + column * inp.pixel_size[0],
            inp.origin[1] + row * inp.pixel_size[1],
        )
    affordable = max(1, budget_bytes // max(1, width * inp.reader.dtype.itemsize * 2))
    strip_rows = max(
        1,
        min(
            max(OUTPUT_STRIP_ROWS, min(inp.reader.levels[level].block_height or 0, 256)),
            affordable,
            height,
        ),
    )
    output_spec = build_output_spec(
        inp,
        width=width,
        height=height,
        bands=inp.bands,
        dtype=inp.dtype,
        nodata=inp.nodata,
        origin=origin,
        strip_rows=strip_rows,
    )
    writer = temp.open(output_spec)
    for offset in range(0, height, strip_rows):
        rows = min(strip_rows, height - offset)
        if offset > 0:
            progress(min(99, int(100 * offset / height)))
        block = inp.read(column, row + offset, width, rows, level=level)
        writer.write_rows(block.data)
        metrics.windows += 1
    writer.close()
    metrics.bytes_read = inp.bytes_read

    def extract_check(reader: Any) -> dict[str, Any]:
        rows = min(strip_rows, height)
        source = inp.read(column, row, width, rows, level=level)
        decoded = reader.read_window(0, 0, width, rows, level=0)
        matches = bool(np.array_equal(decoded.data, source.data))
        return {
            "sample_rows": int(rows),
            "sample_match": matches,
            "sample_mismatches": int(np.count_nonzero(decoded.data != source.data)),
        }

    return temp, output_spec, extract_check


def _datasets_equal(left: np.ndarray, right: np.ndarray) -> bool:
    if left.shape != right.shape:
        return False
    if np.issubdtype(left.dtype, np.floating) or np.issubdtype(right.dtype, np.floating):
        return bool(np.array_equal(left, right, equal_nan=True))
    return bool(np.array_equal(left, right))


def _strip_rows(
    *, width: int, bands: int, itemsize: int, budget_bytes: int, height: int
) -> int:
    per_row = width * bands * itemsize * 2
    if per_row > budget_bytes:
        raise ProcessingError(
            "PROCESSING_MEMORY_BUDGET",
            "a single output row exceeds the configured memory budget; reduce width or raise the budget",
            {"row_bytes": per_row, "budget_bytes": budget_bytes},
        )
    return max(1, min(OUTPUT_STRIP_ROWS, budget_bytes // max(1, per_row), height))


def _run_mosaic(
    session: Session,
    primary: ProcessingInput,
    storage: StorageBackend,
    parameters: dict[str, Any],
    progress: Callable[[int], None],
    metrics: JobMetrics,
    budget_bytes: int,
    additional_inputs: list[ProcessingInput],
) -> tuple[_TempOutput, GeoTiffSpec, Callable[[Any], dict[str, Any]], list[tuple[str, str]], dict[str, Any]]:
    source_ids = list(parameters.get("sources") or []) or [primary.asset_id]
    inputs: list[ProcessingInput] = []
    ordered_ids: list[str] = []
    for source_id in source_ids:
        if source_id == primary.asset_id:
            inputs.append(primary)
            ordered_ids.append(source_id)
            continue
        asset = session.get(Asset, uuid.UUID(source_id))
        profile = session.get(RasterProfile, uuid.UUID(source_id))
        if asset is None or profile is None:
            raise ProcessingError(
                "PROCESSING_INPUT_MISSING",
                "a mosaic source asset or its raster profile no longer exists",
                {"asset_id": source_id},
            )
        opened = open_processing_input(
            storage,
            asset_id=str(asset.id),
            storage_key=asset.storage_key,
            crs_srid=int(asset.crs_srid or 0),
            transform=profile.transform,
            nodata=profile.nodata,
        )
        additional_inputs.append(opened)
        inputs.append(opened)
        ordered_ids.append(source_id)

    policy = parameters.get("overlap_policy", "first")
    plan = plan_mosaic(
        inputs,
        policy=policy,
        output_nodata=parameters.get("output_nodata"),
        continuous=bool(parameters.get("continuous", False)),
    )
    itemsize = np.dtype(plan.dtype).itemsize
    strip_rows = _strip_rows(
        width=plan.width, bands=plan.bands, itemsize=itemsize,
        budget_bytes=budget_bytes, height=plan.height,
    )
    temp = _TempOutput()
    output_spec = GeoTiffSpec(
        width=plan.width,
        height=plan.height,
        bands=plan.bands,
        dtype=plan.dtype,
        srid=plan.crs_srid,
        origin=plan.origin,
        pixel_size=plan.pixel_size,
        nodata=plan.output_nodata,
        strip_rows=strip_rows,
    )
    try:
        writer = temp.open(output_spec)
        overlap = covered = uncovered = 0
        for row in range(0, plan.height, strip_rows):
            rows = min(strip_rows, plan.height - row)
            if row > 0:
                progress(min(99, int(100 * row / plan.height)))
            window = read_mosaic_window(
                plan, column=0, row=row, width=plan.width, height=rows
            )
            writer.write_rows(window.data)
            overlap += window.overlap_pixels
            covered += window.covered_pixels
            uncovered += window.uncovered_pixels
            metrics.windows += 1
        writer.close()
    except Exception:
        temp.discard()
        raise
    metrics.bytes_read = sum(int(item.bytes_read) for item in inputs)

    def sample_check(reader: Any) -> dict[str, Any]:
        rows = min(strip_rows, plan.height)
        expected = read_mosaic_window(
            plan, column=0, row=0, width=plan.width, height=rows
        ).data
        decoded = reader.read_window(0, 0, plan.width, rows)
        matches = _datasets_equal(decoded.data, expected)
        return {
            "sample_rows": int(rows),
            "sample_match": matches,
            "sample_mismatches": int(np.count_nonzero(decoded.data != expected)),
        }

    extra = {
        "overlap_policy": policy,
        "continuous": bool(plan.continuous),
        "sources": ordered_ids,
        "source_extents": [
            {
                "asset_id": extent.asset_id,
                "column_offset": extent.column_offset,
                "row_offset": extent.row_offset,
                "width": extent.width,
                "height": extent.height,
            }
            for extent in plan.extents
        ],
        "overlap_pixels": overlap,
        "covered_pixels": covered,
        "uncovered_pixels": uncovered,
        "coverage_complete": plan.coverage_complete,
        "origin": list(plan.origin),
        "pixel_size": list(plan.pixel_size),
        "output_nodata": plan.output_nodata,
    }
    lineage = [
        (source_id, f"mosaic {policy} source {index} of {len(ordered_ids)}")
        for index, source_id in enumerate(ordered_ids)
    ]
    return temp, output_spec, sample_check, lineage, extra


def _run_reproject(
    inp: ProcessingInput,
    parameters: dict[str, Any],
    progress: Callable[[int], None],
    metrics: JobMetrics,
    budget_bytes: int,
) -> tuple[_TempOutput, GeoTiffSpec, Callable[[Any], dict[str, Any]], dict[str, Any]]:
    plan = plan_reprojection(
        inp,
        target_srid=int(parameters["target_srid"]),
        resolution=tuple(parameters["resolution"]),
        extent=tuple(parameters["extent"]) if parameters.get("extent") is not None else None,
        method=parameters.get("method", "nearest"),
        categorical=bool(parameters.get("categorical", True)),
        output_nodata=parameters.get("output_nodata"),
    )
    itemsize = inp.reader.dtype.itemsize
    strip_rows = _strip_rows(
        width=plan.width, bands=inp.bands, itemsize=itemsize,
        budget_bytes=budget_bytes, height=plan.height,
    )
    temp = _TempOutput()
    output_spec = GeoTiffSpec(
        width=plan.width,
        height=plan.height,
        bands=inp.bands,
        dtype=inp.dtype,
        srid=plan.target_srid,
        origin=plan.origin,
        pixel_size=plan.pixel_size,
        nodata=plan.nodata,
        strip_rows=strip_rows,
    )
    try:
        writer = temp.open(output_spec)
        for row in range(0, plan.height, strip_rows):
            rows = min(strip_rows, plan.height - row)
            if row > 0:
                progress(min(99, int(100 * row / plan.height)))
            data = reproject_window(
                plan, inp, column=0, row=row, width=plan.width, height=rows
            )
            writer.write_rows(data)
            metrics.windows += 1
        writer.close()
    except Exception:
        temp.discard()
        raise
    metrics.bytes_read = inp.bytes_read

    def sample_check(reader: Any) -> dict[str, Any]:
        rows = min(strip_rows, plan.height)
        expected = reproject_window(
            plan, inp, column=0, row=0, width=plan.width, height=rows
        )
        decoded = reader.read_window(0, 0, plan.width, rows)
        matches = _datasets_equal(decoded.data, expected)
        return {
            "sample_rows": int(rows),
            "sample_match": matches,
            "sample_mismatches": int(np.count_nonzero(decoded.data != expected)),
        }

    extra = {
        "source_crs": f"EPSG:{plan.source_srid}",
        "target_crs": f"EPSG:{plan.target_srid}",
        "transformation": plan.transform.describe(),
        "method": plan.method,
        "categorical": plan.categorical,
        "extent": list(plan.bounds),
        "origin": list(plan.origin),
        "pixel_size": list(plan.pixel_size),
        "output_nodata": plan.nodata,
    }
    return temp, output_spec, sample_check, extra


__all__ = ["JobCancelled", "execute_job"]
