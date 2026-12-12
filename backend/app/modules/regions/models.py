"""Region tree. Owned by the regions module."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps, UuidPk

REGION_LEVELS = ("country", "division", "district", "upazila", "city_thana", "union", "ward")
BOUNDARY_STATUSES = ("none", "draft", "verified")


class Region(Base, UuidPk, Timestamps):
    __tablename__ = "region"

    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("region.id", ondelete="RESTRICT")
    )
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    code: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    name_local: Mapped[str | None] = mapped_column(String(200))
    geom: Mapped[object | None] = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=False))
    bbox: Mapped[object | None] = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=False))
    analysis_srid: Mapped[int | None] = mapped_column(ForeignKey("crs.srid"))
    path: Mapped[str | None] = mapped_column(String(400))
    boundary_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'none'")
    )
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))

    __table_args__ = (
        CheckConstraint(
            "level IN ('country','division','district','upazila','city_thana','union','ward')",
            name="region_level_valid",
        ),
        CheckConstraint(
            "boundary_status IN ('none','draft','verified')",
            name="region_boundary_status_valid",
        ),
        Index("ix_region_parent_id", "parent_id"),
        Index("ix_region_level", "level"),
        Index("uq_region_level_code", "level", "code", unique=True),
    )
