"""Window planning and statistics merging (Mission 013)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.modules.ingestion.raster_ops import band_statistics
from app.modules.processing.window import (
    MAX_WINDOW,
    MIN_WINDOW,
    MergedBandStatistics,
    WindowPlanError,
    effective_window,
    plan_windows,
    validate_window_size,
)


def test_window_size_bounds_are_enforced():
    assert validate_window_size(MIN_WINDOW) == MIN_WINDOW
    assert validate_window_size(MAX_WINDOW) == MAX_WINDOW
    for bad in (0, 15, 4097, -1):
        with pytest.raises(WindowPlanError):
            validate_window_size(bad)
    with pytest.raises(WindowPlanError):
        validate_window_size(True)  # type: ignore[arg-type]


def test_windows_cover_every_pixel_exactly_once_including_edges():
    width, height, window = 103, 70, 32
    seen = np.zeros((height, width), dtype=np.int32)
    for plan in plan_windows(width, height, window):
        assert plan.width <= window and plan.height <= window
        seen[plan.row : plan.row + plan.height, plan.column : plan.column + plan.width] += 1
    assert seen.min() == 1
    assert seen.max() == 1


def test_edge_windows_are_clipped_not_padded():
    plans = list(plan_windows(100, 50, 64))
    assert [(plan.column, plan.row, plan.width, plan.height) for plan in plans] == [
        (0, 0, 64, 50),
        (64, 0, 36, 50),
    ]


def test_empty_raster_is_refused():
    with pytest.raises(WindowPlanError):
        list(plan_windows(0, 10, 32))


def test_effective_window_respects_the_memory_budget():
    chosen, reason = effective_window(
        requested=512, bands=2, itemsize=2, budget_bytes=4 * 1024 * 1024
    )
    assert chosen == 512
    assert "fits" in reason

    reduced, reason = effective_window(
        requested=1024, bands=4, itemsize=8, budget_bytes=4 * 1024 * 1024
    )
    assert reduced == 256  # sqrt(4 MiB / 64) = 256
    assert "reduced" in reason


def test_a_budget_below_the_minimum_window_is_refused():
    # sqrt(4 MiB / (2000 bands * 8 bytes * 2)) is below the 16-pixel minimum.
    with pytest.raises(WindowPlanError):
        effective_window(
            requested=512, bands=2000, itemsize=8, budget_bytes=4 * 1024 * 1024
        )


def test_merged_statistics_match_a_single_pass():
    rng = np.random.default_rng(1301)
    data = (rng.integers(0, 60000, size=(220, 170))).astype("uint16")
    data[::17, ::13] = 65535
    reference = band_statistics(data, nodata=65535.0)

    merged = MergedBandStatistics(band=0)
    window = 37
    for row in range(0, data.shape[0], window):
        for column in range(0, data.shape[1], window):
            tile = data[row : row + window, column : column + window]
            stat = band_statistics(tile, nodata=65535.0)
            merged.add(
                total=stat.total,
                valid=stat.valid_count,
                minimum=stat.minimum,
                maximum=stat.maximum,
                mean=stat.mean,
                stddev=stat.stddev,
            )
    outcome = merged.describe()
    assert outcome["valid"] == reference.valid_count
    assert outcome["nodata"] == reference.nodata_count
    assert outcome["minimum"] == pytest.approx(reference.minimum)
    assert outcome["maximum"] == pytest.approx(reference.maximum)
    assert outcome["mean"] == pytest.approx(reference.mean, rel=1e-12)
    assert outcome["stddev"] == pytest.approx(reference.stddev, rel=1e-9)


def test_merged_statistics_keep_precision_with_a_large_offset():
    values = (np.full((400, 300), 1.0e8) + np.arange(400 * 300).reshape(400, 300) * 1e-3).astype(
        "float64"
    )
    reference = band_statistics(values)
    merged = MergedBandStatistics(band=0)
    for row in range(0, 400, 64):
        for column in range(0, 300, 64):
            stat = band_statistics(values[row : row + 64, column : column + 64])
            merged.add(
                total=stat.total,
                valid=stat.valid_count,
                minimum=stat.minimum,
                maximum=stat.maximum,
                mean=stat.mean,
                stddev=stat.stddev,
            )
    outcome = merged.describe()
    assert outcome["mean"] == pytest.approx(reference.mean, rel=1e-12)
    assert outcome["stddev"] == pytest.approx(reference.stddev, rel=1e-9)
    assert math.isfinite(float(outcome["stddev"]))


def test_all_nodata_window_merges_to_an_empty_statistic():
    merged = MergedBandStatistics(band=0)
    merged.add(total=100, valid=0, minimum=None, maximum=None, mean=None, stddev=None)
    outcome = merged.describe()
    assert outcome["valid"] == 0
    assert outcome["mean"] is None
    assert outcome["stddev"] is None
