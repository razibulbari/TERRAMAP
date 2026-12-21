# TERRAMAP — Capability matrix

Statuses reflect recorded evidence, not implementation intent. See
`docs/verification-tasks.md` for the full register (V-01 …).

## Implemented and verified

| Capability | Evidence |
|---|---|
| Authentication, sessions and CSRF | Mission 005; `tests/integration/test_auth_*` |
| Catalogue and region browsing with licence gate | Mission 005/006; `test_api_catalog` |
| Raster processing pipeline, derived products and adoption | Mission 013/014; `test_processing_pipeline`, `test_version_adoption` |
| Vector processing on PostGIS (staging, validation, repair, queries, joins, jobs, provenance) | Mission 015/016; `test_vector_processing`, `test_vector_tiles` |
| On-demand MVT vector tiles with authorization, buffer clipping and cache policy | Mission 016/018; `test_vector_tiles` (17 tests), `test_geospatial_correctness_postgis` |
| Synthetic Aster Vale demonstration map (12 layers, 5 jobs) | Mission 015/016; `frontend/scripts/check-demo.mjs` (0 axe violations) |
| Concurrency 1/2/4/8 users with zero errors | Mission 017; `docs/quality/mission-017-concurrency.json` |
| Backup and restore in a disposable environment | Mission 017; `docs/quality/` fingerprints (12 layers, 13 objects, 48 tiles identical). Mission 018 Docker run: 737 389-byte dump, equal fingerprints, 13 storage objects |
| Geospatial correctness baseline (analytic vector algebra, CRS/units, raster pixel and NoData/NaN parity, tolerances) | Mission 018; 16 unit + 22 integration tests, `docs/quality/mission-018-report.md`, `mission-018-bench.json` / `.md`, `mission-018-fixtures.json`, `mission-018-demo.json` |
| Source qualification gate model and evidence manifest (technical vs legal separation, default deny, duplicate-ingestion rules) | Mission 019/020; 30 tests in `test_source_qualification.py` plus 3 in `test_file_inspection.py`; reproducible real-file inspection for 5 candidates; 34 sources assessed, 2 technically qualified (ENV-02 narrow geographic context; TER-01 horizontal only), 16 licence-reviewed, 1 metadata-reviewed, 12 quarantined, 3 rejected; `docs/quality/mission-020-*.md/json`; **no source approved and no real dataset ingested** |
| Multi-asset version manifest, completeness and separated lifecycle | Mission 021; migration `0019`; `test_asset_manifest.py` (5 unit) and `test_multi_asset_version.py` (6 integration); `docs/quality/mission-021-multi-asset-architecture.md`; **no real multi-asset dataset adopted** |
| Curator approval evidence references and explicit `decision_state` | Mission 021; licence/permission/version-permission APIs, curation UI and audit; `docs/quality/mission-021-approval-workflow.md`; **no real approval granted** |
| Version-level visibility, layer asset ownership binding, must-revalidate public tile cache and effective-permission coherence | Mission 021; integration tests in `test_multi_asset_version.py` and updated `test_vector_tiles.py`; `docs/quality/mission-021-permission-enforcement.md` |
| Synthetic-only curator HTTP ingestion (raw body, `SYNTH-` prefix, size limit, rollback, audit) | Mission 021; `test_multi_asset_version.py`; `docs/quality/mission-021-ingestion-readiness.md`; **no real data accepted** |
| Multi-tile raster manifest consistency, windowed mosaic, horizontal reprojection/resampling, exact windowed statistics, and COG writer with internal overviews | Mission 022; `test_mosaic.py` (10), `test_resample.py` (7), `test_cog.py` (7, one rasterio skip on host), `test_raster_statistics.py` (4), `test_asset_manifest.py` (6), raster manifest/mosaic/reproject integration tests; independent validation `docs/quality/mission-022-validation.json` (rasterio 1.5.2 / GDAL 3.12.2, rio-cogeo strict); benchmark `mission-022-bench.json`; Docker smoke `mission-022-docker.json`; **synthetic fixtures only** |
| Secure on-demand raster delivery to MapLibre, versioned rendering config, MapLibre raster layer controls and metadata | Mission 023; `backend/app/modules/rendering/`, `GET /layers/{slug}/tiles/{z}/{x}/{y}.png`, `PUT /layers/{slug}/render`; 35 targeted backend tests (unit + integration) and 39 frontend tests pass; independent validation `mission-023-validation.json` (rasterio/GDAL/analytic, categorical 4326/32634, ramp bilinear, RGB); benchmarks `mission-023-bench.json`; disposable-DB smoke `mission-023-docker-smoke.json`; Docker browser check `mission-023-browser.json` (0 axe violations, 0 unexpected console errors); fresh frontend image build `mission-023-docker-build.json`; **synthetic only** |
| Temporal GIS discovery, reproducible change/statistics/trend jobs, shared MapLibre comparison UI and Khulna OSM pilot qualification package | Mission 024; migration `0020`; `/api/v1/temporal` dataset/observation/job/pilot admission endpoints; NumPy strip analysis (continuous modes, transition matrix/area reconciliation, OLS trend); synthetic validation `mission-024-validation.json` (rasterio/GDAL/pyproj independent checks), benchmark `mission-024-bench.json`; demo host/Docker, disposable smoke `mission-024-docker-smoke.json`, Docker browser check `mission-024-browser.json` (axe 0, 0 unexpected console errors); migration `0020` upgrade→0019→0020 verified; **synthetic/demo and prepared pilot package only; no real ingestion or approval** |
| Controlled real-data pilot workflow: structured licence evidence, candidate qualification/readiness, exact-binding admission/ingestion, publication gate, curator map-layer creation and offline acquisition manifest | Mission 025; migration `0021`; evidence/candidate/readiness/request-admission/decision APIs, `/curation/datasets/{slug}/versions/{label}/layers`, admission-aware ingestion provenance; curation UI registration/evidence/readiness/layer controls; `test_mission025_pilot.py` (2 integration) and `test_acquisition_manifest.py` (8 unit); synthetic validation `mission-025-vector-analysis.json` (21/21 pyproj/Shapely/PostGIS comparisons), benchmark `mission-025-bench.json`; Khulna package 21/21 technical checks; acquisition manifest valid, all gates denied; migration `0021` down/up verified; **synthetic workflow tests only; real Khulna still unregistered/unapproved/un-ingested; boundary blocked; no validation claim** |

## Implemented but partially verified

| Capability | Gap |
|---|---|
| Temporal analysis performance, median budget and real-world validation | Synthetic host benchmarks only (windowed 512²–4096², median 1M-sample budget, `TEMPORAL_RESULT_LIMIT` on impossible row); identical grids only, no auto-alignment/reprojection/vertical support; no real time series; Khulna OSM snapshot is single-epoch and unapproved (V-292, V-301) |
| Real-data pilot workflow and district-scale readiness | Workflow is tested end-to-end only with a synthetic non-`SYNTH-` fixture licence; real Khulna candidate awaits human ODbL review/permissions/admission; acquisition gates deny all downloads; boundary `9+1` vs `9+5` unresolved; vector analysis synthetic only; ingestion dry-run benchmark host-only; no Docker/browser re-check in Mission 025 because Docker daemon was unavailable (V-302–V-315) |
| Raster tile performance and source-window ceilings | Synthetic host benchmarks only (cold tile 17–49 ms, warm sub-ms, 4-worker 9-tile concurrency); synchronous in-process rendering, bounded LRU cache, over-budget windows refused by `RASTER_TILE_SOURCE_LIMIT`; no real-data or unlimited-raster claim (V-278) |
| Raster public caching and external cache tier | Public response path exists only for anonymous `is_public` + `public_immutable` layers with ETag/304; no real public layer exists; in-process cache only, no Redis/distributed cache (V-276) |
| Attribute filters at 500 000 features | 733 ms p95, scan over JSONB (V-203) |
| Staging memory and time at 500 000 features | 753 MB peak, 280.7 s (V-203) |
| Rust accelerator | Optional, off by default; not installed in the runtime Docker image; local `cargo 1.100.1` / `rustc 1.100.1` now present and Rust tests/clippy passed in Mission 019 (V-234, V-248) |
| Accessibility (automated) | axe 0 violations on the demo workspace; no human screen-reader audit (V-32) |
| CI execution | Workflow runs on GitHub Actions (Mission 017 run 49257912138 passed; Mission 019 run 49617038715 passed; Mission 020 run 49852476872 passed; Mission 024 run 50649458586 passed all five jobs on `0d8dc7dd`; Mission 025 run 50661873097 passed all five jobs on `54fb297`); Mission 020 result recorded in `docs/quality/mission-020-report.md` §18, Mission 024 in `docs/quality/mission-024-ci.json`, Mission 025 in `docs/quality/mission-025-ci.json` |
| Geodesic buffer accuracy | Polygonal approximation with configured segment count; vertex error 0.098 % at 100 m with 64 segments; demo uses 16 segments |
| Raster georeferencing | Affine GeoTIFF tags only; ModelTransformation and BigTIFF unsupported; six raster operations (`summary_statistics`, `masked_statistics`, `range_mask`, `window_extract`, `mosaic`, `reproject`); cubic resampling and streaming COG generation deferred (Mission 022) |
| 500 000-feature profile | Mission 019 re-run passed ceilings: staging 242.3 s / 753 MB peak, bbox p95 101 ms, attribute p95 55 ms, join p95 82 ms, tile p95 1 034 ms; 0 failures. Staging time/memory and tile latency remain limits (Mission 016 reference; V-203/V-234/V-251) |
| Mission 021 Docker build/health/backup-restore verification | Mission 022 re-ran the stack: backend/worker/migrate images built, migrations at `0019`, backend/worker/frontend/db healthy, proxy `/api/v1/health` and `/ready` 200 after frontend restart, synthetic ingestion/guard/processing smoke passed. Docker frontend image rebuild stalled at `npm ci`; existing healthy frontend image was kept. No backup/restore was needed because no schema or storage structure changed (V-260 closed for stack check; full clean frontend rebuild remains a note) |

## Mission 026 real-world acquisition and licensed exports

| Capability | State | Note |
|---|---|---|
| Free-source candidate acquisition (OSM, geoBoundaries, Natural Earth) with raw bytes outside Git, SHA-256, bbox, extraction parameters and prepared candidate payloads | Implemented (downloaded/prepared only) | `mission026_acquire.py`: 7 acquired, 0 failed; `docs/quality/mission-026-acquisition-record.json`; no candidate registered, approved, ingested, published or exportable |
| Metadata-derived structured attribution across catalogue, layers, feature inspection, download headers and map export | Implemented and synthetic-tested | `catalog/attribution.py`; OSM/ODbL contributor text, licence/source/snapshot fields, multi-source list, synthetic notice; missing metadata stays null |
| Licence-gated asset download (`original`, GeoJSON, CSV) with checksum/limits/provenance headers | Implemented and synthetic-tested | `GET /assets/{id}/download`; effective `public_download` only, override can narrow; generated GeoTIFF refused, original GeoTIFF bytes allowed when licensed; synchronous export limits 100 MB / 50,000 features |
| Print-ready SVG map export of permitted vector layers | Implemented and synthetic-tested | `POST /map-exports/`; published EPSG:4326 vector layers only, no basemap; refuses whole export if any layer lacks `public_download`; raster map export not implemented |
| Catalogue download availability and attribution display | Implemented; frontend tests pass; Docker/browser result in Mission 026 report | "Open access" access label, separate Download column/status/reason, licence/source links, attribution text, asset links only when downloadable |
| Real Khulna ingestion, publication, map visualization and analysis | Blocked | No human licence/permission approval; ODbL-1.0/CC-BY-3.0-IGO/Natural Earth `unreviewed`; boundary discrepancy unresolved; V-02 vertical limitation open |

## Experimental

| Capability | Note |
|---|---|
| Writer interoperability (GDAL/Rasterio read-back) | Evaluation only; GDAL and Rasterio are not adopted (ADR-011) |
| COG read access | Partial; range and windowed reading open (V-77) |
| COG writer and overviews | Mission 022 reference writer; `rio-cogeo` strict validation passed for synthetic categorical and continuous outputs; in-memory input, classic TIFF only, streaming deferred (see ADR-022) |

## Deferred

| Capability | Decision |
|---|---|
| PMTiles archive delivery | ADR-018; no eligible public layer, no verified byte-range backend (V-204) |
| S3 and MinIO storage adapters | V-09 open |
| STAC generation | V-12, V-13 open |
| Rasterio/GDAL adoption | Adoption triggers named in ADR-011; Mission 022 keeps them test-only reference tools (ADR-022) |
| Pre-generated raster tile pyramids, TMS, WMTS and hybrid delivery | On-demand XYZ chosen in ADR-023; pre-generation/WMTS/hybrid deferred until measured need |
| PMTiles raster delivery | Vector PMTiles deferred (ADR-018); raster PMTiles not implemented |
| Distributed raster tile cache, CDN and streaming COG | In-process bounded LRU only; no measured need for Redis; streaming COG/BigTIFF remain deferred |
| Vertical or compound CRS raster delivery | V-02: no verified vertical grids; transforms refused (horizontal only) |
| Temporal alignment/reprojection inside change analysis, real-data temporal validation and larger median budgets | Deferred by ADR-024; identical-grid precondition and explicit `median_available: false` preserved (V-301) |

## Unsupported

| Capability | Reason |
|---|---|
| Real Khulna OSM pilot ingestion/publication | Blocked by governance: no explicit curator approval, ODbL-1.0 unreviewed/all permissions false, `INGEST_SYNTHETIC_ONLY` active, candidate prepared/verified but not registered; ODbL review/evidence prepared for human only; no real row/asset/layer exists (V-296, V-301, V-310, V-311) |
| Real datasets and licence approval | V-01 to V-08 open; no source approved or ingested; Mission 020 status: 34 assessed, 2 technically qualified (ENV-02 narrow geographic context; TER-01 horizontal only), 16 licence-reviewed, 1 metadata-reviewed, 12 quarantined, 3 rejected; all permissions false |
| Real Khulna boundary, terrain or hydrology data | Mission 020 inspected HDX, geoBoundaries and World Bank boundary files and Copernicus DEM tiles; no boundary qualified (V-242 file checks closed; 9+1 vs 9+5 model, V-03/V-04, R1 and vintage blockers open); DEM horizontally valid only and vertical reference not encoded (V-02); hydrology remains metadata-only |
| Public download and redistribution | Default deny; no licence grants them |
| Basemap provider | ADR-009: neutral background and generated graticule only |
| Microservices | Rule 5: no microservices |

## Blocked by external qualification or licensing

| Item | Blocker |
|---|---|
| ADM-01 curator review | Dataset seeded as draft, still quarantined (V-03) |
| HDX `isopen: false` resolution | Unexplained flag (V-04) |
| HWSD licence conflict | `HWSD-UNRESOLVED` (V-05) |
| Written terms from request-only providers | Not contacted (V-06) |
| Legal review of internal-analysis boundary | Not requested (V-07) |