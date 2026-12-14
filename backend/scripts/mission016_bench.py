"""Mission 016 reproducible vector benchmark.

Deterministic synthetic datasets, several geometry profiles, and the operations
Mission 016 lists. The script writes machine-readable results and a short
human-readable report. It never touches real data.

Profiles:
    points-simple      1 000 .. 500 000 points, three scalar attributes
    points-dense       1 000 .. 100 000 points, twelve attributes
    polygons-simple    1 000 / 10 000 4-vertex parcels
    polygons-complex   1 000 / 10 000 64-vertex rings
    lines              1 000 / 10 000 meandering lines with 20-200 vertices

Measurements:
    staging, validation, attribute filter, bbox query, page retrieval,
    intersects join, nearest join, tile render, bbox query plan.

Latency is reported as median and p95 over repeats. The first execution after
`ANALYZE` is recorded separately as the statement-cold value. This is a
statement-cache measurement, not an operating-system cache reset, and the report
says so.

Run:
    TERRAMAP_ENVIRONMENT=local python -m scripts.mission016_bench
    TERRAMAP_BENCH_SIZES=1000,10000 python -m scripts.mission016_bench
"""

from __future__ import annotations

import json
import math
import os
import platform
import statistics
import sys
import tempfile
import time
import tracemalloc
import uuid
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.catalog.models import Asset, Dataset, DatasetVersion  # noqa: E402
from app.modules.iam.models import Role, User, UserRole  # noqa: E402
from app.modules.iam.policy import Actor  # noqa: E402
from app.modules.ingestion.registration import ensure_crs_row  # noqa: E402
from app.modules.reference.models import License, LicensePermission  # noqa: E402
from app.modules.storage.factory import get_storage  # noqa: E402
from app.modules.vector import service  # noqa: E402
from app.modules.vector.models import VectorSource  # noqa: E402
from app.modules.vector.schemas import (  # noqa: E402
    VectorJoinIn,
    VectorQueryIn,
    VectorStageIn,
    VectorValidateIn,
)
from app.modules.vector.tiles import render_tile  # noqa: E402

SLUG = "bench-16-vector"
LICENCE = "BENCH-16-VECTOR"
EMAIL = "bench-16@terramap.local"
PASSWORD = "bench vector 1616"
QUALITY = Path(__file__).resolve().parents[2] / "docs" / "quality"
REPORT_JSON = QUALITY / "mission-016-bench.json"
REPORT_MD = QUALITY / "mission-016-bench-report.md"

ALL_SIZES = (1_000, 10_000, 100_000, 200_000, 500_000)
REPEATS = 5
TILE_ZOOM = 12

# Regression ceilings. They are absolute and generous, because a wall-clock
# threshold on one machine is not a portable assertion. A result above a ceiling
# is reported as a failure in the JSON, not silently ignored.
CEILINGS_MS = {
    "bbox_query_p95": 5_000,
    "attribute_query_p95": 5_000,
    "page_p95": 5_000,
    "join_p95": 5_000,
    "tile_p95": 5_000,
    "staging_median": 900_000,
}


def _collection(features: list[dict[str, Any]]) -> bytes:
    return json.dumps(
        {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
            "features": features,
        },
        separators=(",", ":"),
    ).encode("utf-8")


def points(count: int, *, dense: bool = False) -> bytes:
    features = []
    columns = max(1, int(math.sqrt(count * 4)))
    for index in range(count):
        row, column = divmod(index, columns)
        properties: dict[str, Any] = {
            "index": index,
            "class": "even" if index % 2 == 0 else "odd",
            "value": (index % 100) / 10.0,
        }
        if dense:
            properties.update(
                {
                    "sample_id": f"X{index:06d}",
                    "stratum": ("a", "b", "c", "d")[index % 4],
                    "reading": 3.5 + (index % 17) * 0.7,
                    "observed": "2026-12-01",
                    "operator": f"holder {index % 11:02d}",
                    "method": "synthetic",
                    "flag": index % 3 == 0,
                    "note": "deterministic dense attribute profile",
                    "series": index % 997,
                    "quality": index % 5,
                }
            )
        features.append(
            {
                "type": "Feature",
                "id": f"p{index:06d}",
                "geometry": {
                    "type": "Point",
                    "coordinates": [
                        round(20.0 + column * 0.0002, 6),
                        round(60.0 + row * 0.0002, 6),
                    ],
                },
                "properties": properties,
            }
        )
    return _collection(features)


def polygons(count: int, *, vertices: int = 4) -> bytes:
    features = []
    columns = 40
    for index in range(count):
        row, column = divmod(index, columns)
        minx = 20.0 + column * 0.002
        miny = 60.0 + row * 0.002
        if vertices <= 4:
            ring = [
                [round(minx, 6), round(miny, 6)],
                [round(minx + 0.0015, 6), round(miny, 6)],
                [round(minx + 0.0015, 6), round(miny + 0.0015, 6)],
                [round(minx, 6), round(miny + 0.0015, 6)],
                [round(minx, 6), round(miny, 6)],
            ]
        else:
            cx, cy = minx + 0.0009, miny + 0.0009
            ring = []
            for step in range(vertices):
                angle = 2.0 * math.pi * step / vertices
                radius = 0.0008 * (1.0 + 0.2 * math.sin(3.0 * angle + index))
                ring.append(
                    [round(cx + radius * math.cos(angle), 7), round(cy + radius * math.sin(angle), 7)]
                )
            ring.append(ring[0])
        features.append(
            {
                "type": "Feature",
                "id": f"b{index:06d}",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {
                    "parcel": index,
                    "use": ("farm", "wood", "urban")[index % 3],
                    "area_hint": round(0.9 + (index % 7) * 0.2, 2),
                },
            }
        )
    return _collection(features)


def lines(count: int, *, vertices: int = 60) -> bytes:
    features = []
    columns = 20
    for index in range(count):
        row, column = divmod(index, columns)
        start_x = 20.0 + column * 0.09
        start_y = 60.0 + row * 0.006
        coordinates = [
            [
                round(start_x + step * (0.08 / vertices), 6),
                round(start_y + 0.0006 * math.sin(step / 7.0 + index), 6),
            ]
            for step in range(vertices)
        ]
        features.append(
            {
                "type": "Feature",
                "id": f"l{index:06d}",
                "geometry": {"type": "LineString", "coordinates": coordinates},
                "properties": {
                    "reach": f"R{index:05d}",
                    "order": 1 + index % 4,
                    "length_hint": vertices,
                },
            }
        )
    return _collection(features)


def zones() -> bytes:
    features = []
    for index in range(16):
        row, column = divmod(index, 4)
        minx = 20.0 + column * 0.02
        miny = 60.0 + row * 0.02
        features.append(
            {
                "type": "Feature",
                "id": f"z{index:02d}",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [minx, miny],
                            [minx + 0.02, miny],
                            [minx + 0.02, miny + 0.02],
                            [minx, miny + 0.02],
                            [minx, miny],
                        ]
                    ],
                },
                "properties": {"zone": f"Z{index:02d}"},
            }
        )
    return _collection(features)


def _percentiles(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"median_ms": None, "p95_ms": None, "min_ms": None, "max_ms": None}
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {
        "median_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[index], 2),
        "min_ms": round(ordered[0], 2),
        "max_ms": round(ordered[-1], 2),
        "repeats": len(ordered),
    }


def _time(fn: Callable[[], Any]) -> tuple[Any, float]:
    started = time.perf_counter()
    value = fn()
    return value, (time.perf_counter() - started) * 1000.0


def _measure(fn: Callable[[], Any], repeats: int = REPEATS) -> dict[str, Any]:
    first_ms: float | None = None
    values: list[float] = []
    result: Any = None
    for attempt in range(repeats):
        result, elapsed = _time(fn)
        if attempt == 0:
            first_ms = elapsed
        else:
            values.append(elapsed)
    summary = _percentiles(values)
    summary["first_ms"] = round(first_ms, 2) if first_ms is not None else None
    return {"timing": summary, "result": result}


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    versions = (
        "(SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
        " WHERE d.slug = :slug)"
    )
    assets = (
        "(SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
        " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)"
    )
    try:
        session.execute(
            text(
                "DELETE FROM lineage WHERE child_type = 'derived_product' AND child_id IN"
                " (SELECT dp.id FROM derived_product dp WHERE dp.source_asset_id IN " + assets + ")"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM derived_adoption WHERE destination_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM derived_product WHERE source_asset_id IN " + assets),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM vector_source_feature WHERE source_id IN"
                " (SELECT vs.id FROM vector_source vs WHERE vs.asset_id IN " + assets + ")"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM vector_profile WHERE asset_id IN " + assets), {"slug": SLUG}
        )
        session.execute(
            text("DELETE FROM vector_source WHERE asset_id IN " + assets), {"slug": SLUG}
        )
        session.execute(
            text("DELETE FROM job_run WHERE job_id IN (SELECT id FROM job WHERE input_asset_id IN " + assets + ")"),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM job WHERE input_asset_id IN " + assets), {"slug": SLUG}
        )
        session.execute(
            text("DELETE FROM validation_report WHERE dataset_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM version_permission WHERE dataset_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM asset WHERE dataset_version_id IN " + versions), {"slug": SLUG}
        )
        session.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug = :slug)"
            ),
            {"slug": SLUG},
        )
        session.execute(text("DELETE FROM dataset WHERE slug = :slug"), {"slug": SLUG})
        session.execute(
            text(
                "DELETE FROM license_permission WHERE license_id IN"
                " (SELECT id FROM license WHERE code = :code)"
            ),
            {"code": LICENCE},
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
        session.execute(
            text(
                "DELETE FROM user_role WHERE user_id IN"
                " (SELECT id FROM user_account WHERE email = :email)"
            ),
            {"email": EMAIL},
        )
        session.execute(text("DELETE FROM user_account WHERE email = :email"), {"email": EMAIL})
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


def _plan(session, sql: str, params: dict[str, Any]) -> dict[str, Any]:
    payload = session.execute(
        text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql), params
    ).scalar_one()
    plan = payload[0] if isinstance(payload, list) else payload
    nodes: list[str] = []
    indexes: list[str] = []
    seq = 0

    def walk(node: Any) -> None:
        nonlocal seq
        if isinstance(node, dict):
            if "Node Type" in node:
                nodes.append(str(node["Node Type"]))
                if node.get("Index Name"):
                    indexes.append(str(node["Index Name"]))
                if node["Node Type"] == "Seq Scan" and node.get("Relation Name") == "vector_source_feature":
                    seq += 1
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(plan["Plan"])
    root = plan["Plan"]
    return {
        "execution_ms": plan.get("Execution Time"),
        "planning_ms": plan.get("Planning Time"),
        "node_types": nodes,
        "index_names": sorted(set(indexes)),
        "seq_scans": seq,
        "shared_hit_blocks": root.get("Shared Hit Blocks"),
        "shared_read_blocks": root.get("Shared Read Blocks"),
        "temp_written_blocks": root.get("Temp Written Blocks"),
    }


def main() -> int:
    settings = get_settings()
    storage = get_storage()
    session = get_session_factory()()
    _purge(session)
    ensure_crs_row(session, 4326)

    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()
    user = User(email=EMAIL, password_hash=hash_password(PASSWORD))
    session.add(user)
    session.flush()
    session.add(UserRole(user_id=user.id, role_name="curator"))
    actor = Actor(id=str(user.id), email=EMAIL, roles=frozenset({"curator"}))

    licence = License(code=LICENCE, name="Synthetic benchmark licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution"):
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))

    dataset = Dataset(
        slug=SLUG,
        title="SYNTHETIC vector benchmark 016 (no real data)",
        domain="physical",
        license_id=licence.id,
    )
    session.add(dataset)
    session.flush()
    version = DatasetVersion(
        dataset_id=dataset.id,
        version_label="bench-1601",
        status="draft",
        access_route="view_only",
        crs_srid=4326,
    )
    session.add(version)
    session.flush()
    session.commit()

    def add_asset(name: str, payload: bytes) -> Asset:
        key = f"bronze/{uuid.uuid4()}/{name}"
        handle = tempfile.NamedTemporaryFile(prefix="bench-16-", suffix=".geojson", delete=False)
        path = Path(handle.name)
        handle.write(payload)
        handle.close()
        try:
            with path.open("rb") as source:
                metadata = storage.put(key, source, content_type="application/geo+json")
        finally:
            path.unlink(missing_ok=True)
        asset = Asset(
            dataset_version_id=version.id,
            role="raw",
            filename=name,
            format="GEOJSON",
            size_bytes=metadata.size,
            sha256=metadata.sha256,
            storage_key=key,
            crs_srid=4326,
            crs_source="header",
            is_immutable=True,
        )
        session.add(asset)
        session.flush()
        return asset

    sizes = tuple(
        int(item)
        for item in (os.environ.get("TERRAMAP_BENCH_SIZES") or ",".join(map(str, ALL_SIZES))).split(",")
        if item.strip()
    )

    versions = session.execute(text("SELECT version(), postgis_full_version()")).one()
    report: dict[str, Any] = {
        "mission": "016",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "machine": {
            "platform": platform.platform(),
            "processor": platform.processor() or platform.machine(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
        },
        "database": {
            "postgresql": versions[0],
            "postgis": versions[1],
            "settings": dict(
                session.execute(
                    text(
                        "SELECT name, setting FROM pg_settings WHERE name IN"
                        " ('work_mem','maintenance_work_mem','shared_buffers',"
                        "'max_parallel_workers_per_gather','effective_cache_size','random_page_cost')"
                    )
                ).all()
            ),
        },
        "config": {
            "vector_staging_batch_size": settings.vector_staging_batch_size,
            "vector_query_timeout_ms": settings.vector_query_timeout_ms,
            "vector_tile_extent": settings.vector_tile_extent,
            "vector_tile_buffer": settings.vector_tile_buffer,
            "vector_tile_max_features": settings.vector_tile_max_features,
            "vector_join_max_candidates": settings.vector_join_max_candidates,
            "repeats": REPEATS,
            "tile_zoom": TILE_ZOOM,
            "ceiling_ms": CEILINGS_MS,
        },
        "method": (
            "Synthetic deterministic features near 20 E 60 N. Latency is median and p95 of"
            " repeated executions; `first_ms` is the first execution after ANALYZE and"
            " represents a statement-cold run, not an operating-system cache reset. No real"
            " dataset, licence or measurement is involved."
        ),
        "profiles": {},
        "failures": [],
    }

    zones_asset = add_asset("zones.geojson", zones())
    session.commit()
    service.stage(session, payload=VectorStageIn(asset_id=zones_asset.id), actor=actor)
    session.commit()
    zone_source = session.scalars(
        select(VectorSource).where(VectorSource.asset_id == zones_asset.id)
    ).one()

    def bbox_of(source: VectorSource) -> list[float]:
        row = session.execute(
            text(
                "SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM"
                " (SELECT ST_Extent(geom)::geometry AS e FROM vector_source_feature"
                " WHERE source_id = :id) AS box"
            ),
            {"id": str(source.id)},
        ).one()
        return [float(row[0]), float(row[1]), float(row[2]), float(row[3])]

    def tile_at(lon: float, lat: float) -> tuple[int, int]:
        n = 1 << TILE_ZOOM
        x = int((lon + 180.0) / 360.0 * n)
        rad = math.radians(lat)
        y = int(
            (1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) / 2.0 * n
        )
        return x, y

    matrix: list[tuple[str, int, str, Callable[[], bytes]]] = []
    for size in sizes:
        matrix.append(("points-simple", size, f"points-simple-{size}.geojson", lambda s=size: points(s)))
    for size in sizes:
        if size <= 100_000:
            matrix.append(
                ("points-dense", size, f"points-dense-{size}.geojson", lambda s=size: points(s, dense=True))
            )
    for size in (1_000, 10_000):
        matrix.append(
            ("polygons-simple", size, f"polygons-simple-{size}.geojson", lambda s=size: polygons(s))
        )
        matrix.append(
            ("polygons-complex", size, f"polygons-complex-{size}.geojson", lambda s=size: polygons(s, vertices=64))
        )
        matrix.append(("lines", size, f"lines-{size}.geojson", lambda s=size: lines(s)))

    for profile, size, name, builder in matrix:
        key = f"{profile}/{size}"
        entry: dict[str, Any] = {"profile": profile, "features": size}
        try:
            payload = builder()
            entry["payload_bytes"] = len(payload)
            asset = add_asset(name, payload)
            session.commit()

            tracemalloc.start()
            _result, stage_ms = _time(
                lambda: service.stage(session, payload=VectorStageIn(asset_id=asset.id), actor=actor)
            )
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            session.commit()
            source = session.scalars(
                select(VectorSource).where(VectorSource.asset_id == asset.id)
            ).one()
            entry["staging_ms"] = round(stage_ms, 2)
            entry["staging_peak_python_bytes"] = peak

            _value, validate_ms = _time(
                lambda: service.validate(session, payload=VectorValidateIn(source_id=source.id), actor=actor)
            )
            session.commit()
            entry["validation_ms"] = round(validate_ms, 2)

            bbox = bbox_of(source)
            centre_lon = (bbox[0] + bbox[2]) / 2.0
            centre_lat = (bbox[1] + bbox[3]) / 2.0
            span_x = max((bbox[2] - bbox[0]) / 20.0, 0.0001)
            span_y = max((bbox[3] - bbox[1]) / 20.0, 0.0001)
            window = [centre_lon - span_x, centre_lat - span_y, centre_lon + span_x, centre_lat + span_y]

            bbox_run = _measure(
                lambda: service.query(
                    session,
                    payload=VectorQueryIn(source_id=source.id, bbox=window, limit=100),
                    actor=actor,
                )
            )
            entry["bbox_query"] = bbox_run["timing"]
            entry["bbox_query"]["returned"] = bbox_run["result"]["count"]
            entry["bbox_query"]["total_in_window"] = bbox_run["result"]["total"]
            entry["bbox_plan"] = _plan(
                session,
                "SELECT id FROM vector_source_feature WHERE source_id = :source"
                " AND geom && ST_MakeEnvelope(:minx,:miny,:maxx,:maxy,4326)",
                {
                    "source": str(source.id),
                    "minx": window[0],
                    "miny": window[1],
                    "maxx": window[2],
                    "maxy": window[3],
                },
            )

            attribute_run = _measure(
                lambda: service.query(
                    session,
                    payload=VectorQueryIn(
                        source_id=source.id,
                        filters=[{"column": "index", "op": "gte", "value": max(0, size - 100)}]
                        if profile.startswith("points")
                        else [{"column": "parcel", "op": "gte", "value": max(0, size - 100)}]
                        if profile.startswith("polygons")
                        else [{"column": "order", "op": "gte", "value": 2}],
                        limit=100,
                    ),
                    actor=actor,
                )
            )
            entry["attribute_query"] = attribute_run["timing"]
            entry["attribute_query"]["total"] = attribute_run["result"]["total"]

            page_run = _measure(
                lambda: service.query(
                    session,
                    payload=VectorQueryIn(
                        source_id=source.id, limit=100, offset=0, include_geometry=False
                    ),
                    actor=actor,
                )
            )
            entry["page"] = page_run["timing"]
            entry["page"]["returned"] = page_run["result"]["count"]

            join_run = _measure(
                lambda: service.join(
                    session,
                    payload=VectorJoinIn(
                        source_id=source.id, target_id=zone_source.id, predicate="intersects", limit=100
                    ),
                    actor=actor,
                ),
                repeats=3,
            )
            entry["join_intersects"] = join_run["timing"]
            entry["join_intersects"]["total"] = join_run["result"]["total"]
            entry["join_intersects"]["candidate_pairs"] = join_run["result"]["candidate_pairs"]
            entry["join_plan"] = _plan(
                session,
                "SELECT count(*) FROM vector_source_feature s JOIN vector_source_feature t"
                " ON t.source_id = :target AND t.geom && s.geom AND ST_Intersects(t.geom, s.geom)"
                " WHERE s.source_id = :source",
                {"source": str(source.id), "target": str(zone_source.id)},
            )

            if profile.startswith("points"):
                nearest_run = _measure(
                    lambda: service.join(
                        session,
                        payload=VectorJoinIn(
                            source_id=source.id,
                            target_id=zone_source.id,
                            predicate="nearest",
                            limit=50,
                        ),
                        actor=actor,
                    ),
                    repeats=3,
                )
                entry["join_nearest"] = nearest_run["timing"]

            tx, ty = tile_at(centre_lon, centre_lat)
            tile_run = _measure(
                lambda: render_tile(
                    session,
                    source=source,
                    layer_slug="bench-tile",
                    version_label=version.version_label,
                    z=TILE_ZOOM,
                    x=tx,
                    y=ty,
                    min_zoom=0,
                    max_zoom=18,
                    settings=settings,
                )
            )
            tile = tile_run["result"]
            entry["tile"] = tile_run["timing"]
            entry["tile"].update(
                {
                    "zxy": [TILE_ZOOM, tx, ty],
                    "features": tile.feature_count,
                    "bytes": len(tile.body),
                    "etag": tile.etag,
                    "tags": tile.tags,
                }
            )

            footprint = session.execute(
                text(
                    "SELECT pg_total_relation_size('vector_source_feature'),"
                    " pg_relation_size('vector_source_feature'),"
                    " pg_indexes_size('vector_source_feature')"
                )
            ).one()
            entry["table"] = {
                "total_bytes": int(footprint[0]),
                "heap_bytes": int(footprint[1]),
                "index_bytes": int(footprint[2]),
                "rows_for_source": source.feature_count,
            }

            checks = {
                "bbox_query_p95": entry["bbox_query"]["p95_ms"],
                "attribute_query_p95": entry["attribute_query"]["p95_ms"],
                "page_p95": entry["page"]["p95_ms"],
                "join_p95": entry["join_intersects"]["p95_ms"],
                "tile_p95": entry["tile"]["p95_ms"],
                "staging_median": entry["staging_ms"],
            }
            entry["ceiling_checks"] = {
                name: {"value": value, "ceiling": CEILINGS_MS[name], "passed": value is not None and value <= CEILINGS_MS[name]}
                for name, value in checks.items()
            }
            for name, check in entry["ceiling_checks"].items():
                if not check["passed"]:
                    report["failures"].append(f"{key}: {name} {check['value']} > {check['ceiling']}")
            entry["ok"] = not any(not item["passed"] for item in entry["ceiling_checks"].values())
        except AppError as error:
            entry["error"] = {"code": error.code, "message": error.message}
            entry["ok"] = False
            session.rollback()
        except Exception as error:  # noqa: BLE001 - a failed profile is a recorded result
            entry["error"] = {"code": type(error).__name__, "message": str(error)[:500]}
            entry["ok"] = False
            session.rollback()
        report["profiles"][key] = entry
        print(key, json.dumps({k: entry.get(k) for k in ("staging_ms", "bbox_query", "join_intersects")})[:240])

    QUALITY.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    REPORT_MD.write_text(_markdown(report), encoding="utf-8")
    print(f"report: {REPORT_JSON}")
    print(f"report: {REPORT_MD}")
    if report["failures"]:
        print("ceiling failures:")
        for item in report["failures"]:
            print("  " + item)
    session.close()
    return 0


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Mission 016 vector benchmark",
        "",
        f"Generated: {report['generated_at']}",
        "",
        "Synthetic deterministic data only. No real dataset, licence or measurement is involved.",
        "",
        "## Environment",
        "",
        f"- Platform: {report['machine']['platform']}",
        f"- Python: {report['machine']['python']}",
        f"- CPUs: {report['machine']['cpu_count']}",
        f"- PostgreSQL: {report['database']['postgresql']}",
        f"- PostGIS: {report['database']['postgis'][:80]}",
        f"- Settings: {json.dumps(report['database']['settings'])}",
        "",
        "## Method",
        "",
        report["method"],
        "",
        "## Results",
        "",
        "| Profile | Features | Stage ms | Validate ms | BBox p95 ms | Attribute p95 ms | Page p95 ms | Intersects join p95 ms | Candidates | Nearest p95 ms | Tile p95 ms | Tile features | Tile bytes |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, entry in report["profiles"].items():
        if "error" in entry:
            lines.append(f"| {key} | {entry.get('features')} | failed: {entry['error']['code']} | | | | | | | | | | |")
            continue

        def fmt(section: str, field: str = "p95_ms") -> str:
            value = (entry.get(section) or {}).get(field)
            return "" if value is None else str(value)

        lines.append(
            "| {key} | {features} | {stage} | {validate} | {bbox} | {attribute} | {page} | {join} | {candidates} | {nearest} | {tile} | {tile_features} | {tile_bytes} |".format(
                key=key,
                features=entry["features"],
                stage=entry.get("staging_ms", ""),
                validate=entry.get("validation_ms", ""),
                bbox=fmt("bbox_query"),
                attribute=fmt("attribute_query"),
                page=fmt("page"),
                join=fmt("join_intersects"),
                candidates=entry.get("join_intersects", {}).get("candidate_pairs", ""),
                nearest=fmt("join_nearest"),
                tile=fmt("tile"),
                tile_features=entry.get("tile", {}).get("features", ""),
                tile_bytes=entry.get("tile", {}).get("bytes", ""),
            )
        )
    lines += [
        "",
        "## Query plans",
        "",
        "| Profile | BBox nodes | BBox index | BBox seq scans | Join nodes | Join index | Join shared hit / read blocks |",
        "| --- | --- | --- | ---: | --- | --- | --- |",
    ]
    for key, entry in report["profiles"].items():
        if "error" in entry:
            continue
        bbox_plan = entry.get("bbox_plan") or {}
        join_plan = entry.get("join_plan") or {}
        lines.append(
            f"| {key} | {', '.join(bbox_plan.get('node_types', []))} | {', '.join(bbox_plan.get('index_names', []))} | "
            f"{bbox_plan.get('seq_scans', '')} | {', '.join(join_plan.get('node_types', []))} | "
            f"{', '.join(join_plan.get('index_names', []))} | "
            f"{join_plan.get('shared_hit_blocks', '')} / {join_plan.get('shared_read_blocks', '')} |"
        )
    lines += [
        "",
        "## Ceiling checks",
        "",
        "Every profile is compared with the configured absolute ceilings. A result above a",
        "ceiling is listed here and in the JSON `failures` array; it is not hidden.",
        "",
        f"- Failures: {len(report['failures'])}",
    ]
    for item in report["failures"]:
        lines.append(f"  - {item}")
    lines += [
        "",
        "## Limits of this measurement",
        "",
        "- Latency is wall-clock on one machine. It is comparable between runs with the same",
        "  data and configuration; it is not a portable service-level guarantee.",
        "- `first_ms` is a statement-cold run after ANALYZE. The operating-system page cache",
        "  was not reset, so a truly cold read is not measured.",
        "- A join that exceeds the query timeout is recorded as an error for that profile,",
        "  with the limit named in the error code.",
        "",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
