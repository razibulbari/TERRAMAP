# TERRAMAP — Architecture Specification (Phase 0, revision 3)

- **Status:** For final review
- **Date:** 2026-12-12
- **Scope:** Khulna District, Bangladesh; designed for more districts and countries
- **Reading order:** this document, then `database-design.md`, `api-contracts.md`, `phase-0-migration-plan.md`, `verification-tasks.md`, then the ADRs

---

## 1. Principles (fixed)

1. Original datasets are immutable.
2. Every published layer has traceable provenance.
3. Dataset, dataset version and published layer are different things.
4. Original CRS information is preserved.
5. WGS84 is never assumed for measurement.
6. Raster and vector processing are separate.
7. Time is data: observation date differs from publication date.
8. Scientific processing is separate from visualisation.
9. The design extends to other regions without code change.
10. No microservices.
11. No invented dataset availability or metadata.

---

## 2. System shape

One codebase. Two processes from one image: **API** and **worker**. One PostgreSQL/PostGIS database. One storage backend behind an interface.

```
Browser (React + TS + MapLibre)
   │ HTTPS
Reverse proxy (TLS, compression, rate limit, static frontend)
   │
   ├── /api/v1/*   → API process (FastAPI)
   ├── /tiles/*    → API process, tile route
   └── /files/*    → API process, permission-checked streaming
                        │
        ┌───────────────┼────────────────┐
   PostgreSQL        Storage backend    Job table
   + PostGIS         (filesystem today,  (same DB,
   (catalog,          S3 later)           SKIP LOCKED)
    features,
    jobs, audit)
                        ▲
                    Worker process (same image)
                    ingest → validate → transform → publish
```

**No other services.** No Redis, no broker, no tile microservice, no search engine.

### Why one image, two processes

The worker must run heavy GDAL work without starving API threads. Same code, different entrypoint, so there is no duplicated model or logic.

---

## 3. Modules and dependency rules

```
app/
├── core/          config, errors, logging, security primitives
├── db/            engine, session, base, types
├── modules/
│   ├── regions/       region tree, analysis CRS
│   ├── catalog/       dataset, version, asset
│   ├── ingest/        source registration, fetch to bronze
│   ├── processing/    validate, raster, vector, crs, tiles-build
│   ├── publication/   layers, frames, styles, publish gate
│   ├── tiling/        tile provider, cache
│   ├── analysis/      zonal stats, area/length, profiles, change
│   ├── provenance/    lineage queries, STAC generation
│   ├── iam/           identity provider, policy
│   └── audit/         audit log
├── api/v1/        routers, thin
└── worker/        entrypoint and task registry
```

**Dependency rule (enforced by an import linter in CI, not by habit):**

```
api → modules/*/service → modules/*/repository → db
core ← everything
modules/* must not import api
worker must not import api
analysis must read catalog only through catalog.service
iam must not import catalog, and catalog must not import iam.policy internals
```

A module may import another module's **service interface**. It may not import another module's repository, ORM models or queries.

**Why `iam` is isolated:** the policy function is pure. It receives ids and plain attributes. This prevents a cycle between identity and catalogue, and makes the policy unit-testable without a database.

---

## 4. Data model in one paragraph

A **region** is a place with a level, a code, a boundary and an analysis CRS. A **dataset** is a stable identity with a publisher and a licence. A **dataset version** is one immutable observation of that dataset, with its own CRS, vertical datum, resolution, observation dates and publication date. An **asset** is a file of a version, with a checksum. A **layer** is a publication view over one version, with a style and a tile mode. A version can back zero, one or many layers. Nothing published is ever edited; a correction is a new version.

---

## 5. Ingestion and publication pipeline

```
1 register   → dataset (draft); licence permissions copied from the licence default (deny unless reviewed)
2 fetch      → bronze asset; SHA-256; immutable; the only network step
3 inspect    → CRS from the file header; vertical datum; unit
4 validate   → blocking rules; unknown CRS fails; missing PROJ grid for a transform fails
5 gate       → licence permissions resolved; version override if present
6 normalise  → silver clip to region mask + 5 km buffer; index in PostGIS
7 build      → vector: features or PMTiles if over the threshold
               raster: COG + profile; tiles served on demand
8 stac       → generate Item; omit unknown fields; record warnings
9 publish    → layer row, tileset row, cache purge, old layer deprecated
10 audit     → append-only record of every transition
```

**Blocking validation rules (v1):**

| Code | Rule |
|---|---|
| `CRS_MISSING` | CRS not present in header or sidecar |
| `CRS_UNKNOWN_SRID` | SRID not in the registry |
| `GEOM_INVALID` | Geometry fails validity check |
| `GEOM_TYPE` | Geometry type differs from the declared type |
| `VERT_DATUM_MISSING` | Elevation product without a vertical datum |
| `PROJ_GRID_MISSING` | A required transformation grid is not installed |
| `CHECKSUM_MISMATCH` | Stored file does not match the recorded checksum |
| `LICENCE_UNREVIEWED` | No permission row exists and the licence needs curator review |
| `EXTENT_EMPTY` | Extent does not intersect the declared region |

Warnings do not block. They are stored in `validation_report` with severity `warning`.

---

## 6. CRS and spatial accuracy policy

1. Originals are never reprojected. A reprojection writes a new derived asset.
2. CRS comes from the file header or sidecar. A web page is not evidence.
3. Storage and interchange CRS is EPSG:4326, with lon, lat order in JSON (GeoJSON / RFC 7946).
4. All metric computation uses the **region's** `analysis_srid`. Khulna District = **EPSG:32645 (UTM 45N)**, which covers 84°E–90°E. No global default.
5. Web Mercator (EPSG:3857) is for rendering only. A 3857 area or distance result is invalid.
6. Vertical datum is a required field on every asset and version. Allowed values: `EGM96`, `EGM2008`, `MSL`, `BTM`, `PWD_GAUGE`, `ELLIPSOIDAL`, `UNKNOWN`.
7. Accuracy is quoted, never computed. The system stores the publisher's statement as text, and a number only when the publisher states one.
8. Every transform writes a lineage row with source SRID, target SRID, PROJ pipeline, PROJ version and grid ids.
9. Elevation, flood and drainage products carry `delta_terrain_caution = true` until validated against surveyed control tied to a local tidal datum.

See ADR-007 for the vertical gate.

---

## 7. Serving architecture

### Vectors
- Features in PostGIS below the threshold (default 200 000, configurable).
- PMTiles for published immutable layers that pass eligibility (ADR-001).
- GeoJSON API with cursor pagination, capped at 5 000 features per response.

### Rasters
- COG in storage is authoritative.
- Published raster tiles are rendered on demand from the COG, with a long public cache.
- A raster PMTiles archive is optional and never the only route.

### Tiles
`TileProvider.get_tile(layer, version, z, x, y, fmt)` selects `pmtiles`, `on_demand` or `dynamic` from `layer.tile_mode`. The provider asks the storage backend for bytes. It never opens a file path.

### Cache
Local disk via the storage `cache/` namespace. Version-keyed. Published = public immutable, draft = private no-store. LRU, 20 GB, 30 days, all configurable (ADR-002).

---

## 8. Frontend architecture

React 18, TypeScript strict, Vite, MapLibre GL JS, TanStack Query, Zustand, Vitest, Playwright.

```
src/
├── app/         routes, providers, error boundary
├── features/    catalog, map, time, metadata, analysis, admin
├── components/  shared primitives
├── map/         map instance, source factories, style helpers
├── lib/         generated API client, formatters, guards
└── styles/
```

Rules:

- One `MapProvider` owns the map. No component creates a map.
- The frontend never reprojects and never computes authoritative area or length.
- Map state lives in one store and is mirrored into the URL so views are shareable.
- Server state lives in the query cache only; the store holds no dataset records.
- The metadata panel shows access route, permissions, CRS, vertical datum, both dates and quality limitations. "Not acquired" and "request only" are explicit states.

---

## 9. Cross-cutting rules

**Errors.** RFC 9457 `application/problem+json`, stable `code` enum, never reused.
**Jobs.** `POST /jobs` returns `202`; status is polled in phase 1.
**Audit.** Append-only, enforced by database trigger.
**Config.** Typed settings from environment, validated at startup, fail fast.
**Logging.** Structured JSON with a request id. No paths, no secrets.
**Licence gate.** Enforced in services, never in the router and never in the UI.

---

## 10. What this design does not do

- It does not fetch or store any dataset in Phase 0.
- It does not verify any vertical transform. All vertical conversion stays disabled until ADR-007's procedure has been run.
- It does not publish ADM-01. It stays quarantined (ADR-008, verification task V-03).
- It does not choose a production host or a CDN.

---

## 11. Phase map

| Phase | Goal | Exit criteria |
|---|---|---|
| 0 | Documentation, contracts, migration plan | This package approved; no code |
| 1 | Skeleton, DB, identity bootstrap, regions, catalogue read | App starts; region tree queryable; CI green |
| 2 | Ingest, bronze, validation, lineage, jobs | A version reaches `validated` with full audit |
| 3 | Tiling, cache, publication, styles, STAC | A published vector layer renders; STAC validates |
| 4 | Analysis endpoints and delta caution flag | Results state CRS and datum; golden tests pass |
| 5 | Hardening, second region, adapter parity | Adding a district needs no code change |

---

## 12. Mission 025 controlled pilot workflow (additive)

Migration `0021` adds structured licence evidence, candidate registration with
recomputed technical checks, candidate-bound pilot admissions, version/asset
provenance and curator vector-layer creation.

- **Licence evidence** is stored separately from review state/permissions;
  posting evidence never approves a licence.
- **Candidate** → **pending admission** → **curator decision** → **exact-byte
  ingestion** → **draft validation** → **publication** → **layer** is the only
  real-data pathway. Every step rechecks the earlier gates; no step grants a
  licence permission or bypasses default-deny.
- **Publication** refuses a linked admission that is missing or not approved;
  the layer endpoint accepts only published EPSG:4326 vector versions and
  stages through the existing vector path (on-demand MVT, no draft exposure).
- **Acquisition** uses an offline manifest with default-deny automatic gates,
  storage estimates and duplicate checks; district expansion stays planning
  only while Khulna boundary and real licences are unresolved.
- **Governance** remains default-deny: real Khulna is not registered,
  approved, ingested or analysed; `INGEST_SYNTHETIC_ONLY` stays active;
  synthetic tests are not real-world validation. See ADR-025.

---

## 13. Mission 026 downloads, map export and attribution (additive)

No migration is added; head stays `0021`. `catalog/attribution.py` builds
structured/text attribution from publisher, licence, version source URL,
snapshot date and `quality_summary`. `catalog/downloads.py` serves
`GET /assets/{id}/download` (`original`, `geojson`, `csv`) only with effective
`public_download`, verifies original checksums, bounds generated exports and
returns licence/attribution/provenance headers. `mapping/export.py` composes a
server-side SVG map from published EPSG:4326 vector layers and refuses the
whole export when any requested layer lacks download permission; no basemap is
contacted. Catalogue summaries expose separate `availability` and structured
`attribution`. Real Mission 026 candidates are downloaded outside Git and
prepared as payloads only; none is registered, approved, ingested, published
or exportable. See ADR-026 and `docs/exports-and-attribution.md`.
