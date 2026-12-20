"""Build the Mission 024 synthetic multi-period temporal demonstration.

All rasters are deterministic synthetic fixtures near 20 E, 60 N (Aster Vale).
They are not real observations, not Khulna geography and not measurements.

The script exercises the real ingestion, validation, publication and layer
lifecycle for two four-period datasets:

- ``syn-24-land-cover``: categorical land cover for 2021, 2022, 2024 and 2025
  (2023 is deliberately missing so the gap is shown, not interpolated);
- ``syn-24-continuous``: continuous values for the same periods.

Each version has an explicit observation period, publication date, precision
and one published synthetic raster layer named ``syn-m024-<kind>-<year>``.
The licence is ``SYNTH-M024-DEMO`` (internal view and internal analysis only).

Run in a local environment after ``python -m app.seed``:

    TERRAMAP_ENVIRONMENT=local python -m scripts.mission024_demo --reset
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError, ConfigurationError  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.catalog import curation  # noqa: E402
from app.modules.catalog.models import Asset, Dataset, DatasetVersion  # noqa: E402
from app.modules.iam.models import Role, User, UserRole  # noqa: E402
from app.modules.iam.policy import Actor  # noqa: E402
from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion  # noqa: E402
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter  # noqa: E402
from app.modules.publication.models import Layer, Style  # noqa: E402
from app.modules.reference.models import License, LicensePermission, Publisher  # noqa: E402
from app.modules.rendering.config import (  # noqa: E402
    RasterCategory,
    RasterRenderConfig,
    style_render_payload,
)
from app.modules.storage.factory import get_storage  # noqa: E402
from app.modules.temporal import service as temporal_service  # noqa: E402

YEARS = (2021, 2022, 2024, 2025)
DEMO_SLUGS = {
    "land_cover": "syn-24-land-cover",
    "continuous": "syn-24-continuous",
}
LAYER_PREFIX = "syn-m024-"
LICENCE_CODE = "SYNTH-M024-DEMO"
LICENCE_NAME = "TERRAMAP Mission 024 synthetic temporal demonstration licence (not a real licence)"
PUBLISHER_NAME = "TERRAMAP Mission 024 synthetic temporal demonstration"
PASSWORD_ENV = "TERRAMAP_DEMO_PASSWORD"
CURATOR_EMAIL = "demo.curator@terramap.local"
ANALYST_EMAIL = "demo.analyst@terramap.local"
VIEWER_EMAIL = "demo.viewer@terramap.local"
QUALITY = BACKEND.parent / "docs" / "quality"
SIZE = 96
ORIGIN = (20.0, 60.1)
PIXEL_SIZE = (0.1 / SIZE, -0.1 / SIZE)
ACTION_LIST = ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution")
CLASS_SCHEMA = [
    (1, "Water", "#2f7fb8"),
    (2, "Vegetation", "#3c9a5f"),
    (3, "Cropland", "#d8b74a"),
    (4, "Built-up land", "#b35c44"),
    (5, "Bare ground", "#a89f91"),
]


def _write_tiff(path: Path, data: np.ndarray, *, dtype: str, nodata: float) -> Path:
    rows, cols = data.shape[:2]
    spec = GeoTiffSpec(
        width=cols,
        height=rows,
        bands=1,
        dtype=dtype,
        srid=4326,
        origin=ORIGIN,
        pixel_size=PIXEL_SIZE,
        nodata=nodata,
        strip_rows=min(16, rows),
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for start in range(0, rows, spec.strip_rows):
            writer.write_rows(data[start : start + spec.strip_rows, :, np.newaxis] if data.ndim == 2 else data[start : start + spec.strip_rows])
        writer.close()
    return path


def _land_cover_arrays() -> dict[int, np.ndarray]:
    rr, cc = np.meshgrid(np.arange(SIZE), np.arange(SIZE), indexing="ij")
    base = np.full((SIZE, SIZE), 2, dtype=np.uint8)
    # Synthetic river and pond.
    river = np.abs(cc - (6.0 + rr * 0.55)) <= 2
    pond = ((rr - 72) ** 2 + (cc - 24) ** 2) <= 30
    base[river | pond] = 1
    # Cropland, built-up core and bare ground zones.
    base[(rr >= 58) & (cc <= 32)] = 3
    base[(rr >= 28) & (rr < 48) & (cc >= 18) & (cc < 38)] = 4
    base[(rr >= 74) & (cc >= 58)] = 5
    base[(rr < 22) & (cc >= 62)] = 3
    years = {}
    current = base.copy()
    years[2021] = current.copy()
    # 2022: cropland conversion and a new built-up patch.
    current = current.copy()
    current[(rr >= 50) & (rr < 62) & (cc >= 42) & (cc < 57)] = 3
    current[(rr >= 60) & (rr < 69) & (cc >= 14) & (cc < 23)] = 4
    current[(rr >= 80) & (rr < 89) & (cc >= 64) & (cc < 74)] = 2
    years[2022] = current.copy()
    # 2024: built-up expansion, bare patch and a second pond.
    current = current.copy()
    current[(rr >= 32) & (rr < 52) & (cc >= 19) & (cc < 30)] = 4
    current[(rr >= 70) & (rr < 79) & (cc >= 12) & (cc < 28)] = 5
    pond2 = ((rr - 34) ** 2 + (cc - 72) ** 2) <= 16
    current[pond2] = 1
    current[(rr >= 28) & (rr < 44) & (cc >= 40) & (cc < 54)] = 4
    years[2024] = current.copy()
    # 2025: further growth, cropland to vegetation and bare to built-up.
    current = current.copy()
    current[(rr >= 38) & (rr < 48) & (cc >= 40) & (cc < 56)] = 4
    current[(rr >= 52) & (rr < 60) & (cc >= 42) & (cc < 57)] = 2
    current[(rr >= 76) & (rr < 86) & (cc >= 60) & (cc < 70)] = 4
    years[2025] = current.copy()
    # NoData border and an interior hole shared by all periods.
    for arr in years.values():
        arr[0, :] = 255
        arr[:, 0] = 255
        arr[44:50, 72:78] = 255
    return years


def _continuous_arrays() -> dict[int, np.ndarray]:
    rr, cc = np.meshgrid(np.arange(SIZE), np.arange(SIZE), indexing="ij")
    spatial = 20.0 + 12.0 * (cc / (SIZE - 1)) + 8.0 * (rr / (SIZE - 1))
    spatial += 2.0 * np.sin(rr / 9.0) + 2.0 * np.cos(cc / 11.0)
    anomaly = np.exp(-(((rr - 62.0) / 9.0) ** 2 + ((cc - 52.0) / 11.0) ** 2))
    offsets = {2021: 0.0, 2022: 3.0, 2024: 9.0, 2025: 13.0}
    anomaly_gain = {2021: 0.0, 2022: 2.0, 2024: 7.0, 2025: 11.0}
    result = {}
    for year in YEARS:
        data = (spatial + offsets[year] + anomaly * anomaly_gain[year]).astype("float32")
        data[0, :] = -9999.0
        data[:, 0] = -9999.0
        data[44:50, 72:78] = -9999.0
        result[year] = data
    return result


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
            "SELECT dp.storage_key FROM derived_product dp WHERE dp.source_asset_id IN ("
            "SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
            " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = ANY(:slugs))"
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
        "DELETE FROM style WHERE name LIKE 'SYNTHETIC temporal demo%'",
        f"DELETE FROM dataset_version WHERE dataset_id IN (SELECT id FROM dataset WHERE slug = ANY(:slugs))",
        "DELETE FROM dataset WHERE slug = ANY(:slugs)",
    ):
        params: dict[str, Any] = {"slugs": slugs}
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
    for action in ACTION_LIST:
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


def _categorical_config() -> RasterRenderConfig:
    return RasterRenderConfig(
        mode="categorical",
        band=0,
        categories=[
            RasterCategory(value=value, color=color, label=label)
            for value, label, color in CLASS_SCHEMA
        ],
        resampling="nearest",
    )


def _continuous_config() -> RasterRenderConfig:
    return RasterRenderConfig(
        mode="ramp",
        ramp="terrain",
        display_min=0,
        display_max=70,
        resampling="bilinear",
    )


def _make_layer(
    session: Session,
    *,
    slug: str,
    title: str,
    dataset: Dataset,
    asset: Asset,
    config: RasterRenderConfig,
    order: int,
) -> Layer:
    style = Style(
        name=f"SYNTHETIC temporal demo {slug}",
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


def seed_demo(session: Session) -> dict[str, Any]:
    settings = get_settings()
    if settings.environment != "local":
        raise ConfigurationError("the synthetic temporal demonstration is restricted to TERRAMAP_ENVIRONMENT=local")
    storage = get_storage()
    folder = Path(tempfile.mkdtemp(prefix="terramap-m024-fixtures-"))
    land_cover = _land_cover_arrays()
    continuous = _continuous_arrays()
    fixtures: dict[str, dict[int, Path]] = {"land_cover": {}, "continuous": {}}
    for year in YEARS:
        fixtures["land_cover"][year] = _write_tiff(
            folder / f"syn_m024_land_cover_{year}.tif",
            land_cover[year],
            dtype="uint8",
            nodata=255.0,
        )
        fixtures["continuous"][year] = _write_tiff(
            folder / f"syn_m024_continuous_{year}.tif",
            continuous[year],
            dtype="float32",
            nodata=-9999.0,
        )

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

    results: dict[str, Any] = {
        "mission": "024",
        "date": "2026-12-19",
        "synthetic_only": True,
        "licence": {"code": LICENCE_CODE, "name": LICENCE_NAME},
        "accounts": {"curator": CURATOR_EMAIL, "analyst": ANALYST_EMAIL, "viewer": VIEWER_EMAIL},
        "dataset": {},
        "layers": [],
        "fixtures": {},
        "removed_objects": len(removed),
    }

    titles = {
        "land_cover": "SYNTHETIC Mission 024 land-cover series (2021, 2022, 2024, 2025; not real geography)",
        "continuous": "SYNTHETIC Mission 024 continuous series (2021, 2022, 2024, 2025; not real geography)",
    }
    resolutions = {
        "land_cover": "synthetic 0.0010417 degree grid, 96 x 96 pixels",
        "continuous": "synthetic 0.0010417 degree grid, 96 x 96 pixels",
    }
    configs = {"land_cover": _categorical_config(), "continuous": _continuous_config()}
    for kind_index, (key, slug) in enumerate(DEMO_SLUGS.items()):
        entry: dict[str, Any] = {"slug": slug, "versions": [], "layers": []}
        results["fixtures"][key] = {}
        for index, year in enumerate(YEARS):
            path = fixtures[key][year]
            descriptor = SourceDescriptor(
                slug=slug,
                title=titles[key],
                domain="environmental",
                filename=path.name,
                local_path=path,
                licence_code=LICENCE_CODE,
                declared_crs="EPSG:4326",
                version_label=f"{year}",
                synthetic=True,
                source_reference="mission024:synthetic",
                description=(
                    "SYNTHETIC multi-period demonstration fixture. It is deterministic, "
                    "not real geography and not an observation of Khulna or any place."
                ),
                observation_start=date(year, 1, 1),
                observation_end=date(year, 12, 31),
                observation_precision="year",
                publication_date=date(year + 1, 3, 1),
                publication_precision="day",
                temporal_kind="interval",
            )
            run = run_ingestion(descriptor, session=session, dry_run=False)
            if run.status != "passed" or run.registration_result is None:
                codes = [check.rule_code for check in run.checks.blocking_failures]
                raise AppError(
                    code="DEMO_INGESTION_FAILED",
                    message=f"{key} {year} ingestion failed: {codes}",
                    status=500,
                )
            result = run.registration_result
            version = session.get(DatasetVersion, result.version_id)
            raw = session.get(Asset, result.asset_ids[0])
            dataset = session.get(Dataset, result.dataset_id)
            if raw is None or version is None or dataset is None:
                raise AppError(code="DEMO_INGESTION_FAILED", message="missing registration rows", status=500)
            version.resolution_text = resolutions[key]
            if dataset.publisher_id is None:
                dataset.publisher_id = publisher.id
            dataset.description = (
                "SYNTHETIC multi-period demonstration series. Observation dates are "
                "explicit synthetic period labels; 2023 is intentionally absent."
            )
            session.flush()
            validation = curation.validate_version(
                session, slug=slug, label=version.version_label, actor=curator
            )
            if not validation.passed:
                codes = [item.rule_code for item in validation.findings if not item.passed]
                raise AppError(
                    code="DEMO_VALIDATION_BLOCKED",
                    message=f"{key} {year}: {codes}",
                    status=500,
                )
            curation.publish_version(
                session, slug=slug, label=version.version_label, actor=curator
            )
            session.flush()
            layer_slug = f"{LAYER_PREFIX}{key.replace('_', '-')}-{year}"
            layer_title = (
                f"SYNTHETIC {key.replace('_', ' ')} {year} "
                "(not real geography)"
            )
            layer = _make_layer(
                session,
                slug=layer_slug,
                title=layer_title,
                dataset=dataset,
                asset=raw,
                config=configs[key],
                order=110 + kind_index * 20 + index,
            )
            session.commit()
            entry["versions"].append(
                {
                    "year": year,
                    "version_id": str(version.id),
                    "version_label": version.version_label,
                    "status": version.status,
                    "observation_start": version.observation_start.isoformat() if version.observation_start else None,
                    "observation_end": version.observation_end.isoformat() if version.observation_end else None,
                    "observation_precision": version.observation_precision,
                    "publication_date": version.publication_date.isoformat() if version.publication_date else None,
                    "layer_slug": layer_slug,
                    "asset_sha256": raw.sha256,
                    "size_bytes": raw.size_bytes,
                }
            )
            entry["layers"].append(
                {
                    "slug": layer.slug,
                    "title": layer.title,
                    "asset_id": str(layer.asset_id),
                    "display_order": layer.display_order,
                    "status": layer.status,
                    "version_label": version.version_label,
                }
            )
            results["fixtures"][key][str(year)] = {
                "sha256": raw.sha256,
                "size_bytes": raw.size_bytes,
                "srid": 4326,
                "class_pixels": (
                    {str(code): int((land_cover[year] == code).sum()) for code, _label, _c in CLASS_SCHEMA}
                    if key == "land_cover"
                    else None
                ),
            }
            results["layers"].append(entry["layers"][-1])
        results["dataset"][key] = entry

    # Verify through the real discovery service: four sorted observations and a
    # visible 2023 gap, no interpolation.
    discovery: dict[str, Any] = {}
    for key, slug in DEMO_SLUGS.items():
        detail = temporal_service.temporal_dataset_detail(session, slug, curator)
        discovery[key] = {
            "slug": detail.slug,
            "synthetic": detail.synthetic,
            "observation_count": detail.observation_count,
            "period_labels": detail.period_labels,
            "observation_starts": [item.observation_start.isoformat() if item.observation_start else None for item in detail.observations],
            "observation_versions": [item.version_label for item in detail.observations],
            "observation_layer_slugs": [[layer.slug for layer in item.layers] for item in detail.observations],
            "gaps": [
                {
                    "after": gap.after.isoformat(),
                    "before": gap.before.isoformat(),
                    "days": gap.days,
                    "missing_years": gap.missing_years,
                    "missing_months": gap.missing_months,
                }
                for gap in detail.gaps
            ],
        }
    results["discovery"] = discovery
    session.commit()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Mission 024 synthetic temporal demonstration")
    parser.add_argument("--reset", action="store_true", help="accepted; the build always resets its rows")
    parser.add_argument("--report", default=str(QUALITY / "mission-024-demo.json"))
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
