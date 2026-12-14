"""Vector reading and validation.

Supported today: GeoJSON and GeoPackage. GeoParquet is evaluated in
`docs/ingestion-architecture.md` and is not read; asking for it raises
`UNSUPPORTED_FORMAT` rather than falling back to another reader.

Reading never guesses. A document that carries no CRS declaration is reported
as undeclared, and the pipeline refuses it. RFC 7946 does define an absence of
a `crs` member as WGS 84; the platform still requires an explicit statement,
because a silent default is indistinguishable from a missing one.

Geometry repair uses `make_valid` and is recorded feature by feature. Original
bytes are never rewritten.
"""

from __future__ import annotations

import json
import sqlite3
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shapely import from_wkb, make_valid, to_wkb
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

from app.core.errors import AppError, ErrorCode, ValidationError
from app.modules.crs.service import CrsInfo, identify
from app.modules.ingestion.checks import BLOCKING, INFO, WARNING, CheckList

VECTOR_SUFFIXES = (".geojson", ".json", ".gpkg", ".sqlite")
EVALUATED_NOT_IMPLEMENTED = (".parquet", ".geoparquet")

GEOJSON = "GEOJSON"
GEOPACKAGE = "GEOPACKAGE"

GEOMETRY_FAMILIES = {
    "polygon": ("POLYGON", "MULTIPOLYGON"),
    "line": ("LINESTRING", "MULTILINESTRING"),
    "point": ("POINT", "MULTIPOINT"),
}


@dataclass(slots=True)
class Feature:
    index: int
    source_fid: str | None
    geometry: BaseGeometry | None
    properties: dict[str, Any] = field(default_factory=dict)
    geometry_error: str | None = None
    original_wkb: bytes | None = None
    dimension: str = "XY"


@dataclass(slots=True)
class VectorDocument:
    format: str
    features: list[Feature]
    declared_crs: str | None
    note: str | None = None
    layer_name: str | None = None
    srs_id: int | None = None
    available_layers: list[str] | None = None

    @property
    def crs_info(self) -> CrsInfo:
        return identify(self.declared_crs)


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def _reject_unsupported(name: str) -> None:
    suffix = _suffix(name)
    if suffix in EVALUATED_NOT_IMPLEMENTED:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message=(
                "GeoParquet was evaluated and is not implemented; no reader is registered, "
                "so the file is refused instead of being approximated"
            ),
            status=415,
        )
    raise AppError(
        code=ErrorCode.UNSUPPORTED_FORMAT,
        message=f"'{suffix or name}' is not a supported vector format",
        status=415,
    )


def _geojson_dimension(geometry: dict[str, Any]) -> str:
    """Coordinate dimension of a GeoJSON geometry, read from the first position.

    GeoJSON has no M values; a third ordinate is Z.
    """
    coordinates = geometry.get("coordinates")

    def first_position(node: Any) -> Any:
        while isinstance(node, list) and node:
            if len(node) >= 2 and all(isinstance(item, (int, float)) for item in node[:2]):
                return node
            node = node[0]
        return None

    position = first_position(coordinates)
    if isinstance(position, list):
        return "XYZ" if len(position) >= 3 else "XY"
    return "unknown"


def _geojson_declared_crs(document: dict[str, Any]) -> str | None:
    """Read the 2008-style `crs` member. Absence is not a default here."""
    member = document.get("crs")
    if not isinstance(member, dict):
        return None
    properties = member.get("properties")
    if isinstance(properties, dict) and isinstance(properties.get("name"), str):
        return properties["name"]
    if isinstance(member.get("name"), str):
        return member["name"]
    return None


def read_geojson(payload: bytes) -> VectorDocument:
    try:
        document = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError(
            "the GeoJSON document is not valid UTF-8 JSON",
            [{"field": "file", "message": str(exc)}],
        ) from exc

    if document.get("type") == "FeatureCollection":
        raw_features = document.get("features") or []
    elif document.get("type") == "Feature":
        raw_features = [document]
    else:
        raise ValidationError(
            "the GeoJSON document is not a FeatureCollection or a Feature",
            [{"field": "type", "message": str(document.get("type"))}],
        )

    features: list[Feature] = []
    for index, item in enumerate(raw_features):
        geometry: BaseGeometry | None = None
        error: str | None = None
        raw_wkb: bytes | None = None
        geom = item.get("geometry") if isinstance(item, dict) else None
        if geom is None:
            error = "the feature has no geometry member"
        else:
            try:
                geometry = shape(geom)
                raw_wkb = to_wkb(geometry, hex=False)
            except Exception as exc:  # noqa: BLE001 - any parser failure is data
                error = f"the geometry could not be read: {type(exc).__name__}"
        properties = item.get("properties") if isinstance(item, dict) else None
        features.append(
            Feature(
                index=index,
                source_fid=str(item.get("id")) if isinstance(item, dict) and item.get("id") is not None else None,
                geometry=geometry,
                properties=dict(properties) if isinstance(properties, dict) else {},
                geometry_error=error,
                original_wkb=raw_wkb,
                dimension=_geojson_dimension(geom) if geom is not None else "unknown",
            )
        )

    return VectorDocument(
        format=GEOJSON,
        features=features,
        declared_crs=_geojson_declared_crs(document),
        note=(
            "no `crs` member: RFC 7946 means WGS 84, the platform still requires a "
            "declaration and refused to assume one"
            if _geojson_declared_crs(document) is None
            else None
        ),
        layer_name=document.get("name"),
    )


_GPKG_ENVELOPE_BYTES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


def _gpkg_geometry(blob: bytes) -> BaseGeometry | None:
    """Decode a GeoPackage geometry blob: 'GP' header, then WKB."""
    if not blob:
        return None
    if blob[0:2] != b"GP":
        raise ValidationError("the GeoPackage geometry blob has no GP header")
    flags = blob[3]
    envelope_type = (flags >> 1) & 0x07
    envelope_bytes = _GPKG_ENVELOPE_BYTES.get(envelope_type)
    if envelope_bytes is None:
        raise ValidationError(f"unknown GeoPackage envelope type {envelope_type}")
    return from_wkb(blob[8 + envelope_bytes :])


_WKB_Z_OFFSET = 1000
_WKB_M_OFFSET = 2000


def _wkb_dimension(payload: bytes) -> str:
    """Coordinate dimension from a WKB type code, ISO or extended form.

    The geometry library drops M ordinates, so the type code is read here from
    the bytes rather than inferred from the decoded geometry.
    """
    if len(payload) < 5:
        return "unknown"
    endian = "<" if payload[0] == 1 else ">"
    (type_code,) = struct.unpack_from(f"{endian}I", payload, 1)
    # Extended (PostGIS) WKB flags the Z and M ordinates in the top two bits.
    # GeoPackage asks for the ISO form, but a file in the wild may carry this
    # one, and the dimension is still readable from the bytes.
    if type_code & 0x80000000:
        has_z = True
        has_m = bool(type_code & 0x40000000)
        return "XYZM" if has_m else "XYZ"
    if type_code & 0x40000000:
        return "XYM"
    if type_code >= 3000:
        return "XYZM"
    if type_code >= _WKB_M_OFFSET:
        return "XYM"
    if type_code >= _WKB_Z_OFFSET:
        return "XYZ"
    return "XY"


def _gpkg_geometry_and_dimension(blob: bytes) -> tuple[BaseGeometry | None, str]:
    """Decode a GeoPackage geometry blob: 'GP' header, then WKB."""
    if not blob:
        return None, "unknown"
    if blob[0:2] != b"GP":
        raise ValidationError("the GeoPackage geometry blob has no GP header")
    flags = blob[3]
    envelope_type = (flags >> 1) & 0x07
    envelope_bytes = _GPKG_ENVELOPE_BYTES.get(envelope_type)
    if envelope_bytes is None:
        raise ValidationError(f"unknown GeoPackage envelope type {envelope_type}")
    payload = blob[8 + envelope_bytes :]
    return from_wkb(payload), _wkb_dimension(payload)


def _gpkg_geometry(blob: bytes) -> BaseGeometry | None:
    geometry, _dimension = _gpkg_geometry_and_dimension(blob)
    return geometry


def geopackage_layers(path: Path) -> list[str]:
    """Names of the feature layers in a GeoPackage, in catalog order."""
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT c.table_name FROM gpkg_contents c "
            "JOIN gpkg_geometry_columns g ON g.table_name = c.table_name "
            "WHERE c.data_type = 'features' ORDER BY c.table_name"
        ).fetchall()
        return [row[0] for row in rows]
    finally:
        connection.close()


def read_geopackage(path: Path, layer: str | None = None) -> VectorDocument:
    """Read one feature layer from a GeoPackage.

    A GeoPackage can hold many layers, sometimes with different CRS values. This
    reader never picks one silently: a file with more than one feature layer must
    name the layer, and the refusal lists what is available.
    """
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise ValidationError(
            "the GeoPackage could not be opened", [{"field": "file", "message": str(exc)}]
        ) from exc
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        ]
        if "gpkg_contents" not in tables or "gpkg_geometry_columns" not in tables:
            raise ValidationError(
                "the file is not a GeoPackage: gpkg_contents is absent",
                [{"field": "file", "message": "missing GeoPackage metadata"}],
            )
        layers = [
            row[0]
            for row in connection.execute(
                "SELECT c.table_name FROM gpkg_contents c "
                "JOIN gpkg_geometry_columns g ON g.table_name = c.table_name "
                "WHERE c.data_type = 'features' ORDER BY c.table_name"
            )
        ]
        if not layers:
            raise ValidationError(
                "the GeoPackage has no feature layer",
                [{"field": "file", "message": "no row in gpkg_contents with features"}],
            )
        chosen = layer
        if chosen is None:
            if len(layers) > 1:
                raise ValidationError(
                    "the GeoPackage has more than one feature layer; name the layer to read",
                    [
                        {
                            "field": "layer",
                            "message": "available layers: " + ", ".join(layers[:20]),
                        }
                    ],
                )
            chosen = layers[0]
        if chosen not in layers:
            raise ValidationError(
                "the named layer is not in the GeoPackage",
                [
                    {
                        "field": "layer",
                        "message": f"'{chosen}' is not one of: " + ", ".join(layers[:20]),
                    }
                ],
            )

        row = connection.execute(
            "SELECT column_name, geometry_type_name, srs_id FROM gpkg_geometry_columns "
            "WHERE table_name = ?",
            (chosen,),
        ).fetchone()
        if row is None:
            raise ValidationError(
                "the layer has no geometry column",
                [{"field": "file", "message": chosen}],
            )
        column_name, _geometry_type, srs_id = row
        srs_id = int(srs_id) if srs_id is not None else 0
        declared = f"EPSG:{srs_id}" if srs_id > 0 else None
        note = None
        if srs_id <= 0:
            note = (
                f"the layer declares srs_id {srs_id}, which GeoPackage defines as "
                "undefined; no CRS is assumed"
            )

        cursor = connection.execute(f'SELECT * FROM "{chosen}"')  # noqa: S608 - name from catalog
        columns = [description[0] for description in cursor.description]
        features: list[Feature] = []
        for index, record in enumerate(cursor):
            values = dict(zip(columns, record, strict=True))
            blob = values.pop(column_name, None)
            geometry: BaseGeometry | None = None
            dimension = "unknown"
            error: str | None = None
            if blob is None:
                error = "the feature has no geometry"
            else:
                try:
                    geometry, dimension = _gpkg_geometry_and_dimension(bytes(blob))
                except Exception as exc:  # noqa: BLE001
                    error = f"the geometry could not be read: {type(exc).__name__}"
            fid = values.pop("fid", None)
            properties = {
                key: value
                for key, value in values.items()
                if not isinstance(value, (bytes, bytearray))
            }
            features.append(
                Feature(
                    index=index,
                    source_fid=str(fid) if fid is not None else None,
                    geometry=geometry,
                    properties=properties,
                    geometry_error=error,
                    dimension=dimension,
                )
            )
    finally:
        connection.close()

    return VectorDocument(
        format=GEOPACKAGE,
        features=features,
        declared_crs=declared,
        note=note,
        layer_name=chosen,
        srs_id=srs_id,
        available_layers=layers,
    )


def read_vector(path: Path, layer: str | None = None) -> VectorDocument:
    suffix = _suffix(path.name)
    if suffix in (".geojson", ".json"):
        return read_geojson(path.read_bytes())
    if suffix in (".gpkg", ".sqlite"):
        return read_geopackage(path, layer=layer)
    _reject_unsupported(path.name)
    raise AssertionError("unreachable")


def geometry_family_name(geometry: BaseGeometry | None) -> str | None:
    if geometry is None:
        return None
    name = geometry.geom_type.upper()
    for family, members in GEOMETRY_FAMILIES.items():
        if name in members:
            return family
    return "collection"


@dataclass(slots=True)
class VectorValidation:
    checks: CheckList
    feature_count: int
    geometry_types: dict[str, int]
    property_names: list[str]
    bbox: tuple[float, float, float, float] | None
    crs: CrsInfo
    duplicate_geometries: int = 0
    duplicate_features: int = 0
    dimensions: dict[str, int] = field(default_factory=dict)
    invalid_features: list[int] = field(default_factory=list)
    empty_features: list[int] = field(default_factory=list)
    missing_geometry: list[int] = field(default_factory=list)

    def describe(self) -> dict[str, Any]:
        return {
            "feature_count": self.feature_count,
            "geometry_types": self.geometry_types,
            "property_names": self.property_names,
            "bbox": list(self.bbox) if self.bbox else None,
            "crs": self.crs.describe(),
            "duplicate_geometries": self.duplicate_geometries,
            "duplicate_features": self.duplicate_features,
            "dimensions": self.dimensions,
            "invalid_features": self.invalid_features,
            "empty_features": self.empty_features,
            "missing_geometry": self.missing_geometry,
            "checks": self.checks.describe(),
            "summary": self.checks.summary(),
        }


def _bbox_of(geometries: list[BaseGeometry]) -> tuple[float, float, float, float] | None:
    if not geometries:
        return None
    xs: list[float] = []
    ys: list[float] = []
    for geometry in geometries:
        minx, miny, maxx, maxy = geometry.bounds
        xs.extend((minx, maxx))
        ys.extend((miny, maxy))
    return (min(xs), min(ys), max(xs), max(ys))


def validate_vector(
    document: VectorDocument,
    *,
    expected_family: str | None = None,
    expected_srid: int | None = None,
    allow_z_drop: bool = False,
) -> VectorValidation:
    """Run the vector rules. The caller decides what a blocking result means."""
    checks = CheckList()
    features = document.features

    if document.format == GEOPACKAGE:
        checks.add(
            "VECTOR_LAYER_SELECTED",
            INFO,
            True,
            f"layer '{document.layer_name}' was read"
            + (
                f" of {len(document.available_layers)} available"
                if document.available_layers
                else ""
            ),
            {
                "layer": document.layer_name,
                "available_layers": document.available_layers,
                "srs_id": document.srs_id,
            },
        )

    dimensions: dict[str, int] = {}
    for feature in features:
        dimensions[feature.dimension] = dimensions.get(feature.dimension, 0) + 1
    z_count = dimensions.get("XYZ", 0) + dimensions.get("XYZM", 0)
    m_count = dimensions.get("XYM", 0) + dimensions.get("XYZM", 0)
    checks.add(
        "VECTOR_DIMENSION_Z",
        BLOCKING,
        z_count == 0 or allow_z_drop,
        (
            "the document is two-dimensional"
            if z_count == 0
            else (
                f"{z_count} feature(s) carry Z values and the descriptor allows the drop "
                "to be recorded"
                if allow_z_drop
                else (
                    f"{z_count} feature(s) carry Z values; the platform stores two-dimensional "
                    "geometry and has no vertical datum policy (V-02), so the vertical "
                    "coordinate would be lost. Set allow_z_drop to accept a recorded loss"
                )
            )
        ),
        {"count": z_count, "allow_z_drop": allow_z_drop, "dimensions": dimensions},
    )
    checks.add(
        "VECTOR_DIMENSION_M",
        WARNING,
        m_count == 0,
        "no M values"
        if m_count == 0
        else (
            f"{m_count} feature(s) carry M values; the geometry library drops M, so route "
            "measures are not stored"
        ),
        {"count": m_count},
    )

    checks.add(
        "VECTOR_HAS_FEATURES",
        BLOCKING,
        bool(features),
        f"{len(features)} feature(s) read" if features else "the document has no features",
        {"feature_count": len(features)},
    )

    crs = document.crs_info
    checks.add(
        "VECTOR_CRS_DECLARED",
        BLOCKING,
        document.declared_crs is not None,
        "the document declares a CRS"
        if document.declared_crs
        else document.note or "the document declares no CRS",
        {"declared_crs": document.declared_crs},
    )
    checks.add(
        "VECTOR_CRS_IDENTIFIED",
        BLOCKING,
        crs.identified,
        f"identified {crs.code} ({crs.name})" if crs.identified else crs.reason or "unknown CRS",
        {"code": crs.code, "srid": crs.srid},
    )
    if expected_srid is not None:
        checks.add(
            "VECTOR_CRS_MATCHES_EXPECTATION",
            BLOCKING,
            crs.srid == expected_srid,
            f"declared {crs.code}"
            if crs.srid == expected_srid
            else f"declared {crs.code} but EPSG:{expected_srid} was expected",
            {"expected_srid": expected_srid, "declared_srid": crs.srid},
        )

    missing = [feature.index for feature in features if feature.geometry is None]
    checks.add(
        "VECTOR_GEOMETRY_PRESENT",
        BLOCKING,
        not missing,
        "every feature has a geometry"
        if not missing
        else f"{len(missing)} feature(s) have no usable geometry",
        {"feature_indexes": missing[:50]},
    )

    empty = [
        feature.index
        for feature in features
        if feature.geometry is not None and feature.geometry.is_empty
    ]
    checks.add(
        "VECTOR_GEOMETRY_NON_EMPTY",
        BLOCKING,
        not empty,
        "no empty geometry" if not empty else f"{len(empty)} empty geometry(ies)",
        {"feature_indexes": empty[:50]},
    )

    type_counts: dict[str, int] = {}
    for feature in features:
        if feature.geometry is not None:
            name = feature.geometry.geom_type.upper()
            type_counts[name] = type_counts.get(name, 0) + 1
    checks.add(
        "VECTOR_GEOMETRY_TYPE",
        INFO,
        True,
        "geometry types: " + (", ".join(f"{key} {value}" for key, value in type_counts.items()) or "none"),
        {"types": type_counts},
    )

    if expected_family is not None:
        allowed = GEOMETRY_FAMILIES.get(expected_family)
        if allowed is None:
            raise ValidationError(
                "unknown geometry family",
                [{"field": "expected_family", "message": expected_family}],
            )
        wrong = [
            feature.index
            for feature in features
            if feature.geometry is not None
            and feature.geometry.geom_type.upper() not in allowed
        ]
        checks.add(
            "VECTOR_GEOMETRY_FAMILY",
            BLOCKING,
            not wrong,
            f"every geometry is {expected_family}"
            if not wrong
            else f"{len(wrong)} geometry(ies) are not {expected_family}",
            {"feature_indexes": wrong[:50], "expected": list(allowed)},
        )

    invalid: list[dict[str, Any]] = []
    for feature in features:
        geometry = feature.geometry
        if geometry is None or geometry.is_empty:
            continue
        if not geometry.is_valid:
            invalid.append(
                {
                    "feature_index": feature.index,
                    "reason": explain_validity(geometry),
                }
            )
    checks.add(
        "VECTOR_GEOMETRY_VALID",
        WARNING,
        not invalid,
        "every geometry is valid"
        if not invalid
        else (
            f"{len(invalid)} invalid geometry(ies) found; normalisation repairs them "
            "with ST_MakeValid-equivalent logic and reports each repair"
        ),
        {"invalid": invalid[:50]},
    )

    geometry_keys = [
        (feature.geometry.wkb, feature.source_fid)
        for feature in features
        if feature.geometry is not None
    ]
    duplicate_geometry = len(geometry_keys) - len({key[0] for key in geometry_keys})
    checks.add(
        "VECTOR_DUPLICATE_GEOMETRY",
        WARNING,
        duplicate_geometry == 0,
        "no two features share a geometry"
        if duplicate_geometry == 0
        else f"{duplicate_geometry} feature(s) repeat a geometry",
        {"count": duplicate_geometry},
    )

    feature_keys = [
        (feature.geometry.wkb, json.dumps(feature.properties, sort_keys=True, default=str))
        for feature in features
        if feature.geometry is not None
    ]
    duplicate_feature = len(feature_keys) - len(set(feature_keys))
    checks.add(
        "VECTOR_DUPLICATE_FEATURE",
        WARNING,
        duplicate_feature == 0,
        "no two features are identical"
        if duplicate_feature == 0
        else f"{duplicate_feature} feature(s) repeat both geometry and properties",
        {"count": duplicate_feature},
    )

    property_names = sorted(
        {key for feature in features for key in feature.properties}
    )
    checks.add(
        "VECTOR_PROPERTIES_READABLE",
        INFO,
        True,
        f"{len(property_names)} attribute column(s) read",
        {"columns": property_names},
    )

    geometries = [
        feature.geometry
        for feature in features
        if feature.geometry is not None and not feature.geometry.is_empty
    ]
    bbox = _bbox_of(geometries)
    if bbox and crs.area_of_use:
        west, south, east, north = crs.area_of_use
        outside = bbox[0] < west or bbox[1] < south or bbox[2] > east or bbox[3] > north
        checks.add(
            "VECTOR_EXTENT_WITHIN_CRS_AREA",
            WARNING,
            not outside,
            "the extent lies inside the area of use of the CRS"
            if not outside
            else "the extent lies outside the area of use of the CRS",
            {"bbox": list(bbox), "area_of_use": list(crs.area_of_use)},
        )

    return VectorValidation(
        checks=checks,
        feature_count=len(features),
        geometry_types=type_counts,
        property_names=property_names,
        bbox=bbox,
        crs=crs,
        duplicate_geometries=duplicate_geometry,
        duplicate_features=duplicate_feature,
        dimensions=dimensions,
        invalid_features=[item["feature_index"] for item in invalid],
        empty_features=empty,
        missing_geometry=missing,
    )


@dataclass(slots=True)
class NormalisedFeature:
    source_fid: str | None
    wkb_hex: str
    properties: dict[str, Any]
    repaired: bool
    repair_notes: str | None = None
    z_dropped: bool = False


def normalise_features(
    features: list[Feature],
    transform,
) -> tuple[list[NormalisedFeature], list[dict[str, Any]]]:
    """Repair, reproject and encode features for insertion.

    `transform` maps (x, y) in the source CRS to (x, y) in EPSG:4326. The
    pipeline passes a function built from an executable `TransformPlan`, so this
    function cannot reproject on its own initiative.
    """
    from shapely.ops import transform as shapely_transform

    output: list[NormalisedFeature] = []
    repairs: list[dict[str, Any]] = []
    for feature in features:
        geometry = feature.geometry
        if geometry is None or geometry.is_empty:
            continue
        repaired = False
        notes = None
        if not geometry.is_valid:
            fixed = make_valid(geometry)
            repairs.append(
                {
                    "feature_index": feature.index,
                    "before": explain_validity(geometry),
                    "after_type": fixed.geom_type,
                    "after_valid": bool(fixed.is_valid),
                    "after_empty": bool(fixed.is_empty),
                }
            )
            if fixed.is_empty:
                notes = "the repair produced an empty geometry and the feature was dropped"
                repairs[-1]["dropped"] = True
                continue
            geometry = fixed
            repaired = True
        had_z = bool(getattr(geometry, "has_z", False))
        projected = shapely_transform(transform, geometry)
        output.append(
            NormalisedFeature(
                source_fid=feature.source_fid,
                wkb_hex=to_wkb(projected, hex=True),
                properties=feature.properties,
                repaired=repaired,
                repair_notes=notes,
                z_dropped=had_z and not bool(getattr(projected, "has_z", False)),
            )
        )
    return output, repairs
