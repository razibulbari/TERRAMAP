"""Verify the Mission 024 Khulna OSM water/park candidate without changing it.

Reads the original raw OSM API 0.6 XML snapshot and the original GeoJSON
candidate, recomputes checksums and geometry from the raw XML, and writes:

- docs/quality/mission-025-khulna-qualification.json
- docs/quality/mission-025-khulna-candidate.json (API payload ready for a
  curator to register; nothing is registered, approved or ingested by this
  script).

The script never calls the network and never writes to a database.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import tempfile
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pyproj import Geod
from shapely.geometry import Polygon
from shapely.validation import explain_validity

BACKEND = Path(__file__).resolve().parents[1]
DOCS = BACKEND.parent / "docs" / "quality"
REPO = BACKEND.parent

EXPECTED_CANDIDATE_SHA = "ce41a02a91af77b3f5d76b4e8acce21fcdb5ff8d571a6ee3f34b8b704df33d04"
EXPECTED_SNAPSHOT_SHA = "e7ef1f182c4ab6f38bd6b811f39b35814ac419b52b54cbd7542b510a385dd7c1"
EXPECTED_CANDIDATE_SIZE = 3395
EXPECTED_SNAPSHOT_SIZE = 7830995
SOURCE_ID = "PILOT-24-OSM-WATER-PARK"
PROVIDER = "OpenStreetMap contributors (OpenStreetMap API 0.6 map snapshot)"
DATASET_SLUG = "khulna-osm-water-parks-snapshot"
VERSION_LABEL = "snapshot-2026-12-19"
LICENCE_CODE = "ODbL-1.0"
OSM_LICENCE_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
OSM_COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"
ALLOWED_ACTIONS = ["internal_view", "internal_analysis"]
QUALIFICATION_EVIDENCE = "docs/quality/mission-025-khulna-qualification.json"


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _round_coord(value: float) -> float:
    return round(float(value), 7)


def _parse_xml(raw: bytes) -> dict[str, Any]:
    root = ET.fromstring(raw)
    if root.tag != "osm":
        raise ValueError("snapshot is not an OSM API 0.6 XML document")
    bounds_el = root.find("bounds")
    bounds = {key: float(value) for key, value in bounds_el.attrib.items()} if bounds_el is not None else {}
    nodes: dict[int, tuple[float, float]] = {}
    timestamps: list[str] = []
    for node in root.findall("node"):
        nodes[int(node.attrib["id"])] = (
            _round_coord(float(node.attrib["lon"])),
            _round_coord(float(node.attrib["lat"])),
        )
        if node.attrib.get("timestamp"):
            timestamps.append(node.attrib["timestamp"])
    ways: dict[int, dict[str, Any]] = {}
    for way in root.findall("way"):
        way_id = int(way.attrib["id"])
        refs = [int(nd.attrib["ref"]) for nd in way.findall("nd")]
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in way.findall("tag")}
        ways[way_id] = {
            "refs": refs,
            "tags": tags,
            "timestamp": way.attrib.get("timestamp"),
            "version": way.attrib.get("version"),
            "changeset": way.attrib.get("changeset"),
        }
        if way.attrib.get("timestamp"):
            timestamps.append(way.attrib["timestamp"])
    return {
        "root": {
            "version": root.attrib.get("version"),
            "generator": root.attrib.get("generator"),
            "copyright": root.attrib.get("copyright"),
            "attribution": root.attrib.get("attribution"),
            "license": root.attrib.get("license"),
        },
        "bounds": bounds,
        "nodes": nodes,
        "ways": ways,
        "node_count": len(nodes),
        "way_count": len(ways),
        "relation_count": len(root.findall("relation")),
        "element_timestamp_min": min(timestamps) if timestamps else None,
        "element_timestamp_max": max(timestamps) if timestamps else None,
    }


def _ring_from_way(way: dict[str, Any], nodes: dict[int, tuple[float, float]]) -> list[list[float]]:
    ring = []
    for ref in way["refs"]:
        if ref not in nodes:
            raise ValueError(f"way references missing node {ref}")
        lon, lat = nodes[ref]
        ring.append([lon, lat])
    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring


def verify(snapshot_path: Path, candidate_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    candidate_raw = candidate_path.read_bytes()
    snapshot_raw = snapshot_path.read_bytes()
    candidate_sha = _sha256(candidate_raw)
    snapshot_sha = _sha256(snapshot_raw)
    candidate = json.loads(candidate_raw.decode("utf-8"))
    xml_info = _parse_xml(snapshot_raw)
    metadata = candidate.get("metadata") or {}
    features = candidate.get("features") or []

    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: Any) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    check("candidate_size_matches_expected", len(candidate_raw) == EXPECTED_CANDIDATE_SIZE,
          {"actual": len(candidate_raw), "expected": EXPECTED_CANDIDATE_SIZE})
    check("candidate_sha256_matches_expected", candidate_sha == EXPECTED_CANDIDATE_SHA,
          {"actual": candidate_sha, "expected": EXPECTED_CANDIDATE_SHA})
    check("snapshot_size_matches_expected", len(snapshot_raw) == EXPECTED_SNAPSHOT_SIZE,
          {"actual": len(snapshot_raw), "expected": EXPECTED_SNAPSHOT_SIZE})
    check("snapshot_sha256_matches_expected", snapshot_sha == EXPECTED_SNAPSHOT_SHA,
          {"actual": snapshot_sha, "expected": EXPECTED_SNAPSHOT_SHA})
    check("metadata_snapshot_checksum_matches_raw",
          metadata.get("source_snapshot_sha256") == snapshot_sha,
          {"metadata": metadata.get("source_snapshot_sha256"), "actual": snapshot_sha})
    root_license = (xml_info["root"].get("license") or "").replace("http://", "https://").rstrip("/")
    check("root_osm_license_is_odbl",
          root_license == OSM_LICENCE_URL.rstrip("/"),
          xml_info["root"].get("license"))
    check("metadata_license_is_odbl", metadata.get("license_url") == OSM_LICENCE_URL,
          metadata.get("license_url"))
    check("metadata_attribution_present",
          metadata.get("attribution") == "© OpenStreetMap contributors",
          metadata.get("attribution"))
    check("metadata_synthetic_false", metadata.get("synthetic") is False, metadata.get("synthetic"))
    check("metadata_crs_epsg_4326", metadata.get("crs") == "EPSG:4326", metadata.get("crs"))
    check("metadata_observation_date_unknown", metadata.get("observation_date") is None,
          metadata.get("observation_date"))
    check("source_url_matches_snapshot_bounds",
          metadata.get("source_url") ==
          "https://api.openstreetmap.org/api/0.6/map?bbox=89.550,22.810,89.565,22.820"
          and abs(xml_info["bounds"].get("minlon", 0) - 89.550) < 1e-9
          and abs(xml_info["bounds"].get("minlat", 0) - 22.810) < 1e-9
          and abs(xml_info["bounds"].get("maxlon", 0) - 89.565) < 1e-9
          and abs(xml_info["bounds"].get("maxlat", 0) - 22.820) < 1e-9,
          {"source_url": metadata.get("source_url"), "bounds": xml_info["bounds"]})

    geod = Geod(ellps="WGS84")
    artifacts: list[dict[str, Any]] = []
    xs: list[float] = []
    ys: list[float] = []
    invalid = 0
    ids: list[str] = []
    recomputation_ok = True
    category_counts: dict[str, int] = {}
    for feature in features:
        fid = str(feature.get("id"))
        ids.append(fid)
        props = feature.get("properties") or {}
        group = props.get("feature_group")
        category_counts[str(group)] = category_counts.get(str(group), 0) + 1
        osm_type = props.get("osm_type")
        osm_id = props.get("osm_id")
        way = xml_info["ways"].get(int(osm_id)) if osm_type == "way" and osm_id is not None else None
        expected_ring = _ring_from_way(way, xml_info["nodes"]) if way else None
        ring = (((feature.get("geometry") or {}).get("coordinates") or [[]])[0])
        element_matches = bool(
            way
            and fid == f"way/{osm_id}"
            and expected_ring is not None
            and ring == expected_ring
            and props.get("source_snapshot_sha256") == snapshot_sha
            and props.get("geometry_valid") is True
        )
        tag_matches = bool(way) and (
            (group == "water" and way["tags"].get("natural") == "water")
            or (group == "park" and way["tags"].get("leisure") == "park")
        )
        if not (element_matches and tag_matches):
            recomputation_ok = False
        polygon = Polygon(ring) if ring else None
        valid = bool(polygon is not None and polygon.is_valid and not polygon.is_empty)
        if not valid:
            invalid += 1
        if polygon is not None and not polygon.is_empty:
            minx, miny, maxx, maxy = polygon.bounds
            xs.extend([minx, maxx])
            ys.extend([miny, maxy])
            lons = [point[0] for point in ring]
            lats = [point[1] for point in ring]
            area, perimeter = geod.polygon_area_perimeter(lons, lats)
            area = abs(float(area))
            artifacts.append({
                "feature_id": fid,
                "feature_group": group,
                "geometry_type": feature.get("geometry", {}).get("type"),
                "vertex_count": len(ring),
                "geometry_valid": valid,
                "validity_reason": "Valid Geometry" if valid else explain_validity(polygon),
                "bbox": [round(minx, 7), round(miny, 7), round(maxx, 7), round(maxy, 7)],
                "geodesic_area_m2": round(area, 4),
                "geodesic_perimeter_m": round(abs(float(perimeter)), 4),
                "osm_node_count": len(way["refs"]) if way else None,
                "osm_tags": {k: way["tags"][k] for k in sorted(way["tags"])} if way else None,
                "osm_element_timestamp": way.get("timestamp") if way else None,
                "matches_raw_osm_nodes_and_tags": element_matches and tag_matches,
                "name": props.get("tags", {}).get("name") if isinstance(props.get("tags"), dict) else None,
            })
    check("feature_count_is_five", len(features) == 5, len(features))
    check("category_counts_three_water_two_park",
          category_counts == {"water": 3, "park": 2}, category_counts)
    check("every_feature_recomputed_from_raw_xml", recomputation_ok,
          {"feature_ids": ids})
    check("all_geometries_valid", invalid == 0 and len(features) == 5, {"invalid": invalid})
    check("all_geometry_is_polygon",
          all((feature.get("geometry") or {}).get("type") == "Polygon" for feature in features),
          sorted({(feature.get("geometry") or {}).get("type") for feature in features}))
    check("all_feature_ids_present", all(bool(item) for item in ids), ids)
    bbox = [min(xs), min(ys), max(xs), max(ys)] if xs and ys else None
    check("feature_bbox_within_snapshot_bounds",
          bool(bbox and bbox[0] >= xml_info["bounds"]["minlon"] and bbox[2] <= xml_info["bounds"]["maxlon"]
               and bbox[1] >= xml_info["bounds"]["minlat"] and bbox[3] <= xml_info["bounds"]["maxlat"]),
          {"feature_bbox": bbox, "snapshot_bounds": xml_info["bounds"]})
    check("coordinate_order_longitude_latitude",
          bool(bbox and 89.5 < bbox[0] < 89.6 and 22.8 < bbox[1] < 22.9),
          {"bbox": bbox})
    check("metadata_selection_rule_present",
          isinstance(metadata.get("selection"), str) and "natural=water" in metadata["selection"]
          and "leisure=park" in metadata["selection"], metadata.get("selection"))

    # Acquisition timestamp is genuinely missing: the XML has no root timestamp
    # or HTTP Date header retained, and file mtime is not acquisition evidence.
    # It is an advisory metadata gap, not a silent technical pass.
    acquisition_timestamp = metadata.get("acquisition_timestamp")
    advisories = [
        {
            "name": "acquisition_timestamp_present",
            "passed": isinstance(acquisition_timestamp, str) and bool(acquisition_timestamp),
            "detail": {"acquisition_timestamp": acquisition_timestamp,
                       "access_date": metadata.get("access_date")},
        }
    ]
    deficiencies = [
        {
            "id": "K25-D1",
            "deficiency": "Original acquisition timestamp is not recorded in the package or raw XML.",
            "detail": "The metadata records an access date (2026-12-19) but no acquisition time or HTTP Date header. File mtime is not used as evidence.",
            "impact": "Retrieval is reproducible by source URL and raw snapshot checksum, but the exact retrieval instant is unknown; observation date remains unknown.",
            "resolution": "A curator may accept the checksum-bound snapshot with documented unknown acquisition time, or request re-extraction with a recorded timestamp.",
        },
        {
            "id": "K25-D2",
            "deficiency": "OpenStreetMap elements carry no survey observation date.",
            "detail": "OSM element timestamps record edits, not ground observation. metadata.observation_date is null and observation_precision is unknown.",
            "impact": "The package is a single snapshot, not a time series; no temporal change analysis is valid.",
            "resolution": "Keep temporal analysis disabled for this pilot; do not treat access date or changeset dates as observation dates.",
        },
        {
            "id": "K25-D3",
            "deficiency": "Licence review is pending a human curator.",
            "detail": "ODbL-1.0 is unreviewed and all five licence permissions are false.",
            "impact": "Real ingestion, analysis and publication remain denied by governance.",
            "resolution": "Curator reviews docs/quality/mission-025-odbl-licence-review.md, records structured evidence, decides the licence and permissions explicitly.",
        },
    ]
    qualifications = {
        "artifact_kind": "OSM-derived vector extract (GeoJSON FeatureCollection of 5 closed OSM ways)",
        "legal_artifact_classification": (
            "A derived extract of the OpenStreetMap database. It is not a standalone "
            "third-party layer: OSM attribution and ODbL obligations (including "
            "share-alike for adapted databases / derived databases) require a human "
            "curator decision before public use or redistribution. Internal storage "
            "and internal processing do not by themselves publish the database."
        ),
        "source_attribution": "© OpenStreetMap contributors",
        "acquisition_method_evidence": (
            "OpenStreetMap API 0.6 map call for the recorded bbox, processed by the "
            "committed Mission 024 extraction script backend/scripts/mission024_khulna_pilot.py; "
            "every candidate feature was recomputed from the raw XML in this verification."
        ),
        "reproducibility": "Exact raw snapshot SHA-256 and candidate SHA-256 are recorded; extraction selection rule is recorded. A rerun against the API would return a newer snapshot, not these exact bytes.",
        "geographic_extent_bbox_wgs84": bbox,
        "crs": "EPSG:4326 (GeoJSON coordinate order longitude, latitude; axis order lon,lat)",
        "feature_ids": ids,
        "category_counts": category_counts,
        "artifact_metrics": artifacts,
        "missing_metadata": ["acquisition_timestamp", "observation_date", "feature_survey_dates"],
        "deficiencies": deficiencies,
        "single_snapshot_not_time_series": True,
        "real_world_significance": "Five features are a technical pilot only and are not a representative sample of Khulna District.",
    }
    passed = sum(1 for item in checks if item["passed"])
    failed = [item["name"] for item in checks if not item["passed"]]
    verification = {
        "mission": "025",
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "generated_by": "backend/scripts/mission025_khulna_verify.py",
        "python": platform.python_version(),
        "status": "technically_qualified_pending_curator_approval" if not failed else "failed_checks",
        "governance": {
            "curator_approval_granted": False,
            "licence_review_approved": False,
            "real_candidate_registered_in_db": False,
            "real_ingestion_executed": False,
            "real_analysis_executed": False,
            "publication_approved": False,
            "note": "Preparation and verification only. No curator approval, permission, registration or ingestion was created by this script.",
        },
        "artifact_integrity": {
            "candidate_filename": candidate_path.name,
            "candidate_size_bytes": len(candidate_raw),
            "candidate_sha256": candidate_sha,
            "snapshot_size_bytes": len(snapshot_raw),
            "snapshot_sha256": snapshot_sha,
            "snapshot_element_counts": {
                "nodes": xml_info["node_count"],
                "ways": xml_info["way_count"],
                "relations": xml_info["relation_count"],
            },
            "snapshot_element_timestamp_min": xml_info["element_timestamp_min"],
            "snapshot_element_timestamp_max": xml_info["element_timestamp_max"],
            "snapshot_bounds": xml_info["bounds"],
            "osm_root_license_url": xml_info["root"].get("license"),
            "osm_root_attribution_url": xml_info["root"].get("attribution"),
            "candidate_metadata": metadata,
            "metadata_note": "Element timestamps are edit timestamps, not observation dates.",
        },
        "qualification": qualifications,
        "checks": checks,
        "checks_passed": passed,
        "checks_total": len(checks),
        "failed_checks": failed,
        "advisory_checks": advisories,
        "preserved_original_package": True,
    }
    candidate_payload = {
        "source_id": SOURCE_ID,
        "provider": PROVIDER,
        "dataset_slug": DATASET_SLUG,
        "version_label": VERSION_LABEL,
        "licence_code": LICENCE_CODE,
        "expected_sha256": candidate_sha,
        "file_size_bytes": len(candidate_raw),
        "source_url": metadata.get("source_url"),
        "observation_start": None,
        "observation_end": None,
        "observation_precision": "unknown",
        "bbox_west": bbox[0] if bbox else 0,
        "bbox_south": bbox[1] if bbox else 0,
        "bbox_east": bbox[2] if bbox else 0,
        "bbox_north": bbox[3] if bbox else 0,
        "allowed_actions": ALLOWED_ACTIONS,
        "qualification_evidence": QUALIFICATION_EVIDENCE,
        "evidence": {
            "artifact": {
                "sha256": candidate_sha,
                "size_bytes": len(candidate_raw),
                "feature_count": len(features),
                "geometry_valid": invalid == 0,
                "invalid_geometry_count": invalid,
                "crs": metadata.get("crs"),
                "bbox": bbox,
                "attribution": metadata.get("attribution"),
                "feature_ids": ids,
                "category_counts": category_counts,
            },
            "source": {
                "snapshot_sha256": snapshot_sha,
                "source_url": metadata.get("source_url"),
                "acquisition_method": qualifications["acquisition_method_evidence"],
                "acquisition_timestamp": acquisition_timestamp,
                "access_date": metadata.get("access_date"),
            },
            "legal_review_status": "pending_human_curator",
            "artifact_kind": qualifications["artifact_kind"],
            "deficiencies": [item["id"] for item in deficiencies],
        },
    }
    return verification, candidate_payload


def _candidate_preflight(candidate_payload: dict[str, Any]) -> dict[str, Any]:
    """Run the API's pure technical check function without touching a database."""
    import sys

    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    from pydantic import ValidationError

    from app.modules.temporal.schemas import PilotCandidateCreateIn
    from app.modules.temporal.service import _candidate_checks

    try:
        payload = PilotCandidateCreateIn(**candidate_payload)
    except ValidationError as error:
        return {"api_payload_valid": False, "error": str(error), "technical_status": "failed"}
    _evidence, status = _candidate_checks(payload)
    return {
        "api_payload_valid": True,
        "technical_status": status,
        "note": "Computed in memory with the API's candidate check; no database row was created.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_tmp = Path(tempfile.gettempdir())
    parser.add_argument("--snapshot", type=Path, default=default_tmp / "osm_small.xml")
    parser.add_argument("--candidate", type=Path,
                        default=default_tmp / "terramap-m024-khulna-osm-water-parks.geojson")
    parser.add_argument("--out-dir", type=Path, default=DOCS)
    args = parser.parse_args()
    if not args.snapshot.is_file():
        raise SystemExit(f"raw OSM snapshot not found: {args.snapshot}")
    if not args.candidate.is_file():
        raise SystemExit(f"candidate GeoJSON not found: {args.candidate}")
    verification, candidate_payload = verify(args.snapshot, args.candidate)
    preflight = _candidate_preflight(candidate_payload)
    verification["candidate_api_preflight"] = preflight
    verification["readiness"] = {
        "technical_qualification": verification["status"],
        "ready_for_curator_registration": bool(preflight.get("technical_status") == "qualified"),
        "ready_for_human_licence_review": True,
        "ready_for_admission_request_after_registration": bool(
            preflight.get("technical_status") == "qualified"
        ),
        "blocked_reasons": [
            "No human curator has reviewed ODbL-1.0 (unreviewed, all permissions false).",
            "No candidate has been registered and no admission has been requested or approved.",
            "Real ingestion, real analysis and publication remain blocked.",
        ],
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    verification_path = args.out_dir / "mission-025-khulna-qualification.json"
    candidate_path = args.out_dir / "mission-025-khulna-candidate.json"
    verification_path.write_text(json.dumps(verification, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    candidate_path.write_text(json.dumps(candidate_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": verification["status"],
        "candidate_sha256": verification["artifact_integrity"]["candidate_sha256"],
        "snapshot_sha256": verification["artifact_integrity"]["snapshot_sha256"],
        "checks_passed": verification["checks_passed"],
        "checks_total": verification["checks_total"],
        "failed_checks": verification["failed_checks"],
        "preflight": preflight,
        "outputs": [str(verification_path), str(candidate_path)],
    }, indent=2))
    return 0 if not verification["failed_checks"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
