"""Creating, reading and cancelling processing jobs.

Authorisation is enforced here, not in the router:

- creating or cancelling a job needs the `job:create` API action, which the
  curator and admin roles hold;
- reading a job needs an authenticated actor, and an actor sees only their own
  jobs unless they are an admin;
- the source asset's licence must allow `internal_analysis`. Processing a raster
  is analysis, so a version that denies analysis cannot be processed.

The service never returns a storage key or a filesystem path.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode, NotFoundError
from app.modules.catalog.models import (
    Asset,
    Dataset,
    DatasetVersion,
    RasterProfile,
    VersionPermission,
)
from app.modules.reference.models import LicensePermission
from app.modules.iam.policy import (
    Actor,
    ApiAction,
    DataAction,
    require,
    resolve_data_permission,
)
from app.modules.processing.models import DerivedProduct, Job
from app.modules.processing.operations import (
    OPERATIONS,
    ProcessingError,
    SUPPORTED_DTYPES,
    get_operation,
    validate_parameters,
)

ELIGIBLE_FORMATS = ("GEOTIFF", "COG", "TIFF")
ERROR_STATUS = {}


def operations_catalogue() -> list[dict[str, Any]]:
    return [OPERATIONS[name].describe() for name in sorted(OPERATIONS)]


def _analysis_decision(session: Session, version: DatasetVersion) -> bool:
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


def _actor_uuid(actor: Actor) -> uuid.UUID:
    try:
        return uuid.UUID(actor.id)
    except ValueError:
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message="the actor identifier is not a job owner",
            status=403,
        ) from None


def _allowed_backend(requested: str | None, settings: Settings) -> str:
    backend = requested or settings.raster_statistics_backend
    if backend not in ("numpy", "rust"):
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="backend must be 'numpy' or 'rust'",
            status=422,
        )
    if backend == "rust":
        from app.modules.ingestion import accelerator

        if not accelerator.is_available():
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message=(
                    "the rust backend was requested but the extension is not "
                    "installed; the pipeline will not switch backends silently"
                ),
                status=422,
            )
    return backend


def _additional_mosaic_source(session: Session, asset_id: uuid.UUID) -> Asset:
    """Validate one extra mosaic source with the same gates as the primary."""
    asset = session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    if asset.role != "raw":
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="only a raw source asset can be processed",
            status=422,
        )
    if str(asset.format).upper() not in ELIGIBLE_FORMATS:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message=f"processing does not read {asset.format} assets",
            status=422,
        )
    version = session.get(DatasetVersion, asset.dataset_version_id)
    if version is None:
        raise NotFoundError("asset version not found")
    if not _analysis_decision(session, version):
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message="the licence for a mosaic source version does not allow internal analysis",
            status=403,
        )
    profile = session.get(RasterProfile, asset.id)
    if profile is None:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="a mosaic source has no raster profile and cannot be processed",
            status=422,
        )
    if profile.dtype not in SUPPORTED_DTYPES:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message=f"the processing pipeline does not support {profile.dtype} samples",
            status=422,
        )
    if asset.crs_srid is None:
        raise AppError(
            code=ErrorCode.CRS_UNKNOWN,
            message="a mosaic source has no declared CRS; processing never assumes one",
            status=422,
        )
    return asset


def create_job(
    session: Session,
    *,
    actor: Actor,
    asset_id: uuid.UUID,
    operation: str,
    parameters: dict[str, Any] | None,
    backend: str | None = None,
    idempotency_key: str | None = None,
    settings: Settings | None = None,
) -> Job:
    require(actor, ApiAction.JOB_CREATE)
    settings = settings or get_settings()
    try:
        spec = get_operation(operation)
        normalized = validate_parameters(operation, parameters)
    except ProcessingError as error:
        raise AppError(
            code=error.code, message=error.message, status=422, errors=[error.detail]
        ) from None

    if idempotency_key:
        existing = session.scalars(
            select(Job).where(Job.idempotency_key == idempotency_key)
        ).first()
        if existing is not None:
            if existing.requested_by != _actor_uuid(actor):
                raise AppError(
                    code=ErrorCode.JOB_CONFLICT,
                    message="the idempotency key belongs to another actor's job",
                    status=409,
                )
            return existing

    asset = session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    if asset.role != "raw":
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="only a raw source asset can be processed",
            status=422,
        )
    if str(asset.format).upper() not in ELIGIBLE_FORMATS:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message=f"processing does not read {asset.format} assets",
            status=422,
        )
    version = session.get(DatasetVersion, asset.dataset_version_id)
    if version is None:
        raise NotFoundError("asset version not found")
    if not _analysis_decision(session, version):
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message="the licence for this version does not allow internal analysis",
            status=403,
        )
    profile = session.get(RasterProfile, asset.id)
    if profile is None:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message="the asset has no raster profile and cannot be processed",
            status=422,
        )
    if profile.dtype not in SUPPORTED_DTYPES:
        raise AppError(
            code=ErrorCode.VALIDATION_FAILED,
            message=f"the processing pipeline does not support {profile.dtype} samples",
            status=422,
        )
    if asset.crs_srid is None:
        raise AppError(
            code=ErrorCode.CRS_UNKNOWN,
            message="the asset has no declared CRS; processing never assumes one",
            status=422,
        )

    if operation == "mosaic":
        listed = [uuid.UUID(item) for item in normalized.get("sources", [])]
        if not listed:
            listed = [asset.id]
        if asset.id not in listed:
            raise AppError(
                code=ErrorCode.VALIDATION_FAILED,
                message="the mosaic sources list must include the job asset id",
                status=422,
            )
        for other_id in listed:
            if other_id != asset.id:
                _additional_mosaic_source(session, other_id)

    chosen_backend = _allowed_backend(backend, settings)

    job = Job(
        type="raster_process",
        target_type="asset",
        target_id=asset.id,
        params=normalized,
        priority=100,
        status="queued",
        requested_by=_actor_uuid(actor),
        idempotency_key=idempotency_key,
        operation=operation,
        input_asset_id=asset.id,
        backend=chosen_backend,
        progress=0,
        max_attempts=settings.processing_max_attempts,
    )
    session.add(job)
    session.flush()
    return job


def _visible_job(session: Session, actor: Actor, job_id: uuid.UUID) -> Job:
    job = session.get(Job, job_id)
    if job is None or job.type != "raster_process":
        raise NotFoundError("job not found")
    if not actor.has_role("admin") and str(job.requested_by) != actor.id:
        # Do not confirm that another actor's job exists.
        raise NotFoundError("job not found")
    return job


def get_job(session: Session, *, actor: Actor, job_id: uuid.UUID) -> Job:
    return _visible_job(session, actor, job_id)


def list_jobs(
    session: Session, *, actor: Actor, status: str | None = None, limit: int = 50
) -> list[Job]:
    query = select(Job).where(Job.type == "raster_process")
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
    query = query.order_by(Job.created_at.desc()).limit(max(1, min(limit, 200)))
    return list(session.scalars(query).all())


def cancel_job(session: Session, *, actor: Actor, job_id: uuid.UUID) -> Job:
    require(actor, ApiAction.JOB_CREATE)
    job = _visible_job(session, actor, job_id)
    if job.status in ("succeeded", "failed", "cancelled"):
        raise AppError(
            code=ErrorCode.JOB_CONFLICT,
            message=f"the job is already {job.status} and cannot be cancelled",
            status=409,
        )
    from datetime import UTC, datetime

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


def derived_summary(session: Session, job_id: uuid.UUID) -> dict[str, Any] | None:
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job_id)
    ).first()
    if product is None:
        return None
    return {
        "id": str(product.id),
        "operation": product.operation,
        "operation_version": product.operation_version,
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
        "validation_passed": bool(product.validation.get("passed", False)),
        "status": product.status,
        "unpublished": True,
        "created_at": product.created_at,
    }


def serialize_job(session: Session, job: Job) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "status": job.status,
        "operation": job.operation,
        "asset_id": str(job.input_asset_id) if job.input_asset_id else None,
        "parameters": job.params or {},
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


__all__ = [
    "cancel_job",
    "create_job",
    "derived_summary",
    "get_job",
    "list_jobs",
    "operations_catalogue",
    "serialize_job",
]
