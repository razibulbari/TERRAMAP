"""Pilot candidate review, structured licence evidence and ingestion provenance.

Revision ID: 0021
Revises: 0020

Mission 025 adds:

- `licence_review_evidence`: multiple structured, cited evidence records per
  licence, kept separate from the curator's review decision;
- `pilot_candidate`: a qualified candidate package registered before an
  admission is requested, carrying the exact bytes, extent, actions and
  technical checks;
- `pilot_admission.candidate_id`: binds an admission to its candidate;
- `dataset_version.pilot_admission_id`: records which admission authorised an
  ingested version.

Existing rows are preserved. Downgrade removes only the objects added here.
"""

from __future__ import annotations

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE licence_review_evidence (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            license_id uuid NOT NULL REFERENCES license(id) ON DELETE CASCADE,
            topic varchar(64) NOT NULL,
            title varchar(200) NOT NULL,
            source_url varchar(1000) NOT NULL,
            accessed_on date NOT NULL,
            finding text NOT NULL,
            supports jsonb NOT NULL DEFAULT '[]'::jsonb,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT licence_review_evidence_supports_array CHECK (jsonb_typeof(supports) = 'array')
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_licence_review_evidence_license ON licence_review_evidence (license_id)"
    )

    op.execute(
        """
        CREATE TABLE pilot_candidate (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            source_id varchar(120) NOT NULL,
            provider varchar(200) NOT NULL,
            dataset_slug varchar(120) NOT NULL,
            version_label varchar(40) NOT NULL,
            licence_code varchar(64) NOT NULL,
            expected_sha256 varchar(64) NOT NULL,
            file_size_bytes bigint NOT NULL,
            source_url varchar(1000) NOT NULL,
            observation_start date,
            observation_end date,
            observation_precision varchar(8) NOT NULL DEFAULT 'unknown',
            bbox_west double precision NOT NULL,
            bbox_south double precision NOT NULL,
            bbox_east double precision NOT NULL,
            bbox_north double precision NOT NULL,
            allowed_actions jsonb NOT NULL DEFAULT '[]'::jsonb,
            qualification_evidence varchar(1000),
            evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
            technical_status varchar(16) NOT NULL DEFAULT 'pending',
            technical_checked_at timestamptz,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pilot_candidate_technical_status_valid
                CHECK (technical_status IN ('pending','qualified','failed')),
            CONSTRAINT pilot_candidate_sha256_shape
                CHECK (expected_sha256 ~ '^[0-9a-f]{64}$'),
            CONSTRAINT pilot_candidate_size_positive CHECK (file_size_bytes > 0),
            CONSTRAINT pilot_candidate_actions_array
                CHECK (jsonb_typeof(allowed_actions) = 'array'),
            CONSTRAINT pilot_candidate_evidence_object
                CHECK (jsonb_typeof(evidence) = 'object'),
            CONSTRAINT pilot_candidate_bbox_valid CHECK (
                -180 <= bbox_west AND bbox_west < bbox_east AND bbox_east <= 180
                AND -90 <= bbox_south AND bbox_south < bbox_north AND bbox_north <= 90
            ),
            CONSTRAINT uq_pilot_candidate_dataset_version
                UNIQUE (dataset_slug, version_label)
        )
        """
    )
    op.execute("CREATE INDEX ix_pilot_candidate_status ON pilot_candidate (technical_status)")
    op.execute("CREATE INDEX ix_pilot_candidate_source ON pilot_candidate (source_id)")

    op.execute(
        "ALTER TABLE pilot_admission ADD COLUMN candidate_id uuid "
        "REFERENCES pilot_candidate(id) ON DELETE SET NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_pilot_admission_candidate ON pilot_admission (candidate_id) "
        "WHERE candidate_id IS NOT NULL"
    )

    op.execute(
        "ALTER TABLE dataset_version ADD COLUMN pilot_admission_id uuid "
        "REFERENCES pilot_admission(id) ON DELETE SET NULL"
    )
    op.execute(
        "CREATE INDEX ix_dataset_version_pilot_admission "
        "ON dataset_version (pilot_admission_id) WHERE pilot_admission_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_dataset_version_pilot_admission")
    op.execute("ALTER TABLE dataset_version DROP COLUMN IF EXISTS pilot_admission_id")
    op.execute("DROP INDEX IF EXISTS uq_pilot_admission_candidate")
    op.execute("ALTER TABLE pilot_admission DROP COLUMN IF EXISTS candidate_id")
    op.execute("DROP INDEX IF EXISTS ix_pilot_candidate_source")
    op.execute("DROP INDEX IF EXISTS ix_pilot_candidate_status")
    op.execute("DROP TABLE IF EXISTS pilot_candidate")
    op.execute("DROP INDEX IF EXISTS ix_licence_review_evidence_license")
    op.execute("DROP TABLE IF EXISTS licence_review_evidence")
