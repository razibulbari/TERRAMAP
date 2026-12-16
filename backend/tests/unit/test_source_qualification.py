"""Source qualification rules and use-specific gates (Mission 019)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.modules.qualification.service import (
    APPROVAL_STATUSES,
    INTERNAL_USE_APPROVED,
    STAGE_NAMES,
    LICENCE_REVIEWED,
    METADATA_REVIEWED,
    PERMISSION_ACTIONS,
    PUBLICATION_APPROVED,
    QUALIFICATION_STATUSES,
    QUARANTINED,
    REDISTRIBUTION_APPROVED,
    REJECTED,
    TECHNICALLY_QUALIFIED,
    classify_ingestion,
    evaluate_manifest,
    evaluate_source,
    ingestion_gate,
    publication_gate,
)

pytestmark = pytest.mark.unit

CHECKSUM = "a" * 64


def _record(**overrides):
    record = {
        "source_id": "TEST-01",
        "version": "v1",
        "provider": "Example provider",
        "dataset_name": "Example dataset",
        "theme": "administrative",
        "coverage": "Khulna District, Bangladesh",
        "format": "GeoPackage",
        "original_producer": "Example national agency",
        "source_lineage": "Produced by the national agency; republished unchanged by the provider",
        "declared_crs": "EPSG:4326 (provider page, not file-verified)",
        "temporal": {
            "observation_or_boundary": "boundary year 2020",
            "publication_or_release": "release 2023-12-12",
            "version_date": "2023-12-12",
            "processing_date": "not stated",
        },
        "technical": {
            "file_inspected": False,
            "checksum_sha256": None,
            "actual_crs": {
                "status": "not_verified",
                "declaration": None,
                "evidence": "file not downloaded; no independent CRS check",
            },
        },
        "geographic": {
            "aoi": "Khulna District, Bangladesh",
            "coverage_complete": True,
            "suitable_for_intended_use": True,
            "evidence": "test fixture geographic assessment",
        },
        "licence": {
            "name": "Creative Commons Attribution 4.0",
            "url": "https://creativecommons.org/licenses/by/4.0/",
            "terms_evidence": "provider terms page states CC BY 4.0",
            "attribution": "Example provider, CC BY 4.0",
        },
        "terms_assessment": {
            "internal_view": "permitted",
            "internal_analysis": "permitted",
            "public_view": "permitted",
            "public_download": "permitted",
            "redistribution": "permitted",
            "attribution_required": True,
        },
        "permissions": {action: False for action in PERMISSION_ACTIONS},
        "status": METADATA_REVIEWED,
        "outstanding_questions": [],
    }
    for key, value in overrides.items():
        record[key] = value
    return record


def _verified(record):
    record = copy.deepcopy(record)
    record["technical"] = {
        "file_obtained": True,
        "file_inspected": True,
        "checksum_sha256": CHECKSUM,
        "file_size_bytes": 1234,
        "format": "GEOJSON",
        "inspection_evidence": "test inspection record",
        "dataset_kind": "vector",
        "actual_crs": {
            "status": "verified",
            "declaration": "EPSG:4326",
            "srid": 4326,
            "evidence": "file header read during controlled inspection",
        },
        "spatial_extent": {"bbox_4326": [89.0, 21.0, 90.0, 23.0]},
        "vector": {
            "feature_count": 64,
            "geometry_types": {"MultiPolygon": 64},
            "invalid_geometry_count": 0,
            "empty_geometry_count": 0,
            "missing_geometry_count": 0,
            "duplicate_feature_count": 0,
            "duplicate_geometry_count": 0,
        },
    }
    return record


def _code_map(assessment):
    return {item.rule_code: item for item in assessment.findings}


def test_metadata_reviewed_grants_nothing():
    assessment = evaluate_source(_record())
    assert assessment.effective_status == METADATA_REVIEWED
    assert assessment.blocking_failures == []
    assert assessment.permissions == {action: False for action in PERMISSION_ACTIONS}
    assert not assessment.allowed_to_ingest
    assert not assessment.allowed_to_publish
    assert not assessment.allowed_to_redistribute


def test_missing_identity_is_blocking_and_quarantines():
    record = _record(source_id="", provider="")
    assessment = evaluate_source(record)
    assert "QUAL_IDENTITY_PRESENT" in _code_map(assessment)
    assert not _code_map(assessment)["QUAL_IDENTITY_PRESENT"].passed
    assert assessment.effective_status == QUARANTINED


def test_missing_metadata_is_blocking():
    record = _record(coverage="")
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_METADATA_RECORDED"].passed
    assert assessment.effective_status == QUARANTINED


def test_observation_and_publication_dates_must_be_separate():
    record = _record()
    record["temporal"] = {"observation_or_boundary": "boundary year 2020"}
    assessment = evaluate_source(record)
    failure = _code_map(assessment)["QUAL_TEMPORAL_DATES_DISTINCT"]
    assert failure.passed is False
    assert failure.severity == "blocking"
    assert assessment.effective_status == QUARANTINED


def test_unknown_crs_blocks_technical_qualification():
    record = _record(status=TECHNICALLY_QUALIFIED)
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED"].passed
    assert assessment.effective_status == QUARANTINED


def test_technical_qualification_needs_file_crs_and_checksum():
    record = _verified(_record(status=TECHNICALLY_QUALIFIED))
    assessment = evaluate_source(record)
    assert assessment.blocking_failures == []
    assert assessment.effective_status == TECHNICALLY_QUALIFIED
    assert assessment.permissions == {action: False for action in PERMISSION_ACTIONS}


def test_bad_checksum_blocks_technical_qualification():
    record = _verified(_record(status=TECHNICALLY_QUALIFIED))
    record["technical"]["checksum_sha256"] = "not-a-checksum"
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED"].passed
    assert assessment.effective_status == QUARANTINED


def test_technical_qualification_requires_file_size_format_and_inspection_record():
    for key in ("file_size_bytes", "format", "inspection_evidence"):
        record = _verified(_record(status=TECHNICALLY_QUALIFIED))
        del record["technical"][key]
        assessment = evaluate_source(record)
        assert not _code_map(assessment)["QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED"].passed, key
        assert assessment.effective_status == QUARANTINED


def test_technical_qualification_requires_spatial_extent():
    record = _verified(_record(status=TECHNICALLY_QUALIFIED))
    record["technical"]["spatial_extent"] = {"bbox_4326": [89.0, 23.0, 90.0, 21.0]}
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED"].passed
    assert assessment.effective_status == QUARANTINED


def test_technical_qualification_rejects_invalid_vector_geometry():
    record = _verified(_record(status=TECHNICALLY_QUALIFIED))
    record["technical"]["vector"]["invalid_geometry_count"] = 1
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED"].passed
    assert assessment.effective_status == QUARANTINED


def test_technical_qualification_raster_requires_georeference_and_matching_crs():
    record = _verified(_record(status=TECHNICALLY_QUALIFIED))
    record["technical"]["dataset_kind"] = "raster"
    record["technical"]["format"] = "GEOTIFF"
    record["technical"]["raster"] = {
        "width": 3600,
        "height": 3600,
        "band_count": 1,
        "dtype": "float32",
        "georeferenced": True,
        "crs_srid": 4326,
    }
    assessment = evaluate_source(record)
    assert assessment.blocking_failures == []
    assert assessment.effective_status == TECHNICALLY_QUALIFIED

    record["technical"]["raster"]["georeferenced"] = False
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED"].passed
    assert assessment.effective_status == QUARANTINED

    record = _verified(_record(status=TECHNICALLY_QUALIFIED))
    record["technical"]["dataset_kind"] = "raster"
    record["technical"]["raster"] = {
        "width": 3600,
        "height": 3600,
        "band_count": 1,
        "dtype": "float32",
        "georeferenced": True,
        "crs_srid": 32645,
    }
    assert not _code_map(evaluate_source(record))["QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED"].passed


def test_file_inspected_claim_with_incomplete_evidence_blocks_review_status():
    record = _record(status=LICENCE_REVIEWED)
    record["technical"]["file_inspected"] = True
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_FILE_INSPECTION_EVIDENCE"].passed
    assert assessment.effective_status == QUARANTINED


def test_approval_requires_geographic_qualification():
    record = _verified(_record(status=INTERNAL_USE_APPROVED))
    record["permissions"]["internal_view"] = True
    record["permissions"]["internal_analysis"] = True
    record["geographic"]["coverage_complete"] = False
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_GEOGRAPHIC_QUALIFICATION"].passed
    assert assessment.effective_status == QUARANTINED
    assert not assessment.allowed_to_ingest


def test_stages_keep_licence_review_and_technical_qualification_distinct():
    record = _verified(_record(status=LICENCE_REVIEWED))
    assessment = evaluate_source(record)
    assert set(assessment.stages) == set(STAGE_NAMES)
    assert assessment.effective_status == LICENCE_REVIEWED
    assert assessment.permissions == {action: False for action in PERMISSION_ACTIONS}
    assert assessment.stages["file_obtained"] is True
    assert assessment.stages["file_inspected"] is True
    assert assessment.stages["technical_qualified"] is True
    assert assessment.stages["licence_reviewed"] is True
    assert assessment.stages["geographic_qualified"] is True
    assert assessment.stages["intended_use_permissions_approved"] is False
    assert assessment.stages["ingestion_approved"] is False


def test_stage_separates_permission_approval_from_ingestion_approval():
    record = _verified(_record(status=INTERNAL_USE_APPROVED))
    record["permissions"]["internal_view"] = True
    record["permissions"]["internal_analysis"] = True
    assessment = evaluate_source(record)
    assert assessment.stages["intended_use_permissions_approved"] is True
    assert assessment.stages["ingestion_approved"] is False
    assert assessment.allowed_to_ingest is True

    record["ingestion"] = {"approved": True, "evidence": "curation audit reference"}
    assessment = evaluate_source(record)
    assert assessment.stages["ingestion_approved"] is True


def test_licence_reviewed_needs_evidence_and_grants_nothing():
    record = _record(status=LICENCE_REVIEWED)
    assessment = evaluate_source(record)
    assert assessment.blocking_failures == []
    assert assessment.effective_status == LICENCE_REVIEWED
    assert assessment.permissions == {action: False for action in PERMISSION_ACTIONS}
    assert not assessment.allowed_to_ingest


def test_licence_reviewed_with_missing_licence_url_is_quarantined():
    record = _record(status=LICENCE_REVIEWED)
    record["licence"]["url"] = ""
    record["licence"]["evidence"] = ""
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_LICENCE_EVIDENCE_PRESENT"].passed
    assert assessment.effective_status == QUARANTINED


def test_non_approval_status_cannot_set_a_permission_true():
    record = _record(status=LICENCE_REVIEWED)
    record["permissions"]["internal_view"] = True
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_UNAPPROVED_PERMISSION"].passed
    assert assessment.permissions["internal_view"] is False
    assert assessment.effective_status == QUARANTINED


def test_internal_use_approval_allows_internal_use_only():
    record = _verified(_record(status=INTERNAL_USE_APPROVED))
    record["permissions"]["internal_view"] = True
    record["permissions"]["internal_analysis"] = True
    assessment = evaluate_source(record)
    assert assessment.blocking_failures == []
    assert assessment.effective_status == INTERNAL_USE_APPROVED
    assert assessment.permissions["internal_view"] is True
    assert assessment.permissions["internal_analysis"] is True
    assert assessment.permissions["public_view"] is False
    assert assessment.allowed_to_ingest is True
    assert assessment.allowed_to_publish is False
    assert assessment.allowed_to_redistribute is False


def test_internal_use_approval_requires_terms_evidence():
    record = _verified(_record(status=INTERNAL_USE_APPROVED))
    record["permissions"]["internal_view"] = True
    record["permissions"]["internal_analysis"] = True
    record["terms_assessment"]["internal_analysis"] = "unclear"
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_INTERNAL_USE_EVIDENCE"].passed
    assert assessment.effective_status == QUARANTINED
    assert not assessment.allowed_to_ingest


def test_publication_approval_does_not_grant_download_or_redistribution():
    record = _verified(_record(status=PUBLICATION_APPROVED))
    record["permissions"].update(
        internal_view=True,
        internal_analysis=True,
        public_view=True,
        public_download=True,
        redistribution=True,
    )
    assessment = evaluate_source(record)
    assert assessment.blocking_failures == []
    assert assessment.effective_status == PUBLICATION_APPROVED
    assert assessment.permissions["public_view"] is True
    assert assessment.permissions["public_download"] is False
    assert assessment.permissions["redistribution"] is False
    assert assessment.allowed_to_publish is True
    assert assessment.allowed_to_redistribute is False


def test_publication_requires_public_view_evidence():
    record = _verified(_record(status=PUBLICATION_APPROVED))
    record["permissions"].update(
        internal_view=True, internal_analysis=True, public_view=True
    )
    record["terms_assessment"]["public_view"] = "unclear"
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_PUBLICATION_EVIDENCE"].passed
    assert assessment.effective_status == QUARANTINED


def test_redistribution_approval_requires_download_and_redistribution_evidence():
    record = _verified(_record(status=REDISTRIBUTION_APPROVED))
    record["permissions"].update(
        internal_view=True,
        internal_analysis=True,
        public_view=True,
        public_download=True,
        redistribution=True,
    )
    assessment = evaluate_source(record)
    assert assessment.blocking_failures == []
    assert assessment.effective_status == REDISTRIBUTION_APPROVED
    assert assessment.allowed_to_redistribute is True
    assert assessment.permissions == {action: True for action in PERMISSION_ACTIONS}

    record["terms_assessment"]["redistribution"] = "restricted"
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_REDISTRIBUTION_EVIDENCE"].passed
    assert assessment.effective_status == QUARANTINED


def test_permission_coherence_is_enforced():
    record = _verified(_record(status=REDISTRIBUTION_APPROVED))
    record["permissions"].update(
        internal_view=True,
        internal_analysis=True,
        public_view=False,
        public_download=True,
        redistribution=False,
    )
    assessment = evaluate_source(record)
    assert not _code_map(assessment)["QUAL_PERMISSIONS_DOCUMENTED"].passed
    assert assessment.effective_status == QUARANTINED


def test_restrictive_statuses_never_allow_permissions():
    for status in (QUARANTINED, REJECTED):
        record = _record(status=status)
        record["permissions"]["internal_view"] = True
        assessment = evaluate_source(record)
        assert not _code_map(assessment)["QUAL_UNAPPROVED_PERMISSION"].passed
        assert assessment.permissions == {action: False for action in PERMISSION_ACTIONS}
        assert not assessment.allowed_to_ingest
        assert not assessment.allowed_to_publish
        assert not assessment.allowed_to_redistribute


def test_unknown_status_is_quarantined():
    assessment = evaluate_source(_record(status="APPROVED_BY_ACCIDENT"))
    assert not _code_map(assessment)["QUAL_STATUS_VALID"].passed
    assert assessment.effective_status == QUARANTINED


def test_gates_require_approval_not_just_review():
    reviewed = evaluate_source(_record(status=LICENCE_REVIEWED))
    assert ingestion_gate(reviewed).allowed is False
    assert publication_gate(reviewed).allowed is False
    assert publication_gate(reviewed, include_download=True).allowed is False


def test_ingestion_classification_rules():
    candidate = _verified(_record(source_id="A", version="v1"))
    existing_none: list[dict] = []
    assert classify_ingestion(candidate, existing_none).action == "new_version"

    same = classify_ingestion(candidate, [copy.deepcopy(candidate)])
    assert same.allowed is True
    assert same.action == "idempotent_reuse"
    assert same.rule_code == "QUAL_INGESTION_IDEMPOTENT"

    different_content = _verified(_record(source_id="A", version="v1"))
    different_content["technical"]["checksum_sha256"] = "b" * 64
    conflict = classify_ingestion(different_content, [copy.deepcopy(candidate)])
    assert conflict.allowed is False
    assert conflict.rule_code == "QUAL_VERSION_CONTENT_CONFLICT"

    another_version = _verified(_record(source_id="A", version="v2"))
    duplicate = classify_ingestion(another_version, [copy.deepcopy(candidate)])
    assert duplicate.allowed is False
    assert duplicate.rule_code == "QUAL_DUPLICATE_CONTENT"


def test_manifest_reports_duplicate_ids_and_checksums():
    first = _verified(_record(source_id="A"))
    second = _verified(_record(source_id="A"))
    report = evaluate_manifest([first, second])
    assert report["duplicate_source_ids"] == ["A"]
    assert report["duplicate_checksums"] == {CHECKSUM: ["A"]}


def test_mission_019_manifest_approves_nothing():
    path = Path(__file__).resolve().parents[3] / "docs" / "quality" / "mission-019-sources.json"
    assert path.is_file(), "the Mission 019 source manifest must be committed"
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload["sources"] if isinstance(payload, dict) else payload
    assert records, "the source manifest is not empty"
    report = evaluate_manifest(records)
    assert report["source_count"] == len(records)
    assert report["duplicate_source_ids"] == []
    assert report["any_allowed_to_ingest"] is False
    assert report["any_allowed_to_publish"] is False
    assert report["any_allowed_to_redistribute"] is False
    assert not any(
        item["effective_status"] in APPROVAL_STATUSES
        for item in report["assessments"]
    )
    assert set(report["status_counts"]).issubset(set(QUALIFICATION_STATUSES))
    for item in report["assessments"]:
        assert item["permissions"] == {
            action: False for action in PERMISSION_ACTIONS
        }
        assert item["summary"]["blocking_failed"] == 0, (
            item["source_id"],
            [finding for finding in item["findings"] if finding["severity"] == "blocking" and not finding["passed"]],
        )
