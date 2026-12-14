"""Validation report rule codes for the ingestion pipeline.

Revision ID: 0013
Revises: 0012

Mission 009 adds the pipeline rules. The vocabulary stays a closed list in the
database, so a typo in a rule name fails at insert time instead of producing an
unreadable report. Adding a rule needs a migration, on purpose.
"""

from __future__ import annotations

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

# Mission 006 vocabulary, unchanged.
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

# Mission 009 vocabulary: discovery, acquisition, integrity, pipeline, vector
# and raster rules.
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
    "RASTER_DIMENSIONS",
    "RASTER_GEOREFERENCED",
    "RASTER_CRS_DECLARED",
    "RASTER_CRS_IDENTIFIED",
    "RASTER_MODEL_TYPE",
    "RASTER_NODATA_DECLARED",
    "RASTER_TILED",
    "RASTER_HAS_OVERVIEWS",
    "RASTER_COMPRESSION",
    "RASTER_COG_STRUCTURE",
)

RULE_CODES = LEGACY_RULE_CODES + PIPELINE_RULE_CODES


def upgrade() -> None:
    codes = ", ".join(f"'{code}'" for code in RULE_CODES)
    op.execute("ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid")
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code IN ({codes}))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_validation_report_rule_code "
        "ON validation_report (rule_code)"
    )


def downgrade() -> None:
    codes = ", ".join(f"'{code}'" for code in LEGACY_RULE_CODES)
    op.execute("DROP INDEX IF EXISTS ix_validation_report_rule_code")
    op.execute("ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid")
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code IN ({codes}))"
    )
