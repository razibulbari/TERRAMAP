"""Publication: styles, layers, frames, tilesets, STAC items.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE style (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name           varchar(120) NOT NULL,
            maplibre_style jsonb NOT NULL,
            legend         jsonb,
            version        integer NOT NULL DEFAULT 1,
            parent_id      uuid REFERENCES style(id) ON DELETE SET NULL,
            created_at     timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE layer (
            id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            slug             varchar(120) NOT NULL UNIQUE,
            title            varchar(300) NOT NULL,
            dataset_id       uuid NOT NULL REFERENCES dataset(id) ON DELETE RESTRICT,
            kind             varchar(8) NOT NULL,
            geometry_type    varchar(40),
            default_style_id uuid REFERENCES style(id) ON DELETE SET NULL,
            tile_mode        varchar(12) NOT NULL DEFAULT 'on_demand',
            tile_format      varchar(8) NOT NULL DEFAULT 'mvt',
            cache_policy     varchar(20) NOT NULL DEFAULT 'private_no_store',
            min_zoom         integer NOT NULL DEFAULT 0,
            max_zoom         integer NOT NULL DEFAULT 18,
            time_enabled     boolean NOT NULL DEFAULT false,
            is_public        boolean NOT NULL DEFAULT false,
            display_order    integer NOT NULL DEFAULT 0,
            status           varchar(12) NOT NULL DEFAULT 'draft',
            deleted_at       timestamptz,
            created_at       timestamptz NOT NULL DEFAULT now(),
            updated_at       timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT layer_kind_valid CHECK (kind IN ('raster','vector')),
            CONSTRAINT layer_tile_mode_valid
                CHECK (tile_mode IN ('pmtiles','on_demand','dynamic')),
            CONSTRAINT layer_tile_format_valid CHECK (tile_format IN ('png','webp','mvt')),
            CONSTRAINT layer_cache_policy_valid
                CHECK (cache_policy IN ('public_immutable','private_no_store')),
            CONSTRAINT layer_status_valid CHECK (status IN ('draft','published','deprecated')),
            CONSTRAINT layer_zoom_range_valid
                CHECK (min_zoom >= 0 AND max_zoom <= 24 AND min_zoom <= max_zoom)
        )
        """
    )
    op.execute("CREATE INDEX ix_layer_dataset_id ON layer (dataset_id)")

    op.execute(
        """
        CREATE TABLE layer_frame (
            id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            layer_id           uuid NOT NULL REFERENCES layer(id) ON DELETE CASCADE,
            dataset_version_id uuid NOT NULL REFERENCES dataset_version(id) ON DELETE RESTRICT,
            frame_time         timestamptz NOT NULL,
            label              varchar(120)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_layer_frame_time ON layer_frame (layer_id, frame_time)"
    )

    op.execute(
        """
        CREATE TABLE layer_tileset (
            id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            layer_id           uuid NOT NULL REFERENCES layer(id) ON DELETE CASCADE,
            dataset_version_id uuid NOT NULL REFERENCES dataset_version(id) ON DELETE RESTRICT,
            asset_id           uuid NOT NULL REFERENCES asset(id) ON DELETE RESTRICT,
            min_zoom           integer NOT NULL,
            max_zoom           integer NOT NULL,
            bbox               geometry(Polygon, 4326),
            feature_count      bigint,
            built_at           timestamptz NOT NULL DEFAULT now(),
            checksum           varchar(64) NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX ix_layer_tileset_layer_id ON layer_tileset (layer_id)")

    op.execute(
        """
        CREATE TABLE layer_region (
            layer_id      uuid NOT NULL REFERENCES layer(id) ON DELETE CASCADE,
            region_id     uuid NOT NULL REFERENCES region(id) ON DELETE CASCADE,
            coverage_note text,
            PRIMARY KEY (layer_id, region_id)
        )
        """
    )

    op.execute(
        """
        CREATE TABLE stac_item (
            dataset_version_id uuid PRIMARY KEY
                REFERENCES dataset_version(id) ON DELETE CASCADE,
            item_json          jsonb NOT NULL,
            collection_id      varchar(120),
            generated_at       timestamptz NOT NULL DEFAULT now(),
            stac_version       varchar(12) NOT NULL DEFAULT '1.1.0',
            extensions         text[] NOT NULL DEFAULT '{}'::text[],
            warnings           jsonb
        )
        """
    )


def downgrade() -> None:
    for table in ("stac_item", "layer_region", "layer_tileset", "layer_frame", "layer", "style"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
