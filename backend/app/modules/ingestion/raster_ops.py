"""Raster operations: windowed statistics and simple masking.

The operation set is deliberately small. It answers what an ingestion review
needs to know about a raster before it is registered: how many valid pixels there
are, their range, their mean and their spread. Everything is computed from the
decoded window, nothing is resampled, and no value is invented.

All statistics are computed in float64 and are deterministic for a given window:
the same bytes give the same numbers on every platform. `stddev` is the
population standard deviation (divisor N), which is what a raster summary means
when the whole window is the population. A caller that needs a sample estimate
must compute it from `valid_count` and `sum_of_squares`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

import numpy as np

from app.modules.ingestion.pixels import PixelAccessError, PixelBlock, RasterPixels


@dataclass(slots=True)
class BandStatistics:
    band: int
    total: int
    valid_count: int
    nodata_count: int
    minimum: float | None
    maximum: float | None
    mean: float | None
    stddev: float | None
    sum: float | None
    sum_of_squares: float | None

    def describe(self) -> dict[str, Any]:
        return {
            "band": self.band,
            "total": self.total,
            "valid": self.valid_count,
            "nodata": self.nodata_count,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "mean": self.mean,
            "stddev": self.stddev,
            "sum": self.sum,
            "sum_of_squares": self.sum_of_squares,
        }


def _resolve_backend(backend: str | None) -> str:
    """Pick the statistics backend, never by surprise.

    The default comes from `TERRAMAP_RASTER_STATISTICS_BACKEND`, which defaults to
    `numpy`. A request for `rust` that cannot be served raises; it does not fall
    back, because a silent fallback would make a report of the chosen engine
    untrue.
    """
    if backend is None:
        from app.modules.ingestion.accelerator import backend_name

        return backend_name()
    if backend not in ("numpy", "rust"):
        raise PixelAccessError(
            "RASTER_STATISTICS_BACKEND_INVALID",
            f"unknown statistics backend {backend!r}; use 'numpy' or 'rust'",
            {"backend": backend},
        )
    return backend


def _rust():
    from app.modules.ingestion import accelerator

    return accelerator


def _masked(values: np.ndarray, nodata: float | None, ignore_nodata: bool) -> np.ndarray:
    """A flat float64 array with the invalid samples removed.

    NaN is never a measurement, whether or not a NoData value is declared and
    whether or not NoData is kept. Mission 018 found that a declared NoData
    value bypassed the NaN filter in the NumPy reference path.
    """
    flat = np.asarray(values, dtype=np.float64).ravel()
    flat = flat[~np.isnan(flat)]
    if not ignore_nodata or nodata is None or np.isnan(nodata):
        return flat
    return flat[flat != nodata]


def band_statistics(
    values: np.ndarray,
    *,
    band: int = 0,
    nodata: float | None = None,
    ignore_nodata: bool = True,
    backend: str | None = None,
) -> BandStatistics:
    """Statistics for one band of a decoded array."""
    if _resolve_backend(backend) == "rust":
        return _rust().rust_band_statistics(
            values, band=band, nodata=nodata, ignore_nodata=ignore_nodata
        )
    flat = np.asarray(values).ravel()
    total = int(flat.size)
    kept = _masked(values, nodata, ignore_nodata)
    valid = int(kept.size)
    nodata_count = total - valid
    if valid == 0:
        return BandStatistics(
            band=band,
            total=total,
            valid_count=0,
            nodata_count=nodata_count,
            minimum=None,
            maximum=None,
            mean=None,
            stddev=None,
            sum=None,
            sum_of_squares=None,
        )
    total_sum = float(kept.sum())
    mean = total_sum / valid
    sum_of_squares = float(np.square(kept).sum())
    variance = sum_of_squares / valid - mean * mean
    # Two-pass correction: the one-pass form loses digits when the mean is large
    # relative to the spread, and a raster of coordinates can be exactly that.
    if valid > 1:
        centred = float(np.square(kept - mean).sum()) / valid
        variance = centred
    stddev = float(np.sqrt(max(variance, 0.0)))
    return BandStatistics(
        band=band,
        total=total,
        valid_count=valid,
        nodata_count=nodata_count,
        minimum=float(kept.min()),
        maximum=float(kept.max()),
        mean=mean,
        stddev=stddev,
        sum=total_sum,
        sum_of_squares=sum_of_squares,
    )


def advanced_statistics(values: np.ndarray) -> dict[str, float | None]:
    """Coordinates and count of a mask, in a form a test can compare exactly."""
    array = np.asarray(values, dtype=np.float64)
    if array.size == 0:
        return {"count": 0.0, "sum": 0.0}
    return {"count": float(array.size), "sum": float(array.sum())}


def block_statistics(
    block: PixelBlock, *, ignore_nodata: bool = True, backend: str | None = None
) -> list[BandStatistics]:
    """Statistics for every band of a window."""
    if _resolve_backend(backend) == "rust":
        return _rust().rust_block_statistics(block, ignore_nodata=ignore_nodata)
    return [
        band_statistics(
            block.data[:, :, index],
            band=block.band_indices[index],
            nodata=block.nodata,
            ignore_nodata=ignore_nodata,
        )
        for index in range(block.data.shape[2])
    ]


@dataclass(slots=True)
class MaskRule:
    """An inclusive range applied to one band, plus optional nodata handling."""

    minimum: float | None = None
    maximum: float | None = None
    outside: bool = False

    def apply(self, values: np.ndarray, *, nodata: float | None = None) -> np.ndarray:
        """The mask itself. NoData and NaN are never selected, in either mode."""
        array = np.asarray(values, dtype=np.float64)
        usable = np.ones(array.shape, dtype=bool)
        if nodata is not None and not np.isnan(nodata):
            usable &= array != nodata
        if np.issubdtype(np.asarray(values).dtype, np.floating):
            usable &= ~np.isnan(array)
        selected = usable.copy()
        if self.minimum is not None:
            selected &= array >= self.minimum
        if self.maximum is not None:
            selected &= array <= self.maximum
        if self.outside:
            return usable & ~selected
        return selected


def mask_statistics(
    values: np.ndarray,
    rule: MaskRule,
    *,
    nodata: float | None = None,
    band: int = 0,
    backend: str | None = None,
) -> dict[str, Any]:
    """Statistics over the pixels a mask selects, and over the rest."""
    if _resolve_backend(backend) == "rust":
        return _rust().rust_mask_statistics(values, rule, nodata=nodata, band=band)
    mask = rule.apply(values, nodata=nodata)
    selected = band_statistics(
        np.where(mask, np.asarray(values), np.nan),
        band=band,
        nodata=None,
        ignore_nodata=True,
    )
    return {
        "mask": {
            "minimum": rule.minimum,
            "maximum": rule.maximum,
            "outside": rule.outside,
        },
        "selected": mask.sum().item(),
        "excluded": int(mask.size - mask.sum().item()),
        "statistics": selected.describe(),
    }


class RasterView:
    """A raster opened for windowed reads, with the operation set attached."""

    def __init__(self, reader: RasterPixels) -> None:
        self.reader = reader

    def window(
        self,
        column: int,
        row: int,
        width: int,
        height: int,
        *,
        level: int = 0,
        bands: tuple[int, ...] | None = None,
    ) -> PixelBlock:
        return self.reader.read_window(column, row, width, height, level=level, bands=bands)

    def statistics(
        self,
        window: tuple[int, int, int, int] | None = None,
        *,
        level: int = 0,
        bands: Iterable[int] | None = None,
        ignore_nodata: bool = True,
        backend: str | None = None,
    ) -> dict[str, Any]:
        target = self.reader.levels[level]
        if window is None:
            block = self.reader.read_window(0, 0, target.width, target.height, level=level)
        else:
            block = self.reader.read_window(*window, level=level)
        stats = block_statistics(block, ignore_nodata=ignore_nodata, backend=backend)
        return {
            "window": block.describe(),
            "bands": [stat.describe() for stat in stats],
        }

    def mask_statistics(
        self,
        column: int,
        row: int,
        width: int,
        height: int,
        rule: MaskRule,
        *,
        band: int = 0,
        level: int = 0,
        backend: str | None = None,
    ) -> dict[str, Any]:
        block = self.reader.read_window(column, row, width, height, level=level, bands=(band,))
        return mask_statistics(
            block.band(0), rule, nodata=block.nodata, band=band, backend=backend
        )

    def close(self) -> None:
        self.reader.source.close()


def view_of(reader: RasterPixels) -> RasterView:
    return RasterView(reader)


__all__ = [
    "BandStatistics",
    "MaskRule",
    "PixelAccessError",
    "RasterView",
    "band_statistics",
    "block_statistics",
    "mask_statistics",
    "view_of",
]
