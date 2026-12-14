"""Compare decoded pixels with GDAL.

Run it in an environment with rasterio (which bundles GDAL), not in the
application environment:

    /tmp/rioenv/Scripts/python backend/scripts/mission011_pixels.py \
        --out docs/quality/mission-011-pixels.json

For every fixture that this project can decode, several windows are read by our
decoder and by GDAL. The script reports exact equality for integer rasters and a
small tolerance for floating point, plus statistics agreement, bytes read from
the source, and timings.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "external"
GENERATED = FIXTURES / "generated"

sys.path.insert(0, str(ROOT))

from app.modules.ingestion.pixels import PixelAccessError, open_raster  # noqa: E402
from app.modules.ingestion.raster_ops import band_statistics  # noqa: E402

FILES = [
    "byte.tif",
    "int16.tif",
    "float32.tif",
    "rgbsmall.tif",
    "cog_strile_arrays_zeroified_when_possible.tif",
    "classictiff_two_strip_short.tif",
    "classictiff_one_strip_be_long.tif",
    "empty_nodata.tif",
    "generated/gdal_lzw_predictor.tif",
    "generated/gdal_lzw_predictor16.tif",
    "generated/gdal_deflate_rgb.tif",
    "generated/gdal_packbits.tif",
    "generated/gdal_int16_strips.tif",
    "generated/gdal_rgb_planar.tif",
    "generated/gdal_cog_uint16.tif",
    "generated/tifffile_lzw_pyramid.tif",
    "generated/truncated_byte.tif",
]


def windows_for(width: int, height: int) -> list[tuple[int, int, int, int]]:
    candidates = [
        (0, 0, min(width, 64), min(height, 64)),
        (max(0, width // 3), max(0, height // 3), min(width, 97), min(height, 61)),
        (max(0, width - 13), max(0, height - 11), 40, 40),
        (width // 2, 0, 1, 1),
    ]
    return candidates


def compare_file(relative: str) -> dict:
    path = FIXTURES / relative
    record: dict = {"file": relative, "size_bytes": path.stat().st_size}
    try:
        reader = open_raster(path)
    except PixelAccessError as error:
        record["usable"] = False
        record["situation"] = error.situation
        record["message"] = list(error.errors)[0]["message"] if error.errors else str(error)
        return record

    record["usable"] = True
    record["structure"] = reader.describe()
    record["levels"] = [(level.index, level.width, level.height) for level in reader.levels]

    comparisons = []
    sparse_ok = "cog_strile" in relative
    with rasterio.open(path) as dataset:
        for (column, row, width, height) in windows_for(dataset.width, dataset.height):
            try:
                started = time.perf_counter()
                block = reader.read_window(column, row, width, height, allow_sparse=sparse_ok)
                elapsed_ms = (time.perf_counter() - started) * 1000
            except PixelAccessError as error:
                comparisons.append(
                    {
                        "window": [column, row, width, height],
                        "our_error": error.situation,
                    }
                )
                continue
            expected = dataset.read(
                window=Window(column, row, block.width, block.height),
                out_dtype="float64" if dataset.dtypes[0].startswith("float") else None,
                masked=False,
            )
            # rasterio returns (bands, rows, columns); ours is (rows, columns, bands).
            expected = np.moveaxis(expected, 0, -1)
            if expected.shape != block.data.shape:
                comparisons.append(
                    {
                        "window": [column, row, width, height],
                        "shape_mismatch": [list(expected.shape), list(block.data.shape)],
                    }
                )
                continue
            if np.issubdtype(block.data.dtype, np.floating):
                difference = float(np.nanmax(np.abs(expected - block.data))) if expected.size else 0.0
                equal = difference <= 1e-6
            else:
                difference = None
                equal = bool(np.array_equal(expected.astype(np.int64), block.data.astype(np.int64)))
            comparisons.append(
                {
                    "window": [column, row, width, height],
                    "clipped": block.clipped,
                    "equal": equal,
                    "max_abs_difference": difference,
                    "blocks_read": block.blocks_read,
                    "bytes_read": block.bytes_read,
                    "our_ms": round(elapsed_ms, 3),
                }
            )

        # Statistics over the whole raster, ours against GDAL's masked read.
        started = time.perf_counter()
        full = reader.read_window(0, 0, reader.width, reader.height, allow_sparse=sparse_ok)
        our_full_ms = (time.perf_counter() - started) * 1000
        our_stats = band_statistics(full.band(0), nodata=full.nodata)
        # GDAL's mask may come from a nodata value or from an internal mask band.
        # The comparison follows the same source: a nodata mask is applied, an
        # internal mask is not, because this decoder does not apply mask bands.
        data = dataset.read(1, masked=dataset.nodata is not None)
        started = time.perf_counter()
        gdal_min = float(data.min())
        gdal_max = float(data.max())
        gdal_mean = float(data.mean())
        gdal_count = int(np.ma.count(data))
        gdal_full_ms = (time.perf_counter() - started) * 1000
        record["statistics"] = {
            "ours": our_stats.describe(),
            "gdal": {
                "minimum": gdal_min,
                "maximum": gdal_max,
                "mean": gdal_mean,
                "valid": gdal_count,
            },
            "min_equal": our_stats.minimum == gdal_min,
            "max_equal": our_stats.maximum == gdal_max,
            "valid_equal": our_stats.valid_count == gdal_count,
            "mean_difference": abs((our_stats.mean or 0) - gdal_mean),
            "our_full_read_ms": round(our_full_ms, 3),
            "gdal_full_read_ms": round(gdal_full_ms, 3),
        }

    record["windows"] = comparisons
    record["all_equal"] = bool(comparisons) and all(
        item.get("equal", False) for item in comparisons
    )
    reader.source.close()
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    records = [compare_file(relative) for relative in FILES]
    payload = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "gdal": rasterio.__gdal_version__,
            "rasterio": rasterio.__version__,
        },
        "files": records,
        "summary": {
            "files": len(records),
            "compared": sum(1 for record in records if record.get("usable")),
            "agreement": sum(
                1 for record in records if record.get("usable") and record.get("all_equal")
            ),
            "refused": [
                {"file": record["file"], "situation": record.get("situation")}
                for record in records
                if not record.get("usable")
            ],
        },
    }
    Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    for record in records:
        if not record.get("usable"):
            print(f"{record['file']}: refused {record.get('situation')}")
            continue
        windows = record["windows"]
        bad = [item for item in windows if not item.get("equal")]
        print(
            f"{record['file']}: {len(windows) - len(bad)}/{len(windows)} windows equal, "
            f"stats min={record['statistics']['min_equal']} "
            f"max={record['statistics']['max_equal']} "
            f"count={record['statistics']['valid_equal']}"
            + (f"  BAD {bad}" if bad else "")
        )
    print("summary", payload["summary"]["compared"], "compared,", payload["summary"]["agreement"], "in full agreement")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
