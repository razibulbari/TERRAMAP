"""CRS identification and transformation planning.

The rules under test come from ADR-007 and Mission 009: never assign a CRS
silently, and refuse a transformation that needs a grid the host does not have.
"""

from __future__ import annotations

import pytest

from app.core.errors import AppError
from app.modules.crs.service import (
    IDENTIFIED,
    IDENTITY,
    READY,
    REFUSED,
    UNKNOWN,
    compare_declarations,
    identify,
    plan_transformation,
    transform_coordinates,
)

pytestmark = pytest.mark.unit


def test_identify_accepts_epsg_string():
    info = identify("EPSG:32631")
    assert info.status != UNKNOWN
    assert info.srid == 32631
    assert info.code == "EPSG:32631"
    assert info.is_projected is True
    assert info.unit == "metre"


def test_identify_accepts_integer_and_urn_and_wkt():
    from pyproj import CRS

    assert identify(4326).srid == 4326
    assert identify("urn:ogc:def:crs:EPSG::32631").srid == 32631
    assert identify(CRS.from_epsg(3857).to_wkt()).srid == 3857


def test_missing_crs_is_unknown_and_never_wgs84():
    for declaration in (None, "", "   "):
        info = identify(declaration)
        assert info.status == UNKNOWN
        assert info.srid is None
        assert "no CRS" in (info.reason or "") or "empty" in (info.reason or "")


def test_invalid_declaration_is_unknown_not_an_exception():
    info = identify("EPSG:9999999")
    assert info.status == UNKNOWN
    assert info.reason


@pytest.mark.parametrize(
    "declaration",
    [
        "urn:ogc:def:crs:OGC:1.3:CRS84",
        "urn:ogc:def:crs:OGC::CRS84",
        "OGC:CRS84",
        "CRS84",
    ],
)
def test_explicit_ogc_crs84_maps_to_epsg4326_with_lon_lat_order(declaration):
    info = identify(declaration)
    assert info.status == IDENTIFIED
    assert info.srid == 4326
    assert info.code == "EPSG:4326"
    assert info.axis_order == "longitude,latitude"
    assert info.declared_as == declaration
    plan = plan_transformation(info)
    assert plan.status == IDENTITY
    assert plan.executable is True


def test_crs84_alias_is_not_a_default_for_missing_crs():
    assert identify(None).srid is None
    assert identify("").srid is None
    assert identify("WGS84").srid is None


def test_compare_declarations_reports_a_mismatch():
    findings = compare_declarations(identify("EPSG:32631"), identify("EPSG:4326"))
    codes = {item["code"] for item in findings}
    assert "CRS_MISMATCH" in codes
    assert all(item["severity"] == "blocking" for item in findings)


def test_compare_declarations_agrees():
    assert compare_declarations(identify("EPSG:4326"), identify("EPSG:4326")) == []


def test_plan_for_utm_is_ready_and_needs_no_grid():
    plan = plan_transformation(identify(32631))
    assert plan.status == READY
    assert plan.executable is True
    assert plan.target_srid == 4326
    assert plan.accuracy_m == 0.0
    assert plan.grids == ()
    assert plan.operation


def test_identity_plan_is_identity():
    plan = plan_transformation(identify(4326))
    assert plan.status == IDENTITY
    assert plan.executable is True


def test_plan_refuses_a_missing_grid_instead_of_using_a_ballpark():
    plan = plan_transformation(identify(27700))
    assert plan.status == REFUSED
    assert plan.reason_code == "CRS_GRID_UNAVAILABLE"
    names = {grid.name for grid in plan.grids}
    assert any("OSTN15" in name for name in names)
    assert all(grid.available is False for grid in plan.grids)
    assert plan.transformer is None


def test_plan_refuses_an_unknown_source():
    plan = plan_transformation(identify(None))
    assert plan.status == REFUSED
    assert plan.reason_code == "CRS_UNKNOWN"


def test_accuracy_gate_refuses_a_coarse_operation():
    plan = plan_transformation(identify(32631), max_accuracy_m=-1.0)
    assert plan.status == REFUSED
    assert "above the" in (plan.reason or "")


def test_transform_moves_a_coordinate_and_round_trips():
    to_wgs84 = plan_transformation(identify(32631))
    lon, lat = transform_coordinates(to_wgs84, 400_000.0, 5_000_000.0)
    assert 1.0 < lon < 3.0
    assert 44.0 < lat < 46.0

    to_utm = plan_transformation(identify(4326), target_srid=32631)
    x, y = transform_coordinates(to_utm, lon, lat)
    assert x == pytest.approx(400_000.0, abs=0.01)
    assert y == pytest.approx(5_000_000.0, abs=0.01)


def test_transform_raises_on_a_refused_plan():
    plan = plan_transformation(identify(27700))
    with pytest.raises(AppError) as caught:
        transform_coordinates(plan, 530_000.0, 180_000.0)
    assert caught.value.code == "CRS_GRID_UNAVAILABLE"
