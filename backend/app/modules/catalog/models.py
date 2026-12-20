"""Catalogue tables. Owned by the catalog module.

Invariants enforced in migration 0012 and by the service layer:
- a published version is immutable;
- observation dates and publication dates are separate columns;
- a version may exist with every permission denied (quarantine).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps, UuidPk

DATASET_DOMAINS = ("admin", "physical", "hydrology", "environmental", "human")
VERSION_STATUSES = ("draft", "validating", "validated", "published", "deprecated", "rejected")
ACCESS_ROUTES = ("open", "registration", "request", "paid", "view_only")
ASSET_ROLES = (
    "raw",
    "primary",
    "tile",
    "metadata",
    "auxiliary",
    "georeferencing",
    "documentation",
    "preview",
    "derived",
    "pmtiles",
    "stac_item",
)
ASSET_QUALIFICATION_STATUSES = (
    "unverified",
    "inspected",
    "technically_qualified",
    "rejected",
)
CRS_SOURCES = ("header", "sidecar", "declared_only", "unknown")
SEVERITIES = ("blocking", "warning", "info")


class Dataset(Base, UuidPk, Timestamps):
    __tablename__ = "dataset"

    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    domain: Mapped[str] = mapped_column(String(24), nullable=False)
    publisher_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("publisher.id", ondelete="RESTRICT")
    )
    license_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("license.id", ondelete="RESTRICT")
    )
    legacy_code: Mapped[str | None] = mapped_column(String(24))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'active'"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "domain IN ('admin','physical','hydrology','environmental','human')",
            name="dataset_domain_valid",
        ),
        CheckConstraint(
            "status IN ('active','deprecated','deleted')", name="dataset_status_valid"
        ),
        Index("ix_dataset_domain", "domain"),
        Index("ix_dataset_legacy_code", "legacy_code"),
    )


class DatasetVersion(Base, UuidPk, Timestamps):
    __tablename__ = "dataset_version"

    dataset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset.id", ondelete="RESTRICT"), nullable=False
    )
    version_label: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'draft'"))
    observation_start: Mapped[date | None] = mapped_column(Date)
    observation_end: Mapped[date | None] = mapped_column(Date)
    observation_precision: Mapped[str] = mapped_column(
        String(8), nullable=False, server_default=text("'unknown'")
    )
    publication_date: Mapped[date | None] = mapped_column(Date)
    publication_precision: Mapped[str] = mapped_column(
        String(8), nullable=False, server_default=text("'unknown'")
    )
    temporal_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'unknown'")
    )
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revised_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acquired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_url: Mapped[str | None] = mapped_column(String(1000))
    access_route: Mapped[str] = mapped_column(String(16), nullable=False)
    crs_srid: Mapped[int | None] = mapped_column(ForeignKey("crs.srid"))
    vertical_datum: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'UNKNOWN'")
    )
    vertical_srid: Mapped[int | None] = mapped_column(ForeignKey("crs.srid"))
    resolution_text: Mapped[str | None] = mapped_column(String(120))
    native_resolution_m: Mapped[float | None] = mapped_column(Numeric(12, 4))
    spatial_extent: Mapped[object | None] = mapped_column(
        Geometry("POLYGON", srid=4326, spatial_index=False)
    )
    is_derived: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    pilot_admission_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("pilot_admission.id", ondelete="SET NULL"),
    )
    checksum_manifest: Mapped[str | None] = mapped_column(String(128))
    delta_terrain_caution: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    quality_summary: Mapped[dict | None] = mapped_column(JSONB)
    asset_manifest: Mapped[dict | None] = mapped_column(JSONB)

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','validating','validated','published','deprecated','rejected')",
            name="dataset_version_status_valid",
        ),
        CheckConstraint(
            "access_route IN ('open','registration','request','paid','view_only')",
            name="dataset_version_access_route_valid",
        ),
        CheckConstraint(
            "vertical_datum IN ('EGM96','EGM2008','MSL','BTM','PWD_GAUGE','ELLIPSOIDAL','UNKNOWN')",
            name="dataset_version_vertical_datum_valid",
        ),
        CheckConstraint(
            "temporal_kind IN ('instant','interval','unknown')",
            name="dataset_version_temporal_kind_valid",
        ),
        CheckConstraint(
            "observation_end IS NULL OR observation_start IS NULL OR observation_end >= observation_start",
            name="dataset_version_observation_order",
        ),
        Index("uq_dataset_version_label", "dataset_id", "version_label", unique=True),
        Index("ix_dataset_version_status", "status"),
    )


class Asset(Base, UuidPk):
    __tablename__ = "asset"

    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset_version.id", ondelete="RESTRICT"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    filename: Mapped[str] = mapped_column(String(400), nullable=False)
    format: Mapped[str] = mapped_column(String(32), nullable=False)
    size_bytes: Mapped[int] = mapped_column(nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    storage_key: Mapped[str] = mapped_column(String(600), nullable=False, unique=True)
    crs_srid: Mapped[int | None] = mapped_column(ForeignKey("crs.srid"))
    crs_source: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'unknown'")
    )
    vertical_datum: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'UNKNOWN'")
    )
    band_count: Mapped[int | None] = mapped_column()
    pixel_size_x: Mapped[float | None] = mapped_column(Numeric(14, 6))
    pixel_size_y: Mapped[float | None] = mapped_column(Numeric(14, 6))
    geometry_type: Mapped[str | None] = mapped_column(String(40))
    inspected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_reference: Mapped[str | None] = mapped_column(String(1000))
    spatial_extent: Mapped[object | None] = mapped_column(
        Geometry("POLYGON", srid=4326, spatial_index=False)
    )
    qualification_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'unverified'")
    )
    tile_id: Mapped[str | None] = mapped_column(String(80))
    is_immutable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "role IN ('raw','primary','tile','metadata','auxiliary','georeferencing',"
            "'documentation','preview','derived','pmtiles','stac_item')",
            name="asset_role_valid",
        ),
        CheckConstraint(
            "qualification_status IN ('unverified','inspected','technically_qualified','rejected')",
            name="asset_qualification_status_valid",
        ),
        CheckConstraint(
            "crs_source IN ('header','sidecar','declared_only','unknown')",
            name="asset_crs_source_valid",
        ),
        Index("ix_asset_dataset_version_id", "dataset_version_id"),
        Index("ix_asset_version_role_tile", "dataset_version_id", "role", "tile_id"),
    )


class RasterProfile(Base):
    __tablename__ = "raster_profile"

    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="CASCADE"), primary_key=True
    )
    width: Mapped[int] = mapped_column(nullable=False)
    height: Mapped[int] = mapped_column(nullable=False)
    dtype: Mapped[str] = mapped_column(String(32), nullable=False)
    nodata: Mapped[float | None] = mapped_column()
    transform: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    overview_levels: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), nullable=False, server_default=text("'{}'::integer[]")
    )
    compression: Mapped[str | None] = mapped_column(String(32))
    tile_size: Mapped[int | None] = mapped_column()


class VersionPermission(Base):
    __tablename__ = "version_permission"

    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset_version.id", ondelete="CASCADE"), primary_key=True
    )
    action: Mapped[str] = mapped_column(String(24), primary_key=True)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_reference: Mapped[str | None] = mapped_column(String(1000))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "action IN ('internal_view','internal_analysis','public_view',"
            "'public_download','redistribution')",
            name="version_permission_action_valid",
        ),
    )


class ValidationReport(Base, UuidPk):
    __tablename__ = "validation_report"

    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset_version.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="SET NULL")
    )
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSONB)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "severity IN ('blocking','warning','info')", name="validation_report_severity_valid"
        ),
        Index("ix_validation_report_version", "dataset_version_id"),
    )


class DatasetRegion(Base):
    __tablename__ = "dataset_region"

    dataset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset.id", ondelete="CASCADE"), primary_key=True
    )
    region_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("region.id", ondelete="CASCADE"), primary_key=True
    )
    coverage: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'full'"))

    __table_args__ = (
        CheckConstraint(
            "coverage IN ('full','partial','tile_overlap')", name="dataset_region_coverage_valid"
        ),
    )
