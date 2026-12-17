"""Vector tile delivery, tile correctness and feature inspection (Mission 016).

The tests run against the real database and the real HTTP app. Tiles are read
with a small MVT reader in `tests/support/mvt.py`, so a tile is checked by its
decoded geometry and attributes, not by the fact that PostGIS returned bytes.
"""

from __future__ import annotations

import json
import math
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import hash_password
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.iam.models import Role, User, UserRole
from app.modules.iam.policy import Actor
from app.modules.ingestion.registration import ensure_crs_row
from app.modules.publication.models import Layer, Style
from app.modules.reference.models import License, LicensePermission
from app.modules.storage.factory import get_storage
from app.modules.vector import service as vector_service
from app.modules.vector.schemas import VectorStageIn
from tests.support.mvt import read_tile

pytestmark = pytest.mark.integration

CURATOR_EMAIL = "test-tile-curator@terramap.local"
VIEWER_EMAIL = "test-tile-viewer@terramap.local"
PASSWORD = "tile password 456"

INTERNAL_LICENCE = "TEST-TILE-INTERNAL"
PUBLIC_LICENCE = "TEST-TILE-PUBLIC"
DATASET = "test-tile-dataset"
PUBLIC_DATASET = "test-tile-dataset-public"
LAYER = "test-tile-layer"
PUBLIC_LAYER = "test-tile-layer-public"

ZOOM = 12
POINT = (20.0, 60.0)
UNSAFE_NAME = 'bad"; DROP TABLE vector_source_feature; --'


def tile_xy(lon: float, lat: float, z: int = ZOOM) -> tuple[int, int]:
    """XYZ tile that contains a coordinate, from the Web Mercator formulas."""
    n = 2**z
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int(
        (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * n
    )
    return x, y


def tile_pixel(lon: float, lat: float, z: int, x: int, y: int, extent: int) -> tuple[float, float]:
    """Where a coordinate falls inside a tile, in tile units (extent units)."""
    n = 2**z
    xmin = x / n * 360.0 - 180.0
    xmax = (x + 1) / n * 360.0 - 180.0

    def merc(latitude: float) -> float:
        rad = math.radians(latitude)
        return math.log(math.tan(math.pi / 4.0 + rad / 2.0))

    # Web Mercator ordinates of the tile's top and bottom edges.
    top = math.pi * (1.0 - 2.0 * y / n)
    bottom = math.pi * (1.0 - 2.0 * (y + 1) / n)
    px = (lon - xmin) / (xmax - xmin) * extent
    py = (top - merc(lat)) / (top - bottom) * extent
    return px, py


def _payload(tag: str) -> bytes:
    # Each dataset needs distinct bytes: an asset checksum is unique.
    x, y = POINT
    document = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
        "features": [
            {
                "type": "Feature",
                "id": "tile-point-1",
                "geometry": {"type": "Point", "coordinates": [x, y]},
                "properties": {
                    "name": "Aster spring",
                    "code": "S06",
                    "level": 7,
                    "dataset": tag,
                    UNSAFE_NAME: "x",
                },
            },
            {
                "type": "Feature",
                "id": "tile-line-1",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[x - 0.06, y], [x, y], [x + 0.06, y]],
                },
                "properties": {"name": "Aster creek", "code": "W01", "level": 2},
            },
            {
                "type": "Feature",
                "id": "tile-polygon-1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [x - 0.004, y - 0.003],
                            [x + 0.004, y - 0.003],
                            [x + 0.004, y + 0.003],
                            [x - 0.004, y + 0.003],
                            [x - 0.004, y - 0.003],
                        ]
                    ],
                },
                "properties": {"name": "Aster parcel", "code": "P01", "level": 1},
            },
        ],
    }
    return json.dumps(document, separators=(",", ":")).encode("utf-8")


@pytest.fixture(scope="module")
def session():
    db = get_session_factory()()
    _purge(db)
    ensure_crs_row(db, 4326)
    for name in ("viewer", "analyst", "curator", "admin"):
        if db.get(Role, name) is None:
            db.add(Role(name=name, description=name))
    db.flush()

    users: dict[str, User] = {}
    for email, role in ((CURATOR_EMAIL, "curator"), (VIEWER_EMAIL, "viewer")):
        user = User(email=email, password_hash=hash_password(PASSWORD))
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role_name=role))
        users[role] = user
    db.commit()

    licences: dict[str, License] = {}
    for code, public in ((INTERNAL_LICENCE, False), (PUBLIC_LICENCE, True)):
        licence = License(code=code, name=f"{code} tile licence", review_status="approved")
        db.add(licence)
        db.flush()
        licences[code] = licence
        for action, allowed in (
            ("internal_view", True),
            ("internal_analysis", True),
            ("public_view", public),
            ("public_download", public),
            ("redistribution", public),
        ):
            db.add(
                LicensePermission(
                    license_id=licence.id,
                    action=action,
                    allowed=allowed,
                    condition_text="tile test decision",
                )
            )
    db.flush()

    versions: dict[str, uuid.UUID] = {}
    for slug, licence_code in ((DATASET, INTERNAL_LICENCE), (PUBLIC_DATASET, PUBLIC_LICENCE)):
        dataset_id = db.execute(
            text(
                "INSERT INTO dataset (slug, title, domain, license_id, status)"
                " VALUES (:slug, :title, 'environmental', :licence, 'active') RETURNING id"
            ),
            {"slug": slug, "title": f"Tile test {slug}", "licence": licences[licence_code].id},
        ).scalar_one()
        version_id = db.execute(
            text(
                "INSERT INTO dataset_version (dataset_id, version_label, status,"
                " observation_precision, access_route, crs_srid, vertical_datum)"
                " VALUES (:dataset, 'v1', 'published', 'day', 'view_only', 4326, 'UNKNOWN')"
                " RETURNING id"
            ),
            {"dataset": dataset_id},
        ).scalar_one()
        versions[slug] = version_id

        storage = get_storage()
        key = f"bronze/tile-test-{uuid.uuid4()}.geojson"
        payload = _payload(slug)
        metadata = storage.put(key, __import__("io").BytesIO(payload), content_type="application/geo+json")
        db.execute(text("SET session_replication_role = replica"))
        asset_id = db.execute(
            text(
                "INSERT INTO asset (dataset_version_id, role, filename, format, size_bytes,"
                " sha256, storage_key, crs_srid, crs_source, is_immutable)"
                " VALUES (:version, 'raw', 'tile.geojson', 'GEOJSON', :size, :digest, :key,"
                " 4326, 'header', true) RETURNING id"
            ),
            {
                "version": versions[slug],
                "size": metadata.size,
                "digest": metadata.sha256,
                "key": key,
            },
        ).scalar_one()
        db.execute(text("SET session_replication_role = origin"))
        db.commit()

        actor = Actor(id=str(users["curator"].id), email=CURATOR_EMAIL, roles=frozenset({"curator"}))
        vector_service.stage(
            db, payload=VectorStageIn(asset_id=asset_id), actor=actor
        )
        db.commit()

        style = Style(
            name=f"Tile test style {slug}",
            maplibre_style={"version": 8, "sources": {}, "layers": []},
        )
        db.add(style)
        db.flush()
        db.add(
            Layer(
                slug=LAYER if slug == DATASET else PUBLIC_LAYER,
                title=f"Tile test layer {slug} — SYNTHETIC",
                dataset_id=dataset_id,
                asset_id=asset_id,
                kind="vector",
                geometry_type="Geometry",
                default_style_id=style.id,
                tile_mode="on_demand",
                tile_format="mvt",
                cache_policy="private_no_store" if slug == DATASET else "public_immutable",
                min_zoom=0,
                max_zoom=ZOOM,
                is_public=slug == PUBLIC_DATASET,
                display_order=10,
                status="published",
            )
        )
        db.commit()

    yield db
    _purge(db)
    db.close()


def _purge(db) -> None:
    db.rollback()
    db.execute(text("SET session_replication_role = replica"))
    try:
        db.execute(text("DELETE FROM layer WHERE slug LIKE 'test-tile-%'"))
        db.execute(text("DELETE FROM style WHERE name LIKE 'Tile test style%'"))
        db.execute(
            text(
                "DELETE FROM vector_source_feature WHERE source_id IN"
                " (SELECT vs.id FROM vector_source vs JOIN asset a ON a.id = vs.asset_id"
                " JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-tile-%')"
            )
        )
        db.execute(
            text(
                "DELETE FROM vector_source WHERE asset_id IN"
                " (SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-tile-%')"
            )
        )
        db.execute(text("DELETE FROM asset WHERE storage_key LIKE 'bronze/tile-test-%'"))
        db.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug LIKE 'test-tile-%')"
            )
        )
        db.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-tile-%'"))
        db.execute(text("DELETE FROM license WHERE code LIKE 'TEST-TILE-%'"))
        db.execute(text("DELETE FROM user_account WHERE email LIKE 'test-tile-%'"))
    finally:
        db.execute(text("SET session_replication_role = origin"))
    db.commit()


@pytest.fixture(scope="module")
def curator(session):
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/auth/login", json={"email": CURATOR_EMAIL, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    with client:
        yield client


@pytest.fixture(scope="module")
def anonymous():
    with TestClient(create_app()) as client:
        yield client


def _tile_url(slug: str, z: int, x: int, y: int) -> str:
    return f"/api/v1/layers/{slug}/tiles/{z}/{x}/{y}.mvt"


def _features(client, slug: str, z: int, x: int, y: int):
    response = client.get(_tile_url(slug, z, x, y))
    assert response.status_code == 200, response.text
    layers = read_tile(response.content)
    assert [layer.name for layer in layers] == [slug]
    return layers[0]


# --- delivery contract -----------------------------------------------------


def test_registry_advertises_server_tiles(curator):
    items = {item["slug"]: item for item in curator.get("/api/v1/layers").json()}
    layer = items[LAYER]
    assert layer["source"]["type"] == "mvt"
    assert layer["source"]["url"].endswith("/tiles/{z}/{x}/{y}.mvt")
    assert layer["source"]["layer"] == LAYER
    assert layer["renderable"] is True
    assert layer["tile"]["format"] == "mvt"


def test_tile_is_a_vector_tile(curator):
    x, y = tile_xy(*POINT)
    response = curator.get(_tile_url(LAYER, ZOOM, x, y))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.mapbox-vector-tile")
    assert response.headers["x-tile-features"] == "3"
    assert response.headers["x-tile-truncated"] == "false"
    assert float(response.headers["server-timing"].split("dur=")[1]) >= 0


def test_point_lands_at_the_right_pixel(curator):
    x, y = tile_xy(*POINT)
    layer = _features(curator, LAYER, ZOOM, x, y)
    point = next(feature for feature in layer.features if feature.tags["code"] == "S06")
    assert point.type == "point"
    assert len(point.geometry) == 1
    px, py = point.geometry[0][0]
    expected_x, expected_y = tile_pixel(*POINT, ZOOM, x, y, layer.extent)
    assert abs(px - expected_x) <= 2
    assert abs(py - expected_y) <= 2
    assert 0 <= px <= layer.extent and 0 <= py <= layer.extent


def test_polygon_is_clipped_to_the_tile(curator):
    x, y = tile_xy(*POINT)
    layer = _features(curator, LAYER, ZOOM, x, y)
    polygon = next(feature for feature in layer.features if feature.tags["code"] == "P01")
    assert polygon.type == "polygon"
    for part in polygon.geometry:
        for px, py in part:
            assert -64 <= px <= layer.extent + 64
            assert -64 <= py <= layer.extent + 64


def test_line_continues_across_a_tile_boundary(curator):
    x, y = tile_xy(*POINT)
    left = _features(curator, LAYER, ZOOM, x - 1, y)
    right = _features(curator, LAYER, ZOOM, x, y)
    refs_left = {feature.tags["feature_ref"] for feature in left.features}
    refs_right = {feature.tags["feature_ref"] for feature in right.features}
    assert "tile-line-1" in refs_left
    assert "tile-line-1" in refs_right
    # The same stable reference, and a clipped part in each tile.
    for layer in (left, right):
        line = next(
            feature for feature in layer.features if feature.tags["feature_ref"] == "tile-line-1"
        )
        assert line.type == "linestring"
        assert line.geometry and line.geometry[0]


def test_attributes_are_preserved_and_unsafe_names_are_omitted(curator):
    x, y = tile_xy(*POINT)
    layer = _features(curator, LAYER, ZOOM, x, y)
    point = next(feature for feature in layer.features if feature.tags["code"] == "S06")
    assert point.tags["name"] == "Aster spring"
    assert point.tags["level"] == 7
    assert UNSAFE_NAME not in point.tags
    # The unsafe name is still stored and still reaches the authoritative record.
    detail = curator.get(f"/api/v1/layers/{LAYER}/features/tile-point-1")
    assert detail.status_code == 200
    assert detail.json()["properties"][UNSAFE_NAME] == "x"


def test_empty_tile_is_404_with_a_zero_feature_header(curator):
    """MapLibre reads 404 as an empty tile; 204 is a load error to the engine."""
    response = curator.get(_tile_url(LAYER, ZOOM, 0, 0))
    assert response.status_code == 404
    assert response.headers["x-tile-features"] == "0"
    assert response.content == b""
    # The layer itself still resolves: this is not a permission response.
    assert curator.get(f"/api/v1/layers/{LAYER}").status_code == 200


# --- coordinate and zoom policy --------------------------------------------


def test_invalid_coordinates_are_refused(curator):
    response = curator.get(_tile_url(LAYER, ZOOM, 1 << ZOOM, 0))
    assert response.status_code == 422
    assert response.json()["code"] == "TILE_COORDINATES_INVALID"

    response = curator.get(_tile_url(LAYER, -1, 0, 0))
    assert response.status_code == 422
    assert response.json()["code"] == "TILE_COORDINATES_INVALID"

    response = curator.get(_tile_url(LAYER, 25, 0, 0))
    assert response.status_code == 422


def test_zoom_outside_the_layer_range_is_refused(curator):
    x, y = tile_xy(*POINT, ZOOM + 2)
    response = curator.get(_tile_url(LAYER, ZOOM + 2, x, y))
    assert response.status_code == 422
    assert response.json()["code"] == "TILE_ZOOM_OUT_OF_RANGE"


def test_unknown_layer_is_404(curator):
    assert curator.get(_tile_url("no-such-tile-layer", ZOOM, 0, 0)).status_code == 404


# --- authorization and caching ---------------------------------------------


def test_anonymous_cannot_read_an_internal_tile(anonymous):
    x, y = tile_xy(*POINT)
    assert anonymous.get(_tile_url(LAYER, ZOOM, x, y)).status_code == 404
    assert anonymous.get(f"/api/v1/layers/{LAYER}").status_code == 404
    assert anonymous.get(f"/api/v1/layers/{LAYER}/features").status_code == 404
    assert (
        anonymous.get(f"/api/v1/layers/{LAYER}/features/tile-point-1").status_code == 404
    )


def test_internal_tile_is_not_publicly_cacheable(curator):
    x, y = tile_xy(*POINT)
    response = curator.get(_tile_url(LAYER, ZOOM, x, y))
    assert response.headers["cache-control"] == "private, no-store"
    assert "etag" not in response.headers
    assert "Cookie" in response.headers.get("vary", "")


def test_public_tile_uses_a_revalidated_versioned_etag(anonymous):
    x, y = tile_xy(*POINT)
    first = anonymous.get(_tile_url(PUBLIC_LAYER, ZOOM, x, y))
    assert first.status_code == 200
    cache_control = first.headers["cache-control"]
    assert cache_control.startswith("public")
    assert "must-revalidate" in cache_control
    assert "immutable" not in cache_control
    etag = first.headers["etag"]
    assert etag.startswith('"')

    second = anonymous.get(_tile_url(PUBLIC_LAYER, ZOOM, x, y), headers={"If-None-Match": etag})
    assert second.status_code == 304
    assert second.headers["etag"] == etag
    assert second.content == b""


def test_no_stored_path_is_exposed(curator):
    x, y = tile_xy(*POINT)
    body = curator.get(_tile_url(LAYER, ZOOM, x, y)).content
    for token in (b"bronze/", b"storage_key", b"C:\\\\"):
        assert token not in body


# --- feature list and detail ------------------------------------------------


def test_feature_list_is_bounded_and_authoritative(curator):
    x, y = tile_xy(*POINT)
    payload = curator.get(
        f"/api/v1/layers/{LAYER}/features?limit=2&bbox=19.99,59.99,20.01,60.01"
    ).json()
    assert payload["delivery"] == "mvt"
    assert payload["count"] == 2
    assert payload["truncated"] is True
    assert all(item["authoritative"] for item in payload["items"])
    assert payload["items"][0]["feature_ref"]


def test_feature_detail_distinguishes_tile_from_source(curator):
    detail = curator.get(f"/api/v1/layers/{LAYER}/features/tile-line-1").json()
    assert detail["authoritative"] is True
    assert detail["origin"] == "staged"
    assert detail["crs"] == "EPSG:4326"
    assert detail["geometry_type"] == "LINESTRING"
    assert detail["geometry"]["type"] == "LineString"
    assert "clipped" in detail["note"]


def test_missing_feature_is_404(curator):
    assert (
        curator.get(f"/api/v1/layers/{LAYER}/features/no-such-feature").status_code == 404
    )
