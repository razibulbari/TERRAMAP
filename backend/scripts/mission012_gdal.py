"""GDAL reference statistics for the Mission 012 comparison.

Run it in an environment with rasterio:

    /tmp/rioenv/Scripts/python backend/scripts/mission012_gdal.py \
        --out docs/quality/mission-012-gdal.json

It measures three ways to get statistics for the same file: GDAL's own
`statistics()` call, a full read with GDAL followed by the NumPy reference
kernel, and this project's decoder followed by the NumPy kernel. The values are
compared, so the timing is not the only result.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import rasterio

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "tests" / "fixtures" / "external" / "generated"
sys.path.insert(0, str(ROOT))

from app.modules.ingestion.pixels import open_raster  # noqa: E402
from app.modules.ingestion.raster_ops import band_statistics  # noqa: E402

FILES = [
    ("gdal_cog_uint16.tif", 1),
    ("gdal_lzw_predictor.tif", 1),
    ("gdal_packbits.tif", 1),
]
REPEATS = 5


def timed(function, repeats: int = REPEATS) -> float:
    function()
    times = []
    for _ in range(repeats):
        started = time.perf_counter()
        function()
        times.append((time.perf_counter() - started) * 1000)
    return round(statistics.median(times), 3)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    payload: dict = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "rasterio": rasterio.__version__,
            "gdal": rasterio.__gdal_version__,
            "numpy": np.__version__,
        },
        "files": [],
    }
    for name, band in FILES:
        path = GENERATED / name
        if not path.exists():
            continue
        entry: dict = {"file": name, "bytes": path.stat().st_size}
        # PAM must be off: GDAL otherwise stores statistics in a sidecar file and
        # the second call returns a cached number in microseconds, which would be
        # compared with a real computation.
        with rasterio.Env(GDAL_PAM_ENABLED="NO"), rasterio.open(path) as dataset:
            entry["size"] = [dataset.width, dataset.height]
            entry["dtype"] = dataset.dtypes[band - 1]
            entry["nodata"] = dataset.nodata
            # GDAL keeps statistics in memory for a dataset handle, so each
            # measurement uses a fresh handle; otherwise the second call is a
            # cache hit and the result is meaningless.
            samples = []
            gdal = None
            for _ in range(3):
                with rasterio.Env(GDAL_PAM_ENABLED="NO"), rasterio.open(path) as fresh:
                    started = time.perf_counter()
                    gdal = fresh.statistics(band, approx=False)
                    samples.append((time.perf_counter() - started) * 1000)
            entry["gdal_statistics_ms"] = round(statistics.median(samples), 3)
            entry["gdal"] = {
                "minimum": gdal.min,
                "maximum": gdal.max,
                "mean": gdal.mean,
                "stddev": gdal.std,
                "count": getattr(gdal, "count", None),
            }
            entry["gdal_read_ms"] = timed(lambda: dataset.read(band))
            data = dataset.read(band)
        array = data.astype("float64")
        entry["numpy_after_gdal_read_ms"] = timed(
            lambda array=array: band_statistics(array, nodata=entry["nodata"], backend="numpy")
        )

        reader = open_raster(path)
        entry["our_decode_ms"] = timed(lambda: reader.read_level(0))
        block = reader.read_level(0)
        entry["our_decode_plus_numpy_ms"] = timed(
            lambda block=block: band_statistics(block.band(0), nodata=block.nodata, backend="numpy")
        )
        ours = band_statistics(block.band(0), nodata=block.nodata, backend="numpy")
        reader.source.close()
        entry["ours"] = {
            "minimum": ours.minimum,
            "maximum": ours.maximum,
            "mean": ours.mean,
            "stddev": ours.stddev,
            "valid": ours.valid_count,
        }
        entry["agreement"] = {
            "minimum_equal": ours.minimum == entry["gdal"]["minimum"],
            "maximum_equal": ours.maximum == entry["gdal"]["maximum"],
            "mean_relative": abs((ours.mean or 0) - entry["gdal"]["mean"])
            / max(abs(entry["gdal"]["mean"]), 1e-30),
            "stddev_relative": abs((ours.stddev or 0) - entry["gdal"]["stddev"])
            / max(abs(entry["gdal"]["stddev"]), 1e-30),
        }
        payload["files"].append(entry)
        print(
            f"{name}: gdal stats {entry['gdal_statistics_ms']} ms, "
            f"gdal read {entry['gdal_read_ms']} ms, ours decode {entry['our_decode_ms']} ms, "
            f"agreement {entry['agreement']}"
        )

    Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
