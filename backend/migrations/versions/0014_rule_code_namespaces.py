"""Rule code vocabulary: keep the closed list, allow namespaced additions.

Revision ID: 0014
Revises: 0013

Mission 010 adds three dimension and layer-selection rules. Adding a migration
for every new rule was already awkward; interoperability work adds rules in
small batches. The constraint now accepts the known vocabulary plus any code in
a pipeline namespace with the expected shape. The exact vocabulary is still
enforced in application code by `RULE_CODES` and a unit test, so a typo in the
namespace fails the test suite rather than the insert.

Legacy codes keep their original names and stay valid.
"""

from __future__ import annotations

from alembic import op

revision = "0014"
down_revision = "0013"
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
)

MISSION_010_RULE_CODES = (
    "VECTOR_LAYER_SELECTED",
    "VECTOR_DIMENSION_Z",
    "VECTOR_DIMENSION_M",
)

RULE_CODES = LEGACY_RULE_CODES + PIPELINE_RULE_CODES + MISSION_010_RULE_CODES

NAMESPACE_PATTERN = (
    "^(VECTOR|RASTER|INGEST|INTEGRITY|PIPELINE)_[A-Z][A-Z0-9_]{2,57}$"
)


def upgrade() -> None:
    codes = ", ".join(f"'{code}'" for code in RULE_CODES)
    op.execute("ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid")
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code IN ({codes}) OR rule_code ~ '{NAMESPACE_PATTERN}')"
    )


def downgrade() -> None:
    codes = ", ".join(f"'{code}'" for code in LEGACY_RULE_CODES + PIPELINE_RULE_CODES)
    op.execute("ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid")
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code IN ({codes}))"
    )
