"""Validation reports.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

RULE_CODES = (
    "CRS_MISSING",
    "CRS_UNKNOWN_SRID",
    "GEOM_INVALID",
    "GEOM_TYPE",
    "VERT_DATUM_MISSING",
    "PROJ_GRID_MISSING",
    "CHECKSUM_MISMATCH",
    "LICENCE_UNREVIEWED",
    "EXTENT_EMPTY",
)


def upgrade() -> None:
    codes = ", ".join(f"'{code}'" for code in RULE_CODES)
    op.execute(
        f"""
        CREATE TABLE validation_report (
            id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            dataset_version_id uuid NOT NULL REFERENCES dataset_version(id) ON DELETE CASCADE,
            asset_id           uuid REFERENCES asset(id) ON DELETE SET NULL,
            rule_code          varchar(64) NOT NULL,
            severity           varchar(16) NOT NULL,
            passed             boolean NOT NULL,
            message            text NOT NULL,
            detail             jsonb,
            run_id             uuid,
            created_at         timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT validation_report_severity_valid
                CHECK (severity IN ('blocking','warning','info')),
            CONSTRAINT validation_report_rule_code_valid CHECK (rule_code IN ({codes}))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_validation_report_version ON validation_report (dataset_version_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS validation_report")
