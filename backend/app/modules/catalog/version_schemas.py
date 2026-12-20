"""Request and response models for version management (Mission 014)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class VersionCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=40)
    access_route: str = Field(default="open")
    crs: str | None = Field(default=None, description="EPSG code, for example EPSG:32646")
    vertical_datum: str = "UNKNOWN"
    resolution_text: str | None = Field(default=None, max_length=120)
    observation_start: date | None = None
    observation_end: date | None = None
    observation_precision: str = Field(default="unknown", max_length=8)
    publication_date: date | None = None
    publication_precision: str = Field(default="unknown", max_length=8)
    temporal_kind: str = Field(default="unknown", max_length=16)
    supersedes: str | None = Field(
        default=None, max_length=40, description="label of the version this one supersedes"
    )


class AdoptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: uuid.UUID
    note: str | None = Field(default=None, max_length=500)


class ExpectedAssetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_key: str = Field(min_length=1, max_length=80)
    role: str = "primary"
    required: bool = True
    tile_id: str | None = Field(default=None, max_length=80)
    expected_filename: str | None = Field(default=None, max_length=300)
    expected_sha256: str | None = Field(default=None, max_length=64)
    expected_size_bytes: int | None = Field(default=None, gt=0)
    crs_srid: int | None = Field(default=None, gt=0)
    bbox_4326: list[float] | None = None
    resolution_m: float | None = Field(default=None, gt=0)
    product_version: str | None = Field(default=None, max_length=80)
    acquisition_date: date | None = None
    # Optional raster metadata (Mission 022). Full consistency checks run in
    # catalog.completeness.validate_asset_manifest.
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    bands: int | None = Field(default=None, gt=0)
    dtype: str | None = Field(default=None, max_length=20)
    nodata: float | None = None
    pixel_size: list[float] | None = None
    origin: list[float] | None = None
    pixel_interpretation: str | None = Field(default=None, max_length=80)


class AssetManifestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    expected_assets: list[ExpectedAssetIn]
    coverage_bbox_4326: list[float] | None = None
    notes: str | None = Field(default=None, max_length=2000)


def manifest_payload(payload: "AssetManifestIn") -> dict[str, Any]:
    return payload.model_dump(mode="json", exclude_none=True)


class VersionAssetOut(BaseModel):
    asset_id: str
    role: str
    filename: str
    format: str
    size_bytes: int
    sha256: str
    crs: str | None
    band_count: int | None
    tile_id: str | None = None
    qualification_status: str = "unverified"
    source_reference: str | None = None
    extent: list[float] | None = None
    derived: dict[str, Any] | None = None


class VersionFindingOut(BaseModel):
    rule_code: str
    severity: str
    passed: bool
    message: str
    asset_id: str | None = None
    detail: dict[str, Any] | None = None


class ValidationRunOut(BaseModel):
    run_id: str | None
    created_at: datetime | None
    verdict: str
    blocking_failures: int
    warning_failures: int
    findings: list[VersionFindingOut]


class ReadinessCheckOut(BaseModel):
    check: str
    passed: bool
    detail: str


class VersionAdoptionOut(BaseModel):
    adoption_id: str
    product_id: str
    asset_id: str
    adopted_at: datetime
    adopted_by: str | None
    note: str | None
    operation: str | None
    operation_version: str | None
    job_id: str | None
    source_asset_id: str | None
    source_version: str | None
    backend: str | None
    sha256: str
    validation_passed: bool


class VersionHistoryOut(BaseModel):
    id: str
    label: str
    status: str
    created_at: datetime
    published: bool
    supersedes: str | None


class VersionDetailOut(BaseModel):
    id: str
    dataset: str
    dataset_title: str
    label: str
    status: str
    access_route: str
    crs: str | None
    vertical_datum: str
    resolution_text: str | None
    observation_start: date | None
    observation_end: date | None
    publication_date: date | None
    created_at: datetime
    updated_at: datetime
    assets: list[VersionAssetOut]
    adoptions: list[VersionAdoptionOut]
    validation: ValidationRunOut | None
    validation_history: list[dict[str, Any]]
    readiness: list[ReadinessCheckOut]
    publish_ready: bool
    completeness: dict[str, Any] = Field(default_factory=dict)
    lifecycle: dict[str, Any] = Field(default_factory=dict)
    asset_manifest: dict[str, Any] | None = None
    history: list[VersionHistoryOut]
    note: str


class AdoptResultOut(BaseModel):
    adopted: bool
    already_adopted: bool
    version_id: str
    version_label: str
    asset: VersionAssetOut
    adoption: VersionAdoptionOut
    verdict: str


__all__ = [
    "AdoptIn",
    "AdoptResultOut",
    "AssetManifestIn",
    "ExpectedAssetIn",
    "ReadinessCheckOut",
    "ValidationRunOut",
    "VersionAdoptionOut",
    "VersionAssetOut",
    "VersionCreateIn",
    "VersionDetailOut",
    "VersionFindingOut",
    "VersionHistoryOut",
]
