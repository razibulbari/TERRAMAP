# TERRAMAP — Mission 026 report: real-world data acquisition, licensed exports and Khulna readiness

Date: 2026-12-21

## 1. Executive summary

Mission 026 moved TERRAMAP from a synthetic GIS laboratory to a usable
real-data **ingestion/export-ready** platform without bypassing governance:

1. Seven freely reusable Khulna/Bangladesh candidate sources were downloaded
   from OpenStreetMap, geoBoundaries and Natural Earth, with raw files kept
   outside Git, SHA-256 checksums, extents, extraction parameters, licence
   metadata and prepared candidate payloads recorded.
2. A metadata-derived attribution system now feeds catalogue summaries, layer
   metadata, feature inspection, download headers and map exports. It never
   invents a source, licence, date or approval.
3. `GET /api/v1/assets/{asset_id}/download` is implemented for `original`,
   `geojson` and `csv` with effective `public_download` enforcement, checksum
   verification, size/feature limits and licence/attribution/provenance
   headers. Generated GeoTIFF is refused; original stored GeoTIFF bytes are
   supported when licensed.
4. `POST /api/v1/map-exports/` generates a print-ready SVG map composition from
   published EPSG:4326 vector layers, refusing the whole export when any
   requested layer lacks download permission; no external basemap is used.
5. The catalogue now separates viewability/downloadability, replaces the
   misleading "Open download" access label with "Open access", shows licence,
   source, attribution, download availability and the exact denial reason.
6. Synthetic integration tests exercise the full download/export/attribution
   workflow (9 new tests). Full local regression passed: backend unit 379
   passed / 13 skipped, integration 251 passed, frontend 45 passed,
   typecheck/build exit 0.
7. Docker Compose images were rebuilt and the stack brought up healthy on
   2026-12-21 (DB, backend, worker, frontend). A Playwright Chromium browser
   check passed against the Compose stack: catalogue "Open access" label,
   separate Download column/status, dataset detail attribution and denial
   reason, and the Map Explorer "Export map (SVG)" control. Evidence:
   `docs/quality/mission-026-docker-smoke.json`,
   `docs/quality/mission-026-browser.json`, `docs/quality/mission-026-catalogue.png`,
   `docs/quality/mission-026-map.png`. The browser check used synthetic demo
   data only; no real Khulna layer was viewed.
8. **No real Khulna dataset was registered, approved, ingested, published or
   made exportable.** ODbL-1.0, CC-BY-3.0-IGO and the Natural Earth licence
   rows remain `unreviewed` with all permissions false. The `9+1` vs `9+5`
   boundary discrepancy and V-02 vertical limitation remain open.

## 2. Initial and final commit hashes

- Initial baseline: `1d961e31ffa598eadc38f311f47d7332f12ed724` (`main == origin/main`).
- Mission 026 delivery commit: `e14ca7ce5e2c473a010cadac59f9b1079833a889`
  (`Mission 026: real-world acquisition, licensed downloads and map export`),
  pushed to `origin/main` (`1d961e3..e14ca7c  main -> main`) without force or
  history rewrite.
- A docs-only follow-up commit adds `mission-026-ci.json` and this report
  update; its commit hash and CI confirmation are reported in the final
  response (the follow-up does not change tested code).

## 3. Working tree status

Clean after the delivery commit; the docs-only follow-up adds the CI record
and report update. No history rewrite or force push was used.

## 4. Files changed

Backend:
- modified: `backend/app/api/v1/ingestion.py`, `backend/app/api/v1/router.py`,
  `backend/app/core/config.py`, `backend/app/core/errors.py`,
  `backend/app/modules/catalog/schemas.py`, `backend/app/modules/catalog/service.py`,
  `backend/app/modules/ingestion/pipeline.py`, `backend/app/modules/ingestion/registration.py`,
  `backend/app/modules/mapping/schemas.py`, `backend/app/modules/mapping/service.py`.
- added: `backend/app/api/v1/assets.py`, `backend/app/api/v1/map_exports.py`,
  `backend/app/modules/catalog/attribution.py`, `backend/app/modules/catalog/downloads.py`,
  `backend/app/modules/mapping/export.py`, `backend/scripts/mission026_acquire.py`,
  `backend/tests/integration/test_mission026_exports.py`.

Frontend:
- modified: `frontend/src/lib/api.ts`, `frontend/src/lib/format.ts`,
  `frontend/src/features/catalogue/CataloguePage.tsx`,
  `frontend/src/features/map/MapWorkspace.tsx`, `frontend/src/app/App.test.tsx`.

Documentation/evidence:
- modified: `README.md`, `docs/README.md`, `docs/api-contracts.md`,
  `docs/architecture-specification.md`, `docs/capability-matrix.md`,
  `docs/licence-review.md`, `docs/operations.md`, `docs/verification-tasks.md`.
- added: `docs/exports-and-attribution.md`,
  `docs/adr/ADR-026-real-world-acquisition-licensed-exports.md`,
  `docs/quality/mission-026-report.md`,
  `docs/quality/mission-026-acquisition-record.json`,
  `docs/quality/mission-026-candidates/*.json` (7 prepared payloads).

## 5. Migration changes

No new migration. Head remains `0021`. Attribution is derived from existing
columns (`dataset_version.source_url`, `quality_summary`, publisher/licence
relations); no schema change was needed. The migration chain was not modified.

## 6. API changes

- `GET /api/v1/assets/{asset_id}/download?format=original|geojson|csv`:
  effective `public_download` required; original bytes checksum-verified;
  generated GeoJSON/CSV only for stored GeoJSON assets; limits
  `TERRAMAP_EXPORT_MAX_BYTES` (default 100 MB) and
  `TERRAMAP_EXPORT_MAX_FEATURES` (default 50,000); headers carry checksums,
  licence, attribution, version, timestamp and provenance; safe filename;
  `private, no-store`.
- `POST /api/v1/map-exports/`: body `{title, layers, bbox}`; SVG composition
  from published EPSG:4326 vector layers only; every requested layer must be
  renderable and allow effective `public_download`, otherwise `403` with
  per-layer errors; limit `TERRAMAP_MAP_EXPORT_MAX_FEATURES` default 20,000.
- New error codes: `EXPORT_NOT_PERMITTED` (403), `EXPORT_TOO_LARGE` (413).
  Reused `UNSUPPORTED_FORMAT` (422).
- Schema additions: structured `AttributionOut` and `AvailabilityOut` on
  catalogue summaries; `VersionOut.source_url`; `AssetOut.id`;
  `MapLayerOut.attribution_info`; layer feature list/detail `attribution`.
- Ingestion accepts optional `source_url` (source descriptor/version spec and
  `POST /curation/ingestions` query) and persists `dataset_version.source_url`.
- See `docs/exports-and-attribution.md` and `docs/api-contracts.md` §16.

## 7. Frontend changes

- Catalogue: access-route label changed from "Open download" to "Open access";
  separate Download column; displays licence, source link, structured
  attribution text, download availability and denial reason; lists asset
  download links only when downloadable.
- Map workspace: "Export map (SVG)" button builds a request from visible
  layers and current map extent, shows export errors (including restricted
  layer reasons) and exposes attribution in the feature inspector.
- `lib/api.ts`: `AttributionInfo`, `DatasetAvailability`, `AssetSummary`,
  `assets()`, `assetDownloadUrl()`, `exportMap()`, binary request helper.
- `lib/format.ts`: availability label helper.
- `App.test.tsx`: updated expected label "Open access".
- Existing 45 frontend tests pass; typecheck and production build exit 0.
  No new frontend test file was added in Mission 026.

## 8. Sources investigated

- **OpenStreetMap**: official API 0.6 for a small Khulna pilot bbox; Overpass
  (kumi endpoint) for a Khulna city bbox with water, parks, roads, waterways,
  land use and settlements. ODbL-1.0; attribution `© OpenStreetMap contributors`.
- **geoBoundaries gbOpen**: BGD ADM2 and ADM3 national snapshots, subset to
  Khulna; licence reported by provider API as CC-BY-3.0-IGO.
- **Natural Earth**: 10m rivers/lake centerlines, lakes and populated places via
  the public `nvkelso/natural-earth-vector` GeoJSON repository; public domain.
- **HDX COD-AB**: not downloaded; prior `isopen=false`/licence ambiguity remains
  unresolved (V-04). Boundary candidates are review-only and not qualified.
- **Copernicus**: catalogue metadata checked only; no Sentinel raster product
  downloaded (size/credential constraints).
- **NASA Earthdata / OpenTopography**: not downloaded; authentication and
  large-data constraints remain.
- OSM regional extracts were not used for this small subset; the official API
  and Overpass extraction kept raw files manageable. No restricted government
  data was downloaded.

## 9. Datasets downloaded

Raw files are stored outside Git at `D:/Development/terramap-m026-data/raw/`
(and candidate GeoJSON files under `.../candidates/`). No raw dataset is
committed. The acquisition record is
`docs/quality/mission-026-acquisition-record.json`; prepared candidate payloads
are in `docs/quality/mission-026-candidates/`.

| Source ID | Dataset | Publisher | Licence | Raw file size (bytes) | Feature count (candidate) | Candidate size (bytes) | Extent (EPSG:4326) |
|---|---|---|---|---:|---:|---:|---|
| M026-OSM-WATER-PARK-PILOT | OSM water bodies and parks, Khulna pilot bbox | OpenStreetMap contributors | ODbL-1.0 | 7,830,996 | 5 (3 water / 2 park) | 2,761 | [89.550509, 22.8112312, 89.5638559, 22.8173958] |
| M026-OSM-KHULNA-CITY | OSM Khulna city water, parks, roads, waterways, land use, settlements | OpenStreetMap contributors | ODbL-1.0 | 1,815,151 | 1,920 | 810,166 | [89.53, 22.8, 89.58, 22.85] |
| M026-GEOBOUNDARIES-BGD-ADM2 | geoBoundaries gbOpen Bangladesh ADM2 Khulna subset | geoBoundaries; BBS/OCHA ROAP | CC-BY-3.0-IGO | 46,553,859 | 1 | 925,459 | [89.234175, 21.696033, 89.752442, 23.010176] |
| M026-GEOBOUNDARIES-BGD-ADM3 | geoBoundaries gbOpen Bangladesh ADM3 Khulna subset | geoBoundaries; BBS/OCHA ROAP | CC-BY-3.0-IGO | 124,736,352 | 1 | 33,895 | [89.540458, 22.769114, 89.584931, 22.833551] |
| M026-NATURAL-EARTH-RIVERS | Natural Earth 10m rivers/lake centerlines, Khulna bbox subset | Natural Earth | PUBLIC-DOMAIN-NATURAL-EARTH | 7,307,743 | 9 | 42,779 | [88.0, 20.707405, 93.0, 27.0] |
| M026-NATURAL-EARTH-LAKES | Natural Earth 10m lakes, Khulna bbox subset | Natural Earth | PUBLIC-DOMAIN-NATURAL-EARTH | 5,043,554 | 2 | 12,416 | [90.937472, 22.470399, 92.387804, 24.37052] |
| M026-NATURAL-EARTH-PLACES | Natural Earth 10m populated places, Khulna bbox subset | Natural Earth | PUBLIC-DOMAIN-NATURAL-EARTH | 19,359,003 | 30 | 79,264 | [88.058335, 22.02567, 92.80001, 26.720422] |

Acquisition script result: **7 sources acquired, 0 failed**. OSM city candidate
has 1,549 roads, 315 water, 13 waterway, 29 settlement, 7 landuse, 7 park
features (sum 1,920). Full extraction parameters and required approvals are in
the acquisition record.

## 10. Dataset sizes and checksums

SHA-256 (prefix shown here; full hashes are in the acquisition record):

| Source ID | Raw SHA-256 | Candidate SHA-256 |
|---|---|---|
| M026-OSM-WATER-PARK-PILOT | `dbec3cc1b6f5c579…` | `746815f087f521f9…` |
| M026-OSM-KHULNA-CITY | `6a3432d2d1dc7f89…` | `74aed5f3fb1e1995…` |
| M026-GEOBOUNDARIES-BGD-ADM2 | `793fc0b2afcc3310…` | `a396ac7c813af7ba…` |
| M026-GEOBOUNDARIES-BGD-ADM3 | `6938a8a7100ffd19…` | `f20397346a2f02a6…` |
| M026-NATURAL-EARTH-RIVERS | `bb854a900ecbd3b4…` | `bef7de861d188255…` |
| M026-NATURAL-EARTH-LAKES | `2d036f53dedec578…` | `bb67156548128b0b…` |
| M026-NATURAL-EARTH-PLACES | `9b8e3de09048ef00…` | `9dce447a0ee036f7…` |

Raw files were preserved unchanged outside the repository. The acquisition
record includes download URLs, acquisition timestamps, geographic extents,
original formats, CRS (EPSG:4326 for all), feature counts, extraction
parameters, attribution requirements, redistribution restrictions and required
human approvals.

## 11. Licence and attribution findings

- **ODbL-1.0** (OSM): attribution `© OpenStreetMap contributors`; share-alike
  and notice obligations can apply to adapted databases and downloads.
  TERRAMAP keeps `public_download`/redistribution denied pending human review.
- **CC-BY-3.0-IGO** (geoBoundaries): attribution required; provider terms must
  be checked by a curator. Fields remain `unreviewed` and permissions denied.
- **Natural Earth public domain**: attribution not legally required (credit
  customary), but TERRAMAP's licence row still requires an explicit curator
  decision; permissions remain denied.
- Prepared attribution text/source/snapshot fields are in each candidate payload
  and the acquisition record. The generic builder emits OSM contributor text
  for ODbL/OpenStreetMap rows, publisher/licence/source URL text for generic
  licences, and a `SYNTHETIC DATA` notice for `SYNTH-` licences.
- No approval or licence review was fabricated; all three real-world licence
  entries remain `unreviewed` with all five permissions false.

## 12. Candidate approval status

| Stage | Status |
|---|---|
| Downloaded | Yes — all 7 sources, raw files outside Git |
| Candidate payload prepared | Yes — 7 JSON payloads under `docs/quality/mission-026-candidates/` |
| Technically qualified by TERRAMAP candidate API | No — not registered; script geometry/CRS/bbox checks recorded only |
| Registered | No |
| Awaiting approval | Yes — blocked by licence review, permissions and curator decision |
| Approved | No |
| Ingested | No |
| Published | No |
| Exportable in TERRAMAP | No — no published dataset/version/asset; all permissions denied |

Boundary candidates (geoBoundaries ADM2/ADM3) are review-only and must not be
used as a mask, region or published boundary until the `9+1` vs `9+5`
discrepancy is resolved with evidence.

## 13. Real-world ingestion status

**Blocked.** No real Khulna dataset was registered, approved, ingested,
published, visualized as real data or analysed. `INGEST_SYNTHETIC_ONLY` remains
active, ODbL-1.0/CC-BY-3.0-IGO/Natural Earth remain unreviewed with all
permissions false, and no pilot admission exists. The Khulna pilot candidate
from Mission 025 is preserved unchanged outside Git and remains unregistered.
The completed workflow was verified only with synthetic test fixtures.

## 14. Export functionality

- Asset downloads: `original` works for any stored asset format (including
  original GeoTIFF bytes when licensed); `geojson` and `csv` are generated only
  for stored GeoJSON assets; generated GeoTIFF/other formats are explicitly
  refused (`UNSUPPORTED_FORMAT`).
- Permission enforcement: unauthorized/download-denied cases return
  `403 EXPORT_NOT_PERMITTED`; version override narrowing is tested; draft or
  missing assets return `404`; oversized CSV export returns `413 EXPORT_TOO_LARGE`.
- Map export: server-generated SVG for permitted published EPSG:4326 vector
  layers, with title, extent, legend, scale bar, north indicator, attribution,
  licence, timestamp and layer list. A restricted visible layer refuses the
  whole map export with a reason. Raster map export is not implemented.
- No asynchronous export job was added; synchronous limits are enforced and
  documented.

## 15. Map visualization status

Synthetic test fixtures confirm layer metadata, feature-list/single-feature
attribution and the map export composition endpoint. The real Khulna map
visualization cannot be exercised because no real dataset is admitted. The
existing synthetic Aster Vale and Mission 024 demo remain the only visible
demonstration layers; they are not presented as Bangladesh geography.

## 16. Real-world analysis results

None. No real Khulna dataset is admitted, so no real-world feature counts,
waterway lengths, water-body areas, park areas, intersections, buffers or
statistics were executed or claimed. Mission 025 synthetic validation remains
synthetic-only evidence; it is not real-world validation. The platform does
not compute metric measurements from geographic degrees for admitted data
(mission 025 measurement path uses projected/geodesic methods).

## 17. Performance benchmarks

No dedicated Mission 026 large-export benchmark was run. The new tests verify
enforcement of configured export/feature limits and endpoint behaviour on a
small synthetic fixture; the default limits are 100 MB / 50,000 features for
asset exports and 20,000 features for map exports. Export behaviour for very
large datasets is bounded by these limits and remains a future asynchronous-job
subject. Raw acquisition sizes are recorded in §9; full national boundary
downloads (46.6 MB and 124.7 MB) were kept outside Git and not loaded into the
database. Earlier Mission 022–025 synthetic benchmarks remain unchanged and
apply to their respective features, not to Mission 026 downloads.

## 18. Full test results

- Backend compile: `python -m compileall -q app migrations` exit 0.
- Backend unit tests: **379 passed, 13 skipped** (rasterio/OGC sample skips
  unchanged).
- Backend integration tests on fresh seeded PostGIS DB (`terramap_m026_test`,
  head `0021`): **251 passed** (242 prior + 9 new Mission 026 tests).
- New `test_mission026_exports.py`: **9 passed** — explicit permission denial
  for anonymous and viewer; authorized original/GeoJSON/CSV downloads; headers
  and original bytes; unsupported format/missing asset; version override
  narrowing; export feature limit; catalogue/layer attribution and availability;
  SVG map export composition; restricted visible layer refusal; bbox/empty
  validation.
- Frontend tests: **45 passed**; `npm run typecheck` exit 0; `npm run build`
  exit 0 (existing Vite chunk-size warning only).
- Migration head unchanged at `0021`; no migration was added.
- Tests were not weakened; the new test fixture is synthetic and explicitly
  labelled as such.

## 19. Docker and browser results

- **Docker Compose:** `docker compose up -d --build` exit 0 on 2026-12-21.
  `terramap-backend`, `terramap-migrate`, `terramap-worker` and
  `terramap-frontend` were rebuilt; `terramap-db`, `terramap-backend` and
  `terramap-frontend` healthy, worker up; `/api/v1/health` returned
  `{"status":"ok"}` and `http://127.0.0.1:5173/` returned 200. Runtime settings
  confirmed export limits (100 MB / 50,000 features / 20,000 map features).
  New routes are registered in the running image: a missing asset download
  returns `404 NOT_FOUND` and a missing map layer export returns
  `404 NOT_FOUND` with the expected Problem Details envelope.
- **Synthetic demo seed:** `docker compose exec -T backend python -m
  scripts.mission024_demo --report /tmp/m026-demo.json` exit 0; this re-seeded
  only synthetic demonstration data, not real Khulna data.
- **Browser check:** Playwright Chromium 160.0.8195.19 against the Compose
  frontend at `http://127.0.0.1:5173`; all checks passed: "Open access" label,
  Download column present, "not permitted" status visible, old "Open download"
  label absent, dataset detail shows Attribution (`SYNTHETIC DATA — …`) and
  download denial ("denied by licence register"), no asset download links for
  the non-downloadable synthetic dataset, Map Explorer shows the "Export map
  (SVG)" button, and no page console errors. Evidence:
  `docs/quality/mission-026-browser.json`, screenshots
  `docs/quality/mission-026-catalogue.png` and `docs/quality/mission-026-map.png`,
  summary `docs/quality/mission-026-docker-smoke.json`.
- **Limitation:** browser checks used synthetic demo data; real Khulna
  visualization/export was not possible because no real dataset is admitted.
  Docker runtime e2e for allowed download/map export content is covered by the
  synthetic integration suite rather than a real dataset. V-317 (Mission 025
  Docker/browser re-verification) remains a historical Mission 025 gap; Mission
  026 code itself has Docker/browser evidence above.

## 20. CI run identifiers

- Delivery commit `e14ca7c` (`e14ca7ce5e2c473a010cadac59f9b1079833a889`):
  GitHub Actions CI run **50722672686**, status **completed**, conclusion
  **success**; all five jobs (`rust`, `migrations`, `backend`,
  `writer-interop`, `frontend`) `success`.
- URL: `https://github.com/razibulbari/TERRAMAP/actions/runs/50722672686`.
- Record: `docs/quality/mission-026-ci.json`.
- A docs-only follow-up commit adds this record; its CI confirmation is
  reported in the final response.

## 21. Remaining blockers

1. **Human licence decisions:** ODbL-1.0, CC-BY-3.0-IGO and
   PUBLIC-DOMAIN-NATURAL-EARTH licence rows are `unreviewed` with all
   permissions false.
2. **Candidate registration/admission/ingestion/publication:** no real
   candidate has been registered via the API, admitted by a curator, ingested,
   validated, published or made into a layer.
3. **Khulna boundary discrepancy:** `9+1` vs `9+5` remains unresolved without
   authoritative evidence; HDX COD-AB licence/openness and ADM-01 quarantine
   remain open; boundary candidates must not be published or used as masks.
4. **V-02 vertical/compound CRS limitation:** remains open; no vertical
   transforms are claimed.
5. **HDX/NASA/Copernicus/OpenTopography downloads:** not acquired due
   licence/auth/large-data constraints; only investigated/planned.
6. **Generated GeoTIFF export and raster map export:** not implemented.
7. **Asynchronous large-export jobs and dedicated export benchmarks:** not
   implemented/run; synchronous limits are enforced.
8. **Real-world validation/analysis:** impossible until admission.

## 22. Exact human actions required

1. A human curator reviews the authoritative licence texts for ODbL-1.0,
   CC-BY-3.0-IGO and Natural Earth public domain, records structured evidence
   through `POST /api/v1/curation/licences/{code}/evidence`, and explicitly
   decides each action (`internal_storage`, `internal_view`,
   `internal_analysis`, `public_view`, `public_download`, `redistribution`,
   derived-database publication as applicable). Never grant `public_download`
   or redistribution without a compliance route; attribution is not permission.
2. Choose which prepared candidate payload(s) to pursue. The five-feature OSM
   pilot payload is `docs/quality/mission-026-candidates/khulna-osm-water-parks-snapshot.json`;
   the city and Natural Earth payloads are also prepared.
3. Register the chosen candidate via `POST /api/v1/temporal/pilot-candidates`
   with the exact hash/size/feature evidence from the acquisition record,
   inspect readiness, request an exact-binding admission, then approve it
   through the curator decision endpoint.
4. Ingest the exact bytes with `pilot_admission_id` (and `source_url` if not
   already recorded), validate and publish the version, then create a layer
   through the curator layer route. Confirm `public_download` separately if
   downloads/exports are intended.
5. Resolve the Khulna boundary `9+1` vs `9+5` question from an authoritative
   source before any boundary publication; keep boundary candidates unpubished
   until then.
6. Decide the V-02 vertical/compound CRS policy and any raster/GeoTIFF export
   roadmap before claiming those capabilities.

## 23. Recommended Mission 027 objectives

1. Curator-reviewed real Khulna pilot ingestion and publication (if and only if
   valid human licence/permission decisions exist), with post-ingestion
   real-world vector analysis (feature counts, geodesic waterway lengths,
   water-body and park areas, bbox statistics, geometry validation) and
   provenance/checksum reconciliation.
2. Reproducible district-scale acquisition pipeline with incremental updates,
   duplicate detection, schema/CRS validation and storage estimates, while
   keeping raw data outside Git and approval gates intact.
3. Resolve or formally document the Khulna administrative boundary discrepancy
   with authoritative evidence; keep boundary publication blocked until then.
4. Add asynchronous export jobs for large vector downloads and a validated
   GeoTIFF/raster map export path if required.
5. Complete browser verification of catalogue availability, attribution display
   and map export with real admitted data once available; human accessibility
   review.
6. Revisit V-02 vertical/compound CRS handling against an approved policy.

## 24. A–T acceptance matrix

| Criterion | Status | Evidence / limitation |
|---|---|---|
| A. Repository baseline verified | **Met** | Baseline commit `1d961e31`; `main == origin/main`; clean start; migration head `0021`; Mission 025 reports/ADRs/docs reviewed; Docker status checked on 2026-12-21 |
| B. Free geographical sources investigated | **Met** | OSM API/Overpass, geoBoundaries, Natural Earth, HDX, Copernicus metadata, NASA/OpenTopography investigated; constraints recorded |
| C. Permitted candidate datasets acquired | **Met (downloaded/prepared only)** | 7 sources acquired, 0 failed; raw files outside Git; no real candidate approved/ingested/published/exportable |
| D. Source checksums and provenance preserved | **Met** | Acquisition record with raw/candidate SHA-256, URLs, timestamps, sizes, bbox, extraction parameters; raw files unchanged outside Git |
| E. Licence evidence documented | **Partial — human decision open** | Licences/attribution/restrictions recorded; ODbL-1.0/CC-BY-3.0-IGO/Natural Earth remain `unreviewed`; no fabricated approval |
| F. Attribution system implemented | **Met (synthetic-tested)** | Metadata-derived builder exposed in catalogue, layer metadata, features, download headers and map export; OSM/ODbL text; multi-source support |
| G. Licence-aware download endpoint implemented | **Met (synthetic-tested)** | `GET /assets/{id}/download`; `public_download` required; original/GeoJSON/CSV; checksum, limits, headers, safe filenames; original GeoTIFF bytes allowed |
| H. Supported export formats validated | **Met (synthetic)** | Original integrity, GeoJSON, CSV and refusal of unsupported generated formats tested; generated GeoTIFF explicitly unsupported; map SVG tested |
| I. Map export implemented where permitted | **Met (synthetic vector)** | `POST /map-exports/` SVG with title/extent/legend/scale/north/attribution/licence/timestamp; restricted layer refusal; no basemap; raster not implemented |
| J. Real Khulna pilot ingested if legitimately approved | **Blocked — no approval exists** | No valid curator approval/licence permission; pilot remains unregistered/unapproved/un-ingested; no governance bypass |
| K. Real-world map visualization verified if admitted | **Blocked — not admitted** | No real layer exists; synthetic workflow only; Aster Vale not presented as Bangladesh |
| L. Real-world spatial analysis verified if admitted | **Blocked — not admitted** | No real analysis executed or claimed; Mission 025 synthetic validation remains synthetic-only |
| M. District acquisition pipeline prepared | **Met (prepared)** | `mission026_acquire.py` reproducible acquisition/candidate preparation; acquisition record and payloads; boundary candidates review-only; no automatic ingestion |
| N. Administrative boundary limitations documented | **Met** | `9+1` vs `9+5` retained unresolved; boundary candidates not qualified/published/masked; Mission 025 source comparison referenced |
| O. Unauthorized downloads and ingestion rejected | **Met (synthetic)** | 403 for download-denied anonymous/viewer; restricted map layer 403; override cannot widen; existing admission/ingestion guards remain in regression |
| P. Docker and browser verification completed where available | **Met for Mission 026 code (synthetic UI data)** | Compose rebuilt and healthy; Playwright browser check passed on catalogue availability/attribution and map export control; evidence in `mission-026-docker-smoke.json`, `mission-026-browser.json` and screenshots; real Khulna layer not viewed because not admitted |
| Q. Regression tests passed | **Met** | Unit 379 passed/13 skipped; integration 251 passed; frontend 45 passed; typecheck/build exit 0; migration head unchanged `0021` |
| R. Documentation updated | **Met** | README, docs index, API contracts, exports/attribution doc, licence review, architecture, operations, capability matrix, verification register, ADR-026 and this report |
| S. No fabricated approvals or licensing claims | **Met** | All real licence rows remain unreviewed/permissions false; no curator identity, date, CRS or boundary invented; downloaded separated from ingested/published |
| T. Verified changes committed and pushed with CI results | **Met** | Delivery commit `e14ca7c` pushed to `origin/main` without history rewrite; GitHub Actions run 50722672686 completed success with all five jobs success; docs-only follow-up adds `mission-026-ci.json`; its CI is reported in the final response |
