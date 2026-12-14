"""Vector processing endpoints (Mission 015).

All routes are authenticated. Staging, querying, joining and validating require
`analysis:run` (analyst, curator or admin). Creating or cancelling a job
requires `job:create` (curator or admin). Every mutation is CSRF-protected.
The responses contain no storage key and no filesystem path.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status as http_status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_actor, require_csrf
from app.db.session import get_session
from app.modules.iam.policy import Actor
from app.modules.vector import service
from app.modules.vector.schemas import (
    VectorJoinIn,
    VectorJobCreateIn,
    VectorQueryIn,
    VectorSourceOut,
    VectorStageIn,
    VectorValidateIn,
)

router = APIRouter(prefix="/vector", tags=["vector"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/operations", summary="Vector operations")
def list_operations(actor: Actor = Depends(get_actor)) -> list[dict]:
    from app.modules.iam.policy import ApiAction, require
    from app.modules.vector.operations import catalogue

    require(actor, ApiAction.ANALYSIS_RUN)
    return catalogue()


@router.post(
    "/sources",
    response_model=VectorSourceOut,
    status_code=http_status.HTTP_201_CREATED,
    summary="Stage a raw vector asset layer into PostGIS",
    dependencies=[Depends(require_csrf)],
)
def stage_source(
    payload: VectorStageIn,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    result = service.stage(session, payload=payload, actor=actor, ip=_ip(request))
    session.commit()
    return result


@router.get("/sources", summary="List staged vector sources")
def list_sources(
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    items = service.list_sources(session, actor=actor, limit=limit)
    return {"items": items, "count": len(items)}


@router.get("/sources/{source_id}", response_model=VectorSourceOut, summary="Vector source detail")
def read_source(
    source_id: uuid.UUID,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    return service.get_source_detail(session, actor=actor, source_id=source_id)


@router.post(
    "/validation",
    summary="Validate a staged vector source",
    dependencies=[Depends(require_csrf)],
)
def validate_source(
    payload: VectorValidateIn,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    result = service.validate(session, payload=payload, actor=actor, ip=_ip(request))
    session.commit()
    return result


@router.post("/queries", summary="Run a parameterised vector query")
def run_query(
    payload: VectorQueryIn,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    return service.query(session, payload=payload, actor=actor)


@router.post("/joins", summary="Run a spatial join")
def run_join(
    payload: VectorJoinIn,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    return service.join(session, payload=payload, actor=actor)


@router.post(
    "/jobs",
    status_code=http_status.HTTP_201_CREATED,
    summary="Create a vector processing job",
    dependencies=[Depends(require_csrf)],
)
def create_job(
    payload: VectorJobCreateIn,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    job = service.create_job(session, actor=actor, payload=payload, ip=_ip(request))
    session.flush()
    session.refresh(job)
    return service.serialize_job(session, job)


@router.get("/jobs", summary="List vector processing jobs")
def list_jobs(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    jobs = service.list_jobs(session, actor=actor, status=status, limit=limit)
    items = [service.serialize_job(session, job) for job in jobs]
    return {"items": items, "count": len(items)}


@router.get("/jobs/{job_id}", summary="Vector processing job detail")
def get_job(
    job_id: uuid.UUID,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    job = service.get_job(session, actor=actor, job_id=job_id)
    return service.serialize_job(session, job)


@router.post(
    "/jobs/{job_id}/cancel",
    summary="Request cancellation",
    dependencies=[Depends(require_csrf)],
)
def cancel_job(
    job_id: uuid.UUID,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    job = service.cancel_job(session, actor=actor, job_id=job_id)
    session.flush()
    session.refresh(job)
    return service.serialize_job(session, job)


__all__ = ["router"]
