# Mission 020 — Dataset verification: files, gates and licence evidence

- **Mission:** 020
- **Date:** 2026-12-15 (UTC)
- **Evidence:** `docs/quality/mission-020-file-inspection.json`,
  `docs/quality/mission-020-sources.json`,
  `docs/quality/mission-020-qualification.json`
- **Decision:** **no real dataset is approved or ingested.** Two raster sources
  are technically qualified at file level (ENV-02 WorldCover, TER-01 Copernicus
  DEM GLO-30); WorldCover is also geographically qualified for a narrow
  internal context use. All five permissions remain `false` for every source.
  The overall Mission 020 verdict is **B**.

Provider metadata, download, licence review, file inspection, technical
qualification, geographic qualification, permission approval and ingestion
approval are separate states. This document keeps them separate.

## 1. Status by source after file verification

| Source ID | Candidate / version | File obtained | File inspected | Technical qualified | Geographic qualified | Intended-use permissions approved | Ingestion approved | Effective qualification status |
|---|---|---|---|---|---|---|---|---|
| ADM-01 | HDX COD-AB v03 (GeoJSON and SHP ZIP) | Yes | Yes | Yes | No | No | No | `QUARANTINED` |
| ADM-04 | geoBoundaries gbOpen BGD ADM2/ADM3 | Yes | Yes | Yes | No | No | No | `QUARANTINED` |
| ADM-05 | World Bank Official Boundaries ADM2 (Version 2 latest) | Yes | Yes (BGD subset) | No | No | No | No | `QUARANTINED` |
| TER-01 | Copernicus DEM GLO-30 2024_1, three tiles | Yes | Yes | Yes (horizontal only) | No | No | No | `TECHNICALLY_QUALIFIED` |
| ENV-02 | ESA WorldCover 2021 v200, tile N21E087 | Yes | Yes | Yes | Yes (narrow internal context) | No | No | `TECHNICALLY_QUALIFIED` |
| ADM-02, ADM-03 | SoB / NSDI | No | No | No | No | No | No | `QUARANTINED` |
| ADM-06, ADM-07, ADM-09 | GADM / FAO GAUL 2015 / OSM | No | No | No | No | No | No | `REJECTED` |
| ADM-08 | FAO GAUL 2024/2025 | No | No | No | No | No | No | `METADATA_REVIEWED` |
| Other Mission 019 sources | Terrain, hydrology, land cover, satellite, population | No | No | No | No | No | No | Mission 019 status retained |

`TECHNICALLY_QUALIFIED` is not an approval. No record has an approved
permission. The evaluated manifest reports `any_allowed_to_ingest = false`,
`any_allowed_to_publish = false` and `any_allowed_to_redistribute = false`.

## 2. ESA WorldCover 2021 v200 (ENV-02) — technically and geographically qualified candidate

### 2.1 File identity and inspection

| Field | Observed value |
|---|---|
| Original file | `ESA_WorldCover_10m_2021_v200_N21E087_Map.tif` |
| Source URL | `https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N21E087_Map.tif` |
| Size | 81,771,213 bytes |
| SHA-256 | `a652fbd8e327ceb600d309f1934223a8d95d7ab0902dbc524c830aba9587b160` |
| Format | Cloud Optimized GeoTIFF; DEFLATE compressed; tiled 1024 x 1024; 6 overview levels; header before data |
| Raster | 36,000 x 36,000 pixels; 1 band; uint8; no data value = 0 |
| CRS | EPSG:4326 (GeoKey 2048 = 4326, WGS 84); geographic model; pixel size 1/12,000 degree (~10 m); origin [87, 24] |
| Extent | [87.0, 21.0, 90.0, 24.0] |
| Raster validation | 0 blocking failures; 0 warning failures; `RASTER_VERTICAL_REFERENCE` is info "no vertical GeoKey" |
| CRS verification | Read from GeoKeys; `actual_crs.status = verified`, SRID 4326 |
| Coverage | Tile extent contains the Khulna ADM2 bbox [89.235525, 21.696090, 89.755063, 23.011732] |

Pixels were decoded for the full-resolution Khulna bounding-box window (rows
11,859–27,647 and columns 26,826–33,061; 98,438,180 pixels; not clipped to the
Khulna polygon):

| Class | Pixels | Fraction of window |
|---|---:|---:|
| 10 Tree cover | 12,542,362 | 0.127414 |
| 20 Shrubland | 1,225 | 0.000012 |
| 30 Grassland | 802,739 | 0.008155 |
| 40 Cropland | 21,565,886 | 0.219081 |
| 50 Built-up | 647,173 | 0.006574 |
| 60 Bare / sparse vegetation | 874,375 | 0.008882 |
| 80 Permanent water bodies | 26,262,627 | 0.266795 |
| 90 Herbaceous wetland | 475,654 | 0.004832 |
| 95 Mangroves | 35,265,939 | 0.358255 |
| 0 No data | 0 | 0 |

The class values are all valid classes; the decoded window has no nodata
pixels. The box includes land and water outside Khulna District, so the
fractions are a coverage check, not a Khulna land-cover statistic.

### 2.2 Geographic qualification

- **AOI:** Khulna District bounding box.
- **Coverage complete:** Yes, the tile contains the full bbox.
- **Suitable for intended use:** Yes, only for **broad internal land-cover
  context/screening**.
- **Limits:** Global v200 overall accuracy is 76.7% +/- 0.5% (Product User
  Manual v2.0 and Validation Report). No Khulna-local accuracy assessment
  exists. Wetland, mangrove and shrub classes are weaker. The map represents
  2021; 2020 v100 and 2021 v200 used different algorithm versions, so the two
  maps are not a clean change-detection series. It is not suitable for parcel,
  embankment, regulatory, flood or high-accuracy boundary decisions.
- **Temporal evidence:** v200 map represents 2021; released 2022-10-28; Product
  User Manual version 2.0. The file itself does not carry a time tag beyond the
  version in its name.

### 2.3 Licence evidence and decision

- **Licence:** Creative Commons Attribution 4.0 International (CC BY 4.0),
  confirmed on the ESA WorldCover data-access page and the Product User Manual:
  free of charge and without restriction of use, with attribution and citation.
- **Required attribution (map/layer):** `© ESA WorldCover project / Contains
  modified Copernicus Sentinel data (2021) processed by ESA WorldCover
  consortium`.
- **Citation:** Zanaga et al. (2022), ESA WorldCover 10 m 2021 v200 (DOI listed
  by ESA).
- **Terms assessment:** all five actions recorded as `permitted`; attribution
  required.
- **TERRAMAP approval:** **none.** All five permissions are `false`. The licence
  terms are evidence, not an approval. No curator review or permission decision
  was recorded; the audit log and `licence_permission` rows are unchanged.

### 2.4 Why ingestion did not occur

1. **No curator approval.** V-01 and V-07 remain open. No accountable curator
   made a licence or permission decision. The only local curator account is a
   demo account; using it to approve a real licence would be self-approval, not
   an independent governance decision.
2. **The approval model is licence-wide, not file-specific.** Approving
   `CC-BY-4.0` would grant permissions to all datasets on that licence in the
   catalogue, not only to the inspected WorldCover tile. That requires a
   broader governance decision and version-level narrowing decisions.
3. **No real-data ingestion path is enabled.** `INGEST_SYNTHETIC_ONLY` still
   blocks non-synthetic descriptors. There is no HTTP ingestion endpoint; the
   pipeline is called by scripts/tests. Enabling real ingestion requires a
   deliberate guard change that binds ingestion to approved manifests.
4. **Version conflict in the seed.** The seed already has
   `env-02-esa-worldcover` version `2021-v200` as a draft with no asset. The
   registration path refuses a duplicate version label. A real ingestion would
   need a new version label or a controlled plan for this seed row.
5. **Multi-tile dataset.** WorldCover is a global tiled product. One tile covers
   Khulna, but the dataset identity, version, asset list and checksum manifest
   must be defined before registration.

Result: ENV-02 is a **technically and geographically qualified candidate** and
the primary candidate for a future first controlled ingestion. It is not
approved, not ingested and not published.

## 3. Copernicus DEM GLO-30 2024_1 (TER-01) — technically qualified, vertical reference not encoded

### 3.1 Files inspected

Three 1x1 degree tiles at E089 are required because the Khulna ADM2 bbox reaches
23.0117 N. All are AWS Open Data Copernicus DEM GLO-30 COG files, read from the
original downloads:

| Tile | SHA-256 | Size (bytes) | Extent | Min / max / mean (file units) |
|---|---|---:|---|---|
| N21 E089 | `94b35d2eb374dd8b7dd4d79710344668d1de8ffb6d954fd14d8755b36e3430bd` | 8,968,468 | [89, 21, 90, 22] | -4.791 / 32.413 / 0.873 |
| N22 E089 | `77e838ba588ab5016c3f713f46a194e0a90118e673e78cd363fcc3d3191177d3` | 48,006,919 | [89, 22, 90, 23] | -6.999 / 28.216 / 3.995 |
| N23 E089 | `df72db4e2f875ceeb0944f72616f40cea4a31acf608d2712198d9b8d57288013` | 50,883,523 | [89, 23, 90, 24] | -11.007 / 28.595 / 7.866 |

Common header facts: 3,600 x 3,600 pixels; 1 band; float32; EPSG:4326 horizontal
(GeoKey 2048 = 4326); 1 arc-second pixel; geographic model; georeferenced; no
nodata value declared; tiled/compressed COG structure. Raster validation has
0 blocking failures and one warning per tile: `RASTER_NODATA_DECLARED`. Pixel
arrays contain 12,960,000 finite values each and no values <= -999.

### 3.2 Coverage and vertical reference

- **Horizontal coverage:** the union of the three tile extents
  [89, 21, 90, 24] contains the Khulna bbox. Horizontally complete.
- **CRS verification:** EPSG:4326 was read from every file header.
- **Vertical reference:** **not encoded.** Every file has GeoKeys 1024 (model
  type), 1025 (raster type), 2048 (geographic CRS 4326), 2049 (citation), 2054
  (angular units), 2057/2059 (ellipsoid). GeoKey 4096 (vertical CRS) is absent.
  The provider Product Handbook declares EGM2008 (EPSG:3855), but the file does
  not carry that declaration. No vertical datum was assumed.
- **Transformation availability:** PROJ 9.5.1 / pyproj 3.7.2 on the host and in
  Docker have no grid files. `EPSG:4979 -> EPSG:3855` is unavailable and names
  the missing grid `us_nga_egm08_25.tif`; `4979 -> 5773` names
  `us_nga_egm96_15.tif`. V-02 remains open and all vertical conversion remains
  refused.
- **Geographic suitability:** not qualified for vertical/datum-dependent
  analysis, embankment/flood modelling or bare-earth terrain claims. It is a
  DSM, not a bare-earth DTM, with global <4 m LE90 accuracy and no Khulna-local
  accuracy. It is technically qualified for horizontal file checks only.

### 3.3 Licence

The Copernicus DEM GLO-30 Free Licence (2024_1) permits reproduction,
distribution, communication and adaptation with required attribution. The
required attribution is the DLR/Airbus COPERNICUS wording. Terms assessment is
`permitted` for all five actions; **permissions remain `false`** and no curator
approval exists. Multi-tile ingestion would also need a multi-asset provenance
model not present in the current manifest/registration path.

## 4. Other real candidates investigated (status unchanged)

- **Survey of Bangladesh / Bangladesh NSDI (ADM-02, ADM-03):** public metadata
  only; SoB purchase terms forbid reproduction, alteration/display and export
  without written permission; NSDI is a portal without a separate licence. No
  purchase, download or contact was made.
- **GADM (ADM-06), FAO GAUL 2015 (ADM-07):** rejected in Mission 019 for
  non-commercial/restrictive terms and public-distribution restrictions. No
  download was made.
- **OpenStreetMap / Geofabrik (ADM-09):** ODbL share-alike and no authoritative
  completeness evidence; rejected as an authoritative boundary; no download.
- **FAO GAUL 2024/2025 (ADM-08):** metadata only; licence and file checks still
  not verified.
- **All other Mission 019 sources** (SRTM, NASADEM, AW3D30, MERIT, HydroSHEDS,
  JRC GSW, CLMS, Dynamic World, MODIS, Landsat, Sentinel-2, WorldPop, GHSL,
  HRSL, UNOSAT, BWDB, BFIS/BBS): no new file was obtained in Mission 020. Their
  Mission 019 status and blockers remain as recorded in
  `mission-019-source-inventory.md` and `mission-019-licence-register.md`.
- **World Bank Admin 2 (ADM-05):** downloaded because the Bank page labels it
  Public/CC BY 4.0. The file failed geographic and technical qualification for
  Khulna (see `mission-020-boundary-qualification.md`).

## 5. Queryable/permission decisions and attribution

| Source | Terms assessment | Internal view | Internal analysis | Public view | Public download | Redistribution | Attribution required | Approved |
|---|---|---|---|---|---|---|---|---|
| ADM-01 HDX COD-AB | P | false | false | false | false | false | BBS, OCHA/HDX, licence, changes | none |
| ADM-04 geoBoundaries | P | false | false | false | false | false | BBS/OCHA, geoBoundaries, licence, changes | none |
| ADM-05 World Bank | P | false | false | false | false | false | World Bank, CC BY 4.0, changes | none |
| TER-01 Copernicus DEM | P | false | false | false | false | false | © DLR/Airbus COPERNICUS wording | none |
| ENV-02 WorldCover | P | false | false | false | false | false | © ESA WorldCover project / modified Copernicus Sentinel data (2021) | none |
| SoB (ADM-02) | X | false | false | false | false | false | none established | none |
| GADM, GAUL 2015, OSM, remaining Mission 019 sources | as recorded | false | false | false | false | false | as recorded | none |

No licence was approved. No permission row was written. No source was
represented as authoritative merely because it is widely used. No institution
was contacted and no permission was requested.

## 6. Reproducibility

- The evidence JSON records file sizes, SHA-256 values, feature counts,
  geometry checks, topology metrics, raster headers, pixel statistics and
  validation results.
- Re-running `backend/scripts/mission020_file_audit.py --input-dir <dir>` on the
  same original downloads reproduces the evidence. Re-running
  `backend/scripts/mission020_qualification.py` rebuilds and evaluates the
  Mission 020 manifests.
- Original candidate files are not stored in the repository or in application
  storage. Only hashes and inspection results are tracked. No candidate file was
  altered or silently repaired: the World Bank BGD subset used for geometry
  inspection is a declared derived subset with its own SHA-256; the original
  file hash remains the source identity hash.
