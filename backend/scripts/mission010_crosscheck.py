"""Cross-check our raster reader against GDAL through rasterio and rio-cogeo.

Run in an environment that has rasterio and rio-cogeo (not the application
environment; this is a measurement tool):

    /tmp/rioenv/Scripts/python backend/scripts/mission010_crosscheck.py \
        --ours /tmp/mission010_ours.json --out docs/quality/mission-010-gdal-crosscheck.json
"""

from __future__ import annotations

import argparse
import json
import platform
import time
import tracemalloc
from pathlib import Path

import rasterio
from rasterio import __gdal_version__, __geos_version__
from rasterio.errors import RasterioIOError
from rio_cogeo.cogeo import cog_validate

COMPRESSION_ALIASES = {
    "deflate_adobe": "deflate",
    "deflate": "deflate",
    "lzw": "lzw",
    "none": "none",
    "packbits": "packbits",
    "zstd": "zstd",
    "lerc": "lerc",
    "webp": "webp",
    "jpeg": "jpeg",
}


def _compression(value: str | None) -> str:
    if not value:
        return "unknown"
    key = value.strip().lower().replace(" ", "_")
    return COMPRESSION_ALIASES.get(key, key)


def _epsg(crs) -> int | None:  # noqa: ANN001
    try:
        return crs.to_epsg() if crs is not None else None
    except Exception:  # noqa: BLE001
        return None


def _disagreements(ours: dict, gdal: dict) -> list[str]:
    findings: list[str] = []
    for key in ("width", "height", "band_count"):
        if ours.get(key) != gdal.get(key):
            findings.append(f"{key}: ours {ours.get(key)} vs GDAL {gdal.get(key)}")
    if _compression(ours.get("compression")) != _compression(gdal.get("compression")):
        findings.append(
            f"compression: ours {ours.get('compression')} vs GDAL {gdal.get('compression')}"
        )
    if ours.get("overview_count") != gdal.get("overview_count"):
        findings.append(
            f"overview count: ours {ours.get('overview_count')} vs GDAL {gdal.get('overview_count')}"
        )
    if ours.get("crs_srid") != gdal.get("crs_srid"):
        findings.append(f"CRS: ours {ours.get('crs_srid')} vs GDAL {gdal.get('crs_srid')}")
    if (ours.get("dtype") or "").lower() != (gdal.get("dtype") or "").lower():
        findings.append(f"dtype: ours {ours.get('dtype')} vs GDAL {gdal.get('dtype')}")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ours", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    ours_payload = json.loads(Path(args.ours).read_text(encoding="utf-8"))
    merged = []
    for item in ours_payload["files"]:
        path = Path(item["path"]) if "path" in item else None
        if path is None or not path.exists():
            continue
        gdal: dict = {"opened": False}
        cog: dict = {}
        tracemalloc.start()
        started = time.perf_counter()
        try:
            with rasterio.open(path) as source:
                gdal = {
                    "opened": True,
                    "driver": source.driver,
                    "width": source.width,
                    "height": source.height,
                    "band_count": source.count,
                    "dtype": source.dtypes[0],
                    "compression": (source.profile.get("compress") or "none"),
                    "tiled": source.is_tiled,
                    "block_shape": list(source.block_shapes[0]) if source.block_shapes else None,
                    "overview_count": len(source.overviews(1)),
                    "crs_srid": _epsg(source.crs),
                    "bounds": list(source.bounds),
                    "nodata": source.nodata,
                    "is_bigtiff": bool(
                        getattr(source, "is_bigtiff", None)
                        or (source.tags() or {}).get("BIGTIFF")
                        not in (None, "NO", "FALSE", 0, False)
                    ),
                }
        except (RasterioIOError, ValueError) as exc:
            gdal = {"opened": False, "error": f"{type(exc).__name__}: {exc}"}
        elapsed = (time.perf_counter() - started) * 1000.0
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        gdal["open_ms"] = round(elapsed, 2)
        gdal["peak_traced_kib"] = round(peak / 1024.0, 1)

        try:
            outcome = cog_validate(str(path))
            valid, errors, warnings = outcome[0], outcome[1], outcome[2]
            info = outcome[3] if len(outcome) > 3 else {}
            cog = {
                "is_cog": bool(valid),
                "errors": list(errors),
                "warnings": list(warnings),
                "info": info,
            }
        except Exception as exc:  # noqa: BLE001
            cog = {"is_cog": None, "errors": [f"{type(exc).__name__}: {exc}"], "warnings": []}

        merged.append(
            {
                "name": item["name"],
                "size": item["size"],
                "ours": item["ours"],
                "our_reader": item["our_reader"],
                "gdal": gdal,
                "cog_validate": cog,
                "disagreements": _disagreements(item["ours"], gdal),
            }
        )

    payload = {
        "tooling": {
            "rasterio": rasterio.__version__,
            "gdal": __gdal_version__,
            "geos": __geos_version__,
            "rio_cogeo": __import__("rio_cogeo").__version__,
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "method": (
            "Our reader parsed the whole file in the application environment. GDAL "
            "opened the file through rasterio in a separate virtual environment and "
            "rio-cogeo validated it against the COG requirements."
        ),
        "files": merged,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    for item in merged:
        print(
            item["name"],
            "| gdal:", item["gdal"].get("dtype"), item["gdal"].get("compression"),
            "ovr", item["gdal"].get("overview_count"),
            "| cog:", item["cog_validate"].get("is_cog"),
            "| disagreements:", item["disagreements"],
        )
    print("written", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
