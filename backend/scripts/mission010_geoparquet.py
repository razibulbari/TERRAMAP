"""Evaluate GeoParquet on this platform: cost, contract and read behaviour.

Run in an environment with pyarrow and shapely (not the application env):

    /tmp/rioenv/Scripts/python backend/scripts/mission010_geoparquet.py \
        --out docs/quality/mission-010-geoparquet.json
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import platform
import tempfile
import time
import tracemalloc
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely import from_wkb, to_wkb
from shapely.geometry import Polygon

GEOMETRY_METADATA = {
    "version": "1.1.0",
    "primary_column": "geometry",
    "columns": {
        "geometry": {
            "encoding": "WKB",
            "geometry_types": ["Polygon"],
            "crs": None,
            "edges": "planar",
        }
    },
}


def build(count: int) -> pa.Table:
    polygons = [
        Polygon(
            [
                (400000 + index, 5000000),
                (400640 + index, 5000000),
                (400640 + index, 5000640),
                (400000 + index, 5000640),
                (400000 + index, 5000000),
            ]
        )
        for index in range(count)
    ]
    return pa.table(
        {
            "cell": pa.array([f"SYN-{index:05d}" for index in range(count)]),
            "geometry": pa.array([to_wkb(item) for item in polygons], type=pa.binary()),
        }
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    table = build(1500)
    table = table.replace_schema_metadata({"geo": json.dumps(GEOMETRY_METADATA)})

    work = Path(tempfile.mkdtemp(prefix="geoparquet-"))
    path = work / "synthetic.parquet"

    started = time.perf_counter()
    pq.write_table(table, path, compression="zstd")
    write_ms = (time.perf_counter() - started) * 1000.0

    tracemalloc.start()
    started = time.perf_counter()
    handle = pq.ParquetFile(path)
    raw_metadata = handle.schema_arrow.metadata or {}
    geo_key = b"geo" if b"geo" in raw_metadata else "geo"
    metadata = json.loads(raw_metadata[geo_key])
    read_ms = (time.perf_counter() - started) * 1000.0
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    started = time.perf_counter()
    loaded = pq.read_table(path)
    full_read_ms = (time.perf_counter() - started) * 1000.0
    geometries = [from_wkb(item.as_py()) for item in loaded.column("geometry")]
    valid = sum(1 for item in geometries if item.is_valid)
    bounds = shapely.total_bounds(shapely.union_all(geometries))

    payload = {
        "evaluated": "2026-12-12",
        "environment": {
            "pyarrow": pa.__version__,
            "shapely": shapely.__version__,
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "installed_package_size_mib": {
            name: _package_size(name) for name in ("pyarrow", "shapely")
        },
        "format": {
            "geo_metadata_version": metadata["version"],
            "primary_column": metadata["primary_column"],
            "columns": metadata["columns"],
            "required_by_spec": [
                "parquet file with an optional 'geo' metadata key",
                "primary_column naming the geometry column",
                "encoding WKB or WKT, plus geometry_types",
                "CRS as PROJJSON or null",
                "optional bbox and covering columns for spatial filtering",
            ],
            "crs_absent": metadata["columns"]["geometry"]["crs"] is None,
        },
        "write": {"features": 1500, "file_bytes": path.stat().st_size, "write_ms": round(write_ms, 2)},
        "read_metadata": {"read_ms": round(read_ms, 2), "peak_traced_kib": round(peak / 1024, 1)},
        "read_all": {
            "read_ms": round(full_read_ms, 2),
            "valid_geometries": valid,
            "bounds": [float(value) for value in bounds],
        },
        "conclusion": (
            "GeoParquet 1.1 is readable with pyarrow plus a WKB decoder and one extra "
            "metadata contract. It adds a large binary dependency and one more code path "
            "for a format the qualified sources do not distribute. Not in the initial "
            "production set; revisit when a source offers it or when a row-group level "
            "filter is needed."
        ),
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


def _package_size(name: str) -> float:
    try:
        distribution = importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        return 0.0
    total = 0
    for file in distribution.files or []:
        try:
            total += distribution.locate_file(file).stat().st_size
        except OSError:
            continue
    return round(total / (1024**2), 2)


if __name__ == "__main__":
    raise SystemExit(main())
