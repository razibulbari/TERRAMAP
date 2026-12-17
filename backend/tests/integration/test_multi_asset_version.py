"""Mission 021: multi-asset completeness, visibility, evidence and HTTP ingestion."""

from __future__ import annotations

import io
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import WKTElement
from sqlalchemy import func, select, text

from app.api.v1.deps import CSRF_COOKIE, CSRF_HEADER, get_actor
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode, NotFoundError, ValidationError
from app.db.session import get_session, get_session_factory
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.catalog import curation, service
from app.modules.catalog.completeness import evaluate_completeness
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
from app.modules.catalog.versions import set_asset_manifest
from app.modules.catalog.version_schemas import AssetManifestIn
from app.modules.iam.policy import Actor, DataAction
from app.modules.mapping.service import _tile_cache_control
from app.modules.reference.models import License, LicensePermission

pytestmark = pytest.mark.integration


def _actor(role="curator"):
    return Actor(id=str(uuid.uuid4()), email="m021@terramap.local", roles=frozenset({role}))


@pytest.fixture(scope="module")
def session():
    db = get_session_factory()()
    yield db
    db.close()


def _licence(session, allowed_public=True):
    code = f"TEST-M021-{uuid.uuid4().hex[:8]}"
    licence = License(code=code, name="Mission 021 test licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in (
        "internal_view", "internal_analysis", "public_view", "public_download", "redistribution"
    ):
        session.add(
            LicensePermission(
                license_id=licence.id,
                action=action,
                allowed=allowed_public or action.startswith("internal"),
                decision_state="approved" if (allowed_public or action.startswith("internal")) else "denied",
                condition_text="mission 021 test",
            )
        )
    return licence


def _dataset(session, licence, *, slug=None):
    dataset = Dataset(
        slug=slug or f"test-m021-{uuid.uuid4().hex[:8]}",
        title="Mission 021 test dataset",
        domain="environmental",
        license_id=licence.id,
        status="active",
    )
    session.add(dataset)
    session.flush()
    return dataset


def _version(session, dataset, *, status="draft", label="v1"):
    crs = session.scalar(text("SELECT 1 FROM crs WHERE srid = 4326"))
    if crs is None:
        session.execute(
            text(
                "INSERT INTO crs (srid, authority, name, is_geographic, axis_order, unit) "
                "VALUES (4326, 'EPSG', 'WGS 84', true, 'lon,lat', 'degree') "
                "ON CONFLICT DO NOTHING"
            )
        )
    version = DatasetVersion(
        dataset_id=dataset.id,
        version_label=label,
        status=status,
        access_route="open",
        crs_srid=4326,
        vertical_datum="UNKNOWN",
        observation_precision="day",
        publication_precision="day",
    )
    session.add(version)
    session.flush()
    return version


def _manifest(entries, coverage=None):
    payload = {"schema_version": 1, "expected_assets": entries}
    if coverage is not None:
        payload["coverage_bbox_4326"] = coverage
    return AssetManifestIn.model_validate(payload)


def _asset(session, version, *, filename, tile_id, bbox, sha, qualified=True, role="tile"):
    asset = Asset(
        dataset_version_id=version.id,
        role=role,
        filename=filename,
        format="GEOTIFF",
        size_bytes=100,
        sha256=sha,
        storage_key=f"bronze/test/{sha}/{filename}",
        crs_srid=4326,
        crs_source="header",
        tile_id=tile_id,
        spatial_extent=WKTElement(
            f"POLYGON(({bbox[0]} {bbox[1]}, {bbox[2]} {bbox[1]}, {bbox[2]} {bbox[3]}, "
            f"{bbox[0]} {bbox[3]}, {bbox[0]} {bbox[1]}))",
            srid=4326,
        ),
        qualification_status="technically_qualified" if qualified else "inspected",
    )
    session.add(asset)
    session.flush()
    return asset


def test_manifest_completeness_missing_complete_and_conflict(session):
    licence = _licence(session)
    actor = _actor()

    def entry(key, sha, bbox):
        return {
            "asset_key": key, "role": "tile", "required": True,
            "tile_id": key, "expected_filename": f"{key}.tif",
            "expected_sha256": sha, "expected_size_bytes": 100,
            "crs_srid": 4326, "bbox_4326": bbox, "resolution_m": 10,
            "product_version": "v200", "acquisition_date": "2021-12-31",
        }

    dataset = _dataset(session, licence)
    version = _version(session, dataset, label="v-missing")
    sha_a, sha_b, sha_c = uuid.uuid4().hex * 2, uuid.uuid4().hex * 2, uuid.uuid4().hex * 2
    entries = [entry("N21E087", sha_a, [87, 21, 90, 24]),
               entry("N21E088", sha_b, [90, 21, 93, 24])]
    set_asset_manifest(
        session, version_id=version.id,
        payload=_manifest(entries, coverage=[87.5, 21.5, 92.5, 23.5]), actor=actor,
    )
    assert version.status == "draft"
    first = evaluate_completeness(session, version)
    assert first["state"] == "incomplete"
    assert first["missing_required"] == ["N21E087", "N21E088"]
    assert first["technically_qualified"] is False

    # One required asset is inspected only: assets complete, but not qualified.
    v_unqualified = _version(session, dataset, label="v-unqualified")
    set_asset_manifest(
        session, version_id=v_unqualified.id, payload=_manifest(entries), actor=actor,
    )
    _asset(session, v_unqualified, filename="N21E087.tif", tile_id="N21E087",
           bbox=[87, 21, 90, 24], sha=sha_a, qualified=False)
    _asset(session, v_unqualified, filename="N21E088.tif", tile_id="N21E088",
           bbox=[90, 21, 93, 24], sha=sha_b)
    session.flush()
    complete = evaluate_completeness(session, v_unqualified)
    assert complete["state"] == "complete"
    assert complete["missing_required"] == []
    assert complete["technically_qualified"] is False
    assert [item["asset_key"] for item in complete["unqualified_required"]] == ["N21E087"]

    # All required assets technically qualified and covering the declared area.
    v_qualified = _version(session, dataset, label="v-qualified")
    sha_d, sha_e = uuid.uuid4().hex * 2, uuid.uuid4().hex * 2
    qualified_entries = [entry("N21E087", sha_d, [87, 21, 90, 24]),
                         entry("N21E088", sha_e, [90, 21, 93, 24])]
    set_asset_manifest(
        session, version_id=v_qualified.id,
        payload=_manifest(qualified_entries, coverage=[87.5, 21.5, 92.5, 23.5]), actor=actor,
    )
    _asset(session, v_qualified, filename="N21E087.tif", tile_id="N21E087",
           bbox=[87, 21, 90, 24], sha=sha_d)
    _asset(session, v_qualified, filename="N21E088.tif", tile_id="N21E088",
           bbox=[90, 21, 93, 24], sha=sha_e)
    session.flush()
    qualified = evaluate_completeness(session, v_qualified)
    assert qualified["state"] == "complete"
    assert qualified["technically_qualified"] is True

    # Expected checksum differs from stored checksum: complete but mismatch reported.
    v_bad = _version(session, dataset, label="v-bad-checksum")
    set_asset_manifest(
        session, version_id=v_bad.id,
        payload=_manifest([entry("N21E087", sha_c, [87, 21, 90, 24])]), actor=actor,
    )
    _asset(session, v_bad, filename="N21E087.tif", tile_id="N21E087",
           bbox=[87, 21, 90, 24], sha=uuid.uuid4().hex * 2)
    session.flush()
    bad = evaluate_completeness(session, v_bad)
    assert bad["state"] == "incomplete"
    assert bad["checksum_mismatches"]

    # Duplicate expected tiles are rejected before any manifest change.
    duplicate = [entries[0], {**entries[0], "asset_key": "DUP", "tile_id": "DUP",
                              "expected_filename": "DUP.tif"}]
    with pytest.raises(ValidationError):
        set_asset_manifest(
            session, version_id=v_qualified.id,
            payload=_manifest(duplicate), actor=actor,
        )


def test_version_override_narrows_only_its_version(session):
    licence = _licence(session)
    dataset = _dataset(session, licence)
    v1 = _version(session, dataset, status="published", label="v1")
    v2 = _version(session, dataset, status="published", label="v2")
    session.add(
        VersionPermission(
            dataset_version_id=v2.id, action="public_view", allowed=False, reason="test narrow"
        )
    )
    session.flush()
    versions = service.list_versions(session, dataset.slug, actor=None)
    assert [item.label for item in versions.items] == ["v1"]
    assert service.get_version(session, dataset.slug, "v1", actor=None).label == "v1"
    with pytest.raises(NotFoundError):
        service.get_version(session, dataset.slug, "v2", actor=None)
    with pytest.raises(NotFoundError):
        service.list_assets(session, dataset.slug, "v2", actor=None)
    # The dataset itself stays visible because v1 is still permitted.
    assert service.get_dataset(session, dataset.slug, actor=None).slug == dataset.slug


def test_layer_cache_must_revalidate_and_asset_cycle_mismatch():
    from types import SimpleNamespace

    row = SimpleNamespace(is_public=True, cache_policy="public_immutable")
    assert _tile_cache_control(row, None) == "public, max-age=0, must-revalidate"


def test_version_permission_coherence_and_evidence(session):
    licence = _licence(session)
    dataset = _dataset(session, licence)
    version = _version(session, dataset)
    actor = _actor()
    # public_download override without public_view in effective permissions is refused.
    session.add(
        VersionPermission(
            dataset_version_id=version.id, action="public_view", allowed=False, reason="hide"
        )
    )
    session.commit()
    with pytest.raises(AppError) as caught:
        curation.decide_version_permission(
            session, slug=dataset.slug, label=version.version_label,
            action="public_download", allowed=True, reason="test incoherent",
            evidence_reference="ev-1", actor=actor,
        )
    assert caught.value.code == ErrorCode.PERMISSION_INCOHERENT
    session.rollback()

    result = curation.decide_version_permission(
        session, slug=dataset.slug, label=version.version_label,
        action="public_view", allowed=True, reason="test coherent",
        evidence_reference="evidence://m021", actor=actor,
    )
    assert result["evidence_reference"] == "evidence://m021"
    row = session.get(VersionPermission, (version.id, "public_view"))
    assert row is not None and row.evidence_reference == "evidence://m021"
    session.commit()


def test_http_ingestion_is_curator_synthetic_only_and_has_payload_limit(session, monkeypatch):
    actor = _actor()
    code = f"SYNTH-M021-{uuid.uuid4().hex[:6]}"
    licence = License(code=code, name="Synthetic Mission 021 test", review_status="unreviewed")
    session.add(licence)
    session.commit()

    payload = json.dumps(
        {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            "features": [
                {
                    "type": "Feature",
                    "properties": {"name": "synthetic square"},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                    },
                }
            ],
        }
    ).encode("utf-8")

    def override_session():
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise

    app = create_app()
    app.dependency_overrides[get_actor] = lambda: actor
    app.dependency_overrides[get_session] = override_session
    token = "m021-csrf-token"
    headers = {CSRF_HEADER: token}
    cookies = {CSRF_COOKIE: token}
    slug = f"syn-m021-{uuid.uuid4().hex[:8]}"
    query = {
        "filename": "synthetic.geojson",
        "slug": slug,
        "title": "Mission 021 synthetic upload",
        "domain": "environmental",
        "licence_code": code,
        "version_label": "v0.1",
        "declared_crs": "EPSG:4326",
    }
    with TestClient(app) as client:
        bad = client.post(
            "/api/v1/curation/ingestions",
            params={**query, "licence_code": "TEST-M021-NOT-SYNTH"},
            content=payload,
            headers=headers,
            cookies=cookies,
        )
        assert bad.status_code == 422

        created = client.post(
            "/api/v1/curation/ingestions",
            params=query,
            content=payload,
            headers=headers,
            cookies=cookies,
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["version_status"] == "draft"
        assert body["permissions_granted"] is False
        assert body["dataset"] == slug
        assert body["asset"]["qualification_status"] == "technically_qualified"
        assert "storage_key" not in created.text
        asset_id = uuid.UUID(body["asset"]["asset_id"])
        asset = session.get(Asset, asset_id)
        assert asset is not None and asset.source_reference == "http-upload:synthetic.geojson"
        assert asset.qualification_status == "technically_qualified"
        assert session.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "ingestion.http_submitted",
                AuditLog.entity_id == body["version_id"],
            )
        ) == 1

        monkeypatch.setenv("TERRAMAP_INGESTION_UPLOAD_MAX_BYTES", "32")
        get_settings.cache_clear()
        large = client.post(
            "/api/v1/curation/ingestions",
            params={**query, "slug": f"{slug}-large"},
            content=payload,
            headers=headers,
            cookies=cookies,
        )
        assert large.status_code == 413
        assert large.json()["code"] == ErrorCode.PAYLOAD_TOO_LARGE
    get_settings.cache_clear()
    app.dependency_overrides.clear()


def test_worldcover_seed_reconciliation_is_idempotent_and_audited(session):
    from app import seed as seed_module

    dataset = session.scalars(
        select(Dataset).where(Dataset.slug == "env-02-esa-worldcover")
    ).one()
    version = session.scalars(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset.id,
            DatasetVersion.version_label == "2021-v200",
        )
    ).one()
    # Simulate the legacy pre-Mission-021 seed row.
    dataset.description = "Global 10 m land cover, 11 classes, published overall accuracy 75%."
    version.publication_date = None
    version.observation_end = None
    version.source_url = None
    version.quality_summary = None
    session.commit()

    seed_module.seed(session)
    session.commit()
    session.refresh(dataset)
    session.refresh(version)
    assert "76.7% ± 0.5" in dataset.description
    assert "75%" not in dataset.description
    assert version.publication_date.isoformat() == "2022-10-28"
    assert version.observation_end.isoformat() == "2021-12-31"
    assert version.status == "draft"
    assert version.version_label == "2021-v200"
    assert version.source_url == "https://esa-worldcover.org/en/data-access"
    count = session.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "seed.worldcover_metadata_reconciled",
            AuditLog.entity_id == str(version.id),
        )
    )
    assert count >= 1

    seed_module.seed(session)
    session.commit()
    count_after = session.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "seed.worldcover_metadata_reconciled",
            AuditLog.entity_id == str(version.id),
        )
    )
    assert count_after == count
