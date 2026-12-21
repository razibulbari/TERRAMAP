"""Stable API error codes and the problem+json payload (RFC 9457).

Codes are never reused. A new situation gets a new code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class ErrorCode:
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    DATA_ACCESS_DENIED = "DATA_ACCESS_DENIED"
    LICENCE_UNREVIEWED = "LICENCE_UNREVIEWED"
    LICENCE_NOT_APPROVED = "LICENCE_NOT_APPROVED"
    PERMISSION_INCOHERENT = "PERMISSION_INCOHERENT"
    OVERRIDE_WIDENS_LICENCE = "OVERRIDE_WIDENS_LICENCE"
    VALIDATION_BLOCKED = "VALIDATION_BLOCKED"
    VERSION_NOT_VALIDATED = "VERSION_NOT_VALIDATED"
    VERSION_NOT_PUBLISHED = "VERSION_NOT_PUBLISHED"
    LAYER_NOT_RENDERABLE = "LAYER_NOT_RENDERABLE"
    CSRF_FAILED = "CSRF_FAILED"
    STAC_UNAVAILABLE = "STAC_UNAVAILABLE"
    VERTICAL_TRANSFORM_UNAVAILABLE = "VERTICAL_TRANSFORM_UNAVAILABLE"
    CRS_UNKNOWN = "CRS_UNKNOWN"
    BOUNDARY_UNAVAILABLE = "BOUNDARY_UNAVAILABLE"
    JOB_CONFLICT = "JOB_CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"
    STORAGE_ERROR = "STORAGE_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    CRS_TRANSFORM_REFUSED = "CRS_TRANSFORM_REFUSED"
    CRS_GRID_UNAVAILABLE = "CRS_GRID_UNAVAILABLE"
    INTEGRITY_MISMATCH = "INTEGRITY_MISMATCH"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    INGESTION_BLOCKED = "INGESTION_BLOCKED"
    INGESTION_NOT_AUTHORIZED = "INGESTION_NOT_AUTHORIZED"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    ADOPTION_BLOCKED = "ADOPTION_BLOCKED"
    ADOPTION_CONFLICT = "ADOPTION_CONFLICT"
    VERSION_IMMUTABLE = "VERSION_IMMUTABLE"
    VERSION_INELIGIBLE = "VERSION_INELIGIBLE"
    VECTOR_QUERY_INVALID = "VECTOR_QUERY_INVALID"
    VECTOR_QUERY_TIMEOUT = "VECTOR_QUERY_TIMEOUT"
    VECTOR_JOIN_INVALID = "VECTOR_JOIN_INVALID"
    EXPORT_NOT_PERMITTED = "EXPORT_NOT_PERMITTED"
    EXPORT_TOO_LARGE = "EXPORT_TOO_LARGE"


@dataclass(slots=True)
class AppError(Exception):
    """Domain error that maps to a problem+json response."""

    code: str
    message: str
    status: int = 400
    errors: list[dict[str, Any]] = field(default_factory=list)

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.code}: {self.message}"

    def to_problem(self, instance: str | None = None) -> dict[str, Any]:
        problem: dict[str, Any] = {
            "type": f"https://terramap.local/errors/{self.code.lower()}",
            "title": self.code.replace("_", " ").capitalize(),
            "status": self.status,
            "detail": self.message,
            "code": self.code,
        }
        if instance:
            problem["instance"] = instance
        if self.errors:
            problem["errors"] = self.errors
        return problem


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(code=ErrorCode.NOT_FOUND, message=message, status=404)


class ValidationError(AppError):
    def __init__(self, message: str, errors: list[dict[str, Any]] | None = None) -> None:
        super().__init__(
            code=ErrorCode.VALIDATION_FAILED,
            message=message,
            status=422,
            errors=errors or [],
        )


class ConfigurationError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(code=ErrorCode.CONFIGURATION_ERROR, message=message, status=500)
