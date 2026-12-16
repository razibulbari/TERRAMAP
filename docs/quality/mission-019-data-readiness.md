# Mission 019 — Terrain, hydrology and data readiness

- **Mission:** 019
- **Date:** 2026-12-15
- **Result:** No real dataset is qualified. The data foundation is assessed and
  the blockers are explicit. TERRAMAP cannot yet claim real-data terrain or
  hydrological analysis.

## 1. Terrain readiness matrix

| Source | Resolution | Vertical units / datum | NoData | Horizontal CRS | Coverage | Known accuracy and limits | Temporal relevance | Readiness |
|---|---|---|---|---|---|---|---|---|
| Copernicus DEM GLO-30 (TER-01) | 1 arc-second ~30 m | metres / EGM2008 | provider mask/quality layers; not file-verified | EPSG:4326 declared | Global; Khulna and upstream basins | DSM, not bare earth; <4 m LE90 global, <6 m CE90; local delta errors unknown | Acquired 2011-2015; static | Technically possible; licence reviewed, but file/CRS not verified and no ingestion approval |
| Copernicus DEM GLO-90 (TER-02) | 3 arc-seconds ~90 m | metres / EGM2008 | not file-verified | EPSG:4326 declared | Global | Lower resolution; DSM | 2011-2015 | Possible coarse screening only after qualification |
| SRTMGL1 v003 (TER-03) | 1 arc-second ~30 m | metres / EGM96 | void-filled; not file-verified | WGS84 declared | 60N-56S | C-band radar surface; 2000 vintage; vegetation/structure bias; posting oversamples true resolution | 2000-02-11 to 2000-02-21 | Possible legacy/validation reference; not a bare-earth delta model |
| NASADEM_HGT v001 (TER-04) | 1 arc-second ~30 m | metres / EGM96 for merged HGT | source/count layers | WGS84 declared | 60N-56S | Reprocessed SRTM; still radar surface; EGM96 vs ellipsoid warning | SRTM 2000 | Possible; vertical reference must be checked carefully |
| ALOS AW3D30 v4.1 (TER-05) | 1 arc-second ~30 m | metres / EGM96 | masks/quality files | ITRF97/GRS80 product definition | Global | Optical DSM; 5 m RMS target; canopy/buildings present; infill varies | ALOS 2006-2011 | Possible cross-check; not bare earth |
| MERIT DEM v1.0.3 (TER-06) | 3 arc-seconds ~90 m | metres / EGM96 | not verified | WGS84 declared | 90N-60S | Bias-reduced composite; improved flat floodplains but not local LiDAR; dual licence | SRTM 2000 + AW3D30 2006-2011 | Blocked by licence uncertainty/share-alike and resolution |
| National/agency DEM | unknown | unknown | unknown | unknown | Bangladesh | Not an open current product found; historical FAP 19 lead not open | unknown | Not qualified |

### Terrain constraints in TERRAMAP today

- Raster georeferencing supports affine GeoTIFF tags only; `ModelTransformation`
  is unsupported.
- Four raster operations exist: `summary_statistics`, `masked_statistics`,
  `range_mask`, `window_extract`.
- No vertical datum conversion is enabled (V-02); all vertical transforms are
  refused until grids and datum rows are verified.
- Delta terrain caution remains required for elevation/flood/drainage products
  until validated against surveyed local control.
- No real raster has been ingested. Terrain analysis is supported only for
  synthetic fixtures at present.

## 2. Hydrology readiness matrix

| Source / capability | What the data really contains | Observation vs model | Resolution | Licence position | Delta/coastal limits | Readiness |
|---|---|---|---|---|---|---|
| HydroSHEDS v1.1 core (HYD-01) | DEM, conditioned elevation, DIR flow direction, ACC/ACA accumulation, flow length, mask | Model-derived from SRTM conditioning, not observed flow | 3/15/30 arc-seconds (~90 m at 3") | HydroSHEDS v1: use allowed with attribution; no stand-alone redistribution | Thin embankments can vanish at 3"; low-relief delta routing uncertain; v2 not available for Asia | Technically possible for screening; licence reviewed, no approval; file not verified |
| HydroRIVERS v1.0 (HYD-02) | Vector reaches; topology (`NEXT_DOWN`, `MAIN_RIV`), upstream/catchment area, modelled long-term discharge (`DIS_AV_CMS`) | Network/discharge model-derived; discharge downscaled from WaterGAP, not gauged | 15 arc-seconds (~500 m) | Same HydroSHEDS licence | Cannot resolve Khulna tidal creeks; wetland/delta discharge uncertainty acknowledged | Possible network/topology baseline after qualification; not observed discharge |
| HydroBASINS v1.c (HYD-03) | Nested Pfafstetter polygons; topology and upstream area | Model-derived from HydroSHEDS flow direction | 15 arc-seconds (~500 m) | Same HydroSHEDS licence | Coastal/small basins inherited uncertainty; virtual connections possible | Possible basin screening; not surveyed boundaries |
| MERIT Hydro v1.0.1 (HYD-04) | dir, upa, elv, upg, wth, hnd; no discharge attribute | Model-derived from MERIT DEM and water masks | 3 arc-seconds (~90 m) | Dual CC BY-NC / ODbL, share-alike, written permission for full redistribution | Documented poor channel bifurcations and below-sea-level coastal areas; braided/anabranching width gaps | Blocked by licence and delta accuracy; no qualified input |
| JRC Global Surface Water v1.5 (HYD-05) | Observed/classified Landsat water occurrence, seasonality, recurrence, transitions | Observed/classified, not flow routing; no flow direction/accumulation/discharge | 30 m | Free use with acknowledgement | Paddy and seasonal flooding can read as seasonal water; small/turbid water harder; L7 gaps | Possible observed water baseline after qualification; not hydrology routing |
| UNOSAT water extent (HYD-06) | Single-event water extent | Satellite-detected single event | Vector | All rights reserved; license quarantine | Not a time series | Blocked by licence and unknown CRS |
| BWDB HIMS/FFWC/BRIMS (HYD-07) | Observed water level, rainfall, discharge, sediment, salinity; FFWC forecasts; BRIMS river inventory | Mixed observed and modelled; BRIMS provisional, not legal reference | Station points / vector views | Paid, residency-restricted, no open licence found | In-situ validation is valuable; redistribution unclear | Blocked by licensing/access; not a redistributable layer |
| BFIS GeoPortal (part of ENV-06) | Forestry/land-cover layers, no national elevation/flow grid | varies | varies | Copyrighted; terms page not fully retrievable | Not a terrain/hydrology source | Blocked |

### Upstream/downstream extent

Khulna is a coastal delta district. Its hydrology cannot be analysed inside the
district polygon. Future watershed work must use an extent covering the
Brahmaputra, Ganges and Tista (and connected transboundary) upstream basins and
the downstream coastal/tidal outlet. Existing global products cover that extent,
but no basin analysis has been run and no qualified boundary is available.
HydroSHEDS/HydroBASINS users should select the relevant Pfafstetter basin
polygons, not clip the network to the Khulna District border.

### What TERRAMAP can and cannot claim

- Can claim: data sources and their attributes were researched; model-derived
  routing/discharge is not described as observed; no real hydrology data is
  ingested.
- Cannot claim: validated delta drainage, flood modelling, tidal hydrology,
  discharge estimation, watershed delineation or water-quality analysis.
- Not yet supported: a hydrological modelling subsystem, time-series analysis
  and vertical datum conversion. These are out of scope for Mission 019.

## 3. Readiness categories

| Capability | Status | Reason |
|---|---|---|
| Terrain analysis on synthetic fixtures | Supported | Existing raster pipeline and tests |
| Terrain analysis on qualified real DEM | Technically possible but missing qualified input | Licence-reviewed DEM candidates exist, but no file inspection, no internal-use approval, vertical conversion disabled |
| Drainage/routing on qualified real data | Technically possible but missing qualified input | HydroSHEDS/MERIT Hydro exist, but licensing/approval and delta validation are incomplete |
| Observed water baseline | Technically possible but missing qualified input | JRC GSW licence reviewed; no approval/file check |
| Gauged discharge/water level analysis | Blocked by licensing/access | BWDB paid/residency-restricted, no open licence |
| National authoritative boundary analysis | Blocked by authority/lineage/licence | No qualified boundary; ADM-01 quarantine and R1 unresolved |
| High-resolution delta/flood modelling | Blocked by insufficient resolution/accuracy | Global 30-90 m DEMs are surface models; no local bathymetry/embankments/LiDAR |
| Vertical datum conversion | Blocked by CRS/datum uncertainty | V-02 open; all vertical conversion refused |
| Real-time flood forecasting | Not yet supported by TERRAMAP | No forecasting subsystem, no qualified gauge feed |

## 4. Temporal dataset metadata (Workstream F)

Current `dataset_version` fields already separate:

- `observation_start`, `observation_end`, `observation_precision`
- `publication_date`, `publication_precision`
- `acquired_at` (ingestion time)
- `version_label`, `supersedes_id`, `checksum_manifest`
- `quality_summary` JSONB (optional extra metadata)

Source requirements expose missing first-class fields:

| Required concept | Current support | Example source requirement |
|---|---|---|
| Observation/acquisition date or period | Yes: `observation_start/end` + precision | Landsat/Sentinel per-scene acquisition; SRTM 2000-02-11 to 2000-02-21 |
| Publication/release date | Yes: `publication_date` + precision | WorldCover v200 2022-10-28; COD-AB reviewed 2025-06-01 |
| Dataset version date | Partial: `version_label` is a label, not necessarily a date | geoBoundaries build date 2023-12-12; Copernicus DEM release 2024_1 |
| Processing date | No first-class field; only `quality_summary` | Sentinel processing baseline/date; MERIT DEM release 2018-10-15 |
| Validity/effective boundary date | No first-class field; only `quality_summary` | COD-AB valid from 2023-05-21; boundaries created 2010-01-01 |
| Ingestion date | Yes: `acquired_at` | automatic |

**Decision:** no schema change in Mission 019. No real dataset is ingested, so a
migration now would add unused columns and a migration risk without a qualified
consumer. The current model is sufficient to store distinct observation and
publication dates and to preserve `quality_summary` until a source is approved.
If a real dataset is approved later, add reversible migration fields
(`version_date`, `processing_date`, `valid_from`, `valid_to` where supplied) and
keep them separate from `observation_*` and `publication_date`. The qualification
rule already refuses a manifest record that does not state observation/boundary
and release dates separately.

## 5. Data quality validation framework (Workstream H)

New reusable dataset-level rules in
`backend/app/modules/qualification/service.py`, tested by 22 unit tests:

| Rule code | What it checks | Why it matters | Severity | Source-specific? | Reproducible? |
|---|---|---|---|---|---|
| `QUAL_STATUS_VALID` | Status is in the documented model | Prevents silent approval labels | Blocking | No | Yes |
| `QUAL_IDENTITY_PRESENT` | Source ID, provider, dataset name, theme | Prevents anonymous/ambiguous sources | Blocking | No | Yes |
| `QUAL_METADATA_RECORDED` | Coverage, format, original producer, lineage, temporal object | Missing metadata blocks qualification | Blocking | No | Yes |
| `QUAL_TEMPORAL_DATES_DISTINCT` | Observation/boundary and publication/release dates both recorded separately | Prevents substituting publication date for observation | Blocking | No | Yes |
| `QUAL_TECHNICAL_CRS_AND_FILE_VERIFIED` | File inspected, actual CRS verified with evidence/SRID, 64-hex SHA-256 | Prevents metadata-only technical approval and unverified CRS | Blocking | No | Yes |
| `QUAL_TECHNICAL_NOT_CLAIMED` | Records that technical qualification is not claimed | Honest evidence state | Info | No | Yes |
| `QUAL_LICENCE_EVIDENCE_PRESENT` | Licence name, URL/evidence, terms note, attribution | Prevents unsupported licence approval | Blocking | No | Yes |
| `QUAL_PERMISSIONS_DOCUMENTED` | All five approved decisions are booleans; all five term assessments are recorded; coherence rules | Keeps use-specific permissions explicit | Blocking | No | Yes |
| `QUAL_UNAPPROVED_PERMISSION` | A non-approval/restrictive status cannot have an approved permission true | Default deny cannot be bypassed | Blocking | No | Yes |
| `QUAL_INTERNAL_USE_EVIDENCE` | Internal approval needs internal permissions true and terms supporting them | Prevents implicit internal approval | Blocking | No | Yes |
| `QUAL_PUBLICATION_EVIDENCE` | Publication needs internal + public view approved and terms support | Internal use does not grant publication | Blocking | No | Yes |
| `QUAL_REDISTRIBUTION_EVIDENCE` | Redistribution needs public download + redistribution approved and terms support | Publication does not grant download | Blocking | No | Yes |
| `QUAL_RESTRICTIVE_STATUS` | Quarantined/rejected resolves to no permission | Publication safety | Info | No | Yes |
| `QUAL_INGESTION_IDEMPOTENT` | Same source/version/checksum is an idempotent repeat | Prevents misleading duplicate versions | Informational classification | No | Yes |
| `QUAL_VERSION_CONTENT_CONFLICT` | Same source/version with different checksum | Version identity integrity | Blocking classification | No | Yes |
| `QUAL_DUPLICATE_CONTENT` | Same checksum under another source/version | Prevents silent duplicate ingestion | Blocking classification | No | Yes |
| `QUAL_INGESTION_NEW` | No duplicate/conflict found | Normal new version path | Allowed classification | No | Yes |

Existing vector/raster pipeline rules remain unchanged. Existing vector rules
cover geometry presence/emptiness/type/family/validity, duplicate geometry and
duplicate features, CRS declaration/identification/mismatch, extent within CRS
area, dimensions, and round-trip integrity. Missing administrative hierarchy
checks, duplicate feature identifiers and required-attribute checks are **not**
implemented because no qualified administrative schema exists yet. They are
recorded as future rules, not approximated now.

No arbitrary universal thresholds were added. File size, timeout, coordinate
and feature limits remain the existing configured values.

## 6. Scientific independence (Workstream I)

- **Source metadata agreement** is not accuracy. Provider counts and CRS
  declarations were read from provider pages/APIs; no file was inspected.
- **Technical validity** (geometry validity, CRS agreement) was not tested for
  any real dataset.
- **Geometric plausibility** and **independent positional accuracy** were not
  assessed. No second copy of the same provider dataset was used as accuracy
  evidence.
- Analytical geometry tests from Mission 018 use hand-derived control values;
  Shapely and PostGIS both use GEOS and are not treated as independent engines.
- For future real-data qualification, the required evidence is an independent
  reference (survey control, published control points or a documented
  independent measurement) with provenance, not another copy of the same file.
- No claim of absolute geographic accuracy is made for any source.

## 7. Mission 018 carry-forward status

| Item | Status in Mission 019 | Evidence |
|---|---|---|
| 500 000-feature performance profile (V-203/V-234) | Re-run on a disposable seeded database: staging 242 294.59 ms, peak Python 753 473 044 bytes, bbox p95 101.34 ms, attribute p95 55.19 ms, join p95 81.50 ms, tile p95 1 033.98 ms, area 775.31 ms, distance 1 794.55 ms, count 300.01 ms; 0 ceiling failures; buffer_geodesic skipped; staging time/memory and tile latency remain limits | `docs/quality/mission-019-bench-500k.json` / `.md`; `docs/quality/mission-019-report.md` §12 |
| Rust runtime in Docker | Checked against the Docker runtime; outcome recorded in the mission report | `backend/rust/terramap-spatial`; Mission 018 report |
| Local Rust toolchain discrepancy | Local `cargo 1.100.1` and `rustc 1.100.1` are present at this access; Mission 018 reported them absent. Tests/clippy were run and recorded | Command output in mission report |
| Raster interoperability | Rasterio is absent from the host `.venv`; CI writer-interop job remains the environment for the GDAL/Rasterio test. Skipped local coverage recorded | `.venv` import check; `.github/workflows/ci.yml` |
| Independent geometry checks | Mission 018 analytic fixtures remain; no new engine added | Mission 018 report |
| Geodesic buffer | Polygonal approximation; segment count 16 in demo, 64 in accuracy test; vertex error about 0.098% at 100 m/64 segments; area within 1% of circle | Mission 018 report |
| Benchmark environment capture | Mission 018 report records PostgreSQL/PostGIS/GEOS, Python, OS and CPU; Docker runtime versions recorded in Mission 019 report where observed | `docs/quality/mission-018-report.md`, Mission 019 report |

## 8. Mission 020 update — real-file readiness and carry-forward audit

### 8.1 Readiness changes

| Item | Mission 020 evidence | Readiness after Mission 020 |
|---|---|---|
| ENV-02 WorldCover 2021 v200 tile | COG valid; EPSG:4326; 0 blocking/warning; Khulna bbox pixels all valid classes; CC BY 4.0 terms confirmed | Technically and geographically qualified for broad internal land-cover context only; not approved, not ingested |
| TER-01 Copernicus DEM GLO-30 2024_1 | Three COG tiles cover Khulna bbox; EPSG:4326 horizontal; no vertical GeoKey; no nodata; warning `RASTER_NODATA_DECLARED` | Horizontally technically qualified; vertical reference unknown; not qualified for datum-dependent elevation/flood work; not approved or ingested |
| Khulna boundary | HDX/geoBoundaries technically valid; Khulna ADM3 model conflicts; World Bank geometrically incompatible | No boundary qualified; V-242 file checks closed; V-03/V-04/R1/model conflict remain open |
| Vertical conversion (V-02) | GeoTIFF vertical GeoKey reading fixed and exposed; host/Docker PROJ lacks EGM2008/EGM96 grids (`us_nga_egm08_25.tif`, `us_nga_egm96_15.tif`) | Still blocked; all vertical conversion refused |
| Real-data ingestion | All permissions false; `INGEST_SYNTHETIC_ONLY` unchanged; seed version conflict and multi-asset provenance untreated | Real ingestion still unsupported; no dataset ingested |

### 8.2 Carry-forward audit (Workstream F)

| Item | Finding in Mission 020 | Change? |
|---|---|---|
| Independent geometry verification | Shapely 2.1.2/GEOS 3.13.1 on the host and PostGIS/GEOS are not independent engines. Boundary comparison used the same GEOS engine plus pyproj geodesic areas; it measures consistency, not positional truth. No survey control exists. | No new engine. No accuracy claim. |
| `ModelTransformation` GeoTIFF tags | Still unsupported for georeferencing. The inspected Copernicus DEM and WorldCover files use ModelPixelScale + ModelTiepoint, so their verified extents are unaffected. | Unchanged limitation; V-234 remains open. |
| Raster interoperability | Host `.venv` still lacks rasterio; real file headers were read by the TERRAMAP reader and pixels by tifffile. CI writer-interop remains the GDAL/Rasterio environment. | Unchanged; no GDAL dependency added. |
| Geodesic buffer approximation | Not re-measured; Mission 018/019 result (about 0.098% vertex error at 100 m with 64 segments; demo 16 segments) remains the recorded limit. | No change; no new claim. |
| Rust extension in Docker | Still absent from the runtime image; NumPy 2.5.5 remains the supported default. No Rust code changed. | Unchanged; V-234/V-248/V-249 remain recorded. |
| NumPy default backend | Still the correct default: no evidence of a bottleneck requiring a change; Rust tests/clippy not rerun because no Rust code changed. | Unchanged. |
| 500 000-feature benchmark reproducibility | Mission 019 measured results are preserved as the baseline. Mission 020 did not re-run the 55-minute+ benchmark because no vector staging, query, join or tile code changed; no optimization was made. Environment (PostgreSQL 16.4 / PostGIS 3.4.3 / host Python 3.14.5) is unchanged. | Baseline retained; no performance claim added. |
