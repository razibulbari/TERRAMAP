"""File-level qualification evidence from actual bytes (Mission 020)."""

from __future__ import annotations

import json

import pytest

from app.modules.ingestion.synthetic import write_geotiff
from app.modules.qualification.inspection import (
    inspect_raster_geotiff,
    inspect_vector_geojson,
    technical_evidence_from_inspection,
)
from app.modules.qualification.service import (
    PERMISSION_ACTIONS,
    TECHNICALLY_QUALIFIED,
    evaluate_source,
)

pytestmark = pytest.mark.unit

VALID_SQUARE = {
    "type": "Polygon",
    "coordinates": [
        [[89.2, 21.7], [89.7, 21.7], [89.7, 23.0], [89.2, 23.0], [89.2, 21.7]]
    ],
}
BOWTIE = {
    "type": "Polygon",
    "coordinates": [
        [[89.3, 21.8], [89.5, 22.0], [89.5, 21.8], [89.3, 22.0], [89.3, 21.8]]
    ],
}


def _write_geojson(path, features):
    payload = {
        "type": "FeatureCollection",
        "crs": {
            "type": "name",
            "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"},
        },
        "features": features,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _record(technical, **overrides):
    record = {
        "source_id": "TEST-20",
        "version": "v1",
        "provider": "Example provider",
        "dataset_name": "Example dataset",
        "theme": "administrative",
        "coverage": "Khulna District, Bangladesh",
        "format": "GeoJSON",
        "original_producer": "Example producer",
        "source_lineage": "Produced by the example producer",
        "declared_crs": "OGC:CRS84",
        "temporal": {
            "observation_or_boundary": "2020",
            "publication_or_release": "2026-01-01",
        },
        "licence": {
            "name": "Creative Commons Attribution 4.0",
            "url": "https://creativecommons.org/licenses/by/4.0/",
            "terms_evidence": "provider licence page",
            "attribution": "Example provider",
        },
        "terms_assessment": {
            "internal_view": "permitted",
            "internal_analysis": "permitted",
            "public_view": "permitted",
            "public_download": "permitted",
            "redistribution": "permitted",
            "attribution_required": True,
        },
        "permissions": {action: False for action in PERMISSION_ACTIONS},
        "technical": technical,
        "status": TECHNICALLY_QUALIFIED,
    }
    record.update(overrides)
    return record


def test_geojson_inspection_identifies_crs84_and_counts_defects(tmp_path):
    path = _write_geojson(
        tmp_path / "khulna.geojson",
        [
            {
                "type": "Feature",
                "id": 1,
                "properties": {"pcode": "BGD.004.005", "name": "Khulna"},
                "geometry": VALID_SQUARE,
            },
            {
                "type": "Feature",
                "id": 2,
                "properties": {"pcode": "BGD.004.005", "name": "Khulna"},
                "geometry": VALID_SQUARE,
            },
            {
                "type": "Feature",
                "id": 3,
                "properties": {"pcode": "BGD.004.099", "name": None},
                "geometry": BOWTIE,
            },
        ],
    )
    inspection = inspect_vector_geojson(path, source_label="unit test", id_field="pcode")
    assert inspection["dataset_kind"] == "vector"
    assert inspection["format"] == "GEOJSON"
    assert inspection["declared_crs"] == "urn:ogc:def:crs:OGC:1.3:CRS84"
    assert inspection["actual_crs"]["status"] == "verified"
    assert inspection["actual_crs"]["srid"] == 4326
    assert inspection["feature_count"] == 3
    assert inspection["geometry_types"] == {"Polygon": 3}
    assert inspection["invalid_geometry_count"] == 1
    assert inspection["empty_geometry_count"] == 0
    assert inspection["missing_geometry_count"] == 0
    assert inspection["duplicate_geometry_count"] == 1
    assert inspection["duplicate_feature_count"] == 1
    assert inspection["duplicate_ids"] == ["BGD.004.005"]
    assert inspection["missing_id_count"] == 0
    assert inspection["null_or_empty_counts"] == {"name": 1}
    assert inspection["bbox_4326"] == [89.2, 21.7, 89.7, 23.0]
    assert inspection["coordinates_plausible_wgs84"] is True

    technical = technical_evidence_from_inspection(inspection, evidence="unit test evidence")
    assessment = evaluate_source(_record(technical))
    assert assessment.effective_status != TECHNICALLY_QUALIFIED
    codes = {item.rule_code: item for item in assessment.findings}
    assert not codes["QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED"].passed


def test_clean_geojson_inspection_builds_technical_evidence(tmp_path):
    path = _write_geojson(
        tmp_path / "khulna-clean.geojson",
        [
            {
                "type": "Feature",
                "properties": {"pcode": "BGD.004.005", "name": "Khulna"},
                "geometry": VALID_SQUARE,
            }
        ],
    )
    inspection = inspect_vector_geojson(path, source_label="unit test", id_field="pcode")
    technical = technical_evidence_from_inspection(inspection, evidence="unit test evidence")
    assessment = evaluate_source(_record(technical))
    assert assessment.blocking_failures == []
    assert assessment.effective_status == TECHNICALLY_QUALIFIED
    assert assessment.stages["file_inspected"] is True
    assert assessment.stages["technical_qualified"] is True
    assert assessment.permissions == {action: False for action in PERMISSION_ACTIONS}
    assert assessment.allowed_to_ingest is False


def test_raster_inspection_reports_header_and_vertical_reference(tmp_path):
    path = write_geotiff(
        tmp_path / "sample.tif", srid=4326, vertical_srid=3855, width=16, height=16
    )
    inspection = inspect_raster_geotiff(path, source_label="unit test")
    assert inspection["dataset_kind"] == "raster"
    assert inspection["format"] == "GEOTIFF"
    assert inspection["width"] == 16
    assert inspection["height"] == 16
    assert inspection["band_count"] == 1
    assert inspection["dtype"] == "uint8"
    assert inspection["actual_crs"]["srid"] == 4326
    assert inspection["crs_srid"] == 4326
    assert inspection["vertical_reference"]["vertical_crs_srid"] == 3855
    assert inspection["vertical_reference"]["encoded"] is True
    technical = technical_evidence_from_inspection(inspection, evidence="unit test evidence")
    assert technical["dataset_kind"] == "raster"
    assert technical["raster"]["crs_srid"] == 4326
    assert technical["raster"]["vertical_crs_srid"] == 3855
