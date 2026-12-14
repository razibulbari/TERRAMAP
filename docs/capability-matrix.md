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
| On-demand MVT vector tiles with authorization and cache policy | Mission 016; `test_vector_tiles` (17 tests) |
| Synthetic Aster Vale demonstration map (12 layers, 5 jobs) | Mission 015/016; `frontend/scripts/check-demo.mjs` (0 axe violations) |
| Concurrency 1/2/4/8 users with zero errors | Mission 017; `docs/quality/mission-017-concurrency.json` |
| Backup and restore in a disposable environment | Mission 017; `docs/quality/` fingerprints (12 layers, 13 objects, 48 tiles identical) |

## Implemented but partially verified

| Capability | Gap |
|---|---|
| Attribute filters at 500 000 features | 733 ms p95, scan over JSONB (V-203) |
| Staging memory and time at 500 000 features | 753 MB peak, 280.7 s (V-203) |
| Rust accelerator | Optional, off by default; not exercised in CI |
| Accessibility (automated) | axe 0 violations on the demo workspace; no human screen-reader audit (V-32) |
| CI execution | Workflow authored and run locally with `TERRAMAP_ENVIRONMENT=ci`; not run on a GitHub runner |

## Experimental

| Capability | Note |
|---|---|
| Writer interoperability (GDAL/Rasterio read-back) | Evaluation only; GDAL and Rasterio are not adopted (ADR-011) |
| COG read access | Partial; range and windowed reading open (V-77) |

## Deferred

| Capability | Decision |
|---|---|
| PMTiles archive delivery | ADR-018; no eligible public layer, no verified byte-range backend (V-204) |
| S3 and MinIO storage adapters | V-09 open |
| STAC generation | V-12, V-13 open |
| Rasterio/GDAL adoption | Adoption triggers named in ADR-011 |

## Unsupported

| Capability | Reason |
|---|---|
| Real datasets and licence approval | V-01 to V-08 open; ADM-01 quarantined |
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