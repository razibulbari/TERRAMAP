# ADR-017 — Server-rendered vector tiles for large map layers

- **Status:** Accepted (Mission 016)
- **Date:** 2026-12-14
- **Builds on:** ADR-016 (vector processing), ADR-008 (licence permissions),
  ADR-002 (cache), ADR-003 (storage)
- **Evidence:** `docs/vector-processing.md`, `docs/quality/mission-016-report.md`,
  `docs/quality/mission-016-plans.json`, `docs/quality/mission-016-bench.json`,
  `backend/tests/integration/test_vector_tiles.py`

## Context

Mission 015 served every vector layer as one GeoJSON document, capped at 5 000
features. That is correct for small layers and for feature-level inspection, but
it does not scale: a 20 000-feature layer is truncated, and a 200 000-feature
layer would be a large download, a large JSON parse and a large browser memory
hold. Mission 015 also recorded a 100 000-feature join timeout and left the
200 000-feature threshold unverified.

The constraints are fixed: PostGIS stays the geometry engine, Python must not
load a dataset to make a tile, the raster path stays separate, and the licence
and publication gates must not be bypassed.

## Decision

**PostGIS renders Mapbox Vector Tiles on request (`ST_AsMVT` /
`ST_AsMVTGeom` / `ST_TileEnvelope`), and a layer may advertise MVT delivery.**
GeoJSON delivery remains for small layers and for feature inspection.

### 1. The backend decides the delivery mode

`GET /api/v1/layers` returns `source.type` (`geojson`, `mvt`, `pmtiles`, `cog`)
and, for MVT, a URL template with `{z}/{x}/{y}` placeholders and the MVT
`source-layer` name. The client never guesses from the layer title or from
`tile.mode`. A layer is `renderable` only when a serving pathway exists:
a staged `vector_source` for on-demand tiles, a synthetic local fixture for the
GeoJSON demo, and nothing yet for raster or PMTiles.

### 2. One bounded SQL statement per tile

```
GET /api/v1/layers/{slug}/tiles/{z}/{x}/{y}.mvt
```

The statement:

- validates XYZ coordinates (z ≤ 22, 0 ≤ x,y < 2^z) and the layer's zoom range;
- filters with `geom && ST_Transform(ST_TileEnvelope(z,x,y), 4326)`, so the GiST
  index narrows the rows before any clipping;
- clips and quantises with `ST_AsMVTGeom(..., extent, buffer, TRUE)`;
- projects at most 12 attribute columns whose names pass a strict identifier
  pattern; every value is a bind parameter;
- caps the feature count per tile, and reports a cap hit in `X-Tile-Truncated`;
- returns 404 for an empty tile, never a zero-length 200. MapLibre treats a 404
  tile as empty and reports a 204 as a load error, so 204 would show a failure
  for every tile outside the data extent (measured in Mission 016).

Extent (4 096) and buffer (64) are configuration, not constants in SQL.

### 3. Tiles are display artifacts, not analytical geometry

Tile geometry is clipped, quantised and transformed to Web Mercator. It is
labelled as such in the API, in the documentation and in the interface. The
authoritative record is `vector_source_feature.geom` in the source CRS, read
through `GET /api/v1/layers/{slug}/features/{feature_ref}`. A tile feature
therefore carries a stable `feature_ref` tag, not an MVT integer id, because the
staging row id is not stable across rebuilds.

### 4. Authorization runs before rendering

The tile route resolves the layer with the same function as the registry, so the
published-layer, dataset and effective-licence gates apply. A forbidden layer is
404, identical to a missing layer. A tile request never touches storage keys and
never exposes them.

### 5. Caching follows the licence, not the tile mode

- Internal-only responses: `Cache-Control: private, no-store`, `Vary: Cookie`,
  no ETag. An authenticated response is never marked public.
- A public, immutable layer: `Cache-Control: public, max-age=…, immutable` with
  an ETag bound to (layer, source SHA-256, version label, z/x/y), and a
  conditional request returns 304.

The ETag changes when the source bytes or the published version change, so a
superseded or withdrawn layer cannot be served from a stale public cache entry:
the layer lookup happens before the ETag is computed.

## Alternatives considered

| Option | Verdict |
| --- | --- |
| Keep GeoJSON for every layer | Rejected for large layers: full download, 5 000-feature cap, browser memory |
| Generate tiles in Python from GeoJSON | Rejected: loads the dataset into Python and duplicates the geometry engine |
| Materialise every tile into a tile cache table | Deferred: no measured need yet; on-demand tiles are already inside the query budget |
| PMTiles archives for published layers | Deferred, see ADR-018 |
| Third-party tile server | Rejected: new service, bypasses the permission model |

## Consequences

- A 20 000-feature layer is drawn from tiles without a full download; the
  demonstration measures this.
- Tile requests are bounded by the same statement timeout as other vector
  queries; a timeout is a 504 with a structured code, and the database work is
  cancelled.
- Attribute columns that fail the identifier pattern are absent from tiles. They
  are still available through the feature-detail route, which is the correct
  place for them.
- The tile layer name is derived from the layer slug, so a layer rename changes
  the MVT layer name. The frontend reads the name from the API and does not
  hard-code it.
- Antimeridian tiles are not handled specially; a source that crosses ±180°
  would need a tiling strategy that this build does not have.
