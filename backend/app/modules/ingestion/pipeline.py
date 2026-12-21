"""Ingestion pipeline.

    Discovery
      -> Acquisition        (local file, no network)
      -> Immutable bronze   (write-once object in the `bronze/` namespace)
      -> Integrity          (SHA-256 recomputed from the stored object)
      -> Spatial validation (CRS, geometry, raster structure)
      -> Normalisation      (repair, reproject to EPSG:4326; vector only)
      -> Registration       (dataset, version, asset, validation rows)

Rules:

- Mission 009 authorises synthetic fixtures only. A descriptor that is not
  marked synthetic is refused before any byte is read.
- Acquisition is local only. There is no download step and no URL fetch, so a
 remote origin is a configuration error, not a slow path.
- Bronze content is never modified. A retry re-uses an object whose SHA-256
  already matches and never overwrites one that differs.
- A blocking check stops the run. Nothing is registered and no normalised
  output is produced.
- Registration writes `draft` rows only. Publishing is a separate, gated act.
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shapely import from_wkb
from shapely.geometry import Polygon
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode, ValidationError
from app.modules.catalog.models import DATASET_DOMAINS
from app.modules.crs.service import (
    CrsInfo,
    TransformPlan,
    identify,
    plan_transformation,
    transform_coordinates,
)
from app.modules.ingestion.checks import BLOCKING, INFO, WARNING, CheckList
from app.modules.ingestion.raster import RASTER_SUFFIXES, RasterValidation, inspect_geotiff, validate_raster
from app.modules.ingestion.vector import (
    EVALUATED_NOT_IMPLEMENTED,
    VECTOR_SUFFIXES,
    NormalisedFeature,
    VectorDocument,
    VectorValidation,
    normalise_features,
    read_vector,
    validate_vector,
)

from app.modules.storage.base import StorageBackend
from app.modules.storage.factory import get_storage

SUPPORTED_SUFFIXES = VECTOR_SUFFIXES + RASTER_SUFFIXES
MAX_SOURCE_BYTES = 512 * 1024 * 1024

STAGE_PASSED = "passed"
STAGE_FAILED = "failed"
STAGE_SKIPPED = "skipped"
STAGE_PLANNED = "planned"

RUN_PASSED = "passed"
RUN_BLOCKED = "blocked"

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{2,119}$")


@dataclass(slots=True)
class SourceDescriptor:
    """What the caller says the source is. Nothing here is inferred."""

    slug: str
    title: str
    domain: str
    filename: str
    local_path: Path
    licence_code: str
    declared_crs: str | None = None
    expected_sha256: str | None = None
    layer: str | None = None
    allow_z_drop: bool = False
    version_label: str = "v0.1"
    access_route: str = "open"
    publisher: str | None = "TERRAMAP synthetic fixtures"
    description: str | None = None
    expected_geometry: str | None = None
    synthetic: bool = True
    max_bytes: int = MAX_SOURCE_BYTES
    tile_id: str | None = None
    source_reference: str | None = None
    source_url: str | None = None
    pilot_admission_id: uuid.UUID | None = None
    observation_start: Any = None
    observation_end: Any = None
    observation_precision: str = "unknown"
    publication_date: Any = None
    publication_precision: str = "unknown"
    temporal_kind: str = "unknown"


@dataclass(slots=True)
class StageResult:
    name: str
    status: str
    duration_ms: float
    detail: dict[str, Any] = field(default_factory=dict)

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "duration_ms": round(self.duration_ms, 3),
            "detail": self.detail,
        }


@dataclass(slots=True)
class IngestionRun:
    descriptor: SourceDescriptor
    stages: list[StageResult] = field(default_factory=list)
    status: str = RUN_BLOCKED
    checks: CheckList = field(default_factory=CheckList)
    bronze_key: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    format: str | None = None
    vector_validation: VectorValidation | None = None
    raster_validation: RasterValidation | None = None
    transform: TransformPlan | None = None
    normalised: list[NormalisedFeature] = field(default_factory=list)
    repairs: list[dict[str, Any]] = field(default_factory=list)
    bbox_4326: tuple[float, float, float, float] | None = None
    registration_plan: Any = None
    registration_result: Any = None
    pilot_admission: Any = None
    pilot_candidate: Any = None

    @property
    def blocked(self) -> bool:
        return self.status == RUN_BLOCKED

    def blocking_messages(self) -> list[str]:
        return [check.message for check in self.checks.blocking_failures]

    def describe(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "source": {
                "slug": self.descriptor.slug,
                "title": self.descriptor.title,
                "filename": self.descriptor.filename,
                "synthetic": self.descriptor.synthetic,
                "declared_crs": self.descriptor.declared_crs,
                "licence_code": self.descriptor.licence_code,
            },
            "bronze_key": self.bronze_key,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "format": self.format,
            "stages": [stage.describe() for stage in self.stages],
            "checks": self.checks.describe(),
            "check_summary": self.checks.summary(),
            "vector": self.vector_validation.describe() if self.vector_validation else None,
            "raster": self.raster_validation.describe() if self.raster_validation else None,
            "transform": self.transform.describe() if self.transform else None,
            "normalised_feature_count": len(self.normalised),
            "repairs": self.repairs[:50],
            "bbox_4326": list(self.bbox_4326) if self.bbox_4326 else None,
            "registration": (
                self.registration_plan.describe() if self.registration_plan else None
            ),
            "registration_result": (
                self.registration_result.describe() if self.registration_result else None
            ),
            "pilot_admission": (
                {
                    "id": str(self.pilot_admission.id),
                    "candidate_id": (
                        str(self.pilot_admission.candidate_id)
                        if self.pilot_admission.candidate_id
                        else None
                    ),
                    "status": self.pilot_admission.status,
                    "dataset_slug": self.pilot_admission.dataset_slug,
                    "version_label": self.pilot_admission.version_label,
                    "licence_code": self.pilot_admission.licence_code,
                    "expected_sha256": self.pilot_admission.expected_sha256,
                    "decided_by": (
                        str(self.pilot_admission.decided_by)
                        if self.pilot_admission.decided_by
                        else None
                    ),
                    "decided_at": (
                        self.pilot_admission.decided_at.isoformat()
                        if self.pilot_admission.decided_at
                        else None
                    ),
                }
                if self.pilot_admission is not None
                else None
            ),
            "blocking": [check.describe() for check in self.checks.blocking_failures],
        }


def _stage(run: IngestionRun, name: str, status: str, started: float, **detail: Any) -> None:
    run.stages.append(
        StageResult(
            name=name,
            status=status,
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail=detail,
        )
    )


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def _pilot_checks(
    run: IngestionRun,
    descriptor: SourceDescriptor,
    checks: CheckList,
    session: Any,
) -> bool:
    """Default-deny admission for one exact real dataset version.

    A non-synthetic source passes only when an approved `pilot_admission` row
    matches its slug, version, licence, checksum, size and allowed actions.
    """
    if descriptor.synthetic:
        return False
    if session is None or descriptor.pilot_admission_id is None:
        checks.add(
            "PILOT_ADMISSION_REQUIRED",
            BLOCKING,
            False,
            "a real dataset needs an approved pilot admission; none was supplied",
            {"pilot_admission_id": str(descriptor.pilot_admission_id) if descriptor.pilot_admission_id else None},
        )
        return False
    from app.modules.temporal.models import PilotAdmission

    admission = session.get(PilotAdmission, descriptor.pilot_admission_id)
    if admission is None:
        checks.add(
            "PILOT_ADMISSION_REQUIRED", BLOCKING, False,
            "the supplied pilot admission does not exist",
            {"pilot_admission_id": str(descriptor.pilot_admission_id)},
        )
        return False
    run.pilot_admission = admission
    target_ok = (
        admission.dataset_slug == descriptor.slug
        and admission.version_label == descriptor.version_label
        and admission.licence_code == descriptor.licence_code
    )
    checks.add(
        "PILOT_ADMISSION_MATCH",
        BLOCKING,
        target_ok,
        "the source target matches the admitted dataset, version and licence"
        if target_ok
        else "the source target does not match the admitted dataset, version or licence",
        {
            "admitted": {
                "dataset_slug": admission.dataset_slug,
                "version_label": admission.version_label,
                "licence_code": admission.licence_code,
            },
            "requested": {
                "dataset_slug": descriptor.slug,
                "version_label": descriptor.version_label,
                "licence_code": descriptor.licence_code,
            },
        },
    )
    actions = set(admission.allowed_actions or [])
    actions_ok = {"internal_view", "internal_analysis"}.issubset(actions)
    licence = None
    permissions: dict[str, bool] = {}
    if session is not None:
        from app.modules.reference.models import License, LicensePermission

        licence = session.scalars(
            select(License).where(License.code == admission.licence_code)
        ).first()
        if licence is not None:
            permissions = {
                row.action: bool(row.allowed)
                for row in session.scalars(
                    select(LicensePermission).where(
                        LicensePermission.license_id == licence.id
                    )
                ).all()
            }
    required_actions = sorted({"internal_view", "internal_analysis", *actions})
    missing_permissions = [
        action for action in required_actions if not permissions.get(action, False)
    ]
    licence_ok = (
        licence is not None
        and licence.review_status == "approved"
        and not missing_permissions
    )
    candidate_ok = True
    if admission.candidate_id is not None:
        from app.modules.temporal.models import PilotCandidate

        candidate = session.get(PilotCandidate, admission.candidate_id)
        if candidate is not None:
            run.pilot_candidate = candidate
        candidate_ok = bool(
            candidate is not None
            and candidate.technical_status == "qualified"
            and candidate.dataset_slug == admission.dataset_slug
            and candidate.version_label == admission.version_label
            and candidate.licence_code == admission.licence_code
            and candidate.expected_sha256 == admission.expected_sha256
            and int(candidate.file_size_bytes) == int(admission.file_size_bytes)
            and (candidate.bbox_west, candidate.bbox_south,
                 candidate.bbox_east, candidate.bbox_north)
                == (admission.bbox_west, admission.bbox_south,
                    admission.bbox_east, admission.bbox_north)
            and sorted(candidate.allowed_actions or []) == sorted(actions)
        )
    approved = (
        admission.status == "approved"
        and actions_ok
        and licence_ok
        and candidate_ok
    )
    if approved:
        approved_message = "the pilot admission is approved and the licence still permits the admitted actions"
    else:
        reasons: list[str] = []
        if admission.status != "approved":
            reasons.append(f"admission status is {admission.status}")
        if not actions_ok:
            reasons.append("admission does not cover internal view and analysis")
        if licence is None:
            reasons.append("licence row is missing")
        elif licence.review_status != "approved":
            reasons.append(f"licence is {licence.review_status}")
        if missing_permissions:
            reasons.append("licence denies: " + ", ".join(missing_permissions))
        if not candidate_ok:
            reasons.append("linked candidate is missing, unqualified or mismatched")
        approved_message = "the pilot admission is blocked: " + "; ".join(reasons)
    checks.add(
        "PILOT_ADMISSION_APPROVED",
        BLOCKING,
        approved,
        approved_message,
        {
            "status": admission.status,
            "allowed_actions": sorted(actions),
            "licence_code": admission.licence_code,
            "licence_review_status": licence.review_status if licence else None,
            "required_actions": required_actions,
            "missing_licence_permissions": missing_permissions,
            "candidate_ok": candidate_ok,
        },
    )
    checksum_ok = False
    size_ok = False
    if descriptor.local_path.is_file():
        payload = descriptor.local_path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        checksum_ok = digest == admission.expected_sha256
        size_ok = len(payload) == int(admission.file_size_bytes)
    match_ok = checksum_ok and size_ok
    checks.add(
        "PILOT_ADMISSION_MATCH",
        BLOCKING,
        match_ok,
        "the source bytes match the admitted SHA-256 and size"
        if match_ok
        else "the source bytes do not match the admitted SHA-256 or size",
        {
            "expected_sha256": admission.expected_sha256,
            "expected_size_bytes": int(admission.file_size_bytes),
            "checksum_matches": checksum_ok,
            "size_matches": size_ok,
        },
    )
    return bool(target_ok and approved and match_ok)


def _subset_approved(run: IngestionRun) -> bool:
    admission = run.pilot_admission
    if run.descriptor.synthetic:
        return True
    if admission is None or run.bbox_4326 is None:
        return False
    west, south, east, north = run.bbox_4326
    tolerance = 1e-9
    return bool(
        west >= admission.bbox_west - tolerance
        and south >= admission.bbox_south - tolerance
        and east <= admission.bbox_east + tolerance
        and north <= admission.bbox_north + tolerance
    )


def _discovery(
    run: IngestionRun, descriptor: SourceDescriptor, session: Any = None
) -> CheckList:
    checks = CheckList()
    pilot_ok = _pilot_checks(run, descriptor, checks, session)
    synthetic_ok = bool(descriptor.synthetic)
    checks.add(
        "INGEST_SYNTHETIC_ONLY",
        BLOCKING,
        synthetic_ok or pilot_ok,
        "the source is a synthetic fixture"
        if synthetic_ok
        else (
            "the source is admitted by an approved pilot admission"
            if pilot_ok
            else (
                "real-data ingestion is default-deny; it needs synthetic=true or an "
                "approved pilot admission matching the exact bytes and target"
            )
        ),
        {"synthetic": synthetic_ok, "pilot_admission": pilot_ok},
    )
    checks.add(
        "INGEST_SLUG_FORMAT",
        BLOCKING,
        bool(_SLUG.match(descriptor.slug)),
        "the dataset slug is valid"
        if _SLUG.match(descriptor.slug)
        else "the dataset slug must be 3 to 120 lowercase letters, digits or hyphens",
        {"slug": descriptor.slug},
    )
    checks.add(
        "INGEST_DOMAIN_VALID",
        BLOCKING,
        descriptor.domain in DATASET_DOMAINS,
        "the domain is known" if descriptor.domain in DATASET_DOMAINS else "unknown domain",
        {"domain": descriptor.domain, "allowed": list(DATASET_DOMAINS)},
    )
    suffix = _suffix(descriptor.filename)
    checks.add(
        "INGEST_FORMAT_SUPPORTED",
        BLOCKING,
        suffix in SUPPORTED_SUFFIXES,
        f"the format '{suffix}' has a reader"
        if suffix in SUPPORTED_SUFFIXES
        else (
            "the format has no reader in this release"
            + (" (GeoParquet is evaluated and deferred)" if suffix in EVALUATED_NOT_IMPLEMENTED else "")
        ),
        {"suffix": suffix, "supported": list(SUPPORTED_SUFFIXES)},
    )
    exists = descriptor.local_path.is_file()
    checks.add(
        "INGEST_SOURCE_LOCAL",
        BLOCKING,
        exists,
        "the local source file exists"
        if exists
        else "the local source file is missing; no download is attempted",
        {"filename": descriptor.filename, "local_only": True},
    )
    if exists:
        size = descriptor.local_path.stat().st_size
        checks.add(
            "INGEST_SOURCE_SIZE",
            BLOCKING,
            size <= descriptor.max_bytes,
            f"{size} bytes, within the {descriptor.max_bytes} byte limit"
            if size <= descriptor.max_bytes
            else f"{size} bytes exceeds the {descriptor.max_bytes} byte limit",
            {"size_bytes": size, "limit_bytes": descriptor.max_bytes},
        )
    checks.add(
        "INGEST_LICENCE_DECLARED",
        BLOCKING,
        bool(descriptor.licence_code.strip()),
        "a licence code is declared"
        if descriptor.licence_code.strip()
        else "no licence code was declared",
        {"licence_code": descriptor.licence_code},
    )
    return checks


def _integrity(run: IngestionRun, storage: StorageBackend, descriptor: SourceDescriptor) -> CheckList:
    checks = CheckList()
    assert run.bronze_key is not None
    metadata = storage.head(run.bronze_key)
    stored = storage.read(run.bronze_key)
    digest = hashlib.sha256(stored).hexdigest()

    checks.add(
        "INTEGRITY_OBJECT_PRESENT",
        BLOCKING,
        metadata is not None,
        "the bronze object is present" if metadata else "the bronze object is missing",
        {"bronze_key": run.bronze_key},
    )
    checks.add(
        "INTEGRITY_SHA256_MATCHES_STORED",
        BLOCKING,
        metadata is not None and metadata.sha256 == digest == run.sha256,
        "the stored SHA-256 matches the bytes read back"
        if metadata is not None and metadata.sha256 == digest == run.sha256
        else "the stored SHA-256 does not match the bytes read back",
        {
            "expected": run.sha256,
            "recomputed": digest,
            "backend": metadata.sha256 if metadata else None,
        },
    )
    if descriptor.expected_sha256:
        checks.add(
            "INTEGRITY_SHA256_MATCHES_SOURCE",
            BLOCKING,
            descriptor.expected_sha256.lower() == digest,
            "the SHA-256 matches the pinned value"
            if descriptor.expected_sha256.lower() == digest
            else "the SHA-256 differs from the pinned value",
            {"pinned": descriptor.expected_sha256, "actual": digest},
        )
    checks.add(
        "INTEGRITY_IMMUTABLE_NAMESPACE",
        BLOCKING,
        run.bronze_key.startswith("bronze/"),
        "the object lives in the write-once bronze namespace"
        if run.bronze_key.startswith("bronze/")
        else "the object is not in bronze/",
        {"bronze_key": run.bronze_key},
    )
    return checks


def _crs_checks(
    checks: CheckList,
    plan: TransformPlan,
    *,
    blocking: bool = True,
    prefix: str = "PIPELINE",
) -> None:
    severity = BLOCKING if blocking else WARNING
    checks.add(
        f"{prefix}_CRS_TRANSFORM_PLANNED",
        severity,
        plan.executable,
        f"transformation to EPSG:{plan.target_srid} is executable"
        if plan.executable
        else f"transformation refused: {plan.reason}",
        plan.describe(),
    )


def _vector_validation(
    run: IngestionRun,
    descriptor: SourceDescriptor,
    payload: bytes,
) -> tuple[VectorDocument, CrsInfo]:
    document = read_vector_from_bytes(payload, descriptor.filename, layer=descriptor.layer)
    run.format = document.format

    validation = validate_vector(
        document,
        expected_family=descriptor.expected_geometry,
        allow_z_drop=descriptor.allow_z_drop,
    )
    run.vector_validation = validation
    for check in validation.checks.items:
        run.checks.items.append(check)

    declared_by_file = document.declared_crs
    declared = descriptor.declared_crs or declared_by_file
    if descriptor.declared_crs and declared_by_file:
        run.checks.add(
            "PIPELINE_CRS_DECLARATION_AGREES",
            BLOCKING,
            identify(descriptor.declared_crs).srid == identify(declared_by_file).srid,
            "the descriptor and the file declare the same CRS"
            if identify(descriptor.declared_crs).srid == identify(declared_by_file).srid
            else "the descriptor and the file declare different CRS values",
            {"descriptor": descriptor.declared_crs, "file": declared_by_file},
        )

    crs = identify(declared)
    plan = plan_transformation(crs)
    run.transform = plan
    _crs_checks(run.checks, plan)
    return document, crs


def _raster_validation(
    run: IngestionRun,
    descriptor: SourceDescriptor,
    payload: bytes,
) -> None:
    inspection = inspect_geotiff(payload)
    run.format = "GEOTIFF"
    validation = validate_raster(inspection)
    run.raster_validation = validation
    for check in validation.checks.items:
        run.checks.items.append(check)

    if descriptor.declared_crs:
        declared = identify(descriptor.declared_crs)
        run.checks.add(
            "PIPELINE_CRS_DECLARATION_AGREES",
            BLOCKING,
            declared.srid == inspection.crs_srid,
            "the descriptor and the GeoKeys declare the same CRS"
            if declared.srid == inspection.crs_srid
            else "the descriptor and the GeoKeys declare different CRS values",
            {"descriptor": descriptor.declared_crs, "geokeys_srid": inspection.crs_srid},
        )

    if inspection.crs_srid:
        plan = plan_transformation(identify(inspection.crs_srid))
        run.transform = plan
        # Rasters are stored and served in their native CRS (ADR-007, GIS
        # architecture): a plan is recorded for information, not executed.
        _crs_checks(
            run.checks,
            plan,
            blocking=False,
            prefix="PIPELINE_RASTER",
        )
        _raster_extent(run, inspection, plan)


def _raster_extent(run: IngestionRun, inspection, plan: TransformPlan) -> None:  # noqa: ANN001
    """Extent of the raster in EPSG:4326, from the four corners of its frame."""
    if not inspection.origin or not inspection.pixel_size:
        return
    origin_x, origin_y = inspection.origin
    scale_x, scale_y = inspection.pixel_size
    native = (
        origin_x,
        origin_y - inspection.height * scale_y,
        origin_x + inspection.width * scale_x,
        origin_y,
    )
    if not plan.executable:
        run.checks.add(
            "PIPELINE_RASTER_EXTENT",
            WARNING,
            False,
            "the extent cannot be expressed in EPSG:4326 without an executable plan",
            {"native_bbox": list(native)},
        )
        return
    corners = [
        (native[0], native[1]),
        (native[2], native[1]),
        (native[2], native[3]),
        (native[0], native[3]),
    ]
    projected = [transform_coordinates(plan, x, y) for x, y in corners]
    xs = [point[0] for point in projected]
    ys = [point[1] for point in projected]
    run.bbox_4326 = (min(xs), min(ys), max(xs), max(ys))
    run.checks.add(
        "PIPELINE_RASTER_EXTENT",
        INFO,
        True,
        "the extent was projected from the four corners of the frame",
        {
            "native_bbox": list(native),
            "bbox_4326": list(run.bbox_4326),
            "note": "a four-corner extent is exact only for a raster with no rotation",
        },
    )


def _normalisation(run: IngestionRun, document: VectorDocument) -> None:
    plan = run.transform
    if plan is None or not plan.executable:
        raise AppError(
            code=ErrorCode.CRS_TRANSFORM_REFUSED,
            message="normalisation needs an executable transformation plan",
            status=422,
        )

    if plan.status == "identity":

        def apply(x, y, z=None):  # noqa: ANN001 - shapely passes coordinate tuples
            return x, y

    else:
        assert plan.transformer is not None
        move = plan.transformer.transform

        def apply(x, y, z=None):  # noqa: ANN001
            return move(x, y)

    features, repairs = normalise_features(document.features, apply)
    run.normalised = features
    run.repairs = repairs

    still_invalid = [
        item.source_fid
        for item in features
        if not from_wkb(bytes.fromhex(item.wkb_hex)).is_valid
    ]
    dropped = [item for item in repairs if item.get("dropped")]
    run.checks.add(
        "PIPELINE_REPAIR_REPORT",
        WARNING,
        not dropped,
        f"{len(repairs)} geometry repair(s) recorded, none dropped"
        if not dropped
        else f"{len(dropped)} geometry(ies) could not be repaired and were dropped",
        {"repairs": repairs[:50], "dropped": len(dropped)},
    )
    run.checks.add(
        "PIPELINE_NORMALISED_FEATURES",
        BLOCKING,
        bool(features),
        f"{len(features)} feature(s) normalised to EPSG:4326"
        if features
        else "no feature survived validation and normalisation",
        {"count": len(features)},
    )
    run.checks.add(
        "PIPELINE_NORMALISED_GEOMETRY_VALID",
        BLOCKING,
        not still_invalid,
        "every normalised geometry is valid in EPSG:4326"
        if not still_invalid
        else f"{len(still_invalid)} normalised geometry(ies) are invalid",
        {"source_fids": still_invalid[:50]},
    )

    if features:
        geometries = [from_wkb(bytes.fromhex(item.wkb_hex)) for item in features]
        xs = [geometry.bounds[0] for geometry in geometries] + [
            geometry.bounds[2] for geometry in geometries
        ]
        ys = [geometry.bounds[1] for geometry in geometries] + [
            geometry.bounds[3] for geometry in geometries
        ]
        run.bbox_4326 = (min(xs), min(ys), max(xs), max(ys))


def read_vector_from_bytes(
    payload: bytes, filename: str, layer: str | None = None
) -> VectorDocument:
    """Read a vector document from bytes, via a temporary file for GeoPackage."""
    suffix = _suffix(filename)
    if suffix in (".geojson", ".json"):
        from app.modules.ingestion.vector import read_geojson

        return read_geojson(payload)
    if suffix in (".gpkg", ".sqlite"):
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            handle.write(payload)
            temporary = Path(handle.name)
        try:
            return read_vector(temporary, layer=layer)
        finally:
            temporary.unlink(missing_ok=True)
    raise ValidationError(
        "the file is not a supported vector format",
        [{"field": "filename", "message": suffix}],
    )


def run_ingestion(
    descriptor: SourceDescriptor,
    *,
    storage: StorageBackend | None = None,
    session: Any = None,
    dry_run: bool = True,
) -> IngestionRun:
    """Run every stage in order and stop at the first blocking failure."""
    backend = storage or get_storage()
    run = IngestionRun(descriptor=descriptor)

    started = time.perf_counter()
    discovery = _discovery(run, descriptor, session)
    run.checks.items.extend(discovery.items)
    _stage(
        run,
        "discovery",
        STAGE_PASSED if not discovery.blocked else STAGE_FAILED,
        started,
        checks=discovery.summary(),
    )
    if discovery.blocked:
        return run

    started = time.perf_counter()
    try:
        key, reused = _acquisition_key(run, descriptor, backend)
    except (OSError, AppError) as exc:
        _stage(
            run,
            "acquisition",
            STAGE_FAILED,
            started,
            error=type(exc).__name__,
            message=str(exc),
        )
        run.checks.add(
            "INTEGRITY_OBJECT_PRESENT",
            BLOCKING,
            False,
            "acquisition failed, so no bronze object exists",
            {"error": type(exc).__name__},
        )
        return run
    _stage(
        run,
        "acquisition",
        STAGE_PASSED,
        started,
        bronze_key=key,
        size_bytes=run.size_bytes,
        reused=reused,
        note=(
            "an object with this SHA-256 already existed and was not rewritten"
            if reused
            else None
        ),
    )

    started = time.perf_counter()
    integrity = _integrity(run, backend, descriptor)
    run.checks.items.extend(integrity.items)
    _stage(
        run,
        "integrity",
        STAGE_PASSED if not integrity.blocked else STAGE_FAILED,
        started,
        checks=integrity.summary(),
        sha256=run.sha256,
    )
    if integrity.blocked:
        return run

    started = time.perf_counter()
    payload = backend.read(run.bronze_key or "")
    suffix = _suffix(descriptor.filename)
    document: VectorDocument | None = None
    try:
        if suffix in VECTOR_SUFFIXES:
            document, _crs = _vector_validation(run, descriptor, payload)
        else:
            _raster_validation(run, descriptor, payload)
    except AppError:
        raise
    validation_blocked = run.checks.blocked
    _stage(
        run,
        "spatial_validation",
        STAGE_FAILED if validation_blocked else STAGE_PASSED,
        started,
        checks=run.checks.summary(),
        format=run.format,
    )
    if validation_blocked:
        return run

    started = time.perf_counter()
    if document is not None:
        try:
            _normalisation(run, document)
        except AppError as exc:
            run.checks.add(
                "PIPELINE_NORMALISATION",
                BLOCKING,
                False,
                f"normalisation failed: {exc.message}",
                {"code": exc.code},
            )
            _stage(run, "normalisation", STAGE_FAILED, started, error=exc.code)
            return run
        _stage(
            run,
            "normalisation",
            STAGE_PASSED,
            started,
            features=len(run.normalised),
            repairs=len(run.repairs),
            z_dropped=sum(1 for item in run.normalised if item.z_dropped),
            bbox_4326=list(run.bbox_4326) if run.bbox_4326 else None,
        )
    else:
        _stage(
            run,
            "normalisation",
            STAGE_SKIPPED,
            started,
            reason="rasters are stored in their native CRS and are not reprojected",
        )

    if not descriptor.synthetic:
        subset_ok = _subset_approved(run)
        run.checks.add(
            "PILOT_SUBSET_APPROVED",
            BLOCKING,
            subset_ok,
            "the dataset extent lies inside the approved pilot subset"
            if subset_ok
            else "the dataset extent is outside the approved pilot subset or could not be determined",
            {"bbox_4326": list(run.bbox_4326) if run.bbox_4326 else None},
        )
        if not subset_ok:
            _stage(run, "pilot_subset", STAGE_FAILED, started, bbox_4326=list(run.bbox_4326) if run.bbox_4326 else None)
            return run

    started = time.perf_counter()
    from app.modules.ingestion.registration import plan_registration, register

    plan = plan_registration(run)
    run.registration_plan = plan
    if dry_run or session is None:
        _stage(
            run,
            "registration",
            STAGE_PLANNED,
            started,
            dataset=plan.dataset.slug,
            version=plan.version_label,
            assets=len(plan.assets),
            reports=len(plan.reports),
            note="dry run: no rows were written" if dry_run else "no session was provided",
        )
    else:
        result = register(session, plan, run=run)
        run.registration_result = result
        _stage(
            run,
            "registration",
            STAGE_PASSED,
            started,
            dataset_id=str(result.dataset_id),
            version_id=str(result.version_id),
            dataset_created=result.dataset_created,
            assets=result.asset_count,
            reports=result.report_count,
        )

    run.status = RUN_PASSED
    return run


def _acquisition_key(
    run: IngestionRun,
    descriptor: SourceDescriptor,
    storage: StorageBackend,
) -> tuple[str, bool]:
    """Acquire into bronze and return (storage key, reused)."""
    payload = descriptor.local_path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    run.sha256 = digest
    run.size_bytes = len(payload)
    key = f"bronze/{descriptor.slug}/{digest}/{descriptor.filename}"

    existing = storage.head(key)
    if existing is not None:
        run.bronze_key = key
        return key, True
    storage.put(key, payload)
    run.bronze_key = key
    return key, False


def synthetic_environment_guard() -> None:
    """Registration of a synthetic fixture outside a local run is refused."""
    settings = get_settings()
    if settings.environment not in ("local", "ci"):
        raise AppError(
            code=ErrorCode.INGESTION_NOT_AUTHORIZED,
            message=(
                "a synthetic fixture may only be registered in a local or CI environment; "
                f"the environment is '{settings.environment}'"
            ),
            status=403,
        )


def bbox_polygon(bbox: tuple[float, float, float, float]) -> Polygon:
    west, south, east, north = bbox
    return Polygon(
        [(west, south), (east, south), (east, north), (west, north), (west, south)]
    )


__all__ = [
    "IngestionRun",
    "SourceDescriptor",
    "StageResult",
    "bbox_polygon",
    "read_vector_from_bytes",
    "run_ingestion",
    "synthetic_environment_guard",
]
