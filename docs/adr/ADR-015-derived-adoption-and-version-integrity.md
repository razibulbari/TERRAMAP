# ADR-015 — Derived-product adoption and dataset-version integrity

- **Status:** Accepted (Mission 014)
- **Date:** 2026-12-13
- **Builds on:** ADR-008 (licence permissions), ADR-014 (processing pipeline)
- **Evidence:** `docs/version-integration.md`,
  `docs/quality/mission-014-report.md`,
  `docs/quality/mission-014-writer-interop.json`,
  `docs/quality/mission-014-load.json`

## Context

Mission 013 ended with `derived_product` rows that no dataset version could
use. A product had provenance and a checksum, but it was not an asset, could not
be validated as part of a version, and could not be published. The mission also
left the writer's interoperability and the close of the processing acceptance
criteria open.

Adoption is the point where a processing output becomes part of the catalogue.
It must not also become a published layer, inherit permissions, or make a
published version mutable.

## Decisions

### 1. Adoption is a separate, explicit record

`derived_adoption` links one validated `derived_product` to one `asset` in one
destination `dataset_version`, with actor, note, validation run and timestamp.
`product_id` and `asset_id` are unique. The product row is not renamed or
reused, and the original source asset is untouched.

The alternative — setting a `version_id` on `derived_product` — was rejected:
it moves a processing record into the catalogue model and makes the adoption
history invisible.

### 2. Only a draft version accepts an asset

Adoption needs `version:write`, a destination in `draft`, and a destination CRS
that already equals the artifact CRS. A null or different CRS is refused; nothing
is inferred or reprojected.

A validated version is not a draft. An adoption into a validated version would
silently invalidate its validation, so the workflow is: adopt into a draft,
validate the whole version again, then publish. Adoption sets the status to
`draft` in the same transaction.

### 3. Duplicate adoption is deterministic

- Same product, same destination: the existing adoption is returned with
  `already_adopted: true`; no second asset is created.
- Same product, different destination: `409 ADOPTION_CONFLICT`.
- Different product whose artifact has the same SHA-256 or storage key: the
  database's unique constraints refuse it, and the service reports
  `409 ADOPTION_CONFLICT`. Asset checksum uniqueness is catalogue-wide, so an
  identical output cannot be registered twice. This is deliberate: one stored
  object, one asset row.
- Concurrent adoption: one transaction inserts, the other either sees the
  existing adoption or loses the unique race. Both leave one adoption.

### 4. Validation is read-only and returns five verdicts

`validate_derived_product` reads the stored artifact through the storage
contract, parses the TIFF, reads a small pixel window, and compares the result
with the product record and its lineage. It never repairs, resamples or infers.

Verdicts: `valid`, `valid_with_warnings`, `invalid`, `unsupported`,
`unable_to_verify`. Findings use the `DERIVED_` rule namespace and are persisted
in the existing `validation_report` table, grouped by `run_id`. A partial unique
index is not needed: an adoption stores its own run, and a version validation
stores another.

### 5. Publication gates stay where they are

`validate_version` now evaluates version metadata and every asset. Derived
artifacts are validated deeply; any raw or derived asset must exist and match its
SHA-256. Blocking findings prevent validation and therefore publication.
`publish_version` checks the latest validation run instead of every historical
finding, so a corrected and revalidated draft is not blocked by an old failure.
It still requires an approved licence and `version:published`.

### 6. Published versions are immutable at two levels

- Service: adoption, validation and permission decisions refuse a published
  version with `409 VERSION_IMMUTABLE`.
- Database: `trg_published_version_guard` refuses UPDATE or DELETE of a published
  `dataset_version`, and `trg_asset_version_guard` refuses asset changes in a
  published version. An operator can set `terramap.version_correction = on` for a
  documented correction; no API exposes it.

A new version is the normal correction path. `supersedes_id` records the
relationship and does not publish or deprecate anything by itself.

### 7. Adoption never widens permission

No `VersionPermission` row is copied from the source version. The destination
keeps its own overrides and the dataset licence ceiling. An adopted asset can be
internally analyzable while public view stays denied, and the readiness output
shows the two decisions separately.

A derived asset is still not a map layer. `layer`, `layer_frame`,
`layer_tileset` and `stac_item` remain separate tables and separate decisions.

### 8. GDAL/Rasterio stay evaluation-only

Mission 014 compared the writer with Rasterio 1.5.2 / GDAL 3.12.2 in an isolated
environment. Five synthetic cases agree on pixels, dtype, band order, NoData,
CRS, transform, compression and strip layout. The comparison is a script and a
CI job; neither Rasterio nor GDAL is added to production requirements. Its limits
are recorded rather than hidden: no overviews, no COG claim, stripped output only.

## Consequences

- The catalogue gains one table, five product columns and three triggers.
- An adoption writes an asset, a raster profile, a validation run and an audit
  event in one transaction. A failure rolls all of them back.
- Existing integration fixtures that seed assets into published versions now
  disable triggers for that fixture insert only.
- The load test runs at the configured concurrency limit (default 2) and shows
  no lock waiters on this machine; it is not a multi-host benchmark.
