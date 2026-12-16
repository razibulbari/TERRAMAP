"""Reproducible file-level inspection evidence for real sources (Mission 020).

The qualification service checks a manifest. This module reads the actual file
so the manifest can record evidence that can be reproduced:

- SHA-256 and byte size of the original file;
- format and CRS declaration read from the file itself;
- vector feature counts, geometry types, validity, duplicates, attributes and
  extent;
- raster dimensions, bands, dtype, compression, georeferencing, CRS and the
  vertical GeoKey when the file carries one.

The module never repairs, changes, reprojects or approves a file. Unknown or
unencoded CRS information stays unknown.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

from app.modules.crs.service import (
    identify,
    plan_transformation,
    transform_coordinates,
)
from app.modules.ingestion.raster import inspect_geotiff
from app.modules.ingestion.vector import read_geojson


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _actual_crs(crs, declaration: str | None, evidence: str) -> dict[str, Any]:
    verified = bool(crs.identified and crs.srid is not None)
    return {
        "status": "verified" if verified else "not_verified",
        "declaration": declaration,
        "srid": crs.srid,
        "evidence": evidence,
        "crs": crs.describe(),
    }


def inspect_vector_geojson(
    path: Path,
    *,
    source_label: str,
    id_field: str | None = None,
) -> dict[str, Any]:
    """Inspect one GeoJSON file and return evidence; no repair is performed."""
    payload = path.read_bytes()
    document = read_geojson(payload)
    crs = identify(document.declared_crs)
    geometry_types: Counter[str] = Counter()
    invalid: list[dict[str, Any]] = []
    empty = 0
    missing = 0
    geometry_keys: list[bytes] = []
    feature_keys: list[tuple[bytes, str]] = []
    property_names: set[str] = set()
    ids: list[Any] = []
    property_values: dict[str, list[Any]] = {}
    xs: list[float] = []
    ys: list[float] = []

    for feature in document.features:
        properties = feature.properties
        property_names.update(properties)
        for key, value in properties.items():
            property_values.setdefault(key, []).append(value)
        if id_field is not None:
            ids.append(properties.get(id_field))
        geometry = feature.geometry
        if geometry is None:
            missing += 1
            continue
        if geometry.is_empty:
            empty += 1
            continue
        geometry_types[geometry.geom_type] += 1
        if not geometry.is_valid:
            invalid.append({"feature_index": feature.index, "source_fid": feature.source_fid})
        bounds = geometry.bounds
        xs.extend((bounds[0], bounds[2]))
        ys.extend((bounds[1], bounds[3]))
        if not geometry.is_empty:
            wkb = geometry.wkb
            geometry_keys.append(wkb)
            feature_keys.append(
                (wkb, json.dumps(properties, sort_keys=True, default=str))
            )

    bbox = (min(xs), min(ys), max(xs), max(ys)) if xs and ys else None
    coordinates_plausible = bool(
        bbox
        and -180.0 <= bbox[0] < bbox[2] <= 180.0
        and -90.0 <= bbox[1] < bbox[3] <= 90.0
    )
    null_counts = {
        key: sum(1 for value in values if value is None or value == "")
        for key, values in sorted(property_values.items())
        if any(value is None or value == "" for value in values)
    }
    missing_ids = sum(1 for value in ids if value is None or value == "")
    nonblank_ids = [str(value) for value in ids if value is not None and value != ""]
    duplicate_ids = sorted(
        value for value, count in Counter(nonblank_ids).items() if count > 1
    )
    result = {
        "dataset_kind": "vector",
        "format": document.format,
        "file_name": path.name,
        "source_label": source_label,
        "sha256": sha256_bytes(payload),
        "file_size_bytes": len(payload),
        "layer_name": document.layer_name,
        "declared_crs": document.declared_crs,
        "crs": crs.describe(),
        "actual_crs": _actual_crs(
            crs,
            document.declared_crs,
            (
                f"{document.format} CRS declaration read from file: "
                f"{document.declared_crs!r}"
                + (
                    "; OGC:CRS84 is explicitly WGS 84 longitude,latitude and maps to EPSG:4326"
                    if document.declared_crs
                    and "CRS84" in document.declared_crs.upper()
                    else ""
                )
            ),
        ),
        "feature_count": len(document.features),
        "geometry_types": dict(sorted(geometry_types.items())),
        "invalid_geometry_count": len(invalid),
        "invalid_geometry_samples": invalid[:20],
        "empty_geometry_count": empty,
        "missing_geometry_count": missing,
        "duplicate_geometry_count": len(geometry_keys) - len(set(geometry_keys)),
        "duplicate_feature_count": len(feature_keys) - len(set(feature_keys)),
        "property_names": sorted(property_names),
        "null_or_empty_counts": null_counts,
        "id_field": id_field,
        "missing_id_count": missing_ids if id_field is not None else None,
        "duplicate_ids": duplicate_ids if id_field is not None else None,
        "bbox_4326": list(bbox) if bbox else None,
        "coordinates_plausible_wgs84": coordinates_plausible,
    }
    return result


def _raster_bbox_4326(inspection, crs) -> list[float] | None:  # noqa: ANN001
    if not inspection.georeferenced or not inspection.origin or not inspection.pixel_size:
        return None
    if inspection.has_model_transformation:
        # The reader currently reports ModelTransformation presence only.
        return None
    origin_x, origin_y = inspection.origin
    scale_x, scale_y = inspection.pixel_size
    native = (
        origin_x,
        origin_y - inspection.height * scale_y,
        origin_x + inspection.width * scale_x,
        origin_y,
    )
    plan = plan_transformation(crs)
    if not plan.executable:
        return None
    corners = [
        (native[0], native[1]),
        (native[2], native[1]),
        (native[2], native[3]),
        (native[0], native[3]),
    ]
    projected = [transform_coordinates(plan, x, y) for x, y in corners]
    xs = [point[0] for point in projected]
    ys = [point[1] for point in projected]
    return [min(xs), min(ys), max(xs), max(ys)]


def inspect_raster_geotiff(path: Path, *, source_label: str) -> dict[str, Any]:
    """Inspect a GeoTIFF header and return evidence; pixels are not re-encoded."""
    payload = path.read_bytes()
    inspection = inspect_geotiff(payload)
    crs = identify(inspection.crs_srid) if inspection.crs_srid else identify(None)
    bbox = _raster_bbox_4326(inspection, crs)
    vertical = {
        "vertical_cs_type_4096": inspection.geokeys.get(4096),
        "vertical_citation_4097": inspection.geokeys.get(4097),
        "vertical_datum_4098": inspection.geokeys.get(4098),
        "vertical_units_4099": inspection.geokeys.get(4099),
        "vertical_crs_srid": inspection.vertical_crs_srid,
        "encoded": inspection.vertical_crs_srid is not None,
    }
    return {
        "dataset_kind": "raster",
        "format": "GEOTIFF",
        "file_name": path.name,
        "source_label": source_label,
        "sha256": sha256_bytes(payload),
        "file_size_bytes": len(payload),
        "declared_crs": (
            f"EPSG:{inspection.crs_srid}" if inspection.crs_srid is not None else None
        ),
        "crs": crs.describe(),
        "actual_crs": _actual_crs(
            crs,
            f"EPSG:{inspection.crs_srid}" if inspection.crs_srid is not None else None,
            "GeoTIFF GeoKey directory read from the file header",
        ),
        "width": inspection.width,
        "height": inspection.height,
        "band_count": inspection.band_count,
        "dtype": inspection.dtype,
        "bits_per_sample": list(inspection.bits_per_sample),
        "sample_format": list(inspection.sample_format),
        "compression": inspection.compression,
        "tiled": inspection.tiled,
        "block_shape": list(inspection.block_shape) if inspection.block_shape else None,
        "overview_count": inspection.overview_count,
        "ifd_count": inspection.ifd_count,
        "nodata": inspection.nodata,
        "model_type": inspection.model_type,
        "crs_srid": inspection.crs_srid,
        "vertical_reference": vertical,
        "geokeys": {str(key): value for key, value in sorted(inspection.geokeys.items())},
        "pixel_size": list(inspection.pixel_size) if inspection.pixel_size else None,
        "origin": list(inspection.origin) if inspection.origin else None,
        "has_model_transformation": inspection.has_model_transformation,
        "georeferenced": inspection.georeferenced,
        "bbox_4326": bbox,
        "cog_indicators": inspection.cog_indicators,
        "notes": inspection.notes,
    }


def technical_evidence_from_inspection(
    inspection: Mapping[str, Any], *, evidence: str
) -> dict[str, Any]:
    """Build the `technical` block consumed by the qualification service."""
    actual_crs = inspection.get("actual_crs") or {}
    technical: dict[str, Any] = {
        "file_obtained": True,
        "file_inspected": True,
        "checksum_sha256": inspection.get("sha256"),
        "file_size_bytes": inspection.get("file_size_bytes"),
        "format": inspection.get("format"),
        "inspection_evidence": evidence,
        "actual_crs": {
            "status": actual_crs.get("status"),
            "declaration": actual_crs.get("declaration"),
            "srid": actual_crs.get("srid"),
            "evidence": actual_crs.get("evidence"),
        },
        "spatial_extent": {"bbox_4326": inspection.get("bbox_4326")},
    }
    if inspection.get("dataset_kind") == "vector":
        technical["dataset_kind"] = "vector"
        technical["vector"] = {
            "feature_count": inspection.get("feature_count"),
            "geometry_types": inspection.get("geometry_types"),
            "invalid_geometry_count": inspection.get("invalid_geometry_count"),
            "empty_geometry_count": inspection.get("empty_geometry_count"),
            "missing_geometry_count": inspection.get("missing_geometry_count"),
            "duplicate_feature_count": inspection.get("duplicate_feature_count"),
            "duplicate_geometry_count": inspection.get("duplicate_geometry_count"),
        }
    elif inspection.get("dataset_kind") == "raster":
        technical["dataset_kind"] = "raster"
        technical["raster"] = {
            "width": inspection.get("width"),
            "height": inspection.get("height"),
            "band_count": inspection.get("band_count"),
            "dtype": inspection.get("dtype"),
            "georeferenced": inspection.get("georeferenced"),
            "crs_srid": inspection.get("crs_srid"),
            "vertical_crs_srid": inspection.get("vertical_reference", {}).get(
                "vertical_crs_srid"
            ),
        }
    return technical


__all__ = [
    "inspect_raster_geotiff",
    "inspect_vector_geojson",
    "sha256_bytes",
    "sha256_file",
    "technical_evidence_from_inspection",
]
