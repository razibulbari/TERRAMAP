"""Mission 014: compare TERRAMAP's GeoTIFF writer with GDAL/Rasterio.

This script deliberately has two halves that run under different interpreters:

  generate <dir>          project venv, uses TERRAMAP's writer and reader
  compare <dir>           isolated rasterio venv, reads TERRAMAP's files
  verify-external <dir>   project venv, reads files written by rasterio

`compare` writes the report and a rasterio reference file per case; it exits
non-zero on any pixel or metadata disagreement. Rasterio is an evaluation tool
only and is not a production dependency.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CASES = (
    ("uint8-single", 37, 23, 1, "uint8", 255.0, 8),
    ("uint16-two-band", 48, 33, 2, "uint16", 65535.0, 16),
    ("float32-single", 29, 41, 1, "float32", -9999.0, 32),
    ("float32-no-nodata", 31, 17, 1, "float32", None, 16),
    ("edge-strips", 19, 17, 1, "uint8", 0.0, 5),
)

SRID = 32646
ORIGIN = (500000.0, 2500000.0)
PIXEL_SIZE = (30.0, -30.0)


def _synthetic(width: int, height: int, bands: int, dtype: str, nodata: float | None):
    rng = np.random.default_rng(width * 1009 + height)
    if dtype.startswith("float"):
        data = (rng.random((height, width, bands)) * 1000.0 - 500.0).astype(dtype)
    else:
        info = np.iinfo(dtype)
        high = min(info.max, 60000)
        data = rng.integers(0, high, size=(height, width, bands)).astype(dtype)
    if nodata is not None:
        data[0, 0, 0] = nodata
        data[-1, -1, 0] = nodata
    return data


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _band_sha(data: np.ndarray, band: int) -> str:
    return hashlib.sha256(np.ascontiguousarray(data[:, :, band]).tobytes()).hexdigest()


def generate(out: Path) -> int:
    from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter

    out.mkdir(parents=True, exist_ok=True)
    (out / "expected").mkdir(exist_ok=True)
    manifest = {"crs": f"EPSG:{SRID}", "origin": ORIGIN, "pixel_size": PIXEL_SIZE, "cases": []}
    for name, width, height, bands, dtype, nodata, strip_rows in CASES:
        data = _synthetic(width, height, bands, dtype, nodata)
        path = out / f"{name}.tif"
        spec = GeoTiffSpec(
            width=width,
            height=height,
            bands=bands,
            dtype=dtype,
            srid=SRID,
            origin=ORIGIN,
            pixel_size=PIXEL_SIZE,
            nodata=nodata,
            strip_rows=min(strip_rows, height),
        )
        with path.open("w+b") as handle:
            writer = StreamingGeoTiffWriter(handle, spec)
            for row in range(0, height, spec.strip_rows):
                writer.write_rows(data[row : row + spec.strip_rows])
            writer.close()
        np.save(out / "expected" / f"{name}.npy", data)
        manifest["cases"].append(
            {
                "name": name,
                "file": path.name,
                "expected": f"expected/{name}.npy",
                "width": width,
                "height": height,
                "bands": bands,
                "dtype": dtype,
                "nodata": nodata,
                "strip_rows": spec.strip_rows,
                "sha256": _sha(path),
                "band_sha256": [_band_sha(data, band) for band in range(bands)],
                "size_bytes": path.stat().st_size,
            }
        )
        print(f"generated {path.name} ({path.stat().st_size} bytes)")
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return 0


def _compare_metadata(case: dict, dataset, expected: np.ndarray, transform) -> list[dict]:
    meta = {
        "width": dataset.width,
        "height": dataset.height,
        "bands": dataset.count,
        "dtype": np.dtype(dataset.dtypes[0]).name,
        "nodata": dataset.nodata,
        "crs": dataset.crs.to_string() if dataset.crs else None,
        "transform": [transform.c, transform.f, transform.a, transform.e],
        "compression": dataset.profile.get("compression"),
        "tiled": bool(dataset.profile.get("tiled")),
        "block_shapes": [list(shape) for shape in dataset.block_shapes],
        "overviews": len(dataset.overviews(1)),
    }
    problems: list[dict] = []
    for key in ("width", "height", "bands", "dtype"):
        if meta[key] != case[key]:
            problems.append({"field": key, "expected": case[key], "actual": meta[key]})
    if meta["nodata"] != case["nodata"]:
        problems.append({"field": "nodata", "expected": case["nodata"], "actual": meta["nodata"]})
    if meta["crs"] != f"EPSG:{SRID}":
        problems.append({"field": "crs", "expected": f"EPSG:{SRID}", "actual": meta["crs"]})
    wanted_transform = [ORIGIN[0], ORIGIN[1], PIXEL_SIZE[0], PIXEL_SIZE[1]]
    for index, field in enumerate(("origin_x", "origin_y", "pixel_width", "pixel_height")):
        if abs(meta["transform"][index] - wanted_transform[index]) > 1e-9:
            problems.append(
                {
                    "field": f"transform.{field}",
                    "expected": wanted_transform[index],
                    "actual": meta["transform"][index],
                }
            )
    if meta["compression"] not in (None, "none", "NONE"):
        problems.append({"field": "compression", "expected": "none", "actual": meta["compression"]})
    if meta["overviews"] != 0:
        problems.append({"field": "overviews", "expected": 0, "actual": meta["overviews"]})
    return [{"case": case["name"], **item} for item in problems] + [
        {"case": case["name"], "field": "metadata", "actual": meta}
    ]


def compare(out: Path) -> int:
    import rasterio
    from rasterio.transform import from_origin

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    report = {
        "reader": {"library": "rasterio", "version": rasterio.__version__, "gdal": rasterio.__gdal_version__},
        "cases": [],
        "disagreements": [],
        "notes": [],
    }
    (out / "rasterio").mkdir(exist_ok=True)
    for case in manifest["cases"]:
        expected = np.load(out / case["expected"])
        path = out / case["file"]
        with rasterio.open(path) as dataset:
            actual = np.transpose(dataset.read(), (1, 2, 0))
            checksums = [hashlib.sha256(actual[:, :, band].tobytes()).hexdigest() for band in range(actual.shape[2])]
            entry = {
                "name": case["name"],
                "pixel_equal": bool(np.array_equal(actual, expected)),
                "band_sha256_match": checksums == case["band_sha256"],
                "metadata": {
                    "width": dataset.width,
                    "height": dataset.height,
                    "bands": dataset.count,
                    "dtype": np.dtype(dataset.dtypes[0]).name,
                    "nodata": dataset.nodata,
                    "crs": dataset.crs.to_string() if dataset.crs else None,
                    "transform": list(dataset.transform)[:6],
                    "compression": dataset.profile.get("compression"),
                    "tiled": bool(dataset.profile.get("tiled")),
                    "block_shapes": [list(shape) for shape in dataset.block_shapes],
                    "overview_count": len(dataset.overviews(1)),
                    "mask_flags": list(dataset.mask_flag_enums[0]) if dataset.mask_flag_enums else [],
                },
                "source_sha256": case["sha256"],
            }
            if not entry["pixel_equal"]:
                report["disagreements"].append({"case": case["name"], "field": "pixels"})
            if not entry["band_sha256_match"]:
                report["disagreements"].append({"case": case["name"], "field": "band_sha256"})
            for key, wanted in (
                ("width", case["width"]),
                ("height", case["height"]),
                ("bands", case["bands"]),
                ("dtype", case["dtype"]),
                ("nodata", case["nodata"]),
                ("crs", f"EPSG:{SRID}"),
            ):
                actual_value = entry["metadata"][key]
                if key == "crs":
                    if actual_value != wanted:
                        report["disagreements"].append(
                            {"case": case["name"], "field": key, "expected": wanted, "actual": actual_value}
                        )
                elif actual_value != wanted:
                    report["disagreements"].append(
                        {"case": case["name"], "field": key, "expected": wanted, "actual": actual_value}
                    )
            if entry["metadata"]["compression"] not in (None, "none", "NONE"):
                report["disagreements"].append(
                    {"case": case["name"], "field": "compression", "actual": entry["metadata"]["compression"]}
                )
            if entry["metadata"]["overview_count"]:
                report["disagreements"].append(
                    {"case": case["name"], "field": "overviews", "actual": entry["metadata"]["overview_count"]}
                )
            report["cases"].append(entry)
            # Independent writer for the return trip; project venv verifies it.
            external = out / "rasterio" / f"{case['name']}.tif"
            profile = {
                "driver": "GTiff",
                "width": case["width"],
                "height": case["height"],
                "count": case["bands"],
                "dtype": case["dtype"],
                "crs": f"EPSG:{SRID}",
                "transform": from_origin(ORIGIN[0], ORIGIN[1], PIXEL_SIZE[0], abs(PIXEL_SIZE[1])),
                "nodata": case["nodata"],
                "compress": "none",
                "tiled": False,
            }
            with rasterio.open(external, "w", **profile) as target:
                for band in range(case["bands"]):
                    target.write(expected[:, :, band], band + 1)
    report["notes"] = [
        "TERRAMAP writes uncompressed, stripped, little-endian GeoTIFF with projected GeoKeys only.",
        "No overviews are written, so Rasterio reports 0 overviews; this is a documented limitation, not COG compliance.",
        "The float32 nodata value is written as text in GDAL_NODATA and read back exactly by Rasterio.",
    ]
    (out / "interop-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"cases": len(report["cases"]), "disagreements": report["disagreements"]}, indent=2))
    return 1 if report["disagreements"] else 0


def verify_external(out: Path) -> int:
    from app.modules.ingestion.pixels import open_raster_stream
    from app.modules.ingestion.raster import inspect_geotiff

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    problems: list[dict] = []
    for case in manifest["cases"]:
        path = out / "rasterio" / case["file"]
        expected = np.load(out / case["expected"])
        data = path.read_bytes()
        inspection = inspect_geotiff(data)
        if inspection.crs_srid != SRID:
            problems.append({"case": case["name"], "field": "crs", "actual": inspection.crs_srid})
        if inspection.width != case["width"] or inspection.height != case["height"]:
            problems.append({"case": case["name"], "field": "shape"})
        with path.open("rb") as handle:
            reader = open_raster_stream(handle)
            block = reader.read_window(0, 0, reader.width, reader.height)
            if not np.array_equal(block.data, expected):
                problems.append({"case": case["name"], "field": "pixels"})
            if reader.nodata != case["nodata"]:
                problems.append(
                    {"case": case["name"], "field": "nodata", "actual": reader.nodata}
                )
    print(json.dumps({"checked": len(manifest["cases"]), "problems": problems}, indent=2))
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("generate", "compare", "verify-external"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    if args.mode == "generate":
        return generate(args.directory)
    if args.mode == "compare":
        return compare(args.directory)
    return verify_external(args.directory)


if __name__ == "__main__":
    sys.exit(main())
