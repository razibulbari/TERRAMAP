"""Build the Mission 023 synthetic raster demonstration.

All rasters are deterministic synthetic fixtures near 20 E, 60 N (Aster Vale).
They are not real observations, not Khulna geography and not measurements.

The script exercises the real raster lifecycle:

1. write synthetic GeoTIFFs and ingest them through ``run_ingestion``;
2. run a real ``range_mask`` raster job through the worker and adopt the
   derived product into the same draft version;
3. validate and publish each version with the curator workflow;
4. create published raster map layers with versioned rendering configuration.

Run in a local environment after ``python -m app.seed``:

    TERRAMAP_ENVIRONMENT=local python -m scripts.mission023_demo --reset
"""

from __future__ import annotations

import argparse
import json
import math
import os
import secrets
import sys
import tempfile
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from pyproj import Transformer  # noqa: E402
from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError, ConfigurationError  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.catalog import curation  # noqa: E402
from app.modules.catalog.models import Dataset, DatasetVersion  # noqa: E402
from app.modules.catalog.versions import adopt_product  # noqa: E402
from app.modules.iam.models import Role, User, UserRole  # noqa: E402
from app.modules.iam.policy import Actor  # noqa: E402
from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion  # noqa: E402
from app.modules.processing import service, worker  # noqa: E402
from app.modules.processing.models import DerivedProduct, Job  # noqa: E402
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter  # noqa: E402
from app.modules.publication.models import Layer, Style  # noqa: E402
from app.modules.reference.models import License, LicensePermission, Publisher  # noqa: E402
from app.modules.rendering.config import (  # noqa: E402
    RasterCategory,
    RasterRenderConfig,
    style_render_payload,
)
from app.modules.storage.factory import get_storage  # noqa: E402

DEMO_SLUGS = {
    "categorical": "syn-04-raster-categorical",
    "continuous": "syn-04-raster-continuous",
    "rgb": "syn-04-raster-rgb",
    "projected": "syn-04-raster-projected",
}
LAYER_PREFIX = "syn-m023-"
LICENCE_CODE = "SYNTH-M023-DEMO"
LICENCE_NAME = "TERRAMAP Mission 023 synthetic raster demonstration licence (not a real licence)"
PUBLISHER_NAME = "TERRAMAP Mission 023 synthetic raster demonstration"
PASSWORD_ENV = "TERRAMAP_DEMO_PASSWORD"
CURATOR_EMAIL = "demo.curator@terramap.local"
ANALYST_EMAIL = "demo.analyst@terramap.local"
VIEWER_EMAIL = "demo.viewer@terramap.local"
VERSION_LABEL = "demo-0001"
QUALITY = BACKEND.parent / "docs" / "quality"

ACTIONS = ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution")


def _write_tiff(
    folder: Path,
    name: str,
    data: np.ndarray,
    *,
    origin: tuple[float, float],
    pixel_size: tuple[float, float],
    srid: int,
    nodata: float,
) -> Path:
    rows, cols, bands = data.shape
    path = folder / name
    spec = GeoTiffSpec(
        width=cols,
        height=rows,
        bands=bands,
        dtype=str(data.dtype),
        srid=srid,
        origin=origin,
        pixel_size=pixel_size,
        nodata=nodata,
        strip_rows=min(16, rows),
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for start in range(0, rows, spec.strip_rows):
            writer.write_rows(data[start : start + spec.strip_rows])
        writer.close()
    return path


def _fixtures(folder: Path) -> dict[str, dict[str, Any]]:
    # 1. Categorical uint8 in EPSG:4326: four synthetic classes in blocks.
    size = 96
    categorical = np.zeros((size, size, 1), dtype="uint8")
    for row in range(size):
        for col in range(size):
            categorical[row, col, 0] = ((row // 12 + col // 12) % 4) + 1
    categorical[0, :, 0] = 255
    categorical[:, 0, 0] = 255
    # A NoData hole inside the data so transparency is visible in a tile.
    categorical[48:56, 48:60, 0] = 255
    cat_path = _write_tiff(
        folder,
        "syn_m023_categorical_4326.tif",
        categorical,
        origin=(20.0, 60.1),
        pixel_size=(0.1 / size, -0.1 / size),
        srid=4326,
        nodata=255.0,
    )

    # 2. Continuous float32 plane in EPSG:4326 with an explicit NoData edge.
    rows = cols = 96
    rr, cc = np.meshgrid(np.arange(rows), np.arange(cols), indexing="ij")
    continuous = (10.0 + rr * 2.0 + cc * 0.5).astype("float32")[:, :, np.newaxis]
    continuous[:, 0, 0] = -9999.0
    continuous[0, :, 0] = -9999.0
    cont_path = _write_tiff(
        folder,
        "syn_m023_continuous_4326.tif",
        continuous,
        origin=(20.0, 60.1),
        pixel_size=(0.1 / cols, -0.1 / rows),
        srid=4326,
        nodata=-9999.0,
    )

    # 3. RGB uint8 in EPSG:4326. The bands are synthetic gradients, not imagery.
    rows = cols = 64
    rr, cc = np.meshgrid(np.arange(rows), np.arange(cols), indexing="ij")
    rgb = np.zeros((rows, cols, 3), dtype="uint8")
    rgb[:, :, 0] = (cc * 255 // (cols - 1)).astype("uint8")
    rgb[:, :, 1] = (rr * 255 // (rows - 1)).astype("uint8")
    rgb[:, :, 2] = (((rr + cc) % 32) * 8).astype("uint8")
    rgb[0, 0, :] = 255
    rgb[-1, -1, :] = 255
    rgb_path = _write_tiff(
        folder,
        "syn_m023_rgb_4326.tif",
        rgb,
        origin=(20.0, 60.1),
        pixel_size=(0.1 / cols, -0.1 / rows),
        srid=4326,
        nodata=255.0,
    )

    # 4. Categorical uint8 in EPSG:32634 (UTM 34N), near the same synthetic
    # area, so delivery exercises an explicit projected -> EPSG:3857 transform.
    transformer = Transformer.from_crs(4326, 32634, always_xy=True)
    centre_e, centre_n = transformer.transform(20.05, 60.05)
    pixel = 30.0
    size = 96
    origin = (round(centre_e - size * pixel / 2, 3), round(centre_n + size * pixel / 2, 3))
    projected = np.zeros((size, size, 1), dtype="uint8")
    for row in range(size):
        for col in range(size):
            projected[row, col, 0] = ((row // 16 + col // 16) % 4) + 1
    projected[0, 0:12, 0] = 255
    utm_path = _write_tiff(
        folder,
        "syn_m023_categorical_32634.tif",
        projected,
        origin=origin,
        pixel_size=(pixel, -pixel),
        srid=32634,
        nodata=255.0,
    )

    return {
        "categorical": {
            "path": cat_path, "srid": 4326, "resolution": "0.0010417 degree synthetic grid",
            "sha256": None,
        },
        "continuous": {
            "path": cont_path, "srid": 4326, "resolution": "0.0010417 degree synthetic grid",
            "sha256": None,
        },
        "rgb": {
            "path": rgb_path, "srid": 4326, "resolution": "0.0015625 degree synthetic grid",
            "sha256": None,
        },
        "projected": {
            "path": utm_path, "srid": 32634, "resolution": "30 m synthetic grid",
            "sha256": None,
        },
    }


def _purge(session: Session) -> list[str]:
    slugs = list(DEMO_SLUGS.values())
    keys: list[str] = []
    rows = session.execute(
        text(
            "SELECT a.storage_key FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
            " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = ANY(:slugs)"
        ),
        {"slugs": slugs},
    ).all()
    keys += [row[0] for row in rows]
    product_keys = session.execute(
        text(
            "SELECT dp.storage_key FROM derived_product dp"
            " WHERE dp.source_asset_id IN (SELECT a.id FROM asset a JOIN dataset_version dv"
            " ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id"
            " WHERE d.slug = ANY(:slugs))"
        ),
        {"slugs": slugs},
    ).all()
    keys += [row[0] for row in product_keys]

    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    versions = (
        "(SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
        " WHERE d.slug = ANY(:slugs))"
    )
    assets = (
        "(SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
        " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = ANY(:slugs))"
    )
    for statement in (
        f"DELETE FROM lineage WHERE child_id IN (SELECT dp.id FROM derived_product dp WHERE dp.source_asset_id IN {assets}) OR parent_id IN {assets}",
        f"DELETE FROM derived_adoption WHERE destination_version_id IN {versions} OR asset_id IN {assets}",
        f"DELETE FROM derived_product WHERE source_asset_id IN {assets}",
        f"DELETE FROM job_run WHERE job_id IN (SELECT j.id FROM job j WHERE j.input_asset_id IN {assets})",
        f"DELETE FROM job WHERE input_asset_id IN {assets}",
        f"DELETE FROM validation_report WHERE dataset_version_id IN {versions}",
        f"DELETE FROM version_permission WHERE dataset_version_id IN {versions}",
        f"DELETE FROM raster_profile WHERE asset_id IN {assets}",
        f"DELETE FROM asset WHERE dataset_version_id IN {versions}",
        "DELETE FROM layer WHERE slug LIKE :prefix",
        "DELETE FROM style WHERE name LIKE 'SYNTHETIC raster demo%'",
        f"DELETE FROM dataset_version WHERE dataset_id IN (SELECT id FROM dataset WHERE slug = ANY(:slugs))",
        "DELETE FROM dataset WHERE slug = ANY(:slugs)",
    ):
        params = {"slugs": slugs}
        if ":prefix" in statement:
            params["prefix"] = f"{LAYER_PREFIX}%"
        session.execute(text(statement), params)
    session.execute(text("SET session_replication_role = origin"))
    session.commit()
    return keys


def _ensure_roles(session: Session) -> None:
    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()


def _ensure_users(session: Session) -> tuple[Actor, Actor, Actor]:
    accounts = (
        (CURATOR_EMAIL, "curator"),
        (ANALYST_EMAIL, "analyst"),
        (VIEWER_EMAIL, "viewer"),
    )
    existing = [
        session.scalars(select(User).where(User.email == email)).first()
        for email, _role in accounts
    ]
    password = os.environ.get(PASSWORD_ENV)
    if password is None:
        if any(user is not None for user in existing):
            raise AppError(
                code="DEMO_PASSWORD_REQUIRED",
                message=(
                    f"the demonstration accounts already exist; set {PASSWORD_ENV} "
                    "to reuse or rebuild them"
                ),
                status=409,
            )
        password = secrets.token_urlsafe(18)
        print(
            "\n" + "=" * 72
            + f"\n{PASSWORD_ENV} is not set. A one-time password was generated for\n"
            + f"{CURATOR_EMAIL}, {ANALYST_EMAIL} and {VIEWER_EMAIL}:\n\n    {password}\n\n"
            + "It is not stored or logged anywhere. Copy it now, or set\n"
            + f"{PASSWORD_ENV} yourself and rebuild.\n"
            + "=" * 72,
            file=sys.stderr,
        )
    elif len(password) < 12:
        raise AppError(code="DEMO_PASSWORD_WEAK", message=f"{PASSWORD_ENV} must be at least 12 characters", status=422)

    actors: list[Actor] = []
    for (email, role), user in zip(accounts, existing, strict=True):
        if user is None:
            user = User(email=email, password_hash=hash_password(password))
            session.add(user)
            session.flush()
            session.add(UserRole(user_id=user.id, role_name=role))
        actors.append(Actor(id=str(user.id), email=email, roles=frozenset({role})))
    return actors[0], actors[1], actors[2]


def _ensure_licence(session: Session) -> License:
    licence = session.scalars(select(License).where(License.code == LICENCE_CODE)).first()
    if licence is None:
        licence = License(
            code=LICENCE_CODE,
            name=LICENCE_NAME,
            url=None,
            attribution_required=False,
            review_status="approved",
            notes=(
                "SYNTHETIC demonstration licence written by TERRAMAP. It grants "
                "internal view and internal analysis only; public view, download and "
                "redistribution stay denied. It is not a real third-party licence and "
                "covers no real dataset."
            ),
        )
        session.add(licence)
        session.flush()
    else:
        licence.review_status = "approved"
    for action in ACTIONS:
        allowed = action in ("internal_view", "internal_analysis")
        row = session.scalars(
            select(LicensePermission).where(
                LicensePermission.license_id == licence.id,
                LicensePermission.action == action,
            )
        ).first()
        if row is None:
            session.add(
                LicensePermission(
                    license_id=licence.id,
                    action=action,
                    allowed=allowed,
                    condition_text="synthetic demonstration; not a real licence",
                )
            )
        else:
            row.allowed = allowed
    session.flush()
    return licence


def _publisher(session: Session) -> Publisher:
    row = session.scalars(select(Publisher).where(Publisher.name == PUBLISHER_NAME)).first()
    if row is None:
        row = Publisher(name=PUBLISHER_NAME, acronym="SYNTH", url=None)
        session.add(row)
        session.flush()
    return row


def _run_next_job(session: Session, settings, storage, *, label: str) -> Job:
    session.commit()
    factory = get_session_factory()
    with factory() as own:
        outcome = worker.process_one(
            own, settings=settings, storage=storage, worker=f"m023-demo-{label}"
        )
    session.expire_all()
    job = session.scalars(
        select(Job).where(Job.status.in_(("succeeded", "failed"))).order_by(Job.finished_at.desc())
    ).first()
    if outcome != "succeeded" or job is None or job.status != "succeeded":
        raise AppError(
            code="DEMO_JOB_FAILED",
            message=f"{label} job failed: {outcome} {getattr(job, 'error_code', None)}",
            status=500,
        )
    return job


def seed_demo(session: Session) -> dict[str, Any]:
    settings = get_settings()
    if settings.environment != "local":
        raise ConfigurationError("the synthetic raster demonstration is restricted to TERRAMAP_ENVIRONMENT=local")
    storage = get_storage()
    folder = Path(tempfile.mkdtemp(prefix="terramap-m023-fixtures-"))
    fixtures = _fixtures(folder)

    removed = _purge(session)
    for key in removed:
        try:
            if storage.head(key) is not None:
                storage.delete(key)
        except Exception:  # noqa: BLE001 - best effort cleanup
            pass

    _ensure_roles(session)
    curator, analyst, viewer = _ensure_users(session)
    licence = _ensure_licence(session)
    publisher = _publisher(session)
    session.commit()

    results: dict[str, Any] = {"dataset": {}, "layers": [], "jobs": {}, "derived": {}, "accounts": {
        "curator": CURATOR_EMAIL, "analyst": ANALYST_EMAIL, "viewer": VIEWER_EMAIL,
    }, "fixtures": {}}

    def ingest(key: str) -> tuple[Dataset, DatasetVersion, Any, str]:
        info = fixtures[key]
        descriptor = SourceDescriptor(
            slug=DEMO_SLUGS[key],
            title=f"SYNTHETIC Mission 023 raster - {key} (not real geography)",
            domain="environmental",
            filename=info["path"].name,
            local_path=info["path"],
            licence_code=LICENCE_CODE,
            declared_crs=f"EPSG:{info['srid']}",
            version_label=VERSION_LABEL,
            synthetic=True,
            source_reference="mission023:synthetic",
        )
        run = run_ingestion(descriptor, session=session, dry_run=False)
        if run.status != "passed" or run.registration_result is None:
            codes = [check.rule_code for check in run.checks.blocking_failures]
            raise AppError(
                code="DEMO_INGESTION_FAILED",
                message=f"{key} ingestion failed: {codes}",
                status=500,
            )
        result = run.registration_result
        version = session.get(DatasetVersion, result.version_id)
        # Resolve the raw asset id from the registration result.
        from app.modules.catalog.models import Asset

        raw = session.get(Asset, result.asset_ids[0])
        dataset = session.get(Dataset, result.dataset_id)
        version.observation_start = date(2026, 1, 1)
        version.observation_end = date(2026, 12, 1)
        version.publication_date = date(2026, 12, 18)
        version.resolution_text = info["resolution"]
        if dataset.publisher_id is None:
            dataset.publisher_id = publisher.id
        session.flush()
        results["fixtures"][key] = {
            "srid": info["srid"],
            "sha256": raw.sha256 if raw is not None else None,
            "size_bytes": raw.size_bytes if raw is not None else None,
        }
        return dataset, version, raw, result.upload_key if hasattr(result, "upload_key") else ""

    # --- categorical: ingest, derive range_mask, adopt, validate, publish ---
    dataset, version, raw_asset, _ = ingest("categorical")
    actor_job = service.create_job(
        session,
        actor=curator,
        asset_id=raw_asset.id,
        operation="range_mask",
        parameters={"band": 0, "minimum": 2, "maximum": 3},
        settings=settings,
    )
    session.commit()
    job = _run_next_job(session, settings, storage, label="categorical")
    product = session.scalars(select(DerivedProduct).where(DerivedProduct.job_id == job.id)).one()
    adopted = adopt_product(
        session,
        version_id=version.id,
        product_id=product.id,
        actor=curator,
        note="Synthetic Mission 023 demonstration: range_mask 2..3",
        storage=storage,
    )
    session.commit()
    results["jobs"]["categorical_range_mask"] = {
        "id": str(job.id), "operation": job.operation, "status": job.status,
    }
    results["derived"]["categorical_range_mask"] = {
        "product_id": str(product.id),
        "asset_id": adopted.asset.asset_id,
        "operation": product.operation,
        "sha256": product.sha256,
        "validation_passed": bool((product.validation or {}).get("passed")),
    }
    from app.modules.catalog.models import Asset

    derived_asset = session.get(Asset, uuid.UUID(adopted.asset.asset_id))
    validation = curation.validate_version(session, slug=DEMO_SLUGS["categorical"], label=VERSION_LABEL, actor=curator)
    if not validation.passed:
        codes = [item.rule_code for item in validation.findings if not item.passed]
        raise AppError(code="DEMO_VALIDATION_BLOCKED", message=f"categorical: {codes}", status=500)
    curation.publish_version(session, slug=DEMO_SLUGS["categorical"], label=VERSION_LABEL, actor=curator)
    session.commit()
    cat_config = RasterRenderConfig(
        mode="categorical",
        band=0,
        categories=[
            RasterCategory(value=1, color="#4fb3a0", label="Inside synthetic range 2..3"),
            RasterCategory(value=0, color="#e0b84a", label="Outside synthetic range"),
        ],
        resampling="nearest",
    )
    cat_layer = _make_layer(
        session,
        slug=f"{LAYER_PREFIX}categorical-range-mask",
        title="Derived: synthetic categorical range mask (not real geography)",
        dataset=dataset,
        asset=derived_asset,
        config=cat_config,
        order=15,
    )
    results["dataset"]["categorical"] = {"slug": dataset.slug, "version": VERSION_LABEL, "status": "published"}

    # --- continuous: raw float ramp, validate, publish ---
    dataset, version, raw_asset, _ = ingest("continuous")
    validation = curation.validate_version(session, slug=DEMO_SLUGS["continuous"], label=VERSION_LABEL, actor=curator)
    if not validation.passed:
        codes = [item.rule_code for item in validation.findings if not item.passed]
        raise AppError(code="DEMO_VALIDATION_BLOCKED", message=f"continuous: {codes}", status=500)
    curation.publish_version(session, slug=DEMO_SLUGS["continuous"], label=VERSION_LABEL, actor=curator)
    session.commit()
    cont_layer = _make_layer(
        session,
        slug=f"{LAYER_PREFIX}continuous-ramp",
        title="SYNTHETIC continuous terrain ramp (not real elevation)",
        dataset=dataset,
        asset=raw_asset,
        config=RasterRenderConfig(
            mode="ramp", ramp="terrain", display_min=0, display_max=220, resampling="bilinear"
        ),
        order=25,
    )
    results["dataset"]["continuous"] = {"slug": dataset.slug, "version": VERSION_LABEL, "status": "published"}

    # --- RGB: raw three-band composite, validate, publish ---
    dataset, version, raw_asset, _ = ingest("rgb")
    validation = curation.validate_version(session, slug=DEMO_SLUGS["rgb"], label=VERSION_LABEL, actor=curator)
    if not validation.passed:
        codes = [item.rule_code for item in validation.findings if not item.passed]
        raise AppError(code="DEMO_VALIDATION_BLOCKED", message=f"rgb: {codes}", status=500)
    curation.publish_version(session, slug=DEMO_SLUGS["rgb"], label=VERSION_LABEL, actor=curator)
    session.commit()
    rgb_layer = _make_layer(
        session,
        slug=f"{LAYER_PREFIX}rgb-composite",
        title="SYNTHETIC RGB gradient composite (not imagery)",
        dataset=dataset,
        asset=raw_asset,
        config=RasterRenderConfig(mode="rgb", bands=[0, 1, 2], resampling="nearest"),
        order=35,
    )
    results["dataset"]["rgb"] = {"slug": dataset.slug, "version": VERSION_LABEL, "status": "published"}

    # --- projected: UTM 34N categorical, validate and publish ---
    dataset, version, raw_asset, _ = ingest("projected")
    validation = curation.validate_version(session, slug=DEMO_SLUGS["projected"], label=VERSION_LABEL, actor=curator)
    if not validation.passed:
        codes = [item.rule_code for item in validation.findings if not item.passed]
        raise AppError(code="DEMO_VALIDATION_BLOCKED", message=f"projected: {codes}", status=500)
    curation.publish_version(session, slug=DEMO_SLUGS["projected"], label=VERSION_LABEL, actor=curator)
    session.commit()
    utm_layer = _make_layer(
        session,
        slug=f"{LAYER_PREFIX}projected-categorical",
        title="SYNTHETIC projected categorical grid, EPSG:32634 (not real geography)",
        dataset=dataset,
        asset=raw_asset,
        config=RasterRenderConfig(
            mode="categorical",
            band=0,
            categories=[
                RasterCategory(value=1, color="#6aa8d8", label="Synthetic class 1"),
                RasterCategory(value=2, color="#7bc47f", label="Synthetic class 2"),
                RasterCategory(value=3, color="#e6b85c", label="Synthetic class 3"),
                RasterCategory(value=4, color="#c98bb9", label="Synthetic class 4"),
            ],
            resampling="nearest",
        ),
        order=45,
    )
    results["dataset"]["projected"] = {"slug": dataset.slug, "version": VERSION_LABEL, "status": "published"}

    for layer in (cat_layer, cont_layer, rgb_layer, utm_layer):
        results["layers"].append(
            {
                "slug": layer.slug, "title": layer.title, "asset_id": str(layer.asset_id),
                "display_order": layer.display_order, "status": layer.status,
            }
        )
    session.commit()
    results["removed_objects"] = len(removed)
    return results


def _make_layer(
    session: Session,
    *,
    slug: str,
    title: str,
    dataset: Dataset,
    asset,
    config: RasterRenderConfig,
    order: int,
) -> Layer:
    style = Style(
        name=f"SYNTHETIC raster demo {slug}",
        maplibre_style=style_render_payload(config),
        legend=config.legend(),
        version=1,
    )
    session.add(style)
    session.flush()
    layer = Layer(
        slug=slug,
        title=title,
        dataset_id=dataset.id,
        asset_id=asset.id,
        kind="raster",
        geometry_type=None,
        default_style_id=style.id,
        tile_mode="on_demand",
        tile_format="png",
        cache_policy="private_no_store",
        min_zoom=0,
        max_zoom=20,
        is_public=False,
        display_order=order,
        status="published",
    )
    session.add(layer)
    session.flush()
    return layer


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Mission 023 synthetic raster demonstration")
    parser.add_argument("--reset", action="store_true", help="accepted; the build always resets its rows")
    parser.add_argument("--report", default=str(QUALITY / "mission-023-demo.json"))
    args = parser.parse_args()
    session = get_session_factory()()
    try:
        summary = seed_demo(session)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))
    print(f"report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
