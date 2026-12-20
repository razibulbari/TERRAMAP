"""Reproducible synthetic vector-analysis validation for Mission 025.

The real Khulna pilot is not analysed: it has no curator approval. This script
validates the TERRAMAP analysis pathway on a clearly synthetic five-feature
fixture (three water polygons, two park polygons) using PostGIS through the
existing measurement plan and SQL expressions, then compares every number with
an independent pyproj/Shapely reference calculation.

No persistent table is written: all features live in a TEMP table that is
dropped when the transaction ends. Output:
docs/quality/mission-025-vector-analysis.json
"""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyproj
import shapely
from pyproj import Geod, Transformer
from shapely.geometry import Polygon, shape
from shapely.ops import transform
from sqlalchemy import create_engine, text

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.config import get_settings  # noqa: E402
from app.modules.vector.measurement import measurement_plan, measurement_sql  # noqa: E402

REPO = BACKEND.parent
OUTPUT = REPO / "docs" / "quality" / "mission-025-vector-analysis.json"
FIXTURE_SEED_NAME = "SYNTHETIC Mission 025 vector-analysis fixture"
FIXTURE_VERSION = "synthetic-m025-v1"
BUFFER_METERS = 100.0


def _polygon(minx: float, miny: float, maxx: float, maxy: float) -> dict[str, Any]:
    return {
        "type": "Polygon",
        "coordinates": [[[minx, miny], [maxx, miny], [maxx, maxy], [minx, maxy], [minx, miny]]],
    }


def build_fixture() -> tuple[dict[str, Any], bytes]:
    features = [
        {
            "type": "Feature",
            "id": "water-1",
            "geometry": _polygon(20.001, 60.001, 20.004, 60.003),
            "properties": {"feature_group": "water", "name": "SYNTHETIC water 1", "synthetic": True},
        },
        {
            "type": "Feature",
            "id": "park-1",
            "geometry": _polygon(20.003, 60.002, 20.006, 60.005),
            "properties": {"feature_group": "park", "name": "SYNTHETIC park 1", "synthetic": True},
        },
        {
            "type": "Feature",
            "id": "water-2",
            "geometry": _polygon(20.010, 60.010, 20.013, 60.012),
            "properties": {"feature_group": "water", "name": "SYNTHETIC water 2", "synthetic": True},
        },
        {
            "type": "Feature",
            "id": "water-3",
            "geometry": _polygon(20.020, 60.005, 20.022, 60.007),
            "properties": {"feature_group": "water", "name": "SYNTHETIC water 3", "synthetic": True},
        },
        {
            "type": "Feature",
            "id": "park-2",
            "geometry": _polygon(20.015, 60.015, 20.019, 60.018),
            "properties": {"feature_group": "park", "name": "SYNTHETIC park 2", "synthetic": True},
        },
    ]
    document = {
        "type": "FeatureCollection",
        "name": FIXTURE_SEED_NAME,
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
        "features": features,
    }
    payload = json.dumps(document, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return document, payload


def _geometry(geojson_geometry: dict[str, Any]) -> Polygon:
    geometry = shape(geojson_geometry)
    if not isinstance(geometry, Polygon):  # pragma: no cover - fixture guard
        raise TypeError("fixture geometry must be a Polygon")
    return geometry


def _geodesic_area(geometry: Polygon, geod: Geod) -> float:
    exterior = list(geometry.exterior.coords)
    area, _perimeter = geod.polygon_area_perimeter(
        [point[0] for point in exterior], [point[1] for point in exterior]
    )
    return abs(float(area))


def _geodesic_perimeter(geometry: Polygon, geod: Geod) -> float:
    exterior = list(geometry.exterior.coords)
    total = 0.0
    for first, second in zip(exterior, exterior[1:]):
        _az12, _az21, distance = geod.inv(first[0], first[1], second[0], second[1])
        total += float(distance)
    return total


def _comparison(
    name: str, measured: float, reference: float, *, rel_tol: float, abs_tol: float, justification: str
) -> dict[str, Any]:
    difference = abs(measured - reference)
    denominator = max(abs(reference), 1e-12)
    relative = difference / denominator
    passed = bool(difference <= abs_tol + rel_tol * abs(measured if abs(measured) > abs(reference) else reference))
    return {
        "name": name,
        "measured": measured,
        "reference": reference,
        "absolute_difference": difference,
        "relative_difference": relative,
        "relative_tolerance": rel_tol,
        "absolute_tolerance": abs_tol,
        "passed": passed,
        "justification": justification,
    }


def analyse() -> dict[str, Any]:
    document, payload = build_fixture()
    fixture_sha = hashlib.sha256(payload).hexdigest()
    features = {feature["id"]: feature for feature in document["features"]}
    geod = Geod(ellps="WGS84")
    plan = measurement_plan(4326)
    if plan.mode != "geodesic":  # pragma: no cover - measurement-plan guard
        raise RuntimeError("EPSG:4326 measurement must be geodesic")
    area_expr = measurement_sql("area", plan)
    length_expr = measurement_sql("length", plan)
    settings = get_settings()
    engine = create_engine(settings.database_url, future=True)

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(
                "CREATE TEMP TABLE mission025_features ("
                " feature_id text PRIMARY KEY,"
                " feature_group text NOT NULL,"
                " geom geometry(Geometry, 4326) NOT NULL,"
                " properties jsonb NOT NULL) ON COMMIT DROP"
            ))
            for index, feature in enumerate(document["features"]):
                connection.execute(
                    text(
                        "INSERT INTO mission025_features (feature_id, feature_group, geom, properties)"
                        " VALUES (:fid, :grp, ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326),"
                        " CAST(:props AS jsonb))"
                    ),
                    {
                        "fid": feature["id"],
                        "grp": feature["properties"]["feature_group"],
                        "geom": json.dumps(feature["geometry"]),
                        "props": json.dumps(feature["properties"]),
                    },
                )

            counts = {
                row[0]: int(row[1])
                for row in connection.execute(text(
                    "SELECT feature_group, count(*) FROM mission025_features GROUP BY feature_group ORDER BY feature_group"
                )).all()
            }
            validity_sql = connection.execute(text(
                "SELECT feature_id, ST_IsValid(geom), ST_IsValidReason(geom), GeometryType(geom)"
                " FROM mission025_features ORDER BY feature_id"
            )).all()
            metrics_rows = connection.execute(text(
                f"SELECT feature_id, {area_expr}, {length_expr} FROM mission025_features ORDER BY feature_id"
            )).all()
            bbox_row = connection.execute(text(
                "SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e)"
                " FROM (SELECT ST_Extent(geom) AS e FROM mission025_features) s"
            )).one()
            distance_row = connection.execute(text(
                "SELECT ST_Distance(a.geom::geography, b.geom::geography),"
                " ST_Intersects(a.geom, b.geom), ST_Overlaps(a.geom, b.geom),"
                " ST_Area(ST_Intersection(a.geom, b.geom)::geography)"
                " FROM mission025_features a, mission025_features b"
                " WHERE a.feature_id = :a AND b.feature_id = :b"
            ), {"a": "water-1", "b": "park-1"}).one()
            far_distance_row = connection.execute(text(
                "SELECT ST_Distance(a.geom::geography, b.geom::geography)"
                " FROM mission025_features a, mission025_features b"
                " WHERE a.feature_id = :a AND b.feature_id = :b"
            ), {"a": "water-2", "b": "park-2"}).one()
            buffer_row = connection.execute(text(
                "SELECT ST_Area(ST_Buffer(geom::geography, :distance)) FROM mission025_features"
                " WHERE feature_id = :fid"
            ), {"distance": BUFFER_METERS, "fid": "water-2"}).one()
            postgis_version = connection.execute(text("SELECT PostGIS_Full_Version()")).scalar_one()
            server_version = connection.execute(text("SHOW server_version")).scalar_one()
        finally:
            transaction.rollback()

    # Independent references -------------------------------------------------
    geoms = {fid: _geometry(feature["geometry"]) for fid, feature in features.items()}
    ref_areas = {fid: _geodesic_area(geom, geod) for fid, geom in geoms.items()}
    ref_perimeters = {fid: _geodesic_perimeter(geom, geod) for fid, geom in geoms.items()}
    ref_bbox = [
        min(geom.bounds[0] for geom in geoms.values()),
        min(geom.bounds[1] for geom in geoms.values()),
        max(geom.bounds[2] for geom in geoms.values()),
        max(geom.bounds[3] for geom in geoms.values()),
    ]
    intersection_geom = geoms["water-1"].intersection(geoms["park-1"])
    ref_intersection_area = _geodesic_area(intersection_geom, geod) if not intersection_geom.is_empty else 0.0
    # Projected local UTM zone 34N reference for polygon distance.
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:32634", always_xy=True)
    utm_geoms = {fid: transform(to_utm.transform, geom) for fid, geom in geoms.items()}
    ref_distance_near = float(utm_geoms["water-1"].distance(utm_geoms["park-1"]))
    ref_distance_far = float(utm_geoms["water-2"].distance(utm_geoms["park-2"]))
    # Local azimuthal equidistant reference for the 100 m buffer area.
    center = geoms["water-2"].centroid
    aeqd_proj = pyproj.Proj(
        proj="aeqd", lat_0=center.y, lon_0=center.x, datum="WGS84", units="m"
    )
    to_aeqd = Transformer.from_proj(pyproj.CRS.from_epsg(4326), pyproj.CRS.from_proj4(aeqd_proj.srs), always_xy=True)
    aeqd_geom = transform(to_aeqd.transform, geoms["water-2"])
    ref_buffer_area = float(aeqd_geom.buffer(BUFFER_METERS).area)

    measurements = {
        "feature_counts_by_category": counts,
        "geometry_validity": {
            row[0]: {"valid": bool(row[1]), "reason": row[2], "geometry_type": row[3]}
            for row in validity_sql
        },
        "geodesic_area_m2": {row[0]: float(row[1]) for row in metrics_rows},
        "geodesic_perimeter_m": {row[0]: float(row[2]) for row in metrics_rows},
        "bbox_wgs84": [float(value) for value in bbox_row],
        "distance_water1_park1_m": float(distance_row[0]),
        "water1_intersects_park1": bool(distance_row[1]),
        "water1_overlaps_park1": bool(distance_row[2]),
        "intersection_area_m2": float(distance_row[3]),
        "distance_water2_park2_m": float(far_distance_row[0]),
        "buffer_100m_area_m2": float(buffer_row[0]),
    }
    comparisons: list[dict[str, Any]] = []
    for fid in sorted(geoms):
        comparisons.append(_comparison(
            f"area_m2[{fid}]", measurements["geodesic_area_m2"][fid], ref_areas[fid],
            rel_tol=1e-6, abs_tol=1e-3,
            justification="PostGIS geography ST_Area and pyproj Geod both use the WGS 84 ellipsoid; differences are floating-point/vertex-rounding scale.",
        ))
        comparisons.append(_comparison(
            f"perimeter_m[{fid}]", measurements["geodesic_perimeter_m"][fid], ref_perimeters[fid],
            rel_tol=1e-6, abs_tol=1e-3,
            justification="PostGIS ST_Perimeter(geography) and pyproj Geod.inv on the same vertices use the same ellipsoid; tolerance allows rounding.",
        ))
    for index, label in enumerate(("west", "south", "east", "north")):
        comparisons.append(_comparison(
            f"bbox_{label}_deg", measurements["bbox_wgs84"][index], ref_bbox[index],
            rel_tol=0.0, abs_tol=1e-9,
            justification="Bounding boxes use stored EPSG:4326 coordinates unchanged; tolerance is numeric noise only.",
        ))
    comparisons.append(_comparison(
        "intersection_area_m2", measurements["intersection_area_m2"], ref_intersection_area,
        rel_tol=1e-6, abs_tol=1e-3,
        justification="PostGIS intersection geometry is measured on the geography ellipsoid after planar clipping; Shapely clips the same straight-degree edges and pyproj Geod measures the result.",
    ))
    comparisons.append(_comparison(
        "distance_near_m", measurements["distance_water1_park1_m"], ref_distance_near,
        rel_tol=2e-3, abs_tol=0.05,
        justification="PostGIS distance is geodesic on WGS 84; reference is planar UTM zone 34N (scale distortion near 20E, ~1 degree west of the central meridian, is below ~0.1%).",
    ))
    comparisons.append(_comparison(
        "distance_far_m", measurements["distance_water2_park2_m"], ref_distance_far,
        rel_tol=2e-3, abs_tol=0.05,
        justification="PostGIS distance is geodesic on WGS 84; reference is planar UTM zone 34N with documented projection scale distortion.",
    ))
    comparisons.append(_comparison(
        "buffer_100m_area_m2", measurements["buffer_100m_area_m2"], ref_buffer_area,
        rel_tol=0.01, abs_tol=0.5,
        justification="PostGIS geography buffer is geodesic around the polygon; reference buffers in a local azimuthal equidistant projection. Local AEQD preserves distance from its centre but distorts area slightly, so a 1% tolerance is justified for this cross-check.",
    ))
    reference_validity = {fid: bool(geom.is_valid and not geom.is_empty) for fid, geom in geoms.items()}
    validity_matches = all(
        measurements["geometry_validity"][fid]["valid"] == reference_validity[fid] for fid in geoms
    )
    comparisons.append({
        "name": "geometry_validity_matches",
        "passed": validity_matches,
        "detail": reference_validity,
    })
    counts_reference = {"park": 2, "water": 3}
    counts_ok = counts == counts_reference
    comparisons.append({
        "name": "feature_counts_match",
        "passed": counts_ok,
        "detail": counts_reference,
    })
    overlap_reference = bool(geoms["water-1"].overlaps(geoms["park-1"]))
    comparisons.append({
        "name": "overlap_predicate_matches",
        "passed": measurements["water1_overlaps_park1"] == overlap_reference,
        "measured": measurements["water1_overlaps_park1"],
        "reference": overlap_reference,
    })

    try:
        git_commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True, stderr=subprocess.DEVNULL
        ).strip()
        git_dirty = bool(subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=REPO, text=True, stderr=subprocess.DEVNULL
        ).strip())
    except Exception:  # pragma: no cover - git may be absent in a container
        git_commit = None
        git_dirty = None

    return {
        "mission": "025",
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "generated_by": "backend/scripts/mission025_vector_analysis.py",
        "status": "synthetic_validation_passed" if all(item["passed"] for item in comparisons) else "failed",
        "synthetic": True,
        "synthetic_warning": "All geometries are synthetic test fixtures near 20E, 60N; they are not Khulna, not Bangladesh and not real places.",
        "real_world": {
            "khulna_pilot_analysis_executed": False,
            "status": "pending_curator_approval",
            "reason": "The Khulna candidate has no human curator licence/admission approval; its five features are a technical pilot, not a representative sample.",
            "note": "This synthetic validation does not count as real-world validation.",
        },
        "input": {
            "dataset": FIXTURE_SEED_NAME,
            "version": FIXTURE_VERSION,
            "sha256": fixture_sha,
            "size_bytes": len(payload),
            "crs": "EPSG:4326",
            "axis_order": "lon,lat",
            "feature_count": len(document["features"]),
            "category_counts": counts_reference,
        },
        "method": {
            "engine": "PostGIS through existing app.modules.vector.measurement plan and SQL expressions; TEMP table only",
            "measurement_plan": plan.describe(),
            "independent_reference": "pyproj.Geod on WGS 84, Shapely geometry predicates / AEQD buffer, and local UTM zone 34N planar distance",
            "parameters": {
                "buffer_distance_m": BUFFER_METERS,
                "distance_pairs": [["water-1", "park-1"], ["water-2", "park-2"]],
                "intersection_pair": ["water-1", "park-1"],
            },
            "output_units": {
                "area": "square_metre",
                "length_perimeter": "metre",
                "distance": "metre",
                "bbox": "degree (EPSG:4326)",
            },
        },
        "measurements_from_terramap": measurements,
        "independent_reference": {
            "geodesic_area_m2": ref_areas,
            "geodesic_perimeter_m": ref_perimeters,
            "bbox_wgs84": ref_bbox,
            "intersection_area_m2": ref_intersection_area,
            "distance_near_utm_m": ref_distance_near,
            "distance_far_utm_m": ref_distance_far,
            "buffer_100m_aeqd_area_m2": ref_buffer_area,
            "overlap_predicate": overlap_reference,
            "geometry_validity": reference_validity,
        },
        "comparisons": comparisons,
        "comparisons_passed": sum(1 for item in comparisons if item["passed"]),
        "comparisons_total": len(comparisons),
        "tolerance_policy": "Absolute and relative tolerances are declared per comparison above. Geodesic-vs-geodesic checks use 1e-6 relative; planar UTM projection checks allow 0.2% and 0.05 m; local-AEQD buffer checks allow 1% and 0.5 m.",
        "software_versions": {
            "python": platform.python_version(),
            "pyproj": pyproj.__version__,
            "shapely": shapely.__version__,
            "postgresql": server_version,
            "postgis": postgis_version,
            "terramap_git_commit": git_commit,
            "terramap_worktree_dirty_at_run": git_dirty,
        },
        "lineage": {
            "script": "backend/scripts/mission025_vector_analysis.py",
            "fixture": "deterministic five-polygon fixture generated in the script; JSON sha256 recorded above",
            "writes_persistent_database_rows": False,
            "note": "Temp table rolled back; no dataset, version, asset, layer or analysis output is stored.",
        },
        "limitations": [
            "Synthetic fixture only; no claim about Khulna geography or real-world validation.",
            "A five-feature pilot is not statistically representative.",
            "V-02 vertical/compound CRS support is not implemented or claimed.",
            "Planar geographic degrees were never used as metres; all outputs carry units and method.",
        ],
    }


def main() -> int:
    result = analyse()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "comparisons": f"{result['comparisons_passed']}/{result['comparisons_total']}",
        "failed": [item["name"] for item in result["comparisons"] if not item["passed"]],
        "output": str(OUTPUT),
    }, indent=2))
    return 0 if result["status"] == "synthetic_validation_passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
