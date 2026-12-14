"""Record what our reader reports for the interoperability fixture set.

Writes a JSON file that `mission010_crosscheck.py` merges with the GDAL result.
Run from backend/ with PYTHONPATH=.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

os.environ.setdefault("TERRAMAP_ENVIRONMENT", "ci")
os.environ.setdefault("TERRAMAP_SESSION_SECRET", "test-session-secret-0123456789abcdef")

import numpy as np  # noqa: E402
import tifffile  # noqa: E402

from app.modules.ingestion.raster import inspect_geotiff  # noqa: E402
from app.modules.ingestion.synthetic import write_geotiff  # noqa: E402

FIX = Path("tests/fixtures/external")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "mission010_ours.json")
work = Path(tempfile.mkdtemp(prefix="m010-"))

GEO = [
    (33550, "d", 3, (10.0, 10.0, 0.0), False),
    (33922, "d", 6, (0.0, 0.0, 0.0, 500000.0, 4500000.0, 0.0), False),
    (34735, "H", 16, (1, 1, 0, 3, 1024, 0, 1, 1, 1025, 0, 1, 1, 3072, 0, 1, 32631), False),
]

our_cog = write_geotiff(work / "synthetic-cog.tif")

subifd = work / "tifffile-subifd-pyramid.tif"
with tifffile.TiffWriter(subifd) as writer:
    writer.write(
        np.zeros((64, 64), dtype=np.uint8),
        tile=(16, 16),
        compression="deflate",
        subifds=2,
        extratags=GEO,
    )
    writer.write(
        np.zeros((32, 32), dtype=np.uint8), tile=(16, 16), compression="deflate", subfiletype=1
    )
    writer.write(
        np.zeros((16, 16), dtype=np.uint8), tile=(16, 16), compression="deflate", subfiletype=1
    )

big = write_geotiff(work / "synthetic-2048.tif", width=2048, height=2048)
big_raw = write_geotiff(
    work / "synthetic-4096-raw.tif", width=4096, height=4096, compress=False
)

files = [
    FIX / "byte.tif",
    FIX / "float32.tif",
    FIX / "int16.tif",
    FIX / "rgbsmall.tif",
    FIX / "cog_strile_arrays_zeroified_when_possible.tif",
    FIX / "empty_nodata.tif",
    our_cog,
    subifd,
    big,
    big_raw,
]

results = []
for path in files:
    # The measurement includes the read, because the reader takes bytes: the
    # whole file is loaded before any header is parsed.
    tracemalloc.start()
    started = time.perf_counter()
    payload = path.read_bytes()
    inspection = inspect_geotiff(payload)
    elapsed = (time.perf_counter() - started) * 1000.0
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    data = inspection.describe()
    results.append(
        {
            "name": path.name,
            "path": str(path.resolve()),
            "size": len(payload),
            "ours": {
                "width": data["width"],
                "height": data["height"],
                "band_count": data["band_count"],
                "dtype": data["dtype"],
                "compression": data["compression"],
                "byte_order": data["byte_order"],
                "tiled": data["tiled"],
                "block_shape": data["block_shape"],
                "overview_count": data["overview_count"],
                "overview_source": data["overview_source"],
                "nodata": data["nodata"],
                "crs_srid": data["crs_srid"],
                "origin": data["origin"],
                "pixel_size": data["pixel_size"],
                "header_before_data": data["header_before_data"],
                "cog_indicators": data["cog_indicators"],
                "notes": data["notes"],
            },
            "our_reader": {
                "elapsed_ms": round(elapsed, 2),
                "peak_traced_kib": round(peak / 1024.0, 1),
                "reads_whole_file": True,
            },
        }
    )

OUT.write_text(json.dumps({"files": results}, indent=2) + "\n", encoding="utf-8")
print("written", OUT.resolve(), "files", len(results))
for item in results:
    print(item["name"], item["ours"]["dtype"], item["ours"]["compression"], item["ours"]["overview_count"], item["our_reader"]["elapsed_ms"], "ms")
