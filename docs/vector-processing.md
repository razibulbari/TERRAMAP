# Vector processing (Missions 015, 016 and 018)

This document describes the vector subsystem: how a raw vector asset becomes a
staged PostGIS source, how it is validated, queried, joined and processed, and
how a result becomes a derived product, a dataset-version asset and a map layer.
PostGIS is the only geometry engine. GDAL, Fiona and GeoParquet are not used.

Related records: ADR-016, `docs/processing-pipeline.md` (ADR-014),
`docs/version-integration.md` (ADR-015), `docs/quality/mission-015-report.md`.

## 1. Architecture

```
raw asset (bronze, immutable)
    │  POST /api/v1/vector/sources
    ▼
vector_source ──1:n── vector_source_feature (geometry, properties)
    │  POST /api/v1/vector/validation
    ▼
validation report (findings, no repair)
    │  POST /api/v1/vector/jobs  (vector_process)
    ▼
processing worker ──► PostGIS expression ──► GeoJSON artifact (derived_product)
    │                                            │
    │  POST /api/v1/vector/queries|joins         │ adopt (Mission 014)
    ▼                                            ▼
feature pages                            derived asset in a draft version
                                                 │ validate, publish
                                                 ▼
                                          layer.asset_id ──► /layers/{slug}/data
```

Modules: `app/modules/vector/` (`sources`, `validation`, `queries`, `joins`,
`operations`, `measurement`, `runner`, `service`, `demo`), migration 0017
(tables) and 0018 (`layer.asset_id`, `postgis` backend), `app/api/v1/vector.py`,
`app/modules/mapping/service.py` (layer data), `frontend/src/features/vector/`
and `frontend/src/features/demo/`.

## 2. Ingestion and staging

Supported formats are GeoJSON (`FeatureCollection`) and GeoPackage (the base
`features` table). A GeoPackage with more than one layer requires `layer`; the
request names it explicitly and the staged source records it. Nothing is
transformed, repaired or guessed.

Checks before a row is written:

- the asset is a registered raw asset and its bytes hash to the asset SHA-256;
- the CRS is declared in the file header, a `crs` member, or the asset row with a
  recognised declaration; otherwise staging is refused with `CRS_UNKNOWN`.
  EPSG:4326 is never assumed;
- feature IDs are strings, at most 120 characters; attributes are capped at 200
  columns;
- coordinates are two-dimensional. A Z or M geometry is refused rather than
  flattened.

Staging writes `vector_source` (one per asset and layer) and
`vector_source_feature` rows in batches of
`TERRAMAP_VECTOR_STAGING_BATCH_SIZE` (default 1 000), in source order. Each
feature has a stable `feature_ref`, a JSONB `properties` document and
`geom geometry(Geometry, 4326)`. Database constraints require `ST_SRID(geom) > 0`
and `ST_NDims(geom) = 2`.

Re-staging the same asset returns the existing source (`already_staged: true`).
A different checksum under the same source is a conflict. If staging stops
halfway, the `staging` row remains and is discarded; the source asset is
untouched. The source list and detail are filtered by effective
`internal_analysis`; a source the caller cannot read returns 404.

## 3. PostGIS schema

| Table | Purpose | Key constraints |
|---|---|---|
| `vector_source` | one staged layer | unique `(asset_id, layer_name)`, CRS, feature count, geometry types, attribute schema, dimensions, source checksum, spatial index flag |
| `vector_source_feature` | one feature | FK source, `feature_ref`, JSONB properties, GiST on `geom`, SRID > 0, 2-D, unique `(source_id, feature_ref)` |
| `vector_profile` | column profile | one per asset, typed columns, null counts, min/max, sample values |
| `derived_product` | job output | `kind = 'vector'`, feature count, geometry types, CRS, checksum, storage key |
| `layer.asset_id` | rendered asset | nullable; a staged source or an adopted derived asset |

Indexes: GiST `ix_vector_source_feature_geom`, GIN
`ix_vector_source_feature_properties`, btree `(source_id, feature_ref)`.
Staging and validation never drop or rebuild these indexes.

## 4. Validation and repair

`POST /vector/validation` runs bounded PostGIS queries (no Python loop) and
stores findings on the source. Rule codes:

| Code | Meaning |
|---|---|
| `VECTOR_SOURCE_PRESENT` | the staged source exists |
| `VECTOR_CRS_IDENTIFIED` | the source has a positive, identified SRID |
| `VECTOR_FEATURE_COUNT` | the source has features |
| `VECTOR_GEOM_NON_EMPTY` | no empty geometry |
| `VECTOR_GEOM_VALID` | `ST_IsValid`; up to 50 `ST_IsValidReason` samples |
| `VECTOR_GEOM_SRID_MATCH` | every geometry matches the source SRID |
| `VECTOR_GEOM_DIMENSION` | every geometry is 2-D |
| `VECTOR_GEOM_TYPE_MIXED` | geometry families present; mixed families are reported, not changed |
| `VECTOR_FEATURE_REF_UNIQUE` | no duplicate feature reference |
| `VECTOR_ATTRIBUTE_SCHEMA` | the recorded schema matches the stored properties |

Validation is read-only and never repairs. `repair_geometry` is the one
operation that repairs: it runs `ST_MakeValid` (optionally extracting one
family), drops empty results and records, for every change, the source feature
reference, before/after checksum, geometry type change, dimension change,
operation version and validation result. A repaired product is a new derived
product; the staged source is unchanged.

## 5. Operations

`GET /vector/operations` returns the declaration of each operation: parameters,
output geometry, CRS requirement, unit, precision, dimensionality, invalid-input
behaviour and empty-result behaviour. Summary:

| Operation | Output | CRS / unit |
|---|---|---|
| `area` | result | projected unit or m² (geodesic) |
| `buffer` | features | projected only, distance in CRS linear unit |
| `buffer_geodesic` | features | EPSG:4326 only, distance in metres via geography |
| `clip` | features | selection; geometry unchanged |
| `count_within` | result | count |
| `difference` | features | source CRS, overlay in the same CRS |
| `distance` | result | projected unit or metres (geodesic) |
| `intersection` | features | source CRS, overlay in the same CRS |
| `length` | result | projected unit or metres (geodesic); polygons use perimeter |
| `repair_geometry` | features | source CRS; `ST_MakeValid` |
| `simplify` | features | projected only, tolerance in CRS linear unit |
| `symmetric_difference` | features | source CRS |
| `union` | features | source CRS; optional overlay selects input |

Feature-producing operations write a GeoJSON artifact and a `derived_product`
row with the source and output SHA-256, operation/version, parameters, backend
(`postgis`), software versions, CRS, feature counts, geometry types, dropped
empty geometries and validation. `intersection` and `clip` filter features that
do not meet the overlay; `difference` keeps non-overlapping features unchanged.

Mission 018 enforcement: `area`, `length`, `distance` and `simplify` refuse any
source containing invalid geometry with `VECTOR_GEOMETRY_INVALID` and write no
product; run `repair_geometry` first. `length` measures polygons with
`ST_Perimeter` (perimeter) and lines with `ST_Length`; the old zero result for
polygons is fixed. Analytic tests and tolerances are in
`docs/quality/mission-018-report.md`.

## 6. CRS and measurement rules

`measurement.measurement_plan` decides the mode before SQL is built:

- a projected, identified CRS gives planar measurements in its linear unit;
- EPSG:4326 gives geodesic measurements through PostGIS `geography` (metres and
  square metres);
- any other geographic CRS is refused until an explicit transformation exists;
- an unknown, zero or missing SRID is refused;
- `buffer` and `simplify` require a projected CRS; `buffer_geodesic` requires
  EPSG:4326.

The result always names the CRS, mode, linear unit and area unit. A missing CRS
is never filled with EPSG:4326. No operation transforms coordinates. A source in
another CRS must be reprojected by a separate, explicit step before it can be
joined, overlaid or rendered.

## 7. Spatial queries

`POST /vector/queries`:

- filters: attribute equality/comparison, range, null/not-null, text; each
  column is validated against the source schema and bound as `properties ->> :k`;
- `bbox`: an envelope predicate using the GiST index;
- `relation`: one spatial predicate against an overlay geometry in the source CRS;
- `sort`: named, typed keys with stable tie-breaking by feature id;
- `limit`/`offset`: bounded pagination, `limit` at most
  `TERRAMAP_VECTOR_QUERY_MAX_FEATURES` (1 000) and total offset bounded;
- timeout: `TERRAMAP_VECTOR_QUERY_TIMEOUT_MS` (5 000) per statement;
- `include_geometry` lets a client page attributes without geometry.

Property names are never interpolated into SQL. Quotes, spaces, punctuation,
Unicode, reserved words and SQL fragments are accepted as ordinary strings or
refused by schema validation; the integration suite tests injection attempts.

## 8. Spatial joins

`POST /vector/joins` with `intersects`, `within` or `nearest`:

- both sources must have the same SRID; a mismatch is refused, never
  transformed;
- `nearest` returns exactly one target per source, smallest distance first, ties
  broken by target staging id, so the result is deterministic;
- up to three attribute equality matches; names are bound values;
- pair limit `TERRAMAP_VECTOR_JOIN_MAX_PAIRS` (1 000), ordered by
  `(source id, target id)`, with timeout protection;
- empty or invalid geometry is handled by PostGIS and reported; a join never
  repairs.

## 9. Job lifecycle

`POST /vector/jobs` requires `job:create` and `internal_analysis`, validates the
operation and parameters, and inserts a `job` of type `vector_process` with the
source, operation, parameters and overlay CRS. The worker claims it with
`FOR UPDATE SKIP LOCKED`, records a `job_run`, reports progress and sets
`succeeded` or `failed` with a stable error code. `POST
/vector/jobs/{id}/cancel` requests cancellation; a cancelled job writes no
product. Failed jobs retry up to `max_attempts`; `recover_stale` requeues an
expired lock or fails an exhausted job. A succeeded job is never executed twice.

## 10. Provenance and adoption

Every derived product records its job, source asset and source checksum,
operation and version, parameters, backend and software versions, output
checksum and size, CRS, feature count, geometry types and validation. Adoption
(Mission 014) is the only way a product enters a dataset version: destination
must be `draft`, CRS must match, the artifact must read back with the recorded
checksum, and adoption writes a separate `derived` asset plus `derived_adoption`
and an audit event. Repeating the adoption returns the same asset. The source
asset and bronze object are never modified.

## 11. Map-layer delivery

`GET /layers/{slug}/data` serves:

1. a staged source layer from `vector_source_feature` (stored order, up to
   5 000 features, `truncated` when more exist);
2. a verified derived GeoJSON artifact after re-hashing it;
3. an explicit refusal when the layer has no renderable path.

The response includes `origin` (`staged_source` or `derived_product`),
`operation`, `feature_count`, `truncated`, `validation` and `asset_sha256`.
Only EPSG:4326 is renderable (MapLibre's coordinate system); no server-side
reprojection is implied. The client draws what the API returns; it never
computes geometry.

## 12. Authorization and licence behaviour

| Route | Permission |
|---|---|
| `GET /vector/operations` | `analysis:run` |
| `POST /vector/sources` | `analysis:run` + `internal_analysis` + CSRF |
| `GET /vector/sources`, `/sources/{id}` | `analysis:run` + effective `internal_analysis`; 404 when denied |
| `POST /vector/validation`, `/queries`, `/joins` | `analysis:run` + `internal_analysis`; CSRF for validation |
| `POST /vector/jobs`, `/jobs/{id}/cancel` | `job:create` + `internal_analysis` + CSRF |
| `GET /vector/jobs`, `/jobs/{id}` | `analysis:run`; jobs on unreadable sources are hidden or 404 |

Responses never include a storage key or filesystem path. Licence permissions
and version overrides are resolved by the existing policy service; no vector
code widens a permission.

## 13. Synthetic demonstration

`python -m scripts.mission015_demo` (local environment only) rebuilds the Aster
Vale dataset at 20° E 60° N: 4 zones, 2 waterways, 13 observation sites,
30 parcels and an invalid-geometry fixture, all generated deterministically;
Mission 016 adds 20 000 points, 120 complex polygons and 40 long lines, for eight
staged sources. It stages and validates all eight sources, runs five jobs
(`union`, `intersection`, `difference`, `buffer_geodesic` at 300 m,
`repair_geometry`), adopts the five products into one draft version, validates
and publishes it, and creates 12 non-public layers (the three large sources use
on-demand MVT). The Mission 018 overlays are distinct: intersection clips parcels
to `(20.028, 60.012)–(20.040, 60.030)` and difference removes
`(20.001, 60.001)–(20.016, 60.039)`; the earlier complementary overlays produced
two mathematically identical outputs. `docs/quality/mission-018-fixtures.json`
records the SHA-256, size, count and geometry types of the eight deterministic
fixtures. The licence `SYNTH-ASTER-VALE-1.0` allows internal view and analysis
only. The frontend page is labelled
**TERRAMAP — Synthetic GIS Demonstration** and shows the persistent warning
about synthetic data.

## 14. Limitations

- GeoPackage support reads the base `features` table only; no styles, metadata
  tables or automatic multi-layer discovery.
- No reprojection. Geographic sources other than EPSG:4326 cannot be measured
  geodesically, joined with another CRS or rendered.
- Z and M geometry is refused, not converted.
- Small layers use the GeoJSON development path capped at 5 000 features; large
  staged sources use on-demand MVT tiles. PMTiles archive delivery is deferred
  (ADR-018).
- `nearest` joins evaluate a distance search per source feature; at 100 000
  features the measurement is bounded by the pair limit and the statement
  timeout, not by a precomputed index structure.
- Repair uses `ST_MakeValid` only. It is auditable but not a scientific
  endorsement of the repaired shape.
- The 200 000-feature threshold (V-10) remains provisional and per operation;
  Mission 016 measures up to 500 000 synthetic features and Mission 018
  re-baselines 1 000 to 200 000 (`docs/quality/mission-018-bench.json`).
- Vector job throughput and memory are measured for one worker; concurrency
  limits are those of the Mission 013 worker.

---

# Part II — Mission 016: performance and scalable delivery

Mission 018 correctness fixes to this subsystem (invalid-input refusal, polygon
perimeter length, tile buffer/null filtering) are recorded in
`docs/quality/mission-018-report.md` and `docs/verification-tasks.md` (V-219 …).

Mission 016 keeps every Mission 015 guarantee and adds measured performance
work, a reproducible benchmark, server-rendered vector tiles, feature
inspection through the real API, and an evidence-based decision on PMTiles.
Related records: ADR-017 (vector tile delivery), ADR-018 (PMTiles deferral),
`docs/quality/mission-016-report.md`,
`docs/quality/mission-016-plans.json`,
`docs/quality/mission-016-bench.json`,
`docs/quality/mission-016-bench-report.md`,
`docs/quality/mission-016-browser.json`.

## 19. The 100 000-feature join: root cause and fix

### 19.1 What was measured

`backend/scripts/mission016_plan_analysis.py` reproduces the Mission 015 join on
the staged 100 000-point source and captures `EXPLAIN (ANALYZE, BUFFERS)` for the
count, the ordered page, and the alternatives. The output is
`docs/quality/mission-016-plans.json`.

Finding: the join SQL was not the problem. With statistics present, the same
query ran in about 9 ms and used a nested loop with
`Index Scan using ix_vector_source_feature_geom` on the point side and
`Index Scan using ix_vector_source_feature_source` on the 16-polygon side. The
bounding-box test was evaluated by the GiST index, the exact `ST_Intersects`
predicate ran on the candidates, and the estimate was within a factor of two.

The problem was the planner's input. Mission 015 ran the join immediately after
bulk staging, and nothing had ever run `ANALYZE` on `vector_source_feature`. A
controlled reproduction on a copy of the table with the same indexes and no
statistics produced a different plan: a parallel sequential/index scan over the
whole table with a bitmap index probe per source row, and a count that took
about 2 790 ms instead of 9 ms. On the slower 200 000-row state, or with the
parallel workers busy, that plan crosses the 5 000 ms guard. The recorded
timeout was therefore a **statistics** failure, not a predicate or index failure.

The reported estimate at 100 000 rows was 436 pairs against 30 704 actual pairs,
which is the same signal: the planner had no usable distribution.

### 19.2 The fix

1. Staging runs `ANALYZE vector_source_feature` after the last batch insert. The
   cost is small compared with the insert and it makes later plans stable.
2. The join adds an explicit bounding-box prefilter `t.geom && s.geom` before the
   exact predicate. For `intersects` and `within` the box is a superset of the
   exact result, so the exact predicate still decides every row and the answer is
   unchanged; the index now does the narrowing on both sides.
3. The join counts candidate pairs with the box alone before exact evaluation.
   Above `TERRAMAP_VECTOR_JOIN_MAX_CANDIDATES` (default 2 000 000) it refuses with
   `VECTOR_JOIN_CANDIDATE_LIMIT` and names the limit. The join response now
   reports `candidate_pairs` next to `total`.
4. The timeout message says it is a **time** limit and that the database work was
   cancelled. It is still `VECTOR_QUERY_TIMEOUT`, HTTP 504, and it is not raised
   to make a benchmark pass.

Before and after, on the same 100 000-point source and the same 16-polygon target:

| Measurement | Mission 015 (no statistics) | Mission 016 (statistics + box prefilter) |
| --- | --- | --- |
| Count / ordered page | about 2 790 ms for the equivalent no-statistics plan | 9.3 ms count, 9.0 ms page |
| Plan | parallel scan with bitmap probe per row | nested loop, GiST index scan, 16 outer rows |
| Outcome | timeout at 5 000 ms in the 015 benchmark | 40 ms for the whole service call, 30 704 pairs |

These are wall-clock values from one machine; the JSON records the machine and
database versions.

## 20. Benchmark framework

`backend/scripts/mission016_bench.py` generates deterministic synthetic data and
measures staging, validation, attribute filtering, bounding-box queries, page
retrieval, intersects joins, nearest joins, tile rendering, and the query plan,
at 1 000 / 10 000 / 100 000 / 200 000 / 500 000 features.

Profiles: points with simple attributes, points with dense attributes, simple
polygons, complex 64-vertex polygons, and long lines. Not every geometry is
equally complex, and each profile is reported separately.

Every latency is a median and p95 over repeats. The first execution after
`ANALYZE` is recorded as `first_ms` and labelled statement-cold; the
operating-system cache is not reset, and the report says so. Each result is
compared with absolute, documented ceilings in the JSON
(`config.ceiling_ms`); a result above a ceiling appears in `failures` rather than
being suppressed.

Run it with:

```
TERRAMAP_ENVIRONMENT=local python -m scripts.mission016_bench
```

The JSON and a generated Markdown table land in `docs/quality/`.

## 21. Vector tile delivery

A layer with `tile_mode = 'on_demand'` and a staged source is served as MVT:

```
GET /api/v1/layers/{slug}/tiles/{z}/{x}/{y}.mvt
```

`app/modules/vector/tiles.py` builds one SQL statement:

- `ST_TileEnvelope(z, x, y)` gives the Web Mercator tile;
- the tile envelope is expanded by the configured buffer, transformed to the
  source SRID, and used in the index filter `geom && source_envelope` so
  features that only touch the tile buffer are not dropped;
- `ST_AsMVTGeom(ST_Transform(geom, 3857), envelope, extent, buffer, TRUE)` clips
  and quantises; rows where the result is `NULL` are removed before the stable
  `ORDER BY` and `LIMIT`, and only kept rows are counted;
- `ST_AsMVT(row, layer_name, extent, 'geom')` encodes the tile.

Configuration: `TERRAMAP_VECTOR_TILE_EXTENT` (4 096),
`TERRAMAP_VECTOR_TILE_BUFFER` (64),
`TERRAMAP_VECTOR_TILE_MAX_FEATURES` (20 000), and
`TERRAMAP_VECTOR_TILE_PUBLIC_MAX_AGE_SECONDS` (3 600).

The response reports `X-Tile-Features`, `X-Tile-Truncated`, `X-Tile-Zoom-Range`
and `Server-Timing: tile;dur=…`. An empty tile is `404` with `X-Tile-Features: 0`:
MapLibre reads a 404 tile as empty, and reports a 204 as a load error, which
showed as a failure for every tile outside the data extent. An invalid coordinate is
`TILE_COORDINATES_INVALID` (422); a zoom outside the layer range is
`TILE_ZOOM_OUT_OF_RANGE` (422).

Attribute projection is bounded to 12 columns, and a column name is pasted into
SQL only after it passes `^[A-Za-z_][A-Za-z0-9_]{0,40}$`. Every value and every
JSON key is a bind parameter. A numeric attribute stays a number in the tile.

Tiles are display copies: clipped, quantised and in EPSG:3857. They are never
used as analytical geometry and are never written into a derived product.

## 22. Delivery-mode selection

| Condition | Delivery | Endpoint |
| --- | --- | --- |
| Small vector layer, feature inspection, derived artifact | GeoJSON | `/layers/{slug}/data` |
| Large staged source, exploratory view | On-demand MVT | `/layers/{slug}/tiles/{z}/{x}/{y}.mvt` |
| `pmtiles` layer | None (deferred, ADR-018) | — |
| Raster layer | Separate raster path (not implemented) | — |

The backend sets `source.type`; the client does not choose. The GeoJSON route
keeps a 5 000-feature cap and reports `truncated: true`.

## 23. Feature inspection and accessibility

- A map click collects **every** feature at that point, de-duplicated by layer
  and `feature_ref`, and shows a chooser when more than one exists.
- The inspector reads `GET /api/v1/layers/{slug}/features/{feature_ref}`, the
  authoritative staged or adopted record. For a tiled layer this is explicitly
  not the tile feature; the response says so in `note` and `origin`.
- The **Feature list** panel is the non-map alternative: it lists up to 50
  features of the selected layer inside the current view, as buttons. A keyboard
  or screen-reader user can select one, and the same inspector opens.
- The selected feature is drawn with a dedicated outline layer, and the map fits
  its extent.

The browser check records axe results. A tile feature's tags are not treated as
the full record: the attribute name that fails the identifier pattern is absent
from the tile and present in the feature-detail response, and a test asserts both.

## 24. Cache and invalidation

The tile route resolves the layer (published, dataset, licence) before it renders
or looks at a cache validator. Then:

- internal response: `Cache-Control: private, no-store`, `Vary: Cookie`, no ETag;
- public immutable layer: `Cache-Control: public, max-age=…, immutable`, an ETag
  over (layer slug, source SHA-256, version label, z/x/y), and `304` for a
  matching `If-None-Match`.

A superseded or withdrawn layer stops being listed and its route returns 404,
so a stale public cache entry cannot be used to bypass the permission check: the
check runs on every request. No shared cache is allowed to hold an authenticated
response.

## 25. Limits and unsupported operations

- PMTiles delivery: deferred (ADR-018). The `pmtiles` source type exists and is
  refused with `PMTILES_DELIVERY_DEFERRED`.
- Raster COG delivery: unchanged, `RASTER_SERVING_NOT_IMPLEMENTED`.
- Only EPSG:4326 sources are renderable and tileable. Another CRS is refused, not
  reprojected.
- Antimeridian tiles are not special-cased.
- Tile attributes are capped at 12 safe columns; the rest are available through
  the feature-detail route.
- A tile that reaches the feature cap is truncated and says so.
- A vector source larger than the candidate-pair budget is refused by the join,
  with the limit named.

