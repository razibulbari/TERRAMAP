"""Request and response models for the processing API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class JobCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: uuid.UUID
    operation: str = Field(min_length=1, max_length=40)
    parameters: dict[str, Any] = Field(default_factory=dict)
    backend: Literal["numpy", "rust"] | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=120)


class OperationOut(BaseModel):
    name: str
    version: str
    title: str
    description: str
    output: dict[str, Any]
    parameters: dict[str, str]
    crs: str
    nodata: str
    memory: str
    precision: str
    failures: list[str]


class JobErrorOut(BaseModel):
    code: str | None = None
    detail: str | None = None


class DerivedOut(BaseModel):
    id: str
    operation: str
    operation_version: str
    format: str
    sha256: str
    size_bytes: int
    width: int | None = None
    height: int | None = None
    bands: int | None = None
    dtype: str | None = None
    feature_count: int | None = None
    geometry_types: dict[str, Any] | None = None
    crs: str
    nodata: float | None
    backend: str
    validation_passed: bool
    status: str
    unpublished: bool
    created_at: datetime


class JobOut(BaseModel):
    id: str
    status: str
    operation: str | None
    asset_id: uuid.UUID | None
    parameters: dict[str, Any]
    backend: str
    progress: int
    attempts: int
    max_attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None
    error: JobErrorOut | None
    result: dict[str, Any] | None
    derived: DerivedOut | None
    can_cancel: bool


class JobListOut(BaseModel):
    items: list[JobOut]
    count: int


__all__ = [
    "DerivedOut",
    "JobCreateIn",
    "JobErrorOut",
    "JobListOut",
    "JobOut",
    "OperationOut",
]
