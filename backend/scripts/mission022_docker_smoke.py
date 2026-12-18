"""Mission 022 Docker runtime smoke test (synthetic data only).

Run inside the backend container against a disposable database. It verifies:

1. migrations and seed complete;
2. a synthetic GeoTIFF is ingested through ``run_ingestion`` (draft only);
3. the ``INGEST_SYNTHETIC_ONLY`` guard refuses a non-synthetic descriptor;
4. a summary statistic job and a reprojection job succeed through the worker;
5. every bronze asset in the disposable database belongs to a SYNTH- licence.

This script never points at the development database: it rewrites the database
name in the existing container URL to ``terramap_m022_smoke`` and uses a
temporary storage directory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def main() -> int:
    existing = os.environ.get("TERRAMAP_DATABASE_URL", "")
    if "/terramap" not in existing:
        raise SystemExit("expected TERRAMAP_DATABASE_URL from the Docker environment")
    smoke_url = existing.rsplit("/", 1)[0] + "/terramap_m022_smoke"
    storage_dir = tempfile.mkdtemp(prefix="terramap-m022-docker-storage-")
    os.environ["TERRAMAP_DATABASE_URL"] = smoke_url
    os.environ["TERRAMAP_STORAGE_ROOT"] = storage_dir
    os.environ.setdefault("TERRAMAP_ENVIRONMENT", "local")

    # Migrate and seed the disposable database with this environment.
    for module in (["-m", "alembic", "upgrade", "head"], ["-m", "app.seed"]):
        completed = subprocess.run(
            [sys.executable, *module], cwd="/app", capture_output=True, text=True,
            env=os.environ,
        )
        if completed.returncode != 0:
            print(completed.stdout[-2000:])
            print(completed.stderr[-2000:])
            raise SystemExit(f"command failed: {' '.join(module)}")

    from sqlalchemy import func, select

    from app.core.config import get_settings
    from app.db.session import get_session_factory
    from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
    from app.modules.iam.policy import Actor
    from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion
    from app.modules.processing import service, worker
    from app.modules.processing.models import DerivedProduct, Job
    # Import the vector models so SQLAlchemy resolves Job.vector_source_id.
    from app.modules.vector import models as _vector_models  # noqa: F401
    from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter
    from app.modules.reference.models import License as LicenceModel
    from app.modules.reference.models import LicensePermission
    from app.modules.storage.factory import get_storage

    settings = get_settings()
    factory = get_session_factory()
    storage = get_storage()

    # Deterministic synthetic fixture.
    folder = Path(tempfile.mkdtemp(prefix="terramap-m022-docker-fixture-"))
    fixture = folder / "m022_tile.tif"
    data = np.arange(24 * 32, dtype="uint16").reshape(24, 32, 1) % 97
    data[0, 0, 0] = 65535
    spec = GeoTiffSpec(
        width=32, height=24, bands=1, dtype="uint16", srid=32646,
        origin=(500000.0, 2500000.0), pixel_size=(30.0, -30.0),
        nodata=65535.0, strip_rows=8,
    )
    with fixture.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for start in range(0, 24, 8):
            writer.write_rows(data[start:start + 8])
        writer.close()

    report: dict = {"synthetic_only_guard": {}, "ingestion": {}, "jobs": {}, "real_data_check": {}}
    with factory() as session:
        licence = LicenceModel(
            code="SYNTH-M022-DOCKER", name="Mission 022 Docker synthetic licence",
            review_status="approved",
        )
        session.add(licence)
        session.flush()
        for action in ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution"):
            session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))
        session.commit()

        descriptor = SourceDescriptor(
            slug="m022-docker-synthetic-tile",
            title="Mission 022 Docker synthetic raster tile",
            domain="environmental",
            filename=fixture.name,
            local_path=fixture,
            licence_code="SYNTH-M022-DOCKER",
            declared_crs="EPSG:32646",
            version_label="v0.1",
            synthetic=True,
            tile_id="M022-TILE",
            source_reference="docker-smoke:synthetic",
        )
        run = run_ingestion(descriptor, session=session, dry_run=False)
        if run.status != "passed" or run.registration_result is None:
            report["ingestion"] = {"status": run.status, "blocking": [c.rule_code for c in run.checks.blocking_failures]}
            print(json.dumps(report, indent=2))
            return 1
        result = run.registration_result
        version = session.get(DatasetVersion, result.version_id)
        asset = session.get(Asset, result.asset_ids[0])
        dataset = session.get(Dataset, result.dataset_id)
        session.commit()
        report["ingestion"] = {
            "status": run.status,
            "dataset_slug": dataset.slug,
            "version_status": version.status,
            "asset_role": asset.role,
            "asset_format": asset.format,
            "qualification_status": asset.qualification_status,
            "sha256_present": bool(asset.sha256),
            "storage_key_under_bronze": asset.storage_key.startswith("bronze/"),
            "permissions_granted": session.scalar(
                select(func.count()).select_from(VersionPermission).where(VersionPermission.dataset_version_id == version.id)
            ) > 0,
        }

        # The guard must refuse a non-synthetic descriptor before any byte is read.
        blocked_path = folder / "not_synthetic.tif"
        blocked_path.write_bytes(fixture.read_bytes())
        blocked_descriptor = SourceDescriptor(
            slug="m022-docker-blocked-real",
            title="Should be refused",
            domain="environmental",
            filename=blocked_path.name,
            local_path=blocked_path,
            licence_code="SYNTH-M022-DOCKER",
            synthetic=False,
        )
        blocked = run_ingestion(blocked_descriptor, session=session, dry_run=True)
        guard_codes = [c.rule_code for c in blocked.checks.blocking_failures]
        session.rollback()
        report["synthetic_only_guard"] = {
            "status": blocked.status,
            "blocked": blocked.blocked,
            "rule_codes": guard_codes,
            "ingest_synthetic_only_present": "INGEST_SYNTHETIC_ONLY" in guard_codes,
        }

        actor = Actor(id=str(uuid.uuid4()), email="m022-smoke@terramap.local", roles=frozenset({"curator"}))
        jobs = {}
        for operation, parameters in (
            ("summary_statistics", {}),
            ("reproject", {"target_srid": 4326, "resolution": [0.0004, 0.0004], "method": "nearest", "categorical": True}),
        ):
            job = service.create_job(
                session, actor=actor, asset_id=asset.id, operation=operation,
                parameters=parameters, settings=settings,
            )
            session.commit()
            with factory() as own:
                outcome = worker.process_one(own, settings=settings, storage=storage, worker="m022-docker-smoke")
            session.expire_all()
            stored = session.get(Job, job.id)
            derived = session.scalar(select(DerivedProduct).where(DerivedProduct.job_id == job.id))
            jobs[operation] = {
                "worker_outcome": outcome,
                "status": stored.status,
                "result_keys": sorted((stored.result or {}).keys()),
                "derived_product": derived is not None,
                "derived_format": derived.format if derived is not None else None,
                "derived_sha256_present": bool(derived.sha256) if derived is not None else False,
                "target_crs": (stored.result or {}).get("target_crs"),
            }
        report["jobs"] = jobs

        # No non-synthetic bronze asset may exist in this disposable database.
        rows = session.execute(
            select(LicenceModel.code, func.count(Asset.id))
            .join(Dataset, Dataset.license_id == LicenceModel.id)
            .join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
            .join(Asset, Asset.dataset_version_id == DatasetVersion.id)
            .group_by(LicenceModel.code)
        ).all()
        non_synthetic = [
            {"licence": code, "assets": int(count)}
            for code, count in rows if not str(code).upper().startswith("SYNTH-")
        ]
        report["real_data_check"] = {
            "assets_by_licence": {str(code): int(count) for code, count in rows},
            "non_synthetic_bronze_assets": non_synthetic,
            "worldcover_or_copernicus_assets": int(session.scalar(
                select(func.count(Asset.id))
                .join(DatasetVersion, DatasetVersion.id == Asset.dataset_version_id)
                .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                .where(
                    (Dataset.slug.ilike("%worldcover%")) | (Dataset.title.ilike("%copernicus%"))
                    | (Dataset.title.ilike("%worldcover%"))
                )
            ) or 0),
        }

    report["passed"] = bool(
        report["ingestion"]["status"] == "passed"
        and report["ingestion"]["version_status"] == "draft"
        and report["ingestion"]["permissions_granted"] is False
        and report["synthetic_only_guard"]["ingest_synthetic_only_present"] is True
        and all(item["status"] == "succeeded" for item in report["jobs"].values())
        and report["jobs"]["reproject"]["derived_product"] is True
        and not report["real_data_check"]["non_synthetic_bronze_assets"]
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
