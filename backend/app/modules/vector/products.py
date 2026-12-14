"""Derived vector artifacts and their read-back validation (Workstream G).

An artifact is a GeoJSON FeatureCollection written to `derived/` in the source
CRS. It carries an explicit `crs` member, because RFC 7946 assumes WGS 84 and a
silent assumption is exactly what this platform refuses. The product record
stores the same CRS, so adoption compares two statements rather than guessing
one.

Writing is streaming: batches are read from PostGIS, serialised and flushed, so
the file is never held in memory as a whole.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from app.modules.vector.operations import VectorError

GEOJSON = "GEOJSON"


@dataclass(slots=True)
class ArtifactSummary:
    feature_count: int
    geometry_types: dict[str, int] = field(default_factory=dict)
    attribute_schema: list[dict[str, Any]] = field(default_factory=list)
    invalid_geometries: list[int] = field(default_factory=list)
    empty_geometries: int = 0
    crs_member: str | None = None
    dimensionality: dict[str, int] = field(default_factory=dict)

    def describe(self) -> dict[str, Any]:
        return {
            "feature_count": self.feature_count,
            "geometry_types": self.geometry_types,
            "attribute_schema": self.attribute_schema,
            "invalid_geometries": self.invalid_geometries[:50],
            "invalid_count": len(self.invalid_geometries),
            "empty_geometries": self.empty_geometries,
            "crs_member": self.crs_member,
            "dimensions": self.dimensionality,
        }


def crs_member(srid: int) -> dict[str, Any]:
    """The 2008 GeoJSON CRS member. Stated explicitly, never implied."""
    return {
        "type": "name",
        "properties": {"name": f"urn:ogc:def:crs:EPSG::{srid}"},
    }


def _feature_schema(features: Iterator[dict[str, Any]]) -> list[dict[str, Any]]:
    types: dict[str, set[str]] = {}
    counts: dict[str, int] = {}
    for feature in features:
        for key, value in (feature.get("properties") or {}).items():
            bucket = types.setdefault(key, set())
            counts[key] = counts.get(key, 0) + 1
            if value is None:
                continue
            if isinstance(value, bool):
                bucket.add("boolean")
            elif isinstance(value, (int, float)):
                bucket.add("number")
            elif isinstance(value, str):
                bucket.add("string")
            else:
                bucket.add("other")
    return [
        {"name": name, "seen": counts[name], "types": sorted(types[name]) or ["null"]}
        for name in sorted(types)
    ]


def write_geojson(
    *,
    srid: int,
    batches: Callable[[int, int], list[dict[str, Any]]],
    batch_size: int,
    progress: Callable[[int], bool],
) -> tuple[Path, int, dict[str, int], int]:
    """Write batches to a temporary GeoJSON file.

    `batches(limit, offset)` returns the next batch as dicts with `feature_ref`,
    `geometry` (a GeoJSON geometry) and `properties`. Returns the path, the
    number of features written, the geometry-type counts and the number of empty
    geometries dropped.
    """
    handle = tempfile.NamedTemporaryFile(
        prefix="terramap-vector-", suffix=".geojson", delete=False
    )
    path = Path(handle.name)
    types: dict[str, int] = {}
    empty = 0
    written = 0
    try:
        handle.write(
            json.dumps(
                {"type": "FeatureCollection", "crs": crs_member(srid), "features": []},
                separators=(",", ":"),
            )[:-2].encode("utf-8")
        )
        # The template above ends with ']}' twice removed: reopen the array.
        offset = 0
        first = True
        while True:
            rows = batches(batch_size, offset)
            if not rows:
                break
            for row in rows:
                geometry = row.get("geometry")
                if not geometry:
                    empty += 1
                    continue
                name = str(geometry.get("type", "UNKNOWN")).upper()
                types[name] = types.get(name, 0) + 1
                payload = {
                    "type": "Feature",
                    "id": row.get("feature_ref"),
                    "geometry": geometry,
                    "properties": row.get("properties") or {},
                }
                if not first:
                    handle.write(b",")
                handle.write(json.dumps(payload, default=str, separators=(",", ":")).encode("utf-8"))
                first = False
                written += 1
            offset += len(rows)
            if not progress(min(99, 100 * offset // max(1, offset + batch_size))):
                raise VectorJobCancelled
        handle.write(b"]}")
        handle.flush()
        handle.close()
        return path, written, types, empty
    except BaseException:
        handle.close()
        path.unlink(missing_ok=True)
        raise


class VectorJobCancelled(Exception):
    """The job was asked to stop; it is not a failure."""


def inspect_artifact(payload: bytes, *, expected_srid: int) -> ArtifactSummary:
    """Re-read a written artifact and report what it actually contains."""
    from shapely import from_geojson
    from shapely.validation import explain_validity

    document = json.loads(payload.decode("utf-8"))
    if document.get("type") != "FeatureCollection":
        raise ValueError("the artifact is not a FeatureCollection")
    raw_features = document.get("features")
    if not isinstance(raw_features, list):
        raise ValueError("the artifact has no features array")
    member = document.get("crs")
    name = None
    if isinstance(member, dict):
        properties = member.get("properties")
        if isinstance(properties, dict):
            name = properties.get("name")
    summary = ArtifactSummary(
        feature_count=len(raw_features),
        crs_member=name,
    )
    types: dict[str, int] = {}
    schema: dict[str, set[str]] = {}
    for index, feature in enumerate(raw_features):
        geometry = feature.get("geometry")
        if geometry is None:
            summary.empty_geometries += 1
            continue
        type_name = str(geometry.get("type", "UNKNOWN")).upper()
        types[type_name] = types.get(type_name, 0) + 1
        try:
            parsed = from_geojson(json.dumps(geometry))
        except Exception as error:  # noqa: BLE001 - malformed output is a verdict
            summary.invalid_geometries.append(index)
            continue
        if parsed.is_empty:
            summary.empty_geometries += 1
        elif not parsed.is_valid:
            summary.invalid_geometries.append(index)
        properties = feature.get("properties") or {}
        for key, value in properties.items():
            bucket = schema.setdefault(key, set())
            if value is None:
                continue
            if isinstance(value, bool):
                bucket.add("boolean")
            elif isinstance(value, (int, float)):
                bucket.add("number")
            elif isinstance(value, str):
                bucket.add("string")
            else:
                bucket.add("other")
    summary.geometry_types = types
    summary.attribute_schema = [
        {"name": name, "seen": len(raw_features), "types": sorted(values) or ["null"]}
        for name, values in sorted(schema.items())
    ]
    return summary


__all__ = [
    "ArtifactSummary",
    "GEOJSON",
    "VectorJobCancelled",
    "crs_member",
    "inspect_artifact",
    "write_geojson",
]
