# Mission 023 — Raster delivery data readiness

- **Date:** 2026-12-18
- **Status:** Synthetic-only delivery ready; real raster adoption remains blocked.
- **Companion documents:** `docs/quality/mission-023-report.md`, `docs/adr/ADR-023-raster-delivery.md`, `docs/quality/mission-019-data-readiness.md`.

## What is ready

| Area | State | Evidence |
|---|---|---|
| Published raster resolution | Implemented | A layer resolves to its bound immutable asset and owning dataset version; mismatch is refused; `test_raster_delivery.py` |
| Rendering configuration | Implemented, versioned | `Style` row + `default_style_id`; no migration; grayscale/ramp/categorical/RGB; `test_rendering.py` |
| On-demand XYZ PNG delivery | Implemented and independently checked | 256×256 RGBA EPSG:3857 tiles; NoData alpha 0; `mission-023-validation.json` |
| CRS behaviour | Implemented for horizontal only | Explicit PROJ plan; vertical/compound/ballpark/missing grid refused (V-02); projected EPSG:32634 synthetic fixture matches analytic pyproj nearest |
| Authorization | Implemented and smoke-tested | Per-request visibility/version/asset/licence checks; anonymous private tile 404; viewer allowed; analyst/viewer render PUT 403; revoke/unpublish block warm tiles |
| Cache correctness | Implemented and smoke-tested | Private `no-store`; public path gated by `is_public` + `public_immutable` and DB constraint; render update changes key; stale URL 409; unpublish/revoke 404 |
| Operational stack | Verified | Fresh frontend image build; Compose db/backend/worker/frontend healthy; proxy health/ready 200; migration head `0019` |
| Synthetic demonstration | Verified | Four published synthetic layers near 20°E, 60°N; derived `range_mask` with passed validation; `mission-023-demo-docker.json` |

## Synthetic evidence only

All Mission 023 raster fixtures and demo layers are synthetic and labelled
`SYNTHETIC` / `SYNTH-M023-DEMO`:

- categorical range mask (derived from range_mask job, adopted, validated),
- continuous float32 terrain ramp (not real elevation),
- RGB gradient composite (not imagery),
- projected EPSG:32634 categorical grid.

They are **not** real geography, observations, boundaries or imagery. Synthetic
success does not qualify any real dataset for ingestion or publication.

## What remains blocked or deferred

| Item | State | Reason |
|---|---|---|
| WorldCover, Copernicus DEM or any real raster ingestion | **Blocked** | `INGEST_SYNTHETIC_ONLY` active; no real licence approval; V-01/V-02/V-03/V-04 open; human governance required |
| Real dataset approval or permissions | **Blocked** | No real approval or permission granted; default deny |
| Khulna boundary | **Unqualified** | 9+1 vs 9+5 mismatch unresolved; no fabricated boundary |
| Vertical/compound CRS delivery | **Blocked / V-02** | No verified vertical grids; transforms refused |
| Pre-generated tiles, WMTS, PMTiles raster, CDN | **Deferred** | No measured need; revisit conditions in ADR-023 |
| Distributed cache / multi-worker scaling | **Deferred** | In-process bounded LRU only; no Redis introduced |
| Real-data performance | **Not measured** | Benchmarks are synthetic only (262 KB–50 MB fixtures); no claim of unlimited large-raster support |
| BigTIFF / exotic compression / streaming COG | **Unsupported / deferred** | Existing reader/writer limits from Mission 011/022 |

## Gate before real raster delivery

1. Resolve human licence approval and dataset-specific permissions (V-01, V-03–V-08).
2. Resolve V-02 vertical policy with verified PROJ grids; keep vertical transforms refused until then.
3. Qualify a real source through source qualification and multi-asset consistency checks; keep `INGEST_SYNTHETIC_ONLY` until explicitly lifted by governance.
4. Run real-raster memory/overview benchmarks against the configured tile budget and document source-specific ceilings.
5. Repeat Docker smoke and browser checks with the approved dataset under its real licence, never relabelling synthetic output.
