"""Curator endpoints.

Every route needs an authenticated actor, and the service applies the API
authorisation policy (`permission:decide`, `version:write`, `version:publish`).
Every state-changing route also needs the double-submit CSRF header.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.v1.deps import get_actor, require_csrf
from app.db.session import get_session
from app.modules.catalog import curation
from app.modules.catalog.schemas import (
    CurationDatasetOut,
    LayerCreateIn,
    LayerCreateOut,
    LicenceCurationOut,
    LicenceEvidenceIn,
    LicencePermissionIn,
    LicenceReviewIn,
    PublishResultOut,
    ValidationResultOut,
    VersionPermissionIn,
)
from app.modules.iam.policy import Actor, ApiAction, require

router = APIRouter(prefix="/curation", tags=["curation"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/licences", response_model=list[LicenceCurationOut], summary="List licences")
def list_licences(
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> list[LicenceCurationOut]:
    require(actor, ApiAction.PERMISSION_DECIDE)
    return curation.list_licences(session)


@router.post(
    "/licences/{code}/review",
    response_model=LicenceCurationOut,
    summary="Record a licence review decision",
    dependencies=[Depends(require_csrf)],
)
def review_licence(
    code: str,
    payload: LicenceReviewIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> LicenceCurationOut:
    return curation.review_licence(
        session,
        code=code,
        review_status=payload.review_status,
        note=payload.note,
        evidence_reference=payload.evidence_reference,
        actor=actor,
        ip=_ip(request),
    )


@router.post(
    "/licences/{code}/evidence",
    response_model=LicenceCurationOut,
    summary="Record cited licence evidence without deciding the licence",
    dependencies=[Depends(require_csrf)],
)
def record_licence_evidence(
    code: str,
    payload: LicenceEvidenceIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> LicenceCurationOut:
    return curation.record_licence_evidence(
        session, code=code, payload=payload, actor=actor, ip=_ip(request)
    )


@router.put(
    "/licences/{code}/permissions/{action}",
    response_model=LicenceCurationOut,
    summary="Decide one licence permission",
    dependencies=[Depends(require_csrf)],
)
def decide_licence_permission(
    code: str,
    action: str,
    payload: LicencePermissionIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> LicenceCurationOut:
    return curation.decide_licence_permission(
        session,
        code=code,
        action=action,
        allowed=payload.allowed,
        condition_text=payload.condition_text,
        evidence_reference=payload.evidence_reference,
        actor=actor,
        ip=_ip(request),
    )


@router.get("/datasets", response_model=list[CurationDatasetOut], summary="Datasets and their versions")
def list_datasets(
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> list[CurationDatasetOut]:
    require(actor, ApiAction.PERMISSION_DECIDE)
    return curation.list_datasets(session)


@router.put(
    "/datasets/{slug}/versions/{label}/permissions/{action}",
    summary="Decide one version permission override",
    dependencies=[Depends(require_csrf)],
)
def decide_version_permission(
    slug: str,
    label: str,
    action: str,
    payload: VersionPermissionIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    return curation.decide_version_permission(
        session,
        slug=slug,
        label=label,
        action=action,
        allowed=payload.allowed,
        reason=payload.reason,
        evidence_reference=payload.evidence_reference,
        actor=actor,
        ip=_ip(request),
    )


@router.post(
    "/datasets/{slug}/versions/{label}/validate",
    response_model=ValidationResultOut,
    summary="Run the validation gates",
    dependencies=[Depends(require_csrf)],
)
def validate_version(
    slug: str,
    label: str,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> ValidationResultOut:
    return curation.validate_version(session, slug=slug, label=label, actor=actor, ip=_ip(request))


@router.post(
    "/datasets/{slug}/versions/{label}/publish",
    response_model=PublishResultOut,
    summary="Publish a validated version",
    dependencies=[Depends(require_csrf)],
)
def publish_version(
    slug: str,
    label: str,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> PublishResultOut:
    return curation.publish_version(session, slug=slug, label=label, actor=actor, ip=_ip(request))


@router.post(
    "/datasets/{slug}/versions/{label}/layers",
    response_model=LayerCreateOut,
    status_code=201,
    summary="Create a published MapLibre vector layer for a published version",
    dependencies=[Depends(require_csrf)],
)
def create_vector_layer(
    slug: str,
    label: str,
    payload: LayerCreateIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> LayerCreateOut:
    return curation.create_vector_layer(
        session, slug=slug, label=label, payload=payload, actor=actor, ip=_ip(request)
    )
