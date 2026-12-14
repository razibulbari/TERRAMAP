"""Vector operations and their declared semantics (Mission 015, Workstream C).

Every operation states, in one place, what it needs and what it produces:

- the input geometry requirements;
- the output geometry type;
- the CRS requirement;
- the unit of every measurement;
- the precision behaviour;
- the dimensionality behaviour;
- what happens to invalid geometry;
- what an empty result means;
- when the operation fails.

`GET /api/v1/vector/operations` returns these declarations, so a client never
has to guess. The module is pure: it holds no session and runs no SQL.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


class VectorError(Exception):
    """A vector-processing failure with a stable code and optional detail."""

    def __init__(self, code: str, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


OutputKind = Literal["features", "result"]

GEOMETRY_FAMILIES = {"polygon": 3, "line": 2, "point": 1}
PREDICATES = (
    "intersects",
    "contains",
    "within",
    "touches",
    "crosses",
    "overlaps",
    "disjoint",
)
PREDICATE_SQL = {
    "intersects": "ST_Intersects",
    "contains": "ST_Contains",
    "within": "ST_Within",
    "touches": "ST_Touches",
    "crosses": "ST_Crosses",
    "overlaps": "ST_Overlaps",
    "disjoint": "ST_Disjoint",
}


@dataclass(frozen=True, slots=True)
class OperationSpec:
    name: str
    version: str
    title: str
    description: str
    output_kind: OutputKind
    output_geometry: str
    parameters: dict[str, str]
    crs: str
    units: str
    precision: str
    dimensionality: str
    invalid_input: str
    empty_result: str
    failures: tuple[str, ...]

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "title": self.title,
            "description": self.description,
            "output": {"kind": self.output_kind, "geometry": self.output_geometry},
            "parameters": self.parameters,
            "crs": self.crs,
            "units": self.units,
            "precision": self.precision,
            "dimensionality": self.dimensionality,
            "invalid_input": self.invalid_input,
            "empty_result": self.empty_result,
            "failures": list(self.failures),
        }


_NO_REPROJECT = "the source CRS is preserved; no reprojection is performed or implied"
_PLANAR_UNITS = (
    "distances, lengths and areas are in the linear unit of the projected CRS; "
    "the unit is reported in the result"
)
_GEODESIC_UNITS = (
    "measurements use the WGS 84 ellipsoid through PostGIS geography; distances "
    "and lengths are metres, areas are square metres"
)
_INVALID = (
    "the operation does not repair anything; an invalid input geometry is either "
    "refused or left to the database, which records the error. Run the explicit "
    "repair_geometry operation instead"
)
_INVALID_REFUSE = (
    "an invalid input geometry fails the job with VECTOR_GEOMETRY_INVALID; no "
    "silent repair is attempted"
)
_EMPTY_DROP = "an empty output geometry is dropped and counted, never stored"
_EMPTY_ONE = "an empty union produces no feature and is reported as such"


OPERATIONS: dict[str, OperationSpec] = {
    "buffer": OperationSpec(
        name="buffer",
        version="1.0.0",
        title="Buffer",
        description="Buffer every feature by a fixed distance in projected CRS units.",
        output_kind="features",
        output_geometry="polygon or multipolygon (any input family)",
        parameters={
            "distance": "buffer distance in the linear unit of the projected CRS; required, > 0",
            "segments": "quadrant segments per quarter circle; default 8",
        },
        crs="requires a projected CRS with a linear unit; a geographic CRS is refused",
        units=_PLANAR_UNITS,
        precision=(
            "the buffer is a polygon approximation with the requested quadrant "
            "segments; PostGIS/GEOS decides the vertex count"
        ),
        dimensionality="input Z values are not preserved; the output is two-dimensional",
        invalid_input=_INVALID,
        empty_result=_EMPTY_DROP,
        failures=(
            "the source CRS is geographic (buffer needs a linear unit)",
            "distance is missing, zero or negative",
            "segments is outside 1..128",
            "the source has no features",
        ),
    ),
    "buffer_geodesic": OperationSpec(
        name="buffer_geodesic",
        version="1.0.0",
        title="Geodesic buffer",
        description=(
            "Buffer every feature by a distance in metres, computed on the WGS 84 "
            "ellipsoid with PostGIS geography."
        ),
        output_kind="features",
        output_geometry="polygon or multipolygon (any input family)",
        parameters={
            "distance": "buffer distance in metres; required, > 0",
            "segments": "quadrant segments per quarter circle; default 8",
        },
        crs=(
            "requires EPSG:4326 so that PostGIS geography interprets the coordinates "
            "as longitude and latitude; another CRS is refused"
        ),
        units=_GEODESIC_UNITS,
        precision=(
            "the buffer is a polygon approximation with the requested quadrant "
            "segments; PostGIS/GEOS decides the vertex count"
        ),
        dimensionality="input Z values are not preserved; the output is two-dimensional",
        invalid_input=_INVALID,
        empty_result=_EMPTY_DROP,
        failures=(
            "the source CRS is not EPSG:4326",
            "distance is missing, zero or negative",
            "segments is outside 1..128",
            "the source has no features",
        ),
    ),
    "intersection": OperationSpec(
        name="intersection",
        version="1.0.0",
        title="Intersection",
        description="Intersect every feature with one overlay geometry.",
        output_kind="features",
        output_geometry="the dimensional minimum of the inputs; may change type",
        parameters={"overlay": "GeoJSON geometry in the source CRS; required"},
        crs=_NO_REPROJECT + "; the overlay must be supplied in the source CRS",
        units="not applicable; no measurement is made",
        precision="the overlay coordinates are used exactly as supplied",
        dimensionality="the output is two-dimensional",
        invalid_input=_INVALID,
        empty_result=_EMPTY_DROP,
        failures=(
            "the overlay is missing or not a GeoJSON geometry",
            "the overlay CRS differs from the source CRS",
            "the source has no features",
        ),
    ),
    "difference": OperationSpec(
        name="difference",
        version="1.0.0",
        title="Difference",
        description="Subtract one overlay geometry from every feature.",
        output_kind="features",
        output_geometry="the source family, possibly split into parts",
        parameters={"overlay": "GeoJSON geometry in the source CRS; required"},
        crs=_NO_REPROJECT + "; the overlay must be supplied in the source CRS",
        units="not applicable; no measurement is made",
        precision="the overlay coordinates are used exactly as supplied",
        dimensionality="the output is two-dimensional",
        invalid_input=_INVALID,
        empty_result=_EMPTY_DROP,
        failures=(
            "the overlay is missing or not a GeoJSON geometry",
            "the overlay CRS differs from the source CRS",
        ),
    ),
    "symmetric_difference": OperationSpec(
        name="symmetric_difference",
        version="1.0.0",
        title="Symmetric difference",
        description="Keep the parts of each feature or the overlay that do not overlap.",
        output_kind="features",
        output_geometry="the source family, possibly split into parts",
        parameters={"overlay": "GeoJSON geometry in the source CRS; required"},
        crs=_NO_REPROJECT + "; the overlay must be supplied in the source CRS",
        units="not applicable; no measurement is made",
        precision="the overlay coordinates are used exactly as supplied",
        dimensionality="the output is two-dimensional",
        invalid_input=_INVALID,
        empty_result=_EMPTY_DROP,
        failures=(
            "the overlay is missing or not a GeoJSON geometry",
            "the overlay CRS differs from the source CRS",
        ),
    ),
    "union": OperationSpec(
        name="union",
        version="1.0.0",
        title="Union",
        description="Dissolve every feature into one geometry.",
        output_kind="features",
        output_geometry="a single geometry, usually multi-part",
        parameters={
            "overlay": "optional GeoJSON geometry in the source CRS; only features that intersect it are included",
        },
        crs=_NO_REPROJECT,
        units="not applicable; no measurement is made",
        precision="the union is computed in the source CRS",
        dimensionality="the output is two-dimensional",
        invalid_input=_INVALID,
        empty_result=_EMPTY_ONE,
        failures=("the overlay is present but its CRS differs from the source CRS",),
    ),
    "clip": OperationSpec(
        name="clip",
        version="1.0.0",
        title="Clip (selection)",
        description="Select the features that intersect an overlay geometry, keeping their geometry unchanged.",
        output_kind="features",
        output_geometry="unchanged source geometry; this is a selection, not a geometric cut",
        parameters={"overlay": "GeoJSON geometry in the source CRS; required"},
        crs=_NO_REPROJECT + "; the overlay must be supplied in the source CRS",
        units="not applicable; no measurement is made",
        precision="no coordinate is changed",
        dimensionality="unchanged from the source",
        invalid_input=_INVALID,
        empty_result="no feature is selected and the product has zero features",
        failures=(
            "the overlay is missing or not a GeoJSON geometry",
            "the overlay CRS differs from the source CRS",
        ),
    ),
    "simplify": OperationSpec(
        name="simplify",
        version="1.0.0",
        title="Simplify",
        description="Reduce vertices with Douglas-Peucker, optionally preserving topology.",
        output_kind="features",
        output_geometry="the source family",
        parameters={
            "tolerance": "tolerance in the linear unit of the projected CRS; required, > 0",
            "preserve_topology": "use ST_SimplifyPreserveTopology; default true",
        },
        crs="requires a projected CRS with a linear unit; a degree tolerance is refused",
        units=_PLANAR_UNITS,
        precision="the tolerance is a maximum deviation; vertices may move by that amount",
        dimensionality="the output is two-dimensional",
        invalid_input=_INVALID_REFUSE,
        empty_result=_EMPTY_DROP,
        failures=(
            "the source CRS is geographic",
            "tolerance is missing, zero or negative",
        ),
    ),
    "repair_geometry": OperationSpec(
        name="repair_geometry",
        version="1.0.0",
        title="Repair geometry",
        description=(
            "Run the documented ST_MakeValid repair on every invalid feature and "
            "record every change."
        ),
        output_kind="features",
        output_geometry="valid geometry, possibly of another type or family",
        parameters={
            "family": "optional output family to extract: polygon, line or point; "
            "default is the repaired geometry as returned by ST_MakeValid",
        },
        crs=_NO_REPROJECT,
        units="not applicable; no measurement is made",
        precision="ST_MakeValid determines the result; no coordinate is nudged by TERRAMAP",
        dimensionality="the output is two-dimensional",
        invalid_input="this is the only operation that repairs; it never writes to the source",
        empty_result="a repair that empties a geometry drops that feature and records it",
        failures=("the family is not one of polygon, line or point",),
    ),
    "area": OperationSpec(
        name="area",
        version="1.0.0",
        title="Area",
        description="Total and per-feature polygon area.",
        output_kind="result",
        output_geometry="no geometry is written",
        parameters={"feature_limit": "how many per-feature values to return; default 100, max 1000"},
        crs="projected CRS: planar area; EPSG:4326: geodesic area through geography",
        units="square units of the projected CRS, or square metres for the geodesic mode",
        precision=(
            "planar area is exact for the stored coordinates; the geodesic area "
            "uses the PostGIS geography ellipsoid and differs from a planar value"
        ),
        dimensionality="not applicable",
        invalid_input=_INVALID_REFUSE,
        empty_result="a total of zero, reported as zero rather than as a failure",
        failures=("the source CRS is neither projected nor EPSG:4326",),
    ),
    "length": OperationSpec(
        name="length",
        version="1.0.0",
        title="Length",
        description="Total and per-feature line length; polygon input measures the perimeter.",
        output_kind="result",
        output_geometry="no geometry is written",
        parameters={"feature_limit": "how many per-feature values to return; default 100, max 1000"},
        crs="projected CRS: planar length; EPSG:4326: geodesic length through geography",
        units="linear units of the projected CRS, or metres for the geodesic mode",
        precision="as area: planar values follow the stored coordinates",
        dimensionality="not applicable",
        invalid_input=_INVALID_REFUSE,
        empty_result="a total of zero",
        failures=("the source CRS is neither projected nor EPSG:4326",),
    ),
    "distance": OperationSpec(
        name="distance",
        version="1.0.0",
        title="Distance to an overlay",
        description="Minimum, maximum and mean distance from the features to one overlay geometry.",
        output_kind="result",
        output_geometry="no geometry is written",
        parameters={
            "overlay": "GeoJSON geometry in the source CRS; required",
            "feature_limit": "how many per-feature distances to return; default 100, max 1000",
        },
        crs=_NO_REPROJECT + "; the overlay must be supplied in the source CRS",
        units="as area and length: projected CRS units, or metres for the geodesic mode",
        precision="the geodesic distance is a shortest-path distance on the ellipsoid",
        dimensionality="not applicable",
        invalid_input=_INVALID_REFUSE,
        empty_result="no feature to measure reports a null result, not zero",
        failures=(
            "the overlay is missing or not a GeoJSON geometry",
            "the overlay CRS differs from the source CRS",
            "the source CRS is neither projected nor EPSG:4326",
        ),
    ),
    "count_within": OperationSpec(
        name="count_within",
        version="1.0.0",
        title="Feature count within a region",
        description="Count the features that lie within one overlay geometry.",
        output_kind="result",
        output_geometry="no geometry is written",
        parameters={"overlay": "GeoJSON geometry in the source CRS; required"},
        crs=_NO_REPROJECT + "; the overlay must be supplied in the source CRS",
        units="not applicable; the result is a count",
        precision="the count is exact for the stored geometries",
        dimensionality="not applicable",
        invalid_input="an invalid geometry may make ST_Within raise; the job then fails",
        empty_result="a count of zero",
        failures=(
            "the overlay is missing or not a GeoJSON geometry",
            "the overlay CRS differs from the source CRS",
        ),
    ),
}

ARTIFACT_OPERATIONS = frozenset(
    name for name, spec in OPERATIONS.items() if spec.output_kind == "features"
)
RESULT_OPERATIONS = frozenset(
    name for name, spec in OPERATIONS.items() if spec.output_kind == "result"
)


def get_operation(name: str) -> OperationSpec:
    try:
        return OPERATIONS[name]
    except KeyError:
        raise VectorError(
            "VECTOR_UNKNOWN_OPERATION",
            f"unknown vector operation {name!r}; available: {', '.join(sorted(OPERATIONS))}",
            {"operation": name},
        ) from None


def catalogue() -> list[dict[str, Any]]:
    return [OPERATIONS[name].describe() for name in sorted(OPERATIONS)]


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise VectorError(
            "VECTOR_PARAMETER_INVALID", f"{name} must be a number", {"parameter": name}
        )
    return float(value)


def _integer(value: Any, name: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise VectorError(
            "VECTOR_PARAMETER_INVALID", f"{name} must be an integer", {"parameter": name}
        )
    if value < minimum or value > maximum:
        raise VectorError(
            "VECTOR_PARAMETER_INVALID",
            f"{name} must be between {minimum} and {maximum}",
            {"parameter": name, "value": value},
        )
    return value


def _overlay(raw: Any, *, required: bool) -> dict[str, Any] | None:
    if raw is None:
        if required:
            raise VectorError(
                "VECTOR_PARAMETER_INVALID",
                "an overlay geometry is required for this operation",
                {"parameter": "overlay"},
            )
        return None
    if not isinstance(raw, dict) or "type" not in raw:
        raise VectorError(
            "VECTOR_PARAMETER_INVALID",
            "overlay must be a GeoJSON geometry object",
            {"parameter": "overlay"},
        )
    return raw


def validate_parameters(name: str, raw: dict[str, Any] | None) -> dict[str, Any]:
    """Return normalised parameters, or raise `VECTOR_PARAMETER_INVALID`."""
    spec = get_operation(name)
    given = dict(raw or {})
    unknown = sorted(set(given) - set(spec.parameters) - {"overlay_crs"})
    if unknown:
        raise VectorError(
            "VECTOR_PARAMETER_INVALID",
            f"unknown parameter(s) for {name}: {', '.join(unknown)}",
            {"unknown": unknown},
        )

    if name in ("buffer", "buffer_geodesic"):
        distance = _number(given.get("distance"), "distance")
        if distance <= 0:
            raise VectorError(
                "VECTOR_PARAMETER_INVALID",
                "distance must be greater than zero",
                {"parameter": "distance", "value": distance},
            )
        return {
            "distance": distance,
            "segments": _integer(given.get("segments", 8), "segments", minimum=1, maximum=128),
        }

    if name in ("intersection", "difference", "symmetric_difference", "clip", "count_within"):
        return {"overlay": _overlay(given.get("overlay"), required=True)}

    if name == "union":
        return {"overlay": _overlay(given.get("overlay"), required=False)}

    if name in ("area", "length"):
        return {
            "feature_limit": _integer(
                given.get("feature_limit", 100), "feature_limit", minimum=1, maximum=1000
            )
        }

    if name == "distance":
        return {
            "overlay": _overlay(given.get("overlay"), required=True),
            "feature_limit": _integer(
                given.get("feature_limit", 100), "feature_limit", minimum=1, maximum=1000
            ),
        }

    if name == "simplify":
        tolerance = _number(given.get("tolerance"), "tolerance")
        if tolerance <= 0:
            raise VectorError(
                "VECTOR_PARAMETER_INVALID",
                "tolerance must be greater than zero",
                {"parameter": "tolerance", "value": tolerance},
            )
        preserve = given.get("preserve_topology", True)
        if not isinstance(preserve, bool):
            raise VectorError(
                "VECTOR_PARAMETER_INVALID",
                "preserve_topology must be true or false",
                {"parameter": "preserve_topology"},
            )
        return {"tolerance": tolerance, "preserve_topology": preserve}

    if name == "repair_geometry":
        family = given.get("family")
        if family is not None and family not in GEOMETRY_FAMILIES:
            raise VectorError(
                "VECTOR_PARAMETER_INVALID",
                "family must be one of polygon, line or point",
                {"parameter": "family", "value": family},
            )
        return {"family": family}

    raise VectorError("VECTOR_UNKNOWN_OPERATION", f"unknown vector operation {name!r}")


def geometry_sql(name: str, parameters: dict[str, Any]) -> str:
    """SQL expression for one feature's output geometry.

    Every fragment is a constant string chosen here; values are bound later.
    """
    if name == "buffer":
        return "ST_Buffer(geom, :distance, :segments)"
    if name == "buffer_geodesic":
        # The geography cast makes ST_Buffer read the distance as metres on the
        # WGS 84 ellipsoid. The cast back keeps the output in EPSG:4326.
        return "ST_Buffer(geom::geography, :distance, :segments)::geometry"
    if name == "intersection":
        return f"ST_Intersection(geom, {OVERLAY_SQL})"
    if name == "difference":
        return f"ST_Difference(geom, {OVERLAY_SQL})"
    if name == "symmetric_difference":
        return f"ST_SymDifference(geom, {OVERLAY_SQL})"
    if name == "clip":
        return "geom"
    if name == "simplify":
        return (
            "ST_SimplifyPreserveTopology(geom, :tolerance)"
            if parameters.get("preserve_topology", True)
            else "ST_Simplify(geom, :tolerance)"
        )
    if name == "repair_geometry":
        family = parameters.get("family")
        if family:
            return f"ST_CollectionExtract(ST_MakeValid(geom), {GEOMETRY_FAMILIES[family]})"
        return "ST_MakeValid(geom)"
    raise VectorError("VECTOR_UNKNOWN_OPERATION", f"{name!r} has no geometry expression")


OVERLAY_SQL = "ST_GeomFromText(:overlay, :srid)"


def requires_overlay(name: str) -> bool:
    return name in {
        "intersection",
        "difference",
        "symmetric_difference",
        "clip",
        "union",
        "distance",
        "count_within",
    }


def overlay_required(name: str) -> bool:
    return get_operation(name).parameters.get("overlay", "").startswith("GeoJSON") or (
        "overlay" in get_operation(name).parameters
        and not get_operation(name).parameters["overlay"].startswith("optional")
    )


__all__ = [
    "ARTIFACT_OPERATIONS",
    "GEOMETRY_FAMILIES",
    "OPERATIONS",
    "OperationSpec",
    "PREDICATES",
    "PREDICATE_SQL",
    "RESULT_OPERATIONS",
    "VectorError",
    "catalogue",
    "geometry_sql",
    "get_operation",
    "overlay_required",
    "requires_overlay",
    "validate_parameters",
]
