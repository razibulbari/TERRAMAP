"""Dataset catalogue read endpoints.

Every endpoint applies the licence gate inside the service. A dataset the
caller may not see returns 404, so the response cannot be used to probe for
restricted records.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.deps import get_optional_actor
from app.db.session import get_session
from app.modules.catalog import service
from app.modules.catalog.schemas import (
    AssetOut,
    DatasetDetailOut,
    DatasetListOut,
    PermissionSetOut,
    VersionListOut,
    VersionOut,
)
from app.modules.iam.policy import Actor

router = APIRouter(prefix="/datasets", tags=["catalog"])


@router.get("", response_model=DatasetListOut, summary="List datasets")
def list_datasets(
    domain: str | None = Query(default=None, description="admin|physical|hydrology|environmental|human"),
    region_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default="active"),
    access_route: str | None = Query(default=None),
    legacy_code: str | None = Query(default=None, max_length=24),
    format: str | None = Query(default=None, max_length=32, description="asset format filter"),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=service.DEFAULT_LIMIT, ge=1, le=service.MAX_LIMIT),
    cursor: str | None = Query(default=None),
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> DatasetListOut:
    return service.list_datasets(
        session,
        service.DatasetQuery(
            domain=domain,
            region_id=region_id,
            status=status,
            access_route=access_route,
            legacy_code=legacy_code,
            format=format,
            q=q,
            limit=limit,
            cursor=cursor,
        ),
        actor,
    )


@router.get("/{slug}", response_model=DatasetDetailOut, summary="Get a dataset")
def get_dataset(
    slug: str,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> DatasetDetailOut:
    return service.get_dataset(session, slug, actor)


@router.get("/{slug}/versions", response_model=VersionListOut, summary="List versions")
def list_versions(
    slug: str,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> VersionListOut:
    return service.list_versions(session, slug, actor)


@router.get("/{slug}/versions/{label}", response_model=VersionOut, summary="Get a version")
def get_version(
    slug: str,
    label: str,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> VersionOut:
    return service.get_version(session, slug, label, actor)


@router.get(
    "/{slug}/versions/{label}/assets",
    response_model=list[AssetOut],
    summary="List assets of a version",
)
def list_assets(
    slug: str,
    label: str,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> list[AssetOut]:
    return service.list_assets(session, slug, label, actor)


@router.get(
    "/{slug}/versions/{label}/permissions",
    response_model=PermissionSetOut,
    summary="Effective permissions of a version",
)
def get_permissions(
    slug: str,
    label: str,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> PermissionSetOut:
    return service.get_permissions(session, slug, label, actor)
