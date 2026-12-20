# ADR-024 — Temporal GIS metadata, reproducible change analysis and default-deny pilot admission

- **Status:** Accepted, implemented for synthetic data and approved-pilot pathways only (2026-12-19)
- **Mission:** 024
- **Baseline:** `ad0f64c8ef1ef7542c329d7d803597ded180686e` (Mission 023 completion)
- **Related:** ADR-014 (processing pipeline), ADR-015 (derived-product adoption), ADR-021 (multi-asset versions and approval evidence), ADR-023 (raster delivery), V-02 (vertical/compound policy), V-284 (still open), V-285 to V-300 (`docs/verification-tasks.md`)

## Context

TERRAMAP already stored `observation_start`, `observation_end`, `observation_precision`, `publication_date` and `publication_precision` on `dataset_version`, and could deliver published raster layers as on-demand XYZ PNG for MapLibre. It had no temporal discovery contract, no reproducible change-analysis job, no categorical transition or area balance, no temporal statistics/trend and no controlled path for a single qualified real dataset pilot.

Mission 024 needed to add those capabilities without:

- inventing observation dates, CRS metadata, boundaries or history;
- treating OSM edit timestamps as observation dates;
- silently reprojecting or resampling rasters during change analysis;
- auto-publishing derived products or widening input permissions;
- allowing real ingestion without an explicit, exact, human-approved admission;
- weakening `INGEST_SYNTHETIC_ONLY`, the default-deny licence model or V-02;
- adding GDAL/rasterio as mandatory production dependencies or introducing microservices.

## Decisions

### 1. Reuse `dataset_version` as the observation period record

`dataset_version` remains the single publication/observation record. Migration `0020` adds:

- `temporal_kind` (`instant`, `interval`, `unknown`), with an order check for
  `observation_end >= observation_start`;
- `ingested_at`, `processed_at`, `revised_at` as distinct lifecycle timestamps;
- no automatic filling of missing observation dates or precision.

Observation time, publication time, acquisition/ingestion/processing/revised time remain separate. A version with no recorded observation date is reported as unknown and is not silently replaced with a publication date or "latest" version. Temporal analysis refuses a version without `observation_start` (`TEMPORAL_OBSERVATION_TIME_MISSING`).

Discovery (`GET /api/v1/temporal/datasets`, `/datasets/{slug}`, `/datasets/{slug}/observations?date=...`) uses the same licence gate as the catalogue and map registry. A caller sees only published versions it may view. A date query returns matching periods only; no observation is interpolated. Gaps between known periods are reported explicitly (for example missing year `2023` between 2022 and 2024) and do not assert that no physical observation exists.

### 2. One reproducible job type for temporal analysis

`job.type = 'temporal_process'` runs through the existing modular-monolith worker and storage pipeline. Inputs are resolved to exact immutable `asset_id` + `version_id` pairs; the job records:

- operation name and `TEMPORAL_ALGORITHM_VERSION = "1.0.0"`;
- exact input asset/version identities, observation periods and asset SHA-256 values;
- parameters (mode, threshold, class schema, band index, output NoData);
- alignment decision, output statistics/matrix/trend, excluded-pixel counts and
  reconciliation results.

Jobs are created by callers with `JOB_CREATE` (curator/admin), listed/read by the
requester or admin, cancelable before completion, and return a stored JSON
result after re-checking access to every input. Creation supports an
idempotency key. Results are written as **unpublished draft derived products**
(`raster` with a secondary JSON result, or `temporal_table` for statistics) with
checksums and lineage. No layer is auto-published and no input permission is
copied or widened.

### 3. Analysis operates only on exact grids and fails closed

Continuous and categorical two-input operations accept only rasters with matching
CRS, origin, pixel size, shape, band availability and compatible dtype. Any
difference is refused with a stable `TEMPORAL_*` code; the service never
reprojects, warps, aligns, resamples or guesses a CRS/band. Alignment or
reprojection must be a separate explicit processing step. Geographic area is
computed as ellipsoidal geodesic cell area (using the CRS ellipsoid via pyproj);
it is never degrees squared. Projected CRSs use the CRS axis unit conversion
factor. Categorical classes require an explicit integer `class_schema` with
unique codes and non-empty labels; codes are identifiers and are never
subtracted, and NoData cannot also be a class code.

Continuous outputs support difference (`later - earlier`), absolute difference,
percentage change (`(later - earlier) / abs(earlier) * 100`, earlier `0` excluded)
and threshold change (`1` when `abs(difference) > threshold`, else `0`). NoData
and NaN in either input are excluded. Categorical and land-cover outputs record
a transition matrix, changed/unchanged pixels, per-class area at A/B,
persistence, gross gain/loss, net change, transition-index GeoTIFF and
pixel/area reconciliation. Statistics use bounded strip processing, exact
count/min/max/mean/population standard deviation, median only within a fixed
sample budget (otherwise `median_available: false`) and an OLS trend over actual
observation dates (at least three distinct dates; Student-t two-sided p-value).

### 4. Default-deny pilot admission for one exact real dataset version

Migration `0020` adds `pilot_admission`. The ingestion pipeline keeps
`INGEST_SYNTHETIC_ONLY` as a blocking rule for every source, including real
sources; a real source passes discovery only when an approved admission matches:

- `dataset_slug`, `version_label` and `licence_code`;
- exact `expected_sha256` and `file_size_bytes` of the local source bytes;
- status `approved` and allowed actions containing `internal_view` and
  `internal_analysis`;
- after extraction, a dataset extent that lies inside the admitted
  `bbox_west/south/east/north` (`PILOT_SUBSET_APPROVED`).

An admission can be requested by a caller with `VERSION_WRITE` and decided only
by a caller with `PERMISSION_DECIDE`. Approval additionally requires the licence
to be `review_status = 'approved'` and its default permissions to allow every
requested action. A revoked or non-approved admission blocks ingestion.
`PILOT_ADMISSION_REQUIRED`, `PILOT_ADMISSION_MATCH`,
`PILOT_ADMISSION_APPROVED` and `PILOT_SUBSET_APPROVED` are additive rule codes.
No real admission is created or approved by Mission 024.

### 5. Explicit A/B comparison in one MapLibre workspace

The frontend adds `TemporalPanel` to the existing `MapWorkspace`:

- a dataset timeline shows each recorded period, version label and unknown-date
  state; gaps are shown as notices and are not clickable observations;
- a single-observation mode selects one version;
- a comparison mode selects explicit A and B versions and shows both in the
  same MapLibre map with one shared viewport;
- shared rendering state is defined by **render config equality** (mode, band,
  ramp/categories, display range, resampling), not by layer render-key equality.
  Render keys include layer/asset/style identifiers and are intentionally
  layer-specific. If configs differ, the UI shows a warning and offers
  "Apply A display configuration to B";
- curators can run temporal jobs from the panel and inspect/download the JSON
  result; viewers get read-only controls and no run/apply actions.

This keeps the map a view of published layers and avoids creating a second
parallel map state or a hidden lookup table.

### 6. Error vocabulary and additive API

Mission 024 adds stable codes in `backend/app/core/temporal_errors.py`:
`TEMPORAL_INPUT_INVALID`, `TEMPORAL_OPERATION_UNKNOWN`, `TEMPORAL_CRS_MISMATCH`,
`TEMPORAL_GRID_MISMATCH`, `TEMPORAL_RESOLUTION_MISMATCH`,
`TEMPORAL_ORIGIN_MISMATCH`, `TEMPORAL_BANDS_MISMATCH`,
`TEMPORAL_DTYPE_INCOMPATIBLE`, `TEMPORAL_CATEGORICAL_MISMATCH`,
`TEMPORAL_CLASS_SCHEMA_INVALID`, `TEMPORAL_OBSERVATION_TIME_MISSING`,
`TEMPORAL_ALIGNMENT_REQUIRED`, `TEMPORAL_RESULT_LIMIT` and
`PILOT_ADMISSION_DENIED`, plus `RENDER_CONFIG_STALE` for delivery and pilot rule
codes for ingestion. All endpoints are under `/api/v1/temporal`; no existing
path or field is removed.

## Rejected alternatives

| Alternative | Why rejected |
|---|---|
| New observation/result tables duplicating dataset versions | Splits publication, licence and permission logic; duplicates the source of truth. Reuse of immutable versions with explicit temporal columns is smaller and keeps one gate. |
| Automatic reprojection/resampling when grids differ | Hides a scientific decision, changes cell meaning for categorical data and can distort area; conflicts with explicit alignment and V-02 limits. |
| Auto-publish change layers | Derived products may inherit unclear licence/share-alike obligations and need human review; draft-only preserves the publication gate. |
| Fall back to the latest version for a date query | Fabricates temporal availability and risks presenting the wrong epoch. Date queries return only matching periods or an empty list with a note. |
| Treat OSM edit timestamps as observation dates | Edit time is not observation time and does not describe ground condition. The Khulna package records observation precision `unknown`. |
| A blanket "real data enabled" flag | Bypasses exact dataset/licence/checksum/bbox review. A per-version admission forces explicit curator approval and allows revocation. |
| Separate temporal service or external analysis engine | Adds deployment and consistency cost without need; NumPy strip processing stays in the modular monolith and GDAL/rasterio are reference-only test tools. |
| Comparing layer render keys for shared display | Layer-specific keys always differ even with identical display config; comparing render configs is the meaningful test. |

## Consequences and limits

- Real Khulna OSM ingestion and publication remain **blocked**: no curator
  approval, ODbL-1.0 is unreviewed with all permissions false,
  `INGEST_SYNTHETIC_ONLY` stays active and `pilot_admission_count = 0`.
- OSM provides one snapshot, not a fixed time series; no real-world temporal
  comparison is claimed. Khulna's authoritative boundary remains unqualified
  (9+1 vs 9+5 conflict untouched) and vertical/compound CRS support remains
  open (V-02, V-284).
- Analysis requires identical grids; no in-job alignment. Median accuracy is
  conditional on the sample budget; `median_available: false` is explicit.
- The Khulna candidate file stays outside the repository until a human curator
  reviews its exact checksum and ODbL obligations.

## Revisit triggers

Revisit this ADR when:

1. a curator explicitly approves a licence and pilot admission, or broader real
   data use is authorised;
2. multiple compatible real observation periods exist and a real-world change
   validation can be designed;
3. explicit alignment/reprojection or vertical/compound CRS support is added to
   temporal analysis;
4. a retained-result or median strategy beyond the fixed memory budget is
   required;
5. the Khulna boundary or other authoritative geographic reference is resolved.
