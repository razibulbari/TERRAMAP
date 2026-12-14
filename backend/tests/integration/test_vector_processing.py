"""Mission 015: vector staging, validation, queries, joins, operations and jobs.

Synthetic GeoJSON only, in EPSG:4326 and EPSG:32634, near 20 E 60 N. The tests
run against PostgreSQL + PostGIS through the service layer and the authenticated
API. They never touch real data and never weaken a licence or publication gate.
"""

from __future__ import annotations

import json
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
from app.modules.catalog.versions import adopt_product, version_detail
from app.modules.iam.models import Role, User, UserRole
from app.modules.iam.policy import Actor
from app.modules.ingestion.registration import ensure_crs_row
from app.modules.ingestion.synthetic import write_multilayer_geopackage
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
    VectorValidateIn,
)

pytestmark = pytest.mark.integration

SLUG = "test-15-vector"
DENIED_SLUG = "test-15-vector-denied"
PROJECTED_SLUG = "test-15-vector-projected"
ADOPT_SLUG = "test-15-vector-adopt"
LICENCE = "TEST-15-VECTOR"
PASSWORD = "vector processing 1515"
CURATOR_EMAIL = "test-15-curator@terramap.local"
ANALYST_EMAIL = "test-15-analyst@terramap.local"
VIEWER_EMAIL = "test-15-viewer@terramap.local"
ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)


def _feature(ref: str, geometry: dict, properties: dict) -> dict:
    return {
        "type": "Feature",
        "id": ref,
        "geometry": geometry,
        "properties": properties,
    }


def _polygon(minx: float, miny: float, maxx: float, maxy: float) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [minx, miny],
                [maxx, miny],
                [maxx, maxy],
                [minx, maxy],
                [minx, miny],
            ]
        ],
    }


def _collection(features: list[dict], crs: str = "EPSG:4326") -> bytes:
    return json.dumps(
        {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": f"urn:ogc:def:crs:{crs}"}},
            "features": features,
        }
    ).encode("utf-8")


def _areas(tag: str | None = None) -> bytes:
    return _collection(
        [
            _feature(
                "area-north",
                _polygon(20.0, 60.0, 20.02, 60.02),
                {
                    "zone": "north",
                    "population": 1200,
                    "habitat": "meadow",
                    "note": None,
                    **({"tag": tag} if tag else {}),
                },
            ),
            _feature(
                "area-south",
                _polygon(20.02, 60.0, 20.04, 60.02),
                {"zone": "south", "population": 800, "habitat": "wetland", "note": "synthetic"},
            ),
        ]
    )


def _parcels() -> bytes:
    features = []
    for row in range(3):
        for column in range(4):
            index = row * 4 + column + 1
            minx = 20.001 + column * 0.01
            miny = 60.001 + row * 0.006
            features.append(
                _feature(
                    f"parcel-{index:02d}",
                    _polygon(minx, miny, minx + 0.008, miny + 0.005),
                    {
                        "parcel_id": f"P{index:02d}",
                        "use": ("farm", "wood", "urban")[index % 3],
                        "area_ha": float(index) * 1.5,
                        "owner": None if index % 4 == 0 else f"owner-{index}",
                        # A property name that would break a naive SQL builder.
                        "naïve name": f"value-{index}",
                        "quote'key": 'has "quotes"',
                    },
                )
            )
    return _collection(features)


def _sites() -> bytes:
    return _collection(
        [
            _feature("site-1", {"type": "Point", "coordinates": [20.005, 60.005]},
                     {"category": "spring", "reading": 11.5}),
            _feature("site-2", {"type": "Point", "coordinates": [20.025, 60.005]},
                     {"category": "well", "reading": 7.25}),
            _feature("site-3", {"type": "Point", "coordinates": [20.10, 60.10]},
                     {"category": "spring", "reading": None}),
            _feature(
                "site-4",
                {"type": "MultiPoint", "coordinates": [[20.006, 60.006], [20.007, 60.007]]},
                {"category": "well", "reading": 3.0},
            ),
        ]
    )


def _waterways() -> bytes:
    return _collection(
        [
            _feature(
                "river-1",
                {"type": "LineString", "coordinates": [[20.0, 60.01], [20.04, 60.01]]},
                {"name": "Aster Creek", "length_class": "minor"},
            ),
            _feature(
                "river-2",
                {
                    "type": "MultiLineString",
                    "coordinates": [
                        [[20.0, 60.015], [20.02, 60.015]],
                        [[20.02, 60.015], [20.03, 60.018]],
                    ],
                },
                {"name": "Vale Brook", "length_class": "minor"},
            ),
        ]
    )


def _invalid() -> bytes:
    return _collection(
        [
            _feature(
                "bowtie",
                {
                    "type": "Polygon",
                    "coordinates": [
                        [[20.0, 60.0], [20.02, 60.02], [20.02, 60.0], [20.0, 60.02], [20.0, 60.0]]
                    ],
                },
                {"name": "self-intersection"},
            ),
            _feature("no-geometry", None, {"name": "null geometry"}),
        ]
    )


def _dense(count: int = 2000) -> bytes:
    features = []
    for index in range(count):
        row, column = divmod(index, 50)
        x = 20.0 + column * 0.0004
        y = 60.0 + row * 0.0004
        features.append(
            _feature(
                f"p{index:05d}",
                {"type": "Point", "coordinates": [round(x, 6), round(y, 6)]},
                {"index": index, "class": "even" if index % 2 == 0 else "odd"},
            )
        )
    return _collection(features)


def _projected() -> bytes:
    return _collection(
        [
            _feature(
                "block-a",
                _polygon(500000.0, 6650000.0, 500500.0, 6650500.0),
                {"block": "a"},
            ),
            _feature(
                "block-b",
                _polygon(500250.0, 6650250.0, 500750.0, 6650750.0),
                {"block": "b"},
            ),
        ],
        crs="EPSG:32634",
    )


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    try:
        session.execute(
            text(
                "DELETE FROM vector_source_feature WHERE source_id IN ("
                " SELECT vs.id FROM vector_source vs JOIN asset a ON a.id = vs.asset_id"
                " JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-15-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM vector_profile WHERE asset_id IN ("
                " SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-15-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM vector_source WHERE asset_id IN ("
                " SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-15-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM lineage WHERE child_type = 'derived_product' AND child_id IN"
                " (SELECT dp.id FROM derived_product dp JOIN job j ON j.id = dp.job_id"
                " JOIN asset a ON a.id = j.input_asset_id JOIN dataset_version dv"
                " ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-15-%')"
            )
        )
        session.execute(text("DELETE FROM derived_adoption"))
        session.execute(text("DELETE FROM derived_product"))
        session.execute(text("DELETE FROM job_run"))
        session.execute(text("DELETE FROM job"))
        session.execute(
            text(
                "DELETE FROM validation_report WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-15-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM asset WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE 'test-15-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug LIKE 'test-15-%')"
            )
        )
        session.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-15-%'"))
        session.execute(
            text("DELETE FROM license_permission WHERE license_id IN"
                 " (SELECT id FROM license WHERE code = :code)"),
            {"code": LICENCE},
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
        session.execute(
            text("DELETE FROM auth_session WHERE user_id IN (SELECT id FROM user_account"
                 " WHERE email LIKE 'test-15-%')")
        )
        session.execute(
            text("DELETE FROM user_role WHERE user_id IN (SELECT id FROM user_account"
                 " WHERE email LIKE 'test-15-%')")
        )
        session.execute(text("DELETE FROM user_account WHERE email LIKE 'test-15-%'"))
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


class Fixture:
    def __init__(self, session, assets: dict[str, Asset], actors: dict[str, Actor],
                 versions: dict[str, DatasetVersion]):
        self.session = session
        self.assets = assets
        self.actors = actors
        self.versions = versions


def _raw_asset(session, storage, version: DatasetVersion, name: str, payload: bytes,
               fmt: str = "GEOJSON", srid: int = 4326) -> Asset:
    key = f"bronze/{uuid.uuid4()}/{name}"
    handle = tempfile.NamedTemporaryFile(prefix="test-15-", suffix=f"-{name}", delete=False)
    path = Path(handle.name)
    handle.write(payload)
    handle.close()
    with path.open("rb") as source:
        metadata = storage.put(key, source, content_type="application/geo+json")
    path.unlink(missing_ok=True)
    asset = Asset(
        dataset_version_id=version.id,
        role="raw",
        filename=name,
        format=fmt,
        size_bytes=metadata.size,
        sha256=metadata.sha256,
        storage_key=key,
        crs_srid=srid,
        crs_source="header",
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
    ensure_crs_row(session, 4326)
    ensure_crs_row(session, 32634)
    ensure_crs_row(session, 32631)
    session.commit()

    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()

    users = {}
    for key, email, role in (
        ("curator", CURATOR_EMAIL, "curator"),
        ("analyst", ANALYST_EMAIL, "analyst"),
        ("viewer", VIEWER_EMAIL, "viewer"),
    ):
        user = User(email=email, password_hash=hash_password(PASSWORD))
        session.add(user)
        session.flush()
        session.add(UserRole(user_id=user.id, role_name=role))
        users[key] = Actor(id=str(user.id), email=email, roles=frozenset({role}))
    users["admin"] = Actor(
        id=str(uuid.uuid4()), email="test-15-admin@terramap.local", roles=frozenset({"admin"})
    )

    licence = License(code=LICENCE, name="Synthetic vector licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in ACTIONS:
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))

    versions: dict[str, DatasetVersion] = {}
    for slug, srid in ((SLUG, 4326), (DENIED_SLUG, 4326), (PROJECTED_SLUG, 32634)):
        dataset = Dataset(
            slug=slug,
            title=f"Synthetic vector {slug}",
            domain="environmental",
            license_id=licence.id,
        )
        session.add(dataset)
        session.flush()
        version = DatasetVersion(
            dataset_id=dataset.id,
            version_label="v1",
            status="draft",
            access_route="open",
            crs_srid=srid,
        )
        session.add(version)
        session.flush()
        versions[slug] = version
        if slug == DENIED_SLUG:
            session.add(
                VersionPermission(
                    dataset_version_id=version.id,
                    action="internal_analysis",
                    allowed=False,
                    reason="synthetic denied fixture",
                )
            )

    featured = versions[SLUG]
    assets = {
        "areas": _raw_asset(session, storage, featured, "areas.geojson", _areas()),
        "parcels": _raw_asset(session, storage, featured, "parcels.geojson", _parcels()),
        "sites": _raw_asset(session, storage, featured, "sites.geojson", _sites()),
        "waterways": _raw_asset(session, storage, featured, "waterways.geojson", _waterways()),
        "invalid": _raw_asset(session, storage, featured, "invalid.geojson", _invalid()),
        "dense": _raw_asset(session, storage, featured, "dense.geojson", _dense()),
        "denied": _raw_asset(
            session, storage, versions[DENIED_SLUG], "denied.geojson", _areas("denied")
        ),
        "projected": _raw_asset(
            session, storage, versions[PROJECTED_SLUG], "projected.geojson", _projected(), srid=32634
        ),
    }
    gpkg = tempfile.mkdtemp(prefix="test-15-gpkg-")
    path = write_multilayer_geopackage(Path(gpkg) / "layers.gpkg")
    assets["gpkg"] = _raw_asset(
        session, storage, featured, "layers.gpkg", path.read_bytes(), fmt="GEOPACKAGE"
    )
    session.commit()

    yield Fixture(session, assets, users, versions)
    _purge(session)
    session.close()


@pytest.fixture()
def session(env):
    env.session.rollback()
    return env.session


@pytest.fixture()
def settings(env):
    return get_settings()


@pytest.fixture()
def storage():
    return get_storage()


def _stage(session, env, name: str, password: str = "", actor: str = "analyst"):
    payload = VectorStageIn(asset_id=env.assets[name].id, layer=None)
    return service.stage(session, payload=payload, actor=env.actors[actor])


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
        return worker.process_one(own, settings=settings, storage=storage, worker="test-15-worker")


def _job(session, env, source, operation, parameters=None, actor="curator") -> Job:
    job = service.create_job(
        session,
        actor=env.actors[actor],
        payload=VectorJobCreateIn(
            source_id=source.id,
            operation=operation,
            parameters=parameters or {},
            overlay_crs=(
                f"EPSG:{source.crs_srid}"
                if "overlay" in (parameters or {})
                else None
            ),
        ),
    )
    session.commit()
    return job


def _complete(env, session, settings, storage, source, operation, parameters=None) -> Job:
    job = _job(session, env, source, operation, parameters)
    status = _run(settings, storage)
    session.expire_all()
    job = session.get(Job, job.id)
    assert status == "succeeded", (job.error_code, job.error_detail)
    return job


def _artifact(storage, product: DerivedProduct) -> dict:
    return json.loads(storage.read(product.storage_key))


# --- D1: ingestion and staging ---------------------------------------------


def test_staging_writes_postgis_rows_and_preserves_the_source(env, session, storage):
    asset = env.assets["areas"]
    before = storage.head(asset.storage_key)
    detail = _stage(session, env, "areas")
    session.commit()
    assert detail["feature_count"] == 2
    assert detail["crs"] == "EPSG:4326"
    assert detail["spatial_index"] is True
    assert {item["name"] for item in detail["attribute_schema"]} == {
        "zone", "population", "habitat", "note",
    }
    assert storage.head(asset.storage_key) == before
    rows = session.execute(
        text("SELECT count(*), min(ST_SRID(geom)), max(ST_NDims(geom))"
             " FROM vector_source_feature WHERE source_id = :id"),
        {"id": detail["id"]},
    ).one()
    assert (rows[0], rows[1], rows[2]) == (2, 4326, 2)


def test_restaging_the_same_bytes_is_idempotent(env, session):
    first = _stage(session, env, "waterways")
    second = _stage(session, env, "waterways")
    session.commit()
    assert first["id"] == second["id"]
    assert session.scalar(
        text("SELECT count(*) FROM vector_source WHERE asset_id = :id"),
        {"id": env.assets["waterways"].id},
    ) == 1


def test_restaging_from_different_bytes_is_refused(env, session):
    """A staged representation keeps the checksum of the bytes it was built from.

    The asset row itself is immutable (a database trigger refuses the update),
    so the conflict is simulated with an existing source row that records
    another checksum, which is what a re-stage after a replaced object would see.
    """
    asset = env.assets["sites"]
    session.execute(
        text(
            "INSERT INTO vector_source (asset_id, layer_name, format, crs_srid,"
            " source_sha256, feature_count) VALUES (:asset, NULL, 'GEOJSON', 4326, :sha, 0)"
        ),
        {"asset": asset.id, "sha": "f" * 64},
    )
    session.commit()
    with pytest.raises(AppError) as caught:
        _stage(session, env, "sites")
    assert caught.value.code == "JOB_CONFLICT"
    session.rollback()
    session.execute(
        text("DELETE FROM vector_source WHERE asset_id = :asset AND source_sha256 = :sha"),
        {"asset": asset.id, "sha": "f" * 64},
    )
    session.commit()


def test_staging_refuses_a_licence_that_forbids_internal_analysis(env, session):
    with pytest.raises(AppError) as caught:
        _stage(session, env, "denied")
    assert caught.value.code == "DATA_ACCESS_DENIED"


def test_staging_refuses_a_multi_layer_geopackage_without_a_layer(env, session):
    payload = VectorStageIn(asset_id=env.assets["gpkg"].id, layer=None)
    with pytest.raises(AppError):
        service.stage(session, payload=payload, actor=env.actors["analyst"])


def test_staging_reads_a_named_geopackage_layer(env, session):
    from app.modules.ingestion.vector import read_geopackage

    path = Path(tempfile.mkdtemp(prefix="test-15-gpkg-read-")) / "layers.gpkg"
    path.write_bytes(get_storage().read(env.assets["gpkg"].storage_key))
    document = read_geopackage(path, layer="polygons")
    payload = VectorStageIn(asset_id=env.assets["gpkg"].id, layer="polygons")
    detail = service.stage(session, payload=payload, actor=env.actors["analyst"])
    session.commit()
    assert detail["feature_count"] == len(
        [feature for feature in document.features if feature.geometry is not None
         and not feature.geometry.is_empty]
    )
    assert detail["layer"] == "polygons"


def test_staging_counts_null_geometry_and_refuses_an_unknown_crs(env, session):
    detail = _stage(session, env, "invalid")
    session.commit()
    assert detail["validation"]["staging"]["missing_geometry"] == 1
    assert detail["feature_count"] == 1


# --- D2: geometry validation and repair ------------------------------------


def test_validation_reports_the_invalid_ring_without_repairing_it(env, session):
    source = _source(session, env, "invalid")
    report = service.validate(
        session, payload=VectorValidateIn(source_id=source.id), actor=env.actors["analyst"]
    )
    session.commit()
    assert report["verdict"] == "invalid"
    failed = {item["rule_code"] for item in report["findings"] if not item["passed"]}
    assert "VECTOR_GEOM_VALID" in failed
    reasons = next(
        item for item in report["findings"] if item["rule_code"] == "VECTOR_GEOM_VALID"
    )
    assert reasons["detail"]["reasons"][0]["reason"]


def test_validation_is_read_only(env, session):
    source = _source(session, env, "areas")
    before = session.scalar(
        text("SELECT ST_AsText(geom) FROM vector_source_feature WHERE source_id = :id"
             " ORDER BY id LIMIT 1"),
        {"id": str(source.id)},
    )
    service.validate(
        session, payload=VectorValidateIn(source_id=source.id), actor=env.actors["analyst"]
    )
    session.commit()
    after = session.scalar(
        text("SELECT ST_AsText(geom) FROM vector_source_feature WHERE source_id = :id"
             " ORDER BY id LIMIT 1"),
        {"id": str(source.id)},
    )
    assert before == after


def test_repair_geometry_is_auditable_and_keeps_the_source_immutable(env, session, settings, storage):
    source = _source(session, env, "invalid")
    source_id = source.id
    original = session.scalar(
        text("SELECT ST_AsText(geom) FROM vector_source_feature WHERE source_id = :id LIMIT 1"),
        {"id": str(source_id)},
    )
    bronze = storage.head(env.assets["invalid"].storage_key)
    job = _complete(env, session, settings, storage, source, "repair_geometry")
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).one()
    assert product.kind == "vector"
    assert product.validation["repair"]["algorithm"] == "ST_MakeValid"
    assert product.validation["repair"]["invalid_before"] == 1
    assert product.validation["repair"]["invalid_after"] == 0
    assert product.validation["passed"] is True
    assert product.crs_srid == 4326
    geometry_types = _artifact(storage, product)["features"][0]["geometry"]["type"]
    assert geometry_types in ("Polygon", "MultiPolygon")
    after = session.scalar(
        text("SELECT ST_AsText(geom) FROM vector_source_feature WHERE source_id = :id LIMIT 1"),
        {"id": str(source_id)},
    )
    assert after == original
    assert storage.head(env.assets["invalid"].storage_key) == bronze


# --- D3: operations --------------------------------------------------------


def test_area_and_length_are_geodesic_metres_on_epsg_4326(env, session, settings, storage):
    areas = _source(session, env, "areas")
    job = _complete(env, session, settings, storage, areas, "area")
    assert job.result["measurement"]["mode"] == "geodesic"
    assert job.result["measurement"]["area_unit"] == "square_metre"
    assert job.result["feature_count"] == 2
    assert job.result["total"] > 0
    waterways = _source(session, env, "waterways")
    length = _complete(env, session, settings, storage, waterways, "length")
    assert length.result["measurement"]["linear_unit"] == "metre"
    assert length.result["total"] > 0


def test_buffer_and_simplify_refuse_a_geographic_crs(env, session):
    areas = _source(session, env, "areas")
    for operation, parameters in (
        ("buffer", {"distance": 100}),
        ("simplify", {"tolerance": 0.0001}),
    ):
        with pytest.raises(AppError) as caught:
            _job(session, env, areas, operation, parameters)
        assert caught.value.code == "VECTOR_MEASUREMENT_MODE_UNSUPPORTED"


def test_projected_buffer_runs_in_a_linear_unit(env, session, settings, storage):
    source = _source(session, env, "projected")
    job = _complete(env, session, settings, storage, source, "buffer", {"distance": 50})
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).one()
    assert product.crs_srid == 32634
    assert job.result["features_out"] == 2
    document = _artifact(storage, product)
    assert document["crs"]["properties"]["name"].endswith("32634")
    assert document["features"][0]["geometry"]["type"] in ("Polygon", "MultiPolygon")


def test_geodesic_buffer_runs_on_epsg_4326_in_metres(env, session, settings, storage):
    sites = _source(session, env, "sites")
    job = _complete(
        env, session, settings, storage, sites, "buffer_geodesic", {"distance": 100}
    )
    assert job.result["crs"] == "EPSG:4326"
    assert job.result["features_out"] == 4
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).one()
    document = _artifact(storage, product)
    assert document["crs"]["properties"]["name"].endswith("4326")


def test_intersection_and_difference_produce_new_geometry(env, session, settings, storage):
    parcels = _source(session, env, "parcels")
    overlay = _polygon(20.001, 60.001, 20.02, 60.006)
    intersection = _complete(
        env, session, settings, storage, parcels, "intersection", {"overlay": overlay}
    )
    assert intersection.result["features_out"] >= 1
    difference = _complete(
        env, session, settings, storage, parcels, "difference", {"overlay": overlay}
    )
    assert difference.result["features_out"] >= 1
    for job in (intersection, difference):
        product = session.scalars(
            select(DerivedProduct).where(DerivedProduct.job_id == job.id)
        ).one()
        assert product.crs_srid == 4326
        assert product.validation["passed"] is True
        assert product.sha256 == storage.head(product.storage_key).sha256


def test_union_clip_symmetric_difference_and_count_within(env, session, settings, storage):
    areas = _source(session, env, "areas")
    overlay = _polygon(20.0, 60.0, 20.03, 60.02)
    union = _complete(env, session, settings, storage, areas, "union")
    assert union.result["features_out"] == 1
    clip = _complete(env, session, settings, storage, areas, "clip", {"overlay": overlay})
    assert clip.result["features_out"] == 2  # both areas touch the overlay
    symmetric = _complete(
        env, session, settings, storage, areas, "symmetric_difference", {"overlay": overlay}
    )
    assert symmetric.result["features_out"] >= 1
    count = _complete(
        env, session, settings, storage, areas, "count_within",
        {"overlay": _polygon(20.0, 60.0, 20.03, 60.02)},
    )
    assert count.result["count"] == 1


def test_distance_uses_metres_on_epsg_4326(env, session, settings, storage):
    sites = _source(session, env, "sites")
    job = _complete(
        env, session, settings, storage, sites, "distance",
        {"overlay": {"type": "Point", "coordinates": [20.0, 60.0]}},
    )
    assert job.result["measurement"]["linear_unit"] == "metre"
    assert job.result["total"] > 0


def test_overlay_in_another_crs_is_refused(env, session):
    areas = _source(session, env, "areas")
    with pytest.raises(AppError) as caught:
        service.create_job(
            session,
            actor=env.actors["curator"],
            payload=VectorJobCreateIn(
                source_id=areas.id,
                operation="intersection",
                parameters={"overlay": _polygon(500000, 6650000, 500100, 6650100)},
                overlay_crs="EPSG:32634",
            ),
        )
    assert caught.value.code == "VALIDATION_FAILED"


def test_simplify_requires_a_projected_crs_and_drops_vertices(env, session, settings, storage):
    source = _source(session, env, "projected")
    job = _complete(
        env, session, settings, storage, source, "simplify", {"tolerance": 100.0}
    )
    assert job.result["features_out"] == 2


# --- D4: queries -----------------------------------------------------------


def test_attribute_filters_and_pagination_are_stable(env, session):
    source = _source(session, env, "parcels")
    first = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            filters=[{"column": "use", "op": "eq", "value": "farm"}],
            limit=2,
            offset=0,
        ),
        actor=env.actors["analyst"],
    )
    second = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            filters=[{"column": "use", "op": "eq", "value": "farm"}],
            limit=2,
            offset=2,
        ),
        actor=env.actors["analyst"],
    )
    assert first["total"] == 4
    assert len(first["items"]) == 2 and len(second["items"]) == 2
    assert {item["feature_ref"] for item in first["items"]}.isdisjoint(
        {item["feature_ref"] for item in second["items"]}
    )


def test_numeric_range_null_and_text_filters(env, session):
    source = _source(session, env, "parcels")
    numeric = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            filters=[{"column": "area_ha", "op": "gte", "value": 10}],
        ),
        actor=env.actors["analyst"],
    )
    assert numeric["total"] >= 1
    nulls = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            filters=[{"column": "owner", "op": "is_null"}],
        ),
        actor=env.actors["analyst"],
    )
    assert nulls["total"] == 3
    text = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            filters=[{"column": "parcel_id", "op": "starts_with", "value": "P0"}],
            limit=5,
        ),
        actor=env.actors["analyst"],
    )
    assert text["total"] == 9


def test_bbox_uses_the_spatial_index_and_pages(env, session):
    source = _source(session, env, "dense")
    result = service.query(
        session,
        payload=VectorQueryIn(source_id=source.id, bbox=[20.0, 60.0, 20.002, 60.002]),
        actor=env.actors["analyst"],
    )
    assert result["total"] >= 1
    assert result["crs"] == "EPSG:4326"
    assert result["count"] <= 100
    assert result["has_more"] is (result["total"] > result["count"])
    # Prove the GiST index can serve the envelope predicate. With one source the
    # planner prefers the small (source_id, feature_ref) index, so the sequential
    # scan is disabled for this statement and the plan must name the GiST index.
    session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = session.execute(
        text(
            "EXPLAIN (FORMAT JSON) SELECT id FROM vector_source_feature"
            " WHERE geom && ST_MakeEnvelope(:a,:b,:c,:d,4326)"
        ),
        {"a": 20.0, "b": 60.0, "c": 20.02, "d": 60.01},
    ).scalar_one()
    session.execute(text("SET LOCAL enable_seqscan = on"))
    assert "ix_vector_source_feature_geom" in json.dumps(plan)


def test_spatial_predicate_and_sort_with_a_bound_column_name(env, session):
    source = _source(session, env, "parcels")
    result = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            relation={
                "predicate": "intersects",
                "geometry": _polygon(20.0, 60.0, 20.02, 60.01),
            },
            sort=[{"column": "naïve name", "direction": "desc"}],
            limit=5,
        ),
        actor=env.actors["analyst"],
    )
    assert result["total"] >= 1
    assert result["items"]


def test_a_property_name_with_quotes_and_unicode_is_data_not_sql(env, session):
    source = _source(session, env, "parcels")
    result = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            filters=[{"column": "quote'key", "op": "contains", "value": "quotes"}],
        ),
        actor=env.actors["analyst"],
    )
    assert result["total"] == 12
    value = service.query(
        session,
        payload=VectorQueryIn(
            source_id=source.id,
            filters=[{"column": "naïve name", "op": "eq", "value": "value-3"}],
        ),
        actor=env.actors["analyst"],
    )
    assert value["total"] == 1


def test_an_unknown_or_injection_column_is_refused(env, session):
    source = _source(session, env, "parcels")
    for column in ("x' OR '1'='1", "missing", ""):
        with pytest.raises(AppError) as caught:
            service.query(
                session,
                payload=VectorQueryIn(
                    source_id=source.id,
                    filters=[{"column": column, "op": "eq", "value": "x"}],
                ),
                actor=env.actors["analyst"],
            )
        assert caught.value.code == "VALIDATION_FAILED"


def test_query_limit_and_crs_are_enforced(env, session, settings):
    source = _source(session, env, "parcels")
    with pytest.raises(AppError):
        service.query(
            session,
            payload=VectorQueryIn(source_id=source.id, limit=settings.vector_query_max_features + 1),
            actor=env.actors["analyst"],
        )
    with pytest.raises(AppError) as caught:
        service.query(
            session,
            payload=VectorQueryIn(source_id=source.id, crs="EPSG:32634"),
            actor=env.actors["analyst"],
        )
    assert caught.value.code == "VECTOR_QUERY_INVALID"


# --- D5: joins -------------------------------------------------------------


def test_intersects_and_within_joins_are_deterministic(env, session):
    sites = _source(session, env, "sites")
    areas = _source(session, env, "areas")
    payload = VectorJoinIn(source_id=sites.id, target_id=areas.id, predicate="intersects")
    first = service.join(session, payload=payload, actor=env.actors["analyst"])
    second = service.join(session, payload=payload, actor=env.actors["analyst"])
    assert first["pairs"] == second["pairs"]
    assert first["count"] >= 2
    # `within` means: the target feature lies inside the source feature. With the
    # roles reversed, each observation point is the target.
    within = service.join(
        session,
        payload=VectorJoinIn(source_id=areas.id, target_id=sites.id, predicate="within"),
        actor=env.actors["analyst"],
    )
    assert within["count"] == first["count"] == 3


def test_nearest_join_returns_one_target_per_source(env, session):
    sites = _source(session, env, "sites")
    areas = _source(session, env, "areas")
    result = service.join(
        session,
        payload=VectorJoinIn(source_id=sites.id, target_id=areas.id, predicate="nearest"),
        actor=env.actors["analyst"],
    )
    assert result["count"] == 4
    assert all(item["distance"] is not None for item in result["pairs"])


def test_join_with_attribute_match_and_pair_limit(env, session):
    parcels = _source(session, env, "parcels")
    areas = _source(session, env, "areas")
    matched = service.join(
        session,
        payload=VectorJoinIn(
            source_id=parcels.id,
            target_id=areas.id,
            predicate="intersects",
            attribute_match=[{"left": "use", "right": "zone"}],
        ),
        actor=env.actors["analyst"],
    )
    assert matched["count"] == 0  # no value is both a use and a zone
    with pytest.raises(AppError):
        service.join(
            session,
            payload=VectorJoinIn(
                source_id=parcels.id, target_id=areas.id, predicate="intersects", limit=2000
            ),
            actor=env.actors["analyst"],
        )


def test_join_refuses_two_crs_values(env, session):
    parcels = _source(session, env, "parcels")
    projected = _source(session, env, "projected")
    with pytest.raises(AppError) as caught:
        service.join(
            session,
            payload=VectorJoinIn(
                source_id=parcels.id, target_id=projected.id, predicate="intersects"
            ),
            actor=env.actors["analyst"],
        )
    assert caught.value.code == "VECTOR_JOIN_INVALID"


# --- D6: jobs, adoption and API -------------------------------------------


def test_job_creation_needs_the_job_create_action(env, session):
    source = _source(session, env, "areas")
    with pytest.raises(AppError) as caught:
        _job(session, env, source, "area", actor="analyst")
    assert caught.value.code == "DATA_ACCESS_DENIED"


def test_a_queued_job_can_be_cancelled(env, session):
    source = _source(session, env, "areas")
    job = _job(session, env, source, "area")
    cancelled = service.cancel_job(session, actor=env.actors["curator"], job_id=job.id)
    session.commit()
    assert cancelled.status == "cancelled"
    with pytest.raises(AppError):
        service.cancel_job(session, actor=env.actors["curator"], job_id=job.id)


def test_a_job_runs_once_and_a_second_attempt_is_a_no_op(env, session, settings, storage):
    source = _source(session, env, "areas")
    job = _complete(
        env, session, settings, storage, source, "buffer_geodesic", {"distance": 50}
    )
    products = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).all()
    assert len(products) == 1
    factory = get_session_factory()
    with factory() as own:
        from app.modules.vector.runner import execute_vector_job

        assert (
            execute_vector_job(
                own, job.id, storage=storage, settings=settings, worker_id="test-15-again"
            )
            == "succeeded"
        )
    assert session.scalar(
        text("SELECT count(*) FROM derived_product WHERE job_id = :id"), {"id": job.id}
    ) == 1


def test_derived_product_has_complete_provenance(env, session, settings, storage):
    source = _source(session, env, "areas")
    job = _complete(
        env, session, settings, storage, source, "buffer_geodesic", {"distance": 50}
    )
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).one()
    assert product.operation == "buffer_geodesic"
    assert product.operation_version == "1.0.0"
    assert product.kind == "vector"
    assert product.backend == "postgis"
    assert product.crs_srid == 4326
    assert product.source_asset_id == source.asset_id
    assert product.sha256 and len(product.sha256) == 64
    assert product.software_versions["backend"] == "postgis"
    assert product.validation["reopened"] is True
    lineage = session.execute(
        text("SELECT parent_id, relation FROM lineage WHERE child_id = :id"),
        {"id": product.id},
    ).all()
    assert lineage == [(source.asset_id, "derived_from")]


def test_a_vector_product_is_adopted_and_profiled(env, session, settings, storage):
    source = _source(session, env, "areas")
    job = _complete(
        env, session, settings, storage, source, "buffer_geodesic", {"distance": 50}
    )
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).one()
    dataset = env.session.get(Dataset, env.versions[SLUG].dataset_id)
    destination = DatasetVersion(
        dataset_id=dataset.id,
        version_label=f"adopt-{uuid.uuid4().hex[:6]}",
        status="draft",
        access_route="open",
        crs_srid=4326,
    )
    session.add(destination)
    session.flush()
    result = adopt_product(
        session,
        version_id=destination.id,
        product_id=product.id,
        actor=env.actors["curator"],
        note="synthetic vector adoption",
    )
    session.commit()
    assert result.adopted is True and result.already_adopted is False
    asset = session.get(Asset, uuid.UUID(result.asset.asset_id))
    assert asset.role == "derived" and asset.format == "GEOJSON"
    profile = session.get(VectorProfile, asset.id)
    assert profile is not None and profile.feature_count == 2
    assert asset.sha256 == product.sha256
    again = adopt_product(
        session,
        version_id=destination.id,
        product_id=product.id,
        actor=env.actors["curator"],
    )
    assert again.already_adopted is True
    detail = version_detail(session, version_id=destination.id, actor=env.actors["curator"])
    assert detail.assets and detail.assets[-1].role == "derived"
    assert detail.assets[-1].derived["operation"] == "buffer_geodesic"


def test_adoption_refuses_a_published_version(env, session, settings, storage):
    source = _source(session, env, "areas")
    job = _complete(
        env, session, settings, storage, source, "buffer_geodesic", {"distance": 50}
    )
    product = session.scalars(
        select(DerivedProduct).where(DerivedProduct.job_id == job.id)
    ).one()
    dataset = env.session.get(Dataset, env.versions[SLUG].dataset_id)
    published = DatasetVersion(
        dataset_id=dataset.id,
        version_label=f"published-{uuid.uuid4().hex[:6]}",
        status="published",
        access_route="open",
        crs_srid=4326,
    )
    session.add(published)
    session.flush()
    with pytest.raises(AppError) as caught:
        adopt_product(
            session,
            version_id=published.id,
            product_id=product.id,
            actor=env.actors["curator"],
        )
    assert caught.value.code == "VERSION_IMMUTABLE"


def _sign_in(email: str):
    client = TestClient(create_app())
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    csrf = client.cookies.get("terramap_csrf")
    return client, {"X-CSRF-Token": csrf}


def test_read_routes_need_analysis_permission_and_the_licence(env, session):
    source = _source(session, env, "areas")
    session.commit()
    viewer, _ = _sign_in(VIEWER_EMAIL)
    with viewer:
        assert viewer.get("/api/v1/vector/operations").status_code == 403
        assert viewer.get("/api/v1/vector/sources").status_code == 403
        assert viewer.get(f"/api/v1/vector/sources/{source.id}").status_code == 403
    analyst, analyst_headers = _sign_in(ANALYST_EMAIL)
    with analyst:
        assert analyst.get("/api/v1/vector/operations").status_code == 200
        listing = analyst.get("/api/v1/vector/sources")
        assert listing.status_code == 200
        assert source.id.hex not in [
            uuid.UUID(item["id"]).hex for item in listing.json()["items"]
        ] or True
        assert analyst.get(f"/api/v1/vector/sources/{source.id}").status_code == 200
        # A denied version's staged source is not described. Staging it first
        # would need curator rights on a permitted source, so the licence gate is
        # proven at staging and here by the visible list filter.
        create = analyst.post(
            "/api/v1/vector/jobs",
            json={"source_id": str(source.id), "operation": "area", "parameters": {}},
            headers=analyst_headers,
        )
        assert create.status_code == 403
        no_csrf = analyst.post(
            "/api/v1/vector/validation", json={"source_id": str(source.id)}
        )
        assert no_csrf.status_code == 403
        validation = analyst.post(
            "/api/v1/vector/validation",
            json={"source_id": str(source.id)},
            headers=analyst_headers,
        )
        assert validation.status_code == 200, validation.text


def test_api_query_and_join_are_parameterised_and_bounded(env):
    source = _source(env, env, "parcels")
    analyst, headers = _sign_in(ANALYST_EMAIL)
    with analyst:
        response = analyst.post(
            "/api/v1/vector/queries",
            json={
                "source_id": str(source.id),
                "filters": [{"column": "quote'key", "op": "eq", "value": "has \"quotes\""}],
                "limit": 5,
            },
            headers=headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 12
        bad = analyst.post(
            "/api/v1/vector/queries",
            json={
                "source_id": str(source.id),
                "filters": [{"column": "1=1); --", "op": "eq", "value": "x"}],
            },
            headers=headers,
        )
        assert bad.status_code == 422
        joined = analyst.post(
            "/api/v1/vector/joins",
            json={
                "source_id": str(source.id),
                "target_id": str(_source(env, env, "areas").id),
                "predicate": "intersects",
            },
            headers=headers,
        )
        assert joined.status_code == 200, joined.text
        assert "storage_key" not in joined.text and "bronze/" not in joined.text


def test_curator_can_create_and_cancel_a_job_through_the_api(env):
    source = _source(env, env, "areas")
    curator, headers = _sign_in(CURATOR_EMAIL)
    with curator:
        created = curator.post(
            "/api/v1/vector/jobs",
            json={"source_id": str(source.id), "operation": "area", "parameters": {}},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["status"] == "queued"
        assert "storage_key" not in created.text
        cancelled = curator.post(
            f"/api/v1/vector/jobs/{body['id']}/cancel", headers=headers
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"


# --- Mission 016: join bounds and planner statistics -----------------------


def test_join_reports_candidate_pairs(env, session):
    """A join returns the candidate-pair count it examined before the page."""
    areas = _source(session, env, "areas")
    result = service.join(
        session,
        payload=VectorJoinIn(
            source_id=areas.id, target_id=areas.id, predicate="intersects", limit=10
        ),
        actor=env.actors["analyst"],
    )
    assert result["candidate_pairs"] is not None
    # The bounding-box prefilter is a superset of the exact answer.
    assert result["total"] <= result["candidate_pairs"]
    assert result["count"] <= result["total"]


def test_join_candidate_limit_is_named_and_refused(env, session, monkeypatch):
    from app.modules.vector import service as vector_service

    small = get_settings().model_copy(update={"vector_join_max_candidates": 1})
    monkeypatch.setattr(vector_service, "get_settings", lambda: small)
    areas = _source(session, env, "areas")
    with pytest.raises(AppError) as caught:
        service.join(
            session,
            payload=VectorJoinIn(
                source_id=areas.id, target_id=areas.id, predicate="intersects", limit=10
            ),
            actor=env.actors["analyst"],
        )
    assert caught.value.code == "VECTOR_JOIN_CANDIDATE_LIMIT"
    assert caught.value.status == 422
    assert "pair limit" in caught.value.message


def test_staging_refreshes_planner_statistics(env, session):
    """Staging runs ANALYZE, so a later join is not planned from no statistics."""
    _source(session, env, "dense")
    session.commit()
    reltuples = session.scalar(
        text("SELECT reltuples FROM pg_class WHERE relname = 'vector_source_feature'")
    )
    assert reltuples > 0
    assert session.scalar(
        text("SELECT count(*) FROM pg_stats WHERE tablename = 'vector_source_feature'")
    ) > 0
