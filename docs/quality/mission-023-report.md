# TERRAMAP — Mission 023 report: raster delivery, MapLibre integration and operational verification

- **Date:** 2026-12-18
- **Branch:** `main`
- **Starting baseline:** `f9c1e5c9d8f0c5714b594f85fd63a55dc9666261` (Mission 022 completion)
- **Scope:** Synthetic raster delivery only. No real dataset, licence approval, permission or vertical transform is authorised.

## 1. Executive summary

Mission 023 connects TERRAMAP's validated raster assets to the existing MapLibre
workspace through a secure on-demand XYZ PNG tile path. A request resolves to a
published layer, its exact immutable asset and owning dataset version; licence
and publication checks run before a bounded version-aware cache; rendering
configuration is stored as a versioned `Style` row; and output is EPSG:3857
display PNG with explicit horizontal reprojection and NoData transparency.

The implementation was checked with synthetic data only: 35 targeted backend
tests pass, 39 frontend tests pass, independent rasterio/GDAL/analytic
validation passes, the Mission 022 bilinear discrepancy is explained and
reproduced, benchmarks record operational ceilings, a fresh frontend Docker
image builds, the complete Compose smoke passes against a disposable database,
and a Playwright browser check against the Dockerized app passes with 0 axe
violations and 0 unexpected console errors. The synthetic demo shows four
published raster layers (categorical derived mask, continuous ramp, RGB
composite, projected EPSG:32634 categorical) in the MapLibre workspace.

Real-data ingestion and publication remain blocked by governance, licence and
V-02 gates; `INGEST_SYNTHETIC_ONLY` stays active. Synthetic results are not real
geographic validation.

## 2. Starting-state audit

- Branch `main`, commit `f9c1e5c9d8f0c5714b594f85fd63a55dc9666261`, remote
  `origin/main` at the same commit, working tree clean at start.
- Mission 022 commits confirmed in history: `ce30f91c89fe0f3b11d7bd8cb9ef899f04066899`,
  `8577410f6d64d7f30f13aa196cdbb6387d9a3664`, `f9c1e5c9d8f0c5714b594f85fd63a55dc9666261`;
  Mission 022 CI run `50221222454` verified earlier as successful.
- Database migration head: `0019` (no migration added by Mission 023).
- Existing pieces reused: raster profile/asset models, `processing.resample`
  explicit PROJ plans, publication/layer registry, licence permission resolution,
  layer tile routes, MapLibre `MapWorkspace`/`LayerPanel`, storage abstraction.
- Docker Desktop and Compose stack were running; frontend image existed but the
  Mission 022 clean rebuild had stalled at `npm ci`.

## 3. Architecture evaluation

Options evaluated in ADR-023: on-demand XYZ PNG tiles, TMS, WMTS, pre-generated
pyramids, COG range/window only and hybrid pre-generated + dynamic. Criteria:
MapLibre compatibility, complexity, memory/storage, cacheability, CRS/NoData
support, multi-band/categorical rendering, authorization/version isolation and
operational cost.

On-demand XYZ PNG tiles were chosen because they are native to MapLibre, reuse
the existing modular monolith and storage reader, keep memory bounded through
windowed reads/overviews, support all required rendering modes, and allow
per-request authorization and version-keyed caching. TMS adds no capability;
WMTS adds protocol surface; pre-generation multiplies storage per style version;
COG-only leaves rendering/georeferencing to the browser; hybrid is deferred.

## 4. Chosen delivery architecture

- `GET /api/v1/layers/{slug}/tiles/{z}/{x}/{y}.png` renders a 256×256 RGBA PNG in
  EPSG:3857 from the layer's bound immutable asset and exact version.
- `?v={render_key}` is version-aware; an outdated key returns `409
  RENDER_CONFIG_STALE`.
- Outside extent → `404`; invalid XYZ → `422 TILE_COORDINATES_INVALID`; z outside
  layer zoom range → `422 TILE_ZOOM_OUT_OF_RANGE`; over-budget source window →
  `422 RASTER_TILE_SOURCE_LIMIT`.
- Errors do not expose storage keys or internal paths.
- Rendering configuration is a versioned `Style` row
  (`style.maplibre_style["terramap_raster_render"]`); `layer.default_style_id`
  points at the current style; `PUT /api/v1/layers/{slug}/render` creates a new
  version (curator/admin only). No schema change.
- Cache key combines layer id, version id, asset SHA-256, style id/version,
  canonical config hash, tile size, target CRS and z/x/y; in-process LRU is
  bounded by `TERRAMAP_RASTER_TILE_CACHE_MB` (default 64 MB).
- Public cache responses exist only for anonymous `is_public` +
  `cache_policy=public_immutable` layers (`public, max-age=0, must-revalidate`,
  ETag/304). Private/internal responses use `private, no-store`, `Vary: Cookie`,
  no ETag. DB constraint `layer_public_cache_valid` enforces the combination.

## 5. Backend implementation

- New module `backend/app/modules/rendering/`: `config.py` (render model,
  validation, legend, payload), `png.py` (own RGBA PNG encoder/decoder,
  no Pillow runtime), `render.py` (grayscale/ramp/categorical/RGB, NoData),
  `binding.py` (layer→version→immutable asset binding, render key), `tiles.py`
  (XYZ validation, windowed source read, overview selection, memory budget,
  reprojection, bounded LRU, header/cache policy).
- `backend/app/modules/mapping/service.py`, `schemas.py` and
  `backend/app/api/v1/layers.py` add raster layer description, tile delivery and
  render update endpoints, enforcing permissions before tile/cache work.
- `backend/app/modules/processing/resample.py` gains `return_mask` for NoData
  propagation; reprojection remains explicit and horizontal only (V-02).
- `backend/app/core/config.py` adds raster tile size, cache MB and memory-budget
  settings.
- `backend/app/api/v1/auth.py` commits the login session before returning the
  response so immediate authenticated browser reads do not race the session
  commit (found by browser validation; restarting as viewer showed an empty
  layer list before this fix).
- No production GDAL/rasterio/Pillow dependency was added; NumPy remains the
  runtime path.

## 6. Rendering configuration

- Modes: `grayscale`, `ramp` (`greys`, `terrain`, `blue_green`, `magma`),
  `categorical` (explicit category→colour; unmapped valid values transparent;
  nearest only) and `rgb` (3 bands; uint8 defaults 0..255, other dtypes require
  explicit display range).
- Grayscale/ramp require explicit display bounds; RGB band count is checked
  against the raster profile; categorical ignores display range validation after
  band checks (regression test added).
- Configuration updates create new style versions and keys; source data are
  never modified. UI controls expose only modes/ramps/resampling advertised by
  the API.
- Browser and Docker smoke verified update v1→v2, changed render key, fresh
  tiles under the new key, old key 409 and unchanged source profile.

## 7. MapLibre integration

- `MapWorkspace`/`LayerPanel` load raster layers from the ordinary `/layers`
  registry as MapLibre `raster` sources (256 px tiles, versioned URL, explicit
  resampling; categorical forced nearest).
- Verified in the Dockerized app via `frontend/scripts/check-raster.mjs`:
  four synthetic raster layers listed and renderable, MapLibre canvas, tile
  delivery for every layer through the proxied API, opacity change, visibility
  toggle, reorder, remove/restore, metadata with distinct observation and
  publication dates, CRS/resolution/bands/dtype/NoData/provenance/SHA-256,
  render update and new-key reload, read-only viewer (no apply button), 0 axe
  violations, 0 external requests, 0 unexpected console errors (only expected
  anonymous `/auth/me` 401 probe and tile-boundary 404s).
- Screenshots: `docs/quality/mission-023-browser-map.png`,
  `mission-023-browser-metadata.png`, `mission-023-browser-render-controls.png`,
  `mission-023-browser-after-update.png`, `mission-023-browser-viewer.png`.
- Metadata deliberately separates observation date (synthetic 2026-01-01 to
  2026-12-01) from publication date (2026-12-18). Raster layers are drawn in the
  same workspace as the synthetic vector layers; no separate raster viewer.

## 8. CRS and scientific correctness

- Source CRS is established from the stored raster profile/asset metadata; a
  missing CRS is refused. Delivery target EPSG:3857 is display only, never a
  measurement CRS. No silent EPSG:4326 assumption.
- Horizontal transform uses explicit PROJ plans via `processing.resample`;
  vertical, compound, missing-grid and ballpark transforms are refused (V-02).
- Pixel-centre semantics, tile alignment, categorical nearest-only behaviour and
  NoData alpha 0 are validated independently against rasterio/GDAL/analytic
  references. Projected EPSG:32634 category output matches the analytic pyproj
  nearest grid exactly (0 mismatches over 65 536 pixels after rasterio
  `tolerance=0.0` avoids boundary ties; 0 alpha/colour mismatches vs GDAL).
- Bilinear convention: TERRAMAP uses a fixed 2×2 point bilinear kernel with
  NoData renormalisation; GDAL's default downsample warp widens the kernel.
  TERRAMAP matches the analytic plane to ≤1.53e-5 (interior) / 4.67e-6 (edge);
  GDAL with `XSCALE=1, YSCALE=1, tolerance=0` matches TERRAMAP exactly (0.0).
- No vertical datum or geoid grid is invented or claimed.

## 9. Authorization and cache behavior

- Effective visibility, version ownership, asset binding, publication state and
  licence action are resolved before cache lookup. Missing/forbidden/private
  responses are 404 without existence leaks; storage keys are not exposed.
- Docker smoke (`docs/quality/mission-023-docker-smoke.json`): anonymous private
  tile 404; curator sees 4 layers; viewer registry 200 and tile 200 with
  `private, no-store`, no ETag, `Vary: Cookie, Origin`; warm second request cache
  hit; analyst/viewer render PUT 403; curator update 200; old URL 409
  `RENDER_CONFIG_STALE` even with warm cache; fresh URL 200 and changed bytes;
  revoke internal_view then warm-cache request 404 NOT_FOUND; unpublish then 404;
  restore 200.
- Browser check confirms private headers on every successful tile, no ETag, and
  render update reload with a changed key.

## 10. Performance benchmarks

Host measurements (`docs/quality/mission-023-bench.json`, Python 3.14.5,
NumPy 2.5.5, single host; synthetic fixtures 262 KB–50 MB):

| Case | Cold render (ms) | Warm wall (ms) | Warm requests/s (microbench) | Peak Python memory (MB) | Source bytes read |
|---|---:|---:|---:|---:|---:|
| u8 512² 30m ramp | 37.46 | 0.200 | 21 891 | 11.48 | 524 632 |
| u16 2048² 30m grayscale | 17.15 | 0.186 | 27 116 | 6.37 | 2 097 594 |
| f32 2048² 30m bilinear | 48.41 | 0.194 | 26 711 | 16.25 | 16 777 658 |
| rgb 4096² 10m composite | 43.17 | 0.183 | 27 082 | 12.23 | 12 583 492 |
| cat 1024² 30m nearest | 18.25 | 0.240 | 19 731 | 5.82 | 786 802 |

- Warm cache repeats: 400 iterations per case; LRU bounded at 8 MB in the
  benchmark; hit rate 0.9975 over the measured single-tile case, 0 evictions.
- Concurrency: 9 different tiles with 4 workers → 9/9 success, 88.6 ms wall,
  101.6 tiles/s cold; warm 9/9 hits, 6 577 tiles/s. Figures are host benchmark
  units, not a service-level guarantee.
- Overview selection: 4 MB budget on a float32 2048² fixture selected source
  level 1 (11 overviews), read 9 853 092 bytes, 77 ms, succeeded; plain TIFF over
  budget was refused `422 RASTER_TILE_SOURCE_LIMIT` with no storage-key leak.
- Render/encode microbench (65 536 pixels): categorical mean 5.38 ms, grayscale
  9.68 ms, ramp bilinear 11.70 ms, RGB 8.91 ms.
- Request limits: zoom 23, x/y out of range and negative coordinates refused
  `422 TILE_COORDINATES_INVALID`; tiles outside extent return no tile.
- Operational ceiling note: synchronous single-process rendering; no claim of
  unlimited large-raster support; no distributed cache introduced.

## 11. Bilinear discrepancy investigation

Reproducible synthetic investigation (`backend/scripts/mission023_bilinear_investigation.py`,
`docs/quality/mission-023-bilinear-investigation.json`): EPSG:32646 source
48×64 at 30 m, analytic plane `250 + 0.75·col + 1.5·row`, reprojected to
EPSG:4326 at 0.0004° (target latitude pixel coarser than source at ~60°N).
Destination transforms/grids are identical between TERRAMAP and GDAL; masks
agree (0 disagreements).

Findings:
- Interior pixels (1 470): TERRAMAP vs analytic plane max 1.525e-5, mean
  7.62e-6; GDAL default vs analytic max 0.3610, mean 0.0303; GDAL tolerance=0
  alone still max 0.3610, mean 0.0303.
- GDAL point kernel with `XSCALE=1, YSCALE=1, tolerance=0`: vs TERRAMAP max 0.0,
  mean 0.0 on interior and on NoData-adjacent edge pixels.
- Two edge/NoData-adjacent pixels: TERRAMAP renormalises over valid neighbours
  and matches the analytic renormalised value (max 4.67e-6); GDAL default differs
  by up to 0.174.
- Conclusion: this is a resampling-kernel convention (GDAL widens the bilinear
  kernel when downsampling to antialias), not a TERRAMAP defect. No product code
  change was made; documentation now states fixed 2×2 point bilinear and the
  GDAL comparison method. No test tolerance was loosened to hide the difference.

## 12. Independent validation

`backend/scripts/mission023_validation.py` with test-only rasterio 1.5.2 /
GDAL 3.12.2, NumPy 2.5.5, Pillow 13.0.0, pyproj (`docs/quality/mission-023-validation.json`,
`passed: true`):
- categorical EPSG:4326 edge and NoData-hole tiles: alpha and colour mismatches 0
  vs GDAL nearest warp; 28 672 opaque edge pixels, 49 476 opaque hole-tile
  pixels, 16 060 NoData pixels transparent.
- categorical EPSG:32634 projected tile: alpha/colour mismatches 0 vs both
  analytic pyproj nearest reference and GDAL; corner transform error 0.0.
- continuous ramp bilinear against analytic plane: 65 536 interior pixels, max
  absolute value difference 1.076e-5; 2 pixels differ by one 8-bit channel unit
  at half-integer rounding; PNG RGBA 256×256.
- RGB 4326: band order and alpha match independent per-band GDAL nearest warp
  and RGBA composition; 0 alpha/colour mismatches.
- Production note recorded: rasterio/GDAL/Pillow/pyproj are reference tools only;
  production does not import them.

## 13. Automated test results

- Backend targeted run (portable PostgreSQL 16.10 / PostGIS, database
  `terramap_m023`): `pytest tests/integration/test_raster_delivery.py
  tests/unit/test_rendering.py tests/unit/test_resample.py` → **35 passed**, 1
  third-party deprecation warning, 6.66 s. Tests cover coordinate validation,
  CRS/refusal, render config validation (including categorical regression),
  NoData, colour mapping, resampling restrictions, cache keys, version
  resolution, authorization, request limits, storage failure, concurrency,
  render updates and stale cache refusal.
- Frontend: `npm run typecheck` exit 0; `npm test` → **39 passed** across 3
  test files (includes raster layer lifecycle, metadata, controls, viewer
  read-only, error/loading, cleanup, categorical validation regression).
- Docker frontend production build passed inside the fresh image.
- Full backend integration suite (after the legacy unbound raster contract fix):
  `pytest -q tests/integration` → **236 passed**, 25 warnings, 19.03 s against
  the portable PostgreSQL database. CI (run `50243415565`) passed backend,
  frontend, migrations, rust and writer-interop jobs (§17). No test was skipped,
  weakened or hidden.

## 14. Docker frontend build and smoke results

- Root cause of the Mission 022 frontend build stall: no `frontend/.dockerignore`,
  so the build context uploaded host `node_modules`/`dist` and `npm ci` inside
  the image stalled. Fix: add `.dockerignore`, set
  `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`, disable npm audit/fund and use a
  BuildKit npm cache mount.
- Fresh `docker compose build frontend` exit 0; image
  `terramap-frontend:latest` id `sha256:294ea4f5...` created
  2026-12-18T06:20:12Z. After the final backend fix, `docker compose build
  backend worker migrate` rebuilt final images: backend `sha256:397701bb...`,
  worker `sha256:8b3d991f...`, migrate `sha256:00b6b466...` created
  2026-12-18T06:55:19Z (migration head remains `0019`). Docker smoke was re-run
  on those final images and passed (`passed: true`). Details in
  `docs/quality/mission-023-docker-build.json`.
- Compose services healthy/running: db healthy, backend healthy, worker up,
  frontend healthy; frontend root 200; proxy `/api/v1/health` 200 and
  `/api/v1/ready` 200; migration head `0019 (head)`.
- Disposable-DB Docker smoke (inside backend container,
  `docs/quality/mission-023-docker-smoke.json`, `passed: true`): migrations and
  seed on `terramap_m023_smoke`; synthetic demo lifecycle (4 layers, derived
  `range_mask` adopted/validated/published); manifest mismatch → matching
  validation with `VERSION_ASSET_*` findings; all four tiles HTTP 200 PNG RGBA
  decoded with opaque pixels; private cache headers; permission checks
  (anonymous 404, viewer 200, analyst/viewer PUT 403, curator 200);
  render update v1→v2 with stale old URL 409; revoke/unpublish 404 even after
  warm cache, restore 200; `INGEST_SYNTHETIC_ONLY` refusal; 6 assets all under
  `SYNTH-M023-DEMO`, 0 non-synthetic bronze assets, 0 WorldCover/Copernicus
  assets.
- Main Compose DB seeded with the synthetic demo (`mission-023-demo-docker.json`)
  and reset after the browser check so the default state is config v1.

## 15. Security and data-governance verification

- `INGEST_SYNTHETIC_ONLY` remains active and tested; a non-synthetic descriptor
  is blocked with `INGEST_SYNTHETIC_ONLY`.
- No WorldCover/Copernicus DEM or other real data downloaded, ingested or
  approved; no real bronze assets, approvals or permissions; no secrets printed
  or committed.
- Synthetic-only demo layers visibly carry synthetic warnings and synthetic
  titles; licence is `SYNTH-M023-DEMO` (internal view/analysis only; public view,
  download and redistribution denied).
- Khulna boundary remains unqualified; 9+1 vs 9+5 mismatch untouched; no CRS or
  vertical datum invented; V-02 preserved.
- Architecture boundaries preserved: modular monolith, no Kubernetes, no
  microservices, no S3/MinIO, no mandatory GDAL/rasterio production dependency,
  no history rewrite/force-push, no destructive database operation on
  non-disposable data (smoke used a disposable database; demo reset touches only
  synthetic demo rows).

## 16. Documentation and ADR changes

- Added `docs/adr/ADR-023-raster-delivery.md` (evaluated approaches, chosen
  architecture, rendering model, CRS, cache, auth, ceilings, deferred and
  revisit triggers).
- Added this `docs/quality/mission-023-report.md`, data-readiness record
  `docs/quality/mission-023-data-readiness.md`, Docker build record
  `docs/quality/mission-023-docker-build.json`, and quality evidence JSONs /
  screenshots for demo, validation, bilinear, benchmark, Docker smoke and browser.
- Updated `docs/README.md` (docs/ADR index), `docs/capability-matrix.md`,
  `docs/verification-tasks.md` (V-273 onward; Mission 022 keeps V-261..V-272),
  `docs/raster-processing.md`, `docs/api-contracts.md` and `docs/operations.md`.
- Earlier records were kept; no history was rewritten.

## 17. Commit hashes and CI run IDs

- Baseline: `f9c1e5c9d8f0c5714b594f85fd63a55dc9666261`.
- Implementation commit: `1d227bdf289a9e70a762980a966e90d6e4b331ca`
  ("Mission 023: add secure raster tile delivery and MapLibre raster integration").
- Tests, scripts and verification-evidence commit:
  `53d8504487aab79336f586ec5c8836a5a5f8c715`
  ("Mission 023: add raster validation, benchmarks and Docker/browser evidence").
- Documentation commit: `6929e93cbbf827e501603e933549a735d0a6cd06`
  ("Mission 023: add raster delivery ADR, report and verification records").
  Its first CI run `50242638895` failed in the migrations job on the legacy
  `test-map-raster` source contract; the fix below restored the unbound-raster
  `cog`/`RASTER_SERVING_NOT_IMPLEMENTED` contract.
- Fix commit: `115632fb64924c71beb8f026f476086984751772`
  ("Mission 023: preserve legacy unbound raster source contract").
- GitHub Actions CI run `50243415565` for `115632fb64924c71beb8f026f476086984751772`:
  status `completed`, conclusion `success`; jobs `backend`, `frontend`,
  `migrations`, `rust`, `writer-interop` all `success` (checked 2026-12-18 via
  the GitHub API; recorded in `docs/quality/mission-023-ci.json`;
  https://github.com/razibulbari/TERRAMAP/actions/runs/50243415565).
- A documentation follow-up commit records the final CI evidence and this
  section; its hash and CI result are in the final response.
- Local checks: targeted backend 35 passed; full backend integration 236 passed;
  frontend 39 passed + typecheck; fresh Docker frontend build; final backend/
  worker/migrate rebuild; Docker smoke passed; browser check passed; independent
  validation and benchmarks passed.

## 18. Acceptance matrix (A–Q)

| ID | Criterion | Verdict | Evidence and limits |
|---|---|---|---|
| A | Raster delivery architecture evaluated and documented | **PASS** | ADR-023 evaluates XYZ, TMS, WMTS, pre-generated, COG-only and hybrid; chosen architecture and rejections recorded |
| B | Authorized raster delivery backend implemented | **PASS** | Rendering module, layer resolution, tile endpoint, render update endpoint; 35 targeted backend tests pass; smoke and browser pass |
| C | CRS and geospatial correctness verified | **PASS** (horizontal only) | Explicit PROJ plan; projected EPSG:32634 categorical 0 mismatches vs analytic/GDAL; V-02 vertical/compound refused. Vertical remains blocked by policy, not implemented |
| D | NoData and coverage behavior verified | **PASS** | Independent validation: edge/hole alpha and colour 0 mismatches, 16 060 NoData pixels transparent; tile boundary 404s expected |
| E | Rendering configuration implemented | **PASS** | Versioned `Style` row, grayscale/ramp/categorical/RGB, server validation, categorical regression test; update/reload/stale key verified |
| F | MapLibre raster layer integration completed | **PASS** | MapLibre raster source/layer, layer controls, metadata, rendering controls; 39 frontend tests and Docker browser check with screenshots |
| G | Version-aware cache and invalidation verified | **PASS** | Render key includes layer/version/asset/style/config/tile/CRS; update changes key, old URL 409; revoke/unpublish return 404 after warm hit; private `no-store` verified |
| H | Effective authorization verified across delivery paths | **PASS** | Per-request checks before cache; anonymous private 404, viewer allowed, analyst/viewer render PUT 403, curator update 200; browser viewer read-only |
| I | Performance and concurrency benchmarks completed | **PASS** (synthetic ceilings) | Five cases, overview/refusal, concurrency 9/4 workers, microbench; measured host ceilings documented; no real-data or unlimited-raster claim |
| J | Bilinear reprojection discrepancy investigated | **PASS** | Reproducible investigation: GDAL downsample kernel widening; fixed 2×2 kernel matches GDAL with XSCALE=YSCALE=1/tolerance=0 exactly; TERRAMAP matches analytic plane ≤1.53e-5; no code change or tolerance loosening |
| K | Independent validation completed | **PASS** | rasterio 1.5.2/GDAL 3.12.2/analytic references; categorical 4326/32634, ramp bilinear, RGB all passed; tools test-only |
| L | Fresh frontend Docker image built successfully | **PASS** | `.dockerignore`/Dockerfile fix; fresh build exit 0; image id 294ea4f5...; documented in docker-build.json |
| M | Complete Docker smoke passed | **PASS** (synthetic) | Disposable DB smoke passed: lifecycle, manifest validation, tiles, permissions, cache invalidation, synthetic guard, 0 real assets; browser check passed on Compose stack |
| N | Automated tests and CI passed | **PASS** | Local targeted backend 35, full integration 236, frontend 39 + typecheck, fresh image build, Docker smoke and browser passed; GitHub Actions CI run `50243415565` on `115632fb...` completed `success` with all 5 jobs passing (`mission-023-ci.json`) |
| O | Documentation and verification records updated | **PASS** | ADR-023, 20-section report, data readiness, capability matrix, verification register, docs/API/deployment/raster docs, evidence JSONs |
| P | Synthetic-only restriction preserved | **PASS** | `INGEST_SYNTHETIC_ONLY` blocked non-synthetic descriptor; all demo assets `SYNTH-`; 0 real licences/assets |
| Q | No unauthorized real data introduced | **PASS** | No WorldCover/Copernicus/real download or bronze asset; smoke checks 0 non-synthetic bronze, 0 WorldCover/Copernicus; Khulna boundary untouched/unqualified |

Status distinctions: **implemented** (backend/frontend/code), **tested**
(35 backend + 39 frontend + CI), **independently validated** (rasterio/GDAL/
analytic + bilinear investigation), **operationally verified** (fresh Docker
build, Compose smoke, browser check), **deferred** (pre-generated/WMTS/PMTiles/
CDN/distributed cache/streaming COG), **blocked** (real data, real approval,
V-02 vertical transforms, Khulna boundary).

## 19. Known limitations

- Real-data adoption remains blocked: `INGEST_SYNTHETIC_ONLY`, no real licence
  approval/permissions, V-01/V-02 open, no institution contact.
- Vertical/compound CRS conversion remains refused (V-02); delivery is horizontal.
- Single-process, single-node LRU cache; no distributed cache; no pre-generated
  tiles/CDN/PMTiles raster/WMTS.
- Synchronous on-demand rendering; large source windows depend on overviews and
  the configured memory budget, and are refused when over budget. Benchmarks are
  synthetic host measurements only.
- Classic TIFF reader limits from Mission 011/022 remain (no BigTIFF, exotic
  compression, or streaming COG; masks/extra options deferred).
- Backend, worker, migrate and frontend images were rebuilt fresh before the
  final smoke; migration head remains `0019`. Docker smoke uses a disposable
  database; the main Compose database is the synthetic demo only.
- Full backend integration suite (236 passed) and targeted unit tests (35 passed)
  were run locally; CI covers the project test matrix. The documentation
  follow-up commit's CI is recorded in the final response.
- The browser check records expected generic 404 console messages for raster/
  vector tiles outside layer coverage and the initial anonymous `/auth/me` 401
  probe; these are expected API boundary/auth behaviour, not failures.
- Synthetic demo output must never be presented as real geography or real
  scientific observations.

## 20. Recommended Mission 024

1. Keep synthetic-only controls until human governance closes licence approvals,
   V-01/V-02, and Khulna boundary qualification.
2. If approved, qualify one real raster dataset end-to-end with its real licence,
   then repeat memory/overview benchmarks against real tile windows and document
   source-specific ceilings.
3. Evaluate streaming COG and larger-raster windows only if measurements show
   the current budget refuses realistic approved tiles.
4. Add multi-worker/distributed cache evaluation only if measured throughput or
   cache-miss latency requires it; keep Redis out until then.
5. Consider vertical/compound policy work as a separate controlled decision with
   verified PROJ grids; do not enable vertical transforms by code change alone.
6. Keep CI, Docker clean builds (including worker/migrate rebuilds) and browser
   checks in the routine promotion gate; retain `frontend/.dockerignore` and the
   Playwright skip-browser-download build setting.
