"""Window planning and statistics merging.

Two rules drive this module:

1. A processing operation works on bounded windows. The window size is a
   configuration value, validated here, and further bounded by the configured
   memory budget for the band count and sample type of the input.
2. Partial edge windows are normal. Every planner yields clipped windows at the
   right and bottom edges, never a window that reads past the raster.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterator

MIN_WINDOW = 16
MAX_WINDOW = 4096
MIN_BUDGET_BYTES = 4 * 1024 * 1024


class WindowPlanError(ValueError):
    """The requested window or budget cannot produce a valid plan."""


def validate_window_size(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise WindowPlanError("window size must be an integer")
    if value < MIN_WINDOW or value > MAX_WINDOW:
        raise WindowPlanError(
            f"window size must be between {MIN_WINDOW} and {MAX_WINDOW} pixels, got {value}"
        )
    return value


def validate_memory_budget(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < MIN_BUDGET_BYTES:
        raise WindowPlanError(
            f"the memory budget must be at least {MIN_BUDGET_BYTES} bytes"
        )
    return value


def effective_window(
    *,
    requested: int,
    bands: int,
    itemsize: int,
    budget_bytes: int,
    decode_overhead: int = 2,
) -> tuple[int, str]:
    """The window actually used, and why.

    The budget covers the decoded window array plus the operation's working
    copy; the factor accounts for that copy. The smallest permissible window is
    16 pixels. When even that does not fit the budget, the caller must refuse the
    job rather than exceed the budget.
    """
    validate_window_size(requested)
    validate_memory_budget(budget_bytes)
    if bands <= 0 or itemsize <= 0:
        raise WindowPlanError("bands and itemsize must be positive")
    per_pixel = bands * itemsize * max(decode_overhead, 2)
    affordable = int(math.floor(math.sqrt(budget_bytes / per_pixel)))
    if affordable < MIN_WINDOW:
        raise WindowPlanError(
            "the memory budget cannot hold the minimum window of "
            f"{MIN_WINDOW} x {MIN_WINDOW} pixels for {bands} band(s) of "
            f"{itemsize} bytes"
        )
    chosen = min(requested, affordable)
    if chosen == requested:
        return chosen, "configured window size fits the memory budget"
    return chosen, f"window reduced to {chosen} pixels by the memory budget"


@dataclass(frozen=True, slots=True)
class Window:
    column: int
    row: int
    width: int
    height: int

    @property
    def pixels(self) -> int:
        return self.width * self.height


def plan_windows(
    width: int, height: int, window: int, *, level: int = 0
) -> Iterator[Window]:
    """Yield clipped windows over a raster of `width` x `height` pixels."""
    if width <= 0 or height <= 0:
        raise WindowPlanError("the raster has no pixels")
    validate_window_size(window)
    for row in range(0, height, window):
        rows = min(window, height - row)
        for column in range(0, width, window):
            columns = min(window, width - column)
            yield Window(column=column, row=row, width=columns, height=rows)


def plan_rect_windows(
    width: int, height: int, column_step: int, row_step: int
) -> Iterator[Window]:
    """Yield rectangular windows, clipped at the right and bottom edges."""
    if width <= 0 or height <= 0:
        raise WindowPlanError("the raster has no pixels")
    if column_step <= 0 or row_step <= 0:
        raise WindowPlanError("window steps must be positive")
    for row in range(0, height, row_step):
        rows = min(row_step, height - row)
        for column in range(0, width, column_step):
            columns = min(column_step, width - column)
            yield Window(column=column, row=row, width=columns, height=rows)


def decode_shape(
    *,
    width: int,
    height: int,
    requested: int,
    block_width: int,
    block_height: int,
    bands: int,
    itemsize: int,
    budget_bytes: int,
) -> tuple[int, int, str]:
    """Choose window rows and columns that respect the source block grid.

    A TIFF strip decode produces a whole block, so reading a narrow window across
    a full-width strip decodes the strip again for every window. Aligning the
    window to block rows and widening the window up to the memory budget removes
    that read amplification without ever exceeding the budget.
    """
    validate_memory_budget(budget_bytes)
    if bands <= 0 or itemsize <= 0:
        raise WindowPlanError("bands and itemsize must be positive")
    rows = min(requested, block_height) if block_height > 0 else requested
    rows = max(1, rows)
    per_row = rows * bands * itemsize * 2
    affordable_columns = max(block_width, budget_bytes // max(1, per_row))
    columns = min(width, max(requested, affordable_columns))
    if block_width > 0:
        columns = min(width, max(block_width, (columns // block_width) * block_width))
    if columns * rows * bands * itemsize * 2 > budget_bytes:
        # A single block row is wider than the budget allows. Fall back to the
        # configured window, which `effective_window` has already bounded.
        return requested, requested, "source block row exceeds the budget; using square windows"
    note = (
        f"aligned to source blocks: {rows} rows by {columns} columns"
        if (rows, columns) != (requested, requested)
        else "configured window size fits the memory budget"
    )
    return rows, columns, note


def count_windows(width: int, height: int, window: int) -> int:
    validate_window_size(window)
    return math.ceil(width / window) * math.ceil(height / window)


@dataclass(slots=True)
class MergedBandStatistics:
    """Band statistics over many windows, merged without losing precision.

    Per-window mean and population variance come from the existing statistics
    code. Merging uses Chan et al.'s parallel update, so a raster with a large
    offset and a small spread keeps its digits.
    """

    band: int
    total: int = 0
    valid_count: int = 0
    nodata_count: int = 0
    minimum: float | None = None
    maximum: float | None = None
    mean: float | None = None
    m2: float = 0.0

    def add(self, *, total: int, valid: int, minimum: float | None, maximum: float | None,
            mean: float | None, stddev: float | None) -> None:
        self.total += total
        self.nodata_count += total - valid
        if valid == 0 or mean is None:
            return
        if minimum is not None:
            self.minimum = minimum if self.minimum is None else min(self.minimum, minimum)
        if maximum is not None:
            self.maximum = maximum if self.maximum is None else max(self.maximum, maximum)
        other_m2 = float((stddev or 0.0) ** 2) * valid
        if self.valid_count == 0:
            self.valid_count = valid
            self.mean = mean
            self.m2 = other_m2
            return
        total_n = self.valid_count + valid
        delta = mean - float(self.mean)
        self.mean = float(self.mean) + delta * valid / total_n
        self.m2 = (
            self.m2 + other_m2 + delta * delta * self.valid_count * valid / total_n
        )
        self.valid_count = total_n

    def describe(self) -> dict[str, object]:
        variance = self.m2 / self.valid_count if self.valid_count else None
        return {
            "band": self.band,
            "total": self.total,
            "valid": self.valid_count,
            "nodata": self.nodata_count,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "mean": self.mean,
            "stddev": math.sqrt(variance) if variance is not None and variance > 0 else (
                0.0 if variance is not None else None
            ),
        }


__all__ = [
    "MergedBandStatistics",
    "Window",
    "WindowPlanError",
    "count_windows",
    "decode_shape",
    "effective_window",
    "plan_rect_windows",
    "plan_windows",
    "validate_memory_budget",
    "validate_window_size",
]
