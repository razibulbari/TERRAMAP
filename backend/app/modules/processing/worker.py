"""The processing worker.

A separate process, not a microservice and not a queue: it claims jobs from the
same PostgreSQL table the API writes, with `FOR UPDATE SKIP LOCKED`, so several
workers can run without claiming the same job. This is the modular-monolith
option the mission allows.

Run it as `python -m app.modules.processing.worker --once`, or with
`--max-jobs`, or forever with `--poll SECONDS`. The number of concurrent job
threads is `TERRAMAP_PROCESSING_MAX_CONCURRENT_JOBS`.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_session_factory
from app.modules.processing.models import DerivedProduct, Job, JobRun
from app.modules.processing.runner import execute_job
from app.modules.storage.base import StorageBackend
from app.modules.storage.factory import get_storage

# Register every ORM table before a worker query configures mappers. The worker
# runs in its own process; without these imports, ForeignKey targets such as
# crs.srid and asset.id are missing from SQLAlchemy metadata when a derived
# product is queried (for example a temporal table product).
from app.modules.audit import models as _audit_models  # noqa: E402,F401
from app.modules.catalog import models as _catalog_models  # noqa: E402,F401
from app.modules.iam import models as _iam_models  # noqa: E402,F401
from app.modules.publication import models as _publication_models  # noqa: E402,F401
from app.modules.reference import models as _reference_models  # noqa: E402,F401
from app.modules.regions import models as _regions_models  # noqa: E402,F401
from app.modules.temporal import models as _temporal_models  # noqa: E402,F401
from app.modules.vector import models as _vector_models  # noqa: E402,F401

TEMP_PREFIX = "terramap-processing-"


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def _now() -> datetime:
    return datetime.now(tz=UTC)


def claim_next(session: Session, *, worker: str, lock_seconds: int) -> uuid.UUID | None:
    """Claim one queued job and start its next attempt."""
    job_id = session.execute(
        select(Job.id)
        .where(Job.type.in_(("raster_process", "vector_process", "temporal_process")), Job.status == "queued")
        .order_by(Job.priority.asc(), Job.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    ).scalar_one_or_none()
    if job_id is None:
        session.rollback()
        return None
    job = session.get(Job, job_id)
    assert job is not None
    attempt = int(job.attempts) + 1
    session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == "queued")
        .values(
            status="running",
            attempts=attempt,
            progress=0,
            locked_by=worker,
            lock_expires_at=_now() + timedelta(seconds=lock_seconds),
            started_at=job.started_at or _now(),
            error_code=None,
            error_detail=None,
        )
    )
    session.add(
        JobRun(
            job_id=job_id,
            attempt=attempt,
            backend=job.backend,
            env_snapshot={"worker": worker, "operation": job.operation},
        )
    )
    session.commit()
    status = session.execute(select(Job.status).where(Job.id == job_id)).scalar_one()
    return job_id if status == "running" else None


def recover_stale(session: Session, *, lock_seconds: int) -> dict[str, int]:
    """Return abandoned jobs to the queue, or fail them when retries are exhausted.

    A job whose output was already registered is completed instead of retried,
    so a crash between the output write and the job update cannot duplicate work.
    """
    now = _now()
    stale = session.execute(
        select(Job.id, Job.attempts, Job.max_attempts, Job.status).where(
            Job.type.in_(("raster_process", "vector_process", "temporal_process")),
            Job.status.in_(("running", "cancelling")),
            Job.lock_expires_at.is_not(None),
            Job.lock_expires_at < now,
        )
    ).all()
    recovered = {"requeued": 0, "failed": 0, "completed": 0, "cancelled": 0}
    for job_id, attempts, max_attempts, status in stale:
        product = session.execute(
            select(DerivedProduct.id).where(DerivedProduct.job_id == job_id)
        ).first()
        if product is not None:
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(
                    status="succeeded",
                    progress=100,
                    finished_at=now,
                    locked_by=None,
                    lock_expires_at=None,
                    error_code=None,
                    error_detail=None,
                )
            )
            recovered["completed"] += 1
            continue
        if status == "cancelling":
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(
                    status="cancelled",
                    finished_at=now,
                    locked_by=None,
                    lock_expires_at=None,
                    progress=0,
                )
            )
            recovered["cancelled"] += 1
            continue
        if int(attempts) < int(max_attempts):
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(
                    status="queued",
                    progress=0,
                    locked_by=None,
                    lock_expires_at=None,
                    error_code="WORKER_LOST",
                    error_detail="the worker's lock expired; the job returned to the queue",
                )
            )
            recovered["requeued"] += 1
        else:
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(
                    status="failed",
                    finished_at=now,
                    locked_by=None,
                    lock_expires_at=None,
                    error_code="WORKER_LOST",
                    error_detail="the worker's lock expired and the retry budget is exhausted",
                )
            )
            recovered["failed"] += 1
    session.commit()
    return recovered


def cleanup_temp_files(*, max_age_seconds: int = 3600, directory: Path | None = None) -> int:
    """Remove abandoned temporary outputs. Only files this worker names are touched."""
    folder = directory or Path(tempfile.gettempdir())
    cutoff = time.time() - max_age_seconds
    removed = 0
    for path in folder.glob(f"{TEMP_PREFIX}*.tif"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def process_one(
    session: Session, *, settings: Settings, storage: StorageBackend, worker: str
) -> str | None:
    job_id = claim_next(
        session, worker=worker, lock_seconds=settings.processing_lock_timeout_seconds
    )
    if job_id is None:
        return None
    try:
        job = session.get(Job, job_id)
        if job is not None and job.type == "vector_process":
            from app.modules.vector.runner import execute_vector_job

            return execute_vector_job(
                session, job_id, storage=storage, settings=settings, worker_id=worker
            )
        if job is not None and job.type == "temporal_process":
            from app.modules.temporal.runner import execute_temporal_job

            return execute_temporal_job(
                session, job_id, storage=storage, settings=settings, worker_id=worker
            )
        return execute_job(session, job_id, storage=storage, settings=settings, worker_id=worker)
    except Exception:
        session.rollback()
        # execute_job records its own failures; this is the last safety net.
        session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status.in_(("running", "cancelling")))
            .values(
                status="failed",
                finished_at=_now(),
                locked_by=None,
                lock_expires_at=None,
                error_code="PROCESSING_INTERNAL_ERROR",
                error_detail="the worker could not record the job outcome",
            )
        )
        session.commit()
        return "failed"


def health(session: Session) -> dict[str, Any]:
    counts = dict(
        session.execute(
            text(
                "SELECT status, count(*)::int FROM job WHERE type IN ('raster_process','vector_process','temporal_process') "
                "GROUP BY status"
            )
        ).all()
    )
    stale = session.execute(
        text(
                            "SELECT count(*)::int FROM job WHERE type IN ('raster_process','vector_process','temporal_process') "
                "AND status IN ('running','cancelling') AND lock_expires_at < now()"
        )
    ).scalar_one()
    return {"statuses": counts, "stale_locks": int(stale)}


def run(max_jobs: int | None = None, poll_seconds: float = 2.0) -> int:
    settings = get_settings()
    storage = get_storage()
    factory = get_session_factory()
    name = worker_id()
    with factory() as session:
        recovered = recover_stale(
            session, lock_seconds=settings.processing_lock_timeout_seconds
        )
        if any(recovered.values()):
            print(f"worker {name}: recovered {recovered}", flush=True)
        cleanup_temp_files()
    processed = 0
    workers = max(1, min(settings.processing_max_concurrent_jobs, 8))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="processing") as pool:
        while max_jobs is None or processed < max_jobs:
            futures = []
            for _ in range(workers):
                session = factory()
                job_id = claim_next(
                    session,
                    worker=f"{name}:{len(futures)}",
                    lock_seconds=settings.processing_lock_timeout_seconds,
                )
                if job_id is None:
                    session.close()
                    break
                futures.append(
                    pool.submit(_execute_claimed, session, job_id, settings, storage, name)
                )
            if not futures:
                if max_jobs is not None:
                    break
                time.sleep(poll_seconds)
                continue
            for future in futures:
                result = future.result()
                print(f"worker {name}: job finished with {result}", flush=True)
                processed += 1
                if max_jobs is not None and processed >= max_jobs:
                    break
    return 0


def _execute_claimed(
    session: Session, job_id: uuid.UUID, settings: Settings, storage: StorageBackend, name: str
) -> str | None:
    try:
        job = session.get(Job, job_id)
        if job is not None and job.type == "vector_process":
            from app.modules.vector.runner import execute_vector_job

            return execute_vector_job(
                session, job_id, storage=storage, settings=settings, worker_id=name
            )
        if job is not None and job.type == "temporal_process":
            from app.modules.temporal.runner import execute_temporal_job

            return execute_temporal_job(
                session, job_id, storage=storage, settings=settings, worker_id=name
            )
        return execute_job(session, job_id, storage=storage, settings=settings, worker_id=name)
    finally:
        session.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TERRAMAP raster processing worker")
    parser.add_argument("--once", action="store_true", help="process at most one job")
    parser.add_argument("--max-jobs", type=int, default=None, help="stop after this many jobs")
    parser.add_argument("--poll", type=float, default=2.0, help="seconds between empty polls")
    parser.add_argument("--health", action="store_true", help="print job counts and exit")
    args = parser.parse_args(argv)
    if args.health:
        factory = get_session_factory()
        with factory() as session:
            print(health(session))
        return 0
    limit = 1 if args.once else args.max_jobs
    return run(max_jobs=limit, poll_seconds=args.poll)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
