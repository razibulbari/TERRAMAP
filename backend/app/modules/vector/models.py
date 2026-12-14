"""ORM models for staged vector sources and adopted vector profiles.

A `vector_source` is a separate, derived representation of one layer of a raw
vector asset. The raw asset and its bronze object stay immutable; staging reads
them and writes rows here. A source is keyed by the asset and the layer name, so
the same asset cannot be staged twice for the same layer.

`vector_source_feature` stores the geometry in the source CRS, with the SRID set
on the geometry itself. No reprojection happens at staging time: the SRID of the
staged geometry is the SRID the source declared, or the source is refused.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class VectorSource(Base):
    __tablename__ = "vector_source"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="RESTRICT"), nullable=False
    )
    layer_name: Mapped[str | None] = mapped_column(String(120))
    format: Mapped[str] = mapped_column(String(32), nullable=False)
    crs_srid: Mapped[int] = mapped_column(
        ForeignKey("crs.srid", ondelete="RESTRICT"), nullable=False
    )
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_count: Mapped[int] = mapped_column(nullable=False)
    geometry_types: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    attribute_schema: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    dimensions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    validation: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "feature_count >= 0", name="vector_source_feature_count_non_negative"
        ),
        Index(
            "uq_vector_source_asset_layer",
            "asset_id",
            text("coalesce(layer_name, '')"),
            unique=True,
        ),
    )


class VectorSourceFeature(Base):
    __tablename__ = "vector_source_feature"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vector_source.id", ondelete="CASCADE"),
        nullable=False,
    )
    feature_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    geom: Mapped[Any] = mapped_column(Geometry("GEOMETRY", srid=-1), nullable=False)
    properties: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        Index("ix_vector_source_feature_source", "source_id", "feature_ref"),
    )


class VectorProfile(Base):
    __tablename__ = "vector_profile"

    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="CASCADE"), primary_key=True
    )
    feature_count: Mapped[int] = mapped_column(nullable=False)
    geometry_types: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    attribute_schema: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    layer_name: Mapped[str | None] = mapped_column(String(120))
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vector_source.id", ondelete="SET NULL")
    )


__all__ = ["VectorProfile", "VectorSource", "VectorSourceFeature"]
