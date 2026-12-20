"""Check results shared by the vector and raster pathways.

A check is a named rule with a severity. A blocking failure stops the pipeline.
A warning is recorded and does not stop anything. An info check is evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

BLOCKING = "blocking"
WARNING = "warning"
INFO = "info"
SEVERITIES = (BLOCKING, WARNING, INFO)

# Every rule code the pipeline may emit. The database enforces this list plus
# the pipeline namespace pattern (migration 0014). A unit test compares this
# tuple with the migration, so the two cannot drift silently.
RULE_CODES = (
    "INGEST_SYNTHETIC_ONLY",
    "INGEST_SLUG_FORMAT",
    "INGEST_DOMAIN_VALID",
    "INGEST_FORMAT_SUPPORTED",
    "INGEST_SOURCE_LOCAL",
    "INGEST_SOURCE_SIZE",
    "INGEST_LICENCE_DECLARED",
    "INTEGRITY_OBJECT_PRESENT",
    "INTEGRITY_SHA256_MATCHES_STORED",
    "INTEGRITY_SHA256_MATCHES_SOURCE",
    "INTEGRITY_IMMUTABLE_NAMESPACE",
    "PIPELINE_CRS_TRANSFORM_PLANNED",
    "PIPELINE_CRS_DECLARATION_AGREES",
    "PIPELINE_RASTER_CRS_TRANSFORM_PLANNED",
    "PIPELINE_RASTER_EXTENT",
    "PIPELINE_REPAIR_REPORT",
    "PIPELINE_NORMALISED_FEATURES",
    "PIPELINE_NORMALISED_GEOMETRY_VALID",
    "PIPELINE_NORMALISATION",
    "VECTOR_HAS_FEATURES",
    "VECTOR_CRS_DECLARED",
    "VECTOR_CRS_IDENTIFIED",
    "VECTOR_CRS_MATCHES_EXPECTATION",
    "VECTOR_GEOMETRY_PRESENT",
    "VECTOR_GEOMETRY_NON_EMPTY",
    "VECTOR_GEOMETRY_TYPE",
    "VECTOR_GEOMETRY_FAMILY",
    "VECTOR_GEOMETRY_VALID",
    "VECTOR_DUPLICATE_GEOMETRY",
    "VECTOR_DUPLICATE_FEATURE",
    "VECTOR_PROPERTIES_READABLE",
    "VECTOR_EXTENT_WITHIN_CRS_AREA",
    "VECTOR_LAYER_SELECTED",
    "VECTOR_DIMENSION_Z",
    "VECTOR_DIMENSION_M",
    "RASTER_DIMENSIONS",
    "RASTER_GEOREFERENCED",
    "RASTER_CRS_DECLARED",
    "RASTER_CRS_IDENTIFIED",
    "RASTER_VERTICAL_REFERENCE",
    "RASTER_MODEL_TYPE",
    "RASTER_NODATA_DECLARED",
    "RASTER_TILED",
    "RASTER_HAS_OVERVIEWS",
    "RASTER_COMPRESSION",
    "RASTER_COG_STRUCTURE",
    "VERSION_ASSET_MANIFEST",
    "VERSION_ASSETS_COMPLETE",
    "VERSION_ASSET_QUALIFICATION",
    "VERSION_ASSET_CHECKSUMS",
    "VERSION_ASSET_CRS_CONSISTENT",
    "VERSION_ASSET_PRODUCT_CONSISTENT",
    "VERSION_TILE_OVERLAP",
    "VERSION_ASSET_COVERAGE",
    "PILOT_ADMISSION_REQUIRED",
    "PILOT_ADMISSION_MATCH",
    "PILOT_ADMISSION_APPROVED",
    "PILOT_SUBSET_APPROVED",
)


@dataclass(frozen=True, slots=True)
class Check:
    rule_code: str
    severity: str
    passed: bool
    message: str
    detail: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity '{self.severity}'")

    def describe(self) -> dict[str, Any]:
        return {
            "rule_code": self.rule_code,
            "severity": self.severity,
            "passed": self.passed,
            "message": self.message,
            "detail": self.detail,
        }


@dataclass(slots=True)
class CheckList:
    items: list[Check] = field(default_factory=list)

    def add(
        self,
        rule_code: str,
        severity: str,
        passed: bool,
        message: str,
        detail: dict[str, Any] | None = None,
    ) -> Check:
        check = Check(
            rule_code=rule_code,
            severity=severity,
            passed=passed,
            message=message,
            detail=detail,
        )
        self.items.append(check)
        return check

    @property
    def blocked(self) -> bool:
        return any(not check.passed and check.severity == BLOCKING for check in self.items)

    @property
    def failures(self) -> list[Check]:
        return [check for check in self.items if not check.passed]

    @property
    def blocking_failures(self) -> list[Check]:
        return [check for check in self.items if not check.passed and check.severity == BLOCKING]

    def describe(self) -> list[dict[str, Any]]:
        return [check.describe() for check in self.items]

    def summary(self) -> dict[str, int]:
        return {
            "total": len(self.items),
            "passed": sum(1 for check in self.items if check.passed),
            "blocking_failed": len(self.blocking_failures),
            "warning_failed": sum(
                1 for check in self.items if not check.passed and check.severity == WARNING
            ),
            "info_failed": sum(
                1 for check in self.items if not check.passed and check.severity == INFO
            ),
        }
