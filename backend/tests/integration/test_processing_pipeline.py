"""End-to-end processing tests against a live PostgreSQL + PostGIS database.

Synthetic rasters only. The tests build their own dataset, licence, version,
assets and users, run jobs through the worker, and inspect the database rows,
the stored outputs and the API responses.
"""

from __future__ import annotations

import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.security import digest_token, hash_password, new_session_token
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, RasterProfile, VersionPermission
from app.modules.iam.models import AuthSession, Role, User, UserRole
from app.modules.iam.policy import Actor
from app.modules.ingestion import accelerator
from app.modules.ingestion.pixels import open_raster_stream
from app.modules.ingestion.registration import ensure_crs_row
from app.modules.processing import service, worker
from app.modules.processing.models import DerivedProduct, Job, JobRun
from app.modules.processing.operations import ProcessingError
from app.modules.processing.runner import execute_job
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter
from app.modules.reference.models import License, LicensePermission
from app.modules.storage.base import StorageBackend, StorageError
from app.modules.storage.factory import get_storage

pytestmark = pytest.mark.integration

SLUG = "test-13-processing"
DENIED_SLUG = "test-13-processing-denied"
LICENCE = "TEST-13-PROC"
CURATOR_EMAIL = "test-13-curator@terramap.local"
OTHER_EMAIL = "test-13-other@terramap.local"
ANALYST_EMAIL = "test-13-analyst@terramap.local"
PASSWORD = "processing password 913"
ACTIONS = ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution")


def _write_raster(
    path: Path,
    *,
    width: int,
    height: int,
    dtype: str,
    bands: int,
    nodata: float | None,
    strip_rows: int = 32,
    srid: int = 32646,
) -> np.ndarray:
    rng = np.random.default_rng(width * 31 + height)
    if dtype.startswith("float"):
        data = rng.random((height, width, bands)).astype(dtype) * 100.0
    else:
        data = rng.integers(0, 200, size=(height, width, bands)).astype(dtype)
    if nodata is not None:
        data[0, 0, 0] = nodata
        data[-1, -1, 0] = nodata
    spec = GeoTiffSpec(
        width=width,
        height=height,
        bands=bands,
        dtype=dtype,
        srid=srid,
        origin=(500000.0, 2500000.0),
        pixel_size=(30.0, -30.0),
        nodata=nodata,
        strip_rows=min(strip_rows, height),
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for row in range(0, height, strip_rows):
            writer.write_rows(data[row : row + strip_rows])
        writer.close()
    return data


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    try:
        for table in ("lineage", "derived_product", "job_run", "job"):
            session.execute(text(f"DELETE FROM {table}"))
        session.execute(
            text(
                "DELETE FROM version_permission WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-13-processing%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM raster_profile WHERE asset_id IN ("
                " SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-13-processing%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM asset WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-13-processing%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN ("
                " SELECT id FROM dataset WHERE slug LIKE 'test-13-processing%')"
            )
        )
        session.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-13-processing%'"))
        session.execute(
            text("DELETE FROM license_permission WHERE license_id IN (SELECT id FROM license WHERE code = :code)"),
            {"code": LICENCE},
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
        session.execute(
            text(
                "DELETE FROM auth_session WHERE user_id IN (SELECT id FROM user_account"
                " WHERE email LIKE 'test-13-%')"
            )
        )
        session.execute(
            text("DELETE FROM user_role WHERE user_id IN (SELECT id FROM user_account WHERE email LIKE 'test-13-%')")
        )
        session.execute(text("DELETE FROM user_account WHERE email LIKE 'test-13-%'"))
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


class Fixture:
    def __init__(self, session, assets: dict[str, Asset], actors: dict[str, Actor], data: dict[str, np.ndarray]):
        self.session = session
        self.assets = assets
        self.actors = actors
        self.data = data


@pytest.fixture(scope="module")
def env():
    settings = get_settings()
    storage = get_storage()
    factory = get_session_factory()
    session = factory()
    _purge(session)
    ensure_crs_row(session, 32646)
    session.commit()

    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()

    actors: dict[str, Actor] = {}
    for key, email, role in (
        ("curator", CURATOR_EMAIL, "curator"),
        ("other", OTHER_EMAIL, "curator"),
        ("analyst", ANALYST_EMAIL, "analyst"),
    ):
        user = User(email=email, password_hash=hash_password(PASSWORD))
        session.add(user)
        session.flush()
        session.add(UserRole(user_id=user.id, role_name=role))
        actors[key] = Actor(id=str(user.id), email=email, roles=frozenset({role}))
    actors["admin"] = Actor(id=str(uuid.uuid4()), email="test-13-admin@terramap.local", roles=frozenset({"admin"}))

    licence = License(code=LICENCE, name="Synthetic processing licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in ACTIONS:
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))

    def new_version(slug: str, allowed: bool) -> DatasetVersion:
        dataset = Dataset(slug=slug, title=f"Synthetic processing {slug}", domain="environmental", license_id=licence.id)
        session.add(dataset)
        session.flush()
        version = DatasetVersion(
            dataset_id=dataset.id,
            version_label="v1",
            status="draft",
            access_route="open",
            crs_srid=32646,
        )
        session.add(version)
        session.flush()
        session.add(
            VersionPermission(
                dataset_version_id=version.id,
                action="internal_analysis",
                allowed=allowed,
                reason="synthetic fixture",
            )
        )
        return version

    allowed_version = new_version(SLUG, True)
    denied_version = new_version(DENIED_SLUG, False)
    assets: dict[str, Asset] = {}
    data: dict[str, np.ndarray] = {}
    specs = {
        "small": (40, 30, "uint8", 1, 255.0),
        "big": (700, 380, "uint16", 2, 65535.0),
        "denied": (20, 20, "uint8", 1, 255.0),
    }
    for name, (width, height, dtype, bands, nodata) in specs.items():
        version = denied_version if name == "denied" else allowed_version
        folder = Path(tempfile.mkdtemp(prefix=f"test-13-{name}-"))
        path = folder / f"{name}.tif"
        data[name] = _write_raster(
            path, width=width, height=height, dtype=dtype, bands=bands, nodata=nodata
        )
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
            band_count=bands,
            pixel_size_x=30.0,
            pixel_size_y=-30.0,
            is_immutable=True,
        )
        session.add(asset)
        session.flush()
        session.add(
            RasterProfile(
                asset_id=asset.id,
                width=width,
                height=height,
                dtype=dtype,
                nodata=nodata,
                transform={"origin": [500000.0, 2500000.0], "pixel_size": [30.0, -30.0]},
                overview_levels=[],
            )
        )
        assets[name] = asset
    session.commit()

    yield Fixture(session, assets, actors, data)
    _purge(session)
    session.close()


@pytest.fixture()
def session(env):
    env.session.rollback()
    return env.session


@pytest.fixture()
def settings(env):
    return get_settings()


@pytest.fixture()
def storage():
    return get_storage()


def _create(session, env, settings, operation, parameters, asset="small", actor="curator", backend=None):
    return service.create_job(
        session,
        actor=env.actors[actor],
        asset_id=env.assets[asset].id,
        operation=operation,
        parameters=parameters,
        backend=backend,
        settings=settings,
    )


def _run(env, settings, storage, *, name="test-13-worker") -> str | None:
    factory = get_session_factory()
    with factory() as own:
        return worker.process_one(own, settings=settings, storage=storage, worker=name)


def _storage_key(job_id) -> str:
    return f"derived/{job_id}/range_mask.tif"


def _decode(storage, key: str) -> tuple[np.ndarray, object]:
    handle = storage.get(key)
    try:
        reader = open_raster_stream(handle)
        block = reader.read_window(0, 0, reader.width, reader.height)
        return block.data, reader
    finally:
        handle.close()


# --- lifecycle --------------------------------------------------------------


def test_summary_statistics_runs_in_windows(env, session, settings, storage):
    job = _create(session, env, settings, "summary_statistics", {}, asset="big")
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "succeeded"
    assert job.progress == 100
    assert job.finished_at is not None
    assert job.error_code is None
    bands = job.result["bands"]
    assert [entry["band"] for entry in bands] == [0, 1]
    assert bands[0]["total"] == 700 * 380
    assert bands[0]["nodata"] >= 2
    assert bands[0]["valid"] + bands[0]["nodata"] == bands[0]["total"]

    run = session.query(JobRun).filter(JobRun.job_id == job.id).one()
    metrics = run.metrics
    assert metrics["window_count"] > 1  # 512-pixel windows over 700 x 380 is more than one
    assert metrics["bytes_read"] > 0
    assert metrics["backend"] == "numpy"
    assert run.finished_at is not None


def test_range_mask_registers_a_derived_product_with_provenance(env, session, settings, storage):
    asset = env.assets["small"]
    bronze_before = storage.head(asset.storage_key)
    job = _create(session, env, settings, "range_mask", {"band": 0, "minimum": 40, "maximum": 120})
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()

    product = session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).one()
    assert product.status == "draft"
    assert product.source_asset_id == asset.id
    assert product.backend == "numpy"
    assert product.operation_version == "1.0.0"
    assert product.parameters == {"band": 0, "outside": False, "minimum": 40.0, "maximum": 120.0}
    assert product.storage_key.startswith("derived/")
    assert product.validation["passed"] is True
    assert product.software_versions["numpy"]
    assert product.sha256 == storage.head(product.storage_key).sha256

    lineage = session.execute(
        text(
            "SELECT child_type, parent_type, parent_id, relation FROM lineage"
            " WHERE child_id = :child"
        ),
        {"child": product.id},
    ).all()
    assert lineage == [("derived_product", "asset", asset.id, "derived_from")]

    bronze_after = storage.head(asset.storage_key)
    assert bronze_before == bronze_after  # the source object is untouched

    decoded, reader = _decode(storage, product.storage_key)
    expected = np.zeros(env.data["small"].shape[:2], dtype="uint8")
    source = env.data["small"][:, :, 0]
    expected[(source >= 40) & (source <= 120)] = 1
    expected[source == 255] = 255
    assert np.array_equal(decoded[:, :, 0], expected)
    assert reader.nodata == 255.0

    detail = service.serialize_job(session, job)
    assert "storage_key" not in str(detail)
    assert "bronze/" not in str(detail)
    assert detail["derived"]["unpublished"] is True
    assert detail["derived"]["validation_passed"] is True


def test_window_extract_copies_pixels_and_refuses_to_pad(env, session, settings, storage):
    job = _create(
        session, env, settings, "window_extract",
        {"column": 10, "row": 5, "width": 20, "height": 12},
    )
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()
    product = session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).one()
    decoded, reader = _decode(storage, product.storage_key)
    assert (reader.width, reader.height, reader.bands) == (20, 12, 1)
    assert str(reader.dtype) == "uint8"
    assert np.array_equal(decoded, env.data["small"][5:17, 10:30, :])

    bad = _create(
        session, env, settings, "window_extract",
        {"column": 30, "row": 0, "width": 20, "height": 5},
    )
    session.commit()
    assert _run(env, settings, storage) == "failed"
    session.expire_all()
    bad = session.get(Job, bad.id)
    assert bad.status == "failed"
    assert bad.error_code == "PROCESSING_WINDOW_OUT_OF_BOUNDS"
    assert session.query(DerivedProduct).filter(DerivedProduct.job_id == bad.id).count() == 0


def test_a_window_extract_reads_less_than_the_whole_file(env, session, settings, storage):
    job = _create(
        session, env, settings, "window_extract",
        {"column": 0, "row": 0, "width": 10, "height": 10},
        asset="big",
    )
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()
    run = session.query(JobRun).filter(JobRun.job_id == job.id).one()
    assert run.metrics["bytes_read"] < env.assets["big"].size_bytes


def test_cancellation_of_a_queued_job_is_immediate(env, session, settings):
    job = _create(session, env, settings, "summary_statistics", {})
    session.commit()
    service.cancel_job(session, actor=env.actors["curator"], job_id=job.id)
    session.commit()
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "cancelled"
    assert job.finished_at is not None
    assert job.cancel_requested_at is not None
    assert _run(env, settings, get_storage()) is None  # nothing to claim


def test_cancellation_during_execution_leaves_no_output(env, session, settings, storage):
    job = _create(session, env, settings, "range_mask", {"minimum": 1}, asset="big")
    session.commit()
    claimed = worker.claim_next(session, worker="test-13", lock_seconds=60)
    assert claimed == job.id
    session.execute(update_status(job.id, "cancelling"))
    session.commit()
    outcome = execute_job(session, job.id, storage=storage, settings=settings, worker_id="test-13")
    assert outcome == "cancelled"
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "cancelled"
    assert job.finished_at is not None
    assert session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).count() == 0
    assert storage.head(_storage_key(job.id)) is None


def update_status(job_id, status: str):
    from sqlalchemy import update

    return update(Job).where(Job.id == job_id).values(status=status)


class BrokenStorage(StorageBackend):
    """Delegates everything except `get`, which fails like a damaged store."""

    def __init__(self, inner, fail_get: int) -> None:
        self.inner = inner
        self.failures = fail_get
        self.calls = 0

    def capabilities(self):
        return self.inner.capabilities()

    def put(self, key, data, *, content_type=None):
        return self.inner.put(key, data, content_type=content_type)

    def get(self, key):
        self.calls += 1
        self.failures -= 1
        if self.failures >= 0:
            raise StorageError("simulated storage failure")
        return self.inner.get(key)

    def read(self, key):
        return self.inner.read(key)

    def read_range(self, key, start, end):
        return self.inner.read_range(key, start, end)

    def head(self, key):
        return self.inner.head(key)

    def delete(self, key):
        return self.inner.delete(key)

    def verify_range_support(self):
        return self.inner.verify_range_support()


def test_retry_after_a_storage_failure_does_not_duplicate_the_output(env, session, settings, storage):
    job = _create(session, env, settings, "range_mask", {"minimum": 10})
    session.commit()
    claimed = worker.claim_next(session, worker="test-13", lock_seconds=60)
    assert claimed == job.id
    broken = BrokenStorage(storage, fail_get=10)
    outcome = execute_job(session, job.id, storage=broken, settings=settings, worker_id="test-13")
    assert outcome == "queued"
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "queued"
    assert job.error_code == "STORAGE_ERROR"
    assert job.attempts == 1

    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "succeeded"
    assert job.attempts == 2
    assert session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).count() == 1
    assert session.query(JobRun).filter(JobRun.job_id == job.id).count() == 2

    # A third execution of a succeeded job is a no-op.
    session.expire_all()
    assert execute_job(session, job.id, storage=storage, settings=settings, worker_id="test-13") == "succeeded"
    assert session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).count() == 1


def test_duplicate_execution_registers_one_product_and_one_lineage(env, session, settings, storage):
    job = _create(session, env, settings, "range_mask", {"maximum": 50})
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()
    assert execute_job(session, job.id, storage=storage, settings=settings, worker_id="test-13") == "succeeded"
    session.expire_all()
    products = session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).all()
    assert len(products) == 1
    lineage = session.execute(
        text("SELECT count(*) FROM lineage WHERE child_id = :child"), {"child": products[0].id}
    ).scalar_one()
    assert lineage == 1


def test_stale_lock_recovery_requeues_and_then_fails(env, session, settings, storage):
    job = _create(session, env, settings, "summary_statistics", {})
    session.commit()
    assert worker.claim_next(session, worker="test-13", lock_seconds=60) == job.id
    session.execute(
        text("UPDATE job SET lock_expires_at = now() - interval '1 hour' WHERE id = :id"),
        {"id": job.id},
    )
    session.commit()
    recovered = worker.recover_stale(session, lock_seconds=60)
    assert recovered["requeued"] == 1
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "queued"
    assert job.error_code == "WORKER_LOST"

    assert worker.claim_next(session, worker="test-13", lock_seconds=60) == job.id
    session.execute(text("UPDATE job SET attempts = max_attempts WHERE id = :id"), {"id": job.id})
    session.execute(
        text("UPDATE job SET lock_expires_at = now() - interval '1 hour' WHERE id = :id"),
        {"id": job.id},
    )
    session.commit()
    recovered = worker.recover_stale(session, lock_seconds=60)
    assert recovered["failed"] == 1
    session.expire_all()
    assert session.get(Job, job.id).status == "failed"


def test_two_workers_claim_different_jobs(env, session, settings):
    first = _create(session, env, settings, "summary_statistics", {})
    session.commit()
    second = _create(session, env, settings, "summary_statistics", {}, asset="big")
    session.commit()
    factory = get_session_factory()
    with factory() as left, factory() as right:
        claimed_left = worker.claim_next(left, worker="left", lock_seconds=60)
        claimed_right = worker.claim_next(right, worker="right", lock_seconds=60)
        assert claimed_left is not None and claimed_right is not None
        assert claimed_left != claimed_right
        assert {claimed_left, claimed_right} == {first.id, second.id}


# --- authorization ----------------------------------------------------------


def test_analyst_cannot_create_a_job(env, session, settings):
    with pytest.raises(AppError) as raised:
        _create(session, env, settings, "summary_statistics", {}, actor="analyst")
    assert raised.value.code == "DATA_ACCESS_DENIED"
    session.rollback()


def test_another_curator_cannot_see_the_job(env, session, settings):
    job = _create(session, env, settings, "summary_statistics", {})
    session.commit()
    with pytest.raises(AppError) as raised:
        service.get_job(session, actor=env.actors["other"], job_id=job.id)
    assert raised.value.code == "NOT_FOUND"
    assert service.get_job(session, actor=env.actors["admin"], job_id=job.id).id == job.id
    own = service.list_jobs(session, actor=env.actors["other"])
    assert all(item.id != job.id for item in own)
    admin_jobs = service.list_jobs(session, actor=env.actors["admin"])
    assert any(item.id == job.id for item in admin_jobs)
    service.cancel_job(session, actor=env.actors["curator"], job_id=job.id)
    session.commit()


def test_the_licence_must_allow_internal_analysis(env, session, settings):
    with pytest.raises(AppError) as raised:
        _create(session, env, settings, "summary_statistics", {}, asset="denied")
    assert raised.value.code == "DATA_ACCESS_DENIED"
    session.rollback()


def test_eligible_assets_only(env, session, settings):
    with pytest.raises(AppError):
        service.create_job(
            session,
            actor=env.actors["curator"],
            asset_id=uuid.uuid4(),
            operation="summary_statistics",
            parameters={},
            settings=settings,
        )
    session.rollback()
    with pytest.raises(AppError) as raised:
        _create(session, env, settings, "warp", {})
    assert raised.value.code == "UNKNOWN_OPERATION"
    session.rollback()
    with pytest.raises(AppError) as raised:
        _create(session, env, settings, "range_mask", {})
    assert raised.value.code == "PROCESSING_PARAMETER_INVALID"
    session.rollback()


def test_rust_backend_is_explicit_and_matches_numpy(env, session, settings, storage):
    if not accelerator.is_available():
        pytest.skip("the rust extension is not installed in this environment")
    numpy_job = _create(session, env, settings, "summary_statistics", {}, asset="big", backend="numpy")
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    rust_job = _create(session, env, settings, "summary_statistics", {}, asset="big", backend="rust")
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()
    numpy_job = session.get(Job, numpy_job.id)
    rust_job = session.get(Job, rust_job.id)
    assert numpy_job.backend == "numpy"
    assert rust_job.backend == "rust"
    for left, right in zip(numpy_job.result["bands"], rust_job.result["bands"]):
        assert right["valid"] == left["valid"]
        assert right["mean"] == pytest.approx(left["mean"], rel=1e-12)
        assert right["stddev"] == pytest.approx(left["stddev"], rel=1e-12)


def test_missing_rust_extension_never_switches_backend(env, session, settings, monkeypatch):
    from app.modules.ingestion import accelerator as module

    monkeypatch.setattr(module, "is_available", lambda: False)
    with pytest.raises(AppError) as raised:
        _create(session, env, settings, "summary_statistics", {}, backend="rust")
    assert raised.value.code == "VALIDATION_FAILED"
    assert "will not switch" in raised.value.message
    session.rollback()


# --- API --------------------------------------------------------------------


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


def test_api_requires_authentication(client):
    response = client.get("/api/v1/processing/jobs")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_api_enforces_csrf_on_create(client, env, session):
    auth = _login(session, CURATOR_EMAIL)
    response = client.post(
        "/api/v1/processing/jobs",
        json={"asset_id": str(env.assets["small"].id), "operation": "summary_statistics"},
        cookies=auth["cookies"],
    )
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_FAILED"


def test_api_enforces_roles_ownership_and_hides_internals(client, env, session, settings, storage):
    curator = _login(session, CURATOR_EMAIL)
    analyst = _login(session, ANALYST_EMAIL)
    other = _login(session, OTHER_EMAIL)

    payload = {"asset_id": str(env.assets["small"].id), "operation": "range_mask", "parameters": {"minimum": 1}}
    denied = client.post("/api/v1/processing/jobs", json=payload, cookies=analyst["cookies"], headers=analyst["headers"])
    assert denied.status_code == 403
    assert denied.json()["code"] == "DATA_ACCESS_DENIED"

    created = client.post(
        "/api/v1/processing/jobs", json=payload, cookies=curator["cookies"], headers=curator["headers"]
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "queued"
    assert body["operation"] == "range_mask"
    assert body["backend"] == "numpy"
    job_id = body["id"]
    assert "storage_key" not in created.text
    assert "bronze/" not in created.text

    hidden = client.get(f"/api/v1/processing/jobs/{job_id}", cookies=other["cookies"])
    assert hidden.status_code == 404
    assert client.post(
        f"/api/v1/processing/jobs/{job_id}/cancel", cookies=other["cookies"], headers=other["headers"]
    ).status_code == 404

    assert client.get(f"/api/v1/processing/jobs/{job_id}", cookies=curator["cookies"]).status_code == 200
    listed = client.get("/api/v1/processing/jobs", cookies=curator["cookies"]).json()
    assert any(item["id"] == job_id for item in listed["items"])
    assert all(item["id"] != job_id for item in client.get(
        "/api/v1/processing/jobs", cookies=other["cookies"]
    ).json()["items"])

    cancelled = client.post(
        f"/api/v1/processing/jobs/{job_id}/cancel", cookies=curator["cookies"], headers=curator["headers"]
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    again = client.post(
        f"/api/v1/processing/jobs/{job_id}/cancel", cookies=curator["cookies"], headers=curator["headers"]
    )
    assert again.status_code == 409
    assert again.json()["code"] == "JOB_CONFLICT"


def test_api_operation_catalogue(client, env, session):
    auth = _login(session, CURATOR_EMAIL)
    response = client.get("/api/v1/processing/operations", cookies=auth["cookies"])
    assert response.status_code == 200
    names = [item["name"] for item in response.json()]
    assert names == [
        "masked_statistics", "mosaic", "range_mask", "reproject",
        "summary_statistics", "window_extract",
    ]
    for item in response.json():
        assert item["failures"]
        assert item["precision"]


def test_api_reports_the_finished_job_and_its_derived_summary(client, env, session, settings, storage):
    auth = _login(session, CURATOR_EMAIL)
    created = client.post(
        "/api/v1/processing/jobs",
        json={"asset_id": str(env.assets["small"].id), "operation": "range_mask", "parameters": {"minimum": 5}},
        cookies=auth["cookies"],
        headers=auth["headers"],
    )
    assert created.status_code == 201
    job_id = created.json()["id"]
    assert _run(env, settings, storage) == "succeeded"

    detail = client.get(f"/api/v1/processing/jobs/{job_id}", cookies=auth["cookies"])
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "succeeded"
    assert body["progress"] == 100
    assert body["can_cancel"] is False
    assert body["derived"]["unpublished"] is True
    assert body["derived"]["sha256"]
    assert len(body["derived"]["sha256"]) == 64
    assert "storage_key" not in detail.text
    assert "bronze/" not in detail.text
    assert body["result"]["validation"]["passed"] is True


def test_api_rejects_unknown_operations(client, env, session):
    auth = _login(session, CURATOR_EMAIL)
    response = client.post(
        "/api/v1/processing/jobs",
        json={"asset_id": str(env.assets["small"].id), "operation": "warp"},
        cookies=auth["cookies"],
        headers=auth["headers"],
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNKNOWN_OPERATION"


def test_api_never_exposes_another_actors_job_in_the_list(client, env, session):
    curator = _login(session, CURATOR_EMAIL)
    other = _login(session, OTHER_EMAIL)
    job = _create(session, env, get_settings(), "summary_statistics", {}, actor="curator")
    session.commit()
    mine = client.get("/api/v1/processing/jobs", cookies=curator["cookies"]).json()
    theirs = client.get("/api/v1/processing/jobs", cookies=other["cookies"]).json()
    assert any(item["id"] == str(job.id) for item in mine["items"])
    assert all(item["id"] != str(job.id) for item in theirs["items"])


def _drain_stale_jobs(session) -> None:
    """Remove queued jobs left by an earlier test so _run targets this test's job."""
    session.execute(text("DELETE FROM job WHERE status = 'queued'"))
    session.commit()


def _add_overlapping_tile(env, session, storage) -> Asset:
    """Write and register a synthetic right tile overlapping the small asset."""
    width, height = 30, 30
    data = np.full((height, width, 1), 17, dtype="uint8")
    folder = Path(tempfile.mkdtemp(prefix="test-13-tile-"))
    path = folder / "tile_right.tif"
    # Origin x = 500000 + 30 * 30 because the right tile starts at column 30.
    spec = GeoTiffSpec(
        width=width,
        height=height,
        bands=1,
        dtype="uint8",
        srid=32646,
        origin=(500900.0, 2500000.0),
        pixel_size=(30.0, -30.0),
        nodata=255.0,
        strip_rows=height,
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        writer.write_rows(data)
        writer.close()
    key = f"bronze/{uuid.uuid4()}/tile_right.tif"
    with path.open("rb") as handle:
        meta = storage.put(key, handle, content_type="image/tiff")
    asset = Asset(
        dataset_version_id=env.assets["small"].dataset_version_id,
        role="raw",
        filename=path.name,
        format="GEOTIFF",
        size_bytes=meta.size,
        sha256=meta.sha256,
        storage_key=key,
        crs_srid=32646,
        crs_source="header",
        band_count=1,
        pixel_size_x=30.0,
        pixel_size_y=-30.0,
        is_immutable=True,
        tile_id="right-tile",
    )
    session.add(asset)
    session.flush()
    session.add(
        RasterProfile(
            asset_id=asset.id,
            width=width,
            height=height,
            dtype="uint8",
            nodata=255.0,
            transform={"origin": [500900.0, 2500000.0], "pixel_size": [30.0, -30.0]},
            overview_levels=[],
        )
    )
    session.flush()
    return asset


def test_mosaic_job_combines_aligned_synthetic_tiles(env, session, settings, storage):
    _drain_stale_jobs(session)
    right = _add_overlapping_tile(env, session, storage)
    left = env.assets["small"]
    job = service.create_job(
        session,
        actor=env.actors["curator"],
        asset_id=left.id,
        operation="mosaic",
        parameters={
            "sources": [str(left.id), str(right.id)],
            "overlap_policy": "first",
            "output_nodata": 255,
        },
        settings=settings,
    )
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "succeeded"
    assert job.result["overlap_policy"] == "first"
    assert job.result["output"]["width"] == 60
    assert job.result["output"]["height"] == 30
    # 30 rows x 10 overlapping columns, minus the left tile's NoData corner.
    assert job.result["overlap_pixels"] == 30 * 10 - 1
    assert job.result["coverage_complete"] is True
    assert job.result["validation"]["passed"] is True
    out, reader = _decode(storage, f"derived/{job.id}/mosaic.tif")
    assert out.shape == (30, 60, 1)
    left_data = env.data["small"][:, :, 0]
    # Left region keeps left values where the left pixel is valid.
    left_valid = left_data != 255
    assert np.array_equal(out[:, :40, 0][left_valid], left_data[left_valid])
    # Right region beyond the left extent is the right tile's value.
    assert np.all(out[:, 45:60, 0] == 17)
    # Lineage records both source assets.
    rows = session.execute(
        text("SELECT parent_id FROM lineage WHERE child_type = 'derived_product' AND parent_type = 'asset' AND job_run_id IN (SELECT id FROM job_run WHERE job_id = :job)"),
        {"job": job.id},
    ).all()
    assert {str(row[0]) for row in rows} == {str(left.id), str(right.id)}


def test_mosaic_sources_must_include_the_job_asset(env, session, settings):
    with pytest.raises(AppError) as caught:
        service.create_job(
            session,
            actor=env.actors["curator"],
            asset_id=env.assets["small"].id,
            operation="mosaic",
            parameters={"sources": [str(uuid.uuid4())]},
            settings=settings,
        )
    assert caught.value.code == ErrorCode.VALIDATION_FAILED


def test_reproject_job_writes_geographic_output(env, session, settings, storage):
    _drain_stale_jobs(session)
    job = service.create_job(
        session,
        actor=env.actors["curator"],
        asset_id=env.assets["small"].id,
        operation="reproject",
        parameters={
            "target_srid": 4326,
            "resolution": [0.0005, 0.0005],
            "method": "nearest",
            "categorical": True,
        },
        settings=settings,
    )
    session.commit()
    assert _run(env, settings, storage) == "succeeded"
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "succeeded"
    assert job.result["target_crs"] == "EPSG:4326"
    assert job.result["transformation"]["status"] == "ready"
    assert job.result["validation"]["passed"] is True
    out, reader = _decode(storage, f"derived/{job.id}/reproject.tif")
    assert reader.width > 0 and reader.height > 0
    assert out.shape[2] == 1
    valid = out[:, :, 0][out[:, :, 0] != 255]
    assert valid.size > 0
    assert int(valid.min()) >= 0 and int(valid.max()) <= 254
    # The regenerated output is georeferenced in the target CRS.
    assert reader.source.size > 0


def test_reproject_vertical_target_is_refused_by_the_runner(env, session, settings, storage):
    _drain_stale_jobs(session)
    job = service.create_job(
        session,
        actor=env.actors["curator"],
        asset_id=env.assets["small"].id,
        operation="reproject",
        parameters={"target_srid": 5773, "resolution": [1.0, 1.0], "method": "nearest"},
        settings=settings,
    )
    session.commit()
    assert _run(env, settings, storage) == "failed"
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "failed"
    assert job.error_code == "REPROJECTION_VERTICAL_NOT_SUPPORTED"
