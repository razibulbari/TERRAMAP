"""Region read endpoints. Public: regions are reference geography."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.modules.regions import service
from app.modules.regions.schemas import RegionHierarchyOut, RegionListOut, RegionOut

router = APIRouter(prefix="/regions", tags=["regions"])


@router.get("", response_model=RegionListOut, summary="List regions")
def list_regions(
    level: str | None = Query(default=None, description="country|division|district|upazila|city_thana|union|ward"),
    parent_id: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200, description="name search"),
    include_historical: bool = Query(default=False),
    limit: int = Query(default=service.DEFAULT_LIMIT, ge=1, le=service.MAX_LIMIT),
    cursor: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> RegionListOut:
    return service.list_regions(
        session,
        service.RegionQuery(
            level=level,
            parent_id=parent_id,
            q=q,
            limit=limit,
            cursor=cursor,
            include_historical=include_historical,
        ),
    )


@router.get("/{region_id}", response_model=RegionOut, summary="Get a region")
def get_region(region_id: uuid.UUID, session: Session = Depends(get_session)) -> RegionOut:
    return service.get_region(session, region_id)


@router.get("/{region_id}/children", response_model=RegionListOut, summary="Child regions")
def get_children(region_id: uuid.UUID, session: Session = Depends(get_session)) -> RegionListOut:
    return service.list_children(session, region_id)


@router.get("/{region_id}/hierarchy", response_model=RegionHierarchyOut, summary="Region hierarchy")
def get_hierarchy(
    region_id: uuid.UUID, session: Session = Depends(get_session)
) -> RegionHierarchyOut:
    return service.get_hierarchy(session, region_id)
