"""Inspect the Mission 020 candidate files and write evidence JSON.

Run with the downloaded originals in --input-dir:

    python scripts/mission020_file_audit.py --input-dir <dir>

The script reads original bytes, never repairs or changes a file, and writes
docs/quality/mission-020-file-inspection.json. It expects these input names:

- bgd_admin_boundaries.geojson.zip  (HDX COD-AB v03)
- bgd_admin_boundaries.shp.zip      (HDX COD-AB v03)
- geoBoundaries-BGD-ADM2.geojson
- geoBoundaries-BGD-ADM3.geojson
- WB_GAD_ADM2.geojson               (World Bank global Admin 2)
- Copernicus_DSM_COG_10_N21_00_E089_00_DEM.tif
- Copernicus_DSM_COG_10_N22_00_E089_00_DEM.tif
- Copernicus_DSM_COG_10_N23_00_E089_00_DEM.tif
- ESA_WorldCover_10m_2021_v200_N21E087_Map.tif

URLs and previously observed SHA-256 values are recorded in the README and
report. Re-downloading and comparing SHA-256 verifies reproducibility.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
import tempfile
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from pyproj import Geod, Transformer, __version__ as pyproj_version, proj_version_str
from shapely import STRtree, union_all
from shapely.geometry import shape
from shapely.ops import transform as shp_transform
from shapely.validation import explain_validity

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.modules.crs.service import identify  # noqa: E402
from app.modules.ingestion.raster import validate_raster  # noqa: E402
from app.modules.ingestion.raster import inspect_geotiff  # noqa: E402
from app.modules.qualification.inspection import (  # noqa: E402
    inspect_raster_geotiff,
    inspect_vector_geojson,
    sha256_bytes,
    sha256_file,
)

HDX_URL = "https://data.humdata.org/dataset/cod-ab-bgd"
HDX_GEOJSON_ZIP = "bgd_admin_boundaries.geojson.zip"
HDX_SHP_ZIP = "bgd_admin_boundaries.shp.zip"
HDX_GEOJSON_ZIP_URL = (
    "https://data.humdata.org/dataset/401d3fae-4262-48c9-891f-461fd776d49b/"
    "resource/6f9c8c5c-3388-4813-8b0f-7b53b6f687ad/download/"
    "bgd_admin_boundaries.geojson.zip"
)
HDX_SHP_ZIP_URL = (
    "https://data.humdata.org/dataset/401d3fae-4262-48c9-891f-461fd776d49b/"
    "resource/07baa1ae-3fe1-4c63-9c82-5e98908e527b/download/"
    "bgd_admin_boundaries.shp.zip"
)
GB_API_URL = "https://www.geoboundaries.org/api/current/gbOpen/BGD/ALL"
GB_ADM2_URL = (
    "https://www.geoboundaries.org/data/snapshots/"
    "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
    "gbOpen/BGD/ADM2/geoBoundaries-BGD-ADM2.geojson"
)
GB_ADM3_URL = (
    "https://www.geoboundaries.org/data/snapshots/"
    "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
    "gbOpen/BGD/ADM3/geoBoundaries-BGD-ADM3.geojson"
)
WB_URL = (
    "https://datacatalog.worldbank.org/search/dataset/0038272/"
    "world-bank-official-boundaries"
)
WB_ADM2_URL = (
    "https://datacatalogfiles.worldbank.org/ddh-published/0038272/2/DR0095369/"
    "WB_Official_Boundaries_GeoJSON/WB_GAD_ADM2.geojson"
)
DEM_URLS = {
    "Copernicus_DSM_COG_10_N21_00_E089_00_DEM.tif": (
        "https://copernicus-dem-30m.s3.amazonaws.com/"
        "Copernicus_DSM_COG_10_N21_00_E089_00_DEM/"
        "Copernicus_DSM_COG_10_N21_00_E089_00_DEM.tif"
    ),
    "Copernicus_DSM_COG_10_N22_00_E089_00_DEM.tif": (
        "https://copernicus-dem-30m.s3.amazonaws.com/"
        "Copernicus_DSM_COG_10_N22_00_E089_00_DEM/"
        "Copernicus_DSM_COG_10_N22_00_E089_00_DEM.tif"
    ),
    "Copernicus_DSM_COG_10_N23_00_E089_00_DEM.tif": (
        "https://copernicus-dem-30m.s3.amazonaws.com/"
        "Copernicus_DSM_COG_10_N23_00_E089_00_DEM/"
        "Copernicus_DSM_COG_10_N23_00_E089_00_DEM.tif"
    ),
}
WORLDCOVER_FILE = "ESA_WorldCover_10m_2021_v200_N21E087_Map.tif"
WORLDCOVER_URL = (
    "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
    "ESA_WorldCover_10m_2021_v200_N21E087_Map.tif"
)
WORLDCOVER_CLASSES = {
    0: "No data",
    10: "Tree cover",
    20: "Shrubland",
    30: "Grassland",
    40: "Cropland",
    50: "Built-up",
    60: "Bare / sparse vegetation",
    70: "Snow and ice",
    80: "Permanent water bodies",
    90: "Herbaceous wetland",
    95: "Mangroves",
    100: "Moss and lichen",
}
GEOD = Geod(ellps="WGS84")


def progress(message: str) -> None:
    print(f"[mission020-audit] {message}", flush=True)


def km2(geom) -> float:  # noqa: ANN001
    if geom is None or geom.is_empty:
        return 0.0
    return abs(GEOD.geometry_area_perimeter(geom)[0]) / 1_000_000.0


def load_features(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8-sig") as handle:
        return json.load(handle)


def _clean_bom(value: Any) -> Any:
    if isinstance(value, str):
        return value.lstrip("\ufeff")
    return value


def stream_world_bank(path: Path, work_dir: Path) -> tuple[Path, dict[str, Any]]:
    """Extract BGD features from the line-oriented World Bank GeoJSON."""
    features: list[dict[str, Any]] = []
    total_features = 0
    bom_features = 0
    original_crs_declaration: Any = None
    with path.open(encoding="utf-8-sig") as handle:
        for line in handle:
            stripped = line.strip()
            if original_crs_declaration is None and stripped.startswith('"crs"'):
                raw_crs = stripped.rstrip(",").split(":", 1)[1].strip()
                try:
                    original_crs_declaration = json.loads(raw_crs)
                except json.JSONDecodeError:
                    original_crs_declaration = raw_crs
                continue
            if not stripped.startswith("{"):
                continue
            if '"type": "Feature"' not in stripped and '"type":"Feature"' not in stripped:
                continue
            total_features += 1
            if "BGD" not in stripped and "Bangladesh" not in stripped:
                continue
            payload = stripped[:-1] if stripped.endswith(",") else stripped
            feature = json.loads(payload)
            if feature.get("type") != "Feature":
                continue
            raw = feature.get("properties") or {}
            if any(
                key.startswith("\ufeff")
                or (isinstance(value, str) and value.startswith("\ufeff"))
                for key, value in raw.items()
            ):
                bom_features += 1
            feature["properties"] = {
                _clean_bom(key): _clean_bom(value) for key, value in raw.items()
            }
            features.append(feature)
    subset = {
        "type": "FeatureCollection",
        "name": "WB_GAD_ADM2_BGD_subset",
        "crs": {
            "type": "name",
            "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"},
        },
        "features": features,
    }
    subset_path = work_dir / "WB_BGD_ADM2.geojson"
    subset_path.write_text(json.dumps(subset, ensure_ascii=False), encoding="utf-8")
    stats = {
        "original_sha256": sha256_file(path),
        "original_size_bytes": path.stat().st_size,
        "original_total_feature_count": total_features,
        "original_crs_declaration": original_crs_declaration,
        "bangladesh_feature_count": len(features),
        "features_with_bom_in_properties_or_values": bom_features,
        "subset_file": subset_path.name,
        "subset_sha256": sha256_file(subset_path),
        "subset_size_bytes": subset_path.stat().st_size,
        "note": (
            "The global file is line-oriented GeoJSON with one feature per line. "
            "Only the 64 BGD features were extracted for geometry checks; raw "
            "property names and values still carry U+FEFF byte-order marks in the "
            "original lines and were stripped only for the inspection subset."
        ),
    }
    return subset_path, stats


def layer_topology(
    name: str,
    data: dict[str, Any],
    id_field: str,
    adm0_geom,
    *,
    baseline_name: str = "HDX COD-AB ADM0",
) -> dict[str, Any]:
    features = data["features"]
    geoms = [shape(feature["geometry"]) for feature in features]
    ids = [feature["properties"].get(id_field) for feature in features]
    invalid = []
    for index, geom in enumerate(geoms):
        if not geom.is_valid:
            invalid.append(
                {"feature_index": index, "id": ids[index], "reason": explain_validity(geom)}
            )
    tree = STRtree(geoms)
    # "overlaps" excludes polygons that only share a boundary edge or vertex.
    # Computing intersections for every touching neighbour is very slow on
    # detailed national layers and is not an overlap check.
    pairs: set[tuple[int, int]] = set()
    for predicate in ("overlaps", "contains"):
        left, right = tree.query(geoms, predicate=predicate)
        for i, j in zip(left, right, strict=True):
            if i != j:
                pairs.add((min(int(i), int(j)), max(int(i), int(j))))
    overlaps: list[dict[str, Any]] = []
    for i, j in sorted(pairs):
        if i >= j:
            continue
        inter = geoms[i].intersection(geoms[j])
        if inter.is_empty:
            continue
        area = km2(inter)
        if area > 0.001:
            overlaps.append(
                {"id_a": ids[i], "id_b": ids[j], "intersection_km2": round(area, 4)}
            )
    overlaps.sort(key=lambda item: -item["intersection_km2"])
    union = union_all(geoms)
    gap = adm0_geom.difference(union)
    overflow = union.difference(adm0_geom)
    geometry_keys = [geom.wkb for geom in geoms]
    feature_keys = [
        (geom.wkb, json.dumps(feature["properties"], sort_keys=True, default=str))
        for geom, feature in zip(geoms, features, strict=True)
    ]
    bbox = [
        min(geom.bounds[0] for geom in geoms),
        min(geom.bounds[1] for geom in geoms),
        max(geom.bounds[2] for geom in geoms),
        max(geom.bounds[3] for geom in geoms),
    ]
    valid_from = Counter(
        str(feature["properties"].get("valid_from"))
        for feature in features
        if feature["properties"].get("valid_from") is not None
    )
    return {
        "layer": name,
        "id_field": id_field,
        "feature_count": len(geoms),
        "geometry_type_counts": dict(
            sorted(Counter(geom.geom_type for geom in geoms).items())
        ),
        "invalid_geometry_count": len(invalid),
        "invalid_geometry_samples": invalid[:5],
        "empty_geometry_count": sum(1 for geom in geoms if geom.is_empty),
        "missing_id_count": sum(1 for value in ids if value in (None, "")),
        "duplicate_id_count": len(ids) - len(set(ids)),
        "duplicate_geometry_count": len(geometry_keys) - len(set(geometry_keys)),
        "duplicate_feature_count": len(feature_keys) - len(set(feature_keys)),
        "bbox_wgs84": bbox,
        "geodesic_area_sum_km2": round(sum(km2(geom) for geom in geoms), 3),
        "union_area_km2": round(km2(union), 3),
        "baseline_outline": baseline_name,
        "baseline_outline_minus_union_km2": round(km2(gap), 4),
        "union_minus_baseline_outline_km2": round(km2(overflow), 4),
        "overlap_pair_count_above_0_001_km2": len(overlaps),
        "overlaps_top": overlaps[:5],
        "valid_from_counts": dict(sorted(valid_from.items())),
    }


def hdx_containment(
    adm2: dict[str, Any], adm3: dict[str, Any]
) -> dict[str, Any]:
    parents = {
        feature["properties"]["adm2_pcode"]: shape(feature["geometry"])
        for feature in adm2["features"]
    }
    children: dict[str, list[Any]] = {}
    for feature in adm3["features"]:
        code = feature["properties"]["adm2_pcode"]
        children.setdefault(code, []).append(shape(feature["geometry"]))
    gaps: list[tuple[str, float]] = []
    overflows: list[tuple[str, float]] = []
    missing_parents = sorted(code for code in children if code not in parents)
    for code, parts in children.items():
        parent = parents.get(code)
        if parent is None:
            continue
        union = union_all(parts)
        gaps.append((code, km2(parent.difference(union))))
        overflows.append((code, km2(union.difference(parent))))
    khulna_children = [
        {
            "adm3_pcode": feature["properties"]["adm3_pcode"],
            "adm3_name": feature["properties"]["adm3_name"],
            "adm3_type": feature["properties"].get("adm3_type"),
            "valid_from": feature["properties"].get("valid_from"),
            "area_sqkm_attribute": feature["properties"].get("area_sqkm"),
        }
        for feature in adm3["features"]
        if feature["properties"]["adm2_pcode"] == "BGD.004.005"
    ]
    khulna_parent = parents["BGD.004.005"]
    khulna_union = union_all(
        [
            shape(feature["geometry"])
            for feature in adm3["features"]
            if feature["properties"]["adm2_pcode"] == "BGD.004.005"
        ]
    )
    return {
        "missing_parent_codes": missing_parents,
        "parent_count": len(parents),
        "children_with_parent_count": sum(1 for code in children if code in parents),
        "max_parent_minus_children_km2": round(max(value for _, value in gaps), 6),
        "max_children_minus_parent_km2": round(max(value for _, value in overflows), 6),
        "parent_codes_with_gap_above_0_001_km2": sorted(
            code for code, value in gaps if value > 0.001
        ),
        "parent_codes_with_overflow_above_0_001_km2": sorted(
            code for code, value in overflows if value > 0.001
        ),
        "khulna_adm3_count": len(khulna_children),
        "khulna_adm3_children": sorted(khulna_children, key=lambda item: item["adm3_pcode"]),
        "khulna_parent_minus_children_km2": round(
            km2(khulna_parent.difference(khulna_union)), 6
        ),
        "khulna_children_minus_parent_km2": round(
            km2(khulna_union.difference(khulna_parent)), 6
        ),
    }


def gb_containment(adm2: dict[str, Any], adm3: dict[str, Any]) -> dict[str, Any]:
    parent_geoms = [shape(feature["geometry"]) for feature in adm2["features"]]
    parent_props = [feature["properties"] for feature in adm2["features"]]
    child_geoms = [shape(feature["geometry"]) for feature in adm3["features"]]
    child_props = [feature["properties"] for feature in adm3["features"]]
    tree = STRtree(parent_geoms)
    by_parent: dict[int, list[tuple[int, Any]]] = {}
    unassigned: list[str] = []
    for child_index, (geom, props) in enumerate(zip(child_geoms, child_props, strict=True)):
        point = geom.representative_point()
        matches = tree.query(point, predicate="within")
        if len(matches) == 0:
            unassigned.append(str(props.get("shapeID")))
            continue
        by_parent.setdefault(int(matches[0]), []).append((child_index, geom))
    gaps = []
    overflows = []
    for index, parts in by_parent.items():
        union = union_all([geom for _, geom in parts])
        gaps.append(km2(parent_geoms[index].difference(union)))
        overflows.append(km2(union.difference(parent_geoms[index])))
    khulna_index = next(
        index
        for index, props in enumerate(parent_props)
        if props.get("shapeName") == "Khulna"
    )
    khulna_children = [
        {
            "shapeID": child_props[child_index].get("shapeID"),
            "shapeName": child_props[child_index].get("shapeName"),
        }
        for child_index, _ in by_parent.get(khulna_index, [])
    ]
    khulna_union = union_all([geom for _, geom in by_parent.get(khulna_index, [])])
    return {
        "unassigned_adm3_count": len(unassigned),
        "unassigned_adm3_samples": unassigned[:10],
        "parent_count": len(parent_geoms),
        "max_parent_minus_children_km2": round(max(gaps, default=0.0), 6),
        "max_children_minus_parent_km2": round(max(overflows, default=0.0), 6),
        "parent_names_with_gap_above_0_001_km2": sorted(
            parent_props[index]["shapeName"]
            for index, value in enumerate(gaps)
            if value > 0.001
        ),
        "parent_names_with_overflow_above_0_001_km2": sorted(
            parent_props[index]["shapeName"]
            for index, value in enumerate(overflows)
            if value > 0.001
        ),
        "khulna_adm3_count": len(khulna_children),
        "khulna_adm3_children": sorted(
            khulna_children, key=lambda item: item["shapeName"] or ""
        ),
        "khulna_parent_minus_children_km2": round(
            km2(parent_geoms[khulna_index].difference(khulna_union)), 6
        ),
        "khulna_children_minus_parent_km2": round(
            km2(khulna_union.difference(parent_geoms[khulna_index])), 6
        ),
    }


def khulna_comparison(
    hdx: Any, gb: Any, wb: Any, hdx_props: dict[str, Any], gb_props: dict[str, Any], wb_props: dict[str, Any]
) -> dict[str, Any]:
    transformer = Transformer.from_crs(4326, 32645, always_xy=True).transform

    def pair(name_a: str, a: Any, name_b: str, b: Any) -> dict[str, Any]:
        ua = shp_transform(transformer, a)
        ub = shp_transform(transformer, b)
        intersection = a.intersection(b)
        union = a.union(b)
        inter_area = km2(intersection)
        union_area = km2(union)
        return {
            "a": name_a,
            "b": name_b,
            "a_area_km2": round(km2(a), 3),
            "b_area_km2": round(km2(b), 3),
            "intersection_km2": round(inter_area, 3),
            "symmetric_difference_km2": round(km2(a.symmetric_difference(b)), 3),
            "symmetric_difference_utm45_km2": round(
                ua.symmetric_difference(ub).area / 1_000_000, 3
            ),
            "jaccard": round(inter_area / union_area, 4) if union_area else None,
            "hausdorff_utm45_km": round(ua.hausdorff_distance(ub) / 1000, 3),
            "centroid_distance_utm45_m": round(
                ua.centroid.distance(ub.centroid), 1
            ),
        }

    return {
        "source_properties": {
            "HDX": hdx_props,
            "geoBoundaries": gb_props,
            "WorldBank": wb_props,
        },
        "pairwise": [
            pair("HDX", hdx, "geoBoundaries", gb),
            pair("HDX", hdx, "WorldBank", wb),
            pair("geoBoundaries", gb, "WorldBank", wb),
        ],
    }


def world_bank_hdx_districts(
    hdx_adm2: dict[str, Any], wb_adm2: dict[str, Any]
) -> dict[str, Any]:
    hdx_by = {
        feature["properties"]["adm2_pcode"].replace(".", ""): shape(feature["geometry"])
        for feature in hdx_adm2["features"]
    }
    differences = []
    matched = 0
    for feature in wb_adm2["features"]:
        props = feature["properties"]
        code = props.get("ADM2CD_c")
        hdx_geom = hdx_by.get(code)
        if hdx_geom is None:
            continue
        matched += 1
        wb_geom = shape(feature["geometry"])
        differences.append(
            {
                "code": code,
                "name": props.get("NAM_2"),
                "symmetric_difference_km2": round(km2(wb_geom.symmetric_difference(hdx_geom)), 3),
            }
        )
    differences.sort(key=lambda item: -item["symmetric_difference_km2"])
    return {
        "matched_district_code_count": matched,
        "hdx_district_count": len(hdx_by),
        "world_bank_district_count": len(wb_adm2["features"]),
        "districts_with_symmetric_difference_above_1_km2": sum(
            1 for item in differences if item["symmetric_difference_km2"] > 1.0
        ),
        "largest_symmetric_differences": differences[:10],
    }


def raster_pixel_stats(inspection: dict[str, Any], path: Path) -> dict[str, Any]:
    try:
        import tifffile
    except ImportError:
        return {"status": "not_run", "reason": "tifffile is not installed"}
    try:
        with tifffile.TiffFile(path) as tiff:
            page = tiff.pages[0]
            array = page.asarray()
        if inspection["dataset_kind"] == "raster" and array.size > 0:
            finite = array[np.isfinite(array)] if np.issubdtype(array.dtype, np.floating) else array
            stats: dict[str, Any] = {
                "status": "ok",
                "method": f"tifffile {tifffile.__version__} page.asarray()",
                "shape": list(array.shape),
                "dtype": str(array.dtype),
                "finite_count": int(finite.size),
                "minimum": float(np.min(finite)),
                "maximum": float(np.max(finite)),
                "mean": float(np.mean(finite)),
            }
            if np.issubdtype(array.dtype, np.floating):
                stats["count_le_minus_999"] = int((array <= -999).sum())
            else:
                stats["zero_count"] = int((array == 0).sum())
            return stats
    except Exception as exc:  # noqa: BLE001 - evidence must record a failure, not crash
        return {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
    return {"status": "failed", "reason": "unexpected empty raster"}


def worldcover_window_stats(inspection: dict[str, Any], path: Path, bbox: list[float]) -> dict[str, Any]:
    try:
        import tifffile
    except ImportError:
        return {"status": "not_run", "reason": "tifffile is not installed"}
    try:
        with tifffile.TiffFile(path) as tiff:
            page = tiff.pages[0]
            width = page.imagewidth
            height = page.imagelength
            tile_width = page.tilewidth
            tile_height = page.tilelength
            tiles_x = math.ceil(width / tile_width)
            pixel_size = inspection["pixel_size"][0]
            origin_x, origin_y = inspection["origin"]
            c0 = max(0, int((bbox[0] - origin_x) / pixel_size))
            c1 = min(width, int((bbox[2] - origin_x) / pixel_size) + 1)
            r0 = max(0, int((origin_y - bbox[3]) / pixel_size))
            r1 = min(height, int((origin_y - bbox[1]) / pixel_size) + 1)
            counts: Counter[int] = Counter()
            with path.open("rb") as handle:
                for tile_row in range(r0 // tile_height, (r1 - 1) // tile_height + 1):
                    for tile_col in range(c0 // tile_width, (c1 - 1) // tile_width + 1):
                        index = tile_row * tiles_x + tile_col
                        offset = page.dataoffsets[index]
                        count = page.databytecounts[index]
                        handle.seek(offset)
                        raw = handle.read(count)
                        decoded, _segment, _shape = page.decode(raw, index)
                        tile = np.asarray(decoded).reshape(tile_height, tile_width)
                        global_row = tile_row * tile_height
                        global_col = tile_col * tile_width
                        rr0 = max(r0, global_row)
                        rr1 = min(r1, global_row + tile_height)
                        cc0 = max(c0, global_col)
                        cc1 = min(c1, global_col + tile_width)
                        part = tile[
                            rr0 - global_row : rr1 - global_row,
                            cc0 - global_col : cc1 - global_col,
                        ]
                        values, value_counts = np.unique(part, return_counts=True)
                        for value, count_value in zip(values.tolist(), value_counts.tolist(), strict=True):
                            counts[int(value)] += int(count_value)
            total = sum(counts.values())
            return {
                "status": "ok",
                "method": (
                    "tifffile tile decode of the full-resolution Khulna bounding-box "
                    "window; not clipped to the Khulna polygon"
                ),
                "window_rows": [r0, r1],
                "window_cols": [c0, c1],
                "window_pixel_count": total,
                "unique_values": sorted(counts),
                "class_pixel_counts": {str(key): counts[key] for key in sorted(counts)},
                "class_fractions": {
                    str(key): round(counts[key] / total, 6) for key in sorted(counts)
                },
                "class_names": {
                    str(key): WORLDCOVER_CLASSES.get(key, "unknown") for key in sorted(counts)
                },
                "nodata_zero_pixels": counts.get(0, 0),
            }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "docs" / "quality" / "mission-020-file-inspection.json",
    )
    args = parser.parse_args()
    input_dir = args.input_dir.resolve()

    with tempfile.TemporaryDirectory(prefix="mission020-") as temp_name:
        work_dir = Path(temp_name)
        evidence: dict[str, Any] = {
            "mission": "020",
            "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "method": (
                "Read original files, compute SHA-256, inspect headers/geometry/pixels, "
                "and compare topology. No file was repaired, reprojected or modified."
            ),
            "environment": {
                "python": sys.version.split()[0],
                "platform": platform.platform(),
                "pyproj": pyproj_version,
                "proj": proj_version_str,
                "shapely": shapely.__version__,
                "geos": shapely.geos_version_string,
                "numpy": np.__version__,
            },
            "source_urls": {
                "HDX_COD_AB_page": HDX_URL,
                "HDX_COD_AB_geojson_zip": HDX_GEOJSON_ZIP_URL,
                "HDX_COD_AB_shapefile_zip": HDX_SHP_ZIP_URL,
                "geoBoundaries_api": GB_API_URL,
                "geoBoundaries_ADM2": GB_ADM2_URL,
                "geoBoundaries_ADM3": GB_ADM3_URL,
                "WorldBank_catalog": WB_URL,
                "WorldBank_ADM2_global": WB_ADM2_URL,
                "Copernicus_DEM": DEM_URLS,
                "WorldCover": WORLDCOVER_URL,
            },
        }

        # --- HDX COD-AB archives -----------------------------------------
        progress("HDX COD-AB archives and GeoJSON members")
        hdx_geo_zip = input_dir / HDX_GEOJSON_ZIP
        hdx_shp_zip = input_dir / HDX_SHP_ZIP
        hdx_members: list[dict[str, Any]] = []
        with zipfile.ZipFile(hdx_geo_zip) as archive:
            bad_member = archive.testzip()
            for info in archive.infolist():
                if info.is_dir():
                    continue
                payload = archive.read(info.filename)
                hdx_members.append(
                    {
                        "name": info.filename,
                        "size_bytes": len(payload),
                        "sha256": sha256_bytes(payload),
                    }
                )
                if info.filename in {
                    "bgd_admin0.geojson",
                    "bgd_admin1.geojson",
                    "bgd_admin2.geojson",
                    "bgd_admin3.geojson",
                }:
                    archive.extract(info, work_dir / "hdx")
        evidence["hdx_cod_ab"] = {
            "geojson_zip": {
                "file_name": hdx_geo_zip.name,
                "url": HDX_GEOJSON_ZIP_URL,
                "sha256": sha256_file(hdx_geo_zip),
                "size_bytes": hdx_geo_zip.stat().st_size,
                "crc_failure": bad_member,
                "members": hdx_members,
            },
            "shapefile_zip": {
                "file_name": hdx_shp_zip.name,
                "url": HDX_SHP_ZIP_URL,
                "sha256": sha256_file(hdx_shp_zip),
                "size_bytes": hdx_shp_zip.stat().st_size,
            },
            "members": {},
        }
        with zipfile.ZipFile(hdx_shp_zip) as archive:
            evidence["hdx_cod_ab"]["shapefile_zip"]["crc_failure"] = archive.testzip()
            for layer in ("bgd_admin2", "bgd_admin3"):
                prj = archive.read(f"{layer}.prj").decode("ascii")
                dbf = archive.read(f"{layer}.dbf")
                record_count = int.from_bytes(dbf[4:8], "little")
                evidence["hdx_cod_ab"]["shapefile_zip"][layer] = {
                    "prj": prj,
                    "prj_crs": identify(prj).describe(),
                    "dbf_record_count": record_count,
                }

        for layer in ("bgd_admin0", "bgd_admin1", "bgd_admin2", "bgd_admin3"):
            member_path = work_dir / "hdx" / f"{layer}.geojson"
            id_field = {
                "bgd_admin0": "adm0_pcode",
                "bgd_admin1": "adm1_pcode",
                "bgd_admin2": "adm2_pcode",
                "bgd_admin3": "adm3_pcode",
            }[layer]
            evidence["hdx_cod_ab"]["members"][layer] = inspect_vector_geojson(
                member_path,
                source_label=f"HDX COD-AB v03 member {layer}.geojson",
                id_field=id_field,
            )

        # --- geoBoundaries ----------------------------------------------
        progress("geoBoundaries ADM2/ADM3 inspection")
        gb2_path = input_dir / "geoBoundaries-BGD-ADM2.geojson"
        gb3_path = input_dir / "geoBoundaries-BGD-ADM3.geojson"
        evidence["geoboundaries"] = {
            "ADM2": inspect_vector_geojson(
                gb2_path, source_label="geoBoundaries gbOpen BGD ADM2", id_field="shapeID"
            ),
            "ADM3": inspect_vector_geojson(
                gb3_path, source_label="geoBoundaries gbOpen BGD ADM3", id_field="shapeID"
            ),
        }
        evidence["geoboundaries"]["ADM2"]["url"] = GB_ADM2_URL
        evidence["geoboundaries"]["ADM3"]["url"] = GB_ADM3_URL

        # --- World Bank -------------------------------------------------
        progress("World Bank global file stream and BGD subset inspection")
        wb_global = input_dir / "WB_GAD_ADM2.geojson"
        wb_subset_path, wb_stream_stats = stream_world_bank(wb_global, work_dir)
        evidence["world_bank"] = {
            "global_file": wb_stream_stats,
            "bangladesh_subset": inspect_vector_geojson(
                wb_subset_path,
                source_label="World Bank Official Boundaries Admin 2, BGD subset",
                id_field="ADM2CD_c",
            ),
        }
        evidence["world_bank"]["bangladesh_subset"]["url"] = WB_ADM2_URL

        # --- topology and Khulna comparison -----------------------------
        progress("topology, hierarchy and Khulna comparison")
        hdx0 = load_features(work_dir / "hdx" / "bgd_admin0.geojson")
        hdx1 = load_features(work_dir / "hdx" / "bgd_admin1.geojson")
        hdx2 = load_features(work_dir / "hdx" / "bgd_admin2.geojson")
        hdx3 = load_features(work_dir / "hdx" / "bgd_admin3.geojson")
        gb2 = load_features(gb2_path)
        gb3 = load_features(gb3_path)
        wb = load_features(wb_subset_path)
        adm0 = shape(hdx0["features"][0]["geometry"])
        evidence["vector_topology"] = {
            "baseline": "HDX COD-AB ADM0 national outline",
            "layers": [
                layer_topology("HDX ADM1", hdx1, "adm1_pcode", adm0),
                layer_topology("HDX ADM2", hdx2, "adm2_pcode", adm0),
                layer_topology("HDX ADM3", hdx3, "adm3_pcode", adm0),
                layer_topology("geoBoundaries ADM2", gb2, "shapeID", adm0),
                layer_topology("geoBoundaries ADM3", gb3, "shapeID", adm0),
                layer_topology("World Bank ADM2 (BGD)", wb, "ADM2CD_c", adm0),
            ],
            "hdx_parent_child": hdx_containment(hdx2, hdx3),
            "geoboundaries_parent_child": gb_containment(gb2, gb3),
        }
        hdx_kh = next(
            feature
            for feature in hdx2["features"]
            if feature["properties"]["adm2_pcode"] == "BGD.004.005"
        )
        gb_kh = next(
            feature
            for feature in gb2["features"]
            if feature["properties"]["shapeName"] == "Khulna"
        )
        wb_kh = next(
            feature
            for feature in wb["features"]
            if feature["properties"].get("ADM2CD_c") == "BGD004005"
        )
        evidence["khulna_boundary"] = {
            "bounds_hdx_wgs84": list(shape(hdx_kh["geometry"]).bounds),
            "hdx_adm2_properties": hdx_kh["properties"],
            "geoboundaries_adm2_properties": gb_kh["properties"],
            "world_bank_adm2_properties": wb_kh["properties"],
            "geoboundaries_adm3_children_of_khulna": evidence["vector_topology"][
                "geoboundaries_parent_child"
            ]["khulna_adm3_children"],
            "hdx_adm3_children_of_khulna": evidence["vector_topology"][
                "hdx_parent_child"
            ]["khulna_adm3_children"],
            "comparison": khulna_comparison(
                shape(hdx_kh["geometry"]),
                shape(gb_kh["geometry"]),
                shape(wb_kh["geometry"]),
                hdx_kh["properties"],
                gb_kh["properties"],
                wb_kh["properties"],
            ),
            "world_bank_vs_hdx_districts": world_bank_hdx_districts(hdx2, wb),
        }

        # --- rasters ----------------------------------------------------
        progress("Copernicus DEM headers and pixel statistics")
        kh_bounds = list(shape(hdx_kh["geometry"]).bounds)
        evidence["copernicus_dem"] = {
            "source_url_page": (
                "https://dataspace.copernicus.eu/explore-data/data-collections/"
                "copernicus-contributing-missions/collections-description/COP-DEM"
            ),
            "tiles": {},
            "khulna_bounds_wgs84": kh_bounds,
        }
        for file_name, url in DEM_URLS.items():
            path = input_dir / file_name
            inspection = inspect_raster_geotiff(path, source_label=file_name)
            inspection["url"] = url
            inspection["pixel_stats"] = raster_pixel_stats(inspection, path)
            validation = validate_raster(inspect_geotiff(path.read_bytes()))
            inspection["blocking_validation_failures"] = [
                check.rule_code for check in validation.checks.blocking_failures
            ]
            inspection["warning_validation_failures"] = [
                check.rule_code
                for check in validation.checks.failures
                if check.severity == "warning"
            ]
            evidence["copernicus_dem"]["tiles"][file_name] = inspection
        tile_extents = [
            tile["bbox_4326"] for tile in evidence["copernicus_dem"]["tiles"].values()
        ]
        evidence["copernicus_dem"]["coverage"] = {
            "khulna_bbox": kh_bounds,
            "tile_bboxes": tile_extents,
            "covered_by_union_of_tile_bboxes": bool(
                min(item[0] for item in tile_extents) <= kh_bounds[0]
                and min(item[1] for item in tile_extents) <= kh_bounds[1]
                and max(item[2] for item in tile_extents) >= kh_bounds[2]
                and max(item[3] for item in tile_extents) >= kh_bounds[3]
            ),
            "vertical_reference_encoded_in_any_tile": any(
                tile["vertical_reference"]["encoded"]
                for tile in evidence["copernicus_dem"]["tiles"].values()
            ),
            "note": (
                "Three 1x1 degree tiles (N21, N22, N23 at E089) are needed because "
                "the Khulna polygon reaches 23.0117 N; the file headers declare only "
                "horizontal EPSG:4326 and no vertical GeoKey."
            ),
        }

        progress("WorldCover header and Khulna window pixel decode")
        wc_path = input_dir / WORLDCOVER_FILE
        wc_inspection = inspect_raster_geotiff(wc_path, source_label=WORLDCOVER_FILE)
        wc_inspection["url"] = WORLDCOVER_URL
        wc_validation = validate_raster(inspect_geotiff(wc_path.read_bytes()))
        wc_inspection["blocking_validation_failures"] = [
            check.rule_code for check in wc_validation.checks.blocking_failures
        ]
        wc_inspection["warning_validation_failures"] = [
            check.rule_code
            for check in wc_validation.checks.failures
            if check.severity == "warning"
        ]
        wc_inspection["pixel_stats"] = worldcover_window_stats(
            wc_inspection, wc_path, kh_bounds
        )
        wc_bbox = wc_inspection["bbox_4326"]
        wc_inspection["coverage"] = {
            "khulna_bbox": kh_bounds,
            "tile_bbox": wc_bbox,
            "contains_khulna_bbox": bool(
                wc_bbox
                and wc_bbox[0] <= kh_bounds[0]
                and wc_bbox[1] <= kh_bounds[1]
                and wc_bbox[2] >= kh_bounds[2]
                and wc_bbox[3] >= kh_bounds[3]
            ),
        }
        evidence["esa_worldcover"] = wc_inspection

    progress("write evidence JSON")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    progress(f"wrote {args.out} ({args.out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
