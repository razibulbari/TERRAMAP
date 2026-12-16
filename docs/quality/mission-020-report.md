# Mission 020 — Real candidate file verification and boundary qualification report

- **Mission:** 020
- **Date:** 2026-12-15 (UTC)
- **Starting commit:** `8aab96e11e454179b5eae6610b3468ad103a318e`
- **Branch:** `main`
- **Overall verdict:** **B**
- **ingestion / approval outcome:** **no real dataset approved, and no real dataset ingested.**
- **Required deliverables:** `mission-020-boundary-qualification.md`,
  `mission-020-dataset-verification.md`, `mission-020-report.md`, updated
  source inventory, qualification matrix, licence register, CRS matrix, data
  readiness and verification register.
- **Evidence files:** `mission-020-file-inspection.json`,
  `mission-020-sources.json`, `mission-020-qualification.json`.

## 1. Executive summary

Mission 020 verified actual candidate files instead of relying on provider
metadata. Original downloads were inspected for five candidates: HDX COD-AB
v03, geoBoundaries gbOpen BGD ADM2/ADM3, World Bank Official Boundaries Admin
2, Copernicus DEM GLO-30 2024_1 and ESA WorldCover 2021 v200. All hashes,
counts, topology checks, raster headers and pixel checks are reproducible in
`docs/quality/mission-020-file-inspection.json`.

**Verdict B** applies because two raster sources are technically qualified from
real files, and one is geographically qualified for a narrow internal context
use, but no source passes all gates for approval or ingestion. No Khulna
boundary is qualified. All five permissions remain `false` for all 34 sources,
and no licence or ingestion decision was recorded.

| Result | Evidence |
|---|---|
| ENV-02 WorldCover | Technically qualified and geographically qualified for broad internal land-cover context only; licence CC BY 4.0 confirmed; not approved, not ingested |
| TER-01 Copernicus DEM | Horizontally technically qualified; three tiles cover Khulna; no vertical GeoKey in files; vertical use not qualified; not approved, not ingested |
| Boundary ADM-01 HDX | File checks pass; Khulna ADM3 is one City Corporation, not five city thanas; governance/licence approval missing; `QUARANTINED` |
| Boundary ADM-04 geoBoundaries | File checks pass and 14 Khulna children match the TERRAMAP model; R1 lineage, ISO/P-code and national-outline differences block it; `QUARANTINED` |
| Boundary ADM-05 World Bank | BOM in attributes, two small overlaps, no ADM3, Khulna area 2,034.619 km2 vs 3,633.627 km2 for HDX; `QUARANTINED` |
| Other 29 sources | Mission 019 statuses retained; no new file obtained |
| V-242 | Closed as a file-check task; boundary remains unqualified |
| Code quality | Unit 318 passed, 12 skipped, 211 deselected; integration 211 passed; frontend 29 passed, typecheck and build passed |
| Migrations | Head remains `0018`; no new migration; `RASTER_VERTICAL_REFERENCE` added to the 0014 vocabulary tuple |

No institution was contacted, no permission was requested and no file whose
terms forbid the intended use was downloaded. No schema, permission model,
publication gate or `INGEST_SYNTHETIC_ONLY` guard was changed.

## 2. Repository and baseline audit

| Item | Observed |
|---|---|
| Repository root | `D:/Development/TERRAMAP` |
| Branch and starting commit | `main` at `8aab96e11e454179b5eae6610b3468ad103a318e`, clean tree |
| Starting migration head | `0018` |
| Baseline focused tests | 36 passed before changes |
| Host runtime | Python 3.14.5; pyproj 3.7.2 / PROJ 9.5.1; Shapely 2.1.2 / GEOS 3.13.1; NumPy 2.5.5; tifffile 2025.10.16; rasterio absent |
| Docker runtime | Docker 29.10.1; backend image Python 3.12.16, pyproj 3.7.2 / PROJ 9.5.1; `terramap_spatial` absent |
| Starting Docker stack | `backend`, `db`, `frontend`, `worker` healthy; migration head `0018` |
| Existing data | Synthetic Aster Vale demonstration and Mission 019 seed rows; all real licences deny-all |
| Git remote | `origin` = `https://github.com/razibulbari/TERRAMAP.git` |

The Docker daemon was not running after the session restart. Docker Desktop was
started from its installed location, and the stack was rebuilt and checked. No
existing application app or user file was closed or changed.

## 3. Scope, methods and verdict criteria

The verdict scale is:

- **A** — technically valid, geographically suitable, provenance documented and
  intended-use permission granted for a real dataset.
- **B** — partial qualification: some technical/geographic evidence is proven,
  but approval, ingestion or a required dataset remains blocked.
- **C** — no candidate passes technical and geographic checks.

Mission 020 uses **B**:

1. Real files were acquired only where public access did not conflict with the
   stated terms.
2. Each file was hashed and read without repair or silent reprojection.
3. Geometry was checked with Shapely/GEOS, geodesic areas with pyproj, local
   distances in UTM zone 45N (EPSG:32645), and raster headers/pixels with the
   project reader plus tifffile.
4. Technical, geographic, licence and permission gates stayed independent.
5. No permission was invented. No real-data download was treated as approval.
6. The default-deny permission rows and `INGEST_SYNTHETIC_ONLY` guard were kept.

**Verdict boundary:** technical agreement between two administrative files is
not positional accuracy evidence. A permissive licence label is not a TERRAMAP
approval. A file-level pass does not grant any permission.

## 4. Source inventory and candidate file evidence

The inventory has 34 sources. Mission 020 recorded `docs/quality/mission-020-sources.json`
and evaluated `docs/quality/mission-020-qualification.json`.

| Effective status | Count | Sources |
|---|---:|---|
| `TECHNICALLY_QUALIFIED` | 2 | TER-01, ENV-02 |
| `LICENCE_REVIEWED` | 16 | Mission 019 remaining candidates |
| `METADATA_REVIEWED` | 1 | ADM-08 |
| `QUARANTINED` | 12 | ADM-01 to ADM-05, TER-06, HYD-04, HYD-06, HYD-07, ENV-06, HUM-06, HUM-07 |
| `REJECTED` | 3 | ADM-06, ADM-07, ADM-09 |
| Approved | 0 | — |

- Duplicate source IDs: none. Duplicate checksums: none.
- `any_allowed_to_ingest`, `any_allowed_to_publish` and
  `any_allowed_to_redistribute`: all `false`.
- Five inspected candidates:

| Source | Original evidence | Key result |
|---|---|---|
| ADM-01 HDX COD-AB v03 | GeoJSON ZIP SHA-256 `49cfc8f8de5e88c97ce9dd23dc0b7739abca46224bdcf7107922fe2be30ef1d5`; SHP ZIP `ba16f446c95b785099966dbe7aece3f7b305f9404359896eaeb3aa802f808294` | CRS84/EPSG:4326; ADM2 64, ADM3 507; valid, no duplicates, no overlaps; Khulna ADM2 `BGD.004.005` area 3,633.627 km2; 10 ADM3 children |
| ADM-04 geoBoundaries BGD v6 | ADM2 SHA-256 `793fc0b2afcc3310d85777a7cc71ec6e9c0ca4cd24fd9c1695956257f46086e5`; ADM3 `6938a8a7100ffd19934f34f785c2508b1729c1484f2df61563ed166155006ef2` | CRS84; 64 ADM2, 544 ADM3; valid, no duplicates/overlaps; Khulna area 3,625.144 km2; 14 children match 9 upazilas + 5 city thanas |
| ADM-05 World Bank Admin 2 | Global file 497,995,795 bytes; SHA-256 `3170146a5fbe5ed0408a6a51414950ab0c932a131234fc06ce86bd9efdc09d9b` | 41,020 global features; 64 BGD ADM2; BOM in all raw property names/values; 2 small overlaps; Khulna area 2,034.619 km2 |
| TER-01 Copernicus DEM | N21 `94b35d2e…`, N22 `77e838ba…`, N23 `df72db4e…` (full hashes in JSON) | 3 tiles at E089, 3,600 x 3,600 float32, EPSG:4326 horizontal, no vertical GeoKey; 0 blocking, warning `RASTER_NODATA_DECLARED` |
| ENV-02 WorldCover N21E087 | 81,771,213 bytes; SHA-256 `a652fbd8e327ceb600d309f1934223a8d95d7ab0902dbc524c830aba9587b160` | 36,000 x 36,000 uint8; EPSG:4326; nodata 0; 0 blocking/warnings; Khulna bbox 98,438,180 pixels all valid classes |

World Bank live catalog page was observed as Version 2 (Latest), metadata date
2026-12-10. Mission 019 recorded v3. The observed label is recorded; the cause of
the discrepancy is not invented.

## 5. Khulna boundary qualification

Detailed results are in `docs/quality/mission-020-boundary-qualification.md`.

- **HDX COD-AB v03:** technically well formed. ADM0–ADM3 hierarchy is exact,
  64 ADM2 and 507 ADM3, 0 overlaps and 0 invalid features. Khulna ADM2 is
  `BGD.004.005` with bbox `[89.235525, 21.696090, 89.755063, 23.011732]` and
  geodesic area 3,633.627 km2. Its 10 ADM3 children are nine upazilas and one
  Khulna City Corporation (46.618 km2), not the five city thanas in the TERRAMAP
  seed model. `adm2_type` and `adm3_type` are null for all features.
  `valid_from` is 2023-05-21 for all features; this does not prove the geometry
  survey vintage. Blockers: V-03 quarantine, V-04 `isopen=false`, R1 lineage
  ruling, model conflict, vintage/accuracy evidence and missing approval.
- **geoBoundaries gbOpen BGD v6:** technically valid; 64 ADM2 and 544 ADM3;
  14 Khulna ADM3 children match TERRAMAP's 9 upazilas + 5 city thanas. Weaknesses:
  `shapeISO` empty for all features, no parent P-code field, geometry-only
  hierarchy (maximum parent gap 0.000467 km2), national area 139,852.019 km2
  against HDX ADM0 140,222.683 km2 (gap 2,004.969 km2, excess 1,634.304 km2),
  and R1 lineage unresolved.
- **HDX vs geoBoundaries Khulna ADM2:** symmetric difference 231.074 km2,
  Jaccard 0.9383, Hausdorff distance 15.872 km (UTM 45N), centroid offset
  1,007.6 m. Matching lineage labels do not make the files interchangeable.
- **World Bank Admin 2:** 64 BGD ADM2, all valid, 2 overlaps, no ADM3, BOM in
  every raw attribute name/value. Khulna is 2,034.619 km2, symmetric difference
  1,636.552 km2 against HDX, Hausdorff 27.472 km and centroid offset 25,746.4 m.
  Not suitable.
- **V-242:** closed. Count, validity, overlaps, containment, identifiers and CRS
  checks were run on all three obtainable boundary files and recorded.
- **Boundary outcome:** no authoritative Khulna boundary is confirmed. No
  boundary is suitable for ingestion, publication, public visualization, public
  download or redistribution. HDX is the preferred internal investigation
  reference only after governance fixes; geoBoundaries is the only inspected
  file matching the 14-unit model but is not independent.

No boundary file was altered or repaired; the World Bank Bangladesh subset used
for inspection is declared with its own SHA-256, while the original file hash is
the source identity.

## 6. ESA WorldCover 2021 v200 (ENV-02)

`docs/quality/mission-020-dataset-verification.md` §2 gives the full evidence.

- File: original COG map tile `ESA_WorldCover_10m_2021_v200_N21E087_Map.tif`,
  81,771,213 bytes, SHA-256
  `a652fbd8e327ceb600d309f1934223a8d95d7ab0902dbc524c830aba9587b160`.
- Raster: 36,000 x 36,000 pixels, uint8, nodata 0, EPSG:4326 from GeoKeys, pixel
  size 1/12,000 degree, extent `[87, 21, 90, 24]`, 1024 x 1024 tiles, DEFLATE,
  6 overviews, header before data; 0 blocking and 0 warning findings.
- Coverage: extent contains the Khulna ADM2 bbox. The full-resolution bbox
  window has 98,438,180 pixels, 0 nodata, and valid classes 10, 20, 30, 40, 50,
  60, 80, 90 and 95. The window is not clipped to Khulna District and is not a
  Khulna land-cover statistic.
- Geographic qualification: **yes, narrow**. Suitable for broad internal
  land-cover context/screening only. Global v200 accuracy is 76.7% +/- 0.5%; no
  Khulna-local accuracy exists. Not for parcel, embankment, regulatory, flood or
  high-accuracy boundary decisions. 2020 v100 and 2021 v200 used different
  algorithm versions and are not a clean change-detection series.
- Temporal: map represents 2021; v200 release date 2022-10-28; Product User
  Manual v2.0. The file carries no separate time tag beyond its name.
- Licence: CC BY 4.0 confirmed on ESA data-access page and Product User Manual;
  attribution `© ESA WorldCover project / Contains modified Copernicus Sentinel
  data (2021) processed by ESA WorldCover consortium`.
- Decision: `TECHNICALLY_QUALIFIED`, geographic stage passed for narrow context,
  all five permissions `false`, no approval and no ingestion.

**Why not ingest, even though terms allow use:**

1. No accountable curator approval exists; V-01 and V-07 are open. The local
   curator account is a demo account and was not used for self-approval.
2. `CC-BY-4.0` decisions are licence-wide and would affect unrelated datasets.
3. `INGEST_SYNTHETIC_ONLY` still blocks real descriptors; there is no HTTP
   ingestion endpoint.
4. The seed already contains `env-02-esa-worldcover` version `2021-v200` as a
   draft with no asset, and duplicate version labels are refused.
5. WorldCover is multi-tile; one tile covers Khulna, but the dataset version,
   asset list and checksum manifest need a controlled multi-asset plan.

## 7. Copernicus DEM GLO-30 2024_1 (TER-01)

Full evidence is in `mission-020-dataset-verification.md` §3.

- Three 1x1 degree tiles at E089 are required because the Khulna bbox reaches
  23.0117 N: N21 (8,968,468 bytes), N22 (48,006,919 bytes) and N23 (50,883,523
  bytes). All are original AWS Open Data COG files.
- Common header: 3,600 x 3,600 float32, EPSG:4326 horizontal, 1 arc-second pixel,
  geographic model, georeferenced, no nodata declared. Pixel arrays have
  12,960,000 finite values per tile and no value <= -999.
- Validation: 0 blocking failures; one warning per tile
  `RASTER_NODATA_DECLARED`.
- Horizontal coverage: union `[89, 21, 90, 24]` contains Khulna bbox. Horizontally
  complete.
- Vertical reference: **not encoded**. GeoKey 4096 (vertical CRS) is absent in
  all three files. The provider Product Handbook declares EGM2008 (EPSG:3855),
  but the file does not. No vertical datum was assumed.
- Grid probe: host and Docker PROJ 9.5.1 have no grids.
  `EPSG:4979 -> EPSG:3855` names missing `us_nga_egm08_25.tif`; `4979 -> 5773`
  names missing `us_nga_egm96_15.tif`. Vertical conversion is refused and V-02
  remains open.
- Geographic suitability: not qualified for vertical/datum-dependent analysis,
  embankment or flood modelling, or bare-earth claims. It is a DSM with global
  <4 m LE90 accuracy and no Khulna-local accuracy. Only horizontal file
  qualification passes.
- Licence: Copernicus DEM GLO-30 Free Licence permits use with DLR/Airbus
  COPERNICUS attribution; terms assessment is `permitted`, permissions remain
  `false`. Multi-tile ingestion also lacks a multi-asset provenance path.

## 8. Other real candidates and licence findings

- **Survey of Bangladesh / Bangladesh NSDI (ADM-02, ADM-03):** metadata only.
  SoB purchase terms forbid reproduction, alteration/display and export without
  written permission; NSDI is a portal without a separate licence. No purchase,
  download or contact was made. V-06/V-54 remain open.
- **GADM, FAO GAUL 2015, OpenStreetMap/Geofabrik:** rejected in Mission 019.
  No download.
- **FAO GAUL 2024/2025:** metadata only; licence and file checks remain open.
- **Other 20+ Mission 019 sources:** no new file obtained; status and blockers
  unchanged.
- No real licence was approved. All nine seeded real licences keep deny-all
  rows; no audit row was written for a real licence. V-01, V-02, V-03, V-04,
  V-05, V-06 and V-07 remain open.

## 9. CRS and vertical datum findings

- **OGC:CRS84:** HDX GeoJSON members, geoBoundaries files and the World Bank
  header declare OGC:CRS84. The CRS service now maps explicit CRS84 aliases to
  EPSG:4326 with longitude/latitude axis order and keeps `declared_as`. A
  missing CRS still receives no default and is refused.
- **HDX shapefile:** `.prj` is `GEOGCS["GCS_WGS_1984", ...]`, EPSG:4326 lon/lat;
  DBF counts 64/507 match GeoJSON.
- **Horizontal CRS in rasters:** both Copernicus DEM and WorldCover encode
  EPSG:4326 in GeoKey 2048.
- **Vertical GeoKey fix:** the ingestion reader previously used wrong vertical
  key numbers. It now uses 4096 (vertical CRS), 4097 (citation), 4098 (datum)
  and 4099 (units), exposes `vertical_crs_srid`, and emits informational
  `RASTER_VERTICAL_REFERENCE`. `RULE_CODES` and the 0014 vocabulary tuple include
  the code; the 0014 constraint already accepts `RASTER_*` names, so no new
  migration is needed.
- **No vertical conversion:** all three files lack vertical GeoKey 4096; PROJ
  lacks geoid grids in both host and Docker. No conversion was attempted.
- **Recommended strategies unchanged:** EPSG:4326 interchange, EPSG:32645 for
  Khulna local measurement, EPSG:32646 for eastern areas, geodesic or explicit
  split across zones, EPSG:3857 display only, and no BUTM 2010 use.
- Full file-level CRS evidence is appended in `mission-019-crs-matrix.md` §5.

## 10. Real datasets downloaded and ingested

**Downloaded and inspected (original bytes, temporary folder outside the
repository):**

| Candidate | Downloaded files |
|---|---|
| ADM-01 HDX | GeoJSON ZIP + SHP ZIP (both CRC-verified) |
| ADM-04 geoBoundaries | ADM2 GeoJSON + ADM3 GeoJSON |
| ADM-05 World Bank | Global Admin 2 GeoJSON (497,995,795 bytes); 64-feature BGD subset extracted for checks |
| TER-01 Copernicus DEM | 3 GeoTIFF tiles: N21, N22, N23 E089 |
| ENV-02 WorldCover | 1 original COG map tile N21E087 |

Original files are not committed or placed in application storage. Only hashes
and inspection results are tracked. The temporary download folder was deleted
after checks.

**Ingested into TERRAMAP:** **none.** No dataset version, asset, layer or
permission row was added; no bronze object was written for real data; no
publication occurred. Seed rows and the synthetic Aster Vale fixture are
unchanged. `INGEST_SYNTHETIC_ONLY` remains active.

## 11. Data validation and qualification engine results

Code changes and tests:

- New `backend/app/modules/qualification/inspection.py`: GeoJSON and GeoTIFF
  inspection. It reads file facts without repair or reprojection.
- `service.py`: stricter technical evidence requires positive verified CRS SRID,
  valid EPSG:4326 extent, dataset kind, vector counts/geometry types and zero
  invalid/empty/missing/duplicate features, or raster dimensions, bands, dtype,
  georeference and CRS agreement. Incomplete file identity evidence is rejected.
  Explicit `geographic` evidence is required for an approval status. A `stages`
  object separates source discovery, metadata, licence, file obtained, file
  inspected, technical qualification, geographic qualification, permission
  approval and ingestion approval.
- Raster reader: vertical GeoKey constants fixed, `vertical_crs_srid` added,
  `RASTER_VERTICAL_REFERENCE` emitted. Manifest key snapshot trailing whitespace
  removed.
- CRS service: explicit CRS84 aliases mapped.
- Synthetic writer: optional `vertical_srid` argument for tests only.
- Tests: new `test_file_inspection.py` (3 tests); updated
  `test_source_qualification.py` (30 tests), `test_crs.py` (15 tests) and
  `test_raster_validation.py` (10 tests). New assertions cover strict
  incomplete-evidence refusal, independent stage flags, CRS84 aliases and
  vertical GeoKey reporting/absence.

Validation evidence for real files is in `mission-020-file-inspection.json`
(69,488 bytes; generated `2026-12-15T19:56:35+00:00`). `mission-020-sources.json`
is 131,644 bytes and `mission-020-qualification.json` is 105,914 bytes.

## 12. Provenance and licensing verification

- Every inspected file has a SHA-256, byte size, format, source URL and access
  date in the evidence JSON. Archive members and the World Bank derived BGD
  subset have separate hashes.
- World Bank version discrepancy: live page observed **Version 2 (Latest)**,
  metadata date 2026-12-10, versus v3 in Mission 019. The observed label is
  recorded and the earlier label is not silently repeated.
- WorldCover licence and attribution confirmed from the official ESA page and
  Product User Manual. Copernicus DEM licence and required attribution confirmed
  from provider terms and handbook. HDX licence field remains `cc-by-igo` with
  unexplained `isopen=false`; geoBoundaries remains CC BY 3.0 IGO upstream.
- New manifest statuses: TER-01 and ENV-02 `TECHNICALLY_QUALIFIED`; 16
  `LICENCE_REVIEWED`, 1 `METADATA_REVIEWED`, 12 `QUARANTINED`, 3 `REJECTED`.
- All five permissions are `false` for every source. No licence approval, no
  permission row, no curator audit event and no publication.

## 13. Tests and CI results

### 13.1 Local results (2026-12-15)

| Check | Result |
|---|---|
| Backend compile | `python -m compileall -q app migrations`: exit 0 |
| Migration chain SQL | `alembic upgrade head --sql`: exit 0, 989 lines, head `0018` |
| Backend unit | `pytest -q -m "not integration"`: **318 passed, 12 skipped, 211 deselected**, 7.76 s |
| Fresh migration + seed | Disposable DB `terramap_m20test`, PostgreSQL 16.10 / PostGIS 3.7.0 / GEOS 3.15.1 / PROJ 9.8.1: `alembic upgrade head` exit 0, `python -m app.seed` exit 0 (crs=4, license=9, publisher=4, region=17, dataset=4, dataset_version=4, settings=4) |
| Backend integration | `pytest -q tests/integration` on the fresh seeded DB: **211 passed**, 31.04 s, 25 warnings |
| Frontend tests | Vitest: 3 files, **29 passed** |
| Frontend typecheck | `tsc --noEmit`: exit 0 |
| Frontend build | Vite production build: exit 0 (chunk-size warning only) |
| New/changed focused tests | 62 passed including `test_every_emitted_rule_code_is_registered` |

A full unit run before the rule-code fix had one failure:
`test_every_emitted_rule_code_is_registered` because
`RASTER_VERTICAL_REFERENCE` was missing from `RULE_CODES`. The code was fixed in
`checks.py` and the 0014 vocabulary tuple, and the full rerun passed.

Host tests moved `.env` aside and restored it in the same command. The local
portable PostgreSQL server was used because Docker Desktop was not running at
the restart. No existing test was weakened or skipped to make a failure pass.

### 13.2 GitHub Actions

GitHub Actions run **49852476872** on documentation commit `3aeb2be` concluded
**success**: the `backend`, `migrations`, `rust`, `writer-interop` and `frontend`
jobs all passed. The run URL is
https://github.com/razibulbari/TERRAMAP/actions/runs/49852476872. No Rust code
changed in Mission 020; the CI `rust` job still checked it.

## 14. Docker, migrations and backup/restore results

- **Docker daemon:** started Docker Desktop; Docker 29.10.1 available.
- **Build:** `docker compose build backend worker` exit 0; images
  `terramap-backend` and `terramap-worker` rebuilt.
- **Stack:** `docker compose up -d` exit 0; `terramap-db`, `terramap-backend`,
  `terramap-worker` and `terramap-frontend` up; backend/db/frontend healthy.
- **Migration job:** `terramap-migrate` exited 0; container backend
  `alembic current` reports `0018 (head)`; DB `alembic_version` is `0018`.
- **Health and readiness:** `GET http://127.0.0.1:8000/api/v1/health` -> 200
  `{"status":"ok"}`; `GET /api/v1/ready` -> 200 with `db`, `storage`, `cache`,
  `storage_range_test` all `true` and `status: ready`; `/api/v1/version` -> 200.
- **Frontend and proxy:** root `http://127.0.0.1:5173/` -> 200; proxy
  `http://127.0.0.1:5173/api/v1/health` -> 200; proxy `/api/v1/ready` -> 200
  with all readiness checks true.
- **Data check:** Docker database has 0 allowed real-licence permissions; the
  existing demonstration data is synthetic and seed data. No real dataset asset
  was added.
- **Fresh migration evidence:** the full 0001–0018 migration chain and seed were
  applied to the disposable portable database used for integration tests. Docker
  migration was applied to the existing compose database; no schema change was
  introduced by Mission 020.
- **Backup/restore:** not run in Mission 020. No real ingestion, storage
  mutation or schema change occurred, so there was no new data to protect.
  Mission 017/018/019 backup/restore evidence remains valid and unchanged.
- **Runtime limitation:** `terramap_spatial` remains absent in the Docker backend
  image; NumPy is the supported default.

## 15. Performance and Mission 018/019 carry-forward audit

| Item | Mission 020 finding | Action |
|---|---|---|
| Independent geometry verification | Shapely/GEOS host and PostGIS/GEOS share the same geometry engine; boundary comparison used GEOS plus pyproj geodesic areas. No independent survey control exists. | No independent engine added; no positional accuracy claim. |
| 500 000-feature benchmark | Mission 019 baseline retained: staging 242.3 s / 753 MB peak; bbox p95 101.34 ms; attribute p95 55.19 ms; join p95 81.50 ms; tile p95 1,033.98 ms; 0 ceiling failures. | Not re-run: no vector staging, query, join, tile or benchmark code changed; no optimization or speedup claimed. |
| `ModelTransformation` GeoTIFF tags | Still unsupported. Inspected DEM and WorldCover use ModelPixelScale + ModelTiepoint, so verified extents are unaffected. | Limitation unchanged (V-234). |
| Raster interoperability | Host `.venv` lacks rasterio. Real headers were read by the project reader and pixels by tifffile. | CI writer-interop remains the GDAL/Rasterio environment; no GDAL dependency added. |
| Geodesic buffer approximation | Not re-measured; Mission 018/019 result (~0.098% vertex error at 100 m with 64 segments; demo 16) remains the recorded limit. | No new claim. |
| Rust extension / NumPy default | Rust still absent in Docker image; no Rust code changed. | NumPy remains default; Rust tests/clippy not re-run locally. |
| 2026-12-15 environment | Host Python 3.14.5, PostgreSQL 16.10/PostGIS 3.7.0 portable, Docker 29.10.1, frontend Node build passed. | Environment recorded. |

## 16. Files created or modified

**New code and scripts**

- `backend/app/modules/qualification/inspection.py`
- `backend/scripts/mission020_file_audit.py`
- `backend/scripts/mission020_qualification.py`

**Modified code**

- `backend/app/modules/crs/service.py`
- `backend/app/modules/ingestion/raster.py`
- `backend/app/modules/ingestion/checks.py`
- `backend/app/modules/ingestion/synthetic.py`
- `backend/app/modules/qualification/service.py`
- `backend/migrations/versions/0014_rule_code_namespaces.py`

**Tests**

- `backend/tests/unit/test_file_inspection.py` (new)
- `backend/tests/unit/test_crs.py`
- `backend/tests/unit/test_raster_validation.py`
- `backend/tests/unit/test_source_qualification.py`

**Generated evidence**

- `docs/quality/mission-020-file-inspection.json`
- `docs/quality/mission-020-sources.json`
- `docs/quality/mission-020-qualification.json`

**New documentation**

- `docs/quality/mission-020-boundary-qualification.md`
- `docs/quality/mission-020-dataset-verification.md`
- `docs/quality/mission-020-source-inventory.md`
- `docs/quality/mission-020-report.md`
- `docs/adr/ADR-020-file-level-qualification-evidence.md`

**Updated documentation**

- `docs/quality/mission-019-boundary-report.md`
- `docs/quality/mission-019-source-inventory.md`
- `docs/quality/mission-019-crs-matrix.md`
- `docs/quality/mission-019-licence-register.md`
- `docs/quality/mission-019-qualification-matrix.md`
- `docs/quality/mission-019-data-readiness.md`
- `docs/verification-tasks.md`
- `docs/quality/README.md`
- `docs/README.md`
- `docs/capability-matrix.md`
- `README.md`

No real candidate file, temporary download, or virtual environment is tracked.

## 17. Database migrations and ADRs

- **Schema head:** `0018` — unchanged.
- **New migration:** none. The 0014 constraint
  `rule_code_namespaces` already permits `RASTER_*` names; only the vocabulary
  tuple in `0014_rule_code_namespaces.py` was extended with
  `RASTER_VERTICAL_REFERENCE`. Existing databases do not need an upgrade.
- **Alembic check:** `alembic heads` -> `0018 (head)`; `alembic upgrade head --sql`
  exit 0; integration database migrated fresh through 0018.
- **ADR-020:** `docs/adr/ADR-020-file-level-qualification-evidence.md` records
  reproducible file inspection, stricter technical evidence, independent stages,
  CRS84 aliases and vertical GeoKey handling. ADR-019 remains the source
  qualification decision.
- No permission, catalogue, licence, storage or publication schema was changed.

## 18. Git commits, remote push, blockers and limits

### 18.1 Commits and remote

- Implementation and evidence commit: `7da7c46f4de04244e5bbbe93b237c7a2671afe00`.
- Documentation commit: `3aeb2bec9023f5cd853dc93391e71fa43327653d`.
- GitHub Actions run **49852476872** on `3aeb2bec9023f5cd853dc93391e71fa43327653d`
  concluded **success**; all five jobs (`backend`, `migrations`, `rust`,
  `writer-interop`, `frontend`) passed:
  https://github.com/razibulbari/TERRAMAP/actions/runs/49852476872.
- A docs-only follow-up commit records this CI result.
- Remote: `https://github.com/razibulbari/TERRAMAP.git`, branch `main`.
- No force-push and no history rewrite.

### 18.2 Open blockers

| Blocker | Effect |
|---|---|
| No accountable curator licence/permission approval (V-01, V-07) | No source can be approved or ingested |
| `CC-BY-4.0` approval would be licence-wide | WorldCover approval needs a broader governance decision and version-level scope |
| `INGEST_SYNTHETIC_ONLY` retained; no HTTP ingestion endpoint | Real descriptors are blocked; enabling needs a deliberate guard change tied to an approved manifest |
| Seed already has `env-02-esa-worldcover` `2021-v200` | Duplicate version label would refuse registration; real ingestion needs a new version label or controlled plan |
| WorldCover is multi-tile | Requires multi-asset/version manifest plan before ingestion |
| Khulna boundary governance: V-03, V-04, R1 ruling | Boundary cannot be approved even though HDX/geoBoundaries pass file checks |
| Khulna ADM3 model conflict: HDX 9 upazilas + 1 City Corporation vs TERRAMAP 9 + 5 city thanas | Cannot select a boundary without a governance decision or model update |
| Boundary vintage and local accuracy unproven | No positional accuracy or current-authority claim |
| Vertical datum (V-02) | No vertical GeoKey in DEM; PROJ grids missing; no vertical conversion or datum-dependent elevation use |
| World Bank version label discrepancy (v3 vs Version 2 Latest) | Needs provider confirmation; file is unsuitable regardless |
| Rasterio absent locally; `ModelTransformation` unsupported; Rust absent in Docker | Existing limitations unchanged; CI covers writer interop |

### 18.3 Explicit capabilities after Mission 020

**TERRAMAP can claim:**

- Reproducible real-file inspection with SHA-256, CRS, geometry, topology and
  raster/pixel evidence for five candidates.
- A tested qualification model with independent stages, default deny, stricter
  technical evidence and explicit geographic evidence.
- Explicit OGC:CRS84 handling and correct vertical GeoKey reporting in raster
  ingestion.
- WorldCover 2021 v200 is technically valid and suitable only for broad
  internal land-cover context; Copernicus DEM tiles are horizontally valid.
- Khulna boundary file-level checks are complete and V-242 is closed.
- Local unit, integration, frontend, migration and Docker health checks pass as
  recorded.

**TERRAMAP cannot claim:**

- That any real dataset is approved, ingested, published or redistributable.
- That any Khulna boundary is authoritative, current, accurate or ready for
  ingestion.
- That Copernicus DEM has a verified vertical datum in its files or is suitable
  for flood, embankment or bare-earth analysis.
- That WorldCover has Khulna-local accuracy or supports regulatory or change
  detection use.
- That any licence label equals legal approval.
- That vertical conversion, BUTM 2010 or mixed-datum analysis is supported.
- That real-data ingestion is implemented or that any new performance result
  was measured.
