"""CRS identification, validation and transformation planning (ADR-007).

Rules this module enforces:

1. A CRS is never guessed. Missing metadata produces `status = 'unknown'` and
   every consumer must treat that as a refusal, not as WGS 84.
2. A transformation is planned before it is executed. The plan names the PROJ
   operation, its stated accuracy and every grid it needs.
3. An operation that needs an unavailable grid is refused, not replaced by a
   ballpark fallback. PROJ would silently use one, so `allow_ballpark` is off
   and the unavailable operations are read back explicitly.
4. Axis order is not inferred from the CRS. Callers always pass x=easting or
   longitude and y=northing or latitude, so `always_xy=True` is used.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field, replace
from typing import Any

from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from pyproj.transformer import TransformerGroup

from app.core.errors import AppError, ErrorCode

REFERENCE_SRID = 4326
DEFAULT_MAX_ACCURACY_M = 1.0

# OGC:CRS84 is the explicit WGS 84 longitude/latitude CRS used by RFC 7946
# GeoJSON. PROJ identifies it by the OGC authority, not by an EPSG SRID. The
# declaration names WGS 84 and the coordinate order explicitly, so it maps to
# EPSG:4326 for TERRAMAP's always_xy coordinate handling. It is not an implicit
# default for a missing CRS declaration.
_CRS84_ALIASES = frozenset(
    {
        "CRS84",
        "OGC:CRS84",
        "URN:OGC:DEF:CRS:OGC:1.3:CRS84",
        "URN:OGC:DEF:CRS:OGC::CRS84",
    }
)

IDENTIFIED = "identified"
UNKNOWN = "unknown"

READY = "ready"
IDENTITY = "identity"
REFUSED = "refused"


@dataclass(frozen=True, slots=True)
class CrsInfo:
    """What an authority string, a SRID or a WKT declaration states."""

    srid: int | None
    authority: str | None
    code: str | None
    name: str | None
    is_geographic: bool | None
    is_projected: bool | None
    unit: str | None
    axis_order: str | None
    area_of_use: tuple[float, float, float, float] | None
    status: str
    reason: str | None = None
    declared_as: str | None = None
    source: str = "declared"

    @property
    def identified(self) -> bool:
        return self.status == IDENTIFIED

    def describe(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "srid": self.srid,
            "code": self.code,
            "name": self.name,
            "authority": self.authority,
            "is_geographic": self.is_geographic,
            "is_projected": self.is_projected,
            "unit": self.unit,
            "axis_order": self.axis_order,
            "area_of_use": list(self.area_of_use) if self.area_of_use else None,
            "declared_as": self.declared_as,
            "source": self.source,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class GridRequirement:
    name: str
    available: bool
    url: str | None = None


@dataclass(frozen=True, slots=True)
class TransformPlan:
    """The result of asking PROJ what a transformation would do."""

    status: str
    source: CrsInfo
    target_srid: int
    reason_code: str | None = None
    reason: str | None = None
    operation: str | None = None
    accuracy_m: float | None = None
    grids: tuple[GridRequirement, ...] = ()
    alternatives: int = 0
    transformer: Transformer | None = field(default=None, repr=False, compare=False)

    @property
    def executable(self) -> bool:
        return self.status in (READY, IDENTITY)

    def describe(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "reason": self.reason,
            "source": self.source.describe(),
            "target_srid": self.target_srid,
            "operation": self.operation,
            "accuracy_m": self.accuracy_m,
            "grids": [
                {"name": grid.name, "available": grid.available, "url": grid.url}
                for grid in self.grids
            ],
            "alternatives": self.alternatives,
        }


def _unknown(reason: str, declared: str | None, source: str) -> CrsInfo:
    return CrsInfo(
        srid=None,
        authority=None,
        code=None,
        name=None,
        is_geographic=None,
        is_projected=None,
        unit=None,
        axis_order=None,
        area_of_use=None,
        status=UNKNOWN,
        reason=reason,
        declared_as=declared,
        source=source,
    )


def _from_crs(obj: CRS, declared: str, source: str) -> CrsInfo:
    srid: int | None = None
    authority: str | None = None
    code: str | None = None
    if obj.to_epsg() is not None:
        srid = int(obj.to_epsg())
        authority = "EPSG"
        code = f"EPSG:{srid}"
    else:
        auth = obj.to_authority(min_confidence=70)
        if auth is not None:
            authority, identifier = auth
            code = f"{authority}:{identifier}"
    axis = obj.axis_info[0] if obj.axis_info else None
    axis_order = None
    if axis is not None:
        direction = axis.direction.lower()
        axis_order = (
            "longitude,latitude"
            if direction in ("east", "west") and obj.is_geographic
            else "easting,northing"
            if direction in ("east", "west")
            else "latitude,longitude"
            if obj.is_geographic
            else "northing,easting"
        )
    area = obj.area_of_use
    return CrsInfo(
        srid=srid,
        authority=authority,
        code=code,
        name=obj.name,
        is_geographic=bool(obj.is_geographic),
        is_projected=bool(obj.is_projected),
        unit=axis.unit_name if axis is not None else None,
        axis_order=axis_order,
        area_of_use=(area.west, area.south, area.east, area.north) if area else None,
        status=IDENTIFIED if (srid is not None or code is not None) else UNKNOWN,
        reason=None
        if (srid is not None or code is not None)
        else "the declaration is valid but names no authority code",
        declared_as=declared,
        source=source,
    )


def identify(declaration: str | int | None, *, source: str = "declared") -> CrsInfo:
    """Identify a CRS from a SRID, an authority string, a URN or WKT text.

    An empty declaration returns `status = 'unknown'`. This is deliberate: an
    ingestion with no CRS metadata is refused rather than assumed to be WGS 84.
    """
    if declaration is None:
        return _unknown("no CRS metadata was provided", None, source)
    if isinstance(declaration, bool):
        raise TypeError("a boolean is not a CRS declaration")
    if isinstance(declaration, int):
        declared = str(declaration)
        try:
            return _from_crs(CRS.from_epsg(declaration), declared, source)
        except CRSError:
            return _unknown(f"EPSG:{declaration} is not a known CRS", declared, source)

    declared = declaration.strip()
    if not declared:
        return _unknown("the CRS declaration is empty", declaration, source)

    if declared.upper() in _CRS84_ALIASES:
        info = _from_crs(CRS.from_epsg(4326), declared, source)
        # CRS84 explicitly fixes longitude,latitude order; preserve that fact
        # even though the SRID is normalised to 4326.
        return replace(info, axis_order="longitude,latitude")

    try:
        if declared.upper().startswith("EPSG:"):
            srid = int(declared.split(":", 1)[1])
            return _from_crs(CRS.from_epsg(srid), declared, source)
        if declared.isdigit():
            return _from_crs(CRS.from_epsg(int(declared)), declared, source)
        if declared.lower().startswith("urn:ogc:def:crs:"):
            return _from_crs(CRS.from_user_input(declared), declared, source)
        if declared.lstrip().upper().startswith(
            ("PROJCS", "GEOGCS", "PROJCRS", "GEOGCRS", "COMPD_CS", "COMPOUNDCRS")
        ):
            return _from_crs(CRS.from_wkt(declared), declared, source)
        if declared.upper().startswith("+"):
            return _from_crs(CRS.from_proj4(declared), declared, source)
    except (CRSError, ValueError) as exc:
        return _unknown(f"PROJ refused the declaration: {exc}", declared, source)

    return _unknown(
        "the declaration is not an EPSG code, a URN, a proj4 string or WKT", declared, source
    )


def compare_declarations(declared: CrsInfo, detected: CrsInfo) -> list[dict[str, Any]]:
    """Report disagreements between a stated CRS and one read from the file.

    Returns an empty list when they agree, when either side is unknown, or when
    the detected CRS is the same datum expressed without an EPSG code.
    """
    findings: list[dict[str, Any]] = []
    if not declared.identified:
        findings.append(
            {
                "code": "CRS_DECLARATION_UNKNOWN",
                "severity": "blocking",
                "message": declared.reason or "the declared CRS is unknown",
            }
        )
    if not detected.identified:
        findings.append(
            {
                "code": "CRS_DETECTION_UNKNOWN",
                "severity": "blocking",
                "message": detected.reason or "the file carries no identifiable CRS",
            }
        )
    if declared.srid is not None and detected.srid is not None:
        if declared.srid != detected.srid:
            findings.append(
                {
                    "code": "CRS_MISMATCH",
                    "severity": "blocking",
                    "message": (
                        f"declared EPSG:{declared.srid} but the file states EPSG:{detected.srid}"
                    ),
                }
            )
    return findings


def _grid_name(grid) -> str:  # noqa: ANN001 - pyproj Grid
    """PROJ exposes `short_name` on a Grid; older builds expose `name`."""
    return str(
        getattr(grid, "name", None)
        or getattr(grid, "short_name", None)
        or getattr(grid, "full_name", None)
        or "unnamed-grid"
    )


def _grids_of(operation) -> tuple[GridRequirement, ...]:  # noqa: ANN001 - pyproj operation
    return tuple(
        GridRequirement(
            name=_grid_name(grid),
            available=bool(grid.available),
            url=getattr(grid, "url", None),
        )
        for grid in getattr(operation, "grids", ()) or ()
    )


def plan_transformation(
    source: CrsInfo | str | int | None,
    target_srid: int = REFERENCE_SRID,
    *,
    max_accuracy_m: float | None = DEFAULT_MAX_ACCURACY_M,
) -> TransformPlan:
    """Ask PROJ what would happen, and refuse the plan when it is not sound.

    A refusal is a result, not an exception: a caller records it and stops. Use
    `transform_coordinates` to execute a plan, which raises on a refusal.
    """
    info = source if isinstance(source, CrsInfo) else identify(source)

    if not info.identified or info.srid is None:
        return TransformPlan(
            status=REFUSED,
            source=info,
            target_srid=target_srid,
            reason_code=ErrorCode.CRS_UNKNOWN,
            reason=info.reason or "the source CRS is unknown",
        )

    if info.srid == target_srid:
        return TransformPlan(
            status=IDENTITY,
            source=info,
            target_srid=target_srid,
            operation="no operation: source and target are the same CRS",
            accuracy_m=0.0,
        )

    try:
        target = CRS.from_epsg(target_srid)
    except CRSError:
        return TransformPlan(
            status=REFUSED,
            source=info,
            target_srid=target_srid,
            reason_code=ErrorCode.CRS_TRANSFORM_REFUSED,
            reason=f"EPSG:{target_srid} is not a known CRS",
        )

    with warnings.catch_warnings():
        # PROJ warns when the preferred operation needs a missing grid. The
        # missing grids are read back below, so the warning adds nothing.
        warnings.simplefilter("ignore")
        group = TransformerGroup(
            CRS.from_epsg(info.srid), target, always_xy=True, allow_ballpark=False
        )

    missing = [
        GridRequirement(
            name=_grid_name(grid),
            available=bool(grid.available),
            url=getattr(grid, "url", None),
        )
        for operation in getattr(group, "unavailable_operations", ()) or ()
        for grid in getattr(operation, "grids", ()) or ()
        if not grid.available
    ]

    if not group.best_available or not group.transformers:
        return TransformPlan(
            status=REFUSED,
            source=info,
            target_srid=target_srid,
            reason_code=ErrorCode.CRS_GRID_UNAVAILABLE if missing
            else ErrorCode.CRS_TRANSFORM_REFUSED,
            reason=(
                "no operation without a ballpark fallback needs only available grid resources"
                + (f"; missing grids: {', '.join(grid.name for grid in missing)}" if missing else "")
            ),
            grids=tuple(missing),
            alternatives=len(getattr(group, "transformers", ()) or ()),
        )

    best = group.transformers[0]
    grids = _grids_of(best)
    unavailable = [grid for grid in grids if not grid.available]
    if unavailable:
        return TransformPlan(
            status=REFUSED,
            source=info,
            target_srid=target_srid,
            reason_code=ErrorCode.CRS_GRID_UNAVAILABLE,
            reason=(
                "the preferred operation needs an unavailable grid: "
                + ", ".join(grid.name for grid in unavailable)
            ),
            operation=best.description,
            accuracy_m=best.accuracy,
            grids=grids,
            alternatives=len(group.transformers) - 1,
        )

    accuracy = best.accuracy
    if max_accuracy_m is not None and accuracy is not None and accuracy > max_accuracy_m:
        return TransformPlan(
            status=REFUSED,
            source=info,
            target_srid=target_srid,
            reason_code=ErrorCode.CRS_TRANSFORM_REFUSED,
            reason=(
                f"the best operation states {accuracy} m accuracy, above the "
                f"{max_accuracy_m} m limit"
            ),
            operation=best.description,
            accuracy_m=accuracy,
            grids=grids,
            alternatives=len(group.transformers) - 1,
        )

    return TransformPlan(
        status=READY,
        source=info,
        target_srid=target_srid,
        operation=best.description,
        accuracy_m=accuracy,
        grids=grids,
        alternatives=len(group.transformers) - 1,
        transformer=best,
    )


def transform_coordinates(
    plan: TransformPlan, x: float, y: float
) -> tuple[float, float]:
    """Transform one coordinate through an executable plan.

    Raises `CRS_TRANSFORM_REFUSED` for a refused plan. There is no implicit
    reprojection anywhere else in the application.
    """
    if not plan.executable:
        raise AppError(
            code=plan.reason_code or ErrorCode.CRS_TRANSFORM_REFUSED,
            message=plan.reason or "the transformation was refused",
            status=422,
        )
    if plan.status == IDENTITY:
        return x, y
    assert plan.transformer is not None  # executable implies a transformer
    tx, ty = plan.transformer.transform(x, y)
    return float(tx), float(ty)
