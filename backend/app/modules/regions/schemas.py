"""Region response models. Coordinates are lon, lat (RFC 7946 order)."""

from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel, Field


class RegionOut(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    level: str
    code: str | None
    name: str
    name_local: str | None
    boundary_status: str
    analysis_srid: int | None = Field(description="Projected CRS used for measurement")
    crs: str | None = Field(default=None, description="EPSG code of the stored geometry")
    axis_order: str = "lon,lat"
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    path: str | None
    is_current: bool
    valid_from: date | None
    valid_to: date | None


class RegionNode(RegionOut):
    children_count: int = 0


class RegionListOut(BaseModel):
    items: list[RegionOut]
    next_cursor: str | None
    total_estimate: int | None


class RegionHierarchyOut(BaseModel):
    region: RegionOut
    ancestors: list[RegionOut] = Field(default_factory=list)
    children: list[RegionOut] = Field(default_factory=list)
    axis_order: str = "lon,lat"
