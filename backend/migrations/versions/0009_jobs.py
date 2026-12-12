"""Jobs, job runs and the lineage graph.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE job (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            type            varchar(16) NOT NULL,
            target_type     varchar(40) NOT NULL,
            target_id       uuid,
            params          jsonb NOT NULL DEFAULT '{}'::jsonb,
            priority        smallint NOT NULL DEFAULT 100,
            status          varchar(16) NOT NULL DEFAULT 'queued',
            requested_by    uuid,
            attempts        integer NOT NULL DEFAULT 0,
            idempotency_key varchar(120) UNIQUE,
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT job_type_valid CHECK (type IN (
                'register','fetch','validate','transform','tile','publish','analysis','export')),
            CONSTRAINT job_status_valid CHECK (status IN (
                'queued','running','succeeded','failed','cancelled'))
        )
        """
    )
    op.execute("CREATE INDEX ix_job_status ON job (status, priority)")

    op.execute(
        """
        CREATE TABLE job_run (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            job_id       uuid NOT NULL REFERENCES job(id) ON DELETE CASCADE,
            attempt      integer NOT NULL DEFAULT 1,
            started_at   timestamptz NOT NULL DEFAULT now(),
            finished_at  timestamptz,
            log_key      varchar(600),
            error_code   varchar(64),
            error_detail text,
            env_snapshot jsonb
        )
        """
    )
    op.execute("CREATE INDEX ix_job_run_job_id ON job_run (job_id)")

    op.execute(
        """
        CREATE TABLE lineage (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            child_type     varchar(40) NOT NULL,
            child_id       uuid NOT NULL,
            parent_type    varchar(40) NOT NULL,
            parent_id      uuid NOT NULL,
            relation       varchar(24) NOT NULL,
            job_run_id     uuid REFERENCES job_run(id) ON DELETE SET NULL,
            transform_note text,
            created_at     timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT lineage_relation_valid CHECK (relation IN (
                'derived_from','validated_by','tiled_from',
                'aggregated_from','reprojected_from','clipped_to'))
        )
        """
    )
    op.execute("CREATE INDEX ix_lineage_child ON lineage (child_type, child_id)")
    op.execute("CREATE INDEX ix_lineage_parent ON lineage (parent_type, parent_id)")


def downgrade() -> None:
    for table in ("lineage", "job_run", "job"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
