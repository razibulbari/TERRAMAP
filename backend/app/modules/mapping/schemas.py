"""Map layer response models.

Three facts are kept apart on purpose:
- what the dataset is (scientific record, licence, version, CRS);
- what the layer is (a derived publication artifact with a tile mode);
- what a client may do with it right now (`renderable` and a reason).

A null field means "not recorded". The service never fills a missing extent,
CRS or legend with a guess.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SourceType = Literal["geojson", "pmtiles", "mvt", "cog"]


class LayerLicenceOut(BaseModel):
    code: str
    name: str
    attribution_required: bool


class LayerDatasetOut(BaseModel):
    slug: str
    title: str
    licence: LayerLicenceOut | None


class LayerVersionOut(BaseModel):
    label: str
    status: str
    crs: str | None


class LayerTileOut(BaseModel):
    mode: str
    format: str | None = Field(
        default=None, description="Tile format; null when the source is not tiled"
    )
    cache_policy: str
    min_zoom: int
    max_zoom: int


class LayerSourceOut(BaseModel):
    type: SourceType
    url: str | None = Field(
        default=None,
        description="Relative API path. Null when no serving pathway is implemented.",
    )


class MapLayerOut(BaseModel):
    slug: str
    title: str
    kind: str
    geometry_type: str | None
    status: str
    display_order: int
    synthetic: bool
    dataset: LayerDatasetOut
    version: LayerVersionOut | None
    tile: LayerTileOut
    source: LayerSourceOut
    renderable: bool
    unavailable_reason: str | None
    extent: list[float] | None = Field(
        default=None, description="Bounding box [west, south, east, north] in EPSG:4326"
    )
    extent_source: str | None
    legend: dict[str, Any] | None
    attribution: str | None


class LayerDataOut(BaseModel):
    layer: str
    synthetic: bool
    crs: str
    note: str
    data: dict[str, Any]
