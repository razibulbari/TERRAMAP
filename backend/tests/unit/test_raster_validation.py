"""GeoTIFF inspection and raster validation checks."""

from __future__ import annotations

import struct

import pytest

from app.core.errors import ValidationError
from app.modules.ingestion.raster import inspect_geotiff, validate_raster
from app.modules.ingestion.synthetic import write_geotiff

pytestmark = pytest.mark.unit


def _inspect(path):
    return inspect_geotiff(path.read_bytes())


def test_tiled_compressed_geotiff_has_cog_structure(tmp_path):
    path = write_geotiff(tmp_path / "synthetic-cog.tif")
    inspection = _inspect(path)
    assert inspection.width == 32
    assert inspection.height == 32
    assert inspection.band_count == 1
    assert inspection.dtype == "uint8"
    assert inspection.tiled is True
    assert inspection.block_shape == (32, 32)
    assert inspection.compression == "DEFLATE_ADOBE"
    assert inspection.overview_count == 1
    assert inspection.nodata == "255"
    assert inspection.crs_srid == 32631
    assert inspection.model_type == 1
    assert inspection.georeferenced is True
    assert inspection.cog_indicators == {
        "tiled": True,
        "compressed": True,
        "compression_allowed": True,
        "has_overviews": True,
        "header_before_data": True,
        "bigtiff": False,
    }
    assert inspection.overview_source == "ifd_chain"

    result = validate_raster(inspection)
    assert result.checks.blocking_failures == []
    codes = {check.rule_code: check for check in result.checks.items}
    assert codes["RASTER_COG_STRUCTURE"].passed is True
    assert codes["RASTER_NODATA_DECLARED"].passed is True


def test_striped_uncompressed_geotiff_fails_cog_indicators(tmp_path):
    path = write_geotiff(
        tmp_path / "synthetic-strips.tif", tiled=False, overviews=False, compress=False
    )
    inspection = _inspect(path)
    assert inspection.tiled is False
    assert inspection.strip_count == 1
    assert inspection.overview_count == 0
    assert inspection.compression == "NONE"

    result = validate_raster(inspection)
    failing = {check.rule_code for check in result.checks.failures}
    assert {"RASTER_TILED", "RASTER_HAS_OVERVIEWS", "RASTER_COG_STRUCTURE"} <= failing
    assert result.checks.blocking_failures == []


def test_missing_geokeys_blocks_and_does_not_assume_wgs84(tmp_path):
    path = write_geotiff(tmp_path / "synthetic-nokeys.tif", with_geokeys=False)
    inspection = _inspect(path)
    assert inspection.crs_srid is None
    assert inspection.model_type is None

    result = validate_raster(inspection)
    blocked = {check.rule_code for check in result.checks.blocking_failures}
    assert {"RASTER_CRS_DECLARED", "RASTER_CRS_IDENTIFIED", "RASTER_MODEL_TYPE"} <= blocked


def test_vertical_geokey_is_reported_separately_from_horizontal_crs(tmp_path):
    path = write_geotiff(
        tmp_path / "synthetic-vertical.tif", srid=4326, vertical_srid=3855
    )
    inspection = _inspect(path)
    assert inspection.crs_srid == 4326
    assert inspection.vertical_crs_srid == 3855
    assert inspection.describe()["vertical_crs_srid"] == 3855
    result = validate_raster(inspection)
    check = next(
        item for item in result.checks.items if item.rule_code == "RASTER_VERTICAL_REFERENCE"
    )
    assert check.severity == "info"
    assert "3855" in check.message


def test_absent_vertical_geokey_remains_unknown(tmp_path):
    path = write_geotiff(tmp_path / "synthetic-no-vertical.tif", srid=4326)
    inspection = _inspect(path)
    assert inspection.vertical_crs_srid is None
    result = validate_raster(inspection)
    check = next(
        item for item in result.checks.items if item.rule_code == "RASTER_VERTICAL_REFERENCE"
    )
    assert "no vertical CRS" in check.message


def test_missing_nodata_is_a_warning(tmp_path):
    path = write_geotiff(tmp_path / "synthetic-nonodata.tif", nodata=None)
    inspection = _inspect(path)
    assert inspection.nodata is None
    result = validate_raster(inspection)
    check = next(item for item in result.checks.items if item.rule_code == "RASTER_NODATA_DECLARED")
    assert check.passed is False
    assert check.severity == "warning"


def test_bigtiff_is_refused(tmp_path):
    path = tmp_path / "synthetic-bigtiff.tif"
    path.write_bytes(b"II" + struct.pack("<H", 43) + b"\x00" * 16)
    with pytest.raises(ValidationError, match="BigTIFF"):
        _inspect(path)


def test_short_file_is_refused(tmp_path):
    path = tmp_path / "synthetic-short.tif"
    path.write_bytes(b"II")
    with pytest.raises(ValidationError):
        _inspect(path)


def test_wrong_magic_is_refused(tmp_path):
    path = tmp_path / "synthetic-magic.tif"
    path.write_bytes(b"II" + struct.pack("<H", 41) + b"\x00" * 8)
    with pytest.raises(ValidationError, match="magic"):
        _inspect(path)


def test_truncated_ifd_is_refused(tmp_path):
    path = tmp_path / "synthetic-truncated.tif"
    path.write_bytes(b"II" + struct.pack("<HI", 42, 8) + struct.pack("<H", 12))
    with pytest.raises(ValidationError):
        _inspect(path)
