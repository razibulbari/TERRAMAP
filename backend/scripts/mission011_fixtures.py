"""Write the Mission 011 decoder fixtures.

Run it with GDAL available (a throwaway environment with rasterio and tifffile):

    /tmp/rioenv/Scripts/python backend/scripts/mission011_fixtures.py

The files are written by GDAL and by tifffile, not by TERRAMAP, so the decoder is
tested against independent encoders. The pixel values follow a formula that the
tests repeat, so a decoded value can be checked without a second file. None of
the files is geographic data: the pixels are a pattern and the georeference is an
arbitrary UTM point far from the study area.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import rasterio
import tifffile
from rasterio.enums import ColorInterp  # noqa: F401  (kept for clarity of intent)
from rasterio.shutil import copy as rio_copy
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "tests" / "fixtures" / "external" / "generated"
ORIGIN_X = 400_000.0
ORIGIN_Y = 5_000_000.0
PIXEL = 10.0
SRID = 32631


def pattern_8(rows: int, columns: int, band: int = 0) -> np.ndarray:
    y, x = np.mgrid[0:rows, 0:columns]
    return ((x * 7 + y * 13 + band * 29) % 256).astype("uint8")


def pattern_16(rows: int, columns: int, band: int = 0) -> np.ndarray:
    y, x = np.mgrid[0:rows, 0:columns]
    return ((x * 37 + y * 11 + band * 101) % 65536).astype("uint16")


def pattern_i16(rows: int, columns: int) -> np.ndarray:
    y, x = np.mgrid[0:rows, 0:columns]
    return (((x * 5 + y * 3) % 2001) - 1000).astype("int16")


def write(path: Path, data: np.ndarray, **options) -> None:
    bands = 1 if data.ndim == 2 else data.shape[0]
    height = data.shape[-2]
    width = data.shape[-1]
    profile = {
        "driver": "GTiff",
        "width": width,
        "height": height,
        "count": bands,
        "dtype": data.dtype.name,
        "crs": f"EPSG:{SRID}",
        "transform": from_origin(ORIGIN_X, ORIGIN_Y, PIXEL, PIXEL),
        **options,
    }
    with rasterio.open(path, "w", **profile) as dataset:
        if bands == 1:
            dataset.write(data, 1)
        else:
            dataset.write(data)
        if options.get("_overviews"):
            pass
    if options.get("_overviews"):
        with rasterio.open(path, "r+") as dataset:
            dataset.build_overviews([2, 4], rasterio.enums.Resampling.nearest)


def main() -> int:
    TARGET.mkdir(parents=True, exist_ok=True)
    written: list[tuple[str, str]] = []

    # 1. LZW with the horizontal predictor, tiled 256, 8-bit.
    data = pattern_8(384, 512)
    path = TARGET / "gdal_lzw_predictor.tif"
    write(path, data, tiled=True, blockxsize=256, blockysize=256, compress="lzw", predictor=2, nodata=0)
    written.append((path.name, "GDAL LZW, tiled 256, horizontal predictor, uint8, nodata 0"))

    # 2. LZW with the predictor on 16-bit, stripped.
    data = pattern_16(200, 300)
    path = TARGET / "gdal_lzw_predictor16.tif"
    write(path, data, tiled=False, compress="lzw", predictor=2, nodata=65535)
    written.append((path.name, "GDAL LZW, strips, horizontal predictor, uint16, nodata 65535"))

    # 3. DEFLATE, three chunky bands, strips of 32 rows.
    data = np.stack([pattern_8(150, 200, band) for band in range(3)])
    path = TARGET / "gdal_deflate_rgb.tif"
    write(path, data, tiled=False, blockysize=32, compress="deflate")
    written.append((path.name, "GDAL DEFLATE, strips of 32 rows, 3 chunky bands, uint8"))

    # 4. PackBits.
    data = pattern_8(300, 300)
    path = TARGET / "gdal_packbits.tif"
    write(path, data, tiled=False, blockysize=64, compress="packbits", nodata=9)
    written.append((path.name, "GDAL PackBits, strips of 64 rows, uint8, nodata 9"))

    # 5. Signed 16-bit with negative values.
    data = pattern_i16(90, 120)
    path = TARGET / "gdal_int16_strips.tif"
    write(path, data, tiled=False, blockysize=16, compress="lzw")
    written.append((path.name, "GDAL LZW, strips, int16 with negative values"))

    # 6. Three separate planes, which is a distinct block layout.
    data = np.stack([pattern_8(80, 100, band) for band in range(3)])
    path = TARGET / "gdal_rgb_planar.tif"
    write(path, data, tiled=False, blockysize=80, compress="none", interleave="band")
    written.append((path.name, "GDAL, PlanarConfiguration 2, 3 bands, uint8"))

    # 7. A real COG from GDAL's COG driver, with overviews and tiles.
    data = pattern_16(512, 512)
    path = TARGET / "gdal_cog_uint16.tif"
    write(TARGET / "cog-source-uint16.tif", data, tiled=True, blockxsize=256, blockysize=256, compress="deflate", nodata=0)
    with rasterio.open(TARGET / "cog-source-uint16.tif", "r+") as source:
        source.build_overviews([2, 4], rasterio.enums.Resampling.nearest)
    with rasterio.open(TARGET / "cog-source-uint16.tif") as source:
        rio_copy(
            source,
            path,
            driver="COG",
            COMPRESS="DEFLATE",
            BLOCKSIZE="256",
            OVERVIEW_RESAMPLING="NEAREST",
        )
    (TARGET / "cog-source-uint16.tif").unlink()
    written.append((path.name, "GDAL COG driver, DEFLATE, 256 tiles, 2 overviews, uint16, nodata 0"))

    # 8. An independent LZW pyramid written by tifffile, with SubIFDs.
    data = pattern_8(96, 128)
    path = TARGET / "tifffile_lzw_pyramid.tif"
    small = data[::2, ::2]
    smallest = small[::2, ::2]
    with tifffile.TiffWriter(path) as writer:
        writer.write(data, tile=(32, 32), compression="lzw", subifds=2, metadata=None)
        writer.write(small, tile=(16, 16), compression="lzw", subfiletype=1, metadata=None)
        writer.write(smallest, tile=(16, 16), compression="lzw", subfiletype=1, metadata=None)
    written.append((path.name, "tifffile LZW pyramid with SubIFDs, 32-pixel tiles, uint8"))

    # 9. A truncated file: a copy of an external file with its tail removed.
    source_file = ROOT / "tests" / "fixtures" / "external" / "byte.tif"
    if source_file.exists():
        path = TARGET / "truncated_byte.tif"
        payload = source_file.read_bytes()
        path.write_bytes(payload[: len(payload) // 2])
        written.append((path.name, "Truncated copy of byte.tif, made here for the truncation test"))

    manifest = {
        "note": (
            "SYNTHETIC fixtures generated by GDAL 3.12.2 (rasterio 1.5.2) and by "
            "tifffile 2025.10.16. The pixels are a formula, not imagery. The "
            "georeference is an arbitrary EPSG:32631 point at 2 E, 45 N, nowhere "
            "near the study area. No real geographic data is present."
        ),
        "generator": "backend/scripts/mission011_fixtures.py",
        "terms": "Written by this project with GDAL (MIT/X) and tifffile (BSD-3); no third-party data.",
        "files": [
            {
                "filename": name,
                "purpose": purpose,
                "sha256": hashlib.sha256((TARGET / name).read_bytes()).hexdigest(),
                "bytes": (TARGET / name).stat().st_size,
            }
            for name, purpose in written
        ],
    }
    (TARGET / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for name, purpose in written:
        print(name, (TARGET / name).stat().st_size, purpose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
