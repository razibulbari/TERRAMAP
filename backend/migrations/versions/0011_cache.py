"""Tile cache index. Bytes live on disk, never in the database (ADR-002).

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cache_entry (
            key                varchar(400) PRIMARY KEY,
            layer_id           uuid REFERENCES layer(id) ON DELETE CASCADE,
            dataset_version_id uuid REFERENCES dataset_version(id) ON DELETE CASCADE,
            style_id           uuid,
            bytes              bigint NOT NULL,
            created_at         timestamptz NOT NULL DEFAULT now(),
            last_hit_at        timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_cache_entry_last_hit ON cache_entry (last_hit_at)")
    op.execute("CREATE INDEX ix_cache_entry_layer ON cache_entry (layer_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS cache_entry")
