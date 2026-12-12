"""Vector features for published layers.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE vector_feature (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            layer_id        uuid NOT NULL REFERENCES layer(id) ON DELETE CASCADE,
            source_fid      varchar(120),
            geom            geometry(Geometry, 4326) NOT NULL,
            source_crs_srid integer REFERENCES crs(srid),
            properties      jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at      timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT vector_feature_geom_not_empty CHECK (NOT ST_IsEmpty(geom))
        )
        """
    )
    op.execute("CREATE INDEX ix_vector_feature_geom ON vector_feature USING gist (geom)")
    op.execute("CREATE INDEX ix_vector_feature_properties ON vector_feature USING gin (properties)")
    op.execute("CREATE INDEX ix_vector_feature_layer_id ON vector_feature (layer_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS vector_feature")
