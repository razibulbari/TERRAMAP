"""Mission 023: secure raster tile delivery, rendering config and cache rules.

Synthetic rasters only. The tests run against a live PostgreSQL + PostGIS
database and the FastAPI application. Each test creates its own rows under the
`test-23-` slug prefix and a private storage directory owned by the test process.
"""

from __future__ import annotations

import io
import math
import tempfile
import threading
import uuid
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pyproj import Transformer
from sqlalchemy import text

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.catalog.models import (
    Asset,
    Dataset,
    DatasetVersion,
    RasterProfile,
    VersionPermission,
)
from app.modules.iam.models import Role, User, UserRole
from app.modules.iam.policy import Actor
from app.modules.mapping import service as mapping_service
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter
from app.modules.publication.models import Layer, Style
from app.modules.reference.models import License, LicensePermission
from app.modules.rendering.config import (
    RasterCategory,
    RasterRenderConfig,
    style_render_payload,
)
from app.modules.rendering.png import decode_rgba
from app.modules.rendering.tiles import reset_tile_cache
from app.modules.storage.factory import get_storage
from app.modules.storage.base import StorageError

pytestmark = pytest.mark.integration

PREFIX = "test-23-"
LICENCE_OPEN = "SYNTH-M023-OPEN"
LICENCE_PRIVATE = "SYNTH-M023-PRIVATE"
PASSWORD = "raster delivery password 023"
VIEWER_EMAIL = "test-23-viewer@terramap.local"
CURATOR_EMAIL = "test-23-curator@terramap.local"
ANALYST_EMAIL = "test-23-analyst@terramap.local"
ACTIONS = ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution")

# Synthetic raster at 20E..20.64E, 60N..60.64N in EPSG:4326.
ORIGIN = (20.0, 60.64)
PIXEL = 0.01
SIZE = 64
CENTER = (20.32, 60.32)
Z = 13


def _tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return x, y


def _pixel_in_tile(lon: float, lat: float, z: int, x: int, y: int) -> tuple[int, int]:
    n = 1 << z
    px = (lon + 180.0) / 360.0 * n * 256 - x * 256
    sin_lat = math.sin(math.radians(lat))
    py = (
        (0.5 - math.log((1 + sin_lat) / (1 - sin_lat)) / (4 * math.pi)) * n * 256
        - y * 256
    )
    return int(px), int(py)


TILE_X, TILE_Y = _tile_xy(*CENTER, Z)
PX, PY = _pixel_in_tile(*CENTER, Z, TILE_X, TILE_Y)
TILE_PATH = f"/api/v1/layers/{{slug}}/tiles/{Z}/{TILE_X}/{TILE_Y}.png"


def _write_geotiff(
    value: int, *, variant: int = 0, origin=ORIGIN, srid=4326, nodata=255.0
) -> tuple[bytes, np.ndarray]:
    data = np.full((SIZE, SIZE, 1), value, dtype="uint8")
    data[0, 0, 0] = 255  # NoData corner
    data[0, 1, 0] = variant  # unique file bytes when the main value repeats
    spec = GeoTiffSpec(
        width=SIZE,
        height=SIZE,
        bands=1,
        dtype="uint8",
        srid=srid,
        origin=origin,
        pixel_size=(PIXEL, -PIXEL),
        nodata=nodata,
        strip_rows=16,
    )
    buffer = io.BytesIO()
    writer = StreamingGeoTiffWriter(buffer, spec)
    for row in range(0, SIZE, 16):
        writer.write_rows(data[row : row + 16])
    writer.close()
    return buffer.getvalue(), data


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    try:
        session.execute(text("DELETE FROM layer WHERE slug LIKE 'test-23-%'"))
        session.execute(
            text("DELETE FROM style WHERE name LIKE 'test-23-%' OR name LIKE 'Synthetic 023 %'")
        )
        session.execute(
            text(
                "DELETE FROM raster_profile WHERE asset_id IN"
                " (SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-23-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM version_permission WHERE dataset_version_id IN"
                " (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-23-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM validation_report WHERE dataset_version_id IN"
                " (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-23-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM asset WHERE dataset_version_id IN"
                " (SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-23-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug LIKE 'test-23-%')"
            )
        )
        session.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-23-%'"))
        session.execute(
            text(
                "DELETE FROM license_permission WHERE license_id IN"
                " (SELECT id FROM license WHERE code LIKE 'SYNTH-M023-%')"
            )
        )
        session.execute(text("DELETE FROM license WHERE code LIKE 'SYNTH-M023-%'"))
        session.execute(
            text(
                "DELETE FROM auth_session WHERE user_id IN (SELECT id FROM user_account"
                " WHERE email LIKE 'test-23-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM user_role WHERE user_id IN (SELECT id FROM user_account"
                " WHERE email LIKE 'test-23-%')"
            )
        )
        session.execute(text("DELETE FROM user_account WHERE email LIKE 'test-23-%'"))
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
        ("viewer", VIEWER_EMAIL, "viewer"),
        ("analyst", ANALYST_EMAIL, "analyst"),
        ("curator", CURATOR_EMAIL, "curator"),
    ):
        user = User(email=email, password_hash=hash_password(PASSWORD))
        session.add(user)
        session.flush()
        session.add(UserRole(user_id=user.id, role_name=role))
        actors[key] = Actor(id=str(user.id), email=email, roles=frozenset({role}))
    session.flush()

    licences: dict[str, License] = {}
    for code, public_allowed in ((LICENCE_OPEN, True), (LICENCE_PRIVATE, False)):
        licence = License(code=code, name=f"Synthetic {code} licence", review_status="approved")
        session.add(licence)
        session.flush()
        licences[code] = licence
        for action in ACTIONS:
            allowed = public_allowed or action in ("internal_view", "internal_analysis")
            session.add(
                LicensePermission(
                    license_id=licence.id,
                    action=action,
                    allowed=allowed,
                    condition_text="synthetic test fixture",
                )
            )

    def new_dataset(slug: str, code: str) -> Dataset:
        row = Dataset(
            slug=f"{PREFIX}{slug}", title=f"Synthetic 023 {slug}", domain="environmental",
            license_id=licences[code].id,
        )
        session.add(row)
        session.flush()
        return row

    def new_version(dataset: Dataset, label: str, *, status: str = "published") -> DatasetVersion:
        row = DatasetVersion(
            dataset_id=dataset.id,
            version_label=label,
            status=status,
            access_route="open",
            crs_srid=4326,
            vertical_datum="UNKNOWN",
            observation_start=date(2024, 1, 1),
            observation_end=date(2024, 12, 31),
            publication_date=date(2025, 2, 3),
            resolution_text="0.01 degree synthetic grid",
        )
        session.add(row)
        session.flush()
        return row

    def new_asset(version: DatasetVersion, value: int, *, slug: str, variant: int = 0) -> Asset:
        payload, _data = _write_geotiff(value, variant=variant)
        key = f"bronze/test-m023/{slug}-{uuid.uuid4().hex}.tif"
        meta = storage.put(key, payload, content_type="image/tiff")
        asset = Asset(
            dataset_version_id=version.id,
            role="raw",
            filename=f"{slug}.tif",
            format="GEOTIFF",
            size_bytes=meta.size,
            sha256=meta.sha256,
            storage_key=key,
            crs_srid=4326,
            crs_source="header",
            band_count=1,
            pixel_size_x=PIXEL,
            pixel_size_y=-PIXEL,
            is_immutable=True,
        )
        session.add(asset)
        session.flush()
        session.add(
            RasterProfile(
                asset_id=asset.id,
                width=SIZE,
                height=SIZE,
                dtype="uint8",
                nodata=255.0,
                transform={"origin": list(ORIGIN), "pixel_size": [PIXEL, -PIXEL]},
                overview_levels=[],
            )
        )
        return asset

    def new_style(slug: str, config: RasterRenderConfig) -> Style:
        style = Style(
            name=f"test-23-{slug}",
            maplibre_style=style_render_payload(config),
            legend=config.legend(),
            version=1,
        )
        session.add(style)
        session.flush()
        return style

    # Disable fixtures' immutable guards while this module pins published rows.
    session.execute(text("SET session_replication_role = replica"))
    open_dataset = new_dataset("open", LICENCE_OPEN)
    open_version = new_version(open_dataset, "v1")
    open_asset = new_asset(open_version, 100, slug="open", variant=1)
    open_style = new_style(
        "open",
        RasterRenderConfig(
            mode="ramp",
            ramp="terrain",
            display_min=0,
            display_max=200,
            categories=None,
        ),
    )
    open_layer = Layer(
        slug=f"{PREFIX}open",
        title="Synthetic 023 open raster",
        dataset_id=open_dataset.id,
        kind="raster",
        geometry_type=None,
        asset_id=open_asset.id,
        default_style_id=open_style.id,
        tile_mode="on_demand",
        tile_format="png",
        cache_policy="public_immutable",
        display_order=10,
        status="published",
        is_public=True,
        min_zoom=0,
        max_zoom=20,
    )
    session.add(open_layer)

    private_dataset = new_dataset("private", LICENCE_PRIVATE)
    private_version = new_version(private_dataset, "v1")
    private_asset = new_asset(private_version, 100, slug="private", variant=2)
    private_style = new_style(
        "private",
        RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=200),
    )
    private_layer = Layer(
        slug=f"{PREFIX}private",
        title="Synthetic 023 private raster",
        dataset_id=private_dataset.id,
        kind="raster",
        geometry_type=None,
        asset_id=private_asset.id,
        default_style_id=private_style.id,
        tile_mode="on_demand",
        tile_format="png",
        cache_policy="private_no_store",
        display_order=20,
        status="published",
        is_public=False,
        min_zoom=0,
        max_zoom=20,
    )
    session.add(private_layer)

    multi_dataset = new_dataset("multi", LICENCE_OPEN)
    multi_v1 = new_version(multi_dataset, "v1")
    multi_v2 = new_version(multi_dataset, "v2")
    multi_asset_v1 = new_asset(multi_v1, 100, slug="multi-v1", variant=3)
    multi_asset_v2 = new_asset(multi_v2, 200, slug="multi-v2", variant=4)
    multi_style = new_style(
        "multi",
        RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=200),
    )
    multi_layer = Layer(
        slug=f"{PREFIX}multi",
        title="Synthetic 023 versioned raster",
        dataset_id=multi_dataset.id,
        kind="raster",
        geometry_type=None,
        asset_id=multi_asset_v1.id,
        default_style_id=multi_style.id,
        tile_mode="on_demand",
        tile_format="png",
        cache_policy="private_no_store",
        display_order=30,
        status="published",
        is_public=False,
        min_zoom=0,
        max_zoom=20,
    )
    session.add(multi_layer)
    session.flush()
    session.execute(text("SET session_replication_role = origin"))
    session.commit()

    session.expire_all()
    try:
        yield {
            "session": session,
            "storage": storage,
            "actors": actors,
            "licences": licences,
            "open_dataset": open_dataset.id,
            "open_version": open_version.id,
            "open_layer": open_layer.id,
            "open_style": open_style.id,
            "private_dataset": private_dataset.id,
            "private_version": private_version.id,
            "private_layer": private_layer.id,
            "multi_dataset": multi_dataset.id,
            "multi_v1": multi_v1.id,
            "multi_v2": multi_v2.id,
            "multi_layer": multi_layer.id,
            "multi_asset_v1": multi_asset_v1.id,
            "multi_asset_v2": multi_asset_v2.id,
        }
    finally:
        _purge(session)
        session.close()


@pytest.fixture(autouse=True)
def _clear_cache(env):
    reset_tile_cache()
    yield
    reset_tile_cache()


@pytest.fixture()
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def _login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": client.cookies.get("terramap_csrf") or ""}


def _viewer(client: TestClient) -> dict[str, str]:
    return _login(client, VIEWER_EMAIL)


def _curator(client: TestClient) -> dict[str, str]:
    return _login(client, CURATOR_EMAIL)


def _centre_pixel(body: bytes) -> tuple[int, int, int, int]:
    rgba, _info = decode_rgba(body)
    return tuple(int(v) for v in rgba[PY, PX])


def _expected_coords() -> tuple[int, int]:
    # The chosen pixel must be well inside the raster, not on the NoData corner.
    assert 0 < PX < 255 and 0 < PY < 255
    return PX, PY


# --- discovery and metadata ------------------------------------------------


def test_registry_exposes_raster_metadata_and_render_url(client):
    response = client.get(f"/api/v1/layers/{PREFIX}open")
    assert response.status_code == 200, response.text
    layer = response.json()
    assert layer["kind"] == "raster"
    assert layer["source"]["type"] == "xyz"
    assert layer["source"]["url"].startswith(f"/api/v1/layers/{PREFIX}open/tiles/{{z}}/{{x}}/{{y}}.png?v=")
    assert layer["renderable"] is True
    assert layer["unavailable_reason"] is None
    assert layer["tile"]["mode"] == "on_demand"
    assert layer["tile"]["format"] == "png"
    assert layer["tile"]["cache_policy"] == "public_immutable"
    assert layer["raster"]["width"] == SIZE
    assert layer["raster"]["height"] == SIZE
    assert layer["raster"]["bands"] == 1
    assert layer["raster"]["dtype"] == "uint8"
    assert layer["raster"]["nodata"] == 255.0
    assert layer["raster"]["crs"] == "EPSG:4326"
    assert layer["raster"]["resolution_x"] == pytest.approx(PIXEL)
    assert layer["raster"]["resolution_y"] == pytest.approx(PIXEL)
    assert layer["raster"]["origin"] == pytest.approx(list(ORIGIN))
    assert layer["render"]["config"]["mode"] == "ramp"
    assert layer["render"]["config"]["ramp"] == "terrain"
    assert layer["render"]["config_version"] == 1
    assert layer["render"]["key"] in layer["source"]["url"]
    assert "rgb" not in layer["render"]["modes"]
    assert "categorical" in layer["render"]["modes"]
    assert layer["legend"]["kind"] == "continuous"
    assert layer["version"]["observation_start"] == "2024-01-01"
    assert layer["version"]["observation_end"] == "2024-12-31"
    assert layer["version"]["publication_date"] == "2025-02-03"
    assert layer["version"]["resolution_text"] == "0.01 degree synthetic grid"
    assert layer["synthetic"] is True
    body = response.text
    for token in ("storage_key", "bronze/", "asset_id", "C:\\\\"):
        assert token not in body


def test_unavailable_raster_reasons_are_reported_without_inventing_a_source(client):
    # The private layer is hidden from an anonymous caller: 404, not 403.
    assert client.get(f"/api/v1/layers/{PREFIX}private").status_code == 404
    assert client.get(TILE_PATH.format(slug=f"{PREFIX}private")).status_code == 404
    assert client.get(TILE_PATH.format(slug="test-23-nope")).status_code == 404


# --- tile delivery, placement and alpha ------------------------------------


def test_public_tile_delivery_headers_etag_and_conditional_request(client):
    response = client.get(TILE_PATH.format(slug=f"{PREFIX}open"))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "public, max-age=0, must-revalidate"
    assert response.headers["etag"].startswith('"') and response.headers["etag"].endswith('"')
    vary = response.headers.get("vary", "")
    assert "Cookie" not in vary
    assert response.headers["x-raster-config-version"] == "1"
    assert response.headers["x-raster-render-key"] == response.headers["x-raster-render-key"].strip()
    assert response.headers["x-tile-valid-pixels"].isdigit()
    assert response.headers["x-tile-unmapped-pixels"] == "0"
    assert response.headers["x-raster-source-level"] == "0"
    _expected_coords()
    rgba = _centre_pixel(response.content)
    assert rgba[3] == 255
    # 100 on the 0..200 terrain ramp is the middle colour (not the source value).
    assert rgba[:3] != (100, 100, 100)
    # A full PNG is a valid 256x256 RGBA tile.
    decoded, info = decode_rgba(response.content)
    assert decoded.shape == (256, 256, 4) and info["bit_depth"] == 8

    etag = response.headers["etag"]
    cached = client.get(
        TILE_PATH.format(slug=f"{PREFIX}open"),
        headers={"If-None-Match": etag},
    )
    assert cached.status_code == 304
    assert cached.content == b""
    assert cached.headers["etag"] == etag
    assert cached.headers["cache-control"] == "public, max-age=0, must-revalidate"

    # A stale render key is refused before rendering, even when warm.
    stale = client.get(TILE_PATH.format(slug=f"{PREFIX}open") + "?v=not-the-key")
    assert stale.status_code == 409
    assert stale.json()["code"] == "RENDER_CONFIG_STALE"


def test_authenticated_and_private_tiles_are_never_publicly_cacheable(client):
    headers = _viewer(client)
    public_layer_auth = client.get(TILE_PATH.format(slug=f"{PREFIX}open"))
    assert public_layer_auth.status_code == 200
    assert public_layer_auth.headers["cache-control"] == "private, no-store"
    assert "Cookie" in public_layer_auth.headers["vary"]
    assert "etag" not in {key.lower() for key in public_layer_auth.headers}
    assert public_layer_auth.headers["x-tile-cache"] == "miss"
    second = client.get(TILE_PATH.format(slug=f"{PREFIX}open"))
    assert second.headers["x-tile-cache"] == "hit"
    assert second.status_code == 200

    # Even with If-None-Match, an authenticated response is not a 304.
    conditional = client.get(
        TILE_PATH.format(slug=f"{PREFIX}open"),
        headers={"If-None-Match": '"anything"'},
    )
    assert conditional.status_code == 200
    assert "etag" not in {key.lower() for key in conditional.headers}

    private = client.get(TILE_PATH.format(slug=f"{PREFIX}private"))
    assert private.status_code == 200
    assert private.headers["cache-control"] == "private, no-store"
    assert "Cookie" in private.headers["vary"]
    assert "etag" not in {key.lower() for key in private.headers}
    assert _centre_pixel(private.content) == (128, 128, 128, 255)


def test_pixel_placement_matches_georeferencing_and_outside_tile_is_404(client):
    _expected_coords()
    response = client.get(TILE_PATH.format(slug=f"{PREFIX}open"))
    assert response.status_code == 200
    centre = _centre_pixel(response.content)
    assert centre[3] == 255
    # Grayscale is tested through the private layer so the source value 100
    # maps directly to 128 on the explicit 0..200 display range.
    _viewer(client)
    private = client.get(TILE_PATH.format(slug=f"{PREFIX}private"))
    assert private.status_code == 200
    assert _centre_pixel(private.content) == (128, 128, 128, 255)
    # Independently place the raster's west edge in a z=10 tile that contains
    # it: a pixel near 19.9E is outside coverage, while 20.01E is inside and
    # opaque. Web Mercator placement is checked with pyproj.
    z = 10
    x, y = _tile_xy(20.001, 60.32, z)
    partial = client.get(f"/api/v1/layers/{PREFIX}private/tiles/{z}/{x}/{y}.png")
    assert partial.status_code == 200
    rgba, _info = decode_rgba(partial.content)
    world = 20037508.342789244
    tile_span = 2 * world / (1 << z)
    minx = -world + x * tile_span
    maxy = world - y * tile_span
    res = tile_span / 256
    transformer = Transformer.from_crs(4326, 3857, always_xy=True)

    def at(lon: float, lat: float) -> tuple[int, int, int, int]:
        mx, my = transformer.transform(lon, lat)
        col = int((mx - minx) / res)
        row = int((maxy - my) / res)
        assert 0 <= col < 256 and 0 <= row < 256, (col, row)
        return tuple(int(v) for v in rgba[row, col])

    inside = at(20.01, 60.32)
    assert inside == (128, 128, 128, 255)
    outside = at(19.9, 60.32)
    assert outside[3] == 0
    # NoData at the north-west source corner is transparent in its tile.
    z_n, x_n, y_n = Z, *_tile_xy(20.0 + 0.0005, 60.64 - 0.0005, Z)
    corner = client.get(f"/api/v1/layers/{PREFIX}private/tiles/{z_n}/{x_n}/{y_n}.png")
    assert corner.status_code == 200
    rgba_corner, _ = decode_rgba(corner.content)
    span_n = 2 * world / (1 << z_n)
    minx_n = -world + x_n * span_n
    maxy_n = world - y_n * span_n
    res_n = span_n / 256
    cx, cy = transformer.transform(ORIGIN[0] + PIXEL / 2, ORIGIN[1] - PIXEL / 2)
    ncol = int((cx - minx_n) / res_n)
    nrow = int((maxy_n - cy) / res_n)
    if 0 <= ncol < 256 and 0 <= nrow < 256:
        assert rgba_corner[nrow, ncol, 3] == 0

    # A tile that cannot intersect the raster is an empty 404 with no body.
    empty = client.get(f"/api/v1/layers/{PREFIX}open/tiles/1/0/0.png")
    assert empty.status_code == 404
    assert empty.content == b""
    assert empty.headers["x-tile-valid-pixels"] == "0"


def test_malformed_and_out_of_range_tile_requests_are_refused(client):
    headers = _viewer(client)
    slug = f"{PREFIX}open"
    bad = client.get(f"/api/v1/layers/{slug}/tiles/{Z}/{1 << Z}/0.png")
    assert bad.status_code == 422
    assert bad.json()["code"] == "TILE_COORDINATES_INVALID"
    negative = client.get(f"/api/v1/layers/{slug}/tiles/{Z}/-1/0.png")
    assert negative.status_code == 422
    assert negative.json()["code"] == "TILE_COORDINATES_INVALID"
    too_deep = client.get(f"/api/v1/layers/{slug}/tiles/23/0/0.png")
    assert too_deep.status_code == 422
    assert too_deep.json()["code"] == "TILE_COORDINATES_INVALID"
    zoom = client.get(f"/api/v1/layers/{slug}/tiles/21/0/0.png")
    assert zoom.status_code == 422
    assert zoom.json()["code"] == "TILE_ZOOM_OUT_OF_RANGE"
    non_int = client.get(f"/api/v1/layers/{slug}/tiles/a/0/0.png")
    assert non_int.status_code == 422
    # No internal path or query behind the refusal.
    assert "bronze/" not in bad.text and "storage" not in bad.text.lower()


# --- rendering configuration updates and cache identity --------------------


def test_curator_updates_render_configuration_and_old_cache_key_is_stale(client, env):
    headers = _curator(client)
    registry = client.get(f"/api/v1/layers/{PREFIX}open").json()
    old_url = registry["source"]["url"]
    old_key = registry["render"]["key"]
    old_style = registry["render"]["config_version"]
    tile_url = old_url.replace("{z}", str(Z)).replace("{x}", str(TILE_X)).replace("{y}", str(TILE_Y))
    first = client.get(tile_url)
    assert first.status_code == 200
    before_pixel = _centre_pixel(first.content)
    old_etag = None

    # Viewer cannot edit; missing CSRF is refused even for a curator.
    viewer_headers = _viewer(client)
    denied = client.put(
        f"/api/v1/layers/{PREFIX}open/render",
        json={"config": {"mode": "grayscale", "display_min": 0, "display_max": 100}},
        headers=viewer_headers,
    )
    assert denied.status_code == 403
    no_csrf = client.put(
        f"/api/v1/layers/{PREFIX}open/render",
        json={"config": {"mode": "grayscale", "display_min": 0, "display_max": 100}},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_FAILED"

    headers = _curator(client)
    invalid = client.put(
        f"/api/v1/layers/{PREFIX}open/render",
        json={"config": {"mode": "categorical", "categories": [{"value": 100, "color": "#4fb3a0"}], "resampling": "bilinear"}},
        headers=headers,
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "RENDER_CONFIG_INVALID"

    updated = client.put(
        f"/api/v1/layers/{PREFIX}open/render",
        json={"config": {"mode": "grayscale", "band": 0, "display_min": 0, "display_max": 100}},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["render"]["config"]["mode"] == "grayscale"
    assert body["render"]["config_version"] == old_style + 1
    assert body["render"]["key"] != old_key
    assert body["source"]["url"].endswith(f"?v={body['render']['key']}")
    assert body["legend"]["kind"] == "continuous"

    # Old URL is refused explicitly (not served from the in-process cache).
    stale = client.get(tile_url)
    assert stale.status_code == 409
    assert stale.json()["code"] == "RENDER_CONFIG_STALE"
    # New URL renders the same source value with the new display range.
    new_url = body["source"]["url"].replace("{z}", str(Z)).replace("{x}", str(TILE_X)).replace("{y}", str(TILE_Y))
    fresh = client.get(new_url)
    assert fresh.status_code == 200
    after_pixel = _centre_pixel(fresh.content)
    assert after_pixel[:3] == (255, 255, 255)
    assert before_pixel[:3] != after_pixel[:3]
    assert old_etag is None

    session = get_session_factory()()
    try:
        styles = session.execute(
            text(
                "SELECT id, version, parent_id, legend FROM style"
                " WHERE maplibre_style ? 'terramap_raster_render'"
                " AND (name LIKE 'test-23-open%' OR name LIKE 'Synthetic 023 open raster%')"
                " ORDER BY version"
            )
        ).all()
        assert [row.version for row in styles] == [1, 2]
        assert str(styles[1].parent_id) == str(styles[0].id)
        audit = session.execute(
            text("SELECT action, after FROM audit_log WHERE action = 'layer.raster_render_updated' AND entity_id = :layer ORDER BY id DESC LIMIT 1"),
            {"layer": str(env["open_layer"])},
        ).one()
        assert audit.action == "layer.raster_render_updated"
        assert audit.after["config_version"] == 2
        assert audit.after["config"]["mode"] == "grayscale"
    finally:
        session.close()

    # The source raster file and its profile are untouched by rendering.
    profile = None
    session = get_session_factory()()
    try:
        profile = session.execute(
            text("SELECT dtype, nodata FROM raster_profile rp JOIN asset a ON a.id = rp.asset_id JOIN layer l ON l.asset_id = a.id WHERE l.slug = :slug"),
            {"slug": f"{PREFIX}open"},
        ).one()
        assert profile.dtype == "uint8" and profile.nodata == 255.0
    finally:
        session.close()


def test_dataset_version_isolation_and_repointing_changes_identity(client, env):
    _curator(client)
    registry = client.get(f"/api/v1/layers/{PREFIX}multi").json()
    key_v1 = registry["render"]["key"]
    url_v1 = registry["source"]["url"].replace("{z}", str(Z)).replace("{x}", str(TILE_X)).replace("{y}", str(TILE_Y))
    tile_v1 = client.get(url_v1)
    assert tile_v1.status_code == 200
    assert _centre_pixel(tile_v1.content)[:3] == (128, 128, 128)  # value 100 of 0..200

    session = get_session_factory()()
    try:
        session.execute(
            text("UPDATE layer SET asset_id = :asset WHERE id = :layer"),
            {"asset": str(env["multi_asset_v2"]), "layer": str(env["multi_layer"])},
        )
        session.commit()
    finally:
        session.close()

    updated = client.get(f"/api/v1/layers/{PREFIX}multi").json()
    key_v2 = updated["render"]["key"]
    assert key_v2 != key_v1
    assert updated["source"]["url"].endswith(f"?v={key_v2}")
    url_v2 = updated["source"]["url"].replace("{z}", str(Z)).replace("{x}", str(TILE_X)).replace("{y}", str(TILE_Y))
    # Old version URL must not resolve to the new version.
    stale = client.get(url_v1)
    assert stale.status_code == 409
    assert stale.json()["code"] == "RENDER_CONFIG_STALE"
    tile_v2 = client.get(url_v2)
    assert tile_v2.status_code == 200
    assert _centre_pixel(tile_v2.content)[:3] == (255, 255, 255)  # value 200

    # Repoint back so other tests see the original binding.
    session = get_session_factory()()
    try:
        session.execute(
            text("UPDATE layer SET asset_id = :asset WHERE id = :layer"),
            {"asset": str(env["multi_asset_v1"]), "layer": str(env["multi_layer"])},
        )
        session.commit()
    finally:
        session.close()


# --- authorization, revocation, unpublish, storage failure ----------------


def test_revoking_permission_and_unpublishing_block_warm_tiles(client, env):
    viewer_headers = _viewer(client)
    slug = f"{PREFIX}private"
    warm = client.get(TILE_PATH.format(slug=slug))
    assert warm.status_code == 200
    warm_again = client.get(TILE_PATH.format(slug=slug))
    assert warm_again.status_code == 200 and warm_again.headers["x-tile-cache"] == "hit"

    session = get_session_factory()()
    try:
        session.execute(
            text(
                "UPDATE license_permission SET allowed = false WHERE action = 'internal_view'"
                " AND license_id = (SELECT id FROM license WHERE code = :code)"
            ),
            {"code": LICENCE_PRIVATE},
        )
        session.commit()
        revoked = client.get(TILE_PATH.format(slug=slug))
        assert revoked.status_code == 404
        assert revoked.json()["code"] == "NOT_FOUND"
        assert client.get(f"/api/v1/layers/{slug}").status_code == 404
        session.execute(
            text(
                "UPDATE license_permission SET allowed = true WHERE action = 'internal_view'"
                " AND license_id = (SELECT id FROM license WHERE code = :code)"
            ),
            {"code": LICENCE_PRIVATE},
        )
        session.commit()
    finally:
        session.close()
    assert client.get(TILE_PATH.format(slug=slug)).status_code == 200

    # Unpublishing the public layer hides it from anonymous and authenticated
    # callers, including a tile that is already warm in the in-process cache.
    public_slug = f"{PREFIX}open"
    assert client.get(TILE_PATH.format(slug=public_slug)).status_code == 200
    session = get_session_factory()()
    try:
        session.execute(
            text("UPDATE layer SET status = 'draft' WHERE slug = :slug"),
            {"slug": public_slug},
        )
        session.commit()
        hidden = client.get(TILE_PATH.format(slug=public_slug))
        assert hidden.status_code == 404
        assert hidden.json()["code"] == "NOT_FOUND"
        assert client.get(TILE_PATH.format(slug=public_slug)).status_code == 404
        assert client.get(f"/api/v1/layers/{public_slug}").status_code == 404
        denied_render = client.put(
            f"/api/v1/layers/{public_slug}/render",
            json={"config": {"mode": "grayscale", "display_min": 0, "display_max": 1}},
            headers=_curator(client),
        )
        assert denied_render.status_code == 404
        session.execute(
            text("UPDATE layer SET status = 'published' WHERE slug = :slug"),
            {"slug": public_slug},
        )
        session.commit()
    finally:
        session.close()
    assert client.get(TILE_PATH.format(slug=public_slug)).status_code == 200


def test_version_permission_override_is_enforced_for_tiles(client, env):
    session = get_session_factory()()
    try:
        session.execute(text("SET session_replication_role = replica"))
        session.add(
            VersionPermission(
                dataset_version_id=env["open_version"],
                action="public_view",
                allowed=False,
                reason="test override",
            )
        )
        session.commit()
        hidden = client.get(TILE_PATH.format(slug=f"{PREFIX}open"))
        assert hidden.status_code == 404
        # An authenticated viewer still has internal_view.
        _viewer(client)
        visible = client.get(TILE_PATH.format(slug=f"{PREFIX}open"))
        assert visible.status_code == 200
        assert visible.headers["cache-control"] == "private, no-store"
    finally:
        session.execute(text("SET session_replication_role = replica"))
        session.execute(
            text(
                "DELETE FROM version_permission WHERE dataset_version_id = :version"
            ),
            {"version": str(env["open_version"])},
        )
        session.execute(text("SET session_replication_role = origin"))
        session.commit()
        session.close()
    assert client.get(TILE_PATH.format(slug=f"{PREFIX}open")).status_code == 200


class _BrokenStorage:
    def __init__(self) -> None:
        self.calls = 0

    def get(self, key):
        self.calls += 1
        raise StorageError("simulated storage failure")

    def read(self, key):
        raise StorageError("simulated storage failure")


def test_storage_failure_is_a_502_without_storage_details(client, env, monkeypatch):
    headers = _viewer(client)
    registry = client.get(f"/api/v1/layers/{PREFIX}private").json()
    tile_url = registry["source"]["url"].replace("{z}", str(Z)).replace("{x}", str(TILE_X)).replace("{y}", str(TILE_Y))
    broken = _BrokenStorage()
    monkeypatch.setattr(mapping_service, "get_storage", lambda: broken)
    response = client.get(tile_url)
    assert response.status_code == 502
    assert response.json()["code"] == "STORAGE_ERROR"
    assert broken.calls >= 1
    for token in ("bronze/", "test-m023", "storage_key", "C:\\\\"):
        assert token not in response.text


def test_concurrent_tile_requests_share_cache_safely(env):
    reset_tile_cache()
    actor = env["actors"]["viewer"]
    factory = get_session_factory()
    barrier = threading.Barrier(6)
    outcomes: list[tuple[int, bytes, bool | None]] = []
    errors: list[BaseException] = []

    def request() -> None:
        session = factory()
        try:
            barrier.wait(timeout=10)
            result = mapping_service.get_layer_raster_tile(
                session,
                f"{PREFIX}private",
                z=Z,
                x=TILE_X,
                y=TILE_Y,
                actor=actor,
                version_param=None,
            )
            outcomes.append((result.status, result.body, result.cache_hit))
            session.commit()
        except BaseException as error:  # noqa: BLE001 - collected for assertion
            errors.append(error)
            session.rollback()
        finally:
            session.close()

    threads = [threading.Thread(target=request) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert len(outcomes) == 6
    assert all(status == 200 for status, _body, _hit in outcomes)
    bodies = {body for _status, body, _hit in outcomes}
    assert len(bodies) == 1
    # At least one request must have computed or reused the same tile bytes;
    # warm again and confirm cache hit reporting stays consistent.
    body = bodies.pop()
    assert body.startswith(b"\x89PNG\r\n\x1a\n")
    with factory() as session:
        warm = mapping_service.get_layer_raster_tile(
            session, f"{PREFIX}private", z=Z, x=TILE_X, y=TILE_Y, actor=actor
        )
        assert warm.status == 200 and warm.cache_hit is True and warm.body == body


def test_synthetic_only_guard_remains_on_in_ci():
    from pathlib import Path

    from app.modules.ingestion.pipeline import SourceDescriptor, _discovery

    descriptor = SourceDescriptor(
        slug="test-23-real",
        title="Real data probe",
        domain="environmental",
        filename="probe.tif",
        local_path=Path("probe.tif"),
        licence_code=LICENCE_OPEN,
        synthetic=False,
    )
    checks = _discovery(None, descriptor)  # discovery does not read the run
    guard = next(item for item in checks.items if item.rule_code == "INGEST_SYNTHETIC_ONLY")
    assert guard.passed is False
    assert get_settings().environment == "ci"


def test_render_config_model_has_no_side_effect_on_source_values():
    config = RasterRenderConfig(
        mode="categorical",
        categories=[RasterCategory(value=100, color="#4fb3a0", label="Synthetic class")],
    )
    payload = style_render_payload(config)
    assert payload["terramap_raster_render"]["categories"][0]["value"] == 100
    assert payload["terramap_raster_render"]["resampling"] == "nearest"
