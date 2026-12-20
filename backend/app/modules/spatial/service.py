"""PostGIS-side spatial validation.

The database is the authority on validity, not the Python geometry library
alone. Two engines can disagree, so a feature is accepted only when PostGIS
agrees that it is valid, non-empty, of the expected type and in the expected
SRID.

This module is read-only apart from the helpers that write a vector feature
batch. No DDL is executed here; migrations own the schema.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.errors import ValidationError

# Geometry types the platform accepts at ingestion. Everything is stored as
# WGS84 geometry; `geometry(Geometry, 4326)` already allows all of them.
SUPPORTED_GEOMETRY_TYPES = (
    "POINT",
    "LINESTRING",
    "POLYGON",
    "MULTIPOINT",
    "MULTILINESTRING",
    "MULTIPOLYGON",
    "GEOMETRYCOLLECTION",
)

POLYGON_FAMILY = ("POLYGON", "MULTIPOLYGON")
LINE_FAMILY = ("LINESTRING", "MULTILINESTRING")
POINT_FAMILY = ("POINT", "MULTIPOINT")

# Tables this module may read spatially. A fixed list keeps table names out of
# SQL string interpolation.
KNOWN_GEOMETRY_TABLES = {
    "region": ("geom", "bbox"),
    "vector_feature": ("geom",),
    "dataset_version": ("spatial_extent",),
    "layer_tileset": ("bbox",),
}


@dataclass(frozen=True, slots=True)
class GeometryFacts:
    valid: bool
    empty: bool
    geometry_type: str | None
    srid: int
    vertex_count: int
    bbox: tuple[float, float, float, float] | None
    invalid_reason: str | None
    is_collection: bool

    def describe(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "empty": self.empty,
            "geometry_type": self.geometry_type,
            "srid": self.srid,
            "vertex_count": self.vertex_count,
            "bbox": list(self.bbox) if self.bbox else None,
            "invalid_reason": self.invalid_reason,
            "is_collection": self.is_collection,
        }


@dataclass(frozen=True, slots=True)
class RepairResult:
    changed: bool
    repaired_wkt: str | None
    repaired_type: str | None
    valid: bool
    notes: str | None

    def describe(self) -> dict[str, Any]:
        return {
            "changed": self.changed,
            "repaired_type": self.repaired_type,
            "valid": self.valid,
            "notes": self.notes,
        }


def capabilities(session: Session) -> dict[str, Any]:
    """Report what this PostGIS build supports. Used by tests and operations."""
    # Some PostGIS/PROJ builds (observed with PostGIS 3.7.0 and PROJ 9.8.1)
    # leave the backend PROJ context unusable after `postgis_full_version()` or
    # `postgis_proj_version()` is called following an ST_Transform, so later
    # transforms fail with code 4096. Probe the version on a short-lived direct
    # connection that is discarded immediately, leaving the pooled session's
    # PROJ context untouched.
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool

    bind = session.get_bind()
    engine = getattr(bind, "engine", bind)
    probe = create_engine(engine.url, poolclass=NullPool)
    try:
        with probe.connect() as probe_connection:
            row = probe_connection.execute(
                text(
                    "SELECT postgis_full_version(), postgis_lib_version(), "
                    "postgis_geos_version(), postgis_proj_version()"
                )
            ).one()
    finally:
        probe.dispose()
    geography = session.scalar(
        text("SELECT count(*) FROM pg_type WHERE typname = 'geography'")
    )
    gist = session.scalar(
        text("SELECT count(*) FROM pg_am WHERE amname = 'gist'")
    )
    return {
        "full_version": row[0],
        "postgis_lib_version": row[1],
        "geos_version": row[2],
        "proj_version": row[3],
        "geometry_type": True,
        "geography_type": bool(geography),
        "geography_srids": [4326] if geography else [],
        "gist_index": bool(gist),
        "srid_range": {"min": -1, "max": 999999},
        "geometry_types": list(SUPPORTED_GEOMETRY_TYPES),
    }


def srid_registered(session: Session, srid: int) -> bool:
    """True when the SRID exists in PostGIS `spatial_ref_sys`."""
    return bool(session.scalar(text("SELECT 1 FROM spatial_ref_sys WHERE srid = :srid"), {"srid": srid}))


def crs_row_present(session: Session, srid: int) -> bool:
    """True when the platform `crs` table documents the SRID."""
    return bool(session.scalar(text("SELECT 1 FROM crs WHERE srid = :srid"), {"srid": srid}))


def inspect_geometry(
    session: Session,
    wkt: str | None,
    srid: int,
    *,
    expected_types: tuple[str, ...] | None = None,
) -> GeometryFacts:
    """Read validity, type, vertex count and envelope from PostGIS."""
    if wkt is None:
        raise ValidationError("geometry is null", [{"field": "geometry", "message": "null"}])

    row = session.execute(
        text(
            """
            SELECT ST_IsValid(g),
                   ST_IsEmpty(g),
                   GeometryType(g),
                   ST_SRID(g),
                   ST_NPoints(g),
                   CASE WHEN ST_IsEmpty(g) THEN NULL
                        ELSE ST_AsGeoJSON(ST_Envelope(g)) END,
                   CASE WHEN ST_IsValid(g) THEN NULL ELSE ST_IsValidReason(g) END,
                   GeometryType(g) = 'GEOMETRYCOLLECTION'
            FROM (SELECT ST_GeomFromText(:wkt, :srid) AS g) AS src
            """
        ),
        {"wkt": wkt, "srid": srid},
    ).one()

    if expected_types and row[2] not in expected_types:
        raise ValidationError(
            "geometry type is not accepted",
            [
                {
                    "field": "geometry",
                    "message": f"{row[2]} is not one of {', '.join(expected_types)}",
                }
            ],
        )

    bbox = _envelope_bbox(row[5]) if row[5] else None

    facts = GeometryFacts(
        valid=bool(row[0]),
        empty=bool(row[1]),
        geometry_type=row[2],
        srid=int(row[3]),
        vertex_count=int(row[4]),
        bbox=bbox,
        invalid_reason=row[6],
        is_collection=bool(row[7]),
    )
    return facts


def _envelope_bbox(payload: str) -> tuple[float, float, float, float]:
    """Bounding box from an envelope GeoJSON, for any geometry type.

    `ST_Envelope` of a point is a point and of a line is a rectangle, so the
    coordinates are walked rather than read as a polygon ring.
    """
    import json

    points: list[tuple[float, float]] = []

    def walk(node: object) -> None:
        if isinstance(node, (list, tuple)):
            if len(node) >= 2 and all(isinstance(item, (int, float)) for item in node[:2]):
                points.append((float(node[0]), float(node[1])))
                return
            for item in node:
                walk(item)

    walk(json.loads(payload)["coordinates"])
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return (min(xs), min(ys), max(xs), max(ys))


def repair_geometry(session: Session, wkt: str, srid: int, family: str = "polygon") -> RepairResult:
    """Run `ST_MakeValid` and reduce the result to the expected family.

    The repaired geometry is returned, never written in place. Original bytes
    stay untouched in bronze storage (ADR-003).
    """
    extract = {"polygon": 3, "line": 2, "point": 1}.get(family)
    if extract is None:
        raise ValidationError("unknown geometry family", [{"field": "family", "message": family}])

    row = session.execute(
        text(
            """
            SELECT ST_AsText(ST_Multi(ST_CollectionExtract(ST_MakeValid(g), :extract))),
                   GeometryType(ST_Multi(ST_CollectionExtract(ST_MakeValid(g), :extract))),
                   ST_IsValid(ST_Multi(ST_CollectionExtract(ST_MakeValid(g), :extract))),
                   ST_IsEmpty(ST_Multi(ST_CollectionExtract(ST_MakeValid(g), :extract)))
            FROM (SELECT ST_GeomFromText(:wkt, :srid) AS g) AS src
            """
        ),
        {"wkt": wkt, "srid": srid, "extract": extract},
    ).one()

    repaired_wkt, repaired_type, valid, empty = row
    if empty:
        return RepairResult(
            changed=True,
            repaired_wkt=None,
            repaired_type=repaired_type,
            valid=bool(valid),
            notes="the repair produced an empty geometry; the feature cannot be used",
        )
    return RepairResult(
        changed=True,
        repaired_wkt=repaired_wkt,
        repaired_type=repaired_type,
        valid=bool(valid),
        notes=None,
    )


def spatial_index_present(session: Session, table: str, column: str) -> bool:
    """True when a GiST index covers the geometry column."""
    if table not in KNOWN_GEOMETRY_TABLES:
        raise ValidationError("unknown table", [{"field": "table", "message": table}])
    if column not in KNOWN_GEOMETRY_TABLES[table]:
        raise ValidationError(
            "unknown geometry column", [{"field": "column", "message": column}]
        )
    return bool(
        session.scalar(
            text(
                """
                SELECT 1
                FROM pg_index i
                JOIN pg_class t ON t.oid = i.indrelid
                JOIN pg_class x ON x.oid = i.indexrelid
                JOIN pg_am am ON am.oid = x.relam
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0]
                WHERE t.relname = :table AND a.attname = :column AND am.amname = 'gist'
                LIMIT 1
                """
            ),
            {"table": table, "column": column},
        )
    )


def table_bbox(session: Session, table: str, column: str) -> tuple[float, float, float, float] | None:
    """Envelope of every row in a known geometry column, or None when empty."""
    if table not in KNOWN_GEOMETRY_TABLES:
        raise ValidationError("unknown table", [{"field": "table", "message": table}])
    if column not in KNOWN_GEOMETRY_TABLES[table]:
        raise ValidationError(
            "unknown geometry column", [{"field": "column", "message": column}]
        )
    payload = session.scalar(
        text(
            f"SELECT ST_AsGeoJSON(ST_Envelope(ST_Collect({column}))) FROM {table}"  # noqa: S608
            f" WHERE {column} IS NOT NULL"
        )
    )
    if not payload:
        return None
    return _envelope_bbox(payload)


def insert_features(
    session: Session,
    *,
    layer_id,
    features: list[dict[str, Any]],
    source_crs_srid: int | None,
) -> int:
    """Insert normalised WGS84 features for one layer in one statement batch.

    Each item must carry `wkb_hex` (EPSG:4326), optional `source_fid` and a
    `properties` mapping. Returns the number of rows written.
    """
    import json

    if not features:
        return 0
    payload = [
        {
            "source_fid": item.get("source_fid"),
            "wkb_hex": item["wkb_hex"],
            "properties": json.dumps(item.get("properties", {})),
            "source_crs_srid": source_crs_srid,
        }
        for item in features
    ]
    session.execute(
        text(
            """
            INSERT INTO vector_feature (layer_id, source_fid, geom, source_crs_srid, properties)
            SELECT :layer_id, item->>'source_fid',
                   ST_GeomFromWKB(decode(item->>'wkb_hex', 'hex'), 4326),
                   (item->>'source_crs_srid')::integer,
                   (item->>'properties')::jsonb
            FROM jsonb_array_elements(CAST(:payload AS jsonb)) AS item
            """
        ),
        {"layer_id": str(layer_id), "payload": json.dumps(payload)},
    )
    return len(payload)


def geometry_summary(session: Session, layer_id) -> dict[str, Any]:
    """Counts and envelope for one layer's features. Used by tests."""
    row = session.execute(
        text(
            """
            SELECT count(*),
                   count(*) FILTER (WHERE NOT ST_IsValid(geom)),
                   count(*) FILTER (WHERE ST_IsEmpty(geom)),
                   ST_AsGeoJSON(ST_Envelope(ST_Collect(geom)))
            FROM vector_feature WHERE layer_id = :layer_id
            """
        ),
        {"layer_id": str(layer_id)},
    ).one()
    return {
        "count": int(row[0]),
        "invalid": int(row[1]),
        "empty": int(row[2]),
        "bbox": row[3],
    }
