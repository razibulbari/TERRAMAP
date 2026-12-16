"""Build and evaluate the Mission 020 qualification manifests.

Run from the backend directory after mission020_file_audit.py:

    python scripts/mission020_qualification.py

Outputs:
- docs/quality/mission-020-sources.json
- docs/quality/mission-020-qualification.json

The script overlays actual file evidence from
``docs/quality/mission-020-file-inspection.json`` on the Mission 019 source
manifest. It approves no source and grants no permission: every record keeps
all five permissions false, and the evaluated manifest must report no allowed
ingestion, publication or redistribution.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.modules.qualification.inspection import technical_evidence_from_inspection  # noqa: E402
from app.modules.qualification.service import (  # noqa: E402
    PERMISSION_ACTIONS,
    QUARANTINED,
    TECHNICALLY_QUALIFIED,
    evaluate_manifest,
)

IN_SOURCES = ROOT / "docs" / "quality" / "mission-019-sources.json"
IN_FILES = ROOT / "docs" / "quality" / "mission-020-file-inspection.json"
OUT_SOURCES = ROOT / "docs" / "quality" / "mission-020-sources.json"
OUT_QUALIFICATION = ROOT / "docs" / "quality" / "mission-020-qualification.json"
EVIDENCE_REL = "docs/quality/mission-020-file-inspection.json"


def _file_row(inspection: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "file_name": inspection.get("file_name"),
        "sha256": inspection.get("sha256"),
        "file_size_bytes": inspection.get("file_size_bytes"),
        "format": inspection.get("format"),
        "bbox_4326": inspection.get("bbox_4326"),
        **extra,
    }


def _set_permissions_false(record: dict[str, Any]) -> None:
    record["permissions"] = {action: False for action in PERMISSION_ACTIONS}


def _hd_overlay(record: dict[str, Any], evidence: dict[str, Any]) -> None:
    hdx = evidence["hdx_cod_ab"]
    members = hdx["members"]
    adm2 = members["bgd_admin2"]
    adm3 = members["bgd_admin3"]
    tech = technical_evidence_from_inspection(
        adm2,
        evidence=(
            "Mission 020 file audit: bgd_admin2.geojson and bgd_admin3.geojson read from "
            "the original HDX GeoJSON ZIP; CRS member is urn:ogc:def:crs:OGC:1.3:CRS84; "
            "all geometries valid; see " + EVIDENCE_REL
        ),
    )
    tech["inspected_files"] = [
        _file_row(
            members[name],
            feature_count=members[name].get("feature_count"),
            invalid_geometry_count=members[name].get("invalid_geometry_count"),
            duplicate_feature_count=members[name].get("duplicate_feature_count"),
        )
        for name in ("bgd_admin0", "bgd_admin1", "bgd_admin2", "bgd_admin3")
    ]
    tech["archive"] = {
        "file_name": hdx["geojson_zip"]["file_name"],
        "sha256": hdx["geojson_zip"]["sha256"],
        "size_bytes": hdx["geojson_zip"]["size_bytes"],
        "crc_failure": hdx["geojson_zip"]["crc_failure"],
    }
    tech["shapefile_archive"] = {
        "file_name": hdx["shapefile_zip"]["file_name"],
        "sha256": hdx["shapefile_zip"]["sha256"],
        "size_bytes": hdx["shapefile_zip"]["size_bytes"],
        "prj_crs": hdx["shapefile_zip"]["bgd_admin2"]["prj_crs"],
    }
    tech["spatial_extent"]["bbox_4326"] = adm2["bbox_4326"]
    tech["qualified_member"] = "bgd_admin2.geojson"
    record["technical"] = tech
    record["declared_crs"] = "GeoJSON member crs = urn:ogc:def:crs:OGC:1.3:CRS84"
    record["geographic"] = {
        "aoi": "Khulna District (COD ADM2 BGD.004.005), Bangladesh",
        "coverage_complete": True,
        "suitable_for_intended_use": False,
        "evidence": (
            "File audit: Khulna ADM2 exists, area 3633.627 km2, bbox "
            "(89.235525, 21.696090, 89.755063, 23.011732); all 64 ADM2 and 507 ADM3 "
            "valid; national ADM2/ADM3 union equals ADM0 with no gaps/overflows; "
            "Khulna ADM3 has 10 children (9 upazilas + Khulna City Corporation), "
            "not TERRAMAP's 5 city thanas. Not suitable as an approved district/"
            "thana boundary until V-03, V-04, R1 governance, vintage/positional "
            "accuracy and the city-thana model conflict are resolved."
        ),
    }
    record["status"] = QUARANTINED
    record["technical"]["file_inspected"] = True
    record["outstanding_questions"] = [
        "ADM-01 remains quarantined in the seed catalogue (V-03).",
        "HDX isopen=false is unexplained (V-04).",
        "Khulna ADM3 models Khulna City Corporation as one unit, not five city thanas.",
        "Boundary vintage/effective date and positional accuracy are not independently established.",
        "File-level checks are complete (V-242 closed); no governance approval exists.",
    ]
    _set_permissions_false(record)


def _gb_overlay(record: dict[str, Any], evidence: dict[str, Any]) -> None:
    gb = evidence["geoboundaries"]
    adm2 = gb["ADM2"]
    adm3 = gb["ADM3"]
    tech = technical_evidence_from_inspection(
        adm2,
        evidence=(
            "Mission 020 file audit: geoBoundaries BGD ADM2/ADM3 GeoJSON files read "
            "directly; CRS member is urn:ogc:def:crs:OGC:1.3:CRS84; geometries valid; "
            "see " + EVIDENCE_REL
        ),
    )
    tech["inspected_files"] = [
        _file_row(
            adm2,
            feature_count=adm2.get("feature_count"),
            invalid_geometry_count=adm2.get("invalid_geometry_count"),
            duplicate_feature_count=adm2.get("duplicate_feature_count"),
        ),
        _file_row(
            adm3,
            feature_count=adm3.get("feature_count"),
            invalid_geometry_count=adm3.get("invalid_geometry_count"),
            duplicate_feature_count=adm3.get("duplicate_feature_count"),
        ),
    ]
    tech["spatial_extent"]["bbox_4326"] = adm2["bbox_4326"]
    tech["qualified_member"] = "geoBoundaries-BGD-ADM2.geojson"
    record["technical"] = tech
    record["declared_crs"] = "GeoJSON member crs = urn:ogc:def:crs:OGC:1.3:CRS84"
    record["geographic"] = {
        "aoi": "Khulna District, Bangladesh",
        "coverage_complete": True,
        "suitable_for_intended_use": False,
        "evidence": (
            "File audit: 64 ADM2 and 544 ADM3 features, all valid; Khulna ADM2 exists "
            "(area 3625.144 km2) and its 14 ADM3 children match TERRAMAP's 9 upazilas "
            "+ 5 city thanas; no duplicate/empty/missing geometries. However shapeISO "
            "is blank, no parent P-code fields exist, R1 lineage (same BBS/OCHA family) "
            "is unresolved, and the national outline differs from HDX ADM0 (gap "
            "2004.969 km2, excess 1634.304 km2). Not approved."
        ),
    }
    record["status"] = QUARANTINED
    record["technical"]["file_inspected"] = True
    record["outstanding_questions"] = [
        "Same BBS/OCHA lineage as ADM-01; R1 governance ruling is unresolved.",
        "ADM3 count 544 differs from COD-AB 507; unit composition is not interchangeable nationally.",
        "shapeISO is empty and no parent P-code field exists; shapeID is the usable file identifier.",
        "Khulna ADM3 children match TERRAMAP's 14-unit model, but authority/vintage/accuracy remain unproven.",
        "File-level checks are complete (V-242 closed); no governance approval exists.",
    ]
    _set_permissions_false(record)


def _wb_overlay(record: dict[str, Any], evidence: dict[str, Any]) -> None:
    wb = evidence["world_bank"]
    subset = wb["bangladesh_subset"]
    original = wb["global_file"]
    record["version"] = "Version 2 (Latest); catalog metadata date 2026-12-10 (observed 2026-12-15)"
    record["technical"] = {
        "file_obtained": True,
        "file_inspected": True,
        "checksum_sha256": original["original_sha256"],
        "file_size_bytes": original["original_size_bytes"],
        "format": "GEOJSON",
        "inspection_evidence": (
            "Mission 020 file audit: original global WB_GAD_ADM2.geojson is line-oriented "
            "GeoJSON with CRS84 and 41,020 features; the 64 BGD features were extracted "
            "for geometry checks. Raw property names and values carry U+FEFF BOMs; "
            "2 tiny overlaps were found (0.0032 and 0.0019 km2); Khulna area is 2034.619 "
            "km2 vs HDX 3633.627 km2 (symmetric difference 1636.552 km2, centroid "
            "25.7 km apart). Technical qualification is not claimed; see " + EVIDENCE_REL
        ),
        "actual_crs": {
            "status": subset["actual_crs"]["status"],
            "declaration": subset["actual_crs"]["declaration"],
            "srid": subset["actual_crs"]["srid"],
            "evidence": (
                "Original file header contains crs urn:ogc:def:crs:OGC:1.3:CRS84; "
                "the extracted BGD subset carries the same CRS declaration."
            ),
        },
        "spatial_extent": {"bbox_4326": subset["bbox_4326"]},
        "inspected_subset": {
            **_file_row(subset),
            "feature_count": original["bangladesh_feature_count"],
            "invalid_geometry_count": subset["invalid_geometry_count"],
            "duplicate_feature_count": subset["duplicate_feature_count"],
            "features_with_bom": original["features_with_bom_in_properties_or_values"],
        },
    }
    record["declared_crs"] = "GeoJSON header crs = urn:ogc:def:crs:OGC:1.3:CRS84"
    record["geographic"] = {
        "aoi": "Khulna District, Bangladesh",
        "coverage_complete": False,
        "suitable_for_intended_use": False,
        "evidence": (
            "File audit: only ADM2 exists (no ADM3); 64 Bangladesh features; Khulna "
            "BGD004005 area 2034.619 km2 is grossly inconsistent with HDX (3633.627 km2) "
            "and geoBoundaries (3625.144 km2), with 25.7 km centroid offset; national "
            "union misses 7269.709 km2 and adds 444.207 km2 relative to HDX ADM0; 2 "
            "small overlaps and BOM-prefixed attribute names/values. Not suitable."
        ),
    }
    record["status"] = QUARANTINED
    record["outstanding_questions"] = [
        "Bangladesh-specific lineage, vintage and authoritative status are unverified.",
        "Khulna ADM2 geometry is geographically incompatible with HDX/geoBoundaries (area and centroid differences).",
        "Attribute names and values carry U+FEFF BOMs; two small ADM2 overlaps exist.",
        "No ADM3 layer and no distinct P-code field were observed; ADM2CD_c was used after BOM stripping.",
        "Release version observed as Version 2 (Latest, metadata date 2026-12-10), conflicting with Mission 019's v3 note.",
    ]
    _set_permissions_false(record)


def _dem_overlay(record: dict[str, Any], evidence: dict[str, Any]) -> None:
    dem = evidence["copernicus_dem"]
    tiles = dem["tiles"]
    by_name = sorted(tiles)
    primary_name = "Copernicus_DSM_COG_10_N22_00_E089_00_DEM.tif"
    primary = tiles[primary_name]
    tech = technical_evidence_from_inspection(
        primary,
        evidence=(
            "Mission 020 file audit: three 1x1 degree Copernicus DEM GLO-30 COG tiles "
            "(N21/N22/N23 at E089) read from original files; all declare EPSG:4326 "
            "horizontal, 3600x3600 float32, no vertical GeoKey; combined tile bboxes "
            "cover the Khulna ADM2 bbox; see " + EVIDENCE_REL
        ),
    )
    tech["inspected_files"] = [
        _file_row(
            tiles[name],
            width=tiles[name].get("width"),
            height=tiles[name].get("height"),
            dtype=tiles[name].get("dtype"),
            vertical_reference=tiles[name].get("vertical_reference"),
            pixel_stats=tiles[name].get("pixel_stats"),
            blocking_validation_failures=tiles[name].get("blocking_validation_failures"),
            warning_validation_failures=tiles[name].get("warning_validation_failures"),
        )
        for name in by_name
    ]
    tech["spatial_extent"]["bbox_4326"] = [89.0, 21.0, 90.0, 24.0]
    tech["mosaic"] = {
        "required_tiles": by_name,
        "primary_tile": primary_name,
        "coverage": dem["coverage"],
        "vertical_reference_encoded": False,
    }
    tech["vertical_reference_note"] = (
        "The file headers carry no vertical CRS GeoKey. The provider Product Handbook "
        "declares EGM2008 (EPSG:3855), but that declaration is not encoded in these "
        "files; no vertical datum is assumed and V-02 remains blocked."
    )
    record["technical"] = tech
    record["declared_crs"] = "EPSG:4326 horizontal (file header); no vertical GeoKey"
    record["geographic"] = {
        "aoi": "Khulna District bounding box, Bangladesh",
        "coverage_complete": True,
        "suitable_for_intended_use": False,
        "evidence": (
            "File audit: three tiles cover the Khulna bbox with 3600x3600 float32 "
            "pixels and valid EPSG:4326 georeferencing; no nodata value declared "
            "(RASTER_NODATA_DECLARED warning) and no vertical GeoKey. Horizontally "
            "complete for analysis, but vertical datum is unencoded, V-02 blocks "
            "vertical conversion, and it is a DSM rather than bare-earth terrain "
            "without Khulna-local accuracy. Not qualified for vertical/datum-dependent "
            "or embankment/flood analysis."
        ),
    }
    record["status"] = TECHNICALLY_QUALIFIED
    record["outstanding_questions"] = [
        "No vertical CRS GeoKey is encoded in the files; EGM2008 is only a handbook declaration (V-02 open).",
        "It is a DSM, not bare-earth terrain; <4 m LE90 global accuracy does not cover Khulna embankments.",
        "No nodata value is declared; pixel values include 0 and -9999-like sentinels require care.",
        "Three tiles are needed for the Khulna bbox; ingestion would need multi-asset provenance.",
        "Technically qualified for horizontal file checks only; no licence/curator approval and no ingestion.",
    ]
    _set_permissions_false(record)


def _worldcover_overlay(record: dict[str, Any], evidence: dict[str, Any]) -> None:
    wc = evidence["esa_worldcover"]
    tech = technical_evidence_from_inspection(
        wc,
        evidence=(
            "Mission 020 file audit: ESA_WorldCover_10m_2021_v200_N21E087_Map.tif read "
            "from the original COG; EPSG:4326 horizontal, 36000x36000 uint8, DEFLATE, "
            "tiled, 6 overviews, nodata 0; Khulna bbox window decoded (98,438,180 "
            "pixels, no nodata); see " + EVIDENCE_REL
        ),
    )
    tech["spatial_extent"]["bbox_4326"] = wc["bbox_4326"]
    tech["raster"]["compression"] = wc.get("compression")
    tech["raster"]["tiled"] = wc.get("tiled")
    tech["raster"]["overview_count"] = wc.get("overview_count")
    tech["raster"]["nodata"] = wc.get("nodata")
    tech["raster"]["vertical_crs_srid"] = wc.get("vertical_reference", {}).get(
        "vertical_crs_srid"
    )
    tech["raster"]["coverage"] = wc.get("coverage")
    tech["pixel_stats"] = wc.get("pixel_stats")
    tech["blocking_validation_failures"] = wc.get("blocking_validation_failures")
    tech["warning_validation_failures"] = wc.get("warning_validation_failures")
    record["technical"] = tech
    record["declared_crs"] = "EPSG:4326 (file GeoKeys)"
    record["geographic"] = {
        "aoi": "Khulna District bounding box, Bangladesh",
        "coverage_complete": True,
        "suitable_for_intended_use": True,
        "evidence": (
            "File audit: tile N21E087 covers 87-90 E, 21-24 N and fully contains the "
            "Khulna bbox; all 98,438,180 bbox pixels have valid WorldCover classes "
            "(no nodata), with cropland, tree cover and permanent water dominant and "
            "mangrove/herbaceous wetland present. Intended use is limited to broad "
            "internal land-cover context/screening. Global v200 overall accuracy is "
            "76.7 +/- 0.5% (PUM/PVR); no Khulna-local accuracy exists, and 2020 v100 "
            "vs 2021 v200 differences include algorithm changes. Not approved."
        ),
    }
    record["status"] = TECHNICALLY_QUALIFIED
    record["outstanding_questions"] = [
        "Global v200 accuracy is 76.7% +/- 0.5%; no Khulna-local accuracy assessment exists.",
        "Wetland/mangrove/shrub classes are weaker; paddy/aquaculture seasonality is a known limitation.",
        "v100 (2020) and v200 (2021) used different algorithms; not a pure change-detection series.",
        "Technically and geographically qualified only for broad internal context/screening; no curator permission and no ingestion.",
    ]
    _set_permissions_false(record)


def main() -> int:
    source_payload = json.loads(IN_SOURCES.read_text(encoding="utf-8"))
    evidence = json.loads(IN_FILES.read_text(encoding="utf-8"))
    records = json.loads(json.dumps(source_payload["sources"]))
    by_id = {record["source_id"]: record for record in records}
    _hd_overlay(by_id["ADM-01"], evidence)
    _gb_overlay(by_id["ADM-04"], evidence)
    _wb_overlay(by_id["ADM-05"], evidence)
    _dem_overlay(by_id["TER-01"], evidence)
    _worldcover_overlay(by_id["ENV-02"], evidence)
    for record in records:
        if record["source_id"] not in {"ADM-01", "ADM-04", "ADM-05", "TER-01", "ENV-02"}:
            record["permissions"] = {action: False for action in PERMISSION_ACTIONS}

    manifest = {
        "mission": "020",
        "title": "TERRAMAP geographic source qualification manifest",
        "access_date": "2026-12-15",
        "file_evidence": EVIDENCE_REL,
        "note": (
            "Overlay of Mission 020 file-level evidence on the Mission 019 source "
            "manifest. All permissions are false. terms_assessment is evidence from "
            "provider terms, not an approval. No real dataset was ingested."
        ),
        "sources": records,
    }
    report = evaluate_manifest(records)
    OUT_SOURCES.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    OUT_QUALIFICATION.write_text(
        json.dumps(
            {
                "mission": "020",
                "evaluated_from": "docs/quality/mission-020-sources.json",
                "file_evidence": EVIDENCE_REL,
                **report,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"sources={len(records)} statuses={report['status_counts']} "
        f"ingest={report['any_allowed_to_ingest']} publish={report['any_allowed_to_publish']} "
        f"redistribute={report['any_allowed_to_redistribute']}"
    )
    for item in report["assessments"]:
        if item["source_id"] in {"ADM-01", "ADM-04", "ADM-05", "TER-01", "ENV-02"}:
            print(
                item["source_id"], item["effective_status"], item["stages"],
                "blocking=", item["summary"]["blocking_failed"],
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
