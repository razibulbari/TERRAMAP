"""Catalogue response models.

Observation date and publication date are separate fields. A missing date is
null, never a placeholder. Access route is always visible so a caller knows
whether a dataset is downloadable, request-only or view-only.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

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


class AssetOut(BaseModel):
    role: str
    filename: str
    format: str
    size_bytes: int
    sha256: str
    crs: str | None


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


class PermissionSetOut(BaseModel):
    dataset: str
    version: str
    status: str
    internal_view: PermissionDecisionOut
    internal_analysis: PermissionDecisionOut
    public_view: PermissionDecisionOut
    public_download: PermissionDecisionOut
    redistribution: PermissionDecisionOut
