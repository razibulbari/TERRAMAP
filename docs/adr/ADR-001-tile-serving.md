# ADR-001 — Hybrid tile serving

- **Status:** Accepted (Phase 0)
- **Date:** 2026-12-12
- **Supersedes:** none
- **Related:** ADR-002 (cache), ADR-003 (storage), ADR-005 (threshold)

## Context

TERRAMAP serves two very different kinds of map data.

1. **Published science.** Immutable, versioned, densely requested, must be fast and reproducible.
2. **Draft and exploratory data.** Changing, small audience, may never be published.

One mechanism cannot serve both well. A pure archive approach freezes drafts too early. A pure on-demand approach puts heavy work on the request path.

Storage is not yet fixed (ADR-003 chooses a filesystem adapter with an object-storage abstraction). Tile serving must not learn about paths.

## Decision

Serve tiles through **one Tile Provider interface** with three modes, selected by data, not by code branches in routers.

| Mode | Used for | Contract |
|---|---|---|
| `pmtiles` | Published, immutable vector layers that pass eligibility | Static archive read by byte range |
| `on_demand` | Draft layers, small published layers, single raster scenes | Rendered from COG or PostGIS at request time |
| `dynamic` | Datasets that change often, or need live filters | Dedicated endpoint behind the same interface |

### PMTiles eligibility (review thresholds, not hard limits)

Preferred when all of these hold:

- The layer is **published** and immutable.
- The version is **independently identifiable** — one archive per `dataset_version`, never one archive reused across versions.
- Geometry is vector.
- Feature count is **under 10 000 000** (review threshold; above it, a written review decides).
- Archive size, geometry complexity, measured performance and client capability were considered.

Temporal datasets **may** produce one archive per time slice. Each slice is a `dataset_version` with its own `layer_frame`. An archive is never rebuilt in place.

Dynamic or frequently changing datasets **should not** use PMTiles. They use `dynamic` or `on_demand`.

### Raster publication

Raster has a separate documented strategy (see `docs/database-design.md` and `docs/architecture-specification.md`):

- Authoritative raster is a **COG** in storage, never reprojected.
- Published raster layers serve **COG tiles on demand** with a long-lived public cache.
- A raster PMTiles archive is optional and not a default. If the archive fails, the COG route still works.

## Consequences

- Routers do not choose a tile engine. They call `TileProvider.get_tile(...)`.
- `layer.tile_mode` is a stored, reviewed field, not an inference.
- Byte-range support is a required storage capability (scroll: ADR-003).
- Every tile response carries `X-Terramap-Version`.
- Draft tiles must not be publicly cacheable. Cache policy is a layer field (ADR-002).
- A published layer with `tile_mode = pmtiles` must have a `layer_tileset` row. The database enforces this.

## Rejected options

- **All on-demand.** Slow for the published catalogue, and it makes reproducibility depend on live compute.
- **All PMTiles.** Forces an archive build for drafts and for data that changes, and adds latency to exploration.
- **A separate tile microservice.** Violates the modular-monolith decision. The interface is enough.
