"""Derived-product adoption and version integrity.

Revision ID: 0016
Revises: 0015

Mission 014 adds:

- `derived_adoption`, the explicit link between a validated derived product and
  the dataset-version asset created from it;
- writer metadata on `derived_product` (origin, pixel size, compression) so an
  adopted asset can carry a complete raster profile;
- guards that make a published dataset version immutable and stop an asset from
  being inserted into it;
- a guard that only a succeeded, validated product can be adopted into a draft
  version;
- the `DERIVED_` rule-code namespace.

No existing row is rewritten. Downgrade removes only what this revision added.
"""

from __future__ import annotations

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

NAMESPACE_PATTERN = "^(VECTOR|RASTER|INGEST|INTEGRITY|PIPELINE|DERIVED)_[A-Z][A-Z0-9_]{2,57}$"


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE derived_product
            ADD COLUMN origin_x      double precision,
            ADD COLUMN origin_y      double precision,
            ADD COLUMN pixel_size_x  double precision,
            ADD COLUMN pixel_size_y  double precision,
            ADD COLUMN compression   varchar(16) NOT NULL DEFAULT 'NONE'
        """
    )

    op.execute(
        """
        CREATE TABLE derived_adoption (
            id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            product_id           uuid NOT NULL UNIQUE REFERENCES derived_product(id) ON DELETE RESTRICT,
            asset_id             uuid NOT NULL UNIQUE REFERENCES asset(id) ON DELETE RESTRICT,
            destination_version_id uuid NOT NULL REFERENCES dataset_version(id) ON DELETE RESTRICT,
            validation_run_id    uuid,
            note                 text,
            adopted_by           uuid,
            adopted_at           timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_derived_adoption_version ON derived_adoption (destination_version_id)"
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION terramap_published_version_guard()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'published'
               AND coalesce(current_setting('terramap.version_correction', true), 'off') <> 'on'
            THEN
                RAISE EXCEPTION
                    'dataset_version % is published and immutable', OLD.id
                    USING ERRCODE = 'check_violation',
                          HINT = 'a correction sets terramap.version_correction = on; otherwise create a new version';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_published_version_guard
        BEFORE UPDATE OR DELETE ON dataset_version
        FOR EACH ROW EXECUTE FUNCTION terramap_published_version_guard()
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION terramap_asset_version_guard()
        RETURNS trigger AS $$
        DECLARE
            target_version uuid;
            target_status  varchar(16);
        BEGIN
            IF TG_OP = 'DELETE' THEN
                target_version := OLD.dataset_version_id;
            ELSE
                target_version := NEW.dataset_version_id;
            END IF;
            SELECT status INTO target_status FROM dataset_version WHERE id = target_version;
            IF target_status = 'published'
               AND coalesce(current_setting('terramap.version_correction', true), 'off') <> 'on'
            THEN
                RAISE EXCEPTION
                    'dataset_version % is published; its assets cannot change', target_version
                    USING ERRCODE = 'check_violation';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_asset_version_guard
        BEFORE INSERT OR UPDATE OR DELETE ON asset
        FOR EACH ROW EXECUTE FUNCTION terramap_asset_version_guard()
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION terramap_derived_adoption_guard()
        RETURNS trigger AS $$
        DECLARE
            asset_role     varchar(16);
            asset_version  uuid;
            version_status varchar(16);
            job_status     varchar(16);
            validated      boolean;
        BEGIN
            SELECT role, dataset_version_id INTO asset_role, asset_version
            FROM asset WHERE id = NEW.asset_id;
            IF asset_role IS DISTINCT FROM 'derived' THEN
                RAISE EXCEPTION 'an adopted asset must have role derived'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF asset_version IS DISTINCT FROM NEW.destination_version_id THEN
                RAISE EXCEPTION 'the adopted asset must belong to the destination version'
                    USING ERRCODE = 'check_violation';
            END IF;
            SELECT status INTO version_status FROM dataset_version
            WHERE id = NEW.destination_version_id;
            IF version_status IS DISTINCT FROM 'draft' THEN
                RAISE EXCEPTION
                    'adoption needs a draft dataset version, not %', version_status
                    USING ERRCODE = 'check_violation';
            END IF;
            SELECT j.status, (p.validation->>'passed')::boolean
            INTO job_status, validated
            FROM derived_product p JOIN job j ON j.id = p.job_id
            WHERE p.id = NEW.product_id;
            IF job_status IS DISTINCT FROM 'succeeded' THEN
                RAISE EXCEPTION 'only a succeeded processing job can be adopted'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF validated IS DISTINCT FROM true THEN
                RAISE EXCEPTION 'only a validated derived product can be adopted'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_derived_adoption_guard
        BEFORE INSERT ON derived_adoption
        FOR EACH ROW EXECUTE FUNCTION terramap_derived_adoption_guard()
        """
    )

    op.execute("ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid")
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code ~ '{NAMESPACE_PATTERN}' OR rule_code IN ("
        "'CRS_MISSING','CRS_UNKNOWN_SRID','GEOM_INVALID','GEOM_TYPE','VERT_DATUM_MISSING',"
        "'PROJ_GRID_MISSING','CHECKSUM_MISMATCH','LICENCE_UNREVIEWED','EXTENT_EMPTY'))"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_derived_adoption_guard ON derived_adoption")
    op.execute("DROP FUNCTION IF EXISTS terramap_derived_adoption_guard()")
    op.execute("DROP TRIGGER IF EXISTS trg_asset_version_guard ON asset")
    op.execute("DROP FUNCTION IF EXISTS terramap_asset_version_guard()")
    op.execute("DROP TRIGGER IF EXISTS trg_published_version_guard ON dataset_version")
    op.execute("DROP FUNCTION IF EXISTS terramap_published_version_guard()")
    op.execute("DROP TABLE IF EXISTS derived_adoption")
    op.execute(
        "ALTER TABLE derived_product "
        "DROP COLUMN IF EXISTS compression, DROP COLUMN IF EXISTS pixel_size_y, "
        "DROP COLUMN IF EXISTS pixel_size_x, DROP COLUMN IF EXISTS origin_y, "
        "DROP COLUMN IF EXISTS origin_x"
    )
    op.execute("ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid")
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        "CHECK (rule_code ~ '^(VECTOR|RASTER|INGEST|INTEGRITY|PIPELINE)_[A-Z][A-Z0-9_]{2,57}$' "
        "OR rule_code IN ('CRS_MISSING','CRS_UNKNOWN_SRID','GEOM_INVALID','GEOM_TYPE',"
        "'VERT_DATUM_MISSING','PROJ_GRID_MISSING','CHECKSUM_MISMATCH','LICENCE_UNREVIEWED',"
        "'EXTENT_EMPTY'))"
    )
