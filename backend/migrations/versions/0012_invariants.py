"""Publication and preservation invariants.

Revision ID: 0012
Revises: 0011

Implements the rules from docs/phase-0-migration-plan.md section 2:
1. tile_mode = 'pmtiles' requires status = 'published' and a tileset row
2. public_immutable cache requires is_public
3. crs_srid is required once a version leaves draft/validating
4. bronze assets can be inserted once and never changed or removed
"""

from __future__ import annotations

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE layer
        ADD CONSTRAINT layer_public_cache_valid
        CHECK (cache_policy <> 'public_immutable' OR is_public)
        """
    )

    op.execute(
        """
        ALTER TABLE dataset_version
        ADD CONSTRAINT dataset_version_crs_required
        CHECK (status IN ('draft','validating','rejected') OR crs_srid IS NOT NULL)
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION terramap_layer_pmtiles_guard()
        RETURNS trigger AS $$
        BEGIN
            IF NEW.tile_mode = 'pmtiles' AND NEW.status = 'published' THEN
                IF NOT EXISTS (
                    SELECT 1 FROM layer_tileset t WHERE t.layer_id = NEW.id
                ) THEN
                    RAISE EXCEPTION
                        'layer % cannot be published with tile_mode=pmtiles before a tileset exists',
                        NEW.slug;
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_layer_pmtiles_guard
        BEFORE INSERT OR UPDATE ON layer
        FOR EACH ROW EXECUTE FUNCTION terramap_layer_pmtiles_guard()
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION terramap_bronze_asset_guard()
        RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.storage_key LIKE 'bronze/%' THEN
                    RAISE EXCEPTION 'bronze assets are immutable and cannot be deleted';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.storage_key LIKE 'bronze/%' THEN
                RAISE EXCEPTION 'bronze assets are immutable and cannot be updated';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_bronze_asset_guard
        BEFORE UPDATE OR DELETE ON asset
        FOR EACH ROW EXECUTE FUNCTION terramap_bronze_asset_guard()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_bronze_asset_guard ON asset")
    op.execute("DROP FUNCTION IF EXISTS terramap_bronze_asset_guard()")
    op.execute("DROP TRIGGER IF EXISTS trg_layer_pmtiles_guard ON layer")
    op.execute("DROP FUNCTION IF EXISTS terramap_layer_pmtiles_guard()")
    op.execute("ALTER TABLE dataset_version DROP CONSTRAINT IF EXISTS dataset_version_crs_required")
    op.execute("ALTER TABLE layer DROP CONSTRAINT IF EXISTS layer_public_cache_valid")
