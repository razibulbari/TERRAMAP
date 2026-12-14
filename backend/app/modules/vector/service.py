"""Vector-processing service: staging, jobs, queries, joins, validation.

Authorisation is enforced here, not in the router. Reading or staging a source
requires `analysis:run` plus the licence gate for internal analysis. Creating a
job requires `job:create`. The responses never contain a storage key or a
filesystem path.
"""

from __future__ import annotations

from app.core.config import get_settings

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode, NotFoundError, ValidationError
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
from app.modules.iam.policy import Actor, ApiAction, require
from app.modules.processing.models import DerivedProduct, Job
from app.modules.processing.schemas import JobOut
from app.modules.reference.models import LicensePermission
from app.modules.storage.factory import get_storage
from app.modules.vector import joins, queries, sources, validation
from app.modules.vector.measurement import measurement_plan
from app.modules.vector.models import VectorSource
from app.modules.vector.operations import (
    VectorError,
    get_operation,
    overlay_required,
    validate_parameters,
)
from app.modules.vector.schemas import (
    VectorJoinIn,
    VectorJobCreateIn,
    VectorQueryIn,
    VectorStageIn,
    VectorValidateIn,
)
from app.modules.vector.sources import describe_source, stage_source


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
    from app.modules.iam.policy import resolve_data_permission, DataAction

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


def stage(session: Session, *, payload: VectorStageIn, actor: Actor, ip: str | None = None) -> dict[str, Any]:
    return stage_source(
        session,
        asset_id=payload.asset_id,
        actor=actor,
        layer=payload.layer,
        ip=ip,
        storage=get_storage(),
        settings=get_settings(),
    )


def list_sources(
    session: Session, *, actor: Actor, limit: int = 50
) -> list[dict[str, Any]]:
    """Sources the caller may read, with the analysis gate applied per source."""
    return [
        describe_source(session, source)
        for source in sources.visible_sources(session, actor=actor, limit=limit)
    ]


def get_source_detail(
    session: Session, *, actor: Actor, source_id: uuid.UUID
) -> dict[str, Any]:
    source = sources.readable_source(session, actor=actor, source_id=source_id)
    return describe_source(session, source)


def validate(session: Session, *, payload: VectorValidateIn, actor: Actor, ip: str | None = None) -> dict[str, Any]:
    return validation.validate_source(
        session,
        source_id=payload.source_id,
        actor=actor,
        ip=ip,
    )


def query(session: Session, *, payload: VectorQueryIn, actor: Actor) -> dict[str, Any]:
    return queries.query_features(
        session,
        actor=actor,
        source_id=payload.source_id,
        filters=payload.filters,
        bbox=payload.bbox,
        relation=payload.relation,
        sort=payload.sort,
        limit=payload.limit,
        offset=payload.offset,
        include_geometry=payload.include_geometry,
        crs=payload.crs,
        settings=get_settings(),
    )


def join(session: Session, *, payload: VectorJoinIn, actor: Actor) -> dict[str, Any]:
    return joins.run_join(
        session,
        actor=actor,
        source_id=payload.source_id,
        target_id=payload.target_id,
        predicate=payload.predicate,
        attribute_match=payload.attribute_match,
        limit=payload.limit,
        offset=payload.offset,
        settings=get_settings(),
    )


def create_job(
    session: Session,
    *,
    actor: Actor,
    payload: VectorJobCreateIn,
    ip: str | None = None,
    settings: Settings | None = None,
) -> Job:
    require(actor, ApiAction.JOB_CREATE)
    settings = settings or get_settings()
    source = sources.get_source(session, payload.source_id)
    asset = session.get(Asset, source.asset_id)
    if asset is None:
        raise NotFoundError("source asset not found")
    version = session.get(DatasetVersion, asset.dataset_version_id)
    if version is None:
        raise NotFoundError("asset version not found")
    if not _analysis_allowed(session, version):
        raise AppError(
            code=ErrorCode.DATA_ACCESS_DENIED,
            message="the licence for this version does not allow internal analysis",
            status=403,
        )
    try:
        spec = get_operation(payload.operation)
        parameters = validate_parameters(payload.operation, payload.parameters)
    except VectorError as error:
        raise AppError(
            code=error.code, message=error.message, status=422, errors=[error.detail]
        ) from None

    if overlay_required(payload.operation) and parameters.get("overlay") is not None:
        if payload.overlay_crs is None:
            raise ValidationError(
                "state the CRS of the overlay geometry",
                [{"field": "overlay_crs", "message": "an overlay CRS is required"}],
            )
        declared = payload.overlay_crs.strip().upper()
        if declared not in (f"EPSG:{source.crs_srid}", str(source.crs_srid)):
            raise ValidationError(
                "the overlay CRS does not match the source CRS",
                [
                    {
                        "field": "overlay_crs",
                        "message": f"expected EPSG:{source.crs_srid}, got {payload.overlay_crs}",
                    }
                ],
            )
    # measurement preconditions, so an unsuitable CRS fails at job creation
    try:
        if payload.operation in ("buffer", "simplify"):
            measurement_plan(source.crs_srid, require_projected=True)
        if payload.operation == "buffer_geodesic" and measurement_plan(
            source.crs_srid
        ).mode != "geodesic":
            raise VectorError(
                "VECTOR_MEASUREMENT_MODE_UNSUPPORTED",
                "a geodesic buffer needs EPSG:4326",
                {"srid": source.crs_srid},
            )
        if payload.operation in ("area", "length", "distance"):
            measurement_plan(source.crs_srid)
    except VectorError as error:
        raise AppError(
            code=error.code, message=error.message, status=422, errors=[error.detail]
        ) from None
    if overlay_required(payload.operation) and parameters.get("overlay") is None:
        raise ValidationError(
            "an overlay geometry is required for this operation",
            [{"field": "parameters.overlay", "message": "required"}],
        )

    if payload.idempotency_key:
        existing = session.scalars(
            select(Job).where(Job.idempotency_key == payload.idempotency_key)
        ).first()
        if existing is not None:
            if existing.requested_by != _actor_uuid(actor):
                raise AppError(
                    code=ErrorCode.JOB_CONFLICT,
                    message="the idempotency key belongs to another actor's job",
                    status=409,
                )
            return existing

    job = Job(
        type="vector_process",
        target_type="vector_source",
        target_id=source.id,
        params=parameters,
        priority=100,
        status="queued",
        requested_by=_actor_uuid(actor),
        idempotency_key=payload.idempotency_key,
        operation=payload.operation,
        input_asset_id=asset.id,
        vector_source_id=source.id,
        backend="postgis",
        progress=0,
        max_attempts=settings.processing_max_attempts,
    )
    session.add(job)
    session.flush()
    return job


def _visible_job(session: Session, actor: Actor, job_id: uuid.UUID) -> Job:
    job = session.get(Job, job_id)
    if job is None or job.type != "vector_process":
        raise NotFoundError("job not found")
    if not actor.has_role("admin") and str(job.requested_by) != actor.id:
        raise NotFoundError("job not found")
    return job


def get_job(session: Session, *, actor: Actor, job_id: uuid.UUID) -> Job:
    return _visible_job(session, actor, job_id)


def list_jobs(
    session: Session, *, actor: Actor, status: str | None = None, limit: int = 50
) -> list[Job]:
    query = select(Job).where(Job.type == "vector_process")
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
        "feature_count": product.feature_count,
        "geometry_types": product.geometry_types,
        "crs": f"EPSG:{product.crs_srid}",
        "backend": product.backend,
        "validation_passed": bool((product.validation or {}).get("passed")),
        "status": product.status,
        "unpublished": True,
        "created_at": product.created_at,
    }


def serialize_job(session: Session, job: Job) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "status": job.status,
        "operation": job.operation,
        "source_id": str(job.vector_source_id) if job.vector_source_id else None,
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
    "get_job",
    "get_source_detail",
    "join",
    "list_jobs",
    "list_sources",
    "query",
    "serialize_job",
    "stage",
    "validate",
]
