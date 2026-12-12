"""Append-only audit log.

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE audit_log (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            at          timestamptz NOT NULL DEFAULT now(),
            actor_id    uuid,
            action      varchar(80) NOT NULL,
            entity_type varchar(60) NOT NULL,
            entity_id   varchar(120),
            before      jsonb,
            after       jsonb,
            ip          varchar(64)
        )
        """
    )
    op.execute("CREATE INDEX ix_audit_log_at ON audit_log (at)")
    op.execute("CREATE INDEX ix_audit_log_entity ON audit_log (entity_type, entity_id)")
    op.execute("CREATE INDEX ix_audit_log_actor ON audit_log (actor_id)")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION terramap_audit_log_immutable()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_log_immutable
        BEFORE UPDATE OR DELETE ON audit_log
        FOR EACH ROW EXECUTE FUNCTION terramap_audit_log_immutable()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_immutable ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS terramap_audit_log_immutable()")
    op.execute("DROP TABLE IF EXISTS audit_log")
