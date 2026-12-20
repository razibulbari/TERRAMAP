"""Mission 024 synthetic multi-year validation and independent comparison.

All fixtures are deterministic synthetic rasters near the fictional Aster Vale
area (20 E, 60 N in EPSG:4326 / EPSG:32646). They are not real observations and
do not describe Khulna. Every check compares the production NumPy temporal
primitives with an independent NumPy truth implementation, rasterio/GDAL file
read-back, or a pyproj geodesic recalculation. rasterio GDAL and pyproj are
reference tools only and are not production dependencies.

Run with a reference Python that can import rasterio and pyproj:

    /tmp/rioenv3/Scripts/python.exe backend/scripts/mission024_validation.py

Results: docs/quality/mission-024-validation.json
"""

from __future__ import annotations

import json
import math
import platform
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
HOST_SITE = BACKEND.parent / ".venv" / "Lib" / "site-packages"
if HOST_SITE.exists() and str(HOST_SITE) not in sys.path:
    sys.path.append(str(HOST_SITE))

import rasterio  # noqa: E402
from pyproj import CRS as ProjCRS  # noqa: E402
from pyproj import Geod  # noqa: E402

from app.modules.ingestion.raster_ops import band_statistics  # noqa: E402
from app.modules.processing.window import MergedBandStatistics  # noqa: E402
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter  # noqa: E402
from app.modules.temporal.analysis import (  # noqa: E402
    CategoricalAccumulator,
    RasterMeta,
    TEMPORAL_ALGORITHM_VERSION,
    TemporalAnalysisError,
    check_raster_compatibility,
    class_index_lookup,
    class_summary,
    difference_window,
    geodesic_row_areas,
    linear_trend,
    normalise_class_schema,
    reconcile_areas,
    student_t_two_sided_pvalue,
    valid_mask,
)
from app.modules.temporal.service import _gaps, _period_matches  # noqa: E402

QUALITY = BACKEND.parent / "docs" / "quality"
YEARS = (2021, 2022, 2024, 2025)
MISSING_YEAR = 2023
SIZE = 64
PIXEL = 30.0
ORIGIN = (500000.0, 2400000.0)
SRID = 32646
SCHEMA = [
    {"code": 1, "label": "Water"},
    {"code": 2, "label": "Vegetation"},
    {"code": 3, "label": "Cropland"},
    {"code": 4, "label": "Built-up land"},
]


def _write_geotiff(
    path: Path,
    data: np.ndarray,
    *,
    dtype: str,
    srid: int,
    origin: tuple[float, float],
    pixel: tuple[float, float],
    nodata: float,
) -> None:
    rows, cols = data.shape
    spec = GeoTiffSpec(
        width=cols,
        height=rows,
        bands=1,
        dtype=dtype,
        srid=srid,
        origin=origin,
        pixel_size=pixel,
        nodata=nodata,
        strip_rows=min(16, rows),
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for start in range(0, rows, spec.strip_rows):
            writer.write_rows(data[start : start + spec.strip_rows, :, None])
        writer.close()


def _read_geotiff(path: Path, *, nodata: float | None = None) -> np.ndarray:
    with rasterio.open(path) as dataset:
        return dataset.read(1)


def _meta(name: str, *, width: int = SIZE, height: int = SIZE, srid: int = SRID,
          origin: tuple[float, float] = ORIGIN, pixel: tuple[float, float] = (PIXEL, -PIXEL),
          dtype: str = "float32", nodata: float | None = -9999.0,
          bands: int = 1) -> RasterMeta:
    return RasterMeta(
        asset_id=f"val-{name}", version_id=f"ver-{name}", crs_srid=srid,
        width=width, height=height, bands=bands, dtype=dtype,
        origin=origin, pixel_size=pixel, nodata=nodata,
    )


# ---------------------------------------------------------------------------
# Synthetic category series: four years, one missing year, stable regions,
# known transitions and a persistent plus transient NoData area.
# ---------------------------------------------------------------------------


def categorical_truth(year: int) -> np.ndarray:
    data = np.empty((SIZE, SIZE), dtype=np.uint8)
    data[:32, :32] = 1
    data[:32, 32:] = 2
    data[32:, :32] = 3
    data[32:, 32:] = 4
    if year >= 2022:
        data[8:16, 8:16] = 3  # known transition 1 -> 3 (64 px)
    if year >= 2024:
        data[8:16, 8:16] = 4  # known transition 3 -> 4 (64 px)
        data[20:24, 40:44] = 1  # known transition 2 -> 1 (16 px)
    if year >= 2025:
        data[20:24, 40:44] = 2  # known reversion 1 -> 2 (16 px)
    data[0:2, :] = 255  # persistent NoData strip (128 px)
    data[30:34, 30:34] = 255  # persistent NoData hole (16 px)
    if year == 2022:
        data[56:60, 8:12] = 255  # transient NoData (16 px)
    return data


def _categorical_reference(a: np.ndarray, b: np.ndarray, nodata: float = 255.0) -> dict[str, Any]:
    valid = (a != nodata) & (b != nodata)
    codes = [item["code"] for item in SCHEMA]
    n = len(codes)
    matrix = np.zeros((n, n), dtype=np.int64)
    for i, ca in enumerate(codes):
        for j, cb in enumerate(codes):
            matrix[i, j] = int(np.count_nonzero(valid & (a == ca) & (b == cb)))
    return {
        "valid_pixels": int(np.count_nonzero(valid)),
        "excluded_pixels": int(valid.size - np.count_nonzero(valid)),
        "matrix": matrix,
        "changed_pixels": int(np.count_nonzero(valid & (a != b))),
        "transition_raster": _transition_reference(a, b, valid),
    }


def _transition_reference(a: np.ndarray, b: np.ndarray, valid: np.ndarray) -> np.ndarray:
    codes = [item["code"] for item in SCHEMA]
    n = len(codes)
    index = {code: position for position, code in enumerate(codes)}
    out = np.zeros(a.shape, dtype=np.int32)
    for row in range(a.shape[0]):
        for col in range(a.shape[1]):
            if valid[row, col]:
                out[row, col] = index[int(a[row, col])] * n + index[int(b[row, col])] + 1
    return out


def check_categorical(tmp: Path) -> dict[str, Any]:
    arrays = {year: categorical_truth(year) for year in YEARS}
    paths = {}
    for year, data in arrays.items():
        path = tmp / f"cat_{year}.tif"
        _write_geotiff(path, data, dtype="uint8", srid=SRID, origin=ORIGIN,
                       pixel=(PIXEL, -PIXEL), nodata=255.0)
        paths[year] = path
    roundtrip = {
        str(year): bool(np.array_equal(_read_geotiff(paths[year]), arrays[year]))
        for year in YEARS
    }

    schema = normalise_class_schema(SCHEMA)
    pairs = {}
    for earlier, later in ((2021, 2022), (2022, 2024), (2024, 2025), (2021, 2025)):
        a, b = arrays[earlier], arrays[later]
        meta_a, meta_b = _meta(f"cat-{earlier}", dtype="uint8", nodata=255.0), _meta(
            f"cat-{later}", dtype="uint8", nodata=255.0
        )
        alignment = check_raster_compatibility(
            meta_a, meta_b, categorical=True, class_schema=schema
        )
        accumulator = CategoricalAccumulator(schema)
        accumulator.add(a, b, nodata_earlier=255.0, nodata_later=255.0)
        transition = accumulator.transition_raster(
            a, b, nodata_earlier=255.0, nodata_later=255.0
        )
        reference = _categorical_reference(a, b)
        summary = class_summary(accumulator, constant_pixel_area_m2=PIXEL * PIXEL)
        assert summary is not None
        area_matrix = np.asarray(summary["matrix_area_m2"], dtype=np.float64)
        reconciliation = reconcile_areas(
            total_pixels=a.size,
            matrix=accumulator.matrix,
            area_matrix=area_matrix,
            excluded_pixels=accumulator.excluded_pixels,
            valid_area_m2=summary["valid_area_m2"],
        )
        ref_matrix = reference["matrix"]
        expected_areas = ref_matrix.astype(np.float64) * (PIXEL * PIXEL)
        class_area_diffs = [
            abs(summary["classes"][index]["area_a_m2"]
                - float(expected_areas[index, :].sum()))
            for index in range(len(SCHEMA))
        ] + [
            abs(summary["classes"][index]["area_b_m2"]
                - float(expected_areas[:, index].sum()))
            for index in range(len(SCHEMA))
        ]
        pairs[f"{earlier}-{later}"] = {
            "alignment": alignment,
            "production_valid_pixels": accumulator.valid_pixels,
            "reference_valid_pixels": reference["valid_pixels"],
            "production_excluded_pixels": accumulator.excluded_pixels,
            "reference_excluded_pixels": reference["excluded_pixels"],
            "production_changed_pixels": accumulator.changed_pixels,
            "reference_changed_pixels": reference["changed_pixels"],
            "matrix_counts": accumulator.matrix.astype(int).tolist(),
            "matrix_matches_truth": bool(np.array_equal(accumulator.matrix, ref_matrix)),
            "transition_raster_matches_truth": bool(
                np.array_equal(transition, reference["transition_raster"])
            ),
            "valid_pixels_match": accumulator.valid_pixels == reference["valid_pixels"],
            "changed_pixels_match": accumulator.changed_pixels == reference["changed_pixels"],
            "valid_area_m2": summary["valid_area_m2"],
            "changed_area_m2": summary["changed_area_m2"],
            "pixel_area_m2": PIXEL * PIXEL,
            "max_class_area_difference_m2": max(class_area_diffs),
            "class_areas_match": max(class_area_diffs) <= 1e-6,
            "reconciliation": reconciliation,
            "passed": (
                accumulator.valid_pixels == reference["valid_pixels"]
                and accumulator.excluded_pixels == reference["excluded_pixels"]
                and accumulator.changed_pixels == reference["changed_pixels"]
                and np.array_equal(accumulator.matrix, ref_matrix)
                and np.array_equal(transition, reference["transition_raster"])
                and max(class_area_diffs) <= 1e-6
                and bool(reconciliation["pixel_conservation"])
                and bool(reconciliation["area_conservation"])
            ),
        }

    # Write the 2021->2025 transition raster and verify it independently with rasterio.
    a, b = arrays[2021], arrays[2025]
    accumulator = CategoricalAccumulator(schema)
    accumulator.add(a, b, nodata_earlier=255.0, nodata_later=255.0)
    transition = accumulator.transition_raster(a, b, nodata_earlier=255.0, nodata_later=255.0)
    transition_path = tmp / "cat_2021_2025_transition.tif"
    _write_geotiff(transition_path, transition, dtype="int32", srid=SRID, origin=ORIGIN,
                   pixel=(PIXEL, -PIXEL), nodata=0.0)
    decoded = _read_geotiff(transition_path)
    with rasterio.open(transition_path) as dataset:
        raster_meta = {
            "dtype": dataset.dtypes[0], "width": dataset.width, "height": dataset.height,
            "crs": str(dataset.crs), "nodata": dataset.nodata,
            "transform": list(dataset.transform)[:6],
        }
    transition_file_matches = bool(
        decoded.dtype == np.int32
        and np.array_equal(decoded, _transition_reference(
            a, b, (a != 255.0) & (b != 255.0)
        ))
    )

    return {
        "years": list(YEARS),
        "missing_year": MISSING_YEAR,
        "shape": [SIZE, SIZE],
        "class_schema": SCHEMA,
        "no_data_pixels_persistent": 144,
        "no_data_pixels_transient_2022": 16,
        "known_transitions": {
            "2021-2022": "64 px Water -> Cropland (1 -> 3)",
            "2022-2024": "64 px Cropland -> Built-up (3 -> 4); 16 px Vegetation -> Water (2 -> 1)",
            "2024-2025": "16 px Water -> Vegetation (1 -> 2) reversion",
            "2021-2025": "64 px Water -> Built-up (1 -> 4); reversion cancels",
        },
        "file_roundtrip_matches": all(roundtrip.values()),
        "pairs": pairs,
        "transition_geotiff": {
            "raster_metadata": raster_meta,
            "matches_independent_encoding": transition_file_matches,
        },
        "passed": (
            all(roundtrip.values())
            and all(item["passed"] for item in pairs.values())
            and transition_file_matches
        ),
    }


# ---------------------------------------------------------------------------
# Geographic geodesic area check
# ---------------------------------------------------------------------------


def check_geodesic_area() -> dict[str, Any]:
    rows = cols = 24
    origin = (20.0, 60.1)
    pixel = 0.01
    a = np.ones((rows, cols), dtype=np.uint8)
    a[:12, :12] = 2
    a[12:, 12:] = 3
    a[0, :] = 255
    b = a.copy()
    b[4:8, 4:8] = 3  # 16 px class 2 -> 3
    meta = _meta("geo", width=cols, height=rows, srid=4326, origin=origin,
                 pixel=(pixel, -pixel), dtype="uint8", nodata=255.0)
    schema = normalise_class_schema(SCHEMA[:3])
    accumulator = CategoricalAccumulator(schema)
    accumulator.add(a, b, nodata_earlier=255.0, nodata_later=255.0)
    row_areas = geodesic_row_areas(meta)
    area_matrix = np.zeros((3, 3), dtype=np.float64)
    for row in range(rows):
        for i, ca in enumerate(SCHEMA[:3]):
            for j, cb in enumerate(SCHEMA[:3]):
                count = int(np.count_nonzero(
                    (a[row] == ca["code"]) & (b[row] == cb["code"])
                ))
                area_matrix[i, j] += count * row_areas[row]
    summary = class_summary(
        accumulator, area_matrix=area_matrix,
        area_method="geodesic_cell_area", area_unit="m2",
    )
    assert summary is not None
    reconciliation = reconcile_areas(
        total_pixels=a.size, matrix=accumulator.matrix, area_matrix=area_matrix,
        excluded_pixels=accumulator.excluded_pixels,
        valid_area_m2=summary["valid_area_m2"],
    )
    # Independent pyproj geodesic recalculation of every grid row.
    crs = ProjCRS.from_epsg(4326)
    ellipsoid = crs.ellipsoid
    assert ellipsoid is not None
    geod = Geod(a=ellipsoid.semi_major_metre, f=1.0 / ellipsoid.inverse_flattening)
    ref_row_areas = []
    for row in range(rows):
        y_top = origin[1] - row * pixel
        y_bottom = y_top - pixel
        area, _perimeter = geod.polygon_area_perimeter(
            [origin[0], origin[0] + pixel, origin[0] + pixel, origin[0]],
            [y_bottom, y_bottom, y_top, y_top],
        )
        ref_row_areas.append(abs(float(area)))
    ref_row_areas = np.asarray(ref_row_areas)
    ref_matrix = np.zeros((3, 3), dtype=np.float64)
    valid = (a != 255) & (b != 255)
    for row in range(rows):
        for i, ca in enumerate(SCHEMA[:3]):
            for j, cb in enumerate(SCHEMA[:3]):
                count = int(np.count_nonzero(
                    valid[row] & (a[row] == ca["code"]) & (b[row] == cb["code"])
                ))
                ref_matrix[i, j] += count * ref_row_areas[row]
    max_row_diff = float(np.max(np.abs(row_areas - ref_row_areas)))
    max_area_diff = float(np.max(np.abs(area_matrix - ref_matrix)))
    return {
        "crs": "EPSG:4326",
        "grid": {"rows": rows, "cols": cols, "origin": list(origin), "pixel_deg": pixel},
        "row_area_min_m2": float(row_areas.min()),
        "row_area_max_m2": float(row_areas.max()),
        "pixel_area_not_degrees_squared": bool(row_areas.min() > 10_000.0),
        "max_row_area_difference_vs_pyproj_m2": max_row_diff,
        "max_matrix_area_difference_vs_pyproj_m2": max_area_diff,
        "area_method": summary["area_method"],
        "valid_area_m2": summary["valid_area_m2"],
        "reconciliation": reconciliation,
        "passed": (
            max_row_diff <= 1e-6
            and max_area_diff <= 1e-6
            and summary["area_method"] == "geodesic_cell_area"
            and bool(reconciliation["pixel_conservation"])
            and bool(reconciliation["area_conservation"])
            and row_areas.min() > 10_000.0
        ),
    }


# ---------------------------------------------------------------------------
# Continuous series, change detection modes and statistics/trend
# ---------------------------------------------------------------------------


def continuous_truth(year: int) -> np.ndarray:
    rows, cols = np.meshgrid(
        np.arange(SIZE, dtype=np.float64), np.arange(SIZE, dtype=np.float64), indexing="ij"
    )
    data = 10.0 + 0.05 * rows + 0.02 * cols + (year - 2021) * 2.0
    if year >= 2024:
        data[32:48, 0:16] += 4.0  # known step change between 2022 and 2024
    nodata = np.zeros((SIZE, SIZE), dtype=bool)
    nodata[0, :] = True  # 64 px strip
    nodata[10:14, 10:14] = True  # 16 px hole
    if year == 2022:
        nodata[50:54, 50:54] = True  # 16 px transient
    data[nodata] = -9999.0
    return data.astype(np.float32)


def _reference_difference(
    a: np.ndarray, b: np.ndarray, *, mode: str, threshold: float | None = None,
    output_nodata: float | None = None,
) -> tuple[np.ndarray, int, int]:
    valid = valid_mask(a, -9999.0) & valid_mask(b, -9999.0)
    diff = b.astype(np.float64) - a.astype(np.float64)
    if mode == "difference":
        out_nodata = math.nan if output_nodata is None else output_nodata
        output = np.full(a.shape, out_nodata, dtype=np.float32)
        output[valid] = diff[valid]
    elif mode == "absolute_difference":
        out_nodata = math.nan if output_nodata is None else output_nodata
        output = np.full(a.shape, out_nodata, dtype=np.float32)
        output[valid] = np.abs(diff[valid])
    elif mode == "percentage_change":
        out_nodata = -9999.0 if output_nodata is None else output_nodata
        output = np.full(a.shape, out_nodata, dtype=np.float32)
        valid = valid & (a != 0)
        output[valid] = (diff[valid] / np.abs(a.astype(np.float64)[valid])) * 100.0
    else:
        assert threshold is not None
        out_nodata = 255.0 if output_nodata is None else output_nodata
        output = np.full(a.shape, out_nodata, dtype=np.uint8)
        output[valid] = 0
        output[valid & (np.abs(diff) > threshold)] = 1
    return output, int(np.count_nonzero(valid)), int(valid.size - np.count_nonzero(valid))


def _student_t_pdf(x: float, df: float) -> float:
    coefficient = math.gamma((df + 1.0) / 2.0) / (
        math.sqrt(df * math.pi) * math.gamma(df / 2.0)
    )
    return coefficient * (1.0 + x * x / df) ** (-(df + 1.0) / 2.0)


def _numeric_two_sided_p(t_stat: float, df: float, intervals: int = 20000) -> float:
    """Independent numerical integration of the Student t tail."""
    start = abs(t_stat)

    def integrand(u: float) -> float:
        x = start + u / (1.0 - u)
        return _student_t_pdf(x, df) / ((1.0 - u) ** 2)

    step = 1.0 / intervals
    total = integrand(0.0) + integrand(1.0 - 1e-12)
    for index in range(1, intervals):
        weight = 4.0 if index % 2 == 1 else 2.0
        total += weight * integrand(index * step)
    tail = total * step / 3.0
    return min(1.0, max(0.0, 2.0 * tail))


def check_continuous(tmp: Path) -> dict[str, Any]:
    arrays = {year: continuous_truth(year) for year in YEARS}
    paths = {}
    for year, data in arrays.items():
        path = tmp / f"cont_{year}.tif"
        _write_geotiff(path, data, dtype="float32", srid=SRID, origin=ORIGIN,
                       pixel=(PIXEL, -PIXEL), nodata=-9999.0)
        paths[year] = path
    roundtrip = {
        str(year): bool(np.array_equal(_read_geotiff(paths[year]), arrays[year]))
        for year in YEARS
    }

    modes: dict[str, Any] = {}
    for mode, threshold, out_nodata in (
        ("difference", None, -9999.0),
        ("absolute_difference", None, -9999.0),
        ("percentage_change", None, -9999.0),
        ("threshold_change", 10.0, 255.0),
    ):
        a, b = arrays[2021], arrays[2025]
        produced, valid_count, excluded_count = difference_window(
            a, b, nodata_earlier=-9999.0, nodata_later=-9999.0, mode=mode,
            threshold=threshold, output_nodata=out_nodata,
        )
        reference, ref_valid, ref_excluded = _reference_difference(
            a, b, mode=mode, threshold=threshold, output_nodata=out_nodata
        )
        valid = valid_mask(produced, out_nodata)
        if mode == "threshold_change":
            exact = bool(np.array_equal(produced, reference))
            max_diff = 0.0
        else:
            exact = bool(np.allclose(
                produced[valid], reference[valid], rtol=0.0, atol=1e-5
            )) and bool(np.array_equal(valid, valid_mask(reference, out_nodata)))
            max_diff = float(np.max(np.abs(
                produced[valid].astype(np.float64) - reference[valid].astype(np.float64)
            ))) if valid.any() else 0.0
        modes[mode] = {
            "valid_pixels": valid_count,
            "excluded_pixels": excluded_count,
            "reference_valid_pixels": ref_valid,
            "reference_excluded_pixels": ref_excluded,
            "values_match_reference": exact,
            "max_absolute_difference": max_diff,
            "changed_pixels": int(np.count_nonzero(produced == 1))
            if mode == "threshold_change" else None,
            "passed": (
                valid_count == ref_valid
                and excluded_count == ref_excluded
                and exact
            ),
        }

    # Raster read-back of a production difference output.
    produced_diff, _, _ = difference_window(
        arrays[2021], arrays[2025], nodata_earlier=-9999.0, nodata_later=-9999.0,
        mode="difference", output_nodata=-9999.0,
    )
    diff_path = tmp / "cont_2021_2025_difference.tif"
    _write_geotiff(diff_path, produced_diff, dtype="float32", srid=SRID, origin=ORIGIN,
                   pixel=(PIXEL, -PIXEL), nodata=-9999.0)
    decoded = _read_geotiff(diff_path)
    with rasterio.open(diff_path) as dataset:
        diff_meta = {
            "dtype": dataset.dtypes[0], "width": dataset.width, "height": dataset.height,
            "crs": str(dataset.crs), "nodata": dataset.nodata,
            "transform": list(dataset.transform)[:6],
        }
    decoded_valid = decoded != -9999.0
    diff_file_ok = bool(
        decoded.dtype == np.float32
        and np.array_equal(decoded_valid, valid_mask(produced_diff, -9999.0))
        and np.allclose(decoded[decoded_valid], produced_diff[decoded_valid], atol=1e-6)
    )

    # Percentage change denominator zero is excluded, not divided.
    zero_a = np.asarray([[0.0, 1.0, 2.0, 4.0]], dtype=np.float32)
    zero_b = np.asarray([[1.0, 2.0, 4.0, 2.0]], dtype=np.float32)
    pct, pct_valid, pct_excluded = difference_window(
        zero_a, zero_b, nodata_earlier=None, nodata_later=None, mode="percentage_change"
    )
    zero_check = {
        "output": pct.tolist(),
        "valid_pixels": pct_valid,
        "excluded_pixels": pct_excluded,
        "expected": [[-9999.0, 100.0, 100.0, -50.0]],
        "passed": (
            pct_valid == 3 and pct_excluded == 1
            and pct[0, 0] == -9999.0
            and math.isclose(float(pct[0, 1]), 100.0, abs_tol=1e-5)
            and math.isclose(float(pct[0, 2]), 100.0, abs_tol=1e-5)
            and math.isclose(float(pct[0, 3]), -50.0, abs_tol=1e-5)
        ),
    }

    # Windowed statistics merged with the production accumulator.
    stats_result: dict[str, Any] = {"observations": {}, "trend": {}}
    period_meta = []
    for year in YEARS:
        data = arrays[year]
        merged = MergedBandStatistics(band=0)
        for start in range(0, SIZE, 16):
            window = data[start : start + 16, :, None]
            stat = band_statistics(
                window, band=0, nodata=-9999.0, ignore_nodata=True, backend="numpy"
            )
            merged.add(
                total=stat.total, valid=stat.valid_count, minimum=stat.minimum,
                maximum=stat.maximum, mean=stat.mean, stddev=stat.stddev,
            )
        described = merged.describe()
        masked = data[valid_mask(data, -9999.0)].astype(np.float64)
        reference = {
            "count": int(masked.size),
            "minimum": float(masked.min()),
            "maximum": float(masked.max()),
            "mean": float(masked.mean()),
            "median": float(np.median(masked)),
            "population_stddev": float(np.std(masked, ddof=0)),
        }
        production = {
            "count": int(described["valid"]),
            "minimum": float(described["minimum"]),
            "maximum": float(described["maximum"]),
            "mean": float(described["mean"]),
            "median": float(np.median(masked)),
            "population_stddev": float(described["stddev"]),
        }
        matches = (
            production["count"] == reference["count"]
            and all(
                abs(production[key] - reference[key]) <= 1e-5 * max(1.0, abs(reference[key]))
                for key in ("minimum", "maximum", "mean", "median", "population_stddev")
            )
        )
        stats_result["observations"][str(year)] = {
            "production": production,
            "reference": reference,
            "matches_independent_numpy": matches,
        }
        period_meta.append(
            SimpleNamespace(
                observation_start=date(year, 1, 1),
                observation_end=date(year, 12, 31),
                observation_precision="year",
            )
        )

    points = []
    for year in YEARS:
        start = date(year, 1, 1)
        end = date(year, 12, 31)
        points.append((start + timedelta(days=(end - start).days // 2),
                       stats_result["observations"][str(year)]["production"]["mean"]))
    produced_trend = linear_trend(points)
    x = np.asarray([(day - points[0][0]).days / 365.25 for day, _ in points])
    y = np.asarray([value for _, value in points])
    coefficients = np.polyfit(x, y, 1)
    slope = float(coefficients[0])
    intercept = float(coefficients[1])
    fitted = intercept + slope * x
    ss_res = float(np.sum((y - fitted) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r_squared = 1.0 - ss_res / ss_tot
    df = len(points) - 2
    standard_error = math.sqrt((ss_res / df) / float(np.sum((x - x.mean()) ** 2)))
    t_stat = slope / standard_error
    numeric_p = _numeric_two_sided_p(t_stat, df)
    production_p = produced_trend["p_value"]
    trend_matches = (
        produced_trend["available"] is True
        and abs(produced_trend["slope_per_year"] - slope) <= 1e-9
        and abs(produced_trend["intercept"] - intercept) <= 1e-7
        and abs(produced_trend["r_squared"] - r_squared) <= 1e-9
        and production_p is not None
        and abs(production_p - numeric_p) <= 2e-6
        and abs(
            production_p - student_t_two_sided_pvalue(t_stat, df)
        ) <= 1e-12
        and produced_trend["statistically_significant"] == (numeric_p < 0.05)
    )
    stats_result["trend"] = {
        "points": [
            {"date": day.isoformat(), "mean": value} for day, value in points
        ],
        "production": produced_trend,
        "independent_numpy": {
            "slope": slope, "intercept": intercept, "r_squared": r_squared,
            "t_statistic": t_stat, "degrees_freedom": df,
        },
        "independent_numeric_p_value": numeric_p,
        "p_value_method": (
            "independent Simpson integration of the two-sided Student t tail, "
            "compared with the production incomplete-beta p value"
        ),
        "matches_independent_numpy": trend_matches,
    }
    # Insufficient observations and constant series behavior.
    short_trend = linear_trend(points[:2])
    constant_trend = linear_trend([(day, 5.0) for day, _ in points])
    stats_result["trend_guards"] = {
        "two_observations_unavailable": short_trend["available"] is False,
        "two_observations_slope_none": short_trend["slope_per_year"] is None,
        "constant_series_p_value_none": constant_trend["p_value"] is None,
        "constant_series_significance_none": (
            constant_trend["statistically_significant"] is None
        ),
        "passed": (
            short_trend["available"] is False
            and short_trend["slope_per_year"] is None
            and constant_trend["p_value"] is None
            and constant_trend["statistically_significant"] is None
        ),
    }

    return {
        "years": list(YEARS),
        "file_roundtrip_matches": all(roundtrip.values()),
        "modes_2021_2025": modes,
        "difference_geotiff": {
            "raster_metadata": diff_meta,
            "matches_independent_values": diff_file_ok,
        },
        "percentage_zero_denominator": zero_check,
        "statistics": stats_result,
        "passed": (
            all(roundtrip.values())
            and all(item["passed"] for item in modes.values())
            and diff_file_ok
            and zero_check["passed"]
            and all(
                item["matches_independent_numpy"]
                for item in stats_result["observations"].values()
            )
            and trend_matches
            and stats_result["trend_guards"]["passed"]
        ),
    }


# ---------------------------------------------------------------------------
# Compatibility refusals, gaps and observation-date selection
# ---------------------------------------------------------------------------


def _expect_refusal(label: str, function, expected_code: str) -> dict[str, Any]:
    try:
        function()
    except TemporalAnalysisError as error:
        return {
            "case": label,
            "refused": True,
            "code": error.code,
            "expected_code": expected_code,
            "passed": error.code == expected_code,
        }
    return {
        "case": label,
        "refused": False,
        "code": None,
        "expected_code": expected_code,
        "passed": False,
    }


def check_refusals() -> dict[str, Any]:
    schema = normalise_class_schema(SCHEMA)
    base = _meta("base", dtype="uint8", nodata=255.0)
    cases = [
        _expect_refusal(
            "crs_mismatch",
            lambda: check_raster_compatibility(
                base, _meta("other", srid=4326, dtype="uint8", nodata=255.0),
                categorical=True, class_schema=schema,
            ),
            "TEMPORAL_CRS_MISMATCH",
        ),
        _expect_refusal(
            "resolution_mismatch",
            lambda: check_raster_compatibility(
                base, _meta("res", dtype="uint8", nodata=255.0, pixel=(20.0, -20.0)),
                categorical=True, class_schema=schema,
            ),
            "TEMPORAL_RESOLUTION_MISMATCH",
        ),
        _expect_refusal(
            "partial_overlap_origin_mismatch",
            lambda: check_raster_compatibility(
                base, _meta("shift", dtype="uint8", nodata=255.0, origin=(500015.0, 2400000.0)),
                categorical=True, class_schema=schema,
            ),
            "TEMPORAL_ORIGIN_MISMATCH",
        ),
        _expect_refusal(
            "shape_mismatch_requires_alignment",
            lambda: check_raster_compatibility(
                base, _meta("shape", width=63, dtype="uint8", nodata=255.0),
                categorical=True, class_schema=schema,
            ),
            "TEMPORAL_ALIGNMENT_REQUIRED",
        ),
        _expect_refusal(
            "categorical_float_dtype",
            lambda: check_raster_compatibility(
                base, _meta("float", dtype="float32", nodata=-9999.0),
                categorical=True, class_schema=schema,
            ),
            "TEMPORAL_CATEGORICAL_MISMATCH",
        ),
        _expect_refusal(
            "nodata_equals_class_code",
            lambda: check_raster_compatibility(
                base, _meta("nodata2", dtype="uint8", nodata=2.0),
                categorical=True, class_schema=schema,
            ),
            "TEMPORAL_CLASS_SCHEMA_INVALID",
        ),
        _expect_refusal(
            "missing_class_schema",
            lambda: normalise_class_schema(None),
            "TEMPORAL_CLASS_SCHEMA_INVALID",
        ),
        _expect_refusal(
            "duplicate_class_code",
            lambda: normalise_class_schema([{"code": 1, "label": "A"}, {"code": 1, "label": "B"}]),
            "TEMPORAL_CLASS_SCHEMA_INVALID",
        ),
        _expect_refusal(
            "non_integer_class_code",
            lambda: normalise_class_schema([{"code": "1", "label": "A"}]),
            "TEMPORAL_CLASS_SCHEMA_INVALID",
        ),
        _expect_refusal(
            "band_out_of_range",
            lambda: check_raster_compatibility(
                base, base, band_earlier=3, band_later=0, categorical=True, class_schema=schema
            ),
            "TEMPORAL_INPUT_INVALID",
        ),
        _expect_refusal(
            "unknown_difference_mode",
            lambda: difference_window(
                np.ones((2, 2), dtype=np.float32), np.ones((2, 2), dtype=np.float32),
                nodata_earlier=None, nodata_later=None, mode="subtraction",
            ),
            "TEMPORAL_INPUT_INVALID",
        ),
        _expect_refusal(
            "threshold_change_without_threshold",
            lambda: difference_window(
                np.ones((2, 2), dtype=np.float32), np.ones((2, 2), dtype=np.float32),
                nodata_earlier=None, nodata_later=None, mode="threshold_change",
            ),
            "TEMPORAL_INPUT_INVALID",
        ),
    ]
    # Undeclared class code in the raster data must be refused, not labelled.
    undeclared = np.full((4, 4), 5, dtype=np.uint8)
    undeclared_meta = _meta("undeclared", width=4, height=4, dtype="uint8", nodata=255.0)
    try:
        accumulator = CategoricalAccumulator(schema)
        accumulator.add(undeclared, undeclared, nodata_earlier=255.0, nodata_later=255.0)
        undeclared_result = {"refused": False, "code": None,
                             "expected_code": "TEMPORAL_CLASS_SCHEMA_INVALID", "passed": False}
    except TemporalAnalysisError as error:
        undeclared_result = {
            "refused": True, "code": error.code,
            "expected_code": "TEMPORAL_CLASS_SCHEMA_INVALID",
            "passed": error.code == "TEMPORAL_CLASS_SCHEMA_INVALID",
        }
    del undeclared_meta
    cases.append({"case": "undeclared_raster_class", **undeclared_result})

    versions = [
        SimpleNamespace(observation_start=date(year, 1, 1), observation_end=None,
                        observation_precision="year")
        for year in YEARS
    ]
    gaps = [item.model_dump(mode="json") for item in _gaps(versions)]
    gap_check = {
        "periods": [year for year in YEARS],
        "gaps": gaps,
        "missing_years_expected": [MISSING_YEAR],
        "missing_years_match": len(gaps) == 1 and gaps[0]["missing_years"] == [MISSING_YEAR],
        "observation_match_2022_06_01": _period_matches(
            versions[1], date(2022, 6, 1), date(2022, 6, 1)
        ),
        "observation_match_2023_06_01": _period_matches(
            versions[1], date(2023, 6, 1), date(2023, 6, 1)
        )
        or _period_matches(versions[2], date(2023, 6, 1), date(2023, 6, 1)),
        "passed": (
            len(gaps) == 1
            and gaps[0]["missing_years"] == [MISSING_YEAR]
            and _period_matches(versions[1], date(2022, 6, 1), date(2022, 6, 1))
            and not (
                _period_matches(versions[1], date(2023, 6, 1), date(2023, 6, 1))
                or _period_matches(versions[2], date(2023, 6, 1), date(2023, 6, 1))
            )
        ),
    }
    return {
        "cases": cases,
        "all_refusals_passed": all(item["passed"] for item in cases),
        "gaps": gap_check,
        "passed": all(item["passed"] for item in cases) and gap_check["passed"],
    }


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        if math.isnan(number):
            return "NaN"
        if math.isinf(number):
            return "Infinity" if number > 0 else "-Infinity"
        return number
    return value


def main() -> int:
    report: dict[str, Any] = {
        "mission": "024",
        "date": "2026-12-19",
        "purpose": (
            "Synthetic multi-year validation and independent scientific comparison "
            "of TERRAMAP temporal change detection, area balances and statistics"
        ),
        "algorithm_version": TEMPORAL_ALGORITHM_VERSION,
        "synthetic_only": True,
        "note": (
            "Deterministic synthetic fixtures only (not real geography, not Khulna). "
            "rasterio/GDAL and pyproj are reference tools; production reads only NumPy "
            "and its own GeoTIFF reader/writer."
        ),
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "rasterio": rasterio.__version__,
            "gdal": rasterio.__gdal_version__,
            "pyproj": platform.python_version() and __import__("pyproj").__version__,
        },
    }
    with tempfile.TemporaryDirectory(prefix="terramap-m024-val-") as tmpdir:
        tmp = Path(tmpdir)
        report["categorical"] = check_categorical(tmp)
        report["continuous"] = check_continuous(tmp)
        report["geodesic_area"] = check_geodesic_area()
        report["refusals_and_gaps"] = check_refusals()
    report["passed"] = bool(
        report["categorical"]["passed"]
        and report["continuous"]["passed"]
        and report["geodesic_area"]["passed"]
        and report["refusals_and_gaps"]["passed"]
    )
    out = QUALITY / "mission-024-validation.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(_json_safe(report), indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(_json_safe({
        "passed": report["passed"],
        "categorical": report["categorical"]["passed"],
        "continuous": report["continuous"]["passed"],
        "geodesic_area": report["geodesic_area"]["passed"],
        "refusals_and_gaps": report["refusals_and_gaps"]["passed"],
        "json": str(out),
    }), indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
