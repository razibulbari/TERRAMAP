"""Mission 018: geospatial correctness baseline (no database).

Independent analytical checks: the expected values in this file come from
rectangle algebra, known WGS 84 control points, and the synthetic GeoTIFF
writer's deterministic pixel function. They never reuse engine calculations.

Tolerances are explicit constants below and are repeated in
`docs/quality/mission-018-report.md`.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import numpy as np
import pytest

from app.modules.crs.service import (
    REFUSED,
    UNKNOWN,
    identify,
    plan_transformation,
    transform_coordinates,
)
from app.modules.ingestion.pixels import PixelAccessError, open_raster, open_raster_bytes
from app.modules.ingestion.raster import inspect_geotiff, validate_raster
from app.modules.ingestion.raster_ops import band_statistics
from app.modules.ingestion.synthetic import (
    ORIGIN_X,
    ORIGIN_Y,
    SYNTHETIC_SRID,
    write_geotiff,
)
from app.modules.vector import demo
from app.modules.vector.measurement import measurement_plan
from app.modules.vector.operations import VectorError, get_operation, validate_parameters

pytestmark = pytest.mark.unit

# Explicit tolerance policy (documented in docs/quality/mission-018-report.md).
COORD_ABS_DEG = 1e-9
COORD_ABS_M = 1e-5
AREA_REL = 1e-9
AREA_ABS = 1e-9
DISTANCE_ABS_M = 1e-4
GEODESIC_REL = 1e-6
PIXEL_EXACT = 0  # integer samples compare exactly

WGS84_A = 6_378_137.0


# --- analytical rectangle helpers -----------------------------------------


def _rect_area(rect: tuple[float, float, float, float]) -> float:
    x0, y0, x1, y1 = rect
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def _intersection_rect(a, b):
    box = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return box if box[2] > box[0] and box[3] > box[1] else None


def _feature_rings(collection: dict) -> dict[str, tuple[float, float, float, float]]:
    rects = {}
    for feature in collection["features"]:
        ring = feature["geometry"]["coordinates"][0]
        xs = [point[0] for point in ring]
        ys = [point[1] for point in ring]
        rects[feature["id"]] = (min(xs), min(ys), max(xs), max(ys))
    return rects


def _parcel_operation_expected(kind: str, overlay: tuple[float, float, float, float]):
    """Expected feature count and total area for the demo parcels fixture."""
    parcels = _feature_rings(demo.parcels())
    total = 0.0
    count = 0
    for rect in parcels.values():
        overlap = _intersection_rect(rect, overlay)
        if kind == "intersection":
            area = _rect_area(overlap) if overlap else 0.0
        else:
            area = _rect_area(rect) - (_rect_area(overlap) if overlap else 0.0)
        if area > 0:
            count += 1
            total += area
    return count, total


def test_mission017_adoption_conflict_was_a_complementary_overlay_fixture():
    """Regression: the old overlays partitioned the parcel extent exactly.

    For every parcel, intersection with x >= 20.021 equals the parcel minus
    x <= 20.021 (up to a zero-area shared edge), so both outputs were equal
    mathematically. Different fingerprints for equal content would be wrong.
    """
    old_intersection = (20.021, 60.001, 20.039, 60.038)
    old_difference = (20.001, 60.001, 20.021, 60.039)
    parcels = _feature_rings(demo.parcels())

    same_area = 0.0
    for rect in parcels.values():
        left = _intersection_rect(rect, old_intersection)
        right = _intersection_rect(rect, old_difference)
        inter_area = _rect_area(left) if left else 0.0
        removed_area = _rect_area(right) if right else 0.0
        # Intersection(rect, inter) equals rect minus the difference overlay.
        assert inter_area == pytest.approx(_rect_area(rect) - removed_area, abs=AREA_ABS)
        same_area += inter_area
    assert same_area == pytest.approx(0.0005542, abs=AREA_ABS)


def test_mission018_demo_overlays_are_distinct_and_analytically_defined():
    operations = {key: params for key, _source, _op, params in demo.OPERATIONS}
    intersection = operations["intersection"]["overlay"]
    difference = operations["difference"]["overlay"]

    def bbox(geometry):
        coords = geometry["coordinates"][0]
        xs = [point[0] for point in coords]
        ys = [point[1] for point in coords]
        return (min(xs), min(ys), max(xs), max(ys))

    inter_count, inter_area = _parcel_operation_expected("intersection", bbox(intersection))
    diff_count, diff_area = _parcel_operation_expected("difference", bbox(difference))

    assert inter_count == 6
    assert inter_area == pytest.approx(0.00016268, abs=1e-12)
    assert diff_count == 20
    assert diff_area == pytest.approx(0.00070720, abs=1e-12)
    assert diff_count != inter_count and diff_area != inter_area


def test_fixtures_are_deterministic(tmp_path):
    first = demo.write_fixtures(tmp_path / "a")
    second = demo.write_fixtures(tmp_path / "b")
    hashes_a = {name: item["sha256"] for name, item in first["files"].items()}
    hashes_b = {name: item["sha256"] for name, item in second["files"].items()}
    assert hashes_a == hashes_b and hashes_a
    for name, item in first["files"].items():
        payload = (tmp_path / "a" / f"{name}.geojson").read_bytes()
        assert hashlib.sha256(payload).hexdigest() == item["sha256"]
        assert item["path"] == f"{name}.geojson"


# --- vector declarations and parameter contracts ---------------------------


def test_all_thirteen_operations_are_declared_with_semantics():
    names = (
        "buffer", "buffer_geodesic", "intersection", "difference",
        "symmetric_difference", "union", "clip", "simplify", "repair_geometry",
        "area", "length", "distance", "count_within",
    )
    for name in names:
        spec = get_operation(name)
        assert spec.name == name
        assert spec.invalid_input.strip()
        assert spec.crs.strip()
        assert spec.precision.strip()
        assert spec.units.strip()
        assert spec.version


def test_parameter_validation_rejects_bad_values():
    cases = [
        ("buffer", {"distance": 0}),
        ("buffer", {"distance": 10, "segments": 0}),
        ("buffer", {"distance": 10, "segments": 129}),
        ("buffer_geodesic", {"distance": -1}),
        ("intersection", {}),
        ("simplify", {}),
        ("simplify", {"tolerance": 0}),
        ("simplify", {"tolerance": 1, "preserve_topology": "yes"}),
        ("repair_geometry", {"family": "curve"}),
        ("count_within", {}),
        ("distance", {}),
    ]
    for name, parameters in cases:
        with pytest.raises(VectorError) as caught:
            validate_parameters(name, parameters)
        assert caught.value.code == "VECTOR_PARAMETER_INVALID", name


# --- CRS and measurement correctness --------------------------------------


def test_utm_control_point_on_the_central_meridian():
    """EPSG:32645 has central meridian 87 E; the equator maps to (500000, 0)."""
    for srid, longitude in ((32645, 87.0), (32646, 93.0)):
        plan = plan_transformation(identify(4326), target_srid=srid)
        assert plan.executable
        x, y = transform_coordinates(plan, longitude, 0.0)
        # always_xy: (lon, lat) must not be swapped for axis order(lat, lon).
        assert x == pytest.approx(500_000.0, abs=COORD_ABS_M)
        assert y == pytest.approx(0.0, abs=COORD_ABS_M)


def test_transform_round_trip_within_tolerance_and_bangladesh_zones():
    for srid in (32645, 32646):
        to_utm = plan_transformation(identify(4326), target_srid=srid)
        to_geo = plan_transformation(identify(srid), target_srid=4326)
        lon, lat = 89.25, 23.75  # synthetic control coordinate, not a boundary
        east, north = transform_coordinates(to_utm, lon, lat)
        back_lon, back_lat = transform_coordinates(to_geo, east, north)
        assert back_lon == pytest.approx(lon, abs=COORD_ABS_DEG)
        assert back_lat == pytest.approx(lat, abs=COORD_ABS_DEG)
        # The two zones differ; a silent zone assumption would show up here.
        other = plan_transformation(
            identify(4326), target_srid=32646 if srid == 32645 else 32645
        )
        other_east, _other_north = transform_coordinates(other, lon, lat)
        assert abs(other_east - east) > 1000.0


def test_crs_kinds_and_units_are_not_silently_assumed():
    geographic = measurement_plan(4326)
    assert geographic.mode == "geodesic"
    assert geographic.linear_unit == "metre"
    assert geographic.area_unit == "square_metre"

    projected = measurement_plan(32645)
    assert projected.mode == "planar"
    assert projected.linear_unit == "metre"

    # A projected CRS in US survey feet must not be reported as metres.
    feet = measurement_plan(2263)
    assert feet.mode == "planar"
    assert "metre" != feet.linear_unit.lower()
    assert "foot" in feet.linear_unit.lower()
    assert "foot" in feet.area_unit.lower()


def test_missing_crs_and_unusable_measurement_modes_fail_safely():
    assert identify(None).status == UNKNOWN
    with pytest.raises(VectorError) as caught:
        measurement_plan(0)
    assert caught.value.code == "VECTOR_CRS_UNKNOWN"

    # EPSG:4269 is geographic but not EPSG:4326: geography mode is refused.
    with pytest.raises(VectorError) as caught:
        measurement_plan(4269)
    assert caught.value.code == "VECTOR_MEASUREMENT_MODE_UNSUPPORTED"

    # Buffer and simplify need a projected linear unit.
    with pytest.raises(VectorError) as caught:
        measurement_plan(4326, require_projected=True)
    assert caught.value.code == "VECTOR_MEASUREMENT_MODE_UNSUPPORTED"


def test_missing_transformation_grid_is_refused_not_ballparked():
    plan = plan_transformation(identify(27700))
    assert plan.status == REFUSED
    assert plan.reason_code == "CRS_GRID_UNAVAILABLE"
    assert plan.executable is False


def test_datum_declaration_and_transformation_remain_distinct():
    # The CRS planner is the only transformation path; the vector module never
    # calls ST_Transform for overlays, joins or measurements. Source inspection
    # proves it; tiles.py is the documented display-only Web Mercator exception.
    backend = Path(__file__).resolve().parents[2] / "app" / "modules" / "vector"
    for path in backend.glob("*.py"):
        text_value = path.read_text(encoding="utf-8")
        assert "ST_Transform(" not in text_value or path.name == "tiles.py"
    tiles = (backend / "tiles.py").read_text(encoding="utf-8")
    assert "TILE_CRS_SRID = 3857" in tiles


# --- raster metadata, pixels, NoData and windows ---------------------------


def _pattern(width: int, height: int, seed: int = 0) -> np.ndarray:
    return np.array(
        [[((x + y + seed) * 3) % 251 for x in range(width)] for y in range(height)],
        dtype=np.uint8,
    )


def test_synthetic_geotiff_metadata_is_exact(tmp_path):
    path = write_geotiff(tmp_path / "synthetic-correctness.tif")
    payload = path.read_bytes()
    info = inspect_geotiff(payload)
    assert (info.width, info.height, info.band_count) == (32, 32, 1)
    assert info.dtype == "uint8"
    assert info.nodata == "255"
    assert info.crs_srid == SYNTHETIC_SRID
    assert info.model_type == 1
    assert info.pixel_size == (10.0, 10.0)
    assert info.origin == (ORIGIN_X, ORIGIN_Y)
    assert info.tiled is True and info.block_shape == (32, 32)
    assert info.overview_count == 1
    assert info.compression == "DEFLATE_ADOBE"
    assert info.georeferenced is True
    assert info.header_before_data is True
    result = validate_raster(info)
    assert result.checks.blocking_failures == []

    # Pixel-to-world for the upper-left corner of pixel (column, row) with
    # north-up PixelIsArea convention: x = origin_x + col * pixel_width,
    # y = origin_y - row * pixel_height. Validate the metadata supports it.
    col, row = 7, 5
    world_x = info.origin[0] + col * info.pixel_size[0]
    world_y = info.origin[1] - row * info.pixel_size[1]
    assert world_x == ORIGIN_X + 70.0
    assert world_y == ORIGIN_Y - 50.0
    assert info.geokeys[1025] == 1  # raster type PixelIsArea


def test_synthetic_pixels_and_windows_are_exact(tmp_path):
    path = write_geotiff(tmp_path / "synthetic-pixels.tif")
    original = path.read_bytes()
    expected = _pattern(32, 32)
    reader = open_raster(path)
    try:
        assert (reader.width, reader.height, reader.bands) == (32, 32, 1)
        assert reader.nodata == 255.0
        full = reader.read_level(0)
        assert full.data.shape == (32, 32, 1)
        assert np.array_equal(full.data[..., 0], expected)  # exact integer equality
        block = reader.read_window(2, 1, 5, 3)
        assert np.array_equal(block.data[..., 0], expected[1:4, 2:7])
        assert block.clipped is False
        corner = reader.read_window(30, 30, 10, 10)
        assert corner.clipped is True
        assert np.array_equal(corner.data[..., 0], expected[30:32, 30:32])
        assert reader.window_bounds(30, 30, 10, 10) == (30, 30, 2, 2, True)
        overview = reader.read_level(1)
        assert overview.data.shape == (16, 16, 1)
        assert np.array_equal(overview.data[..., 0], _pattern(16, 16, seed=7))
        with pytest.raises(PixelAccessError):
            reader.read_window(-1, 0, 1, 1)
        with pytest.raises(PixelAccessError):
            reader.read_window(32, 0, 1, 1)
    finally:
        reader.source.close()
    from_bytes = open_raster_bytes(original)
    try:
        assert np.array_equal(from_bytes.read_level(0).data[..., 0], expected)
    finally:
        from_bytes.source.close()
    # Reading never mutates the source file.
    assert path.read_bytes() == original


def test_nodata_and_nan_are_never_measurements(tmp_path):
    tifffile = pytest.importorskip("tifffile")
    geokeys = (
        1, 1, 0, 4,
        1024, 0, 1, 1,
        1025, 0, 1, 1,
        3072, 0, 1, 32645,
        3076, 0, 1, 9001,
    )
    array = np.array(
        [[1.0, float("nan"), 255.0], [4.0, 5.0, 255.0]], dtype=np.float32
    )
    path = tmp_path / "synthetic-nodata.tif"
    tifffile.imwrite(
        path,
        array,
        extratags=[
            (33550, "d", 3, (10.0, 10.0, 0.0), False),
            (33922, "d", 6, (0.0, 0.0, 0.0, 500000.0, 2650000.0, 0.0), False),
            (34735, "H", len(geokeys), geokeys, False),
            (42113, "s", 3, "255", False),
        ],
    )
    info = inspect_geotiff(path.read_bytes())
    assert info.crs_srid == 32645
    assert info.nodata == "255"
    reader = open_raster(path)
    try:
        block = reader.read_window(0, 0, 3, 2)
        assert np.array_equal(block.data[..., 0], array, equal_nan=True)
        values = block.data[..., 0]
    finally:
        reader.source.close()
    stats = band_statistics(values, nodata=255.0, backend="numpy")
    assert stats.valid_count == 3
    assert stats.nodata_count == 3  # two 255 samples plus one NaN
    assert stats.minimum == 1.0
    assert stats.maximum == 5.0
    assert stats.mean == pytest.approx(10.0 / 3.0, abs=1e-12)
    # Keeping NoData as a value must still never keep NaN as a measurement.
    kept = band_statistics(values, nodata=255.0, ignore_nodata=False, backend="numpy")
    assert kept.valid_count == 5
    assert kept.nodata_count == 1
    assert kept.maximum == 255.0
    assert not math.isnan(kept.mean)
    # The Rust kernel, when built, must agree with the NumPy reference.
    from app.modules.ingestion.accelerator import is_available

    if is_available():
        rust = band_statistics(values, nodata=255.0, backend="rust")
        assert rust.valid_count == stats.valid_count
        assert rust.nodata_count == stats.nodata_count
        assert rust.minimum == stats.minimum
        assert rust.maximum == stats.maximum
        assert rust.mean == pytest.approx(stats.mean, abs=1e-12)


# --- numerical equivalence categories --------------------------------------


def test_equivalence_categories_are_distinct():
    """The same square with a rotated start vertex is not byte-equal."""
    import json

    from shapely.geometry import shape

    first = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
    second = {"type": "Polygon", "coordinates": [[[1, 0], [1, 1], [0, 1], [0, 0], [1, 0]]]}
    bytes_a = json.dumps(first, sort_keys=True).encode()
    bytes_b = json.dumps(second, sort_keys=True).encode()
    assert bytes_a != bytes_b  # byte inequality
    assert first["coordinates"][0] != second["coordinates"][0]  # coordinate list differs
    geom_a, geom_b = shape(first), shape(second)
    assert geom_a.equals(geom_b)  # topological equality
    assert geom_a.area == geom_b.area  # measurement equivalence
    assert abs(geom_a.area - 1.0) <= AREA_ABS

    # A 1e-12 coordinate nudge is coordinate-unequal but measurement-equivalent
    # within AREA_REL for a unit square.
    nudged = shape(
        {"type": "Polygon", "coordinates": [[[0, 0], [1.0 + 1e-12, 0], [1, 1], [0, 1], [0, 0]]]}
    )
    assert abs(nudged.area - geom_a.area) <= AREA_REL


def test_equatorial_geodesic_control_value():
    # On the equator the WGS 84 geodesic between (0, 0) and (0, 0.001) is the
    # semi-major radius times the longitude difference in radians.
    expected = WGS84_A * math.radians(0.001)
    assert expected == pytest.approx(111.319490793, abs=1e-6)
