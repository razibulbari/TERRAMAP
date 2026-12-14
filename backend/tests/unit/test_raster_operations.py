"""Statistics and masking on decoded windows."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from app.modules.ingestion.pixels import open_raster
from app.modules.ingestion.raster_ops import (
    MaskRule,
    band_statistics,
    block_statistics,
    mask_statistics,
    view_of,
)

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "external"
GENERATED = FIXTURES / "generated"
requires_generated = pytest.mark.skipif(
    not (GENERATED / "gdal_lzw_predictor.tif").exists(),
    reason="generated fixtures are not present",
)


def test_statistics_of_known_values():
    values = np.arange(1, 11, dtype="uint8").reshape(2, 5)
    stats = band_statistics(values)
    assert stats.total == 10
    assert stats.valid_count == 10
    assert stats.minimum == 1.0
    assert stats.maximum == 10.0
    assert stats.mean == 5.5
    assert math.isclose(stats.stddev, float(np.std(np.arange(1, 11, dtype="float64"))))
    assert stats.sum == 55.0


def test_nodata_is_excluded_from_every_field():
    values = np.array([[1, 2, 0], [4, 0, 6]], dtype="uint8")
    stats = band_statistics(values, nodata=0.0)
    assert stats.nodata_count == 2
    assert stats.valid_count == 4
    assert stats.minimum == 1.0
    assert stats.maximum == 6.0
    assert stats.mean == 3.25
    assert math.isclose(stats.sum, 13.0)


def test_nodata_can_be_kept_when_asked():
    values = np.array([[1, 2, 0]], dtype="uint8")
    kept = band_statistics(values, nodata=0.0, ignore_nodata=False)
    assert kept.valid_count == 3
    assert kept.nodata_count == 0
    assert kept.minimum == 0.0


def test_a_window_of_only_nodata_has_no_statistics():
    stats = band_statistics(np.zeros((3, 3), dtype="uint8"), nodata=0.0)
    assert stats.valid_count == 0
    assert stats.nodata_count == 9
    assert stats.minimum is None
    assert stats.mean is None
    assert stats.stddev is None


def test_nan_is_never_a_measurement():
    values = np.array([[1.0, float("nan")], [3.0, 5.0]])
    stats = band_statistics(values, nodata=None)
    assert stats.valid_count == 3
    assert stats.mean == 3.0
    assert stats.maximum == 5.0


def test_nan_nodata_value_is_handled_explicitly():
    values = np.array([[1.0, float("nan")]], dtype="float32")
    stats = band_statistics(values, nodata=float("nan"))
    assert stats.valid_count == 1
    assert stats.mean == 1.0


def test_large_values_keep_their_spread():
    # Coordinates near 5 million metres: the one-pass variance formula loses
    # digits here, the two-pass one does not.
    base = 5_000_000.0
    values = base + np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    stats = band_statistics(values)
    assert stats.mean == base + 2.0
    assert math.isclose(stats.stddev, math.sqrt(2.0), rel_tol=0, abs_tol=1e-9)


def test_statistics_are_deterministic():
    values = np.arange(0, 102, 3, dtype="uint16").reshape(2, -1)
    first = band_statistics(values).describe()
    second = band_statistics(values).describe()
    assert first == second


def test_mask_selects_an_inclusive_range():
    values = np.arange(0, 10, dtype="uint8").reshape(2, 5)
    result = mask_statistics(values, MaskRule(minimum=3, maximum=6))
    assert result["selected"] == 4
    assert result["excluded"] == 6
    assert result["statistics"]["minimum"] == 3.0
    assert result["statistics"]["maximum"] == 6.0


def test_mask_can_be_inverted():
    values = np.arange(0, 10, dtype="uint8").reshape(2, 5)
    result = mask_statistics(values, MaskRule(minimum=3, maximum=6, outside=True))
    assert result["selected"] == 6
    assert result["statistics"]["minimum"] == 0.0


def test_an_inverted_mask_never_selects_nodata():
    # Regression: the complement of a range used to include nodata, which made
    # the reported count disagree with the statistics.
    values = np.array([[0, 1, 5, 9]], dtype="uint8")
    result = mask_statistics(values, MaskRule(minimum=4, maximum=6, outside=True), nodata=0.0)
    assert result["selected"] == 2
    assert result["statistics"]["valid"] == 2
    assert result["statistics"]["minimum"] == 1.0
    assert result["statistics"]["maximum"] == 9.0


def test_mask_never_selects_nodata():
    values = np.array([[0, 5, 7, 0]], dtype="uint8")
    result = mask_statistics(values, MaskRule(minimum=0, maximum=10), nodata=0.0)
    assert result["selected"] == 2
    assert result["statistics"]["valid"] == 2


@requires_generated
def test_windowed_statistics_match_the_same_pixels_read_whole():
    reader = open_raster(GENERATED / "gdal_lzw_predictor.tif")
    view = view_of(reader)
    stats = view.statistics((100, 100, 128, 64))["bands"][0]
    full = reader.read_window(100, 100, 128, 64)
    expected = band_statistics(full.band(0), nodata=full.nodata).describe()
    assert stats == expected
    reader.source.close()


@requires_generated
def test_block_statistics_report_each_band():
    reader = open_raster(GENERATED / "gdal_deflate_rgb.tif")
    block = reader.read_window(0, 0, 20, 20)
    stats = block_statistics(block)
    assert [item.band for item in stats] == [0, 1, 2]
    assert len({item.mean for item in stats}) == 3
    reader.source.close()


@requires_generated
def test_mask_over_a_window_uses_the_declared_nodata():
    reader = open_raster(GENERATED / "gdal_packbits.tif")
    view = view_of(reader)
    result = view.mask_statistics(0, 0, 300, 300, MaskRule(minimum=100, maximum=200))
    assert result["selected"] + result["excluded"] == 300 * 300
    assert result["statistics"]["minimum"] >= 100
    assert result["statistics"]["maximum"] <= 200
    reader.source.close()
