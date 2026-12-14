# Raster processing pipeline

Mission 013 connects the raster reader, the statistics and mask code, the
optional Rust accelerator, storage and the job tables into one workflow:

```
eligible asset ──▶ job (queued) ──▶ worker claims ──▶ windows ──▶ result and/or output
                                                        │
                                     temporary file ────┘
                                                        ▼
                                       derived_product + lineage (same transaction as
                                       the job's success transition)
```

Nothing here reprojects, resamples or invents a pixel. The pipeline reads
synthetic data in tests only.

## Components

| Path | Responsibility |
|---|---|
| `app/modules/processing/interface.py` | Opens an asset through storage without copying it; exposes CRS, dimensions, bands, NoData, overviews and window reads |
| `app/modules/processing/window.py` | Window bounds, memory-budget shaping, block-aligned decode shape, merged statistics |
| `app/modules/processing/operations.py` | The operation contract: parameters, output, CRS/NoData behaviour, precision, failure conditions |
| `app/modules/processing/writer.py` | Streaming GeoTIFF writer for derived outputs |
| `app/modules/processing/runner.py` | Executes one attempt: windows, progress, cancellation, temporary output, validation, registration |
| `app/modules/processing/worker.py` | Claiming (`FOR UPDATE SKIP LOCKED`), stale-lock recovery, temp cleanup, CLI, health |
| `app/modules/processing/service.py` | Authorisation, eligibility, creation, listing, cancellation, serialisation |
| `app/api/v1/processing.py` | HTTP endpoints |
| migration `0015_processing_pipeline` | Job columns, `cancelling`, terminal guard, `derived_product` |

## Lifecycle

```
queued ──▶ running ──▶ succeeded
  │           │  └───▶ failed        (retry budget exhausted)
  │           ├───▶ cancelling ──▶ cancelled
  └──▶ cancelled (cancel before a worker claimed it)
```

- `job.status` is the only lifecycle authority. Terminal states are immutable
  except through an operator correction (`terramap.job_correction = on`).
- `progress` is 0–100, updated at window boundaries, not a time estimate.
- Each attempt writes a `job_run` row with its own error, backend and metrics.
- A failed attempt with budget left returns the job to `queued`; the next claim
  increments `attempts`. Deterministic data/parameter faults fail immediately.
- The worker holds a lock (`locked_by`, `lock_expires_at`) extended on every
  progress update. An expired lock is recovered: requeued, completed if a
  product exists, or failed when the retry budget is exhausted.

## Operations

| Name | Output | Parameters | Notes |
|---|---|---|---|
| `summary_statistics` | JSON result | `bands`, `level`, `ignore_nodata` | Per band: total, valid, NoData, min, max, mean, population stddev; windows merged with the Chan parallel update |
| `masked_statistics` | JSON result | `band`, `minimum`, `maximum`, `outside`, `level`, `ignore_nodata` | Statistics for the selected pixels and the excluded count; NoData/NaN are never selected |
| `range_mask` | uint8 GeoTIFF | `band`, `minimum`, `maximum`, `outside` | 1 selected, 0 not selected, 255 NoData/NaN; source CRS, no reprojection |
| `window_extract` | GeoTIFF, source dtype | `column`, `row`, `width`, `height`, `level` | Exact copy; refuses a window that is not fully inside the raster (no padding) |

`GET /api/v1/processing/operations` returns the full contract for each
operation: output kind, dtype and bands, parameter descriptions, CRS behaviour,
NoData behaviour, memory note, precision note and failure conditions.

## Windows and memory

- `TERRAMAP_PROCESSING_WINDOW_SIZE` (default 512, range 16–4096) is the requested
  window.
- `TERRAMAP_PROCESSING_MEMORY_BUDGET_MB` (default 256) bounds the decoded window
  plus one working copy. `effective_window` refuses a budget that cannot hold a
  16 × 16 window for the input's band count and sample type.
- Windows align to the source block grid when possible: rows follow the block
  height and columns widen up to the budget. This removes read amplification on
  strip-organised files without exceeding the budget.
- Partial edge windows are clipped. No window reads past the raster.
- Statistics may read an overview through `level`; raster outputs are refused at
  any level except 0, because writing a resampled mask or extraction would
  change pixel values.

Measured on a 48 MB, 4000 × 3000, two-band uint16 synthetic raster
(`docs/quality/mission-013-bench.json`):

| Operation | Backend | Duration | Windows | Bytes read | Peak traced memory | Output |
|---|---|---|---|---|---|---|
| Summary statistics | NumPy | 720 ms | 12 | 48.0 MB | 30.9 MB | — |
| Summary statistics | Rust | 478 ms | 12 | 48.0 MB | 16.6 MB | — |
| Masked statistics | NumPy | 288 ms | 12 | 48.0 MB | 17.5 MB | — |
| Range mask | NumPy | 275 ms | 12 | 52.1 MB | 14.6 MB | 12.0 MB |
| Window extract (512²) | NumPy | 53 ms | 2 | 24.6 MB | 13.6 MB | 1.0 MB |

## Derived products and provenance

`derived_product` records the parent asset, operation and version, normalised
parameters, backend, software versions (TERRAMAP, Python, NumPy, Rust when
used), storage key, format, SHA-256, size, width, height, bands, dtype, CRS,
NoData, validation results, creator and creation time. A `lineage` row links
`derived_product` to the parent `asset` with relation `derived_from` and the
`job_run`.

Rules enforced:

- the output is written to a temporary file, then copied to its final key, then
  validated by reopening it and comparing a sample with a recomputation from the
  source;
- the product row, the lineage row and the job's `succeeded` transition commit in
  one transaction;
- a failure or cancellation after the copy deletes the key; a failure before
  registration leaves no product row;
- `derived_product.job_id` is unique, so a retry cannot register twice;
- a product is `draft` and unpublished. It is not an `asset`, appears in no
  catalogue query, and grants no permission.

The output key is `derived/<job id>/<operation>.tif`. The API never returns it.

## Resource and recovery controls

- `TERRAMAP_PROCESSING_MAX_CONCURRENT_JOBS` (default 2) worker threads.
- `TERRAMAP_PROCESSING_MAX_ATTEMPTS` (default 3) attempts per job.
- `TERRAMAP_PROCESSING_LOCK_TIMEOUT_SECONDS` (default 300) lock lifetime.
- Abandoned temporary files (`terramap-processing-*.tif`) older than one hour are
  removed at worker start; nothing else is deleted, and bronze keys cannot be
  deleted by the storage contract at all.
- `python -m app.modules.processing.worker --once` runs a single attempt;
  `--max-jobs N`, `--poll SECONDS`, `--health` are available.

## API

| Method | Path | Notes |
|---|---|---|
| `GET` | `/api/v1/processing/operations` | Operation contracts; authenticated |
| `POST` | `/api/v1/processing/jobs` | `job:create` (curator/admin), CSRF required |
| `GET` | `/api/v1/processing/jobs` | Own jobs; admin sees all |
| `GET` | `/api/v1/processing/jobs/{id}` | Owner or admin; 404 for anyone else |
| `POST` | `/api/v1/processing/jobs/{id}/cancel` | `job:create`, CSRF; queued jobs cancel at once |

Creation checks: the asset exists and is a raw GeoTIFF-family asset, has a
raster profile with a supported dtype and a declared EPSG code, and its version
licence resolves `internal_analysis` to allowed (licence default and version
override, with the licence as ceiling). An idempotency key returns the existing
job for the same actor. Operations and parameters are validated before a job
row exists.

Serialised jobs expose parameters, status, progress, attempts, backend, error
code/detail, the result JSON and a derived summary (dimensions, dtype, CRS,
NoData, SHA-256, size, validation flag, `unpublished: true`). They never expose a
storage key, a storage root or a temporary path.

## Frontend

`Processing` (Work group) lists the caller's real jobs and polls while any is
active. Curators and admins get a creation form for the four operations, a
backend selector that defaults to NumPy, and a cancellation action. The detail
panel shows the real progress, attempts, error, statistics table and derived
summary. There is no mock data path.

## Limitations

- Derived products cannot yet be adopted into a dataset version; that is a
  separate curator step.
- No compression, tiling or BigTIFF in the output writer.
- Overviews are selected explicitly, never automatically.
- One window in memory plus one working copy; no streaming inside a window.
- The worker polls; there is no notification channel.
- The integration tests need PostgreSQL with PostGIS and are skipped when
  `TERRAMAP_DATABASE_URL` is not set.
