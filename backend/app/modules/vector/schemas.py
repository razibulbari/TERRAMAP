from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class VectorStageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: uuid.UUID
    layer: str | None = Field(default=None, max_length=120)


class VectorSourceOut(BaseModel):
    id: str
    asset_id: str
    layer: str | None
    format: str
    crs: str
    crs_srid: int
    feature_count: int
    geometry_types: dict[str, Any]
    attribute_schema: list[dict[str, Any]]
    dimensions: dict[str, Any]
    source_sha256: str
    spatial_index: bool
    created_at: Any
    validation: dict[str, Any] | None = None


class VectorValidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: uuid.UUID


class VectorQueryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: uuid.UUID
    filters: list[dict[str, Any]] = Field(default_factory=list)
    bbox: list[float] | None = None
    relation: dict[str, Any] | None = None
    sort: list[dict[str, Any]] | None = None
    limit: int = Field(default=100, ge=1, le=5000)
    offset: int = Field(default=0, ge=0)
    include_geometry: bool = True
    crs: str | None = None


class VectorJoinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: uuid.UUID
    target_id: uuid.UUID
    predicate: str = Field(pattern="^(intersects|within|nearest)$")
    attribute_match: list[dict[str, Any]] | None = None
    limit: int = Field(default=100, ge=1, le=5000)
    offset: int = Field(default=0, ge=0)


class VectorJobCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: uuid.UUID
    operation: str = Field(min_length=1, max_length=40)
    parameters: dict[str, Any] = Field(default_factory=dict)
    overlay_crs: str | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=120)


__all__ = [
    "VectorJoinIn",
    "VectorJobCreateIn",
    "VectorQueryIn",
    "VectorSourceOut",
    "VectorStageIn",
    "VectorValidateIn",
]
