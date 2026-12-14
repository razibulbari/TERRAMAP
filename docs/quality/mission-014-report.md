# Mission 014 quality report — version integration and raster publication readiness

Date: 2026-12-13. Synthetic data only. No real geographic dataset was read,
downloaded, licensed or published.

## What was delivered

1. **Adoption workflow** — `derived_adoption` (migration 0016) and
   `catalog/versions.py::adopt_product`. Only a succeeded job and a validated
   draft product enter a draft version whose CRS already matches. The checksum,
   size, TIFF structure, pixels, CRS, NoData, lineage and source asset are
   checked before anything is written.
2. **Version integrity** — draft-only adoption, explicit CRS match, version
   creation with no permissions, and a full revalidation after adoption.
   Published versions refuse adoption, validation and permission changes; the
   database also refuses UPDATE/DELETE and asset changes through
   `trg_published_version_guard` and `trg_asset_version_guard`.
3. **Provenance** — the asset detail joins product, job, source asset/version
   and adoption: operation and version, parameters, backend, software versions,
   source and output checksums, CRS, NoData, timestamps and validation run. The
   records survive supersession; nothing relies on a filename.
4. **Raster validation** — 25 stable `DERIVED_` rules with five verdicts. Missing
   CRS is never inferred and nothing is repaired or reprojected. Findings are
   persisted in `validation_report` with one run id.
5. **Publication readiness** — version validation covers every asset, blocks
   publication on any blocking finding, and `publish_version` now checks the
   latest run only. Readiness checks separate licence, validation, assets and
   internal/public/download/redistribution decisions. A derived asset is still
   not a map layer.
6. **API** — create version, version detail, adopt, validate, latest validation
   and publish-by-id. `version:write`, CSRF, no storage key or path in responses.
7. **Frontend** — a curator-only **Versions** section: dataset/version selection,
   draft creation, adoption, validation, readiness, findings, assets with
   provenance and history. All values come from the API.
8. **Writer interoperability** — Rasterio 1.5.2 / GDAL 3.12.2 read five synthetic
   writer outputs with zero disagreements, and the TERRAMAP reader read files
   written by Rasterio.
9. **CI and load** — the workflow now seeds reference data, runs the full
   integration suite, the load test, Rust tests/clippy and the interop job
   (not executed locally: no GitHub runner).
10. **Tests** — 11 new integration tests (adoption, duplicates, concurrency,
    rollback, tamper, CRS mismatch, failed job, immutability, API) and 2 unit
    tests for the rule namespace. Existing fixtures that seed assets into
    published versions now disable triggers for that insert only.

## Verification performed

- Backend: **389 passed, 12 skipped** on PostgreSQL 16.10 + PostGIS 3.7 at
  `127.0.0.1:55432`. The skips are the absent OGC GeoPackage sample.
- Migration 0015 → 0016 applies cleanly; schema test sees `derived_adoption` and
  head `0016`.
- Frontend: `tsc --noEmit`, `npm run test` and `vite build` pass. The Versions
  page was signed in and opened in Chromium against the live API, showing the
  synthetic v2 with its adopted `range_mask` asset, `valid_with_warnings`
  verdict, 25 findings and the readiness table. Screenshot:
  `docs/quality/mission-014-versions-page.png`.
- Interoperability: `docs/quality/mission-014-writer-interop.json` — 5 cases,
  0 pixel or metadata disagreements, 0 problems in the reverse read.
- Load: `docs/quality/mission-014-load.json` — 14 jobs at the configured limit
  of 2, 21.2 jobs/s, p95 0.124 s, 187.2 MB peak working set, 1.24 MB/s output,
  0 observed lock waiters, one stale lock recovered, the deliberate failure
  failed with `PROCESSING_WINDOW_OUT_OF_BOUNDS`.

## Writer interoperability result

| Case | Pixels | dtype | bands | NoData | CRS | transform |
|---|---|---|---|---|---|---|
| uint8, 1 band | equal | uint8 | 1 | 255 | EPSG:32646 | equal |
| uint16, 2 bands | equal | uint16 | 2 | 65535 | EPSG:32646 | equal |
| float32, 1 band | equal | float32 | 1 | -9999 | EPSG:32646 | equal |
| float32, no NoData | equal | float32 | 1 | none | EPSG:32646 | equal |
| edge strips, 5-row strips | equal | uint8 | 1 | 0 | EPSG:32646 | equal |

Compression is `NONE`; layout is stripped; overview count is zero. These are
documented limits, not a COG claim. Rasterio was installed in an isolated venv
and is not a production dependency.

## Load test environment and limits

- Windows 11, one process with two worker threads, local PostgreSQL and local
  filesystem storage. Synthetic 256 × 256 uint16 source, twelve successful
  `range_mask` jobs, one failing extraction and one abandoned job.
- Throughput is dominated by small synthetic rasters; it is not an estimate for
  large production datasets.
- API timings were sampled after the queue drained, not at peak load.
- Lock-wait sampling is advisory (20 ms).
- Peak working set includes interpreter, NumPy and the driver. Python
  `tracemalloc` shows ~0 MB because the buffers are allocated outside its
  accounting.

## Defects found and fixed

1. **NoData comparison.** The TIFF inspector returns NoData as text; the
   validator compared it with a float and refused a valid artifact. It now
   parses the text explicitly and reports the raw value.
2. **Historical findings blocked publishing.** `publish_version` counted every
   blocking row ever written, so a corrected and revalidated version stayed
   blocked. It now checks the latest run.
3. **Existing fixtures and the new published guard.** Three pre-existing
   integration fixtures seed assets into already published versions. They now
   disable triggers for that fixture insert only; the assertion strength is
   unchanged.
4. **Test output collisions.** `asset.sha256` is unique catalogue-wide, so two
   tests producing identical bytes collided. The tests now vary their
   parameters, which also documents the real behaviour.

## Acceptance criteria

| Criterion | Evidence |
|---|---|
| A completed synthetic product is adopted into a draft version | Integration test and live UI: v2 holds a `range_mask` derived asset |
| Adoption verifies checksums and provenance | `DERIVED_CHECKSUM_MATCH`, size, job, source, lineage and pixel rules; tamper test refuses |
| Duplicate adoption is deterministic | Same version idempotent, another version 409, concurrent test leaves one row |
| Original assets stay immutable | Source checksum unchanged; adoption reads and writes a new row only |
| Published versions cannot be modified | Service 409 plus database trigger errors in tests |
| Unsupported and unverifiable metadata are explicit | Five verdicts, `unsupported`/`unable_to_verify` are blocking, each finding has a code |
| Publication gates stay enforced | Validation passes only with no blocking finding; publish requires approved licence and latest run |
| Permissions are never widened | No permission rows copied; readiness shows separate decisions; existing non-widening tests pass |
| Versions and map layers stay distinct | No layer/tileset row is written; tables untouched |
| Writer agrees with independent readers | 5 cases, 0 disagreements; reverse read passes |
| CI covers backend, integration, Rust | Workflow updated; not executed here |
| Load covers the concurrency limit | 14 jobs at limit 2; report above |
| Synthetic workflow succeeds | Create, process, adopt, validate, readiness in tests and UI |
| Failure leaves no partial state | Rollback test: no adoption, no asset; failed job and invalid artifact blocked |
| No real data, no weakened control | Synthetic fixtures; licence, permission and audit logic unchanged or stricter |
| Full regression | 389 passed, 12 skipped; frontend checks pass |

## Open items

- CI execution must be confirmed on a GitHub runner; the local environment has
  none.
- Validation reads the whole derived artifact to parse its container. A
  header-only path for large artifacts is future work.
- No overviews, compression or tiling in derived outputs, so they are not COGs.
- Adoption is one product per request; no bulk workflow.
- Load numbers are single-host only.
