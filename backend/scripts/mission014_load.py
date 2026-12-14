"""Mission 014 load and contention test for the raster processing pipeline.

Runs the configured concurrency limit (`TERRAMAP_PROCESSING_MAX_CONCURRENT_JOBS`)
with synthetic 256x256 rasters, one deliberate failure and one abandoned job.
It measures throughput, job latency, storage traffic, lock waits, API latency
and recovery, then writes a JSON report. It never touches real data.

The scratch database is left clean: all rows created here carry the
`test-14-load` slug prefix and are removed with triggers disabled.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SLUG = "test-14-load"
LICENCE = "TEST-14-LOAD"
EMAIL = "test-14-load@terramap.local"
PASSWORD = "load test 1400"
ACTIONS = ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution")


def _write_raster(path: Path, width: int, height: int) -> None:
    from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter

    rng = np.random.default_rng(width * 17 + height)
    data = rng.integers(0, 60000, size=(height, width, 1)).astype("uint16")
    spec = GeoTiffSpec(
        width=width, height=height, bands=1, dtype="uint16", srid=32646,
        origin=(500000.0, 2500000.0), pixel_size=(30.0, -30.0), nodata=65535.0,
        strip_rows=min(32, height),
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for row in range(0, height, spec.strip_rows):
            writer.write_rows(data[row : row + spec.strip_rows])
        writer.close()


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    try:
        session.execute(
            text(
                "DELETE FROM lineage WHERE child_type = 'derived_product' AND child_id IN"
                " (SELECT dp.id FROM derived_product dp JOIN job j ON j.id = dp.job_id"
                " JOIN asset a ON a.id = j.input_asset_id JOIN dataset_version dv"
                " ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug = :slug)"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM derived_product WHERE job_id IN (SELECT j.id FROM job j"
                " JOIN asset a ON a.id = j.input_asset_id JOIN dataset_version dv"
                " ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug = :slug)"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM job_run WHERE job_id IN (SELECT j.id FROM job j"
                " JOIN asset a ON a.id = j.input_asset_id JOIN dataset_version dv"
                " ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug = :slug)"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM job WHERE input_asset_id IN (SELECT a.id FROM asset a"
                " JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM derived_adoption WHERE destination_version_id IN"
                " (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug = :slug)"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM validation_report WHERE dataset_version_id IN"
                " (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug = :slug)"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM raster_profile WHERE asset_id IN (SELECT a.id FROM asset a"
                " JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM asset WHERE dataset_version_id IN"
                " (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug = :slug)"
            ),
            {"slug": SLUG},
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
            text("DELETE FROM license_permission WHERE license_id IN"
                 " (SELECT id FROM license WHERE code = :code)"),
            {"code": LICENCE},
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
        session.execute(
            text("DELETE FROM auth_session WHERE user_id IN (SELECT id FROM user_account"
                 " WHERE email = :email)"),
            {"email": EMAIL},
        )
        session.execute(
            text("DELETE FROM user_role WHERE user_id IN (SELECT id FROM user_account"
                 " WHERE email = :email)"),
            {"email": EMAIL},
        )
        session.execute(text("DELETE FROM user_account WHERE email = :email"), {"email": EMAIL})
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


def _fixture(session, storage):
    from app.core.config import get_settings
    from app.core.security import hash_password
    from app.modules.catalog.models import Asset, Dataset, DatasetVersion, RasterProfile
    from app.modules.iam.models import Role, User, UserRole
    from app.modules.iam.policy import Actor
    from app.modules.reference.models import License, LicensePermission

    _purge(session)
    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()
    user = User(email=EMAIL, password_hash=hash_password(PASSWORD))
    session.add(user)
    session.flush()
    session.add(UserRole(user_id=user.id, role_name="admin"))
    licence = License(code=LICENCE, name="Synthetic load licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in ACTIONS:
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))
    dataset = Dataset(slug=SLUG, title="Synthetic load fixture", domain="environmental", license_id=licence.id)
    session.add(dataset)
    session.flush()
    version = DatasetVersion(
        dataset_id=dataset.id, version_label="v1", status="draft", access_route="open",
        crs_srid=32646, vertical_datum="EGM96",
    )
    session.add(version)
    session.flush()
    import tempfile

    folder = Path(tempfile.mkdtemp(prefix="mission014-load-"))
    path = folder / "synthetic-load.tif"
    _write_raster(path, 256, 256)
    key = f"bronze/{uuid.uuid4()}/synthetic-load.tif"
    with path.open("rb") as handle:
        meta = storage.put(key, handle, content_type="image/tiff")
    asset = Asset(
        dataset_version_id=version.id, role="raw", filename=path.name, format="GEOTIFF",
        size_bytes=meta.size, sha256=meta.sha256, storage_key=key, crs_srid=32646,
        crs_source="header", band_count=1, pixel_size_x=30.0, pixel_size_y=-30.0,
        is_immutable=True,
    )
    session.add(asset)
    session.flush()
    session.add(
        RasterProfile(
            asset_id=asset.id, width=256, height=256, dtype="uint16", nodata=65535.0,
            transform={"origin": [500000.0, 2500000.0], "pixel_size": [30.0, -30.0]},
            overview_levels=[],
        )
    )
    session.commit()
    actor = Actor(id=str(user.id), email=EMAIL, roles=frozenset({"admin"}))
    return actor, asset


def _rss_mb() -> float | None:
    try:
        import psutil  # type: ignore

        return psutil.Process().memory_info().rss / (1024 * 1024)
    except Exception:  # noqa: BLE001
        pass
    try:
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.windll.psapi
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        handle = kernel32.GetCurrentProcess()
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return counters.PeakWorkingSetSize / (1024 * 1024)
    except Exception:  # noqa: BLE001
        return None
    return None


def _pct(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return round(ordered[index], 4)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--out", type=Path, default=Path("load-report.json"))
    args = parser.parse_args(argv)

    from fastapi.testclient import TestClient
    from app.core.config import get_settings
    from app.db.session import get_session_factory
    from app.main import create_app
    from app.modules.processing import service, worker
    from app.modules.processing.models import DerivedProduct, Job
    from app.modules.storage.factory import get_storage

    settings = get_settings()
    storage = get_storage()
    factory = get_session_factory()
    session = factory()
    actor, asset = _fixture(session, storage)
    job_ids: list[uuid.UUID] = []
    for index in range(args.jobs):
        job = service.create_job(
            session, actor=actor, asset_id=asset.id, operation="range_mask",
            parameters={"minimum": 100 + index * 37, "maximum": 50000},
            settings=settings,
        )
        job_ids.append(job.id)
    failing = service.create_job(
        session, actor=actor, asset_id=asset.id, operation="window_extract",
        parameters={"column": 9999, "row": 0, "width": 10, "height": 10},
        settings=settings,
    )
    job_ids.append(failing.id)
    session.commit()

    # One abandoned job with an expired lock: recovery must requeue it.
    stale = service.create_job(
        session, actor=actor, asset_id=asset.id, operation="range_mask",
        parameters={"minimum": 10, "maximum": 40000}, settings=settings,
    )
    session.execute(
        text(
            "UPDATE job SET status = 'running', attempts = 1,"
            " locked_by = 'dead-worker', lock_expires_at = :expired WHERE id = :id"
        ),
        {"expired": datetime.now(tz=UTC) - timedelta(minutes=5), "id": stale.id},
    )
    session.commit()
    job_ids.append(stale.id)
    recovered = worker.recover_stale(session, lock_seconds=settings.processing_lock_timeout_seconds)
    session.commit()

    concurrency = settings.processing_max_concurrent_jobs
    lock_samples: list[int] = []
    rss_samples: list[float] = []
    stop_sampler = threading.Event()

    def sample_locks() -> None:
        while not stop_sampler.is_set():
            try:
                with factory() as own:
                    waiting = own.execute(
                        text(
                            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                            " AND wait_event_type = 'Lock'"
                        )
                    ).scalar_one()
                    lock_samples.append(int(waiting))
            except Exception:  # noqa: BLE001
                pass
            current = _rss_mb()
            if current is not None:
                rss_samples.append(current)
            time.sleep(0.02)

    import tracemalloc

    tracemalloc.start()
    sampler = threading.Thread(target=sample_locks, daemon=True)
    sampler.start()
    outcomes: dict[str, int] = {}
    worker_errors: list[str] = []

    def run_worker(name: str) -> None:
        while True:
            with factory() as own:
                result = worker.process_one(
                    own, settings=settings, storage=storage, worker=name
                )
            if result is None:
                return
            outcomes[result] = outcomes.get(result, 0) + 1

    started = time.perf_counter()
    threads = [
        threading.Thread(target=run_worker, args=(f"mission014-load-{i}",))
        for i in range(concurrency)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=300)
    elapsed = time.perf_counter() - started
    stop_sampler.set()
    sampler.join(timeout=5)
    _, peak_python = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_mb = round(max(rss_samples), 2) if rss_samples else None
    rss_note = (
        "working-set peak sampled every 20 ms"
        if rss_samples
        else "RSS not available on this platform"
    )

    session.expire_all()
    jobs = session.query(Job).filter(Job.id.in_(job_ids)).all()
    durations = [
        (job.finished_at - job.started_at).total_seconds()
        for job in jobs
        if job.started_at and job.finished_at
    ]
    succeeded = [job for job in jobs if job.status == "succeeded"]
    failed = [job for job in jobs if job.status == "failed"]
    products = (
        session.query(DerivedProduct).filter(DerivedProduct.job_id.in_([j.id for j in jobs])).all()
    )
    output_bytes = sum(item.size_bytes for item in products)
    run_metrics = session.execute(
        text(
            "SELECT coalesce(sum((metrics->>'bytes_read')::bigint), 0),"
            " coalesce(sum((metrics->>'window_count')::int), 0)"
            " FROM job_run WHERE job_id = ANY(:ids)"
        ),
        {"ids": [job.id for job in jobs]},
    ).one()
    attempts = sum(job.attempts for job in jobs)

    client = TestClient(create_app())
    login = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    api = {"login_status": login.status_code}
    if login.status_code == 200:
        headers = {"X-CSRF-Token": client.cookies.get("terramap_csrf")}
        detail_id = str(succeeded[0].id) if succeeded else str(job_ids[0])
        timings: dict[str, list[float]] = {"list": [], "detail": []}
        for _ in range(20):
            for key, url in (
                ("list", "/api/v1/processing/jobs"),
                ("detail", f"/api/v1/processing/jobs/{detail_id}"),
            ):
                started_call = time.perf_counter()
                response = client.get(url, headers=headers)
                timings[key].append((time.perf_counter() - started_call) * 1000)
                if response.status_code != 200:
                    api[f"{key}_status"] = response.status_code
        api["list_p50_ms"] = _pct(timings["list"], 0.5)
        api["list_p95_ms"] = _pct(timings["list"], 0.95)
        api["detail_p50_ms"] = _pct(timings["detail"], 0.5)
        api["detail_p95_ms"] = _pct(timings["detail"], 0.95)
    with client:
        pass

    report = {
        "mission": "014",
        "environment": {
            "database": "PostgreSQL + PostGIS, local scratch instance",
            "concurrency_limit": concurrency,
            "jobs": len(job_ids),
            "dataset": "synthetic, generated by the writer; no real geographic data",
            "limitations": [
                "Single process with worker threads; no network storage or multi-host contention.",
                "API timings are measured after the queue drained, not under peak load.",
                "Lock-wait sampling is advisory (20 ms interval, same database).",
            ],
        },
        "wall_seconds": round(elapsed, 3),
        "throughput_jobs_per_second": round(len(jobs) / elapsed, 3) if elapsed else None,
        "outcomes": outcomes,
        "status_counts": {
            "succeeded": len(succeeded),
            "failed": len(failed),
            "other": len(jobs) - len(succeeded) - len(failed),
        },
        "job_seconds": {
            "p50": _pct(durations, 0.5),
            "p95": _pct(durations, 0.95),
            "max": round(max(durations), 4) if durations else None,
        },
        "memory": {
            "python_tracemalloc_peak_mb": round(peak_python / (1024 * 1024), 3),
            "process_peak_rss_mb": rss_mb,
            "note": rss_note + "; NumPy buffers are outside tracemalloc accounting",
        },
        "storage": {
            "input_bytes_read": int(run_metrics[0]),
            "output_bytes_written": output_bytes,
            "output_mb_per_second": round(output_bytes / elapsed / (1024 * 1024), 3) if elapsed else None,
            "window_count": int(run_metrics[1]),
        },
        "contention": {
            "max_lock_waiters": max(lock_samples) if lock_samples else 0,
            "lock_samples": len(lock_samples),
            "attempts_total": attempts,
            "worker_state_counts": outcomes,
        },
        "recovery": {
            "recover_stale": recovered,
            "stale_job_status": session.get(Job, stale.id).status if session.get(Job, stale.id) else None,
            "failure_job_status": session.get(Job, failing.id).status if session.get(Job, failing.id) else None,
            "failure_job_code": session.get(Job, failing.id).error_code if session.get(Job, failing.id) else None,
        },
        "api": api,
        "generated_at": datetime.now(tz=UTC).isoformat(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _purge(session)
    session.close()
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
