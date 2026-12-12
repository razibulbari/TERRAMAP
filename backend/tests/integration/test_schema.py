"""Integration checks against a live PostgreSQL + PostGIS database.

These are skipped when no database is reachable, so the unit suite stays
runnable on a machine without PostgreSQL. CI runs them against the
postgis/postgis:16-3.4 service.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.integration

psycopg = pytest.importorskip("psycopg")

EXPECTED_TABLES = {
    "crs",
    "publisher",
    "license",
    "license_permission",
    "proj_grid",
    "datum_transform",
    "settings",
    "user_account",
    "role",
    "user_role",
    "auth_session",
    "api_key",
    "region",
    "dataset",
    "dataset_version",
    "asset",
    "raster_profile",
    "version_permission",
    "dataset_region",
    "validation_report",
    "style",
    "layer",
    "layer_frame",
    "layer_tileset",
    "layer_region",
    "stac_item",
    "vector_feature",
    "job",
    "job_run",
    "lineage",
    "audit_log",
    "cache_entry",
}


def _dsn() -> str:
    url = os.environ.get("TERRAMAP_DATABASE_URL", "")
    return url.replace("postgresql+psycopg://", "postgresql://")


@pytest.fixture(scope="module")
def connection():
    if not os.environ.get("TERRAMAP_DATABASE_URL"):
        pytest.skip("TERRAMAP_DATABASE_URL is not set")
    try:
        conn = psycopg.connect(_dsn(), autocommit=True)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"database not reachable: {type(exc).__name__}")
    yield conn
    conn.close()


def test_all_tables_exist(connection):
    rows = connection.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    ).fetchall()
    present = {row[0] for row in rows}
    missing = EXPECTED_TABLES - present
    assert not missing, f"missing tables: {sorted(missing)}"


def test_postgis_is_installed(connection):
    row = connection.execute("SELECT postgis_version()").fetchone()
    assert row is not None
    assert row[0].startswith("3.")


def test_migration_head_is_applied(connection):
    row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    assert row is not None
    assert row[0] == "0012"


def test_audit_log_rejects_update(connection):
    connection.execute(
        "INSERT INTO audit_log (action, entity_type) VALUES ('test.insert', 'test')"
    )
    with pytest.raises(Exception, match="append-only"):
        connection.execute("UPDATE audit_log SET action = 'tampered'")


def test_bronze_asset_cannot_be_deleted(connection):
    connection.execute("BEGIN")
    try:
        connection.execute(
            "INSERT INTO dataset (slug, title, domain) VALUES ('test-bronze', 'Bronze', 'admin')"
        )
        connection.execute(
            """
            INSERT INTO dataset_version (dataset_id, version_label, status, access_route)
            SELECT id, 'v1', 'draft', 'open' FROM dataset WHERE slug = 'test-bronze'
            """
        )
        connection.execute(
            """
            INSERT INTO asset (dataset_version_id, role, filename, format, size_bytes,
                               sha256, storage_key)
            SELECT dv.id, 'raw', 'a.zip', 'ZIP', 10, repeat('b', 64), 'bronze/test/a.zip'
            FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id
            WHERE d.slug = 'test-bronze'
            """
        )
        with pytest.raises(Exception, match="immutable"):
            connection.execute("DELETE FROM asset WHERE storage_key = 'bronze/test/a.zip'")
    finally:
        connection.execute("ROLLBACK")


def test_pmtiles_layer_cannot_be_published_without_tileset(connection):
    connection.execute("BEGIN")
    try:
        connection.execute(
            """
            INSERT INTO dataset (slug, title, domain)
            VALUES ('test-gate', 'Gate test', 'admin')
            """
        )
        with pytest.raises(Exception, match="tileset"):
            connection.execute(
                """
                INSERT INTO layer (slug, title, dataset_id, kind, tile_mode, status, is_public,
                                   cache_policy)
                SELECT 'test-layer', 'Gate test layer', id, 'vector', 'pmtiles',
                       'published', true, 'public_immutable'
                FROM dataset WHERE slug = 'test-gate'
                """
            )
    finally:
        connection.execute("ROLLBACK")
