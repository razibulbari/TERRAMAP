"""Comparative benchmark: NumPy reference, Rust accelerator, decode cost.

Run it in the application environment, where the Rust extension is installed:

    .venv/Scripts/python backend/scripts/mission012_bench.py \
        --out docs/quality/mission-012-bench.json

The GDAL comparison is a separate script, `mission012_gdal.py`, because it needs
an environment with rasterio.

Method: for each case the function is called once to warm it, then 7 times and
the median is reported, together with the minimum. Peak memory is the process
working set, read from the operating system before and after the call, so it
includes allocations the Rust code makes and `tracemalloc` cannot see. Each case
is run in the same process, so the numbers are comparable to each other and not
to a cold process. Cold import is measured in a fresh interpreter.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import json
import platform
import statistics
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.modules.ingestion import accelerator  # noqa: E402
from app.modules.ingestion.pixels import open_raster  # noqa: E402
from app.modules.ingestion.raster_ops import (  # noqa: E402
    MaskRule,
    band_statistics,
    mask_statistics,
)

GENERATED = ROOT / "tests" / "fixtures" / "external" / "generated"
REPEATS = 7


class ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.wintypes.DWORD),
        ("PageFaultCount", ctypes.wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def working_set_bytes() -> int:
    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(ProcessMemoryCounters)
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
    return int(counters.WorkingSetSize)


def time_calls(function, repeats: int = REPEATS) -> dict:
    function()  # warm
    times = []
    for _ in range(repeats):
        started = time.perf_counter()
        function()
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    return {
        "median_ms": round(statistics.median(times), 4),
        "min_ms": round(times[0], 4),
        "max_ms": round(times[-1], 4),
        "repeats": repeats,
    }


def measure_memory(function) -> dict:
    before = working_set_bytes()
    tracemalloc.start()
    function()
    _current, traced_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    after = working_set_bytes()
    return {
        "working_set_delta_kib": round((after - before) / 1024, 1),
        "traced_peak_kib": round(traced_peak / 1024, 1),
    }


def array_for(dtype: str, pixels: int) -> np.ndarray:
    rng = np.random.default_rng(1234)
    if dtype.startswith("float"):
        return (rng.random(pixels) * 1000).astype(dtype)
    info = np.iinfo(dtype)
    return rng.integers(info.min, min(info.max, 30000), size=pixels).astype(dtype)


def relative_difference(left, right) -> float | None:
    if left is None or right is None:
        return None
    if left == right:
        return 0.0
    scale = max(abs(left), abs(right), 1e-30)
    return abs(left - right) / scale


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--wheel", default=None, help="path to the built wheel, optional")
    args = parser.parse_args()

    status = accelerator.status()
    payload: dict = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": __import__("os").cpu_count(),
            "numpy": np.__version__,
            "numpy_build": str(np.show_config(mode="dicts").get("Build Dependencies", {}).get("blas", {})),
            "rust_available": status.available,
            "rust_version": status.version,
            "rust_module": status.module_file,
            "gil_release_threshold": status.gil_release_threshold,
        },
        "method": {
            "repeats": REPEATS,
            "statistic": "median of per-call wall time after one warm-up call",
            "memory": "process working set delta plus tracemalloc peak around the call",
            "note": "all cases run in one process; cold import is measured separately",
        },
    }

    if status.available:
        rustc = subprocess.run(
            [str(Path.home() / ".cargo" / "bin" / "rustc"), "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        payload["environment"]["rustc"] = rustc.stdout.strip() or rustc.stderr.strip()
        payload["environment"]["build_mode"] = "release (maturin develop --release)"

    # Cold import, in a fresh interpreter.
    import_code = (
        "import time; start=time.perf_counter(); import terramap_spatial; "
        "print((time.perf_counter()-start)*1000)"
    )
    cold = []
    for _ in range(3):
        result = subprocess.run(
            [sys.executable, "-c", import_code], capture_output=True, text=True, check=False
        )
        cold.append(float(result.stdout.strip() or "nan"))
    payload["cold_import_ms"] = round(statistics.median(cold), 2)

    # Statistics over arrays of several sizes.
    cases = []
    for dtype in ("uint8", "uint16", "float32", "float64"):
        for pixels in (256, 4096, 65_536, 262_144, 1_048_576, 4_194_304):
            values = array_for(dtype, pixels)
            numpy_stats = band_statistics(values)
            reference = {
                "mean": numpy_stats.mean,
                "stddev": numpy_stats.stddev,
                "sum": numpy_stats.sum,
                "sum_of_squares": numpy_stats.sum_of_squares,
            }
            numpy_time = time_calls(lambda values=values: band_statistics(values))
            case = {
                "dtype": dtype,
                "elements": pixels,
                "numpy": numpy_time,
            }
            if status.available:
                rust_stats = band_statistics(values, backend="rust")
                case["rust"] = time_calls(lambda values=values: band_statistics(values, backend="rust"))
                case["speedup"] = round(
                    numpy_time["median_ms"] / max(case["rust"]["median_ms"], 1e-9), 2
                )
                case["agreement"] = {
                    "valid_equal": rust_stats.valid_count == numpy_stats.valid_count,
                    "minimum_equal": rust_stats.minimum == numpy_stats.minimum,
                    "maximum_equal": rust_stats.maximum == numpy_stats.maximum,
                    "mean_relative": relative_difference(reference["mean"], rust_stats.mean),
                    "stddev_relative": relative_difference(reference["stddev"], rust_stats.stddev),
                    "sum_relative": relative_difference(reference["sum"], rust_stats.sum),
                    "sum_of_squares_relative": relative_difference(
                        reference["sum_of_squares"], rust_stats.sum_of_squares
                    ),
                }
            cases.append(case)
    payload["statistics"] = cases

    # Allocation and copy behaviour on a large strided view.
    large = array_for("float32", 1_048_576).reshape(1024, 1024)
    strided = large[:, ::2]
    payload["strided_view"] = {
        "c_contiguous": bool(strided.flags["C_CONTIGUOUS"]),
        "numpy": time_calls(lambda: band_statistics(strided)),
    }
    if status.available:
        payload["strided_view"]["rust"] = time_calls(
            lambda: band_statistics(strided, backend="rust")
        )

    # Masking.
    values = array_for("uint16", 1_048_576)
    rule = MaskRule(minimum=1000, maximum=20000)
    payload["mask_1m"] = {
        "numpy": time_calls(lambda: mask_statistics(values, rule)),
    }
    if status.available:
        payload["mask_1m"]["rust"] = time_calls(
            lambda: mask_statistics(values, rule, backend="rust")
        )
        payload["mask_1m"]["speedup"] = round(
            payload["mask_1m"]["numpy"]["median_ms"]
            / max(payload["mask_1m"]["rust"]["median_ms"], 1e-9),
            2,
        )

    # Memory of one large call.
    big = array_for("float64", 4_194_304)
    payload["memory_large_call"] = {
        "elements": int(big.size),
        "numpy": measure_memory(lambda: band_statistics(big)),
    }
    if status.available:
        payload["memory_large_call"]["rust"] = measure_memory(
            lambda: band_statistics(big, backend="rust")
        )

    # Decoding, separately from statistics, at three window sizes.
    decode_cases = []
    if (GENERATED / "gdal_lzw_predictor.tif").exists():
        reader = open_raster(GENERATED / "gdal_lzw_predictor.tif")
        for size in (32, 128, 256):
            decode = time_calls(lambda size=size: reader.read_window(0, 0, size, size))
            block = reader.read_window(0, 0, size, size)
            entry = {
                "window": [size, size],
                "decode": decode,
                "decoded_bytes": int(block.data.nbytes),
                "numpy_statistics_on_decoded": time_calls(lambda block=block: band_statistics(block.band(0))),
            }
            if status.available:
                entry["rust_statistics_on_decoded"] = time_calls(
                    lambda block=block: band_statistics(block.band(0), backend="rust")
                )
            decode_cases.append(entry)
        reader.source.close()
    payload["decode"] = decode_cases

    # Footprint: the extension, and the wheel if it was supplied.
    footprint: dict = {}
    if status.module_file:
        module_dir = Path(status.module_file).parent
        binaries = list(module_dir.glob("*.pyd")) + list(module_dir.glob("*.so"))
        footprint["extension_files"] = [
            {"name": path.name, "bytes": path.stat().st_size} for path in binaries
        ]
    if args.wheel:
        wheel = Path(args.wheel)
        if wheel.exists():
            footprint["wheel"] = {"name": wheel.name, "bytes": wheel.stat().st_size}
    payload["footprint"] = footprint

    Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print("cold import ms", payload["cold_import_ms"])
    for case in cases:
        if "rust" in case:
            print(
                f"{case['dtype']:8s} {case['elements']:8d}  numpy {case['numpy']['median_ms']:8.3f} ms"
                f"  rust {case['rust']['median_ms']:8.3f} ms  x{case['speedup']}"
            )
    for entry in decode_cases:
        print(
            f"decode {entry['window'][0]:4d}  {entry['decode']['median_ms']:7.3f} ms"
            f"  numpy stats {entry['numpy_statistics_on_decoded']['median_ms']:7.3f} ms"
            + (
                f"  rust stats {entry['rust_statistics_on_decoded']['median_ms']:7.3f} ms"
                if "rust_statistics_on_decoded" in entry
                else ""
            )
        )
    if "mask_1m" in payload and "speedup" in payload["mask_1m"]:
        print("mask speedup", payload["mask_1m"]["speedup"])
    print("memory", payload["memory_large_call"])
    print("footprint", footprint)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
