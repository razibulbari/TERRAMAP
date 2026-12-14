"""Map layer discovery tests against a live database.

Each test uses its own rows. The cases cover the licence gate, the publication
gates, unsupported source types, an empty registry, and the rule that no
storage detail reaches a response.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import hash_password
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.iam.models import Role, User, UserRole
from app.modules.publication.models import Layer, Style
from app.modules.reference.models import License, LicensePermission

pytestmark = pytest.mark.integration

VIEWER_EMAIL = "test-layer-viewer@terramap.local"
PASSWORD = "layer password 321"

ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)

OPEN_LICENCE = "TEST-MAP-OPEN"
SYNTH_LICENCE = "SYNTH-MAP-TEST"
UNREVIEWED_LICENCE = "TEST-MAP-UNREVIEWED"

LEGACY = "MAP-T01"
UNSUPPORTED = "MAP-T02"
RASTER = "MAP-T03"
PMTILES = "MAP-T04"
DRAFT_LAYER = "MAP-T05"
DRAFT_VERSION = "MAP-T06"
HIDDEN = "MAP-T07"
SYNTHETIC = "MAP-T08"


@pytest.fixture(scope="module")
def session():
    db = get_session_factory()()
    _purge(db)

    for name in ("viewer", "analyst", "curator", "admin"):
        if db.get(Role, name) is None:
            db.add(Role(name=name, description=name))
    db.flush()

    user = User(email=VIEWER_EMAIL, password_hash=hash_password(PASSWORD))
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role_name="viewer"))

    licences: dict[str, License] = {}
    for code, review in (
        (OPEN_LICENCE, "approved"),
        (SYNTH_LICENCE, "approved"),
        (UNREVIEWED_LICENCE, "unreviewed"),
    ):
        licence = License(code=code, name=f"{code} test licence", review_status=review)
        db.add(licence)
        db.flush()
        licences[code] = licence
        for action in ACTIONS:
            allowed = code != UNREVIEWED_LICENCE and action == "internal_view"
            db.add(
                LicensePermission(
                    license_id=licence.id,
                    action=action,
                    allowed=allowed,
                    condition_text="test decision",
                )
            )

    datasets: dict[str, str] = {}
    for suffix, licence_code, version_status, srid, extent in (
        ("open", OPEN_LICENCE, "published", 4326, True),
        ("unsupported", OPEN_LICENCE, "published", 32645, False),
        ("raster", OPEN_LICENCE, "published", 4326, False),
        ("pmtiles", OPEN_LICENCE, "published", 4326, False),
        ("draft-layer", OPEN_LICENCE, "published", 4326, False),
        ("draft-version", OPEN_LICENCE, "draft", 4326, False),
        ("hidden", UNREVIEWED_LICENCE, "published", 4326, False),
        ("synthetic", SYNTH_LICENCE, "published", 4326, False),
    ):
        dataset_id = db.execute(
            text(
                "INSERT INTO dataset (slug, title, domain, license_id, legacy_code, status)"
                " VALUES (:slug, :title, 'environmental', :licence, :legacy, 'active')"
                " RETURNING id"
            ),
            {
                "slug": f"test-map-{suffix}",
                "title": f"Test map {suffix}",
                "licence": licences[licence_code].id,
                "legacy": LEGACY,
            },
        ).scalar_one()
        datasets[suffix] = dataset_id
        db.execute(
            text(
                "INSERT INTO dataset_version (dataset_id, version_label, status,"
                " observation_start, observation_precision, access_route, crs_srid,"
                " vertical_datum, spatial_extent)"
                " VALUES (:dataset, 'v1', :status, :observed, 'day', 'view_only',"
                " :srid, 'UNKNOWN',"
                " CASE WHEN :extent THEN ST_GeomFromText('POLYGON((88 22,90 22,90 24,88 24,88 22))', 4326)"
                " ELSE NULL END)"
            ),
            {
                "dataset": dataset_id,
                "status": version_status,
                "observed": date(2026, 1, 1),
                "srid": srid,
                "extent": extent,
            },
        )
    db.flush()

    style = Style(
        name="Test map legend",
        maplibre_style={"version": 8, "sources": {}, "layers": []},
        legend={"kind": "categories", "entries": [{"label": "Cell", "color": "#4fb3a0"}]},
    )
    db.add(style)
    db.flush()

    def layer(
        suffix: str,
        dataset: str,
        *,
        status: str = "published",
        kind: str = "vector",
        tile_mode: str = "dynamic",
        order: int = 10,
    ) -> Layer:
        row = Layer(
            slug=f"test-map-{suffix}",
            title=f"Test layer {suffix}",
            dataset_id=datasets[dataset],
            kind=kind,
            geometry_type="Polygon",
            default_style_id=style.id,
            tile_mode=tile_mode,
            tile_format="mvt" if kind == "vector" else "png",
            cache_policy="private_no_store",
            display_order=order,
            status=status,
        )
        db.add(row)
        return row

    layer("open", "open", order=20)
    layer("vector-a", "open", order=10)
    # On-demand tiles with no staged source: nothing to render.
    layer("mvt-empty", "open", order=30, tile_mode="on_demand")
    layer("unsupported", "unsupported")
    layer("raster", "raster", kind="raster", tile_mode="on_demand")
    # A published pmtiles layer must have a tileset (constraint 0012), so build
    # the archive record first, then switch the tile mode.
    pmtiles_layer = layer("pmtiles", "pmtiles")
    db.flush()
    version_id = db.execute(
        text("SELECT id FROM dataset_version WHERE dataset_id = :dataset"),
        {"dataset": datasets["pmtiles"]},
    ).scalar_one()
    # Fixture data: the published-version guard blocks ordinary asset inserts,
    # so disable triggers for this one test-only insert.
    db.execute(text("SET session_replication_role = replica"))
    asset_id = db.execute(
        text(
            "INSERT INTO asset (dataset_version_id, role, filename, format, size_bytes,"
            " sha256, storage_key) VALUES (:version, 'pmtiles', 'test.pmtiles', 'pmtiles',"
            " 1024, :digest, 'test-map/pmtiles/test.pmtiles') RETURNING id"
        ),
        {"version": version_id, "digest": "0" * 64},
    ).scalar_one()
    db.execute(text("SET session_replication_role = origin"))
    db.execute(
        text(
            "INSERT INTO layer_tileset (layer_id, dataset_version_id, asset_id,"
            " min_zoom, max_zoom, checksum) VALUES (:layer, :version, :asset, 0, 12, :checksum)"
        ),
        {"layer": pmtiles_layer.id, "version": version_id, "asset": asset_id,
         "checksum": "1" * 64},
    )
    db.execute(
        text("UPDATE layer SET tile_mode = 'pmtiles' WHERE id = :layer"),
        {"layer": pmtiles_layer.id},
    )
    layer("draft", "draft-layer", status="draft")
    layer("draft-version", "draft-version")
    layer("hidden", "hidden")
    layer("synthetic", "synthetic")

    db.commit()
    yield db
    _purge(db)
    db.close()


def _purge(db) -> None:
    db.rollback()
    db.execute(text("SET session_replication_role = replica"))
    try:
        db.execute(text("DELETE FROM layer WHERE slug LIKE 'test-map-%'"))
        db.execute(text("DELETE FROM asset WHERE storage_key LIKE 'test-map/%'"))
        db.execute(text("DELETE FROM style WHERE name = 'Test map legend'"))
        db.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug LIKE 'test-map-%')"
            )
        )
        db.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-map-%'"))
        db.execute(text("DELETE FROM license WHERE code LIKE 'TEST-MAP-%' OR code LIKE 'SYNTH-MAP-%'"))
        db.execute(text("DELETE FROM user_account WHERE email LIKE 'test-layer-%'"))
    finally:
        db.execute(text("SET session_replication_role = origin"))
    db.commit()


@pytest.fixture(scope="module")
def viewer(session):
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/auth/login", json={"email": VIEWER_EMAIL, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    with client:
        yield client


@pytest.fixture(scope="module")
def anonymous():
    with TestClient(create_app()) as client:
        yield client


def _by_slug(items: list[dict]) -> dict[str, dict]:
    return {item["slug"]: item for item in items}


# --- discovery and gates ---------------------------------------------------


def test_viewer_sees_only_eligible_layers(viewer):
    response = viewer.get("/api/v1/layers")
    assert response.status_code == 200, response.text
    items = _by_slug(response.json())
    # The database may hold other permitted layers (the local fixture); assert
    # on these rows and on the rows that must never appear.
    assert {
        "test-map-vector-a",
        "test-map-open",
        "test-map-unsupported",
        "test-map-raster",
        "test-map-pmtiles",
        "test-map-synthetic",
    } <= set(items)
    assert "test-map-draft" not in items
    assert "test-map-draft-version" not in items
    assert "test-map-hidden" not in items


def test_anonymous_sees_no_licensed_layer(anonymous):
    response = anonymous.get("/api/v1/layers")
    assert response.status_code == 200
    # Every test licence denies public_view, so the registry is empty.
    assert response.json() == []


def test_ordering_follows_display_order(viewer):
    slugs = [item["slug"] for item in viewer.get("/api/v1/layers").json()]
    assert slugs.index("test-map-vector-a") < slugs.index("test-map-open")


def test_hidden_report_is_a_404(viewer):
    assert viewer.get("/api/v1/layers/test-map-hidden").status_code == 404
    assert viewer.get("/api/v1/layers/test-map-draft").status_code == 404
    assert viewer.get("/api/v1/layers/no-such-layer").status_code == 404


# --- source contracts ------------------------------------------------------


def test_unsupported_source_types_are_not_renderable(viewer):
    items = _by_slug(viewer.get("/api/v1/layers").json())

    raster = items["test-map-raster"]
    assert raster["kind"] == "raster"
    assert raster["source"]["type"] == "cog"
    assert raster["renderable"] is False
    assert raster["unavailable_reason"] == "RASTER_SERVING_NOT_IMPLEMENTED"

    # ADR-018 defers PMTiles archive delivery. An archive record alone is not a
    # serving pathway, so the layer is not advertised as drawable.
    pmtiles = items["test-map-pmtiles"]
    assert pmtiles["source"]["type"] == "pmtiles"
    assert pmtiles["renderable"] is False
    assert pmtiles["unavailable_reason"] == "PMTILES_DELIVERY_DEFERRED"
    assert pmtiles["source"]["url"] is None

    # An on-demand layer with no staged source has nothing to tile.
    empty = items["test-map-mvt-empty"]
    assert empty["source"]["type"] == "mvt"
    assert empty["renderable"] is False
    assert empty["unavailable_reason"] == "NO_STAGED_SOURCE"

    plain = items["test-map-open"]
    assert plain["source"]["type"] == "geojson"
    assert plain["renderable"] is False
    assert plain["unavailable_reason"] == "SERVING_NOT_IMPLEMENTED"
    assert plain["source"]["url"] is None


def test_synthetic_layer_stays_local_only(viewer):
    """The test environment is 'ci', so the fixture source is refused."""
    layer = _by_slug(viewer.get("/api/v1/layers").json())["test-map-synthetic"]
    assert layer["synthetic"] is True
    assert layer["renderable"] is False
    assert layer["unavailable_reason"] == "SYNTHETIC_LOCAL_ONLY"
    assert viewer.get("/api/v1/layers/test-map-synthetic/data").status_code == 409


def test_other_crs_is_not_drawable(viewer):
    layer = _by_slug(viewer.get("/api/v1/layers").json())["test-map-unsupported"]
    assert layer["version"]["crs"] == "EPSG:32645"
    assert layer["renderable"] is False


# --- metadata honesty ------------------------------------------------------


def test_spatial_reference_and_extent_come_from_records(viewer):
    layer = _by_slug(viewer.get("/api/v1/layers").json())["test-map-open"]
    assert layer["version"]["label"] == "v1"
    assert layer["version"]["crs"] == "EPSG:4326"
    assert layer["extent"] == pytest.approx([88.0, 22.0, 90.0, 24.0])
    assert layer["extent_source"] == "dataset_version.spatial_extent"
    assert layer["tile"]["mode"] == "dynamic"
    # A GeoJSON source is not tiled, so no tile format is claimed.
    assert layer["tile"]["format"] is None
    assert layer["legend"]["entries"][0]["label"] == "Cell"


def test_missing_extent_is_null_not_guessed(viewer):
    # This dataset version carries no spatial extent and its tileset has no box.
    layer = _by_slug(viewer.get("/api/v1/layers").json())["test-map-pmtiles"]
    assert layer["extent"] is None
    assert layer["extent_source"] is None


def test_no_storage_detail_in_the_response(viewer):
    body = viewer.get("/api/v1/layers").text
    for token in ("storage_key", "bronze/", "data/", "C:\\", ".parquet", "s3://"):
        assert token not in body


def test_licence_is_visible_with_the_layer(viewer):
    layer = _by_slug(viewer.get("/api/v1/layers").json())["test-map-open"]
    assert layer["dataset"]["licence"]["code"] == OPEN_LICENCE
    assert layer["attribution"]
