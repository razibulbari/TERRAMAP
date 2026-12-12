"""Catalogue: datasets, immutable versions, assets, permissions, coverage.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE dataset (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            slug         varchar(120) NOT NULL UNIQUE,
            title        varchar(300) NOT NULL,
            domain       varchar(24) NOT NULL,
            publisher_id uuid REFERENCES publisher(id) ON DELETE RESTRICT,
            license_id   uuid REFERENCES license(id) ON DELETE RESTRICT,
            legacy_code  varchar(24),
            description  text,
            status       varchar(16) NOT NULL DEFAULT 'active',
            deleted_at   timestamptz,
            created_at   timestamptz NOT NULL DEFAULT now(),
            updated_at   timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT dataset_domain_valid CHECK (domain IN (
                'admin','physical','hydrology','environmental','human')),
            CONSTRAINT dataset_status_valid CHECK (status IN ('active','deprecated','deleted'))
        )
        """
    )
    op.execute("CREATE INDEX ix_dataset_domain ON dataset (domain)")
    op.execute("CREATE INDEX ix_dataset_legacy_code ON dataset (legacy_code)")

    op.execute(
        """
        CREATE TABLE dataset_version (
            id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            dataset_id            uuid NOT NULL REFERENCES dataset(id) ON DELETE RESTRICT,
            version_label         varchar(40) NOT NULL,
            status                varchar(16) NOT NULL DEFAULT 'draft',
            observation_start     date,
            observation_end       date,
            observation_precision varchar(8) NOT NULL DEFAULT 'unknown',
            publication_date      date,
            publication_precision varchar(8) NOT NULL DEFAULT 'unknown',
            acquired_at           timestamptz,
            source_url            varchar(1000),
            access_route          varchar(16) NOT NULL,
            crs_srid              integer REFERENCES crs(srid),
            vertical_datum        varchar(24) NOT NULL DEFAULT 'UNKNOWN',
            vertical_srid         integer REFERENCES crs(srid),
            resolution_text       varchar(120),
            native_resolution_m   numeric(12,4),
            spatial_extent        geometry(Polygon, 4326),
            is_derived            boolean NOT NULL DEFAULT false,
            supersedes_id         uuid,
            checksum_manifest     varchar(128),
            delta_terrain_caution boolean NOT NULL DEFAULT false,
            quality_summary       jsonb,
            created_at            timestamptz NOT NULL DEFAULT now(),
            updated_at            timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT dataset_version_status_valid CHECK (status IN (
                'draft','validating','validated','published','deprecated','rejected')),
            CONSTRAINT dataset_version_access_route_valid CHECK (access_route IN (
                'open','registration','request','paid','view_only')),
            CONSTRAINT dataset_version_vertical_datum_valid CHECK (vertical_datum IN (
                'EGM96','EGM2008','MSL','BTM','PWD_GAUGE','ELLIPSOIDAL','UNKNOWN'))
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_dataset_version_label "
        "ON dataset_version (dataset_id, version_label)"
    )
    op.execute("CREATE INDEX ix_dataset_version_status ON dataset_version (status)")

    op.execute(
        """
        CREATE TABLE asset (
            id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            dataset_version_id uuid NOT NULL REFERENCES dataset_version(id) ON DELETE RESTRICT,
            role               varchar(16) NOT NULL,
            filename           varchar(400) NOT NULL,
            format             varchar(32) NOT NULL,
            size_bytes         bigint NOT NULL,
            sha256             varchar(64) NOT NULL UNIQUE,
            storage_key        varchar(600) NOT NULL UNIQUE,
            crs_srid           integer REFERENCES crs(srid),
            crs_source         varchar(16) NOT NULL DEFAULT 'unknown',
            vertical_datum     varchar(24) NOT NULL DEFAULT 'UNKNOWN',
            band_count         integer,
            pixel_size_x       numeric(14,6),
            pixel_size_y       numeric(14,6),
            geometry_type      varchar(40),
            inspected_at       timestamptz,
            is_immutable       boolean NOT NULL DEFAULT true,
            created_at         timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT asset_role_valid CHECK (role IN (
                'raw','metadata','auxiliary','derived','pmtiles','stac_item')),
            CONSTRAINT asset_crs_source_valid CHECK (crs_source IN (
                'header','sidecar','declared_only','unknown')),
            CONSTRAINT asset_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$')
        )
        """
    )
    op.execute("CREATE INDEX ix_asset_dataset_version_id ON asset (dataset_version_id)")

    op.execute(
        """
        CREATE TABLE raster_profile (
            asset_id        uuid PRIMARY KEY REFERENCES asset(id) ON DELETE CASCADE,
            width           integer NOT NULL,
            height          integer NOT NULL,
            dtype           varchar(32) NOT NULL,
            nodata          double precision,
            transform       jsonb NOT NULL DEFAULT '{}'::jsonb,
            overview_levels integer[] NOT NULL DEFAULT '{}'::integer[],
            compression     varchar(32),
            tile_size       integer
        )
        """
    )

    op.execute(
        """
        CREATE TABLE version_permission (
            dataset_version_id uuid NOT NULL REFERENCES dataset_version(id) ON DELETE CASCADE,
            action             varchar(24) NOT NULL,
            allowed            boolean NOT NULL,
            reason             text NOT NULL,
            decided_by         uuid,
            decided_at         timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (dataset_version_id, action),
            CONSTRAINT version_permission_action_valid CHECK (action IN (
                'internal_view','internal_analysis','public_view',
                'public_download','redistribution'))
        )
        """
    )

    op.execute(
        """
        CREATE TABLE dataset_region (
            dataset_id uuid NOT NULL REFERENCES dataset(id) ON DELETE CASCADE,
            region_id  uuid NOT NULL REFERENCES region(id) ON DELETE CASCADE,
            coverage   varchar(16) NOT NULL DEFAULT 'full',
            PRIMARY KEY (dataset_id, region_id),
            CONSTRAINT dataset_region_coverage_valid
                CHECK (coverage IN ('full','partial','tile_overlap'))
        )
        """
    )


def downgrade() -> None:
    for table in (
        "dataset_region",
        "version_permission",
        "raster_profile",
        "asset",
        "dataset_version",
        "dataset",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table}")
