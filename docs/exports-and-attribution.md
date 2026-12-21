# Exports, downloads and attribution (Mission 026)

This document defines the Mission 026 download, map export and attribution
contracts. Capability status is recorded in `docs/quality/mission-026-report.md`.

## 1. Permission model

- Viewing a dataset does not grant download rights. Analysis permission does
  not grant redistribution rights.
- Every asset download and every map export requires the effective
  `public_download` permission for the asset's published dataset version.
  The same permission covers authenticated internal downloads and anonymous
  public downloads; there is no implicit internal-download bypass.
- The licence row is a ceiling. A version override can narrow download or view
  permission but cannot widen it (`effective_permissions`).
- Anonymous callers without `public_view` or `public_download` get
  `403 EXPORT_NOT_PERMITTED` with a reason. Draft, unpublished or deleted
  versions return `404`; storage keys and filesystem paths are never returned.
- Real Khulna candidates remain unapproved: ODbL-1.0, CC-BY-3.0-IGO and the
  Natural Earth licence rows stay `unreviewed` with all permissions false.
  Prepared candidate payloads are not registered, approved, ingested, published
  or exportable.

## 2. Asset download API

`GET /api/v1/assets/{asset_id}/download?format=original|geojson|csv`

| Format | Availability | Behaviour |
|---|---|---|
| `original` | Any stored asset of a published, permitted version | Returns the immutable stored bytes after SHA-256 verification. Works for GeoJSON, GeoTIFF or any other stored asset format. |
| `geojson` | Stored `GEOJSON` assets only | Validated UTF-8 GeoJSON `FeatureCollection` or `Feature`; feature limit `TERRAMAP_EXPORT_MAX_FEATURES` (default 50,000); byte limit `TERRAMAP_EXPORT_MAX_BYTES` (default 100 MB). |
| `csv` | Stored `GEOJSON` assets only | One row per feature with properties plus geometry JSON; same feature and byte limits. |
| Generated GeoTIFF | Not implemented in Mission 026 | Refused with `422 UNSUPPORTED_FORMAT`; original GeoTIFF bytes remain downloadable via `format=original`. |

Wrong or unknown format returns `422 UNSUPPORTED_FORMAT`. Oversized exports
return `413 EXPORT_TOO_LARGE`. Checksum mismatch in storage is refused rather
than served.

Response headers include `Content-Disposition` with a sanitised filename,
`Cache-Control: private, no-store`, `ETag`, `X-Terramap-Asset-Sha256`,
`X-Terramap-Export-Sha256`, `X-Terramap-Export-Bytes`, `X-Terramap-Export-Format`,
`X-Terramap-Export-Timestamp`, `X-Terramap-Dataset`, `X-Terramap-Version`,
`X-Terramap-Licence-Code`, `X-Terramap-Licence-Url`, `X-Terramap-Attribution`
and `X-Terramap-Provenance`. The downloadable bytes for `original` are
unchanged; generated formats are deterministic from the stored asset. A JSON
sidecar manifest is not generated; metadata travels in the response headers.

## 3. Map export API

`POST /api/v1/map-exports/` with `{title, layers: [slug...], bbox: [minx, miny, maxx, maxy]}`

- Server-generated, print-ready **SVG** (`image/svg+xml`) with no external
  basemap request and no browser rendering dependency.
- Only published, renderable EPSG:4326 **vector** layers with staged features
  are supported. Raster export is not implemented in Mission 026.
- Every requested layer must resolve and allow effective `public_download` for
  the caller. If any layer is restricted, the whole export is refused with
  `403 EXPORT_NOT_PERMITTED` and an `errors` entry naming each layer and its
  reason (`SERVING_NOT_IMPLEMENTED`, permission denial, etc.). Restricted
  layers are never silently omitted or included.
- The composition includes the requested title, EPSG:4326 extent, layer legend,
  scale bar, north indicator, source attribution and licence text, export
  timestamp, layer slugs and a synthetic-data banner where the licence code is
  synthetic. Feature limit `TERRAMAP_MAP_EXPORT_MAX_FEATURES` (default 20,000);
  larger inputs return `413 EXPORT_TOO_LARGE`. Invalid bbox or empty layer list
  returns `422`.
- Response headers include `X-Terramap-Export-Timestamp`,
  `X-Terramap-Export-Format: svg`, `X-Terramap-Layers`,
  `X-Terramap-Attribution` and licence/provider/synthetic markers.

## 4. Attribution system

`backend/app/modules/catalog/attribution.py` builds attribution from structured
metadata: publisher, licence row, version source URL, version snapshot date and
`quality_summary` (`attribution`, `source_lineage`, `source_attributions`). It
never invents a source, licence, date or approval. ODbL/OpenStreetMap rows get
the required `© OpenStreetMap contributors` text and licence URL; generic
licences get publisher, licence name/code/URL and source URL; synthetic
licences get a `SYNTHETIC DATA` notice.

Structured attribution (`required`, `text`, `source_title`, `publisher`,
`licence_code`, `licence_name`, `licence_url`, `source_url`, `snapshot_date`,
`modification_notice`, `share_alike`, `synthetic`, `sources[]`) is exposed:

- in dataset catalogue summaries and version metadata (`attribution`,
  `availability`, `source_url`);
- in map layer metadata (`attribution`, `attribution_info`);
- in layer feature-list and single-feature inspection responses (`attribution`);
- in the catalogue UI and feature inspector;
- in download headers and SVG map export composition.

`docs/quality/mission-026-candidates/*.json` record the attribution text and
snapshot provenance prepared for each acquired source. Multi-source derived
products can supply `quality_summary.source_attributions` or
`quality_summary.attribution.sources`; the builder appends them to the source
list.

## 5. Catalogue availability

Dataset summaries expose `availability` with separate `viewable`, `public`,
`analyzable`, `downloadable`, `redistributable`, `download_reason` and `note`
fields. The UI replaced the misleading "Open download" access label with
"Open access" and shows a separate Download column, licence, source,
attribution text, download availability and reason, plus asset download links
only when the version is downloadable.
