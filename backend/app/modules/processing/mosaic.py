"""Windowed multi-asset mosaic planning and composition (Mission 022).

A mosaic combines several north-up rasters that share one CRS, one pixel grid
and one sample type into one logical raster. The implementation reads only the
source windows that intersect the output window, so peak memory is bounded by
one output window plus one source window per source.

Explicit rules:

- CRS, pixel size and pixel-grid alignment are checked; nothing is assumed.
- The output extent is the union of the source extents on the common grid.
- The overlap policy is explicit: ``first``/``priority``, ``last``, ``min``,
  ``max`` or ``mean``. ``mean`` is refused for integer or non-continuous data so
  a categorical raster is never averaged silently.
- Each source keeps its own NoData value; all are mapped to one explicit output
  NoData value. A pixel with no valid source becomes the output NoData value.
- Source pixels are never resampled or shifted. Misaligned grids are refused.

Virtual mosaic: `MosaicPlan` records the source extents and grid; a caller can
use `plan.intersecting_sources(window)` to select only the sources needed for a
window without materialising the full mosaic. This module is the basis for both
a physical mosaic output and a future virtual/on-demand read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Protocol

import numpy as np

from app.modules.ingestion.pixels import PixelAccessError, PixelBlock

POLICIES = ("first", "priority", "last", "min", "max", "mean")
GRID_TOLERANCE = 1e-6


class MosaicError(PixelAccessError):
    """A mosaic request that cannot be answered without inventing data."""


def _fail(code: str, message: str, **details: Any) -> MosaicError:
    return MosaicError(code, message, details or None)


class MosaicInput(Protocol):
    """The part of ProcessingInput the mosaic needs."""

    asset_id: str
    crs_srid: int
    origin: tuple[float, float] | None
    pixel_size: tuple[float, float] | None
    width: int
    height: int
    bands: int
    dtype: str
    nodata: float | None

    def read(
        self,
        column: int,
        row: int,
        width: int,
        height: int,
        *,
        level: int = 0,
        bands: tuple[int, ...] | None = None,
    ) -> PixelBlock: ...


@dataclass(frozen=True, slots=True)
class SourceExtent:
    asset_id: str
    column_offset: int
    row_offset: int
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class MosaicPlan:
    sources: tuple[MosaicInput, ...]
    extents: tuple[SourceExtent, ...]
    crs_srid: int
    origin: tuple[float, float]
    pixel_size: tuple[float, float]
    width: int
    height: int
    bands: int
    dtype: str
    output_nodata: float
    policy: str
    continuous: bool
    coverage_complete: bool

    def intersecting_sources(self, column: int, row: int, width: int, height: int) -> list[int]:
        """Indexes of sources whose rectangle intersects an output window."""
        result: list[int] = []
        for index, extent in enumerate(self.extents):
            if (
                extent.column_offset < column + width
                and extent.column_offset + extent.width > column
                and extent.row_offset < row + height
                and extent.row_offset + extent.height > row
            ):
                result.append(index)
        return result


@dataclass(slots=True)
class MosaicWindow:
    column: int
    row: int
    width: int
    height: int
    data: np.ndarray  # (height, width, bands)
    overlap_pixels: int
    covered_pixels: int
    uncovered_pixels: int
    contributing_sources: tuple[str, ...]

    def describe(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "row": self.row,
            "width": self.width,
            "height": self.height,
            "overlap_pixels": self.overlap_pixels,
            "covered_pixels": self.covered_pixels,
            "uncovered_pixels": self.uncovered_pixels,
            "contributing_sources": list(self.contributing_sources),
        }


def _grid_offset(origin: float, ref_origin: float, pixel: float) -> int:
    value = (origin - ref_origin) / pixel
    rounded = int(round(value))
    if abs(value - rounded) > GRID_TOLERANCE:
        raise _fail(
            "MOSAIC_GRID_MISALIGNED",
            "the source pixel grid is not aligned with the reference grid",
            offset_pixels=value,
            residual_pixels=abs(value - rounded),
        )
    return rounded


def _coverage_complete(boxes: list[tuple[int, int, int, int]]) -> bool:
    """Whether the union of integer pixel boxes covers their bounding box."""
    from shapely.geometry import box
    from shapely.ops import unary_union

    if not boxes:
        return False
    union = unary_union([box(*item) for item in boxes])
    min_col = min(item[0] for item in boxes)
    min_row = min(item[1] for item in boxes)
    max_col = max(item[2] for item in boxes)
    max_row = max(item[3] for item in boxes)
    target = box(min_col, min_row, max_col, max_row)
    return bool(union.covers(target))


def _resolve_nodata(
    sources: Iterable[MosaicInput], explicit: float | None, dtype: str
) -> float:
    if explicit is not None:
        return float(explicit)
    for source in sources:
        if source.nodata is not None:
            return float(source.nodata)
    raise _fail(
        "MOSAIC_NODATA_REQUIRED",
        "no source declares a NoData value; pass output_nodata explicitly so invalid pixels are never confused with measurements",
        dtype=dtype,
    )


def plan_mosaic(
    sources: Iterable[MosaicInput],
    *,
    policy: str = "first",
    output_nodata: float | None = None,
    continuous: bool = False,
) -> MosaicPlan:
    """Validate sources and compute the deterministic output grid."""
    items = tuple(sources)
    if not items:
        raise _fail("MOSAIC_NO_SOURCES", "a mosaic needs at least one source")
    if policy not in POLICIES:
        raise _fail(
            "MOSAIC_POLICY_INVALID",
            f"unknown overlap policy {policy!r}; use one of {', '.join(POLICIES)}",
            policy=policy,
        )
    first = items[0]
    if first.origin is None or first.pixel_size is None:
        raise _fail(
            "MOSAIC_GEOREFERENCE_MISSING",
            "a source has no stored origin and pixel size",
            asset_id=first.asset_id,
        )
    if first.crs_srid <= 0:
        raise _fail("MOSAIC_CRS_MISSING", "the source has no declared CRS")
    if first.pixel_size[0] <= 0 or first.pixel_size[1] >= 0:
        raise _fail(
            "MOSAIC_ORIENTATION_UNSUPPORTED",
            "a mosaic requires north-up rasters with positive x and negative y pixel size",
            pixel_size=list(first.pixel_size),
        )
    dtype = str(first.dtype)
    if policy == "mean":
        if not dtype.startswith("float"):
            raise _fail(
                "MOSAIC_MEAN_REQUIRES_FLOAT",
                "mean overlap needs a floating-point sample type; it is refused for integer rasters",
                dtype=dtype,
            )
        if not continuous:
            raise _fail(
                "MOSAIC_MEAN_REQUIRES_CONTINUOUS",
                "mean overlap requires continuous=true; categorical rasters are never averaged",
            )

    for source in items:
        if source.origin is None or source.pixel_size is None:
            raise _fail(
                "MOSAIC_GEOREFERENCE_MISSING",
                "a source has no stored origin and pixel size",
                asset_id=source.asset_id,
            )
        if source.crs_srid != first.crs_srid:
            raise _fail(
                "MOSAIC_CRS_MISMATCH",
                "sources do not share one CRS; reproject or split the mosaic",
                expected=first.crs_srid,
                actual=source.crs_srid,
                asset_id=source.asset_id,
            )
        if any(
            abs(source.pixel_size[i] - first.pixel_size[i])
            > 1e-9 * max(1.0, abs(first.pixel_size[i]))
            for i in range(2)
        ):
            raise _fail(
                "MOSAIC_RESOLUTION_MISMATCH",
                "sources do not share one pixel size; resample explicitly first",
                expected=list(first.pixel_size),
                actual=list(source.pixel_size),
                asset_id=source.asset_id,
            )
        if source.bands != first.bands:
            raise _fail(
                "MOSAIC_BANDS_MISMATCH",
                "sources have different band counts",
                expected=first.bands,
                actual=source.bands,
                asset_id=source.asset_id,
            )
        if str(source.dtype) != dtype:
            raise _fail(
                "MOSAIC_DTYPE_MISMATCH",
                "sources have different sample types",
                expected=dtype,
                actual=str(source.dtype),
                asset_id=source.asset_id,
            )

    pixel_x, pixel_y = float(first.pixel_size[0]), float(first.pixel_size[1])
    col_offsets: list[int] = []
    row_offsets: list[int] = []
    for source in items:
        col_offsets.append(_grid_offset(source.origin[0], first.origin[0], pixel_x))
        row_offsets.append(_grid_offset(source.origin[1], first.origin[1], pixel_y))

    min_col_offset = min(0, *col_offsets)
    min_row_offset = min(0, *row_offsets)
    max_col_offset = max(
        col_offsets[i] + int(items[i].width) for i in range(len(items))
    )
    max_row_offset = max(
        row_offsets[i] + int(items[i].height) for i in range(len(items))
    )
    width = max_col_offset - min_col_offset
    height = max_row_offset - min_row_offset
    origin = (
        float(first.origin[0]) + min_col_offset * pixel_x,
        float(first.origin[1]) + min_row_offset * pixel_y,
    )
    extents = tuple(
        SourceExtent(
            asset_id=str(items[i].asset_id),
            column_offset=col_offsets[i] - min_col_offset,
            row_offset=row_offsets[i] - min_row_offset,
            width=int(items[i].width),
            height=int(items[i].height),
        )
        for i in range(len(items))
    )
    boxes = [
        (
            extent.column_offset,
            extent.row_offset,
            extent.column_offset + extent.width,
            extent.row_offset + extent.height,
        )
        for extent in extents
    ]
    nodata = _resolve_nodata(items, output_nodata, dtype)
    return MosaicPlan(
        sources=items,
        extents=extents,
        crs_srid=int(first.crs_srid),
        origin=origin,
        pixel_size=(pixel_x, pixel_y),
        width=int(width),
        height=int(height),
        bands=int(first.bands),
        dtype=dtype,
        output_nodata=nodata,
        policy=policy,
        continuous=bool(continuous),
        coverage_complete=_coverage_complete(boxes),
    )


def _valid_mask(data: np.ndarray, nodata: float | None) -> np.ndarray:
    valid = np.ones(data.shape, dtype=bool)
    if np.issubdtype(data.dtype, np.floating):
        valid &= ~np.isnan(data)
    if nodata is not None and not (isinstance(nodata, float) and np.isnan(nodata)):
        valid &= data != nodata
    return valid


def read_mosaic_window(
    plan: MosaicPlan,
    *,
    column: int,
    row: int,
    width: int,
    height: int,
) -> MosaicWindow:
    """Read one output window, sampling only intersecting sources."""
    if width <= 0 or height <= 0:
        raise _fail("MOSAIC_WINDOW_INVALID", "a mosaic window must have positive size")
    if column < 0 or row < 0 or column + width > plan.width or row + height > plan.height:
        raise _fail(
            "MOSAIC_WINDOW_OUT_OF_BOUNDS",
            "the mosaic window lies outside the mosaic",
            column=column,
            row=row,
            width=width,
            height=height,
            mosaic_width=plan.width,
            mosaic_height=plan.height,
        )
    out_dtype = np.dtype(plan.dtype)
    if plan.policy == "mean":
        accumulator = np.zeros((height, width, plan.bands), dtype=np.float64)
        counts = np.zeros((height, width, plan.bands), dtype=np.int64)
        result = np.full(
            (height, width, plan.bands), plan.output_nodata, dtype=out_dtype
        )
    else:
        result = np.full(
            (height, width, plan.bands), plan.output_nodata, dtype=out_dtype
        )
        counts = np.zeros((height, width, plan.bands), dtype=np.int64)

    contributing: set[str] = set()
    for index in plan.intersecting_sources(column, row, width, height):
        source = plan.sources[index]
        extent = plan.extents[index]
        # Intersection of the source rectangle and the output window, in
        # output pixel coordinates.
        start_col = max(column, extent.column_offset)
        start_row = max(row, extent.row_offset)
        end_col = min(column + width, extent.column_offset + extent.width)
        end_row = min(row + height, extent.row_offset + extent.height)
        if start_col >= end_col or start_row >= end_row:
            continue
        source_col = start_col - extent.column_offset
        source_row = start_row - extent.row_offset
        block = source.read(
            source_col,
            source_row,
            end_col - start_col,
            end_row - start_row,
            bands=tuple(range(plan.bands)),
        )
        values = block.data
        valid = _valid_mask(values, block.nodata if block.nodata is not None else source.nodata)
        out_slice = (
            slice(start_row - row, end_row - row),
            slice(start_col - column, end_col - column),
        )
        target = result[out_slice]
        target_counts = counts[out_slice]
        contributing.add(extent.asset_id)
        if plan.policy == "mean":
            acc = accumulator[out_slice]
            acc[valid] += values[valid].astype(np.float64)
            target_counts[valid] += 1
        elif plan.policy in ("last",):
            target[valid] = values[valid]
            target_counts[valid] += 1
        elif plan.policy == "min":
            first_valid = valid & (target_counts == 0)
            target[first_valid] = values[first_valid]
            both = valid & (target_counts > 0)
            if both.any():
                target[both] = np.minimum(target[both], values[both])
            target_counts[valid] += 1
        elif plan.policy == "max":
            first_valid = valid & (target_counts == 0)
            target[first_valid] = values[first_valid]
            both = valid & (target_counts > 0)
            if both.any():
                target[both] = np.maximum(target[both], values[both])
            target_counts[valid] += 1
        else:  # first / priority
            empty = valid & (target_counts == 0)
            target[empty] = values[empty]
            target_counts[valid] += 1

    if plan.policy == "mean":
        filled = counts > 0
        result[filled] = (accumulator[filled] / counts[filled]).astype(out_dtype)

    any_band = (counts > 0).any(axis=2)
    overlap = int(np.count_nonzero((counts > 1).any(axis=2)))
    covered = int(np.count_nonzero(any_band))
    uncovered = int(any_band.size - covered)
    return MosaicWindow(
        column=column,
        row=row,
        width=width,
        height=height,
        data=result,
        overlap_pixels=overlap,
        covered_pixels=covered,
        uncovered_pixels=uncovered,
        contributing_sources=tuple(sorted(contributing)),
    )


__all__ = [
    "MosaicError",
    "MosaicInput",
    "MosaicPlan",
    "MosaicWindow",
    "POLICIES",
    "plan_mosaic",
    "read_mosaic_window",
]
