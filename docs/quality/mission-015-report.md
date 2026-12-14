# Mission 015 quality report — vector processing, PostGIS and the synthetic demonstration

Date: 2026-12-14. Synthetic data only. No real Bangladesh dataset, boundary,
observation or licence was used.

This report records what ran. A claim below is backed by an executed test, a
script output or a browser run named next to it.

## 1. Environment

| Item | Value |
|---|---|
| PostgreSQL | 16.10 (EDB binaries, disposable data directory) |
| PostGIS | 3.7.0, GEOS 3.15.1, PROJ 9.8.1 (network disabled) |
| Port / database | 127.0.0.1:55432; `terramap_test`, `terramap_bench`, `terramap_migrate` |
| Python | 3.14.5 on Windows 11 (8 logical CPUs) |
| Node / browser | Vite 6.4.6, Chromium 160.0.8195.19, axe-core 4.14.1 |
| Storage | `C:/tmp/terramap-dev-storage` and `C:/tmp/terramap-bench-storage` |

Both migration 0017 (vector tables) and 0018 (`layer.asset_id`, `postgis`
backend) were applied through alembic. Downgrade 0018→0017→0016→0017 ran on
`terramap_migrate`; the chain was then rebuilt from a clean database.

## 2. Defects fixed

| ID | Defect | Fix and evidence |
|---|---|---|
| B1 | Operation catalogue, source list and source detail were open to any authenticated user | `analysis:run` plus effective `internal_analysis`; a denied source is 404. Integration tests cover anonymous, viewer and licence-denied callers |
| B2 | The Vector page offered job creation to analysts | `canStage` (analyst+) and `canCreateJob` (curator/admin) are separate; the backend policy is unchanged |
| B3 | Property names were interpolated into SQL | Filters, sort keys and join keys are schema-checked and bound (`properties ->> :k`, `:a0left`/`:a0right`). Injection keys with quotes, spaces, Unicode, reserved words, SQL fragments and empty names run against PostGIS |
| B4 | The migration-chain test still said fifteen revisions | Renamed to `test_all_eighteen_revisions_exist`; revisions 1..18 and parent links asserted |

Additional defects found while testing:

- `runner._query_params` did not bind `distance`, `segments` and `tolerance`.
- `difference` and `symmetric_difference` were wrongly pre-filtered by the
  overlay, dropping non-overlapping features.
- `count_within` and `distance` called `measurement_sql` before the measurement
  plan existed.
- A `VectorError` from a measurement precondition leaked as HTTP 500.
- `ensure_crs_row` wrote an axis-order value longer than `varchar(16)`.
- `buffer_geodesic` was added so the demonstration has a metric buffer in
  EPSG:4326 without inventing a projected CRS.

## 3. Migrations and schema

- Tables: `vector_source`, `vector_source_feature`, `vector_profile`; `layer`
  gains `asset_id`; `derived_product.kind` accepts `vector`.
- GiST on `geom`, GIN on `properties`, btree `(source_id, feature_ref)`,
  unique `(asset_id, layer_name)` and `(source_id, feature_ref)`.
- Constraints: `ST_SRID(geom) > 0`, `ST_NDims(geom) = 2`, job/source shape,
  derived-product shape and kind.
- `test_schema.py`: 9 passed, including the new vector checks. The full
  integration suite applies migrations from scratch and passes.

## 4. Test results

| Suite | Result |
|---|---|
| Backend unit + integration | **393 passed, 50 skipped** (Rust extension not built; OGC sample absent) |
| `tests/integration/test_vector_processing.py` | **39 passed** |
| `tests/integration/test_schema.py` | 9 passed |
| Frontend unit (`vitest`) | **27 passed** (3 files) |
| Frontend typecheck + production build | pass (`tsc --noEmit`, `vite build`) |
| Browser check | Chromium, 0 failures, 0 axe violations |

The 50 skips are the same conditional skips as Mission 014. No test was
weakened or skipped to make this mission pass.

## 5. Synthetic demonstration

`python -m scripts.mission015_demo` (local environment only) rebuilt Aster Vale
at 20° E 60° N and recorded `docs/quality/mission-015-demo.json`:

| Stage | Result |
|---|---|
| Fixtures | zones 4, waterways 2, sites 13, parcels 30, invalid 2 — deterministic, checksummed |
| Staging | 5 sources, 51 features, all checksums verified against the bronze assets |
| Validation | 4 `valid`, 1 `invalid` (the deliberate bow-tie fixture); findings displayed |
| Jobs | `union`, `intersection`, `difference`, `buffer_geodesic` (300 m), `repair_geometry` — all `succeeded`, backend `postgis` |
| Products | 1, 15, 15, 13 and 2 features; every product passed its read-back validation |
| Adoption | 5 products adopted into `demo-0001`; 10 assets total, 5 derived |
| Version | validated with **0 blocking, 2 warnings** (no spatial extent; vertical datum `UNKNOWN`) and published |
| Layers | 9 layers, each pointing at the asset it renders; none public |

The licence `SYNTH-ASTER-VALE-1.0` allows `internal_view` and
`internal_analysis` only. Public view, public download and redistribution are
denied. The dataset cannot be published as a public layer under this licence;
the demonstration layer set is non-public.

## 6. Browser and map verification

`frontend/scripts/check-demo.mjs` signed in as the demonstration curator,
opened `#demo`, and recorded `docs/quality/mission-015-browser.json`:

- MapLibre reported `map ready`; one WebGL canvas.
- **9 layers** listed and visible; each has an independent checkbox.
- Toggle off/on, opacity to 40% and layer reordering all changed the state.
- Cursor, zoom (`13.40`), scale bar and a `Reset view` control work.
- A click on the buffer layer produced **5 attribute rows** read from the API
  (`site_id S06`, `kind spring`, `reading 7.7`, `observed`, `synthetic`).
- Hiding every derived layer and restoring them produced the source-only view.
- The Versions page showed `DEMO-0001 — PUBLISHED`, 5 derived assets with
  provenance, and **125 validation finding rows** (0 blocking, 2 warnings).
- **No request left 127.0.0.1**; no console error or page error.
- axe-core found **0 violations** in the dark theme at 1440 × 1000.

Screenshots (`docs/quality/`): `mission-015-demo-map.png`,
`mission-015-demo-source-only.png`, `mission-015-layer-panel.png`,
`mission-015-feature-inspector.png`, `mission-015-vector-jobs.png`,
`mission-015-provenance.png`, `mission-015-adoption.png`,
`mission-015-validation-findings.png`, `mission-015-derived-provenance.png`.

## 7. Benchmarks

`python -m scripts.mission015_bench` on `terramap_bench` wrote
`docs/quality/mission-015-bench.json`. Synthetic points on a grid near
20° E 60° N, EPSG:4326, one worker, `work_mem` 4 MB, `shared_buffers` 16 MB.

| Features | Stage | Validate | Indexed bbox | Attribute query | Join |
|---|---|---|---|---|---|
| 1 000 | 431 ms | 9 ms | 4.6 ms | 3.5 ms | 34 ms |
| 10 000 | 4.7 s | 27 ms | 2.9 ms | 14.6 ms | 577 ms |
| 100 000 | 47.4 s | 254 ms | 49.7 ms | 130.6 ms | **timeout at 5 s** |

- At 100 000 features the intersects join exceeds
  `TERRAMAP_VECTOR_QUERY_TIMEOUT_MS` (5 000) and is refused with
  `VECTOR_QUERY_TIMEOUT`; the pair and time guards work as designed. The join is
  not represented as a success at that size.
- Staging peak Python memory: 1.6 MB / 15.0 MB / 150.5 MB; the payloads are
  144 KB / 1.5 MB / 14.9 MB.
- 100 000 features occupy 18 MB of table and 24 MB of indexes (42 MB total).
- Plans: `Index Scan` on `ix_vector_source_feature_geom` at 1 000 and 10 000;
  `Bitmap Index Scan` on the same GiST index plus a `Bitmap Heap Scan` at
  100 000 (sequential scan disabled for the probe).
- Jobs: intersection 106 ms (121 features, 23.8 KB), geodesic buffer 1 166 ms
  (1 000 features, 1.05 MB), area 37 ms (3 977 274.18 m², geodesic), length
  17 ms (metres, geodesic).
- The intersection output contains 100 polygons, 20 lines and 1 point because
  the benchmark overlay shares boundaries with the parcel grid; PostGIS returns
  these lower-dimensional intersections honestly, and the declared operation
  says the output type may change.

**V-10 stays Partial**: 200 000 features were not loaded, the 100 000-feature
join already hits the 5 s guard, and these numbers come from one synthetic
machine. The threshold is not closed.

## 8. Accessibility findings

- axe-core: no violations on the demonstration workspace or the Versions page.
- The layer panel uses real checkboxes, labelled ranges and buttons; controls are
  reachable with the keyboard.
- The map canvas is pointer-driven. Feature selection is a map click; there is
  no keyboard equivalent for choosing a feature, and screen-reader access to
  rendered geometry is not provided. This is a recorded limitation.
- No full WCAG audit, screen-reader session or colour-contrast measurement
  beyond axe was performed.

## 9. Remaining limitations

- No reprojection. Only EPSG:4326 is renderable; other CRS values are recorded
  but not drawn, joined or measured geodesically.
- Z/M geometry is refused; no dimension conversion.
- GeoPackage support reads the base `features` table only.
- Map data is served as GeoJSON, capped at 5 000 features; vector tiles are not
  built for these layers.
- A 100 000-feature intersects join does not finish inside the default 5 s
  timeout. The guard refuses it; larger joins need a narrower source, an index-
  friendly predicate or a documented timeout increase.
- The synthetic demonstration seeding is a script, not a pytest fixture; the
  full backend suite resets the test database, so the demo is rebuilt before
  browser verification.
- CI was not executed locally (no runner). `.github/workflows/ci.yml` includes
  the suites but this run's evidence is local.
- The raster baseline comparison is the unchanged raster suite; no stored
  pixel baseline was re-run for this mission.

## 10. Acceptance criteria

| Criterion | Status | Evidence |
|---|---|---|
| Three reported defects fixed and tested | pass | section 2; vector integration tests |
| Migration 0017 applied and verified | pass | section 3; schema tests, downgrade run |
| Complete integration suite passes | pass | 393 passed, 50 conditional skips |
| Meaningful vector coverage | pass | 39 vector integration tests |
| Source assets immutable | pass | checksum tests; no write path to bronze |
| Repair auditable | pass | repair product with checksums, type/dimension changes, validation |
| CRS and measurement semantics | pass | geodesic-only for 4326, projected-only buffer/simplify |
| SQL property safety | pass | bound keys; injection cases |
| Joins deterministic and bounded | pass | nearest tie-break and pair limit tests |
| Jobs cancel and recover | pass | lifecycle tests |
| Derived provenance complete | pass | adoption and product records; Versions page |
| Mission 014 adoption controls reused | pass | 5 adoptions, validation, publication |
| Authorization and licence enforced | pass | B1/B2 tests; SYNTH licence denies public actions |
| Demo processes synthetic data through PostGIS | pass | demo JSON; browser run |
| Multiple real layers render in MapLibre | pass | 9 layers; screenshots |
| Toggles, order, opacity, legends, inspection | pass | browser check |
| Benchmarks and documentation | pass | bench JSON; this report; ADR-016 |
| Raster functionality intact | pass (suite) | raster suites pass; no stored baseline re-run |

No commit was created; the working tree is uncommitted at the user's request.
