"""Unit tests for expected asset manifest validation (Mission 021)."""

from __future__ import annotations

import pytest

from app.core.errors import ValidationError
from app.modules.catalog.completeness import validate_asset_manifest


def _manifest(**overrides):
    base = {
        "schema_version": 1,
        "expected_assets": [
            {
                "asset_key": "N21E087",
                "role": "tile",
                "required": True,
                "tile_id": "N21E087",
                "expected_filename": "ESA_WorldCover_2021_N21E087.tif",
                "expected_sha256": "a" * 64,
                "expected_size_bytes": 1024,
                "crs_srid": 4326,
                "bbox_4326": [87, 21, 90, 24],
                "resolution_m": 10,
                "product_version": "v200",
                "acquisition_date": "2021-12-31",
            }
        ],
        "coverage_bbox_4326": [87.1, 21.1, 89.9, 23.9],
    }
    base.update(overrides)
    return base


def test_valid_manifest_is_normalised():
    result = validate_asset_manifest(_manifest())
    assert result["schema_version"] == 1
    assert result["expected_assets"][0]["asset_key"] == "N21E087"
    assert result["coverage_bbox_4326"] == [87.1, 21.1, 89.9, 23.9]


def test_manifest_rejects_paths_and_bad_checksum():
    bad = _manifest()
    bad["expected_assets"][0]["expected_filename"] = "../secret.tif"
    bad["expected_assets"][0]["expected_sha256"] = "not-a-hash"
    with pytest.raises(ValidationError) as caught:
        validate_asset_manifest(bad)
    fields = {item["field"] for item in caught.value.errors}
    assert any(field.endswith("expected_filename") for field in fields)
    assert any(field.endswith("expected_sha256") for field in fields)


def test_manifest_rejects_duplicate_keys_and_tiles():
    entry = _manifest()["expected_assets"][0]
    with pytest.raises(ValidationError) as caught:
        validate_asset_manifest(
            _manifest(expected_assets=[entry, {**entry, "expected_filename": "other.tif"}])
        )
    messages = " ".join(item["message"] for item in caught.value.errors)
    assert "duplicate" in messages


def test_manifest_rejects_unknown_fields_and_requires_required_asset():
    with pytest.raises(ValidationError):
        validate_asset_manifest({**_manifest(), "unexpected": True})
    entry = _manifest()["expected_assets"][0]
    with pytest.raises(ValidationError):
        validate_asset_manifest(_manifest(expected_assets=[{**entry, "required": False}]))


def test_manifest_rejects_invalid_extent_and_empty_list():
    entry = _manifest()["expected_assets"][0]
    with pytest.raises(ValidationError):
        validate_asset_manifest(
            _manifest(expected_assets=[{**entry, "bbox_4326": [90, 24, 87, 21]}])
        )
    with pytest.raises(ValidationError):
        validate_asset_manifest(_manifest(expected_assets=[]))
