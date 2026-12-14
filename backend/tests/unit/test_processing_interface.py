"""The processing input: stream access, inspection and refusal rules."""

from __future__ import annotations

import io
import tempfile
import uuid
from pathlib import Path

import numpy as np
import pytest

from app.modules.ingestion.pixels import (
    MemorySource,
    PixelAccessError,
    StreamSource,
    open_raster_bytes,
    open_raster_stream,
)
from app.modules.processing.interface import open_processing_input
from app.modules.processing.operations import ProcessingError
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter
from app.modules.storage.filesystem import FilesystemStorage


def _write(path: Path, *, dtype: str = "uint16", bands: int = 2) -> np.ndarray:
    rng = np.random.default_rng(77)
    data = rng.integers(0, 200, size=(20, 30, bands)).astype(dtype)
    spec = GeoTiffSpec(
        width=30,
        height=20,
        bands=bands,
        dtype=dtype,
        srid=32646,
        origin=(500000.0, 2500000.0),
        pixel_size=(30.0, -30.0),
        nodata=None,
        strip_rows=8,
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for row in range(0, 20, 8):
            writer.write_rows(data[row : row + 8])
        writer.close()
    return data


def test_stream_source_reads_the_same_window_as_a_file_source():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "raster.tif"
        data = _write(path)
        memory_reader = open_raster_bytes(path.read_bytes())
        assert isinstance(memory_reader.source, MemorySource)
        with path.open("rb") as handle:
            stream_reader = open_raster_stream(handle)
            from_memory = memory_reader.read_window(0, 0, 30, 20)
            from_stream = stream_reader.read_window(0, 0, 30, 20)
            assert np.array_equal(from_stream.data, from_memory.data)
            assert np.array_equal(from_stream.data, data)
            assert isinstance(stream_reader.source, StreamSource)
            assert stream_reader.source.size == path.stat().st_size
            assert stream_reader.source.bytes_read <= path.stat().st_size
        with path.open("rb") as handle:
            small = open_raster_stream(handle)
            window = small.read_window(0, 0, 5, 3)
            assert window.data.shape == (3, 5, 2)
            # A small window touches only the strips it overlaps, not the file.
            assert small.source.bytes_read < path.stat().st_size


def test_stream_source_refuses_a_truncated_read():
    source = StreamSource(io.BytesIO(b"0123456789"))
    with pytest.raises(PixelAccessError) as raised:
        source.read(5, 10)
    assert raised.value.errors[0]["situation"] == "RASTER_TRUNCATED"


def _storage_with_raster(tmp_path: Path, key: str, data: bytes) -> FilesystemStorage:
    storage = FilesystemStorage(tmp_path)
    storage.put(key, data)
    return storage


def test_open_processing_input_exposes_metadata_without_paths(tmp_path):
    key = f"bronze/{uuid.uuid4()}/input.tif"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "raster.tif"
        _write(path)
        storage = _storage_with_raster(tmp_path, key, path.read_bytes())
        inp = open_processing_input(
            storage,
            asset_id="asset-1",
            storage_key=key,
            crs_srid=32646,
            transform={"origin": [500000.0, 2500000.0], "pixel_size": [30.0, -30.0]},
            nodata=None,
        )
        try:
            described = inp.describe()
            assert described["crs"] == "EPSG:32646"
            assert (described["width"], described["height"], described["bands"]) == (30, 20, 2)
            assert described["dtype"] == "uint16"
            assert described["overviews"] == []
            assert str(tmp_path) not in repr(described)
            header_bytes = inp.bytes_read
            block = inp.read(0, 0, 10, 5)
            assert block.data.shape == (5, 10, 2)
            assert inp.bytes_read > header_bytes
        finally:
            inp.close()


def test_open_processing_input_refuses_an_unsupported_dtype(tmp_path):
    key = f"bronze/{uuid.uuid4()}/input.tif"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "raster.tif"
        _write(path, dtype="int8", bands=1)
        storage = _storage_with_raster(tmp_path, key, path.read_bytes())
        with pytest.raises(ProcessingError) as raised:
            open_processing_input(
                storage,
                asset_id="asset-1",
                storage_key=key,
                crs_srid=32646,
                transform={"origin": [0.0, 0.0], "pixel_size": [1.0, -1.0]},
                nodata=None,
            )
        assert raised.value.code == "RASTER_DTYPE_UNSUPPORTED"


def test_a_missing_level_is_refused(tmp_path):
    key = f"bronze/{uuid.uuid4()}/input.tif"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "raster.tif"
        _write(path)
        storage = _storage_with_raster(tmp_path, key, path.read_bytes())
        inp = open_processing_input(
            storage,
            asset_id="asset-1",
            storage_key=key,
            crs_srid=32646,
            transform={"origin": [0.0, 0.0], "pixel_size": [1.0, -1.0]},
            nodata=None,
        )
        try:
            with pytest.raises(ProcessingError) as raised:
                inp.level_size(2)
            assert raised.value.code == "PROCESSING_LEVEL_NOT_FOUND"
        finally:
            inp.close()
