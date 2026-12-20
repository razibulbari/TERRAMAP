"""Unit tests for Mission 024 temporal analysis mathematics."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from app.modules.temporal.analysis import (
    CategoricalAccumulator,
    RasterMeta,
    TemporalAnalysisError,
    check_raster_compatibility,
    class_summary,
    difference_window,
    linear_trend,
    normalise_class_schema,
    reconcile_areas,
)

SCHEMA = normalise_class_schema(
    [
        {"code": 1, "label": "Water"},
        {"code": 2, "label": "Vegetation"},
        {"code": 3, "label": "Cropland"},
        {"code": 4, "label": "Built-up land"},
    ]
)


def meta(**overrides) -> RasterMeta:
    base = dict(
        asset_id="asset-a",
        version_id="ver-a",
        crs_srid=32646,
        width=4,
        height=4,
        bands=1,
        dtype="uint8",
        origin=(500000.0, 2500000.0),
        pixel_size=(30.0, -30.0),
        nodata=255.0,
    )
    base.update(overrides)
    return RasterMeta(**base)


def test_continuous_difference_known_values_and_nodata():
    earlier = np.array([[10.0, 20.0, 0.0, 5.0]], dtype=np.float32)
    later = np.array([[15.0, 10.0, 5.0, np.nan]], dtype=np.float32)
    output, valid, excluded = difference_window(
        earlier,
        later,
        nodata_earlier=255.0,
        nodata_later=255.0,
        mode="difference",
    )
    assert valid == 3
    assert excluded == 1
    assert output[0, 0] == pytest.approx(5.0)
    assert output[0, 1] == pytest.approx(-10.0)
    assert output[0, 2] == pytest.approx(5.0)
    assert np.isnan(output[0, 3])

    absolute, valid, _ = difference_window(
        earlier, later, nodata_earlier=255.0, nodata_later=255.0, mode="absolute_difference"
    )
    assert valid == 3
    assert absolute[0, 1] == pytest.approx(10.0)

    percent, valid, excluded = difference_window(
        earlier, later, nodata_earlier=255.0, nodata_later=255.0, mode="percentage_change"
    )
    # Pixel 2 has earlier == 0, so percentage change is mathematically undefined.
    assert valid == 2
    assert excluded == 2
    assert percent[0, 0] == pytest.approx(50.0)
    assert percent[0, 1] == pytest.approx(-50.0)
    assert percent[0, 2] != pytest.approx(0.0)

    threshold, valid, _ = difference_window(
        earlier,
        later,
        nodata_earlier=255.0,
        nodata_later=255.0,
        mode="threshold_change",
        threshold=5.0,
    )
    assert valid == 3
    # |diff| > 5, strictly; pixels 0 (5) and 2 (5) are unchanged, pixel 1 (10) changed.
    assert threshold[0, 0] == 0
    assert threshold[0, 1] == 1
    assert threshold[0, 2] == 0
    assert threshold[0, 3] == 255


def test_compatibility_refuses_crs_grid_band_and_nodata_class_conflicts():
    a = meta()
    check_raster_compatibility(a, meta(), categorical=True, class_schema=SCHEMA)

    with pytest.raises(TemporalAnalysisError) as error:
        check_raster_compatibility(a, meta(crs_srid=4326), categorical=True, class_schema=SCHEMA)
    assert error.value.code == "TEMPORAL_CRS_MISMATCH"

    with pytest.raises(TemporalAnalysisError) as error:
        check_raster_compatibility(a, meta(origin=(500001.0, 2500000.0)))
    assert error.value.code == "TEMPORAL_ORIGIN_MISMATCH"

    with pytest.raises(TemporalAnalysisError) as error:
        check_raster_compatibility(a, meta(pixel_size=(10.0, -30.0)))
    assert error.value.code == "TEMPORAL_RESOLUTION_MISMATCH"

    with pytest.raises(TemporalAnalysisError) as error:
        check_raster_compatibility(a, meta(width=8))
    assert error.value.code == "TEMPORAL_ALIGNMENT_REQUIRED"

    with pytest.raises(TemporalAnalysisError) as error:
        check_raster_compatibility(
            meta(bands=2), meta(bands=1), band_earlier=1, band_later=0
        )
    assert error.value.code == "TEMPORAL_BANDS_MISMATCH"

    conflict = normalise_class_schema([{"code": 1, "label": "Water"}, {"code": 2, "label": "Land"}])
    with pytest.raises(TemporalAnalysisError) as error:
        check_raster_compatibility(
            meta(nodata=2.0), meta(nodata=2.0), categorical=True, class_schema=conflict
        )
    assert error.value.code == "TEMPORAL_CLASS_SCHEMA_INVALID"


def test_categorical_transition_matrix_gains_losses_area_conservation():
    earlier = np.array(
        [
            [1, 1, 2, 2],
            [1, 1, 2, 2],
            [3, 3, 4, 4],
            [3, 255, 4, 4],
        ],
        dtype=np.uint8,
    )
    later = np.array(
        [
            [1, 2, 2, 2],
            [1, 1, 2, 2],
            [3, 3, 4, 4],
            [3, 255, 4, 4],
        ],
        dtype=np.uint8,
    )
    accumulator = CategoricalAccumulator(SCHEMA)
    accumulator.add(earlier, later, nodata_earlier=255, nodata_later=255)
    assert accumulator.valid_pixels == 15
    assert accumulator.excluded_pixels == 1
    assert accumulator.changed_pixels == 1
    expected = np.diag([3, 4, 3, 4])
    expected[0, 1] = 1
    assert accumulator.matrix.tolist() == expected.tolist()

    summary = class_summary(accumulator, constant_pixel_area_m2=900.0)
    assert summary is not None
    assert summary["valid_area_m2"] == pytest.approx(15 * 900.0)
    assert summary["changed_area_m2"] == pytest.approx(900.0)
    assert summary["unchanged_area_m2"] == pytest.approx(14 * 900.0)
    classes = {item["label"]: item for item in summary["classes"]}
    assert classes["Water"]["area_a_m2"] == pytest.approx(4 * 900.0)
    assert classes["Water"]["area_b_m2"] == pytest.approx(3 * 900.0)
    assert classes["Water"]["gross_loss_m2"] == pytest.approx(900.0)
    assert classes["Water"]["net_change_m2"] == pytest.approx(-900.0)
    assert classes["Vegetation"]["gross_gain_m2"] == pytest.approx(900.0)
    assert classes["Cropland"]["persistence_m2"] == pytest.approx(3 * 900.0)
    assert classes["Built-up land"]["persistence_fraction_of_a"] == pytest.approx(1.0)

    reconciled = reconcile_areas(
        total_pixels=16,
        matrix=accumulator.matrix,
        area_matrix=np.asarray(summary["matrix_area_m2"]),
        excluded_pixels=accumulator.excluded_pixels,
        valid_area_m2=summary["valid_area_m2"],
    )
    assert reconciled["pixel_conservation"] is True
    assert reconciled["area_conservation"] is True
    assert reconciled["area_difference_m2"] == pytest.approx(0.0)


def test_class_schema_treats_codes_as_labels_and_rejects_bad_schemas():
    schema = normalise_class_schema(
        [{"code": 10, "label": "Forest"}, {"code": 20, "label": "Water"}]
    )
    assert [item["code"] for item in schema] == [10, 20]
    # A single declared class is valid; the matrix is simply 1 x 1.
    assert normalise_class_schema([{"code": 1, "label": "Only one"}])[0]["code"] == 1
    with pytest.raises(TemporalAnalysisError):
        normalise_class_schema([{"code": 1, "label": "A"}, {"code": 1, "label": "B"}])
    with pytest.raises(TemporalAnalysisError):
        normalise_class_schema([{"code": "1", "label": "A"}, {"code": 2, "label": "B"}])
    accumulator = CategoricalAccumulator(schema)
    with pytest.raises(TemporalAnalysisError):
        accumulator.add(
            np.array([[10, 99]], dtype=np.uint8),
            np.array([[10, 10]], dtype=np.uint8),
            nodata_earlier=255,
            nodata_later=255,
        )


def test_temporal_statistics_trend_uses_actual_dates_and_reports_p_value():
    # Unequal spacing: 2000, 2001, 2004, 2007. Linear values 10, 12, 18, 24
    # have exactly slope 2 per year on these actual dates.
    points = [
        (date(2000, 1, 1), 10.0),
        (date(2001, 1, 1), 12.0),
        (date(2004, 1, 1), 18.0),
        (date(2007, 1, 1), 24.0),
    ]
    trend = linear_trend(points)
    assert trend["available"] is True
    assert trend["observation_count"] == 4
    assert trend["slope_per_year"] == pytest.approx(2.0, abs=0.02)
    assert trend["statistically_significant"] is True
    assert trend["p_value"] is not None and trend["p_value"] < 0.05
    assert trend["x_axis"].startswith("actual observation date")

    short = linear_trend(points[:2])
    assert short["available"] is False
    assert short["p_value"] is None
    assert short["statistically_significant"] is None

    noisy = linear_trend(
        [
            (date(2000, 1, 1), 10.0),
            (date(2001, 1, 1), 30.0),
            (date(2002, 1, 1), 5.0),
            (date(2003, 1, 1), 20.0),
        ]
    )
    assert noisy["available"] is True
    assert noisy["p_value"] is not None and noisy["p_value"] > 0.05
    assert noisy["statistically_significant"] is False


def test_transition_raster_does_not_change_accumulator_counters():
    accumulator = CategoricalAccumulator(SCHEMA)
    earlier = np.array([[1, 1, 255]], dtype=np.uint8)
    later = np.array([[1, 2, 1]], dtype=np.uint8)
    accumulator.add(earlier, later, nodata_earlier=255, nodata_later=255)
    before = (
        accumulator.matrix.copy(),
        accumulator.valid_pixels,
        accumulator.excluded_pixels,
        accumulator.changed_pixels,
    )
    transition = accumulator.transition_raster(
        earlier, later, nodata_earlier=255, nodata_later=255
    )
    assert transition.tolist() == [[1, 2, 0]]
    assert np.array_equal(accumulator.matrix, before[0])
    assert accumulator.valid_pixels == before[1] == 2
    assert accumulator.excluded_pixels == before[2] == 1
    assert accumulator.changed_pixels == before[3] == 1
