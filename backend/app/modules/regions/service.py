"""Region read service.

Regions are reference geography, not licensed data. They are readable
without authentication. A region with boundary_status = 'none' has no
geometry yet; it is still readable, and the response says so.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.regions.models import REGION_LEVELS, Region
from app.modules.regions.schemas import RegionHierarchyOut, RegionListOut, RegionOut

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


@dataclass(frozen=True, slots=True)
class RegionQuery:
    level: str | None = None
    parent_id: uuid.UUID | None = None
    q: str | None = None
    limit: int = DEFAULT_LIMIT
    cursor: str | None = None
    include_historical: bool = False


def _to_out(region: Region) -> RegionOut:
    return RegionOut(
        id=region.id,
        parent_id=region.parent_id,
        level=region.level,
        code=region.code,
        name=region.name,
        name_local=region.name_local,
        boundary_status=region.boundary_status,
        analysis_srid=region.analysis_srid,
        crs="EPSG:4326" if region.geom is not None else None,
        bbox=None,
        path=region.path,
        is_current=region.is_current,
        valid_from=region.valid_from,
        valid_to=region.valid_to,
    )


def _apply_filters(stmt: Select, query: RegionQuery) -> Select:
    if query.level is not None:
        if query.level not in REGION_LEVELS:
            raise ValidationError(
                "unknown level",
                [{"field": "level", "message": f"must be one of {', '.join(REGION_LEVELS)}"}],
            )
        stmt = stmt.where(Region.level == query.level)
    if query.parent_id is not None:
        stmt = stmt.where(Region.parent_id == query.parent_id)
    if query.q:
        pattern = f"%{query.q.strip()}%"
        stmt = stmt.where(or_(Region.name.ilike(pattern), Region.name_local.ilike(pattern)))
    if not query.include_historical:
        stmt = stmt.where(Region.is_current.is_(True))
    return stmt


def list_regions(session: Session, query: RegionQuery) -> RegionListOut:
    limit = max(1, min(query.limit, MAX_LIMIT))
    cursor = decode_cursor(query.cursor)

    stmt = _apply_filters(select(Region), query)
    total = session.scalar(
        _apply_filters(select(func.count()).select_from(Region), query)
    )

    if cursor:
        last_name = cursor.get("name")
        last_id = cursor.get("id")
        if not isinstance(last_name, str) or not isinstance(last_id, str):
            raise ValidationError("cursor is not valid")
        stmt = stmt.where(
            or_(
                Region.name > last_name,
                (Region.name == last_name) & (Region.id > uuid.UUID(last_id)),
            )
        )

    stmt = stmt.order_by(Region.name, Region.id).limit(limit + 1)
    rows = list(session.scalars(stmt).all())

    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor({"name": rows[-1].name, "id": str(rows[-1].id)})

    return RegionListOut(
        items=[_to_out(region) for region in rows],
        next_cursor=next_cursor,
        total_estimate=total,
    )


def get_region(session: Session, region_id: uuid.UUID) -> RegionOut:
    region = session.get(Region, region_id)
    if region is None:
        raise NotFoundError("region not found")
    return _to_out(region)


def list_children(session: Session, region_id: uuid.UUID) -> RegionListOut:
    if session.get(Region, region_id) is None:
        raise NotFoundError("region not found")
    return list_regions(session, RegionQuery(parent_id=region_id, limit=MAX_LIMIT))


def get_hierarchy(session: Session, region_id: uuid.UUID) -> RegionHierarchyOut:
    region = session.get(Region, region_id)
    if region is None:
        raise NotFoundError("region not found")

    ancestors: list[Region] = []
    current = region
    guard = 0
    while current.parent_id is not None and guard < 20:
        parent = session.get(Region, current.parent_id)
        if parent is None:
            break
        ancestors.append(parent)
        current = parent
        guard += 1
    ancestors.reverse()

    children = list(
        session.scalars(
            select(Region)
            .where(Region.parent_id == region.id, Region.is_current.is_(True))
            .order_by(Region.name)
        ).all()
    )

    return RegionHierarchyOut(
        region=_to_out(region),
        ancestors=[_to_out(item) for item in ancestors],
        children=[_to_out(item) for item in children],
    )
