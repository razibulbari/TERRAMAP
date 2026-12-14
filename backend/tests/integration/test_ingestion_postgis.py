"""PostGIS spatial validation and registration against a live database."""

from __future__ import annotations

import pytest
from sqlalchemy import select, text

from app.core.errors import AppError, ValidationError
from app.db.session import get_session_factory
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, RasterProfile, ValidationReport
from app.modules.ingestion.pipeline import SourceDescriptor, run_ingestion
from app.modules.ingestion.synthetic import write_geojson, write_geopackage, write_geotiff
from app.modules.publication.models import Layer
from app.modules.reference.models import License, LicensePermission
from app.modules.spatial.service import (
    capabilities,
    geometry_summary,
    insert_features,
    inspect_geometry,
    repair_geometry,
    spatial_index_present,
    srid_registered,
)

pytestmark = pytest.mark.integration

LICENCE = "TEST-INGEST-SYNTH"
SLUG = "syn-09-postgis"
SLUG_SECOND = "syn-09-postgis-second"
LAYER_SLUG = "syn-09-postgis-layer"

ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)

BOWTIE = "POLYGON ((0 0, 10 10, 10 0, 0 10, 0 0))"
SQUARE = "POLYGON ((0 0, 0 1, 1 1, 1 0, 0 0))"


def _purge(session) -> None:
    # Bronze assets are protected by trigger terramap_bronze_asset_guard, which
    # is the invariant under test elsewhere. Test cleanup needs a real delete,
    # so triggers are bypassed for this session only, then restored.
    session.execute(text("SET session_replication_role = replica"))
    try:
        _purge_rows(session)
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


def _purge_rows(session) -> None:
    session.execute(
        text(
            """
            DELETE FROM vector_feature WHERE layer_id IN (
                SELECT id FROM layer WHERE slug LIKE 'syn-09-postgis%'
            )
            """
        )
    )
    session.execute(text("DELETE FROM layer WHERE slug LIKE 'syn-09-postgis%'"))
    for table in ("validation_report", "raster_profile", "asset", "dataset_version"):
        if table == "validation_report":
            session.execute(
                text(
                    "DELETE FROM validation_report WHERE dataset_version_id IN ("
                    "SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id "
                    "WHERE d.slug LIKE 'syn-09-postgis%')"
                )
            )
        elif table == "raster_profile":
            session.execute(
                text(
                    "DELETE FROM raster_profile WHERE asset_id IN ("
                    "SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id "
                    "JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'syn-09-postgis%')"
                )
            )
        else:
            session.execute(
                text(
                    f"DELETE FROM {table} WHERE "  # noqa: S608 - fixed table list
                    + (
                        "dataset_version_id IN (SELECT dv.id FROM dataset_version dv "
                        "JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'syn-09-postgis%')"
                        if table == "asset"
                        else "dataset_id IN (SELECT id FROM dataset WHERE slug LIKE 'syn-09-postgis%')"
                    )
                )
            )
    session.execute(text("DELETE FROM dataset WHERE slug LIKE 'syn-09-postgis%'"))
    session.execute(
        text(
            "DELETE FROM license_permission WHERE license_id IN "
            "(SELECT id FROM license WHERE code = :code)"
        ),
        {"code": LICENCE},
    )
    session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
    session.execute(text("DELETE FROM publisher WHERE name = :name"), {"name": "TERRAMAP synthetic fixtures"})


@pytest.fixture(scope="module")
def session():
    factory = get_session_factory()
    db = factory()
    _purge(db)
    licence = License(
        code=LICENCE,
        name="Synthetic ingestion test licence",
        review_status="approved",
    )
    db.add(licence)
    db.flush()
    for action in ACTIONS:
        db.add(
            LicensePermission(
                license_id=licence.id,
                action=action,
                allowed=True,
                condition_text="synthetic test fixture",
            )
        )
    db.commit()
    try:
        yield db
    finally:
        _purge(db)
        db.close()


def _descriptor(path, slug: str, **kwargs) -> SourceDescriptor:
    base = {
        "slug": slug,
        "title": "SYNTHETIC PostGIS ingestion fixture",
        "domain": "admin",
        "filename": path.name,
        "local_path": path,
        "licence_code": LICENCE,
        "expected_geometry": "polygon",
    }
    base.update(kwargs)
    return SourceDescriptor(**base)


def test_postgis_capabilities(session):
    facts = capabilities(session)
    assert facts["geometry_type"] is True
    assert facts["geography_type"] is True
    assert facts["geography_srids"] == [4326]
    assert facts["gist_index"] is True
    assert facts["geos_version"]
    assert facts["proj_version"]
    assert "POLYGON" in facts["geometry_types"]


def test_required_spatial_indexes_exist(session):
    assert spatial_index_present(session, "vector_feature", "geom") is True
    assert spatial_index_present(session, "region", "geom") is True
    with pytest.raises(ValidationError):
        spatial_index_present(session, "dataset", "slug")


def test_srid_registry(session):
    assert srid_registered(session, 4326) is True
    assert srid_registered(session, 999999) is False


def test_inspect_geometry_reads_facts(session):
    facts = inspect_geometry(session, SQUARE, 4326, expected_types=("POLYGON", "MULTIPOLYGON"))
    assert facts.valid is True
    assert facts.empty is False
    assert facts.geometry_type == "POLYGON"
    assert facts.srid == 4326
    assert facts.vertex_count == 5
    assert facts.bbox == (0.0, 0.0, 1.0, 1.0)


def test_inspect_geometry_reports_invalidity(session):
    facts = inspect_geometry(session, BOWTIE, 4326)
    assert facts.valid is False
    assert facts.invalid_reason and "Self-intersection" in facts.invalid_reason


def test_inspect_geometry_reports_empty(session):
    facts = inspect_geometry(session, "POLYGON EMPTY", 4326)
    assert facts.empty is True
    assert facts.bbox is None


def test_inspect_geometry_refuses_a_wrong_type(session):
    with pytest.raises(ValidationError):
        inspect_geometry(session, "POINT (0 0)", 4326, expected_types=("POLYGON",))


def test_repair_geometry_makes_it_valid(session):
    result = repair_geometry(session, BOWTIE, 4326, family="polygon")
    assert result.valid is True
    assert result.repaired_type == "MULTIPOLYGON"
    assert result.repaired_wkt
    assert result.changed is True


def test_repair_geometry_reports_an_empty_result(session):
    result = repair_geometry(session, "POLYGON ((0 0, 1 1, 2 2, 3 3, 0 0))", 4326)
    assert result.repaired_wkt is None or result.valid is True


def test_registration_writes_draft_rows(session, tmp_path):
    path = write_geopackage(tmp_path / "synthetic-register.gpkg")
    run = run_ingestion(_descriptor(path, SLUG), session=session, dry_run=False)
    assert run.status == "passed", run.describe()["blocking"]
    assert run.registration_result is not None

    dataset = session.scalars(select(Dataset).where(Dataset.slug == SLUG)).one()
    version = session.scalars(
        select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id)
    ).one()
    asset = session.scalars(
        select(Asset).where(Asset.dataset_version_id == version.id)
    ).one()
    reports = session.scalars(
        select(ValidationReport).where(ValidationReport.dataset_version_id == version.id)
    ).all()

    assert version.status == "draft"
    assert version.crs_srid == 32631
    assert version.checksum_manifest == run.sha256
    assert asset.role == "raw"
    assert asset.sha256 == run.sha256
    assert asset.storage_key == run.bronze_key
    assert asset.is_immutable is True
    assert reports
    assert all(report.rule_code for report in reports)

    extent_srid = session.scalar(
        text("SELECT ST_SRID(spatial_extent) FROM dataset_version WHERE id = :id"),
        {"id": str(version.id)},
    )
    assert extent_srid == 4326


def test_registration_refuses_a_reused_version_label(session, tmp_path):
    path = write_geopackage(tmp_path / "synthetic-register.gpkg")
    run = run_ingestion(_descriptor(path, SLUG), session=session, dry_run=True)
    assert run.registration_plan is not None

    with pytest.raises(AppError) as caught:
        run_ingestion(_descriptor(path, SLUG), session=session, dry_run=False)
    assert caught.value.code == "INGESTION_BLOCKED"
    assert "immutable" in caught.value.message
    session.rollback()


def test_asset_is_reused_for_the_same_bytes(session, tmp_path):
    path = write_geopackage(tmp_path / "synthetic-reuse.gpkg")
    first = run_ingestion(_descriptor(path, SLUG_SECOND), session=session, dry_run=False)
    second = run_ingestion(
        _descriptor(path, f"{SLUG_SECOND}-b"), session=session, dry_run=False
    )
    assert first.status == second.status == "passed"
    assert second.registration_result is not None
    assert second.registration_result.asset_reused is True
    assert first.registration_result is not None
    assert second.registration_result.asset_ids == first.registration_result.asset_ids


def test_raster_registration_writes_a_profile(session, tmp_path):
    path = write_geotiff(tmp_path / "synthetic-raster.tif")
    run = run_ingestion(
        _descriptor(path, f"{SLUG}-raster", domain="physical", expected_geometry=None),
        session=session,
        dry_run=False,
    )
    assert run.status == "passed", run.describe()["blocking"]
    version = session.scalars(
        select(DatasetVersion)
        .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(Dataset.slug == f"{SLUG}-raster")
    ).one()
    asset = session.scalars(
        select(Asset).where(Asset.dataset_version_id == version.id)
    ).one()
    profile = session.get(RasterProfile, asset.id)
    assert profile is not None
    assert profile.width == 32
    assert profile.height == 32
    assert profile.dtype == "uint8"
    assert profile.compression == "DEFLATE_ADOBE"
    assert profile.tile_size == 32


def test_features_are_stored_in_wgs84(session, tmp_path):
    path = write_geojson(tmp_path / "synthetic-features.geojson")
    run = run_ingestion(_descriptor(path, f"{SLUG}-features"), session=session, dry_run=False)
    assert run.status == "passed", run.describe()["blocking"]
    assert run.registration_result is not None

    session.add(
        Layer(
            slug=LAYER_SLUG,
            title="SYNTHETIC layer for feature storage",
            dataset_id=run.registration_result.dataset_id,
            kind="vector",
            tile_mode="dynamic",
            geometry_type="Polygon",
        )
    )
    session.flush()
    layer = session.scalars(select(Layer).where(Layer.slug == LAYER_SLUG)).one()

    inserted = insert_features(
        session,
        layer_id=layer.id,
        features=[
            {"source_fid": item.source_fid, "wkb_hex": item.wkb_hex, "properties": item.properties}
            for item in run.normalised
        ],
        source_crs_srid=32631,
    )
    assert inserted == len(run.normalised) == 6

    summary = geometry_summary(session, layer.id)
    assert summary["count"] == 6
    assert summary["invalid"] == 0
    assert summary["empty"] == 0

    srids = session.execute(
        text("SELECT DISTINCT ST_SRID(geom) FROM vector_feature WHERE layer_id = :id"),
        {"id": str(layer.id)},
    ).scalars().all()
    assert srids == [4326]

    outside = session.scalar(
        text(
            "SELECT count(*) FROM vector_feature WHERE layer_id = :id "
            "AND NOT ST_Within(geom, ST_MakeEnvelope(1.0, 44.0, 2.5, 46.0, 4326))"
        ),
        {"id": str(layer.id)},
    )
    assert outside == 0
