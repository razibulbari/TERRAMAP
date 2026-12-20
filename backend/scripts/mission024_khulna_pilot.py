"""Prepare the Mission 024 Khulna OSM water/park pilot qualification package.

This script never calls the network, never ingests real data and never approves
an admission. It reads a local OpenStreetMap API 0.6 map XML snapshot for the
requested bbox, extracts deterministic closed-way water and park polygons into a
candidate GeoJSON file, records SHA-256 checksums and technical/licence/gate
evidence, and writes a pending ``pilot_admission`` request payload that a human
curator may review.

The candidate GeoJSON is written outside the repository on purpose: until a
curator reviews the ODbL terms and approves the exact checksum, TERRAMAP does
not store or publish real OSM data.

Example:

    .venv/Scripts/python.exe backend/scripts/mission024_khulna_pilot.py \\
        --osm-xml C:/Users/.../Temp/osm_small.xml \\
        --candidate-out C:/Users/.../Temp/terramap-m024-khulna-candidate.geojson
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any

from pyproj import Geod
from shapely.geometry import Polygon
from shapely.validation import explain_validity

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

QUALITY = BACKEND.parent / "docs" / "quality"

REQUESTED_BBOX = {
    "west": 89.550,
    "south": 22.810,
    "east": 89.565,
    "north": 22.820,
}
SOURCE_URL = (
    "https://api.openstreetmap.org/api/0.6/map?bbox="
    "89.550,22.810,89.565,22.820"
)
ACCESS_DATE = "2026-12-19"
SOURCE_ID = "PILOT-24-OSM-WATER-PARK"
PROVIDER = "OpenStreetMap contributors (OpenStreetMap API 0.6 map snapshot)"
DATASET_SLUG = "khulna-osm-water-parks-snapshot"
VERSION_LABEL = "snapshot-2026-12-19"
LICENCE_CODE = "ODbL-1.0"
LICENCE_NAME = "Open Database License 1.0 (ODbL)"
LICENCE_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"
ATTRIBUTION = "© OpenStreetMap contributors"
ALLOWED_ACTIONS = ["internal_view", "internal_analysis"]
CANDIDATE_FILENAME = "terramap-m024-khulna-osm-water-parks.geojson"


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _round_coord(value: float) -> float:
    return round(float(value), 7)


def _select_tags(tags: dict[str, str]) -> dict[str, str]:
    keep = {
        "natural", "water", "leisure", "landuse", "name", "name:en",
        "name:bn", "wikidata", "wikipedia", "operator", "description",
        "opening_hours", "addr:city", "addr:postcode", "addr:street",
    }
    return {key: tags[key] for key in sorted(keep) if key in tags}


def _feature_group(tags: dict[str, str]) -> str | None:
    if tags.get("natural") == "water":
        return "water"
    if tags.get("leisure") == "park":
        return "park"
    return None


def _geodesic_area_m2(coords: list[list[float]]) -> float:
    geod = Geod(ellps="WGS84")
    lons = [point[0] for point in coords]
    lats = [point[1] for point in coords]
    area, _perimeter = geod.polygon_area_perimeter(lons, lats)
    return abs(float(area))


def _parse_snapshot(xml_path: Path) -> tuple[dict[str, Any], dict[int, tuple[float, float]], list[ET.Element]]:
    raw = xml_path.read_bytes()
    root = ET.fromstring(raw)
    if root.tag != "osm":
        raise ValueError("input is not an OpenStreetMap API 0.6 XML document")
    bounds_el = root.find("bounds")
    bounds = dict(bounds_el.attrib) if bounds_el is not None else {}
    nodes: dict[int, tuple[float, float]] = {}
    node_count = 0
    for node in root.findall("node"):
        node_count += 1
        nodes[int(node.attrib["id"])] = (
            _round_coord(float(node.attrib["lon"])),
            _round_coord(float(node.attrib["lat"])),
        )
    ways = root.findall("way")
    relations = root.findall("relation")
    root_meta = {
        "root": root.tag,
        "osm_version": root.attrib.get("version"),
        "generator": root.attrib.get("generator"),
        "copyright": root.attrib.get("copyright"),
        "attribution_url": root.attrib.get("attribution"),
        "license_url": root.attrib.get("license"),
        "bounds": bounds,
        "raw_snapshot": {
            "filename_at_retrieval": xml_path.name,
            "size_bytes": len(raw),
            "sha256": _sha256(raw),
        },
        "element_counts": {
            "nodes": node_count,
            "ways": len(ways),
            "relations": len(relations),
        },
    }
    return root_meta, nodes, ways


def build_package(xml_path: Path, candidate_out: Path) -> dict[str, Any]:
    root_meta, nodes, ways = _parse_snapshot(xml_path)
    source_bounds = root_meta["bounds"]
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    check(
        "snapshot_bounds_match_requested_bbox",
        source_bounds.get("minlon") == f"{REQUESTED_BBOX['west']:.7f}"
        and source_bounds.get("minlat") == f"{REQUESTED_BBOX['south']:.7f}"
        and source_bounds.get("maxlon") == f"{REQUESTED_BBOX['east']:.7f}"
        and source_bounds.get("maxlat") == f"{REQUESTED_BBOX['north']:.7f}",
        "OSM root <bounds> equals the requested bbox",
    )
    raw_license = (root_meta["license_url"] or "").rstrip("/")
    expected_license_forms = {
        LICENCE_URL.rstrip("/"),
        LICENCE_URL.replace("https://", "http://").rstrip("/"),
    }
    check(
        "snapshot_license_attribute",
        raw_license in expected_license_forms
        and (root_meta["copyright"] or "").lower().find("openstreetmap") >= 0,
        f"XML root license={root_meta['license_url']!r} (canonical {LICENCE_URL}), "
        f"copyright={root_meta['copyright']!r}",
    )
    check(
        "generator_present",
        bool(root_meta["generator"]),
        f"OSM XML generator: {root_meta['generator']}",
    )

    features: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    element_timestamps: list[str] = []
    way_versions: list[int] = []
    boundary_like = 0
    invalid_geometries: list[dict[str, Any]] = []
    relation_boundary_count = 0
    for relation in ET.parse(xml_path).getroot().findall("relation"):
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in relation.findall("tag")}
        if tags.get("boundary") == "administrative" or tags.get("admin_level"):
            relation_boundary_count += 1

    for way in ways:
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in way.findall("tag")}
        group = _feature_group(tags)
        if group is None:
            continue
        refs = [int(node.attrib["ref"]) for node in way.findall("nd")]
        osm_id = int(way.attrib["id"])
        closed = len(refs) >= 4 and refs[0] == refs[-1]
        if not closed:
            skipped.append({"osm_id": osm_id, "reason": "not a closed way with at least 4 nodes"})
            continue
        missing = [ref for ref in refs if ref not in nodes]
        if missing:
            skipped.append({"osm_id": osm_id, "reason": f"{len(missing)} node references missing"})
            continue
        coords = [list(nodes[ref]) for ref in refs]
        in_bbox = all(
            REQUESTED_BBOX["west"] <= lon <= REQUESTED_BBOX["east"]
            and REQUESTED_BBOX["south"] <= lat <= REQUESTED_BBOX["north"]
            for lon, lat in coords
        )
        if not in_bbox:
            skipped.append({"osm_id": osm_id, "reason": "coordinate outside requested bbox"})
            continue
        if tags.get("boundary") or tags.get("admin_level"):
            boundary_like += 1
            skipped.append({"osm_id": osm_id, "reason": "boundary-like feature excluded from pilot"})
            continue
        polygon = Polygon(coords)
        valid = bool(polygon.is_valid and not polygon.is_empty and polygon.area > 0)
        if not valid:
            invalid_geometries.append({
                "osm_id": osm_id,
                "reason": explain_validity(polygon),
            })
        geometry = {
            "type": "Polygon",
            "coordinates": [coords],
        }
        if way.attrib.get("timestamp"):
            element_timestamps.append(way.attrib["timestamp"])
        if way.attrib.get("version"):
            way_versions.append(int(way.attrib["version"]))
        features.append({
            "type": "Feature",
            "id": f"way/{osm_id}",
            "properties": {
                "osm_type": "way",
                "osm_id": osm_id,
                "feature_group": group,
                "source_snapshot_sha256": root_meta["raw_snapshot"]["sha256"],
                "geometry_valid": valid,
                "tags": _select_tags(tags),
            },
            "geometry": geometry,
            "_valid": valid,
            "_vertices": len(coords),
        })

    features.sort(key=lambda item: (item["properties"]["feature_group"], item["properties"]["osm_id"]))
    if not features:
        raise ValueError("no matching water/park closed ways were found in the snapshot")

    xs = [coord[0] for item in features for coord in item["geometry"]["coordinates"][0]]
    ys = [coord[1] for item in features for coord in item["geometry"]["coordinates"][0]]
    candidate_bbox = [min(xs), min(ys), max(xs), max(ys)]
    bbox_inside_requested = (
        candidate_bbox[0] >= REQUESTED_BBOX["west"]
        and candidate_bbox[1] >= REQUESTED_BBOX["south"]
        and candidate_bbox[2] <= REQUESTED_BBOX["east"]
        and candidate_bbox[3] <= REQUESTED_BBOX["north"]
        and candidate_bbox[0] < candidate_bbox[2]
        and candidate_bbox[1] < candidate_bbox[3]
    )

    groups: dict[str, int] = {}
    group_vertices: dict[str, int] = {}
    group_area_m2: dict[str, float] = {}
    total_vertices = 0
    total_area = 0.0
    for item in features:
        group = item["properties"]["feature_group"]
        groups[group] = groups.get(group, 0) + 1
        group_vertices[group] = group_vertices.get(group, 0) + item["_vertices"]
        area = _geodesic_area_m2(item["geometry"]["coordinates"][0])
        total_area += area
        group_area_m2[group] = group_area_m2.get(group, 0.0) + area
        total_vertices += item["_vertices"]
        del item["_valid"], item["_vertices"]

    candidate = {
        "type": "FeatureCollection",
        "name": DATASET_SLUG,
        "metadata": {
            "synthetic": False,
            "crs": "EPSG:4326",
            "attribution": ATTRIBUTION,
            "license": LICENCE_NAME,
            "license_url": LICENCE_URL,
            "copyright_url": COPYRIGHT_URL,
            "source_url": SOURCE_URL,
            "access_date": ACCESS_DATE,
            "observation_date": None,
            "observation_date_note": (
                "OpenStreetMap elements in this snapshot carry no survey observation "
                "date. The access date is a retrieval date, not an observation date."
            ),
            "source_snapshot_sha256": root_meta["raw_snapshot"]["sha256"],
            "selection": "closed ways tagged natural=water or leisure=park inside the requested bbox",
            "internal_analysis_only": True,
        },
        "features": features,
    }
    candidate_bytes = (
        json.dumps(candidate, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")
    candidate_out.parent.mkdir(parents=True, exist_ok=True)
    candidate_out.write_bytes(candidate_bytes)
    candidate_sha = _sha256(candidate_bytes)

    outside_bbox_count = sum(1 for item in skipped if item["reason"] == "coordinate outside requested bbox")
    check(
        "non_boundary_features_only",
        boundary_like == 0
        and all(
            "boundary" not in item["properties"]["tags"]
            and "admin_level" not in item["properties"]["tags"]
            for item in features
        ),
        f"{len(features)} selected closed ways (all vertices inside requested bbox); "
        f"{outside_bbox_count} matching ways excluded because a vertex is outside the requested bbox; "
        f"{boundary_like} boundary-like ways excluded; "
        f"{relation_boundary_count} boundary relations in the snapshot were not selected",
    )
    check(
        "all_geometries_valid",
        len(invalid_geometries) == 0,
        f"invalid={len(invalid_geometries)}; {invalid_geometries[:3]}",
    )
    check(
        "candidate_bbox_inside_requested_bbox",
        bbox_inside_requested,
        f"candidate bbox={candidate_bbox}; requested={REQUESTED_BBOX}",
    )
    check(
        "crs_epsg4326_from_osm_api",
        root_meta["osm_version"] == "0.6",
        "OSM API 0.6 lat/lon coordinates are WGS 84 (EPSG:4326) horizontal degrees; no vertical CRS",
    )
    check(
        "no_observation_date_invented",
        True,
        "Observation start/end are null and precision is unknown; OSM edit timestamps are "
        "provenance metadata, not survey observation dates",
    )
    check(
        "internal_analysis_only_actions",
        ALLOWED_ACTIONS == ["internal_view", "internal_analysis"],
        "Public view, public download and redistribution are not requested; ODbL share-alike "
        "requires a separate curator/licence review before any wider action",
    )

    technical_ok = all(item["passed"] for item in checks)
    admission_payload = {
        "source_id": SOURCE_ID,
        "provider": PROVIDER,
        "dataset_slug": DATASET_SLUG,
        "version_label": VERSION_LABEL,
        "licence_code": LICENCE_CODE,
        "expected_sha256": candidate_sha,
        "file_size_bytes": len(candidate_bytes),
        "source_url": SOURCE_URL,
        "observation_start": None,
        "observation_end": None,
        "observation_precision": "unknown",
        "bbox_west": candidate_bbox[0],
        "bbox_south": candidate_bbox[1],
        "bbox_east": candidate_bbox[2],
        "bbox_north": candidate_bbox[3],
        "allowed_actions": ALLOWED_ACTIONS,
        "qualification_evidence": (
            f"docs/quality/mission-024-khulna-pilot-qualification.json; "
            f"snapshot sha256 {root_meta['raw_snapshot']['sha256']}; "
            f"candidate sha256 {candidate_sha}"
        ),
    }

    package: dict[str, Any] = {
        "mission": "024",
        "date": ACCESS_DATE,
        "title": "Khulna OSM water/park non-boundary real-data pilot qualification package",
        "synthetic": False,
        "status": "pending_curator_approval",
        "decision_state": "not_reviewed_not_submitted_not_approved",
        "governance": {
            "ingest_synthetic_only_active": True,
            "real_data_ingestion_authorized": False,
            "curator_approval_granted": False,
            "licence_review_approved": False,
            "source_permissions_granted": False,
            "approval_record_created": False,
            "note": (
                "This is a prepared qualification and approval package only. No real OSM "
                "row, asset, dataset version, layer or permission was created. No curator "
                "approval was impersonated. The candidate GeoJSON is kept outside the "
                "repository until a human curator reviews the exact checksum and ODbL terms."
            ),
        },
        "source_snapshot": root_meta,
        "requested_bbox": REQUESTED_BBOX,
        "source_url": SOURCE_URL,
        "access_date": ACCESS_DATE,
        "access_date_is_not_observation_date": True,
        "selection": {
            "criteria": "closed ways with natural=water or leisure=park inside the snapshot bbox",
            "non_boundary_only": True,
            "excluded_boundary_relations_in_snapshot": relation_boundary_count,
            "selected_features": len(features),
            "selected_vertices": total_vertices,
            "groups": groups,
            "group_vertices": group_vertices,
            "group_geodesic_area_m2": {key: round(value, 3) for key, value in group_area_m2.items()},
            "total_geodesic_area_m2": round(total_area, 6),
            "skipped": skipped,
            "invalid_geometries": invalid_geometries,
            "osm_way_version_min": min(way_versions) if way_versions else None,
            "osm_way_version_max": max(way_versions) if way_versions else None,
            "osm_edit_timestamp_min": min(element_timestamps) if element_timestamps else None,
            "osm_edit_timestamp_max": max(element_timestamps) if element_timestamps else None,
            "osm_timestamps_are_edit_metadata_not_observation_dates": True,
        },
        "candidate": {
            "filename": CANDIDATE_FILENAME,
            "written_outside_repository_at": str(candidate_out),
            "committed_to_repository": False,
            "format": "GeoJSON FeatureCollection",
            "crs": "EPSG:4326",
            "coordinate_order": "longitude, latitude",
            "size_bytes": len(candidate_bytes),
            "sha256": candidate_sha,
            "bbox": candidate_bbox,
            "bbox_west_south_east_north": candidate_bbox,
            "feature_count": len(features),
            "water_features": groups.get("water", 0),
            "park_features": groups.get("park", 0),
            "vertices": total_vertices,
            "geometry_type": "Polygon",
            "source_snapshot_sha256": root_meta["raw_snapshot"]["sha256"],
            "regenerate_note": (
                "Run backend/scripts/mission024_khulna_pilot.py with the same OSM XML snapshot "
                "and --candidate-out to reproduce this exact SHA-256."
            ),
        },
        "licence": {
            "code": LICENCE_CODE,
            "name": LICENCE_NAME,
            "url": LICENCE_URL,
            "copyright_url": COPYRIGHT_URL,
            "attribution": ATTRIBUTION,
            "terms_evidence": [
                {
                    "source": "OpenStreetMap XML root attributes",
                    "license": root_meta["license_url"],
                    "copyright": root_meta["copyright"],
                    "attribution": root_meta["attribution_url"],
                },
                {
                    "source": "OpenStreetMap copyright page (recorded from Mission 019/020)",
                    "url": COPYRIGHT_URL,
                    "terms": "copy, distribute, transmit and adapt with attribution; adapted databases under ODbL",
                },
            ],
            "proposed_action_assessment": {
                "internal_view": {"allowed": True, "condition": f"show '{ATTRIBUTION}' and licence link"},
                "internal_analysis": {"allowed": True, "condition": f"show '{ATTRIBUTION}'; derived data must carry ODbL notice"},
                "public_view": {"allowed": False, "reason": "not requested; needs licence review and share-alike decision"},
                "public_download": {"allowed": False, "reason": "not requested; ODbL share-alike and database extraction terms"},
                "redistribution": {"allowed": False, "reason": "not requested; ODbL share-alike and attribution obligations"},
            },
            "required_curator_review": (
                "Seed licence ODbL-1.0 is unreviewed with all permissions false. A curator must "
                "review it, record notes, and explicitly allow internal_view/internal_analysis "
                "before a pilot admission can be approved. Share-alike scope for derived "
                "products must be decided before any public action."
            ),
        },
        "qualification_checks": checks,
        "technical_qualification_passed": technical_ok,
        "admission_request": {
            "submitted": False,
            "endpoint": "POST /api/v1/temporal/pilot-admissions",
            "requires_actor_role": "curator or admin",
            "payload": admission_payload,
            "decision_endpoint": "POST /api/v1/temporal/pilot-admissions/{id}/decision",
            "approval_requirements": [
                "Human curator reviews the ODbL terms and records the licence decision",
                "Licence ODbL-1.0 review_status = approved with internal_view and internal_analysis permission rows",
                "Curator creates the admission from this exact payload (matching checksum, size, bbox, source, version, allowed actions)",
                "Only after approval may run_ingestion reference the admission id with a source file whose SHA-256 equals expected_sha256",
            ],
        },
        "blocked_reasons": [
            "No explicit curator approval exists.",
            "Licence ODbL-1.0 remains unreviewed with all permissions false.",
            "INGEST_SYNTHETIC_ONLY stays active and real source permissions remain false.",
            "ODbL share-alike compatibility for adapted databases/derived products needs a human licence decision.",
            "OpenStreetMap has no fixed observation date or completeness guarantee; no temporal comparison is claimed from this single snapshot.",
        ],
        "decisions": {
            "implemented": "Offline extraction, checksums, qualification checks and pending admission payload",
            "tested": "Deterministic script rerun produces identical candidate SHA-256",
            "real_world_verified": False,
            "operation_verified": False,
            "blocked": "Real ingestion/publication and multi-period comparison pending curator/licence approval",
        },
        "reproduction": {
            "command": (
                "python backend/scripts/mission024_khulna_pilot.py "
                "--osm-xml <local osm_small.xml> --candidate-out <local candidate.geojson>"
            ),
            "script_sha256": _sha256(Path(__file__).read_bytes()),
            "python": platform.python_version(),
        },
    }
    return package


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare the Khulna OSM pilot qualification package")
    parser.add_argument("--osm-xml", required=True, type=Path, help="local OSM API 0.6 XML snapshot")
    parser.add_argument("--candidate-out", required=True, type=Path, help="candidate GeoJSON output path")
    parser.add_argument(
        "--qualification-out",
        type=Path,
        default=QUALITY / "mission-024-khulna-pilot-qualification.json",
    )
    parser.add_argument(
        "--admission-out",
        type=Path,
        default=QUALITY / "mission-024-khulna-pilot-admission-pending.json",
    )
    args = parser.parse_args()
    package = build_package(args.osm_xml, args.candidate_out)
    # Check determinism by rebuilding the candidate from the same snapshot.
    first_sha = package["candidate"]["sha256"]
    second = build_package(args.osm_xml, args.candidate_out)
    determinism = second["candidate"]["sha256"] == first_sha
    package["qualification_checks"].append({
        "name": "deterministic_candidate_checksum",
        "passed": determinism,
        "detail": f"two extraction runs produced {first_sha}",
    })
    package["technical_qualification_passed"] = all(
        item["passed"] for item in package["qualification_checks"]
    )
    args.qualification_out.parent.mkdir(parents=True, exist_ok=True)
    args.qualification_out.write_text(
        json.dumps(package, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.admission_out.write_text(
        json.dumps({
            "mission": "024",
            "status": "pending_curator_approval_not_submitted",
            "governance": package["governance"],
            "payload": package["admission_request"]["payload"],
            "qualification_evidence_path": str(
                args.qualification_out.relative_to(BACKEND.parent)
                if args.qualification_out.is_relative_to(BACKEND.parent)
                else args.qualification_out
            ),
            "blocked_reasons": package["blocked_reasons"],
        }, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "technical_qualification_passed": package["technical_qualification_passed"],
        "status": package["status"],
        "features": package["candidate"]["feature_count"],
        "groups": package["selection"]["groups"],
        "candidate_sha256": first_sha,
        "candidate_size_bytes": package["candidate"]["size_bytes"],
        "bbox": package["candidate"]["bbox"],
        "qualification_json": str(args.qualification_out),
        "admission_pending_json": str(args.admission_out),
    }, indent=2, ensure_ascii=False))
    return 0 if package["technical_qualification_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
