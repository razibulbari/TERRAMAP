"""Temporal GIS and pilot-admission endpoints (Mission 024)."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, Request, status as http_status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_actor, get_optional_actor, require_csrf
from app.db.session import get_session
from app.modules.iam.policy import Actor
from app.modules.temporal import service
from app.modules.temporal.schemas import (
    ObservationDateQueryOut,
    PilotAdmissionCreateIn,
    PilotAdmissionOut,
    PilotCandidateCreateIn,
    PilotCandidateOut,
    PilotDecisionIn,
    PilotReadinessOut,
    TemporalDatasetDetailOut,
    TemporalDatasetSummaryOut,
    TemporalJobCreateIn,
    TemporalOperationOut,
)

router = APIRouter(prefix="/temporal", tags=["temporal"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get(
    "/operations",
    response_model=list[TemporalOperationOut],
    summary="Temporal analysis operations",
)
def list_operations(actor: Actor = Depends(get_actor)) -> list[dict]:
    return service.operations_catalogue()


@router.get(
    "/datasets",
    response_model=list[TemporalDatasetSummaryOut],
    summary="Discover temporal datasets visible to the caller",
)
def list_temporal_datasets(
    start: date | None = Query(default=None, description="Observation overlap start date"),
    end: date | None = Query(default=None, description="Observation overlap end date"),
    domain: str | None = Query(default=None, max_length=24),
    q: str | None = Query(default=None, max_length=200),
    include_unknown: bool = Query(default=True),
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> list[TemporalDatasetSummaryOut]:
    return service.list_temporal_datasets(
        session,
        actor,
        start=start,
        end=end,
        domain=domain,
        q=q,
        include_unknown=include_unknown,
    )


@router.get(
    "/datasets/{slug}",
    response_model=TemporalDatasetDetailOut,
    summary="Temporal observations, versions and gaps for one dataset",
)
def temporal_dataset_detail(
    slug: str,
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> TemporalDatasetDetailOut:
    return service.temporal_dataset_detail(session, slug, actor, start=start, end=end)


@router.get(
    "/datasets/{slug}/observations",
    response_model=ObservationDateQueryOut,
    summary="Published versions whose observation period covers one date",
)
def observations_on_date(
    slug: str,
    on: date = Query(alias="date", description="Requested observation date (YYYY-MM-DD)"),
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> ObservationDateQueryOut:
    return service.observations_on_date(session, slug, on, actor)


@router.post(
    "/jobs",
    status_code=http_status.HTTP_201_CREATED,
    summary="Create a reproducible temporal analysis job",
    dependencies=[Depends(require_csrf)],
)
def create_temporal_job(
    payload: TemporalJobCreateIn,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    job = service.create_job(session, actor=actor, payload=payload)
    session.commit()
    session.refresh(job)
    return service.serialize_job(session, job)


@router.get("/jobs", summary="List the caller's temporal jobs")
def list_temporal_jobs(
    status: str | None = Query(default=None),
    operation: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    jobs = service.list_jobs(
        session, actor=actor, status=status, operation=operation, limit=limit
    )
    items = [service.serialize_job(session, job) for job in jobs]
    return {"items": items, "count": len(items)}


@router.get("/jobs/{job_id}", summary="Temporal job detail")
def get_temporal_job(
    job_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    job = service.get_job(session, actor=actor, job_id=job_id)
    return service.serialize_job(session, job)


@router.post(
    "/jobs/{job_id}/cancel",
    summary="Request cancellation of a temporal job",
    dependencies=[Depends(require_csrf)],
)
def cancel_temporal_job(
    job_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    job = service.cancel_job(session, actor=actor, job_id=job_id)
    session.commit()
    session.refresh(job)
    return service.serialize_job(session, job)


@router.get(
    "/jobs/{job_id}/result",
    summary="Download the structured result of a succeeded temporal job",
)
def get_temporal_result(
    job_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict:
    return service.job_result(session, actor=actor, job_id=job_id)


@router.get(
    "/pilot-admissions",
    response_model=list[PilotAdmissionOut],
    summary="List real-data pilot admissions (curator/admin)",
)
def list_pilot_admissions(
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> list[PilotAdmissionOut]:
    return service.list_pilot_admissions(session, actor)


@router.post(
    "/pilot-admissions",
    response_model=PilotAdmissionOut,
    status_code=http_status.HTTP_201_CREATED,
    summary="Request a default-deny real-data pilot admission",
    dependencies=[Depends(require_csrf)],
)
def create_pilot_admission(
    payload: PilotAdmissionCreateIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> PilotAdmissionOut:
    result = service.create_pilot_admission(
        session, actor=actor, payload=payload, ip=_ip(request)
    )
    session.commit()
    return result


@router.post(
    "/pilot-admissions/{admission_id}/decision",
    response_model=PilotAdmissionOut,
    summary="Approve, reject or revoke a pilot admission (curator/admin)",
    dependencies=[Depends(require_csrf)],
)
def decide_pilot_admission(
    admission_id: uuid.UUID,
    payload: PilotDecisionIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> PilotAdmissionOut:
    result = service.decide_pilot_admission(
        session, actor=actor, admission_id=admission_id, payload=payload, ip=_ip(request)
    )
    session.commit()
    return result


@router.get(
    "/pilot-candidates",
    response_model=list[PilotCandidateOut],
    summary="List registered real-data pilot candidates (curator/admin)",
)
def list_pilot_candidates(
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> list[PilotCandidateOut]:
    return service.list_pilot_candidates(session, actor)


@router.post(
    "/pilot-candidates",
    response_model=PilotCandidateOut,
    status_code=http_status.HTTP_201_CREATED,
    summary="Register a candidate package and evaluate its technical evidence",
    dependencies=[Depends(require_csrf)],
)
def register_pilot_candidate(
    payload: PilotCandidateCreateIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> PilotCandidateOut:
    result = service.register_pilot_candidate(
        session, actor=actor, payload=payload, ip=_ip(request)
    )
    session.commit()
    return result


@router.get(
    "/pilot-candidates/{candidate_id}/readiness",
    response_model=PilotReadinessOut,
    summary="Show technical, licence, approval, ingestion and publication readiness stages",
)
def get_pilot_candidate_readiness(
    candidate_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> PilotReadinessOut:
    return service.pilot_candidate_readiness(session, actor=actor, candidate_id=candidate_id)


@router.post(
    "/pilot-candidates/{candidate_id}/request-admission",
    response_model=PilotAdmissionOut,
    status_code=http_status.HTTP_201_CREATED,
    summary="Request an exact-binding pilot admission from a qualified candidate",
    dependencies=[Depends(require_csrf)],
)
def request_admission_from_candidate(
    candidate_id: uuid.UUID,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> PilotAdmissionOut:
    result = service.request_admission_from_candidate(
        session, actor=actor, candidate_id=candidate_id, ip=_ip(request)
    )
    session.commit()
    return result


__all__ = ["router"]
