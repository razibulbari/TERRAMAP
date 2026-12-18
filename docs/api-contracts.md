# TERRAMAP — API contracts (v1)

- **Status:** For final review
- **Base path:** `/api/v1`
- **Machine contract:** `docs/openapi.yaml` (skeleton). The generated document is authoritative once the backend exists.
- **Related:** ADR-001, ADR-002, ADR-006, ADR-008

## 1. Conventions

| Topic | Rule |
|---|---|
| Format | JSON only; errors as `application/problem+json` |
| Coordinates | lon, lat order; every spatial response states `crs` and `axis_order` |
| Lists | `{ items, next_cursor, total_estimate }`; cursor pagination |
| Writes | Accept `Idempotency-Key`; return `202` when queued |
| Reads | Return `ETag`; support `If-None-Match` on catalogue reads |
| Auth | Session cookie for browser, bearer API key for services |
| Versioning | Path version `/v1`; breaking change requires `/v2` |
| Errors | RFC 9457 with stable `code` |

### Error codes (v1, never reused)

`NOT_FOUND`, `VALIDATION_FAILED`, `DATA_ACCESS_DENIED`, `LICENCE_UNREVIEWED`, `VERSION_NOT_PUBLISHED`, `STAC_UNAVAILABLE`, `VERTICAL_TRANSFORM_UNAVAILABLE`, `CRS_UNKNOWN`, `JOB_CONFLICT`, `RATE_LIMITED`, `INTERNAL_ERROR`.

---

## 2. Health

| Method | Path | Auth | Response |
|---|---|---|---|
| GET | `/health` | none | `{status}` |
| GET | `/ready` | none | `{db, storage, cache}` with range self-test result |
| GET | `/version` | none | `{app, schema, gdal, proj, postgis}` |

---

## 3. Regions

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/regions` | none | Filters: `level`, `parent_id`, `q` |
| GET | `/regions/{id}` | none | Includes `analysis_srid`, `bbox`, `boundary_status`, `path` |
| GET | `/regions/{id}/children` | none | Direct children |
| GET | `/regions/{id}/datasets` | none | Datasets declaring coverage |

A region with `boundary_status = none` returns `409 BOUNDARY_UNAVAILABLE` for any spatial use, and a clear message in the body.

---

## 4. Catalogue

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/datasets` | none | Filters: `domain`, `publisher`, `license`, `region_id`, `status`, `legacy_code`, `q` |
| GET | `/datasets/{slug}` | none | Publisher, licence, current version, permission summary |
| GET | `/datasets/{slug}/versions` | none | Status and both dates per version |
| GET | `/datasets/{slug}/versions/{label}` | none | CRS, vertical datum, resolution, quality summary, caution flag |
| GET | `/datasets/{slug}/versions/{label}/assets` | none | File list with checksums; no storage keys |
| GET | `/datasets/{slug}/versions/{label}/permissions` | viewer | Five permissions with source: `licence_default` or `version_override` |
| PUT | `/dataset-versions/{id}/permissions` | curator | Requires `reason`; writes audit |
| GET | `/assets/{id}/download` | viewer | Streams the file after a permission check. Never returns a path |

---

## 5. Layers and tiles

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/layers` | none | Filters: `region_id`, `kind`, `is_public`, `time_enabled` |
| GET | `/layers/{slug}` | none | Style ref, zoom range, tile mode, frames |
| GET | `/layers/{slug}/style` | none | Resolved MapLibre style |
| GET | `/layers/{slug}/legend` | none | Legend spec |
| GET | `/layers/{slug}/tiles.json` | none | TileJSON: `tiles[]`, min/max zoom, bounds, attribution, cache policy |
| GET | `/layers/{slug}/tiles/{z}/{x}/{y}.{fmt}` | none | Served by the tile provider |
| GET | `/layers/{slug}/frames` | none | Ordered time frames |
| GET | `/layers/{slug}/features` | none | bbox query, cursor, max 5 000 per page |

### Tile response headers

| Header | Published | Draft |
|---|---|---|
| `Cache-Control` | `public, max-age=31536000, immutable` | `private, no-store` |
| `X-Terramap-Version` | dataset version id | dataset version id |
| `ETag` | version + style + z/x/y | version + style + z/x/y |

---

## 6. Provenance and STAC

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/provenance/{type}/{id}` | none | Lineage graph, ancestors and descendants, with job runs |
| GET | `/datasets/{slug}/versions/{label}/stac` | none | One STAC Item; `409 STAC_UNAVAILABLE` when CRS is unknown |
| GET | `/stac/collections` | none | One collection per domain and region scope |

STAC Items follow the same permission gate as the version. An unpublished or internal version returns `403`, not partial metadata.

---

## 7. Jobs

| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/jobs` | curator | `{type, target_type, target_id, params}` → `202` |
| GET | `/jobs` | viewer | Filter by status, type, target |
| GET | `/jobs/{id}` | viewer | Status and links |
| GET | `/jobs/{id}/runs` | viewer | Attempts, logs link, environment snapshot |
| POST | `/jobs/{id}/cancel` | curator | Best-effort cancel |
| POST | `/dataset-versions/{id}/validate` | curator | Queues validation |
| POST | `/dataset-versions/{id}/publish` | curator | Fails `409` on blocking failure, licence denial or missing tileset |

---

## 8. Analysis

| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/analysis/zonal-stats` | analyst | Region × raster; runs in `region.analysis_srid` |
| POST | `/analysis/area-length` | analyst | Named CRS required; response echoes it |
| POST | `/analysis/point-profile` | analyst | Values at points, with datum note |
| POST | `/analysis/change` | analyst | Two versions of one dataset |

Every analysis response returns:

```
crs_used, vertical_datum_used, method, delta_terrain_caution, result
```

If the requested operation needs a vertical transform that is not verified, the response is `422 VERTICAL_TRANSFORM_UNAVAILABLE`. No approximation is returned.

---

## 9. Administration

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/crs`, `/crs/{srid}` | none | Registry |
| GET | `/admin/proj-grids` | curator | Inventory with `installed` and checksum |
| GET/POST | `/admin/licenses` | admin | Register with `review_status` |
| GET/POST | `/admin/users`, `/admin/roles` | admin | Identity administration |
| GET | `/admin/audit` | admin | Filter by actor, action, entity, date |
| GET | `/admin/settings` | admin | Threshold and cache values |
| PUT | `/admin/settings/{key}` | admin | Writes audit |

---

## 10. Rate limits and limits

| Path group | Limit |
|---|---|
| Catalogue reads | 300 requests per minute per key |
| Tile routes | 1 200 requests per minute per key |
| Analysis | 30 requests per minute per key |
| Upload or fetch jobs | 10 per hour per user |

Limits are configuration, not constants in code.

---

## 11. Compatibility rule

The generated OpenAPI document is the contract. A change that removes a field, narrows a type, renames a code or changes coordinate order is a breaking change and needs a new path version. Additive changes are allowed in `/v1` and must be recorded in the changelog.

---

## 12. Mission 023 raster delivery endpoints

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/api/v1/layers/{slug}/tiles/{z}/{x}/{y}.png?v={render_key}` | optional; licence action applies | On-demand 256×256 RGBA PNG in EPSG:3857 from the layer's bound immutable asset/version. `v` is optional on first lookup but checked when supplied; stale key → `409 RENDER_CONFIG_STALE`. Outside extent → `404`; invalid XYZ or out-of-range zoom → `422` (`TILE_COORDINATES_INVALID`, `TILE_ZOOM_OUT_OF_RANGE`); over-budget source window → `422 RASTER_TILE_SOURCE_LIMIT`; unsupported vertical/compound/missing-grid CRS → explicit refusal. Private/authenticated responses: `Cache-Control: private, no-store`, `Vary: Cookie, Origin`, no ETag. Anonymous `is_public` + `public_immutable` layer: `public, max-age=0, must-revalidate` with version-aware ETag and conditional 304. |
| PUT | `/api/v1/layers/{slug}/render` | curator/admin + CSRF | Body is a `RasterRenderConfig`: `mode` (`grayscale`, `ramp`, `categorical`, `rgb`), `band`, `ramp`, `categories`, `bands`, `display_min`, `display_max`, `resampling` (`nearest`/`bilinear`; categorical forced nearest). Server validates against the raster profile. Creates a new `Style` version, moves `layer.default_style_id`, returns the updated layer with a new render key; old tile URLs return 409. Analyst/viewer get 403. |

`GET /api/v1/layers` and `GET /api/v1/layers/{slug}` now include raster layers with `kind: "raster"`, `source.type: "xyz"` and a versioned tile URL, plus `raster` profile metadata (dimensions, bands, dtype, NoData, CRS, resolution, origin, derived provenance) and `render` metadata (current config, config version, render key, supported modes/ramps/resampling, legend). Legacy `RASTER_SERVING_NOT_IMPLEMENTED` remains for an unbound raster layer (no immutable asset binding, source type `cog`); a bound raster with unsupported tile mode returns `RASTER_TILE_MODE_UNSUPPORTED`, and a bound raster with a refused binding/CRS returns the specific refusal reason.
