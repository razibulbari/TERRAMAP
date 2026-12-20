"""Reference tables shared by all modules.

Licence permissions implement ADR-008: default deny, five explicit actions.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UuidPk

PERMISSION_ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)
LICENSE_REVIEW_STATUSES = ("unreviewed", "under_review", "approved", "rejected")


class Crs(Base):
    __tablename__ = "crs"

    srid: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    authority: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    proj4: Mapped[str | None] = mapped_column(Text)
    wkt: Mapped[str | None] = mapped_column(Text)
    is_geographic: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_compound: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    axis_order: Mapped[str | None] = mapped_column(String(16))
    unit: Mapped[str | None] = mapped_column(String(32))
    vertical_srid: Mapped[int | None] = mapped_column(Integer)
    vertical_datum: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Publisher(Base):
    __tablename__ = "publisher"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    acronym: Mapped[str | None] = mapped_column(String(32))
    url: Mapped[str | None] = mapped_column(String(500))
    contact: Mapped[str | None] = mapped_column(String(300))
    country_iso: Mapped[str | None] = mapped_column(String(2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class License(Base):
    __tablename__ = "license"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_string: Mapped[str | None] = mapped_column(Text)
    version_label: Mapped[str | None] = mapped_column(String(32))
    url: Mapped[str | None] = mapped_column(String(500))
    attribution_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    share_alike: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    notes: Mapped[str | None] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'unreviewed'")
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    review_evidence_reference: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "review_status IN ('unreviewed','under_review','approved','rejected')",
            name="license_review_status_valid",
        ),
    )


class LicensePermission(Base):
    __tablename__ = "license_permission"

    license_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("license.id", ondelete="CASCADE"), primary_key=True
    )
    action: Mapped[str] = mapped_column(String(24), primary_key=True)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    condition_text: Mapped[str | None] = mapped_column(Text)
    evidence_reference: Mapped[str | None] = mapped_column(String(1000))
    decision_state: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'unreviewed'")
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "action IN ('internal_view','internal_analysis','public_view',"
            "'public_download','redistribution')",
            name="license_permission_action_valid",
        ),
        CheckConstraint(
            "decision_state IN ('unreviewed','approved','denied')",
            name="license_permission_decision_state_valid",
        ),
    )


class LicenceReviewEvidence(Base, UuidPk):
    """Structured evidence cited for a licence review.

    Evidence is separate from the review decision: recording a source URL and
    finding never changes `license.review_status` or a permission.
    """

    __tablename__ = "licence_review_evidence"

    license_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("license.id", ondelete="CASCADE"), nullable=False
    )
    topic: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    accessed_on: Mapped[date] = mapped_column(Date, nullable=False)
    finding: Mapped[str] = mapped_column(Text, nullable=False)
    supports: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_licence_review_evidence_license", "license_id"),)


class ProjGrid(Base):
    __tablename__ = "proj_grid"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    purpose: Mapped[str | None] = mapped_column(String(200))
    installed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    checksum: Mapped[str | None] = mapped_column(String(128))
    version: Mapped[str | None] = mapped_column(String(64))
    licence: Mapped[str | None] = mapped_column(String(120))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class DatumTransform(Base):
    __tablename__ = "datum_transform"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    source_srid: Mapped[int] = mapped_column(Integer, nullable=False)
    target_srid: Mapped[int] = mapped_column(Integer, nullable=False)
    pipeline: Mapped[str] = mapped_column(Text, nullable=False)
    proj_version: Mapped[str | None] = mapped_column(String(32))
    grid_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default=text("'{}'::uuid[]")
    )
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'system'"))
    changed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (CheckConstraint("scope IN ('system','region')", name="settings_scope_valid"),)
