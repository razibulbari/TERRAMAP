"""Build and validate the Mission 025 Khulna District acquisition plan.

No network calls and no downloads. Produces:

- docs/quality/mission-025-acquisition-manifest.json
- docs/quality/mission-025-acquisition-validation.json

The plan prepares future district-scale and Bangladesh-wide acquisition while
staying default-deny: no source is approved, no automatic download is enabled,
and the administrative boundary remains blocked.
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.modules.acquisition.manifest import (  # noqa: E402
    acquisition_allowed,
    estimate_storage,
    validate_manifest,
)

DOCS = BACKEND.parent / "docs" / "quality"
PLANNING_BBOX = [89.0, 21.6, 89.9, 23.0]  # provisional planning envelope, not a boundary


def _source(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "source_id": "TEMPLATE",
        "title": "Template",
        "publisher": "Template",
        "url": "https://example.invalid/source",
        "dataset_slug": "template-dataset",
        "version_label": "v1",
        "publication_date": None,
        "licence_code": "UNREVIEWED",
        "licence_evidence_url": "https://example.invalid/licence",
        "licence_review_status": "unreviewed",
        "access_route": "open",
        "format": "GeoJSON",
        "crs": "EPSG:4326",
        "vertical_datum": "UNKNOWN",
        "download": {
            "automatic": False,
            "fetched": False,
            "url": None,
            "note": "Planning record only; no download is authorised.",
        },
        "extraction": {
            "deterministic": True,
            "selection": "Explicit deterministic subset selection.",
            "network_required": False,
        },
        "subsets": [
            {
                "name": "provisional-khulna-district-envelope",
                "bbox": PLANNING_BBOX,
                "claimed_admin_boundary": False,
                "note": "Provisional planning envelope; not an authoritative district boundary.",
            }
        ],
        "integrity": {"sha256": None, "size_bytes": None},
        "geometry_quality": {
            "require_valid_geometry": True,
            "allow_empty": False,
            "min_features": 1,
            "max_invalid_ratio": 0.0,
            "reprojection": "explicit only; no implicit CRS guess",
        },
        "feature_schema": {
            "required_properties": ["source_id", "feature_id"],
            "geometry_types": ["Polygon"],
        },
        "storage_estimate": {
            "estimated_features": 1,
            "estimated_bytes": 1024,
            "method": "planning order-of-magnitude; replace after acquisition",
        },
        "update_detection": {
            "strategies": ["sha256", "version", "manual"],
            "owner": "curator",
            "checked": False,
            "note": "Compare recorded observables before replacing a version.",
        },
    }
    base.update(overrides)
    return base


def build_manifest(verification: dict[str, Any] | None = None) -> dict[str, Any]:
    verification = verification or {}
    integrity = verification.get("artifact_integrity", {})
    qual = verification.get("qualification", {})
    pilot_sha = integrity.get("candidate_sha256") or "ce41a02a91af77b3f5d76b4e8acce21fcdb5ff8d571a6ee3f34b8b704df33d04"
    pilot_size = integrity.get("candidate_size_bytes") or 3395
    pilot_bbox = qual.get("geographic_extent_bbox_wgs84") or [89.550509, 22.8112312, 89.5638559, 22.8173958]
    pilot_estimate = estimate_storage(5, 16, attribute_bytes=400)
    district_estimate = estimate_storage(50_000, 40, attribute_bytes=700)

    sources = [
        _source(
            source_id="PILOT-24-OSM-WATER-PARK",
            title="Khulna OSM water and park five-feature pilot snapshot",
            publisher="OpenStreetMap contributors (OpenStreetMap API 0.6 map snapshot)",
            url="https://www.openstreetmap.org/copyright",
            dataset_slug="khulna-osm-water-parks-snapshot",
            version_label="snapshot-2026-12-19",
            publication_date=None,
            licence_code="ODbL-1.0",
            licence_evidence_url="https://opendatacommons.org/licenses/odbl/1-0/",
            licence_review_status="unreviewed",
            access_route="open",
            format="GeoJSON",
            crs="EPSG:4326",
            download={
                "automatic": False,
                "fetched": True,
                "url": "https://api.openstreetmap.org/api/0.6/map?bbox=89.550,22.810,89.565,22.820",
                "note": "Original bytes were retrieved on 2026-12-19 by the Mission 024 script; preserved outside the repository as the qualified candidate. No ingestion is authorised.",
            },
            extraction={
                "deterministic": True,
                "selection": "Closed ways tagged natural=water or leisure=park inside bbox 89.550,22.810,89.565,22.820; coordinates copied from OSM nodes at 7 decimals.",
                "network_required": False,
                "script": "backend/scripts/mission024_khulna_pilot.py",
                "verifier": "backend/scripts/mission025_khulna_verify.py",
            },
            subsets=[{
                "name": "khulna-osm-pilot-bbox",
                "bbox": pilot_bbox,
                "claimed_admin_boundary": False,
                "note": "Tight extent of the five candidate features; not a boundary.",
            }],
            integrity={
                "sha256": pilot_sha,
                "size_bytes": pilot_size,
                "snapshot_sha256": integrity.get("snapshot_sha256")
                or "e7ef1f182c4ab6f38bd6b811f39b35814ac419b52b54cbd7542b510a385dd7c1",
                "snapshot_size_bytes": 7830995,
            },
            geometry_quality={
                "require_valid_geometry": True,
                "allow_empty": False,
                "min_features": 1,
                "max_invalid_ratio": 0.0,
                "reprojection": "explicit only; no implicit CRS guess",
                "verified_feature_count": 5,
                "verified_valid_count": 5,
            },
            feature_schema={
                "required_properties": ["feature_group", "osm_id", "osm_type", "tags",
                                        "geometry_valid", "source_snapshot_sha256"],
                "geometry_types": ["Polygon"],
            },
            storage_estimate={
                "estimated_features": 5,
                "estimated_bytes": 3395,
                "method": "measured candidate size (3,395 bytes); estimate_storage() reserve "
                          f"{pilot_estimate['recommended_reserve_bytes']} bytes",
            },
            update_detection={
                "strategies": ["sha256", "etag", "last_modified", "version"],
                "owner": "curator",
                "checked": True,
                "note": "A new API response is a new snapshot, not an update of these exact bytes; it needs a new version label.",
            },
            known_limitations=[
                "No acquisition timestamp in the original package (documented deficiency K25-D1).",
                "No observation date; OSM element timestamps are edits, not surveys (K25-D2).",
                "ODbL-1.0 is unreviewed; internal/public/distribution permissions are all false (K25-D3).",
                "Five features are not representative of Khulna District.",
            ],
        ),
        _source(
            source_id="K25-OSM-KHULNA-DISTRICT-PLANNED",
            title="Khulna District OSM extract (future, not downloaded)",
            publisher="OpenStreetMap contributors via an approved extract provider",
            url="https://www.openstreetmap.org/copyright",
            dataset_slug="khulna-osm-district-extract",
            version_label="planned-not-acquired",
            licence_code="ODbL-1.0",
            licence_evidence_url="https://opendatacommons.org/licenses/odbl/1-0/",
            licence_review_status="unreviewed",
            access_route="open",
            format="GeoJSON",
            crs="EPSG:4326",
            download={
                "automatic": False,
                "fetched": False,
                "url": None,
                "note": "District-scale extraction exceeds the OSM API map bbox limit; an approved provider and extraction design are prerequisites. No bulk download performed.",
            },
            extraction={
                "deterministic": True,
                "selection": "Planned: explicit tag filters and feature groups inside a qualified subset; provider, date and exact bytes must be recorded before qualification.",
                "network_required": True,
            },
            subsets=[{
                "name": "provisional-khulna-district-envelope",
                "bbox": PLANNING_BBOX,
                "claimed_admin_boundary": False,
                "note": "Provisional planning envelope; not an authoritative district boundary.",
            }],
            geometry_quality={
                "require_valid_geometry": True,
                "allow_empty": False,
                "min_features": 1,
                "max_invalid_ratio": 0.0,
                "reprojection": "explicit only; no implicit CRS guess",
            },
            feature_schema={
                "required_properties": ["osm_id", "osm_type", "feature_group", "tags"],
                "geometry_types": ["Point", "LineString", "Polygon", "MultiPoint",
                                   "MultiLineString", "MultiPolygon"],
            },
            storage_estimate={
                "estimated_features": 50_000,
                "estimated_bytes": district_estimate["recommended_reserve_bytes"],
                "method": "estimate_storage(50,000 features, 40 vertices, 700 attribute bytes, index 1.35, reserve 1.5)",
                "detail": district_estimate,
            },
            update_detection={
                "strategies": ["sha256", "version", "last_modified"],
                "owner": "curator",
                "checked": False,
                "note": "Every provider snapshot needs a new version label and checksum; never overwrite a version.",
            },
        ),
        _source(
            source_id="K25-HDX-COD-AB-BGD",
            title="HDX COD-AB Bangladesh administrative boundaries (blocked)",
            publisher="OCHA / HDX, sourced from BBS",
            url="https://data.humdata.org/dataset/cod-ab-bgd",
            dataset_slug="bgd-cod-ab-boundaries",
            version_label="v03-not-acquired",
            publication_date="2025-06-01",
            licence_code="CC-BY-3.0-IGO",
            licence_evidence_url="https://data.humdata.org/dataset/cod-ab-bgd",
            licence_review_status="unreviewed",
            access_route="open",
            format="GeoJSON",
            crs="EPSG:4326",
            extraction={
                "deterministic": True,
                "selection": "Planned: ADM1-ADM3 features for Khulna if boundary qualification resolves hierarchy and HDX isopen terms; nothing downloaded in Mission 025.",
                "network_required": True,
            },
            subsets=[{
                "name": "provisional-khulna-district-envelope",
                "bbox": PLANNING_BBOX,
                "claimed_admin_boundary": False,
                "note": "Future subset from the national package; Khulna ADM2 boundary is blocked and not qualified.",
            }],
            feature_schema={
                "required_properties": ["ADM2_EN", "ADM2_PCODE", "ADM3_EN", "ADM3_PCODE"],
                "geometry_types": ["Polygon", "MultiPolygon"],
            },
            storage_estimate={
                "estimated_features": 600,
                "estimated_bytes": 10_000_000,
                "method": "planning estimate; actual files from Mission 020 were larger and were not retained in the repository",
            },
            update_detection={
                "strategies": ["version", "last_modified", "sha256"],
                "owner": "curator",
                "checked": False,
                "note": "Record HDX package modification date and file SHA-256 when access is authorised.",
            },
            known_limitations=[
                "HDX isopen=false unresolved (V-04) and ADM-01 quarantine (V-03).",
                "Khulna COD hierarchy models Khulna City Corporation as one ADM3, not five metropolitan thanas.",
                "Boundary remains blocked; do not publish as authoritative.",
            ],
        ),
        _source(
            source_id="K25-GEOBOUNDARIES-BGD",
            title="geoBoundaries gbOpen Bangladesh ADM2/ADM3 (blocked)",
            publisher="geoBoundaries (William & Mary geoLab), republished source",
            url="https://www.geoboundaries.org/api/current/gbOpen/BGD/ADM2",
            dataset_slug="bgd-geoboundaries-admin",
            version_label="gbOpen-v6-2023-12-12-not-acquired",
            publication_date="2023-12-12",
            licence_code="CC-BY-3.0-IGO",
            licence_evidence_url="https://www.geoboundaries.org/api/current/gbOpen/BGD/ADM2",
            licence_review_status="unreviewed",
            access_route="open",
            format="GeoJSON",
            crs="EPSG:4326",
            extraction={
                "deterministic": True,
                "selection": "Planned: Khulna ADM2 and its 14 ADM3 children only after boundary qualification resolves lineage and hierarchy; nothing downloaded in Mission 025.",
                "network_required": True,
            },
            subsets=[{
                "name": "provisional-khulna-district-envelope",
                "bbox": PLANNING_BBOX,
                "claimed_admin_boundary": False,
                "note": "Future subset from the national package; Khulna boundary is blocked and not qualified.",
            }],
            feature_schema={
                "required_properties": ["shapeName", "shapeID", "shapeGroup", "shapeType"],
                "geometry_types": ["Polygon", "MultiPolygon"],
            },
            storage_estimate={
                "estimated_features": 608,
                "estimated_bytes": 25_000_000,
                "method": "planning estimate; Mission 020 inspected 46.6 MB ADM2 and 124.7 MB ADM3 national files",
            },
            update_detection={
                "strategies": ["version", "sha256", "manual"],
                "owner": "curator",
                "checked": False,
                "note": "geoBoundaries release build changes require new version labels and subset re-verification.",
            },
            known_limitations=[
                "Republisher lineage cites legacy 2015 HDX source; not independent of HDX/BBS.",
                "14 Khulna ADM3 features are 9 upazilas + 5 city thanas; this explains 9+5 but does not resolve official authority.",
                "Boundary remains blocked; do not publish as authoritative.",
            ],
        ),
    ]
    return {
        "schema_version": "1.0",
        "manifest_id": "mission-025-khulna-district-acquisition-plan",
        "created": "2026-12-20",
        "created_by": "backend/scripts/mission025_acquisition.py",
        "status": "planning_only_no_new_downloads_no_approvals",
        "scope": {
            "name": "Khulna District pilot and future Bangladesh expansion",
            "planning_bbox": PLANNING_BBOX,
            "planning_bbox_note": "Provisional planning envelope only; not an authoritative administrative boundary.",
            "boundary_status": "blocked",
            "district_scale_ready": False,
            "blocked_reasons": [
                "No real licence has been approved.",
                "Khulna administrative boundary (9+1 vs 9+5) is not resolved for publication.",
                "No district-scale dataset has been acquired or qualified.",
            ],
        },
        "expansion": {
            "current_scope": "single five-feature Khulna OSM pilot snapshot (unapproved)",
            "next_levels": ["Khulna District", "Khulna Division", "Bangladesh national"],
            "rules": [
                "Reuse this manifest shape per administrative level; never infer a boundary from a planning bbox.",
                "One manifest binds exact source bytes, licence evidence, subset definition, schema, CRS and storage estimate.",
                "Automatic acquisition stays denied until the licence is approved and the download/integrity record is complete.",
                "Duplicate detection covers source_id, dataset_slug+version_label, url+version and content SHA-256.",
            ],
            "do_not": [
                "Do not bulk-download large national datasets without a qualified subset and licence approval.",
                "Do not bypass registration, access controls, institutional approval or paid/request-only routes.",
                "Do not claim vertical/compound CRS support (V-02) or an unqualified boundary.",
            ],
        },
        "sources": sources,
    }


def main() -> int:
    quality = DOCS
    verification_path = quality / "mission-025-khulna-qualification.json"
    verification = (
        json.loads(verification_path.read_text(encoding="utf-8"))
        if verification_path.is_file()
        else None
    )
    manifest = build_manifest(verification)
    validation = validate_manifest(manifest)
    gates = {
        source["source_id"]: acquisition_allowed(source)
        for source in manifest["sources"]
    }
    validation["acquisition_gates"] = gates
    validation["generated_at"] = datetime.now(tz=UTC).isoformat()
    validation["python"] = platform.python_version()
    validation["note"] = (
        "No network request or download was made. All acquisition gates are denied by design."
    )
    manifest_path = quality / "mission-025-acquisition-manifest.json"
    validation_path = quality / "mission-025-acquisition-validation.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    validation_path.write_text(json.dumps(validation, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "valid": validation["valid"],
        "errors": validation["errors"],
        "warnings": len(validation["warnings"]),
        "duplicates": validation["duplicates"],
        "source_count": validation["source_count"],
        "all_acquisition_gates_denied": all(not gate["allowed"] for gate in gates.values()),
        "outputs": [str(manifest_path), str(validation_path)],
    }, indent=2))
    return 0 if validation["valid"] and not validation["duplicates"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
