"""Region tree with boundary status and analysis CRS.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE region (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            parent_id       uuid REFERENCES region(id) ON DELETE RESTRICT,
            level           varchar(16) NOT NULL,
            code            varchar(64),
            name            varchar(200) NOT NULL,
            name_local      varchar(200),
            geom            geometry(MultiPolygon, 4326),
            bbox            geometry(Polygon, 4326),
            analysis_srid   integer REFERENCES crs(srid),
            path            text,
            boundary_status varchar(16) NOT NULL DEFAULT 'none',
            valid_from      date,
            valid_to        date,
            is_current      boolean NOT NULL DEFAULT true,
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT region_level_valid CHECK (level IN (
                'country','division','district','upazila','city_thana','union','ward')),
            CONSTRAINT region_boundary_status_valid
                CHECK (boundary_status IN ('none','draft','verified'))
        )
        """
    )
    op.execute("CREATE INDEX ix_region_parent_id ON region (parent_id)")
    op.execute("CREATE INDEX ix_region_level ON region (level)")
    op.execute("CREATE UNIQUE INDEX uq_region_level_code ON region (level, code)")
    op.execute("CREATE INDEX ix_region_geom ON region USING gist (geom)")
    # Materialised path as text with a btree index. An ltree gist operator class
    # does not accept varchar, and the hierarchy is walked in the service layer.
    op.execute("CREATE INDEX ix_region_path ON region (path)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS region")
