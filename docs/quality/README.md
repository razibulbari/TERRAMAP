# Quality evidence

## Mission 020 — real candidate file verification and boundary qualification

| File | What it records |
|---|---|
| `mission-020-report.md` | Mission 020 findings, verdict B, file verification, boundary and dataset gates, tests, Docker, limits, commits and blockers |
| `mission-020-boundary-qualification.md` | Khulna boundary file checks for HDX COD-AB, geoBoundaries and World Bank; V-242 closure and remaining blockers |
| `mission-020-dataset-verification.md` | File verification, geographic suitability and licence decisions for WorldCover, Copernicus DEM and boundary candidates; no approvals |
| `mission-020-source-inventory.md` | Updated 34-source inventory summary and status counts after file inspection |
| `mission-020-file-inspection.json` | Reproducible hashes, CRS, geometry, topology, raster headers and pixel checks for the inspected files |
| `mission-020-sources.json` | Mission 020 source manifest with file evidence, stages and all permissions false |
| `mission-020-qualification.json` | Gate evaluation: 2 technically qualified, 0 approved, 0 allowed to ingest/publish/redistribute |
| `ADR-020-file-level-qualification-evidence.md` (in `docs/adr/`) | Decision record for file inspection, stricter technical evidence, stages, CRS84 and vertical GeoKey handling |

## Mission 019 — dataset readiness and geographic data qualification

| File | What it records |
|---|---|
| `mission-019-report.md` | Mission 019 findings, qualification decisions, Khulna boundary, CRS, tests, Docker, CI and limits |
| `mission-019-source-inventory.md` | 34 candidate sources across administrative, terrain, hydrology, land cover, satellite and population themes |
| `mission-019-qualification-matrix.md` | Status model, use-specific permission matrix, lineage, quarantine/rejection reasons |
| `mission-019-licence-register.md` | Licence evidence, attribution, redistribution and access conditions |
| `mission-019-boundary-report.md` | Khulna administrative boundary candidate assessment and explicit unverified items |
| `mission-019-crs-matrix.md` | Declared/actual CRS evidence, vertical datums and recommended analytical CRS strategies |
| `mission-019-data-readiness.md` | Terrain/hydrology readiness, temporal metadata, validation rules, independence and carry-forward |
| `mission-019-sources.json` | Machine-readable source evidence manifest (all permissions false) |
| `mission-019-qualification.json` | Gate evaluation of the source manifest |
| `mission-019-bench-500k.json` / `.md` | Mission 019 carry-forward 500 000-feature synthetic benchmark (0 ceiling failures; staging and tile limits recorded) |

## Mission 016 — vector performance and scalable map delivery

| File | What it records |
|---|---|
| `mission-016-report.md` | Deliverables, decisions, before/after measurements, verification and remaining limits |
| `mission-016-plans.json` | The 100 000-feature join plans: before/after `EXPLAIN (ANALYZE, BUFFERS)`, plus the controlled no-statistics reproduction and the service timings |
| `mission-016-bench.json` | Machine-readable benchmark: five profiles at five sizes, staging, validation, queries, joins, tiles, plans, buffers, memory, versions and ceiling checks |
| `mission-016-bench-report.md` | The generated human-readable benchmark tables and method |
| `mission-016-demo.json` | The extended Aster Vale run: eight sources including 20 000 points, five jobs, twelve layers, published version and tile modes |
| `mission-016-fixtures.json` | Deterministic fixture manifest for the extended demonstration, with SHA-256 and counts |
| `mission-016-browser.json` | One `check-demo.mjs` run: twelve layers, tile requests, the text feature list, keyboard selection, axe, no external request |
| `mission-016-demo-map.png` | The demonstration map with tiled layers drawn by MapLibre |
| `mission-016-demo-source-only.png` | The same view with every derived layer hidden |
| `mission-016-layer-panel.png` | Twelve layer rows with source type badges (`geojson` / `mvt`) |
| `mission-016-feature-list.png` | The text feature list that replaces the map for selection |
| `mission-016-feature-inspector.png` | An authoritative feature record opened from the list or a click |
| `mission-016-delivery.png` | Measured tile request count and latency, and the zoom readout |
| `mission-016-provenance.png` | Per-layer source/derived provenance panel |
| `mission-016-derived-provenance.png` | Adopted derived assets with job, source and output checksums |
| `mission-016-adoption.png` | The Versions page for the published demonstration version |
| `mission-016-validation-findings.png` | Version-validation findings for the extended demonstration |
| `mission-016-vector-jobs.png` | The Vector workspace listing the five succeeded synthetic jobs |

## Mission 015 — vector processing and the synthetic demonstration

| File | What it records |
|---|---|
| `mission-015-report.md` | Deliverables, verification, defects, limits and acceptance evidence |
| `mission-015-bench.json` | 1 000, 10 000 and 100 000 synthetic features: staging, validation, queries, join, overlay, buffer, measurement, artifact size, memory, PostgreSQL/PostGIS versions and query plans |
| `mission-015-demo.json` | The Aster Vale run: five validated sources, five succeeded jobs, five adopted products, published version and nine layers, with checksums and validation verdicts |
| `mission-015-fixtures.json` | Deterministic fixture manifest with SHA-256, sizes and geometry types |
| `mission-015-browser.json` | One `frontend/scripts/check-demo.mjs` run in Chromium: nine layers, toggles, opacity, feature inspection, axe, no external request |
| `mission-015-demo-map.png` | The demonstration map with source and derived layers drawn by MapLibre from the API |
| `mission-015-demo-source-only.png` | The same view with every derived layer hidden |
| `mission-015-layer-panel.png` | Layer panel with independent toggles, opacity and provenance rows |
| `mission-015-feature-inspector.png` | Feature attributes read from the clicked backend layer |
| `mission-015-provenance.png` | Per-layer source/derived provenance panel |
| `mission-015-derived-provenance.png` | The adopted derived assets with job, source and output checksums |
| `mission-015-adoption.png` | The Versions page for the published demonstration version |
| `mission-015-validation-findings.png` | 125 version-validation findings, 0 blocking |
| `mission-015-vector-jobs.png` | The Vector workspace listing the five succeeded synthetic jobs |

## Mission 021 — multi-asset readiness and enforcement

| File | What it records |
|---|---|
| `mission-021-report.md` | Deliverables, checks, blockers and A–F verdicts |
| `mission-021-multi-asset-architecture.md` | Manifest, completeness, lifecycle and API design |
| `mission-021-worldcover-adoption-plan.md` | Seed reconciliation and blocked real adoption plan |
| `mission-021-worldbank-version-reconciliation.md` | Version 2/3 discrepancy finding; ADM-05 quarantined |
| `mission-021-approval-workflow.md` | Evidence references and decision state |
| `mission-021-ingestion-readiness.md` | Synthetic-only HTTP ingestion readiness |
| `mission-021-permission-enforcement.md` | Version visibility, layer binding, cache and coherence fixes |


## Mission 014 — version integration and publication readiness

| File | What it records |
|---|---|
| `mission-014-report.md` | Deliverables, verification, defects, limits and acceptance evidence |
| `mission-014-load.json` | 14 jobs at the configured concurrency limit, with memory, storage, lock, recovery and API timings |
| `mission-014-writer-interop.json` | Five writer outputs read by Rasterio 1.5.2 / GDAL 3.12.2, plus the reverse read |
| `mission-014-versions-page.png` | The Versions page signed in against the live API, showing a real adopted asset and findings |


## Mission 007 — map workspace

## Mission 007 — map workspace

| File | What it records |
|---|---|
| `mission-007-map-browsers.json` | One run of `frontend/scripts/check-map.mjs` in Chromium, Firefox and WebKit |

The map script signs in, opens Map Explorer, waits for the engine, zooms, reads
the cursor and zoom readouts, toggles the fixture layer, sets opacity to 40%,
scans both themes with axe, checks two smaller viewports, and records every
request: any host other than `127.0.0.1` is a failure, which proves that no
basemap provider is contacted.

## Mission 006 — interface and sessions

| File | What it records |
|---|---|
| `mission-006-browsers.json` | One run of `frontend/scripts/check-browsers.mjs` in Chromium 160, Firefox 162 and WebKit 27.2 |

## What the script does

For each engine it signs in through the form, visits all seven sections, and
records:

- the `h1` of each section,
- axe violations (axe-core, injected into the page),
- horizontal overflow at 1440 × 900 and 820 × 1000,
- the keyboard focus order for eight Tab presses on the catalogue,
- console errors that are not the expected `401` from the session probe,
- whether sign-out returned to the sign-in page, which also proves that the
  CSRF header is sent in that engine.

## Known WebKit difference

In WebKit the first Tab lands on the header buttons instead of the skip link,
because WebKit skips links in the tab order unless full keyboard access is on.
This is engine behaviour, not an application defect; the skip link is the first
focusable element in Chromium and Firefox.

## Limits

- axe-core checks structural rules, not meaning. A human screen-reader session
  has not been run.
- No Safari on macOS, no mobile browsers, no zoom or text-resize pass.
- Playwright headless uses a software WebGL renderer. A hardware GPU may behave
  differently, and the map check does not compare rendered pixels.
