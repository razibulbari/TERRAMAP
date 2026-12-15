"""CRS and measurement integrity for vector operations (Workstream F).

The rules:

1. A missing or unidentified CRS is a refusal, never WGS 84.
2. A measurement states its mode and unit. Planar and geodesic results are never
   mixed silently.
3. A planar measurement is reported in the linear unit of the projected CRS.
4. A geodesic measurement is allowed only for EPSG:4326, the one geographic CRS
   that PostGIS geography interprets as longitude/latitude. Another geographic
   CRS is refused rather than transformed without a plan.
5. No internal buffer, simplify or area call accepts degrees as metres.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.modules.crs.service import CrsInfo, identify
from app.modules.vector.operations import VectorError

PLANAR = "planar"
GEODESIC = "geodesic"

GEODESIC_SRID = 4326
METRE = "metre"
SQUARE_METRE = "square_metre"

# A geographic CRS whose unit is not degree-metre compatible cannot be used for
# a geodesic measurement.
_DEGREE_UNITS = ("degree", "degrees", "degree minute second", "degree minute second hemisphere")


@dataclass(frozen=True, slots=True)
class MeasurementPlan:
    srid: int
    mode: str
    linear_unit: str
    area_unit: str
    crs: CrsInfo
    note: str

    def describe(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "linear_unit": self.linear_unit,
            "area_unit": self.area_unit,
            "crs": f"EPSG:{self.srid}",
            "crs_name": self.crs.name,
            "note": self.note,
        }


def measurement_plan(srid: int, *, require_projected: bool = False) -> MeasurementPlan:
    """Decide how a measurement or buffer may run. Refuse rather than guess."""
    if srid is None or srid <= 0:
        raise VectorError(
            "VECTOR_CRS_UNKNOWN",
            "the source has no CRS; measurements never assume one",
            {"srid": srid},
        )
    crs = identify(int(srid))
    if not crs.identified:
        raise VectorError(
            "VECTOR_CRS_UNKNOWN",
            f"EPSG:{srid} could not be identified: {crs.reason}",
            {"srid": srid},
        )

    if crs.is_projected:
        unit = (crs.unit or "").lower()
        if not unit or unit in _DEGREE_UNITS:
            raise VectorError(
                "VECTOR_MEASUREMENT_UNIT_UNKNOWN",
                "the projected CRS does not state a linear unit; measurements would be ambiguous",
                {"srid": srid, "unit": crs.unit},
            )
        return MeasurementPlan(
            srid=int(srid),
            mode=PLANAR,
            linear_unit=crs.unit or "unknown",
            area_unit=f"square {crs.unit}",
            crs=crs,
            note=(
                "planar measurement in the projected CRS; the result carries the CRS "
                "and the linear unit, and is not a geodesic value"
            ),
        )

    if require_projected:
        raise VectorError(
            "VECTOR_MEASUREMENT_MODE_UNSUPPORTED",
            (
                "this operation needs a projected CRS with a linear unit; "
                f"EPSG:{srid} is geographic. Reprojection is an explicit separate step"
            ),
            {"srid": srid},
        )

    if int(srid) != GEODESIC_SRID:
        raise VectorError(
            "VECTOR_MEASUREMENT_MODE_UNSUPPORTED",
            (
                f"EPSG:{srid} is geographic but not EPSG:4326, so PostGIS geography "
                "cannot be used without an explicit transformation first"
            ),
            {"srid": srid},
        )

    return MeasurementPlan(
        srid=int(srid),
        mode=GEODESIC,
        linear_unit=METRE,
        area_unit=SQUARE_METRE,
        crs=crs,
        note=(
            "geodesic measurement on the WGS 84 ellipsoid through PostGIS geography; "
            "distances and lengths are metres, areas are square metres"
        ),
    )


def geometry_column_sql(plan: MeasurementPlan, expression: str = "geom") -> str:
    """Return the expression to measure, matching the plan's mode."""
    if plan.mode == GEODESIC:
        return f"({expression})::geography"
    return expression


def measurement_sql(name: str, plan: MeasurementPlan) -> str:
    """Aggregate/row expression for area, length or distance, without values."""
    expression = geometry_column_sql(plan)
    if name == "area":
        return f"ST_Area({expression})"
    if name == "length":
        # ST_Length returns zero for polygons; the declared contract says a
        # polygon measures its perimeter (Mission 018 found the zero result).
        return (
            "CASE WHEN GeometryType(geom) IN ('POLYGON', 'MULTIPOLYGON') "
            f"THEN ST_Perimeter({expression}) ELSE ST_Length({expression}) END"
        )
    raise VectorError("VECTOR_UNKNOWN_OPERATION", f"{name!r} is not a measurement")


__all__ = [
    "GEODESIC",
    "GEODESIC_SRID",
    "METRE",
    "PLANAR",
    "SQUARE_METRE",
    "MeasurementPlan",
    "geometry_column_sql",
    "measurement_plan",
    "measurement_sql",
]
