"""Multi-asset dataset versions, asset provenance and approval evidence.

Revision ID: 0019
Revises: 0018

Mission 021 adds:

- explicit source-asset roles and per-asset provenance fields on `asset`;
- `dataset_version.asset_manifest`, the declared expected asset inventory used to
  evaluate completeness without inventing missing tiles;
- approval evidence references and an explicit licence-permission decision
  state, so "not reviewed" stays different from "denied";
- the `VERSION_` validation rule namespace for completeness findings.

No existing version label, asset row or permission grant is changed. The
existing permission rows keep their `allowed` value; rows with a recorded
decider become `approved` or `denied`, and rows without one stay `unreviewed`.
"""

from __future__ import annotations

from alembic import op

revision = "0019"
down_revision = "0018"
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
)

VERSION_RULE_CODES = (
    "VERSION_ASSET_MANIFEST",
    "VERSION_ASSETS_COMPLETE",
    "VERSION_ASSET_QUALIFICATION",
    "VERSION_ASSET_CHECKSUMS",
    "VERSION_ASSET_CRS_CONSISTENT",
    "VERSION_ASSET_PRODUCT_CONSISTENT",
    "VERSION_TILE_OVERLAP",
    "VERSION_ASSET_COVERAGE",
)

RULE_CODES = LEGACY_RULE_CODES + PIPELINE_RULE_CODES + VERSION_RULE_CODES

OLD_NAMESPACE_PATTERN = "^(VECTOR|RASTER|INGEST|INTEGRITY|PIPELINE|DERIVED)_[A-Z][A-Z0-9_]{2,57}$"
NAMESPACE_PATTERN = "^(VECTOR|RASTER|INGEST|INTEGRITY|PIPELINE|DERIVED|VERSION)_[A-Z][A-Z0-9_]{2,57}$"

ASSET_ROLES = (
    "raw",
    "primary",
    "tile",
    "metadata",
    "auxiliary",
    "georeferencing",
    "documentation",
    "preview",
    "derived",
    "pmtiles",
    "stac_item",
)

OLD_ASSET_ROLES = ("raw", "metadata", "auxiliary", "derived", "pmtiles", "stac_item")


def upgrade() -> None:
    roles = ", ".join(f"'{role}'" for role in ASSET_ROLES)
    op.execute("ALTER TABLE asset DROP CONSTRAINT asset_role_valid")
    op.execute(
        f"ALTER TABLE asset ADD CONSTRAINT asset_role_valid CHECK (role IN ({roles}))"
    )
    op.execute(
        """
        ALTER TABLE asset
            ADD COLUMN source_reference varchar(1000),
            ADD COLUMN spatial_extent geometry(Polygon, 4326),
            ADD COLUMN qualification_status varchar(24) NOT NULL DEFAULT 'unverified',
            ADD COLUMN tile_id varchar(80)
        """
    )
    op.execute(
        "ALTER TABLE asset ADD CONSTRAINT asset_qualification_status_valid "
        "CHECK (qualification_status IN "
        "('unverified','inspected','technically_qualified','rejected'))"
    )
    op.execute(
        "CREATE INDEX ix_asset_version_role_tile "
        "ON asset (dataset_version_id, role, tile_id)"
    )
    op.execute("ALTER TABLE dataset_version ADD COLUMN asset_manifest jsonb")

    op.execute(
        "ALTER TABLE license_permission ADD COLUMN evidence_reference varchar(1000)"
    )
    op.execute(
        "ALTER TABLE license_permission ADD COLUMN decision_state varchar(16) "
        "NOT NULL DEFAULT 'unreviewed'"
    )
    op.execute(
        "UPDATE license_permission SET decision_state = CASE "
        "WHEN decided_by IS NOT NULL AND allowed THEN 'approved' "
        "WHEN decided_by IS NOT NULL AND NOT allowed THEN 'denied' "
        "ELSE 'unreviewed' END"
    )
    op.execute(
        "ALTER TABLE license_permission ADD CONSTRAINT "
        "license_permission_decision_state_valid CHECK "
        "(decision_state IN ('unreviewed','approved','denied'))"
    )
    op.execute(
        "ALTER TABLE version_permission ADD COLUMN evidence_reference varchar(1000)"
    )
    op.execute("ALTER TABLE license ADD COLUMN review_note text")
    op.execute("ALTER TABLE license ADD COLUMN review_evidence_reference varchar(1000)")

    codes = ", ".join(f"'{code}'" for code in RULE_CODES)
    op.execute(
        "ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid"
    )
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code IN ({codes}) OR rule_code ~ '{NAMESPACE_PATTERN}')"
    )


def downgrade() -> None:
    old_codes = ", ".join(f"'{code}'" for code in LEGACY_RULE_CODES + PIPELINE_RULE_CODES)
    op.execute(
        "DELETE FROM validation_report WHERE rule_code ~ '^VERSION_'"
    )
    op.execute(
        "ALTER TABLE validation_report DROP CONSTRAINT validation_report_rule_code_valid"
    )
    op.execute(
        "ALTER TABLE validation_report ADD CONSTRAINT validation_report_rule_code_valid "
        f"CHECK (rule_code IN ({old_codes}) OR rule_code ~ '{OLD_NAMESPACE_PATTERN}')"
    )

    op.execute("ALTER TABLE license DROP COLUMN IF EXISTS review_evidence_reference")
    op.execute("ALTER TABLE license DROP COLUMN IF EXISTS review_note")
    op.execute("ALTER TABLE version_permission DROP COLUMN IF EXISTS evidence_reference")
    op.execute(
        "ALTER TABLE license_permission DROP CONSTRAINT IF EXISTS "
        "license_permission_decision_state_valid"
    )
    op.execute("ALTER TABLE license_permission DROP COLUMN IF EXISTS decision_state")
    op.execute("ALTER TABLE license_permission DROP COLUMN IF EXISTS evidence_reference")
    op.execute("ALTER TABLE dataset_version DROP COLUMN IF EXISTS asset_manifest")

    op.execute("DROP INDEX IF EXISTS ix_asset_version_role_tile")
    op.execute(
        "ALTER TABLE asset DROP CONSTRAINT IF EXISTS asset_qualification_status_valid"
    )
    op.execute(
        "ALTER TABLE asset DROP COLUMN IF EXISTS tile_id, "
        "DROP COLUMN IF EXISTS qualification_status, "
        "DROP COLUMN IF EXISTS spatial_extent, "
        "DROP COLUMN IF EXISTS source_reference"
    )
    roles = ", ".join(f"'{role}'" for role in OLD_ASSET_ROLES)
    # Bronze assets are immutable (delete is refused by trigger). Collapse the
    # new roles onto the closest pre-Mission-021 role for the downgrade; the
    # original role text is lost by this irreversible mapping.
    op.execute("ALTER TABLE asset DISABLE TRIGGER trg_bronze_asset_guard")
    op.execute(
        "UPDATE asset SET role = CASE "
        "WHEN role IN ('primary','tile') THEN 'raw' "
        "WHEN role = 'georeferencing' THEN 'auxiliary' "
        "WHEN role IN ('documentation','preview') THEN 'metadata' "
        "ELSE role END "
        "WHERE role NOT IN ('raw','metadata','auxiliary','derived','pmtiles','stac_item')"
    )
    op.execute("ALTER TABLE asset ENABLE TRIGGER trg_bronze_asset_guard")
    op.execute("ALTER TABLE asset DROP CONSTRAINT asset_role_valid")
    op.execute(
        f"ALTER TABLE asset ADD CONSTRAINT asset_role_valid CHECK (role IN ({roles}))"
    )
