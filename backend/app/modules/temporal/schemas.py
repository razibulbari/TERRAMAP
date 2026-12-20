"""Request and response models for temporal discovery, jobs and pilot admission."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TemporalOperation = Literal[
    "continuous_difference",
    "categorical_transition",
    "land_cover_transition",
    "temporal_statistics",
]


class TemporalAssetOut(BaseModel):
    asset_id: str
    role: str
    format: str
    filename: str
    sha256: str
    crs: str | None
    band_count: int | None = None
    width: int | None = None
    height: int | None = None
    dtype: str | None = None
    nodata: float | None = None
    origin: list[float] | None = None
    pixel_size: list[float] | None = None


class TemporalLayerOut(BaseModel):
    slug: str
    title: str
    renderable: bool
    source_type: str
    kind: str


class TemporalObservationOut(BaseModel):
    version_id: str
    version_label: str
    status: str
    observation_start: date | None
    observation_end: date | None
    observation_precision: str
    temporal_kind: str
    publication_date: date | None
    publication_precision: str
    acquired_at: datetime | None
    ingested_at: datetime | None
    processed_at: datetime | None
    revised_at: datetime | None
    created_at: datetime
    updated_at: datetime
    supersedes: str | None = None
    crs: str | None
    assets: list[TemporalAssetOut]
    layers: list[TemporalLayerOut]
    quality_summary: dict[str, Any] | None = None

    @property
    def period_label(self) -> str:
        if self.observation_start is None and self.observation_end is None:
            return "observation date unknown"
        if self.observation_end and self.observation_start and self.observation_end != self.observation_start:
            return f"{self.observation_start.isoformat()} to {self.observation_end.isoformat()}"
        value = self.observation_start or self.observation_end
        return value.isoformat() if value else "observation date unknown"


class TemporalGapOut(BaseModel):
    after: date
    before: date
    days: int
    missing_years: list[int] = Field(default_factory=list)
    missing_months: list[str] = Field(default_factory=list)
    note: str


class TemporalDatasetSummaryOut(BaseModel):
    slug: str
    title: str
    domain: str
    synthetic: bool
    licence: dict[str, Any] | None
    publisher: str | None
    temporal: bool
    observation_count: int
    matched_observation_count: int
    first_observation: date | None
    last_observation: date | None
    period_labels: list[str]
    attribution: str | None


class TemporalDatasetDetailOut(TemporalDatasetSummaryOut):
    description: str | None
    observations: list[TemporalObservationOut]
    coverage: dict[str, Any]
    gaps: list[TemporalGapOut]
    note: str


class ObservationDateQueryOut(BaseModel):
    dataset: str
    date: date
    matches: list[TemporalObservationOut]
    note: str


class TemporalInputIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: uuid.UUID
    asset_id: uuid.UUID | None = None
    band: int = Field(default=0, ge=0, le=63)


class TemporalJobCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: TemporalOperation
    inputs: list[TemporalInputIn] = Field(min_length=1, max_length=120)
    parameters: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=120)


class TemporalOperationOut(BaseModel):
    name: str
    version: str
    title: str
    description: str
    minimum_inputs: int
    maximum_inputs: int | None
    parameters: dict[str, str]
    crs: str
    nodata: str
    resampling: str
    outputs: str


class TemporalResultOut(BaseModel):
    job_id: str
    operation: str
    result: dict[str, Any]
    derived: dict[str, Any] | None = None


class PilotAdmissionCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=120)
    provider: str = Field(min_length=1, max_length=200)
    dataset_slug: str = Field(min_length=3, max_length=120)
    version_label: str = Field(min_length=1, max_length=40)
    licence_code: str = Field(min_length=1, max_length=64)
    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    file_size_bytes: int = Field(gt=0)
    source_url: str = Field(min_length=1, max_length=1000)
    observation_start: date | None = None
    observation_end: date | None = None
    observation_precision: str = Field(default="unknown", max_length=8)
    bbox_west: float = Field(ge=-180, le=180)
    bbox_south: float = Field(ge=-90, le=90)
    bbox_east: float = Field(ge=-180, le=180)
    bbox_north: float = Field(ge=-90, le=90)
    allowed_actions: list[str] = Field(default_factory=list)
    qualification_evidence: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def _validate(self) -> "PilotAdmissionCreateIn":
        if not self.bbox_west < self.bbox_east or not self.bbox_south < self.bbox_north:
            raise ValueError("bbox must satisfy west < east and south < north")
        if self.observation_start and self.observation_end and self.observation_end < self.observation_start:
            raise ValueError("observation_end must not precede observation_start")
        allowed = {
            "internal_view",
            "internal_analysis",
            "public_view",
            "public_download",
            "redistribution",
        }
        unknown = sorted(set(self.allowed_actions) - allowed)
        if unknown:
            raise ValueError(f"unknown allowed_actions: {', '.join(unknown)}")
        return self


class PilotDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected", "revoked"]
    note: str = Field(min_length=10, max_length=2000)


class PilotCandidateCreateIn(PilotAdmissionCreateIn):
    """Candidate registration. Evidence is inspected, never trusted as approval."""

    evidence: dict[str, Any] = Field(default_factory=dict)


class PilotCandidateOut(BaseModel):
    id: str
    source_id: str
    provider: str
    dataset_slug: str
    version_label: str
    licence_code: str
    expected_sha256: str
    file_size_bytes: int
    source_url: str
    observation_start: date | None
    observation_end: date | None
    observation_precision: str
    bbox: list[float]
    allowed_actions: list[str]
    qualification_evidence: str | None
    evidence: dict[str, Any]
    technical_status: str
    technical_checked_at: datetime | None
    admission_id: str | None = None
    admission_status: str | None = None
    created_by: str | None
    created_at: datetime


class PilotReadinessStageOut(BaseModel):
    name: str
    label: str
    status: Literal["complete", "blocked", "pending", "not_started"]
    detail: str


class PilotReadinessOut(BaseModel):
    candidate_id: str
    dataset_slug: str
    version_label: str
    technical_status: str
    admission_status: str | None
    stages: list[PilotReadinessStageOut]
    blockers: list[str]
    ready_for_approval: bool
    ready_for_ingestion: bool
    ready_for_publication: bool


class PilotAdmissionOut(BaseModel):
    id: str
    candidate_id: str | None = None
    source_id: str
    provider: str
    dataset_slug: str
    version_label: str
    licence_code: str
    expected_sha256: str
    file_size_bytes: int
    source_url: str
    observation_start: date | None
    observation_end: date | None
    observation_precision: str
    bbox: list[float]
    allowed_actions: list[str]
    status: str
    requested_by: str | None
    requested_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    qualification_evidence: str | None
    created_at: datetime


__all__ = [
    "ObservationDateQueryOut",
    "PilotAdmissionCreateIn",
    "PilotAdmissionOut",
    "PilotCandidateCreateIn",
    "PilotCandidateOut",
    "PilotDecisionIn",
    "PilotReadinessOut",
    "PilotReadinessStageOut",
    "TemporalAssetOut",
    "TemporalDatasetDetailOut",
    "TemporalDatasetSummaryOut",
    "TemporalGapOut",
    "TemporalInputIn",
    "TemporalJobCreateIn",
    "TemporalLayerOut",
    "TemporalObservationOut",
    "TemporalOperationOut",
    "TemporalResultOut",
]
