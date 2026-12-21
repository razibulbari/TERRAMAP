"""Mission 026 licence-gated downloads, attribution and map export tests.

The fixture is a synthetic non-SYNTH test licence used only to exercise the
permission machinery. No real dataset or licence is approved here.
"""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.iam.models import Role, User, UserRole
from app.modules.storage.factory import get_storage

pytestmark = pytest.mark.integration

PREFIX = "test-26-"
DOWNLOAD_LICENCE = "SYNTH-M26-DOWNLOAD"
VIEW_LICENCE = "SYNTH-M26-VIEWONLY"
SLUG = f"{PREFIX}exportable"
RESTRICTED_SLUG = f"{PREFIX}restricted"
VIEWER_EMAIL = "test-m026-viewer@terramap.local"
PASSWORD = "mission026 password 789"

ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)


def _geojson(suffix: str = "fixture") -> bytes:
    document = {
        "type": "FeatureCollection",
        "name": f"SYNTHETIC Mission 026 export fixture {suffix}",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
        "features": [
            {
                "type": "Feature",
                "id": "water-1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [20.001, 60.001],
                            [20.004, 60.001],
                            [20.004, 60.003],
                            [20.001, 60.003],
                            [20.001, 60.001],
                        ]
                    ],
                },
                "properties": {"feature_group": "water", "name": "SYNTHETIC water", "synthetic": True},
            },
            {
                "type": "Feature",
                "id": "park-1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [20.010, 60.010],
                            [20.016, 60.010],
                            [20.016, 60.016],
                            [20.010, 60.016],
                            [20.010, 60.010],
                        ]
                    ],
                },
                "properties": {"feature_group": "park", "name": "SYNTHETIC park", "synthetic": True},
            },
        ],
    }
    return json.dumps(document, separators=(",", ":")).encode("utf-8")


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    statements = [
            ("DELETE FROM layer WHERE dataset_id IN (SELECT id FROM dataset WHERE slug LIKE :prefix)", {"prefix": f"{PREFIX}%"}),
            ("DELETE FROM style WHERE name LIKE :prefix", {"prefix": f"{PREFIX}%"}),
            ("DELETE FROM vector_source_feature WHERE source_id IN (SELECT vs.id FROM vector_source vs JOIN asset a ON a.id = vs.asset_id JOIN dataset_version dv ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE :prefix)", {"prefix": f"{PREFIX}%"}),
            ("DELETE FROM vector_source WHERE asset_id IN (SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE :prefix)", {"prefix": f"{PREFIX}%"}),
            ("DELETE FROM version_permission WHERE dataset_version_id IN (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE :prefix)", {"prefix": f"{PREFIX}%"}),
            ("DELETE FROM asset WHERE dataset_version_id IN (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE :prefix)", {"prefix": f"{PREFIX}%"}),
            ("DELETE FROM dataset_version WHERE dataset_id IN (SELECT id FROM dataset WHERE slug LIKE :prefix)", {"prefix": f"{PREFIX}%"}),
            ("DELETE FROM dataset WHERE slug LIKE :prefix", {"prefix": f"{PREFIX}%"}),
            ("DELETE FROM license_permission WHERE license_id IN (SELECT id FROM license WHERE code IN (:dl, :vl))", {"dl": DOWNLOAD_LICENCE, "vl": VIEW_LICENCE}),
            ("DELETE FROM license WHERE code IN (:dl, :vl)", {"dl": DOWNLOAD_LICENCE, "vl": VIEW_LICENCE}),
            ("DELETE FROM auth_session WHERE user_id IN (SELECT id FROM user_account WHERE email = :email)", {"email": VIEWER_EMAIL}),
            ("DELETE FROM user_role WHERE user_id IN (SELECT id FROM user_account WHERE email = :email)", {"email": VIEWER_EMAIL}),
            ("DELETE FROM user_account WHERE email = :email", {"email": VIEWER_EMAIL}),
        ]
    for statement, params in statements:
        session.execute(text(statement), params)
    session.execute(text("SET session_replication_role = origin"))
    session.commit()


@pytest.fixture(scope="module")
def fixture():
    db = get_session_factory()()
    _purge(db)
    # Published versions are immutable and asset triggers enforce that rule.
    # This fixture creates a synthetic published version for export tests, so
    # the test-only replication role is used for the fixture inserts.
    db.execute(text("SET session_replication_role = replica"))
    payload = _geojson("exportable")
    digest = hashlib.sha256(payload).hexdigest()

    if db.get(Role, "viewer") is None:
        db.add(Role(name="viewer", description="viewer"))
        db.flush()
    user = User(email=VIEWER_EMAIL, password_hash=hash_password(PASSWORD))
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role_name="viewer"))
    db.flush()

    licence_ids: dict[str, uuid.UUID] = {}
    for code, download_allowed in ((DOWNLOAD_LICENCE, True), (VIEW_LICENCE, False)):
        licence_id = db.execute(
            text(
                "INSERT INTO license (code, name, url, attribution_required, share_alike, review_status)"
                " VALUES (:code, :name, 'https://example.invalid/licence', true, false, 'approved')"
                " RETURNING id"
            ),
            {"code": code, "name": f"{code} test licence"},
        ).scalar_one()
        licence_ids[code] = licence_id
        for action in ACTIONS:
            allowed = (
                download_allowed
                if action == "public_download"
                else action in ("internal_view", "internal_analysis", "public_view")
            )
            db.execute(
                text(
                    "INSERT INTO license_permission (license_id, action, allowed, condition_text, decision_state)"
                    " VALUES (:licence, :action, :allowed, :condition, :state)"
                ),
                {
                    "licence": licence_id,
                    "action": action,
                    "allowed": allowed,
                    "condition": "test decision" if allowed else "test denial",
                    "state": "approved" if allowed else "denied",
                },
            )

    ids: dict[str, dict[str, uuid.UUID]] = {}
    for slug, licence_code in ((SLUG, DOWNLOAD_LICENCE), (RESTRICTED_SLUG, VIEW_LICENCE)):
        dataset_payload = payload if slug == SLUG else _geojson(slug)
        dataset_digest = hashlib.sha256(dataset_payload).hexdigest()
        dataset_key = f"bronze/{PREFIX}{slug}/{dataset_digest}/export-fixture.geojson"
        get_storage().put(dataset_key, dataset_payload)
        dataset_id = db.execute(
            text(
                "INSERT INTO dataset (slug, title, domain, license_id, legacy_code, status, description)"
                " VALUES (:slug, :title, 'environmental', :licence, 'M026-T01', 'active', :description)"
                " RETURNING id"
            ),
            {
                "slug": slug,
                "title": f"SYNTHETIC Mission 026 export {slug}",
                "licence": licence_ids[licence_code],
                "description": "Synthetic test dataset; not real geography.",
            },
        ).scalar_one()
        version_id = db.execute(
            text(
                "INSERT INTO dataset_version (dataset_id, version_label, status, observation_precision,"
                " access_route, crs_srid, vertical_datum, source_url, spatial_extent)"
                " VALUES (:dataset, 'v1', 'published', 'day', 'open', 4326, 'UNKNOWN',"
                " :source_url, ST_GeomFromText('POLYGON((20 60,20.1 60,20.1 60.1,20 60.1,20 60))', 4326))"
                " RETURNING id"
            ),
            {"dataset": dataset_id, "source_url": "https://example.invalid/source"},
        ).scalar_one()
        asset_id = db.execute(
            text(
                "INSERT INTO asset (dataset_version_id, role, filename, format, size_bytes, sha256,"
                " storage_key, crs_srid, crs_source, vertical_datum, geometry_type, qualification_status)"
                " VALUES (:version, 'raw', 'export-fixture.geojson', 'GEOJSON', :size, :sha, :key,"
                " 4326, 'declared_only', 'UNKNOWN', 'Polygon', 'technically_qualified') RETURNING id"
            ),
            {
                "version": version_id,
                "size": len(dataset_payload),
                "sha": dataset_digest,
                "key": dataset_key,
            },
        ).scalar_one()
        style_id = db.execute(
            text(
                "INSERT INTO style (name, maplibre_style, legend) VALUES (:name, '{}'::jsonb,"
                " '{\"kind\":\"categories\",\"entries\":[{\"label\":\"Synthetic\",\"color\":\"#4fb3a0\"}]}'::jsonb)"
                " RETURNING id"
            ),
            {"name": f"{PREFIX}style-{slug}"},
        ).scalar_one()
        layer_id = db.execute(
            text(
                "INSERT INTO layer (slug, title, dataset_id, asset_id, kind, geometry_type, default_style_id,"
                " tile_mode, tile_format, cache_policy, min_zoom, max_zoom, display_order, status)"
                " VALUES (:slug, :title, :dataset, :asset, 'vector', 'Polygon', :style, 'on_demand', 'mvt',"
                " 'private_no_store', 0, 18, 1, 'published') RETURNING id"
            ),
            {
                "slug": f"{slug}-layer",
                "title": f"SYNTHETIC layer {slug}",
                "dataset": dataset_id,
                "asset": asset_id,
                "style": style_id,
            },
        ).scalar_one()
        ids[slug] = {
            "dataset_id": dataset_id,
            "version_id": version_id,
            "asset_id": asset_id,
            "style_id": style_id,
            "layer_id": layer_id,
        }
    db.flush()

    source_id = db.execute(
        text(
            "INSERT INTO vector_source (asset_id, layer_name, format, crs_srid, source_sha256, feature_count,"
            " geometry_types, attribute_schema, dimensions, validation)"
            " VALUES (:asset, 'export-fixture', 'GEOJSON', 4326, :sha, 2, CAST(:geomtypes AS jsonb),"
            " '[]'::jsonb, '{}'::jsonb, '{}'::jsonb) RETURNING id"
        ),
        {"asset": ids[SLUG]["asset_id"], "sha": digest, "geomtypes": json.dumps({"Polygon": 2})},
    ).scalar_one()
    for ref, geom, props in (
        ("water-1", {"type": "Polygon", "coordinates": [[[20.001, 60.001], [20.004, 60.001], [20.004, 60.003], [20.001, 60.003], [20.001, 60.001]]]}, {"feature_group": "water"}),
        ("park-1", {"type": "Polygon", "coordinates": [[[20.010, 60.010], [20.016, 60.010], [20.016, 60.016], [20.010, 60.016], [20.010, 60.010]]]}, {"feature_group": "park"}),
    ):
        db.execute(
            text(
                "INSERT INTO vector_source_feature (source_id, feature_ref, geom, properties)"
                " VALUES (:source, :ref, ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326), CAST(:props AS jsonb))"
            ),
            {"source": source_id, "ref": ref, "geom": json.dumps(geom), "props": json.dumps(props)},
        )
    db.execute(text("SET session_replication_role = origin"))
    db.commit()
    yield {"viewer": user, "ids": ids, "payload": payload, "digest": digest}
    _purge(db)
    db.close()


@pytest.fixture(scope="module")
def viewer(fixture):
    client = TestClient(create_app())
    response = client.post("/api/v1/auth/login", json={"email": VIEWER_EMAIL, "password": PASSWORD})
    assert response.status_code == 200, response.text
    with client:
        yield client


@pytest.fixture(scope="module")
def anonymous(fixture):
    with TestClient(create_app()) as client:
        yield client


def _narrow_version_download(db, slug: str, allowed: bool) -> None:
    db.execute(
        text(
            "DELETE FROM version_permission WHERE dataset_version_id = :version AND action = 'public_download'"
        ),
        {"version": db.execute(text("SELECT id FROM dataset_version WHERE dataset_id = (SELECT id FROM dataset WHERE slug = :slug)"), {"slug": slug}).scalar_one()},
    )
    db.execute(
        text(
            "INSERT INTO version_permission (dataset_version_id, action, allowed, reason)"
            " VALUES ((SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug AND dv.version_label = 'v1'),"
            " 'public_download', :allowed, 'test override')"
        ),
        {"slug": slug, "allowed": allowed},
    )
    db.commit()


def test_download_requires_explicit_permission(anonymous, viewer, fixture):
    asset_id = fixture["ids"][RESTRICTED_SLUG]["asset_id"]
    response = anonymous.get(f"/api/v1/assets/{asset_id}/download")
    assert response.status_code == 403
    assert response.json()["code"] == "EXPORT_NOT_PERMITTED"
    response = viewer.get(f"/api/v1/assets/{asset_id}/download")
    assert response.status_code == 403
    assert response.json()["code"] == "EXPORT_NOT_PERMITTED"
    assert "download is not permitted" in response.json()["detail"]


def test_authorized_original_and_generated_downloads(anonymous, viewer, fixture):
    asset_id = fixture["ids"][SLUG]["asset_id"]
    payload = fixture["payload"]
    for client in (anonymous, viewer):
        response = client.get(f"/api/v1/assets/{asset_id}/download")
        assert response.status_code == 200, response.text
        assert response.content == payload
        assert response.headers["x-terramap-export-format"] == "original"
        assert response.headers["x-terramap-asset-sha256"] == fixture["digest"]
        assert response.headers["x-terramap-export-sha256"] == fixture["digest"]
        assert response.headers["x-terramap-licence-code"] == DOWNLOAD_LICENCE
        assert response.headers["x-terramap-version"] == "v1"
        assert "x-terramap-export-timestamp" in response.headers
        assert "filename=" in response.headers["content-disposition"]
        attribution_header = response.headers.get("x-terramap-attribution", "")
        assert DOWNLOAD_LICENCE in attribution_header or "https://example.invalid/source" in attribution_header

    geojson = viewer.get(f"/api/v1/assets/{asset_id}/download?format=geojson")
    assert geojson.status_code == 200, geojson.text
    assert geojson.headers["content-type"].startswith("application/geo+json")
    assert geojson.headers["content-disposition"].endswith('.geojson"')
    document = json.loads(geojson.content)
    assert len(document["features"]) == 2

    csv_response = viewer.get(f"/api/v1/assets/{asset_id}/download?format=csv")
    assert csv_response.status_code == 200, csv_response.text
    assert csv_response.headers["content-type"].startswith("text/csv")
    lines = csv_response.text.strip().splitlines()
    assert lines[0].startswith("feature_id,")
    assert len(lines) == 3
    assert "water-1" in lines[1] and "geometry_geojson" in lines[0]


def test_unsupported_format_and_missing_asset(viewer, fixture):
    asset_id = fixture["ids"][SLUG]["asset_id"]
    assert viewer.get(f"/api/v1/assets/{asset_id}/download?format=shapefile").status_code == 422
    assert viewer.get("/api/v1/assets/00000000-0000-0000-0000-000000000001/download").status_code == 404
    assert viewer.get(f"/api/v1/assets/{uuid.uuid4()}/download").status_code == 404


def test_version_override_can_narrow_download(viewer, fixture):
    asset_id = fixture["ids"][SLUG]["asset_id"]
    db = get_session_factory()()
    try:
        _narrow_version_download(db, SLUG, False)
        response = viewer.get(f"/api/v1/assets/{asset_id}/download")
        assert response.status_code == 403
        assert response.json()["code"] == "EXPORT_NOT_PERMITTED"
        _narrow_version_download(db, SLUG, True)
        assert viewer.get(f"/api/v1/assets/{asset_id}/download").status_code == 200
    finally:
        _narrow_version_download(db, SLUG, False)
        _narrow_version_download(db, SLUG, True)
        db.close()


def test_export_limits_refuse_large_csv(viewer, fixture, monkeypatch):
    asset_id = fixture["ids"][SLUG]["asset_id"]
    monkeypatch.setenv("TERRAMAP_EXPORT_MAX_FEATURES", "1")
    get_settings.cache_clear()
    try:
        response = viewer.get(f"/api/v1/assets/{asset_id}/download?format=csv")
        assert response.status_code == 413
        assert response.json()["code"] == "EXPORT_TOO_LARGE"
    finally:
        monkeypatch.delenv("TERRAMAP_EXPORT_MAX_FEATURES", raising=False)
        get_settings.cache_clear()


def test_catalogue_and_layer_attribution_and_availability(anonymous, viewer, fixture):
    response = viewer.get(f"/api/v1/datasets/{SLUG}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["availability"]["downloadable"] is True
    assert body["availability"]["viewable"] is True
    assert body["attribution"]["text"]
    assert body["attribution"]["source_url"] == "https://example.invalid/source"
    assert body["attribution"]["licence_code"] == DOWNLOAD_LICENCE
    assert body["attribution"]["modification_notice"]
    assert body["versions"][0]["source_url"] == "https://example.invalid/source"

    restricted = viewer.get(f"/api/v1/datasets/{RESTRICTED_SLUG}")
    assert restricted.status_code == 200
    restricted_body = restricted.json()
    assert restricted_body["availability"]["downloadable"] is False
    assert restricted_body["availability"]["download_reason"]

    layer = viewer.get(f"/api/v1/layers/{SLUG}-layer")
    assert layer.status_code == 200, layer.text
    layer_body = layer.json()
    assert layer_body["attribution"]
    assert layer_body["attribution_info"]["licence_code"] == DOWNLOAD_LICENCE
    assert "https://example.invalid/source" in layer_body["attribution"]

    features = viewer.get(f"/api/v1/layers/{SLUG}-layer/features")
    assert features.status_code == 200
    assert features.json()["attribution"]
    detail = viewer.get(f"/api/v1/layers/{SLUG}-layer/features/water-1")
    assert detail.status_code == 200
    assert detail.json()["attribution"]

    assets = viewer.get(f"/api/v1/datasets/{SLUG}/versions/v1/assets")
    assert assets.status_code == 200
    assert assets.json()[0]["id"] == str(fixture["ids"][SLUG]["asset_id"])


def test_map_export_contains_composition_and_attribution(anonymous, viewer, fixture):
    payload = {
        "title": "Synthetic Mission 026 export map",
        "layers": [f"{SLUG}-layer"],
        "bbox": [20.0, 60.0, 20.02, 60.02],
    }
    for client in (anonymous, viewer):
        response = client.post("/api/v1/map-exports/", json=payload)
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("image/svg+xml")
        svg = response.text
        assert "Synthetic Mission 026 export map" in svg
        assert "Legend" in svg
        assert "Attribution and licence" in svg
        assert "Scale bar" in svg
        assert "North indicator" in svg
        assert "Extent (EPSG:4326)" in svg
        assert "SYNTHETIC DATA" in svg
        assert "Exported:" in svg
        assert "20.0" in svg
        assert "storage_key" not in svg and "bronze/" not in svg
        assert len(response.headers["x-terramap-export-sha256"]) == 64
        assert "x-terramap-export-layers" in response.headers


def test_map_export_refuses_unlicensed_visible_layer(anonymous, viewer, fixture):
    payload = {
        "title": "Restricted layer export attempt",
        "layers": [f"{SLUG}-layer", f"{RESTRICTED_SLUG}-layer"],
        "bbox": [20.0, 60.0, 20.02, 60.02],
    }
    for client in (anonymous, viewer):
        response = client.post("/api/v1/map-exports/", json=payload)
        assert response.status_code == 403
        body = response.json()
        assert body["code"] == "EXPORT_NOT_PERMITTED"
        assert f"{RESTRICTED_SLUG}-layer" in body["detail"]
        assert any(item["field"] == f"{RESTRICTED_SLUG}-layer" for item in body["errors"])


def test_map_export_validates_bbox_and_empty_layers(viewer, fixture):
    assert viewer.post("/api/v1/map-exports/", json={"title": "x", "layers": [], "bbox": [20, 60, 20.1, 60.1]}).status_code == 422
    assert viewer.post("/api/v1/map-exports/", json={"title": "x", "layers": [f"{SLUG}-layer"], "bbox": [20, 60, 19, 60.1]}).status_code == 422
    assert viewer.post("/api/v1/map-exports/", json={"title": "x", "layers": [f"{SLUG}-layer"], "bbox": [20, 60, 20.1]}).status_code == 422
