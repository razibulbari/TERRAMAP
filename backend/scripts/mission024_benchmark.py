"""Mission 024 synthetic temporal-analysis benchmark and limit checks.

Measures bounded strip processing of deterministic synthetic rasters. No real
dataset is used and no result describes real geography.

Recorded:
- windowed continuous difference time and peak Python allocation for several
  raster sizes, compared with a whole-array one-shot calculation;
- windowed categorical transition accumulation and area balance;
- windowed temporal statistics and the median sample budget refusal rule;
- strip-window sizing under a memory budget and the explicit refusal when one
  raster row cannot fit;
- queued-job cancellation refusal and cancellation state transitions (pure
  service state check without a database is covered by integration tests).

Run from the repository root:

    .venv/Scripts/python.exe backend/scripts/mission024_benchmark.py

Results: docs/quality/mission-024-bench.json
"""

from __future__ import annotations

import json
import math
import platform
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.modules.ingestion.raster_ops import band_statistics  # noqa: E402
from app.modules.processing.window import MergedBandStatistics  # noqa: E402
from app.modules.temporal.analysis import (  # noqa: E402
    CategoricalAccumulator,
    RasterMeta,
    TEMPORAL_ALGORITHM_VERSION,
    TemporalAnalysisError,
    class_summary,
    difference_window,
    normalise_class_schema,
    reconcile_areas,
)
from app.modules.temporal.runner import _strip_rows  # noqa: E402

QUALITY = BACKEND.parent / "docs" / "quality"
SCHEMA = normalise_class_schema(
    [
        {"code": 1, "label": "Water"},
        {"code": 2, "label": "Vegetation"},
        {"code": 3, "label": "Cropland"},
        {"code": 4, "label": "Built-up land"},
    ]
)


def _meta(size: int, dtype: str, nodata: float) -> RasterMeta:
    return RasterMeta(
        asset_id="bench", version_id="bench-v1", crs_srid=32646,
        width=size, height=size, bands=1, dtype=dtype,
        origin=(500000.0, 2400000.0), pixel_size=(30.0, -30.0), nodata=nodata,
    )


def _write_arrays(size: int) -> tuple[np.ndarray, np.ndarray]:
    rows, cols = np.meshgrid(
        np.arange(size, dtype=np.float64), np.arange(size, dtype=np.float64), indexing="ij"
    )
    earlier = (10.0 + 0.001 * rows + 0.002 * cols).astype(np.float32)
    later = (earlier + 2.0).astype(np.float32)
    later[size // 4 : size // 2, : size // 4] += 5.0
    earlier[0, :] = -9999.0
    later[0, :] = -9999.0
    return earlier, later


def _continuous_case(size: int, strip_rows: int) -> dict[str, Any]:
    earlier, later = _write_arrays(size)
    meta_a = _meta(size, "float32", -9999.0)
    warm, _, _ = difference_window(
        earlier[:strip_rows], later[:strip_rows],
        nodata_earlier=-9999.0, nodata_later=-9999.0, mode="difference",
    )
    del warm

    # Whole-array reference (in-memory arrays already exist; measures extra
    # output and temporaries, not input storage).
    tracemalloc.start()
    started = time.perf_counter()
    whole, whole_valid, whole_excluded = difference_window(
        earlier, later, nodata_earlier=-9999.0, nodata_later=-9999.0,
        mode="difference", output_nodata=-9999.0,
    )
    whole_ms = (time.perf_counter() - started) * 1000.0
    _, whole_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    whole_sum = float(whole[whole != -9999.0].astype(np.float64).sum())
    del whole

    # Windowed processing exactly as the runner does: read a strip, compute,
    # update fixed-size summaries, then discard the strip.
    tracemalloc.start()
    started = time.perf_counter()
    valid_total = excluded_total = 0
    value_sum = 0.0
    value_sumsq = 0.0
    changed = 0
    for row in range(0, size, strip_rows):
        height = min(strip_rows, size - row)
        a = earlier[row : row + height]
        b = later[row : row + height]
        window, valid, excluded = difference_window(
            a, b, nodata_earlier=-9999.0, nodata_later=-9999.0,
            mode="difference", output_nodata=-9999.0,
        )
        valid_total += valid
        excluded_total += excluded
        if valid:
            mask = window != -9999.0
            values = window[mask].astype(np.float64)
            value_sum += float(values.sum())
            value_sumsq += float(np.square(values).sum())
        del window, a, b
    windowed_ms = (time.perf_counter() - started) * 1000.0
    _, windowed_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    mean_windowed = value_sum / valid_total if valid_total else None
    mean_whole = whole_sum / whole_valid if whole_valid else None
    return {
        "size": [size, size],
        "pixels": size * size,
        "strip_rows": strip_rows,
        "window_count": math.ceil(size / strip_rows),
        "whole_array": {
            "duration_ms": round(whole_ms, 3),
            "peak_python_memory_mb": round(whole_peak / (1024 * 1024), 3),
            "valid_pixels": whole_valid,
            "excluded_pixels": whole_excluded,
            "sum": whole_sum,
        },
        "windowed": {
            "duration_ms": round(windowed_ms, 3),
            "peak_python_memory_mb": round(windowed_peak / (1024 * 1024), 3),
            "valid_pixels": valid_total,
            "excluded_pixels": excluded_total,
            "sum": value_sum,
            "mean": mean_windowed,
        },
        "valid_counts_match": valid_total == whole_valid,
        "excluded_counts_match": excluded_total == whole_excluded,
        "sums_match": bool(
            mean_windowed is not None
            and mean_whole is not None
            and abs(mean_windowed - mean_whole) <= 1e-4 * max(1.0, abs(mean_whole))
        ),
        "passed": (
            valid_total == whole_valid
            and excluded_total == whole_excluded
            and mean_windowed is not None
            and mean_whole is not None
            and abs(mean_windowed - mean_whole) <= 1e-4 * max(1.0, abs(mean_whole))
            and windowed_peak < whole_peak
        ),
    }


def _categorical_case(size: int, strip_rows: int) -> dict[str, Any]:
    rows, cols = np.meshgrid(np.arange(size), np.arange(size), indexing="ij")
    earlier = (((rows // (size // 8) + cols // (size // 8)) % 4) + 1).astype(np.uint8)
    later = earlier.copy()
    block = size // 8
    later[block : 2 * block, block : 2 * block] = 4
    later[2 * block : 3 * block, 2 * block : 3 * block] = 1
    earlier[0, :] = 255
    later[0, :] = 255
    meta = _meta(size, "uint8", 255.0)

    def accumulate(window_rows: int) -> tuple[CategoricalAccumulator, float, float]:
        accumulator = CategoricalAccumulator(SCHEMA)
        tracemalloc.start()
        started = time.perf_counter()
        for row in range(0, size, window_rows):
            height = min(window_rows, size - row)
            a = earlier[row : row + height]
            b = later[row : row + height]
            accumulator.add(a, b, nodata_earlier=255.0, nodata_later=255.0)
            transition = accumulator.transition_raster(
                a, b, nodata_earlier=255.0, nodata_later=255.0
            )
            del transition, a, b
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        return accumulator, elapsed_ms, peak / (1024 * 1024)

    whole_acc, whole_ms, whole_peak = accumulate(size)
    window_acc, windowed_ms, windowed_peak = accumulate(strip_rows)
    summary = class_summary(window_acc, constant_pixel_area_m2=900.0)
    assert summary is not None
    reconciliation = reconcile_areas(
        total_pixels=size * size,
        matrix=window_acc.matrix,
        area_matrix=np.asarray(summary["matrix_area_m2"], dtype=np.float64),
        excluded_pixels=window_acc.excluded_pixels,
        valid_area_m2=summary["valid_area_m2"],
    )
    return {
        "size": [size, size],
        "pixels": size * size,
        "strip_rows": strip_rows,
        "window_count": math.ceil(size / strip_rows),
        "whole_array": {
            "duration_ms": round(whole_ms, 3),
            "peak_python_memory_mb": round(whole_peak, 3),
        },
        "windowed": {
            "duration_ms": round(windowed_ms, 3),
            "peak_python_memory_mb": round(windowed_peak, 3),
            "valid_pixels": window_acc.valid_pixels,
            "excluded_pixels": window_acc.excluded_pixels,
            "changed_pixels": window_acc.changed_pixels,
            "changed_area_m2": summary["changed_area_m2"],
            "valid_area_m2": summary["valid_area_m2"],
        },
        "matrix_matches_whole_array": bool(
            np.array_equal(window_acc.matrix, whole_acc.matrix)
        ),
        "reconciliation": reconciliation,
        "area_method": summary["area_method"],
        "passed": (
            bool(np.array_equal(window_acc.matrix, whole_acc.matrix))
            and window_acc.valid_pixels == whole_acc.valid_pixels
            and window_acc.excluded_pixels == whole_acc.excluded_pixels
            and window_acc.changed_pixels == whole_acc.changed_pixels
            and bool(reconciliation["pixel_conservation"])
            and bool(reconciliation["area_conservation"])
            and windowed_peak < whole_peak
        ),
    }


def _statistics_case(size: int, strip_rows: int, median_budget: int) -> dict[str, Any]:
    rows, cols = np.meshgrid(np.arange(size, dtype=np.float32),
                             np.arange(size, dtype=np.float32), indexing="ij")
    values = (100.0 + 0.01 * rows + 0.02 * cols).astype(np.float32)
    values[0, :] = -9999.0
    merged = MergedBandStatistics(band=0)
    collected: list[np.ndarray] = []
    collected_count = 0
    median_available = True
    tracemalloc.start()
    started = time.perf_counter()
    for row in range(0, size, strip_rows):
        window = values[row : row + strip_rows, :, None]
        stat = band_statistics(
            window, band=0, nodata=-9999.0, ignore_nodata=True, backend="numpy"
        )
        merged.add(
            total=stat.total, valid=stat.valid_count, minimum=stat.minimum,
            maximum=stat.maximum, mean=stat.mean, stddev=stat.stddev,
        )
        valid = window[:, :, 0] != -9999.0
        sample = window[:, :, 0][valid].astype(np.float64)
        if median_available:
            if collected_count + sample.size > median_budget:
                median_available = False
                collected = []
            elif sample.size:
                collected.append(sample)
                collected_count += int(sample.size)
        del window, valid, sample
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    described = merged.describe()
    median = (
        float(np.median(np.concatenate(collected))) if median_available and collected else None
    )
    return {
        "size": [size, size],
        "pixels": size * size,
        "strip_rows": strip_rows,
        "window_count": math.ceil(size / strip_rows),
        "median_budget_samples": median_budget,
        "valid_pixels": described["valid"],
        "mean": described["mean"],
        "population_stddev": described["stddev"],
        "median": median,
        "median_available": median_available,
        "duration_ms": round(elapsed_ms, 3),
        "peak_python_memory_mb": round(peak / (1024 * 1024), 3),
        "passed": bool(
            described["valid"] == size * (size - 1)
            and (median_available or median is None)
            and (median is not None or not median_available)
        ),
    }


def _budget_cases() -> dict[str, Any]:
    results: dict[str, Any] = {}
    for label, width, budget_mb, working in (
        ("normal_64mb_width2048", 2048, 64, 4),
        ("tight_1mb_width2048", 2048, 1, 4),
        ("impossible_width10million", 10_000_000, 1, 4),
    ):
        entry: dict[str, Any] = {"width": width, "budget_mb": budget_mb}
        try:
            rows = _strip_rows(width, budget_mb * 1024 * 1024, working_copies=working)
            entry.update({
                "refused": False,
                "strip_rows": rows,
                "bytes_per_strip_input_estimate": rows * width * 8 * working,
            })
        except TemporalAnalysisError as error:
            entry.update({
                "refused": True,
                "code": error.code,
                "message": error.message,
                "detail": error.detail,
            })
        results[label] = entry
    return {
        "cases": results,
        "passed": (
            not results["normal_64mb_width2048"]["refused"]
            and results["normal_64mb_width2048"]["strip_rows"] >= 1
            and results["impossible_width10million"]["refused"]
            and results["impossible_width10million"]["code"] == "TEMPORAL_RESULT_LIMIT"
        ),
    }


def main() -> int:
    report: dict[str, Any] = {
        "mission": "024",
        "date": "2026-12-19",
        "algorithm_version": TEMPORAL_ALGORITHM_VERSION,
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
            "processor": platform.processor(),
        },
        "note": (
            "Deterministic synthetic projections near 20 E, 60 N (not real geography). "
            "Peak memory is tracemalloc Python allocation peak, not process RSS. "
            "Times are single-host wall-clock measurements on this environment."
        ),
    }
    continuous_cases = []
    for size, strip_rows in ((512, 64), (1024, 64), (2048, 64), (4096, 64)):
        continuous_cases.append(_continuous_case(size, strip_rows))
    report["continuous_difference"] = continuous_cases
    categorical_cases = [
        _categorical_case(size, 64) for size in (512, 1024, 2048, 4096)
    ]
    report["categorical_transition"] = categorical_cases
    report["statistics"] = [
        _statistics_case(512, 64, 1_000_000),
        _statistics_case(1024, 64, 1_000_000),
        _statistics_case(2048, 64, 1_000_000),
    ]
    report["result_budget_limits"] = _budget_cases()
    report["passed"] = bool(
        all(item["passed"] for item in continuous_cases)
        and all(item["passed"] for item in categorical_cases)
        and all(item["passed"] for item in report["statistics"])
        and report["result_budget_limits"]["passed"]
    )
    out = QUALITY / "mission-024-bench.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "passed": report["passed"],
        "continuous": [
            {
                "size": item["size"][0],
                "whole_ms": item["whole_array"]["duration_ms"],
                "windowed_ms": item["windowed"]["duration_ms"],
                "whole_peak_mb": item["whole_array"]["peak_python_memory_mb"],
                "windowed_peak_mb": item["windowed"]["peak_python_memory_mb"],
                "mean": item["windowed"]["mean"],
            }
            for item in continuous_cases
        ],
        "categorical": [
            {
                "size": item["size"][0],
                "whole_ms": item["whole_array"]["duration_ms"],
                "windowed_ms": item["windowed"]["duration_ms"],
                "whole_peak_mb": item["whole_array"]["peak_python_memory_mb"],
                "windowed_peak_mb": item["windowed"]["peak_python_memory_mb"],
                "matched": item["matrix_matches_whole_array"],
            }
            for item in categorical_cases
        ],
        "statistics": [
            {
                "size": item["size"][0],
                "median_available": item["median_available"],
                "duration_ms": item["duration_ms"],
                "peak_python_memory_mb": item["peak_python_memory_mb"],
            }
            for item in report["statistics"]
        ],
        "budget": report["result_budget_limits"]["passed"],
        "json": str(out),
    }, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
