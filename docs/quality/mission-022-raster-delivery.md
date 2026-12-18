# Mission 022 — Raster delivery and map integration

- **Date:** 2026-12-18
- **Status:** Evaluated and deferred. No raster tile endpoint, raster map layer
  or frontend raster UI was added. Existing vector delivery and authorization
  are unchanged.

## 1. Current delivery architecture

- Backend map delivery (`app/modules/mapping/service.py`) resolves map layers
  to vector tile sources. For a raster layer, `_resolve_source` returns
  `RASTER_SERVING_NOT_IMPLEMENTED`; no raster tiles are served.
- The MapLibre workspace (`frontend/src/features/map`) renders vector tile
  layers (12 synthetic Aster Vale demonstration layers) with layer ordering,
  opacity, visibility, attribution and error states.
- Filesystem storage provides seek-based window reads and `HttpRangeSource`
  exists for tests, but there is no raster HTTP range endpoint or tile cache.
- Derived raster products (including any future COG output) are not published
  as map layers; publication remains a separate curator gate.

## 2. Options evaluated

| Option | Requirement fit | Assessment |
|---|---|---|
| XYZ raster tiles | Needs renderer, tile matrix, NoData transparency, styling, cache and authorization | Best long-term fit for MapLibre; needs a raster renderer and tile endpoint not present; deferred. |
| TMS | Same as XYZ with y-axis inversion | Not needed until XYZ exists; no new capability. |
| On-demand raster window endpoint | Useful for inspection of synthetic rasters; still needs permission checks, CRS conversion and format response | Could be added later; deferred with tile delivery. |
| COG range reads | Existing reader reads windows/tiles from local or HTTP byte ranges; COG writer exists | Read path is ready, but serving it safely with authorization/cache is the missing piece. |
| Cached raster tiles | Existing vector tile cache keyed by layer/version exists | Reusable concept, but no raster renderer/tile pipeline yet; deferred. |
| Virtual mosaic delivery | `MosaicPlan` provides logical grid and window reads | Not exposed by HTTP; deferred. |
| Separate tile server / raster microservice | Violates modular monolith constraint; not justified | Rejected. |

## 3. Delivery requirements and status

| Requirement | Status |
|---|---|
| Correct geographic extent and CRS transformation | Windowed reader and `reproject` operation exist; no tile pipeline uses them yet. |
| Consistent raster styling | Not implemented (no styling model for rasters). |
| NoData transparency | Decoder exposes NoData; output COG/writer store NoData; tile renderer to apply transparency is not implemented. |
| Correct tile boundaries | No tile endpoint exists. |
| Stable zoom behavior | Not implemented. |
| Version-aware caching | Vector cache exists and uses version keys; raster cache not implemented. |
| Authorization enforcement | Existing default-deny map-layer checks apply to layers; raster layers cannot be served, so no new exposure path exists. |
| Permission-aware derived products | Derived raster products remain unpublished until explicit adoption/publication; no raster layer points at them. |
| No real dataset exposed | `INGEST_SYNTHETIC_ONLY` remains active; no real raster dataset or layer exists. |

## 4. MapLibre integration

No raster layer was added to the MapLibre workspace, because no raster tile
source can be authorized and served yet. Frontend typecheck, tests (29 passed,
3 files) and production build were run for the existing workspace and pass. A
synthetic raster layer cannot be verified in the map because the endpoint does
not exist; this is intentionally not claimed.

## 5. Recommended future approach

1. Start with a vector-tile-like on-demand raster tile endpoint backed by the
   existing immutable assets and windowed reader.
2. Reuse default-deny layer authorization, version binding and version-keyed
   cache rules from Mission 021; enforce permission before any pixel read.
3. Define a raster style model (band selection, stretch/colormap, NoData
   transparency) separately from data access.
4. Validate tile boundaries, zoom stability and cache revalidation against
   synthetic fixtures and independent readers before adding a MapLibre raster
   source.
5. Only then consider COG optimization for large public layers.

## 6. Security constraints kept

- No arbitrary filesystem path endpoint, no URL fetch, no unapproved real data.
- Raster layers cannot bypass permission because none is served.
- Derived products remain draft/unpublished until curator adoption and
  publication; no fake real-data layer was created.

Evidence: existing `tests/integration/test_vector_tiles.py`,
`tests/integration/test_geospatial_correctness_postgis.py`, frontend test log
and `docs/quality/mission-022-report.md`.
