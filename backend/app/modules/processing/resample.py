"""Raster reprojection and resampling (Mission 022).

Reprojection is an explicit operation: the caller names the source CRS (from
the asset header) and the target CRS, the output resolution and, optionally, the
output extent. A transformation plan comes from `app.modules.crs.service`, which
refuses missing grids and ballpark fallbacks. Assigning a CRS tag without moving
coordinates is not done here; the output grid is a real coordinate transform.

Vertical datums are out of scope (V-02): vertical and compound CRSs are refused
rather than silently treated as horizontal. Horizontal transformations only.

Resampling methods and their intended use:

- ``nearest``: categorical and continuous data. No new values are invented.
- ``mode``: categorical data. The most frequent valid source value in the output
  pixel footprint; ties resolve to the smallest value, deterministically.
- ``average``: continuous data only. The mean of valid source pixels in the
  footprint; refused when ``categorical`` is true.
- ``bilinear``: continuous data only. Weighted mean of the four neighbouring
  source pixel centres around the transformed output centre. NoData neighbours
  are dropped and the remaining weights are renormalised; if no neighbour is
  valid, the output is NoData. Refused when ``categorical`` is true.

Cubic resampling is evaluated and deferred: it is neither implemented nor
claimed. The implementation is a windowed reference path intended for
correctness tests and modest synthetic rasters; it transforms output pixel
coordinates with NumPy and pyproj, and reads bounded source windows. It is not a
performance replacement for GDAL for very large rasters.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from pyproj import CRS

from app.modules.crs.service import IDENTITY, TransformPlan, identify, plan_transformation
from app.modules.ingestion.pixels import PixelAccessError, PixelBlock

METHODS = ("nearest", "bilinear", "average", "mode")
CATEGORICAL_METHODS = ("nearest", "mode")
CONTINUOUS_METHODS = ("nearest", "bilinear", "average", "mode")


class ReprojectionError(PixelAccessError):
    """A reprojection or resampling request that cannot be answered safely."""


def _fail(code: str, message: str, **details: Any) -> ReprojectionError:
    return ReprojectionError(code, message, details or None)


def _has_vertical_component(srid: int) -> bool:
    try:
        crs = CRS.from_epsg(int(srid))
    except Exception:  # noqa: BLE001 - an unknown CRS is refused elsewhere
        return False
    if crs.is_vertical:
        return True
    try:
        return any(sub.is_vertical for sub in crs.sub_crs_list)
    except Exception:  # noqa: BLE001
        return False


@dataclass(frozen=True, slots=True)
class ReprojectionPlan:
    source_srid: int
    target_srid: int
    transform: TransformPlan
    inverse: Any  # pyproj Transformer, target -> source
    origin: tuple[float, float]
    pixel_size: tuple[float, float]
    width: int
    height: int
    method: str
    categorical: bool
    nodata: float
    continuous: bool = True

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        left = self.origin[0]
        top = self.origin[1]
        right = left + self.width * self.pixel_size[0]
        bottom = top + self.height * self.pixel_size[1]
        return left, bottom, right, top

    def describe(self) -> dict[str, Any]:
        plan = self.transform.describe()
        return {
            "source_crs": f"EPSG:{self.source_srid}",
            "target_crs": f"EPSG:{self.target_srid}",
            "transformation": plan,
            "origin": list(self.origin),
            "pixel_size": list(self.pixel_size),
            "width": self.width,
            "height": self.height,
            "bounds": list(self.bounds),
            "method": self.method,
            "categorical": self.categorical,
            "nodata": self.nodata,
        }


def _transform_bounds(transformer: Any, bounds: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    from pyproj import Transformer

    if isinstance(transformer, Transformer):
        left, bottom, right, top = transformer.transform_bounds(
            bounds[0], bounds[1], bounds[2], bounds[3], densify_pts=21
        )
    else:
        left, bottom, right, top = transformer.transform_bounds(
            bounds[0], bounds[1], bounds[2], bounds[3], densify_pts=21
        )
    if not all(math.isfinite(value) for value in (left, bottom, right, top)):
        raise _fail(
            "REPROJECTION_BOUNDS_INVALID",
            "the source extent does not transform to a finite target extent",
            source_bounds=list(bounds),
        )
    return float(left), float(bottom), float(right), float(top)


def plan_reprojection(
    source: Any,
    *,
    target_srid: int,
    resolution: tuple[float, float],
    extent: tuple[float, float, float, float] | None = None,
    method: str = "nearest",
    categorical: bool = True,
    output_nodata: float | None = None,
) -> ReprojectionPlan:
    """Validate the request and compute the output grid. No pixels are read."""
    if source.origin is None or source.pixel_size is None:
        raise _fail(
            "REPROJECTION_GEOREFERENCE_MISSING",
            "the source has no stored origin and pixel size",
        )
    if source.crs_srid is None or int(source.crs_srid) <= 0:
        raise _fail("REPROJECTION_SOURCE_CRS_MISSING", "the source has no declared CRS")
    if not isinstance(target_srid, int) or isinstance(target_srid, bool) or target_srid <= 0:
        raise _fail("REPROJECTION_TARGET_CRS_INVALID", "target_srid must be a positive EPSG code")
    target = identify(target_srid)
    if not target.identified:
        raise _fail(
            "REPROJECTION_TARGET_CRS_INVALID",
            target.reason or f"EPSG:{target_srid} is not a known CRS",
        )
    if _has_vertical_component(int(source.crs_srid)) or _has_vertical_component(target_srid):
        raise _fail(
            "REPROJECTION_VERTICAL_NOT_SUPPORTED",
            "vertical or compound CRS conversion is blocked by V-02; horizontal reprojection only",
        )
    if method not in METHODS:
        raise _fail(
            "REPROJECTION_METHOD_INVALID",
            f"unknown resampling method {method!r}; use one of {', '.join(METHODS)}",
            method=method,
        )
    if categorical and method not in CATEGORICAL_METHODS:
        raise _fail(
            "REPROJECTION_CATEGORICAL_METHOD",
            f"{method} interpolates values and is refused for categorical data; "
            "use nearest or mode",
            method=method,
        )
    if not categorical and method not in CONTINUOUS_METHODS:
        raise _fail("REPROJECTION_METHOD_INVALID", f"method {method!r} is not supported")
    if (
        not isinstance(resolution, (list, tuple))
        or len(resolution) != 2
        or any(not isinstance(item, (int, float)) or isinstance(item, bool) or item <= 0 for item in resolution)
    ):
        raise _fail(
            "REPROJECTION_RESOLUTION_INVALID",
            "resolution must be two positive numbers in target CRS units",
        )
    source_srid = int(source.crs_srid)
    if source_srid != target_srid and source.pixel_size[0] <= 0:
        pass  # orientation is handled from the stored transform below
    transform = plan_transformation(identify(source_srid), target_srid)
    if not transform.executable:
        raise _fail(
            "REPROJECTION_TRANSFORM_REFUSED",
            transform.reason or "the transformation plan was refused",
            detail=transform.describe(),
        )
    if transform.status == IDENTITY:
        forward = None
        inverse = None
    else:
        forward = transform.transformer
        # Build the reverse transform from the same PROJ resources and refuse
        # any missing grid or ballpark fallback. pyproj's Transformer has no
        # `.inverse` attribute, so the reverse group is inspected explicitly.
        from pyproj import Transformer
        from pyproj.exceptions import CRSError
        from pyproj.transformer import TransformerGroup

        try:
            reverse_group = TransformerGroup(
                CRS.from_epsg(target_srid), CRS.from_epsg(source_srid),
                always_xy=True, allow_ballpark=False,
            )
        except CRSError as error:
            raise _fail(
                "REPROJECTION_INVERSE_UNAVAILABLE",
                f"the reverse transformation could not be planned: {error}",
            ) from None
        if not reverse_group.best_available or not reverse_group.transformers:
            raise _fail(
                "REPROJECTION_INVERSE_UNAVAILABLE",
                "no reverse transformation is available without a missing grid or ballpark fallback",
            )
        candidate = reverse_group.transformers[0]
        missing = [
            grid
            for grid in (getattr(candidate, "grids", ()) or ())
            if not getattr(grid, "available", True)
        ]
        if missing:
            raise _fail(
                "REPROJECTION_INVERSE_UNAVAILABLE",
                "the reverse transformation needs an unavailable grid",
                grids=[getattr(grid, "name", str(grid)) for grid in missing],
            )
        inverse = candidate

    width = int(source.width)
    height = int(source.height)
    origin_x, origin_y = float(source.origin[0]), float(source.origin[1])
    pixel_x, pixel_y = float(source.pixel_size[0]), float(source.pixel_size[1])
    if pixel_x <= 0 or pixel_y >= 0:
        raise _fail(
            "REPROJECTION_ORIENTATION_UNSUPPORTED",
            "reprojection requires a north-up raster with positive x and negative y pixel size",
        )
    left = origin_x
    right = origin_x + width * pixel_x
    top = origin_y
    bottom = origin_y + height * pixel_y
    resolved_extent = extent
    if resolved_extent is None:
        if forward is not None:
            resolved_extent = _transform_bounds(forward, (left, bottom, right, top))
        else:
            resolved_extent = (left, bottom, right, top)
    else:
        if (
            not isinstance(resolved_extent, (list, tuple))
            or len(resolved_extent) != 4
            or any(not isinstance(item, (int, float)) or isinstance(item, bool) for item in resolved_extent)
            or resolved_extent[0] >= resolved_extent[2]
            or resolved_extent[1] >= resolved_extent[3]
        ):
            raise _fail(
                "REPROJECTION_EXTENT_INVALID",
                "extent must be [minx, miny, maxx, maxy] in the target CRS",
            )
    res_x, res_y = float(resolution[0]), float(resolution[1])
    min_x, min_y, max_x, max_y = (float(value) for value in resolved_extent)
    out_width = int(math.floor((max_x - min_x) / res_x + 1e-9))
    out_height = int(math.floor((max_y - min_y) / res_y + 1e-9))
    if out_width <= 0 or out_height <= 0:
        raise _fail("REPROJECTION_EMPTY_OUTPUT", "the requested output grid has no pixels")
    out_origin = (min_x, min_y + out_height * res_y)
    dtype = str(source.dtype)
    if output_nodata is not None:
        nodata = float(output_nodata)
    elif source.nodata is not None:
        nodata = float(source.nodata)
    else:
        raise _fail(
            "REPROJECTION_NODATA_REQUIRED",
            "the source declares no NoData; pass output_nodata explicitly so invalid pixels are never confused with measurements",
            dtype=dtype,
        )
    return ReprojectionPlan(
        source_srid=source_srid,
        target_srid=target_srid,
        transform=transform,
        inverse=inverse,
        origin=out_origin,
        pixel_size=(res_x, -res_y),
        width=out_width,
        height=out_height,
        method=method,
        categorical=bool(categorical),
        nodata=nodata,
    )


def _source_pixel_coords(
    plan: ReprojectionPlan,
    source: Any,
    columns: np.ndarray,
    rows: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Map output pixel centres to fractional source pixel coordinates.

    Returns ``col`` and ``row`` where an integer value is a source pixel index
    and the fraction is the position between pixel centres.
    """
    xs = plan.origin[0] + (columns + 0.5) * plan.pixel_size[0]
    ys = plan.origin[1] + (rows + 0.5) * plan.pixel_size[1]
    if plan.inverse is not None:
        tx, ty = plan.inverse.transform(xs, ys)
        tx = np.asarray(tx, dtype=np.float64)
        ty = np.asarray(ty, dtype=np.float64)
    else:
        tx, ty = np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.float64)
    src_x, src_y = float(source.origin[0]), float(source.origin[1])
    px_x, px_y = float(source.pixel_size[0]), float(source.pixel_size[1])
    col = (tx - src_x) / px_x - 0.5
    row = (ty - src_y) / px_y - 0.5
    return col, row


def _valid_values(data: np.ndarray, nodata: float | None) -> np.ndarray:
    valid = np.ones(data.shape, dtype=bool)
    if np.issubdtype(data.dtype, np.floating):
        valid &= ~np.isnan(data)
    if nodata is not None and not (isinstance(nodata, float) and np.isnan(nodata)):
        valid &= data != nodata
    return valid


def _read_window_safe(
    source: Any, column: int, row: int, width: int, height: int
) -> PixelBlock | None:
    if width <= 0 or height <= 0:
        return None
    if column >= source.width or row >= source.height:
        return None
    column = max(0, column)
    row = max(0, row)
    width = min(width, source.width - column)
    height = min(height, source.height - row)
    if width <= 0 or height <= 0:
        return None
    return source.read(column, row, width, height)


def reproject_window(
    plan: ReprojectionPlan,
    source: Any,
    *,
    column: int,
    row: int,
    width: int,
    height: int,
    return_mask: bool = False,
) -> np.ndarray | tuple[np.ndarray, np.ndarray]:
    """Reproject one output window. Returns an array (height, width, bands).

    With ``return_mask=True`` also returns a boolean array of the same shape:
    True where the output pixel was sampled from valid source pixels. The mask
    is computed from source coordinates and NoData, never from comparing the
    output value with NoData, so a valid interpolated value that happens to
    equal the NoData number stays valid.
    """
    if width <= 0 or height <= 0:
        raise _fail("REPROJECTION_WINDOW_INVALID", "a window must have positive size")
    if column < 0 or row < 0 or column + width > plan.width or row + height > plan.height:
        raise _fail(
            "REPROJECTION_WINDOW_OUT_OF_BOUNDS",
            "the window lies outside the output grid",
            column=column,
            row=row,
            width=width,
            height=height,
            output_width=plan.width,
            output_height=plan.height,
        )
    out_dtype = np.dtype(str(source.dtype))
    out = np.full((height, width, int(source.bands)), plan.nodata, dtype=out_dtype)
    cols, rows = np.meshgrid(
        np.arange(column, column + width, dtype=np.float64),
        np.arange(row, row + height, dtype=np.float64),
    )
    source_cols, source_rows = _source_pixel_coords(plan, source, cols, rows)

    if plan.method == "nearest":
        nearest_col = np.floor(source_cols + 0.5).astype(np.int64)
        nearest_row = np.floor(source_rows + 0.5).astype(np.int64)
        inside = (
            np.isfinite(source_cols)
            & np.isfinite(source_rows)
            & (nearest_col >= 0)
            & (nearest_col < source.width)
            & (nearest_row >= 0)
            & (nearest_row < source.height)
        )
        if not inside.any():
            if return_mask:
                return out, np.zeros((height, width, int(source.bands)), dtype=bool)
            return out
        min_col = int(nearest_col[inside].min())
        max_col = int(nearest_col[inside].max())
        min_row = int(nearest_row[inside].min())
        max_row = int(nearest_row[inside].max())
        block = _read_window_safe(
            source, min_col, min_row, max_col - min_col + 1, max_row - min_row + 1
        )
        if block is None:
            if return_mask:
                return out, np.zeros((height, width, int(source.bands)), dtype=bool)
            return out
        local_col = nearest_col - min_col
        local_row = nearest_row - min_row
        # Out-of-bounds coordinates have inside=False, but NumPy fancy indexing
        # evaluates every index; clip them to the block before masking.
        safe_col = np.clip(local_col, 0, block.data.shape[1] - 1)
        safe_row = np.clip(local_row, 0, block.data.shape[0] - 1)
        sampled = block.data[safe_row, safe_col, :]
        src_nodata = source.nodata if block.nodata is None else block.nodata
        valid = inside[:, :, None] & _valid_values(sampled, src_nodata)
        out = np.where(valid, sampled, np.array(plan.nodata, dtype=out_dtype))
        if return_mask:
            return out, valid
        return out

    if plan.method == "bilinear":
        # Sample the four source neighbours around every output pixel centre.
        base_col = np.floor(source_cols).astype(np.int64)
        base_row = np.floor(source_rows).astype(np.int64)
        frac_col = source_cols - base_col
        frac_row = source_rows - base_row
        finite = np.isfinite(source_cols) & np.isfinite(source_rows)
        total = np.zeros((height, width, int(source.bands)), dtype=np.float64)
        weight_sum = np.zeros((height, width, int(source.bands)), dtype=np.float64)
        for dc, tc in ((0, 1.0 - frac_col), (1, frac_col)):
            for dr, tr in ((0, 1.0 - frac_row), (1, frac_row)):
                c = base_col + dc
                r = base_row + dr
                weight = tc * tr
                inside = finite & (c >= 0) & (c < source.width) & (r >= 0) & (r < source.height)
                if not inside.any():
                    continue
                min_c = int(c[inside].min())
                max_c = int(c[inside].max())
                min_r = int(r[inside].min())
                max_r = int(r[inside].max())
                block = _read_window_safe(
                    source, min_c, min_r, max_c - min_c + 1, max_r - min_r + 1
                )
                if block is None:
                    continue
                src_nodata = source.nodata if block.nodata is None else block.nodata
                sampled = np.zeros((height, width, int(source.bands)), dtype=np.float64)
                valid = np.zeros((height, width, int(source.bands)), dtype=bool)
                local_c = c[inside] - min_c
                local_r = r[inside] - min_r
                values = block.data[local_r, local_c, :]
                valid[inside] = _valid_values(values, src_nodata)
                sampled[inside] = values.astype(np.float64)
                weights = np.where(valid, weight[:, :, None], 0.0)
                total += sampled * weights
                weight_sum += weights
        ok = weight_sum > 0
        result = np.full((height, width, int(source.bands)), plan.nodata, dtype=np.float64)
        result[ok] = total[ok] / weight_sum[ok]
        if return_mask:
            return result.astype(out_dtype), ok
        return result.astype(out_dtype)

    # average / mode: read the footprint of each output pixel.
    src_px_x, src_px_y = float(source.pixel_size[0]), float(source.pixel_size[1])
    out_px_x, out_px_y = plan.pixel_size[0], plan.pixel_size[1]
    valid_out = np.zeros((height, width, int(source.bands)), dtype=bool)
    half = 0.5
    for out_row in range(height):
        for out_col in range(width):
            out_x = plan.origin[0] + (column + out_col + half) * out_px_x
            out_y = plan.origin[1] + (row + out_row + half) * out_px_y
            corners = np.array(
                [
                    [out_x - out_px_x / 2, out_y - out_px_y / 2],
                    [out_x + out_px_x / 2, out_y - out_px_y / 2],
                    [out_x + out_px_x / 2, out_y + out_px_y / 2],
                    [out_x - out_px_x / 2, out_y + out_px_y / 2],
                ],
                dtype=np.float64,
            )
            if plan.inverse is not None:
                tx, ty = plan.inverse.transform(corners[:, 0], corners[:, 1])
                tx = np.asarray(tx, dtype=np.float64)
                ty = np.asarray(ty, dtype=np.float64)
            else:
                tx, ty = corners[:, 0], corners[:, 1]
            if not (np.isfinite(tx).all() and np.isfinite(ty).all()):
                continue
            c_min = int(math.floor((float(tx.min()) - float(source.origin[0])) / src_px_x))
            c_max = int(math.ceil((float(tx.max()) - float(source.origin[0])) / src_px_x)) - 1
            # Pixel rows run from north to south because pixel_y is negative.
            row_coord_min = (float(ty.max()) - float(source.origin[1])) / src_px_y
            row_coord_max = (float(ty.min()) - float(source.origin[1])) / src_px_y
            r_min = int(math.floor(row_coord_min))
            r_max = int(math.ceil(row_coord_max)) - 1
            block = _read_window_safe(
                source, c_min, r_min, c_max - c_min + 1, r_max - r_min + 1
            )
            if block is None:
                continue
            src_nodata = source.nodata if block.nodata is None else block.nodata
            values = block.data
            for band in range(int(source.bands)):
                band_values = values[:, :, band]
                valid = _valid_values(band_values, src_nodata)
                if not valid.any():
                    continue
                valid_out[out_row, out_col, band] = True
                if plan.method == "average":
                    if np.issubdtype(out_dtype, np.integer):
                        raise _fail(
                            "REPROJECTION_AVERAGE_REQUIRES_FLOAT",
                            "average resampling needs a floating-point output type",
                        )
                    out[out_row, out_col, band] = out_dtype.type(
                        float(band_values[valid].astype(np.float64).mean())
                    )
                else:  # mode
                    selected = band_values[valid]
                    uniques, counts = np.unique(selected, return_counts=True)
                    # np.unique sorts ascending; argmax returns the first
                    # maximum, so ties resolve to the smallest value.
                    out[out_row, out_col, band] = uniques[int(np.argmax(counts))]
    if return_mask:
        return out, valid_out
    return out


__all__ = [
    "METHODS",
    "ReprojectionError",
    "ReprojectionPlan",
    "plan_reprojection",
    "reproject_window",
]
