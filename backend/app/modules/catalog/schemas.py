"""Catalogue response models.

Observation date and publication date are separate fields. A missing date is
null, never a placeholder. Access route is always visible so a caller knows
whether a dataset is downloadable, request-only or view-only.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class PublisherOut(BaseModel):
    name: str
    acronym: str | None = None
    url: str | None = None


class LicenseOut(BaseModel):
    code: str
    name: str
    url: str | None = None
    attribution_required: bool
    review_status: str


class AttributionSourceOut(BaseModel):
    source_title: str | None = None
    publisher: str | None = None
    licence_code: str | None = None
    licence_name: str | None = None
    licence_url: str | None = None
    source_url: str | None = None
    snapshot_date: str | None = None
    required_text: str | None = None
    modification_notice: str | None = None


class AttributionOut(BaseModel):
    required: bool
    text: str
    source_title: str | None = None
    publisher: str | None = None
    licence_code: str | None = None
    licence_name: str | None = None
    licence_url: str | None = None
    source_url: str | None = None
    snapshot_date: str | None = None
    modification_notice: str | None = None
    share_alike: bool = False
    synthetic: bool = False
    sources: list[AttributionSourceOut] = Field(default_factory=list)


class AvailabilityOut(BaseModel):
    viewable: bool = True
    public: bool = False
    analyzable: bool = False
    downloadable: bool = False
    redistributable: bool = False
    download_reason: str | None = None
    note: str | None = None


class DatasetSummaryOut(BaseModel):
    slug: str
    title: str
    domain: str
    legacy_code: str | None
    publisher: PublisherOut | None
    license: LicenseOut | None
    current_version: str | None
    access_route: str | None
    updated_at: datetime
    availability: AvailabilityOut | None = None
    attribution: AttributionOut | None = None


class DatasetListOut(BaseModel):
    items: list[DatasetSummaryOut]
    next_cursor: str | None
    total_estimate: int | None


class VersionOut(BaseModel):
    label: str
    status: str
    observation_start: date | None
    observation_end: date | None
    observation_precision: str
    publication_date: date | None
    publication_precision: str
    crs: str | None = Field(default=None, description="EPSG code of the source data")
    axis_order: str = "lon,lat"
    vertical_datum: str
    resolution_text: str | None
    native_resolution_m: float | None
    access_route: str
    delta_terrain_caution: bool
    quality_summary: dict[str, Any] | None
    source_url: str | None = None


class AssetOut(BaseModel):
    id: uuid.UUID
    role: str
    filename: str
    format: str
    size_bytes: int
    sha256: str
    crs: str | None
    tile_id: str | None = None
    qualification_status: str = "unverified"


class DatasetDetailOut(DatasetSummaryOut):
    description: str | None
    status: str
    versions: list[VersionOut]
    regions: list[str] = Field(default_factory=list)
    quality_note: str | None = None


class VersionListOut(BaseModel):
    items: list[VersionOut]
    next_cursor: str | None
    total_estimate: int | None


class PermissionDecisionOut(BaseModel):
    allowed: bool
    source: str
    condition: str | None = None


class LicencePermissionRowOut(BaseModel):
    action: str
    allowed: bool
    condition_text: str | None = None
    decision_state: str = "unreviewed"
    evidence_reference: str | None = None
    decided_at: datetime | None = None


class LicenceEvidenceOut(BaseModel):
    id: str
    topic: str
    title: str
    source_url: str
    accessed_on: date
    finding: str
    supports: list[str]
    created_at: datetime


class LicenceEvidenceIn(BaseModel):
    topic: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    source_url: str = Field(min_length=8, max_length=1000)
    accessed_on: date
    finding: str = Field(min_length=10, max_length=4000)
    supports: list[str] = Field(default_factory=list)


class LicenceCurationOut(BaseModel):
    code: str
    name: str
    url: str | None
    review_status: str
    attribution_required: bool
    share_alike: bool
    reviewed_at: datetime | None
    review_note: str | None = None
    review_evidence_reference: str | None = None
    permissions: list[LicencePermissionRowOut]
    evidence: list[LicenceEvidenceOut] = Field(default_factory=list)
    datasets: int


class LicenceReviewIn(BaseModel):
    review_status: Literal["under_review", "approved", "rejected"]
    note: str = Field(min_length=10, max_length=2000,
                      description="Why the source licence supports this decision")
    evidence_reference: str | None = Field(default=None, max_length=1000)


class LicencePermissionIn(BaseModel):
    allowed: bool
    condition_text: str | None = Field(default=None, max_length=500)
    evidence_reference: str | None = Field(default=None, max_length=1000)


class VersionPermissionIn(BaseModel):
    allowed: bool
    reason: str = Field(min_length=5, max_length=500)
    evidence_reference: str | None = Field(default=None, max_length=1000)


class CurationVersionOut(BaseModel):
    id: str
    label: str
    status: str
    access_route: str
    crs: str | None
    vertical_datum: str
    resolution_text: str | None
    publication_date: date | None
    observation_start: date | None


class CurationDatasetOut(BaseModel):
    slug: str
    title: str
    domain: str
    legacy_code: str | None
    dataset_status: str
    licence_code: str | None
    licence_review_status: str | None
    versions: list[CurationVersionOut]


class ValidationFindingOut(BaseModel):
    rule_code: str
    severity: str
    passed: bool
    message: str
    asset_id: str | None = None
    detail: dict[str, Any] | None = None


class ValidationResultOut(BaseModel):
    dataset: str
    version: str
    status: str
    passed: bool
    blocking_failures: int
    findings: list[ValidationFindingOut]


class PublishResultOut(BaseModel):
    dataset: str
    version: str
    status: str
    publication_date: date | None
    visible_to: dict[str, bool]
    note: str


class LayerLegendEntryIn(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class LayerCreateIn(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    display_order: int = Field(default=0, ge=0, le=1000)
    legend: list[LayerLegendEntryIn] = Field(default_factory=list)


class LayerCreateOut(BaseModel):
    slug: str
    title: str
    dataset: str
    version: str
    status: str
    kind: str
    tile_mode: str
    tile_format: str
    asset_id: str
    asset_sha256: str
    source_layer: str
    geometry_type: str | None
    staged: bool
    legend: dict[str, Any]
    note: str


class PermissionSetOut(BaseModel):
    dataset: str
    version: str
    status: str
    internal_view: PermissionDecisionOut
    internal_analysis: PermissionDecisionOut
    public_view: PermissionDecisionOut
    public_download: PermissionDecisionOut
    redistribution: PermissionDecisionOut
