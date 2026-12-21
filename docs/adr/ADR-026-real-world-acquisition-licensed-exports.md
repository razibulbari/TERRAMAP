# ADR-026 — Deriving attribution from metadata, licence-gated downloads and SVG map export

Status: Accepted — 2026-12-21 (Mission 026)

## Context

Mission 025 left `GET /assets/{id}/download` missing, the catalogue labelled
`open` datasets as "Open download" even when no download route or permission
existed, and no map export or reusable attribution builder existed. Mission
026 also acquired free geographic candidates for Khulna/Bangladesh, but no
curator approval exists for any real licence.

The governing limits stay: `INGEST_SYNTHETIC_ONLY` default, default-deny
licences, no fabricated approvals, no redistribution contrary to terms, raw
downloads outside Git, and Khulna boundary `9+1` vs `9+5` remains unresolved.

## Decision

1. **No migration `0022`.** Attribution is derived from existing structured
   metadata (publisher, licence, version source URL/snapshot date and version
   `quality_summary`). Source URL enters through the existing
   `dataset_version.source_url` column via `SourceDescriptor.source_url`,
   `VersionSpec.source_url` and the optional `source_url` query parameter on
   `POST /curation/ingestions`. Migration head stays `0021`.
2. **One attribution builder.** `backend/app/modules/catalog/attribution.py`
   emits structured attribution and a compact text form from metadata only,
   including ODbL/OSM contributor text, generic licence/source text and
   synthetic notices. Catalogue, layer metadata, feature inspection, download
   headers and map export all call it; no component hardcodes separate text.
3. **Downloads use the existing permission floor.** `public_download` is the
   single effective permission for asset downloads (covering internal and
   public callers), combined with `public_view` coherence; version overrides
   may narrow but never widen. `GET /api/v1/assets/{asset_id}/download`
   supports `original` (any stored asset, checksum-verified), `geojson` and
   `csv` (only stored GeoJSON assets) with byte/feature limits. Generated
   GeoTIFF and other formats are refused, not approximated. The endpoint
   applies safe filenames, `private, no-store`, checksums, licence,
   attribution, version, timestamp and provenance headers.
4. **Map export is a server-side SVG composition of licensed vector layers.**
   `POST /api/v1/map-exports/` requires effective `public_download` and a
   renderable published EPSG:4326 vector source for every requested layer;
   any restricted layer refuses the whole export with per-layer reasons.
   Output includes title, extent, legend, scale bar, north indicator,
   attribution/licence text, timestamp, layer list and synthetic notice. No
   external basemap is contacted. Raster map export is out of scope for this
   mission.
5. **Catalogue availability is explicit.** Dataset summaries gain structured
   `availability` and `attribution` fields; the UI uses "Open access" for the
   access route, a separate Download column, licence/source links, attribution
   text and the exact download denial reason.
6. **Acquisition is separate from admission.** `backend/scripts/mission026_acquire.py`
   downloads public sources into `D:/Development/terramap-m026-data` outside
   Git and writes provenance/checksum records plus candidate payloads under
   `docs/quality/`. No candidate is registered, approved, ingested or
   published. ODbL-1.0, CC-BY-3.0-IGO and Natural Earth licence entries remain
   unreviewed with all permissions false until a human curator decides them.

## Consequences

- Real Khulna data is downloaded and candidate payloads are prepared, but
  remains unregistered, unapproved, un-ingested, unpublished and not
  exportable in TERRAMAP.
- A real download requires explicit curator review of the licence and
  `public_download` permission plus publication of the exact version.
- `geojson`/`csv` generation is synchronous and bounded; very large exports
  need a future asynchronous job design, not an unbounded request.
- GeoTIFF export is original-bytes only until a validated writer path exists.
- Attribution is metadata-derived; missing metadata stays null rather than
  being invented.
