"""Curator workflows: licence review, permission decisions, validation, publication.

Rules:
- Every state change needs the matching API action: `permission:decide` for
  licence and permission decisions, `version:write` to validate, and
  `version:publish` to publish.
- Deny stays the default. Approving a licence records a review; it grants
  nothing. Permissions are granted one action at a time.
- A version override may narrow the licence and never widen it.
- Publication needs an approved licence, a passing validation run and a
  validated status. Nothing is published implicitly.
- Every decision is written to the append-only audit log.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode, NotFoundError, ValidationError
from app.modules.audit.service import record_audit
from app.modules.catalog.completeness import evaluate_completeness
from app.modules.catalog.derived_validation import (
    product_for_asset,
    validate_derived_product,
)
from app.modules.catalog.models import (
    Asset,
    Dataset,
    DatasetVersion,
    ValidationReport,
    VersionPermission,
)
from app.modules.catalog.schemas import (
    CurationDatasetOut,
    CurationVersionOut,
    LayerCreateIn,
    LayerCreateOut,
    LicenceCurationOut,
    LicenceEvidenceIn,
    LicenceEvidenceOut,
    LicencePermissionRowOut,
    PublishResultOut,
    ValidationFindingOut,
    ValidationResultOut,
)
from app.modules.iam.policy import (
    Actor,
    ApiAction,
    DataAction,
    effective_permissions,
    licence_default_decision,
    require,
)
from app.modules.reference.models import Crs, License, LicensePermission, LicenceReviewEvidence
from app.modules.storage.factory import get_storage

PERMISSION_ACTIONS = tuple(action.value for action in DataAction)

_APPROVED = "approved"


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _licence(session: Session, code: str) -> License:
    row = session.scalars(select(License).where(License.code == code)).first()
    if row is None:
        raise NotFoundError("licence not found")
    return row


def _dataset(session: Session, slug: str) -> Dataset:
    row = session.scalars(
        select(Dataset).where(Dataset.slug == slug, Dataset.deleted_at.is_(None))
    ).first()
    if row is None:
        raise NotFoundError("dataset not found")
    return row


def _version(session: Session, dataset: Dataset, label: str) -> DatasetVersion:
    row = session.scalars(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset.id, DatasetVersion.version_label == label
        )
    ).first()
    if row is None:
        raise NotFoundError("version not found")
    return row


def _licence_defaults(session: Session, license_id: uuid.UUID | None) -> dict[str, bool]:
    if license_id is None:
        return {}
    return {
        row.action: row.allowed
        for row in session.scalars(
            select(LicensePermission).where(LicensePermission.license_id == license_id)
        ).all()
    }


def _version_overrides(session: Session, version_id: uuid.UUID) -> dict[str, bool]:
    return {
        row.action: row.allowed
        for row in session.scalars(
            select(VersionPermission).where(
                VersionPermission.dataset_version_id == version_id
            )
        ).all()
    }


def _check_action(action: str) -> str:
    if action not in PERMISSION_ACTIONS:
        raise ValidationError(
            "unknown permission action",
            [
                {
                    "field": "action",
                    "message": f"must be one of {', '.join(PERMISSION_ACTIONS)}",
                }
            ],
        )
    return action


# --------------------------------------------------------------------------
# licences
# --------------------------------------------------------------------------


def _evidence_out(row: LicenceReviewEvidence) -> LicenceEvidenceOut:
    return LicenceEvidenceOut(
        id=str(row.id),
        topic=row.topic,
        title=row.title,
        source_url=row.source_url,
        accessed_on=row.accessed_on,
        finding=row.finding,
        supports=list(row.supports or []),
        created_at=row.created_at,
    )


def list_licences(session: Session) -> list[LicenceCurationOut]:
    rows = list(session.scalars(select(License).order_by(License.code)).all())
    result: list[LicenceCurationOut] = []
    for licence in rows:
        permissions = list(
            session.scalars(
                select(LicensePermission)
                .where(LicensePermission.license_id == licence.id)
                .order_by(LicensePermission.action)
            ).all()
        )
        evidence = list(
            session.scalars(
                select(LicenceReviewEvidence)
                .where(LicenceReviewEvidence.license_id == licence.id)
                .order_by(
                    LicenceReviewEvidence.accessed_on.desc(),
                    LicenceReviewEvidence.created_at.desc(),
                )
            ).all()
        )
        grant_count = session.scalar(
            select(func.count())
            .select_from(Dataset)
            .where(Dataset.license_id == licence.id, Dataset.deleted_at.is_(None))
        )
        result.append(
            LicenceCurationOut(
                code=licence.code,
                name=licence.name,
                url=licence.url,
                review_status=licence.review_status,
                attribution_required=licence.attribution_required,
                share_alike=licence.share_alike,
                reviewed_at=licence.reviewed_at,
                review_note=licence.review_note,
                review_evidence_reference=licence.review_evidence_reference,
                permissions=[
                    LicencePermissionRowOut(
                        action=row.action,
                        allowed=row.allowed,
                        condition_text=row.condition_text,
                        decision_state=row.decision_state,
                        evidence_reference=row.evidence_reference,
                        decided_at=row.decided_at,
                    )
                    for row in permissions
                ],
                evidence=[_evidence_out(row) for row in evidence],
                datasets=grant_count or 0,
            )
        )
    return result


def record_licence_evidence(
    session: Session,
    *,
    code: str,
    payload: LicenceEvidenceIn,
    actor: Actor,
    ip: str | None = None,
) -> LicenceCurationOut:
    """Record one cited evidence item without changing the review decision."""
    require(actor, ApiAction.PERMISSION_DECIDE)
    licence = _licence(session, code)
    if not payload.source_url.lower().startswith(("http://", "https://")):
        raise ValidationError(
            "evidence needs an HTTP or HTTPS source URL",
            [{"field": "source_url", "message": "must start with http:// or https://"}],
        )
    if payload.accessed_on > date.today():
        raise ValidationError(
            "evidence access date cannot be in the future",
            [{"field": "accessed_on", "message": "must not be in the future"}],
        )
    unknown = sorted(set(payload.supports) - set(PERMISSION_ACTIONS))
    if unknown:
        raise ValidationError(
            "evidence supports an unknown action",
            [{"field": "supports", "message": f"unknown: {', '.join(unknown)}"}],
        )
    row = LicenceReviewEvidence(
        license_id=licence.id,
        topic=payload.topic.strip(),
        title=payload.title.strip(),
        source_url=payload.source_url.strip(),
        accessed_on=payload.accessed_on,
        finding=payload.finding.strip(),
        supports=sorted(set(payload.supports)),
        created_by=uuid.UUID(actor.id) if _is_uuid(actor.id) else None,
    )
    session.add(row)
    session.flush()
    record_audit(
        session,
        actor_id=actor.id,
        action="curation.licence_evidence_recorded",
        entity_type="license",
        entity_id=str(licence.id),
        before=None,
        after={
            "code": licence.code,
            "evidence_id": str(row.id),
            "topic": row.topic,
            "source_url": row.source_url,
            "accessed_on": row.accessed_on.isoformat(),
            "supports": list(row.supports),
            "review_status_unchanged": licence.review_status,
        },
        ip=ip,
    )
    return next(item for item in list_licences(session) if item.code == code)


def review_licence(
    session: Session,
    *,
    code: str,
    review_status: str,
    note: str,
    evidence_reference: str | None = None,
    actor: Actor,
    ip: str | None = None,
) -> LicenceCurationOut:
    require(actor, ApiAction.PERMISSION_DECIDE)
    licence = _licence(session, code)
    before = {
        "review_status": licence.review_status,
        "review_note": licence.review_note,
        "review_evidence_reference": licence.review_evidence_reference,
    }

    licence.review_status = review_status
    licence.review_note = note
    licence.review_evidence_reference = evidence_reference
    if review_status in (_APPROVED, "rejected"):
        licence.reviewed_by = uuid.UUID(actor.id) if _is_uuid(actor.id) else None
        licence.reviewed_at = datetime.now(UTC)
    session.flush()

    record_audit(
        session,
        actor_id=actor.id,
        action="curation.license_reviewed",
        entity_type="license",
        entity_id=str(licence.id),
        before=before,
        after={
            "review_status": review_status,
            "note": note,
            "evidence_reference": evidence_reference,
            "code": licence.code,
        },
        ip=ip,
    )
    return next(item for item in list_licences(session) if item.code == code)


def decide_licence_permission(
    session: Session,
    *,
    code: str,
    action: str,
    allowed: bool,
    condition_text: str | None,
    evidence_reference: str | None = None,
    actor: Actor,
    ip: str | None = None,
) -> LicenceCurationOut:
    require(actor, ApiAction.PERMISSION_DECIDE)
    _check_action(action)
    licence = _licence(session, code)
    if licence.review_status != _APPROVED:
        raise AppError(
            code=ErrorCode.LICENCE_NOT_APPROVED,
            message="review and approve the licence before granting permissions",
            status=409,
        )

    current = _licence_defaults(session, licence.id)
    proposed = {**current, action: allowed}
    _check_coherence(proposed)

    row = session.get(LicensePermission, (licence.id, action))
    before = None if row is None else {
        "allowed": row.allowed,
        "condition_text": row.condition_text,
        "decision_state": row.decision_state,
        "evidence_reference": row.evidence_reference,
    }
    if row is None:
        row = LicensePermission(license_id=licence.id, action=action, allowed=allowed)
        session.add(row)
    row.allowed = allowed
    row.condition_text = condition_text
    row.evidence_reference = evidence_reference
    row.decision_state = "approved" if allowed else "denied"
    row.decided_by = uuid.UUID(actor.id) if _is_uuid(actor.id) else None
    row.decided_at = datetime.now(UTC)
    session.flush()

    record_audit(
        session,
        actor_id=actor.id,
        action="curation.license_permission_decided",
        entity_type="license",
        entity_id=str(licence.id),
        before=before,
        after={
            "action": action,
            "allowed": allowed,
            "condition_text": condition_text,
            "decision_state": row.decision_state,
            "evidence_reference": evidence_reference,
            "code": licence.code,
        },
        ip=ip,
    )
    return next(item for item in list_licences(session) if item.code == code)


def _check_coherence(permissions: dict[str, bool]) -> None:
    """Refuse a permission set that contradicts the implication rules."""
    if permissions.get("public_download") and not permissions.get("public_view"):
        raise AppError(
            code=ErrorCode.PERMISSION_INCOHERENT,
            message="public_download needs public_view",
            status=409,
        )
    if permissions.get("redistribution") and not permissions.get("public_download"):
        raise AppError(
            code=ErrorCode.PERMISSION_INCOHERENT,
            message="redistribution needs public_download",
            status=409,
        )


# --------------------------------------------------------------------------
# version overrides
# --------------------------------------------------------------------------


def decide_version_permission(
    session: Session,
    *,
    slug: str,
    label: str,
    action: str,
    allowed: bool,
    reason: str,
    evidence_reference: str | None = None,
    actor: Actor,
    ip: str | None = None,
) -> dict[str, object]:
    require(actor, ApiAction.PERMISSION_DECIDE)
    _check_action(action)
    dataset = _dataset(session, slug)
    version = _version(session, dataset, label)
    if version.status == "published":
        raise AppError(
            code=ErrorCode.VERSION_IMMUTABLE,
            message="a published version is immutable; create a new version instead",
            status=409,
        )

    defaults = _licence_defaults(session, dataset.license_id)
    if allowed and not licence_default_decision(DataAction(action), defaults).allowed:
        raise AppError(
            code=ErrorCode.OVERRIDE_WIDENS_LICENCE,
            message="a version override cannot grant an action the licence denies",
            status=409,
        )

    proposed_overrides = _version_overrides(session, version.id)
    proposed_overrides[action] = allowed
    effective = effective_permissions(
        version_overrides=proposed_overrides, licence_defaults=defaults
    )
    _check_coherence({name: decision.allowed for name, decision in effective.items()})

    row = session.get(VersionPermission, (version.id, action))
    before = None if row is None else {
        "allowed": row.allowed,
        "reason": row.reason,
        "evidence_reference": row.evidence_reference,
    }
    if row is None:
        row = VersionPermission(dataset_version_id=version.id, action=action, allowed=allowed)
        session.add(row)
    row.allowed = allowed
    row.reason = reason
    row.evidence_reference = evidence_reference
    row.decided_by = uuid.UUID(actor.id) if _is_uuid(actor.id) else None
    row.decided_at = datetime.now(UTC)
    session.flush()

    record_audit(
        session,
        actor_id=actor.id,
        action="curation.version_permission_decided",
        entity_type="dataset_version",
        entity_id=str(version.id),
        before=before,
        after={
            "dataset": dataset.slug,
            "version": version.version_label,
            "action": action,
            "allowed": allowed,
            "reason": reason,
            "evidence_reference": evidence_reference,
        },
        ip=ip,
    )
    return {
        "dataset": dataset.slug,
        "version": version.version_label,
        "action": action,
        "allowed": allowed,
        "reason": reason,
        "evidence_reference": evidence_reference,
    }


# --------------------------------------------------------------------------
# datasets
# --------------------------------------------------------------------------


def list_datasets(session: Session) -> list[CurationDatasetOut]:
    rows = list(
        session.scalars(
            select(Dataset)
            .where(Dataset.deleted_at.is_(None))
            .order_by(Dataset.title)
        ).all()
    )
    licence_cache: dict[uuid.UUID, License | None] = {}
    result: list[CurationDatasetOut] = []
    for dataset in rows:
        if dataset.license_id not in licence_cache:
            licence_cache[dataset.license_id] = (
                session.get(License, dataset.license_id) if dataset.license_id else None
            )
        licence = licence_cache[dataset.license_id]
        versions = list(
            session.scalars(
                select(DatasetVersion)
                .where(DatasetVersion.dataset_id == dataset.id)
                .order_by(DatasetVersion.created_at)
            ).all()
        )
        result.append(
            CurationDatasetOut(
                slug=dataset.slug,
                title=dataset.title,
                domain=dataset.domain,
                legacy_code=dataset.legacy_code,
                dataset_status=dataset.status,
                licence_code=licence.code if licence else None,
                licence_review_status=licence.review_status if licence else None,
                versions=[
                    CurationVersionOut(
                        id=str(item.id),
                        label=item.version_label,
                        status=item.status,
                        access_route=item.access_route,
                        crs=f"EPSG:{item.crs_srid}" if item.crs_srid else None,
                        vertical_datum=item.vertical_datum,
                        resolution_text=item.resolution_text,
                        publication_date=item.publication_date,
                        observation_start=item.observation_start,
                    )
                    for item in versions
                ],
            )
        )
    return result


# --------------------------------------------------------------------------
# validation and publication
# --------------------------------------------------------------------------


def _rule(
    code: str,
    severity: str,
    passed: bool,
    message: str,
    *,
    asset_id: uuid.UUID | None = None,
    detail: dict | None = None,
) -> ValidationFindingOut:
    return ValidationFindingOut(
        rule_code=code,
        severity=severity,
        passed=passed,
        message=message,
        asset_id=str(asset_id) if asset_id else None,
        detail=detail,
    )


def _asset_findings(session: Session, version: DatasetVersion) -> list[ValidationFindingOut]:
    """Check every asset's artifact, and deeply validate adopted derived assets."""
    assets = list(
        session.scalars(select(Asset).where(Asset.dataset_version_id == version.id)).all()
    )
    if not assets:
        return [
            _rule(
                "PIPELINE_ASSET_MEMBERSHIP",
                "info",
                True,
                "no asset is registered; version metadata is validated on its own",
            )
        ]
    findings: list[ValidationFindingOut] = []
    storage = get_storage()
    for asset in assets:
        try:
            metadata = storage.head(asset.storage_key)
        except Exception as error:  # noqa: BLE001 - a storage fault is reported, not raised
            findings.append(
                _rule(
                    "PIPELINE_ASSET_PRESENT",
                    "blocking",
                    False,
                    f"asset {asset.id} could not be checked: {type(error).__name__}",
                    asset_id=asset.id,
                    detail={"status": "unable_to_verify"},
                )
            )
            continue
        findings.append(
            _rule(
                "PIPELINE_ASSET_PRESENT",
                "blocking",
                metadata is not None,
                f"asset {asset.id} artifact is present"
                if metadata is not None
                else f"asset {asset.id} artifact is missing from storage",
                asset_id=asset.id,
            )
        )
        if metadata is not None:
            findings.append(
                _rule(
                    "PIPELINE_ASSET_CHECKSUM_MATCH",
                    "blocking",
                    metadata.sha256 == asset.sha256,
                    f"asset {asset.id} SHA-256 matches the stored artifact"
                    if metadata.sha256 == asset.sha256
                    else f"asset {asset.id} SHA-256 does not match the stored artifact",
                    asset_id=asset.id,
                )
            )
        if asset.role != "derived":
            continue
        product = product_for_asset(session, asset.id)
        if product is None:
            findings.append(
                _rule(
                    "DERIVED_ADOPTION_MISSING",
                    "blocking",
                    False,
                    f"derived asset {asset.id} has no adoption record",
                    asset_id=asset.id,
                )
            )
            continue
        report = validate_derived_product(
            session, product, storage=storage, asset_id=asset.id
        )
        findings.extend(
            ValidationFindingOut(
                rule_code=item.rule_code,
                severity=item.severity,
                passed=item.passed,
                message=item.message,
                asset_id=str(asset.id),
                detail=item.detail,
            )
            for item in report.findings
        )
    return findings


def _manifest_findings(
    session: Session, version: DatasetVersion
) -> list[ValidationFindingOut]:
    """Completeness rules. No manifest keeps the old version-only behaviour."""
    completeness = evaluate_completeness(session, version)
    if not completeness["manifest_defined"]:
        return [
            _rule(
                "VERSION_ASSET_MANIFEST",
                "info",
                True,
                "no expected asset manifest is defined; completeness is not evaluated",
                detail={"state": "not_defined"},
            )
        ]
    findings: list[ValidationFindingOut] = [
        _rule(
            "VERSION_ASSET_MANIFEST",
            "blocking",
            bool(completeness["manifest_valid"]),
            "expected asset manifest is valid"
            if completeness["manifest_valid"]
            else "expected asset manifest is invalid",
            detail={"errors": completeness["errors"]},
        ),
        _rule(
            "VERSION_ASSETS_COMPLETE",
            "blocking",
            completeness["state"] == "complete",
            f"expected assets: {completeness['present_required_count']}/"
            f"{completeness['required_count']} required present; state {completeness['state']}",
            detail={
                "state": completeness["state"],
                "missing_required": completeness["missing_required"],
                "missing_optional": completeness["missing_optional"],
                "unexpected_assets": completeness["unexpected_assets"],
                "duplicate_matches": completeness["duplicate_matches"],
            },
        ),
        _rule(
            "VERSION_ASSET_QUALIFICATION",
            "blocking" if completeness["state"] == "complete" else "warning",
            not completeness["unqualified_required"],
            "all required assets are technically qualified"
            if not completeness["unqualified_required"]
            else f"{len(completeness['unqualified_required'])} required asset(s) are not technically qualified",
            detail={"assets": completeness["unqualified_required"]},
        ),
        _rule(
            "VERSION_ASSET_CHECKSUMS",
            "blocking",
            not completeness["checksum_mismatches"] and not completeness["size_mismatches"],
            "asset checksums and sizes match the manifest"
            if not completeness["checksum_mismatches"] and not completeness["size_mismatches"]
            else "an asset checksum or size does not match the manifest",
            detail={
                "checksum_mismatches": completeness["checksum_mismatches"],
                "size_mismatches": completeness["size_mismatches"],
                "extent_mismatches": completeness["extent_mismatches"],
            },
        ),
        _rule(
            "VERSION_ASSET_CRS_CONSISTENT",
            "blocking",
            not completeness["crs_conflicts"],
            "asset CRS values are consistent"
            if not completeness["crs_conflicts"]
            else "inconsistent CRS values across assets or the version",
            detail={"crs_conflicts": completeness["crs_conflicts"]},
        ),
        _rule(
            "VERSION_ASSET_PRODUCT_CONSISTENT",
            "blocking",
            not completeness["product_conflicts"]
            and not completeness["date_conflicts"]
            and not completeness["resolution_conflicts"],
            "asset product version, date and resolution are consistent"
            if not completeness["product_conflicts"]
            and not completeness["date_conflicts"]
            and not completeness["resolution_conflicts"]
            else "inconsistent product version, date or resolution",
            detail={
                "product_conflicts": completeness["product_conflicts"],
                "date_conflicts": completeness["date_conflicts"],
                "resolution_conflicts": completeness["resolution_conflicts"],
            },
        ),
        _rule(
            "VERSION_TILE_OVERLAP",
            "blocking",
            not completeness["overlapping_tiles"],
            "no expected tile extents overlap"
            if not completeness["overlapping_tiles"]
            else "expected tile extents overlap",
            detail={"overlapping_tiles": completeness["overlapping_tiles"]},
        ),
        _rule(
            "VERSION_RASTER_CONSISTENT",
            "blocking",
            not completeness.get("profile_mismatches")
            and not completeness.get("bands_conflicts")
            and not completeness.get("dtype_conflicts")
            and not completeness.get("nodata_conflicts")
            and not completeness.get("grid_misalignments")
            and not completeness.get("pixel_interpretation_conflicts"),
            "raster tile metadata, sample type, NoData and pixel grid are consistent"
            if not completeness.get("profile_mismatches")
            and not completeness.get("bands_conflicts")
            and not completeness.get("dtype_conflicts")
            and not completeness.get("nodata_conflicts")
            and not completeness.get("grid_misalignments")
            and not completeness.get("pixel_interpretation_conflicts")
            else "raster tiles disagree on metadata, sample type, NoData or pixel grid",
            detail={
                "profile_mismatches": completeness.get("profile_mismatches"),
                "bands_conflicts": completeness.get("bands_conflicts"),
                "dtype_conflicts": completeness.get("dtype_conflicts"),
                "nodata_conflicts": completeness.get("nodata_conflicts"),
                "grid_misalignments": completeness.get("grid_misalignments"),
                "pixel_interpretation_conflicts": completeness.get("pixel_interpretation_conflicts"),
            },
        ),
    ]
    if completeness["coverage"] is not None:
        findings.append(
            _rule(
                "VERSION_ASSET_COVERAGE",
                "blocking",
                bool(completeness["coverage"]["complete"]),
                "present assets cover the declared coverage area"
                if completeness["coverage"]["complete"]
                else "present assets do not cover the declared coverage area",
                detail=completeness["coverage"],
            )
        )
    return findings


def _evaluate(
    session: Session, version: DatasetVersion, licence: License | None
) -> list[ValidationFindingOut]:
    """Run the gates. Rule codes are the fixed set from migration 0006."""
    findings: list[ValidationFindingOut] = []

    findings.append(
        _rule(
            "LICENCE_UNREVIEWED",
            "blocking",
            licence is not None and licence.review_status == _APPROVED,
            (
                f"licence {licence.code} is {licence.review_status}"
                if licence
                else "no licence is linked; the licence gate cannot resolve"
            ),
        )
    )
    findings.append(
        _rule(
            "CRS_MISSING",
            "blocking",
            version.crs_srid is not None,
            (
                f"crs is EPSG:{version.crs_srid}"
                if version.crs_srid
                else "no CRS is recorded for this version"
            ),
        )
    )
    srid_known = version.crs_srid is None or session.get(Crs, version.crs_srid) is not None
    findings.append(
        _rule(
            "CRS_UNKNOWN_SRID",
            "blocking",
            srid_known,
            (
                f"EPSG:{version.crs_srid} is registered in the crs table"
                if srid_known
                else f"EPSG:{version.crs_srid} is not registered"
            ),
        )
    )
    findings.append(
        _rule(
            "VERT_DATUM_MISSING",
            "warning",
            version.vertical_datum != "UNKNOWN",
            f"vertical datum is {version.vertical_datum}",
        )
    )
    findings.append(
        _rule(
            "EXTENT_EMPTY",
            "warning",
            version.spatial_extent is not None,
            "a spatial extent is recorded" if version.spatial_extent is not None else "no spatial extent is recorded",
        )
    )
    findings.extend(_asset_findings(session, version))
    findings.extend(_manifest_findings(session, version))
    return findings


def validate_version(
    session: Session,
    *,
    slug: str,
    label: str,
    actor: Actor,
    ip: str | None = None,
) -> ValidationResultOut:
    require(actor, ApiAction.VERSION_WRITE)
    dataset = _dataset(session, slug)
    version = _version(session, dataset, label)
    if version.status == "published":
        raise AppError(
            code=ErrorCode.VALIDATION_BLOCKED,
            message="a published version is immutable; create a new version instead",
            status=409,
        )

    licence = session.get(License, dataset.license_id) if dataset.license_id else None
    findings = _evaluate(session, version, licence)
    blocking = [item for item in findings if item.severity == "blocking" and not item.passed]
    run_id = uuid.uuid4()

    for finding in findings:
        session.add(
            ValidationReport(
                dataset_version_id=version.id,
                asset_id=uuid.UUID(finding.asset_id) if finding.asset_id else None,
                rule_code=finding.rule_code,
                severity=finding.severity,
                passed=finding.passed,
                message=finding.message,
                detail=finding.detail,
                run_id=run_id,
            )
        )

    passed = not blocking
    previous = version.status
    if passed:
        version.status = "validated"
    session.flush()

    record_audit(
        session,
        actor_id=actor.id,
        action="curation.version_validated",
        entity_type="dataset_version",
        entity_id=str(version.id),
        before={"status": previous},
        after={
            "status": version.status,
            "passed": passed,
            "run_id": str(run_id),
            "blocking_failures": len(blocking),
        },
        ip=ip,
    )
    return ValidationResultOut(
        dataset=dataset.slug,
        version=version.version_label,
        status=version.status,
        passed=passed,
        blocking_failures=len(blocking),
        findings=findings,
    )


def publish_version(
    session: Session,
    *,
    slug: str,
    label: str,
    actor: Actor,
    ip: str | None = None,
) -> PublishResultOut:
    require(actor, ApiAction.VERSION_PUBLISH)
    dataset = _dataset(session, slug)
    version = _version(session, dataset, label)

    licence = session.get(License, dataset.license_id) if dataset.license_id else None
    if licence is None or licence.review_status != _APPROVED:
        raise AppError(
            code=ErrorCode.LICENCE_UNREVIEWED,
            message="the dataset licence is not approved; publication is refused",
            status=409,
        )
    if version.status != "validated":
        raise AppError(
            code=ErrorCode.VERSION_NOT_VALIDATED,
            message=f"version status is '{version.status}'; validate it first",
            status=409,
        )
    if version.pilot_admission_id is not None:
        from app.modules.temporal.models import PilotAdmission

        admission = session.get(PilotAdmission, version.pilot_admission_id)
        if admission is None or admission.status != "approved":
            raise AppError(
                code=ErrorCode.VALIDATION_BLOCKED,
                message=(
                    "the pilot admission for this version is missing or "
                    f"{admission.status if admission else 'absent'}; publication is refused"
                ),
                status=409,
            )

    latest_run = session.scalar(
        select(ValidationReport.run_id)
        .where(
            ValidationReport.dataset_version_id == version.id,
            ValidationReport.run_id.is_not(None),
        )
        .order_by(ValidationReport.created_at.desc(), ValidationReport.rule_code)
        .limit(1)
    )
    failing = session.scalar(
        select(func.count())
        .select_from(ValidationReport)
        .where(
            ValidationReport.dataset_version_id == version.id,
            ValidationReport.run_id == latest_run,
            ValidationReport.passed.is_(False),
            ValidationReport.severity == "blocking",
        )
    )
    if failing:
        raise AppError(
            code=ErrorCode.VALIDATION_BLOCKED,
            message="a blocking validation finding exists for this version",
            status=409,
        )

    previous = version.status
    version.status = "published"
    session.flush()

    resolved = effective_permissions(
        version_overrides=_version_overrides(session, version.id),
        licence_defaults=_licence_defaults(session, dataset.license_id),
    )
    visible_to = {action: decision.allowed for action, decision in resolved.items()}

    record_audit(
        session,
        actor_id=actor.id,
        action="curation.version_published",
        entity_type="dataset_version",
        entity_id=str(version.id),
        before={"status": previous},
        after={
            "status": version.status,
            "dataset": dataset.slug,
            "version": version.version_label,
            "visible_to": visible_to,
        },
        ip=ip,
    )
    return PublishResultOut(
        dataset=dataset.slug,
        version=version.version_label,
        status=version.status,
        publication_date=version.publication_date,
        visible_to=visible_to,
        note=(
            "Published. Visibility follows the licence and any version override; "
            "an action that is still denied keeps the record hidden for that action."
        ),
    )


def create_vector_layer(
    session: Session,
    *,
    slug: str,
    label: str,
    payload: LayerCreateIn,
    actor: Actor,
    ip: str | None = None,
) -> LayerCreateOut:
    """Create one published map layer for an already published vector version.

    This is the bridge from a validated, published vector version to MapLibre.
    It never publishes a version, widens a permission or serves a draft. The raw
    asset is staged through the vector staging service if it is not staged yet,
    and the layer uses on-demand MVT delivery, which works for non-synthetic
    data in any environment.
    """
    from app.modules.publication.models import Layer, Style
    from app.modules.vector.models import VectorSource
    from app.modules.vector.schemas import VectorStageIn
    from app.modules.vector.tiles import mvt_layer_name
    from app.modules.vector.service import stage as stage_vector

    require(actor, ApiAction.VERSION_PUBLISH)
    dataset = _dataset(session, slug)
    version = _version(session, dataset, label)
    if version.status != "published":
        raise AppError(
            code=ErrorCode.VERSION_NOT_PUBLISHED,
            message=f"version status is '{version.status}'; publish the version before creating a layer",
            status=409,
        )
    asset = session.scalars(
        select(Asset)
        .where(
            Asset.dataset_version_id == version.id,
            Asset.role == "raw",
            Asset.format.in_(("GEOJSON", "GEOPACKAGE")),
        )
        .order_by(Asset.created_at)
    ).first()
    if asset is None:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message="this version has no raw vector asset (GeoJSON or GeoPackage) to map",
            status=422,
        )
    if asset.crs_srid != 4326:
        raise AppError(
            code=ErrorCode.LAYER_NOT_RENDERABLE,
            message=(
                f"the asset CRS is EPSG:{asset.crs_srid}; MapLibre serving requires EPSG:4326 "
                "and this route never reprojects"
            ),
            status=422,
        )

    existing_source = session.scalars(
        select(VectorSource).where(VectorSource.asset_id == asset.id).order_by(
            VectorSource.created_at.desc()
        )
    ).first()
    staged = existing_source is not None
    if not staged:
        stage_vector(session, payload=VectorStageIn(asset_id=asset.id), actor=actor, ip=ip)
        staged = True

    base_slug = re.sub(r"[^a-z0-9-]+", "-", f"{dataset.slug}-{version.version_label}".lower()).strip("-")
    suffix = asset.id.hex[:8]
    layer_slug = f"{base_slug[:100]}-{suffix}"[:120]
    if session.scalars(select(Layer).where(Layer.slug == layer_slug)).first() is not None:
        raise AppError(
            code=ErrorCode.JOB_CONFLICT,
            message="a map layer already exists for this version asset",
            status=409,
        )
    licence = _licence_by_id(session, dataset.license_id)
    synthetic = bool(licence and licence.code.upper().startswith("SYNTH"))
    entries = (
        [entry.model_dump() for entry in payload.legend]
        if payload.legend
        else [{"label": "Features", "color": "#2563eb"}]
    )
    legend = {"kind": "categories", "entries": entries}
    style = Style(
        name=f"{dataset.slug} {version.version_label} {suffix}"[:120],
        maplibre_style={"version": 8, "sources": {}, "layers": []},
        legend=legend,
    )
    session.add(style)
    session.flush()
    title = payload.title or f"{dataset.title} ({version.version_label})"
    if synthetic and "SYNTHETIC" not in title.upper():
        title = f"{title} — SYNTHETIC"
    geometry_type = asset.geometry_type
    if existing_source is not None and existing_source.geometry_types:
        families = sorted(existing_source.geometry_types)
        geometry_type = families[0] if len(families) == 1 else "MIXED"
    layer = Layer(
        slug=layer_slug,
        title=title[:300],
        dataset_id=dataset.id,
        asset_id=asset.id,
        kind="vector",
        geometry_type=geometry_type,
        default_style_id=style.id,
        tile_mode="on_demand",
        tile_format="mvt",
        cache_policy="private_no_store",
        min_zoom=0,
        max_zoom=20,
        is_public=False,
        display_order=payload.display_order,
        status="published",
    )
    session.add(layer)
    session.flush()
    record_audit(
        session,
        actor_id=actor.id,
        action="curation.layer_created",
        entity_type="layer",
        entity_id=str(layer.id),
        before=None,
        after={
            "slug": layer.slug,
            "title": layer.title,
            "dataset": dataset.slug,
            "version": version.version_label,
            "asset_id": str(asset.id),
            "asset_sha256": asset.sha256,
            "tile_mode": layer.tile_mode,
            "source_layer": mvt_layer_name(layer.slug),
            "synthetic": synthetic,
        },
        ip=ip,
    )
    return LayerCreateOut(
        slug=layer.slug,
        title=layer.title,
        dataset=dataset.slug,
        version=version.version_label,
        status=layer.status,
        kind=layer.kind,
        tile_mode=layer.tile_mode,
        tile_format=layer.tile_format,
        asset_id=str(asset.id),
        asset_sha256=asset.sha256,
        source_layer=mvt_layer_name(layer.slug),
        geometry_type=geometry_type,
        staged=staged,
        legend=legend,
        note=(
            "Published version layer served as on-demand MVT. Layer publication never "
            "grants permissions or publishes a draft version."
        ),
    )


def _licence_by_id(session: Session, license_id: uuid.UUID | None) -> License | None:
    if license_id is None:
        return None
    return session.get(License, license_id)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except (ValueError, AttributeError):
        return False
    return True
