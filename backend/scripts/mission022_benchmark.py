"""Mission 022 reproducible synthetic raster benchmark.

Measures windowed statistics, sampled statistics, mosaic reads, reprojection
and COG writing over deterministic synthetic GeoTIFFs. No real dataset is used.
Results are written to docs/quality/mission-022-bench.json.

Run from the repository root (with .env moved aside if it contains keys that
the test environment does not define):

    .venv/Scripts/python.exe backend/scripts/mission022_benchmark.py
"""

from __future__ import annotations

import json
import platform
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
import sys

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.modules.ingestion.pixels import open_raster  # noqa: E402
from app.modules.ingestion.raster_ops import (  # noqa: E402
    sampled_statistics,
    windowed_statistics,
)
from app.modules.processing.cog import CogSpec, write_cog  # noqa: E402
from app.modules.processing.mosaic import plan_mosaic, read_mosaic_window  # noqa: E402
from app.modules.processing.resample import (  # noqa: E402
    plan_reprojection,
    reproject_window,
)
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter  # noqa: E402

ORIGIN_X = 500000.0
ORIGIN_Y = 2500000.0
PIXEL = 30.0
SRID = 32646


def write_strips(
    path: Path,
    *,
    width: int,
    height: int,
    bands: int,
    dtype: str,
    strip_rows: int = 256,
    seed: int,
    nodata: float | None,
) -> None:
    spec = GeoTiffSpec(
        width=width, height=height, bands=bands, dtype=dtype, srid=SRID,
        origin=(ORIGIN_X, ORIGIN_Y), pixel_size=(PIXEL, -PIXEL), nodata=nodata,
        strip_rows=min(strip_rows, height),
    )
    rng = np.random.default_rng(seed)
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for row in range(0, height, spec.strip_rows):
            rows = min(spec.strip_rows, height - row)
            if dtype.startswith("float"):
                block = (rng.random((rows, width, bands)) * 1000.0).astype(dtype)
            elif dtype == "uint16":
                block = rng.integers(0, 4000, size=(rows, width, bands), dtype=dtype)
            else:
                block = rng.integers(0, 200, size=(rows, width, bands), dtype=dtype)
            if nodata is not None and row == 0:
                block[0, 0, 0] = nodata
            if nodata is not None and row + rows == height:
                block[-1, -1, 0] = nodata
            writer.write_rows(block)
        writer.close()


class FileInput:
    def __init__(self, asset_id: str, path: Path, node: dict[str, Any]) -> None:
        self.asset_id = asset_id
        self.path = path
        self.reader = open_raster(path)
        self.width = node["width"]
        self.height = node["height"]
        self.bands = node["bands"]
        self.dtype = node["dtype"]
        self.origin = node["origin"]
        self.pixel_size = node["pixel_size"]
        self.crs_srid = SRID
        self.nodata = node["nodata"]
        self.bytes_read = 0

    def read(self, column, row, width, height, *, level=0, bands=None):
        block = self.reader.read_window(column, row, width, height, level=level, bands=bands)
        self.bytes_read += block.bytes_read
        return block


def timed(fn):
    tracemalloc.start()
    start = time.perf_counter()
    result = fn()
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return result, elapsed_ms, peak / (1024 * 1024)


def benchmark_statistics(tmp: Path) -> dict[str, Any]:
    cases = [
        {"name": "s1024_single_u8", "width": 1024, "height": 1024, "bands": 1, "dtype": "uint8"},
        {"name": "s4096_single_u16", "width": 4096, "height": 4096, "bands": 1, "dtype": "uint16"},
        {"name": "s4096_three_u8", "width": 4096, "height": 4096, "bands": 3, "dtype": "uint8"},
        {"name": "s8192_single_u8", "width": 8192, "height": 8192, "bands": 1, "dtype": "uint8"},
    ]
    results = []
    for index, case in enumerate(cases):
        width, height, bands = case["width"], case["height"], case["bands"]
        dtype = case["dtype"]
        nodata = 65535.0 if dtype == "uint16" else 255.0
        path = tmp / f"{case['name']}.tif"
        write_start = time.perf_counter()
        write_strips(
            path, width=width, height=height, bands=bands, dtype=dtype,
            seed=100 + index, nodata=nodata,
        )
        write_ms = (time.perf_counter() - write_start) * 1000.0
        size_bytes = path.stat().st_size
        reader = open_raster(path)
        exact, exact_ms, exact_peak = timed(
            lambda: windowed_statistics(reader, window_size=512, backend="numpy")
        )
        reader2 = open_raster(path)
        sampled, sampled_ms, sampled_peak = timed(
            lambda: sampled_statistics(reader2, sample_step=16)
        )
        reader.source.close()
        reader2.source.close()
        results.append(
            {
                "case": case["name"],
                "width": width,
                "height": height,
                "bands": bands,
                "dtype": dtype,
                "file_bytes": size_bytes,
                "write_ms": round(write_ms, 1),
                "exact": {
                    "time_ms": round(exact_ms, 1),
                    "peak_memory_mb": round(exact_peak, 2),
                    "window_count": exact.get("window_count"),
                    "valid": exact["bands"][0].get("valid"),
                    "mean": exact["bands"][0].get("mean"),
                    "exact_flag": exact.get("exact"),
                },
                "sampled": {
                    "time_ms": round(sampled_ms, 1),
                    "peak_memory_mb": round(sampled_peak, 2),
                    "estimated": sampled.get("estimated"),
                    "sample_rows": sampled.get("sample_rows"),
                    "valid": sampled["bands"][0].get("valid"),
                },
                "windowed_reading": True,
            }
        )
    return {"cases": results}


def benchmark_mosaic(tmp: Path) -> dict[str, Any]:
    width, height, overlap = 2048, 2048, 128
    nodata = 255.0
    left_path, right_path = tmp / "mosaic_left.tif", tmp / "mosaic_right.tif"
    write_strips(left_path, width=width, height=height, bands=1, dtype="uint8", seed=1, nodata=nodata)
    write_strips(right_path, width=width, height=height, bands=1, dtype="uint8", seed=2, nodata=nodata)
    left_node = {"width": width, "height": height, "bands": 1, "dtype": "uint8",
                 "origin": (ORIGIN_X, ORIGIN_Y), "pixel_size": (PIXEL, -PIXEL), "nodata": nodata}
    right_node = {"width": width, "height": height, "bands": 1, "dtype": "uint8",
                  "origin": (ORIGIN_X + (width - overlap) * PIXEL, ORIGIN_Y),
                  "pixel_size": (PIXEL, -PIXEL), "nodata": nodata}
    left = FileInput("left", left_path, left_node)
    right = FileInput("right", right_path, right_node)

    def run_full():
        plan = plan_mosaic([left, right], policy="first", output_nodata=nodata)
        window = read_mosaic_window(plan, column=0, row=0, width=plan.width, height=plan.height)
        return plan, window

    (plan, window), full_ms, full_peak = timed(run_full)
    # Windowed scan: 512 x 512 windows across the output.
    def run_windows():
        total = 0
        for row in range(0, plan.height, 512):
            for col in range(0, plan.width, 512):
                block = read_mosaic_window(
                    plan, column=col, row=row,
                    width=min(512, plan.width - col), height=min(512, plan.height - row),
                )
                total += int(block.data.size)
        return total

    pixels_seen, windows_ms, windows_peak = timed(run_windows)
    result = {
        "tile_width": width, "tile_height": height, "overlap_columns": overlap,
        "output_width": plan.width, "output_height": plan.height,
        "source_bytes": [left_path.stat().st_size, right_path.stat().st_size],
        "full_window": {
            "time_ms": round(full_ms, 1),
            "peak_memory_mb": round(full_peak, 2),
            "overlap_pixels": window.overlap_pixels,
            "uncovered_pixels": window.uncovered_pixels,
            "covered_pixels": window.covered_pixels,
        },
        "windowed_512": {
            "time_ms": round(windows_ms, 1),
            "peak_memory_mb": round(windows_peak, 2),
            "pixels_seen": pixels_seen,
            "windows": ((plan.width + 511) // 512) * ((plan.height + 511) // 512),
        },
        "bytes_read_full": left.bytes_read + right.bytes_read,
    }
    left.reader.source.close()
    right.reader.source.close()
    return result


def benchmark_reprojection(tmp: Path) -> dict[str, Any]:
    width, height = 1024, 1024
    path = tmp / "reproj.tif"
    write_strips(path, width=width, height=height, bands=1, dtype="float32",
                 seed=7, nodata=-9999.0)
    reader = open_raster(path)
    node = {"width": width, "height": height, "bands": 1, "dtype": "float32",
            "origin": (ORIGIN_X, ORIGIN_Y), "pixel_size": (PIXEL, -PIXEL), "nodata": -9999.0}

    class Input:
        def __init__(self):
            self.asset_id = "reproj"
            self.width = width
            self.height = height
            self.bands = 1
            self.dtype = "float32"
            self.origin = node["origin"]
            self.pixel_size = node["pixel_size"]
            self.crs_srid = SRID
            self.nodata = -9999.0
            self.bytes_read = 0

        def read(self, column, row, w, h, *, level=0, bands=None):
            block = reader.read_window(column, row, w, h, level=level, bands=bands)
            self.bytes_read += block.bytes_read
            return block

    cases = []
    for method, categorical in (("nearest", True), ("bilinear", False)):
        source = Input()
        def run():
            plan = plan_reprojection(
                source, target_srid=4326, resolution=(0.0004, 0.0004),
                method=method, categorical=categorical,
            )
            data = reproject_window(plan, source, column=0, row=0, width=plan.width, height=plan.height)
            return plan, data
        (plan, data), elapsed_ms, peak = timed(run)
        cases.append(
            {
                "method": method,
                "categorical": categorical,
                "source_width": width,
                "source_height": height,
                "output_width": plan.width,
                "output_height": plan.height,
                "time_ms": round(elapsed_ms, 1),
                "peak_memory_mb": round(peak, 2),
                "bytes_read": source.bytes_read,
                "source_bytes": path.stat().st_size,
            }
        )
    reader.source.close()
    return {"cases": cases}


def benchmark_cog(tmp: Path) -> dict[str, Any]:
    cases = [
        ("cog_2048_u8_nearest", 2048, 2048, 1, "uint8", "nearest", False, 255.0),
        ("cog_1024_f32_average", 1024, 1024, 1, "float32", "average", True, -9999.0),
    ]
    results = []
    for index, (name, width, height, bands, dtype, method, continuous, nodata) in enumerate(cases):
        rng = np.random.default_rng(300 + index)
        if dtype == "float32":
            data = (rng.random((height, width, bands)) * 100.0).astype(dtype)
        else:
            data = rng.integers(1, 5, size=(height, width, bands), dtype=dtype)
        data[0, 0, 0] = nodata
        spec = CogSpec(
            width=width, height=height, bands=bands, dtype=dtype, srid=SRID,
            origin=(ORIGIN_X, ORIGIN_Y), pixel_size=(PIXEL, -PIXEL), nodata=nodata,
            tile_size=256, overview_method=method, continuous=continuous,
        )
        payload, elapsed_ms, peak = timed(lambda: write_cog(data, spec))
        path = tmp / f"{name}.tif"
        path.write_bytes(payload)
        results.append(
            {
                "case": name,
                "width": width, "height": height, "bands": bands, "dtype": dtype,
                "overview_method": method,
                "input_bytes": int(data.nbytes),
                "output_bytes": len(payload),
                "time_ms": round(elapsed_ms, 1),
                "peak_memory_mb": round(peak, 2),
            }
        )
    return {"cases": results}


def main() -> int:
    report: dict[str, Any] = {
        "mission": "022",
        "date": "2026-12-17",
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
        },
        "note": "Synthetic deterministic fixtures only. Peak memory is tracemalloc Python allocation peak, not total RSS.",
    }
    with tempfile.TemporaryDirectory(prefix="terramap-m022-bench-") as tmpdir:
        tmp = Path(tmpdir)
        report["statistics"] = benchmark_statistics(tmp)
        report["mosaic"] = benchmark_mosaic(tmp)
        report["reprojection"] = benchmark_reprojection(tmp)
        report["cog"] = benchmark_cog(tmp)
    out = BACKEND.parent / "docs" / "quality" / "mission-022-bench.json"
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
