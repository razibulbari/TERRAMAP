"""Raster rendering configuration, PNG, tile math and delivery (Mission 023)."""

from __future__ import annotations

import io
import math
from dataclasses import replace

import numpy as np
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.modules.processing.cog import CogSpec, write_cog
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter
from app.modules.rendering.binding import RasterBinding
from app.modules.rendering.config import (
    RAMPS,
    RenderConfigError,
    RenderKeyMaterial,
    RasterCategory,
    RasterRenderConfig,
    style_from_document,
    style_render_payload,
)
from app.modules.rendering.png import decode_rgba, encode_rgba
from app.modules.rendering.render import render_rgba
from app.modules.rendering.tiles import (
    TileCache,
    render_raster_tile,
    reset_tile_cache,
    source_transform_problem,
    tile_bounds_4326,
    tile_bounds_mercator,
    validate_coordinates,
)
from app.modules.storage.filesystem import FilesystemStorage

pytestmark = pytest.mark.unit


def _settings(tmp_path, **overrides) -> Settings:
    base = dict(
        _env_file=None,
        environment="ci",
        session_secret="test-session-secret-0123456789abcdef",
        storage_root=tmp_path / "storage",
        raster_tile_size=256,
        raster_tile_cache_mb=4,
        raster_tile_memory_budget_mb=4,
    )
    base.update(overrides)
    return Settings(**base)


def _tiff_bytes(
    data: np.ndarray,
    *,
    origin: tuple[float, float],
    pixel: float,
    srid: int,
    nodata: float | None,
) -> bytes:
    rows, cols, bands = data.shape
    spec = GeoTiffSpec(
        width=cols,
        height=rows,
        bands=bands,
        dtype=str(data.dtype),
        srid=srid,
        origin=origin,
        pixel_size=(pixel, -pixel),
        nodata=nodata,
        strip_rows=min(16, rows),
    )
    buffer = io.BytesIO()
    writer = StreamingGeoTiffWriter(buffer, spec)
    for start in range(0, rows, spec.strip_rows):
        writer.write_rows(data[start : start + spec.strip_rows])
    writer.close()
    return buffer.getvalue()


def _binding(
    storage: FilesystemStorage,
    payload: bytes,
    *,
    key: str,
    crs_srid: int,
    width: int,
    height: int,
    bands: int,
    dtype: str,
    origin: tuple[float, float],
    pixel_size: tuple[float, float],
    nodata: float | None,
    config: RasterRenderConfig,
    style_id: str = "style-1",
    style_version: int = 1,
    asset_sha256: str | None = None,
) -> RasterBinding:
    meta = storage.put(key, payload, content_type="image/tiff")
    return RasterBinding(
        layer_id="layer-1",
        layer_slug="raster",
        version_id="version-1",
        version_label="v0.1",
        asset_id="asset-1",
        asset_sha256=asset_sha256 or meta.sha256,
        asset_format="GEOTIFF",
        storage_key=key,
        asset_role="raw",
        crs_srid=crs_srid,
        width=width,
        height=height,
        bands=bands,
        dtype=dtype,
        nodata=nodata,
        origin=origin,
        pixel_size=pixel_size,
        style_id=style_id,
        style_version=style_version,
        config=config,
    )


# --- configuration ---------------------------------------------------------


def test_config_requires_explicit_range_for_continuous_and_validates_values():
    with pytest.raises(Exception):
        RasterRenderConfig(mode="grayscale", band=0)
    with pytest.raises(Exception):
        RasterRenderConfig(mode="grayscale", display_min=10, display_max=5)
    with pytest.raises(Exception):
        RasterRenderConfig(mode="ramp", ramp="not-a-ramp", display_min=0, display_max=1)
    with pytest.raises(Exception):
        RasterRenderConfig(mode="grayscale", bands=[0, 1, 2], display_min=0, display_max=1)
    config = RasterRenderConfig(mode="ramp", ramp="terrain", display_min=0, display_max=200)
    assert config.display_range("float32") == (0.0, 200.0)
    assert config.legend()["kind"] == "continuous"
    assert set(RAMPS) >= {"greys", "terrain"}


def test_categorical_config_refuses_interpolation_and_duplicates_and_bad_colors():
    with pytest.raises(Exception):
        RasterRenderConfig(mode="categorical", categories=[], resampling="nearest")
    with pytest.raises(Exception):
        RasterRenderConfig(
            mode="categorical",
            categories=[RasterCategory(value=1, color="#4fb3a0")],
            resampling="bilinear",
        )
    with pytest.raises(Exception):
        RasterRenderConfig(
            mode="categorical",
            categories=[
                RasterCategory(value=1, color="#4fb3a0"),
                RasterCategory(value=1, color="#6aa8d8"),
            ],
        )
    with pytest.raises(Exception):
        RasterCategory(value=1, color="green")
    config = RasterRenderConfig(
        mode="categorical",
        categories=[
            RasterCategory(value=1, color="#4fb3a0", label="Grass"),
            RasterCategory(value=2, color="#6aa8d8"),
        ],
    )
    assert config.categorical is True
    assert config.config_hash() == RasterRenderConfig.model_validate(
        config.model_dump(mode="json")
    ).config_hash()
    legend = config.legend()
    assert legend["entries"][0]["label"] == "Grass"
    # Categorical rendering has no display range; profile validation must not
    # require one, while an out-of-range band is still refused.
    config.validate_against(bands=1, dtype="uint8")
    with pytest.raises(RenderConfigError) as caught:
        RasterRenderConfig(
            mode="categorical",
            band=1,
            categories=[RasterCategory(value=1, color="#4fb3a0")],
        ).validate_against(bands=1, dtype="uint8")
    assert caught.value.code == "RENDER_CONFIG_BAND_NOT_FOUND"


def test_rgb_config_validation_and_uint8_default_range():
    with pytest.raises(Exception):
        RasterRenderConfig(mode="rgb", bands=[0, 1])
    with pytest.raises(Exception):
        RasterRenderConfig(mode="rgb", bands=[0, 1, 2], categories=[RasterCategory(value=1, color="#000000")])
    config = RasterRenderConfig(mode="rgb", bands=[2, 1, 0])
    assert config.display_range("uint8") == (0.0, 255.0)
    with pytest.raises(RenderConfigError):
        config.display_range("uint16")
    encoded = RasterRenderConfig(mode="rgb", bands=[0, 1, 2], display_min=0, display_max=4000)
    encoded.validate_against(bands=3, dtype="uint16")
    with pytest.raises(RenderConfigError) as caught:
        RasterRenderConfig(mode="rgb", bands=[0, 1, 4]).validate_against(bands=3, dtype="uint8")
    assert caught.value.code == "RENDER_CONFIG_BAND_NOT_FOUND"


def test_style_document_roundtrip_and_missing_config_errors():
    config = RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=10)
    payload = style_render_payload(config)

    class Style:
        maplibre_style = payload
        version = 3

    assert style_from_document(Style()).model_dump() == config.model_dump()
    with pytest.raises(RenderConfigError) as caught:
        style_from_document(None)
    assert caught.value.code == "RASTER_RENDER_CONFIG_MISSING"
    with pytest.raises(RenderConfigError) as caught:
        style_from_document({"version": 8, "layers": []})
    assert caught.value.code == "RASTER_RENDER_CONFIG_MISSING"
    with pytest.raises(RenderConfigError) as caught:
        style_from_document({"terramap_raster_render": {"mode": "bogus"}})
    assert caught.value.code == "RASTER_RENDER_CONFIG_INVALID"


def test_render_key_and_etag_change_with_every_identity_field():
    base = dict(
        layer_id="l",
        version_id="v1",
        asset_sha256="a" * 64,
        style_id="s1",
        style_version=1,
        config_hash="c1",
        tile_size=256,
    )
    material = RenderKeyMaterial(**base)
    assert material.render_key() == RenderKeyMaterial(**base).render_key()
    key = material.render_key()
    tile_key = material.tile_key(3, 4, 5)
    assert material.etag(3, 4, 5) == material.etag(3, 4, 5)
    for change in (
        {"version_id": "v2"},
        {"asset_sha256": "b" * 64},
        {"style_id": "s2"},
        {"style_version": 2},
        {"config_hash": "c2"},
        {"tile_size": 512},
    ):
        other = RenderKeyMaterial(**{**base, **change})
        assert other.render_key() != key
        assert other.tile_key(3, 4, 5) != tile_key


# --- PNG and pixel rendering ----------------------------------------------


def test_png_roundtrip_preserves_rgba_and_rejects_bad_shape():
    rng = np.random.default_rng(7)
    rgba = rng.integers(0, 256, size=(17, 13, 4), dtype=np.uint8)
    payload = encode_rgba(rgba)
    decoded, info = decode_rgba(payload)
    assert payload.startswith(b"\x89PNG\r\n\x1a\n")
    assert info == {"width": 13, "height": 17, "bit_depth": 8, "colour_type": 6}
    assert np.array_equal(decoded, rgba)
    with pytest.raises(ValueError):
        encode_rgba(np.zeros((2, 2, 3), dtype=np.uint8))
    with pytest.raises(ValueError):
        encode_rgba(np.zeros((2, 2, 4), dtype=np.uint16))


def test_grayscale_ramp_categorical_and_rgb_rendering():
    values = np.array([[[0], [100], [200], [255]]], dtype="uint8")
    valid = np.array([[[True], [True], [True], [False]]])
    grey = render_rgba(
        values,
        valid,
        RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=200),
        dtype="uint8",
    )
    assert grey.rgba[0, 0, 0] == 0 and grey.rgba[0, 1, 0] == 128 and grey.rgba[0, 2, 0] == 255
    assert grey.rgba[0, 2, 3] == 255
    assert grey.rgba[0, 3, 3] == 0
    assert grey.valid_pixels == 3 and grey.transparent_pixels == 1

    ramp = render_rgba(
        values,
        valid,
        RasterRenderConfig(mode="ramp", ramp="terrain", display_min=0, display_max=200),
        dtype="uint8",
    )
    assert tuple(ramp.rgba[0, 0, :3]) == (0, 97, 71)
    assert tuple(ramp.rgba[0, 2, :3]) == (255, 255, 255)

    cat_values = np.array([[[1], [2], [9], [255]]], dtype="uint8")
    cat_valid = np.array([[[True], [True], [True], [False]]])
    categorical = render_rgba(
        cat_values,
        cat_valid,
        RasterRenderConfig(
            mode="categorical",
            categories=[
                RasterCategory(value=1, color="#4fb3a0"),
                RasterCategory(value=2, color="#6aa8d8"),
            ],
        ),
        dtype="uint8",
    )
    assert tuple(categorical.rgba[0, 0]) == (79, 179, 160, 255)
    assert tuple(categorical.rgba[0, 1]) == (106, 168, 216, 255)
    # An unmapped valid value is transparent, never given an invented colour.
    assert categorical.rgba[0, 2, 3] == 0
    assert categorical.unmapped_pixels == 1

    rgb_values = np.array([[[10, 20, 30], [255, 20, 30]]], dtype="uint8")
    rgb_valid = np.array([[[True, True, True], [False, True, True]]])
    rgb = render_rgba(
        rgb_values, rgb_valid, RasterRenderConfig(mode="rgb", bands=[0, 1, 2]), dtype="uint8"
    )
    assert tuple(rgb.rgba[0, 0, :3]) == (10, 20, 30)
    assert rgb.rgba[0, 0, 3] == 255
    assert rgb.rgba[0, 1, 3] == 0
    assert rgb.valid_pixels == 1


# --- tile geometry, cache and limits --------------------------------------


def test_tile_coordinates_and_bounds_validation():
    validate_coordinates(0, 0, 0)
    validate_coordinates(4, 15, 15)
    for args in ((0, 1, 0), (0, 0, 1), (2, -1, 0), (23, 0, 0), (0, True, 0)):
        with pytest.raises(AppError) as caught:
            validate_coordinates(*args)
        assert caught.value.code == "TILE_COORDINATES_INVALID"
    minx, miny, maxx, maxy = tile_bounds_mercator(0, 0, 0)
    world = 20037508.342789244
    assert math.isclose(minx, -world) and math.isclose(maxy, world)
    assert math.isclose(maxx, world) and math.isclose(miny, -world)
    lon0, lat0, lon1, lat1 = tile_bounds_4326(1, 1, 0)
    assert math.isclose(lon0, 0.0) and math.isclose(lon1, 180.0)
    assert math.isclose(lat0, 0.0) and lat1 > 1.0


def test_tile_cache_is_bounded_and_reports_hits():
    cache = TileCache(max_bytes=10)
    cache.put("a", b"12345")
    cache.put("b", b"67890")
    assert cache.get("a") == b"12345"
    cache.put("c", b"abcde")
    assert cache.get("b") is None  # least recently used evicted
    assert cache.get("a") == b"12345"
    assert cache.get("c") == b"abcde"
    stats = cache.stats()
    assert stats["bytes"] <= 10 and stats["entries"] == 2
    assert stats["evictions"] == 1 and stats["hits"] >= 2 and stats["misses"] == 1
    cache.put("huge", b"x" * 11)
    assert cache.get("huge") is None
    assert cache.stats()["rejected"] == 1
    empty = TileCache(max_bytes=0)
    empty.put("a", b"1")
    assert empty.get("a") is None
    empty.clear()


def test_render_raster_tile_geographic_placement_nodata_and_cache(tmp_path):
    reset_tile_cache()
    settings = _settings(tmp_path)
    storage = FilesystemStorage(tmp_path / "storage")
    data = np.full((64, 64, 1), 100, dtype="uint8")
    data[0, 0, 0] = 255  # NoData at the top-left corner
    payload = _tiff_bytes(data, origin=(20.0, 60.64), pixel=0.01, srid=4326, nodata=255.0)
    binding = _binding(
        storage,
        payload,
        key="bronze/test/geo.tif",
        crs_srid=4326,
        width=64,
        height=64,
        bands=1,
        dtype="uint8",
        origin=(20.0, 60.64),
        pixel_size=(0.01, -0.01),
        nodata=255.0,
        config=RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=200),
    )
    cache = TileCache(1024 * 1024)
    # z=1 tile 1/0 covers lon 0..180, lat 0..85; the raster at 60N is inside.
    result = render_raster_tile(
        storage, binding, z=1, x=1, y=0, settings=settings, cache=cache
    )
    assert result is not None
    assert result.width == 256 and result.height == 256
    assert result.source_crs == "EPSG:4326" and result.target_crs == "EPSG:3857"
    rgba, _info = decode_rgba(result.body)
    assert rgba.shape == (256, 256, 4)
    assert int((rgba[:, :, 3] == 255).sum()) > 0  # data present
    assert int((rgba[:, :, 3] == 0).sum()) > 0  # outside extent transparent
    # Pixel alignment: the raster centre (lon 20.32, lat 60.32) maps to the
    # expected output pixel and is drawn with the stretched value 128.
    from app.modules.rendering.tiles import tile_bounds_mercator

    minx, miny, maxx, maxy = tile_bounds_mercator(1, 1, 0)
    res = (maxx - minx) / 256
    from pyproj import Transformer

    mx, my = Transformer.from_crs(4326, 3857, always_xy=True).transform(20.32, 60.32)
    col = int((mx - minx) / res)
    row = int((maxy - my) / res)
    assert tuple(rgba[row, col, :3]) == (128, 128, 128)
    assert rgba[row, col, 3] == 255
    # A second identical request is served from the cache and reads no bytes.
    again = render_raster_tile(
        storage, binding, z=1, x=1, y=0, settings=settings, cache=cache
    )
    assert again is not None and again.cache_hit is True and again.body == result.body
    assert again.bytes_read == 0
    # A tile far from the raster returns no tile (404 in the API).
    outside = render_raster_tile(
        storage, binding, z=2, x=0, y=0, settings=settings, cache=cache
    )
    assert outside is None


def test_projected_crs_tile_renders_to_web_mercator_and_refuses_bad_crs(tmp_path):
    settings = _settings(tmp_path)
    storage = FilesystemStorage(tmp_path / "storage")
    data = np.arange(32 * 32, dtype="uint16").reshape(32, 32, 1) % 5 + 1
    payload = _tiff_bytes(data, origin=(500000.0, 6650000.0), pixel=30.0, srid=32634, nodata=0.0)
    config = RasterRenderConfig(mode="categorical", categories=[RasterCategory(value=v, color="#4fb3a0") for v in range(1, 6)])
    binding = _binding(
        storage,
        payload,
        key="bronze/test/utm.tif",
        crs_srid=32634,
        width=32,
        height=32,
        bands=1,
        dtype="uint16",
        origin=(500000.0, 6650000.0),
        pixel_size=(30.0, -30.0),
        nodata=0.0,
        config=config,
    )
    assert source_transform_problem(binding) is None
    # Find the tile at z=13 containing the raster centre.
    from pyproj import Transformer

    lon, lat = Transformer.from_crs(32634, 4326, always_xy=True).transform(
        500000.0 + 16 * 30, 6650000.0 - 16 * 30
    )
    n = 1 << 13
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    result = render_raster_tile(storage, binding, z=13, x=x, y=y, settings=settings, cache=TileCache(1024 * 1024))
    assert result is not None
    assert result.source_crs == "EPSG:32634" and result.target_crs == "EPSG:3857"
    assert result.valid_pixels > 0
    assert result.unmapped_pixels == 0

    vertical_binding = RasterBinding(
        layer_id="l", layer_slug="r", version_id="v", version_label="v",
        asset_id="a", asset_sha256="x", asset_format="GEOTIFF", storage_key="bronze/x/y.tif",
        asset_role="raw", crs_srid=5773, width=1, height=1, bands=1, dtype="uint8",
        nodata=None, origin=(0.0, 1.0), pixel_size=(1.0, -1.0), style_id="s", style_version=1,
        config=RasterRenderConfig(mode="grayscale", display_min=0, display_max=1),
    )
    assert source_transform_problem(vertical_binding) == "REPROJECTION_VERTICAL_NOT_SUPPORTED"
    missing_crs = replace(vertical_binding, crs_srid=999999)
    assert source_transform_problem(missing_crs) == "CRS_UNKNOWN"


def test_profile_mismatch_missing_object_and_coordinate_errors_do_not_leak_paths(tmp_path):
    settings = _settings(tmp_path)
    storage = FilesystemStorage(tmp_path / "storage")
    data = np.zeros((8, 8, 1), dtype="uint8")
    payload = _tiff_bytes(data, origin=(0.0, 8.0), pixel=1.0, srid=4326, nodata=None)
    config = RasterRenderConfig(mode="grayscale", display_min=0, display_max=1)
    binding = _binding(
        storage,
        payload,
        key="bronze/test/mismatch.tif",
        crs_srid=4326,
        width=9,
        height=8,
        bands=1,
        dtype="uint8",
        origin=(0.0, 8.0),
        pixel_size=(1.0, -1.0),
        nodata=None,
        config=config,
    )
    with pytest.raises(AppError) as caught:
        render_raster_tile(storage, binding, z=0, x=0, y=0, settings=settings)
    assert caught.value.code == "RASTER_PROFILE_MISMATCH"
    with pytest.raises(AppError) as caught:
        render_raster_tile(storage, binding, z=0, x=2, y=0, settings=settings)
    assert caught.value.code == "TILE_COORDINATES_INVALID"
    missing = replace(binding, width=8, storage_key="bronze/test/secret-name.tif")
    with pytest.raises(AppError) as caught:
        render_raster_tile(storage, missing, z=0, x=0, y=0, settings=settings)
    assert caught.value.code == "STORAGE_ERROR"
    assert "secret-name" not in caught.value.message
    assert "bronze/" not in caught.value.message


def test_overview_selection_and_source_memory_limit(tmp_path):
    settings = _settings(tmp_path, raster_tile_memory_budget_mb=4)
    storage = FilesystemStorage(tmp_path / "storage")
    data = np.arange(256 * 256, dtype="uint8").reshape(256, 256, 1) % 250
    cog = write_cog(
        data,
        CogSpec(
            width=256,
            height=256,
            bands=1,
            dtype="uint8",
            srid=4326,
            origin=(20.0, 60.64),
            pixel_size=(0.01, -0.01),
            nodata=255.0,
            tile_size=128,
            overview_method="nearest",
            continuous=False,
        ),
    )
    small = _binding(
        storage,
        cog,
        key="bronze/test/small-cog.tif",
        crs_srid=4326,
        width=256,
        height=256,
        bands=1,
        dtype="uint8",
        origin=(20.0, 60.64),
        pixel_size=(0.01, -0.01),
        nodata=255.0,
        config=RasterRenderConfig(mode="grayscale", display_min=0, display_max=250),
    )
    result = render_raster_tile(
        storage, small, z=1, x=1, y=0, settings=settings, cache=TileCache(1024 * 1024)
    )
    assert result is not None and result.overview_count >= 1

    # A large raster without overviews that exceeds the source memory budget is
    # refused with a named limit instead of allocating an unbounded array.
    big_data = np.zeros((512, 512, 3), dtype="float64")
    big_payload = _tiff_bytes(big_data, origin=(20.0, 60.64), pixel=0.001, srid=4326, nodata=-9999.0)
    big = _binding(
        storage,
        big_payload,
        key="bronze/test/big-no-overview.tif",
        crs_srid=4326,
        width=512,
        height=512,
        bands=3,
        dtype="float64",
        origin=(20.0, 60.64),
        pixel_size=(0.001, -0.001),
        nodata=-9999.0,
        config=RasterRenderConfig(mode="ramp", ramp="greys", display_min=0, display_max=1),
    )
    with pytest.raises(AppError) as caught:
        render_raster_tile(
            storage, big, z=1, x=1, y=0, settings=settings, cache=TileCache(1024 * 1024)
        )
    assert caught.value.code == "RASTER_TILE_SOURCE_LIMIT"
