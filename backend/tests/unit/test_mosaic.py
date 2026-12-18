"""Windowed mosaic planning and composition (Mission 022)."""

from __future__ import annotations

import io

import numpy as np
import pytest

from app.modules.ingestion.pixels import PixelAccessError, open_raster_bytes
from app.modules.processing.mosaic import (
    MosaicError,
    plan_mosaic,
    read_mosaic_window,
)
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter

ORIGIN_X = 500000.0
ORIGIN_Y = 2500000.0
PIXEL = 10.0


class FakeInput:
    def __init__(
        self,
        asset_id: str,
        data: np.ndarray,
        *,
        origin: tuple[float, float],
        crs_srid: int = 32646,
        nodata: float | None = None,
        dtype: str | None = None,
        pixel_size: tuple[float, float] = (PIXEL, -PIXEL),
    ) -> None:
        rows, cols, bands = data.shape
        self.asset_id = asset_id
        self.origin = origin
        self.pixel_size = pixel_size
        self.crs_srid = crs_srid
        self.nodata = nodata
        self.bytes_read = 0
        spec = GeoTiffSpec(
            width=cols,
            height=rows,
            bands=bands,
            dtype=dtype or str(data.dtype),
            srid=crs_srid,
            origin=origin,
            pixel_size=pixel_size,
            nodata=nodata,
            strip_rows=rows,
        )
        buffer = io.BytesIO()
        writer = StreamingGeoTiffWriter(buffer, spec)
        writer.write_rows(data.astype(spec.dtype))
        writer.close()
        self.reader = open_raster_bytes(buffer.getvalue())
        self.width = cols
        self.height = rows
        self.bands = bands
        self.dtype = str(data.dtype)

    def read(self, column, row, width, height, *, level=0, bands=None):
        block = self.reader.read_window(column, row, width, height, level=level, bands=bands)
        self.bytes_read += block.bytes_read
        return block


def _tile(asset_id, values, *, col_offset=0, row_offset=0, nodata=255, dtype="uint8"):
    array = np.asarray(values, dtype=dtype)
    if array.ndim == 2:
        array = array[:, :, np.newaxis]
    origin = (
        ORIGIN_X + col_offset * PIXEL,
        ORIGIN_Y + row_offset * (-PIXEL),
    )
    return FakeInput(asset_id, array, origin=origin, nodata=nodata)


def test_adjacent_tiles_mosaic_without_invented_pixels():
    left = _tile("left", np.full((2, 2, 1), 1))
    right = _tile("right", np.full((2, 2, 1), 2), col_offset=2)
    plan = plan_mosaic([left, right])
    assert (plan.width, plan.height) == (4, 2)
    assert plan.origin == (ORIGIN_X, ORIGIN_Y)
    assert plan.coverage_complete is True
    assert plan.output_nodata == 255.0
    window = read_mosaic_window(plan, column=0, row=0, width=4, height=2)
    expected = np.array([[1, 1, 2, 2], [1, 1, 2, 2]], dtype="uint8")
    assert np.array_equal(window.data[:, :, 0], expected)
    assert window.overlap_pixels == 0
    assert window.uncovered_pixels == 0


def test_missing_tile_becomes_output_nodata():
    left = _tile("left", np.full((2, 2, 1), 7))
    right = _tile("right", np.full((2, 2, 1), 8), col_offset=4)
    plan = plan_mosaic([left, right])
    assert plan.width == 6
    assert plan.coverage_complete is False
    window = read_mosaic_window(plan, column=0, row=0, width=6, height=2)
    band = window.data[:, :, 0]
    assert np.array_equal(band[:, 0:2], np.full((2, 2), 7, dtype="uint8"))
    assert np.array_equal(band[:, 2:4], np.full((2, 2), 255, dtype="uint8"))
    assert np.array_equal(band[:, 4:6], np.full((2, 2), 8, dtype="uint8"))
    assert window.uncovered_pixels == 4


def test_overlap_policies_are_explicit_and_deterministic():
    left = _tile("left", np.array([[10, 20], [30, 40]], dtype="uint8"))
    right = _tile("right", np.array([[11, 21], [31, 41]], dtype="uint8"), col_offset=1)
    overlap_expected = {
        "first": [[10, 20, 21], [30, 40, 41]],
        "last": [[10, 11, 21], [30, 31, 41]],
        "priority": [[10, 20, 21], [30, 40, 41]],
        "min": [[10, 11, 21], [30, 31, 41]],
        "max": [[10, 20, 21], [30, 40, 41]],
    }
    for policy, expected in overlap_expected.items():
        plan = plan_mosaic([left, right], policy=policy)
        window = read_mosaic_window(plan, column=0, row=0, width=3, height=2)
        assert np.array_equal(window.data[:2, :3, 0], np.array(expected, dtype="uint8")), policy
        assert window.overlap_pixels == 2
    # Reversed source order changes first/last, as the policy states.
    plan = plan_mosaic([right, left], policy="first")
    window = read_mosaic_window(plan, column=0, row=0, width=3, height=2)
    assert int(window.data[1, 1, 0]) == 31


def test_mean_with_continuous_float_and_min_max_with_values():
    left = _tile(
        "left", np.array([[1.0, 3.0]], dtype="float32"), nodata=-9999.0, dtype="float32"
    )
    right = _tile(
        "right", np.array([[5.0, 7.0]], dtype="float32"), col_offset=1,
        nodata=-9999.0, dtype="float32",
    )
    with pytest.raises(MosaicError) as caught:
        plan_mosaic([left, right], policy="mean")
    assert caught.value.situation == "MOSAIC_MEAN_REQUIRES_CONTINUOUS"
    plan = plan_mosaic([left, right], policy="mean", continuous=True)
    window = read_mosaic_window(plan, column=0, row=0, width=2, height=1)
    assert np.allclose(window.data[0, :, 0], [1.0, 4.0])
    plan_min = plan_mosaic([left, right], policy="min")
    window_min = read_mosaic_window(plan_min, column=0, row=0, width=2, height=1)
    assert np.allclose(window_min.data[0, :, 0], [1.0, 3.0])
    plan_max = plan_mosaic([left, right], policy="max")
    window_max = read_mosaic_window(plan_max, column=0, row=0, width=2, height=1)
    assert np.allclose(window_max.data[0, :, 0], [1.0, 5.0])


def test_mean_is_refused_for_integer_categorical_input():
    left = _tile("left", np.full((2, 2, 1), 1))
    right = _tile("right", np.full((2, 2, 1), 2), col_offset=1)
    with pytest.raises(MosaicError) as caught:
        plan_mosaic([left, right], policy="mean", continuous=True)
    assert caught.value.situation == "MOSAIC_MEAN_REQUIRES_FLOAT"


def test_different_nodata_values_across_tiles_are_mapped_to_output():
    # Left uses 255 as NoData; right uses 0. The overlap pixel is NoData in both
    # sources, so the output must be the explicit output NoData value (99), not 0.
    left = _tile(
        "left", np.array([[1, 255]], dtype="uint8"), nodata=255, dtype="uint8"
    )
    right = _tile(
        "right", np.array([[0, 4]], dtype="uint8"), col_offset=1, nodata=0, dtype="uint8"
    )
    plan = plan_mosaic([left, right], policy="first", output_nodata=99)
    window = read_mosaic_window(plan, column=0, row=0, width=3, height=1)
    assert np.array_equal(window.data[0, :, 0], np.array([1, 99, 4], dtype="uint8"))
    # A valid pixel from the second source fills an overlap where the first is NoData.
    left2 = _tile("left", np.array([[255, 2]], dtype="uint8"), nodata=255, dtype="uint8")
    right2 = _tile(
        "right", np.array([[5, 4]], dtype="uint8"), col_offset=1, nodata=0, dtype="uint8"
    )
    plan2 = plan_mosaic([left2, right2], policy="first", output_nodata=99)
    window2 = read_mosaic_window(plan2, column=0, row=0, width=3, height=1)
    assert np.array_equal(window2.data[0, :, 0], np.array([99, 2, 4], dtype="uint8"))


def test_misaligned_grid_crs_resolution_and_dtype_are_refused():
    base = _tile("a", np.full((2, 2, 1), 1))
    misaligned = FakeInput(
        "b", np.full((2, 2, 1), 2, dtype="uint8"),
        origin=(ORIGIN_X + 5.0, ORIGIN_Y), nodata=255,
    )
    with pytest.raises(MosaicError) as caught:
        plan_mosaic([base, misaligned])
    assert caught.value.situation == "MOSAIC_GRID_MISALIGNED"
    other_crs = FakeInput(
        "c", np.full((2, 2, 1), 2, dtype="uint8"),
        origin=(ORIGIN_X + 2 * PIXEL, ORIGIN_Y), crs_srid=4326, nodata=255,
    )
    with pytest.raises(MosaicError) as caught:
        plan_mosaic([base, other_crs])
    assert caught.value.situation == "MOSAIC_CRS_MISMATCH"
    other_res = FakeInput(
        "d", np.full((2, 2, 1), 2, dtype="uint8"),
        origin=(ORIGIN_X + 2 * PIXEL, ORIGIN_Y), nodata=255,
        pixel_size=(20.0, -20.0),
    )
    with pytest.raises(MosaicError) as caught:
        plan_mosaic([base, other_res])
    assert caught.value.situation == "MOSAIC_RESOLUTION_MISMATCH"
    other_dtype = FakeInput(
        "e", np.full((2, 2, 1), 2, dtype="uint16"),
        origin=(ORIGIN_X + 2 * PIXEL, ORIGIN_Y), nodata=255,
    )
    with pytest.raises(MosaicError) as caught:
        plan_mosaic([base, other_dtype])
    assert caught.value.situation == "MOSAIC_DTYPE_MISMATCH"
    other_bands = FakeInput(
        "f", np.full((2, 2, 2), 2, dtype="uint8"),
        origin=(ORIGIN_X + 2 * PIXEL, ORIGIN_Y), nodata=255,
    )
    with pytest.raises(MosaicError) as caught:
        plan_mosaic([base, other_bands])
    assert caught.value.situation == "MOSAIC_BANDS_MISMATCH"


def test_missing_nodata_is_not_invented():
    left = FakeInput(
        "left", np.full((2, 2, 1), 1, dtype="uint8"),
        origin=(ORIGIN_X, ORIGIN_Y), nodata=None,
    )
    with pytest.raises(MosaicError) as caught:
        plan_mosaic([left])
    assert caught.value.situation == "MOSAIC_NODATA_REQUIRED"


def test_virtual_plan_intersects_only_needed_sources_and_reads_windows():
    rasters = [
        FakeInput(
            f"tile-{index}",
            np.full((4, 4, 1), index + 1, dtype="uint8"),
            origin=(ORIGIN_X + index * 4 * PIXEL, ORIGIN_Y),
            nodata=255,
        )
        for index in range(4)
    ]
    plan = plan_mosaic(rasters)
    assert plan.intersecting_sources(0, 0, 4, 4) == [0]
    assert plan.intersecting_sources(4, 0, 4, 4) == [1]
    assert plan.intersecting_sources(3, 0, 2, 4) == [0, 1]
    before = sum(item.bytes_read for item in rasters)
    window = read_mosaic_window(plan, column=4, row=0, width=4, height=4)
    assert np.all(window.data[:, :, 0] == 2)
    # The first tile was not touched by a window fully in tile 1.
    assert rasters[0].bytes_read == 0
    assert rasters[1].bytes_read > 0
    assert sum(item.bytes_read for item in rasters) > before


def test_window_outside_mosaic_is_refused():
    left = _tile("left", np.full((2, 2, 1), 1))
    plan = plan_mosaic([left])
    with pytest.raises(PixelAccessError, match="outside the mosaic"):
        read_mosaic_window(plan, column=2, row=0, width=2, height=2)
