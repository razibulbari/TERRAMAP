"""Cloud Optimized GeoTIFF writer and overview validation (Mission 022)."""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from app.modules.ingestion.pixels import open_raster_bytes
from app.modules.ingestion.raster import inspect_geotiff
from app.modules.processing.cog import CogError, CogSpec, cog_summary, write_cog

pytestmark = pytest.mark.unit


def _spec(**overrides) -> CogSpec:
    base = dict(
        width=32,
        height=24,
        bands=1,
        dtype="uint8",
        srid=32646,
        origin=(500000.0, 2500000.0),
        pixel_size=(10.0, -10.0),
        nodata=255,
        tile_size=16,
        overview_method="nearest",
        continuous=False,
    )
    base.update(overrides)
    return CogSpec(**base)


def test_cog_structure_indicators_and_exact_main_level():
    rng = np.random.default_rng(42)
    data = rng.integers(1, 5, size=(24, 32), dtype="uint8")
    data[0, 0] = 255
    spec = _spec()
    payload = write_cog(data[:, :, np.newaxis], spec)
    inspection = inspect_geotiff(payload)
    assert inspection.tiled is True
    assert inspection.compression in ("DEFLATE", "DEFLATE_ADOBE")
    assert inspection.overview_count >= 1
    assert inspection.header_before_data is True
    assert inspection.max_metadata_offset <= inspection.first_data_offset
    assert inspection.crs_srid == 32646
    assert inspection.nodata == "255.0"
    assert inspection.pixel_size == (10.0, 10.0)
    assert inspection.origin is not None
    assert inspection.width == 32 and inspection.height == 24
    reader = open_raster_bytes(payload)
    block = reader.read_window(0, 0, 32, 24)
    assert np.array_equal(block.data[:, :, 0], data)
    # Overview levels exist and have the expected halving sequence.
    assert len(reader.levels) == 1 + len(_spec_levels(32, 24))
    assert (reader.levels[1].width, reader.levels[1].height) == (16, 12)


def _spec_levels(width: int, height: int):
    import math

    out = []
    while max(width, height) > 1:
        width = max(1, math.ceil(width / 2))
        height = max(1, math.ceil(height / 2))
        out.append((width, height))
    return out


def test_overview_nearest_preserves_exact_categories():
    # 4x4 with four classes in 2x2 blocks.
    data = np.array(
        [[1, 1, 2, 2], [1, 1, 2, 2], [3, 3, 4, 4], [3, 3, 4, 4]], dtype="uint8"
    )
    spec = _spec(
        width=4, height=4, dtype="uint8", tile_size=16, nodata=255,
        overview_method="nearest",
    )
    payload = write_cog(data[:, :, np.newaxis], spec)
    reader = open_raster_bytes(payload)
    overview = reader.read_level(1)
    assert np.array_equal(overview.data[:, :, 0], np.array([[1, 2], [3, 4]], dtype="uint8"))
    assert set(np.unique(overview.data)).issubset({1, 2, 3, 4})


def test_overview_mode_uses_most_frequent_value_and_preserves_categories():
    data = np.array(
        [[5, 5, 7, 7], [5, 6, 7, 7], [8, 8, 9, 9], [8, 8, 9, 10]], dtype="uint8"
    )
    spec = _spec(
        width=4, height=4, dtype="uint8", tile_size=16, nodata=255,
        overview_method="mode",
    )
    payload = write_cog(data[:, :, np.newaxis], spec)
    reader = open_raster_bytes(payload)
    overview = reader.read_level(1)
    assert np.array_equal(overview.data[:, :, 0], np.array([[5, 7], [8, 9]], dtype="uint8"))


def test_overview_average_requires_continuous_float_and_is_exact_mean():
    data = np.array([[2.0, 4.0], [6.0, 8.0]], dtype="float32")
    with pytest.raises(CogError):
        _spec(width=2, height=2, dtype="float32", tile_size=16, nodata=-9999.0,
              overview_method="average", continuous=False)
    with pytest.raises(CogError):
        _spec(width=2, height=2, dtype="uint8", tile_size=16, nodata=255,
              overview_method="average", continuous=True)
    spec = _spec(
        width=2, height=2, dtype="float32", tile_size=16, nodata=-9999.0,
        overview_method="average", continuous=True,
    )
    payload = write_cog(data[:, :, np.newaxis], spec)
    reader = open_raster_bytes(payload)
    overview = reader.read_level(1)
    assert np.isclose(float(overview.data[0, 0, 0]), 5.0)


def test_cog_rejects_memory_limit_bad_shape_and_bad_method():
    with pytest.raises(CogError):
        _spec(width=1000, height=1000, bands=4, dtype="float64", max_bytes=1024)
    with pytest.raises(CogError):
        _spec(tile_size=20)
    data = np.zeros((4, 4, 1), dtype="uint8")
    with pytest.raises(CogError):
        write_cog(data, _spec(width=8, height=4))
    with pytest.raises(CogError):
        _spec(overview_method="cubic")


def test_geographic_cog_roundtrip_and_independent_tifffile_read():
    tifffile = pytest.importorskip("tifffile")
    import io

    data = np.arange(35, dtype="uint16").reshape(5, 7)[::-1, :, np.newaxis]
    spec = _spec(
        width=7, height=5, dtype="uint16", srid=4326,
        origin=(88.5, 23.5), pixel_size=(0.1, -0.1), nodata=65535, tile_size=16,
    )
    payload = write_cog(data, spec)
    inspection = inspect_geotiff(payload)
    assert inspection.crs_srid == 4326
    assert inspection.model_type == 2
    with tifffile.TiffFile(io.BytesIO(payload)) as tif:
        page = tif.pages[0]
        page_data = page.asarray()
        assert page_data.shape == (5, 7)
        assert page_data.dtype == np.dtype("<u2")
        assert np.array_equal(page_data[:, :, np.newaxis], data)
        assert len(tif.pages) == 1 + len(_spec_levels(7, 5))
        # Independent tag reading: compression is DEFLATE, tiled, nodata tag.
        assert int(page.tags[259].value) == 8
        assert page.tags[322].value == 16
        assert page.tags[42113].value.strip() == "65535.0"
    summary = cog_summary(payload, spec)
    assert summary["sha256"] == hashlib.sha256(payload).hexdigest()
    assert summary["overview_levels"][0] == (4, 3)


def test_gdal_cross_check_if_rasterio_available():
    rasterio = pytest.importorskip("rasterio")
    from rasterio.io import MemoryFile

    data = np.arange(64, dtype="uint16").reshape(8, 8)[::-1, :, np.newaxis]
    spec = _spec(
        width=8, height=8, dtype="uint16", srid=32646,
        nodata=65535, tile_size=16,
    )
    payload = write_cog(data, spec)
    with MemoryFile(payload) as memory:
        with memory.open() as dataset:
            assert dataset.crs.to_epsg() == 32646
            assert dataset.is_tiled
            assert dataset.compression.name == "DEFLATE"
            assert dataset.nodata == 65535.0
            assert np.array_equal(dataset.read(1)[:, :, np.newaxis], data)
            assert len(dataset.overviews(1)) >= 1
