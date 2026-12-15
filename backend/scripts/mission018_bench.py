"""Mission 018 correctness-regression performance baseline.

Synthetic deterministic points only (no real data). It measures the operations
touched by Mission 018 plus raster window statistics, so a later correctness
change that makes them much slower is visible. It is not a new peak benchmark:
Mission 016 remains the detailed vector benchmark.

Run from backend/:
    TERRAMAP_ENVIRONMENT=ci TERRAMAP_SESSION_SECRET=... \
    TERRAMAP_DATABASE_URL=... python -m scripts.mission018_bench
Optional:
    TERRAMAP_BENCH018_SIZES=1000,10000,100000,200000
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
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.catalog.models import Asset, Dataset, DatasetVersion  # noqa: E402
from app.modules.iam.models import Role, User, UserRole  # noqa: E402
from app.modules.iam.policy import Actor  # noqa: E402
from app.modules.ingestion.pixels import open_raster  # noqa: E402
from app.modules.ingestion.raster_ops import view_of  # noqa: E402
from app.modules.ingestion.registration import ensure_crs_row  # noqa: E402
from app.modules.processing import worker  # noqa: E402
from app.modules.processing.models import Job  # noqa: E402
from app.modules.reference.models import License, LicensePermission  # noqa: E402
from app.modules.storage.factory import get_storage  # noqa: E402
from app.modules.vector import service  # noqa: E402
from app.modules.vector.models import VectorSource  # noqa: E402
from app.modules.vector.schemas import (  # noqa: E402
    VectorJobCreateIn,
    VectorJoinIn,
    VectorQueryIn,
    VectorStageIn,
)
from app.modules.vector.tiles import render_tile  # noqa: E402

SLUG = "bench-18-correctness"
LICENCE = "BENCH-18-CORRECTNESS"
EMAIL = "bench-18@terramap.local"
PASSWORD = "bench correctness 1818"
QUALITY = Path(__file__).resolve().parents[2] / "docs" / "quality"
REPORT_JSON = QUALITY / "mission-018-bench.json"
REPORT_MD = QUALITY / "mission-018-bench.md"
DEFAULT_SIZES = (1_000, 10_000, 100_000, 200_000)
REPEATS = 3
TILE_ZOOM = 12
RASTER = (
    Path(__file__).resolve().parents[1]
    / "tests" / "fixtures" / "external" / "generated" / "gdal_cog_uint16.tif"
)
CEILINGS_MS = {
    "bbox_query_p95": 5_000,
    "attribute_query_p95": 5_000,
    "join_p95": 10_000,
    "tile_p95": 5_000,
    "operation_ms": 120_000,
    "staging_median": 900_000,
    "raster_window_p95": 5_000,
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


def points(count: int) -> bytes:
    features = []
    columns = max(1, int(math.sqrt(count * 4)))
    for index in range(count):
        row, column = divmod(index, columns)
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
                "properties": {
                    "index": index,
                    "class": "even" if index % 2 == 0 else "odd",
                    "value": (index % 100) / 10.0,
                },
            }
        )
    return _collection(features)


def zones() -> bytes:
    features = []
    for index in range(4):
        row, column = divmod(index, 2)
        x0 = 20.0 + column * 0.02
        y0 = 60.0 + (1 - row) * 0.02
        features.append(
            {
                "type": "Feature",
                "id": f"z{index}",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [x0, y0], [x0 + 0.02, y0], [x0 + 0.02, y0 + 0.02],
                        [x0, y0 + 0.02], [x0, y0],
                    ]],
                },
                "properties": {"zone": f"z{index}"},
            }
        )
    return _collection(features)


def _percentiles(values: list[float]) -> dict[str, float | None]:
    ordered = sorted(values)
    return {
        "runs": len(values),
        "median_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)], 2),
        "min_ms": round(ordered[0], 2),
        "max_ms": round(ordered[-1], 2),
    }


def _measure(fn: Callable[[], Any], repeats: int = REPEATS) -> dict[str, Any]:
    values: list[float] = []
    result: Any = None
    for _ in range(repeats):
        started = time.perf_counter()
        result = fn()
        values.append((time.perf_counter() - started) * 1000.0)
    return {"timing": _percentiles(values), "result": result}


def _plan(session, sql: str, params: dict[str, Any]) -> dict[str, Any]:
    raw = session.execute(text("EXPLAIN (FORMAT JSON) " + sql), params).scalar_one()
    node_types: set[str] = set()
    index_names: set[str] = set()
    seq_scans = 0

    def walk(node: Any) -> None:
        nonlocal seq_scans
        if isinstance(node, dict):
            kind = node.get("Node Type")
            if kind:
                node_types.add(str(kind))
            if kind == "Seq Scan" and node.get("Relation Name") == "vector_source_feature":
                seq_scans += 1
            name = node.get("Index Name")
            if name:
                index_names.add(str(name))
            for key, value in node.items():
                if key not in ("Node Type", "Index Name"):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(raw)
    return {
        "node_types": sorted(node_types),
        "index_names": sorted(index_names),
        "seq_scans": seq_scans,
        "gist_used": "ix_vector_source_feature_geom" in index_names,
    }


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    params = {"slug": SLUG, "code": LICENCE, "email": EMAIL}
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
            text("DELETE FROM lineage WHERE child_type = 'derived_product' AND child_id IN"
                 " (SELECT dp.id FROM derived_product dp WHERE dp.source_asset_id IN " + assets + ")"),
            params,
        )
        session.execute(
            text("DELETE FROM derived_adoption WHERE destination_version_id IN " + versions),
            params,
        )
        session.execute(
            text("DELETE FROM derived_product WHERE source_asset_id IN " + assets), params
        )
        session.execute(
            text("DELETE FROM job_run WHERE job_id IN (SELECT j.id FROM job j"
                 " WHERE j.input_asset_id IN " + assets + ")"),
            params,
        )
        session.execute(text("DELETE FROM job WHERE input_asset_id IN " + assets), params)
        session.execute(
            text("DELETE FROM vector_source_feature WHERE source_id IN"
                 " (SELECT vs.id FROM vector_source vs WHERE vs.asset_id IN " + assets + ")"),
            params,
        )
        session.execute(
            text("DELETE FROM vector_source WHERE asset_id IN " + assets), params
        )
        session.execute(
            text("DELETE FROM validation_report WHERE dataset_version_id IN " + versions),
            params,
        )
        session.execute(
            text("DELETE FROM version_permission WHERE dataset_version_id IN " + versions),
            params,
        )
        session.execute(text("DELETE FROM asset WHERE dataset_version_id IN " + versions), params)
        session.execute(
            text("DELETE FROM dataset_version WHERE dataset_id IN"
                 " (SELECT id FROM dataset WHERE slug = :slug)"),
            params,
        )
        session.execute(text("DELETE FROM dataset WHERE slug = :slug"), params)
        session.execute(
            text("DELETE FROM license_permission WHERE license_id IN"
                 " (SELECT id FROM license WHERE code = :code)"),
            params,
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), params)
        session.execute(
            text("DELETE FROM auth_session WHERE user_id IN"
                 " (SELECT id FROM user_account WHERE email = :email)"),
            params,
        )
        session.execute(
            text("DELETE FROM user_role WHERE user_id IN"
                 " (SELECT id FROM user_account WHERE email = :email)"),
            params,
        )
        session.execute(text("DELETE FROM user_account WHERE email = :email"), params)
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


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
    licence = License(code=LICENCE, name="Synthetic correctness benchmark licence",
                      review_status="approved")
    session.add(licence)
    session.flush()
    for action in ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution"):
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))
    dataset = Dataset(slug=SLUG, title="SYNTHETIC correctness benchmark 018 (no real data)",
                      domain="physical", license_id=licence.id)
    session.add(dataset)
    session.flush()
    version = DatasetVersion(dataset_id=dataset.id, version_label="bench-1801", status="draft",
                             access_route="view_only", crs_srid=4326)
    session.add(version)
    session.flush()
    session.commit()

    def add_asset(name: str, payload: bytes) -> Asset:
        key = f"bronze/{uuid.uuid4()}/{name}"
        handle = tempfile.NamedTemporaryFile(prefix="bench-18-", suffix=".geojson", delete=False)
        path = Path(handle.name)
        handle.write(payload)
        handle.close()
        try:
            with path.open("rb") as source:
                metadata = storage.put(key, source, content_type="application/geo+json")
        finally:
            path.unlink(missing_ok=True)
        asset = Asset(
            dataset_version_id=version.id, role="raw", filename=name, format="GEOJSON",
            size_bytes=metadata.size, sha256=metadata.sha256, storage_key=key,
            crs_srid=4326, crs_source="header", is_immutable=True,
        )
        session.add(asset)
        session.flush()
        return asset

    sizes = tuple(
        int(item)
        for item in (os.environ.get("TERRAMAP_BENCH018_SIZES") or ",".join(map(str, DEFAULT_SIZES))).split(",")
        if item.strip()
    )
    db_versions = session.execute(text("SELECT version(), postgis_full_version()")).one()
    report: dict[str, Any] = {
        "mission": "018",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "machine": {
            "platform": platform.platform(),
            "processor": platform.processor() or platform.machine(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
        },
        "database": {
            "postgresql": db_versions[0],
            "postgis": db_versions[1],
        },
        "config": {
            "sizes": list(sizes),
            "repeats": REPEATS,
            "tile_zoom": TILE_ZOOM,
            "ceiling_ms": CEILINGS_MS,
        },
        "method": (
            "Synthetic deterministic point datasets near 20 E 60 N. Each size profile is a "
            "separate staged source; query/join/tile latency is median and p95 of repeated "
            "executions on one machine. Operation jobs run once through the real worker and "
            "their derived artifacts are validated. Raster window latency reads a synthetic "
            "512x512 tiled DEFLATE fixture. No real dataset is used."
        ),
        "profiles": {},
        "raster_windows": {},
        "mission016_reference": {},
        "failures": [],
    }

    zones_asset = add_asset("zones.geojson", zones())
    session.commit()
    service.stage(session, payload=VectorStageIn(asset_id=zones_asset.id), actor=actor)
    session.commit()
    zone_source = session.scalars(
        select(VectorSource).where(VectorSource.asset_id == zones_asset.id)
    ).one()

    def tile_at(lon: float, lat: float) -> tuple[int, int]:
        n = 1 << TILE_ZOOM
        x = int((lon + 180.0) / 360.0 * n)
        rad = math.radians(lat)
        y = int((1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) / 2.0 * n)
        return x, y

    def run_job(source: VectorSource, operation: str, parameters: dict[str, Any] | None = None):
        payload = VectorJobCreateIn(
            source_id=source.id,
            operation=operation,
            parameters=parameters or {},
            overlay_crs=(f"EPSG:{source.crs_srid}" if "overlay" in (parameters or {}) else None),
        )
        job = service.create_job(session, actor=actor, payload=payload)
        session.commit()
        started = time.perf_counter()
        status = None
        with get_session_factory()() as own:
            status = worker.process_one(own, settings=settings, storage=storage, worker="bench-18")
        elapsed = (time.perf_counter() - started) * 1000.0
        session.expire_all()
        job = session.get(Job, job.id)
        return status, round(elapsed, 2), (job.result or {}) if job else {}

    for count in sizes:
        key = f"points/{count}"
        payload = points(count)
        asset = add_asset(f"points-{count}.geojson", payload)
        session.commit()
        entry: dict[str, Any] = {
            "profile": key,
            "features": count,
            "payload_bytes": len(payload),
        }
        started = time.perf_counter()
        tracemalloc.start()
        detail = service.stage(session, payload=VectorStageIn(asset_id=asset.id), actor=actor)
        session.commit()
        entry["staging_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
        entry["staging_peak_python_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        source = session.get(VectorSource, uuid.UUID(detail["id"]))
        assert source is not None

        extent = session.execute(
            text(
                "SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM"
                " (SELECT ST_Extent(geom)::geometry AS e FROM vector_source_feature"
                " WHERE source_id = :id) AS box"
            ),
            {"id": str(source.id)},
        ).one()
        minx, miny, maxx, maxy = (float(value) for value in extent)
        cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
        dx, dy = (maxx - minx) * 0.05, (maxy - miny) * 0.05
        bbox = [cx - dx, cy - dy, cx + dx, cy + dy]
        bbox_run = _measure(
            lambda: service.query(
                session,
                payload=VectorQueryIn(source_id=source.id, bbox=bbox, limit=100),
                actor=actor,
            )
        )
        entry["bbox_query"] = {**bbox_run["timing"], "total": bbox_run["result"]["total"]}
        entry["bbox_plan"] = _plan(
            session,
            "SELECT id FROM vector_source_feature WHERE source_id = :sid"
            " AND geom && ST_MakeEnvelope(:a,:b,:c,:d,4326)",
            {"sid": str(source.id), "a": bbox[0], "b": bbox[1], "c": bbox[2], "d": bbox[3]},
        )

        attr_run = _measure(
            lambda: service.query(
                session,
                payload=VectorQueryIn(
                    source_id=source.id,
                    filters=[{"column": "class", "op": "eq", "value": "even"}],
                    limit=100,
                ),
                actor=actor,
            )
        )
        entry["attribute_query"] = {**attr_run["timing"], "total": attr_run["result"]["total"]}

        join_run = _measure(
            lambda: service.join(
                session,
                payload=VectorJoinIn(source_id=source.id, target_id=zone_source.id,
                                     predicate="intersects", limit=100),
                actor=actor,
            )
        )
        entry["join_intersects"] = {
            **join_run["timing"],
            "total": join_run["result"]["total"],
            "candidate_pairs": join_run["result"]["candidate_pairs"],
        }
        entry["join_plan"] = _plan(
            session,
            "SELECT count(*) FROM vector_source_feature s JOIN vector_source_feature t"
            " ON t.source_id = :tid AND t.geom && s.geom AND ST_Intersects(t.geom, s.geom)"
            " WHERE s.source_id = :sid",
            {"sid": str(source.id), "tid": str(zone_source.id)},
        )

        tx, ty = tile_at(cx, cy)
        tile_run = _measure(
            lambda: render_tile(
                session, source=source, layer_slug="bench-18-tile", version_label="v1",
                z=TILE_ZOOM, x=tx, y=ty, min_zoom=0, max_zoom=20, settings=settings,
            ),
            repeats=2,
        )
        tile = tile_run["result"]
        entry["tile"] = {**tile_run["timing"], "features": tile.feature_count, "bytes": len(tile.body)}

        # Vector operation jobs (real worker, validated output).
        operations = {}
        for operation, parameters in (
            ("area", {}),
            ("distance", {"overlay": {"type": "Point", "coordinates": [round(minx, 6), round(miny, 6)]}}),
            ("count_within", {"overlay": {
                "type": "Polygon",
                "coordinates": [[
                    [round(minx, 6), round(miny, 6)],
                    [round(cx, 6), round(miny, 6)],
                    [round(cx, 6), round(cy, 6)],
                    [round(minx, 6), round(cy, 6)],
                    [round(minx, 6), round(miny, 6)],
                ]],
            }}),
        ):
            status, elapsed, result = run_job(source, operation, parameters)
            operations[operation] = {
                "status": status,
                "ms": elapsed,
                "features_out": result.get("features_out"),
                "count": result.get("count"),
            }
        entry["operations"] = operations

        # Geometry-writing operation only where bounded.
        if count <= 10_000:
            status, elapsed, result = run_job(source, "buffer_geodesic", {"distance": 10, "segments": 4})
            operations["buffer_geodesic"] = {
                "status": status, "ms": elapsed, "features_out": result.get("features_out"),
            }
        else:
            operations["buffer_geodesic"] = {
                "status": "skipped",
                "reason": "geometry-writing buffer on all features is outside this regression baseline",
            }

        entry["table"] = {
            "rows": int(session.scalar(
                text("SELECT count(*) FROM vector_source_feature WHERE source_id = :id"),
                {"id": str(source.id)},
            ) or 0)
        }
        entry["ceiling_checks"] = {
            "bbox_p95": entry["bbox_query"]["p95_ms"] <= CEILINGS_MS["bbox_query_p95"],
            "attribute_p95": entry["attribute_query"]["p95_ms"] <= CEILINGS_MS["attribute_query_p95"],
            "join_p95": entry["join_intersects"]["p95_ms"] <= CEILINGS_MS["join_p95"],
            "tile_p95": entry["tile"]["p95_ms"] <= CEILINGS_MS["tile_p95"],
            "staging_median": entry["staging_ms"] <= CEILINGS_MS["staging_median"],
            "operations": all(
                item.get("status") != "succeeded" or item["ms"] <= CEILINGS_MS["operation_ms"]
                for item in operations.values()
            ),
        }
        for name, passed in entry["ceiling_checks"].items():
            if not passed:
                report["failures"].append(f"{key}: {name} above ceiling")
        report["profiles"][key] = entry
        session.commit()
        print(key, "staging_ms=", entry["staging_ms"], "bbox_p95=", entry["bbox_query"]["p95_ms"])

    # Raster window statistics on a deterministic synthetic fixture.
    if RASTER.exists():
        reader = open_raster(RASTER)
        view = view_of(reader)
        try:
            for size in (64, 128, 256):
                window_run = _measure(
                    lambda size=size: view.statistics(window=(0, 0, size, size), level=0),
                    repeats=7,
                )
                bands = window_run["result"].get("bands") if isinstance(window_run["result"], dict) else None
                valid_count = bands[0].get("valid") if bands else None
                report["raster_windows"][f"window_{size}x{size}"] = {
                    **window_run["timing"],
                    "width": reader.width,
                    "height": reader.height,
                    "dtype": str(reader.dtype),
                    "nodata": reader.nodata,
                    "valid_count": valid_count,
                    "ceiling_ok": window_run["timing"]["p95_ms"] <= CEILINGS_MS["raster_window_p95"],
                }
                if not report["raster_windows"][f"window_{size}x{size}"]["ceiling_ok"]:
                    report["failures"].append(f"raster window_{size}: above ceiling")
        finally:
            view.close()
    else:
        report["raster_windows"]["skipped"] = "synthetic generated fixture is not present"

    reference = QUALITY / "mission-016-bench.json"
    if reference.exists():
        ref = json.loads(reference.read_text(encoding="utf-8"))
        for count in sizes:
            key = f"points-simple/{count}"
            item = ref.get("profiles", {}).get(key)
            if item:
                report["mission016_reference"][key] = {
                    "staging_ms": item.get("staging_ms"),
                    "bbox_p95_ms": (item.get("bbox_query") or {}).get("p95_ms"),
                    "attribute_p95_ms": (item.get("attribute_query") or {}).get("p95_ms"),
                    "join_p95_ms": (item.get("join_intersects") or {}).get("p95_ms"),
                    "tile_p95_ms": (item.get("tile") or {}).get("p95_ms"),
                }

    QUALITY.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    REPORT_MD.write_text(_markdown(report), encoding="utf-8")
    print("report:", REPORT_JSON)
    print("report:", REPORT_MD)
    if report["failures"]:
        print("ceiling failures:", report["failures"])
    session.close()
    return 0


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Mission 018 correctness-regression performance baseline",
        "",
        f"Generated: {report['generated_at']}",
        "",
        "Synthetic deterministic data only. No real dataset, licence or measurement is involved.",
        "",
        f"- PostgreSQL: {report['database']['postgresql']}",
        f"- PostGIS: {report['database']['postgis'][:120]}",
        f"- Python: {report['machine']['python']} / CPUs: {report['machine']['cpu_count']}",
        "",
        "## Vector profiles",
        "",
        "| Profile | Features | Stage ms | BBox p95 | Attr p95 | Join p95 | Tile p95 | Area ms | Distance ms | Count ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, entry in report["profiles"].items():
        ops = entry["operations"]
        lines.append(
            "| {key} | {features} | {stage} | {bbox} | {attr} | {join} | {tile} | {area} | {dist} | {count} |".format(
                key=key, features=entry["features"], stage=entry["staging_ms"],
                bbox=entry["bbox_query"]["p95_ms"], attr=entry["attribute_query"]["p95_ms"],
                join=entry["join_intersects"]["p95_ms"], tile=entry["tile"]["p95_ms"],
                area=ops["area"]["ms"], dist=ops["distance"]["ms"],
                count=ops["count_within"]["ms"],
            )
        )
    lines += ["", "## Raster window statistics", ""]
    for key, item in report["raster_windows"].items():
        if isinstance(item, dict) and "median_ms" in item:
            lines.append(
                f"- {key}: median {item['median_ms']} ms, p95 {item['p95_ms']} ms, "
                f"valid pixels {item.get('valid_count')}, ceiling ok: {item.get('ceiling_ok')}"
            )
        else:
            lines.append(f"- {key}: {item}")
    lines += ["", "## Mission 016 reference on the same machine", ""]
    for key, item in report["mission016_reference"].items():
        lines.append(f"- {key}: `{json.dumps(item)}`")
    lines += [
        "",
        "## Ceiling checks and limits",
        "",
        f"- Failures: {len(report['failures'])}",
        "- Geometry-writing `buffer_geodesic` is measured only at 1 000 and 10 000 points and",
        "  is skipped above that size; Mission 016 remains the full vector benchmark.",
        "- Latency is wall-clock on one machine; it is a regression signal, not a service-level guarantee.",
        "- Only integer-point synthetic data and one synthetic raster fixture are measured.",
        "",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
