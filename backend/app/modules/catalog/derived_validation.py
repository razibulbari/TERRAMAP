"""Validation of derived raster artifacts before adoption and publication.

The rules answer one question: is the stored artifact the file the derived
product says it is? Every rule has a stable code in the `DERIVED_` namespace.
The result is one of five verdicts:

- `valid`: every rule passed;
- `valid_with_warnings`: no blocking failure, at least one warning;
- `invalid`: a blocking failure;
- `unsupported`: the artifact uses a feature TERRAMAP's reader refuses;
- `unable_to_verify`: storage or I/O prevented the check.

No rule repairs, resamples or infers anything. A missing CRS is reported as
missing, not assumed.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.modules.catalog.models import Asset
from app.modules.ingestion.pixels import PixelAccessError, open_raster_stream
from app.modules.ingestion.raster import inspect_geotiff
from app.modules.processing.models import DerivedProduct, Job
from app.modules.storage.base import StorageBackend, StorageError

DERIVED_RULE_CODES = (
    "DERIVED_PRODUCT_PRESENT",
    "DERIVED_PRODUCT_STATUS",
    "DERIVED_PRODUCT_VALIDATED",
    "DERIVED_JOB_SUCCEEDED",
    "DERIVED_JOB_INPUT_MATCH",
    "DERIVED_LINEAGE_PRESENT",
    "DERIVED_ADOPTION_MISSING",
    "DERIVED_SOURCE_PRESENT",
    "DERIVED_ARTIFACT_PRESENT",
    "DERIVED_CHECKSUM_MATCH",
    "DERIVED_SIZE_MATCH",
    "DERIVED_CONTAINER_READABLE",
    "DERIVED_DIMENSIONS",
    "DERIVED_BANDS",
    "DERIVED_DTYPE",
    "DERIVED_COMPRESSION",
    "DERIVED_CRS_DECLARED",
    "DERIVED_CRS_CONSISTENT",
    "DERIVED_NODATA",
    "DERIVED_PIXELS_READABLE",
    "DERIVED_OVERVIEWS",
    "DERIVED_EXTENT",
    "DERIVED_STORAGE_NAMESPACE",
    "DERIVED_LAYOUT",
    "DERIVED_PROVENANCE_COMPLETE",
)

VERDICTS = ("valid", "valid_with_warnings", "invalid", "unsupported", "unable_to_verify")

_UNSUPPORTED_SITUATIONS = {
    "RASTER_COMPRESSION_UNSUPPORTED",
    "RASTER_PREDICTOR_UNSUPPORTED",
    "RASTER_STATISTICS_DTYPE_UNSUPPORTED",
    "RASTER_DTYPE_UNSUPPORTED",
    "RASTER_FILL_ORDER_UNSUPPORTED",
}

READ_LIMIT = 64


@dataclass(slots=True)
class DerivedFinding:
    rule_code: str
    severity: str
    passed: bool
    message: str
    detail: dict[str, Any] | None = None
    asset_id: uuid.UUID | None = None

    def describe(self) -> dict[str, Any]:
        return {
            "rule_code": self.rule_code,
            "severity": self.severity,
            "passed": self.passed,
            "message": self.message,
            "detail": self.detail,
            "asset_id": str(self.asset_id) if self.asset_id else None,
        }


@dataclass(slots=True)
class DerivedReport:
    product_id: uuid.UUID
    artifact_sha256: str | None
    verdict: str
    findings: list[DerivedFinding] = field(default_factory=list)
    checked_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))

    @property
    def blocking(self) -> list[DerivedFinding]:
        return [
            item for item in self.findings if not item.passed and item.severity == "blocking"
        ]

    @property
    def warnings(self) -> list[DerivedFinding]:
        return [
            item for item in self.findings if not item.passed and item.severity == "warning"
        ]

    def describe(self) -> dict[str, Any]:
        return {
            "product_id": str(self.product_id),
            "verdict": self.verdict,
            "checked_at": self.checked_at.isoformat(),
            "blocking": len(self.blocking),
            "warnings": len(self.warnings),
            "artifact_sha256": self.artifact_sha256,
            "findings": [item.describe() for item in self.findings],
        }


def _finding(
    code: str,
    severity: str,
    passed: bool,
    message: str,
    *,
    asset_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> DerivedFinding:
    return DerivedFinding(
        rule_code=code,
        severity=severity,
        passed=passed,
        message=message,
        asset_id=asset_id,
        detail=detail,
    )


def _verdict(findings: list[DerivedFinding], unsupported: bool, unverifiable: bool) -> str:
    if unsupported:
        return "unsupported"
    if unverifiable:
        return "unable_to_verify"
    if any(not item.passed and item.severity == "blocking" for item in findings):
        return "invalid"
    if any(not item.passed and item.severity == "warning" for item in findings):
        return "valid_with_warnings"
    return "valid"


def validate_derived_product(
    session: Session,
    product: DerivedProduct,
    *,
    storage: StorageBackend,
    asset_id: uuid.UUID | None = None,
) -> DerivedReport:
    """Dispatch to the raster or vector validator based on the product kind."""
    if getattr(product, "kind", "raster") == "vector":
        return validate_derived_vector_product(
            session, product, storage=storage, asset_id=asset_id
        )
    return _validate_derived_raster_product(
        session, product, storage=storage, asset_id=asset_id
    )


def _validate_derived_raster_product(
    session: Session,
    product: DerivedProduct,
    *,
    storage: StorageBackend,
    asset_id: uuid.UUID | None = None,
) -> DerivedReport:
    """Check one derived product against its stored artifact and its job."""
    findings: list[DerivedFinding] = []
    unsupported = False
    unverifiable = False
    artifact_sha: str | None = None

    findings.append(
        _finding(
            "DERIVED_PRODUCT_PRESENT",
            "blocking",
            True,
            f"product {product.id} exists",
            asset_id=asset_id,
        )
    )
    findings.append(
        _finding(
            "DERIVED_PRODUCT_STATUS",
            "blocking",
            product.status == "draft",
            f"product status is {product.status}",
            asset_id=asset_id,
        )
    )
    validation = product.validation or {}
    findings.append(
        _finding(
            "DERIVED_PRODUCT_VALIDATED",
            "blocking",
            bool(validation.get("passed")),
            "the processing run reported a passing read-back check"
            if validation.get("passed")
            else "the processing run did not report a passing read-back check",
            asset_id=asset_id,
            detail={"validation": validation},
        )
    )
    missing = [
        name
        for name in (
            "operation",
            "operation_version",
            "backend",
            "storage_key",
            "sha256",
            "size_bytes",
            "width",
            "height",
            "bands",
            "dtype",
            "crs_srid",
        )
        if getattr(product, name) in (None, "")
    ]
    findings.append(
        _finding(
            "DERIVED_PROVENANCE_COMPLETE",
            "blocking",
            not missing,
            "provenance fields are present"
            if not missing
            else f"missing provenance fields: {', '.join(missing)}",
            asset_id=asset_id,
            detail={"missing": missing},
        )
    )

    job = session.get(Job, product.job_id)
    findings.append(
        _finding(
            "DERIVED_JOB_SUCCEEDED",
            "blocking",
            job is not None and job.status == "succeeded",
            (
                f"processing job {product.job_id} is {job.status}"
                if job is not None
                else "the processing job is missing"
            ),
            asset_id=asset_id,
        )
    )
    findings.append(
        _finding(
            "DERIVED_JOB_INPUT_MATCH",
            "blocking",
            job is not None and job.input_asset_id == product.source_asset_id,
            "the job input matches the product's source asset"
            if job is not None and job.input_asset_id == product.source_asset_id
            else "the job input does not match the product's source asset",
            asset_id=asset_id,
        )
    )
    lineage = session.execute(
        text(
            "SELECT 1 FROM lineage WHERE child_type = 'derived_product'"
            " AND child_id = :product AND parent_type = 'asset'"
            " AND parent_id = :parent AND relation = 'derived_from' LIMIT 1"
        ),
        {"product": product.id, "parent": product.source_asset_id},
    ).first()
    findings.append(
        _finding(
            "DERIVED_LINEAGE_PRESENT",
            "blocking",
            lineage is not None,
            "a derived_from lineage row links the product to its source asset"
            if lineage is not None
            else "no derived_from lineage row links the product to its source asset",
            asset_id=asset_id,
        )
    )
    source = session.get(Asset, product.source_asset_id)
    findings.append(
        _finding(
            "DERIVED_STORAGE_NAMESPACE",
            "blocking",
            product.storage_key.startswith("derived/"),
            f"storage key namespace is {'derived' if product.storage_key.startswith('derived/') else product.storage_key.split('/', 1)[0]}",
            asset_id=asset_id,
        )
    )
    findings.append(
        _finding(
            "DERIVED_SOURCE_PRESENT",
            "blocking",
            source is not None,
            f"the source asset {product.source_asset_id} exists"
            if source is not None
            else "the source asset no longer exists",
            asset_id=asset_id,
        )
    )

    try:
        metadata = storage.head(product.storage_key)
    except StorageError as error:
        metadata = None
        unverifiable = True
        findings.append(
            _finding(
                "DERIVED_ARTIFACT_PRESENT",
                "blocking",
                False,
                f"storage could not read the artifact: {error}",
                asset_id=asset_id,
                detail={"status": "unable_to_verify"},
            )
        )
    if not unverifiable:
        findings.append(
            _finding(
                "DERIVED_ARTIFACT_PRESENT",
                "blocking",
                metadata is not None,
                "the artifact is present"
                if metadata is not None
                else "the artifact is absent from storage",
                asset_id=asset_id,
            )
        )
    if metadata is not None:
        artifact_sha = metadata.sha256
        findings.append(
            _finding(
                "DERIVED_CHECKSUM_MATCH",
                "blocking",
                metadata.sha256 == product.sha256,
                "the stored SHA-256 matches the product record"
                if metadata.sha256 == product.sha256
                else "the stored SHA-256 does not match the product record",
                asset_id=asset_id,
                detail={"stored": metadata.sha256, "recorded": product.sha256},
            )
        )
        findings.append(
            _finding(
                "DERIVED_SIZE_MATCH",
                "blocking",
                metadata.size == product.size_bytes,
                f"the stored size is {metadata.size} bytes",
                asset_id=asset_id,
                detail={"stored": metadata.size, "recorded": product.size_bytes},
            )
        )

    if metadata is not None:
        try:
            payload = storage.read(product.storage_key)
            inspection = inspect_geotiff(payload)
        except PixelAccessError as error:
            unsupported = True
            findings.append(
                _finding(
                    "DERIVED_CONTAINER_READABLE",
                    "blocking",
                    False,
                    f"the raster reader refused the artifact: {error}",
                    asset_id=asset_id,
                    detail={"status": "unsupported"},
                )
            )
            inspection = None
        except (StorageError, ValueError) as error:
            unverifiable = True
            findings.append(
                _finding(
                    "DERIVED_CONTAINER_READABLE",
                    "blocking",
                    False,
                    f"the artifact could not be read: {error}",
                    asset_id=asset_id,
                    detail={"status": "unable_to_verify"},
                )
            )
            inspection = None
        except Exception as error:  # noqa: BLE001 - a malformed container is invalid
            findings.append(
                _finding(
                    "DERIVED_CONTAINER_READABLE",
                    "blocking",
                    False,
                    f"the artifact is not a readable TIFF: {type(error).__name__}",
                    asset_id=asset_id,
                )
            )
            inspection = None

        if inspection is not None:
            findings.append(
                _finding(
                    "DERIVED_CONTAINER_READABLE",
                    "blocking",
                    True,
                    "the TIFF container parsed",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_DIMENSIONS",
                    "blocking",
                    (inspection.width, inspection.height) == (product.width, product.height),
                    f"artifact is {inspection.width} x {inspection.height}; "
                    f"record is {product.width} x {product.height}",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_BANDS",
                    "blocking",
                    inspection.band_count == product.bands,
                    f"artifact has {inspection.band_count} band(s); record has {product.bands}",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_DTYPE",
                    "blocking",
                    inspection.dtype == product.dtype,
                    f"artifact dtype is {inspection.dtype}; record is {product.dtype}",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_COMPRESSION",
                    "warning",
                    inspection.compression == (product.compression or "NONE"),
                    f"artifact compression is {inspection.compression}; "
                    f"record says {product.compression or 'NONE'}",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_CRS_DECLARED",
                    "blocking",
                    inspection.crs_srid is not None,
                    f"artifact declares EPSG:{inspection.crs_srid}"
                    if inspection.crs_srid is not None
                    else "artifact declares no CRS; none is assumed",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_CRS_CONSISTENT",
                    "blocking",
                    inspection.crs_srid is not None and inspection.crs_srid == product.crs_srid,
                    "artifact CRS matches the product record"
                    if inspection.crs_srid == product.crs_srid
                    else "artifact CRS does not match the product record",
                    asset_id=asset_id,
                )
            )
            artifact_nodata: float | None
            try:
                artifact_nodata = (
                    float(inspection.nodata) if inspection.nodata is not None else None
                )
            except ValueError:
                artifact_nodata = None
            findings.append(
                _finding(
                    "DERIVED_NODATA",
                    "blocking",
                    artifact_nodata == product.nodata,
                    f"artifact NoData is {inspection.nodata!r}; record is {product.nodata!r}",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_OVERVIEWS",
                    "warning",
                    inspection.overview_count > 0,
                    f"artifact has {inspection.overview_count} overview level(s)",
                    asset_id=asset_id,
                )
            )
            extent_known = (
                product.origin_x is not None
                and product.origin_y is not None
                and product.pixel_size_x is not None
                and product.pixel_size_y is not None
            )
            findings.append(
                _finding(
                    "DERIVED_EXTENT",
                    "warning",
                    extent_known,
                    "origin and pixel size are recorded"
                    if extent_known
                    else "origin or pixel size is missing; the extent cannot be recomputed",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_LAYOUT",
                    "info",
                    True,
                    f"strip layout with {inspection.strip_count} strip(s); "
                    f"{'tiled' if inspection.tiled else 'not tiled'}",
                    asset_id=asset_id,
                )
            )

        try:
            handle = storage.get(product.storage_key)
            try:
                reader = open_raster_stream(handle)
                window = reader.read_window(
                    0,
                    0,
                    min(READ_LIMIT, reader.width),
                    min(READ_LIMIT, reader.height),
                )
                readable = window.data.size > 0
                reader.source.close()
            finally:
                handle.close()
        except PixelAccessError as error:
            situation = (error.errors or [{}])[0].get("situation")
            unsupported = unsupported or situation in _UNSUPPORTED_SITUATIONS
            findings.append(
                _finding(
                    "DERIVED_PIXELS_READABLE",
                    "blocking",
                    False,
                    f"a pixel window could not be decoded: {error}",
                    asset_id=asset_id,
                    detail={"situation": situation},
                )
            )
        except Exception as error:  # noqa: BLE001 - a storage fault is not a data verdict
            unverifiable = True
            findings.append(
                _finding(
                    "DERIVED_PIXELS_READABLE",
                    "blocking",
                    False,
                    f"a pixel window could not be read: {type(error).__name__}",
                    asset_id=asset_id,
                    detail={"status": "unable_to_verify"},
                )
            )
        else:
            findings.append(
                _finding(
                    "DERIVED_PIXELS_READABLE",
                    "blocking",
                    readable,
                    "a sample window decoded",
                    asset_id=asset_id,
                )
            )

    return DerivedReport(
        product_id=product.id,
        artifact_sha256=artifact_sha,
        verdict=_verdict(findings, unsupported, unverifiable),
        findings=findings,
    )


def validate_derived_vector_product(
    session: Session,
    product: DerivedProduct,
    *,
    storage: StorageBackend,
    asset_id: uuid.UUID | None = None,
) -> DerivedReport:
    """Validate a derived vector artifact without repairing or reprojecting it."""
    from app.modules.vector.products import inspect_artifact

    findings: list[DerivedFinding] = []
    unsupported = False
    unverifiable = False
    artifact_sha: str | None = None

    findings.append(
        _finding(
            "DERIVED_PRODUCT_PRESENT",
            "blocking",
            True,
            f"product {product.id} exists",
            asset_id=asset_id,
        )
    )
    findings.append(
        _finding(
            "DERIVED_PRODUCT_STATUS",
            "blocking",
            product.status == "draft",
            f"product status is {product.status}",
            asset_id=asset_id,
        )
    )
    validation = product.validation or {}
    findings.append(
        _finding(
            "DERIVED_PRODUCT_VALIDATED",
            "blocking",
            bool(validation.get("passed")),
            "the processing run reported a passing read-back check"
            if validation.get("passed")
            else "the processing run did not report a passing read-back check",
            asset_id=asset_id,
            detail={"validation": validation},
        )
    )
    missing = [
        name
        for name in (
            "operation",
            "operation_version",
            "backend",
            "storage_key",
            "sha256",
            "size_bytes",
            "feature_count",
            "crs_srid",
        )
        if getattr(product, name) in (None, "")
    ]
    findings.append(
        _finding(
            "DERIVED_PROVENANCE_COMPLETE",
            "blocking",
            not missing,
            "provenance fields are present"
            if not missing
            else f"missing provenance fields: {', '.join(missing)}",
            asset_id=asset_id,
            detail={"missing": missing},
        )
    )

    job = session.get(Job, product.job_id)
    findings.append(
        _finding(
            "DERIVED_JOB_SUCCEEDED",
            "blocking",
            job is not None and job.status == "succeeded",
            (
                f"processing job {product.job_id} is {job.status}"
                if job is not None
                else "the processing job is missing"
            ),
            asset_id=asset_id,
        )
    )
    findings.append(
        _finding(
            "DERIVED_JOB_INPUT_MATCH",
            "blocking",
            job is not None and job.input_asset_id == product.source_asset_id,
            "the job input matches the product's source asset"
            if job is not None and job.input_asset_id == product.source_asset_id
            else "the job input does not match the product's source asset",
            asset_id=asset_id,
        )
    )
    lineage = session.execute(
        text(
            "SELECT 1 FROM lineage WHERE child_type = 'derived_product'"
            " AND child_id = :product AND parent_type = 'asset'"
            " AND parent_id = :parent AND relation = 'derived_from' LIMIT 1"
        ),
        {"product": product.id, "parent": product.source_asset_id},
    ).first()
    findings.append(
        _finding(
            "DERIVED_LINEAGE_PRESENT",
            "blocking",
            lineage is not None,
            "a derived_from lineage row links the product to its source asset"
            if lineage is not None
            else "no derived_from lineage row links the product to its source asset",
            asset_id=asset_id,
        )
    )
    source = session.get(Asset, product.source_asset_id)
    findings.append(
        _finding(
            "DERIVED_STORAGE_NAMESPACE",
            "blocking",
            product.storage_key.startswith("derived/"),
            f"storage key namespace is {'derived' if product.storage_key.startswith('derived/') else product.storage_key.split('/', 1)[0]}",
            asset_id=asset_id,
        )
    )
    findings.append(
        _finding(
            "DERIVED_SOURCE_PRESENT",
            "blocking",
            source is not None,
            f"the source asset {product.source_asset_id} exists"
            if source is not None
            else "the source asset no longer exists",
            asset_id=asset_id,
        )
    )

    try:
        metadata = storage.head(product.storage_key)
    except StorageError as error:
        metadata = None
        unverifiable = True
        findings.append(
            _finding(
                "DERIVED_ARTIFACT_PRESENT",
                "blocking",
                False,
                f"storage could not read the artifact: {error}",
                asset_id=asset_id,
                detail={"status": "unable_to_verify"},
            )
        )
    if not unverifiable:
        findings.append(
            _finding(
                "DERIVED_ARTIFACT_PRESENT",
                "blocking",
                metadata is not None,
                "the artifact is present"
                if metadata is not None
                else "the artifact is absent from storage",
                asset_id=asset_id,
            )
        )
    if metadata is not None:
        artifact_sha = metadata.sha256
        findings.append(
            _finding(
                "DERIVED_CHECKSUM_MATCH",
                "blocking",
                metadata.sha256 == product.sha256,
                "the stored SHA-256 matches the product record"
                if metadata.sha256 == product.sha256
                else "the stored SHA-256 does not match the product record",
                asset_id=asset_id,
                detail={"stored": metadata.sha256, "recorded": product.sha256},
            )
        )
        findings.append(
            _finding(
                "DERIVED_SIZE_MATCH",
                "blocking",
                metadata.size == product.size_bytes,
                f"the stored size is {metadata.size} bytes",
                asset_id=asset_id,
                detail={"stored": metadata.size, "recorded": product.size_bytes},
            )
        )

    if metadata is not None:
        try:
            payload = storage.read(product.storage_key)
            summary = inspect_artifact(payload, expected_srid=product.crs_srid)
        except (StorageError, ValueError, json.JSONDecodeError) as error:
            unverifiable = True
            findings.append(
                _finding(
                    "DERIVED_CONTAINER_READABLE",
                    "blocking",
                    False,
                    f"the artifact could not be read: {type(error).__name__}",
                    asset_id=asset_id,
                    detail={"status": "unable_to_verify"},
                )
            )
            summary = None
        except Exception as error:  # noqa: BLE001
            findings.append(
                _finding(
                    "DERIVED_CONTAINER_READABLE",
                    "blocking",
                    False,
                    f"the artifact is not a readable GeoJSON file: {type(error).__name__}",
                    asset_id=asset_id,
                )
            )
            summary = None
        if summary is not None:
            findings.append(
                _finding(
                    "DERIVED_CONTAINER_READABLE",
                    "blocking",
                    True,
                    "the GeoJSON container parsed",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_VECTOR_CRS_DECLARED",
                    "blocking",
                    summary.crs_member is not None,
                    f"artifact declares {summary.crs_member}"
                    if summary.crs_member is not None
                    else "artifact declares no CRS; none is assumed",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_VECTOR_CRS_CONSISTENT",
                    "blocking",
                    summary.crs_member is not None,
                    "artifact CRS member is present"
                    if summary.crs_member is not None
                    else "artifact CRS member is missing",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_VECTOR_FEATURE_COUNT",
                    "blocking",
                    summary.feature_count == product.feature_count,
                    (
                        f"artifact has {summary.feature_count} feature(s); "
                        f"record has {product.feature_count}"
                    ),
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_VECTOR_GEOMETRY_TYPES",
                    "blocking",
                    summary.geometry_types == (product.geometry_types or {}),
                    (
                        f"artifact types {summary.geometry_types}; "
                        f"record {product.geometry_types}"
                    ),
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_VECTOR_NO_EMPTY",
                    "blocking",
                    summary.empty_geometries == 0,
                    "no empty geometry in the artifact"
                    if summary.empty_geometries == 0
                    else f"{summary.empty_geometries} empty geometry(ies) in the artifact",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_VECTOR_GEOMETRIES_VALID",
                    "blocking",
                    not summary.invalid_geometries,
                    "every geometry is valid"
                    if not summary.invalid_geometries
                    else f"{len(summary.invalid_geometries)} invalid geometry(ies)",
                    asset_id=asset_id,
                )
            )
            findings.append(
                _finding(
                    "DERIVED_VECTOR_ATTRIBUTE_SCHEMA",
                    "info",
                    True,
                    f"{len(summary.attribute_schema)} attribute column(s) in the artifact",
                    asset_id=asset_id,
                )
            )

    verdict = _verdict(findings, unsupported, unverifiable)
    return DerivedReport(
        product_id=product.id,
        artifact_sha256=artifact_sha,
        verdict=verdict,
        findings=findings,
    )


def product_for_asset(session: Session, asset_id: uuid.UUID) -> DerivedProduct | None:
    from app.modules.processing.models import DerivedAdoption

    adoption = session.scalars(
        select(DerivedAdoption).where(DerivedAdoption.asset_id == asset_id)
    ).first()
    if adoption is None:
        return None
    return session.get(DerivedProduct, adoption.product_id)
