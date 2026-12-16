# Mission 019 — CRS and datum qualification matrix

- **Mission:** 019
- **Date:** 2026-12-15
- **Scope:** dataset families relevant to Khulna District, Bangladesh.
- **Decision rule:** declared CRS is provider metadata, not proof. Actual CRS
  must be read from the file and verified before technical qualification. Unknown
  or ambiguous CRS is refused or quarantined. No coordinate relabelling or
  unsupported datum conversion is permitted (ADR-007).

No file was inspected in Mission 019. Every `actual` value below is therefore
**not verified**; the table records what the provider documentation declares.

## 1. Dataset-family CRS matrix

| Family / sources | Declared CRS and datum (provider documentation) | Axis order and units | Actual CRS evidence | Vertical reference | Required transformation / grid | Qualification consequence |
|---|---|---|---|---|---|---|
| Administrative: ADM-01 HDX COD-AB | not stated in HDX metadata; secondary page says EPSG:4326 | unknown until file inspection | not verified | not applicable | must inspect file; no silent assignment | Quarantined; CRS unverified |
| Administrative: ADM-04 geoBoundaries | not stated in API; method paper says WGS84 standardisation | unknown until file inspection | not verified | not applicable | must inspect file | Quarantined |
| Administrative: ADM-02 SoB | BUTM 2010, WGS84 datum, Transverse Mercator (catalogue) | easting/northing, metres (catalogue) | not verified | not applicable | BUTM 2010 has no verified PROJ pipeline or `crs` row; would be refused | Quarantined |
| Administrative: ADM-05 World Bank / ADM-06 GADM / ADM-07 GAUL | not stated/verified in reviewed metadata | unknown | not verified | not applicable | must inspect file | Quarantined/Rejected |
| Terrain: TER-01 Copernicus DEM GLO-30 | EPSG:4326 horizontal; EGM2008 vertical | longitude/latitude; degrees horizontal, metres elevation | not verified | EGM2008 (EPSG:3855) per handbook | horizontal 4326 is identity; vertical transform needs verified grid/datum row (currently refused) | Licence reviewed; technical not verified |
| Terrain: TER-02 Copernicus DEM GLO-90 | EPSG:4326; EGM2008 vertical | degrees; metres | not verified | EGM2008 | same as GLO-30 | Licence reviewed; technical not verified |
| Terrain: TER-03 SRTMGL1 v003 | WGS84 horizontal; EGM96 vertical | degrees; metres | not verified | EGM96 geoid | vertical conversion refused until grid and datum row verified | Licence reviewed; technical not verified |
| Terrain: TER-04 NASADEM_HGT v001 | WGS84 horizontal; EGM96 for merged integer HGT | degrees; metres | not verified | EGM96; floating-point SRTM-only sub-products are ellipsoidal per User Guide | must not mix EGM96 and ellipsoidal heights | Licence reviewed; technical not verified |
| Terrain: TER-05 AW3D30 v4.1 | ITRF97/GRS80 product definition; EGM96 vertical | degrees; metres | not verified | EGM96 | horizontal/vertical file check required | Licence reviewed; technical not verified |
| Terrain: TER-06 MERIT DEM v1.0.3 | WGS84 horizontal; EGM96 vertical | degrees; metres | not verified | EGM96 | vertical conversion refused; dual licence quarantine | Quarantined |
| Hydrology: HYD-01/02/03 HydroSHEDS HydroRIVERS HydroBASINS | WGS84 horizontal; EGM96 for DEM/CON | degrees; metres for elevation; flat vector files | not verified | EGM96 for DEM/CON; none for vector | horizontal identity at 4326; vertical only if DEM used | Licence reviewed; technical not verified |
| Hydrology: HYD-04 MERIT Hydro | WGS84 horizontal; EGM96 vertical | degrees; metres | not verified | EGM96 | vertical conversion refused; dual licence quarantine | Quarantined |
| Hydrology: HYD-05 JRC Global Surface Water | EPSG:4326 per mirrored ISO metadata | degrees; classification values | not verified | none | horizontal identity if file agrees | Licence reviewed; technical not verified |
| Hydrology: HYD-06 UNOSAT; HYD-07 BWDB | HYD-06 unknown (seed null); HYD-07 not verified | unknown | not verified | not applicable/unknown | inspect only if permitted | Quarantined |
| Land cover: ENV-02 WorldCover / ENV-03 CLMS | EPSG:4326 | degrees; discrete classes | not verified | none | horizontal identity if file agrees | Licence reviewed; technical not verified |
| Land cover: ENV-04 Dynamic World | native Sentinel-2 UTM scene geometry | metres, per scene | not verified | none | would need explicit reprojection per scene; no global single CRS | Licence reviewed; technical not verified |
| Land cover: ENV-05 MODIS MCD12Q1 | MODIS sinusoidal grid | metres; exact EPSG not verified | not verified | none | explicit transform needed if used | Licence reviewed; technical not verified |
| Satellite: SAT-01 Landsat C2 | UTM/WGS84 per scene | metres, per scene | not verified | none | per-scene CRS metadata must be read; no global assumption | Licence reviewed; technical not verified |
| Satellite: SAT-02 Sentinel-2 | UTM/WGS84 per 100x110 km tile | metres, per tile | not verified | none | per-tile CRS metadata must be read; no global assumption | Licence reviewed; technical not verified |
| Population: HUM-03 WorldPop / HUM-05 HRSL | EPSG:4326 | degrees; persons per pixel | not verified | none | horizontal identity if file agrees | Licence reviewed; technical not verified |
| Population: HUM-04 GHS-POP | ESRI:54009 Mollweide, with an EPSG:4326 variant | metres (Mollweide) or degrees | not verified | none | explicit transform between 54009 and 4326; do not relabel | Licence reviewed; technical not verified |
| Population: HUM-06 Kontur / HUM-07 BBS | H3/WGS84 indexing for Kontur; aggregate tables for BBS | unknown/not applicable | not verified | none | inspect only if permitted | Quarantined |

Sources: provider documentation recorded in `mission-019-sources.json`; local
`pyproj` 3.7.2; ADR-007.

## 2. Required invariants

- `ST_SetSRID` only declares metadata; it never transforms coordinates.
- `ST_Transform` transforms coordinates only through an executable plan from the
  CRS service. Missing grids are refused, not ballparked.
- A declared CRS that disagrees with the file header is blocking.
- Missing or ambiguous CRS is `CRS_UNKNOWN` and is refused/quarantined.
- Axis order is not inferred from a generic assumption: callers pass
  x=easting/longitude and y=northing/latitude; PROJ runs with `always_xy=True`.
- Vertical conversion stays disabled until a grid inventory and verified
  `datum_transform` row exist (V-02).

## 3. Recommended analytical CRS strategies and limits

| Purpose | Recommended strategy | Limits and cautions |
|---|---|---|
| Administrative geometry storage/interchange | Store/keep source in EPSG:4326 for interchange; keep original source immutable | 4326 is not a measurement CRS. Do not use degrees for area/length/distance. |
| Khulna local distance and area | Projected EPSG:32645 (WGS 84 / UTM zone 45N) for Khulna District analyses | Khulna is near the western side of zone 45N; always record the zone and do not apply zone 45N metres to eastern districts. Distortion is small at district scale, not zero. |
| Eastern Bangladesh / national projected work | Use EPSG:32646 (UTM zone 46N) for eastern areas, or split analyses by zone; use geodesic calculations across zones | Bangladesh spans roughly 88°E-92.7°E, across UTM zones 45N and 46N. A single UTM zone is not valid for every national analysis. |
| Cross-zone or national measurement | Geodesic mode on EPSG:4326 for length/distance/area where supported; projected CRS only after explicit zone choice | Geodesic buffer is a polygonal approximation (Mission 018: about 0.098% vertex error at 100 m with 64 segments; demo uses 16 segments). Geodesic mode only for EPSG:4326. |
| National visualization | Display in EPSG:4326 or Web Mercator EPSG:3857 (MapLibre) | Web Mercator is for display only; it must never be used for measurement. |
| Terrain analysis | Use a projected CRS with explicit vertical datum; keep source DEM immutable | No vertical datum conversion until verified grids and datum row exist. Never mix EGM2008, EGM96 and ellipsoidal heights. |
| Hydrology | Use projected CRS for routing/distance and keep model CRS documented; store observed and model products separately | Do not treat model-derived flow direction or discharge as observed data. Transboundary basin extent must not be clipped to the district border. |
| Bangladesh national grid | BUTM 2010 is documented by SoB/NSDI but has no verified PROJ pipeline or `crs` row | Do not use BUTM data until the pipeline and parameters are verified and recorded. |

## 4. Vertical reference requirements

| Reference | Where seen | Status in TERRAMAP |
|---|---|---|
| EGM2008 (EPSG:3855) | Copernicus DEM GLO-30/GLO-90 | Declared by provider; no file check; conversion refused |
| EGM96 | SRTM, NASADEM merged HGT, AW3D30, MERIT DEM/Hydro, HydroSHEDS DEM/CON | Declared by provider; no file check; conversion refused |
| Ellipsoidal height | NASADEM floating-point sub-products warning; other ellipsoidal data | Must be labelled explicitly; must not be mixed with orthometric heights |
| Local tidal / PWD gauge / BTM | Historical Khulna context (ADR-007) | No verified transform; delta caution flag remains required |
| Unknown | Many administrative/vector sources and HYD-06 | Refused for any vertical operation |

No elevation product may be differenced with another product that has a
different or unknown vertical datum. No vertical datum conversion was performed
in Mission 019.

## 5. Mission 020 — file-level CRS evidence update

Mission 020 read the actual file headers and CRS declarations for five
candidates. This section supersedes the `not verified` entries above for those
files; all other rows remain provider-metadata-only. Full hashes, extents and
validation details are in `docs/quality/mission-020-file-inspection.json`.

| Source / file | File CRS evidence | Axis order / units | Vertical reference in file | Transformation / grid evidence | Consequence |
|---|---|---|---|---|---|
| ADM-01 HDX COD-AB GeoJSON members | Member `crs` is `urn:ogc:def:crs:OGC:1.3:CRS84`; verified EPSG:4326 | longitude, latitude; degrees | None | Identity to EPSG:4326 (same axis semantics); no datum shift | File CRS verified; boundary still not approved |
| ADM-01 HDX shapefile `.prj` | `GEOGCS["GCS_WGS_1984", ...]`; identifies as EPSG:4326 | lon, lat; degrees | None | Identity; SHP DBF counts 64 / 507 match GeoJSON | Cross-check of CRS and counts |
| ADM-04 geoBoundaries ADM2/ADM3 | Member `crs` CRS84; verified EPSG:4326 | lon, lat; degrees | None | Identity | File CRS verified; still quarantined |
| ADM-05 World Bank Admin 2 | Header `crs` CRS84; BGD subset verified EPSG:4326 | lon, lat; degrees | None | Identity | CRS verified, geometry incompatible; still quarantined |
| TER-01 Copernicus DEM N21/N22/N23 E089 | GeoKey 2048 = 4326 in all three tiles | lon, lat; degrees; heights in file units (metres per provider doc) | **No vertical GeoKey** (4096 absent); handbook EGM2008 is not encoded in the files | Horizontal identity only; `EPSG:4979 -> EPSG:3855` unavailable (missing `us_nga_egm08_25.tif`) | Horizontally qualified; vertical unknown; V-02 open |
| ENV-02 WorldCover N21E087 | GeoKey 2048 = 4326 | lon, lat; degrees; class values | None (not applicable) | Identity; 1/12,000 degree pixel (~10 m) | CRS verified; qualified for broad context only |

- **CRS84 handling:** the CRS service now maps explicit OGC:CRS84 aliases
  (`urn:ogc:def:crs:OGC:1.3:CRS84`, `urn:ogc:def:crs:OGC::CRS84`, `OGC:CRS84`,
  `CRS84`) to EPSG:4326 with longitude/latitude order and preserves
  `declared_as`. A missing CRS still gets no default and remains refused.
- **Vertical GeoKey fix:** the reader now uses the correct GeoTIFF keys (4096
  vertical CRS, 4097 citation, 4098 datum, 4099 units), exposes
  `vertical_crs_srid` and records the informational `RASTER_VERTICAL_REFERENCE`
  check. The existing 0014 namespace constraint already accepts `RASTER_*`
  codes; the application rule vocabulary is updated and `head` stays `0018`.
- **PROJ grid probe (host and Docker pyproj 3.7.2 / PROJ 9.5.1):** no grid
  files are present. `EPSG:4979 -> EPSG:3855` is unavailable and names
  `us_nga_egm08_25.tif`; `EPSG:4979 -> EPSG:5773` is unavailable and names
  `us_nga_egm96_15.tif`. No vertical conversion was attempted or allowed.
- **Recommended analytical strategies are unchanged:** EPSG:4326 for
  interchange, EPSG:32645 for Khulna local measurement, EPSG:32646 for eastern
  areas, geodesic or explicit zone split across zones, EPSG:3857 for display
  only, and no BUTM 2010 use until a verified PROJ pipeline and `crs` row exist.
  No vertical datum was silently assumed or converted.
