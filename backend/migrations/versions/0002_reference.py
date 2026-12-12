"""Reference data: CRS registry, publishers, licences, PROJ grids, settings.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE crs (
            srid            integer PRIMARY KEY,
            authority       varchar(32)  NOT NULL,
            name            varchar(200) NOT NULL,
            proj4           text,
            wkt             text,
            is_geographic   boolean NOT NULL DEFAULT false,
            is_compound     boolean NOT NULL DEFAULT false,
            axis_order      varchar(16),
            unit            varchar(32),
            vertical_srid   integer,
            vertical_datum  varchar(32),
            created_at      timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE publisher (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name        varchar(200) NOT NULL UNIQUE,
            acronym     varchar(32),
            url         varchar(500),
            contact     varchar(300),
            country_iso varchar(2),
            created_at  timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE license (
            id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            code                 varchar(64) NOT NULL UNIQUE,
            name                 varchar(200) NOT NULL,
            source_string        text,
            version_label        varchar(32),
            url                  varchar(500),
            attribution_required boolean NOT NULL DEFAULT true,
            share_alike          boolean NOT NULL DEFAULT false,
            notes                text,
            review_status        varchar(16) NOT NULL DEFAULT 'unreviewed',
            reviewed_by          uuid,
            reviewed_at          timestamptz,
            created_at           timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT license_review_status_valid
                CHECK (review_status IN ('unreviewed','under_review','approved','rejected'))
        )
        """
    )

    op.execute(
        """
        CREATE TABLE license_permission (
            license_id     uuid NOT NULL REFERENCES license(id) ON DELETE CASCADE,
            action         varchar(24) NOT NULL,
            allowed        boolean NOT NULL DEFAULT false,
            condition_text text,
            decided_by     uuid,
            decided_at     timestamptz,
            PRIMARY KEY (license_id, action),
            CONSTRAINT license_permission_action_valid CHECK (action IN (
                'internal_view','internal_analysis','public_view',
                'public_download','redistribution'))
        )
        """
    )

    op.execute(
        """
        CREATE TABLE proj_grid (
            id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name       varchar(120) NOT NULL UNIQUE,
            purpose    varchar(200),
            installed  boolean NOT NULL DEFAULT false,
            checksum   varchar(128),
            version    varchar(64),
            licence    varchar(120),
            checked_at timestamptz,
            checked_by uuid
        )
        """
    )

    op.execute(
        """
        CREATE TABLE datum_transform (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            source_srid  integer NOT NULL,
            target_srid  integer NOT NULL,
            pipeline     text NOT NULL,
            proj_version varchar(32),
            grid_ids     uuid[] NOT NULL DEFAULT '{}'::uuid[],
            verified     boolean NOT NULL DEFAULT false,
            verified_by  uuid,
            verified_at  timestamptz,
            notes        text
        )
        """
    )

    op.execute(
        """
        CREATE TABLE settings (
            key        varchar(120) PRIMARY KEY,
            value      jsonb NOT NULL,
            scope      varchar(16) NOT NULL DEFAULT 'system',
            changed_by uuid,
            changed_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT settings_scope_valid CHECK (scope IN ('system','region'))
        )
        """
    )


def downgrade() -> None:
    for table in (
        "settings",
        "datum_transform",
        "proj_grid",
        "license_permission",
        "license",
        "publisher",
        "crs",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table}")
