"""Mission 014: derived-product adoption and dataset-version integrity.

Synthetic rasters only. The tests run against PostgreSQL + PostGIS and exercise
the service layer and the authenticated API.
"""

from __future__ import annotations

import itertools
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
import tempfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.errors import AppError
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.catalog import curation
from app.modules.catalog.models import (
    Asset,
    Dataset,
    DatasetVersion,
    RasterProfile,
    VersionPermission,
)
from app.modules.catalog.versions import (
    adopt_product,
    create_version,
    version_detail,
)
from app.modules.catalog.version_schemas import VersionCreateIn
from app.modules.iam.models import Role, User, UserRole
from app.modules.iam.policy import Actor
from app.modules.processing import service, worker
from app.modules.processing.models import DerivedAdoption, DerivedProduct, Job
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter
from app.modules.reference.models import License, LicensePermission
from app.modules.storage.factory import get_storage

pytestmark = pytest.mark.integration

SLUG = "test-14-versions"
LICENCE = "TEST-14-VERSIONS"
CURATOR_EMAIL = "test-14-curator@terramap.local"
ANALYST_EMAIL = "test-14-analyst@terramap.local"
PASSWORD = "version adoption 140"
ACTIONS = ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution")


def _write_raster(path: Path) -> np.ndarray:
    width, height = 24, 16
    data = np.arange(width * height, dtype="uint8").reshape(height, width, 1) % 90
    spec = GeoTiffSpec(
        width=width,
        height=height,
        bands=1,
        dtype="uint8",
        srid=32646,
        origin=(500000.0, 2500000.0),
        pixel_size=(30.0, -30.0),
        nodata=255.0,
        strip_rows=8,
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for row in range(0, height, 8):
            writer.write_rows(data[row : row + 8])
        writer.close()
    return data


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    try:
        for table in ("lineage", "derived_adoption", "derived_product", "job_run", "job"):
            session.execute(text(f"DELETE FROM {table}"))
        session.execute(
            text(
                "DELETE FROM version_permission WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-14-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM validation_report WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-14-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM raster_profile WHERE asset_id IN ("
                " SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-14-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM asset WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-14-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug LIKE 'test-14-%')"
            )
        )
        session.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-14-%'"))
        session.execute(
            text("DELETE FROM license_permission WHERE license_id IN"
                 " (SELECT id FROM license WHERE code = :code)"),
            {"code": LICENCE},
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
        session.execute(
            text("DELETE FROM auth_session WHERE user_id IN"
                 " (SELECT id FROM user_account WHERE email LIKE 'test-14-%')")
        )
        session.execute(
            text("DELETE FROM user_role WHERE user_id IN"
                 " (SELECT id FROM user_account WHERE email LIKE 'test-14-%')")
        )
        session.execute(text("DELETE FROM user_account WHERE email LIKE 'test-14-%'"))
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


@pytest.fixture(scope="module")
def env():
    session = get_session_factory()()
    storage = get_storage()
    _purge(session)

    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()

    actors: dict[str, Actor] = {}
    for key, email, role in (
        ("curator", CURATOR_EMAIL, "curator"),
        ("analyst", ANALYST_EMAIL, "analyst"),
    ):
        user = User(email=email, password_hash=hash_password(PASSWORD))
        session.add(user)
        session.flush()
        session.add(UserRole(user_id=user.id, role_name=role))
        actors[key] = Actor(id=str(user.id), email=email, roles=frozenset({role}))

    licence = License(code=LICENCE, name="Synthetic version licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in ACTIONS:
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))

    dataset = Dataset(
        slug=SLUG, title="Synthetic version integration", domain="environmental",
        license_id=licence.id,
    )
    session.add(dataset)
    session.flush()
    version = DatasetVersion(
        dataset_id=dataset.id, version_label="v1", status="draft",
        access_route="open", crs_srid=32646, vertical_datum="EGM96",
    )
    session.add(version)
    session.flush()

    folder = Path(tempfile.mkdtemp(prefix="test-14-"))
    path = folder / "synthetic-source.tif"
    _write_raster(path)
    key = f"bronze/{uuid.uuid4()}/synthetic-source.tif"
    with path.open("rb") as handle:
        meta = storage.put(key, handle, content_type="image/tiff")
    source = Asset(
        dataset_version_id=version.id, role="raw", filename=path.name, format="GEOTIFF",
        size_bytes=meta.size, sha256=meta.sha256, storage_key=key, crs_srid=32646,
        crs_source="header", band_count=1, pixel_size_x=30.0, pixel_size_y=-30.0,
        is_immutable=True,
    )
    session.add(source)
    session.flush()
    session.add(
        RasterProfile(
            asset_id=source.id, width=24, height=16, dtype="uint8", nodata=255.0,
            transform={"origin": [500000.0, 2500000.0], "pixel_size": [30.0, -30.0]},
            overview_levels=[],
        )
    )
    session.commit()
    try:
        yield {
            "session": session,
            "storage": storage,
            "actors": actors,
            "dataset": dataset,
            "version": version,
            "source": source,
            "licence": licence,
        }
    finally:
        _purge(session)
        session.close()


@pytest.fixture()
def session(env):
    env["session"].rollback()
    return env["session"]


_parity = itertools.count(0)


def _completed_job(session, env, *, operation="range_mask", parameters=None) -> Job:
    from app.core.config import get_settings

    if parameters is None:
        # A distinct parameter pair per call keeps the output checksum distinct:
        # asset.sha256 is unique across the whole catalogue, by design.
        low = 10 + next(_parity)
        parameters = {"minimum": low, "maximum": low + 40}
    job = service.create_job(
        session,
        actor=env["actors"]["curator"],
        asset_id=env["source"].id,
        operation=operation,
        parameters=parameters,
        settings=get_settings(),
    )
    session.commit()
    with get_session_factory()() as own:
        outcome = worker.process_one(
            own, settings=get_settings(), storage=env["storage"], worker="test-14"
        )
    session.expire_all()
    finished = session.get(Job, job.id)
    assert outcome == "succeeded", (finished.error_code, finished.error_detail)
    return finished


def _product(session, job) -> DerivedProduct:
    return session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).one()


def _draft_version(session, env, label="v2") -> DatasetVersion:
    return create_version(
        session,
        slug=SLUG,
        payload=VersionCreateIn(label=label, crs="EPSG:32646", vertical_datum="EGM96"),
        actor=env["actors"]["curator"],
    )


# --- adoption ---------------------------------------------------------------


def test_adoption_creates_a_derived_asset_with_full_provenance(env, session):
    job = _completed_job(session, env)
    product = _product(session, job)
    version = _draft_version(session, env, "adopt-ok")
    session.commit()

    result = adopt_product(
        session,
        version_id=version.id,
        product_id=product.id,
        actor=env["actors"]["curator"],
        note="synthetic adoption test",
    )
    session.commit()

    assert result.adopted and not result.already_adopted
    assert result.verdict == "valid_with_warnings"  # no overviews
    asset = session.get(Asset, uuid.UUID(result.asset.asset_id))
    assert asset.role == "derived"
    assert asset.dataset_version_id == version.id
    assert asset.storage_key == product.storage_key
    assert asset.sha256 == product.sha256
    adoption = session.query(DerivedAdoption).filter(
        DerivedAdoption.product_id == product.id
    ).one()
    assert adoption.destination_version_id == version.id
    assert adoption.adopted_by is not None

    audit = session.execute(
        text("SELECT action, after FROM audit_log WHERE action = 'adoption.asset_adopted'"
             " AND entity_id = :id"),
        {"id": str(version.id)},
    ).one()
    assert audit.action == "adoption.asset_adopted"
    assert audit.after["product_id"] == str(product.id)
    assert audit.after["permissions_granted"] is False

    detail = version_detail(session, version_id=version.id, actor=env["actors"]["curator"])
    derived = detail.assets[0].derived
    assert derived["product_id"] == str(product.id)
    assert derived["job_id"] == str(job.id)
    assert derived["operation_version"] == "1.0.0"
    assert derived["source_checksum"] == env["source"].sha256
    assert derived["output_checksum"] == product.sha256
    assert derived["parameters"]["minimum"] == 10.0
    assert derived["software_versions"]["numpy"]
    assert detail.readiness  # readiness checks are exposed
    assert not detail.publish_ready  # not yet validated


def test_repeated_adoption_is_idempotent_and_cross_version_is_a_conflict(env, session):
    job = _completed_job(session, env)
    product = _product(session, job)
    version = _draft_version(session, env, "adopt-repeat")
    session.commit()

    first = adopt_product(
        session, version_id=version.id, product_id=product.id, actor=env["actors"]["curator"]
    )
    second = adopt_product(
        session, version_id=version.id, product_id=product.id, actor=env["actors"]["curator"]
    )
    session.commit()
    assert first.already_adopted is False
    assert second.already_adopted is True
    assert second.asset.asset_id == first.asset.asset_id
    assert session.query(DerivedAdoption).filter(
        DerivedAdoption.product_id == product.id
    ).count() == 1

    other = _draft_version(session, env, "adopt-other")
    session.commit()
    with pytest.raises(AppError) as error:
        adopt_product(
            session, version_id=other.id, product_id=product.id,
            actor=env["actors"]["curator"],
        )
    assert error.value.code == "ADOPTION_CONFLICT"


def test_adoption_refuses_a_tampered_artifact(env, session):
    job = _completed_job(session, env)
    product = _product(session, job)
    version = _draft_version(session, env, "adopt-tamper")
    original = product.sha256
    product.sha256 = "0" * 64
    session.commit()

    with pytest.raises(AppError) as error:
        adopt_product(
            session, version_id=version.id, product_id=product.id,
            actor=env["actors"]["curator"],
        )
    session.rollback()
    assert error.value.code == "ADOPTION_BLOCKED"
    assert any(item["rule_code"] == "DERIVED_CHECKSUM_MATCH" for item in error.value.errors)
    assert session.query(DerivedAdoption).filter(
        DerivedAdoption.product_id == product.id
    ).count() == 0
    assert session.query(Asset).filter(
        Asset.dataset_version_id == version.id, Asset.role == "derived"
    ).count() == 0


def test_adoption_refuses_a_crs_mismatch_and_a_missing_version_crs(env, session):
    job = _completed_job(session, env)
    product = _product(session, job)
    version = _draft_version(session, env, "adopt-crs")
    version.crs_srid = 4326
    session.commit()
    with pytest.raises(AppError) as mismatch:
        adopt_product(
            session, version_id=version.id, product_id=product.id,
            actor=env["actors"]["curator"],
        )
    assert mismatch.value.code == "ADOPTION_BLOCKED"
    assert "CRS" in mismatch.value.message

    version.crs_srid = None
    session.commit()
    with pytest.raises(AppError) as missing:
        adopt_product(
            session, version_id=version.id, product_id=product.id,
            actor=env["actors"]["curator"],
        )
    assert missing.value.code == "ADOPTION_BLOCKED"
    assert "no CRS" in missing.value.message


def test_adoption_refuses_a_failed_job(session, env):
    job = service.create_job(
        session,
        actor=env["actors"]["curator"],
        asset_id=env["source"].id,
        operation="window_extract",
        parameters={"column": 999, "row": 0, "width": 5, "height": 5},
        settings=__import__("app.core.config", fromlist=["get_settings"]).get_settings(),
    )
    session.commit()
    with get_session_factory()() as own:
        worker.process_one(own, settings=__import__(
            "app.core.config", fromlist=["get_settings"]
        ).get_settings(), storage=env["storage"], worker="test-14-failed")
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.status == "failed"
    assert session.query(DerivedProduct).filter(DerivedProduct.job_id == job.id).count() == 0
    version = _draft_version(session, env, "adopt-failed")
    session.commit()
    with pytest.raises(AppError):
        adopt_product(
            session, version_id=version.id, product_id=uuid.uuid4(),
            actor=env["actors"]["curator"],
        )


def test_adoption_rolls_back_everything_when_it_fails(session, env, monkeypatch):
    job = _completed_job(session, env)
    product = _product(session, job)
    version = _draft_version(session, env, "adopt-rollback")
    session.commit()
    before_assets = session.query(Asset).count()

    from app.modules.catalog import versions as versions_module

    def boom(*args, **kwargs):
        raise RuntimeError("simulated failure after the asset insert")

    monkeypatch.setattr(versions_module, "_persist_findings", boom)
    with pytest.raises(RuntimeError):
        adopt_product(
            session, version_id=version.id, product_id=product.id,
            actor=env["actors"]["curator"],
        )
    session.rollback()
    assert session.query(DerivedAdoption).filter(
        DerivedAdoption.product_id == product.id
    ).count() == 0
    assert session.query(Asset).count() == before_assets


def test_concurrent_adoption_registers_exactly_one_asset(env):
    factory = get_session_factory()
    with factory() as setup:
        job = _completed_job(setup, env)
        product_id = _product(setup, job).id
        version = _draft_version(setup, env, "adopt-race")
        setup.commit()
        version_id = version.id

    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt() -> None:
        with factory() as own:
            actor = env["actors"]["curator"]
            try:
                barrier.wait(timeout=10)
                adopt_product(
                    own, version_id=version_id, product_id=product_id, actor=actor
                )
                own.commit()
                outcomes.append("adopted")
            except (AppError, IntegrityError):
                own.rollback()
                outcomes.append("conflict")

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    # One caller inserts; the other either sees the existing adoption or loses
    # the unique race. Both outcomes are deterministic and leave one row.
    assert outcomes.count("adopted") + outcomes.count("conflict") == 2, outcomes
    assert outcomes.count("adopted") >= 1, outcomes
    with factory() as check:
        assert check.query(DerivedAdoption).filter(
            DerivedAdoption.product_id == product_id
        ).count() == 1
        assert check.query(Asset).filter(
            Asset.dataset_version_id == version_id, Asset.role == "derived"
        ).count() == 1


# --- validation and publication --------------------------------------------


def test_validation_reports_an_invalid_artifact_and_blocks_publication(env, session):
    job = _completed_job(session, env)
    product = _product(session, job)
    version = _draft_version(session, env, "validate-tamper")
    adopt_product(
        session, version_id=version.id, product_id=product.id, actor=env["actors"]["curator"]
    )
    session.commit()
    product.sha256 = "f" * 64
    session.commit()

    result = curation.validate_version(
        session, slug=SLUG, label="validate-tamper", actor=env["actors"]["curator"]
    )
    session.commit()
    assert result.passed is False
    assert result.status == "draft"
    assert any(item.rule_code == "DERIVED_CHECKSUM_MATCH" for item in result.findings)
    with pytest.raises(AppError):
        curation.publish_version(
            session, slug=SLUG, label="validate-tamper", actor=env["actors"]["curator"]
        )


def test_published_version_is_immutable_at_the_database_level(env, session):
    job = _completed_job(session, env)
    product = _product(session, job)
    version = _draft_version(session, env, "immutable")
    adopt_product(
        session, version_id=version.id, product_id=product.id, actor=env["actors"]["curator"]
    )
    session.commit()
    validated = curation.validate_version(
        session, slug=SLUG, label="immutable", actor=env["actors"]["curator"]
    )
    assert validated.passed is True, validated.findings
    curation.publish_version(
        session, slug=SLUG, label="immutable", actor=env["actors"]["curator"]
    )
    session.commit()

    with pytest.raises(DBAPIError):
        session.execute(
            text("UPDATE dataset_version SET resolution_text = 'changed' WHERE id = :id"),
            {"id": version.id},
        )
    session.rollback()

    with pytest.raises(DBAPIError):
        session.execute(
            text(
                "INSERT INTO asset (dataset_version_id, role, filename, format, size_bytes,"
                " sha256, storage_key, crs_source) VALUES (:v, 'derived', 'x.tif', 'GEOTIFF',"
                " 1, repeat('a', 64), 'derived/x.tif', 'header')"
            ),
            {"v": version.id},
        )
    session.rollback()

    with pytest.raises(AppError) as error:
        adopt_product(
            session, version_id=version.id, product_id=product.id,
            actor=env["actors"]["curator"],
        )
    assert error.value.code == "VERSION_IMMUTABLE"


# --- API --------------------------------------------------------------------


def _client() -> tuple[TestClient, dict[str, str]]:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/auth/login", json={"email": CURATOR_EMAIL, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return client, {"X-CSRF-Token": client.cookies.get("terramap_csrf")}


def test_api_creates_a_version_and_refuses_without_csrf(env, session):
    session.rollback()
    client, headers = _client()
    with client:
        missing = client.post(
            f"/api/v1/curation/datasets/{SLUG}/versions",
            json={"label": "api-no-csrf", "crs": "EPSG:32646"},
        )
        assert missing.status_code == 403

        created = client.post(
            f"/api/v1/curation/datasets/{SLUG}/versions",
            json={"label": "api-version", "crs": "EPSG:32646", "vertical_datum": "EGM96"},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["label"] == "api-version"
        assert body["status"] == "draft"
        assert body["assets"] == []
        assert body["publish_ready"] is False

        detail = client.get(f"/api/v1/versions/{body['id']}")
        assert detail.status_code == 200

    client, headers = _client_for(ANALYST_EMAIL)
    with client:
        denied = client.get(f"/api/v1/versions/{body['id']}")
        assert denied.status_code == 403


def _client_for(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(create_app())
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return client, {"X-CSRF-Token": client.cookies.get("terramap_csrf")}


def test_api_adopts_and_reads_validation(env, session):
    session.rollback()
    job = _completed_job(session, env)
    product = _product(session, job)
    version = _draft_version(session, env, "api-adopt")
    session.commit()
    session.close()

    client, headers = _client()
    with client:
        adopted = client.post(
            f"/api/v1/versions/{version.id}/assets/adopt",
            json={"product_id": str(product.id), "note": "api adoption"},
            headers=headers,
        )
        assert adopted.status_code == 201, adopted.text
        assert adopted.json()["adopted"] is True

        validated = client.post(
            f"/api/v1/versions/{version.id}/validate", headers=headers
        )
        assert validated.status_code == 200, validated.text
        assert validated.json()["passed"] is True

        latest = client.get(f"/api/v1/versions/{version.id}/validation")
        assert latest.status_code == 200
        codes = {item["rule_code"] for item in latest.json()["validation"]["findings"]}
        assert "DERIVED_CHECKSUM_MATCH" in codes
        assert "DERIVED_PIXELS_READABLE" in codes

        denied = client.post(
            f"/api/v1/versions/{version.id}/publish",
            headers={},  # no CSRF
        )
        assert denied.status_code == 403
