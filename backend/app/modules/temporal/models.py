"""Pilot admission records: default-deny real-data ingestion boundary."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UuidPk


class PilotCandidate(Base, UuidPk):
    __tablename__ = "pilot_candidate"

    source_id: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(200), nullable=False)
    dataset_slug: Mapped[str] = mapped_column(String(120), nullable=False)
    version_label: Mapped[str] = mapped_column(String(40), nullable=False)
    licence_code: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(nullable=False)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    observation_start: Mapped[date | None] = mapped_column(Date)
    observation_end: Mapped[date | None] = mapped_column(Date)
    observation_precision: Mapped[str] = mapped_column(
        String(8), nullable=False, server_default=text("'unknown'")
    )
    bbox_west: Mapped[float] = mapped_column(nullable=False)
    bbox_south: Mapped[float] = mapped_column(nullable=False)
    bbox_east: Mapped[float] = mapped_column(nullable=False)
    bbox_north: Mapped[float] = mapped_column(nullable=False)
    allowed_actions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    qualification_evidence: Mapped[str | None] = mapped_column(String(1000))
    evidence: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    technical_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'pending'")
    )
    technical_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[object | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "technical_status IN ('pending','qualified','failed')",
            name="pilot_candidate_technical_status_valid",
        ),
        CheckConstraint(
            "expected_sha256 ~ '^[0-9a-f]{64}$'",
            name="pilot_candidate_sha256_shape",
        ),
        CheckConstraint("file_size_bytes > 0", name="pilot_candidate_size_positive"),
        CheckConstraint(
            "-180 <= bbox_west AND bbox_west < bbox_east AND bbox_east <= 180 "
            "AND -90 <= bbox_south AND bbox_south < bbox_north AND bbox_north <= 90",
            name="pilot_candidate_bbox_valid",
        ),
        Index("ix_pilot_candidate_status", "technical_status"),
        Index("ix_pilot_candidate_source", "source_id"),
        Index("uq_pilot_candidate_dataset_version", "dataset_slug", "version_label", unique=True),
    )


class PilotAdmission(Base, UuidPk):
    __tablename__ = "pilot_admission"

    candidate_id: Mapped[object | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("pilot_candidate.id", ondelete="SET NULL"),
        unique=True,
    )
    source_id: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(200), nullable=False)
    dataset_slug: Mapped[str] = mapped_column(String(120), nullable=False)
    version_label: Mapped[str] = mapped_column(String(40), nullable=False)
    licence_code: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(nullable=False)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    observation_start: Mapped[date | None] = mapped_column(Date)
    observation_end: Mapped[date | None] = mapped_column(Date)
    observation_precision: Mapped[str] = mapped_column(
        String(8), nullable=False, server_default=text("'unknown'")
    )
    bbox_west: Mapped[float] = mapped_column(nullable=False)
    bbox_south: Mapped[float] = mapped_column(nullable=False)
    bbox_east: Mapped[float] = mapped_column(nullable=False)
    bbox_north: Mapped[float] = mapped_column(nullable=False)
    allowed_actions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'pending'")
    )
    requested_by: Mapped[object | None] = mapped_column(UUID(as_uuid=True))
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    decided_by: Mapped[object | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    qualification_evidence: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("status IN ('pending','approved','rejected','revoked')",
                        name="pilot_admission_status_valid"),
        CheckConstraint(
            "expected_sha256 ~ '^[0-9a-f]{64}$'", name="pilot_admission_sha256_shape"
        ),
        CheckConstraint("file_size_bytes > 0", name="pilot_admission_size_positive"),
        CheckConstraint(
            "-180 <= bbox_west AND bbox_west < bbox_east AND bbox_east <= 180 "
            "AND -90 <= bbox_south AND bbox_south < bbox_north AND bbox_north <= 90",
            name="pilot_admission_bbox_valid",
        ),
        Index("ix_pilot_admission_status", "status"),
        Index("ix_pilot_admission_source", "source_id"),
    )
