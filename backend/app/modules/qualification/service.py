"""Source qualification statuses, evidence rules and use-specific gates.

Mission 019 defines a repeatable qualification process for real geographic data.
This module is the executable part of that process. It never approves a source
by itself and it never weakens the existing licence permission model:

- Technical qualification is separate from legal permission.
- ``permissions`` records approved uses and stays deny-by-default.
- ``terms_assessment`` records what the source terms appear to say. It is
  evidence, not an approval.
- ``QUARANTINED`` and ``REJECTED`` sources always resolve to no permissions.
- A claimed approval status without the required evidence is downgraded to
  ``QUARANTINED`` and resolved to no permissions.
- Unknown or unverified CRS evidence fails technical qualification.
- Observation/boundary dates and publication/release dates stay separate.

The existing ingestion pipeline still refuses non-synthetic sources with
``INGEST_SYNTHETIC_ONLY``. No source in Mission 019 reaches an approval status,
so that guard stays in place.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

BLOCKING = "blocking"
WARNING = "warning"
INFO = "info"
SEVERITIES = (BLOCKING, WARNING, INFO)

DISCOVERED = "DISCOVERED"
METADATA_REVIEWED = "METADATA_REVIEWED"
TECHNICALLY_QUALIFIED = "TECHNICALLY_QUALIFIED"
LICENCE_REVIEWED = "LICENCE_REVIEWED"
INTERNAL_USE_APPROVED = "INTERNAL_USE_APPROVED"
PUBLICATION_APPROVED = "PUBLICATION_APPROVED"
REDISTRIBUTION_APPROVED = "REDISTRIBUTION_APPROVED"
QUARANTINED = "QUARANTINED"
REJECTED = "REJECTED"

QUALIFICATION_STATUSES = (
    DISCOVERED,
    METADATA_REVIEWED,
    TECHNICALLY_QUALIFIED,
    LICENCE_REVIEWED,
    INTERNAL_USE_APPROVED,
    PUBLICATION_APPROVED,
    REDISTRIBUTION_APPROVED,
    QUARANTINED,
    REJECTED,
)

# Independent evidence stages. A status is the highest recorded state; these
# booleans keep file inspection, technical qualification, licence review,
# geographic qualification and approval distinct (Mission 020).
STAGE_NAMES = (
    "source_discovered",
    "metadata_reviewed",
    "licence_reviewed",
    "file_obtained",
    "file_inspected",
    "technical_qualified",
    "geographic_qualified",
    "intended_use_permissions_approved",
    "ingestion_approved",
)

APPROVAL_STATUSES = (
    INTERNAL_USE_APPROVED,
    PUBLICATION_APPROVED,
    REDISTRIBUTION_APPROVED,
)

PERMISSION_ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)

TERM_VALUES = ("permitted", "prohibited", "unclear", "restricted")
CRS_VERIFIED = "verified"

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_NON_EMPTY_FIELDS = (
    "source_id",
    "provider",
    "dataset_name",
    "theme",
)


@dataclass(frozen=True, slots=True)
class QualificationFinding:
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
class QualificationAssessment:
    source_id: str
    claimed_status: str
    effective_status: str
    findings: list[QualificationFinding] = field(default_factory=list)
    permissions: dict[str, bool] = field(
        default_factory=lambda: {action: False for action in PERMISSION_ACTIONS}
    )
    stages: dict[str, bool] = field(default_factory=dict)

    @property
    def blocking_failures(self) -> list[QualificationFinding]:
        return [
            item
            for item in self.findings
            if item.severity == BLOCKING and not item.passed
        ]

    @property
    def allowed_to_ingest(self) -> bool:
        return ingestion_gate(self).allowed

    @property
    def allowed_to_publish(self) -> bool:
        return publication_gate(self).allowed

    @property
    def allowed_to_redistribute(self) -> bool:
        return publication_gate(self, include_download=True).allowed

    def describe(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "claimed_status": self.claimed_status,
            "effective_status": self.effective_status,
            "permissions": dict(self.permissions),
            "stages": dict(self.stages),
            "allowed_to_ingest": self.allowed_to_ingest,
            "allowed_to_publish": self.allowed_to_publish,
            "allowed_to_redistribute": self.allowed_to_redistribute,
            "findings": [item.describe() for item in self.findings],
            "summary": {
                "total": len(self.findings),
                "blocking_failed": len(self.blocking_failures),
                "warning_failed": sum(
                    1
                    for item in self.findings
                    if item.severity == WARNING and not item.passed
                ),
            },
        }


@dataclass(frozen=True, slots=True)
class GateResult:
    allowed: bool
    blockers: tuple[str, ...] = ()

    def describe(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "blockers": list(self.blockers)}


@dataclass(frozen=True, slots=True)
class IngestionClassification:
    allowed: bool
    action: str
    rule_code: str
    message: str

    def describe(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "action": self.action,
            "rule_code": self.rule_code,
            "message": self.message,
        }


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _status_at_least(claimed: str, threshold: str) -> bool:
    """Technical/licence stages are independent; this checks the branch order."""
    if threshold == METADATA_REVIEWED:
        return claimed not in (DISCOVERED,)
    if threshold == TECHNICALLY_QUALIFIED:
        return claimed in (
            TECHNICALLY_QUALIFIED,
            *APPROVAL_STATUSES,
        )
    if threshold == LICENCE_REVIEWED:
        return claimed in (
            LICENCE_REVIEWED,
            *APPROVAL_STATUSES,
        )
    if threshold == INTERNAL_USE_APPROVED:
        return claimed in (
            INTERNAL_USE_APPROVED,
            PUBLICATION_APPROVED,
            REDISTRIBUTION_APPROVED,
        )
    if threshold == PUBLICATION_APPROVED:
        return claimed in (PUBLICATION_APPROVED, REDISTRIBUTION_APPROVED)
    if threshold == REDISTRIBUTION_APPROVED:
        return claimed == REDISTRIBUTION_APPROVED
    return claimed == threshold


def _add(
    findings: list[QualificationFinding],
    rule_code: str,
    severity: str,
    passed: bool,
    message: str,
    detail: dict[str, Any] | None = None,
) -> None:
    findings.append(
        QualificationFinding(
            rule_code=rule_code,
            severity=severity,
            passed=passed,
            message=message,
            detail=detail,
        )
    )


def _is_metadata_reviewed(record: Mapping[str, Any]) -> bool:
    """Metadata fields needed to move beyond DISCOVERED."""
    return all(
        _text(record.get(key))
        for key in ("coverage", "format", "original_producer", "source_lineage")
    ) and isinstance(record.get("temporal"), Mapping)


def _temporal_is_separate(record: Mapping[str, Any]) -> bool:
    temporal = _mapping(record.get("temporal"))
    if not temporal:
        return False
    observation = _text(temporal.get("observation_or_boundary"))
    release = _text(temporal.get("publication_or_release"))
    return bool(observation and release)


def _licence_evidence(record: Mapping[str, Any]) -> tuple[bool, str]:
    licence = _mapping(record.get("licence"))
    # The evidence URL may be stored as `url` and/or in `evidence`.
    name = _text(licence.get("name"))
    url = _text(licence.get("url")) or _text(licence.get("evidence"))
    terms = _text(licence.get("terms_evidence"))
    attribution = _text(licence.get("attribution"))
    missing: list[str] = []
    if not name:
        missing.append("name")
    if not url:
        missing.append("url/evidence")
    if not terms:
        missing.append("terms_evidence")
    if not attribution:
        missing.append("attribution")
    if missing:
        return False, "licence evidence is incomplete: " + ", ".join(missing)
    return True, "licence evidence is recorded"


def _permissions_are_documented(record: Mapping[str, Any]) -> tuple[bool, str]:
    permissions = _mapping(record.get("permissions"))
    assessment = _mapping(record.get("terms_assessment"))
    missing: list[str] = []
    for action in PERMISSION_ACTIONS:
        if action not in permissions or not isinstance(permissions[action], bool):
            missing.append(f"permissions.{action}")
        value = assessment.get(action)
        if value not in TERM_VALUES:
            missing.append(f"terms_assessment.{action}")
    if "attribution_required" not in assessment or not isinstance(
        assessment.get("attribution_required"), bool
    ):
        missing.append("terms_assessment.attribution_required")
    if missing:
        return False, "permissions are not fully documented: " + ", ".join(missing)
    if permissions.get("public_download") and not permissions.get("public_view"):
        return False, "public_download cannot be true while public_view is false"
    if permissions.get("redistribution") and not permissions.get("public_download"):
        return False, "redistribution cannot be true while public_download is false"
    return True, "all five permissions and term assessments are documented"


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _valid_bbox_4326(value: Any) -> bool:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return False
    if not all(
        isinstance(item, (int, float)) and not isinstance(item, bool) and math.isfinite(item)
        for item in value
    ):
        return False
    west, south, east, north = (float(item) for item in value)
    return -180.0 <= west < east <= 180.0 and -90.0 <= south < north <= 90.0


def _file_evidence_missing(record: Mapping[str, Any]) -> list[str]:
    technical = _mapping(record.get("technical"))
    missing: list[str] = []
    checksum = _text(technical.get("checksum_sha256"))
    if not _SHA256.match(checksum):
        missing.append("checksum_sha256 (64 lowercase hex characters)")
    if not _is_positive_int(technical.get("file_size_bytes")):
        missing.append("file_size_bytes (positive integer)")
    if not _text(technical.get("format")):
        missing.append("format (identified from the file)")
    return missing


def _technical_evidence(record: Mapping[str, Any]) -> tuple[bool, str]:
    technical = _mapping(record.get("technical"))
    actual_crs = _mapping(technical.get("actual_crs"))
    missing: list[str] = []
    if technical.get("file_inspected") is not True:
        missing.append("file_inspected=true")
    missing.extend(_file_evidence_missing(record))
    if not _text(technical.get("inspection_evidence")):
        missing.append("inspection_evidence")
    if _text(actual_crs.get("status")) != CRS_VERIFIED:
        missing.append("actual_crs.status=verified")
    if not _text(actual_crs.get("evidence")):
        missing.append("actual_crs.evidence")
    if not _text(actual_crs.get("declaration")):
        missing.append("actual_crs.declaration")
    srid = actual_crs.get("srid")
    if not _is_positive_int(srid):
        missing.append("actual_crs.srid (positive integer)")
    extent = _mapping(technical.get("spatial_extent"))
    if not _valid_bbox_4326(extent.get("bbox_4326")):
        missing.append("spatial_extent.bbox_4326 (valid geographic bbox)")
    kind = _text(technical.get("dataset_kind")).lower()
    if kind == "vector":
        vector = _mapping(technical.get("vector"))
        if not _is_positive_int(vector.get("feature_count")):
            missing.append("vector.feature_count (positive integer)")
        if not isinstance(vector.get("geometry_types"), Mapping) or not vector.get(
            "geometry_types"
        ):
            missing.append("vector.geometry_types")
        for key in (
            "invalid_geometry_count",
            "empty_geometry_count",
            "missing_geometry_count",
            "duplicate_feature_count",
        ):
            if vector.get(key) != 0:
                missing.append(f"vector.{key}=0")
    elif kind == "raster":
        raster = _mapping(technical.get("raster"))
        for key in ("width", "height", "band_count"):
            if not _is_positive_int(raster.get(key)):
                missing.append(f"raster.{key} (positive integer)")
        if not _text(raster.get("dtype")):
            missing.append("raster.dtype")
        if raster.get("georeferenced") is not True:
            missing.append("raster.georeferenced=true")
        if not _is_positive_int(raster.get("crs_srid")) or raster.get("crs_srid") != srid:
            missing.append("raster.crs_srid equals actual_crs.srid")
    else:
        missing.append("dataset_kind (vector or raster)")
    if missing:
        return False, "technical evidence is incomplete: " + ", ".join(missing)
    return (
        True,
        "file inspection, format, coverage, CRS and geometry/raster evidence are recorded",
    )


def _geographic_evidence(record: Mapping[str, Any]) -> tuple[bool, str]:
    geographic = _mapping(record.get("geographic"))
    missing: list[str] = []
    if not _text(geographic.get("aoi")):
        missing.append("aoi")
    if geographic.get("coverage_complete") is not True:
        missing.append("coverage_complete=true")
    if geographic.get("suitable_for_intended_use") is not True:
        missing.append("suitable_for_intended_use=true")
    if not _text(geographic.get("evidence")):
        missing.append("evidence")
    if missing:
        return False, "geographic qualification is incomplete: " + ", ".join(missing)
    return True, "AOI coverage and intended-use suitability are supported by evidence"


def _claim_permissions(record: Mapping[str, Any], status: str) -> dict[str, bool]:
    raw = _mapping(record.get("permissions"))
    permissions = {
        action: bool(raw.get(action)) if isinstance(raw.get(action), bool) else False
        for action in PERMISSION_ACTIONS
    }
    if status not in APPROVAL_STATUSES:
        return {action: False for action in PERMISSION_ACTIONS}
    allowed = INTERNAL_USE_APPROVED
    order = [INTERNAL_USE_APPROVED, PUBLICATION_APPROVED, REDISTRIBUTION_APPROVED]
    level = order.index(status)
    result = {action: False for action in PERMISSION_ACTIONS}
    if level >= 0:
        result["internal_view"] = permissions["internal_view"]
        result["internal_analysis"] = permissions["internal_analysis"]
    if level >= 1:
        result["public_view"] = permissions["public_view"]
    if level >= 2:
        result["public_view"] = permissions["public_view"]
        result["public_download"] = permissions["public_download"]
        result["redistribution"] = permissions["redistribution"]
    return result


def evaluate_source(record: Mapping[str, Any]) -> QualificationAssessment:
    """Evaluate one source manifest record without changing it or granting use."""
    findings: list[QualificationFinding] = []
    source_id = _text(record.get("source_id")) or "UNIDENTIFIED"
    claimed = _text(record.get("status")).upper()
    if claimed not in QUALIFICATION_STATUSES:
        _add(
            findings,
            "QUAL_STATUS_VALID",
            BLOCKING,
            False,
            f"unknown qualification status '{claimed or '(missing)'}'",
            {"allowed": list(QUALIFICATION_STATUSES)},
        )
        claimed = QUARANTINED
    else:
        _add(findings, "QUAL_STATUS_VALID", BLOCKING, True, f"status {claimed} is known")

    missing_identity = [key for key in _NON_EMPTY_FIELDS if not _text(record.get(key))]
    _add(
        findings,
        "QUAL_IDENTITY_PRESENT",
        BLOCKING,
        not missing_identity,
        "source identity fields are present"
        if not missing_identity
        else "source identity is incomplete: " + ", ".join(missing_identity),
        {"missing": missing_identity},
    )

    needs_metadata = claimed not in (DISCOVERED,)
    metadata_ok = _is_metadata_reviewed(record)
    if needs_metadata:
        _add(
            findings,
            "QUAL_METADATA_RECORDED",
            BLOCKING,
            metadata_ok,
            "coverage, format, lineage and temporal metadata are recorded"
            if metadata_ok
            else (
                "mandatory metadata is incomplete: coverage, format, original_producer, "
                "source_lineage and temporal are required"
            ),
        )
        temporal_ok = _temporal_is_separate(record)
        _add(
            findings,
            "QUAL_TEMPORAL_DATES_DISTINCT",
            BLOCKING,
            temporal_ok,
            "observation/boundary dates and publication/release dates are separate"
            if temporal_ok
            else (
                "observation/boundary dates and publication/release dates must both be "
                "recorded separately, even when one is unknown"
            ),
            {"temporal": dict(_mapping(record.get("temporal")))},
        )

    tech_ok, tech_message = _technical_evidence(record)
    technical = _mapping(record.get("technical"))
    actual_crs = _mapping(technical.get("actual_crs"))
    if _status_at_least(claimed, TECHNICALLY_QUALIFIED):
        _add(findings, "QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED", BLOCKING, tech_ok, tech_message)
    else:
        declared = _text(record.get("declared_crs")) or "not stated"
        _add(
            findings,
            "QUAL_TECHNICAL_NOT_CLAIMED",
            INFO,
            True,
            "technical qualification is not claimed; file-level CRS and geometry remain unverified",
            {
                "declared_crs": declared,
                "actual_crs_status": _text(actual_crs.get("status")) or "not_verified",
            },
        )
        if technical.get("file_inspected") is True or technical.get("file_obtained") is True:
            # A manifest cannot present inspection/file evidence that is incomplete
            # while hiding it behind a review or quarantined status.
            _add(
                findings,
                "QUAL_FILE_INSPECTION_EVIDENCE",
                BLOCKING,
                not _file_evidence_missing(record),
                "file identity evidence is complete"
                if not _file_evidence_missing(record)
                else "file identity evidence is incomplete: "
                + ", ".join(_file_evidence_missing(record)),
            )

    if _status_at_least(claimed, LICENCE_REVIEWED):
        licence_ok, licence_message = _licence_evidence(record)
        _add(findings, "QUAL_LICENCE_EVIDENCE_PRESENT", BLOCKING, licence_ok, licence_message)
        perms_ok, perms_message = _permissions_are_documented(record)
        _add(
            findings,
            "QUAL_PERMISSIONS_DOCUMENTED",
            BLOCKING,
            perms_ok,
            perms_message,
        )
        if _status_at_least(claimed, INTERNAL_USE_APPROVED):
            geo_ok, geo_message = _geographic_evidence(record)
            _add(findings, "QUAL_GEOGRAPHIC_QUALIFICATION", BLOCKING, geo_ok, geo_message)
            raw = _mapping(record.get("permissions"))
            assessment = _mapping(record.get("terms_assessment"))
            internal_ok = (
                raw.get("internal_view") is True
                and raw.get("internal_analysis") is True
                and assessment.get("internal_view") == "permitted"
                and assessment.get("internal_analysis") == "permitted"
            )
            _add(
                findings,
                "QUAL_INTERNAL_USE_EVIDENCE",
                BLOCKING,
                internal_ok,
                "internal view and analysis are explicitly approved and supported by terms"
                if internal_ok
                else "internal use approval requires approved internal_view/internal_analysis supported by terms",
            )
        if _status_at_least(claimed, PUBLICATION_APPROVED):
            raw = _mapping(record.get("permissions"))
            assessment = _mapping(record.get("terms_assessment"))
            public_ok = (
                raw.get("internal_view") is True
                and raw.get("internal_analysis") is True
                and raw.get("public_view") is True
                and assessment.get("public_view") == "permitted"
            )
            _add(
                findings,
                "QUAL_PUBLICATION_EVIDENCE",
                BLOCKING,
                public_ok,
                "internal and public view permissions are explicitly approved and supported by terms"
                if public_ok
                else "publication requires approved internal use and public_view supported by terms",
            )
        if _status_at_least(claimed, REDISTRIBUTION_APPROVED):
            raw = _mapping(record.get("permissions"))
            assessment = _mapping(record.get("terms_assessment"))
            redistribution_ok = (
                raw.get("public_download") is True
                and raw.get("redistribution") is True
                and assessment.get("public_download") == "permitted"
                and assessment.get("redistribution") == "permitted"
            )
            _add(
                findings,
                "QUAL_REDISTRIBUTION_EVIDENCE",
                BLOCKING,
                redistribution_ok,
                "public download and redistribution are explicitly approved and supported by terms"
                if redistribution_ok
                else "redistribution requires approved public_download and redistribution supported by terms",
            )

    if claimed in (QUARANTINED, REJECTED):
        _add(
            findings,
            "QUAL_RESTRICTIVE_STATUS",
            INFO,
            True,
            f"{claimed} source resolves to no permissions",
            {"status": claimed},
        )

    # A non-approval or restrictive status never allows a permission to be set true.
    raw_permissions = _mapping(record.get("permissions"))
    if claimed not in APPROVAL_STATUSES and any(
        raw_permissions.get(action) is True for action in PERMISSION_ACTIONS
    ):
        _add(
            findings,
            "QUAL_UNAPPROVED_PERMISSION",
            BLOCKING,
            False,
            f"status {claimed} cannot have an approved permission set to true",
        )

    blocking = any(item.severity == BLOCKING and not item.passed for item in findings)
    if claimed in (REJECTED, QUARANTINED) and not blocking:
        effective = claimed
    elif blocking:
        effective = QUARANTINED
    else:
        effective = claimed

    permissions = _claim_permissions(record, effective)
    if effective in (QUARANTINED, REJECTED):
        permissions = {action: False for action in PERMISSION_ACTIONS}

    licence_ok, _ = _licence_evidence(record)
    perms_ok, _ = _permissions_are_documented(record)
    geo_ok, _ = _geographic_evidence(record)
    ingestion = _mapping(record.get("ingestion"))
    stages = {
        "source_discovered": not missing_identity,
        "metadata_reviewed": metadata_ok and _temporal_is_separate(record),
        "licence_reviewed": licence_ok and perms_ok,
        "file_obtained": not _file_evidence_missing(record)
        and (
            technical.get("file_obtained") is True
            or technical.get("file_inspected") is True
        ),
        "file_inspected": technical.get("file_inspected") is True
        and not _file_evidence_missing(record)
        and bool(_text(technical.get("inspection_evidence"))),
        "technical_qualified": tech_ok,
        "geographic_qualified": geo_ok,
        "intended_use_permissions_approved": effective in APPROVAL_STATUSES,
        "ingestion_approved": (
            effective in APPROVAL_STATUSES
            and bool(permissions.get("internal_view"))
            and bool(permissions.get("internal_analysis"))
            and ingestion.get("approved") is True
            and bool(_text(ingestion.get("evidence")))
        ),
    }

    return QualificationAssessment(
        source_id=source_id,
        claimed_status=claimed,
        effective_status=effective,
        findings=findings,
        permissions=permissions,
        stages=stages,
    )


def ingestion_gate(assessment: QualificationAssessment) -> GateResult:
    """Internal ingestion requires an approved internal-use status and evidence."""
    blockers: list[str] = []
    if assessment.effective_status not in APPROVAL_STATUSES:
        blockers.append(
            f"status {assessment.effective_status} is not an internal-use approval"
        )
    if not assessment.permissions.get("internal_view"):
        blockers.append("internal_view is not approved")
    if not assessment.permissions.get("internal_analysis"):
        blockers.append("internal_analysis is not approved")
    return GateResult(allowed=not blockers, blockers=tuple(blockers))


def publication_gate(
    assessment: QualificationAssessment, *, include_download: bool = False
) -> GateResult:
    """Public display needs publication approval; download needs redistribution approval."""
    blockers: list[str] = []
    if include_download:
        if assessment.effective_status != REDISTRIBUTION_APPROVED:
            blockers.append("redistribution approval is required for public download or redistribution")
        if not assessment.permissions.get("public_download"):
            blockers.append("public_download is not approved")
        if not assessment.permissions.get("redistribution"):
            blockers.append("redistribution is not approved")
    elif assessment.effective_status not in (PUBLICATION_APPROVED, REDISTRIBUTION_APPROVED):
        blockers.append("publication approval is required for public display")
    if not assessment.permissions.get("public_view"):
        blockers.append("public_view is not approved")
    if not assessment.permissions.get("internal_view") or not assessment.permissions.get(
        "internal_analysis"
    ):
        blockers.append("internal use is not approved")
    return GateResult(allowed=not blockers, blockers=tuple(blockers))


def evaluate_manifest(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Evaluate all records, including duplicate source and checksum checks."""
    assessments = [evaluate_source(record) for record in records]

    seen_ids: dict[str, int] = {}
    for record in records:
        source_id = _text(record.get("source_id"))
        if source_id:
            seen_ids[source_id] = seen_ids.get(source_id, 0) + 1
    duplicates = sorted(source_id for source_id, count in seen_ids.items() if count > 1)

    checksum_sources: dict[str, list[str]] = {}
    for record in records:
        technical = _mapping(record.get("technical"))
        checksum = _text(technical.get("checksum_sha256"))
        if checksum:
            checksum_sources.setdefault(checksum, []).append(
                _text(record.get("source_id"))
            )
    duplicate_checksums = {
        checksum: sorted(set(source_ids))
        for checksum, source_ids in checksum_sources.items()
        if len(source_ids) > 1
    }

    summary: dict[str, int] = {}
    for assessment in assessments:
        summary[assessment.effective_status] = (
            summary.get(assessment.effective_status, 0) + 1
        )

    return {
        "source_count": len(records),
        "status_counts": summary,
        "duplicate_source_ids": duplicates,
        "duplicate_checksums": duplicate_checksums,
        "any_allowed_to_ingest": any(item.allowed_to_ingest for item in assessments),
        "any_allowed_to_publish": any(item.allowed_to_publish for item in assessments),
        "any_allowed_to_redistribute": any(
            item.allowed_to_redistribute for item in assessments
        ),
        "assessments": [item.describe() for item in assessments],
    }


def classify_ingestion(
    candidate: Mapping[str, Any], existing: list[Mapping[str, Any]]
) -> IngestionClassification:
    """Dataset-level duplicate-ingestion rules for version identity.

    - Same source, same version, same checksum is an idempotent repeat: reuse,
      do not create a misleading new version.
    - Same source, same version, different checksum is a conflict: refuse.
    - Same checksum under another version or another source is a duplicate
      content conflict: refuse until a curator resolves provenance.
    - Otherwise a new version may be registered through the normal draft path.
    """
    source_id = _text(candidate.get("source_id"))
    version = _text(candidate.get("version"))
    technical = _mapping(candidate.get("technical"))
    checksum = _text(technical.get("checksum_sha256"))

    for record in existing:
        existing_source = _text(record.get("source_id"))
        existing_version = _text(record.get("version"))
        existing_checksum = _text(
            _mapping(record.get("technical")).get("checksum_sha256")
        )
        if existing_source == source_id and existing_version == version:
            if checksum and existing_checksum == checksum:
                return IngestionClassification(
                    allowed=True,
                    action="idempotent_reuse",
                    rule_code="QUAL_INGESTION_IDEMPOTENT",
                    message=(
                        "identical source, version and checksum already exist; reuse the "
                        "existing version instead of creating a new one"
                    ),
                )
            return IngestionClassification(
                allowed=False,
                action="reject",
                rule_code="QUAL_VERSION_CONTENT_CONFLICT",
                message=(
                    "the source and version already exist with different content; a new "
                    "version label is required"
                ),
            )

    if checksum:
        for record in existing:
            existing_checksum = _text(
                _mapping(record.get("technical")).get("checksum_sha256")
            )
            if existing_checksum == checksum:
                return IngestionClassification(
                    allowed=False,
                    action="reject",
                    rule_code="QUAL_DUPLICATE_CONTENT",
                    message=(
                        "identical content already exists under another source or version; "
                        "resolve duplicate provenance before ingestion"
                    ),
                )

    return IngestionClassification(
        allowed=True,
        action="new_version",
        rule_code="QUAL_INGESTION_NEW",
        message="no duplicate content or version conflict found",
    )


__all__ = [
    "APPROVAL_STATUSES",
    "BLOCKING",
    "CRS_VERIFIED",
    "DISCOVERED",
    "GateResult",
    "INFO",
    "INTERNAL_USE_APPROVED",
    "IngestionClassification",
    "LICENCE_REVIEWED",
    "METADATA_REVIEWED",
    "PERMISSION_ACTIONS",
    "PUBLICATION_APPROVED",
    "QUALIFICATION_STATUSES",
    "QualificationAssessment",
    "QualificationFinding",
    "QUARANTINED",
    "REDISTRIBUTION_APPROVED",
    "REJECTED",
    "STAGE_NAMES",
    "TECHNICALLY_QUALIFIED",
    "TERM_VALUES",
    "WARNING",
    "classify_ingestion",
    "evaluate_manifest",
    "evaluate_source",
    "ingestion_gate",
    "publication_gate",
]
