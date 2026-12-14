"""Cross-check the GeoTIFF reader against tifffile, an independent implementation.

tifffile is not used by the application. It writes and reads the same files with
its own encoder, so agreement between the two is evidence about the container,
not about our own writer. The test is skipped when tifffile is not installed;
it is a development and CI dependency only.
"""

from __future__ import annotations

import numpy as np
import pytest

from app.core.errors import ValidationError
from app.modules.ingestion.raster import inspect_geotiff, validate_raster

tifffile = pytest.importorskip("tifffile")

pytestmark = pytest.mark.unit

GEOKEYS = (
    1,
    1,
    0,
    3,
    1024,
    0,
    1,
    1,  # model type: projected
    1025,
    0,
    1,
    1,  # raster type: PixelIsArea
    3072,
    0,
    1,
    32631,  # EPSG code
)

GEOTAGS = [
    (33550, "d", 3, (10.0, 10.0, 0.0), False),
    (33922, "d", 6, (0.0, 0.0, 0.0, 500000.0, 4500000.0, 0.0), False),
    (34735, "H", len(GEOKEYS), GEOKEYS, False),
]


def _write(path, array, **kwargs):
    tifffile.imwrite(path, array, extratags=GEOTAGS, **kwargs)
    return path


@pytest.mark.parametrize(
    ("name", "array", "kwargs", "expected_dtype", "compression"),
    [
        (
            "le-deflate-uint16",
            np.arange(64, dtype=np.uint16).reshape(8, 8),
            {"byteorder": "<", "compression": "deflate"},
            "uint16",
            "DEFLATE",
        ),
        (
            "be-none-int16",
            (np.arange(64, dtype=np.int16) - 32).reshape(8, 8),
            {"byteorder": ">", "compression": None},
            "int16",
            "NONE",
        ),
        (
            "be-lzw-float32",
            np.random.default_rng(1).random((8, 8)).astype(np.float32),
            {"byteorder": ">", "compression": "lzw"},
            "float32",
            "LZW",
        ),
        (
            "le-zlib-float64",
            np.random.default_rng(2).random((8, 8)),
            {"byteorder": "<", "compression": "zlib"},
            "float64",
            "DEFLATE_ADOBE",
        ),
    ],
)
def test_reader_agrees_with_tifffile(tmp_path, name, array, kwargs, expected_dtype, compression):
    path = _write(tmp_path / f"{name}.tif", array, **kwargs)

    with tifffile.TiffFile(path) as handle:
        page = handle.pages[0]
        library_dtype = str(page.dtype)
        library_shape = page.shape
        library_byteorder = handle.byteorder

    inspection = inspect_geotiff(path.read_bytes())
    assert (inspection.width, inspection.height) == (library_shape[1], library_shape[0])
    assert inspection.dtype == expected_dtype == library_dtype
    assert inspection.compression == compression
    assert inspection.byte_order == ("little" if library_byteorder == "<" else "big")
    assert inspection.crs_srid == 32631
    assert validate_raster(inspection).checks.blocking_failures == []


def test_float_nodata_is_read(tmp_path):
    path = tmp_path / "nodata.tif"
    tifffile.imwrite(
        path,
        np.zeros((8, 8), dtype=np.float32),
        extratags=GEOTAGS + [(42113, "s", 6, "-9999", False)],
    )
    inspection = inspect_geotiff(path.read_bytes())
    assert inspection.nodata == "-9999"
    assert inspection.dtype == "float32"


def test_three_band_rgb_is_read_as_three_bands(tmp_path):
    array = np.zeros((8, 8, 3), dtype=np.uint8)
    path = _write(tmp_path / "rgb.tif", array, byteorder="<", compression="deflate", photometric="rgb")
    with tifffile.TiffFile(path) as handle:
        assert handle.pages[0].samplesperpixel == 3
    inspection = inspect_geotiff(path.read_bytes())
    assert inspection.band_count == 3
    assert inspection.dtype == "uint8"


def test_uncompressed_without_geotags_is_refused_on_crs(tmp_path):
    path = tmp_path / "nogeo.tif"
    tifffile.imwrite(path, np.zeros((8, 8), dtype=np.uint8))
    inspection = inspect_geotiff(path.read_bytes())
    assert inspection.crs_srid is None
    blocked = {check.rule_code for check in validate_raster(inspection).checks.blocking_failures}
    assert {"RASTER_GEOREFERENCED", "RASTER_CRS_DECLARED", "RASTER_MODEL_TYPE"} <= blocked


def test_subifd_pyramid_overviews_are_counted(tmp_path):
    path = tmp_path / "subifd.tif"
    with tifffile.TiffWriter(path) as writer:
        writer.write(
            np.zeros((64, 64), dtype=np.uint8),
            tile=(16, 16),
            compression="deflate",
            subifds=2,
            extratags=GEOTAGS,
        )
        writer.write(
            np.zeros((32, 32), dtype=np.uint8),
            tile=(16, 16),
            compression="deflate",
            subfiletype=1,
        )
        writer.write(
            np.zeros((16, 16), dtype=np.uint8),
            tile=(16, 16),
            compression="deflate",
            subfiletype=1,
        )

    with tifffile.TiffFile(path) as handle:
        assert len(handle.pages[0].pages) == 2

    inspection = inspect_geotiff(path.read_bytes())
    assert inspection.overview_count == 2
    assert inspection.overview_source == "subifd"
    # tifffile streams: the SubIFDs come after the first tile data, so this is a
    # correct pyramid but not a COG layout.
    assert inspection.header_before_data is False
    assert inspection.cog_indicators["has_overviews"] is True
    result = validate_raster(inspection)
    cog = next(item for item in result.checks.items if item.rule_code == "RASTER_COG_STRUCTURE")
    assert cog.passed is False
    assert "metadata before pixel data" in cog.message


def test_bigtiff_written_by_tifffile_is_refused(tmp_path):
    path = tmp_path / "big.tif"
    tifffile.imwrite(path, np.zeros((8, 8), dtype=np.uint8), bigtiff=True, extratags=GEOTAGS)
    with pytest.raises(ValidationError, match="BigTIFF"):
        inspect_geotiff(path.read_bytes())


def test_tifffile_compression_matches_our_name(tmp_path):
    cases = {"none": "NONE", "deflate": "DEFLATE", "lzw": "LZW", "zlib": "DEFLATE_ADOBE"}
    for library_name, our_name in cases.items():
        path = tmp_path / f"{library_name}.tif"
        tifffile.imwrite(
            path,
            np.zeros((8, 8), dtype=np.uint8),
            compression=None if library_name == "none" else library_name,
        )
        assert inspect_geotiff(path.read_bytes()).compression == our_name
