"""Mission 013 performance measurements for whole processing operations.

Measures end-to-end operation cost through the real worker path against the
development database, using a synthetic raster only. Writes JSON to
`docs/quality/mission-013-bench.json`.

Usage (from backend/):
    TERRAMAP_DATABASE_URL=... python scripts/mission013_bench.py
"""

from __future__ import annotations

import json
import platform
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, RasterProfile, VersionPermission  # noqa: E402
from app.modules.iam.policy import Actor  # noqa: E402
from app.modules.ingestion import accelerator  # noqa: E402
from app.modules.ingestion.registration import ensure_crs_row  # noqa: E402
from app.modules.processing import service, worker  # noqa: E402
from app.modules.processing.models import DerivedProduct, Job, JobRun  # noqa: E402
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter  # noqa: E402
from app.modules.reference.models import License, LicensePermission  # noqa: E402
from app.modules.storage.factory import get_storage  # noqa: E402

SLUG = "bench-13-processing"
LICENCE = "BENCH-13-PROC"
WIDTH, HEIGHT, BANDS = 4000, 3000, 2
OUTPUT = Path(__file__).resolve().parents[2] / "docs" / "quality" / "mission-013-bench.json"


def synthetic(path: Path) -> None:
    spec = GeoTiffSpec(
        width=WIDTH,
        height=HEIGHT,
        bands=BANDS,
        dtype="uint16",
        srid=32646,
        origin=(500000.0, 2500000.0),
        pixel_size=(10.0, -10.0),
        nodata=65535.0,
        strip_rows=256,
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for row in range(0, HEIGHT, 256):
            rows = min(256, HEIGHT - row)
            block = np.zeros((rows, WIDTH, BANDS), dtype="uint16")
            block[:, :, 0] = np.arange(WIDTH, dtype="uint16")[None, :]
            block[:, :, 1] = ((row + np.arange(rows)) % 4096).astype("uint16")[:, None]
            block[0, 0, :] = 65535
            writer.write_rows(block)
        writer.close()


def purge(session) -> None:
    session.execute(text("SET session_replication_role = replica"))
    try:
        session.execute(
            text(
                "DELETE FROM lineage WHERE child_id IN (SELECT id FROM derived_product"
                " WHERE job_id IN (SELECT id FROM job WHERE target_id IN"
                " (SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)))"
            ),
            {"slug": SLUG},
        )
        session.execute(
            text(
                "DELETE FROM derived_product WHERE job_id IN (SELECT id FROM job WHERE target_id IN"
                " (SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug))"
            ),
            {"slug": SLUG},
        )
        session.execute(text("DELETE FROM job_run WHERE job_id IN (SELECT id FROM job WHERE type = 'raster_process' AND target_id IN (SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug))"), {"slug": SLUG})
        session.execute(text("DELETE FROM job WHERE type = 'raster_process' AND target_id IN (SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)"), {"slug": SLUG})
        session.execute(text("DELETE FROM raster_profile WHERE asset_id IN (SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)"), {"slug": SLUG})
        session.execute(text("DELETE FROM asset WHERE dataset_version_id IN (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)"), {"slug": SLUG})
        session.execute(text("DELETE FROM dataset_version WHERE dataset_id IN (SELECT id FROM dataset WHERE slug = :slug)"), {"slug": SLUG})
        session.execute(text("DELETE FROM dataset WHERE slug = :slug"), {"slug": SLUG})
        session.execute(text("DELETE FROM license_permission WHERE license_id IN (SELECT id FROM license WHERE code = :code)"), {"code": LICENCE})
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


def run_job(session, settings, storage, actor, asset_id, operation, parameters, backend):
    job = service.create_job(
        session,
        actor=actor,
        asset_id=asset_id,
        operation=operation,
        parameters=parameters,
        backend=backend,
        settings=settings,
    )
    session.commit()
    wall = time.perf_counter()
    status = worker.process_one(session, settings=settings, storage=storage, worker="bench-13")
    wall_ms = (time.perf_counter() - wall) * 1000.0
    session.expire_all()
    job = session.get(Job, job.id)
    run = (
        session.execute(
            text("SELECT metrics FROM job_run WHERE job_id = :id ORDER BY attempt DESC LIMIT 1"),
            {"id": job.id},
        ).scalar_one()
    )
    product = session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).first()
    return {
        "operation": operation,
        "backend": job.backend,
        "requested_backend": backend,
        "status": status,
        "wall_ms": round(wall_ms, 3),
        "metrics": run,
        "product": (
            {
                "width": product.width,
                "height": product.height,
                "bands": product.bands,
                "dtype": product.dtype,
                "size_bytes": product.size_bytes,
                "sha256": product.sha256,
                "validation_passed": product.validation["passed"],
            }
            if product
            else None
        ),
        "result_digest": (
            {band["band"]: band["mean"] for band in job.result.get("bands", [])}
            if job.result and "bands" in job.result
            else None
        ),
    }


def main() -> int:
    settings = get_settings()
    storage = get_storage()
    factory = get_session_factory()
    session = factory()
    purge(session)
    ensure_crs_row(session, 32646)
    session.commit()

    licence = License(code=LICENCE, name="Benchmark licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in ("internal_view", "internal_analysis"):
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))
    dataset = Dataset(slug=SLUG, title="Benchmark raster", domain="physical", license_id=licence.id)
    session.add(dataset)
    session.flush()
    version = DatasetVersion(dataset_id=dataset.id, version_label="v1", status="draft", access_route="open", crs_srid=32646)
    session.add(version)
    session.flush()
    session.add(VersionPermission(dataset_version_id=version.id, action="internal_analysis", allowed=True, reason="benchmark"))

    folder = Path(tempfile.mkdtemp(prefix="bench-13-"))
    path = folder / "synthetic-4000x3000.tif"
    started = time.perf_counter()
    synthetic(path)
    write_ms = (time.perf_counter() - started) * 1000.0
    key = f"bronze/{uuid.uuid4()}/bench-13.tif"
    with path.open("rb") as handle:
        meta = storage.put(key, handle, content_type="image/tiff")
    asset = Asset(
        dataset_version_id=version.id,
        role="raw",
        filename=path.name,
        format="GEOTIFF",
        size_bytes=meta.size,
        sha256=meta.sha256,
        storage_key=key,
        crs_srid=32646,
        crs_source="header",
        band_count=BANDS,
        pixel_size_x=10.0,
        pixel_size_y=-10.0,
        is_immutable=True,
    )
    session.add(asset)
    session.flush()
    session.add(
        RasterProfile(
            asset_id=asset.id,
            width=WIDTH,
            height=HEIGHT,
            dtype="uint16",
            nodata=65535.0,
            transform={"origin": [500000.0, 2500000.0], "pixel_size": [10.0, -10.0]},
            overview_levels=[],
        )
    )
    session.commit()
    actor = Actor(id=str(uuid.uuid4()), email="bench-13@terramap.local", roles=frozenset({"curator"}))

    results = []
    for operation, parameters in (
        ("summary_statistics", {}),
        ("masked_statistics", {"band": 0, "minimum": 10, "maximum": 1000}),
        ("range_mask", {"band": 0, "minimum": 10, "maximum": 1000}),
        ("window_extract", {"column": 500, "row": 400, "width": 512, "height": 512}),
    ):
        results.append(run_job(session, settings, storage, actor, asset.id, operation, parameters, "numpy"))

    rust_available = accelerator.is_available()
    if rust_available:
        results.append(
            run_job(session, settings, storage, actor, asset.id, "summary_statistics", {}, "rust")
        )

    payload = {
        "mission": "013",
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
            "rust_available": rust_available,
            "rust_version": accelerator.status().version if rust_available else None,
            "window_size": settings.processing_window_size,
            "memory_budget_mb": settings.processing_memory_budget_mb,
            "max_attempts": settings.processing_max_attempts,
        },
        "raster": {
            "width": WIDTH,
            "height": HEIGHT,
            "bands": BANDS,
            "dtype": "uint16",
            "file_size_bytes": meta.size,
            "sha256": meta.sha256,
            "synthetic": True,
            "generation_ms": round(write_ms, 3),
        },
        "runs": results,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(OUTPUT), "runs": len(results)}))
    purge(session)
    session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
