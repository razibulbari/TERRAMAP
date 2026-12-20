# TERRAMAP — Mission 024 report: temporal GIS, reproducible change detection and pilot qualification

- **Date:** 2026-12-19
- **Branch:** `main`
- **Starting baseline:** `ad0f64c8ef1ef7542c329d7d803597ded180686e` (Mission 023 completion)
- **Migration head:** `0020`
- **Scope:** Synthetic temporal demonstration and validation, plus a prepared
  but unsubmitted Khulna OSM pilot qualification package. No real data was
  ingested, published or approved.
- **Status vocabulary:** *implemented*, *tested*, *independently validated*,
  *operationally verified*, *blocked*, and *deferred* are used with distinct
  meanings. Synthetic results are never described as real-world validation.

## 1. Executive summary

Mission 024 adds temporal discovery, reproducible raster change analysis and a
default-deny real-data pilot admission path to TERRAMAP, without weakening the
existing licence, publication, immutability or synthetic-only controls.

Implemented and tested:

- migration `0020` adds temporal metadata, `temporal_process` jobs,
  `temporal_table` derived products, secondary JSON result fields, pilot rule
  codes and the default-deny `pilot_admission` table; upgrade→downgrade→upgrade
  was verified on a fresh database;
- `/api/v1/temporal` endpoints discover observations and gaps, query an
  observation date without latest-version fallback, run reproducible jobs,
  cancel/list/read jobs, enforce CSRF/role checks, and manage pilot admissions;
- temporal jobs process exact immutable raster inputs on identical grids only:
  continuous difference modes, categorical/land-cover transition matrices and
  area reconciliation, per-pixel temporal statistics and OLS trend on actual
  observation dates; outputs are unpublished draft derived products;
- the MapLibre map workspace gains a temporal timeline, explicit A/B comparison
  in one shared viewport, shared rendering-config check/apply and analysis UI;
- `INGEST_SYNTHETIC_ONLY` remains active for ordinary ingestion; a real source
  needs an approved exact-match admission (slug, version, licence, SHA-256, size,
  allowed actions, bbox subset, approved licence/permissions).

Validation and operational records (all passed on 2026-12-19):

- synthetic multi-year validation and independent comparisons: categorical four
  periods (2021, 2022, 2024, 2025; missing 2023), continuous four modes,
  statistics/trend, geodesic area and 13 refusal cases; JSON
  `docs/quality/mission-024-validation.json`;
- synthetic benchmarks for 512²–4096² continuous/categorical windowed processing,
  median budget and impossible-width refusal; `docs/quality/mission-024-bench.json`;
- host and Docker synthetic demo (8 published layers, 2 datasets, 4 periods,
  gap 2023); `mission-024-demo.json`, `mission-024-demo-docker.json`;
- disposable-DB Docker smoke (migration 0020, seed, demo, discovery, private
  tiles, shared rendering, four job types, draft-only state, synthetic-only
  guard, permission matrix); `mission-024-docker-smoke.json`;
- Playwright browser check against the Docker stack (timeline/gap, comparison,
  shared rendering apply, real UI job through worker, statistics/trend, viewer
  read-only, axe 0 violations, no external requests, no unexpected console
  errors); `mission-024-browser.json` and four screenshots;
- full local regression: backend compileall exit 0; unit 371 passed, 13 skipped,
  240 deselected; integration 240 passed; frontend 45 tests passed, typecheck
  exit 0, build exit 0.

Khulna pilot: a deterministic, non-boundary OSM water/park candidate (5 features,
3,395 bytes, SHA-256 `ce41a02a…df33d04`) was qualified from a local snapshot and
kept outside the repository. No curator approval exists, ODbL-1.0 is unreviewed
with all permissions false, `INGEST_SYNTHETIC_ONLY` stays active and
`pilot_admission_count = 0`. Real ingestion and publication are **blocked**, and
no real-world temporal comparison is claimed from one OSM snapshot. The Khulna
boundary remains unqualified (9+1 vs 9+5 conflict untouched) and V-02
vertical/compound support remains open.

## 2. Starting-state audit and continuation

- Repository `D:/Development/TERRAMAP`, branch `main`, baseline HEAD
  `ad0f64c8ef1ef7542c329d7d803597ded180686e` (Mission 023 complete).
- Mission 024 began from that clean baseline and was continued from a preserved
  uncommitted working tree after an execution pause; no earlier committed work
  was discarded and no history was rewritten.
- Existing pieces reused: `dataset_version` dates and publication gates,
  processing job/derived-product/worker pipeline, storage abstraction, licence
  permission resolution, MapLibre `MapWorkspace` and raster rendering contract
  from Mission 023.
- Database migration head at Mission 024 start was `0019`; it is `0020` after
  this mission.

## 3. Scope, governance and non-claims

Mission 024 requirements and restrictions applied throughout:

- preserve `INGEST_SYNTHETIC_ONLY`; real data only via explicit default-deny
  admission for one exact qualified dataset/version/checksum/bbox/actions;
- no fabricated geographic data, history, CRS, observation dates or boundaries;
- no arbitrary Khulna boundary changes; V-02 policy preserved;
- raw assets immutable; no licence weakening; no blanket real-data permission;
- no curator impersonation; the Khulna package stops at the blocked human
  approval step;
- modular monolith, NumPy production default, GDAL/rasterio reference-only,
  no microservices/Kubernetes/S3/MinIO, no history rewrite or force push;
- synthetic validation is not represented as real-world verification.

## 4. Architecture and design decisions

ADR-024 (`docs/adr/ADR-024-temporal-gis.md`) records the decisions:

1. reuse `dataset_version` as the observation-period record rather than adding a
   parallel temporal data model;
2. keep observation, publication, ingestion, processing and revision times
   separate and refuse invented observation dates;
3. run temporal analysis as a reproducible `temporal_process` job on exact
   immutable inputs, writing draft derived products only;
4. require identical native grids; refuse rather than resample/reproject;
5. compute area with projected metres or ellipsoidal geodesic cell areas;
6. add a per-version default-deny pilot admission with exact checksum/size/
   bbox/actions and approval prerequisites;
7. compare explicit A/B versions in one MapLibre workspace with shared viewport
   and shared render-config equality.

## 5. Temporal data model and migration 0020

Migration `backend/migrations/versions/0020_temporal_gis.py` (SHA-256
`a7300a8e…10f71`) adds:

- `dataset_version.temporal_kind` (`instant`, `interval`, `unknown`, default
  `unknown`) with validity check, `ingested_at`, `processed_at`, `revised_at`,
  and an `observation_end >= observation_start` check;
- `pilot_admission` table with source/provider/dataset/version/licence,
  `expected_sha256` (64-hex check), positive `file_size_bytes`, source URL,
  optional observation dates/precision, bbox validity check, JSON allowed
  actions, status `pending/approved/rejected/revoked`, requester/decider/audit
  fields and qualification evidence;
- `job.type` adds `temporal_process` with input/target shape constraint and
  queue index;
- `derived_product` adds `temporal_table` kind and secondary result storage
  fields (`result_storage_key`, `result_sha256`, `result_size_bytes`);
- validation rule codes add `PILOT_*` and `TEMPORAL_*` namespaces (with a
  `PILOT_ADMISSION_*` and `PILOT_SUBSET_APPROVED` vocabulary registered).

Downgrade removes only objects added by the revision (and temporal jobs/products
that could not exist before it). Verification on fresh database
`terramap_m024_migrate`:

- `alembic upgrade head` exit 0 → `0020 (head)`;
- `alembic downgrade 0019` exit 0 → `0019`;
- `alembic upgrade head` exit 0 → `0020 (head)`.

`schema` integration test and migration-chain unit test were updated for head
`0020` and `pilot_admission`; both pass.

## 6. Temporal discovery and date semantics

Endpoints and service (`backend/app/modules/temporal/service.py`):

- dataset list/detail report observation count, matching periods, first/last
  observation, period labels, precisions, licence/synthetic metadata and gaps;
- date query (`GET /api/v1/temporal/datasets/{slug}/observations?date=...`)
  returns only published versions whose observation period covers that date;
  there is no implicit "latest" fallback;
- gaps are computed between known contiguous periods and explicitly state that
  missing periods are not interpolated and no synthetic observation is created;
- versions with unknown observation time are reported as unknown and are not
  silently assigned publication dates;
- same licence visibility gate as catalogue/map registry; anonymous callers see
  only public-view-permitted versions (0 for private demo), forbidden slugs
  return 404, and viewers only see visible datasets.

Docker smoke observed the 2021/2022/2024/2025 dataset with one gap:
`2022-12-31` to `2024-01-01`, 366 days, missing year `2023`; query for 2023
returned 0 matches, 2024 returned version `2024`.

## 7. Reproducible temporal analysis jobs and outputs

Operations catalogue: `continuous_difference` (max 2 inputs),
`categorical_transition` (max 2), `land_cover_transition` (max 2),
`temporal_statistics` (1–24 inputs). Job creation requires `JOB_CREATE`
(curator/admin) plus CSRF; viewers/analysts without that action receive 403 (as
recorded in smoke: viewer and analyst job-create 403). Jobs are visible to the
requester or admin; result download re-checks access to every input dataset and
verifies the stored result SHA-256.

Each job records algorithm version `1.0.0`, ordered input versions/assets,
observation periods, asset SHA-256, parameters, alignment decision, output
statistics/matrix/trend, exclusions/reconciliation, derived checksums and
lineage. Successful jobs write unpublished draft derived products:

- continuous/categorical/land-cover: raster GeoTIFF plus structured JSON result;
- statistics/trend: `temporal_table` JSON result (no raster).

Smoke jobs all succeeded as draft products (`continuous_difference`,
`continuous_threshold`, `land_cover_transition`, `temporal_statistics`), with 4
draft derived products and layer count unchanged from 8 to 8 (no auto-publish).

## 8. Change-detection methodology summary

Full equations, preconditions and limits are in
`docs/quality/mission-024-change-methodology.md`. In brief:

- exact-grid precondition with explicit refusal codes for CRS, origin,
  resolution, shape, bands, dtype, categorical schema and missing observation
  time; no reprojection/resampling;
- NoData/NaN excluded in either input; `percentage_change` also excludes
  `earlier == 0`; threshold mode is `abs(difference) > threshold`;
- transition matrix rows = earlier classes, columns = later classes; class codes
  are identifiers; output transition raster uses `i*n + j + 1` with 0 NoData;
- areas use projected CRS pixel area with unit conversion, or ellipsoidal
  geodesic cell area per row for geographic CRSs; pixel and area conservation
  are reconciled and reported;
- statistics are windowed with fixed memory budget; median is returned only
  within the 1,000,000-sample budget else `median_available: false`; OLS trend
  uses actual decimal-year dates, requires at least 3 distinct dates, reports
  R² and two-sided Student-t p-value with `alpha = 0.05`.

## 9. Implementation: backend API, worker and frontend comparison UI

Backend additions:

- `backend/app/modules/temporal/{analysis,runner,service,schemas,models}.py`;
- `backend/app/api/v1/temporal.py`, registered in `router.py`;
- `backend/app/core/temporal_errors.py`;
- migration `0020_temporal_gis.py`;
- ingestion pipeline `_pilot_checks`/`_subset_approved` and rule codes in
  `checks.py`, registration and config updates;
- processing model/runner/worker updates; worker startup imports all ORM model
  modules so derived-product foreign keys resolve when temporal jobs are
  queried.

Frontend additions:

- `TemporalPanel.tsx` in `MapWorkspace.tsx` with `api.ts` types/calls and styles;
- timeline of recorded periods and explicit gap notices, version/period labels,
  synthetic/private identity metadata;
- single-observation selection and explicit A/B comparison in one MapLibre
  workspace with shared viewport; display-config comparison uses render config
  equality (not layer-specific render keys), shows a warning on mismatch and
  offers "Apply A display configuration to B";
- temporal job form (operation, inputs/mode/class schema), result text, JSON
  download, viewer read-only controls;
- `TemporalPanel.test.tsx` and updated workspace tests.

## 10. Synthetic multi-year demo dataset

`backend/scripts/mission024_demo.py` creates deterministic synthetic fixtures
near the fictional Aster Vale grid:

- datasets `syn-24-land-cover` and `syn-24-continuous`;
- versions/years `2021`, `2022`, `2024`, `2025` (2023 intentionally missing);
- 8 published layers `syn-m024-{land-cover,continuous}-{year}`;
- synthetic licence `SYNTH-M024-DEMO`, internal-only, explicit publication
  dates separate from observation periods;
- `--reset` cleanup works: `removed_objects: 8` in both host and Docker reruns.

`docs/quality/mission-024-demo.json` and `mission-024-demo-docker.json` record
fixture SHA-256 values, discovery gaps, periods, layers and reset result. The
demo is synthetic and does not describe real geography.

## 11. Synthetic validation and independent scientific comparison

`backend/scripts/mission024_validation.py` was run with the reference Python
environment (Python 3.14.5, NumPy 2.5.5, rasterio 1.5.2, GDAL 3.12.2, pyproj
3.8.0) and wrote `docs/quality/mission-024-validation.json` with `passed: true`
after the final runner changes.

| Area | Observed result |
|---|---|
| Categorical | 4 periods with missing 2023; known transitions matched truth for 2021→2022, 2022→2024, 2024→2025 and 2021→2025; persistent NoData 144 px and transient 2022 NoData 16 px handled; matrices/class areas match; transition GeoTIFF read back by rasterio; reconciliation true with 0.0 m² difference |
| Continuous | Four modes on 2021→2025 (`difference`, `absolute_difference`, `percentage_change`, `threshold_change`) match independent NumPy reference with maximum absolute difference 0.0; 80 excluded pixels; threshold changed 256 px; percentage zero-denominator case outputs NoData and 100/100/−50 for valid pixels; difference GeoTIFF metadata/value readback matches |
| Statistics and trend | Per-observation stats match independent NumPy; per-pixel stats/trend use actual observation dates (2021-07-02, 2022-07-02, 2024-07-01, 2025-07-02); slope 2.077318670368533/year, R² 0.9998290106713289, p-value 8.549831931687496e-05 matches independent NumPy OLS and independent Simpson integration of the two-sided Student-t tail; guards: 2 observations unavailable, constant series significance null |
| Geodesic area | 24×24 grid at 0.01° near 60 N; row areas ~619,906–624,199 m²; row and matrix areas match independent pyproj recalculation with 0.0 m² difference; degrees-squared unit trap checked; reconciliation true |
| Refusals and gaps | All 13 cases refused with expected codes: CRS mismatch, resolution mismatch, origin mismatch, shape/alignment, float categorical, NoData/class clash, missing/duplicate/non-integer class schema, band range, unknown mode, missing threshold, undeclared class; date query for 2023 returns 0 and 2024 returns match; gap is explicit |

Independent means numerical comparison against separately written NumPy truth,
rasterio/GDAL file readback, pyproj geodesic recalculation, and an independent
Student-t tail integration. It validates the implementation on synthetic
fixtures only; it does not validate real sensor/classification accuracy.

## 12. Benchmarks and operational limits

`backend/scripts/mission024_benchmark.py` passed and wrote
`docs/quality/mission-024-bench.json`. Measurements are single-host Windows wall
clock and tracemalloc Python allocation peaks, not process RSS or I/O
throughput.

- Continuous difference, 64-row strips vs whole-array: windowed peak memory
  1.4 MB at 512², 2.9 MB at 1024², 5.8 MB at 2048², 11.5 MB at 4096² (vs
  9.2 / 37.0 / 148.0 / 592.0 MB whole-array temporaries); sums, valid counts and
  excluded counts match; times 3.6 / 25.4 / 123.8 / 447.0 ms windowed vs
  5.6 / 17.0 / 70.0 / 280.5 ms whole-array.
- Categorical transition: windowed peaks 1.5 / 2.9 / 5.9 / 11.8 MB vs
  11.7 / 47.0 / 187.9 / 751.8 MB whole-array; matrices match and pixel/area
  conservation true; times ~21 / 132 / 410 / 1681 ms.
- Statistics: 512² (median available) 2.9 ms / 2.5 MB; 1024² and 2048² exceed
  the 1M median sample budget (`median_available: false`) at 18.4 / 104.7 ms and
  9.0 / 10.0 MB; mean/stddev/counts remain valid.
- Strip budget: 64 MB budget at width 2048 → 512 rows; 1 MB → 16 rows;
  10,000,000-pixel width under 1 MB refused with `TEMPORAL_RESULT_LIMIT`.

Limits: whole-array comparison inputs are already loaded in the benchmark;
windowed timing is not always faster, but bounds working memory. No claim is
made for real raster I/O, larger widths, other hardware or all CRSs.

## 13. Khulna OSM pilot qualification

`backend/scripts/mission024_khulna_pilot.py` (SHA-256 `1ca4fee6…f7053`) parses the
local OSM XML snapshot (7,830,995 bytes, SHA-256
`e7ef1f182c4ab6f38bd6b811f39b35814ac419b52b54cbd7542b510a385dd7c1`) for the
requested bbox `89.550,22.810,89.565,22.820` and selects only closed ways with
`natural=water` or `leisure=park` wholly inside the bbox. Boundary relations and
boundary-tagged data are excluded; 4 bbox-crossing ways are excluded without
clipping; 0 invalid geometries result.

Candidate (kept outside the repository): 5 features (3 water, 2 park), 41
vertices (31 water, 10 park), 3,395 bytes, SHA-256
`ce41a02a91af77b3f5d76b4e8acce21fcdb5ff8d571a6ee3f34b8b704df33d04`, EPSG:4326
longitude/latitude, bbox `[89.550509, 22.8112312, 89.5638559, 22.8173958]`,
deterministic rerun. Geodesic area: water 2,753.910 m², park 4,014.447 m², total
6,768.356604 m². OSM edit timestamps 2017-03-13 to 2018-01-09 are marked as edit
metadata, not observation dates; observation precision is `unknown`.

Technical qualification passed. Full report:
`docs/quality/mission-024-khulna-qualification.md`; evidence:
`docs/quality/mission-024-khulna-pilot-qualification.json`. No raw OSM or
candidate artifact is committed.

## 14. Khulna approval package and blocked ingestion status

`docs/quality/mission-024-khulna-pilot-admission-pending.json` records a prepared
but **not submitted** admission payload for slug `khulna-osm-water-parks-snapshot`,
version `snapshot-2026-12-19`, licence `ODbL-1.0`, exact candidate SHA-256/size,
candidate bbox, allowed actions `["internal_view","internal_analysis"]`, no
observation dates, and qualification evidence reference.

Blocked reasons (all remain open):

1. no explicit curator approval was requested or granted, and none was
   impersonated;
2. ODbL-1.0 is unreviewed with all five permissions false; approval would fail
   closed until a human licence review and permission set exist;
3. `INGEST_SYNTHETIC_ONLY` stays active;
4. ODbL share-alike/attribution obligations need a human licence decision;
5. one OSM snapshot has no fixed observation epoch or completeness guarantee and
   cannot support real temporal comparison.

Docker smoke governance check confirms: `pilot_admission_count: 0`, ODbL
licence `unreviewed`, 0 allowed permissions, 0 non-synthetic bronze assets,
8 assets under `SYNTH-M024-DEMO`, 0 WorldCover/Copernicus assets; a non-synthetic
source is blocked with `PILOT_ADMISSION_REQUIRED` and `INGEST_SYNTHETIC_ONLY`.
Readiness details: `docs/quality/mission-024-khulna-ingestion-report.md`.
**No real Khulna ingestion or publication occurred.**

## 15. Security, permissions, licence and governance verification

- Anonymous caller: temporal dataset list 200 but 0 private datasets; private
  tile request 404.
- Viewer: sees 2 visible demo datasets, detail 200, tile 200 with
  `Cache-Control: private, no-store`, no ETag, job creation 403; browser UI is
  read-only (4 timeline buttons, compare visible, run/apply buttons 0,
  read-only note shown).
- Analyst (demo role): dataset list 200, job creation 403 (no `JOB_CREATE`).
- Curator: CSRF-protected job creation, render/shared-config updates and
  publish/approval powers as before; pilot decisions require
  `PERMISSION_DECIDE`.
- Licences: no existing permission widened; `SYNTH-M024-DEMO` is synthetic and
  internal only; ODbL remains unchecked/unapproved; synthetic-only guard blocks
  real ingestion at discovery.
- Immutability/lineage: inputs are immutable assets; derived products are new
  draft rows with checksums and lineage; no layer auto-published; raw Khulna
  candidate kept outside repo; no hidden credential printed or committed.
- Result retrieval re-checks access to all inputs and verifies stored result
  SHA-256 before returning JSON.

## 16. Docker build and operational verification

Final local Docker images (Docker 29.10.1, Compose v5.8.1) after all fixes:

| Image | Image ID | Created (UTC) |
|---|---|---|
| `terramap-backend:latest` | `sha256:a6ce0d86ca69d48d3e51d86cb806bb26530cc262eaddc270e2db80ad3c9a0896` | 2026-12-19T13:12:39Z |
| `terramap-worker:latest` | `sha256:d6e90c530785202868033a13b6fa6b87154c40c7de94a733cfa447adda192d6a` | 2026-12-19T13:12:39Z |
| `terramap-migrate:latest` | `sha256:196f433c269e270ca212f4b32dbf35e87a8fae21153f442ec61323d34d545e27` | 2026-12-19T13:12:39Z |
| `terramap-frontend:latest` | `sha256:c568de2baffaedc6493aea092b010b4f4b22c2b87ef5e7a09b0d2c2bb07ea782` | 2026-12-19T13:20:27Z |

Build commands exited 0. Stack health: db, backend, frontend healthy; worker
running (service has no healthcheck; it processed smoke/browser jobs). HTTP
checks re-observed: `http://127.0.0.1:5173/` 200,
`http://127.0.0.1:5173/api/v1/health` 200,
`http://127.0.0.1:8000/api/v1/ready` 200. Full build record:
`docs/quality/mission-024-docker-build.json`.

Disposable-DB smoke (`docs/quality/mission-024-docker-smoke.json`, DB
`terramap_m024_smoke`, PostgreSQL 16.4, migration `0020`) passed: migrations/
seed, synthetic demo, discovery/gaps/date queries, private tile headers,
shared rendering config update/reapply, four temporal jobs, draft-only state,
synthetic-only guard, ODbL unreviewed state and role permission matrix.

## 17. Browser and UI verification

`frontend/scripts/check-temporal.mjs` (Playwright + axe-core) ran against the
Dockerized app and passed (`docs/quality/mission-024-browser.json`). It checked:

- canvas/workspace present, synthetic warning visible;
- timeline with 4 periods and 2023 gap; synthetic identity and observation/
  publication dates shown separately; timeline switches one observation;
- explicit A/B comparison of 2021 and 2025 in one workspace with both
  observations and shared viewport; shared rendering config change on the later
  layer triggers warning; "Apply A display configuration to B" makes configs
  equal again;
- private temporal tiles delivered; land-cover transition job run through the
  UI worker path and rendered with matrix/area/reconciliation/download;
- temporal statistics/trend UI result (4 observations on actual dates, slope,
  R², p-value, download JSON);
- viewer read-only state (no run/apply buttons); axe violations 0; no external
  requests; only expected tile-boundary 404s and anonymous `/auth/me` 401 probe
  classified; 0 unexpected console errors.

Screenshots (reviewed as saved outputs, not human visual sign-off):
`docs/quality/mission-024-browser-map.png`,
`mission-024-browser-timeline.png`, `mission-024-browser-result.png`,
`mission-024-browser-viewer.png`. No human screen-reader audit was run.

## 18. Test and regression results

Local results on 2026-12-19:

| Check | Command | Result |
|---|---|---|
| Backend compile | `python -m compileall -q app migrations` | exit 0 |
| Backend unit | `pytest -q -m "not integration"` | **371 passed, 13 skipped, 240 deselected** |
| Backend integration | `pytest -q -m integration` (portable PostgreSQL 16.10/PostGIS 3.4.2, `terramap_m023`) | **240 passed** |
| Frontend tests | `npm run test` | **45 passed** |
| Frontend typecheck | `npm run typecheck` | exit 0 |
| Frontend build | `npm run build` | exit 0 |
| Validation script | reference Python with rasterio/GDAL/pyproj | passed |
| Benchmark script | `.venv/Scripts/python.exe backend/scripts/mission024_benchmark.py` | passed |
| Migration cycle | fresh DB upgrade/downgrade/upgrade | exit 0 / `0020`→`0019`→`0020` |
| Khulna pilot package | `mission024_khulna_pilot.py` | passed, pending approval |
| Docker smoke | `mission024_docker_smoke.py` in backend container | passed |
| Browser check | `node scripts/check-temporal.mjs` | passed |

Targeted new tests include `backend/tests/unit/test_temporal_analysis.py`,
`backend/tests/integration/test_temporal_api.py`,
`frontend/src/features/map/TemporalPanel.test.tsx`, plus updated ingestion
pipeline, migration-chain, schema and workspace tests. Remote CI run
`50649458586` passed all five jobs (`writer-interop`, `frontend`, `backend`,
`rust`, `migrations`) on pushed commit
`0d8dc7dd02e9bb528f0fb17a561d15cf397cfe36`; see `docs/quality/mission-024-ci.json`.

## 19. Bugs found and fixed during verification

- `transition_raster` mutated accumulator/read-only state; corrected so render
  helper only reads and verifies schema, with regression test.
- NaN/Infinity values could break JSON storage/response; added `_json_safe`
  string serialization and validation; aligned statistics result keys
  (`count/minimum/maximum/mean/median/median_available/population_stddev/
  total_pixels/excluded_pixels`) across runner/tests/frontend.
- `TEMPORAL_RESULT_LIMIT` strip-sizing path passed invalid keyword arguments to
  `TemporalAnalysisError`; fixed to positional detail dict, caught by benchmark.
- Statistics band path had the same invalid error constructor usage; fixed to
  positional detail dict.
- Worker daemon failed with `NoReferencedTableError` on derived-product foreign
  keys (`crs`, `asset`) during browser UI jobs; fixed by importing all ORM model
  modules at worker startup and rebuilding backend/worker/migrate images.
- Shared rendering check in `TemporalPanel` initially compared render keys
  (layer-specific); corrected to compare render configs and updated fixtures/
  tests; browser test proves mismatch warning and apply flow.
- Timeline buttons tripped axe `label-content-name-mismatch` because version
  spans lacked an explicit space; fixed visible text/aria-label to
  `version {version_label}` and re-ran axe with 0 violations.
- Schema integration test expected old migration head; updated to `0020` and
  `pilot_admission` table check.

## 20. Limitations, deferred and blocked capabilities

**Blocked by governance (not implemented as real use):**

- Real Khulna OSM ingestion/publication: no curator approval, ODbL unreviewed
  with all permissions false, `INGEST_SYNTHETIC_ONLY` active, pending payload
  only.
- Real-world temporal change validation: one OSM snapshot is not a fixed time
  series; no multiple licensed compatible real observation periods.
- Khulna authoritative boundary: unqualified; 9+1 vs 9+5 conflict untouched;
  ADM-09 remains rejected as authoritative boundary.
- Vertical/compound CRS temporal analysis and delivery: V-02/V-284 remain open;
  unsupported transforms are refused, not approximated.

**Deferred/limits:**

- Analysis requires identical grids; alignment/reprojection is an explicit
  separate step (not automatic).
- Median is computed only within the fixed 1M-sample budget; otherwise
  unavailable (`median_available: false`).
- GeoTIFF output is float32 for difference modes and int32 transition index;
  BigTIFF/large-raster streaming remains outside this mission.
- Numerical results validated on synthetic fixtures; no real sensor accuracy,
  classification accuracy or OSM completeness claim.
- Human accessibility audit and real-data operational verification are not
  done; automated axe check passed.
- Pre-generated raster tiles/windows beyond on-demand delivery and PMTiles remain
  deferred from earlier missions.

## 21. Evidence register

| Evidence | Path |
|---|---|
| Validation | `docs/quality/mission-024-validation.json` |
| Benchmarks | `docs/quality/mission-024-bench.json` |
| Host synthetic demo | `docs/quality/mission-024-demo.json` |
| Docker synthetic demo | `docs/quality/mission-024-demo-docker.json` |
| Docker disposable smoke | `docs/quality/mission-024-docker-smoke.json` |
| Docker build/stack | `docs/quality/mission-024-docker-build.json` |
| Browser check | `docs/quality/mission-024-browser.json` |
| Browser screenshots | `docs/quality/mission-024-browser-{map,timeline,result,viewer}.png` |
| Khulna qualification JSON | `docs/quality/mission-024-khulna-pilot-qualification.json` |
| Khulna pending admission JSON | `docs/quality/mission-024-khulna-pilot-admission-pending.json` |
| Khulna qualification report | `docs/quality/mission-024-khulna-qualification.md` |
| Khulna ingestion readiness/blocked report | `docs/quality/mission-024-khulna-ingestion-report.md` |
| Change methodology | `docs/quality/mission-024-change-methodology.md` |
| ADR | `docs/adr/ADR-024-temporal-gis.md` |
| CI record | `docs/quality/mission-024-ci.json` |
| Verification register | `docs/verification-tasks.md` (V-285 … V-301) |

## 22. Acceptance matrix A–T

| ID | Acceptance criterion | Status | Evidence / note |
|---|---|---|---|
| A | Temporal metadata model preserves separate observation/publication/lifecycle times and explicit kind/precision; migration `0020` is reversible and at head | **Implemented and verified** | Migration 0020 fresh-DB upgrade→0019 downgrade→0020 re-upgrade exit 0; schema/migration tests pass; demo dates/gaps separate |
| B | Temporal discovery API lists visible datasets/observations/gaps and answers date queries without latest fallback or interpolation; licence/visibility gates apply | **Implemented and tested** | `test_temporal_api.py`; Host/Docker demo; smoke discovery/date queries; anonymous/viewer checks |
| C | Reproducible temporal jobs resolve exact immutable inputs, record algorithm/version/parameters/checksums, enforce roles/CSRF/idempotency/cancel, and write draft-only derived products with lineage | **Implemented and tested** | Worker/smoke four jobs succeeded as drafts; 4 draft products; layer count unchanged; result access/checksum checks |
| D | Continuous change detection supports difference, absolute difference, percentage change (zero denominator handled) and threshold change with NoData/NaN exclusion | **Implemented and independently validated** | Validation modes 2021→2025 max diff 0.0; zero denominator case; GeoTIFF readback; benchmark numerical match |
| E | Categorical/land-cover transition reports matrix, changed/unchanged, gains/losses/net change, transition GeoTIFF, projected/geodesic areas and reconciliation | **Implemented and independently validated** | Four periods/missing 2023, truth-matched matrices, rasterio readback, 0.0 m² area difference, pyproj agreement |
| F | Temporal statistics and OLS trend use windowed processing, exact stats, bounded median and actual observation dates with explicit availability guards | **Implemented and independently validated** | Validation NumPy/stats/trend/Simpson t tail match; 2-obs and constant-series guards; benchmark median budget |
| G | Incompatible grids/inputs/categorical schemas/observation times are refused with stable error codes; no silent resampling/reprojection | **Implemented and tested** | 13 validation refusal cases passed; unit/integration tests; methodology documents contract |
| H | Independent scientific/reference comparisons are recorded and pass on synthetic multi-year data | **Passed (synthetic)** | `mission-024-validation.json` with NumPy truth, rasterio/GDAL 3.12.2, pyproj 3.8.0, independent t-tail integration; not real-world validation |
| I | Benchmarks record time/memory ceilings, strip budget behavior and explicit result-limit refusal | **Passed (documented ceilings)** | `mission-024-bench.json` 512²–4096²; median budget; impossible-width `TEMPORAL_RESULT_LIMIT`; host-only measurements |
| J | Frontend timeline shows recorded periods, gaps, synthetic identity and separate observation/publication dates; switches a single explicit observation | **Operationally verified (browser)** | `check-temporal.mjs` timelineFourPeriodsAndGap, syntheticIdentityAndDates, timelineSwitchesSingleObservation passed |
| K | Comparison UI shows explicit A/B versions in one MapLibre workspace with shared viewport and shared rendering config warning/apply | **Operationally verified (browser)** | `comparisonExplicitVersionsSharedRendering`, `sharedRenderingWarningShown`, `sharedRenderingAppliedAndMatched` passed |
| L | Temporal workflow is usable from UI through worker, supports statistics/trend/result download, viewer read-only and accessibility | **Operationally verified (browser); automated a11y only** | UI job + stats passed; viewer read-only; axe 0; 0 unexpected console errors; no human screen-reader audit |
| M | Default-deny pilot admission enforces exact dataset/version/licence/SHA-256/size/actions/bbox subset, approval prerequisites, expiry/revocation and audit; `INGEST_SYNTHETIC_ONLY` remains active | **Implemented and tested (synthetic/live guard)** | Migration 0020; pipeline/unit/integration tests; Docker smoke governance check; `pilot_admission_count = 0` |
| N | Khulna OSM non-boundary pilot candidate is qualified reproducibly with exact snapshot/candidate hashes, bbox, geometry/area details and no boundary data | **Prepared and technically qualified; no real ingestion** | `mission-024-khulna-pilot-qualification.json`; 5 features, 3,395 bytes, SHA-256 `ce41a02a…df33d04`; candidate outside repo; edit timestamps not observation dates |
| O | Khulna approval package is complete and human approval is not impersonated; no real row/asset/version/layer/permission is created | **Pending curator approval — blocked as required** | `mission-024-khulna-pilot-admission-pending.json`; quality report; 0 explicit approvals; ODbL unreviewed/all permissions false; pending payload not submitted |
| P | Real Khulna ingestion/publication and real-world multi-period comparison respect governance and Khulna boundary limits | **Blocked, not claimed** | `INGEST_SYNTHETIC_ONLY` active; single OSM snapshot not a time series; Khulna boundary 9+1 vs 9+5 unresolved; V-02/V-284 open; no real data |
| Q | Synthetic multi-year demo and Docker operational verification cover demo lifecycle, discovery, private delivery, rendering, jobs, permissions and governance | **Operationally verified (Docker)** | Host + Docker demo reruns/reset (`removed_objects: 8`); disposable smoke `mission-024-docker-smoke.json` passed |
| R | Migration `0020` upgrade→downgrade→re-upgrade verified on fresh disposable DB and migration/schema tests updated | **Passed** | `terramap_m024_migrate` cycle exit 0 (`0020`→`0019`→`0020`); migration-chain/schema tests pass |
| S | Full local regression (backend compile/unit/integration, frontend tests/typecheck/build) and required report/ADR/methodology/docs updates pass | **Passed local + remote CI** | Unit 371 passed/13 skipped; integration 240 passed; frontend 45 passed; typecheck/build exit 0; 23-section report, ADR-024, methodology, Khulna reports, README/capability/register/API/operations docs; CI run 50649458586 all five jobs success on 0d8dc7dd |
| T | Governance and non-fabrication constraints hold; no unapproved real data, licence weakening, history rewrite or blanket permission; remote CI green on pushed main | **Passed governance verification + remote CI** | No real ingestion; `INGEST_SYNTHETIC_ONLY`; raw/candidate files outside repo; no force push; CI run 50649458586 success (backend, migrations, rust, writer-interop, frontend); `docs/quality/mission-024-ci.json` |

Blocked/deferred rows are not failures hidden as passes: P is blocked by missing
human approval/licence decisions and by the absence of a real multi-period data
source; N/O are completed preparation work only. Rows S/T record the observed
remote CI result for pushed commit `0d8dc7dd02e9bb528f0fb17a561d15cf397cfe36`.

## 23. Verdict, open gates and next actions

**Verdict:** Mission 024 is complete for all work permitted under current
governance: temporal discovery, reproducible change/statistics/trend analysis,
synthetic validation and benchmarks, demo, frontend comparison UI, Docker and
browser operational verification, local regression, documentation and a
complete Khulna qualification/approval-pending package. Real Khulna
ingestion/publication remains **blocked** at explicit human curator approval and
licence review; no real data was ingested or published.

Open gates and next actions:

1. Human curator/licence review of ODbL-1.0 attribution and share-alike terms,
   then explicit pilot admission decision for the exact candidate checksum;
2. If approved, an authorised operator may ingest the exact candidate and
   review draft derived products separately before any publication;
3. Resolve Khulna authoritative boundary (9+1 vs 9+5) and V-02 vertical/
   compound policy before claiming boundary or vertical analysis;
4. Acquire multiple licensed, compatible real observation periods before any
   real-world temporal validation;
5. Keep `INGEST_SYNTHETIC_ONLY` active until a human changes governance.

Commits pushed to `origin/main` for this mission: `ba69e95ab0c7706a2d98b6d45b6c116cf943ed6c`
(backend, migration, pilot gate, scripts/tests), `0ab40c9` (temporal comparison
UI and browser check) and `0d8dc7dd02e9bb528f0fb17a561d15cf397cfe36` (docs and
evidence). Remote CI run `50649458586` passed all five jobs on
`0d8dc7dd02e9bb528f0fb17a561d15cf397cfe36`; the follow-up CI-record commit and
its CI confirmation are reported in the delivery response.
