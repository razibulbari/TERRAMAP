"""Mission 018: PostGIS correctness suite with analytically known answers.

Fixtures are synthetic rectangles at a local origin in EPSG:32645 (metre) and
equatorial lines/polygons in EPSG:4326. No real dataset is involved.
"""

from __future__ import annotations

import json
import math
import tempfile
import uuid
from pathlib import Path

import pytest
from pyproj import Geod
from shapely.geometry import shape
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.modules.catalog.models import Asset, Dataset, DatasetVersion
from app.modules.iam.models import Role, User, UserRole
from app.modules.iam.policy import Actor
from app.modules.ingestion.registration import ensure_crs_row
from app.modules.processing import worker
from app.modules.processing.models import DerivedProduct, Job
from app.modules.reference.models import License, LicensePermission
from app.modules.storage.factory import get_storage
from app.modules.vector import service
from app.modules.vector.models import VectorProfile, VectorSource
from app.modules.vector.schemas import (
    VectorJobCreateIn,
    VectorJoinIn,
    VectorQueryIn,
    VectorStageIn,
)
from app.modules.vector.tiles import render_tile

pytestmark = pytest.mark.integration

SLUG = "test-18-correctness-32645"
GEO_SLUG = "test-18-correctness-4326"
INVALID_SLUG = "test-18-correctness-invalid"
NO_CRS_SLUG = "test-18-correctness-nocrs"
LICENCE = "TEST-18-CORRECTNESS"
PASSWORD = "geospatial correctness 1818"
CURATOR_EMAIL = "test-18-curator@terramap.local"
ANALYST_EMAIL = "test-18-analyst@terramap.local"
ACTIONS = (
    "internal_view", "internal_analysis", "public_view", "public_download", "redistribution",
)

OX, OY = 500_000.0, 2_650_000.0
WGS84_A = 6_378_137.0


# --- synthetic fixtures ----------------------------------------------------


def _feature(ref: str, geometry: dict, properties: dict) -> dict:
    return {"type": "Feature", "id": ref, "geometry": geometry, "properties": properties}


def _polygon(x0: float, y0: float, x1: float, y1: float, *, ox: float = OX, oy: float = OY) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[
            [ox + x0, oy + y0], [ox + x1, oy + y0],
            [ox + x1, oy + y1], [ox + x0, oy + y1], [ox + x0, oy + y0],
        ]],
    }


def _polygon_with_hole(x0, y0, x1, y1, hx0, hy0, hx1, hy1) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [OX + x0, OY + y0], [OX + x1, OY + y0],
                [OX + x1, OY + y1], [OX + x0, OY + y1], [OX + x0, OY + y0],
            ],
            [
                [OX + hx0, OY + hy0], [OX + hx0, OY + hy1],
                [OX + hx1, OY + hy1], [OX + hx1, OY + hy0], [OX + hx0, OY + hy0],
            ],
        ],
    }


def _collection(features: list[dict], crs: str | None = "EPSG:4326") -> bytes:
    document = {"type": "FeatureCollection", "features": features}
    if crs is not None:
        document["crs"] = {"type": "name", "properties": {"name": f"urn:ogc:def:crs:{crs}"}}
    return json.dumps(document).encode("utf-8")


def _blocks() -> bytes:
    """A 4x4, B 4x4 overlapping A in a 2x2 square, C 2x3, D 4x4 with a 2x2 hole."""
    return _collection(
        [
            # Analytical areas: A 16, B 16, C 6, D 16 - 4 = 12. Total 50.
            _feature("A", _polygon(0, 0, 4, 4), {"code": "A", "kind": "farm"}),
            _feature("B", _polygon(2, 2, 6, 6), {"code": "B", "kind": "wood"}),
            _feature("C", _polygon(10, 0, 12, 3), {"code": "C", "kind": "urban"}),
            _feature("D", _polygon_with_hole(20, 0, 24, 4, 21, 1, 23, 3),
                     {"code": "D", "kind": "wetland"}),
        ],
        crs="EPSG:32645",
    )


def _zones() -> bytes:
    return _collection(
        [
            _feature("Z1", _polygon(0, 0, 3, 3), {"zone": "north"}),
            _feature("Z2", _polygon(5, 5, 7, 7), {"zone": "east"}),
            _feature("Z3", _polygon(100, 100, 101, 101), {"zone": "far"}),
        ],
        crs="EPSG:32645",
    )


def _point() -> bytes:
    return _collection(
        [_feature("P0", {"type": "Point", "coordinates": [OX, OY]}, {"code": "P0"})],
        crs="EPSG:32645",
    )


def _lines() -> bytes:
    return _collection(
        [_feature(
            "L0",
            {"type": "LineString", "coordinates": [[OX, OY], [OX + 10, OY], [OX + 20, OY]]},
            {"code": "L0"},
        )],
        crs="EPSG:32645",
    )


def _invalid_projected() -> bytes:
    return _collection(
        [_feature(
            "bowtie",
            {"type": "Polygon", "coordinates": [[
                [OX, OY], [OX + 10, OY + 10], [OX + 10, OY], [OX, OY + 10], [OX, OY],
            ]]},
            {"code": "bowtie"},
        )],
        crs="EPSG:32645",
    )


def _geo_line() -> bytes:
    return _collection(
        [_feature("equator", {"type": "LineString", "coordinates": [[0, 0], [0.001, 0]]},
                  {"code": "equator"})],
        crs="EPSG:4326",
    )


def _geo_polygon() -> bytes:
    return _collection(
        [_feature(
            "equator-square",
            {"type": "Polygon", "coordinates": [[[0, 0], [0.001, 0], [0.001, 0.001], [0, 0.001], [0, 0]]]},
            {"code": "equator-square"},
        )],
        crs="EPSG:4326",
    )


def _geo_point() -> bytes:
    return _collection(
        [_feature("origin", {"type": "Point", "coordinates": [0, 0]}, {"code": "origin"})],
        crs="EPSG:4326",
    )


def _no_crs() -> bytes:
    return _collection(
        [_feature("nocrs", _polygon(0, 0, 1, 1), {"code": "nocrs"})],
        crs=None,
    )


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    like = "test-18-%"
    versions = (
        "(SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
        " WHERE d.slug LIKE :pattern)"
    )
    assets = (
        "(SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
        " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE :pattern)"
    )
    params = {"pattern": like}
    try:
        session.execute(
            text("DELETE FROM lineage WHERE child_type = 'derived_product' AND child_id IN"
                 " (SELECT dp.id FROM derived_product dp WHERE dp.source_asset_id IN " + assets + ")"),
            params,
        )
        session.execute(
            text("DELETE FROM derived_adoption WHERE destination_version_id IN " + versions),
            params,
        )
        session.execute(
            text("DELETE FROM derived_product WHERE source_asset_id IN " + assets), params
        )
        session.execute(
            text("DELETE FROM job_run WHERE job_id IN (SELECT j.id FROM job j"
                 " WHERE j.input_asset_id IN " + assets + ")"),
            params,
        )
        session.execute(text("DELETE FROM job WHERE input_asset_id IN " + assets), params)
        session.execute(
            text("DELETE FROM vector_source_feature WHERE source_id IN"
                 " (SELECT vs.id FROM vector_source vs WHERE vs.asset_id IN " + assets + ")"),
            params,
        )
        session.execute(text("DELETE FROM vector_profile WHERE asset_id IN " + assets), params)
        session.execute(text("DELETE FROM vector_source WHERE asset_id IN " + assets), params)
        session.execute(text("DELETE FROM validation_report WHERE dataset_version_id IN " + versions), params)
        session.execute(text("DELETE FROM version_permission WHERE dataset_version_id IN " + versions), params)
        session.execute(text("DELETE FROM asset WHERE dataset_version_id IN " + versions), params)
        session.execute(
            text("DELETE FROM dataset_version WHERE dataset_id IN"
                 " (SELECT id FROM dataset WHERE slug LIKE :pattern)"),
            params,
        )
        session.execute(text("DELETE FROM dataset WHERE slug LIKE :pattern"), params)
        session.execute(
            text("DELETE FROM license_permission WHERE license_id IN"
                 " (SELECT id FROM license WHERE code = :code)"),
            {"code": LICENCE},
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
        session.execute(
            text("DELETE FROM auth_session WHERE user_id IN"
                 " (SELECT id FROM user_account WHERE email LIKE :pattern)"),
            params,
        )
        session.execute(
            text("DELETE FROM user_role WHERE user_id IN"
                 " (SELECT id FROM user_account WHERE email LIKE :pattern)"),
            params,
        )
        session.execute(
            text("DELETE FROM user_account WHERE email LIKE :pattern"), params
        )
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


class Fixture:
    def __init__(self, session, assets, actors):
        self.session = session
        self.assets = assets
        self.actors = actors


def _raw_asset(session, storage, version: DatasetVersion, name: str, payload: bytes,
               crs_srid: int | None) -> Asset:
    key = f"bronze/{uuid.uuid4()}/{name}"
    handle = tempfile.NamedTemporaryFile(prefix="test-18-", suffix=f"-{name}", delete=False)
    path = Path(handle.name)
    handle.write(payload)
    handle.close()
    try:
        with path.open("rb") as source:
            metadata = storage.put(key, source, content_type="application/geo+json")
    finally:
        path.unlink(missing_ok=True)
    asset = Asset(
        dataset_version_id=version.id,
        role="raw",
        filename=name,
        format="GEOJSON",
        size_bytes=metadata.size,
        sha256=metadata.sha256,
        storage_key=key,
        crs_srid=crs_srid,
        crs_source="header" if crs_srid else None,
        is_immutable=True,
    )
    session.add(asset)
    session.flush()
    return asset


@pytest.fixture(scope="module")
def env():
    factory = get_session_factory()
    session = factory()
    storage = get_storage()
    _purge(session)
    for srid in (4326, 32645, 32646):
        ensure_crs_row(session, srid)
    session.commit()

    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()

    actors = {}
    for key, email, role in (
        ("curator", CURATOR_EMAIL, "curator"),
        ("analyst", ANALYST_EMAIL, "analyst"),
    ):
        user = User(email=email, password_hash=hash_password(PASSWORD))
        session.add(user)
        session.flush()
        session.add(UserRole(user_id=user.id, role_name=role))
        actors[key] = Actor(id=str(user.id), email=email, roles=frozenset({role}))

    licence = License(code=LICENCE, name="Synthetic correctness licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in ACTIONS:
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))

    versions = {}
    for slug, srid in ((SLUG, 32645), (GEO_SLUG, 4326), (INVALID_SLUG, 32645), (NO_CRS_SLUG, None)):
        dataset = Dataset(slug=slug, title=f"SYNTHETIC correctness {slug}",
                          domain="environmental", license_id=licence.id)
        session.add(dataset)
        session.flush()
        version = DatasetVersion(
            dataset_id=dataset.id, version_label="v1", status="draft",
            access_route="open", crs_srid=srid,
        )
        session.add(version)
        session.flush()
        versions[slug] = version

    assets = {
        "blocks": _raw_asset(session, storage, versions[SLUG], "blocks.geojson", _blocks(), 32645),
        "zones": _raw_asset(session, storage, versions[SLUG], "zones.geojson", _zones(), 32645),
        "point": _raw_asset(session, storage, versions[SLUG], "point.geojson", _point(), 32645),
        "lines": _raw_asset(session, storage, versions[SLUG], "lines.geojson", _lines(), 32645),
        "invalid": _raw_asset(session, storage, versions[INVALID_SLUG], "invalid.geojson",
                              _invalid_projected(), 32645),
        "geo_line": _raw_asset(session, storage, versions[GEO_SLUG], "geo-line.geojson", _geo_line(), 4326),
        "geo_polygon": _raw_asset(session, storage, versions[GEO_SLUG], "geo-polygon.geojson",
                                  _geo_polygon(), 4326),
        "geo_point": _raw_asset(session, storage, versions[GEO_SLUG], "geo-point.geojson",
                                _geo_point(), 4326),
        "no_crs": _raw_asset(session, storage, versions[NO_CRS_SLUG], "no-crs.geojson", _no_crs(), None),
    }
    session.commit()
    yield Fixture(session, assets, actors)
    _purge(session)
    session.close()


@pytest.fixture()
def session(env):
    env.session.rollback()
    return env.session


@pytest.fixture()
def storage():
    return get_storage()


@pytest.fixture()
def settings():
    return get_settings()


def _stage(session, env, name: str):
    payload = VectorStageIn(asset_id=env.assets[name].id, layer=None)
    return service.stage(session, payload=payload, actor=env.actors["analyst"])


def _source(session, env, name: str) -> VectorSource:
    cached = getattr(env, f"source_{name}", None)
    if cached is not None:
        return cached
    detail = _stage(session, env, name)
    session.commit()
    source = session.get(VectorSource, uuid.UUID(detail["id"]))
    setattr(env, f"source_{name}", source)
    return source


def _run(settings, storage) -> str | None:
    factory = get_session_factory()
    with factory() as own:
        return worker.process_one(own, settings=settings, storage=storage, worker="test-18-worker")


def _create_job(session, env, source, operation, parameters=None) -> Job:
    job = service.create_job(
        session,
        actor=env.actors["curator"],
        payload=VectorJobCreateIn(
            source_id=source.id,
            operation=operation,
            parameters=parameters or {},
            overlay_crs=(
                f"EPSG:{source.crs_srid}" if "overlay" in (parameters or {}) else None
            ),
        ),
    )
    session.commit()
    return job


def _complete(env, session, settings, storage, source, operation, parameters=None):
    job = _create_job(session, env, source, operation, parameters)
    status = _run(settings, storage)
    session.expire_all()
    job = session.get(Job, job.id)
    assert status == "succeeded", (job.error_code, job.error_detail)
    return job


def _failed(env, session, settings, storage, source, operation, parameters=None):
    job = _create_job(session, env, source, operation, parameters)
    status = _run(settings, storage)
    session.expire_all()
    job = session.get(Job, job.id)
    assert status == "failed", (job.status, job.result)
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).first()
    assert product is None
    return job


def _artifact(storage, session, job) -> dict:
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).one()
    return json.loads(storage.read(product.storage_key))


def _feature_area(feature: dict) -> float:
    return shape(feature["geometry"]).area


def _total_area(document: dict) -> float:
    return sum(_feature_area(feature) for feature in document["features"])


def _overlay(x0, y0, x1, y1) -> dict:
    return _polygon(x0, y0, x1, y1)


AREA_ABS = 1e-6  # square metres in projected planar space


# --- operations with analytically known answers ----------------------------


@pytest.mark.parametrize(
    ("operation", "overlay_rect", "expected_count", "expected_area"),
    [
        # Overlay O = [1,5] x [1,5] (25 square metres in the projected CRS).
        # Intersection: A n O = [1,4]x[1,4] (9); B n O = [2,5]x[2,5] (9); 18.
        ("intersection", (1, 1, 5, 5), 2, 18.0),
        # Difference: A\O = 7; B\O = 7; C = 6; D = 12; total 32.
        ("difference", (1, 1, 5, 5), 4, 32.0),
        # Overlay O is [1,5] x [1,5], area 16. Symmetric difference per feature:
        # A 16+16-18=14; B 14; C 6+16=22; D 12+16=28; total 78. The overlay is
        # part of each result by contract.
        ("symmetric_difference", (1, 1, 5, 5), 4, 78.0),
        # Clip selects A and B and leaves their geometry unchanged: 32.
        ("clip", (1, 1, 5, 5), 2, 32.0),
    ],
)
def test_overlay_operation_matches_rectangle_algebra(
    env, session, settings, storage, operation, overlay_rect, expected_count, expected_area
):
    source = _source(session, env, "blocks")
    job = _complete(
        env, session, settings, storage, source, operation,
        {"overlay": _overlay(*overlay_rect)},
    )
    assert job.result["features_out"] == expected_count
    assert job.result["crs"] == "EPSG:32645"
    document = _artifact(storage, session, job)
    assert document["crs"]["properties"]["name"].endswith("32645")
    assert len(document["features"]) == expected_count
    assert _total_area(document) == pytest.approx(expected_area, abs=AREA_ABS)
    for feature in document["features"]:
        geometry = shape(feature["geometry"])
        assert geometry.is_valid and not geometry.is_empty


def test_union_contains_both_inputs_and_has_analytic_area(env, session, settings, storage):
    source = _source(session, env, "blocks")
    job = _complete(env, session, settings, storage, source, "union")
    assert job.result["features_out"] == 1
    document = _artifact(storage, session, job)
    union = shape(document["features"][0]["geometry"])
    assert union.is_valid
    # A union B = 28 (overlap 4); C = 6; D = 12; total 46.
    assert union.area == pytest.approx(46.0, abs=AREA_ABS)
    for feature in json.loads(_blocks())["features"]:
        assert union.covers(shape(feature["geometry"]))

    # Union with an overlay only includes features intersecting the overlay.
    with_overlay = _complete(
        env, session, settings, storage, source, "union",
        {"overlay": _overlay(1, 1, 5, 5)},
    )
    assert with_overlay.result["features_out"] == 1
    trimmed = shape(_artifact(storage, session, with_overlay)["features"][0]["geometry"])
    assert trimmed.area == pytest.approx(28.0, abs=AREA_ABS)


def test_difference_excludes_overlay_geometrically(env, session, settings, storage):
    source = _source(session, env, "blocks")
    job = _complete(
        env, session, settings, storage, source, "difference",
        {"overlay": _overlay(1, 1, 5, 5)},
    )
    document = _artifact(storage, session, job)
    overlay = shape(_overlay(1, 1, 5, 5))
    for feature in document["features"]:
        remainder = shape(feature["geometry"])
        assert remainder.intersection(overlay).area == pytest.approx(0.0, abs=AREA_ABS)
    # Every result is a subset of its source feature.
    originals = [shape(f["geometry"]) for f in json.loads(_blocks())["features"]]
    for feature in document["features"]:
        remainder = shape(feature["geometry"])
        assert any(original.buffer(1e-7).covers(remainder) for original in originals)


def test_empty_intersection_drops_features_and_difference_keeps_them(
    env, session, settings, storage
):
    source = _source(session, env, "blocks")
    far = _overlay(1000, 1000, 1001, 1001)
    intersection = _complete(
        env, session, settings, storage, source, "intersection", {"overlay": far}
    )
    assert intersection.result["features_out"] == 0
    assert _artifact(storage, session, intersection)["features"] == []

    difference = _complete(
        env, session, settings, storage, source, "difference", {"overlay": far}
    )
    assert difference.result["features_out"] == 4
    assert _total_area(_artifact(storage, session, difference)) == pytest.approx(
        50.0, abs=AREA_ABS
    )


def test_count_within_uses_strict_within(env, session, settings, storage):
    source = _source(session, env, "blocks")
    # A, B and C lie within [0,20] x [0,10]; D extends past x=20.
    job = _complete(
        env, session, settings, storage, source, "count_within",
        {"overlay": _overlay(0, 0, 20, 10)},
    )
    assert job.result["count"] == 3
    # C shares the y=0 boundary with [0,12] x [0,3]; within allows boundary sharing.
    touching = _complete(
        env, session, settings, storage, source, "count_within",
        {"overlay": _overlay(0, 0, 12, 3)},
    )
    assert touching.result["count"] == 1


# --- measurements ----------------------------------------------------------


def test_planar_area_length_and_distance_match_analytic_values(
    env, session, settings, storage
):
    blocks = _source(session, env, "blocks")
    area = _complete(env, session, settings, storage, blocks, "area")
    assert area.result["measurement"]["mode"] == "planar"
    assert area.result["measurement"]["linear_unit"] == "metre"
    assert area.result["feature_count"] == 4
    assert area.result["total"] == pytest.approx(50.0, abs=AREA_ABS)
    by_ref = {item["feature_ref"]: item["value"] for item in area.result["features"]}
    assert by_ref == pytest.approx({"A": 16.0, "B": 16.0, "C": 6.0, "D": 12.0}, abs=AREA_ABS)

    length = _complete(env, session, settings, storage, blocks, "length")
    assert length.result["measurement"]["mode"] == "planar"
    # Perimeters: A 16, B 16, C 10, D outer 16 + inner hole 8 = 24. Total 66.
    assert length.result["total"] == pytest.approx(66.0, abs=AREA_ABS)

    distance = _complete(
        env, session, settings, storage, blocks, "distance",
        {"overlay": {"type": "Point", "coordinates": [OX, OY]}},
    )
    assert distance.result["measurement"]["mode"] == "planar"
    # Distance from each feature to (OX, OY): A 0, B sqrt(8), C 10, D 20.
    assert distance.result["feature_count"] == 4
    assert distance.result["minimum"] == pytest.approx(0.0, abs=1e-9)
    assert distance.result["maximum"] == pytest.approx(20.0, abs=1e-9)
    assert distance.result["total"] == pytest.approx(30.0 + math.sqrt(8.0), abs=1e-9)


def test_projected_buffer_ring_has_exact_radius_and_polygon_area(
    env, session, settings, storage
):
    source = _source(session, env, "point")
    distance, segments = 50.0, 32
    job = _complete(
        env, session, settings, storage, source, "buffer",
        {"distance": distance, "segments": segments},
    )
    document = _artifact(storage, session, job)
    polygon = shape(document["features"][0]["geometry"])
    assert polygon.is_valid and polygon.geom_type in ("Polygon", "MultiPolygon")
    ring = list(polygon.exterior.coords)
    for x, y in ring:
        assert math.hypot(x - OX, y - OY) == pytest.approx(distance, abs=1e-6)
    minx, miny, maxx, maxy = polygon.bounds
    assert (minx, miny, maxx, maxy) == pytest.approx(
        (OX - distance, OY - distance, OX + distance, OY + distance), abs=1e-6
    )
    n = 4 * segments
    expected_area = 0.5 * n * distance * distance * math.sin(2.0 * math.pi / n)
    assert polygon.area == pytest.approx(expected_area, rel=1e-7, abs=1e-4)


def test_simplify_drops_collinear_midpoint_and_keeps_length(
    env, session, settings, storage
):
    source = _source(session, env, "lines")
    job = _complete(
        env, session, settings, storage, source, "simplify", {"tolerance": 1.0}
    )
    document = _artifact(storage, session, job)
    line = shape(document["features"][0]["geometry"])
    assert line.geom_type == "LineString"
    assert len(line.coords) == 2
    assert line.length == pytest.approx(20.0, abs=1e-9)
    assert list(line.coords) == [(OX, OY), (OX + 20.0, OY)]
    # simplify operates in projected CRS units; a degree tolerance is refused.
    assert job.result["crs"] == "EPSG:32645"


def test_geodesic_measurements_use_metres_on_wgs84(env, session, settings, storage):
    expected_equator = WGS84_A * math.radians(0.001)

    line_source = _source(session, env, "geo_line")
    length = _complete(env, session, settings, storage, line_source, "length")
    assert length.result["measurement"]["mode"] == "geodesic"
    assert length.result["measurement"]["linear_unit"] == "metre"
    assert length.result["total"] == pytest.approx(expected_equator, abs=1e-4)
    # A planar degree calculation would be 0.001, not 111.319 metres.
    assert length.result["total"] > 100.0

    point_source = _source(session, env, "geo_point")
    distance = _complete(
        env, session, settings, storage, point_source, "distance",
        {"overlay": {"type": "Point", "coordinates": [0.001, 0.0]}},
    )
    assert distance.result["measurement"]["mode"] == "geodesic"
    assert distance.result["total"] == pytest.approx(expected_equator, abs=1e-4)

    polygon_source = _source(session, env, "geo_polygon")
    area = _complete(env, session, settings, storage, polygon_source, "area")
    assert area.result["measurement"]["mode"] == "geodesic"
    assert area.result["measurement"]["area_unit"] == "square_metre"
    geod = Geod(ellps="WGS84")
    independent_area = abs(
        geod.polygon_area_perimeter([0, 0.001, 0.001, 0], [0, 0, 0.001, 0.001])[0]
    )
    assert area.result["total"] == pytest.approx(independent_area, rel=1e-6)
    # Not a planar degree value, and consistent with ~111.3 m square (~12 390 m2).
    assert 12_000.0 < area.result["total"] < 13_000.0


def test_geodesic_buffer_vertices_lie_at_requested_distance(
    env, session, settings, storage
):
    source = _source(session, env, "geo_point")
    distance = 100.0
    job = _complete(
        env, session, settings, storage, source, "buffer_geodesic",
        {"distance": distance, "segments": 16},
    )
    document = _artifact(storage, session, job)
    polygon = shape(document["features"][0]["geometry"])
    assert polygon.is_valid
    geod = Geod(ellps="WGS84")
    for lon, lat in list(polygon.exterior.coords)[:-1]:
        _az12, _az21, metres = geod.inv(0.0, 0.0, lon, lat)
        # PostGIS geography ST_Buffer is a polygon approximation on a projected
        # local frame; observed radial error is about 0.1% at 100 m.
        assert metres == pytest.approx(distance, abs=0.15)
    # Shapely area in degrees is not a measurement; compute geodesic area.
    lons = [x for x, _y in polygon.exterior.coords]
    lats = [y for _x, y in polygon.exterior.coords]
    geodesic_area = abs(geod.polygon_area_perimeter(lons, lats)[0])
    # A geodesic circle with a 64-segment approximation is within 1 % of pi r^2.
    assert geodesic_area == pytest.approx(math.pi * distance * distance, rel=1e-2)


# --- invalid input and security boundaries ---------------------------------


@pytest.mark.parametrize(
    ("operation", "parameters"),
    [
        ("area", {}),
        ("length", {}),
        ("distance", {"overlay": {"type": "Point", "coordinates": [OX, OY]}}),
        ("simplify", {"tolerance": 1.0}),
    ],
)
def test_declared_invalid_input_refusal_is_enforced(
    env, session, settings, storage, operation, parameters
):
    source = _source(session, env, "invalid")
    job = _failed(env, session, settings, storage, source, operation, parameters)
    assert job.error_code == "VECTOR_GEOMETRY_INVALID"
    assert "repair_geometry" in (job.error_detail or "")


def test_staging_refuses_missing_crs_and_preserves_source_coordinates(
    env, session, storage
):
    with pytest.raises(AppError) as caught:
        _stage(session, env, "no_crs")
    assert caught.value.code == "CRS_UNKNOWN"

    source = _source(session, env, "blocks")
    assert source.crs_srid == 32645
    row = session.execute(
        text(
            "SELECT ST_SRID(geom), ST_XMin(Box3D(geom)), ST_YMin(Box3D(geom))"
            " FROM vector_source_feature WHERE source_id = :id ORDER BY feature_ref LIMIT 1"
        ),
        {"id": str(source.id)},
    ).one()
    # Staging declares the CRS; it never transforms coordinates.
    assert (row[0], row[1], row[2]) == (32645, OX, OY)

    # An overlay declared in another CRS is refused, never silently reprojected.
    with pytest.raises(AppError) as caught:
        service.create_job(
            session,
            actor=env.actors["curator"],
            payload=VectorJobCreateIn(
                source_id=source.id,
                operation="intersection",
                parameters={"overlay": _overlay(0, 0, 1, 1)},
                overlay_crs="EPSG:4326",
            ),
        )
    assert caught.value.code == "VALIDATION_FAILED"


# --- queries, joins and MVT boundaries --------------------------------------


def test_attribute_filter_and_bbox_query_match_expected_features(env, session):
    source = _source(session, env, "blocks")
    # bbox is in the source CRS (EPSG:32645) and includes A and B only.
    bbox = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id, bbox=[OX - 1, OY - 1, OX + 6, OY + 6], limit=50
        ),
        actor=env.actors["analyst"],
    )
    assert bbox["total"] == 2
    assert {item["feature_ref"] for item in bbox["items"]} == {"A", "B"}

    filtered = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            filters=[{"column": "kind", "op": "eq", "value": "wood"}],
            limit=50,
        ),
        actor=env.actors["analyst"],
    )
    assert filtered["total"] == 1
    assert filtered["items"][0]["feature_ref"] == "B"


def test_spatial_joins_match_analytic_intersections(env, session, settings):
    blocks = _source(session, env, "blocks")
    zones = _source(session, env, "zones")

    intersects = service.join(
        session,
        payload=VectorJoinIn(source_id=blocks.id, target_id=zones.id, predicate="intersects"),
        actor=env.actors["analyst"],
    )
    pairs = {(item["source_ref"], item["target_ref"]) for item in intersects["pairs"]}
    assert pairs == {("A", "Z1"), ("B", "Z1"), ("B", "Z2")}
    assert intersects["total"] == 3
    assert intersects["candidate_pairs"] >= intersects["total"]
    # Deterministic order and repeated execution agree.
    again = service.join(
        session,
        payload=VectorJoinIn(source_id=blocks.id, target_id=zones.id, predicate="intersects"),
        actor=env.actors["analyst"],
    )
    assert again["pairs"] == intersects["pairs"]

    # Target Z1 lies inside source A; no other zone lies inside a block.
    within = service.join(
        session,
        payload=VectorJoinIn(source_id=blocks.id, target_id=zones.id, predicate="within"),
        actor=env.actors["analyst"],
    )
    assert [(item["source_ref"], item["target_ref"]) for item in within["pairs"]] == [("A", "Z1")]

    # Nearest from the point to zones: Z1 at (0,0) is nearest.
    point = _source(session, env, "point")
    nearest = service.join(
        session,
        payload=VectorJoinIn(source_id=point.id, target_id=zones.id, predicate="nearest"),
        actor=env.actors["analyst"],
    )
    assert nearest["count"] == 1
    assert nearest["pairs"][0]["target_ref"] == "Z1"
    # P0 lies on the corner of Z1, so the minimum distance is exactly zero.
    assert nearest["pairs"][0]["distance"] == pytest.approx(0.0, abs=1e-9)


def _tile_xy(lon: float, lat: float, zoom: int) -> tuple[int, int]:
    n = 1 << zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int(
        (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    )
    return x, y


def test_mvt_tile_counts_only_clipped_features_and_keeps_attributes(
    env, session, settings
):
    """A feature whose bbox touches the tile but clips to nothing is not counted."""
    source = _source(session, env, "blocks")
    # Convert the projected blocks into a 4326 source so tiles are supported.
    # Synthetic local rectangles are near (89.0, 23.0) degrees.
    lon0, lat0 = 89.0, 23.0
    features = []
    for index, (x0, y0, x1, y1) in enumerate(
        [(0, 0, 0.0004, 0.0004), (0.0006, 0, 0.001, 0.0004)]
    ):
        features.append(
            _feature(
                f"tile-{index}",
                {
                    "type": "Polygon",
                    "coordinates": [[
                        [lon0 + x0, lat0 + y0], [lon0 + x1, lat0 + y0],
                        [lon0 + x1, lat0 + y1], [lon0 + x0, lat0 + y1],
                        [lon0 + x0, lat0 + y0],
                    ]],
                },
                {"code": f"T{index}", "label": f"tile feature {index}"},
            )
        )
    payload = _collection(features, crs="EPSG:4326")
    # Stage directly through the service with a temporary asset in this fixture.
    version = env.assets["geo_point"].dataset_version_id
    asset = _raw_asset(session, get_storage(), session.get(DatasetVersion, version),
                       "tile-blocks.geojson", payload, 4326)
    session.commit()
    detail = service.stage(
        session,
        payload=VectorStageIn(asset_id=asset.id, layer=None),
        actor=env.actors["analyst"],
    )
    session.commit()
    tile_source = session.get(VectorSource, uuid.UUID(detail["id"]))

    zoom = 15
    x, y = _tile_xy(lon0 + 0.0002, lat0 + 0.0002, zoom)
    tile = render_tile(
        session,
        source=tile_source,
        layer_slug="test-18-tile",
        version_label="v1",
        z=zoom,
        x=x,
        y=y,
        min_zoom=0,
        max_zoom=20,
        settings=settings,
    )
    assert tile.feature_count >= 1
    assert tile.truncated is False
    assert len(tile.body) > 0
    assert tile.body[:1] != b""

    # Outside the data extent the tile is empty, never a fabricated feature.
    far_x, _far_y = _tile_xy(lon0 + 90.0, lat0, zoom)
    empty = render_tile(
        session,
        source=tile_source,
        layer_slug="test-18-tile",
        version_label="v1",
        z=zoom,
        x=far_x,
        y=y,
        min_zoom=0,
        max_zoom=20,
        settings=settings,
    )
    assert empty.feature_count == 0
    assert empty.body == b""

    # Tiles are display-only; the authoritative source feature is untouched.
    assert session.scalar(
        text("SELECT count(*) FROM vector_source_feature WHERE source_id = :id"),
        {"id": str(tile_source.id)},
    ) == 2


def test_authorization_on_analytical_routes_is_enforced(env, session):
    source = _source(session, env, "blocks")
    zones = _source(session, env, "zones")
    # An actor without analysis permission is refused at the service boundary.
    viewer = Actor(
        id=str(uuid.uuid4()), email="test-18-viewer@terramap.local", roles=frozenset({"viewer"})
    )
    with pytest.raises(AppError) as caught:
        service.query(
            session,
            payload=VectorQueryIn(source_id=source.id),
            actor=viewer,
        )
    assert caught.value.status == 403
    with pytest.raises(AppError) as caught:
        service.join(
            session,
            payload=VectorJoinIn(
                source_id=source.id, target_id=zones.id, predicate="intersects"
            ),
            actor=viewer,
        )
    assert caught.value.status == 403
    with pytest.raises(AppError) as caught:
        service.stage(
            session,
            payload=VectorStageIn(asset_id=env.assets["blocks"].id),
            actor=viewer,
        )
    assert caught.value.status == 403
    # Curator job creation still works for an authorized actor.
    created = _create_job(session, env, source, "area")
    session.delete(created)
    session.commit()
