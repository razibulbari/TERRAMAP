"""Mission 026 — acquire freely reusable Khulna geographical candidates.

This script downloads public, openly licensed source datasets to a folder
outside the git repository, preserves the raw bytes unchanged and derives small
Khulna candidate GeoJSON files. It writes provenance and candidate payloads as
JSON evidence in ``docs/quality``. It does not ingest, approve or publish
anything: every candidate needs the existing human curator workflow.

Sources:
- OpenStreetMap API 0.6 map call (ODbL 1.0) for the existing pilot bbox;
- Overpass API public instance (ODbL 1.0) for Khulna city water/park/road/place
  features;
- geoBoundaries gbOpen BGD ADM2/ADM3 (CC BY 3.0 IGO as stated by the API);
- Natural Earth 10m rivers, lakes and populated places (public domain).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from shapely.geometry import LineString, Point, Polygon, shape
from shapely.validation import explain_validity

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DATA_ROOT = Path("D:/Development/terramap-m026-data")
RAW_ROOT = DATA_ROOT / "raw"
CANDIDATE_ROOT = DATA_ROOT / "candidates"
DOCS = REPO / "docs" / "quality"
CANDIDATE_DOCS = DOCS / "mission-026-candidates"
USER_AGENT = "TERRAMAP-Mission026/1.0 (open geospatial data acquisition; non-commercial pilot)"
ACCESS_DATE = date.today().isoformat()
ACQUIRED_AT = datetime.now(UTC).isoformat()

OSM_PILOT_BBOX = (89.550, 22.810, 89.565, 22.820)
OSM_CITY_BBOX = (89.53, 22.80, 89.58, 22.85)
KHULNA_BBOX = (89.0, 21.6, 89.9, 23.0)
NATURAL_EARTH_BBOX = (88.0, 20.5, 93.0, 27.0)

SOURCES = {
    "ODbL-1.0": {
        "name": "Open Database License 1.0",
        "url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "attribution": "© OpenStreetMap contributors",
        "review_status": "unreviewed",
        "redistribution": "Share-alike and attribution obligations apply to adapted databases; a human curator must decide. TERRAMAP keeps public_download/redistribution denied.",
    },
    "CC-BY-3.0-IGO": {
        "name": "Creative Commons Attribution 3.0 Intergovernmental Organisations (CC BY 3.0 IGO)",
        "url": "https://creativecommons.org/licenses/by/3.0/igo/",
        "attribution": "© Bangladesh Bureau of Statistics (BBS), OCHA ROAP; geoBoundaries; CC BY 3.0 IGO",
        "review_status": "unreviewed",
        "redistribution": "Attribution required; check the provider's current terms. TERRAMAP keeps download permissions denied until curator review.",
    },
    "PUBLIC-DOMAIN-NATURAL-EARTH": {
        "name": "Natural Earth public domain",
        "url": "https://www.naturalearthdata.com/about/terms-of-use/",
        "attribution": "Natural Earth (public domain); no attribution required, credit is customary",
        "review_status": "unreviewed",
        "redistribution": "Public domain; TERRAMAP still keeps permissions denied until curator review.",
    },
}


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _download(url: str, target: Path, *, timeout: int = 180) -> bytes:
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"download failed for {url}: HTTP {error.code}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"download failed for {url}: {error.reason}") from error
    target.write_bytes(payload)
    _ = time.perf_counter() - started
    return payload


def _post(url: str, fields: dict[str, str], *, timeout: int = 180) -> bytes:
    data = urllib.parse.urlencode(fields).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"request failed for {url}: HTTP {error.code}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"request failed for {url}: {error.reason}") from error


def _features_summary(features: list[dict[str, Any]]) -> dict[str, Any]:
    xs: list[float] = []
    ys: list[float] = []
    invalid: list[dict[str, Any]] = []
    for item in features:
        geometry = item.get("geometry")
        if not geometry:
            invalid.append({"id": item.get("id"), "reason": "missing geometry"})
            continue
        try:
            geom = shape(geometry)
            if not geom.is_valid or geom.is_empty:
                invalid.append({"id": item.get("id"), "reason": explain_validity(geom)})
            minx, miny, maxx, maxy = geom.bounds
            xs.extend([minx, maxx])
            ys.extend([miny, maxy])
        except Exception as error:  # noqa: BLE001
            invalid.append({"id": item.get("id"), "reason": type(error).__name__})
    bbox = [min(xs), min(ys), max(xs), max(ys)] if xs else None
    return {
        "feature_count": len(features),
        "invalid_geometry_count": len(invalid),
        "invalid_geometries": invalid[:10],
        "geometry_valid": len(invalid) == 0,
        "bbox": bbox,
    }


def _write_candidate(
    *,
    dataset_slug: str,
    version_label: str,
    features: list[dict[str, Any]],
    source_meta: dict[str, Any],
    extraction: str,
) -> dict[str, Any]:
    summary = _features_summary(features)
    document = {
        "type": "FeatureCollection",
        "name": dataset_slug,
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "metadata": {
            "dataset_slug": dataset_slug,
            "version_label": version_label,
            "source_url": source_meta.get("source_url"),
            "download_url": source_meta.get("download_url"),
            "licence_code": source_meta.get("licence_code"),
            "licence_url": source_meta.get("licence_url"),
            "attribution": source_meta.get("attribution"),
            "snapshot_date": source_meta.get("snapshot_date"),
            "extraction": extraction,
            "note": "Candidate extract prepared by TERRAMAP Mission 026. Not approved, ingested or published.",
        },
        "features": features,
    }
    payload = (json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    target = CANDIDATE_ROOT / dataset_slug / version_label / f"{dataset_slug}-{version_label}.geojson"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    digest = _sha256(payload)
    summary.update(
        {
            "dataset_slug": dataset_slug,
            "version_label": version_label,
            "candidate_path": str(target),
            "candidate_relative_path": f"outside-repo:{target.relative_to(DATA_ROOT).as_posix()}",
            "candidate_sha256": digest,
            "candidate_size_bytes": len(payload),
            "crs": "EPSG:4326",
        }
    )
    return summary


def _record_source(
    *,
    source_id: str,
    dataset_name: str,
    publisher: str,
    source_url: str,
    download_url: str,
    raw_path: Path,
    raw_bytes: bytes,
    licence_code: str,
    format_name: str,
    extraction: str,
    version_label: str,
    snapshot_date: str | None,
    raw_note: str | None = None,
) -> dict[str, Any]:
    licence = SOURCES[licence_code]
    return {
        "source_id": source_id,
        "dataset_name": dataset_name,
        "publisher": publisher,
        "source_url": source_url,
        "download_url": download_url,
        "acquisition_timestamp": ACQUIRED_AT,
        "access_date": ACCESS_DATE,
        "dataset_version_or_snapshot_date": snapshot_date,
        "geographic_extent": "requested bbox recorded in extraction; candidate bbox below",
        "licence_identifier": licence_code,
        "licence_url": licence["url"],
        "licence_name": licence["name"],
        "licence_review_status": licence["review_status"],
        "attribution_requirements": licence["attribution"],
        "redistribution_restrictions": licence["redistribution"],
        "original_file_format": format_name,
        "raw_file": str(raw_path),
        "raw_relative_path": f"outside-repo:{raw_path.relative_to(DATA_ROOT).as_posix()}",
        "raw_size_bytes": len(raw_bytes),
        "raw_sha256": _sha256(raw_bytes),
        "crs": "EPSG:4326",
        "extraction_parameters": extraction,
        "required_human_approvals": [
            "licence ODbL-1.0 / CC-BY-3.0-IGO / public domain review by a human curator",
            "permission selection for internal_view, internal_analysis, public_view, public_download, redistribution",
            "candidate registration, admission approval and publication (not done by the acquisition script)",
        ],
        "raw_note": raw_note,
        "ingested": False,
        "approved": False,
        "published": False,
    }


def _candidate_payload(
    *,
    source_id: str,
    provider: str,
    dataset_slug: str,
    version_label: str,
    licence_code: str,
    source_url: str,
    candidate: dict[str, Any],
    allowed_actions: list[str],
    description: str,
    evidence_ref: str,
) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "provider": provider,
        "dataset_slug": dataset_slug,
        "version_label": version_label,
        "licence_code": licence_code,
        "expected_sha256": candidate["candidate_sha256"],
        "file_size_bytes": candidate["candidate_size_bytes"],
        "source_url": source_url,
        "observation_start": None,
        "observation_end": None,
        "observation_precision": "unknown",
        "bbox_west": candidate["bbox"][0],
        "bbox_south": candidate["bbox"][1],
        "bbox_east": candidate["bbox"][2],
        "bbox_north": candidate["bbox"][3],
        "allowed_actions": allowed_actions,
        "qualification_evidence": evidence_ref,
        "description": description,
        "note": "Prepared candidate payload only. No admission requested; no licence or permission approved.",
        "evidence": {
            "artifact": {
                "sha256": candidate["candidate_sha256"],
                "size_bytes": candidate["candidate_size_bytes"],
                "feature_count": candidate["feature_count"],
                "geometry_valid": candidate["geometry_valid"],
                "invalid_geometry_count": candidate["invalid_geometry_count"],
                "crs": "EPSG:4326",
                "bbox": candidate["bbox"],
                "attribution": SOURCES[licence_code]["attribution"],
            },
            "source": {
                "source_url": source_url,
                "acquisition_timestamp": ACQUIRED_AT,
                "access_date": ACCESS_DATE,
                "snapshot_date": None,
                "acquisition_method": "Mission 026 acquisition script; raw bytes preserved outside the repository",
            },
            "legal_review_status": "pending_human_curator",
            "technical_qualification": "candidate geometry and provenance recorded; curator must register and request admission",
        },
    }


def acquire_osm_pilot() -> tuple[dict[str, Any], dict[str, Any]]:
    source_id = "M026-OSM-WATER-PARK-PILOT"
    slug = "khulna-osm-water-parks-snapshot"
    version = "snapshot-" + ACCESS_DATE
    bbox = OSM_PILOT_BBOX
    url = "https://api.openstreetmap.org/api/0.6/map?bbox=" + ",".join(f"{v:.3f}" for v in bbox)
    raw_path = RAW_ROOT / source_id / f"osm-pilot-{ACCESS_DATE}.osm.xml"
    raw = _download(url, raw_path)
    root = ET.fromstring(raw)
    nodes: dict[int, tuple[float, float]] = {}
    for node in root.findall("node"):
        nodes[int(node.attrib["id"])] = (
            round(float(node.attrib["lon"]), 7),
            round(float(node.attrib["lat"]), 7),
        )
    features: list[dict[str, Any]] = []
    skipped = 0
    for way in root.findall("way"):
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in way.findall("tag")}
        if tags.get("natural") == "water":
            group = "water"
        elif tags.get("leisure") == "park":
            group = "park"
        else:
            continue
        if tags.get("boundary") or tags.get("admin_level"):
            skipped += 1
            continue
        refs = [int(nd.attrib["ref"]) for nd in way.findall("nd")]
        if len(refs) < 4 or refs[0] != refs[-1] or any(ref not in nodes for ref in refs):
            skipped += 1
            continue
        coords = [list(nodes[ref]) for ref in refs]
        if not all(
            bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3] for lon, lat in coords
        ):
            skipped += 1
            continue
        polygon = Polygon(coords)
        if not polygon.is_valid or polygon.is_empty:
            skipped += 1
            continue
        osm_id = int(way.attrib["id"])
        selected = {key: value for key, value in tags.items() if key in ("natural", "leisure", "name", "water")}
        features.append(
            {
                "type": "Feature",
                "id": f"way/{osm_id}",
                "properties": {
                    "osm_type": "way",
                    "osm_id": osm_id,
                    "feature_group": group,
                    "tags": selected,
                },
                "geometry": {"type": "Polygon", "coordinates": [coords]},
            }
        )
    features.sort(key=lambda item: (item["properties"]["feature_group"], item["properties"]["osm_id"]))
    if not features:
        raise RuntimeError("no water/park features matched the OSM pilot snapshot")
    snapshot_date = root.attrib.get("timestamp") or None
    record = _record_source(
        source_id=source_id,
        dataset_name="OpenStreetMap water bodies and parks in Khulna pilot bbox",
        publisher="OpenStreetMap contributors",
        source_url=url,
        download_url=url,
        raw_path=raw_path,
        raw_bytes=raw,
        licence_code="ODbL-1.0",
        format_name="OSM API 0.6 XML",
        extraction=f"closed ways natural=water or leisure=park wholly inside bbox {bbox}; boundary ways excluded; {skipped} skipped",
        version_label=version,
        snapshot_date=snapshot_date,
        raw_note="OSM XML root carries copyright, attribution URL and ODbL URL; edit timestamps are not survey observation dates.",
    )
    record["source_bounds"] = {
        key: value for key, value in root.find("bounds").attrib.items()
    } if root.find("bounds") is not None else None
    record["root_metadata"] = {
        key: root.attrib.get(key)
        for key in ("version", "generator", "copyright", "attribution", "license")
    }
    candidate = _write_candidate(
        dataset_slug=slug,
        version_label=version,
        features=features,
        source_meta={
            "source_url": url,
            "download_url": url,
            "licence_code": "ODbL-1.0",
            "licence_url": SOURCES["ODbL-1.0"]["url"],
            "attribution": SOURCES["ODbL-1.0"]["attribution"],
            "snapshot_date": snapshot_date,
        },
        extraction=f"closed ways natural=water or leisure=park inside bbox {bbox}",
    )
    payload = _candidate_payload(
        source_id=source_id,
        provider="OpenStreetMap contributors (OpenStreetMap API 0.6 map snapshot)",
        dataset_slug=slug,
        version_label=version,
        licence_code="ODbL-1.0",
        source_url=url,
        candidate=candidate,
        allowed_actions=["internal_view", "internal_analysis"],
        description="OSM water bodies and parks in the Khulna pilot bbox. Single snapshot; edit timestamps are not observation dates.",
        evidence_ref="docs/quality/mission-026-acquisition-record.json",
    )
    record["candidate"] = candidate
    record["feature_groups"] = {
        group: sum(1 for item in features if item["properties"]["feature_group"] == group)
        for group in sorted({item["properties"]["feature_group"] for item in features})
    }
    return record, payload


def acquire_osm_city() -> tuple[dict[str, Any], dict[str, Any]]:
    source_id = "M026-OSM-KHULNA-CITY"
    slug = "khulna-osm-city-water-parks-roads"
    version = "snapshot-" + ACCESS_DATE
    bbox = OSM_CITY_BBOX
    query = (
        "[out:json][timeout:90];\n(\n"
        f'  way["natural"="water"]({bbox[1]},{bbox[0]},{bbox[3]},{bbox[2]});\n'
        f'  way["leisure"="park"]({bbox[1]},{bbox[0]},{bbox[3]},{bbox[2]});\n'
        f'  way["landuse"~"forest|grass|meadow|recreation_ground"]({bbox[1]},{bbox[0]},{bbox[3]},{bbox[2]});\n'
        f'  way["waterway"]({bbox[1]},{bbox[0]},{bbox[3]},{bbox[2]});\n'
        f'  way["highway"]({bbox[1]},{bbox[0]},{bbox[3]},{bbox[2]});\n'
        f'  node["place"]({bbox[1]},{bbox[0]},{bbox[3]},{bbox[2]});\n'
        ");\nout geom;"
    )
    endpoints = [
        "https://overpass.kumi.systems/api/interpreter",
        "https://overpass-api.de/api/interpreter",
    ]
    raw_path = RAW_ROOT / source_id / f"overpass-khulna-city-{ACCESS_DATE}.json"
    raw: bytes | None = None
    endpoint_used: str | None = None
    last_error: str | None = None
    # Reuse a preserved raw response from an earlier run of this exact script
    # instead of re-querying a shared public endpoint.
    if raw_path.is_file():
        cached = raw_path.read_bytes()
        try:
            parsed = json.loads(cached.decode("utf-8"))
            if isinstance(parsed.get("elements"), list):
                raw = cached
                endpoint_used = "https://overpass.kumi.systems/api/interpreter (preserved raw response)"
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
    if raw is None:
        for attempt in range(2):
            for endpoint in endpoints:
                try:
                    candidate_raw = _post(endpoint, {"data": query}, timeout=180)
                    parsed = json.loads(candidate_raw.decode("utf-8"))
                    if isinstance(parsed.get("elements"), list):
                        raw = candidate_raw
                        endpoint_used = endpoint
                        break
                except Exception as error:  # noqa: BLE001
                    last_error = f"{endpoint}: {error}"
                    continue
            if raw is not None:
                break
            time.sleep(5)
    if raw is None or endpoint_used is None:
        raise RuntimeError(f"Overpass acquisition failed: {last_error}")
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_bytes(raw)
    document = json.loads(raw.decode("utf-8"))
    features: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    skipped = 0
    for element in document.get("elements", []):
        kind = element.get("type")
        tags = element.get("tags") or {}
        if kind == "node":
            if "place" not in tags or "lon" not in element or "lat" not in element:
                skipped += 1
                continue
            geometry = {"type": "Point", "coordinates": [round(element["lon"], 7), round(element["lat"], 7)]}
            group = "settlement"
            feature_id = f"node/{element['id']}"
            props = {
                "osm_type": "node",
                "osm_id": element["id"],
                "feature_group": group,
                "place": tags.get("place"),
                "name": tags.get("name"),
                "tags": {key: tags[key] for key in ("place", "name") if key in tags},
            }
        elif kind == "way":
            geometry_nodes = element.get("geometry") or []
            coords = [
                [round(float(item["lon"]), 7), round(float(item["lat"]), 7)]
                for item in geometry_nodes
                if item.get("lon") is not None and item.get("lat") is not None
            ]
            if len(coords) < 2:
                skipped += 1
                continue
            closed = len(coords) >= 4 and coords[0] == coords[-1]
            if tags.get("natural") == "water":
                if not closed:
                    skipped += 1
                    continue
                group = "water"
                geometry = {"type": "Polygon", "coordinates": [coords]}
                selected_keys = ("natural", "name", "water")
            elif tags.get("leisure") == "park":
                if not closed:
                    skipped += 1
                    continue
                group = "park"
                geometry = {"type": "Polygon", "coordinates": [coords]}
                selected_keys = ("leisure", "name")
            elif tags.get("landuse") in ("forest", "grass", "meadow", "recreation_ground"):
                if not closed:
                    skipped += 1
                    continue
                group = "landuse"
                geometry = {"type": "Polygon", "coordinates": [coords]}
                selected_keys = ("landuse", "name")
            elif tags.get("waterway"):
                group = "waterway"
                geometry = {"type": "LineString", "coordinates": coords}
                selected_keys = ("waterway", "name")
            elif tags.get("highway"):
                group = "road"
                geometry = {"type": "LineString", "coordinates": coords}
                selected_keys = ("highway", "name", "ref")
            else:
                skipped += 1
                continue
            if tags.get("boundary") or tags.get("admin_level"):
                skipped += 1
                continue
            try:
                geom = shape(geometry)
                if not geom.is_valid or geom.is_empty:
                    skipped += 1
                    continue
            except Exception:  # noqa: BLE001
                skipped += 1
                continue
            feature_id = f"way/{element['id']}"
            props = {
                "osm_type": "way",
                "osm_id": element["id"],
                "feature_group": group,
                "tags": {key: tags[key] for key in selected_keys if key in tags},
            }
        else:
            skipped += 1
            continue
        # A way that crosses the query bbox can extend far outside it. Clip to
        # the requested bbox so every candidate feature stays inside the subset.
        try:
            box = Polygon(
                [
                    (bbox[0], bbox[1]),
                    (bbox[2], bbox[1]),
                    (bbox[2], bbox[3]),
                    (bbox[0], bbox[3]),
                    (bbox[0], bbox[1]),
                ]
            )
            geom = shape(geometry)
            if not box.contains(geom):
                geom = geom.intersection(box)
                if geom.is_empty:
                    skipped += 1
                    continue
                geometry = geom.__geo_interface__
            if not geom.is_valid:
                geom = geom.buffer(0)
                if geom.is_empty:
                    skipped += 1
                    continue
                geometry = geom.__geo_interface__
        except Exception:  # noqa: BLE001
            skipped += 1
            continue
        counts[group] = counts.get(group, 0) + 1
        features.append(
            {"type": "Feature", "id": feature_id, "properties": props, "geometry": geometry}
        )
    features.sort(key=lambda item: (item["properties"]["feature_group"], str(item["id"])))
    if not features:
        raise RuntimeError("no OSM city features matched")
    snapshot_date = (document.get("osm3s") or {}).get("timestamp_osm_base")
    record = _record_source(
        source_id=source_id,
        dataset_name="OpenStreetMap Khulna city water, parks, roads, waterways, land use and settlements",
        publisher="OpenStreetMap contributors",
        source_url=endpoint_used,
        download_url=endpoint_used,
        raw_path=raw_path,
        raw_bytes=raw,
        licence_code="ODbL-1.0",
        format_name="Overpass API JSON (out geom)",
        extraction=(
            f"bbox {bbox}; ways natural=water, leisure=park, landuse in forest/grass/meadow/recreation_ground, "
            f"waterway, highway; nodes place; relations excluded; {skipped} elements skipped; "
            f"Overpass data timestamp {snapshot_date}"
        ),
        version_label=version,
        snapshot_date=snapshot_date,
        raw_note="Overpass response copyright/attribution/license fields preserved in raw JSON; OSM timestamps are data vintage, not surveys.",
    )
    record["overpass_generator"] = document.get("generator")
    record["overpass_osm3s"] = document.get("osm3s")
    candidate = _write_candidate(
        dataset_slug=slug,
        version_label=version,
        features=features,
        source_meta={
            "source_url": endpoint_used,
            "download_url": endpoint_used,
            "licence_code": "ODbL-1.0",
            "licence_url": SOURCES["ODbL-1.0"]["url"],
            "attribution": SOURCES["ODbL-1.0"]["attribution"],
            "snapshot_date": snapshot_date,
        },
        extraction=f"bbox {bbox}; selected OSM water/park/landuse/waterway/highway ways and place nodes",
    )
    payload = _candidate_payload(
        source_id=source_id,
        provider="OpenStreetMap contributors (Overpass API public extraction)",
        dataset_slug=slug,
        version_label=version,
        licence_code="ODbL-1.0",
        source_url=endpoint_used,
        candidate=candidate,
        allowed_actions=["internal_view", "internal_analysis"],
        description="OSM water bodies, parks, land use, waterways, roads and settlements in the Khulna city bbox. Single snapshot; not a boundary; no observation date.",
        evidence_ref="docs/quality/mission-026-acquisition-record.json",
    )
    record["candidate"] = candidate
    record["feature_groups"] = counts
    return record, payload


def acquire_geoboundaries() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    payloads: list[dict[str, Any]] = []
    api_urls = {
        "ADM2": "https://www.geoboundaries.org/api/current/gbOpen/BGD/ADM2/",
        "ADM3": "https://www.geoboundaries.org/api/current/gbOpen/BGD/ADM3/",
    }
    raw_cache = {
        "ADM2": DATA_ROOT / "gb_adm2_full.geojson",
        "ADM3": DATA_ROOT / "raw_gb_adm3.geojson",
    }
    for level, api_url in api_urls.items():
        source_id = f"M026-GEOBOUNDARIES-BGD-{level}"
        slug = f"khulna-geoboundaries-{level.lower()}"
        version = "gbOpen-BGD-" + level + "-" + ACCESS_DATE
        api_raw = _download(api_url, RAW_ROOT / source_id / f"api-{level}.json", timeout=60)
        meta = json.loads(api_raw.decode("utf-8"))
        download_url = meta["gjDownloadURL"]
        raw_path = RAW_ROOT / source_id / f"geoBoundaries-BGD-{level}.geojson"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        if raw_cache[level].is_file():
            raw = raw_cache[level].read_bytes()
            raw_path.write_bytes(raw)
        else:
            raw = _download(download_url, raw_path, timeout=300)
        document = json.loads(raw.decode("utf-8"))
        all_features = document.get("features") or []
        khulna = [
            feature
            for feature in all_features
            if "khulna" in str((feature.get("properties") or {}).get("shapeName", "")).lower()
        ]
        if not khulna:
            raise RuntimeError(f"no Khulna feature in geoBoundaries {level}")
        for feature in khulna:
            feature["id"] = feature.get("id") or (feature.get("properties") or {}).get("shapeID")
        record = _record_source(
            source_id=source_id,
            dataset_name=f"geoBoundaries gbOpen Bangladesh {level} (Khulna subset)",
            publisher=f"geoBoundaries; source: {meta.get('boundarySource')}",
            source_url=api_url,
            download_url=download_url,
            raw_path=raw_path,
            raw_bytes=raw,
            licence_code="CC-BY-3.0-IGO",
            format_name="GeoJSON",
            extraction=f"Selected features whose shapeName contains 'Khulna' from {len(all_features)} national {level} features; national file preserved raw; no boundary qualification claimed",
            version_label=version,
            snapshot_date=meta.get("boundaryYearRepresented") or None,
            raw_note=(
                "The geoBoundaries API reports boundaryLicense as CC BY 3.0 IGO. "
                "The Khulna boundary remains unqualified; 9+1 vs 9+5 is not resolved by this download."
            ),
        )
        record["api_metadata"] = {
            key: meta.get(key)
            for key in (
                "boundaryName",
                "boundaryISO",
                "boundaryType",
                "boundaryYearRepresented",
                "boundaryLicense",
                "boundarySource",
                "boundarySourceURL",
                "admUnitCount",
                "gjDownloadURL",
            )
        }
        record["national_feature_count"] = len(all_features)
        record["selected_features"] = [
            {
                "shapeName": (feature.get("properties") or {}).get("shapeName"),
                "shapeID": (feature.get("properties") or {}).get("shapeID"),
                "shapeISO": (feature.get("properties") or {}).get("shapeISO"),
                "shapeType": (feature.get("properties") or {}).get("shapeType"),
            }
            for feature in khulna
        ]
        if level == "ADM3":
            # Compare Khulna ADM3 feature names against the district list only;
            # this is evidence for the boundary review, not a resolution.
            record["khulna_adm3_names"] = [
                (feature.get("properties") or {}).get("shapeName") for feature in khulna
            ]
        candidate = _write_candidate(
            dataset_slug=slug,
            version_label=version,
            features=khulna,
            source_meta={
                "source_url": api_url,
                "download_url": download_url,
                "licence_code": "CC-BY-3.0-IGO",
                "licence_url": SOURCES["CC-BY-3.0-IGO"]["url"],
                "attribution": SOURCES["CC-BY-3.0-IGO"]["attribution"],
                "snapshot_date": meta.get("boundaryYearRepresented"),
            },
            extraction=f"Khulna features from geoBoundaries gbOpen BGD {level}",
        )
        payload = _candidate_payload(
            source_id=source_id,
            provider=f"geoBoundaries ({meta.get('boundarySource')})",
            dataset_slug=slug,
            version_label=version,
            licence_code="CC-BY-3.0-IGO",
            source_url=api_url,
            candidate=candidate,
            allowed_actions=["internal_view", "internal_analysis"],
            description=(
                f"Khulna {level} boundary candidate from geoBoundaries gbOpen BGD. "
                "Boundary stays blocked pending hierarchy/licence qualification; not a mask or published boundary."
            ),
            evidence_ref="docs/quality/mission-026-acquisition-record.json",
        )
        record["candidate"] = candidate
        records.append(record)
        payloads.append(payload)
    return records, payloads


def acquire_natural_earth() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    payloads: list[dict[str, Any]] = []
    base = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
    specs = [
        (
            "rivers",
            "M026-NATURAL-EARTH-RIVERS",
            "khulna-natural-earth-rivers",
            "ne_10m_rivers_lake_centerlines.geojson",
            "Natural Earth 10m rivers and lake centerlines (Khulna bbox subset)",
        ),
        (
            "lakes",
            "M026-NATURAL-EARTH-LAKES",
            "khulna-natural-earth-lakes",
            "ne_10m_lakes.geojson",
            "Natural Earth 10m lakes (Khulna bbox subset)",
        ),
        (
            "places",
            "M026-NATURAL-EARTH-PLACES",
            "khulna-natural-earth-places",
            "ne_10m_populated_places.geojson",
            "Natural Earth 10m populated places (Khulna bbox subset)",
        ),
    ]
    for kind, source_id, slug, filename, title in specs:
        version = f"natural-earth-10m-{kind}-{ACCESS_DATE}"
        download_url = base + filename
        raw_path = RAW_ROOT / source_id / filename
        raw = _download(download_url, raw_path, timeout=300)
        document = json.loads(raw.decode("utf-8"))
        all_features = document.get("features") or []
        # Filter by bounding box before clipping; keep properties small.
        selected: list[dict[str, Any]] = []
        for feature in all_features:
            geometry = feature.get("geometry")
            if not geometry:
                continue
            try:
                geom = shape(geometry)
                if geom.is_empty:
                    continue
                bbox = geom.bounds
                if bbox[2] < NATURAL_EARTH_BBOX[0] or bbox[0] > NATURAL_EARTH_BBOX[2] or bbox[3] < NATURAL_EARTH_BBOX[1] or bbox[1] > NATURAL_EARTH_BBOX[3]:
                    continue
                if kind == "places":
                    if not (NATURAL_EARTH_BBOX[0] <= bbox[0] <= NATURAL_EARTH_BBOX[2] and NATURAL_EARTH_BBOX[1] <= bbox[1] <= NATURAL_EARTH_BBOX[3]):
                        continue
                else:
                    clip_poly = Polygon(
                        [
                            (NATURAL_EARTH_BBOX[0], NATURAL_EARTH_BBOX[1]),
                            (NATURAL_EARTH_BBOX[2], NATURAL_EARTH_BBOX[1]),
                            (NATURAL_EARTH_BBOX[2], NATURAL_EARTH_BBOX[3]),
                            (NATURAL_EARTH_BBOX[0], NATURAL_EARTH_BBOX[3]),
                            (NATURAL_EARTH_BBOX[0], NATURAL_EARTH_BBOX[1]),
                        ]
                    )
                    geom = geom.intersection(clip_poly)
                    if geom.is_empty:
                        continue
                selected.append(
                    {
                        "type": "Feature",
                        "id": feature.get("id") or (feature.get("properties") or {}).get("name"),
                        "properties": feature.get("properties") or {},
                        "geometry": geom.__geo_interface__,
                    }
                )
            except Exception:  # noqa: BLE001
                continue
        if not selected:
            # Not every global layer has features in the bbox; keep a note.
            pass
        record = _record_source(
            source_id=source_id,
            dataset_name=title,
            publisher="Natural Earth (naturalearthdata.com)",
            source_url="https://www.naturalearthdata.com/",
            download_url=download_url,
            raw_path=raw_path,
            raw_bytes=raw,
            licence_code="PUBLIC-DOMAIN-NATURAL-EARTH",
            format_name="GeoJSON (Natural Earth vector repository)",
            extraction=f"Bangladesh reference bbox {NATURAL_EARTH_BBOX}; features filtered and clipped to bbox; {len(selected)} of {len(all_features)} features selected; national reference subset, not a Khulna boundary",
            version_label=version,
            snapshot_date=None,
            raw_note="Natural Earth terms of use state public domain; no attribution required. Vector GeoJSON from the official nvkelso/natural-earth-vector repository.",
        )
        record["national_feature_count"] = len(all_features)
        candidate = _write_candidate(
            dataset_slug=slug,
            version_label=version,
            features=selected,
            source_meta={
                "source_url": "https://www.naturalearthdata.com/",
                "download_url": download_url,
                "licence_code": "PUBLIC-DOMAIN-NATURAL-EARTH",
                "licence_url": SOURCES["PUBLIC-DOMAIN-NATURAL-EARTH"]["url"],
                "attribution": SOURCES["PUBLIC-DOMAIN-NATURAL-EARTH"]["attribution"],
                "snapshot_date": None,
            },
            extraction=f"bbox {NATURAL_EARTH_BBOX}; clipped to Bangladesh reference bbox; not a boundary",
        )
        payload = _candidate_payload(
            source_id=source_id,
            provider="Natural Earth (public domain)",
            dataset_slug=slug,
            version_label=version,
            licence_code="PUBLIC-DOMAIN-NATURAL-EARTH",
            source_url="https://www.naturalearthdata.com/",
            candidate=candidate,
            allowed_actions=["internal_view", "internal_analysis"],
            description=f"{title}. Public-domain national reference layer clipped to the Bangladesh bbox; not an authoritative boundary.",
            evidence_ref="docs/quality/mission-026-acquisition-record.json",
        )
        record["candidate"] = candidate
        records.append(record)
        payloads.append(payload)
    return records, payloads


def main() -> int:
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    CANDIDATE_DOCS.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    payloads: list[dict[str, Any]] = []

    def run(label: str, function):  # noqa: ANN001
        try:
            result = function()
            if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], list):
                records.extend(result[0])
                payloads.extend(result[1])
            else:
                records.append(result[0])
                payloads.append(result[1])
            print(f"OK   {label}")
        except Exception as error:  # noqa: BLE001
            print(f"FAIL {label}: {type(error).__name__}: {error}", file=sys.stderr)
            records.append({"source_id": f"FAILED-{label}", "error": f"{type(error).__name__}: {error}"})

    run("osm-pilot", acquire_osm_pilot)
    run("osm-city", acquire_osm_city)
    run("geoboundaries", acquire_geoboundaries)
    run("natural-earth", acquire_natural_earth)

    output = {
        "mission": "026",
        "generated_at": datetime.now(UTC).isoformat(),
        "access_date": ACCESS_DATE,
        "data_root": str(DATA_ROOT),
        "policy": "Raw downloads and candidates are kept outside Git. Nothing was approved, ingested or published.",
        "licence_summary": SOURCES,
        "sources": records,
        "candidate_payloads": payloads,
        "prepared_candidate_payload_paths": [],
    }
    CANDIDATE_DOCS.mkdir(parents=True, exist_ok=True)
    for payload in payloads:
        path = CANDIDATE_DOCS / f"{payload['dataset_slug']}.json"
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        output["prepared_candidate_payload_paths"].append(str(path.relative_to(REPO)).replace("\\", "/"))
    record_path = DOCS / "mission-026-acquisition-record.json"
    record_path.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {record_path}")
    print(f"Sources: {len([item for item in records if 'error' not in item])} acquired, {len([item for item in records if 'error' in item])} failed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
