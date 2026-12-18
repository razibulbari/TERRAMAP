# Mission 021 — Ingestion readiness

- **Date:** 2026-12-17
- **Status:** Synthetic-only HTTP ingestion implemented and tested; real-data
  ingestion remains blocked

## 1. HTTP ingestion endpoint

`POST /api/v1/curation/ingestions`

- Curator-only: requires `version:write` and CSRF.
- Request body is the raw file bytes. The endpoint never accepts a URL, so
  there is no server-side fetch, redirect following or SSRF path.
- Query metadata: `filename` (required), `slug` (required), `title` (required),
  `domain` (required), `licence_code` (required), optional `version_label`,
  `publisher`, `description`, `declared_crs`, `tile_id`.
- `filename` must be a plain filename without path separators or `..`, with an
  allowed vector/raster suffix.
- `licence_code` must start with `SYNTH-`. Non-synthetic licences are refused
  with 422 before any run.
- Body is streamed to a temporary file under the system temp folder and always
  deleted. The size limit is `TERRAMAP_INGESTION_UPLOAD_MAX_BYTES`
  (default 20 MiB, capped by the pipeline limit). Exceeding it returns
  `PAYLOAD_TOO_LARGE` (413).
- The file runs through the same `run_ingestion()` pipeline with
  `dry_run=False` and `synthetic=True`: synthetic guard, bronze content,
  integrity, CRS/spatial validation, normalisation and draft registration.
- Success returns 201 with dataset/version ids, draft status, asset metadata,
  check summary and `permissions_granted: false`. No storage key or filesystem
  path is returned. The event `ingestion.http_submitted` is audited.
- A blocked run rolls back every catalogue write and returns
  `INGESTION_BLOCKED` (409) with blocking rule codes/messages.
- Registered pipeline assets get `qualification_status =
  technically_qualified`, `inspected_at`, spatial extent and a non-secret
  source reference.

No new real data was submitted. `INGEST_SYNTHETIC_ONLY` remains active and was
not weakened. `run_ingestion` still requires synthetic descriptors and the
registration environment guard still refuses non-local/CI runs.

## 2. Readiness assessment

| Question | Result |
|---|---|
| Can a curator submit a synthetic vector file over HTTP and get draft rows? | Yes, tested with a GeoJSON upload; draft version, asset and audit created, no permissions |
| Is a non-synthetic licence refused? | Yes, 422 |
| Is an oversized payload refused? | Yes, 413, tested with a low configured limit |
| Is a blocked file rolled back? | Yes, endpoint rolls back on blocked run; integration path asserted for blocked runs in pipeline tests |
| Are real data sources enabled? | No. WorldCover, World Bank, HDX and DEM remain blocked by licence/permission and boundary/vertical gates |
| Did any real bronze asset or real data record appear? | No |

## 3. Limits and blockers

- Synchronous request handling and local temp file: suitable for synthetic
  curators, not a large real-data transfer service.
- No resumable upload, background queue or URL acquisition.
- No automatic manifest creation; a curator can still set an expected manifest
  separately.
- Real-data ingestion needs human licence approval, a permitted storage route,
  and resolution of boundary/vertical blockers. It cannot be enabled by this
  endpoint alone.

## Mission 022 readiness note

Mission 022 added synthetic raster infrastructure (raster manifest consistency,
windowed mosaic and horizontal reprojection, exact windowed statistics and a
COG writer). The HTTP ingestion endpoint is unchanged: it still accepts only
`SYNTH-` licences, raw bodies, draft registration and no URL fetch. Real-data
ingestion remains blocked; V-01, V-02 and human approval gates are still open.
See `docs/quality/mission-022-report.md`.
