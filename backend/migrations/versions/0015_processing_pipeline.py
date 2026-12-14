"""Processing pipeline: job lifecycle, derived products, provenance.

Revision ID: 0015
Revises: 0014

Extends the existing `job` and `job_run` tables instead of adding a parallel job
system (ADR-014). Adds:

- the `cancelling` state and the `raster_process` job type;
- progress, backend, ownership/lock, retry and completion columns;
- a trigger that keeps terminal job states immutable;
- `derived_product`, the record of every derived raster and its provenance.

Nothing here changes a bronze object or an existing catalogue row.
"""

from __future__ import annotations

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

TERMINAL = ("succeeded", "failed", "cancelled")


def upgrade() -> None:
    op.execute("ALTER TABLE job DROP CONSTRAINT job_type_valid")
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_type_valid CHECK (type IN (
            'register','fetch','validate','transform','tile','publish','analysis',
            'export','raster_process'))
        """
    )
    op.execute("ALTER TABLE job DROP CONSTRAINT job_status_valid")
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_status_valid CHECK (status IN (
            'queued','running','cancelling','succeeded','failed','cancelled'))
        """
    )
    op.execute("ALTER TABLE job ALTER COLUMN status SET DEFAULT 'queued'")

    op.execute(
        """
        ALTER TABLE job
            ADD COLUMN operation       varchar(40),
            ADD COLUMN input_asset_id  uuid REFERENCES asset(id) ON DELETE RESTRICT,
            ADD COLUMN backend         varchar(16) NOT NULL DEFAULT 'numpy',
            ADD COLUMN progress        smallint NOT NULL DEFAULT 0,
            ADD COLUMN max_attempts    smallint NOT NULL DEFAULT 3,
            ADD COLUMN cancel_requested_at timestamptz,
            ADD COLUMN started_at      timestamptz,
            ADD COLUMN finished_at     timestamptz,
            ADD COLUMN error_code      varchar(64),
            ADD COLUMN error_detail    text,
            ADD COLUMN locked_by       varchar(120),
            ADD COLUMN lock_expires_at timestamptz,
            ADD COLUMN result          jsonb
        """
    )
    op.execute(
        "ALTER TABLE job ADD CONSTRAINT job_backend_valid CHECK (backend IN ('numpy','rust'))"
    )
    op.execute(
        "ALTER TABLE job ADD CONSTRAINT job_progress_range CHECK (progress BETWEEN 0 AND 100)"
    )
    op.execute(
        "ALTER TABLE job ADD CONSTRAINT job_max_attempts_range CHECK (max_attempts BETWEEN 1 AND 9)"
    )
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_raster_process_shape CHECK (
            type <> 'raster_process'
            OR (input_asset_id IS NOT NULL AND operation IS NOT NULL
                AND target_type = 'asset' AND target_id = input_asset_id))
        """
    )
    op.execute(
        f"""
        ALTER TABLE job ADD CONSTRAINT job_terminal_completion CHECK (
            (status IN {TERMINAL}) = (finished_at IS NOT NULL))
        """
    )
    op.execute(
        "CREATE INDEX ix_job_processing_queue ON job (status, priority, created_at) "
        "WHERE type = 'raster_process'"
    )
    op.execute(
        "CREATE INDEX ix_job_input_asset_id ON job (input_asset_id) "
        "WHERE input_asset_id IS NOT NULL"
    )

    op.execute(
        "ALTER TABLE job_run ADD COLUMN backend varchar(16), ADD COLUMN metrics jsonb"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_job_run_attempt ON job_run (job_id, attempt)"
    )

    op.execute(
        """
        CREATE FUNCTION terramap_job_terminal_guard() RETURNS trigger AS $$
        BEGIN
            IF OLD.status IN ('succeeded','failed','cancelled')
               AND NEW.status IS DISTINCT FROM OLD.status THEN
                IF coalesce(current_setting('terramap.job_correction', true), 'off') <> 'on' THEN
                    RAISE EXCEPTION
                        'job % is terminal (%) and cannot move to %',
                        OLD.id, OLD.status, NEW.status
                        USING ERRCODE = 'check_violation',
                              HINT = 'an administrator correction sets terramap.job_correction = on';
                END IF;
            END IF;
            IF OLD.status IN ('succeeded','failed','cancelled')
               AND (NEW.finished_at IS DISTINCT FROM OLD.finished_at
                    OR NEW.result IS DISTINCT FROM OLD.result) THEN
                IF coalesce(current_setting('terramap.job_correction', true), 'off') <> 'on' THEN
                    RAISE EXCEPTION 'job % is terminal (%) and its result is immutable',
                        OLD.id, OLD.status
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER terramap_job_terminal_guard
        BEFORE UPDATE ON job
        FOR EACH ROW EXECUTE FUNCTION terramap_job_terminal_guard()
        """
    )

    op.execute(
        """
        CREATE TABLE derived_product (
            id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            job_id            uuid NOT NULL UNIQUE REFERENCES job(id) ON DELETE RESTRICT,
            source_asset_id   uuid NOT NULL REFERENCES asset(id) ON DELETE RESTRICT,
            operation         varchar(40) NOT NULL,
            operation_version varchar(16) NOT NULL,
            parameters        jsonb NOT NULL DEFAULT '{}'::jsonb,
            backend           varchar(16) NOT NULL,
            software_versions jsonb NOT NULL DEFAULT '{}'::jsonb,
            storage_key       varchar(600) NOT NULL UNIQUE,
            format            varchar(32) NOT NULL,
            sha256            varchar(64) NOT NULL,
            size_bytes        bigint NOT NULL,
            width             integer NOT NULL,
            height            integer NOT NULL,
            bands             smallint NOT NULL,
            dtype             varchar(16) NOT NULL,
            crs_srid          integer NOT NULL REFERENCES crs(srid) ON DELETE RESTRICT,
            nodata            double precision,
            validation        jsonb NOT NULL DEFAULT '{}'::jsonb,
            status            varchar(12) NOT NULL DEFAULT 'draft',
            created_by        uuid,
            created_at        timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT derived_product_backend_valid CHECK (backend IN ('numpy','rust')),
            CONSTRAINT derived_product_status_valid CHECK (status IN ('draft','discarded')),
            CONSTRAINT derived_product_size_positive CHECK (size_bytes > 0),
            CONSTRAINT derived_product_shape_positive CHECK (width > 0 AND height > 0 AND bands > 0),
            CONSTRAINT derived_product_sha256_shape CHECK (sha256 ~ '^[0-9a-f]{64}$'),
            CONSTRAINT derived_product_key_namespace CHECK (storage_key LIKE 'derived/%')
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_derived_product_source ON derived_product (source_asset_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS derived_product")
    op.execute("DROP TRIGGER IF EXISTS terramap_job_terminal_guard ON job")
    op.execute("DROP FUNCTION IF EXISTS terramap_job_terminal_guard()")
    op.execute("DROP INDEX IF EXISTS uq_job_run_attempt")
    op.execute("ALTER TABLE job_run DROP COLUMN IF EXISTS metrics")
    op.execute("ALTER TABLE job_run DROP COLUMN IF EXISTS backend")
    op.execute("DROP INDEX IF EXISTS ix_job_input_asset_id")
    op.execute("DROP INDEX IF EXISTS ix_job_processing_queue")
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS job_terminal_completion")
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS job_raster_process_shape")
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS job_max_attempts_range")
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS job_progress_range")
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS job_backend_valid")
    for column in (
        "result",
        "lock_expires_at",
        "locked_by",
        "error_detail",
        "error_code",
        "finished_at",
        "started_at",
        "cancel_requested_at",
        "max_attempts",
        "progress",
        "backend",
        "input_asset_id",
        "operation",
    ):
        op.execute(f"ALTER TABLE job DROP COLUMN IF EXISTS {column}")
    op.execute("ALTER TABLE job DROP CONSTRAINT job_terminal_completion")
    op.execute("ALTER TABLE job DROP CONSTRAINT job_status_valid")
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_status_valid CHECK (status IN (
            'queued','running','succeeded','failed','cancelled'))
        """
    )
    op.execute("ALTER TABLE job DROP CONSTRAINT job_type_valid")
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_type_valid CHECK (type IN (
            'register','fetch','validate','transform','tile','publish','analysis','export'))
        """
    )
