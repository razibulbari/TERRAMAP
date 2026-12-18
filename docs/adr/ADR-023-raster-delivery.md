# ADR-023 — Secure on-demand raster delivery for MapLibre

- **Status:** Accepted (Mission 023, 2026-12-18)
- **Scope:** Synthetic raster delivery; no real dataset, licence or vertical transform is authorised.
- **Supersedes:** the delivery deferral recorded in ADR-022 §"raster delivery" and `docs/quality/mission-022-raster-delivery.md`.

## Context

Mission 022 produced qualified raster versions, immutable assets, windowed
mosaic/reprojection, NoData handling and a reference COG writer, but no raster
could reach the MapLibre workspace. MapLibre GL JS expects a tile source; TERRAMAP
already resolves publication, version ownership, licence permissions and
version-keyed caches for vector delivery. Mission 023 must connect the existing
raster pipeline to that workspace without adding infrastructure, weakening
default-deny access, changing source data, or inventing CRS/vertical metadata.

The evaluator must respect V-02 (no unsupported vertical or compound CRS
transform), bounded memory, NoData transparency, categorical/continuous
correctness, cache isolation and operational ceilings.

## Evaluated approaches

| Approach | Compatibility | Complexity | Large-data cost | Cacheability | Auth/version isolation | Decision |
|---|---|---|---|---|---|---|
| On-demand XYZ PNG tiles (EPSG:3857) | Native MapLibre `raster` source | Medium; reuses storage, publication and tile routes | Windowed reads; overview selection; bounded source budget | Versioned render key in URL + in-process LRU; nullable public ETag | Per-request layer/version/asset/licence resolution before cache | **Chosen** |
| TMS tiles | Native after Y flipping | Medium | Same as XYZ | Same as XYZ | Same | Rejected: no benefit over XYZ; adds a convention to get wrong |
| WMTS-compatible delivery | MapLibre needs a custom source/plugin | High (capabilities, matrix sets, XML) | Same | Layer-dependent | Same | Rejected: extra protocol surface for one client |
| Pre-generated tile pyramids | Native | High storage/write amplification | Every zoom stored; invalidated on every style change | Simple static | Requires publication-time generation and invalidation | Rejected: unbounded storage, poor fit for on-demand style versions |
| COG range/window endpoint only | Not a tile source in MapLibre | Medium | Efficient range reads, but client-side rendering/georeferencing required | Weak | Complex per-window policy | Rejected: does not deliver a display tile or protect styling/auth |
| Hybrid pre-generated + dynamic | Native | Highest | Hybrid storage + runtime | Complex | Complex | Deferred; revisit only with measured demand |

## Decision

### 1. Delivery path

- `GET /api/v1/layers/{slug}/tiles/{z}/{x}/{y}.png` returns a 256×256 RGBA PNG
  in Web Mercator (EPSG:3857), rendered on demand from the immutable raster asset
  bound to a published layer. A request resolves to the layer's exact asset and
  owning dataset version; it never selects an arbitrary "latest" version.
- `?v={render_key}` is accepted and checked against the current binding. An old
  render key fails with `409 RENDER_CONFIG_STALE` even if a warm tile exists.
- Tiles outside the raster extent return `404` (the MapLibre empty-tile
  convention). Malformed coordinates return `422 TILE_COORDINATES_INVALID`;
  a z outside the layer's configured range returns `422 TILE_ZOOM_OUT_OF_RANGE`.
  No coordinate wrapping is performed.
- Output is always `image/png`, RGBA 8-bit, alpha 0 for NoData/outside coverage.
  No storage path, internal asset identifier or filesystem structure is exposed
  in headers or error text.

### 2. Rendering configuration model

- Rendering configuration belongs to the published layer as a versioned `Style`
  row (`style.maplibre_style["terramap_raster_render"]`); the layer's
  `default_style_id` points at the current style. A `PUT
  /api/v1/layers/{slug}/render` from a curator/admin creates a new style version
  and updates the pointer. No database migration is required; head remains
  `0019`.
- Modes: `grayscale`, `ramp` (`greys`, `terrain`, `blue_green`, `magma`),
  `categorical` (explicit value→color mapping; unmapped valid values render
  transparent; nearest only) and `rgb` (3 bands; uint8 defaults 0..255, other
  dtypes require explicit range).
- Rendering changes colour mapping only; source raster bytes are never
  modified. Categorical configuration refuses continuous interpolation;
  continuous configuration requires explicit display bounds. Missing metadata
  is never replaced with invented scientific values.
- Validation is server-side (`RasterRenderConfig`), with the layer's stored
  profile (bands, dtype, CRS) checked against the configuration.

### 3. CRS and resampling

- Delivery target is EPSG:3857 display only, not a measurement CRS. The source
  CRS comes from the stored raster profile/asset metadata; missing CRS is refused.
- Transformation uses the existing explicit PROJ plans in
  `processing.resample` (`source CRS → EPSG:3857`) with pixel-centre semantics.
  Vertical, compound, missing-grid and ballpark transforms are refused (V-02).
- Nearest is used for categorical data. Continuous data may use nearest or
  bilinear. TERRAMAP uses a fixed 2×2 point bilinear kernel (renormalised around
  valid neighbours); GDAL's default downsampling warp widens the kernel to
  antialias. This convention is documented, not silently changed. Independent
  validation uses rasterio `tolerance=0.0` and, for the bilinear plane, an
  analytic reference; exact GDAL agreement is claimed only with GDAL kernel
  widening disabled (`XSCALE=1, YSCALE=1, tolerance=0`).
- When the full-resolution source window exceeds
  `TERRAMAP_RASTER_TILE_MEMORY_BUDGET_MB`, the smallest adequate overview is
  selected. If no overview stays within budget, the request is refused with
  `422 RASTER_TILE_SOURCE_LIMIT`; no unbounded array allocation occurs.

### 4. Cache and authorization

- Authorization and publication checks run before any tile cache lookup:
  effective layer visibility, dataset version ownership, asset binding,
  publication state and licence-derived action (`internal_view` authenticated,
  `public_view` anonymous) are resolved for each request.
- The in-process LRU cache is bounded by `TERRAMAP_RASTER_TILE_CACHE_MB`
  (default 64 MB; `0` disables). Keys combine layer id, version id, asset
  SHA-256, style id/version, canonical render config hash, tile size, target CRS
  and z/x/y. No Redis or external cache is introduced.
- Cache policy: only an anonymous request to a layer with both `is_public` and
  `cache_policy=public_immutable` receives `public, max-age=0,
  must-revalidate`, a version-aware ETag and conditional 304 support. All other
  responses (including every private/internal synthetic layer) receive
  `Cache-Control: private, no-store`, `Vary: Cookie`, and no ETag. The database
  constraint `layer_public_cache_valid` forbids `public_immutable` on a
  non-public layer.
- Unpublishing, revocation or changing the render configuration must make warm
  cached bytes inaccessible: unpublish/revocation returns 404 after a warm hit;
  a render update changes the render key and old URLs return 409
  `RENDER_CONFIG_STALE`.

### 5. Frontend integration

- The existing `MapWorkspace` / `LayerPanel` displays raster layers from the
  ordinary `/layers` registry: add/toggle, opacity, reorder, remove/restore,
  reset layer state, loading/error badges and metadata (dataset, version,
  observation date distinct from publication date, CRS, resolution, bands,
  dtype, NoData, provenance, SHA-256, render configuration).
- Curators/admins get rendering controls backed only by server-advertised
  modes/ramps/resampling. Analysts and viewers see metadata and a read-only
  notice; the backend still enforces 403 on `PUT .../render`.
- No separate raster viewer is introduced.

## Rejected alternatives and reasons

- **TMS:** adds Y-axis convention complexity with no capability gain.
- **WMTS:** large protocol surface (capabilities, matrix sets) not needed by
  MapLibre for this product.
- **Pre-generated tiles:** storage growth proportional to layers × styles ×
  zooms; every style version would require regeneration/invalidation.
- **COG-only window endpoint:** leaves styling/rendering and NoData/georeferencing
  to the browser and complicates authorization/caching.
- **Redis/external cache:** no measurement showed a need; an in-process bounded
  LRU meets current single-node operational limits.
- **GDAL/rasterio in production:** kept test-only reference tools; NumPy path
  remains the production implementation (ADR-011/ADR-012).

## Expected limitations and ceilings

- Single-process, single-node LRU cache; no cross-worker/distributed cache.
- On-demand synchronous rendering adds latency proportional to source window
  and overview availability; large full-resolution requests are refused by the
  memory budget.
- Classic TIFF input via TERRAMAP's reader; GeoTIFF layout, orientation and dtype
  restrictions from Mission 011/022 still apply. BigTIFF, exotic compressions and
  streaming COG remain unsupported.
- No time-series/multi-dimensional cubes, no per-pixel API beyond tiles, no
  pre-generated/CDN path, no PMTiles raster.
- Measured synthetic ceilings (see `docs/quality/mission-023-bench.json`):
  256×256 tiles, single-tile cold render ~17–49 ms on the host benchmark,
  warm cache sub-millisecond, ~8 MB LRU test cache; concurrency 9 tiles / 4
  workers succeeded; low-budget overview case used source level 1 (11
  overviews) and 9.85 MB read; over-budget plain TIFF refused 422. These are
  measurements on one host, not a guarantee for larger sources.
- V-02 remains open for vertical/compound transformations; delivery is
  horizontal-only.

## Operational requirements

- Configure `TERRAMAP_RASTER_TILE_SIZE` (default 256),
  `TERRAMAP_RASTER_TILE_CACHE_MB` (default 64) and
  `TERRAMAP_RASTER_TILE_MEMORY_BUDGET_MB` (default 32) appropriately per worker.
- Run migration head `0019`; no new migration is added by this decision.
- Use `INGEST_SYNTHETIC_ONLY` and synthetic licences (`SYNTH-`) until human
  licence approval and governance gates are closed. Never present synthetic
  demo layers as real geography.
- Fresh frontend image build requires `frontend/.dockerignore` so host
  `node_modules`/`dist` are excluded from the Docker build context; the
  Dockerfile sets `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1` and disables npm
  audit/fund for reproducible CI builds.
- Verify with `backend/scripts/mission023_docker_smoke.py` (disposable DB inside
  the backend container) and `frontend/scripts/check-raster.mjs` (Dockerized
  browser check) after changes.

## Conditions that would justify revisiting

- Measured multi-worker need or cache miss latency/throughput that a bounded
  in-process LRU cannot meet.
- Real datasets whose full-resolution tile windows exceed the memory budget
  without adequate overviews, requiring pre-generation/streaming range reads.
- Requirement for WMTS/OGC standard clients or a CDN/public caching model beyond
  version-aware ETags.
- Adoption of GDAL/rasterio in production or a distributed storage/cache tier.
- Approval to implement vertical/compound transformations (requires resolving
  V-02 with verified grids).

## Consequences

No migration or backup/restore change is introduced. The existing vector
delivery, publication lifecycle, default-deny permissions and real-data guards
are preserved. Real-data ingestion remains blocked; synthetic fixtures and
independent validation are the evidence for this decision.
