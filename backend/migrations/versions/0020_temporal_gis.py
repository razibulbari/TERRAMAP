"""Temporal GIS metadata, temporal jobs and default-deny pilot admission.

Revision ID: 0020
Revises: 0019

Mission 024 adds:

- explicit temporal metadata fields on `dataset_version` (`temporal_kind`,
  `ingested_at`, `processed_at`, `revised_at`) while keeping observation,
  publication and acquisition dates separate;
- a `temporal_process` job type and `temporal_table` derived-product kind;
- secondary structured-result fields on `derived_product` for raster temporal
  jobs that also write a JSON result;
- the default-deny `pilot_admission` table used by the ingestion pipeline to
  admit exactly one qualified real dataset version by checksum and bbox.

Existing rows are preserved. Downgrade removes only the objects this revision
adds; it deletes temporal products and jobs that could not exist before it.
"""

from __future__ import annotations

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

LEGACY_RULE_CODES = (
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

PIPELINE_RULE_CODES = (
    "INGEST_SYNTHETIC_ONLY",
    "INGEST_SLUG_FORMAT",
    "INGEST_DOMAIN_VALID",
    "INGEST_FORMAT_SUPPORTED",
    "INGEST_SOURCE_LOCAL",
    "INGEST_SOURCE_SIZE",
    "INGEST_LICENCE_DECLARED",
    "INTEGRITY_OBJECT_PRESENT",
    "INTEGRITY_SHA256_MATCHES_STORED",
    "INTEGRITY_SHA256_MATCHES_SOURCE",
    "INTEGRITY_IMMUTABLE_NAMESPACE",
    "PIPELINE_CRS_TRANSFORM_PLANNED",
    "PIPELINE_CRS_DECLARATION_AGREES",
    "PIPELINE_RASTER_CRS_TRANSFORM_PLANNED",
    "PIPELINE_RASTER_EXTENT",
    "PIPELINE_REPAIR_REPORT",
    "PIPELINE_NORMALISED_FEATURES",
    "PIPELINE_NORMALISED_GEOMETRY_VALID",
    "PIPELINE_NORMALISATION",
    "VECTOR_HAS_FEATURES",
    "VECTOR_CRS_DECLARED",
    "VECTOR_CRS_IDENTIFIED",
    "VECTOR_CRS_MATCHES_EXPECTATION",
    "VECTOR_GEOMETRY_PRESENT",
    "VECTOR_GEOMETRY_NON_EMPTY",
    "VECTOR_GEOMETRY_TYPE",
    "VECTOR_GEOMETRY_FAMILY",
    "VECTOR_GEOMETRY_VALID",
    "VECTOR_DUPLICATE_GEOMETRY",
    "VECTOR_DUPLICATE_FEATURE",
    "VECTOR_PROPERTIES_READABLE",
    "VECTOR_EXTENT_WITHIN_CRS_AREA",
    "VECTOR_LAYER_SELECTED",
    "VECTOR_DIMENSION_Z",
    "VECTOR_DIMENSION_M",
    "RASTER_DIMENSIONS",
    "RASTER_GEOREFERENCED",
    "RASTER_CRS_DECLARED",
    "RASTER_CRS_IDENTIFIED",
    "RASTER_VERTICAL_REFERENCE",
    "RASTER_MODEL_TYPE",
    "RASTER_NODATA_DECLARED",
    "RASTER_TILED",
    "RASTER_HAS_OVERVIEWS",
    "RASTER_COMPRESSION",
    "RASTER_COG_STRUCTURE",
    "VERSION_ASSET_MANIFEST",
    "VERSION_ASSETS_COMPLETE",
    "VERSION_ASSET_QUALIFICATION",
    "VERSION_ASSET_CHECKSUMS",
    "VERSION_ASSET_CRS_CONSISTENT",
    "VERSION_ASSET_PRODUCT_CONSISTENT",
    "VERSION_TILE_OVERLAP",
    "VERSION_ASSET_COVERAGE",
)

PILOT_RULE_CODES = (
    "PILOT_ADMISSION_REQUIRED",
    "PILOT_ADMISSION_MATCH",
    "PILOT_ADMISSION_APPROVED",
    "PILOT_SUBSET_APPROVED",
)

RULE_CODES = LEGACY_RULE_CODES + PIPELINE_RULE_CODES + PILOT_RULE_CODES
OLD_NAMESPACE_PATTERN = (
    "^(VECTOR|RASTER|INGEST|INTEGRITY|PIPELINE|DERIVED|VERSION)_[A-Z][A-Z0-9_]{2,57}$"
)
NAMESPACE_PATTERN = (
    "^(VECTOR|RASTER|INGEST|INTEGRITY|PIPELINE|DERIVED|VERSION|PILOT|TEMPORAL)_"
    "[A-Z][A-Z0-9_]{2,57}$"
)


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE dataset_version
            ADD COLUMN temporal_kind varchar(16) NOT NULL DEFAULT 'unknown',
            ADD COLUMN ingested_at   timestamptz,
            ADD COLUMN processed_at  timestamptz,
            ADD COLUMN revised_at    timestamptz
        """
    )
    op.execute(
        "ALTER TABLE dataset_version ADD CONSTRAINT dataset_version_temporal_kind_valid "
        "CHECK (temporal_kind IN ('instant','interval','unknown'))"
    )
    op.execute(
        "ALTER TABLE dataset_version ADD CONSTRAINT dataset_version_observation_order "
        "CHECK (observation_end IS NULL OR observation_start IS NULL "
        "OR observation_end >= observation_start)"
    )

    op.execute(
        """
        CREATE TABLE pilot_admission (
            id                         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            source_id                  varchar(120) NOT NULL,
            provider                   varchar(200) NOT NULL,
            dataset_slug               varchar(120) NOT NULL,
            version_label              varchar(40) NOT NULL,
            licence_code               varchar(64) NOT NULL,
            expected_sha256            varchar(64) NOT NULL,
            file_size_bytes            bigint NOT NULL,
            source_url                 varchar(1000) NOT NULL,
            observation_start          date,
            observation_end            date,
            observation_precision      varchar(8) NOT NULL DEFAULT 'unknown',
            bbox_west                  double precision NOT NULL,
            bbox_south                 double precision NOT NULL,
            bbox_east                  double precision NOT NULL,
            bbox_north                 double precision NOT NULL,
            allowed_actions            jsonb NOT NULL DEFAULT '[]'::jsonb,
            status                     varchar(16) NOT NULL DEFAULT 'pending',
            requested_by               uuid,
            requested_at               timestamptz NOT NULL DEFAULT now(),
            decided_by                 uuid,
            decided_at                 timestamptz,
            decision_note              text,
            qualification_evidence     varchar(1000),
            created_at                 timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pilot_admission_sha256_shape
                CHECK (expected_sha256 ~ '^[0-9a-f]{64}$'),
            CONSTRAINT pilot_admission_size_positive CHECK (file_size_bytes > 0),
            CONSTRAINT pilot_admission_bbox_valid CHECK (
                -180 <= bbox_west AND bbox_west < bbox_east AND bbox_east <= 180
                AND -90 <= bbox_south AND bbox_south < bbox_north AND bbox_north <= 90
            ),
            CONSTRAINT pilot_admission_status_valid
                CHECK (status IN ('pending','approved','rejected','revoked')),
            CONSTRAINT pilot_admission_unique_target
                UNIQUE (dataset_slug, version_label)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_pilot_admission_status ON pilot_admission (status)"
    )
    op.execute(
        "CREATE INDEX ix_pilot_admission_source ON pilot_admission (source_id)"
    )

    op.execute("ALTER TABLE job DROP CONSTRAINT job_type_valid")
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_type_valid CHECK (type IN (
            'register','fetch','validate','transform','tile','publish','analysis',
            'export','raster_process','vector_process','temporal_process'))
        """
    )
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_temporal_process_shape CHECK (
            type <> 'temporal_process'
            OR (input_asset_id IS NOT NULL AND operation IS NOT NULL
                AND target_type = 'asset' AND target_id = input_asset_id))
        """
    )
    op.execute(
        "CREATE INDEX ix_job_temporal_queue ON job (status, priority, created_at) "
        "WHERE type = 'temporal_process'"
    )

    op.execute("ALTER TABLE derived_product ALTER COLUMN kind TYPE varchar(20)")
    op.execute("ALTER TABLE derived_product DROP CONSTRAINT derived_product_kind_valid")
    op.execute(
        "ALTER TABLE derived_product ADD CONSTRAINT derived_product_kind_valid "
        "CHECK (kind IN ('raster','vector','temporal_table'))"
    )
    op.execute("ALTER TABLE derived_product DROP CONSTRAINT derived_product_shape")
    op.execute(
        """
        ALTER TABLE derived_product ADD CONSTRAINT derived_product_shape CHECK (
            (kind = 'raster' AND width IS NOT NULL AND width > 0
             AND height IS NOT NULL AND height > 0
             AND bands IS NOT NULL AND bands > 0 AND dtype IS NOT NULL)
            OR (kind = 'vector' AND feature_count IS NOT NULL AND feature_count >= 0)
            OR (kind = 'temporal_table')
        )
        """
    )
    op.execute(
        """
        ALTER TABLE derived_product
            ADD COLUMN result_storage_key varchar(600),
            ADD COLUMN result_sha256      varchar(64),
            ADD COLUMN result_size_bytes  bigint
        """
    )

    codes = ", ".join(f"'{code}'" for code in RULE_CODES)
    op.execute("ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid")
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code IN ({codes}) OR rule_code ~ '{NAMESPACE_PATTERN}')"
    )


def downgrade() -> None:
    old_codes = ", ".join(f"'{code}'" for code in LEGACY_RULE_CODES + PIPELINE_RULE_CODES)
    op.execute("DELETE FROM validation_report WHERE rule_code ~ '^PILOT_'")
    op.execute("ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid")
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code IN ({old_codes}) OR rule_code ~ '{OLD_NAMESPACE_PATTERN}')"
    )

    op.execute(
        "DELETE FROM lineage WHERE child_type = 'derived_product' AND child_id IN "
        "(SELECT id FROM derived_product WHERE kind = 'temporal_table' OR job_id IN "
        "(SELECT id FROM job WHERE type = 'temporal_process'))"
    )
    op.execute(
        "DELETE FROM derived_product WHERE kind = 'temporal_table' OR job_id IN "
        "(SELECT id FROM job WHERE type = 'temporal_process')"
    )
    op.execute("DELETE FROM job WHERE type = 'temporal_process'")

    op.execute(
        "ALTER TABLE derived_product "
        "DROP COLUMN IF EXISTS result_size_bytes, "
        "DROP COLUMN IF EXISTS result_sha256, "
        "DROP COLUMN IF EXISTS result_storage_key"
    )
    op.execute("ALTER TABLE derived_product DROP CONSTRAINT derived_product_shape")
    op.execute(
        """
        ALTER TABLE derived_product ADD CONSTRAINT derived_product_shape CHECK (
            (kind = 'raster' AND width IS NOT NULL AND width > 0
             AND height IS NOT NULL AND height > 0
             AND bands IS NOT NULL AND bands > 0 AND dtype IS NOT NULL)
            OR (kind = 'vector' AND feature_count IS NOT NULL AND feature_count >= 0))
        """
    )
    op.execute("ALTER TABLE derived_product DROP CONSTRAINT derived_product_kind_valid")
    op.execute(
        "ALTER TABLE derived_product ADD CONSTRAINT derived_product_kind_valid "
        "CHECK (kind IN ('raster','vector'))"
    )
    op.execute("ALTER TABLE derived_product ALTER COLUMN kind TYPE varchar(12)")

    op.execute("DROP INDEX IF EXISTS ix_job_temporal_queue")
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS job_temporal_process_shape")
    op.execute("ALTER TABLE job DROP CONSTRAINT job_type_valid")
    op.execute(
        """
        ALTER TABLE job ADD CONSTRAINT job_type_valid CHECK (type IN (
            'register','fetch','validate','transform','tile','publish','analysis',
            'export','raster_process','vector_process'))
        """
    )

    op.execute("DROP TABLE IF EXISTS pilot_admission")
    op.execute(
        "ALTER TABLE dataset_version DROP CONSTRAINT IF EXISTS dataset_version_observation_order"
    )
    op.execute(
        "ALTER TABLE dataset_version DROP CONSTRAINT IF EXISTS dataset_version_temporal_kind_valid"
    )
    op.execute(
        "ALTER TABLE dataset_version "
        "DROP COLUMN IF EXISTS revised_at, DROP COLUMN IF EXISTS processed_at, "
        "DROP COLUMN IF EXISTS ingested_at, DROP COLUMN IF EXISTS temporal_kind"
    )
