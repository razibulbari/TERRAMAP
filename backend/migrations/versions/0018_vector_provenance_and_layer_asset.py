"""Vector provenance backend and the asset a map layer renders.

Revision ID: 0018
Revises: 0017

Two changes:

- `postgis` becomes a valid processing backend, because a vector product is
  computed by PostGIS and its provenance must say so. The raster backends
  `numpy` and `rust` stay valid.
- `layer.asset_id` names the asset a map layer renders. Until now a layer had no
  link to the bytes it draws; the demonstration map needs one, and the
  map-layer data route must not guess.
"""

from __future__ import annotations

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE job DROP CONSTRAINT job_backend_valid")
    op.execute(
        "ALTER TABLE job ADD CONSTRAINT job_backend_valid "
        "CHECK (backend IN ('numpy','rust','postgis'))"
    )
    op.execute(
        "ALTER TABLE derived_product DROP CONSTRAINT derived_product_backend_valid"
    )
    op.execute(
        "ALTER TABLE derived_product ADD CONSTRAINT derived_product_backend_valid "
        "CHECK (backend IN ('numpy','rust','postgis'))"
    )
    op.execute(
        "ALTER TABLE layer ADD COLUMN asset_id uuid REFERENCES asset(id) ON DELETE RESTRICT"
    )
    op.execute("CREATE INDEX ix_layer_asset_id ON layer (asset_id) WHERE asset_id IS NOT NULL")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_layer_asset_id")
    op.execute("ALTER TABLE layer DROP COLUMN IF EXISTS asset_id")
    op.execute(
        "ALTER TABLE derived_product DROP CONSTRAINT derived_product_backend_valid"
    )
    op.execute(
        "ALTER TABLE derived_product ADD CONSTRAINT derived_product_backend_valid "
        "CHECK (backend IN ('numpy','rust'))"
    )
    op.execute("ALTER TABLE job DROP CONSTRAINT job_backend_valid")
    op.execute(
        "ALTER TABLE job ADD CONSTRAINT job_backend_valid CHECK (backend IN ('numpy','rust'))"
    )
