"""Vector processing, staging and derived vector products.

Revision ID: 0017
Revises: 0016

Mission 015 adds, without rewriting any existing row:

- `vector_source`, the staged, immutable-once-built PostGIS representation of a
  raw vector asset and one of its layers;
- `vector_source_feature`, the staged features with a GiST and a GIN index;
- `vector_profile`, the per-asset summary an adopted vector asset carries;
- the `vector_process` job type and `job.vector_source_id`;
- `derived_product.kind`, which separates raster from vector products, with the
  raster shape columns relaxed for vector outputs and the vector metadata
  columns added.

The vector product keeps using the Mission 014 adoption path: nothing here
creates a second adoption mechanism.
"""

from __future__ import annotations

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE vector_source (
            id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            asset_id          uuid NOT NULL REFERENCES asset(id) ON DELETE RESTRICT,
            layer_name        varchar(120),
            format            varchar(32) NOT NULL,
            crs_srid          integer NOT NULL REFERENCES crs(srid) ON DELETE RESTRICT,
            source_sha256     varchar(64) NOT NULL,
            feature_count     integer NOT NULL,
            geometry_types    jsonb NOT NULL DEFAULT '{}'::jsonb,
            attribute_schema  jsonb NOT NULL DEFAULT '[]'::jsonb,
            dimensions        jsonb NOT NULL DEFAULT '{}'::jsonb,
            validation        jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_by        uuid,
            created_at        timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT vector_source_feature_count_non_negative CHECK (feature_count >= 0),
            CONSTRAINT vector_source_sha256_shape CHECK (source_sha256 ~ '^[0-9a-f]{64}$')
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_vector_source_asset_layer "
        "ON vector_source (asset_id, coalesce(layer_name, ''))"
    )

    op.execute(
        """
        CREATE TABLE vector_source_feature (
            id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            source_id    uuid NOT NULL REFERENCES vector_source(id) ON DELETE CASCADE,
            feature_ref  varchar(120) NOT NULL,
            geom         geometry NOT NULL,
            properties   jsonb NOT NULL DEFAULT '{}'::jsonb,
            CONSTRAINT vector_source_feature_srid_known CHECK (ST_SRID(geom) > 0),
            CONSTRAINT vector_source_feature_two_dimensional CHECK (ST_NDims(geom) = 2)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_vector_source_feature_source "
        "ON vector_source_feature (source_id, feature_ref)"
    )
    op.execute(
        "CREATE INDEX ix_vector_source_feature_geom "
        "ON vector_source_feature USING gist (geom)"
    )
    op.execute(
        "CREATE INDEX ix_vector_source_feature_properties "
        "ON vector_source_feature USING gin (properties)"
    )

    op.execute(
        """
        CREATE TABLE vector_profile (
            asset_id         uuid PRIMARY KEY REFERENCES asset(id) ON DELETE CASCADE,
            feature_count    integer NOT NULL,
            geometry_types   jsonb NOT NULL DEFAULT '{}'::jsonb,
            attribute_schema jsonb NOT NULL DEFAULT '[]'::jsonb,
            layer_name       varchar(120),
            source_id        uuid REFERENCES vector_source(id) ON DELETE SET NULL
        )
        """
    )

    op.execute("ALTER TABLE job DROP CONSTRAINT job_type_valid")
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_type_valid CHECK (type IN (
            'register','fetch','validate','transform','tile','publish','analysis',
            'export','raster_process','vector_process'))
        """
    )
    op.execute(
        "ALTER TABLE job ADD COLUMN vector_source_id uuid "
        "REFERENCES vector_source(id) ON DELETE RESTRICT"
    )
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_vector_process_shape CHECK (
            type <> 'vector_process'
            OR (input_asset_id IS NOT NULL AND operation IS NOT NULL
                AND vector_source_id IS NOT NULL
                AND target_type = 'vector_source' AND target_id = vector_source_id))
        """
    )
    op.execute(
        "CREATE INDEX ix_job_vector_queue ON job (status, priority, created_at) "
        "WHERE type = 'vector_process'"
    )

    op.execute(
        """
        ALTER TABLE derived_product
            ADD COLUMN kind             varchar(12) NOT NULL DEFAULT 'raster',
            ADD COLUMN feature_count    integer,
            ADD COLUMN geometry_types   jsonb,
            ADD COLUMN attribute_schema jsonb,
            ADD COLUMN source_layer     varchar(120)
        """
    )
    op.execute(
        "ALTER TABLE derived_product "
        "ALTER COLUMN width DROP NOT NULL, "
        "ALTER COLUMN height DROP NOT NULL, "
        "ALTER COLUMN bands DROP NOT NULL, "
        "ALTER COLUMN dtype DROP NOT NULL"
    )
    op.execute(
        "ALTER TABLE derived_product DROP CONSTRAINT derived_product_shape_positive"
    )
    op.execute(
        "ALTER TABLE derived_product ADD CONSTRAINT derived_product_kind_valid "
        "CHECK (kind IN ('raster','vector'))"
    )
    op.execute(
        """
        ALTER TABLE derived_product ADD CONSTRAINT derived_product_shape CHECK (
            (kind = 'raster' AND width IS NOT NULL AND width > 0
             AND height IS NOT NULL AND height > 0
             AND bands IS NOT NULL AND bands > 0 AND dtype IS NOT NULL)
            OR (kind = 'vector' AND feature_count IS NOT NULL AND feature_count >= 0))
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE derived_product DROP CONSTRAINT derived_product_shape")
    op.execute("ALTER TABLE derived_product DROP CONSTRAINT derived_product_kind_valid")
    op.execute(
        "ALTER TABLE derived_product ADD CONSTRAINT derived_product_shape_positive "
        "CHECK (width > 0 AND height > 0 AND bands > 0)"
    )
    op.execute(
        """
        DELETE FROM derived_product WHERE kind = 'vector'
        """
    )
    op.execute(
        "ALTER TABLE derived_product "
        "ALTER COLUMN dtype SET NOT NULL, "
        "ALTER COLUMN bands SET NOT NULL, "
        "ALTER COLUMN height SET NOT NULL, "
        "ALTER COLUMN width SET NOT NULL"
    )
    op.execute(
        "ALTER TABLE derived_product "
        "DROP COLUMN IF EXISTS source_layer, DROP COLUMN IF EXISTS attribute_schema, "
        "DROP COLUMN IF EXISTS geometry_types, DROP COLUMN IF EXISTS feature_count, "
        "DROP COLUMN IF EXISTS kind"
    )

    op.execute("DROP INDEX IF EXISTS ix_job_vector_queue")
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS job_vector_process_shape")
    op.execute("ALTER TABLE job DROP COLUMN IF EXISTS vector_source_id")
    op.execute("ALTER TABLE job DROP CONSTRAINT job_type_valid")
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_type_valid CHECK (type IN (
            'register','fetch','validate','transform','tile','publish','analysis',
            'export','raster_process'))
        """
    )

    op.execute("DROP TABLE IF EXISTS vector_profile")
    op.execute("DROP TABLE IF EXISTS vector_source_feature")
    op.execute("DROP TABLE IF EXISTS vector_source")
