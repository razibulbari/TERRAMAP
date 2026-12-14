# Mission 013 quality report — unified raster processing pipeline

Date: 2026-12-13. Synthetic data only. No real geographic dataset was read,
downloaded or published.

## What was delivered

1. **Unified interface** — `processing/interface.py` opens an asset through the
   storage contract without copying it, exposes CRS, dimensions, bands, NoData,
   overviews, and reads bounded windows through Mission 011's decoder.
2. **Job lifecycle** — migration 0015 extends the existing `job`/`job_run` tables
   with `cancelling`, progress, backend, ownership locks, retry budget and
   completion, and a trigger that makes terminal states immutable outside an
   explicit operator correction. `derived_product` and its lineage edges are new.
3. **Windowed orchestration** — block-aligned windows, a validated window size,
   a memory budget, clipped edge windows, per-window cancellation checks, and
   no child writes until the output is complete.
4. **Operations** — `summary_statistics`, `masked_statistics`, `range_mask`,
   `window_extract`, each with a declared contract and explicit failure modes.
5. **Derived products** — temporary file → final derived key → read-back
   validation → product + lineage + job success in one transaction. Products are
   draft, unpublished, and never assets.
6. **Worker and recovery** — CLI worker, `FOR UPDATE SKIP LOCKED` claiming,
   stale-lock recovery, retry policy, temporary-file cleanup, health counts.
7. **API** — authenticated endpoints with role, ownership, CSRF and licence
   checks; no storage keys or paths in responses.
8. **Frontend** — a Processing section with a real creation form, job list,
   polling while active, detail, progress, failure details, cancellation and
   derived summary. Strictly API data.
9. **Tests** — new unit tests for windows, writer, operations and the streaming
   input; 23 new integration tests covering the lifecycle, cancellation, retry,
   duplicate execution, stale recovery, concurrency, authorisation, licence
   denial, backend parity and the API.
10. **Evidence** — ADR-014, `docs/processing-pipeline.md`, this report and
    `docs/quality/mission-013-bench.json`.

## Verification performed

- Backend: **376 passed, 12 skipped** with PostgreSQL 16.10 + PostGIS 3.7 on
  `127.0.0.1:55432`. The skips are the absent OGC GeoPackage sample (12) and the
  optional `rasterio` cross-check of the writer (1 of the 12).
- New processing integration suite: **23 passed**, no skips (Rust was available,
  so the backend-parity test ran).
- Frontend: `tsc --noEmit` and `vite build` pass, and the Processing page was
  exercised in Chromium against the live API (screenshot
  `docs/quality/mission-013-processing-page.png`).
- Alembic: 0014 → 0015 applied on a fresh database; `test_schema.py` sees
  `derived_product` and head `0015`.

The reference-data seed (`python -m app.seed`) and the EPSG rows had to be
present for the pre-existing integration tests; that is environment setup, not
a code change. The processing suite creates its own CRS row for EPSG:32646.

## Performance (synthetic 48 MB, 4000 × 3000, two-band uint16)

From `docs/quality/mission-013-bench.json`, one warm run per operation:

| Operation | Backend | Duration | Windows | Bytes read | Peak traced | Output |
|---|---|---|---|---|---|---|
| Summary statistics | NumPy | 720.1 ms | 12 | 48.0 MB | 30.9 MB | — |
| Summary statistics | Rust | 477.6 ms | 12 | 48.0 MB | 16.6 MB | — |
| Masked statistics | NumPy | 287.8 ms | 12 | 48.0 MB | 17.5 MB | — |
| Range mask | NumPy | 274.7 ms | 12 | 52.1 MB | 14.6 MB | 12.0 MB |
| Window extract 512² | NumPy | 53.4 ms | 2 | 24.6 MB | 13.6 MB | 1.0 MB |

Rust is 1.51× faster end to end for whole-raster statistics on this input, and
uses less traced memory. It remains opt-in; NumPy stays the default and the
reference. A single small window is still decode-bound (Mission 012), so the
crate is not the default.

The first implementation read 384 MB for the same statistics job because a
square window re-decoded every full-width strip. Aligning windows to the source
block grid removed that amplification; the numbers above are after the fix and
are reproducible with `backend/scripts/mission013_bench.py`.

## Defects found and fixed during the mission

1. **Writer strip consistency.** The writer's `RowsPerStrip` did not match the
   block sizes the mask operation wrote, producing a file the reader (and any
   TIFF reader) would misread at larger block heights. The spec now takes the
   strip height from the operation, and read-back validation caught it.
2. **Retry of deterministic faults.** An out-of-bounds extraction was retried
   three times before failing. Data and parameter faults now fail immediately;
   storage and internal faults keep the retry budget.
3. **Stale session re-execution.** Calling the runner twice on a job whose
   output already existed attempted a second insert. The runner now checks for
   an existing product and reconciles the job to `succeeded`.

## Limits, measured or by design

- No compression, tiling or BigTIFF in derived outputs.
- Overviews are used only when the caller names a level; raster outputs refuse
  non-zero levels instead of resampling.
- Derived products cannot be adopted into a dataset version yet.
- The writer has no independent GDAL comparison in this environment because
  `rasterio` is not installed in the project venv (the test skips). The reader
  comparison from Mission 011 and the writer round-trip tests still run.
- The worker polls; latency up to the poll interval.
- Terminal-state immutability is enforced by a trigger; an operator override is
  deliberately a session setting, not an API.

## Acceptance criteria

| Criterion | Evidence |
|---|---|
| A synthetic raster completes the workflow | Integration tests run stats, mask and extract to `succeeded` with real outputs |
| Processing is windowed | 12 windows on 4000 × 3000; bytes read equals the file, never more |
| Job states persist | Status, progress, timestamps, attempts and per-run rows asserted |
| Cancellation and interruption are safe | Queued and running cancellation tests; no output key after cancel |
| Retries do not duplicate outputs | Storage-failure retry test: one product, two runs; duplicate-execution test |
| Sources stay immutable | Bronze SHA-256 before/after compared; storage refuses bronze overwrite/delete |
| Derived provenance is complete | Product row plus lineage asserted field by field |
| Backend choice is explicit | Jobs record `numpy`/`rust`; Rust parity test; missing-extension refusal test |
| API authorisation is enforced | Anonymous 401, analyst 403, other curator 404, owner 201/200, CSRF 403 |
| Frontend reflects real state | Page read the real endpoints in a browser: four real jobs, one cancelled, a succeeded derived output with its SHA-256 and validation. `docs/quality/mission-013-processing-page.png` |
| Missions 009–012 intact | Full suite: 376 passed |
| No incomplete output is success | Validation on read-back; failure/cancel delete the key and leave no row |
| Unsupported operations fail | Unknown operation, bad parameters, missing CRS, unsupported dtype, out-of-bounds window |
| No real data or licence change | Synthetic fixtures only; licence and publication gates untouched |

## Open items

- A CI job for the processing integration suite (V-147).
- Derived-product adoption (follow-up mission).
- Writer GDAL cross-check when `rasterio` is available (V-145).
- Load at the concurrency limit (V-136).
