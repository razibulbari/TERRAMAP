"""Vector reading, validation and normalisation with synthetic fixtures."""

from __future__ import annotations

import json

import pytest

from app.core.errors import AppError
from app.modules.ingestion.synthetic import (
    synthetic_geojson,
    write_geojson,
    write_geopackage,
)
from app.modules.ingestion.vector import (
    normalise_features,
    read_geojson,
    read_vector,
    validate_vector,
)

pytestmark = pytest.mark.unit


def _read(**kwargs):
    payload = json.dumps(synthetic_geojson(**kwargs)).encode()
    return read_geojson(payload)


def test_valid_document_passes_blocking_checks():
    document = _read()
    result = validate_vector(document, expected_family="polygon")
    assert result.feature_count == 6
    assert result.checks.blocking_failures == []
    assert result.crs.srid == 32631
    assert result.geometry_types == {"POLYGON": 6}
    assert result.bbox is not None
    assert result.checks.summary()["blocking_failed"] == 0


def test_missing_crs_is_blocking_and_not_assumed():
    result = validate_vector(_read(crs=None))
    failed = {check.rule_code for check in result.checks.blocking_failures}
    assert "VECTOR_CRS_DECLARED" in failed
    assert "VECTOR_CRS_IDENTIFIED" in failed
    assert result.crs.srid is None


def test_empty_geometry_is_blocking():
    result = validate_vector(_read(empty=True))
    assert "VECTOR_GEOMETRY_NON_EMPTY" in {
        check.rule_code for check in result.checks.blocking_failures
    }
    assert result.empty_features


def test_missing_geometry_is_blocking():
    result = validate_vector(_read(omit_geometry=True))
    assert "VECTOR_GEOMETRY_PRESENT" in {
        check.rule_code for check in result.checks.blocking_failures
    }
    assert result.missing_geometry


def test_invalid_geometry_is_a_warning_not_a_silent_fix():
    result = validate_vector(_read(invalid=True))
    assert result.checks.blocking_failures == []
    check = next(item for item in result.checks.items if item.rule_code == "VECTOR_GEOMETRY_VALID")
    assert check.passed is False
    assert check.severity == "warning"
    assert result.invalid_features


def test_wrong_geometry_family_is_blocking():
    result = validate_vector(_read(), expected_family="line")
    assert "VECTOR_GEOMETRY_FAMILY" in {
        check.rule_code for check in result.checks.blocking_failures
    }


def test_duplicates_are_reported():
    result = validate_vector(_read(duplicate=True))
    assert result.duplicate_geometries == 1
    assert result.duplicate_features == 1
    codes = {check.rule_code: check for check in result.checks.items}
    assert codes["VECTOR_DUPLICATE_FEATURE"].severity == "warning"
    assert codes["VECTOR_DUPLICATE_FEATURE"].passed is False


def test_empty_document_is_blocking():
    payload = json.dumps(
        {"type": "FeatureCollection", "features": [], "crs": {"properties": {"name": "EPSG:32631"}}}
    ).encode()
    result = validate_vector(read_geojson(payload))
    assert "VECTOR_HAS_FEATURES" in {
        check.rule_code for check in result.checks.blocking_failures
    }


def test_repair_is_reported_and_succeeds(tmp_path):
    document = _read(invalid=True)
    features, repairs = normalise_features(document.features, lambda x, y, z=None: (x, y))
    assert len(repairs) == 1
    assert repairs[0]["feature_index"] == 6
    assert "Self-intersection" in repairs[0]["before"]
    assert repairs[0]["after_valid"] is True
    assert len(features) == 7
    assert features[-1].repaired is True


def test_identity_normalisation_keeps_coordinates():
    document = _read(count=1)
    features, repairs = normalise_features(document.features, lambda x, y, z=None: (x, y))
    assert repairs == []
    from shapely import from_wkb

    geometry = from_wkb(bytes.fromhex(features[0].wkb_hex))
    assert geometry.bounds == document.features[0].geometry.bounds


def test_geopackage_reader(tmp_path):
    path = write_geopackage(tmp_path / "synthetic.gpkg", include_invalid=True)
    document = read_vector(path)
    assert document.format == "GEOPACKAGE"
    assert document.declared_crs == "EPSG:32631"
    assert len(document.features) == 5
    result = validate_vector(document, expected_family="polygon")
    assert result.crs.srid == 32631
    assert len(result.invalid_features) == 1
    assert result.checks.blocking_failures == []


def test_geojson_round_trip_of_a_file(tmp_path):
    path = write_geojson(tmp_path / "synthetic.geojson")
    document = read_vector(path)
    assert document.format == "GEOJSON"
    assert len(document.features) == 6


def test_geoparquet_is_refused_not_approximated(tmp_path):
    path = tmp_path / "synthetic.parquet"
    path.write_bytes(b"PAR1")
    with pytest.raises(AppError) as caught:
        read_vector(path)
    assert caught.value.code == "UNSUPPORTED_FORMAT"
    assert "GeoParquet" in caught.value.message


def test_unknown_format_is_refused(tmp_path):
    path = tmp_path / "synthetic.shp"
    path.write_bytes(b"x")
    with pytest.raises(AppError) as caught:
        read_vector(path)
    assert caught.value.code == "UNSUPPORTED_FORMAT"


def test_broken_json_is_a_validation_error():
    from app.core.errors import ValidationError

    with pytest.raises(ValidationError):
        read_geojson(b"{not json")


def test_fixture_is_labelled_synthetic():
    document = synthetic_geojson()
    assert "SYNTHETIC" in document["name"]
    assert all(feature["properties"]["synthetic"] is True for feature in document["features"])
