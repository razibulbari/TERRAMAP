"""Authenticated version management endpoints (Mission 014).

Routes follow the existing API conventions: the curation prefix for dataset
administration, a top-level resource for a version by id.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, status as http_status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_actor, require_csrf
from app.db.session import get_session
from app.modules.catalog import curation
from app.modules.catalog.versions import (
    adopt_product,
    create_version,
    latest_validation,
    manifest_completeness,
    set_asset_manifest,
    version_detail,
)
from app.modules.catalog.schemas import PublishResultOut, ValidationResultOut
from app.modules.catalog.version_schemas import (
    AdoptIn,
    AdoptResultOut,
    AssetManifestIn,
    VersionCreateIn,
    VersionDetailOut,
)
from app.modules.iam.policy import Actor

router = APIRouter(tags=["versions"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post(
    "/curation/datasets/{slug}/versions",
    response_model=VersionDetailOut,
    status_code=http_status.HTTP_201_CREATED,
    summary="Create a draft dataset version",
    dependencies=[Depends(require_csrf)],
)
def create_dataset_version(
    slug: str,
    payload: VersionCreateIn,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> VersionDetailOut:
    version = create_version(
        session, slug=slug, payload=payload, actor=actor, ip=_ip(request)
    )
    session.commit()
    return version_detail(session, version_id=version.id, actor=actor)


@router.get("/versions/{version_id}", response_model=VersionDetailOut, summary="Version detail")
def read_version(
    version_id: uuid.UUID,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> VersionDetailOut:
    return version_detail(session, version_id=version_id, actor=actor)


@router.put(
    "/versions/{version_id}/asset-manifest",
    response_model=VersionDetailOut,
    summary="Set the expected asset manifest for a draft version",
    dependencies=[Depends(require_csrf)],
)
def put_asset_manifest(
    version_id: uuid.UUID,
    payload: AssetManifestIn,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> VersionDetailOut:
    detail = set_asset_manifest(
        session, version_id=version_id, payload=payload, actor=actor, ip=_ip(request)
    )
    session.commit()
    return detail


@router.get(
    "/versions/{version_id}/completeness", summary="Version completeness and lifecycle"
)
def read_completeness(
    version_id: uuid.UUID,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    return manifest_completeness(session, version_id=version_id, actor=actor)


@router.post(
    "/versions/{version_id}/assets/adopt",
    response_model=AdoptResultOut,
    status_code=http_status.HTTP_201_CREATED,
    summary="Adopt a validated derived product",
    dependencies=[Depends(require_csrf)],
)
def adopt_derived_product(
    version_id: uuid.UUID,
    payload: AdoptIn,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> AdoptResultOut:
    result = adopt_product(
        session,
        version_id=version_id,
        product_id=payload.product_id,
        actor=actor,
        note=payload.note,
        ip=_ip(request),
    )
    session.commit()
    return result


@router.post(
    "/versions/{version_id}/validate",
    response_model=ValidationResultOut,
    summary="Validate a dataset version and its adopted artifacts",
    dependencies=[Depends(require_csrf)],
)
def validate_dataset_version(
    version_id: uuid.UUID,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> ValidationResultOut:
    detail = version_detail(session, version_id=version_id, actor=actor)
    result = curation.validate_version(
        session,
        slug=detail.dataset,
        label=detail.label,
        actor=actor,
        ip=_ip(request),
    )
    session.commit()
    return result


@router.get("/versions/{version_id}/validation", summary="Latest validation run")
def read_validation(
    version_id: uuid.UUID,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    return latest_validation(session, version_id=version_id, actor=actor)


@router.post(
    "/versions/{version_id}/publish",
    response_model=PublishResultOut,
    summary="Publish through the existing curation gate",
    dependencies=[Depends(require_csrf)],
)
def publish_dataset_version(
    version_id: uuid.UUID,
    request: Request,
    session: Session = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> PublishResultOut:
    """Publish through the existing curation gate; no separate publish logic."""
    detail = version_detail(session, version_id=version_id, actor=actor)
    result = curation.publish_version(
        session,
        slug=detail.dataset,
        label=detail.label,
        actor=actor,
        ip=_ip(request),
    )
    session.commit()
    return result
