# ADR-022 — Raster infrastructure: mosaicking, reprojection, statistics and COG writing

- **Status:** Accepted
- **Date:** 2026-12-18
- **Mission:** 022
- **Related:** ADR-007 (datum and CRS), ADR-011/ADR-012 (raster dependencies and pixel access), ADR-014 (processing pipeline), ADR-015 (derived adoption), ADR-021 (multi-asset version manifests)

## Context

Mission 021 made dataset versions logical multi-asset releases, but the raster
subsystem had only four processing operations, no mosaic or reprojection path,
minimal raster manifest consistency checks, no writer-side COG generation and no
raster delivery. Real datasets remain blocked, so all new capabilities must be
proven with synthetic fixtures and independent reference tools before real data
is considered.

## Decision

- Extend the existing `dataset_version.asset_manifest` JSONB with optional
  raster fields (dimensions, bands, dtype, NoData, pixel size, origin, pixel
  interpretation). No new migration: head remains `0019`. Completeness and
  `VERSION_RASTER_CONSISTENT` report grid, sample type, band, NoData and pixel
  interpretation conflicts separately from availability and approval.
- Keep the custom NumPy TIFF reader/writer and processing pipeline as the
  production path. GDAL and rasterio remain test-only reference tools; no
  production dependency is added. The Rust accelerator stays opt-in and is not
  packaged in the Docker runtime.
- Add `mosaic` and `reproject` as windowed processing operations reusing the
  job, temp output, validation, derived-product and lineage pipeline. Mosaic
  requires aligned CRS/pixel grid/no resampling; `mean` is refused for
  integer/categorical data. Reprojection uses explicit PROJ plans from the CRS
  service, requires explicit target CRS and resolution, refuses vertical and
  compound CRSs (V-02) and refuses interpolating resampling for categorical
  data by default. Output NoData must be inherited or explicitly configured.
- Add a reference COG writer with tiled DEFLATE classic GeoTIFF, internal
  halving overviews (`nearest`, `mode`, `average` with float+continuous guard),
  metadata before data, overview tile data before main data, and an explicit
  in-memory `max_bytes` refusal. Streaming COG generation, BigTIFF, masks and
  extra compression options are deferred.
- Add exact windowed statistics, categorical histograms (refuse too many bins
  rather than truncating) and clearly marked sampled estimates.
- Evaluate raster tile delivery but do not implement it in this mission. No
  raster HTTP endpoint, raster map layer or frontend raster UI is added; the
  existing `RASTER_SERVING_NOT_IMPLEMENTED` refusal stays.
- Keep real-data restrictions unchanged: `INGEST_SYNTHETIC_ONLY` remains
  active, no WorldCover/Copernicus DEM/real dataset, no real bronze asset, no
  real approval or permission, no institution contact.

## Consequences

No schema migration or backup/restore change is introduced. The existing
single-asset and multi-asset behaviour is preserved. Synthetic fixtures and
independent validation (`backend/scripts/mission022_validation.py`,
`mission022_benchmark.py`, `mission022_docker_smoke.py`) record evidence.
Real-data ingestion still requires human approval and resolution of V-01/V-02
and other governance gates; this ADR does not authorise it.
