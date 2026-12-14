"""The streaming GeoTIFF writer, read back with TERRAMAP's own reader."""

from __future__ import annotations

import io

import numpy as np
import pytest

from app.modules.ingestion.pixels import open_raster_bytes
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter, WriterError


def _roundtrip(spec: GeoTiffSpec, blocks: list[np.ndarray]) -> bytes:
    buffer = io.BytesIO()
    writer = StreamingGeoTiffWriter(buffer, spec)
    for block in blocks:
        writer.write_rows(block)
    writer.close()
    return buffer.getvalue()


def _spec(**overrides) -> GeoTiffSpec:
    base = dict(
        width=23,
        height=10,
        bands=1,
        dtype="uint8",
        srid=32646,
        origin=(500000.0, 2500000.0),
        pixel_size=(30.0, -30.0),
        nodata=255.0,
        strip_rows=4,
    )
    base.update(overrides)
    return GeoTiffSpec(**base)


def test_multiband_uint16_round_trips_exactly():
    rng = np.random.default_rng(913)
    data = rng.integers(0, 65535, size=(10, 23, 2), dtype="uint16")
    data[0, 0, 1] = 65535
    spec = _spec(bands=2, dtype="uint16", nodata=65535.0)
    payload = _roundtrip(spec, [data[0:4], data[4:8], data[8:10]])
    reader = open_raster_bytes(payload)
    assert (reader.width, reader.height, reader.bands) == (23, 10, 2)
    assert str(reader.dtype) == "uint16"
    assert reader.nodata == 65535.0
    block = reader.read_window(0, 0, 23, 10)
    assert np.array_equal(block.data, data)


def test_float32_round_trips_including_nan_and_nodata():
    data = np.linspace(-5.5, 12.25, num=9 * 7, dtype="float32").reshape(9, 7, 1)
    data[0, 0, 0] = -9999.0
    data[1, 1, 0] = np.nan
    spec = _spec(width=7, height=9, dtype="float32", nodata=-9999.0, strip_rows=3)
    payload = _roundtrip(spec, [data[0:3], data[3:6], data[6:9]])
    reader = open_raster_bytes(payload)
    assert str(reader.dtype) == "float32"
    block = reader.read_window(0, 0, 7, 9)
    assert np.array_equal(np.nan_to_num(block.data), np.nan_to_num(data))


def test_int16_and_uint8_round_trip():
    for dtype, sample in (("int16", -1234), ("uint8", 200)):
        data = np.full((5, 6, 1), sample, dtype=dtype)
        payload = _roundtrip(_spec(width=6, height=5, dtype=dtype, strip_rows=2), [data[0:2], data[2:4], data[4:5]])
        reader = open_raster_bytes(payload)
        assert np.array_equal(reader.read_window(0, 0, 6, 5).data, data)


def test_writer_refuses_an_unsupported_dtype():
    with pytest.raises(WriterError):
        _spec(dtype="complex64")


def test_writer_refuses_an_empty_or_oversized_shape():
    with pytest.raises(WriterError):
        _spec(width=0)
    with pytest.raises(WriterError):
        _spec(bands=5)


def test_writer_refuses_to_write_past_the_bottom():
    buffer = io.BytesIO()
    writer = StreamingGeoTiffWriter(buffer, _spec(height=4, strip_rows=4))
    with pytest.raises(WriterError):
        writer.write_rows(np.zeros((5, 23, 1), dtype="uint8"))


def test_close_refuses_an_incomplete_image():
    buffer = io.BytesIO()
    writer = StreamingGeoTiffWriter(buffer, _spec(height=8, strip_rows=4))
    writer.write_rows(np.zeros((4, 23, 1), dtype="uint8"))
    with pytest.raises(WriterError):
        writer.close()


def test_written_file_is_readable_by_gdal_if_available():
    rasterio = pytest.importorskip("rasterio")
    from rasterio.io import MemoryFile

    data = np.arange(12 * 9, dtype="uint16").reshape(9, 12, 1) * 3
    spec = _spec(width=12, height=9, dtype="uint16", bands=1, nodata=65000.0, strip_rows=4)
    payload = _roundtrip(spec, [data[0:4], data[4:8], data[8:9]])
    with MemoryFile(payload) as memory:
        with memory.open() as dataset:
            assert dataset.crs.to_epsg() == 32646
            assert dataset.transform.a == 30.0
            assert dataset.transform.e == -30.0
            assert dataset.transform.c == 500000.0
            assert dataset.transform.f == 2500000.0
            assert dataset.nodata == 65000.0
            assert np.array_equal(dataset.read(1), data[:, :, 0])
