"""ORM models for processing jobs and derived products.

The `job` and `job_run` tables are shared infrastructure from migration 0009;
migration 0015 extends them for raster processing (ADR-014). `derived_product`
is new and records every output with its full provenance.

A derived product is never an `asset` row. An asset always belongs to a dataset
version, and a derived output has no version until a curator chooses to adopt
it. Keeping derived products in their own table keeps the asset invariants
(immutability, unique checksum, version membership) intact.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

JOB_TYPES = (
    "register",
    "fetch",
    "validate",
    "transform",
    "tile",
    "publish",
    "analysis",
    "export",
    "raster_process",
    "vector_process",
    "temporal_process",
)
JOB_STATUSES = ("queued", "running", "cancelling", "succeeded", "failed", "cancelled")
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
ACTIVE_STATUSES = frozenset({"queued", "running", "cancelling"})
BACKENDS = ("numpy", "rust")


class Job(Base):
    __tablename__ = "job"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    priority: Mapped[int] = mapped_column(nullable=False, server_default=text("100"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'queued'"))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    attempts: Mapped[int] = mapped_column(nullable=False, server_default=text("0"))
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    operation: Mapped[str | None] = mapped_column(String(40))
    input_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="RESTRICT")
    )
    vector_source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vector_source.id", ondelete="RESTRICT")
    )
    backend: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'numpy'"))
    progress: Mapped[int] = mapped_column(nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(nullable=False, server_default=text("3"))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_detail: Mapped[str | None] = mapped_column(Text)
    locked_by: Mapped[str | None] = mapped_column(String(120))
    lock_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (
        CheckConstraint(
            "type IN ('register','fetch','validate','transform','tile','publish',"
            "'analysis','export','raster_process','vector_process','temporal_process')",
            name="job_type_valid",
        ),
        CheckConstraint(
            "status IN ('queued','running','cancelling','succeeded','failed','cancelled')",
            name="job_status_valid",
        ),
        CheckConstraint("backend IN ('numpy','rust')", name="job_backend_valid"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="job_progress_range"),
        CheckConstraint("max_attempts BETWEEN 1 AND 9", name="job_max_attempts_range"),
        Index("ix_job_status", "status", "priority"),
    )

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES


class JobRun(Base):
    __tablename__ = "job_run"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("job.id", ondelete="CASCADE"), nullable=False
    )
    attempt: Mapped[int] = mapped_column(nullable=False, server_default=text("1"))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    log_key: Mapped[str | None] = mapped_column(String(600))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_detail: Mapped[str | None] = mapped_column(Text)
    env_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    backend: Mapped[str | None] = mapped_column(String(16))
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (Index("ix_job_run_job_id", "job_id"),)


class DerivedProduct(Base):
    __tablename__ = "derived_product"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("job.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    source_asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="RESTRICT"), nullable=False
    )
    operation: Mapped[str] = mapped_column(String(40), nullable=False)
    operation_version: Mapped[str] = mapped_column(String(16), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    backend: Mapped[str] = mapped_column(String(16), nullable=False)
    software_versions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    storage_key: Mapped[str] = mapped_column(String(600), nullable=False, unique=True)
    format: Mapped[str] = mapped_column(String(32), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(nullable=False)
    width: Mapped[int | None] = mapped_column(nullable=True)
    height: Mapped[int | None] = mapped_column(nullable=True)
    bands: Mapped[int | None] = mapped_column(nullable=True)
    dtype: Mapped[str | None] = mapped_column(String(16), nullable=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False, server_default=text("'raster'"))
    feature_count: Mapped[int | None] = mapped_column()
    geometry_types: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    attribute_schema: Mapped[list[Any] | None] = mapped_column(JSONB)
    source_layer: Mapped[str | None] = mapped_column(String(120))
    crs_srid: Mapped[int] = mapped_column(
        ForeignKey("crs.srid", ondelete="RESTRICT"), nullable=False
    )
    nodata: Mapped[float | None] = mapped_column()
    origin_x: Mapped[float | None] = mapped_column()
    origin_y: Mapped[float | None] = mapped_column()
    pixel_size_x: Mapped[float | None] = mapped_column()
    pixel_size_y: Mapped[float | None] = mapped_column()
    compression: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'NONE'"))
    result_storage_key: Mapped[str | None] = mapped_column(String(600))
    result_sha256: Mapped[str | None] = mapped_column(String(64))
    result_size_bytes: Mapped[int | None] = mapped_column()
    validation: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default=text("'draft'"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("backend IN ('numpy','rust')", name="derived_product_backend_valid"),
        CheckConstraint("status IN ('draft','discarded')", name="derived_product_status_valid"),
        CheckConstraint("size_bytes > 0", name="derived_product_size_positive"),
        CheckConstraint(
            "width > 0 AND height > 0 AND bands > 0", name="derived_product_shape_positive"
        ),
        Index("ix_derived_product_source", "source_asset_id"),
    )


class DerivedAdoption(Base):
    __tablename__ = "derived_adoption"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("derived_product.id", ondelete="RESTRICT"),
        nullable=False, unique=True,
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("asset.id", ondelete="RESTRICT"),
        nullable=False, unique=True,
    )
    destination_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dataset_version.id", ondelete="RESTRICT"), nullable=False
    )
    validation_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    note: Mapped[str | None] = mapped_column(Text)
    adopted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    adopted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_derived_adoption_version", "destination_version_id"),)
