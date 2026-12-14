"""Interoperability: GeoTIFF files this project did not write.

The fixtures come from the GDAL autotest data set, which GDAL writes with its
own encoder. They are small and are not geographic datasets of anywhere; see
`tests/fixtures/external/manifest.json` for the source of each file and the
terms under which it was obtained.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.errors import ValidationError
from app.modules.ingestion.raster import inspect_geotiff, validate_raster

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "external"
requires_fixtures = pytest.mark.skipif(
    not (FIXTURES / "byte.tif").exists(),
    reason="external fixtures are not present",
)


def _inspect(name: str):
    return inspect_geotiff((FIXTURES / name).read_bytes())


def test_manifest_records_every_fixture():
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    recorded = {item["filename"] for item in manifest["files"]}
    distributed = {item["filename"] for item in manifest["files"] if item.get("distributed")}
    present = {path.name for path in FIXTURES.iterdir() if path.is_file()}
    assert present - {"manifest.json"} <= recorded
    assert distributed == present - {"manifest.json"}
    for item in manifest["files"]:
        assert item["url"].startswith("https://")
        assert len(item["sha256"]) == 64
        assert item["licence"]


@requires_fixtures
def test_classic_gdal_geotiff_parses():
    inspection = _inspect("byte.tif")
    assert (inspection.width, inspection.height) == (20, 20)
    assert inspection.band_count == 1
    assert inspection.dtype == "uint8"
    assert inspection.compression == "NONE"
    assert inspection.tiled is False
    assert inspection.strip_count == 1
    assert inspection.crs_srid == 26711  # NAD27 / UTM zone 11N, stated in the GeoKeys
    assert inspection.pixel_size == (60.0, 60.0)
    assert inspection.origin == (440720.0, 3751320.0)
    assert inspection.georeferenced is True
    assert inspection.byte_order == "little"

    result = validate_raster(inspection)
    assert result.checks.blocking_failures == []


@requires_fixtures
@pytest.mark.parametrize(
    ("name", "dtype"),
    [("float32.tif", "float32"), ("int16.tif", "int16")],
)
def test_gdal_data_types(name, dtype):
    inspection = _inspect(name)
    assert inspection.dtype == dtype
    assert inspection.crs_srid == 26711
    assert validate_raster(inspection).checks.blocking_failures == []


@requires_fixtures
def test_gdal_rgb_geographic_file():
    inspection = _inspect("rgbsmall.tif")
    assert inspection.band_count == 3
    assert inspection.compression == "DEFLATE"
    assert inspection.model_type == 2
    assert inspection.crs_srid == 4326
    assert inspection.georeferenced is True
    assert inspection.pixel_size is not None and inspection.pixel_size[0] < 0.01


@requires_fixtures
def test_big_endian_classic_tiff_parses():
    inspection = _inspect("classictiff_one_strip_be_long.tif")
    assert inspection.byte_order == "big"
    assert (inspection.width, inspection.height) == (1, 1)
    # No GeoKeys at all: the file is a TIFF, not a georeferenced raster.
    assert inspection.crs_srid is None
    assert inspection.georeferenced is False
    blocked = {check.rule_code for check in validate_raster(inspection).checks.blocking_failures}
    assert {"RASTER_GEOREFERENCED", "RASTER_CRS_DECLARED"} <= blocked


@requires_fixtures
@pytest.mark.parametrize(
    "name", ["bigtiff_one_strip_long.tif", "bigtiff_one_strip_be_long.tif"]
)
def test_bigtiff_is_identified_and_refused(name):
    with pytest.raises(ValidationError) as caught:
        _inspect(name)
    assert "BigTIFF" in caught.value.message
    assert caught.value.errors and caught.value.errors[0]["message"] == "BigTIFF magic 43"


@requires_fixtures
def test_empty_nodata_tag_is_not_a_value():
    inspection = _inspect("empty_nodata.tif")
    assert inspection.nodata is None
    assert any("GDAL_NODATA tag is present but empty" in note for note in inspection.notes)
    check = next(
        item
        for item in validate_raster(inspection).checks.items
        if item.rule_code == "RASTER_NODATA_DECLARED"
    )
    assert check.passed is False


@requires_fixtures
def test_unknown_compression_is_reported_not_guessed():
    inspection = _inspect("unknown_compression.tif")
    assert inspection.compression == "UNKNOWN_65535"
    assert inspection.cog_indicators["compression_allowed"] is False
    result = validate_raster(inspection)
    check = next(
        item for item in result.checks.items if item.rule_code == "RASTER_COMPRESSION"
    )
    assert check.passed is False


@requires_fixtures
def test_tiled_file_with_bad_tile_offset_still_parses():
    inspection = _inspect("tiled_bad_offset.tif")
    assert inspection.tiled is True
    assert inspection.block_shape == (16, 16)
    # The reader reports metadata only; it never follows a tile offset.
    assert inspection.crs_srid is None


@requires_fixtures
def test_gdal_cog_layout_is_recognised():
    inspection = _inspect("cog_strile_arrays_zeroified_when_possible.tif")
    assert inspection.tiled is True
    assert inspection.compression == "LZW"
    assert inspection.crs_srid == 32631
    assert inspection.header_before_data is True
    assert inspection.cog_indicators["has_overviews"] is False
    # The second internal image is a mask, not a reduced-resolution overview.
    assert inspection.overview_count == 0
    assert inspection.ifd_count == 2
    assert any("transparency masks" in note for note in inspection.notes)
    result = validate_raster(inspection)
    cog = next(item for item in result.checks.items if item.rule_code == "RASTER_COG_STRUCTURE")
    assert cog.passed is False
    assert "internal overviews" in cog.message
