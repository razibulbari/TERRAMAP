# Mission 021 — Multi-asset dataset architecture

- **Date:** 2026-12-17
- **Status:** Implemented and tested; no real multi-tile dataset adopted
- **Migration head:** `0019`

## 1. Model

A dataset version is one logical release. Its files are rows in `asset`. Mission
021 adds the metadata needed to declare and evaluate a release made of several
files without changing the existing single-asset workflow.

### 1.1 Asset fields

| Field | Purpose |
|---|---|
| `role` | Expanded roles: `raw`, `primary`, `tile`, `metadata`, `auxiliary`, `georeferencing`, `documentation`, `preview`, `derived`, `pmtiles`, `stac_item` |
| `source_reference` | Non-secret reference to where the asset came from (for example a filename-based upload label or derived product id). No storage key or filesystem path is returned by the API. |
| `spatial_extent` | Optional `geometry(Polygon, 4326)` asset footprint for coverage and overlap checks. |
| `qualification_status` | `unverified` (default), `inspected`, `technically_qualified`, `rejected`. A new pipeline or adopted derived asset starts as `technically_qualified`; older rows keep `unverified` unless inspected. |
| `tile_id` | Optional stable tile identifier used to match manifest entries to stored assets. |

### 1.2 Version manifest

`dataset_version.asset_manifest` is optional JSONB. It records:

- `schema_version` (`1`);
- `expected_assets`: required or optional entries with `asset_key`, `role`,
  optional `tile_id`, `expected_filename`, `expected_sha256`,
  `expected_size_bytes`, `crs_srid`, `bbox_4326`, `resolution_m`,
  `product_version` and `acquisition_date`;
- optional `coverage_bbox_4326`;
- optional `notes`.

A version with no manifest keeps the old behaviour: completeness is
`not_defined` and no new blocking rule is created.

## 2. Completeness evaluation

`backend/app/modules/catalog/completeness.py` compares declared entries with
stored source-role assets. It never invents missing tiles. It reports:

- missing required and optional entries;
- unexpected stored source assets;
- duplicate expected keys, tiles, filenames, checksums or matched assets;
- checksum, size and extent mismatches;
- inconsistent CRS, resolution, product version or acquisition date;
- overlapping expected tile extents;
- coverage of the declared area;
- required assets that are not `technically_qualified`.

States are `not_defined`, `incomplete`, `complete` and `conflict`. Completeness
and technical qualification are separate fields. Licence permission and
publication remain separate decisions.

The lifecycle view reports five independent axes: asset completeness,
technical qualification, permission approval, ingestion presence and
publication status.

## 3. Curator controls

- `PUT /api/v1/versions/{version_id}/asset-manifest` sets or replaces the
  manifest. It needs `version:write` and CSRF. A published version is refused
  with `VERSION_IMMUTABLE`. Changing a validated version reverts it to `draft`.
  The action is audited as `version.asset_manifest_set`.
- `GET /api/v1/versions/{version_id}/completeness` returns completeness,
  lifecycle and manifest for a curator.
- `GET /api/v1/versions/{version_id}` also includes `completeness`, `lifecycle`
  and `asset_manifest`.
- Validation adds `VERSION_` findings: manifest validity, completeness,
  qualification, checksums/sizes, CRS consistency, product/date/resolution
  consistency, tile overlap and coverage. Blocking findings prevent publication.

## 4. Migration downgrade

Downgrade `0019`→`0018` deletes `VERSION_` validation findings (the old
constraint cannot store them) and collapses the new asset roles onto the
closest pre-Mission-021 role (`primary`/`tile`→`raw`, `georeferencing`→
`auxiliary`, `documentation`/`preview`→`metadata`). The original role label is
not restored by re-upgrade. Backup before downgrade.

## 5. Real-data boundary

Mission 021 prepares the model and checks but does not adopt real multi-asset
data. No WorldCover tile, Copernicus DEM tile or other real asset was
registered. No real licence permission was granted. The expected manifest for
WorldCover remains a plan in `mission-021-worldcover-adoption-plan.md`, not a
stored row.
