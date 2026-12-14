# Mission 016 — report

Date: 2026-12-14
Scope: vector query performance, reproducible benchmarks, server-side MVT delivery,
MapLibre integration, accessible feature selection, PMTiles evaluation.

Synthetic data only: Aster Vale, a fictional 4 km × 4 km area at 20° E 60° N.
No real dataset, licence, place or measurement is involved.

## 1. Outcome

| Item | Result |
| --- | --- |
| 100 000-feature join timeout | Root cause found and fixed; plan measured before and after |
| Join at 500 000 features | p95 482 ms, inside the 5 s statement timeout |
| Server-side tiles | `GET /api/v1/layers/{slug}/tiles/{z}/{x}/{y}.mvt` renders in PostGIS |
| MapLibre | Three large layers (20 000 points, 120 complex polygons, 40 long lines) drawn from tiles |
| Feature selection | Click and keyboard selection open the authoritative PostGIS record |
| PMTiles | Deferred with ADR-018; no archive built, V-204 stays open |
| Backend regression | 413 passed, 50 skipped |
| Frontend | 29 tests, typecheck and production build pass |
| Browser check | 12 layers, 0 axe violations, 0 failed tile requests |

Every number below comes from a file in `docs/quality/`. Nothing is estimated.

## 2. Defects found and fixed

### 2.1 The 100 000-feature join timeout

Cause: `vector_source_feature` had no planner statistics after bulk staging, so
the planner could not choose the GiST nested loop. The join also had no explicit
box prefilter.

Evidence in `docs/quality/mission-016-plans.json`:

| Measurement | Value |
| --- | --- |
| Count with statistics (`ANALYZE` run) | execution 9.3 ms, nested loop over two index scans |
| Page with statistics | execution 9.0 ms, `Limit → Sort → Nested Loop` |
| Service call on the same 100 000 × 30 join | 40 ms, 30 704 candidate pairs |
| Controlled copy, same indexes, no `ANALYZE` | count about 2 790 ms, parallel scan plus a bitmap probe per row |

The estimate with statistics was 436 pairs against 30 704 actual pairs; the plan
was still an order of magnitude faster than the no-statistics plan. So the defect
was missing statistics, not poor index selectivity.

Fix: `ANALYZE vector_source_feature` after staging (`app/modules/vector/sources.py`),
`t.geom && s.geom` in the join (`app/modules/vector/joins.py`), a reported
`candidate_pairs` count, and `TERRAMAP_VECTOR_JOIN_MAX_CANDIDATES` (2 000 000) that
refuses with `VECTOR_JOIN_CANDIDATE_LIMIT` instead of running unbounded.

### 2.2 Tile URL could not be parsed in the MapLibre worker

The API returns a relative tile template (`/api/v1/layers/.../{z}/{x}/{y}.mvt`).
MapLibre builds the request inside a web worker, where a relative URL fails with
`Failed to construct 'Request': Failed to parse URL`. Resolving it with `new URL()`
in the main thread was also wrong: it percent-encoded the `{z}/{x}/{y}`
placeholders, so the API answered 422 for a literal `%7Bz%7D`.

Fix: `absoluteUrl()` in `frontend/src/lib/map/layers.ts` prefixes the page origin
and keeps the placeholders literal. A registry test asserts the template is
absolute and still contains `{z}/{x}/{y}`.

### 2.3 Empty tile status

The route first answered 204 for an empty tile. MapLibre reads 404 as an empty
tile and reports 204 as a load error, so the delivery panel showed about 90 failed
tile requests per large layer. Fixed to 404 with `X-Tile-Features: 0`; ADR-017,
`docs/vector-processing.md` §21 and V-193 are updated.

## 3. Benchmarks

`backend/scripts/mission016_bench.py` → `docs/quality/mission-016-bench.json` and
`mission-016-bench-report.md`. Deterministic data, 5 repeats, median and p95,
machine and database versions recorded, absolute ceilings with a `failures` list
(empty in this run).

PostgreSQL 16.10, PostGIS 3.7.0, 8 CPUs, Windows 11.

| Profile | Features | Stage s | BBox p95 ms | Attr p95 ms | Page p95 ms | Join p95 ms | Pairs | Tile p95 ms | Tile bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| points-simple | 1 000 | 0.7 | 2.6 | 4.0 | 17.5 | 29.4 | 1 000 | 4.6 | 46 492 |
| points-simple | 10 000 | 5.0 | 2.7 | 29.8 | 22.1 | 86.0 | 10 050 | 74.0 | 450 280 |
| points-simple | 100 000 | 48.9 | 5.9 | 172.0 | 80.8 | **153.7** | 64 381 | 154.9 | 936 074 |
| points-simple | 200 000 | 108.4 | 8.0 | 332.3 | 119.3 | 304.9 | 91 304 | 194.7 | 936 127 |
| points-simple | 500 000 | 280.7 | 7.7 | 733.5 | 167.4 | 482.5 | 144 228 | 213.6 | 936 048 |
| points-dense | 100 000 | 63.8 | 6.8 | 430.0 | 274.6 | 449.4 | 64 381 | 326.0 | 1 567 785 |
| polygons-simple | 10 000 | 6.2 | 4.6 | 388.2 | 285.7 | 386.9 | 1 892 | 20.0 | 25 870 |
| polygons-complex | 10 000 | 12.4 | 7.0 | 340.3 | 287.7 | 381.1 | 1 730 | 107.2 | 71 299 |

Query plans: the GiST index `ix_vector_source_feature_geom` is in every bbox plan
with 0 sequential scans of `vector_source_feature`; the join is a nested loop over
two index scans at every size up to 500 000; shared reads are 0 and no temporary
blocks were written.

Reproduce: `TERRAMAP_BENCH_SIZES=1000,10000,100000 python -m scripts.mission016_bench`
from `backend/`, with `TERRAMAP_DATABASE_URL` on the bench database. The full run
(including 500 000) takes about 25 minutes.

## 4. V-10 decision

V-10 was "unverified at 200 000 features". It is **Closed 2026-12-14 for the
synthetic scope**: 200 000 features measured, join p95 305 ms, tile p95 195 ms,
and 500 000 features also measured. It is not a claim about real data, concurrent
users or other hardware; those stay in V-203.

## 5. Tile correctness

`backend/tests/integration/test_vector_tiles.py` (17 tests) decodes the real
protobuf (`backend/tests/support/mvt.py`) rather than trusting the SQL:

- a point lands within 2 tile units of the independently computed Web Mercator pixel;
- polygon vertices stay inside extent + buffer;
- a line appears in two adjacent tiles with the same `feature_ref`;
- attributes survive, and a numeric attribute stays numeric;
- an unsafe attribute name is absent from tile tags and present in the
  feature-detail record;
- an empty tile is 404 with `X-Tile-Features: 0`;
- invalid coordinates and an out-of-range zoom are 422;
- tile geometry is labelled a display copy; `feature_ref` is stable.

## 6. PMTiles: deferred, ADR-018

Three reasons: no eligible public layer (the only demonstration dataset is
internal-only, so a public archive would break the licence gate); no verified
byte-range object-storage backend (V-09 still open); on-demand tiles already meet
the measured need at 500 000 features. No archive was built, served or tested.
V-204 stays **Open** and V-195 is closed as *deferred*.

## 7. Delivery mode, cache and authorization

- The backend sets `source.type` (`geojson`, `mvt`, `pmtiles`, `cog`) and the MVT
  `source-layer`; the client never guesses. `on_demand` without a staged source is
  `NO_STAGED_SOURCE`; `pmtiles` is `PMTILES_DELIVERY_DEFERRED`.
- The tile route resolves the layer with the same function as the registry, so
  published, dataset and effective-licence gates run before any rendering. A
  forbidden layer is 404, identical to a missing one.
- Internal layers: `Cache-Control: private, no-store`, `Vary: Cookie`, no ETag.
  Public immutable layers: `public, max-age, immutable`, an ETag bound to layer,
  source SHA-256, version label and z/x/y, and 304 on a conditional request.
- No storage key or path appears in a tile body or header; the suite scans for them.

## 8. MapLibre and accessible feature selection

- `MapWorkspace.tsx` draws MVT layers from vector sources, keeps GeoJSON for small
  layers, and never downloads a document for a tiled layer.
- A click collects candidates by layer and `feature_ref`; the inspector reads
  `/layers/{slug}/features/{feature_ref}` and labels the row `authoritative`, while
  tile geometry is labelled a display copy.
- `FeatureExplorer.tsx` lists up to 50 features in the current view as buttons with
  `aria-pressed`. The browser check focuses one and selects it by keyboard, then
  opens the authoritative record.
- The delivery panel shows live zoom, per-layer tile request count, last latency
  and error count from map source events. Counts and versions come from the API;
  no value is fabricated.

## 9. Browser verification

`frontend/scripts/check-demo.mjs` → `docs/quality/mission-016-browser.json`,
Chromium 160.0.8195.19:

```
ready=true layers=12 visible=12 jobs=5 rows=1 violations=0 failures=0
syn-aster-density: 37 tile requests · last 9.1 ms · ok
syn-aster-contours: 37 tile requests · last 9.1 ms · ok
syn-aster-reaches:   37 tile requests · last 9.2 ms · ok
```

0 axe violations, 0 external requests, 12 provenance items, 5 derived items,
50 rows in the feature list, keyboard selection works, 5 job rows.

Screenshots: `mission-016-demo-map.png`, `-layer-panel.png`,
`-feature-inspector.png`, `-feature-list.png`, `-delivery.png`,
`-demo-source-only.png`, `-provenance.png`, `-derived-provenance.png`,
`-adoption.png`, `-validation-findings.png`, `-vector-jobs.png`.

## 10. Demonstration

`backend/scripts/mission016_demo.py` → `docs/quality/mission-016-demo.json` and
`-fixtures.json`: 8 deterministic sources (4, 2, 30, 13, 2, 20 000, 120, 40
features), 5 jobs succeeded, 5 products adopted, 12 layers, version `demo-0001`
validated and published. The three large layers are `on_demand` MVT. The synthetic
warning text is unchanged.

## 11. Raster regression

The raster path was not touched: no raster module, route or test changed. The full
backend suite, which includes the raster suites, passes (413 passed, 50 skipped),
so there is no raster regression signal. A new raster baseline comparison was not
run.

## 12. CI status

The CI workflow was **not** run: this machine has no CI runner. All checks below
were run locally and are reproducible with the commands in section 14.

## 13. Full regression and schema

- Backend: **413 passed, 50 skipped, 22 warnings in 22.53 s**
  (PostgreSQL 16.10, PostGIS 3.7.0). Skips are the Rust extension and the OGC sample.
- Frontend: 29 tests pass, `tsc --noEmit` passes, production build passes.
- Migration chain unchanged: **0018 is the head**. No schema change was needed;
  delivery mode derives from `layer.tile_mode` plus a staged source.

## 14. Reproduce

```bash
# backend tests
cd backend && python -m pytest tests/integration/test_vector_tiles.py
python -m pytest tests            # full suite

# plans and benchmarks
python -m scripts.mission016_plan_analysis
python -m scripts.mission016_bench
python -m scripts.mission016_demo

# frontend
cd frontend && npx vitest run && npx tsc --noEmit && npm run build
node scripts/check-demo.mjs
```

Environment for the app and tests: `TERRAMAP_ENVIRONMENT=local`,
`TERRAMAP_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/terramap_test`,
`TERRAMAP_STORAGE_ROOT=C:/tmp/terramap-dev-storage`,
`TERRAMAP_SESSION_SECRET=demo-session-secret-0123456789abcdef`.

## 15. Register IDs

Closed this mission: V-188 to V-202. Still open: V-203 (remaining performance
limits), V-204 (PMTiles byte range and browser delivery). V-10 is closed for the
synthetic scope only. V-187 (CI, demo seeding, raster baseline) stays *Partial*.

## 16. Limits — not measured or not improved

- Attribute filters scan a JSONB expression: 733 ms p95 at 500 000 features,
  430 ms for 100 000 dense rows.
- Staging reads the whole document in Python: 753 MB peak and 280.7 s at 500 000.
- Tiles cap at 20 000 features per tile and truncate, with `X-Tile-Truncated` set.
- No concurrency test, no real dataset, no GPU, and no operating-system cache reset
  (`first_ms` is statement-cold, not machine-cold).
- Antimeridian tiles are not handled specially.
- No human screen-reader session was run; axe reports 0 violations.

## 17. Change set

Backend: `app/modules/vector/joins.py`, `sources.py`, `tiles.py`, `demo.py`,
`app/modules/mapping/service.py`, `app/api/v1/layers.py`, `app/core/config.py`,
`tests/integration/test_vector_tiles.py`, `test_vector_processing.py`,
`test_layers_api.py`, `tests/support/mvt.py`, `scripts/mission016_*.py`.
Frontend: `lib/map/layers.ts`, `lib/map/layerRegistry.test.ts`,
`features/map/MapWorkspace.tsx`, `features/map/FeatureExplorer.tsx`,
`features/demo/DemoPage.tsx`, `lib/api.ts`, `styles.css`, `scripts/check-demo.mjs`.
Docs: ADR-017, ADR-018, `docs/vector-processing.md`, `docs/verification-tasks.md`,
`docs/README.md`, `docs/quality/README.md`, this report and the evidence files.

Nothing is committed. Review the working tree and commit when you agree with it.
