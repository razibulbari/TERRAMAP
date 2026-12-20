"""Mission 024 Docker runtime smoke test (synthetic data only).

Run inside the backend container of the Compose stack:

    docker compose exec -T backend python /app/scripts/mission024_docker_smoke.py

It never touches the development database. It drops and recreates the
disposable database ``terramap_m024_smoke`` on the Compose PostgreSQL server,
runs migrations and seed, then verifies the synthetic temporal lifecycle
through the real services and HTTP API:

- migration head is 0020;
- ``scripts.mission024_demo.seed_demo`` publishes two four-period synthetic
  datasets with 2023 gaps and one renderable layer per observation;
- temporal discovery and explicit observation-date selection return only
  matching published versions (no latest substitution, no interpolation);
- land-cover transition, continuous difference/threshold, and temporal
  statistics jobs execute through the real worker, store draft derived
  products and return reconciled structured results;
- shared display configuration can be compared and re-applied through the
  rendering API;
- synthetic-only and pilot admission governance gates remain active:
  ``INGEST_SYNTHETIC_ONLY`` blocks a non-synthetic descriptor, ODbL-1.0 is
  unreviewed with permissions denied and no pilot admission exists;
- anonymous/private access, viewer/analyst job restrictions and private raster
  tile headers are enforced.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import math
import os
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

SMOKE_DB = "terramap_m024_smoke"
CENTER = (20.05, 60.05)
Z = 13
NODATA_PIXELS = 227
VALID_PIXELS = 96 * 96 - NODATA_PIXELS
CLASS_SCHEMA = [
    {"code": 1, "label": "Water"},
    {"code": 2, "label": "Vegetation"},
    {"code": 3, "label": "Cropland"},
    {"code": 4, "label": "Built-up land"},
    {"code": 5, "label": "Bare ground"},
]


def _tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 1 << z
    x = int(math.floor((lon + 180.0) / 360.0 * n))
    y = int(math.floor((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n))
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
    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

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
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=request_headers)
        try:
            with self.opener.open(request, timeout=60) as response:
                return HttpResponse(response.status, response.read(), response.headers)
        except urllib.error.HTTPError as error:
            return HttpResponse(error.code, error.read(), error.headers)

    def get(self, path: str, *, headers: dict[str, str] | None = None) -> HttpResponse:
        return self.request("GET", path, headers=headers)

    def post(self, path: str, *, json_body: Any = None, headers: dict[str, str] | None = None) -> HttpResponse:
        return self.request("POST", path, json_body=json_body, headers=headers)

    def put(self, path: str, *, json_body: Any = None, headers: dict[str, str] | None = None) -> HttpResponse:
        return self.request("PUT", path, json_body=json_body, headers=headers)


def _login(client: HttpClient, email: str, password: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json_body={"email": email, "password": password})
    if response.status_code != 200:
        raise RuntimeError(f"login failed for {email}: {response.status_code} {response.text[:200]}")
    deadline = time.time() + 5.0
    while time.time() < deadline:
        me = client.get("/api/v1/auth/me")
        if me.status_code == 200 and me.json().get("email") == email:
            return {"X-CSRF-Token": client.cookie("terramap_csrf") or ""}
        time.sleep(0.05)
    raise RuntimeError(f"login session for {email} was not visible")


def _start_server(env: dict[str, str], port: int) -> subprocess.Popen[str]:
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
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
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=2) as response:
                if response.status == 200:
                    return process
        except Exception:  # noqa: BLE001
            time.sleep(0.3)
    process.terminate()
    raise RuntimeError("uvicorn smoke server did not become healthy")


def main() -> int:
    parser = argparse.ArgumentParser(description="Mission 024 Docker smoke test")
    parser.add_argument("--report", default="/tmp/mission-024-docker-smoke.json")
    args = parser.parse_args()

    existing_url = os.environ.get("TERRAMAP_DATABASE_URL", "")
    if "/terramap" not in existing_url or not existing_url.startswith("postgresql"):
        raise SystemExit("expected the Compose backend TERRAMAP_DATABASE_URL")
    smoke_url = _prepare_database(existing_url)
    storage_dir = tempfile.mkdtemp(prefix="terramap-m024-docker-storage-")
    demo_password = "m024-docker-smoke-password-2026"
    os.environ["TERRAMAP_DATABASE_URL"] = smoke_url
    os.environ["TERRAMAP_STORAGE_ROOT"] = storage_dir
    os.environ["TERRAMAP_ENVIRONMENT"] = "local"
    os.environ["TERRAMAP_DEMO_PASSWORD"] = demo_password
    report: dict[str, Any] = {
        "mission": "024",
        "date": "2026-12-19",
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
    from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion
    from app.modules.processing import worker
    from app.modules.processing.models import DerivedProduct, Job
    from app.modules.publication.models import Layer
    from app.modules.reference.models import License, LicensePermission
    from app.modules.rendering.png import decode_rgba
    from app.modules.storage.factory import get_storage
    from app.modules.temporal.models import PilotAdmission

    import scripts.mission024_demo as demo

    settings = get_settings()
    factory = get_session_factory()
    storage = get_storage()
    folder = Path(tempfile.mkdtemp(prefix="terramap-m024-smoke-fixtures-"))
    session = factory()
    try:
        report["database"]["server_version"] = str(session.execute(text("SHOW server_version")).scalar_one())
        report["database"]["alembic_version"] = str(
            session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        )
        demo_summary = demo.seed_demo(session)
        report["demo_lifecycle"] = {
            "dataset": {
                key: {
                    "slug": value["slug"],
                    "versions": len(value["versions"]),
                    "years": [item["year"] for item in value["versions"]],
                    "layers": [item["layer_slug"] for item in value["versions"]],
                }
                for key, value in demo_summary["dataset"].items()
            },
            "gaps": {
                key: value["gaps"] for key, value in demo_summary["discovery"].items()
            },
            "licence": demo_summary["licence"],
            "removed_objects": demo_summary["removed_objects"],
        }

        # Synthetic-only guard refuses a non-synthetic descriptor before any byte is read.
        blocked_path = folder / "not_synthetic.tif"
        demo._write_tiff(
            blocked_path,
            np.ones((8, 8), dtype="uint8"),
            dtype="uint8",
            nodata=255.0,
        )
        blocked_descriptor = SourceDescriptor(
            slug="smoke-24-blocked-real",
            title="Should be refused",
            domain="environmental",
            filename=blocked_path.name,
            local_path=blocked_path,
            licence_code=demo.LICENCE_CODE,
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

        # Governance and real-data checks across the disposable database.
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
        odbl = session.scalars(select(License).where(License.code == "ODbL-1.0")).first()
        odbl_permissions = []
        odbl_allowed = 0
        if odbl is not None:
            permission_rows = session.scalars(
                select(LicensePermission).where(LicensePermission.license_id == odbl.id)
            ).all()
            odbl_permissions = [
                {"action": row.action, "allowed": bool(row.allowed)} for row in permission_rows
            ]
            odbl_allowed = sum(1 for row in permission_rows if row.allowed)
        pilot_count = int(session.scalar(select(func.count(PilotAdmission.id))) or 0)
        report["governance_check"] = {
            "assets_by_licence": {str(code): int(count) for code, count in rows},
            "non_synthetic_bronze_assets": non_synthetic,
            "worldcover_or_copernicus_assets": real_name_assets,
            "all_licences_synthetic": not non_synthetic,
            "odbl_licence_present": odbl is not None,
            "odbl_review_status": odbl.review_status if odbl is not None else None,
            "odbl_permissions": odbl_permissions,
            "odbl_allowed_permission_count": odbl_allowed,
            "pilot_admission_count": pilot_count,
            "ingest_synthetic_only_present": "INGEST_SYNTHETIC_ONLY" in guard_codes,
        }
        layer_count_before = int(session.scalar(select(func.count(Layer.id))) or 0)
        report["layer_count_before_jobs"] = layer_count_before
    finally:
        session.close()

    # --- HTTP API discovery, rendering and job checks through uvicorn --------
    x, y = _tile_xy(*CENTER, Z)
    port = 8012
    server = _start_server(dict(os.environ), port)
    base = f"http://127.0.0.1:{port}"
    client = HttpClient(base)
    report["delivery"] = {}
    report["permissions"] = {}
    report["jobs"] = {}
    report["shared_rendering"] = {}
    try:
        anonymous = HttpClient(base)
        anon_datasets = anonymous.get("/api/v1/temporal/datasets")
        anon_private_tile = anonymous.get(f"/api/v1/layers/syn-m024-land-cover-2025/tiles/{Z}/{x}/{y}.png")
        report["permissions"].update({
            "anonymous_datasets_status": anon_datasets.status_code,
            "anonymous_datasets_count": len(anon_datasets.json()) if anon_datasets.status_code == 200 else None,
            "anonymous_private_tile_status": anon_private_tile.status_code,
        })

        _login(client, demo.CURATOR_EMAIL, demo_password)
        datasets_response = client.get("/api/v1/temporal/datasets")
        datasets = datasets_response.json() if datasets_response.status_code == 200 else []
        by_slug = {item["slug"]: item for item in datasets}
        report["delivery"]["datasets_status"] = datasets_response.status_code
        report["delivery"]["curator_dataset_slugs"] = sorted(by_slug)
        detail_land = client.get("/api/v1/temporal/datasets/syn-24-land-cover")
        detail_cont = client.get("/api/v1/temporal/datasets/syn-24-continuous")
        land_detail = detail_land.json() if detail_land.status_code == 200 else {}
        cont_detail = detail_cont.json() if detail_cont.status_code == 200 else {}
        report["delivery"]["land_cover_detail"] = {
            "status": detail_land.status_code,
            "synthetic": land_detail.get("synthetic"),
            "observation_count": len(land_detail.get("observations", [])),
            "starts": [item.get("observation_start") for item in land_detail.get("observations", [])],
            "versions": [item.get("version_label") for item in land_detail.get("observations", [])],
            "layers": [[layer.get("slug") for layer in item.get("layers", [])] for item in land_detail.get("observations", [])],
            "gaps": land_detail.get("gaps", []),
        }
        report["delivery"]["continuous_detail"] = {
            "status": detail_cont.status_code,
            "synthetic": cont_detail.get("synthetic"),
            "observation_count": len(cont_detail.get("observations", [])),
            "starts": [item.get("observation_start") for item in cont_detail.get("observations", [])],
            "gaps": cont_detail.get("gaps", []),
        }
        gap_2023 = client.get("/api/v1/temporal/datasets/syn-24-land-cover/observations?date=2023-06-01")
        date_2024 = client.get("/api/v1/temporal/datasets/syn-24-land-cover/observations?date=2024-06-01")
        report["delivery"]["date_queries"] = {
            "missing_2023_status": gap_2023.status_code,
            "missing_2023_matches": len(gap_2023.json().get("matches", [])) if gap_2023.status_code == 200 else None,
            "present_2024_status": date_2024.status_code,
            "present_2024_versions": [item.get("version_label") for item in date_2024.json().get("matches", [])] if date_2024.status_code == 200 else [],
        }
        obs = {item["version_label"]: item for item in land_detail.get("observations", [])}
        cont_obs = {item["version_label"]: item for item in cont_detail.get("observations", [])}
        report["delivery"]["observation_version_ids"] = sorted(obs)
        report["delivery"]["continuous_version_ids"] = sorted(cont_obs)

        # Raster layer registry and tile delivery for the latest land-cover layer.
        layer_slug = "syn-m024-land-cover-2025"
        layer_response = client.get(f"/api/v1/layers/{layer_slug}")
        layer_body = layer_response.json() if layer_response.status_code == 200 else {}
        template = layer_body.get("source", {}).get("url", "")
        tile_url = template.replace("{z}", str(Z)).replace("{x}", str(x)).replace("{y}", str(y))
        tile = client.get(tile_url) if template else HttpResponse(0, b"", {})
        decoded_ok = False
        opaque = 0
        png_bytes = 0
        if tile.status_code == 200:
            png_bytes = len(tile.content)
            rgba, info = decode_rgba(tile.content)
            opaque = int((rgba[:, :, 3] == 255).sum())
            decoded_ok = (
                rgba.shape == (256, 256, 4)
                and info["bit_depth"] == 8
                and info["colour_type"] == 6
                and tile.headers.get("content-type") == "image/png"
            )
        report["delivery"]["layer"] = {
            "status": layer_response.status_code,
            "kind": layer_body.get("kind"),
            "renderable": layer_body.get("renderable"),
            "synthetic": layer_body.get("synthetic"),
            "render_key": layer_body.get("render", {}).get("key"),
            "render_config": layer_body.get("render", {}).get("config"),
            "tile_status": tile.status_code,
            "tile_png_bytes": png_bytes,
            "tile_opaque_pixels": opaque,
            "tile_png_decoded": decoded_ok,
            "cache_control": tile.headers.get("cache-control"),
            "has_etag": "etag" in {key.lower() for key in tile.headers},
            "vary": tile.headers.get("vary"),
        }

        # Shared rendering: 2024 and 2025 are different layers with distinct
        # per-layer cache keys, but the display configuration can be equal.
        # Changing later and re-applying the earlier config restores equality.
        headers = {"X-CSRF-Token": client.cookie("terramap_csrf") or ""}
        layer_2024 = client.get("/api/v1/layers/syn-m024-land-cover-2024")
        layer_2025 = client.get("/api/v1/layers/syn-m024-land-cover-2025")
        body_2024 = layer_2024.json() if layer_2024.status_code == 200 else {}
        body_2025 = layer_2025.json() if layer_2025.status_code == 200 else {}
        render_2024 = body_2024.get("render", {})
        render_2025 = body_2025.get("render", {})
        config_2024 = render_2024.get("config")
        before_equal = config_2024 == render_2025.get("config") and config_2024 is not None
        distinct_keys = render_2024.get("key") != render_2025.get("key")
        changed_config = dict(render_2025.get("config") or {})
        changed_config["categories"] = list(changed_config.get("categories") or [])[:4]
        changed = client.put(
            "/api/v1/layers/syn-m024-land-cover-2025/render",
            json_body={"config": changed_config},
            headers=headers,
        )
        changed_body = changed.json() if changed.status_code == 200 else {}
        middle_config_differs = changed_body.get("render", {}).get("config") != config_2024
        middle_key_changed = render_2025.get("key") != changed_body.get("render", {}).get("key")
        restored = client.put(
            "/api/v1/layers/syn-m024-land-cover-2025/render",
            json_body={"config": config_2024},
            headers=headers,
        )
        restored_body = restored.json() if restored.status_code == 200 else {}
        after_equal = restored_body.get("render", {}).get("config") == config_2024
        report["shared_rendering"] = {
            "configs_equal_initially": before_equal,
            "render_keys_are_layer_specific": distinct_keys,
            "change_status": changed.status_code,
            "config_differs_after_change": middle_config_differs,
            "key_changed_after_change": middle_key_changed,
            "restore_status": restored.status_code,
            "configs_equal_after_apply": after_equal,
            "earlier_key": render_2024.get("key"),
            "restored_key": restored_body.get("render", {}).get("key"),
        }

        # Viewer and analyst restrictions; viewer can read temporal data and tiles.
        viewer_client = HttpClient(base)
        viewer_headers = _login(viewer_client, demo.VIEWER_EMAIL, demo_password)
        viewer_datasets = viewer_client.get("/api/v1/temporal/datasets")
        viewer_detail = viewer_client.get("/api/v1/temporal/datasets/syn-24-land-cover")
        viewer_layer = viewer_client.get(f"/api/v1/layers/{layer_slug}")
        viewer_tile_url = (
            (viewer_layer.json().get("source", {}).get("url", "") if viewer_layer.status_code == 200 else "")
            .replace("{z}", str(Z)).replace("{x}", str(x)).replace("{y}", str(y))
        )
        viewer_tile = viewer_client.get(viewer_tile_url) if viewer_tile_url else HttpResponse(0, b"", {})
        viewer_job = viewer_client.post(
            "/api/v1/temporal/jobs",
            json_body={
                "operation": "land_cover_transition",
                "inputs": [
                    {"version_id": obs["2024"]["version_id"], "band": 0},
                    {"version_id": obs["2025"]["version_id"], "band": 0},
                ],
                "parameters": {"class_schema": CLASS_SCHEMA, "resampling": "nearest"},
            },
            headers=viewer_headers,
        )
        analyst_client = HttpClient(base)
        analyst_headers = _login(analyst_client, demo.ANALYST_EMAIL, demo_password)
        analyst_datasets = analyst_client.get("/api/v1/temporal/datasets")
        analyst_job = analyst_client.post(
            "/api/v1/temporal/jobs",
            json_body={
                "operation": "temporal_statistics",
                "inputs": [{"version_id": cont_obs["2021"]["version_id"], "band": 0}],
                "parameters": {},
            },
            headers=analyst_headers,
        )
        report["permissions"].update({
            "viewer_datasets_status": viewer_datasets.status_code,
            "viewer_datasets_count": len(viewer_datasets.json()) if viewer_datasets.status_code == 200 else None,
            "viewer_detail_status": viewer_detail.status_code,
            "viewer_tile_status": viewer_tile.status_code,
            "viewer_tile_cache_control": viewer_tile.headers.get("cache-control"),
            "viewer_job_create_status": viewer_job.status_code,
            "analyst_datasets_status": analyst_datasets.status_code,
            "analyst_job_create_status": analyst_job.status_code,
        })

        # Jobs through the real HTTP API and real worker.
        def create_and_run(payload: dict[str, Any], label: str, *, session_check: bool = True) -> dict[str, Any]:
            created = client.post("/api/v1/temporal/jobs", json_body=payload, headers=headers)
            entry: dict[str, Any] = {"create_status": created.status_code}
            if created.status_code != 201:
                entry["body"] = created.text[:400]
                return entry
            job_id = created.json()["id"]
            entry["id"] = job_id
            with factory() as own:
                outcome = worker.process_one(own, settings=settings, storage=storage, worker=f"m024-smoke-{label}")
            entry["worker_outcome"] = outcome
            detail_response = client.get(f"/api/v1/temporal/jobs/{job_id}")
            entry["detail_status"] = detail_response.status_code
            detail = detail_response.json() if detail_response.status_code == 200 else {}
            entry["status"] = detail.get("status")
            entry["operation"] = detail.get("operation")
            entry["derived"] = detail.get("derived")
            entry["result"] = detail.get("result")
            if detail.get("status") == "succeeded":
                stored_response = client.get(f"/api/v1/temporal/jobs/{job_id}/result")
                entry["result_read_status"] = stored_response.status_code
                stored = stored_response.json() if stored_response.status_code == 200 else {}
                entry["result_sha256"] = stored.get("result_sha256")
            if session_check:
                with factory() as own:
                    product = own.scalars(select(DerivedProduct).where(DerivedProduct.job_id == job_id)).first()
                    job_row = own.get(Job, job_id)
                    entry["product_status"] = product.status if product is not None else None
                    entry["product_kind"] = product.kind if product is not None else None
                    entry["product_result_storage_key_present"] = bool(
                        product is not None and product.result_storage_key
                    )
                    entry["job_status_db"] = job_row.status if job_row is not None else None
            return entry

        land_job = create_and_run(
            {
                "operation": "land_cover_transition",
                "inputs": [
                    {"version_id": obs["2024"]["version_id"], "band": 0},
                    {"version_id": obs["2025"]["version_id"], "band": 0},
                ],
                "parameters": {"class_schema": CLASS_SCHEMA, "resampling": "nearest"},
                "idempotency_key": "m024-smoke-land-cover-2024-2025",
            },
            "land-cover",
        )
        result = land_job.get("result") or {}
        matrix_counts = (result.get("matrix") or {}).get("counts") or []
        matrix_total = sum(sum(row) for row in matrix_counts) if matrix_counts else None
        reconciliation = result.get("reconciliation") or {}
        recon_flat = reconciliation.get("checks") if isinstance(reconciliation.get("checks"), dict) else reconciliation
        recon_bools = [value for value in (recon_flat or {}).values() if isinstance(value, bool)]
        summary = result.get("summary") or {}
        land_job["checks"] = {
            "valid_pixels": result.get("valid_pixels"),
            "excluded_pixels": result.get("excluded_pixels"),
            "changed_pixels": result.get("changed_pixels"),
            "unchanged_pixels": result.get("unchanged_pixels"),
            "matrix_total": matrix_total,
            "area_method": result.get("area_method"),
            "valid_area_m2": summary.get("valid_area_m2"),
            "changed_area_m2": summary.get("changed_area_m2"),
            "reconciliation": reconciliation,
            "reconciliation_all_true": bool(recon_bools) and all(recon_bools),
            "pixel_conservation": result.get("valid_pixels") == VALID_PIXELS
            and result.get("excluded_pixels") == NODATA_PIXELS
            and matrix_total == VALID_PIXELS
            and (result.get("changed_pixels") or 0) + (result.get("unchanged_pixels") or 0) == VALID_PIXELS,
        }
        report["jobs"]["land_cover_transition"] = land_job

        diff_job = create_and_run(
            {
                "operation": "continuous_difference",
                "inputs": [
                    {"version_id": cont_obs["2024"]["version_id"], "band": 0},
                    {"version_id": cont_obs["2025"]["version_id"], "band": 0},
                ],
                "parameters": {"mode": "difference"},
                "idempotency_key": "m024-smoke-continuous-difference-2024-2025",
            },
            "continuous-difference",
        )
        diff_summary = (diff_job.get("result") or {}).get("summary") or {}
        diff_job["checks"] = {
            "valid_pixels": diff_summary.get("valid_pixels"),
            "excluded_pixels": diff_summary.get("excluded_pixels"),
            "mean": diff_summary.get("mean"),
            "minimum": diff_summary.get("minimum"),
            "maximum": diff_summary.get("maximum"),
            "mean_positive": isinstance(diff_summary.get("mean"), (int, float)) and diff_summary["mean"] > 0,
            "counts_match": diff_summary.get("valid_pixels") == VALID_PIXELS
            and diff_summary.get("excluded_pixels") == NODATA_PIXELS,
        }
        report["jobs"]["continuous_difference"] = diff_job

        threshold_job = create_and_run(
            {
                "operation": "continuous_difference",
                "inputs": [
                    {"version_id": cont_obs["2021"]["version_id"], "band": 0},
                    {"version_id": cont_obs["2025"]["version_id"], "band": 0},
                ],
                "parameters": {"mode": "threshold_change", "threshold": 20.0},
                "idempotency_key": "m024-smoke-threshold-2021-2025",
            },
            "threshold",
        )
        threshold_summary = (threshold_job.get("result") or {}).get("summary") or {}
        threshold_job["checks"] = {
            "mode": threshold_summary.get("mode"),
            "threshold": threshold_summary.get("threshold"),
            "changed_pixels": threshold_summary.get("changed_pixels"),
            "unchanged_pixels": threshold_summary.get("unchanged_pixels"),
            "valid_pixels": threshold_summary.get("valid_pixels"),
            "counts_match": threshold_summary.get("changed_pixels") is not None
            and threshold_summary.get("unchanged_pixels") is not None
            and threshold_summary.get("valid_pixels") == VALID_PIXELS
            and threshold_summary["changed_pixels"] + threshold_summary["unchanged_pixels"] == VALID_PIXELS,
        }
        report["jobs"]["continuous_threshold"] = threshold_job

        stats_job = create_and_run(
            {
                "operation": "temporal_statistics",
                "inputs": [
                    {"version_id": cont_obs[label]["version_id"], "band": 0}
                    for label in ("2021", "2022", "2024", "2025")
                ],
                "parameters": {},
                "idempotency_key": "m024-smoke-statistics-4-periods",
            },
            "statistics",
        )
        stats_result = stats_job.get("result") or {}
        stats_observations = stats_result.get("observations") or []
        trend = stats_result.get("trend") or {}
        stats_job["checks"] = {
            "observation_count": stats_result.get("observation_count"),
            "counts": [item.get("statistics", {}).get("count") for item in stats_observations],
            "means": [item.get("statistics", {}).get("mean") for item in stats_observations],
            "medians_available": [item.get("statistics", {}).get("median_available") for item in stats_observations],
            "trend_available": trend.get("available"),
            "trend_slope_per_year": trend.get("slope_per_year"),
            "trend_r_squared": trend.get("r_squared"),
            "trend_p_value": trend.get("p_value"),
            "observation_starts": [item.get("observation_start") for item in stats_observations],
            "statistics_ok": len(stats_observations) == 4
            and all(item.get("statistics", {}).get("count") == VALID_PIXELS for item in stats_observations)
            and all(item.get("statistics", {}).get("median_available") is True for item in stats_observations),
            "trend_ok": trend.get("available") is True
            and isinstance(trend.get("slope_per_year"), (int, float))
            and trend["slope_per_year"] > 0
            and trend.get("p_value") is not None
            and trend.get("observation_count") == 4,
            "periods_match": [item.get("observation_start") for item in stats_observations]
            == ["2021-01-01", "2022-01-01", "2024-01-01", "2025-01-01"],
        }
        report["jobs"]["temporal_statistics"] = stats_job

        with factory() as own:
            layer_count_after = int(own.scalar(select(func.count(Layer.id))) or 0)
            draft_products = int(
                own.scalar(
                    select(func.count(DerivedProduct.id)).where(DerivedProduct.status == "draft")
                )
                or 0
            )
        report["post_job_state"] = {
            "layer_count_before": layer_count_before,
            "layer_count_after": layer_count_after,
            "no_auto_published_layers": layer_count_before == layer_count_after,
            "draft_derived_products": draft_products,
        }
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()

    jobs = report["jobs"]
    land = jobs.get("land_cover_transition", {})
    diff = jobs.get("continuous_difference", {})
    threshold = jobs.get("continuous_threshold", {})
    stats = jobs.get("temporal_statistics", {})
    delivery = report["delivery"]
    permissions = report["permissions"]
    governance = report["governance_check"]
    report["passed"] = bool(
        report["migrations"]["upgrade"]["returncode"] == 0
        and report["migrations"]["seed"]["returncode"] == 0
        and report["database"].get("alembic_version") == "0020"
        and report["demo_lifecycle"]["dataset"]["land_cover"]["versions"] == 4
        and report["demo_lifecycle"]["dataset"]["continuous"]["versions"] == 4
        and all(
            item and item[0]["missing_years"] == [2023]
            for item in report["demo_lifecycle"]["gaps"].values()
        )
        and governance["ingest_synthetic_only_present"] is True
        and governance["all_licences_synthetic"] is True
        and governance["worldcover_or_copernicus_assets"] == 0
        and governance["odbl_licence_present"] is True
        and governance["odbl_review_status"] == "unreviewed"
        and governance["odbl_allowed_permission_count"] == 0
        and governance["pilot_admission_count"] == 0
        and delivery["datasets_status"] == 200
        and delivery["curator_dataset_slugs"] == ["syn-24-continuous", "syn-24-land-cover"]
        and delivery["land_cover_detail"]["observation_count"] == 4
        and delivery["continuous_detail"]["observation_count"] == 4
        and delivery["land_cover_detail"]["starts"] == ["2021-01-01", "2022-01-01", "2024-01-01", "2025-01-01"]
        and delivery["land_cover_detail"]["gaps"]
        and delivery["land_cover_detail"]["gaps"][0]["missing_years"] == [2023]
        and delivery["date_queries"]["missing_2023_matches"] == 0
        and delivery["date_queries"]["present_2024_versions"] == ["2024"]
        and delivery["layer"]["status"] == 200
        and delivery["layer"]["kind"] == "raster"
        and delivery["layer"]["renderable"] is True
        and delivery["layer"]["synthetic"] is True
        and delivery["layer"]["tile_status"] == 200
        and delivery["layer"]["tile_png_decoded"] is True
        and delivery["layer"]["tile_opaque_pixels"] > 0
        and delivery["layer"]["cache_control"] == "private, no-store"
        and delivery["layer"]["has_etag"] is False
        and "Cookie" in (delivery["layer"].get("vary") or "")
        and report["shared_rendering"]["configs_equal_initially"] is True
        and report["shared_rendering"]["render_keys_are_layer_specific"] is True
        and report["shared_rendering"]["change_status"] == 200
        and report["shared_rendering"]["config_differs_after_change"] is True
        and report["shared_rendering"]["key_changed_after_change"] is True
        and report["shared_rendering"]["restore_status"] == 200
        and report["shared_rendering"]["configs_equal_after_apply"] is True
        and permissions["anonymous_datasets_count"] == 0
        and permissions["anonymous_private_tile_status"] == 404
        and permissions["viewer_datasets_count"] == 2
        and permissions["viewer_detail_status"] == 200
        and permissions["viewer_tile_status"] == 200
        and permissions["viewer_tile_cache_control"] == "private, no-store"
        and permissions["viewer_job_create_status"] == 403
        and permissions["analyst_datasets_status"] == 200
        and permissions["analyst_job_create_status"] == 403
        and land.get("create_status") == 201
        and land.get("status") == "succeeded"
        and land.get("derived", {}).get("kind") == "raster"
        and land.get("derived", {}).get("unpublished") is True
        and land.get("product_status") == "draft"
        and land.get("checks", {}).get("pixel_conservation") is True
        and land.get("checks", {}).get("reconciliation_all_true") is True
        and land.get("checks", {}).get("valid_pixels") == VALID_PIXELS
        and land.get("checks", {}).get("changed_pixels", 0) > 0
        and diff.get("create_status") == 201
        and diff.get("status") == "succeeded"
        and diff.get("derived", {}).get("unpublished") is True
        and diff.get("product_status") == "draft"
        and diff.get("checks", {}).get("mean_positive") is True
        and diff.get("checks", {}).get("counts_match") is True
        and threshold.get("create_status") == 201
        and threshold.get("status") == "succeeded"
        and threshold.get("product_status") == "draft"
        and threshold.get("checks", {}).get("mode") == "threshold_change"
        and threshold.get("checks", {}).get("counts_match") is True
        and stats.get("create_status") == 201
        and stats.get("status") == "succeeded"
        and stats.get("derived", {}).get("kind") == "temporal_table"
        and stats.get("derived", {}).get("unpublished") is True
        and stats.get("product_status") == "draft"
        and stats.get("product_result_storage_key_present") is True
        and bool(stats.get("result_sha256"))
        and stats.get("result_read_status") == 200
        and stats.get("checks", {}).get("statistics_ok") is True
        and stats.get("checks", {}).get("trend_ok") is True
        and stats.get("checks", {}).get("periods_match") is True
        and report["post_job_state"]["no_auto_published_layers"] is True
        and report["post_job_state"]["draft_derived_products"] == 4
    )
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
