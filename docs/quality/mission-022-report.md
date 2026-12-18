# Mission 022 — Raster data infrastructure and processing readiness report

- **Date:** 2026-12-18
- **Repository:** `D:\Development\TERRAMAP`
- **Branch:** `main`
- **Baseline:** `05f7a9bf7e08a6b82a4c12c9355ffb0f66b3ab31` (Mission 021)
- **Implementation commit:** `ce30f91c89fe0f3b11d7bd8cb9ef899f04066899`
- **Migration head:** `0019` (unchanged; no new migration)
- **Guards preserved:** `INGEST_SYNTHETIC_ONLY` active; no WorldCover,
  Copernicus DEM or other real data; no real bronze asset, real licence
  approval or real permission; default deny; no institution contact; V-02
  remains blocked; no vertical datum invented.

## 1. Starting-state audit

- Repository path `D:\Development\TERRAMAP`, branch `main`, HEAD at start
  `05f7a9bf7e08a6b82a4c12c9355ffb0f66b3ab31`, working tree clean.
- Remote `origin` is `https://github.com/razibulbari/TERRAMAP.git`.
- Migration head was `0019_multi_asset_manifest.py`.
- Mission 021 CI run `49981244039` was confirmed through the GitHub API:
  status `completed`, conclusion `success`, head sha
  `05f7a9bf7e08a6b82a4c12c9355ffb0f66b3ab31`.
- Mission 021 report, migration `0019`, multi-asset manifest/completeness code,
  raster reader/writer, processing runner, statistics and map delivery code
  were inspected. Existing tests were re-run before and after changes.

## 2. Mission 021 Docker carry-forward result

- Mission 021 could not run Docker verification because the Docker daemon was
  not reachable. Mission 022 started Docker Desktop from
  `D:/Development/Tools/Docker/Docker Desktop.exe`; the daemon became
  available (`Server Version: 29.10.1`).
- Existing stack containers (`terramap-db`, `terramap-backend`,
  `terramap-worker`, `terramap-frontend`) were already healthy.
- `docker compose build backend worker migrate` succeeded with the Mission 022
  code; `docker compose up -d --no-build` recreated those services. The migrate
  service exited 0; migration head remains `0019`.
- A full `docker compose up --build -d` was attempted first. Backend/worker/
  migrate image layers finished, but the frontend `npm ci` build step made no
  progress for more than 25 minutes and was stopped. The existing healthy
  frontend image was kept. Host `npm run typecheck`, tests and build passed.
- After backend recreation, the nginx frontend proxy returned 502 for
  `/api/v1/health` because nginx held the old backend container IP. Restarting
  the frontend container resolved it; `/api/v1/health` and `/api/v1/ready`
  through `http://127.0.0.1:5173` then returned 200. No code change was needed.
- Health checks: `http://127.0.0.1:8000/api/v1/health` 200 `{"status":"ok"}`;
  `/api/v1/ready` 200 with `db`, `storage`, `cache`, `storage_range_test` true;
  `/api/v1/version` 200; frontend `/` 200.

## 3. Existing raster architecture

| Component | State before Mission 022 | Mission 022 evaluation |
|---|---|---|
| TIFF metadata | Classic TIFF, affine tags, GeoKeys, NoData, overviews; ModelTransformation and BigTIFF unsupported | Kept; no parser replacement |
| Pixel reader | Own NumPy decoder, windowed, local/HTTP byte source, byte counting | Kept; fixed nearest out-of-bounds indexing bug in new reprojection path only |
| Statistics | `band_statistics`, `mask_statistics` exact float64 with NoData/NaN exclusion | Extended with exact windowed statistics, histogram and sampled estimate |
| Ingestion | Synthetic-only pipeline, immutable bronze, raster profile registration | Reused unchanged; Docker smoke exercised it |
| Processing | Four operations; windowed temp GeoTIFF; derived product; lineage; retries/cancellation | Added `mosaic` and `reproject`, both using the same pipeline |
| Writer | Striped classic GeoTIFF; projected GeoKeys; geographic GeoKeys missing | Added geographic GeoKeys; COG writer added |
| Delivery | Vector tiles only; raster layer returns `RASTER_SERVING_NOT_IMPLEMENTED` | Evaluated and deferred; refusal preserved |
| Dependencies | NumPy default; no GDAL/Rasterio production dependency; Rust not packaged | Unchanged; GDAL/rasterio only in disposable test environment |

Known limits are still current: no GDAL production dependency, no BigTIFF, no
ModelTransformation, vertical datum conversion blocked by V-02, Rust extension
not in the Docker runtime.

## 4. Multi-tile raster implementation

- Extended `dataset_version.asset_manifest` expected-asset entries with optional
  `width`, `height`, `bands`, `dtype`, `nodata`, `pixel_size`, `origin`,
  `pixel_interpretation`; accepted by `version_schemas.ExpectedAssetIn` and
  normalised/validated in `catalog/completeness.py`.
- Completeness now reports `profile_mismatches`, `bands_conflicts`,
  `dtype_conflicts`, `nodata_conflicts`, `grid_misalignments`,
  `pixel_interpretation_conflicts` and `coverage_gaps` (area via Shapely
  difference) in addition to Mission 021 missing/duplicate/checksum/CRS/coverage.
- Blocking rule `VERSION_RASTER_CONSISTENT` added in `catalog/curation.py`.
  Availability, technical validity, spatial compatibility, coverage, version
  qualification and approval remain separate states.
- Synthetic fixtures cover adjacent tiles, overlapping tiles, gaps, missing
  tiles, duplicate entries, misaligned origins, different resolution/CRS,
  different sample types, band counts and NoData conventions. A conflicting
  version is reported as `conflict`, not as a valid mosaic.

## 5. Mosaicking evaluation

- Implemented `processing/mosaic.py` and operation `mosaic`: `first`,
  `priority`, `last`, `min`, `max`, `mean` policies; mean refused for integers/
  categorical; different source NoData mapped to explicit output NoData; no
  source NoData and no explicit `output_nodata` refuses with
  `MOSAIC_NODATA_REQUIRED`; grid/CRS/bands/dtype/orientation checks; multi-parent
  lineage in the runner; windowed reads via `read_mosaic_window` and
  `intersecting_sources`.
- Virtual mosaic planning exists as a read-only abstraction. No persistent
  mosaic table, HTTP endpoint, cache or external raster service was introduced.
- Independent validation against a NumPy reference built from rasterio 1.5.2 /
  GDAL 3.12.2 reads: 92 x 40 tile mosaic, 0 pixel mismatches out of 3 680, 478
  overlap pixels, 1 uncovered NoData pixel; gap fixture: gap columns all NoData
  255, never 0, uncovered 162 = 160 gap cells + 2 left NoData pixels.
- Limits: aligned grids only (no implicit resampling), 512 source maximum,
  physical output written through the striped writer, no streaming COG mosaic.

## 6. Reprojection and resampling results

- Implemented `processing/resample.py` and operation `reproject` with explicit
  `target_srid`, `resolution`, `method`, `categorical`, optional `extent` and
  `output_nodata`.
- Methods: `nearest` (exact, default), `mode` (categorical, deterministic
  smallest tie-break), `bilinear` (continuous only, NoData neighbours dropped
  and weights renormalised), `average` (continuous float only). Cubic evaluated
  and deferred. Bilinear/average refused for categorical by default.
- CRS transformation uses `crs.service.plan_transformation`; reverse transform
  is verified with `allow_ballpark=False` and missing-grid check. Vertical and
  compound CRSs are refused with `REPROJECTION_VERTICAL_NOT_SUPPORTED`; V-02
  unchanged.
- Numerical validation: nearest 1 472/1 472 pixels equal GDAL (0 mismatch);
  bilinear analytic plane max difference 1.53e-5 and GDAL max difference 0.361
  (mean 0.030, tolerance 0.5); pyproj vs rasterio centre transform error 0.0
  degrees; NoData masks equal for both methods.
- Limits: horizontal only; cubic absent; reference windowed path not a GDAL
  replacement for very large rasters; repeated reprojection error not claimed
  lossless.

## 7. NoData and edge-handling results

| Behaviour | Result | Evidence |
|---|---|---|
| Source NoData/NaN excluded from statistics and sampling | Yes | `test_raster_statistics.py`, independent stats check |
| Different NoData values across tiles | Mapped to explicit output NoData | `test_mosaic.py`, `test_different_nodata_values_across_tiles_are_mapped_to_output` |
| Output NoData requirement | Refused when neither inherited nor explicit | mosaic `MOSAIC_NODATA_REQUIRED`, reproject `REPROJECTION_NODATA_REQUIRED` |
| Gap pixels in mosaic | Output NoData, not zero | independent gap check (all 160 gap cells = 255) |
| Out-of-bounds reprojection pixels | Output NoData; nearest index clipping fixed | benchmark exposed `IndexError`; fix covered by independent validation |
| Partial source windows | Clamped safely to source bounds | `_read_window_safe`, unit tests and 1024² benchmark |
| Fully masked output | All output NoData, no zero invention | plan/reader logic and tests |
| Shared CRS metadata vs coordinate transform | Distinct operations; explicit target CRS required | resample module and vertical refusal tests |

## 8. COG and overview evaluation

- Implemented `processing/cog.py` (`CogSpec`, `write_cog`, `cog_summary`):
  tiled DEFLATE classic GeoTIFF, internal halving overviews marked
  `NewSubfileType = 1`, overview methods `nearest`/`mode`/`average` (average
  requires float + `continuous=true`), GeoKeys, NoData tag, metadata before
  data, overview tile data before main tile data, in-memory `max_bytes` refusal.
- A first layout wrote main tile data before overview tile data; independent
  `rio-cogeo` strict validation rejected it. The writer was fixed to write the
  smallest overview first and the main image last; validation then passed with
  0 errors and 0 warnings for both categorical and continuous fixtures.
- Independent checks: rasterio/GDAL pixel round-trip exact; overview levels
  `[2, 4, 8, 16, 24, 48]` for 48 x 64; 16 x 16 tiles; CRS, NoData, transform and
  tifffile read agree. Legacy Mission 010/011 reader disagreements are not
  rewritten here.
- Limits: input array and compressed tiles are held in memory (512 MiB default
  maximum); classic TIFF only; no BigTIFF, mask band, predictor or streaming
  COG generation. GDAL/rasterio/rio-cogeo stay test-only (ADR-022).

## 9. Raster metadata and statistics

- `raster_ops.windowed_statistics`: exact per-band count, valid, NoData,
  minimum, maximum, mean, standard deviation, valid percentage, optional exact
  histogram, window count; float64 arithmetic; NoData and NaN excluded.
- `categorical_histogram`: exact counts; refuses more than `max_bins` distinct
  values with `RASTER_HISTOGRAM_TOO_MANY_BINS` instead of truncating.
- `sampled_statistics`: deterministic row sample, explicitly marked
  `estimated: true`; never presented as exact.
- Validated against rasterio main-band reads with NumPy float64 statistics:
  3 069 valid pixels, 3 NoData, min 250.75, max 367.0, mean 308.87463343108504,
  stddev 24.942254604352126, 156 distinct values, histogram equal.
- Manifest and profile metadata continue to be extracted by the existing
  reader; geographic GeoKeys are now written for geographic SRID outputs.

## 10. Large-raster benchmarks

Script: `backend/scripts/mission022_benchmark.py`; data:
`docs/quality/mission-022-bench.json`. Synthetic fixtures only; host Python
3.14.5, NumPy 2.5.5; peak memory is Python `tracemalloc` allocation peak, not
total RSS.

| Fixture | File | Exact windowed statistics | Sampled statistics (estimated) |
|---|---|---|---|
| 1024 x 1024 x 1 uint8 | 1.0 MB | 33.4 ms, 6.31 MB peak, 2 windows | 701.6 ms, 10.92 MB |
| 4096 x 4096 x 1 uint16 | 32.0 MB | 756.7 ms, 7.01 MB peak | 588.6 ms, 28.07 MB |
| 4096 x 4096 x 3 uint8 | 48.0 MB | 2 039.3 ms, 10.51 MB peak | 1 241.4 ms, 28.13 MB |
| 8192 x 8192 x 1 uint8 | 64.0 MB | 2 954.3 ms, 6.51 MB peak | 1 251.0 ms, 104.13 MB |

- Mosaic: two 2048 x 2048 uint8 tiles with 128-column overlap → 3968 x 2048
  output. Full-window read: 363.3 ms, 114.89 MB peak. 512 x 512 windowed scan
  (32 windows): 173.6 ms, 5.25 MB peak, bytes read 46 137 344.
- Reprojection: 1024 x 1024 float32 EPSG:32646 → EPSG:4326 (747 x 694):
  nearest 174.4 ms, 50.49 MB peak; bilinear 355.3 ms, 96.44 MB peak.
- COG: 2048 x 2048 uint8 nearest overviews: 356.6 ms, 13.0 MB peak, 1 700 107
  bytes output; 1024 x 1024 float32 average overviews: 216.7 ms, 30.0 MB peak,
  4 932 100 bytes output.
- Operational ceilings observed: exact statistics scale with window buffers,
  not whole raster size (≤ 10.5 MB peak up to 64 MB file); 512-window mosaic
  reads keep peak near 5 MB while a full-output request scales with the output
  and overlapping source windows; sampled statistics on 8192² uses about
  104 MB because sampled rows are loaded as windows. COG is limited by the
  in-memory `max_bytes` setting (default 512 MiB); streaming is deferred.
- No prior benchmark directly covered mosaic, reprojection or the COG writer;
  Mission 011/018 measured decoder/statistics/COG read behaviour on different
  fixtures, so numbers are not mixed. Benchmark figures are synthetic and are
  not used as the only optimization target.

## 11. Raster delivery implementation

- Evaluated XYZ/TMS tiles, raster window endpoints, COG range reads, on-demand
  rendering, cached tiles and virtual mosaic delivery in
  `docs/quality/mission-022-raster-delivery.md`.
- Decision: **deferred**. No raster tile endpoint, raster map layer, raster
  frontend UI or separate tile server was added. `RASTER_SERVING_NOT_IMPLEMENTED`
  remains; no restricted or unapproved raster can be exposed because no raster
  delivery path exists. Existing vector delivery/permission/cache behaviour is
  unchanged.

## 12. Independent validation results

Reference tools installed only in a disposable test venv (`/tmp/rioenv3`):
rasterio 1.5.2 (GDAL 3.12.2), rio-cogeo 7.1.0, tifffile 2026.12.12, Python
3.14.5, NumPy 2.5.5. Script: `backend/scripts/mission022_validation.py`; output:
`docs/quality/mission-022-validation.json`.

| Check | Reference | Result |
|---|---|---|
| Tile read-back | rasterio metadata + pixels | shape, dtype, CRS EPSG:32646, transform, NoData, pixels equal |
| Mosaic | NumPy composition from rasterio reads | 0 mismatches; grid/origin/pixel size equal |
| Mosaic gap | independent pixel expectation | incomplete coverage detected; gap NoData not zero; counts match |
| Reprojection nearest | `rasterio.warp.reproject` nearest | 0 mismatches, 1 472 pixels, NoData mask equal |
| Reprojection bilinear | analytic plane + GDAL bilinear | analytic max 1.53e-5; GDAL max 0.361, mean 0.030; mask equal; tensor tolerance recorded |
| COG categorical | `rio_cogeo.cog_validate(strict=True)` + rasterio | valid, 0 errors, 0 warnings; exact main-level round-trip |
| COG continuous | same | valid, 0 errors, 0 warnings; exact round-trip |
| Statistics/histogram | rasterio read + numpy float64 | all values and 156-bin histogram equal; sampled marked estimated |

Known difference recorded: bilinear differs from GDAL's approximate warp
transformer by up to 0.361 (mean 0.030) on the test plane; the analytic check
shows TERRAMAP evaluates the plane to 1.53e-5. Nearest is exact. Not verified:
vertical datum conversion (blocked V-02), cubic resampling (deferred), repeated
reprojection accuracy claims, real datasets.

## 13. Docker verification

- Stack: `terramap-db` healthy, `terramap-backend` healthy, `terramap-worker`
  running with Mission 022 image, `terramap-frontend` healthy (existing image).
- Migrations: `terramap-migrate` exited 0; head `0019`.
- Endpoints: backend health/ready/version 200; frontend `/` 200; frontend proxy
  `/api/v1/health` and `/api/v1/ready` 200 after restart.
- Runtime smoke: `backend/scripts/mission022_docker_smoke.py` run inside the
  backend container against a disposable database `terramap_m022_smoke` in the
  Docker Postgres container, with temporary storage. Output:
  `docs/quality/mission-022-docker.json`.
  - `alembic upgrade head` and `app.seed` completed.
  - Synthetic uint16 GeoTIFF ingested through `run_ingestion` with a `SYNTH-`
    licence: status passed, version `draft`, asset role `raw`, format GEOTIFF,
    qualification `technically_qualified`, SHA-256 present, storage under
    `bronze/`, no permissions granted.
  - Non-synthetic descriptor refused with `INGEST_SYNTHETIC_ONLY` (status
    `blocked`).
  - `summary_statistics` job succeeded in the worker; `reproject` job
    (EPSG:32646 → EPSG:4326) succeeded, wrote a derived GEOTIFF with SHA-256
    and registered a derived product row.
  - Assets by licence: only `SYNTH-M022-DOCKER`: 1; non-synthetic bronze
    assets empty; WorldCover/Copernicus assets 0.
- Limitation: the frontend Docker image was not rebuilt in this session because
  the `npm ci` build step stalled; the existing healthy image serves the
  unchanged frontend, and the host frontend build passed. No new raster
  dependency was added to images.

## 14. Test results

| Check | Result |
|---|---|
| Backend unit suite (`tests/unit`, host venv) | **351 passed, 13 skipped** (skips: 2 rasterio-optional tests, 11 OGC sample tests) |
| Backend integration suite (`tests/integration`, fresh disposable PostgreSQL/PostGIS, migration `0019` + seed) | **222 passed** |
| New Mission 022 unit tests | 28 tests in `test_mosaic.py` (10), `test_resample.py` (7), `test_cog.py` (7), `test_raster_statistics.py` (4); plus raster manifest validation in `test_asset_manifest.py` |
| New Mission 022 integration tests | 5: raster tile manifest consistency; mosaic job; mosaic source validation; reproject job; vertical target refusal |
| Frontend `npm run typecheck` | exit 0 |
| Frontend tests (`npm test -- --run`) | 29 passed in 3 files |
| Frontend `npm run build` | exit 0; existing chunk-size warning |
| Rust | Not changed; not run |
| Independent validation script | all checks passed (`docs/quality/mission-022-validation.json`) |
| Benchmark script | completed (`docs/quality/mission-022-bench.json`) |
| Docker smoke | passed (`docs/quality/mission-022-docker.json`) |

Fixing test ordering: the new processing integration tests remove stale queued
jobs left by an earlier test so the worker targets the new job. Earlier failures
in the full integration run were test-fixture ordering, not application faults.

## 15. Backup and restore

Not performed and not claimed. No database schema migration (head stays
`0019`), no table/column change, no storage namespace or storage backend
structure change was introduced. Manifest fields use the existing JSONB
column; new jobs/derived products/lineage use existing tables. Docker stack and
synthetic runtime were verified instead. A backup/restore comparison remains a
promotion check if a future mission changes schema or storage structure.

## 16. Files and migrations changed

- App code: `backend/app/modules/catalog/completeness.py`,
  `catalog/curation.py`, `catalog/version_schemas.py`,
  `ingestion/pixels.py`, `ingestion/raster_ops.py`,
  `processing/operations.py`, `processing/runner.py`, `processing/service.py`,
  `processing/writer.py`; new `processing/mosaic.py`, `processing/resample.py`,
  `processing/cog.py`.
- Tests: `tests/unit/test_asset_manifest.py`, `test_processing_operations.py`,
  new `test_mosaic.py`, `test_resample.py`, `test_cog.py`,
  `test_raster_statistics.py`; `tests/integration/test_multi_asset_version.py`,
  `test_processing_pipeline.py`.
- Verification scripts: `backend/scripts/mission022_validation.py`,
  `mission022_benchmark.py`, `mission022_docker_smoke.py`.
- Evidence JSON: `docs/quality/mission-022-validation.json`,
  `mission-022-bench.json`, `mission-022-docker.json`.
- Docs: `docs/quality/mission-022-report.md`,
  `mission-022-multitile-raster-architecture.md`,
  `mission-022-mosaicking-evaluation.md`,
  `mission-022-reprojection-resampling.md`,
  `mission-022-cog-overview-evaluation.md`,
  `mission-022-raster-delivery.md`; `docs/adr/ADR-022-raster-infrastructure.md`;
  updates to `docs/capability-matrix.md`, `docs/verification-tasks.md`,
  `docs/README.md`, `docs/raster-processing.md`,
  `docs/quality/mission-021-ingestion-readiness.md`.
- Migrations: none added; `0019` remains head. No new production dependency.
  No change to Rust code, frontend source, or real-data guards.

## 17. Commit hashes and CI results

- Baseline: `05f7a9bf7e08a6b82a4c12c9355ffb0f66b3ab31`; Mission 021 CI run
  `49981244039` confirmed successful.
- Implementation and evidence commit:
  `ce30f91c89fe0f3b11d7bd8cb9ef899f04066899`.
- Report/documentation commit: `8577410f6d64d7f30f13aa196cdbb6387d9a3664`.
- GitHub Actions CI run `50220978111` for `8577410f6d64d7f30f13aa196cdbb6387d9a3664`:
  status `completed`, conclusion `success` (checked 2026-12-18 via the GitHub
  API; job results are in `docs/quality/mission-022-ci.json`). A follow-up
  record commit adds `mission-022-ci.json`; the final commit hash and its CI
  result are in the final response.
- Local checks passed before commit: backend unit 351/13 skipped, integration
  222, frontend typecheck/tests(29)/build, independent validation, benchmark,
  Docker smoke.

## 18. Remaining blockers

- Real-data adoption remains blocked: `INGEST_SYNTHETIC_ONLY` active, no real
  licence approval or permission, no real bronze asset, V-01/V-02 open, no
  institution contact. Architecture readiness is not authorization.
- Vertical datum conversion remains blocked (V-02); reprojection is horizontal
  only. Compound/vertical CRS is refused.
- Raster delivery (XYZ/TMS tiles, window endpoints, raster MapLibre layer) is
  deferred; no raster endpoint exists.
- Frontend Docker image was not cleanly rebuilt in this session (`npm ci`
  stalled); existing image used. Full clean frontend rebuild should be checked
  before promotion.
- COG writer is in-memory and classic TIFF only; streaming COG/BigTIFF/masks
  are deferred.
- Cubic resampling and very-large-raster optimization are deferred; no
  persistent tile index; mosaic limited to aligned grids and 512 sources.
- Host unit run has expected optional skips (rasterio and OGC sample).

## 19. Recommended next mission

Mission 023 should target raster delivery only after governance prerequisites:
an authorized on-demand raster window/tile endpoint with default-deny
authorization, version-aware cache and NoData transparency, tested with
synthetic rasters and then a MapLibre raster layer. Before real data, resolve
human licence approval, V-02 vertical policy and a clean Docker promotion run
including the frontend image build. Do not ingest WorldCover or Copernicus DEM
until those approvals exist.

## A–I verdicts

| Item | Verdict | Detail |
|---|---|---|
| A — Multi-tile raster architecture | **Ready** | Manifest raster fields, completeness/consistency checks, `VERSION_RASTER_CONSISTENT`, synthetic fixtures and integration tests. Real multi-tile adoption remains blocked by governance; no tile-index table at very large scale. |
| B — Raster mosaicking | **Implemented and validated** | Windowed physical mosaic with explicit overlap policies and lineage; virtual planning abstraction; 0 mismatches vs independent reference. Limits: aligned grids, 512 sources, no streaming COG mosaic. |
| C — Reprojection and resampling | **Implemented with documented limitations** | Explicit horizontal PROJ transforms; nearest/mode/bilinear/average with categorical guards; nearest exact vs GDAL, bilinear analytic 1.5e-5; vertical blocked V-02; cubic deferred. |
| D — COG and overview support | **Validated** | `rio-cogeo` strict valid (0 errors/warnings) categorical and continuous; rasterio/tifffile round-trip; in-memory and classic TIFF limits documented. |
| E — Large-raster processing | **Validated within documented ceilings** | Synthetic 1–64 MB, 1–3 bands; exact stats ≤ 10.5 MB peak; windowed mosaic 5.25 MB vs full 114.89 MB; COG 2048² 357 ms; limitations recorded. |
| F — Raster delivery | **Deferred** | Options evaluated; no raster endpoint or MapLibre raster layer; `RASTER_SERVING_NOT_IMPLEMENTED` preserved. |
| G — Independent scientific validation | **Partially verified** | All implemented horizontal operations and COG/statistics checked with independent GDAL/rasterio/rio-cogeo/analytic references; vertical, cubic, repeated reprojection and real data not verified. |
| H — Docker and operational readiness | **Partially verified** | Backend/worker/migrate built, DB/health/ready/proxy and synthetic ingestion/processing/derived-product smoke verified in Docker; frontend image rebuild stalled at `npm ci` although existing image is healthy and host build passed. |
| I — Real-data readiness | **Architecture ready, awaiting approval** | Synthetic raster infrastructure and guards are ready for future qualified datasets; real ingestion is not authorized and remains blocked by licence/permission, V-01/V-02 and human approval. |
