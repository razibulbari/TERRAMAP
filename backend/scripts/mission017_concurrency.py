"""Mission 017 concurrency, contention, failure and recovery test.

Runs the same read and write paths the API uses (staging, validation, attribute
query, bounding-box query, page retrieval, spatial join, MVT render, vector job)
against a synthetic dataset, with 1, 2, 4 and 8 concurrent users. It measures
throughput, latency percentiles, error rate, database connections, lock waits,
temporary disk use and cache hit ratio. Then it runs four failure and recovery
checks.

Synthetic data only: points near 20 E 60 N. No real dataset, licence or
measurement is involved. Nothing here reads or writes a real dataset, and the
scratch rows carry the `bench-17-concurrency` slug.

Run from `backend/` with the test database:
    TERRAMAP_ENVIRONMENT=local python -m scripts.mission017_concurrency
    TERRAMAP_CONCURRENCY_USERS=1,2 TERRAMAP_CONCURRENCY_SECONDS=5 \
        python -m scripts.mission017_concurrency
"""

from __future__ import annotations

import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.catalog.models import Asset, Dataset, DatasetVersion  # noqa: E402
from app.modules.iam.models import Role, User, UserRole  # noqa: E402
from app.modules.iam.policy import Actor  # noqa: E402
from app.modules.ingestion.registration import ensure_crs_row  # noqa: E402
from app.modules.processing import worker  # noqa: E402
from app.modules.processing.models import DerivedProduct, Job  # noqa: E402
from app.modules.reference.models import License, LicensePermission  # noqa: E402
from app.modules.storage.factory import get_storage  # noqa: E402
from app.modules.vector import service  # noqa: E402
from app.modules.vector.schemas import (  # noqa: E402
    VectorJoinIn,
    VectorJobCreateIn,
    VectorQueryIn,
    VectorStageIn,
    VectorValidateIn,
)
from app.modules.vector.tiles import render_tile  # noqa: E402

SLUG = "bench-17-concurrency"
LICENCE = "BENCH-17-CONCURRENCY"
EMAIL = "bench-17@terramap.local"
PASSWORD = "bench concurrency 1717"
QUALITY = Path(__file__).resolve().parents[2] / "docs" / "quality"
REPORT = QUALITY / "mission-017-concurrency.json"

FEATURES = int(os.environ.get("TERRAMAP_CONCURRENCY_FEATURES") or 50_000)
USERS = tuple(
    int(item)
    for item in (os.environ.get("TERRAMAP_CONCURRENCY_USERS") or "1,2,4,8").split(",")
    if item.strip()
)
SECONDS = float(os.environ.get("TERRAMAP_CONCURRENCY_SECONDS") or 20.0)
TILE_ZOOM = 12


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
    columns = max(1, int((count * 4) ** 0.5))
    for index in range(count):
        row, column = divmod(index, columns)
        features.append(
            {
                "type": "Feature",
                "id": f"p{index:06d}",
                "geometry": {
                    "type": "Point",
                    "coordinates": [
                        round(20.0 + column * 0.0004, 6),
                        round(60.0 + row * 0.0004, 6),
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
    for index in range(16):
        row, column = divmod(index, 4)
        minx = 20.0 + column * 0.03
        miny = 60.0 + row * 0.03
        features.append(
            {
                "type": "Feature",
                "id": f"z{index:03d}",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [round(minx, 6), round(miny, 6)],
                            [round(minx + 0.024, 6), round(miny, 6)],
                            [round(minx + 0.024, 6), round(miny + 0.024, 6)],
                            [round(minx, 6), round(miny + 0.024, 6)],
                            [round(minx, 6), round(miny, 6)],
                        ]
                    ],
                },
                "properties": {"zone": index},
            }
        )
    return _collection(features)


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
            text("DELETE FROM derived_product WHERE source_asset_id IN " + assets), {"slug": SLUG}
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
        session.execute(text("DELETE FROM vector_source WHERE asset_id IN " + assets), {"slug": SLUG})
        session.execute(
            text("DELETE FROM job_run WHERE job_id IN (SELECT id FROM job WHERE input_asset_id IN " + assets + ")"),
            {"slug": SLUG},
        )
        session.execute(text("DELETE FROM job WHERE input_asset_id IN " + assets), {"slug": SLUG})
        session.execute(
            text("DELETE FROM validation_report WHERE dataset_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM version_permission WHERE dataset_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(text("DELETE FROM asset WHERE dataset_version_id IN " + versions), {"slug": SLUG})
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


def _percentiles(values: list[float]) -> dict[str, float]:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    count = len(ordered)

    def at(share: float) -> float:
        index = min(count - 1, max(0, int(round(share * (count - 1)))))
        return round(ordered[index], 2)

    return {
        "count": count,
        "median": round(statistics.median(ordered), 2),
        "p95": at(0.95),
        "p99": at(0.99),
        "min": round(ordered[0], 2),
        "max": round(ordered[-1], 2),
    }


def _db_counters(session) -> dict[str, Any]:
    session.rollback()  # leave the open transaction so the statistics are current
    row = session.execute(
        text(
            "SELECT sum(blks_hit) AS hit, sum(blks_read) AS read,"
            " sum(temp_bytes) AS temp_bytes, sum(xact_commit) AS commits,"
            " sum(xact_rollback) AS rollbacks FROM pg_stat_database"
        )
    ).one()
    activity = session.execute(
        text(
            "SELECT count(*) AS total,"
            " count(*) FILTER (WHERE state = 'active') AS active,"
            " count(*) FILTER (WHERE wait_event_type = 'Lock') AS lock_waiting,"
            " max(backend_start) AS newest FROM pg_stat_activity"
        )
    ).one()
    locks = session.execute(
        text(
            "SELECT count(*) FILTER (WHERE NOT granted) AS waiting,"
            " count(*) AS total FROM pg_locks"
        )
    ).one()
    return {
        "blks_hit": int(row.hit or 0),
        "blks_read": int(row.read or 0),
        "temp_bytes": int(row.temp_bytes or 0),
        "commits": int(row.commits or 0),
        "rollbacks": int(row.rollbacks or 0),
        "connections": int(activity.total),
        "active": int(activity.active),
        "lock_waiting": int(activity.lock_waiting),
        "locks_waiting": int(locks.waiting),
        "locks_total": int(locks.total),
    }


def _delta(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    result = {key: after[key] - before[key] for key in ("blks_hit", "blks_read", "temp_bytes", "commits", "rollbacks")}
    reads = result["blks_read"]
    hits = result["blks_hit"]
    total = hits + reads
    result["cache_hit_ratio"] = round(hits / total, 4) if total else None
    result["peak_connections"] = after["connections"]
    result["peak_active"] = after["active"]
    result["peak_lock_waiting"] = max(before["lock_waiting"], after["lock_waiting"])
    result["peak_locks_waiting"] = max(before["locks_waiting"], after["locks_waiting"])
    return result


def _sample(session) -> dict[str, Any]:
    """One observation of connections, activity and lock waits."""
    session.rollback()
    activity = session.execute(
        text(
            "SELECT count(*) AS total,"
            " count(*) FILTER (WHERE state = 'active') AS active,"
            " count(*) FILTER (WHERE wait_event_type = 'Lock') AS lock_waiting"
            " FROM pg_stat_activity"
        )
    ).one()
    locks = session.execute(
        text("SELECT count(*) FILTER (WHERE NOT granted) FROM pg_locks")
    ).scalar_one()
    return {
        "connections": int(activity.total),
        "active": int(activity.active),
        "lock_waiting": int(activity.lock_waiting),
        "locks_waiting": int(locks),
    }


def _db_process_stats() -> dict[str, Any] | None:
    """CPU seconds and working set of the PostgreSQL server processes."""
    try:
        if platform.system() != "Windows":
            return None
        script = (
            "$p = Get-Process postgres -ErrorAction SilentlyContinue;"
            " if (-not $p) { 'null'; exit }"
            " $cpu = ($p | Measure-Object -Property CPU -Sum).Sum;"
            " $ws = ($p | Measure-Object -Property WorkingSet64 -Sum).Sum;"
            " $count = $p.Count;"
            " Write-Output ($cpu.ToString() + ' ' + $ws.ToString() + ' ' + $count.ToString())"
        )
        out = subprocess.run(  # noqa: S603
            ["powershell.exe", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        ).stdout.strip()
        if not out or out == "null":
            return None
        cpu, working_set, count = out.split()
        return {
            "cpu_seconds": round(float(cpu), 1),
            "working_set_bytes": int(float(working_set)),
            "process_count": int(count),
        }
    except Exception:  # noqa: BLE001 - statistics must never fail the run
        return None


def _tile_xy(lon: float, lat: float, zoom: int) -> tuple[int, int]:
    import math

    n = 2**zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def _stage(session, actor, storage, version, name: str, payload: bytes) -> Asset:
    key = f"bronze/{uuid.uuid4()}/{name}"
    handle = tempfile.NamedTemporaryFile(prefix="bench-17-", suffix=".geojson", delete=False)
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


def _timed(fn: Callable[[], Any]) -> tuple[Any, float]:
    started = time.perf_counter()
    value = fn()
    return value, (time.perf_counter() - started) * 1000.0


def main() -> int:
    settings = get_settings()
    storage = get_storage()
    factory = get_session_factory()
    session = factory()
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

    licence = License(code=LICENCE, name="Synthetic concurrency licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution"):
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))

    dataset = Dataset(
        slug=SLUG,
        title="SYNTHETIC concurrency bench 017 (no real data)",
        domain="physical",
        license_id=licence.id,
    )
    session.add(dataset)
    session.flush()
    version = DatasetVersion(
        dataset_id=dataset.id,
        version_label="bench-1701",
        status="draft",
        access_route="view_only",
        crs_srid=4326,
    )
    session.add(version)
    session.flush()
    session.commit()

    report: dict[str, Any] = {
        "mission": "017",
        "note": (
            "Synthetic features near 20 E 60 N. No real data, licence decision or "
            "measurement is involved. Concurrency, not single-user peak, is the "
            "subject of this run."
        ),
        "machine": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "configuration": {
            "features": FEATURES,
            "users": list(USERS),
            "seconds_per_level": SECONDS,
            "tile_zoom": TILE_ZOOM,
            "processing_max_concurrent_jobs": settings.processing_max_concurrent_jobs,
            "processing_lock_timeout_seconds": settings.processing_lock_timeout_seconds,
        },
    }
    versions = session.execute(text("SELECT version(), postgis_full_version()")).one()
    report["database"] = {"server": versions[0], "postgis": versions[1]}
    report["db_process_before"] = _db_process_stats()

    asset = _stage(session, actor, storage, version, "points.geojson", points(FEATURES))
    zone_asset = _stage(session, actor, storage, version, "zones.geojson", zones())

    _payload, staging_ms = _timed(
        lambda: service.stage(session, payload=VectorStageIn(asset_id=asset.id), actor=actor)
    )
    session.commit()
    points_source = session.execute(
        text("SELECT id FROM vector_source WHERE asset_id = :asset"), {"asset": asset.id}
    ).scalar_one()

    _payload, zone_stage_ms = _timed(
        lambda: service.stage(session, payload=VectorStageIn(asset_id=zone_asset.id), actor=actor)
    )
    session.commit()
    zone_source = session.execute(
        text("SELECT id FROM vector_source WHERE asset_id = :asset"), {"asset": zone_asset.id}
    ).scalar_one()

    _payload, validation_ms = _timed(
        lambda: service.validate(
            session, payload=VectorValidateIn(source_id=points_source), actor=actor
        )
    )
    session.commit()

    report["staging"] = {
        "features": FEATURES,
        "stage_ms": round(staging_ms, 2),
        "zones_stage_ms": round(zone_stage_ms, 2),
        "validate_ms": round(validation_ms, 2),
    }

    centre_lon, centre_lat = 20.002, 60.002
    tile_x, tile_y = _tile_xy(centre_lon, centre_lat, TILE_ZOOM)
    feature_ref = session.execute(
        text(
            "SELECT feature_ref FROM vector_source_feature WHERE source_id = :source"
            " ORDER BY id LIMIT 1"
        ),
        {"source": points_source},
    ).scalar_one()

    def _sessions() -> Any:
        return factory()

    def op_bbox(own) -> None:
        service.query(
            own,
            payload=VectorQueryIn(source_id=points_source, bbox=[20.0, 60.0, 20.006, 60.006], limit=100),
            actor=actor,
        )

    def op_attribute(own) -> None:
        service.query(
            own,
            payload=VectorQueryIn(
                source_id=points_source,
                filters=[{"column": "index", "op": "gte", "value": FEATURES - 100}],
                limit=100,
            ),
            actor=actor,
        )

    def op_page(own) -> None:
        service.query(
            own,
            payload=VectorQueryIn(source_id=points_source, limit=100, offset=1000),
            actor=actor,
        )

    def op_join(own) -> None:
        service.join(
            own,
            payload=VectorJoinIn(source_id=points_source, target_id=zone_source, predicate="intersects"),
            actor=actor,
        )

    def op_tile(own) -> None:
        source = own.execute(
            text("SELECT * FROM vector_source WHERE id = :id"), {"id": points_source}
        ).one()
        render_tile(
            own,
            source=_source_row(source),
            layer_slug="bench-17",
            version_label=version.version_label,
            z=TILE_ZOOM,
            x=tile_x,
            y=tile_y,
            min_zoom=0,
            max_zoom=14,
            settings=settings,
        )

    operations: dict[str, Callable[[Any], None]] = {
        "attribute_query": op_attribute,
        "bbox_query": op_bbox,
        "page": op_page,
        "join_intersects": op_join,
        "tile": op_tile,
    }

    levels: dict[str, Any] = {}
    for users in USERS:
        stop = threading.Event()
        monitor_stop = threading.Event()
        per_op: dict[str, list[float]] = {name: [] for name in operations}
        errors: list[str] = []
        lock = threading.Lock()
        samples: list[dict[str, Any]] = []
        started = time.perf_counter()
        before = _db_counters(session)

        def monitor() -> None:
            own = factory()
            try:
                while not monitor_stop.is_set():
                    try:
                        samples.append(_sample(own))
                    except Exception:  # noqa: BLE001 - sampling must not fail the run
                        own.rollback()
                    monitor_stop.wait(0.5)
            finally:
                own.close()

        monitor_thread = threading.Thread(target=monitor, daemon=True)
        monitor_thread.start()

        def worker_loop() -> None:
            own = _sessions()
            index = 0
            names = list(operations)
            try:
                while not stop.is_set():
                    name = names[index % len(names)]
                    index += 1
                    call = operations[name]
                    try:
                        _value, elapsed = _timed(lambda: call(own))
                    except Exception as error:  # noqa: BLE001 - error rate is a metric
                        with lock:
                            errors.append(f"{name}: {type(error).__name__}: {error}"[:300])
                        own.rollback()
                        continue
                    with lock:
                        per_op[name].append(elapsed)
                    own.commit()
            finally:
                own.close()

        threads = [threading.Thread(target=worker_loop, daemon=True) for _ in range(users)]
        for thread in threads:
            thread.start()
        time.sleep(SECONDS)
        stop.set()
        for thread in threads:
            thread.join(timeout=120)
        monitor_stop.set()
        monitor_thread.join(timeout=30)
        wall = time.perf_counter() - started
        after = _db_counters(session)
        if samples:
            after["connections"] = max(after["connections"], max(s["connections"] for s in samples))
            after["active"] = max(after["active"], max(s["active"] for s in samples))
            after["lock_waiting"] = max(after["lock_waiting"], max(s["lock_waiting"] for s in samples))
            after["locks_waiting"] = max(after["locks_waiting"], max(s["locks_waiting"] for s in samples))
        after["samples"] = len(samples)

        total = sum(len(values) for values in per_op.values())
        entry = {
            "users": users,
            "wall_seconds": round(wall, 2),
            "operations": total,
            "throughput_ops_per_second": round(total / wall, 2) if wall else None,
            "error_count": len(errors),
            "error_rate": round(len(errors) / total, 4) if total else None,
            "errors_sample": errors[:5],
            "latency_by_operation": {name: _percentiles(values) for name, values in per_op.items()},
            "database": _delta(before, after),
            "db_process": _db_process_stats(),
        }
        levels[str(users)] = entry
        print(
            f"users={users} ops={total} throughput={entry['throughput_ops_per_second']}/s "
            f"errors={len(errors)}",
            flush=True,
        )

    report["concurrency"] = levels

    # ---- Failure and recovery checks -------------------------------------
    failures: dict[str, Any] = {}

    # 1. Duplicate job submission with one idempotency key.
    key = f"mission017-{uuid.uuid4()}"
    payload = VectorJobCreateIn(
        source_id=points_source, operation="union", parameters={}, idempotency_key=key
    )
    first = service.create_job(session, actor=actor, payload=payload)
    session.commit()
    second = service.create_job(session, actor=actor, payload=payload)
    session.commit()
    duplicates = session.execute(
        text("SELECT count(*) FROM job WHERE idempotency_key = :key"), {"key": key}
    ).scalar_one()
    failures["duplicate_submission"] = {
        "same_job_returned": str(first.id) == str(second.id),
        "job_rows_with_key": int(duplicates),
    }

    # 2. Worker interruption: claim, then abandon the job with an expired lock,
    #    which is what a killed worker leaves behind. `recover_stale` must return
    #    it to the queue, and the next worker must finish it exactly once.
    claimed = worker.claim_next(session, worker="bench-17-a", lock_seconds=600)
    session.commit()
    interrupted_job = str(claimed) if claimed else None
    session.close()
    session = factory()
    session.execute(
        text("UPDATE job SET lock_expires_at = now() - interval '1 minute' WHERE id = :id"),
        {"id": claimed},
    )
    session.commit()
    stale_before = session.execute(
        text("SELECT status, attempts FROM job WHERE id = :id"), {"id": claimed}
    ).one()
    recovery = worker.recover_stale(session, lock_seconds=settings.processing_lock_timeout_seconds)
    session.commit()

    recovered = factory()
    try:
        worker.process_one(recovered, settings=settings, storage=storage, worker="bench-17-b")
    finally:
        recovered.close()
    session.expire_all()
    job = session.get(Job, claimed)
    products = session.execute(
        text("SELECT count(*) FROM derived_product WHERE job_id = :id"), {"id": claimed}
    ).scalar_one()
    failures["worker_interruption"] = {
        "job_id": interrupted_job,
        "state_after_abandon": {"status": stale_before[0], "attempts": stale_before[1]},
        "recover_stale": recovery,
        "state_after_reclaim": {"status": job.status, "attempts": job.attempts},
        "derived_products": int(products),
        "single_product": int(products) == 1,
    }

    # 3. Duplicate execution of the same finished job must not add a product.
    from app.modules.processing import runner

    try:
        rerun_status = runner.execute_job(
            session, job.id, storage=storage, settings=settings, worker_id="bench-17-c"
        )
        rerun_error = None
    except Exception as error:  # noqa: BLE001
        rerun_status = "error"
        rerun_error = f"{type(error).__name__}: {error}"[:200]
    session.rollback()
    products_after = session.execute(
        text("SELECT count(*) FROM derived_product WHERE job_id = :id"), {"id": claimed}
    ).scalar_one()
    failures["duplicate_execution"] = {
        "returned_status": rerun_status,
        "error": rerun_error,
        "derived_products_after": int(products_after),
        "duplicate_created": int(products_after) > 1,
    }

    # 4. Database connection loss: terminate the serving backend mid-request.
    victim = factory()
    victim_pid = victim.execute(text("SELECT pg_backend_pid()")).scalar_one()
    killer = factory()
    killer.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": victim_pid})
    killer.commit()
    killer.close()
    try:
        victim.execute(text("SELECT count(*) FROM vector_source_feature")).scalar_one()
        connection_loss = {"error": None, "raised": False}
    except Exception as error:  # noqa: BLE001
        connection_loss = {"raised": True, "error": f"{type(error).__name__}: {error}"[:200]}
    finally:
        victim.close()
    failures["connection_loss"] = connection_loss

    # 5. A refused operation must not be recorded as a success or as a job.
    jobs_before = session.execute(text("SELECT count(*) FROM job")).scalar_one()
    try:
        service.create_job(
            session,
            actor=actor,
            payload=VectorJobCreateIn(
                source_id=points_source,
                operation="buffer",
                parameters={"distance": 100, "segments": 8},
            ),
        )
        refusal = {"raised": False}
    except AppError as error:
        refusal = {"raised": True, "code": error.code}
    session.rollback()
    jobs_after = session.execute(text("SELECT count(*) FROM job")).scalar_one()
    refusal["job_rows_created"] = int(jobs_after - jobs_before)
    failures["refused_operation"] = refusal

    report["failure_tests"] = failures

    queue_depth = session.execute(
        text("SELECT status, count(*) FROM job GROUP BY status ORDER BY status")
    ).all()
    report["job_queue_depth_at_end"] = {row[0]: int(row[1]) for row in queue_depth}
    report["db_process_after"] = _db_process_stats()

    QUALITY.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    print(f"report written to {REPORT}", flush=True)

    session.close()
    return 0


def _source_row(row) -> Any:
    """Build the minimal staged-source object `render_tile` reads."""
    from types import SimpleNamespace

    mapping = dict(row._mapping)
    return SimpleNamespace(**mapping)


if __name__ == "__main__":
    raise SystemExit(main())
