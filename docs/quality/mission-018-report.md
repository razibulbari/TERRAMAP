# Mission 018 — Geospatial correctness and scientific reliability baseline

Date: 2026-12-15. Synthetic data only (Aster Vale and analytic fixtures). No real
dataset, licence decision or measurement is involved.

Scope: workstreams A–L — analytic correctness, CRS and measurement integrity,
raster and no-data handling, vector overlay and tile correctness, immutable
provenance, tolerances, regression tests, performance baseline, Docker
regression, documentation and CI.

## 1. Summary

- Five real engine/demo defects were found and fixed. No integrity, licence,
  publication or security check was weakened. No schema change was needed
  (migration head stays `0018`).
- 16 new unit tests and 22 new integration tests (PostGIS) exercise analytic
  answers, invalid-input refusal, CRS/units, raster metadata and pixel parity,
  NoData and NaN, MVT clipping and authorization.
- Backend: **278 passed, 12 skipped, 211 deselected** (unit, `not integration`)
  and **211 passed** (integration, 46 s) on a clean seeded `terramap_test`
  (PostgreSQL 16.10 + PostGIS 3.7). Frontend: **29 passed**, typecheck and
  production build pass.
- Performance baseline (`docs/quality/mission-018-bench.json` / `.md`): 1 000 to
  200 000 features, 0 ceiling failures; 500 000 was not re-run.
- Docker: clean no-cache build, recreated backend/worker healthy, fresh database
  at head `0018`, demo with 12 layers, backup/restore fingerprints equal.
- Remaining limits: `cargo` is not installed on this host, so local Rust
  tests/clippy were not run; the runtime Docker image does not contain
  `terramap_spatial` (NumPy is intentionally the default); the 500 000-feature
  profile was not re-run; geodesic buffer is a 64-segment approximation;
  `buffer_geodesic` is skipped above 10 000 features in the new benchmark.

## 2. Defects, root causes and fixes

| ID | Symptom | Root cause | Fix | Regression |
|---|---|---|---|---|
| D1 | Demo `intersection` and `difference` both returned 15 features and area 0.0005542 deg²; `same_per_feature = 30`, invalid inputs 0 | Overlays partitioned the parcel extent into a west strip and the east remainder, so clipping inside zone B and removing the west strip gave the same shape | `demo.py` overlays are now distinct: intersection `(20.028, 60.012)–(20.040, 60.030)`, difference removes `(20.001, 60.001)–(20.016, 60.039)` | `test_mission017_adoption_conflict_was_a_complementary_overlay_fixture`, `test_mission018_demo_overlays_are_distinct_and_analytically_defined` |
| D2 | Declared `VECTOR_GEOMETRY_INVALID` was not raised for `area`, `length`, `distance` or `simplify`; bow-tie polygons produced numbers | The runner never checked `ST_IsValid` before these operations | `_refuse_invalid_geometries` in `runner.py`; raises `VECTOR_GEOMETRY_INVALID` with `invalid_count`, and the job writes no product | `test_declared_invalid_input_refusal_is_enforced` |
| D3 | `length` on a polygon returned 0 | SQL used `ST_Length`, which is zero for areal geometry, while the declared contract says perimeter | `measurement.py` uses `ST_Perimeter` for `POLYGON`/`MULTIPOLYGON`, `ST_Length` otherwise | `test_planar_area_length_and_distance_match_analytic_values` |
| D4 | NaN samples were counted in NumPy statistics when a NoData value was declared or `ignore_nodata=False` | `_masked` returned early before the NaN filter | `raster_ops.py` always removes NaN first, then removes the declared NoData only when requested | `test_nodata_and_nan_are_never_measurements` |
| D5 | MVT tile could omit features whose geometry only intersects the tile buffer, and clipped features could consume the feature cap and inflate `X-Tile-Features` | Index filter used the unexpanded tile envelope; `ST_AsMVTGeom(...) IS NOT NULL` was not applied before `ORDER BY`/`LIMIT` or count | `tiles.py` expands the source bbox by the tile buffer, filters non-null clipped geometry before stable order/limit, and counts actual tile features | `test_mvt_tile_counts_only_clipped_features_and_keeps_attributes` |
| D6 | `write_fixtures(tmp_dir)` crashed when the directory was outside `backend/` | Manifest path assumed `relative_to(BACKEND)` | Falls back to the file name for an external directory | `test_fixtures_are_deterministic` |

Demo after the fix (Docker, `docs/quality/mission-018-demo.json`): 5 products —
buffer 13, intersection 6 (`sha256 8d3a78b11587…`), difference 20
(`sha256 4d60046f36aa…`), repair 2, union 1; 12 layers; `demo-0001` published.
Analytic values: intersection 0.00016268 deg², difference 0.0007072 deg².

## 3. Correctness evidence and independent methods

- **Overlay algebra**: integration tests compare `intersection`, `difference`,
  `symmetric_difference`, `union`, `clip` and `count_within` against rectangle
  algebra computed independently with Shapely (`[0,4]×[0,4]` versus
  `[2,6]×[1,5]` etc.). Total, per-feature and empty-result cases are asserted.
- **Measurements**: planar area/length/distance checked in a projected CRS
  against hand-computed values (area 50, polygon perimeter included, distance
  `30 + sqrt(8)`); projected buffer ring radius checked at every vertex and
  bounding box; `simplify` drops a collinear midpoint and keeps length 20.
- **Geodesic**: WGS 84 equator value `a × Δλ = 111.319490793 m` checked for
  length, distance and polygon area against pyproj Geod (relative 1e-6).
  `buffer_geodesic` vertices lie at the requested radius within 0.15 m at 100 m
  (observed worst error about 0.098 m, ~0.098 %); area within 1 % of πr².
- **Unit and axis**: UTM zone 31N central meridian `(20°E, 0°N)` maps to
  `(500 000, 0)` within 1e-5 m; WGS 84 → UTM → WGS 84 round trip within 1e-9°
  including Bangladesh zones 45N/46N; missing/unknown CRS refused; projected-only
  operations refuse EPSG:4326; geographic non-4326 is refused.
- **Grid fail-safe**: EPSG:27700 → EPSG:4326 is refused with
  `CRS_GRID_UNAVAILABLE`, naming the missing grid; datum declaration and datum
  transformation remain distinct.
- **Raster**: synthetic GeoTIFF metadata (dimensions, bands, dtype, NoData,
  CRS, pixel scale/transform) exact; pixel values and windows exact; stats match
  independent NumPy; NoData and NaN are never measurements with or without a
  declared NoData and with either `ignore_nodata` value; NumPy and Rust (where
  present) agree within 1e-12.
- **MVT**: decoded tile geometry matches an independent Web Mercator pixel
  calculation; a feature outside the clipped tile is absent and not counted; a
  buffer-only feature is retained; attributes keep numeric types.
- **Integrity and authorization**: invalid/failed jobs write no derived product;
  staging a missing-CRS file is refused (`CRS_UNKNOWN`) and stored coordinates
  are unchanged; derivative source checksums stay equal; anonymous/viewer
  refusals and internal-only 404s tested on vector routes and tiles.

## 4. Tolerance policy

Equality categories are kept distinct (`test_equivalence_categories_are_distinct`):

| Category | Meaning | Explicit tolerance |
|---|---|---|
| Byte | Artifact, manifest or fixture bytes | SHA-256 exact |
| Structural | Counts, geometry types, CRS, schema, parameters, feature refs | Exact |
| Coordinate | Coordinates after transforms or clipping | 1e-9° round trip; 1e-5 m projected control point; MVT position ≤ 2 tile units |
| Topological | Coverage, containment, exclusion, validity | Exact predicates with `area(abs=1e-6)` for slivers |
| Measurement (planar) | Area, length, distance in projected units | area abs 1e-6; lengths/distance abs 1e-9; buffer vertex abs 1e-6; polygon buffer area rel 1e-7 |
| Measurement (geodesic) | Metres/square metres on WGS 84 | relative 1e-6 against pyproj; line/distance abs 1e-4 m; buffer vertex abs 0.15 m at 100 m; buffer area rel 1e-2 |
| Numerical backend parity | NumPy vs Rust reference | abs 1e-12 |

## 5. Regression tests

- `backend/tests/unit/test_geospatial_correctness.py` (16 tests): demo overlays,
  fixture determinism, 13 declared operations and parameter rejection, UTM
  control point, transform round trip, CRS kinds/units, missing CRS fail-safe,
  missing grid refusal, declaration vs transformation, synthetic GeoTIFF
  metadata, pixels/windows, NoData+NaN, equivalence categories and the
  equatorial geodesic control value.
- `backend/tests/integration/test_geospatial_correctness_postgis.py` (22 tests):
  analytic rectangle algebra, union/difference/empty intersections,
  `count_within`, planar measurements, buffer ring, simplify, geodesic
  measurements and buffer vertices, invalid-input refusal, missing-CRS staging
  and coordinate preservation, attribute/bbox queries, joins, MVT clipping and
  attributes, and authorization.
- New fixtures are generated in-memory or in temporary directories; tracked
  Aster Vale files are unchanged. `docs/quality/mission-018-fixtures.json`
  records the eight fixture hashes and counts.

## 6. Performance baseline

`backend/scripts/mission018_bench.py`, synthetic deterministic data,
PostgreSQL 16.4 / PostGIS 3.4.3 (GEOS 3.9.0), Python 3.14.5, 8 CPUs. Full
JSON and Markdown: `docs/quality/mission-018-bench.json` / `.md`. All ceilings
passed (`failures: []`).

| Features | Stage ms | BBox p95 | Attr p95 | Join p95 | Tile p95 | Area ms | Distance ms | Count ms |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 000 | 492.07 | 3.89 | 5.20 | 10.73 | 8.92 | 167.09 | 158.68 | 141.87 |
| 10 000 | 4 108.06 | 4.94 | 9.07 | 25.99 | 65.25 | 283.78 | 283.49 | 150.16 |
| 100 000 | 47 205.77 | 17.01 | 25.18 | 68.14 | 368.86 | 491.91 | 683.52 | 191.94 |
| 200 000 | 93 186.72 | 47.14 | 60.88 | 105.20 | 355.91 | 500.27 | 966.48 | 199.92 |

Raster synthetic 512×512 windows: 64² p95 2.37 ms (4 095 valid), 128² 0.36 ms
(16 383), 256² 0.78 ms (65 535). Geodesic buffer is measured only at 1 000 and
10 000 features and skipped above that; Mission 016 remains the full vector
benchmark. 500 000 features was not re-run in this baseline; the Mission 016
500 000 reference remains in `docs/quality/mission-016-bench.json` (V-203 open).
Mission 016 reference values are included in the JSON and Markdown.

## 7. Docker regression

- `docker compose build --no-cache backend worker` completed exit 0; backend and
  worker were recreated from the new image. Backend healthy, `/api/v1/health` ok,
  `/api/v1/ready` all true, frontend HTTP 200, db and frontend healthy.
- Fresh disposable database `terramap_m18fresh`: migrations 0001–0018 applied and
  seeded (crs 4, licence 9, publisher 4, region 17, dataset 4, dataset_version 4,
  settings 4); database dropped afterwards.
- Backup/restore: `pg_dump` 737 389 bytes restored to `terramap_m18restore`.
  Counts equal on source and restore (dataset 5, dataset_version 5, asset 13,
  layer 12, job 5, derived_product 5, vector_source 8, vector_source_feature
  20 211, validation_report 231, audit_log 23, user_account 2). All fingerprints
  equal excluding `database_url` and `storage_root`; storage 13 objects;
  manifest SHA-256 `e192c441256cac7effa9458b9ffce664ee7861701bddeae9fb1341b44021e2a4`.
  Restore database dropped afterwards. Main data and volumes were not overwritten.
- The runtime image imports NumPy and reports `terramap_spatial` as absent
  (`ModuleNotFoundError`). The accelerator is optional and off by default; the
  host venv loads `terramap_spatial 0.1.0`. This is recorded as a limitation, not
  a failure of the default path.

## 8. Local checks and warnings

- Backend unit: `pytest -q -m 'not integration'` → **278 passed, 12 skipped,
  211 deselected**. Skips: 11 OGC sample absent, 1 rasterio absent.
- Backend integration: `pytest -q tests/integration` → **211 passed** (46 s).
- Frontend: `npm test -- --run` → **29 passed**; `npm run typecheck` and
  `npm run build` exit 0.
- One existing warning: `RuntimeWarning: invalid value encountered in subtract`
  at `raster_ops.py:132` from an existing infinity test; it is not a failure and
  was not introduced by Mission 018.
- Local host pytest needs `.env` moved aside because compose-only keys are
  rejected by the strict settings model.
- `cargo` is not installed on this host, so `cargo test` and `cargo clippy` were
  not run locally. The GitHub Actions Rust job is unchanged.

## 9. Documentation, CI and remaining limits

Updated: `docs/vector-processing.md` (staging error code, polygon length,
invalid-input refusal, MVT buffer/filter, demo scope, limits),
`docs/capability-matrix.md`, `README.md`, `docs/verification-tasks.md` (V-219 …),
this report, benchmark evidence and fixture manifest. No new ADR was needed:
the fixes conform to ADR-007, ADR-016 and ADR-017.

GitHub Actions: run **49531107882** on implementation commit `b36e887`
(`https://github.com/razibulbari/TERRAMAP/actions/runs/49531107882`) completed
with conclusion `success`. All five jobs passed: migrations, backend, frontend,
rust, writer-interop. Remote `main` was verified after the push; a
documentation-only follow-up commit triggers its own CI run. Local and CI
Rust checks are both recorded: local `cargo` was absent, the GitHub Rust job
passed.

Remaining limits (open):
- 500 000-feature profile not re-run in this baseline (V-203/V-234).
- Rust extension is not installed in the runtime Docker image; local Rust
  toolchain absent (V-234).
- Raster georeferencing supports only the affine GeoTIFF tags; ModelTransformation
  is unsupported; only four raster operations exist (`summary_statistics`,
  `masked_statistics`, `range_mask`, `window_extract`).
- Geodesic buffer is a polygonal approximation of a circle; error depends on the
  segment count (16 segments in the demo).
- Real datasets and licences, human screen-reader audit, PMTiles, S3/MinIO and
  STAC remain open as recorded in `docs/verification-tasks.md`.
