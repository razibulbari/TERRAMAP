"""Exact windowed statistics, categorical histograms and sampled estimates."""

from __future__ import annotations

import io

import numpy as np
import pytest

from app.modules.ingestion.pixels import PixelAccessError, open_raster_bytes
from app.modules.ingestion.raster_ops import (
    categorical_histogram,
    sampled_statistics,
    windowed_statistics,
)
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter


def _reader(data: np.ndarray, *, nodata: float | None = None, strip_rows: int = 4):
    rows, cols = data.shape
    array = data[:, :, np.newaxis]
    spec = GeoTiffSpec(
        width=cols,
        height=rows,
        bands=1,
        dtype=str(data.dtype),
        srid=32646,
        origin=(500000.0, 2500000.0),
        pixel_size=(10.0, -10.0),
        nodata=nodata,
        strip_rows=min(strip_rows, rows),
    )
    buffer = io.BytesIO()
    writer = StreamingGeoTiffWriter(buffer, spec)
    for row in range(0, rows, strip_rows):
        writer.write_rows(array[row : row + strip_rows])
    writer.close()
    return open_raster_bytes(buffer.getvalue())


def test_windowed_statistics_are_exact_and_exclude_nodata_and_nan():
    rng = np.random.default_rng(7)
    data = rng.integers(0, 50, size=(23, 19), dtype="uint16")
    data[0, 0] = 65535
    data[10, 10] = 65535
    reader = _reader(data, nodata=65535)
    exact = windowed_statistics(reader, window_size=16, histogram=True, max_bins=64)
    assert exact["exact"] is True
    assert exact["method"] == "windowed_exact"
    assert exact["window_count"] == 4
    band = exact["bands"][0]
    valid = data[data != 65535].astype(np.float64)
    assert band["total"] == data.size
    assert band["valid"] == valid.size
    assert band["nodata"] == 2
    assert band["minimum"] == float(valid.min())
    assert band["maximum"] == float(valid.max())
    assert band["mean"] == pytest.approx(float(valid.mean()), abs=1e-12)
    assert band["stddev"] == pytest.approx(float(valid.std(ddof=0)), abs=1e-12)
    assert band["valid_percentage"] == pytest.approx(
        100.0 * valid.size / data.size, abs=1e-6
    )
    histogram = band["histogram"]
    assert histogram["exact"] is True
    total = sum(item["count"] for item in histogram["bins"])
    assert total == valid.size
    assert len(histogram["bins"]) == len(np.unique(valid))


def test_histogram_refuses_too_many_bins_instead_of_truncating():
    values = np.arange(20, dtype="uint8").reshape(4, 5)
    with pytest.raises(PixelAccessError) as caught:
        categorical_histogram(values, max_bins=5)
    assert caught.value.situation == "RASTER_HISTOGRAM_TOO_MANY_BINS"


def test_sampled_statistics_are_marked_estimated_and_close_to_exact():
    rng = np.random.default_rng(11)
    data = rng.integers(0, 100, size=(200, 50), dtype="uint16")
    data[0, 0] = 65535
    reader = _reader(data, nodata=65535, strip_rows=10)
    exact = windowed_statistics(reader, window_size=64)["bands"][0]
    sampled = sampled_statistics(reader, sample_step=10)
    assert sampled["exact"] is False
    assert sampled["estimated"] is True
    assert sampled["rows_sampled"] == 20
    band = sampled["bands"][0]
    assert band["mean"] == pytest.approx(exact["mean"], rel=0.05)
    assert band["valid_percentage_estimate"] == pytest.approx(
        exact["valid_percentage"], abs=0.1
    )


def test_float_nan_is_never_a_measurement():
    data = np.array([[1.0, np.nan, 3.0], [5.0, -9999.0, 7.0]], dtype="float32")
    reader = _reader(data, nodata=-9999.0)
    band = windowed_statistics(reader, window_size=16)["bands"][0]
    assert band["valid"] == 4
    assert band["nodata"] == 2
    assert band["mean"] == pytest.approx(4.0)
    assert band["minimum"] == 1.0 and band["maximum"] == 7.0
