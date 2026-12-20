# TERRAMAP — GIS layer architecture

Mission 007. This document defines the contract between the scientific
catalogue and the map client. The map is a view of published work. It is not a
second data store.

## 1. The chain

```
dataset (scientific record, licence)
  └── dataset_version (immutable once published; CRS, extent, dates)
        └── layer (a publication artifact over that dataset)
              ├── layer_frame   (one version per time slice, optional)
              ├── layer_tileset (one immutable archive per version, optional)
              └── style         (legend and map style document)
```

Rules that already hold in the database (migrations 0011 and 0012):

- A layer belongs to exactly one dataset and never owns data.
- `tile_mode = 'pmtiles'` and `status = 'published'` require a `layer_tileset`
  row. The trigger `terramap_layer_pmtiles_guard` enforces it.
- `cache_policy = 'public_immutable'` requires `is_public`.
- A published version is immutable. A change means a new version.

The map client never reads `dataset_version` directly. It reads layers, and a
layer carries a reference to the version it was published from.

## 2. Dataset versus map layer

| Question | Dataset | Map layer |
|---|---|---|
| What is it? | The authoritative scientific record | A derived publication artifact |
| Can it be edited? | Only as a new version | Only as a new publication |
| Is it the source of truth? | Yes | No. It can be deleted and rebuilt |
| Does it carry a licence? | Yes | It inherits the dataset licence |
| Does it need a CRS? | Yes, from `validated` onward | It inherits the version CRS |
| Is it visible in the catalogue? | Yes, when published and permitted | Yes, when published and permitted |

A layer that disagrees with its dataset loses. There is no separate layer
metadata store for CRS or extent: both are read from the version record.

## 3. Source types and serving pathways

`layer.kind` and `layer.tile_mode` select the source. The API reports what is
intended, and separately whether it can be drawn now.

| Kind | Tile mode | Source type | Pathway | Implemented |
|---|---|---|---|---|
| vector | `dynamic` | `geojson` | JSON document from the API | Local synthetic fixture only |
| vector | `pmtiles` | `pmtiles` | Immutable archive read by byte range | Contract defined; route not built |
| vector | `on_demand` | `mvt` | Rendered from PostGIS at request time | Not built |
| raster | any | `cog` | COG tiles on demand, long public cache | Not built |

### PMTiles

PMTiles is a delivery format for **published, immutable vector** layers. It is
never the authoritative store: the archive is derived from a version, checksummed
and recorded in `layer_tileset` together with its zoom range, bounding box and
feature count. One archive belongs to one version and is never rebuilt in place.
The client will read it through `/api/v1/layers/{slug}/pmtiles`, which does not
exist yet. Discovery says so.

### COG (raster)

Raster has a separate pathway and is not mixed with vector:

- the authoritative raster stays a COG in storage and is never reprojected;
- a published raster layer serves COG tiles on demand with a long public cache;
- a raster PMTiles archive is optional, never the default;
- if the archive is missing, the COG route still works.

No part of this pathway is implemented. Discovery reports `cog` with the reason
`RASTER_SERVING_NOT_IMPLEMENTED`.

## 4. Two separate decisions

The API keeps these apart on purpose.

**Eligibility** — may this caller discover the layer?

1. `layer.status = 'published'` and `layer.deleted_at is null`;
2. the dataset is not deleted;
3. the dataset passes the licence gate for the caller:
   `internal_view` when authenticated, `public_view` when anonymous;
4. the dataset has at least one published version.

Failing any of these means the layer is absent from the response. A single
layer request answers 404, whether it is missing or forbidden, so existence
does not leak.

**Renderability** — can this build draw it?

1. a serving pathway exists for the source type;
2. the environment permits it (the synthetic fixture is local only);
3. the version CRS is WGS 84 (`EPSG:4326`). No reprojection is implemented, and
   none is inferred.

A layer that fails renderability is still listed, with `renderable: false` and a
reason code. Hiding it would hide the reason from a curator.

## 5. HTTP contract

All routes are read-only and use the optional session. Every route applies the
licence gate inside the service.

`GET /api/v1/layers` → `MapLayer[]`

`GET /api/v1/layers/{slug}` → `MapLayer` or `404 NOT_FOUND`

`GET /api/v1/layers/{slug}/data` → `LayerData` or `409 LAYER_NOT_RENDERABLE`

```json
{
  "slug": "syn-demo-grid",
  "title": "SYNTHETIC demo grid (not Khulna geography)",
  "kind": "vector",
  "geometry_type": "Polygon",
  "status": "published",
  "display_order": 10,
  "synthetic": true,
  "dataset": {
    "slug": "syn-02-map-fixture",
    "title": "SYNTHETIC map fixture - demo grid (no real geography)",
    "licence": { "code": "SYNTH-DEV-FIXTURE-1.0", "name": "...", "attribution_required": false }
  },
  "version": { "label": "map-0001", "status": "published", "crs": "EPSG:4326" },
  "tile": { "mode": "dynamic", "format": null, "cache_policy": "private_no_store",
            "min_zoom": 0, "max_zoom": 8 },
  "source": { "type": "geojson", "url": "/api/v1/layers/syn-demo-grid/data" },
  "renderable": true,
  "unavailable_reason": null,
  "extent": null,
  "extent_source": null,
  "legend": { "kind": "categories", "entries": [{ "label": "Synthetic cell", "color": "#4fb3a0" }] },
  "attribution": "TERRAMAP development fixture — ... (SYNTH-DEV-FIXTURE-1.0)"
}
```

Rules for the payload:

- `source.url` is a **relative API path**, never a storage key, bucket, local
  path or signed URL. It is null when no serving pathway exists, so a client
  cannot call a route that does not exist.
- `tile.format` is null for a document source. The column still holds a value,
  because the schema requires one, but it is not reported when it does not apply.
- `extent` comes from `layer_tileset.bbox` or `dataset_version.spatial_extent`.
  When neither exists it is null. It is never estimated from other data.
- `extent_source` names the column the numbers came from, so a reviewer can
  check them.
- `legend` comes from `style.legend`. When there is no style it is null.
- `synthetic` is true when the licence code starts with `SYNTH`. The fixture is
  labelled in its title, description, licence, publisher and this flag.

Reason codes: `SERVING_NOT_IMPLEMENTED`, `RASTER_SERVING_NOT_IMPLEMENTED`,
`NO_TILESET`, `SYNTHETIC_LOCAL_ONLY`, `CRS_NOT_SUPPORTED`.

The client maps each code to one sentence and shows it in the layer panel. An
unknown code is shown raw rather than replaced by a guess.

## 6. Client architecture

```
api.layers()                      registry record from the API
  ↓
lib/map/layers.ts                 pure functions: order, drawable, specs
  ↓
MapWorkspace                      one MapLibre instance, source fetch, sync
  ↓
LayerPanel                        visibility, order, opacity, metadata, legend
```

- The registry holds only layers. Datasets appear as metadata inside a layer.
- Draw order is `display_order` ascending; the panel lists the top layer first.
- A layer is drawn only when the API says `renderable`, the source type is
  `geojson`, a URL exists, and the document has loaded. The fetch happens in the
  component, so a failed source is attributable to one layer and shown there.
- Opacity is a client-side paint property, not a stored value. It is not
  published data.
- The map style is regenerated from theme tokens, so there is one style per
  theme and no second visual language.

## 7. What this mission does not do

- No real geographic data is ingested, published or drawn.
- No basemap provider is used (ADR-009).
- No PMTiles archive is built or served.
- No raster tile pipeline exists.
- No reprojection: a version that is not in EPSG:4326 is refused.
- No feature inspector, filter, print or export.

## 8. Mission 024 temporal extension (synthetic and approved-pilot only)

Temporal GIS extends the same publication/version chain rather than creating a
second data store:

- `dataset_version` remains the observation period record with separate
  observation start/end, precision, temporal kind and publication/lifecycle
  timestamps; discovery reports recorded periods and explicit gaps without
  interpolation or latest-version fallback;
- temporal jobs read exact immutable asset/version inputs, require identical
  native grids, and write unpublished draft derived products (transition/
  difference GeoTIFF and structured JSON, or a `temporal_table` result); no
  derived product is automatically published as a layer;
- the MapLibre workspace gains a temporal panel: one published layer per recorded
  period can be selected, or explicit A/B layers can be compared in the same map
  with a shared viewport. Shared display state is compared by render config
  equality, not by layer-specific render keys, and can be applied from A to B;
- viewers get read-only temporal controls; curators run jobs; licence gates on
  datasets and tiles are unchanged;
- Khulna OSM qualification is a preparation package only: no real geometry,
  layer, boundary or time series is published. Boundary/vertical limits from
  earlier sections still apply.

See ADR-024 and `docs/quality/mission-024-report.md` for verification and
limits.
