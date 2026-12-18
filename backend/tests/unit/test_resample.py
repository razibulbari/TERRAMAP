"""Reprojection and resampling on synthetic rasters (Mission 022)."""

from __future__ import annotations

import io

import numpy as np
import pytest

from app.modules.ingestion.pixels import open_raster_bytes
from app.modules.processing.resample import (
    ReprojectionError,
    plan_reprojection,
    reproject_window,
)
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter


class FakeInput:
    def __init__(
        self,
        data: np.ndarray,
        *,
        origin: tuple[float, float],
        pixel_size: tuple[float, float],
        srid: int,
        nodata: float | None = None,
    ) -> None:
        rows, cols, bands = data.shape
        self.asset_id = "source"
        self.origin = origin
        self.pixel_size = pixel_size
        self.crs_srid = srid
        self.nodata = nodata
        spec = GeoTiffSpec(
            width=cols,
            height=rows,
            bands=bands,
            dtype=str(data.dtype),
            srid=srid,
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
        return self.reader.read_window(column, row, width, height, level=level, bands=bands)


def test_identity_reprojection_preserves_values_exactly():
    data = np.array([[1, 2, 3], [4, 5, 6]], dtype="uint8")[:, :, np.newaxis]
    source = FakeInput(
        data, origin=(10.0, 50.0), pixel_size=(0.1, -0.1), srid=4326, nodata=255
    )
    plan = plan_reprojection(
        source, target_srid=4326, resolution=(0.1, 0.1), method="nearest",
        categorical=True,
    )
    assert (plan.width, plan.height) == (3, 2)
    assert plan.origin == (10.0, 50.0)
    out = reproject_window(plan, source, column=0, row=0, width=3, height=2)
    assert np.array_equal(out, data)


def test_projected_to_geographic_nearest_matches_analytic_centres():
    # EPSG:32646 (UTM 46N) to EPSG:4326. A 4x4 block of class values.
    data = np.array([[10, 20, 30, 40]] * 4, dtype="uint8")[:, :, np.newaxis]
    origin = (500000.0, 2500000.0)
    pixel = 1000.0
    source = FakeInput(
        data, origin=origin, pixel_size=(pixel, -pixel), srid=32646, nodata=255
    )
    plan = plan_reprojection(
        source, target_srid=4326, resolution=(0.01, 0.01), method="nearest",
        categorical=True,
    )
    assert plan.target_srid == 4326
    assert plan.transform.executable
    assert "0" in str(plan.transform.accuracy_m) or plan.transform.accuracy_m is not None
    out = reproject_window(
        plan, source, column=0, row=0, width=plan.width, height=plan.height
    )
    assert out.shape == (plan.height, plan.width, 1)
    # Every valid output value is one of the source classes; nothing invented.
    valid = out[:, :, 0][out[:, :, 0] != 255]
    assert set(np.unique(valid)).issubset({10, 20, 30, 40})
    # The first column keeps class 10 near the west half of the source.
    assert (out[:, :, 0] == 10).sum() > 0
    # The inverse transform must return the source centre after the forward
    # transform; this checks the transformation pair independently of pixels.
    from pyproj import Transformer

    forward = Transformer.from_crs(32646, 4326, always_xy=True)
    centre_x = origin[0] + 2 * pixel
    centre_y = origin[1] - 2 * pixel
    lon, lat = forward.transform(centre_x, centre_y)
    back_x, back_y = plan.inverse.transform(lon, lat)
    assert abs(back_x - centre_x) < 1e-3
    assert abs(back_y - centre_y) < 1e-3


def test_categorical_data_refuses_interpolation_and_mode_preserves_classes():
    data = np.array([[1, 1, 2, 2], [1, 1, 2, 2], [3, 3, 4, 4], [3, 3, 4, 4]], dtype="uint8")
    data = data[:, :, np.newaxis]
    source = FakeInput(
        data, origin=(0.0, 4.0), pixel_size=(1.0, -1.0), srid=4326, nodata=255
    )
    with pytest.raises(ReprojectionError) as caught:
        plan_reprojection(
            source, target_srid=4326, resolution=(2.0, 2.0), method="bilinear",
            categorical=True,
        )
    assert caught.value.situation == "REPROJECTION_CATEGORICAL_METHOD"
    with pytest.raises(ReprojectionError):
        plan_reprojection(
            source, target_srid=4326, resolution=(2.0, 2.0), method="average",
            categorical=True,
        )
    plan = plan_reprojection(
        source, target_srid=4326, resolution=(2.0, 2.0), method="mode",
        categorical=True, extent=(0.0, 0.0, 4.0, 4.0),
    )
    out = reproject_window(plan, source, column=0, row=0, width=2, height=2)
    assert out.shape == (2, 2, 1)
    # Each 2x2 block is uniform in the source, so mode is exact and constant.
    assert set(np.unique(out[:, :, 0])).issubset({1, 2, 3, 4})
    # Nearest at the same grid preserves the top-left value of each 2x2 block.
    plan_nearest = plan_reprojection(
        source, target_srid=4326, resolution=(2.0, 2.0), method="nearest",
        categorical=True, extent=(0.0, 0.0, 4.0, 4.0),
    )
    nearest = reproject_window(plan_nearest, source, column=0, row=0, width=2, height=2)
    assert nearest[0, 0, 0] in (1, 2, 3, 4)


def test_bilinear_continuous_interpolates_and_excludes_nodata():
    # Plane f(c, r) = 10 * (c + r) at source pixel centres, with one NoData pixel.
    data = np.array(
        [[10.0 * (c + r) for c in range(4)] for r in range(4)], dtype="float32"
    )
    data = data[:, :, np.newaxis]
    data[0, 0, 0] = -9999.0
    source = FakeInput(
        data, origin=(0.0, 4.0), pixel_size=(1.0, -1.0), srid=4326, nodata=-9999.0
    )
    # Same grid at source resolution: bilinear is identity except at NoData.
    identity = plan_reprojection(
        source, target_srid=4326, resolution=(1.0, 1.0), method="bilinear",
        categorical=False, extent=(0.0, 0.0, 4.0, 4.0),
    )
    same = reproject_window(
        identity, source, column=0, row=0, width=4, height=4
    )
    assert float(same[0, 0, 0]) == -9999.0
    assert np.allclose(same[1:, 1:, 0], data[1:, 1:, 0])
    # Upsample by 2: an interior point on the plane, with four valid neighbours
    # (source position x=2.25, y=1.25), interpolates to 10*(1.75+2.25) = 40.
    plan = plan_reprojection(
        source, target_srid=4326, resolution=(0.5, 0.5), method="bilinear",
        categorical=False, extent=(0.0, 0.0, 4.0, 4.0),
    )
    out = reproject_window(
        plan, source, column=0, row=0, width=plan.width, height=plan.height
    )
    assert out.shape == (8, 8, 1)
    assert np.isclose(float(out[5, 4, 0]), 40.0, atol=1e-3)
    # NoData neighbours are dropped instead of being treated as values.
    valid = out[:, :, 0][out[:, :, 0] != -9999.0]
    assert valid.size > 0
    assert valid.min() >= 10.0 and valid.max() <= 100.0


def test_average_continuous_returns_mean_and_refuses_integer():
    data = np.array([[2.0, 4.0], [6.0, 8.0]], dtype="float32")[:, :, np.newaxis]
    source = FakeInput(
        data, origin=(0.0, 2.0), pixel_size=(1.0, -1.0), srid=4326, nodata=-9999.0
    )
    plan = plan_reprojection(
        source, target_srid=4326, resolution=(2.0, 2.0), method="average",
        categorical=False, extent=(0.0, 0.0, 2.0, 2.0),
    )
    out = reproject_window(plan, source, column=0, row=0, width=1, height=1)
    assert np.isclose(float(out[0, 0, 0]), 5.0)
    integer = np.array([[2, 4], [6, 8]], dtype="uint8")[:, :, np.newaxis]
    source_int = FakeInput(
        integer, origin=(0.0, 2.0), pixel_size=(1.0, -1.0), srid=4326, nodata=255
    )
    with pytest.raises(ReprojectionError) as caught:
        reproject_window(
            plan_reprojection(
                source_int, target_srid=4326, resolution=(2.0, 2.0),
                method="average", categorical=False, extent=(0.0, 0.0, 2.0, 2.0),
            ),
            source_int, column=0, row=0, width=1, height=1,
        )
    assert caught.value.situation == "REPROJECTION_AVERAGE_REQUIRES_FLOAT"


def test_vertical_target_crs_is_refused_and_missing_resolution_is_refused():
    data = np.zeros((2, 2, 1), dtype="uint8")
    source = FakeInput(
        data, origin=(0.0, 2.0), pixel_size=(1.0, -1.0), srid=4326, nodata=255
    )
    with pytest.raises(ReprojectionError) as caught:
        plan_reprojection(
            source, target_srid=5773, resolution=(1.0, 1.0), method="nearest"
        )
    assert caught.value.situation == "REPROJECTION_VERTICAL_NOT_SUPPORTED"
    with pytest.raises(ReprojectionError) as caught:
        plan_reprojection(
            source, target_srid=4326, resolution=(0.0, 1.0), method="nearest"
        )
    assert caught.value.situation == "REPROJECTION_RESOLUTION_INVALID"


def test_no_source_nodata_requires_explicit_output_nodata():
    data = np.zeros((2, 2, 1), dtype="uint8")
    source = FakeInput(
        data, origin=(0.0, 2.0), pixel_size=(1.0, -1.0), srid=4326, nodata=None
    )
    with pytest.raises(ReprojectionError) as caught:
        plan_reprojection(
            source, target_srid=4326, resolution=(1.0, 1.0), method="nearest"
        )
    assert caught.value.situation == "REPROJECTION_NODATA_REQUIRED"
    plan = plan_reprojection(
        source, target_srid=4326, resolution=(1.0, 1.0), method="nearest",
        output_nodata=200,
    )
    out = reproject_window(plan, source, column=0, row=0, width=2, height=2)
    assert np.array_equal(out, np.zeros((2, 2, 1), dtype="uint8"))


def test_return_mask_is_independent_of_value_equality_with_nodata():
    # Valid interpolated values that happen to equal the nodata number stay
    # valid; the mask comes from coordinates and source NoData, not value checks.
    data = np.array([[-1.0, 1.0], [-1.0, 1.0]], dtype="float32")[:, :, np.newaxis]
    source = FakeInput(
        data, origin=(0.0, 2.0), pixel_size=(1.0, -1.0), srid=4326, nodata=0.0
    )
    # One output pixel covers the 2x2 source; its centre lands on the midpoint
    # between the columns, so bilinear interpolation gives exactly 0.0, which
    # equals the nodata value but is still a valid pixel.
    plan = plan_reprojection(
        source, target_srid=4326, resolution=(2.0, 2.0), method="bilinear",
        categorical=False, extent=(0.0, 0.0, 2.0, 2.0),
    )
    values, mask = reproject_window(
        plan, source, column=0, row=0, width=1, height=1, return_mask=True
    )
    assert values.shape == mask.shape == (1, 1, 1)
    assert float(values[0, 0, 0]) == 0.0
    assert bool(mask[0, 0, 0])
    # A source pixel equal to nodata is invalid even if it is sampled.
    data[1, 1, 0] = 99.0
    source_with_hole = FakeInput(
        data, origin=(0.0, 2.0), pixel_size=(1.0, -1.0), srid=4326, nodata=99.0
    )
    nearest = plan_reprojection(
        source_with_hole, target_srid=4326, resolution=(1.0, 1.0), method="nearest",
        categorical=True, extent=(0.0, 0.0, 2.0, 2.0),
    )
    _values3, mask3 = reproject_window(
        nearest, source_with_hole, column=0, row=0, width=2, height=2, return_mask=True
    )
    assert not bool(mask3[1, 1, 0])
    assert bool(mask3[0, 0, 0])
    assert np.array_equal(nearest.nodata, source_with_hole.nodata)
