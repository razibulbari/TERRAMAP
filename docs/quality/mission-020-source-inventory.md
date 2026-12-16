# Mission 020 — Updated source inventory and qualification status

- **Mission:** 020
- **Access date:** 2026-12-15 (UTC)
- **Machine-readable manifest:** `docs/quality/mission-020-sources.json`
- **Gate evaluation:** `docs/quality/mission-020-qualification.json`
- **File evidence:** `docs/quality/mission-020-file-inspection.json`
- **Base inventory:** `docs/quality/mission-019-source-inventory.md` (34 sources)

This inventory updates the Mission 019 metadata-only inventory with Mission 020
file inspection. The detailed rows for all 34 sources, including coverage,
temporal fields, format, declared CRS, lineage, licence and evidence URLs, remain
in `mission-019-source-inventory.md` and the JSON manifests. This update records
what changed after actual files were obtained and checked.

## 1. Summary

- Sources recorded: **34**
- Effective status counts:
  - `TECHNICALLY_QUALIFIED`: **2** (TER-01 Copernicus DEM, ENV-02 WorldCover)
  - `LICENCE_REVIEWED`: **16**
  - `METADATA_REVIEWED`: **1** (ADM-08)
  - `QUARANTINED`: **12** (ADM-01, ADM-02, ADM-03, ADM-04, ADM-05, TER-06,
    HYD-04, HYD-06, HYD-07, ENV-06, HUM-06, HUM-07)
  - `REJECTED`: **3** (ADM-06, ADM-07, ADM-09)
  - Approved statuses: **0**
- Duplicate source IDs: none. Duplicate checksums: none.
- Allowed to ingest: **false**. Allowed to publish: **false**. Allowed to
  redistribute: **false**.
- All five permissions are `false` for all 34 sources.

No source is approved. `TECHNICALLY_QUALIFIED` means that file-level technical
evidence was checked; it is not a licence or ingestion approval.

## 2. Sources changed by file inspection

| Source ID | Dataset (observed version) | Files inspected | Actual CRS (file) | Technical qualification | Geographic qualification | Licence / permissions | Updated notes |
|---|---|---|---|---|---|---|---|
| ADM-01 | HDX COD-AB Bangladesh v03 | GeoJSON ZIP + SHP ZIP; ADM0-3 GeoJSON members | OGC:CRS84 -> EPSG:4326 lon/lat; SHP `.prj` WGS84 | Met (64 ADM2 / 507 ADM3 valid, no duplicates/overlaps, hierarchy exact) | Not met (Khulna City Corporation is one ADM3, not 5 city thanas; R1/V-03/V-04 open; vintage/accuracy unproven) | Terms CC BY-IGO; all permissions false; no approval | V-242 file checks done; status remains `QUARANTINED` |
| ADM-04 | geoBoundaries gbOpen BGD v6 ADM2/ADM3 | ADM2 + ADM3 GeoJSON | OGC:CRS84 -> EPSG:4326 lon/lat | Met (64 ADM2 / 544 ADM3 valid, no duplicates/overlaps, containment complete) | Not met (R1 lineage unresolved; national outline differs from HDX; empty shapeISO; no parent P-code; accuracy unproven) | Terms CC BY 3.0 IGO; all permissions false; no approval | Khulna ADM3 has 14 children matching 9 upazilas + 5 city thanas; remains `QUARANTINED` |
| ADM-05 | World Bank Official Boundaries Admin 2, Version 2 (Latest), metadata date 2026-12-10 observed | Global Admin 2 GeoJSON (497,995,795 bytes); 64 BGD features extracted | Header OGC:CRS84; BGD subset verified EPSG:4326 | Not met (BOM in every property name/value; 2 small overlaps; no ADM3) | Not met (Khulna 2,034.619 km2 vs HDX 3,633.627 km2; centroid 25.7 km offset; all 64 districts differ >1 km2) | Terms CC BY 4.0; all permissions false; no approval | Release label conflicts with Mission 019 v3 note; observed label recorded; remains `QUARANTINED` |
| TER-01 | Copernicus DEM GLO-30 2024_1 | 3 tiles: N21, N22, N23 at E089 | EPSG:4326 horizontal in GeoKeys; no vertical GeoKey | Met horizontally (3 x 3600² float32; COG; coverage complete; warning: no nodata value) | Not met for vertical/datum-dependent use (vertical EGM2008 only in handbook, not encoded; V-02 blocked; DSM not bare earth; no local accuracy) | Terms COP-DEM free licence; all permissions false; no approval | Status `TECHNICALLY_QUALIFIED`; no ingestion |
| ENV-02 | ESA WorldCover 2021 v200, tile N21E087 | Original COG map tile | EPSG:4326 in GeoKeys | Met (36000² uint8; COG; nodata 0; 98,438,180 bbox pixels all valid classes; 0 blocking/warning) | Met for broad internal land-cover context only (global 76.7% +/- 0.5%; no Khulna-local accuracy; not for change detection/regulatory use) | Terms CC BY 4.0 with attribution; all permissions false; no approval | Status `TECHNICALLY_QUALIFIED`; primary candidate for a future first controlled ingestion; not ingested |

## 3. Sources with no new file inspection in Mission 020

The remaining 29 sources keep their Mission 019 rows and statuses. Their
licence, access and blocker evidence is unchanged:

- **Administrative (metadata/gov only or rejected):** ADM-02 SoB, ADM-03 NSDI,
  ADM-06 GADM, ADM-07 FAO GAUL 2015, ADM-08 FAO GAUL 2024/2025, ADM-09 OSM.
- **Terrain:** TER-02 Copernicus DEM GLO-90, TER-03 SRTMGL1, TER-04 NASADEM,
  TER-05 AW3D30, TER-06 MERIT DEM.
- **Hydrology:** HYD-01 HydroSHEDS, HYD-02 HydroRIVERS, HYD-03 HydroBASINS,
  HYD-04 MERIT Hydro, HYD-05 JRC Global Surface Water, HYD-06 UNOSAT, HYD-07
  BWDB.
- **Land cover / satellite:** ENV-03 CLMS LC100, ENV-04 Dynamic World, ENV-05
  MODIS MCD12Q1, ENV-06 BFD/BFIS, SAT-01 Landsat Collection 2, SAT-02
  Sentinel-2.
- **Population:** HUM-03 WorldPop R2025A, HUM-04 GHS-POP, HUM-05 HRSL, HUM-06
  Kontur, HUM-07 BBS PHC 2022.

No synthetic fixture was used as a substitute for real-data verification. All
synthetic fixture rows and Aster Vale evidence are unchanged.

## 4. Where each state is recorded

| State | Where recorded |
|---|---|
| Source identity, lineage, metadata, licence terms | `mission-019-sources.json`, `mission-019-licence-register.md`, Mission 020 manifest |
| File acquisition, SHA-256, format, CRS, geometry/raster checks, topology, pixel statistics | `mission-020-file-inspection.json` |
| Technical and geographic qualification stages, permissions, gate evaluation | `mission-020-sources.json`, `mission-020-qualification.json` |
| Boundary decision and V-242 closure | `mission-020-boundary-qualification.md` |
| Dataset verification and licence decisions | `mission-020-dataset-verification.md` |
| Full mission report and blockers | `mission-020-report.md` |
