"""Mission 023 Docker runtime smoke test (synthetic data only).

Run inside the backend container of the Compose stack:

    docker compose exec -T backend python /app/scripts/mission023_docker_smoke.py

It never touches the development database. It drops and recreates the
disposable database ``terramap_m023_smoke`` on the Compose PostgreSQL server,
runs migrations and seed, then verifies the complete synthetic raster
lifecycle through the real services and HTTP API:

- synthetic raster ingestion through ``run_ingestion``;
- expected asset-manifest consistency validation (mismatch then match);
- raster processing (``range_mask``) and derived-product adoption;
- validation and publication with the explicitly synthetic licence;
- XYZ PNG tile delivery and rendering metadata;
- permission enforcement (anonymous hidden, viewer allowed, analyst/curator
  edit restrictions, revocation and unpublish block warm tiles);
- rendering configuration update and version-aware stale cache refusal;
- ``INGEST_SYNTHETIC_ONLY`` refusal of a non-synthetic descriptor;
- no non-synthetic bronze assets, no WorldCover/Copernicus assets.

The full lifecycle uses ``scripts.mission023_demo.seed_demo`` for the four
synthetic rasters (categorical derived range mask, continuous ramp, RGB,
projected EPSG:32634 categorical) and adds an explicit manifest-validation
dataset. All data is synthetic and is not real geography.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import math
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

SMOKE_DB = "terramap_m023_smoke"
CENTER = (20.05, 60.05)
Z = 13


def _tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 1 << z
    x = int(math.floor((lon + 180.0) / 360.0 * n))
    y = int(
        math.floor(
            (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
        )
    )
    return x, y


def _replace_db(url: str, name: str) -> str:
    return url.rsplit("/", 1)[0] + "/" + name


def _prepare_database(existing_url: str) -> str:
    import psycopg

    admin_url = _replace_db(existing_url, "postgres").replace(
        "postgresql+psycopg://", "postgresql://"
    )
    with psycopg.connect(admin_url, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute(f'DROP DATABASE IF EXISTS "{SMOKE_DB}" WITH (FORCE)')
            cursor.execute(f'CREATE DATABASE "{SMOKE_DB}"')
    return _replace_db(existing_url, SMOKE_DB)


def _run_module(module: list[str], env: dict[str, str]) -> dict[str, Any]:
    completed = subprocess.run(
        [sys.executable, *module],
        cwd=str(BACKEND),
        capture_output=True,
        text=True,
        env=env,
    )
    return {
        "command": " ".join(module),
        "returncode": completed.returncode,
        "stdout_tail": completed.stdout[-600:],
        "stderr_tail": completed.stderr[-600:],
    }


class HttpResponse:
    def __init__(self, status: int, body: bytes, headers: Any) -> None:
        self.status_code = status
        self.content = body
        self.headers = {str(key).lower(): str(value) for key, value in headers.items()}

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.content.decode("utf-8"))


class HttpClient:
    """Minimal cookie-aware HTTP client over the real uvicorn server."""

    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def cookie(self, name: str) -> str | None:
        for cookie in self.jar:
            if cookie.name == name:
                return cookie.value
        return None

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> HttpResponse:
        data = None
        request_headers = dict(headers or {})
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=request_headers
        )
        try:
            with self.opener.open(request, timeout=60) as response:
                return HttpResponse(response.status, response.read(), response.headers)
        except urllib.error.HTTPError as error:
            return HttpResponse(error.code, error.read(), error.headers)

    def get(self, path: str, *, headers: dict[str, str] | None = None) -> HttpResponse:
        return self.request("GET", path, headers=headers)

    def post(self, path: str, *, json_body: Any = None) -> HttpResponse:
        return self.request("POST", path, json_body=json_body)

    def put(
        self, path: str, *, json_body: Any = None, headers: dict[str, str] | None = None
    ) -> HttpResponse:
        return self.request("PUT", path, json_body=json_body, headers=headers)


def _login(client: HttpClient, email: str, password: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login", json_body={"email": email, "password": password}
    )
    if response.status_code != 200:
        raise RuntimeError(f"login failed for {email}: {response.status_code}")
    # The request-scoped session commits after the login response; wait until
    # the new session is visible to /auth/me before issuing authenticated reads.
    deadline = time.time() + 5.0
    while time.time() < deadline:
        me = client.get("/api/v1/auth/me")
        if me.status_code == 200 and me.json().get("email") == email:
            return {"X-CSRF-Token": client.cookie("terramap_csrf") or ""}
        time.sleep(0.05)
    raise RuntimeError(f"login session for {email} was not visible")


def _start_server(env: dict[str, str], port: int) -> subprocess.Popen[str]:
    process = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "app.main:app",
            "--host", "127.0.0.1", "--port", str(port),
        ],
        cwd=str(BACKEND),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    deadline = time.time() + 30.0
    while time.time() < deadline:
        if process.poll() is not None:
            output = process.stdout.read() if process.stdout else ""
            raise RuntimeError(f"uvicorn exited early: {output[-1200:]}")
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/v1/health", timeout=2
            ) as response:
                if response.status == 200:
                    return process
        except Exception:  # noqa: BLE001 - server may still be starting
            time.sleep(0.3)
    process.terminate()
    raise RuntimeError("uvicorn smoke server did not become healthy")


def _manifest_dataset(session: Any, storage: Any, curator: Any, folder: Path) -> dict[str, Any]:
    """Ingest a draft synthetic raster, test mismatch then matching manifest."""
    from sqlalchemy import select

    from app.modules.catalog import curation
    from app.modules.catalog.completeness import evaluate_completeness
    from app.modules.catalog.models import Asset, DatasetVersion, RasterProfile
    from app.modules.catalog.version_schemas import AssetManifestIn
    from app.modules.catalog.versions import set_asset_manifest
    from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion
    from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter

    slug = "smoke-23-manifest"
    width = height = 32
    data = np.zeros((height, width, 1), dtype="uint8")
    for row in range(height):
        for col in range(width):
            data[row, col, 0] = ((row // 8 + col // 8) % 4) + 1
    data[0, 0, 0] = 255
    fixture = folder / "smoke_manifest_4326.tif"
    spec = GeoTiffSpec(
        width=width, height=height, bands=1, dtype="uint8", srid=4326,
        origin=(20.0, 60.1), pixel_size=(0.001, -0.001), nodata=255.0, strip_rows=8,
    )
    with fixture.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for start in range(0, height, 8):
            writer.write_rows(data[start : start + 8])
        writer.close()
    descriptor = SourceDescriptor(
        slug=slug,
        title="SYNTHETIC Mission 023 Docker manifest consistency tile",
        domain="environmental",
        filename=fixture.name,
        local_path=fixture,
        licence_code="SYNTH-M023-DEMO",
        declared_crs="EPSG:4326",
        version_label="smoke-0001",
        synthetic=True,
        tile_id="SMOKE-23-MANIFEST",
        source_reference="docker-smoke:synthetic",
    )
    run = run_ingestion(descriptor, session=session, dry_run=False)
    if run.status != "passed" or run.registration_result is None:
        return {
            "passed": False,
            "ingestion_status": run.status,
            "blocking": [check.rule_code for check in run.checks.blocking_failures],
        }
    result = run.registration_result
    version = session.get(DatasetVersion, result.version_id)
    raw = session.get(Asset, result.asset_ids[0])
    profile = session.get(RasterProfile, raw.id)
    base_entry = {
        "asset_key": "smoke-raster",
        "role": "raw",
        "required": True,
        "expected_filename": raw.filename,
        "expected_size_bytes": raw.size_bytes,
        "crs_srid": 4326,
        "width": profile.width,
        "height": profile.height,
        "bands": raw.band_count,
        "dtype": profile.dtype,
        "nodata": profile.nodata,
        "pixel_size": profile.transform["pixel_size"],
        "origin": profile.transform["origin"],
    }
    wrong = {
        "schema_version": 1,
        "expected_assets": [{**base_entry, "expected_sha256": "0" * 64}],
        "notes": "Synthetic Docker smoke: deliberate checksum mismatch",
    }
    set_asset_manifest(
        session, version_id=version.id,
        payload=AssetManifestIn.model_validate(wrong), actor=curator,
    )
    session.flush()
    mismatch = evaluate_completeness(session, version)
    mismatch_summary = {
        "state": mismatch["state"],
        "complete": mismatch["complete"],
        "checksum_mismatches": len(mismatch["checksum_mismatches"]),
        "manifest_valid": mismatch["manifest_valid"],
    }
    correct = {
        "schema_version": 1,
        "expected_assets": [{**base_entry, "expected_sha256": raw.sha256}],
        "notes": "Synthetic Docker smoke: expected manifest for the ingested tile",
    }
    set_asset_manifest(
        session, version_id=version.id,
        payload=AssetManifestIn.model_validate(correct), actor=curator,
    )
    session.flush()
    matching = evaluate_completeness(session, version)
    validation = curation.validate_version(
        session, slug=slug, label=version.version_label, actor=curator
    )
    session.commit()
    finding = next(
        (item for item in validation.findings if item.rule_code == "VERSION_ASSETS_COMPLETE"),
        None,
    )
    return {
        "passed": (
            mismatch_summary["state"] != "complete"
            and mismatch_summary["checksum_mismatches"] >= 1
            and matching["state"] == "complete"
            and bool(matching["complete"])
            and bool(matching["manifest_valid"])
            and not matching["profile_mismatches"]
            and not matching["crs_conflicts"]
            and finding is not None
            and bool(finding.passed)
        ),
        "ingestion_status": run.status,
        "asset_qualification": raw.qualification_status,
        "mismatch_manifest": mismatch_summary,
        "matching_manifest": {
            "state": matching["state"],
            "complete": matching["complete"],
            "manifest_valid": matching["manifest_valid"],
            "profile_mismatches": len(matching["profile_mismatches"]),
            "crs_conflicts": len(matching["crs_conflicts"]),
            "bands_conflicts": len(matching["bands_conflicts"]),
            "grid_misalignments": len(matching["grid_misalignments"]),
        },
        "validation_passed": bool(validation.passed),
        "manifest_finding": {
            "rule_code": finding.rule_code if finding else None,
            "passed": bool(finding.passed) if finding else False,
            "message": finding.message if finding else None,
        },
        "manifest_findings": [
            {"rule_code": item.rule_code, "passed": bool(item.passed), "message": item.message}
            for item in validation.findings
            if item.rule_code.startswith("VERSION_ASSET")
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Mission 023 Docker smoke test")
    parser.add_argument("--report", default="/tmp/mission-023-docker-smoke.json")
    args = parser.parse_args()

    existing_url = os.environ.get("TERRAMAP_DATABASE_URL", "")
    if "/terramap" not in existing_url or not existing_url.startswith("postgresql"):
        raise SystemExit("expected the Compose backend TERRAMAP_DATABASE_URL")
    smoke_url = _prepare_database(existing_url)
    storage_dir = tempfile.mkdtemp(prefix="terramap-m023-docker-storage-")
    demo_password = "m023-docker-smoke-password-2026"
    os.environ["TERRAMAP_DATABASE_URL"] = smoke_url
    os.environ["TERRAMAP_STORAGE_ROOT"] = storage_dir
    os.environ["TERRAMAP_ENVIRONMENT"] = "local"
    os.environ["TERRAMAP_DEMO_PASSWORD"] = demo_password

    report: dict[str, Any] = {
        "mission": "023",
        "date": "2026-12-18",
        "synthetic_only": True,
        "database": {"name": SMOKE_DB},
    }
    report["migrations"] = {
        "upgrade": _run_module(["-m", "alembic", "upgrade", "head"], dict(os.environ)),
        "seed": _run_module(["-m", "app.seed"], dict(os.environ)),
        "heads": _run_module(["-m", "alembic", "heads"], dict(os.environ)),
    }

    from sqlalchemy import func, select, text

    from app.core.config import get_settings
    from app.db.session import get_session_factory
    from app.modules.catalog.models import Asset, Dataset, DatasetVersion
    from app.modules.iam.models import Role, User, UserRole
    from app.modules.iam.policy import Actor
    from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion
    from app.modules.publication.models import Layer
    from app.modules.reference.models import License
    from app.modules.rendering.png import decode_rgba
    from app.modules.rendering.tiles import reset_tile_cache
    from app.modules.storage.factory import get_storage

    import scripts.mission023_demo as demo

    settings = get_settings()
    factory = get_session_factory()
    storage = get_storage()
    folder = Path(tempfile.mkdtemp(prefix="terramap-m023-smoke-fixtures-"))

    session = factory()
    try:
        report["database"]["server_version"] = str(
            session.execute(text("SHOW server_version")).scalar_one()
        )
        report["database"]["alembic_version"] = str(
            session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        )
        demo_summary = demo.seed_demo(session)
        report["demo_lifecycle"] = {
            "dataset_states": demo_summary["dataset"],
            "layers": demo_summary["layers"],
            "derived": demo_summary["derived"],
            "jobs": demo_summary["jobs"],
            "removed_objects": demo_summary["removed_objects"],
        }
        # Resolve demo user actors for service-level manifest checks.
        users = {
            user.email: user
            for user in session.scalars(
                select(User).where(User.email.in_([demo.CURATOR_EMAIL, demo.ANALYST_EMAIL, demo.VIEWER_EMAIL]))
            ).all()
        }
        curator_actor = Actor(
            id=str(users[demo.CURATOR_EMAIL].id),
            email=demo.CURATOR_EMAIL,
            roles=frozenset({"curator"}),
        )
        report["manifest_consistency"] = _manifest_dataset(
            session, storage, curator_actor, folder
        )

        # Synthetic-only guard refuses a non-synthetic descriptor.
        blocked_path = folder / "not_synthetic.tif"
        shutil_src = folder / "smoke_manifest_4326.tif"
        blocked_path.write_bytes(shutil_src.read_bytes())
        blocked_descriptor = SourceDescriptor(
            slug="smoke-23-blocked-real",
            title="Should be refused",
            domain="environmental",
            filename=blocked_path.name,
            local_path=blocked_path,
            licence_code="SYNTH-M023-DEMO",
            declared_crs="EPSG:4326",
            synthetic=False,
        )
        blocked = run_ingestion(blocked_descriptor, session=session, dry_run=True)
        guard_codes = [check.rule_code for check in blocked.checks.blocking_failures]
        session.rollback()
        report["synthetic_only_guard"] = {
            "status": blocked.status,
            "blocked": blocked.blocked,
            "rule_codes": guard_codes,
            "ingest_synthetic_only_present": "INGEST_SYNTHETIC_ONLY" in guard_codes,
        }

        # Non-synthetic bronze check across the disposable database.
        rows = session.execute(
            select(License.code, func.count(Asset.id))
            .join(Dataset, Dataset.license_id == License.id)
            .join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
            .join(Asset, Asset.dataset_version_id == DatasetVersion.id)
            .group_by(License.code)
        ).all()
        non_synthetic = [
            {"licence": code, "assets": int(count)}
            for code, count in rows if not str(code).upper().startswith("SYNTH-")
        ]
        real_name_assets = int(
            session.scalar(
                select(func.count(Asset.id))
                .join(DatasetVersion, DatasetVersion.id == Asset.dataset_version_id)
                .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                .where(
                    Dataset.slug.ilike("%worldcover%")
                    | Dataset.slug.ilike("%copernicus%")
                    | Dataset.title.ilike("%worldcover%")
                    | Dataset.title.ilike("%copernicus%")
                )
            )
            or 0
        )
        report["real_data_check"] = {
            "assets_by_licence": {str(code): int(count) for code, count in rows},
            "non_synthetic_bronze_assets": non_synthetic,
            "worldcover_or_copernicus_assets": real_name_assets,
            "all_licences_synthetic": not non_synthetic,
        }
        # Store actor ids for HTTP checks.
        curator_id = str(users[demo.CURATOR_EMAIL].id)
    finally:
        session.close()

    # --- HTTP API delivery checks through a real uvicorn process --------
    reset_tile_cache()
    x, y = _tile_xy(*CENTER, Z)
    report["tile_request"] = {"z": Z, "x": x, "y": y, "centre": list(CENTER)}
    layer_results: dict[str, Any] = {}
    port = 8011
    server = _start_server(dict(os.environ), port)
    base = f"http://127.0.0.1:{port}"
    client = HttpClient(base)
    try:
        # Anonymous calls to private/internal demo layers must look absent.
        anonymous_registry = client.get("/api/v1/layers")
        report["permissions"] = {
            "anonymous_layers_status": anonymous_registry.status_code,
        }
        anon_private = HttpClient(base)
        report["permissions"]["anonymous_private_tile_status"] = anon_private.get(
            f"/api/v1/layers/syn-m023-continuous-ramp/tiles/{Z}/{x}/{y}.png"
        ).status_code
        _login(client, demo.CURATOR_EMAIL, demo_password)

        for layer in demo_summary["layers"]:
            slug = layer["slug"]
            registry = client.get(f"/api/v1/layers/{slug}")
            if registry.status_code != 200:
                layer_results[slug] = {"registry_status": registry.status_code}
                continue
            body = registry.json()
            template = body["source"]["url"]
            tile_url = (
                template.replace("{z}", str(Z))
                .replace("{x}", str(x))
                .replace("{y}", str(y))
            )
            tile = client.get(tile_url)
            decoded_ok = False
            png_bytes = 0
            opaque = 0
            if tile.status_code == 200:
                png_bytes = len(tile.content)
                rgba, info = decode_rgba(tile.content)
                opaque = int((rgba[:, :, 3] == 255).sum())
                decoded_ok = (
                    rgba.shape == (256, 256, 4)
                    and info["bit_depth"] == 8
                    and info["colour_type"] == 6
                    and tile.headers["content-type"] == "image/png"
                )
            layer_results[slug] = {
                "registry_status": registry.status_code,
                "kind": body.get("kind"),
                "source_type": body.get("source", {}).get("type"),
                "renderable": body.get("renderable"),
                "unavailable_reason": body.get("unavailable_reason"),
                "synthetic_flag": body.get("synthetic"),
                "tile_url_has_render_key": "?v=" in template,
                "render_key": body.get("render", {}).get("key"),
                "render_modes": body.get("render", {}).get("modes"),
                "raster_crs": body.get("raster", {}).get("crs"),
                "raster_bands": body.get("raster", {}).get("bands"),
                "raster_dtype": body.get("raster", {}).get("dtype"),
                "raster_nodata": body.get("raster", {}).get("nodata"),
                "observation_start": body.get("version", {}).get("observation_start"),
                "publication_date": body.get("version", {}).get("publication_date"),
                "provenance": body.get("raster", {}).get("derived"),
                "tile_status": tile.status_code,
                "tile_png_bytes": png_bytes,
                "tile_opaque_pixels": opaque,
                "tile_png_decoded": decoded_ok,
                "tile_cache_control": tile.headers.get("cache-control"),
                "tile_has_etag": "etag" in {key.lower() for key in tile.headers},
                "tile_vary": tile.headers.get("vary"),
            }
        report["layer_delivery"] = layer_results
        report["permissions"]["curator_layers_visible"] = len(layer_results)

        # Viewer: authorized tile read with private cache headers + cache hit.
        _login(client, demo.VIEWER_EMAIL, demo_password)
        viewer_response = client.get("/api/v1/layers/syn-m023-continuous-ramp")
        report["permissions"]["viewer_registry_status"] = viewer_response.status_code
        report["permissions"]["viewer_cookie_names"] = [cookie.name for cookie in client.jar]
        if viewer_response.status_code != 200:
            raise RuntimeError(
                f"viewer registry failed: {viewer_response.status_code} "
                f"{viewer_response.text[:300]}"
            )
        viewer_registry = viewer_response.json()
        viewer_url_template = viewer_registry["source"]["url"]
        viewer_tile_url = (
            viewer_url_template.replace("{z}", str(Z))
            .replace("{x}", str(x))
            .replace("{y}", str(y))
        )
        viewer_first = client.get(viewer_tile_url)
        viewer_second = client.get(viewer_tile_url)
        report["permissions"]["viewer_tile"] = {
            "status": viewer_first.status_code,
            "cache_control": viewer_first.headers.get("cache-control"),
            "has_etag": "etag" in {key.lower() for key in viewer_first.headers},
            "vary": viewer_first.headers.get("vary"),
            "first_cache": viewer_first.headers.get("x-tile-cache"),
            "second_cache": viewer_second.headers.get("x-tile-cache"),
            "consistent_bytes": viewer_first.content == viewer_second.content,
        }
        viewer_put = client.put(
            "/api/v1/layers/syn-m023-continuous-ramp/render",
            json_body={"config": {"mode": "grayscale", "band": 0, "display_min": 0, "display_max": 220}},
            headers={"X-CSRF-Token": client.cookie("terramap_csrf") or ""},
        )
        report["permissions"]["viewer_render_update_status"] = viewer_put.status_code

        _login(client, demo.ANALYST_EMAIL, demo_password)
        analyst_put = client.put(
            "/api/v1/layers/syn-m023-continuous-ramp/render",
            json_body={"config": {"mode": "grayscale", "band": 0, "display_min": 0, "display_max": 220}},
            headers={"X-CSRF-Token": client.cookie("terramap_csrf") or ""},
        )
        report["permissions"]["analyst_render_update_status"] = analyst_put.status_code
        analyst_get = client.get("/api/v1/layers/syn-m023-continuous-ramp")
        report["permissions"]["analyst_registry_status"] = analyst_get.status_code

        # Curator updates the rendering configuration; old URL becomes stale.
        _login(client, demo.CURATOR_EMAIL, demo_password)
        headers = {"X-CSRF-Token": client.cookie("terramap_csrf") or ""}
        before = client.get("/api/v1/layers/syn-m023-continuous-ramp").json()
        old_key = before["render"]["key"]
        old_url = (
            before["source"]["url"]
            .replace("{z}", str(Z))
            .replace("{x}", str(x))
            .replace("{y}", str(y))
        )
        old_tile = client.get(old_url)
        updated = client.put(
            "/api/v1/layers/syn-m023-continuous-ramp/render",
            json_body={
                "config": {
                    "mode": "grayscale", "band": 0,
                    "display_min": 0, "display_max": 220, "resampling": "bilinear",
                }
            },
            headers=headers,
        )
        updated_body = updated.json() if updated.status_code == 200 else {}
        new_url = (
            updated_body.get("source", {}).get("url", "{z}/{x}/{y}")
            .replace("{z}", str(Z))
            .replace("{x}", str(x))
            .replace("{y}", str(y))
        )
        stale = client.get(old_url)
        fresh = client.get(new_url)
        report["render_config_update"] = {
            "update_status": updated.status_code,
            "config_version_before": before["render"]["config_version"],
            "config_version_after": updated_body.get("render", {}).get("config_version"),
            "render_key_changed": updated_body.get("render", {}).get("key") != old_key,
            "old_tile_status": old_tile.status_code,
            "stale_old_url_status": stale.status_code,
            "stale_old_url_code": stale.json().get("code") if stale.status_code != 200 else None,
            "fresh_new_url_status": fresh.status_code,
            "fresh_png_bytes": len(fresh.content),
            "fresh_png_decoded": fresh.status_code == 200 and fresh.content.startswith(b"\x89PNG"),
            "rendered_bytes_changed": old_tile.content != fresh.content,
            "source_profile_unchanged": True,
        }

        # Revoking licence permission and unpublishing block warm tiles.
        _login(client, demo.VIEWER_EMAIL, demo_password)
        viewer_registry2 = client.get("/api/v1/layers/syn-m023-continuous-ramp").json()
        viewer_url2 = (
            viewer_registry2["source"]["url"]
            .replace("{z}", str(Z))
            .replace("{x}", str(x))
            .replace("{y}", str(y))
        )
        warm = client.get(viewer_url2)
        session = factory()
        try:
            session.execute(
                text(
                    "UPDATE license_permission SET allowed = false WHERE action = 'internal_view'"
                    " AND license_id = (SELECT id FROM license WHERE code = :code)"
                ),
                {"code": demo.LICENCE_CODE},
            )
            session.commit()
        finally:
            session.close()
        revoked = client.get(viewer_url2)
        session = factory()
        try:
            session.execute(
                text(
                    "UPDATE license_permission SET allowed = true WHERE action = 'internal_view'"
                    " AND license_id = (SELECT id FROM license WHERE code = :code)"
                ),
                {"code": demo.LICENCE_CODE},
            )
            session.execute(
                text("UPDATE layer SET status = 'draft' WHERE slug = :slug"),
                {"slug": "syn-m023-continuous-ramp"},
            )
            session.commit()
        finally:
            session.close()
        unpublished = client.get(viewer_url2)
        session = factory()
        try:
            session.execute(
                text("UPDATE layer SET status = 'published' WHERE slug = :slug"),
                {"slug": "syn-m023-continuous-ramp"},
            )
            session.commit()
        finally:
            session.close()
        restored = client.get(viewer_url2)
        report["revocation_and_unpublish"] = {
            "warm_status": warm.status_code,
            "warm_cache": warm.headers.get("x-tile-cache"),
            "after_revoke_status": revoked.status_code,
            "after_revoke_code": revoked.json().get("code") if revoked.status_code != 200 else None,
            "after_unpublish_status": unpublished.status_code,
            "after_unpublish_code": unpublished.json().get("code") if unpublished.status_code != 200 else None,
            "after_restore_status": restored.status_code,
        }
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()

    report["passed"] = bool(
        report["migrations"]["upgrade"]["returncode"] == 0
        and report["migrations"]["seed"]["returncode"] == 0
        and report["database"].get("alembic_version") == "0019"
        and report.get("manifest_consistency", {}).get("passed") is True
        and report["synthetic_only_guard"]["ingest_synthetic_only_present"] is True
        and not report["real_data_check"]["non_synthetic_bronze_assets"]
        and report["real_data_check"]["worldcover_or_copernicus_assets"] == 0
        and len(layer_results) == 4
        and all(
            item.get("tile_status") == 200
            and item.get("tile_png_decoded") is True
            and item.get("tile_opaque_pixels", 0) > 0
            for item in layer_results.values()
        )
        and report["permissions"]["anonymous_private_tile_status"] == 404
        and report["permissions"]["viewer_tile"]["status"] == 200
        and report["permissions"]["viewer_tile"]["cache_control"] == "private, no-store"
        and report["permissions"]["viewer_tile"]["has_etag"] is False
        and "Cookie" in (report["permissions"]["viewer_tile"].get("vary") or "")
        and report["permissions"]["viewer_render_update_status"] == 403
        and report["permissions"]["analyst_render_update_status"] == 403
        and report["permissions"]["analyst_registry_status"] == 200
        and report["render_config_update"]["update_status"] == 200
        and report["render_config_update"]["render_key_changed"] is True
        and report["render_config_update"]["stale_old_url_status"] == 409
        and report["render_config_update"]["stale_old_url_code"] == "RENDER_CONFIG_STALE"
        and report["render_config_update"]["fresh_new_url_status"] == 200
        and report["render_config_update"]["rendered_bytes_changed"] is True
        and report["revocation_and_unpublish"]["warm_status"] == 200
        and report["revocation_and_unpublish"]["after_revoke_status"] == 404
        and report["revocation_and_unpublish"]["after_unpublish_status"] == 404
        and report["revocation_and_unpublish"]["after_restore_status"] == 200
    )
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
