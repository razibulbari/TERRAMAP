"""Unit tests for the offline acquisition manifest validator (Mission 025)."""

from __future__ import annotations

import copy

from app.modules.acquisition.manifest import (
    acquisition_allowed,
    bbox_contains,
    detect_updates,
    estimate_storage,
    validate_manifest,
)
from scripts.mission025_acquisition import build_manifest


def test_built_plan_is_valid_but_every_acquisition_gate_is_denied():
    manifest = build_manifest()
    result = validate_manifest(manifest)
    assert result["valid"] is True, result["errors"]
    assert result["duplicates"] == []
    assert result["source_count"] == 4
    gates = {source["source_id"]: acquisition_allowed(source) for source in manifest["sources"]}
    assert all(gate["allowed"] is False for gate in gates.values())
    assert all(gate["reasons"] for gate in gates.values())


def test_unreviewed_automatic_download_is_rejected():
    manifest = build_manifest()
    source = copy.deepcopy(manifest["sources"][0])
    source["download"] = {
        "automatic": True,
        "fetched": False,
        "url": "https://example.invalid/download.geojson",
    }
    source["integrity"] = {"sha256": "a" * 64, "size_bytes": 1234}
    manifest["sources"].append(source)
    result = validate_manifest(manifest)
    paths = {item["path"] for item in result["errors"]}
    assert "sources[4].download.automatic" in paths
    assert validate_manifest(manifest)["valid"] is False


def test_bad_bbox_bad_sha_and_boundary_claim_are_rejected():
    manifest = build_manifest()
    manifest["sources"][0]["subsets"][0]["bbox"] = [89.6, 22.8, 89.5, 22.9]
    manifest["sources"][0]["subsets"][0]["claimed_admin_boundary"] = True
    manifest["sources"][0]["integrity"]["sha256"] = "not-a-sha"
    manifest["sources"][0]["crs"] = "WGS84"
    result = validate_manifest(manifest)
    paths = {item["path"] for item in result["errors"]}
    assert "sources[0].subsets[0].bbox" in paths
    assert "sources[0].subsets[0].claimed_admin_boundary" in paths
    assert "sources[0].integrity.sha256" in paths
    assert "sources[0].crs" in paths


def test_duplicate_detection_covers_ids_versions_urls_and_hashes():
    manifest = build_manifest()
    duplicate = copy.deepcopy(manifest["sources"][0])
    manifest["sources"].append(duplicate)
    result = validate_manifest(manifest)
    kinds = {item["type"] for item in result["duplicates"]}
    assert {"source_id", "dataset_version", "url_version", "content_sha256"} <= kinds


def test_storage_estimate_is_deterministic_and_bounded():
    first = estimate_storage(1000, 40)
    second = estimate_storage(1000, 40)
    assert first == second
    assert first["estimated_features"] == 1000
    assert first["raw_bytes"] < first["with_index_bytes"] < first["recommended_reserve_bytes"]
    assert first["note"].startswith("Planning estimate only")


def test_update_detection_reports_changes_and_requires_observables():
    change = detect_updates(
        {"version": "1", "sha256": "a" * 64, "size_bytes": 10},
        {"version": "2", "sha256": "b" * 64, "size_bytes": 10},
    )
    assert change["changed"] is True
    assert set(change["changes"]) == {"version", "sha256"}
    same = detect_updates({"sha256": "a" * 64}, {"sha256": "a" * 64})
    assert same["changed"] is False
    unknown = detect_updates({}, {})
    assert unknown["changed"] is None
    assert unknown["warning"] == "no_observable_fields_recorded"


def test_bbox_containment_uses_tolerance():
    assert bbox_contains([0, 0, 1, 1], [0.1, 0.1, 0.9, 0.9]) is True
    assert bbox_contains([0, 0, 1, 1], [0, 0, 1.0000000001, 1]) is True
    assert bbox_contains([0, 0, 1, 1], [-0.1, 0.1, 0.9, 0.9]) is False


def test_acquisition_gate_allows_only_complete_approved_open_source():
    source = {
        "licence_code": "TEST-OPEN",
        "licence_review_status": "approved",
        "access_route": "open",
        "download": {"automatic": True},
        "integrity": {"sha256": "c" * 64, "size_bytes": 1234},
    }
    assert acquisition_allowed(source)["allowed"] is True
    source["access_route"] = "request"
    gate = acquisition_allowed(source)
    assert gate["allowed"] is False
    assert any("requires manual authorised access" in reason for reason in gate["reasons"])
