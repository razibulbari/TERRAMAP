"""Publication tables.

A layer is a view over one dataset version (or a frame set of versions).
A layer never owns data.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps, UuidPk

LAYER_KINDS = ("raster", "vector")
TILE_MODES = ("pmtiles", "on_demand", "dynamic")
TILE_FORMATS = ("png", "webp", "mvt")
CACHE_POLICIES = ("public_immutable", "private_no_store")
LAYER_STATUSES = ("draft", "published", "deprecated")


class Style(Base, UuidPk):
    __tablename__ = "style"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    maplibre_style: Mapped[dict] = mapped_column(JSONB, nullable=False)
    legend: Mapped[dict | None] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("style.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Layer(Base, UuidPk, Timestamps):
    __tablename__ = "layer"

    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset.id", ondelete="RESTRICT"), nullable=False
    )
    asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    geometry_type: Mapped[str | None] = mapped_column(String(40))
    default_style_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("style.id", ondelete="SET NULL")
    )
    tile_mode: Mapped[str] = mapped_column(
        String(12), nullable=False, server_default=text("'on_demand'")
    )
    tile_format: Mapped[str] = mapped_column(
        String(8), nullable=False, server_default=text("'mvt'")
    )
    cache_policy: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'private_no_store'")
    )
    min_zoom: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_zoom: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("18"))
    time_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default=text("'draft'"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("kind IN ('raster','vector')", name="layer_kind_valid"),
        CheckConstraint(
            "tile_mode IN ('pmtiles','on_demand','dynamic')", name="layer_tile_mode_valid"
        ),
        CheckConstraint("tile_format IN ('png','webp','mvt')", name="layer_tile_format_valid"),
        CheckConstraint(
            "cache_policy IN ('public_immutable','private_no_store')",
            name="layer_cache_policy_valid",
        ),
        CheckConstraint(
            "status IN ('draft','published','deprecated')", name="layer_status_valid"
        ),
        CheckConstraint("min_zoom >= 0 AND max_zoom <= 24 AND min_zoom <= max_zoom",
                        name="layer_zoom_range_valid"),
        Index("ix_layer_dataset_id", "dataset_id"),
    )


class LayerFrame(Base, UuidPk):
    __tablename__ = "layer_frame"

    layer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("layer.id", ondelete="CASCADE"), nullable=False
    )
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset_version.id", ondelete="RESTRICT"), nullable=False
    )
    frame_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    label: Mapped[str | None] = mapped_column(String(120))

    __table_args__ = (Index("uq_layer_frame_time", "layer_id", "frame_time", unique=True),)


class LayerTileset(Base, UuidPk):
    __tablename__ = "layer_tileset"

    layer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("layer.id", ondelete="CASCADE"), nullable=False
    )
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset_version.id", ondelete="RESTRICT"), nullable=False
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="RESTRICT"), nullable=False
    )
    min_zoom: Mapped[int] = mapped_column(Integer, nullable=False)
    max_zoom: Mapped[int] = mapped_column(Integer, nullable=False)
    bbox: Mapped[object | None] = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=False))
    feature_count: Mapped[int | None] = mapped_column()
    built_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (Index("ix_layer_tileset_layer_id", "layer_id"),)


class LayerRegion(Base):
    __tablename__ = "layer_region"

    layer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("layer.id", ondelete="CASCADE"), primary_key=True
    )
    region_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("region.id", ondelete="CASCADE"), primary_key=True
    )
    coverage_note: Mapped[str | None] = mapped_column(Text)


class StacItem(Base):
    __tablename__ = "stac_item"

    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset_version.id", ondelete="CASCADE"), primary_key=True
    )
    item_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    collection_id: Mapped[str | None] = mapped_column(String(120))
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    stac_version: Mapped[str] = mapped_column(String(12), nullable=False, server_default=text("'1.1.0'"))
    extensions: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    warnings: Mapped[dict | None] = mapped_column(JSONB)
