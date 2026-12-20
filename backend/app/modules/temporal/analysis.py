"""Scientific change-detection and temporal-statistics primitives.

The functions here are pure NumPy/Python and do not read storage or a database.
They enforce the comparison rules before any arithmetic:

- CRS, grid origin, pixel size, raster shape and band selection must match;
- categorical rasters are labels, never subtracted as numbers;
- categorical comparisons need an explicit class schema and nearest/no
  resampling is the only supported mode when grids already match;
- incompatible grids are refused with ``TEMPORAL_ALIGNMENT_REQUIRED`` rather
  than silently reprojected or shifted.

Areas use projected metre units where the CRS declares them, or geodesic cell
areas on the CRS ellipsoid for geographic coordinates. Longitude/latitude
degrees are never multiplied directly to obtain an area.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

TEMPORAL_ALGORITHM_VERSION = "1.0.0"
GRID_TOLERANCE = 1e-9
AREA_REL_TOLERANCE = 1e-6
AREA_ABS_TOLERANCE_M2 = 1e-4
MIN_TREND_OBSERVATIONS = 3
MAX_CLASSES = 255
PERCENTAGE_NODATA = -9999.0


class TemporalAnalysisError(Exception):
    """A deterministic refusal with a stable error code."""

    def __init__(self, code: str, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}

    def describe(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class RasterMeta:
    asset_id: str
    version_id: str
    crs_srid: int
    width: int
    height: int
    bands: int
    dtype: str
    origin: tuple[float, float] | None
    pixel_size: tuple[float, float] | None
    nodata: float | None

    def describe(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "version_id": self.version_id,
            "crs": f"EPSG:{self.crs_srid}",
            "width": self.width,
            "height": self.height,
            "bands": self.bands,
            "dtype": self.dtype,
            "origin": list(self.origin) if self.origin else None,
            "pixel_size": list(self.pixel_size) if self.pixel_size else None,
            "nodata": self.nodata,
        }


def _fail(code: str, message: str, **detail: Any) -> TemporalAnalysisError:
    return TemporalAnalysisError(code, message, detail or None)


def valid_mask(data: np.ndarray, nodata: float | None) -> np.ndarray:
    """True where a sample is a real value, not NoData or NaN."""
    mask = np.ones(data.shape, dtype=bool)
    if np.issubdtype(data.dtype, np.floating):
        mask &= np.isfinite(data)
    if nodata is not None:
        if isinstance(nodata, float) and math.isnan(nodata):
            pass
        else:
            mask &= data != nodata
    return mask


def validate_numeric_band(meta: RasterMeta, band: int) -> None:
    if band < 0 or band >= meta.bands:
        raise _fail(
            "TEMPORAL_INPUT_INVALID",
            f"band {band} is outside the {meta.bands} band(s) of asset {meta.asset_id}",
            asset_id=meta.asset_id,
            band=band,
        )
    if not np.issubdtype(np.dtype(meta.dtype), np.number):
        raise _fail(
            "TEMPORAL_DTYPE_INCOMPATIBLE",
            f"asset {meta.asset_id} has non-numeric dtype {meta.dtype}",
            asset_id=meta.asset_id,
            dtype=meta.dtype,
        )


def check_raster_compatibility(
    earlier: RasterMeta,
    later: RasterMeta,
    *,
    band_earlier: int = 0,
    band_later: int = 0,
    categorical: bool = False,
    class_schema: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify every precondition before comparing two rasters.

    Returns the recorded alignment decision. Any mismatch raises; the caller
    never falls back to a default CRS, grid, band or resampling method.
    """
    validate_numeric_band(earlier, band_earlier)
    validate_numeric_band(later, band_later)
    if not later.crs_srid or not earlier.crs_srid:
        raise _fail(
            "TEMPORAL_CRS_MISMATCH",
            "both rasters must declare a CRS; an undeclared CRS is never assumed",
            earlier=earlier.crs_srid,
            later=later.crs_srid,
        )
    if int(earlier.crs_srid) != int(later.crs_srid):
        raise _fail(
            "TEMPORAL_CRS_MISMATCH",
            "the rasters use different CRSs; run an explicit nearest-neighbour reprojection first",
            earlier=f"EPSG:{earlier.crs_srid}",
            later=f"EPSG:{later.crs_srid}",
        )
    if earlier.origin is None or later.origin is None:
        raise _fail(
            "TEMPORAL_ORIGIN_MISMATCH",
            "both rasters need a stored grid origin",
            earlier_origin=earlier.origin,
            later_origin=later.origin,
        )
    if earlier.pixel_size is None or later.pixel_size is None:
        raise _fail(
            "TEMPORAL_RESOLUTION_MISMATCH",
            "both rasters need a stored pixel size",
        )
    if (earlier.width, earlier.height) != (later.width, later.height):
        raise _fail(
            "TEMPORAL_ALIGNMENT_REQUIRED",
            "raster shapes differ; an explicit alignment or reprojection is required",
            earlier=[earlier.width, earlier.height],
            later=[later.width, later.height],
        )
    if any(
        abs(float(earlier.pixel_size[i]) - float(later.pixel_size[i]))
        > GRID_TOLERANCE * max(1.0, abs(float(earlier.pixel_size[i])))
        for i in range(2)
    ):
        raise _fail(
            "TEMPORAL_RESOLUTION_MISMATCH",
            "pixel sizes differ; an explicit resampling/reprojection is required",
            earlier=list(earlier.pixel_size),
            later=list(later.pixel_size),
        )
    if any(
        abs(float(earlier.origin[i]) - float(later.origin[i]))
        > GRID_TOLERANCE * max(1.0, abs(float(earlier.origin[i])))
        for i in range(2)
    ):
        raise _fail(
            "TEMPORAL_ORIGIN_MISMATCH",
            "grid origins differ; the rasters are not on one pixel grid",
            earlier=list(earlier.origin),
            later=list(later.origin),
        )
    if earlier.pixel_size[0] <= 0 or earlier.pixel_size[1] >= 0:
        raise _fail(
            "TEMPORAL_GRID_MISMATCH",
            "north-up rasters with positive x and negative y pixel size are required",
            pixel_size=list(earlier.pixel_size),
        )
    if not categorical:
        if np.issubdtype(np.dtype(earlier.dtype), np.complexfloating) or np.issubdtype(
            np.dtype(later.dtype), np.complexfloating
        ):
            raise _fail("TEMPORAL_DTYPE_INCOMPATIBLE", "complex samples are not supported")
    else:
        for meta in (earlier, later):
            if not np.issubdtype(np.dtype(meta.dtype), np.integer):
                raise _fail(
                    "TEMPORAL_CATEGORICAL_MISMATCH",
                    "categorical rasters must have an integer class dtype",
                    asset_id=meta.asset_id,
                    dtype=meta.dtype,
                )
        schema = normalise_class_schema(class_schema)
        for meta in (earlier, later):
            if meta.nodata is not None and int(meta.nodata) in {item["code"] for item in schema}:
                raise _fail(
                    "TEMPORAL_CLASS_SCHEMA_INVALID",
                    "a NoData value cannot also be a class code",
                    asset_id=meta.asset_id,
                    nodata=meta.nodata,
                )
    if earlier.bands != later.bands and (band_earlier >= later.bands or band_later >= earlier.bands):
        raise _fail(
            "TEMPORAL_BANDS_MISMATCH",
            "selected bands are not available in both rasters",
            earlier_bands=earlier.bands,
            later_bands=later.bands,
        )
    return {
        "decision": "native_grid_identical",
        "crs": f"EPSG:{earlier.crs_srid}",
        "origin": list(earlier.origin),
        "pixel_size": list(earlier.pixel_size),
        "width": earlier.width,
        "height": earlier.height,
        "resampling": "none",
        "why": "CRS, origin, pixel size and shape match exactly; no shift, warp or resampling was applied",
    }


def normalise_class_schema(raw: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Return a validated ordered class schema with integer codes and labels."""
    if not raw:
        raise _fail(
            "TEMPORAL_CLASS_SCHEMA_INVALID",
            "a categorical comparison needs an explicit class_schema with code and label pairs",
        )
    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise _fail("TEMPORAL_CLASS_SCHEMA_INVALID", f"class_schema[{index}] is not an object")
        code = item.get("code")
        label = item.get("label")
        if isinstance(code, bool) or not isinstance(code, int):
            raise _fail(
                "TEMPORAL_CLASS_SCHEMA_INVALID",
                f"class_schema[{index}].code must be an integer; class identifiers are labels",
            )
        if not isinstance(label, str) or not label.strip():
            raise _fail(
                "TEMPORAL_CLASS_SCHEMA_INVALID",
                f"class_schema[{index}].label must be a non-empty string",
            )
        if code in seen:
            raise _fail("TEMPORAL_CLASS_SCHEMA_INVALID", f"class code {code} is repeated")
        if code < -(2**31) or code > 2**31 - 1:
            raise _fail(
                "TEMPORAL_CLASS_SCHEMA_INVALID",
                f"class code {code} is outside the 32-bit integer range",
            )
        seen.add(code)
        result.append({"index": len(result), "code": int(code), "label": label.strip()})
    if len(result) > MAX_CLASSES:
        raise _fail(
            "TEMPORAL_CLASS_SCHEMA_INVALID",
            f"at most {MAX_CLASSES} classes are supported",
            count=len(result),
        )
    return result


def class_index_lookup(data: np.ndarray, schema: Sequence[Mapping[str, Any]]) -> np.ndarray:
    """Map integer class codes to schema indexes, raising on an undeclared code."""
    codes = np.asarray([item["code"] for item in schema], dtype=np.int64)
    values = data.astype(np.int64, copy=False)
    flat = values.ravel()
    # Map declared codes to schema indexes through a sorted code array.
    order = np.argsort(codes)
    sorted_codes = codes[order]
    pos = np.searchsorted(sorted_codes, flat)
    pos_clip = np.clip(pos, 0, len(sorted_codes) - 1)
    found = sorted_codes[pos_clip] == flat
    if not bool(found.all()):
        unknown = sorted({int(value) for value in flat[~found]})[:20]
        raise _fail(
            "TEMPORAL_CLASS_SCHEMA_INVALID",
            "the raster contains class codes that are not in the declared class schema",
            unknown_codes=unknown,
        )
    mapped = order[pos_clip]
    return mapped.reshape(values.shape)


def median_value(values: np.ndarray | None) -> float | None:
    if values is None or values.size == 0:
        return None
    return float(np.median(values))


def difference_window(
    earlier: np.ndarray,
    later: np.ndarray,
    *,
    nodata_earlier: float | None,
    nodata_later: float | None,
    mode: str,
    threshold: float | None = None,
    output_nodata: float | None = None,
) -> tuple[np.ndarray, int, int]:
    """Compute one window of a continuous difference.

    ``mode`` is one of ``difference`` (later - earlier), ``absolute_difference``,
    ``percentage_change`` ((later-earlier)/abs(earlier)*100; undefined when
    earlier == 0) or ``threshold_change`` (1 when |difference| > threshold).
    Returns ``(output, valid_count, excluded_count)``.
    """
    if mode not in (
        "difference",
        "absolute_difference",
        "percentage_change",
        "threshold_change",
    ):
        raise _fail(
            "TEMPORAL_INPUT_INVALID",
            "unknown continuous difference mode",
            mode=mode,
            allowed=[
                "difference",
                "absolute_difference",
                "percentage_change",
                "threshold_change",
            ],
        )
    if mode == "threshold_change" and (
        threshold is None or not math.isfinite(float(threshold)) or float(threshold) < 0
    ):
        raise _fail(
            "TEMPORAL_INPUT_INVALID",
            "threshold_change needs a finite non-negative threshold",
            threshold=threshold,
        )
    earlier_values = earlier.astype(np.float64, copy=False)
    later_values = later.astype(np.float64, copy=False)
    valid = valid_mask(earlier_values, nodata_earlier) & valid_mask(later_values, nodata_later)
    diff = later_values - earlier_values
    if mode == "difference":
        values = diff
        nodata_out = math.nan if output_nodata is None else float(output_nodata)
        output = np.full(diff.shape, nodata_out, dtype=np.float32)
        output[valid] = values[valid]
    elif mode == "absolute_difference":
        values = np.abs(diff)
        nodata_out = math.nan if output_nodata is None else float(output_nodata)
        output = np.full(diff.shape, nodata_out, dtype=np.float32)
        output[valid] = values[valid]
    elif mode == "percentage_change":
        denominator_ok = valid & (earlier_values != 0)
        nodata_out = (
            PERCENTAGE_NODATA if output_nodata is None else float(output_nodata)
        )
        output = np.full(diff.shape, nodata_out, dtype=np.float32)
        values = np.zeros(diff.shape, dtype=np.float64)
        values[denominator_ok] = (
            diff[denominator_ok] / np.abs(earlier_values[denominator_ok]) * 100.0
        )
        output[denominator_ok] = values[denominator_ok]
        valid = denominator_ok
    else:
        nodata_out = 255.0 if output_nodata is None else float(output_nodata)
        if nodata_out != int(nodata_out) or not 0 <= nodata_out <= 255:
            raise _fail(
                "TEMPORAL_INPUT_INVALID",
                "threshold_change output_nodata must be an integer 0..255",
            )
        output = np.full(diff.shape, nodata_out, dtype=np.uint8)
        changed = valid & (np.abs(diff) > float(threshold))
        output[valid] = 0
        output[changed] = 1
    excluded = int(output.size - int(np.count_nonzero(valid)))
    return output, int(np.count_nonzero(valid)), excluded


class CategoricalAccumulator:
    """Collect a class transition matrix and per-class pixel counts."""

    def __init__(self, schema: Sequence[Mapping[str, Any]]) -> None:
        self.schema = list(schema)
        self.n = len(self.schema)
        self.matrix = np.zeros((self.n, self.n), dtype=np.int64)
        self.valid_pixels = 0
        self.excluded_pixels = 0
        self.changed_pixels = 0

    def add(
        self,
        earlier_codes: np.ndarray,
        later_codes: np.ndarray,
        *,
        nodata_earlier: float | None,
        nodata_later: float | None,
    ) -> None:
        valid = valid_mask(earlier_codes, nodata_earlier) & valid_mask(
            later_codes, nodata_later
        )
        self.excluded_pixels += int(valid.size - int(np.count_nonzero(valid)))
        self.valid_pixels += int(np.count_nonzero(valid))
        if not valid.any():
            return
        earlier_idx = class_index_lookup(earlier_codes[valid], self.schema)
        later_idx = class_index_lookup(later_codes[valid], self.schema)
        flat = earlier_idx * self.n + later_idx
        counts = np.bincount(flat, minlength=self.n * self.n)
        self.matrix += counts.reshape(self.n, self.n)
        self.changed_pixels += int(np.count_nonzero(earlier_idx != later_idx))

    def transition_raster(
        self,
        earlier_codes: np.ndarray,
        later_codes: np.ndarray,
        *,
        nodata_earlier: float | None,
        nodata_later: float | None,
    ) -> np.ndarray:
        """One window of transition-index raster (index+1; 0 is NoData).

        This is a read-only render helper: it verifies the class schema but
        does not change the accumulator matrix or counters.
        """
        valid = valid_mask(earlier_codes, nodata_earlier) & valid_mask(
            later_codes, nodata_later
        )
        output = np.zeros(earlier_codes.shape, dtype=np.int32)
        if not valid.any():
            return output
        earlier_idx = class_index_lookup(earlier_codes[valid], self.schema)
        later_idx = class_index_lookup(later_codes[valid], self.schema)
        output[valid] = earlier_idx * self.n + later_idx + 1
        return output


def class_summary(
    accumulator: CategoricalAccumulator,
    *,
    constant_pixel_area_m2: float | None = None,
    area_matrix: np.ndarray | None = None,
    area_method: str | None = None,
    area_unit: str = "m2",
) -> dict[str, Any] | None:
    """Area summaries from the count matrix and an explicit area source.

    Supply either a constant projected pixel area, or a precomputed
    ``area_matrix`` (n x n, square metres) for a latitude-varying geodesic grid.
    """
    schema = accumulator.schema
    matrix = accumulator.matrix
    if area_matrix is not None:
        area_matrix = np.asarray(area_matrix, dtype=np.float64)
        method = area_method or "geodesic_cell_area"
        pixel_area = None
    elif constant_pixel_area_m2 is not None:
        area_matrix = matrix.astype(np.float64) * float(constant_pixel_area_m2)
        method = "projected_crs_pixel_area"
        pixel_area = float(constant_pixel_area_m2)
    else:
        return None
    classes: list[dict[str, Any]] = []
    valid_area = float(area_matrix.sum())
    for index, item in enumerate(schema):
        area_a = float(area_matrix[index, :].sum())
        area_b = float(area_matrix[:, index].sum())
        persistence = float(area_matrix[index, index])
        gross_gain = area_b - persistence
        gross_loss = area_a - persistence
        classes.append(
            {
                "code": item["code"],
                "label": item["label"],
                "area_a_m2": area_a,
                "area_b_m2": area_b,
                "persistence_m2": persistence,
                "gross_gain_m2": gross_gain,
                "gross_loss_m2": gross_loss,
                "net_change_m2": area_b - area_a,
                "persistence_fraction_of_a": (
                    persistence / area_a if area_a > 0 else None
                ),
            }
        )
    changed_area = valid_area - sum(item["persistence_m2"] for item in classes)
    return {
        "area_method": method,
        "area_unit": area_unit,
        "pixel_area_m2": pixel_area,
        "valid_area_m2": valid_area,
        "changed_area_m2": changed_area,
        "unchanged_area_m2": valid_area - changed_area,
        "valid_pixels": int(matrix.sum()),
        "excluded_pixels": accumulator.excluded_pixels,
        "changed_pixels": accumulator.changed_pixels,
        "matrix_pixels": matrix.astype(int).tolist(),
        "matrix_area_m2": area_matrix.tolist(),
        "classes": classes,
    }


def pixel_area_provider(meta: RasterMeta) -> dict[str, Any]:
    """Describe how a pixel area is obtained for a grid.

    Returns ``method='projected'`` with a constant square-metre area, or
    ``method='geodesic'`` with an ellipsoid and a row-area function. A
    geographic grid is never treated as metres.
    """
    from pyproj import CRS as ProjCRS

    crs = ProjCRS.from_epsg(meta.crs_srid)
    if crs.is_geographic:
        ellipsoid = crs.ellipsoid
        if ellipsoid is None:
            raise _fail(
                "TEMPORAL_INPUT_INVALID",
                "the geographic CRS has no ellipsoid; geodesic area cannot be computed",
                crs=f"EPSG:{meta.crs_srid}",
            )
        axis = crs.axis_info[0] if crs.axis_info else None
        if axis is None or "degree" not in (axis.unit_name or "").lower():
            raise _fail(
                "TEMPORAL_INPUT_INVALID",
                "geodesic area requires geographic axes in degrees",
                unit=getattr(axis, "unit_name", None),
            )
        return {
            "method": "geodesic",
            "ellipsoid": {"semi_major_axis": ellipsoid.semi_major_metre, "inverse_flattening": ellipsoid.inverse_flattening},
            "crs": f"EPSG:{meta.crs_srid}",
            "axis_unit": axis.unit_name,
        }
    if not crs.is_projected:
        raise _fail(
            "TEMPORAL_INPUT_INVALID",
            "only projected or geographic CRSs are supported for area",
            crs=f"EPSG:{meta.crs_srid}",
        )
    axis = crs.axis_info[0] if crs.axis_info else None
    if axis is None:
        raise _fail("TEMPORAL_INPUT_INVALID", "projected CRS has no unit information")
    factor = float(getattr(axis, "unit_conversion_factor", 0.0) or 0.0)
    if factor <= 0:
        raise _fail("TEMPORAL_INPUT_INVALID", "projected CRS unit factor is unavailable")
    return {
        "method": "projected",
        "pixel_area_m2": abs(float(meta.pixel_size[0]) * float(meta.pixel_size[1])) * factor * factor,
        "unit": axis.unit_name,
        "unit_factor_to_metre": factor,
        "crs": f"EPSG:{meta.crs_srid}",
    }


def geodesic_row_areas(meta: RasterMeta) -> np.ndarray:
    """Ellipsoidal area (m2) of one grid cell for every row."""
    from pyproj import CRS as ProjCRS
    from pyproj import Geod

    if meta.origin is None or meta.pixel_size is None:
        raise _fail("TEMPORAL_INPUT_INVALID", "a grid origin and pixel size are required")
    crs = ProjCRS.from_epsg(meta.crs_srid)
    ellipsoid = crs.ellipsoid
    geod = Geod(
        a=ellipsoid.semi_major_metre,
        f=1.0 / ellipsoid.inverse_flattening,
    )
    x0 = float(meta.origin[0])
    x1 = x0 + float(meta.pixel_size[0])
    top = float(meta.origin[1])
    dy = float(meta.pixel_size[1])
    areas = np.empty(meta.height, dtype=np.float64)
    for row in range(meta.height):
        y_top = top + row * dy
        y_bottom = y_top + dy
        area, _perimeter = geod.polygon_area_perimeter(
            [x0, x1, x1, x0], [y_bottom, y_bottom, y_top, y_top]
        )
        areas[row] = abs(float(area))
    return areas


def reconcile_areas(
    *,
    total_pixels: int,
    matrix: np.ndarray,
    area_matrix: np.ndarray,
    excluded_pixels: int,
    valid_area_m2: float,
) -> dict[str, Any]:
    """Numerical reconciliation checks for a transition result."""
    valid_pixels = int(matrix.sum())
    pixel_ok = valid_pixels + int(excluded_pixels) == int(total_pixels)
    matrix_sum = float(area_matrix.sum())
    tolerance = max(
        AREA_ABS_TOLERANCE_M2, AREA_REL_TOLERANCE * max(1.0, abs(valid_area_m2))
    )
    area_ok = abs(matrix_sum - valid_area_m2) <= tolerance
    return {
        "pixel_conservation": pixel_ok,
        "area_conservation": area_ok,
        "area_difference_m2": matrix_sum - valid_area_m2,
        "area_tolerance_m2": tolerance,
        "total_pixels": int(total_pixels),
        "valid_pixels": valid_pixels,
        "excluded_pixels": int(excluded_pixels),
    }


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the regularized incomplete beta function."""
    max_iterations = 200
    eps = 3e-14
    fpmin = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iterations + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    bt = math.exp(log_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_pvalue(t_stat: float, degrees_freedom: float) -> float:
    """Two-sided p value for Student's t distribution, pure Python."""
    if degrees_freedom <= 0:
        return math.nan
    x = degrees_freedom / (degrees_freedom + t_stat * t_stat)
    return max(0.0, min(1.0, regularized_incomplete_beta(degrees_freedom / 2.0, 0.5, x)))


def linear_trend(points: Iterable[tuple[date, float]]) -> dict[str, Any]:
    """OLS trend on actual observation dates (decimal years).

    Returns ``available=false`` with a reason when fewer than three distinct
    observation dates are supplied or the dates do not vary. The p value is
    reported only when the test is valid; significance is never asserted
    without it.
    """
    items = sorted(points, key=lambda item: item[0])
    dates = [item[0] for item in items]
    values = [float(item[1]) for item in items]
    n = len(items)
    base = {
        "estimated": True,
        "observation_count": n,
        "minimum_observations": MIN_TREND_OBSERVATIONS,
        "alpha": 0.05,
    }
    if n < MIN_TREND_OBSERVATIONS:
        return {
            **base,
            "available": False,
            "reason": f"at least {MIN_TREND_OBSERVATIONS} observations are required for a trend test",
            "slope_per_year": None,
            "intercept": None,
            "r_squared": None,
            "p_value": None,
            "statistically_significant": None,
        }
    epoch = dates[0]
    x = np.asarray([(day - epoch).days / 365.25 for day in dates], dtype=np.float64)
    y = np.asarray(values, dtype=np.float64)
    x_var = float(np.sum((x - x.mean()) ** 2))
    if n < 3 or x_var == 0.0:
        return {
            **base,
            "available": False,
            "reason": "trend requires at least three distinct observation dates",
            "slope_per_year": None,
            "intercept": None,
            "r_squared": None,
            "p_value": None,
            "statistically_significant": None,
        }
    x_mean = float(x.mean())
    y_mean = float(y.mean())
    slope = float(np.sum((x - x_mean) * (y - y_mean)) / x_var)
    intercept = y_mean - slope * x_mean
    fitted = intercept + slope * x
    ss_res = float(np.sum((y - fitted) ** 2))
    ss_tot = float(np.sum((y - y_mean) ** 2))
    if ss_tot == 0.0:
        r_squared = 1.0 if ss_res == 0.0 else 0.0
        p_value = None
        significant = None
    else:
        r_squared = 1.0 - ss_res / ss_tot
        if ss_res == 0.0:
            p_value = 0.0
            significant = True
        else:
            df = n - 2
            standard_error = math.sqrt((ss_res / df) / x_var)
            t_stat = slope / standard_error if standard_error > 0 else math.inf
            p_value = student_t_two_sided_pvalue(t_stat, df)
            significant = bool(p_value < 0.05)
    return {
        **base,
        "available": True,
        "reason": None,
        "slope_per_year": slope,
        "intercept": intercept,
        "r_squared": r_squared,
        "p_value": p_value,
        "statistically_significant": significant,
        "test": "two-sided t test on OLS slope, H0: slope = 0",
        "x_axis": "actual observation date in decimal years",
        "note": "significance is reported only when the test is valid; it does not establish causation",
    }


__all__ = [
    "AREA_ABS_TOLERANCE_M2",
    "AREA_REL_TOLERANCE",
    "CategoricalAccumulator",
    "GRID_TOLERANCE",
    "MAX_CLASSES",
    "MIN_TREND_OBSERVATIONS",
    "PERCENTAGE_NODATA",
    "RasterMeta",
    "TEMPORAL_ALGORITHM_VERSION",
    "TemporalAnalysisError",
    "check_raster_compatibility",
    "class_index_lookup",
    "class_summary",
    "difference_window",
    "geodesic_row_areas",
    "linear_trend",
    "median_value",
    "normalise_class_schema",
    "pixel_area_provider",
    "reconcile_areas",
    "regularized_incomplete_beta",
    "student_t_two_sided_pvalue",
    "valid_mask",
    "validate_numeric_band",
]
