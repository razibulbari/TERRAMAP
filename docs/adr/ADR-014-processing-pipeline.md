# ADR-014 — Unified raster processing pipeline

- **Status:** Accepted (Mission 013)
- **Date:** 2026-12-13
- **Builds on:** ADR-011 (no GDAL dependency), ADR-012 (pixel access), ADR-013
  (opt-in Rust accelerator)
- **Evidence:** `docs/processing-pipeline.md`,
  `docs/quality/mission-013-bench.json`,
  `docs/quality/mission-013-report.md`

## Context

By Mission 012 TERRAMAP could inspect a raster, decode arbitrary windows from a
local file or over HTTP, compute NoData-aware statistics, evaluate masks, and
optionally run the same statistics in Rust. None of this was reachable from the
API, none of it was durable, and nothing recorded where a derived raster came
from.

Mission 013 had to connect those pieces without forking the ingestion
architecture. The decisions below are the ones a reviewer must be able to find
later.

## Decisions

### 1. Extend the existing `job` table; do not add a second job system

Migration 0009 already created `job`, `job_run` and `lineage` with status,
attempts, idempotency key, per-run errors and the graph edges. Migration 0015
adds the processing columns (`operation`, `input_asset_id`, `backend`,
`progress`, `started_at`, `finished_at`, lock columns, `result`) and the
`cancelling` state, plus the `raster_process` job type.

Alternatives were a new `processing_job` table (duplicates lifecycle policy and
lineage) and an external queue such as Celery/Redis (a second state store, a new
service, and the mission forbids microservices and distributed queues).

A trigger keeps terminal states immutable. Moving a job out of
`succeeded`/`failed`/`cancelled`, or changing its `finished_at` or `result`,
raises unless an operator sets `terramap.job_correction = on`. That is the
documented administrative correction mechanism, not a normal code path.

### 2. A worker process, not a queue

`python -m app.modules.processing.worker` claims queued jobs with
`SELECT … FOR UPDATE SKIP LOCKED`, sets a lock holder and an expiry, and runs the
operation. Several workers therefore run safely on one database. Concurrency is
`TERRAMAP_PROCESSING_MAX_CONCURRENT_JOBS`.

This keeps one source of truth. The cost is polling latency (`--poll`, default
2 s) and the obligation to handle stale locks, which `recover_stale` does: an
expired lock puts the job back in the queue, fails it when retries are
exhausted, and completes it if the output was already registered.

### 3. Derived outputs are not assets

`derived_product` is a new table. A derived output has a parent asset, an
operation and version, normalised parameters, backend, software versions, CRS,
NoData, dtype, dimensions, SHA-256, storage key and validation results. It is
`draft`, and it grants nothing: permissions are never inherited from the source
asset, and no publication path reads this table.

Reusing `asset` was rejected because an asset is always a member of a dataset
version, needs a unique checksum, and participates in publication and bronze
immutability. Writing a derived file as an asset would have required weakening
those rules or inventing a version.

### 4. Write derived rasters with a bounded TIFF writer

Mission 011 refused to adopt GDAL. Rather than add a dependency only to write
output, `processing/writer.py` writes uncompressed, little-endian, stripped
GeoTIFF in the operation's dtype. It writes pixel strips first and the directory
last, so memory is one strip. Tags are limited to what the writer can honestly
describe: dimensions, bits, sample format, strip table, pixel scale, tiepoint,
projected GeoKeys, and GDAL NoData. A request outside that set raises.

The trade-offs are accepted and documented: no compression, no BigTIFF, no
tiling, 1–4 bands. A future ADR may adopt a writer library if output size or
file size becomes a problem.

### 5. Windows align to the source block grid

A strip decode produces the whole strip. The first implementation read square
windows and decoded every full-width strip once per column window: 384 MB read
for a 48 MB raster. `window.decode_shape` now picks window rows from the source
block height and widens the columns up to the memory budget, aligned to the
block width. The same statistics run now reads 48 MB. The measured effect is in
`docs/quality/mission-013-bench.json`.

The window is still bounded by `TERRAMAP_PROCESSING_MEMORY_BUDGET_MB` and a
square-window fallback exists for pathological block shapes.

### 6. No reprojection, no invented values

Every operation declares its CRS behaviour; every raster output is written in
the source CRS with the source georeferencing (shifted for an extraction). A
source without a declared EPSG code cannot produce a raster; a source without a
stored origin and pixel size cannot either. Unsupported sample types, levels for
raster outputs, out-of-bounds extraction windows and missing parameters fail
with stable codes; nothing is padded, resampled or guessed.

### 7. NumPy stays the reference; Rust stays opt-in

The backend is chosen at job creation, recorded on the job and the run, and
never switched. A requested `rust` backend without the extension is refused with
`VALIDATION_FAILED` before any pixel work. The existing accelerator is used for
per-window statistics only. Mission 013 measures whole operations, not kernels:
the 48 MB synthetic statistics job took 720 ms on NumPy and 478 ms on Rust.

## Consequences

- One queue table, one worker binary to deploy, and one lineage graph.
- Derived products need an explicit adoption step before they can enter the
  catalogue. That step does not exist yet, by design.
- The writer is simple and auditable, not a general GeoTIFF tool.
- Long-running jobs depend on the lock timeout; an operator must keep the worker
  clock and the database clock close.
- Retries re-run deterministic work; an output is registered only in the
  transaction that also completes the job, and `derived_product.job_id` is
  unique, so a retry cannot create a second product.

## Follow-ups

1. Adopt a derived product into a dataset version through the existing
   registration path (separate mission).
2. Optional compression and tiling in the writer, with a COG layout.
3. Auto-select an overview for statistics when the caller allows it; today the
   level is explicit.
4. A CI job that runs the processing integration suite against PostGIS.
