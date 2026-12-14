# TERRAMAP — Database design (PostgreSQL 16 + PostGIS 3.4)

- **Status:** For final review
- **Related:** ADR-002, ADR-003, ADR-005, ADR-007, ADR-008

## Global conventions

- Primary keys: `uuid` with `gen_random_uuid()`.
- Timestamps: `timestamptz`, UTC.
- Audit columns: `created_at`, `updated_at`, `created_by`, `updated_by`.
- Soft delete only on `dataset` and `layer` (`deleted_at`). Everything else is immutable or append-only.
- Enum values are PostgreSQL enums, changed only by migration.
- All geometry is `geometry(...,4326)`, SRID-enforced by typmod.
- API coordinate order is lon, lat. The database keeps PostGIS axis order.

---

## 1. Region

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | pk |
| `parent_id` | uuid | fk region, nullable for country |
| `level` | enum | `country`, `division`, `district`, `upazila`, `city_thana`, `union`, `ward` |
| `code` | text | P-code; unique per level |
| `name` | text | Official name |
| `name_local` | text | Bangla name |
| `geom` | geometry(MultiPolygon,4326) | **Nullable** until a boundary is attached |
| `bbox` | geometry(Polygon,4326) | generated from geom |
| `analysis_srid` | int | fk crs; Khulna District = 32645 |
| `path` | text | materialised hierarchy (btree index). Changed from ltree after a live-database test: the ltree gist operator class rejects varchar |
| `valid_from` | date | boundary validity start |
| `valid_to` | date | null = current |
| `boundary_status` | enum | `none`, `draft`, `verified` |

Rules:

- A region with `boundary_status = none` may exist and be named. It cannot be used for spatial clipping.
- Boundary changes create a **new row**, never an update.
- Deleting a region is forbidden.
- `analysis_srid` must be a projected CRS. A geographic CRS is rejected by check constraint.

---

## 2. Publisher, licence, permissions

### `publisher`
`id`, `name`, `acronym`, `url`, `contact`, `country_iso`.

### `license`
`id`, `code`, `name`, `source_string` (as published, exact), `version_label`, `url`, `attribution_required`, `share_alike`, `notes`, `review_status` enum(`unreviewed`, `under_review`, `approved`, `rejected`), `reviewed_by`, `reviewed_at`.

### `license_permission`
`license_id`, `action` enum(`internal_view`, `internal_analysis`, `public_view`, `public_download`, `redistribution`), `allowed` bool default false, `condition_text`, `decided_by`, `decided_at`. Unique (`license_id`, `action`).

### `version_permission`
`dataset_version_id`, `action`, `allowed`, `reason` (required), `decided_by`, `decided_at`. Unique (`dataset_version_id`, `action`).

Rules:

- Default deny: an absent row means not allowed.
- Only `curator` or `admin` may write permissions. Every write goes to `audit_log`.
- A derived version's permission may not exceed the strictest parent without a written override.

---

## 3. CRS and datum

### `crs`
`srid` (pk, int), `authority`, `name`, `proj4`, `wkt`, `is_geographic`, `is_compound`, `axis_order`, `unit`, `vertical_srid`, `vertical_datum`.

### `proj_grid`
`id`, `name`, `purpose`, `installed` bool, `checksum`, `version`, `licence`, `checked_at`, `checked_by`.

### `datum_transform`
`id`, `source_srid`, `target_srid`, `pipeline`, `proj_version`, `grid_ids` uuid[], `verified` bool default false, `verified_by`, `verified_at`, `notes`.

Rules:

- A transform is usable only with `verified = true` and every grid `installed = true`.
- `datum_transform` rows are never edited after verification. A change is a new row.

---

## 4. Dataset and versions

### `dataset`
`id`, `slug` (unique), `title`, `domain` enum(`admin`,`physical`,`hydrology`,`environmental`,`human`), `publisher_id`, `license_id`, `legacy_code` (Mission 001 id, e.g. `HYD-01`), `description`, `status` enum(`active`,`deprecated`,`deleted`), `deleted_at`.

### `dataset_version`
`id`, `dataset_id`, `version_label`, `status` enum(`draft`,`validating`,`validated`,`published`,`deprecated`,`rejected`), `observation_start` (date), `observation_end` (date), `observation_precision` enum(`day`,`month`,`year`,`unknown`), `publication_date` (date, nullable), `publication_precision` enum(`day`,`month`,`year`,`unknown`), `acquired_at`, `source_url`, `access_route` enum(`open`,`registration`,`request`,`paid`,`view_only`), `crs_srid`, `vertical_datum`, `vertical_srid`, `resolution_text`, `native_resolution_m`, `spatial_extent` geometry(Polygon,4326), `is_derived`, `supersedes_id`, `checksum_manifest`, `delta_terrain_caution` bool default false, `quality_summary` jsonb.

Rules:

- `published` is terminal for the row. Any change creates a new version.
- `observation_*` and `publication_date` are separate. Neither may be inferred from the other.
- A missing date is `NULL` with a precision of `unknown`. Never `0`, `''` or `1970-01-01`.
- `status` transitions are guarded by one service function with an explicit allowed-transition table.

### `asset`
`id`, `dataset_version_id`, `role` enum(`raw`,`metadata`,`auxiliary`,`derived`,`pmtiles`,`stac_item`), `filename`, `format`, `size_bytes`, `sha256` (unique), `storage_key`, `crs_srid`, `crs_source` enum(`header`,`sidecar`,`declared_only`,`unknown`), `vertical_datum`, `band_count`, `pixel_size_x`, `pixel_size_y`, `geometry_type`, `inspected_at`, `immutable` bool default true.

Rule: `storage_key` is unique and append-only. `bronze/` keys can never be overwritten.

### `raster_profile`
`asset_id` (pk), `width`, `height`, `dtype`, `nodata`, `transform` jsonb, `overview_levels` int[], `compression`, `tile_size`.

### `vector_feature`
`id`, `layer_id`, `source_fid`, `geom` geometry(Geometry,4326), `source_crs_srid`, `properties` jsonb, `bbox` geometry(Polygon,4326) generated.

Indexes: GIST(`geom`), GIN(`properties`), btree(`layer_id`). Partition by `layer_id` list when a layer exceeds the threshold.

### `validation_report`
`id`, `dataset_version_id`, `asset_id`, `rule_code`, `severity` enum(`blocking`,`warning`,`info`), `passed`, `message`, `detail` jsonb, `run_id`, `created_at`.

`rule_code` is a constrained vocabulary. Migration 0013 replaced the original
nine codes with the nine plus the ingestion pipeline codes; migration 0014 keeps
that list and also accepts any new code that matches the pipeline namespace
pattern `^(VECTOR|RASTER|INGEST|INTEGRITY|PIPELINE)_[A-Z][A-Z0-9_]{2,57}$`. The
exact vocabulary stays in `app/modules/ingestion/checks.py::RULE_CODES`, and a
unit test compares it with the migration, so a new rule is still reviewed in
code even though it no longer needs a migration.

---

## 5. Publication

### `layer`
`id`, `slug` unique, `title`, `dataset_id`, `kind` enum(`raster`,`vector`), `geometry_type`, `default_style_id`, `tile_mode` enum(`pmtiles`,`on_demand`,`dynamic`), `tile_format` enum(`png`,`webp`,`mvt`), `cache_policy` enum(`public_immutable`,`private_no_store`), `min_zoom`, `max_zoom`, `time_enabled`, `is_public`, `order`, `status` enum(`draft`,`published`,`deprecated`).

### `layer_frame`
`id`, `layer_id`, `dataset_version_id`, `frame_time`, `label`. Unique (`layer_id`, `frame_time`).

### `layer_tileset`
`id`, `layer_id`, `dataset_version_id`, `asset_id`, `min_zoom`, `max_zoom`, `bbox`, `feature_count`, `built_at`, `checksum`.

### `style`
`id`, `name`, `maplibre_style` jsonb, `legend` jsonb, `version`, `parent_id`.

### `dataset_region`
`dataset_id`, `region_id`, `coverage` enum(`full`,`partial`,`tile_overlap`).

### `layer_region`
`layer_id`, `region_id`, `coverage_note`.

### `stac_item`
`dataset_version_id` (pk), `item_json` jsonb, `collection_id`, `generated_at`, `stac_version`, `extensions` text[], `warnings` jsonb.

Invariants:

1. `tile_mode = pmtiles` requires `status = published` and at least one `layer_tileset`.
2. `is_public = true` requires `public_view` permission allowed for the layer's version.
3. `cache_policy = public_immutable` requires `is_public = true`.

---

## 6. Operations

### `job`
`id`, `type` enum(`register`,`fetch`,`validate`,`transform`,`tile`,`publish`,`analysis`,`export`), `target_type`, `target_id`, `params` jsonb, `priority` smallint, `status` enum(`queued`,`running`,`succeeded`,`failed`,`cancelled`), `requested_by`, `attempts`, `idempotency_key` unique.

### `job_run`
`id`, `job_id`, `attempt`, `started_at`, `finished_at`, `log_key`, `error_code`, `error_detail`, `env_snapshot` jsonb (GDAL, PROJ, PostGIS, app version).

### `lineage`
`id`, `child_type`, `child_id`, `parent_type`, `parent_id`, `relation` enum(`derived_from`,`validated_by`,`tiled_from`,`aggregated_from`,`reprojected_from`,`clipped_to`), `job_run_id`, `transform_note`.

Append-only. The provenance graph is built from this table alone.

### `audit_log`
`id`, `actor_id`, `action`, `entity_type`, `entity_id`, `before` jsonb, `after` jsonb, `ip`, `at`.

Trigger blocks UPDATE and DELETE.

### `cache_entry`
`key` (pk), `layer_id`, `dataset_version_id`, `style_id`, `bytes`, `created_at`, `last_hit_at`. Index only; bytes live on disk.

### `settings`
`key`, `value` jsonb, `scope` enum(`system`,`region`), `changed_by`, `changed_at`.

Holds: `vector_feature_threshold` = 200000, `cache_max_bytes` = 20 GB, `cache_max_age_days` = 30, `tile_feature_cap`, `api_page_default`.

### `user`, `role`, `user_role`, `api_key`
`user`: id, email, password_hash (Argon2id), status, failed_attempts, locked_until, last_login_at.
`api_key`: id, name, key_hash, scope, expires_at, revoked_at.

---

## 7. Partitioning and growth

- `vector_feature` and `audit_log` grow fastest. Partition `audit_log` monthly by `at`.
- `vector_feature` partitions by `layer_id` list when a layer crosses the threshold.
- Raster pixels never enter the database in bulk. Only derived output under 2 GB may use PostGIS Raster.
- Every large table has a documented retention rule before Phase 5.

---

## 8. Migration rules

1. Migrations are forward-only in production. Down-migrations exist only for development.
2. No destructive change in the same release as a feature.
3. Enum changes use `ALTER TYPE ... ADD VALUE` and never rename an existing value.
4. Data seeds are separate from schema migrations.
5. Each migration is reviewed for lock time. A table over 1 million rows cannot be rewritten in place.
