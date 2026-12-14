"""Raster processing endpoints.

Every route is authenticated. Creating and cancelling a job needs `job:create`
(curator or admin). Reading a job is limited to its owner, except for an admin.
The responses contain no storage key and no filesystem path.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status as http_status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_actor, require_csrf
from app.db.session import get_session
from app.modules.iam.policy import Actor
from app.modules.processing import service
from app.modules.processing.schemas import (
    JobCreateIn,
    JobListOut,
    JobOut,
    OperationOut,
)
from app.core.errors import AppError, ErrorCode

router = APIRouter(prefix="/processing", tags=["processing"])


@router.get("/operations", response_model=list[OperationOut], summary="Processing operations")
def list_operations(actor: Actor = Depends(get_actor)) -> list[dict]:
    return service.operations_catalogue()


@router.post(
    "/jobs",
    response_model=JobOut,
    status_code=http_status.HTTP_201_CREATED,
    summary="Create a processing job",
    dependencies=[Depends(require_csrf)],
)
def create_job(
    payload: JobCreateIn,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    job = service.create_job(
        session,
        actor=actor,
        asset_id=payload.asset_id,
        operation=payload.operation,
        parameters=payload.parameters,
        backend=payload.backend,
        idempotency_key=payload.idempotency_key,
    )
    session.flush()
    session.refresh(job)
    return service.serialize_job(session, job)


@router.get("/jobs", response_model=JobListOut, summary="List processing jobs")
def list_jobs(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    jobs = service.list_jobs(session, actor=actor, status=status, limit=limit)
    items = [service.serialize_job(session, job) for job in jobs]
    return {"items": items, "count": len(items)}


@router.get("/jobs/{job_id}", response_model=JobOut, summary="Processing job detail")
def get_job(
    job_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    job = service.get_job(session, actor=actor, job_id=job_id)
    return service.serialize_job(session, job)


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=JobOut,
    summary="Request cancellation",
    dependencies=[Depends(require_csrf)],
)
def cancel_job(
    job_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    job = service.cancel_job(session, actor=actor, job_id=job_id)
    session.flush()
    session.refresh(job)
    return service.serialize_job(session, job)


__all__ = ["router"]
