"""Map layer response models.

Three facts are kept apart on purpose:
- what the dataset is (scientific record, licence, version, CRS);
- what the layer is (a derived publication artifact with a tile mode);
- what a client may do with it right now (`renderable` and a reason).

A null field means "not recorded". The service never fills a missing extent,
CRS or legend with a guess.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

SourceType = Literal["geojson", "pmtiles", "mvt", "cog", "xyz"]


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
    observation_start: date | None = None
    observation_end: date | None = None
    publication_date: date | None = None
    resolution_text: str | None = None


class RasterInfoOut(BaseModel):
    width: int
    height: int
    bands: int
    dtype: str
    nodata: float | None = None
    crs: str
    origin: list[float]
    pixel_size: list[float]
    resolution_x: float
    resolution_y: float
    source_role: str
    derived: dict[str, Any] | None = None


class RasterRenderOut(BaseModel):
    config: dict[str, Any]
    config_version: int
    key: str
    modes: list[str]
    ramps: list[str]
    resampling: list[str]


class RasterRenderIn(BaseModel):
    config: dict[str, Any]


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
        description=(
            "Relative API path. A vector tile URL carries `{z}/{x}/{y}` placeholders. "
            "Null when no serving pathway is implemented."
        ),
    )
    layer: str | None = Field(
        default=None,
        description="MVT source-layer identifier; null for a non-tiled source",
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
    attribution_info: dict[str, Any] | None = None
    origin: Literal["source", "derived"] | None = None
    operation: str | None = None
    feature_count: int | None = None
    validation_status: str | None = None
    asset_format: str | None = None
    asset_sha256: str | None = None
    raster: RasterInfoOut | None = None
    render: RasterRenderOut | None = None


class LayerFeatureItem(BaseModel):
    feature_ref: str
    properties: dict[str, Any]
    authoritative: bool = True


class LayerFeatureListOut(BaseModel):
    layer: str
    title: str
    crs: str
    delivery: SourceType
    feature_count: int | None = None
    count: int
    truncated: bool = False
    attribution: str | None = None
    items: list[LayerFeatureItem]


class LayerFeatureOut(BaseModel):
    layer: str
    feature_ref: str
    properties: dict[str, Any]
    geometry: dict[str, Any] | None
    geometry_type: str | None
    crs: str
    authoritative: bool
    origin: Literal["staged", "derived_artifact"]
    note: str
    attribution: str | None = None


class LayerDataOut(BaseModel):
    layer: str
    synthetic: bool
    crs: str
    note: str
    data: dict[str, Any]
    feature_count: int = 0
    truncated: bool = False
    origin: Literal["source", "derived"] | None = None
    operation: str | None = None
    validation: dict[str, Any] | None = None
