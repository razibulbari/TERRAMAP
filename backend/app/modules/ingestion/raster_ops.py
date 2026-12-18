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


def categorical_histogram(
    values: np.ndarray,
    *,
    nodata: float | None = None,
    max_bins: int = 256,
) -> dict[str, Any]:
    """Exact counts of each valid sample value (Mission 022).

    NoData and NaN are excluded. The histogram is exact: when the number of
    distinct valid values exceeds `max_bins` the function refuses with
    `RASTER_HISTOGRAM_TOO_MANY_BINS` instead of truncating or sampling silently.
    """
    if max_bins <= 0:
        raise PixelAccessError(
            "RASTER_HISTOGRAM_TOO_MANY_BINS", "max_bins must be positive"
        )
    flat = _masked(values, nodata, True)
    if flat.size == 0:
        return {"total": int(np.asarray(values).size), "valid": 0, "bins": [], "exact": True}
    uniques, counts = np.unique(flat, return_counts=True)
    if uniques.size > max_bins:
        raise PixelAccessError(
            "RASTER_HISTOGRAM_TOO_MANY_BINS",
            f"{uniques.size} distinct values exceed the {max_bins} bin limit",
            {"distinct": int(uniques.size), "max_bins": max_bins},
        )
    return {
        "total": int(np.asarray(values).size),
        "valid": int(flat.size),
        "bins": [
            {"value": float(value) if not np.isfinite(value) or value != int(value) else int(value),
             "count": int(count)}
            for value, count in zip(uniques, counts)
        ],
        "exact": True,
    }


def windowed_statistics(
    reader: RasterPixels,
    *,
    window_size: int = 512,
    bands: Iterable[int] | None = None,
    ignore_nodata: bool = True,
    backend: str | None = None,
    histogram: bool = False,
    max_bins: int = 256,
    level: int = 0,
) -> dict[str, Any]:
    """Exact per-band statistics over one raster, read in bounded windows.

    Every window is merged with the parallel Chan update, so the result is the
    exact whole-raster statistic (not an estimate) and memory is bounded by one
    window. `valid_percentage` is computed from exact counts. An optional exact
    categorical histogram is included when `histogram=True`.
    """
    from app.modules.processing.window import (
        MergedBandStatistics,
        plan_windows,
        validate_window_size,
    )

    validate_window_size(window_size)
    target = reader.levels[level]
    width, height = target.width, target.height
    chosen_bands = tuple(range(reader.bands)) if bands is None else tuple(bands)
    for band in chosen_bands:
        if band < 0 or band >= reader.bands:
            raise PixelAccessError(
                "RASTER_BAND_NOT_FOUND",
                f"band index {band} is outside the {reader.bands} band(s) of the file",
            )
    merged = {band: MergedBandStatistics(band=band) for band in chosen_bands}
    histogram_counts: dict[int, dict[float, int]] = {band: {} for band in chosen_bands}
    window_count = 0
    for window in plan_windows(width, height, window_size):
        block = reader.read_window(
            window.column, window.row, window.width, window.height,
            level=level, bands=chosen_bands,
        )
        for index, band in enumerate(chosen_bands):
            values = block.data[:, :, index]
            stat = band_statistics(
                values, band=band, nodata=block.nodata,
                ignore_nodata=ignore_nodata, backend=backend,
            )
            merged[band].add(
                total=stat.total, valid=stat.valid_count,
                minimum=stat.minimum, maximum=stat.maximum,
                mean=stat.mean, stddev=stat.stddev,
            )
            if histogram:
                window_hist = categorical_histogram(
                    values, nodata=block.nodata, max_bins=max_bins
                )
                counts = histogram_counts[band]
                for entry in window_hist["bins"]:
                    key = float(entry["value"])
                    counts[key] = counts.get(key, 0) + int(entry["count"])
                if len(counts) > max_bins:
                    raise PixelAccessError(
                        "RASTER_HISTOGRAM_TOO_MANY_BINS",
                        f"more than {max_bins} distinct values across windows",
                    )
        window_count += 1
    result_bands: list[dict[str, Any]] = []
    for band in chosen_bands:
        described = merged[band].describe()
        total = int(described["total"])
        valid = int(described["valid"])
        described["valid_percentage"] = round(100.0 * valid / total, 6) if total else None
        if histogram:
            counts = histogram_counts[band]
            described["histogram"] = {
                "exact": True,
                "bin_count": len(counts),
                "bins": [
                    {"value": int(value) if value.is_integer() else value, "count": count}
                    for value, count in sorted(counts.items())
                ],
            }
        result_bands.append(described)
    return {
        "exact": True,
        "method": "windowed_exact",
        "window_size": window_size,
        "window_count": window_count,
        "bytes_read": reader.source.bytes_read,
        "bands": result_bands,
        "definitions": {
            "stddev": "population standard deviation (divisor N)",
            "valid_percentage": "100 * valid / total, exact",
        },
    }


def sampled_statistics(
    reader: RasterPixels,
    *,
    sample_step: int = 10,
    bands: Iterable[int] | None = None,
    level: int = 0,
) -> dict[str, Any]:
    """Approximate statistics from a deterministic row sample.

    Clearly marked `estimated: true`; it is never mixed with exact statistics.
    Rows are taken every `sample_step` rows starting at row 0. The caller must
    not present these numbers as exact measurements.
    """
    if sample_step <= 0:
        raise PixelAccessError("RASTER_SAMPLE_INVALID", "sample_step must be positive")
    target = reader.levels[level]
    chosen_bands = tuple(range(reader.bands)) if bands is None else tuple(bands)
    samples: dict[int, list[np.ndarray]] = {band: [] for band in chosen_bands}
    rows_sampled = 0
    for row in range(0, target.height, sample_step):
        block = reader.read_window(
            0, row, target.width, 1, level=level, bands=chosen_bands
        )
        rows_sampled += 1
        for index, band in enumerate(chosen_bands):
            samples[band].append(block.data[:, :, index].reshape(-1))
    result_bands: list[dict[str, Any]] = []
    for band in chosen_bands:
        if not samples[band]:
            result_bands.append({"band": band, "total": 0, "valid": 0})
            continue
        values = np.concatenate(samples[band]).reshape(-1, 1)
        stat = band_statistics(values, band=band, nodata=reader.nodata)
        described = stat.describe()
        described["valid_percentage_estimate"] = (
            round(100.0 * stat.valid_count / stat.total, 6) if stat.total else None
        )
        result_bands.append(described)
    return {
        "exact": False,
        "estimated": True,
        "method": "row_sample",
        "sample_step": sample_step,
        "rows_sampled": rows_sampled,
        "rows_total": target.height,
        "bands": result_bands,
    }


__all__ = [
    "BandStatistics",
    "MaskRule",
    "PixelAccessError",
    "RasterView",
    "band_statistics",
    "block_statistics",
    "categorical_histogram",
    "mask_statistics",
    "sampled_statistics",
    "view_of",
    "windowed_statistics",
]
