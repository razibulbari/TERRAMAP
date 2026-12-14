# ADR-016 — Vector processing on PostGIS

- **Status:** Accepted (Mission 015)
- **Date:** 2026-12-14
- **Builds on:** ADR-007 (CRS and datum policy), ADR-008 (licence permissions),
  ADR-014 (processing pipeline), ADR-015 (derived-product adoption)
- **Evidence:** `docs/vector-processing.md`,
  `docs/quality/mission-015-report.md`,
  `docs/quality/mission-015-demo.json`,
  `docs/quality/mission-015-bench.json`,
  `docs/quality/mission-015-browser.json`

## Context

Mission 015 added a vector subsystem: staging, profiles, validation, spatial
queries, joins, operations and jobs. About 4 100 lines existed, but no migration
had been applied, no integration test ran against PostGIS, three authorization
defects were reported, and property names were interpolated into SQL. A
demonstration was required that proved the engine end to end, not a mock.

The existing architecture already had: a job table and worker (ADR-014), a
derived-product and adoption path (ADR-015), a CRS service that refuses unknown
CRS, five licence permissions (ADR-008), and a map-layer API with a MapLibre
client.

## Decisions

### 1. PostGIS is the only geometry engine

Staged geometry lives in `vector_source_feature.geom` (`geometry(Geometry,
4326)` with SRID and 2-D check constraints). Every operation is a PostGIS
expression: `ST_Buffer`, `ST_Intersection`, `ST_Difference`, `ST_Union`,
`ST_MakeValid`, `ST_SimplifyPreserveTopology`, `ST_Area`, `ST_Length`,
`ST_Distance`, `ST_Within`, and `ST_DWithin` for nearest joins.

GDAL, Fiona and GeoParquet were not added. The only Python formats are GeoJSON
and GeoPackage read through the existing ingestion code, and the only geometry
values that enter Python are GeoJSON documents for the map layer API.

### 2. Staging copies, never rewrites, the source

`POST /vector/sources` reads the immutable asset, verifies its SHA-256 against
the asset row, assigns an SRID only from a declaration or a recognised header,
and inserts features in batches. The bronze object is not modified. Re-staging
the same asset returns the existing source (`already_staged: true`); a different
checksum is a conflict. Interrupted staging leaves a `staging` row that can be
discarded and rebuilt.

### 3. Validation and repair are separate and auditable

Validation reports null, empty, invalid and mixed geometry, SRID and dimension
mismatches; it never repairs and never assigns EPSG:4326. `repair_geometry` is an
explicit job that runs `ST_MakeValid`, records the source and output checksums,
the algorithm and version, the feature-level changes, the geometry type change
and the validation result before and after. A repaired product is a derived
product with its own provenance; it is not evidence that the repair was
scientifically neutral.

### 4. Property names are data

Filters, sort keys, profile columns and join attribute keys are validated
against the source's recorded attribute schema and bound as parameters, e.g.
`properties ->> :a0key`. No property name is interpolated into SQL. Unknown or
duplicate keys and reserved words are refused with `VECTOR_QUERY_INVALID`, and
the integration tests drive quotes, spaces, Unicode, SQL fragments and empty
names through the real API.

### 5. Authorization follows the analysis contract

Reading the operation catalogue, sources, a source profile, queries and joins
need `analysis:run` and an effective `internal_analysis` permission for the
source's dataset. A source the caller cannot see returns 404, not 403, so its
existence is not disclosed. Job creation and cancellation need `job:create`
(curator/admin). Every mutation needs CSRF.

### 6. Measurements state their mode and unit

A projected CRS gives planar measurements in the CRS unit. EPSG:4326 gives
geodesic measurements in metres through PostGIS `geography`. Another geographic
CRS is refused until an explicit transformation exists. `buffer` and `simplify`
require a projected CRS; `buffer_geodesic` requires EPSG:4326 and a metre
distance. No code path measures degrees and labels the result as metres.

### 7. Map layers point at the asset they render

Migration 0018 adds `layer.asset_id`. The layer data route serves, in order:

1. a staged source layer from `vector_source_feature` in stored order;
2. a verified derived GeoJSON artifact from storage after checking its SHA-256;
3. nothing, with an explicit `renderable: false` reason.

A layer never recomputes geometry. `origin`, `operation`, `feature_count`,
`validation`, `truncated` and `asset_sha256` are returned so the client can
label the layer honestly. Only EPSG:4326 is renderable until a reprojected
publication exists (ADR-009 stays in force).

### 8. The synthetic demonstration uses the real pipeline

`scripts/mission015_demo.py` writes deterministic fictional GeoJSON near
20° E 60° N, registers it as bronze assets, stages it, validates it, runs five
`vector_process` jobs, adopts the products into one draft version, validates the
version, publishes it and creates nine layers. Every map feature comes from
PostGIS or a verified derived artifact. The licence `SYNTH-ASTER-VALE-1.0`
allows internal view and analysis only; it denies public view, download and
redistribution. The demonstration refuses to run outside
`TERRAMAP_ENVIRONMENT=local`.

### 9. The 200 000-feature threshold stays provisional

The benchmark measures 1 000, 10 000 and 100 000 features, including staging,
validation, indexed queries, joins, overlay, buffer, measurement and artifact
generation, with the PostgreSQL and PostGIS versions and the query plans.
V-10 stays open: the measurements are useful, but they come from one synthetic
machine, not from a production-like dataset.

## Alternatives considered

- **Python geometry library (Shapely/GEOS).** Rejected: a second geometry
  engine, different validity rules and no spatial index.
- **Load features into Python and compute buffers/queries there.** Rejected:
  memory proportional to the dataset, no index use, and measurement semantics
  diverge from PostGIS.
- **Repair during staging.** Rejected: it hides invalid input and changes the
  scientific meaning of the source.
- **Auto-assign EPSG:4326 to unknown data.** Rejected by ADR-007 and by the
  mission constraints.
- **Serve derived layers through the frontend.** Rejected: the client would
  fabricate geometry. The demonstration reads the API only.

## Consequences

- Vector support needs PostGIS in every environment that stages data. CI must
  provide PostgreSQL + PostGIS, not SQLite.
- `layer.asset_id` is nullable so raster layers keep working; mapping tests
  assert both paths.
- GeoPackage ingestion covers the base `features` table only; styles,
  metadata tables and multiple layers need an explicit layer selection.
- Reprojection, Z/M preservation, topology-aware dissolve at scale and vector
  tiles remain open and are listed in `docs/vector-processing.md`.
