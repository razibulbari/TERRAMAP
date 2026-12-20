"""Live PostgreSQL + API integration tests for Mission 024 temporal GIS.

Synthetic rasters only. The fixture creates two published synthetic temporal
datasets with known class transitions and known continuous values, then drives
discovery, jobs, worker execution, results, permissions and pilot admission
through the real service/API/worker layers.
"""

from __future__ import annotations

import tempfile
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.security import hash_password, new_session_token
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.catalog.models import (
    Asset,
    Dataset,
    DatasetVersion,
    RasterProfile,
    VersionPermission,
)
from app.modules.iam.models import AuthSession, Role, User, UserRole
from app.modules.iam.policy import Actor
from app.modules.ingestion.registration import ensure_crs_row
from app.modules.processing import worker
from app.modules.processing.models import DerivedProduct, Job
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter
from app.modules.reference.models import License, LicensePermission
from app.modules.storage.factory import get_storage

pytestmark = pytest.mark.integration

PREFIX = "test-24-"
LICENCE = "SYNTH-M024-OPEN"
PILOT_LICENCE = "TEST-24-PILOT"
PASSWORD = "temporal mission password 024"
CURATOR = "test-24-curator@terramap.local"
OTHER = "test-24-other@terramap.local"
ANALYST = "test-24-analyst@terramap.local"
VIEWER = "test-24-viewer@terramap.local"
ACTIONS = ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution")
SCHEMA = [
    {"code": 1, "label": "Water"},
    {"code": 2, "label": "Vegetation"},
    {"code": 3, "label": "Cropland"},
    {"code": 4, "label": "Built-up land"},
]
SIZE = 8
ORIGIN = (500000.0, 2500000.0)
PIXEL = (30.0, -30.0)


def _write_geotiff(path: Path, data: np.ndarray, *, dtype: str, nodata: float) -> None:
    spec = GeoTiffSpec(
        width=SIZE,
        height=SIZE,
        bands=1,
        dtype=dtype,
        srid=32646,
        origin=ORIGIN,
        pixel_size=PIXEL,
        nodata=nodata,
        strip_rows=SIZE,
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        writer.write_rows(data.astype(dtype)[:, :, np.newaxis])
        writer.close()


def _categorical(year: int, dtype: str = "uint8") -> np.ndarray:
    data = np.ones((SIZE, SIZE), dtype=np.uint8)
    data[0, 0] = 2
    data[0, 1] = 255  # NoData in every period
    if year == 2021:
        data[7, 7] = 4
    elif year == 2023:
        data[0, 2] = 3  # Water -> Cropland
        data[0, 3] = 2  # Water -> Vegetation
        data[7, 7] = 1  # Built-up -> Water
    elif year == 2025:
        data[0, 2] = 3
        data[0, 3] = 2
        data[5, 5] = 2
    return data


def _continuous(year: int) -> np.ndarray:
    value = {2021: 10.0, 2023: 15.0, 2025: 20.0}[year]
    data = np.full((SIZE, SIZE), value, dtype=np.float32)
    data[0, 0] = -9999.0
    return data


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    try:
        for table in ("pilot_admission", "lineage", "derived_product", "job_run", "job"):
            session.execute(text(f"DELETE FROM {table}"))
        session.execute(
            text(
                "DELETE FROM version_permission WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-24-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM raster_profile WHERE asset_id IN ("
                " SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-24-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM asset WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-24-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug LIKE 'test-24-%')"
            )
        )
        session.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-24-%'"))
        session.execute(
            text("DELETE FROM license_permission WHERE license_id IN (SELECT id FROM license WHERE code IN (:a,:b))"),
            {"a": LICENCE, "b": PILOT_LICENCE},
        )
        session.execute(
            text("DELETE FROM license WHERE code IN (:a,:b)"), {"a": LICENCE, "b": PILOT_LICENCE}
        )
        session.execute(
            text(
                "DELETE FROM auth_session WHERE user_id IN (SELECT id FROM user_account"
                " WHERE email LIKE 'test-24-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM user_role WHERE user_id IN (SELECT id FROM user_account"
                " WHERE email LIKE 'test-24-%')"
            )
        )
        session.execute(text("DELETE FROM user_account WHERE email LIKE 'test-24-%'"))
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


class Fixture:
    def __init__(self, session, versions, assets, actors):
        self.session = session
        self.versions = versions
        self.assets = assets
        self.actors = actors


def _add_asset(session, storage, version, name, data, dtype, nodata) -> Asset:
    folder = Path(tempfile.mkdtemp(prefix="test-24-"))
    path = folder / f"{name}.tif"
    _write_geotiff(path, data, dtype=dtype, nodata=nodata)
    key = f"bronze/{uuid.uuid4()}/{name}.tif"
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
        band_count=1,
        pixel_size_x=PIXEL[0],
        pixel_size_y=PIXEL[1],
        is_immutable=True,
    )
    session.add(asset)
    session.flush()
    session.add(
        RasterProfile(
            asset_id=asset.id,
            width=SIZE,
            height=SIZE,
            dtype=dtype,
            nodata=nodata,
            transform={"origin": list(ORIGIN), "pixel_size": list(PIXEL)},
            overview_levels=[],
        )
    )
    return asset


@pytest.fixture(scope="module")
def env():
    storage = get_storage()
    session = get_session_factory()()
    _purge(session)
    ensure_crs_row(session, 32646)
    session.commit()
    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()
    actors: dict[str, Actor] = {}
    for key, email, role in (
        ("curator", CURATOR, "curator"),
        ("other", OTHER, "curator"),
        ("analyst", ANALYST, "analyst"),
        ("viewer", VIEWER, "viewer"),
    ):
        user = User(email=email, password_hash=hash_password(PASSWORD))
        session.add(user)
        session.flush()
        session.add(UserRole(user_id=user.id, role_name=role))
        actors[key] = Actor(id=str(user.id), email=email, roles=frozenset({role}))
    licence = License(
        code=LICENCE,
        name="Synthetic Mission 024 licence",
        review_status="approved",
        attribution_required=True,
    )
    session.add(licence)
    session.flush()
    for action in ACTIONS:
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))
    pilot_licence = License(code=PILOT_LICENCE, name="Pilot test licence", review_status="unreviewed")
    session.add(pilot_licence)
    session.flush()
    session.add(LicensePermission(license_id=pilot_licence.id, action="internal_view", allowed=True))
    session.add(LicensePermission(license_id=pilot_licence.id, action="internal_analysis", allowed=True))

    versions: dict[str, DatasetVersion] = {}
    assets: dict[str, Asset] = {}

    def add_version(key, slug, label, year, published=True, dataset=None):
        if dataset is None:
            dataset = Dataset(
                slug=slug,
                title=f"SYNTHETIC Mission 024 {slug}",
                domain="environmental",
                license_id=licence.id,
            )
            session.add(dataset)
            session.flush()
        version = DatasetVersion(
            dataset_id=dataset.id,
            version_label=label,
            status="draft",
            access_route="open",
            crs_srid=32646,
            observation_start=date(year, 1, 1),
            observation_end=date(year, 12, 31),
            observation_precision="year",
            temporal_kind="interval",
            publication_date=date(year + 1, 3, 1),
            publication_precision="day",
        )
        session.add(version)
        session.flush()
        versions[key] = version
        return version, dataset

    categorical_dataset = Dataset(
        slug=f"{PREFIX}categorical",
        title="SYNTHETIC Mission 024 land cover series",
        domain="environmental",
        license_id=licence.id,
    )
    continuous_dataset = Dataset(
        slug=f"{PREFIX}continuous",
        title="SYNTHETIC Mission 024 continuous series",
        domain="environmental",
        license_id=licence.id,
    )
    viewonly_dataset = Dataset(
        slug=f"{PREFIX}viewonly",
        title="SYNTHETIC Mission 024 view-only series",
        domain="environmental",
        license_id=licence.id,
    )
    private_dataset = Dataset(
        slug=f"{PREFIX}private",
        title="SYNTHETIC Mission 024 restricted series",
        domain="environmental",
        license_id=licence.id,
    )
    session.add_all([categorical_dataset, continuous_dataset, viewonly_dataset, private_dataset])
    session.flush()

    for year in (2021, 2023, 2025):
        version, _ = add_version(f"cat-{year}", "", f"v{year}", year, dataset=categorical_dataset)
        data = _categorical(year)
        assets[f"cat-{year}"] = _add_asset(session, storage, version, f"cat-{year}", data, "uint8", 255.0)
        version, _ = add_version(f"con-{year}", "", f"v{year}", year, dataset=continuous_dataset)
        data = _continuous(year)
        assets[f"con-{year}"] = _add_asset(session, storage, version, f"con-{year}", data, "float32", -9999.0)

    view_data = _continuous(2021)
    view_data[1, 1] = 11.0
    view_version, _ = add_version("view", "", "v2021", 2021, dataset=viewonly_dataset)
    assets["view"] = _add_asset(session, storage, view_version, "view", view_data, "float32", -9999.0)
    session.add(
        VersionPermission(
            dataset_version_id=view_version.id,
            action="internal_analysis",
            allowed=False,
            reason="licence test: view allowed, analysis denied by version override",
        )
    )
    private_data = _continuous(2021)
    private_data[1, 1] = 12.0
    private_version, _ = add_version("private", "", "v2021", 2021, dataset=private_dataset)
    assets["private"] = _add_asset(session, storage, private_version, "private", private_data, "float32", -9999.0)
    for action in ("internal_view", "internal_analysis", "public_view"):
        session.add(
            VersionPermission(
                dataset_version_id=private_version.id,
                action=action,
                allowed=False,
                reason="restricted fixture",
            )
        )
    for version in versions.values():
        version.status = "published"
    session.commit()
    yield Fixture(session, versions, assets, actors)
    _purge(session)
    session.close()


@pytest.fixture()
def session(env):
    env.session.rollback()
    return env.session


@pytest.fixture()
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def _login(session, email: str):
    token, digest = new_session_token()
    user_id = session.execute(
        text("SELECT id FROM user_account WHERE email = :email"), {"email": email}
    ).scalar_one()
    session.add(
        AuthSession(
            user_id=user_id,
            token_digest=digest,
            expires_at=datetime(2099, 1, 1, tzinfo=UTC),
        )
    )
    session.commit()
    return {
        "cookies": {"terramap_session": token, "terramap_csrf": "csrf-probe"},
        "headers": {"X-CSRF-Token": "csrf-probe"},
    }


def _run(settings):
    with get_session_factory()() as own:
        return worker.process_one(own, settings=settings, storage=get_storage(), worker="test-24")


def _payload(operation, keys, parameters):
    env_assets = FIXTURE.assets
    return {
        "operation": operation,
        "inputs": [
            {"version_id": str(env_assets[key].dataset_version_id), "asset_id": str(env_assets[key].id), "band": 0}
            for key in keys
        ],
        "parameters": parameters,
    }


FIXTURE: Fixture


@pytest.fixture(autouse=True)
def _bind(env):
    global FIXTURE
    FIXTURE = env


def test_discovery_respects_visibility_observation_dates_and_gaps(client, session):
    response = client.get("/api/v1/temporal/datasets")
    assert response.status_code == 200
    slugs = {item["slug"] for item in response.json()}
    assert f"{PREFIX}categorical" in slugs
    assert f"{PREFIX}continuous" in slugs
    assert f"{PREFIX}viewonly" in slugs
    assert f"{PREFIX}private" not in slugs
    for item in response.json():
        if item["slug"].startswith(PREFIX):
            assert item["synthetic"] is True

    denied = client.get(f"/api/v1/temporal/datasets/{PREFIX}private")
    assert denied.status_code == 404

    detail = client.get(f"/api/v1/temporal/datasets/{PREFIX}categorical")
    assert detail.status_code == 200
    body = detail.json()
    assert [item["version_label"] for item in body["observations"]] == ["v2021", "v2023", "v2025"]
    gaps = body["gaps"]
    assert [gap["missing_years"] for gap in gaps] == [[2022], [2024]]
    first = body["observations"][0]
    assert first["observation_start"] == "2021-01-01"
    assert first["publication_date"] == "2022-03-01"
    assert first["ingested_at"] is not None or first["created_at"] is not None
    assert body["coverage"]["complete_span_without_gaps"] is False

    no_match = client.get(
        f"/api/v1/temporal/datasets/{PREFIX}categorical/observations?date=2022-06-01"
    )
    assert no_match.status_code == 200
    assert no_match.json()["matches"] == []

    match = client.get(
        f"/api/v1/temporal/datasets/{PREFIX}categorical/observations?date=2021-06-01"
    )
    assert [item["version_label"] for item in match.json()["matches"]] == ["v2021"]

    filtered = client.get("/api/v1/temporal/datasets?start=2022-01-01&end=2022-12-31")
    assert f"{PREFIX}categorical" not in {item["slug"] for item in filtered.json()}


def test_job_api_authorization_pilot_admission_and_licence_gates(client, session):
    settings = get_settings()
    # A state change without a CSRF token is refused before authentication is checked.
    no_csrf = client.post(
        "/api/v1/temporal/jobs",
        json=_payload("continuous_difference", ["con-2021", "con-2023"], {"mode": "difference"}),
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_FAILED"
    csrf_headers = {"X-CSRF-Token": "csrf-probe"}
    csrf_cookies = {"terramap_csrf": "csrf-probe"}
    unauthenticated = client.post(
        "/api/v1/temporal/jobs",
        json=_payload("continuous_difference", ["con-2021", "con-2023"], {"mode": "difference"}),
        cookies=csrf_cookies,
        headers=csrf_headers,
    )
    assert unauthenticated.status_code == 401

    for email in (VIEWER, ANALYST):
        auth = _login(session, email)
        response = client.post(
            "/api/v1/temporal/jobs",
            json=_payload("continuous_difference", ["con-2021", "con-2023"], {"mode": "difference"}),
            cookies=auth["cookies"],
            headers=auth["headers"],
        )
        assert response.status_code == 403

    curator = _login(session, CURATOR)
    other = _login(session, OTHER)
    # View-only version is discoverable but internal analysis is refused by its override.
    refused = client.post(
        "/api/v1/temporal/jobs",
        json=_payload("temporal_statistics", ["view"], {}),
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert refused.status_code == 403
    assert refused.json()["code"] == "DATA_ACCESS_DENIED"

    # Hidden unpublished/unauthorized version does not reveal its existence.
    hidden = client.post(
        "/api/v1/temporal/jobs",
        json={
            "operation": "temporal_statistics",
            "inputs": [{"version_id": str(FIXTURE.assets["private"].dataset_version_id), "asset_id": str(FIXTURE.assets["private"].id), "band": 0}],
            "parameters": {},
        },
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert hidden.status_code == 404

    rejected = client.post(
        "/api/v1/temporal/jobs",
        json=_payload("categorical_transition", ["cat-2021", "cat-2023"], {"class_schema": SCHEMA[:1]}),
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert rejected.status_code == 201
    rejected_id = rejected.json()["id"]
    # The schema cannot cover the raster codes; the worker refuses the job without writing output.
    assert _run(settings) == "failed"
    rejected_detail = client.get(
        f"/api/v1/temporal/jobs/{rejected_id}", cookies=curator["cookies"]
    ).json()
    assert rejected_detail["status"] == "failed"
    assert rejected_detail["error"]["code"] == "TEMPORAL_CLASS_SCHEMA_INVALID"

    reversed_response = client.post(
        "/api/v1/temporal/jobs",
        json=_payload("continuous_difference", ["con-2023", "con-2021"], {"mode": "difference"}),
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert reversed_response.status_code == 422
    assert reversed_response.json()["code"] == "VALIDATION_FAILED"

    # Create an idempotent job and check another curator cannot read it.
    payload = _payload("continuous_difference", ["con-2021", "con-2023"], {"mode": "difference"})
    payload["idempotency_key"] = "test-24-idem"
    created = client.post(
        "/api/v1/temporal/jobs",
        json=payload,
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert created.status_code == 201
    job_id = created.json()["id"]
    duplicate = client.post(
        "/api/v1/temporal/jobs",
        json=payload,
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == job_id
    assert client.get(f"/api/v1/temporal/jobs/{job_id}", cookies=other["cookies"]).status_code == 404
    assert client.get(f"/api/v1/temporal/jobs/{job_id}", cookies=curator["cookies"]).status_code == 200
    cancelled = client.post(
        f"/api/v1/temporal/jobs/{job_id}/cancel",
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    # Pilot admission is default-deny and needs a reviewed licence.
    admission_payload = {
        "source_id": "test-pilot-source",
        "provider": "Test provider",
        "dataset_slug": "test-24-pilot-dataset",
        "version_label": "v1",
        "licence_code": PILOT_LICENCE,
        "expected_sha256": "a" * 64,
        "file_size_bytes": 1234,
        "source_url": "https://example.invalid/pilot",
        "observation_start": "2024-01-01",
        "observation_end": "2024-12-31",
        "observation_precision": "year",
        "bbox_west": 89.55,
        "bbox_south": 22.81,
        "bbox_east": 89.565,
        "bbox_north": 22.82,
        "allowed_actions": ["internal_view", "internal_analysis"],
        "qualification_evidence": "test evidence",
    }
    admission = client.post(
        "/api/v1/temporal/pilot-admissions",
        json=admission_payload,
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert admission.status_code == 201
    admission_id = admission.json()["id"]
    assert admission.json()["status"] == "pending"
    duplicate_admission = client.post(
        "/api/v1/temporal/pilot-admissions",
        json=admission_payload,
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert duplicate_admission.status_code == 409
    approve = client.post(
        f"/api/v1/temporal/pilot-admissions/{admission_id}/decision",
        json={"decision": "approved", "note": "attempt with draft licence"},
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert approve.status_code == 409
    assert approve.json()["code"] == "LICENCE_NOT_APPROVED"

    licence = session.scalars(select(License).where(License.code == PILOT_LICENCE)).one()
    licence.review_status = "approved"
    session.commit()
    approved = client.post(
        f"/api/v1/temporal/pilot-admissions/{admission_id}/decision",
        json={"decision": "approved", "note": "test approval"},
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    revoked = client.post(
        f"/api/v1/temporal/pilot-admissions/{admission_id}/decision",
        json={"decision": "revoked", "note": "test revocation"},
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"
    listed = client.get("/api/v1/temporal/pilot-admissions", cookies=curator["cookies"])
    assert listed.status_code == 200
    assert any(item["id"] == admission_id for item in listed.json())


def test_continuous_difference_and_statistics_jobs_execute_and_record_provenance(client, session):
    settings = get_settings()
    curator = _login(session, CURATOR)

    differenced = client.post(
        "/api/v1/temporal/jobs",
        json=_payload(
            "continuous_difference",
            ["con-2021", "con-2023"],
            {"mode": "difference"},
        ),
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert differenced.status_code == 201
    diff_id = differenced.json()["id"]
    assert _run(settings) == "succeeded"
    detail = client.get(f"/api/v1/temporal/jobs/{diff_id}", cookies=curator["cookies"])
    assert detail.status_code == 200
    job = detail.json()
    assert job["status"] == "succeeded"
    assert job["result"]["operation"] == "continuous_difference"
    assert job["result"]["operation_version"]
    summary = job["result"]["summary"]
    assert summary["valid_pixels"] == 63
    assert summary["excluded_pixels"] == 1
    assert summary["mean"] == pytest.approx(5.0)
    assert summary["minimum"] == pytest.approx(5.0)
    assert summary["maximum"] == pytest.approx(5.0)
    inputs = job["result"]["inputs"]
    assert [item["observation_start"] for item in inputs] == ["2021-01-01", "2023-01-01"]
    assert all(len(item["sha256"]) == 64 for item in inputs)
    assert job["derived"]["kind"] == "raster"
    assert job["derived"]["unpublished"] is True
    assert len(job["derived"]["sha256"]) == 64
    product = session.scalars(select(DerivedProduct).where(DerivedProduct.job_id == uuid.UUID(diff_id))).one()
    assert product.status == "draft"
    assert product.operation_version
    assert product.parameters["parameters"]["mode"] == "difference"
    assert product.parameters["resampling"] == "none"
    assert product.parameters["inputs"][0]["sha256"] == job["inputs"][0]["sha256"]

    stored = client.get(f"/api/v1/temporal/jobs/{diff_id}/result", cookies=curator["cookies"])
    assert stored.status_code == 200
    stored_body = stored.json()
    assert stored_body["result"]["operation"] == "continuous_difference"
    assert stored_body["result_sha256"] == product.result_sha256

    stats = client.post(
        "/api/v1/temporal/jobs",
        json=_payload("temporal_statistics", ["con-2021", "con-2023", "con-2025"], {}),
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert stats.status_code == 201
    stats_id = stats.json()["id"]
    assert _run(settings) == "succeeded"
    stats_detail = client.get(f"/api/v1/temporal/jobs/{stats_id}", cookies=curator["cookies"]).json()
    assert stats_detail["status"] == "succeeded"
    result = stats_detail["result"]
    assert result["operation"] == "temporal_statistics"
    assert result["observation_count"] == 3
    means = [item["statistics"]["mean"] for item in result["observations"]]
    assert means == pytest.approx([10.0, 15.0, 20.0])
    assert all(item["statistics"]["count"] == 63 for item in result["observations"])
    trend = result["trend"]
    assert trend["available"] is True
    assert trend["slope_per_year"] == pytest.approx(2.5, abs=0.02)
    assert trend["p_value"] is not None
    assert trend["statistically_significant"] is True
    assert stats_detail["derived"]["kind"] == "temporal_table"
    stats_product = session.scalars(select(DerivedProduct).where(DerivedProduct.job_id == uuid.UUID(stats_id))).one()
    assert stats_product.status == "draft"
    assert stats_product.result_storage_key

    # Revoking internal analysis on an input makes the stored result inaccessible.
    version = FIXTURE.versions["con-2021"]
    session.add(
        VersionPermission(
            dataset_version_id=version.id,
            action="internal_analysis",
            allowed=False,
            reason="revocation test",
        )
    )
    session.commit()
    revoked = client.get(f"/api/v1/temporal/jobs/{stats_id}/result", cookies=curator["cookies"])
    assert revoked.status_code == 403


def test_land_cover_transition_job_reconciles_area_and_matrix(client, session):
    settings = get_settings()
    curator = _login(session, CURATOR)
    created = client.post(
        "/api/v1/temporal/jobs",
        json=_payload(
            "land_cover_transition",
            ["cat-2021", "cat-2023"],
            {"class_schema": SCHEMA, "resampling": "nearest"},
        ),
        cookies=curator["cookies"],
        headers=curator["headers"],
    )
    assert created.status_code == 201
    job_id = created.json()["id"]
    assert _run(settings) == "succeeded"
    detail = client.get(f"/api/v1/temporal/jobs/{job_id}", cookies=curator["cookies"]).json()
    assert detail["status"] == "succeeded"
    result = detail["result"]
    assert result["operation"] == "land_cover_transition"
    assert result["valid_pixels"] == 63
    assert result["excluded_pixels"] == 1
    assert result["changed_pixels"] == 3
    assert result["unchanged_pixels"] == 60
    assert result["matrix"]["counts"] == [
        [59, 1, 1, 0],
        [0, 1, 0, 0],
        [0, 0, 0, 0],
        [1, 0, 0, 0],
    ]
    assert result["area_method"] == "projected_crs_pixel_area"
    summary = result["summary"]
    assert summary["valid_area_m2"] == pytest.approx(63 * 900.0)
    assert summary["changed_area_m2"] == pytest.approx(3 * 900.0)
    assert summary["unchanged_area_m2"] == pytest.approx(60 * 900.0)
    classes = {item["code"]: item for item in summary["classes"]}
    assert classes[1]["area_a_m2"] == pytest.approx(61 * 900.0)
    assert classes[1]["area_b_m2"] == pytest.approx(60 * 900.0)
    assert classes[1]["gross_gain_m2"] == pytest.approx(900.0)
    assert classes[1]["gross_loss_m2"] == pytest.approx(1800.0)
    assert classes[1]["net_change_m2"] == pytest.approx(-900.0)
    assert classes[2]["gross_gain_m2"] == pytest.approx(900.0)
    assert classes[3]["gross_gain_m2"] == pytest.approx(900.0)
    assert classes[4]["gross_loss_m2"] == pytest.approx(900.0)
    assert result["reconciliation"]["pixel_conservation"] is True
    assert result["reconciliation"]["area_conservation"] is True
    assert result["parameters"]["resampling"] == "nearest"
    assert result["alignment"]["resampling"] == "none"
    assert detail["derived"]["kind"] == "raster"
    assert detail["derived"]["status"] == "draft"
    product = session.scalars(select(DerivedProduct).where(DerivedProduct.job_id == uuid.UUID(job_id))).one()
    assert product.width == SIZE and product.height == SIZE
    assert product.nodata == 0
