# Mission 019 — Dataset readiness and geographic data qualification

- **Mission:** 019
- **Date:** 2026-12-15
- **Scope:** Khulna District, Bangladesh; geographic data foundation and
  qualification evidence. No real dataset was downloaded or ingested.
- **Outcome:** **no source qualified for ingestion, publication or redistribution.**
  A repeatable qualification gate model, 34-source evidence inventory, boundary
  assessment, CRS/datum matrix, readiness matrix and tests were delivered.

## 1. Executive summary

TERRAMAP does not yet have a qualified real-world geographic dataset. Mission
019 re-examined the candidate source space instead of forcing an ingestion:

- **34 sources** were inventoried across administrative, terrain, hydrology,
  land-cover, satellite and population themes. Every source has all five
  approved permissions set to `false`.
- Effective statuses: **18 `LICENCE_REVIEWED`**, **1 `METADATA_REVIEWED`**,
  **12 `QUARANTINED`**, **3 `REJECTED`**, **0 approved**.
- **No file was downloaded or inspected.** Therefore no source is technically
  qualified: file-level CRS, geometry, feature presence, validity and checksum
  remain unverified.
- **Khulna boundary:** eight candidate families assessed. HDX COD-AB v03 (BBS
  lineage, P-codes, CC BY-IGO) is the conditional preference for internal
  analysis, but the existing ADM-01 quarantine, unexplained `isopen=false`,
  unverified CRS/geometry, 2010 boundary vintage and city-corporation/city-thana
  mismatch block it. No authoritative boundary was confirmed.
- **CRS/datum:** dataset-family matrix and recommended strategies delivered.
  Unknown CRS remains a refusal/quarantine condition. All vertical datum
  conversion remains disabled (V-02).
- **Terrain/hydrology:** global DEM and hydrology candidates exist, but none is
  approved or file-verified. Model-derived flow direction and discharge are not
  described as observed. Khulna hydrology requires a transboundary basin extent,
  not the district border.
- **Validation:** a new qualification module enforces technical/licence
  separation, explicit use approvals, quarantine/rejection default deny,
  temporal date separation and duplicate-ingestion rules. **22 new unit tests**
  pass. Existing ingestion still refuses non-synthetic sources with
  `INGEST_SYNTHETIC_ONLY`.
- **No schema change:** migration head stays `0018`; no ADR change to existing
  permissions, immutability or provenance. ADR-019 records the qualification
  status model.
- **Regression:** backend unit **300 passed, 12 skipped, 211 deselected**;
  integration **211 passed** in 54.76 s; frontend **29 passed**, typecheck and
  build pass. Docker clean build, fresh migrations, health/ready and backup/restore
  passed. Local Rust tests and clippy passed.
- **CI/push:** pending final commit; recorded in §15 after observation.

## 2. Repository and baseline audit

Audited before changes:

- Git branch `main`, HEAD `973a8a7` (`docs(mission-018): record CI success for
  the Mission 018 push`), clean working tree.
- Migration head `0018`; 18 migration revisions present.
- Existing architecture: FastAPI modular monolith; PostgreSQL 16 + PostGIS as
  authoritative geometry engine; filesystem storage with immutable `bronze/`;
  React/TypeScript/MapLibre frontend; optional Rust extension off by default;
  five-permission default-deny licence model (ADR-008); strict CRS/vertical
  rules (ADR-007); synthetic-only ingestion guard (`INGEST_SYNTHETIC_ONLY`).
- Existing verification state: V-01…V-08, V-52…V-56, V-70, V-203, V-234 open or
  partial for real data/licence; ADM-01 quarantined; HYD-06 all rights reserved;
  ENV-02 and HUM-03 seeded as draft/unreviewed.
- Environment observed: Docker 29.10.1; runtime PostgreSQL 16.4 with PostGIS
  3.4.3 / GEOS 3.9.0 / PROJ 7.2.1; runtime Python 3.12.16 and NumPy 2.5.5;
  host Python 3.14.5, pyproj 3.7.2, Shapely 2.1.2, NumPy 2.5.5; CPU
  Intel Core i3-10105 @ 3.70 GHz; no GPU; Docker stack previously running but
  daemon was started for Mission 019 checks.
- Mission 018 carry-forward: `cargo`/`rustc 1.100.1` are present locally now
  (contrary to Mission 018's report); Rust runtime extension is still absent
  from the Docker image; rasterio is absent from the host `.venv`.

## 3. Source inventory findings

Full inventory: `docs/quality/mission-019-source-inventory.md` and
`docs/quality/mission-019-sources.json` (34 records, access date 2026-12-15).
Evidence levels are direct provider page/API/document, reported secondary
statement, or unverified file characteristic.

Key findings:

- **Administrative:** HDX COD-AB v03 states 8 divisions, 64 districts and 507
  COD ADM3 units (495 upazilas + 12 city corporations), source BBS
  (<https://data.humdata.org/dataset/cod-ab-bgd>, <https://data.humdata.org/api/3/action/package_show?id=cod-ab-bgd>).
  geoBoundaries API reports 64 ADM2 and 544 ADM3, source BBS/OCHA ROAP, with CC
  BY 3.0 IGO upstream (<https://www.geoboundaries.org/api/current/gbOpen/BGD/ALL>).
  World Bank Official Boundaries v3 is CC BY 4.0 but Bangladesh lineage/CRS/
  vintage are unstated (<https://datacatalog.worldbank.org/infrastructure-data/search/dataset/0038272/world-bank-official-boundaries>).
  SoB purchase terms forbid reproduction, alteration/display and export without
  written permission (<https://data.sob.gov.bd/Terms_Con/TermsConditionsSOB_Data_Service.pdf>).
  GADM is non-commercial/no redistribution; GAUL 2015 terms are restrictive/
  conflicting; OSM is ODbL share-alike and not an authoritative survey.
- **Terrain:** Copernicus DEM GLO-30/GLO-90 (2024_1, EGM2008, free licence with
  required attribution, TanDEM-X acquisitions 2011-2015), SRTMGL1 v003 and
  NASADEM_HGT v001 (public domain, EGM96, 2000 acquisitions), AW3D30 v4.1
  (JAXA terms, EGM96, 2006-2011), MERIT DEM v1.0.3 (dual CC BY-NC 4.0/ODbL,
  registration and share-alike). All are surface models, not bare-earth surveys.
- **Hydrology:** HydroSHEDS v1.1 core truly contains DIR/ACC model grids;
  HydroRIVERS v1.0 contains topology and modelled discharge (`DIS_AV_CMS`);
  HydroBASINS v1.c contains polygons/topology; all are model-derived from SRTM
  and under the HydroSHEDS v1 licence (no stand-alone redistribution). MERIT
  Hydro v1.0.1 has `dir`, `upa`, `hnd` and `wth` but no discharge, with known
  delta/bifurcation limitations and dual/share-alike licence. JRC Global Surface
  Water v1.5 is observed/classified Landsat water (1984-2024), free with
  acknowledgement, no flow routing. BWDB data are paid, residency-restricted and
  have no open licence found.
- **Land cover:** ESA WorldCover (CC BY 4.0, 74.4%/76.7% global validation),
  CLMS LC100 v3.0 (free/open under EU law), Dynamic World V1 (CC BY 4.0, Earth
  Engine access), MODIS MCD12Q1 v6.1 (public domain, 500 m); BFIS/BFD 2015 is
  copyrighted with commercial-reproduction restriction.
- **Satellite:** Landsat Collection 2 (USGS open data, 30 m, acquisition and
  processing dates separate) and Sentinel-2 L1C/L2A (Sentinel Legal Notice, not
  Creative Commons; per-scene UTM/WGS84).
- **Population:** WorldPop R2025A v1 Bangladesh 100 m (CC BY 4.0, alpha,
  modelled), GHS-POP R2023A (CC BY 4.0, modelled/projected), HRSL v1.5 (CC BY
  4.0, settlement-model estimate, date ambiguity), Kontur (CC BY per HDX but
  exact version and vintage unclear), BBS PHC 2022 (official census, no open
  licence found; microdata restricted to proposal/NDA/on-site use).

## 4. Qualification decisions and supporting evidence

Status model and full matrix: `docs/quality/mission-019-qualification-matrix.md`.
Licence evidence: `docs/quality/mission-019-licence-register.md`.
Machine-readable evaluation: `docs/quality/mission-019-qualification.json`.

Decision summary:

| Status | Count | Sources |
|---|---:|---|
| `LICENCE_REVIEWED` | 18 | TER-01…05, HYD-01…03, HYD-05, ENV-02…05, SAT-01, SAT-02, HUM-03…05 |
| `METADATA_REVIEWED` | 1 | ADM-08 |
| `QUARANTINED` | 12 | ADM-01…05, TER-06, HYD-04, HYD-06, HYD-07, ENV-06, HUM-06, HUM-07 |
| `REJECTED` | 3 | ADM-06, ADM-07, ADM-09 |
| `INTERNAL_USE_APPROVED` / `PUBLICATION_APPROVED` / `REDISTRIBUTION_APPROVED` | 0 | none |

No licence was approved; all seeded real licences keep `allowed=false`. The
qualification module (`backend/app/modules/qualification/service.py`) enforces:

- technical qualification needs `file_inspected=true`, verified CRS evidence
  with declaration/SRID and a 64-hex SHA-256; a provider declaration is not
  verification;
- licence review needs exact licence evidence, attribution and all five
  documented decisions and term assessments;
- internal approval, publication and redistribution are separate gates;
- quarantined/rejected and non-approval statuses resolve to no permissions;
- observation/boundary and publication/release dates must be recorded
  separately;
- duplicate ingestion is classified (idempotent reuse, version-content conflict,
  duplicate-content conflict).

**No real dataset was ingested.** This is the correct outcome, not a missing
feature: every candidate is blocked by at least one of governance/lineage (R1),
licence permission, unverified CRS/file, authority, delta accuracy or missing
BBS/SoB/Fao written terms. The tested qualification workflow and blockers are
delivered instead.

## 5. Khulna boundary assessment

Full report: `docs/quality/mission-019-boundary-report.md`.

- Candidates: HDX COD-AB v03, SoB, NSDI, geoBoundaries, World Bank v3, GADM
  4.1, FAO GAUL 2015/2024-25, OSM/Geofabrik.
- Preferred conditionally: **HDX COD-AB v03** for internal analysis if a
  governance ruling and file inspection are authorised, because BBS is named as
  source, P-codes exist and the COD hierarchy is documented. It remains
  quarantined (V-03/V-04, unverified CRS/geometry, 2010 vintage, city
  corporation/city thana mismatch).
- **Authoritative boundary: none confirmed.** No candidate may be represented as
  official.
- **Verified:** provider identity, published counts and terms, region-model
  conflict (9 upazilas + 5 city thanas vs 12 city corporations). **Not verified:**
  Khulna feature presence, P-code, file feature count, polygon validity,
  duplicates, overlaps, containment, gaps, extent, CRS/coordinate plausibility,
  spelling variants, attribute completeness, boundary effective date and
  positional accuracy. No visual inspection was used as proof.
- Suitability: no candidate is suitable now for internal analysis, public
  visualization, public download or redistribution.

## 6. CRS and datum assessment

Full matrix: `docs/quality/mission-019-crs-matrix.md`.

- No file CRS was verified. Declared CRS values come from provider
  documentation only.
- Recommended strategies: EPSG:4326 for interchange; EPSG:32645 (UTM 45N) for
  Khulna local measurement; EPSG:32646 (UTM 46N) for eastern areas; split or
  geodesic calculations across zones; EPSG:3857 for display only; projected CRS
  plus explicit vertical datum for terrain; no BUTM 2010 use until a verified
  PROJ pipeline and `crs` row exist.
- Vertical references seen: EGM2008 (Copernicus DEM), EGM96 (SRTM, NASADEM
  merged HGT, AW3D30, MERIT, HydroSHEDS DEM/CON), ellipsoidal (NASADEM
  sub-product warning), unknown (many vectors). No vertical conversion performed;
  V-02 remains open. No mixed-datum differencing.
- Required invariants preserved: `ST_SetSRID` is declaration only, `ST_Transform`
  is planned/refused on missing grids, unknown CRS is refused, no silent
  relabelling.

## 7. Real datasets downloaded and ingested

**None.** No provider file was downloaded, checksummed or ingested. No dataset,
dataset version, asset, licence review or permission row was added or changed.
Existing tracked fixtures are unchanged. The existing ingestion guard
`INGEST_SYNTHETIC_ONLY` still refuses non-synthetic sources; the tested
qualification module provides the gate path for a future authorised mission.

## 8. Data validation results

- **Source qualification rules:** 22 unit tests cover identity, metadata,
  temporal separation, unverified CRS refusal, checksum/file evidence, licence
  evidence, permissions, internal/public/redistribution gates, restrictive
  status default deny, permission coherence, duplicate ingestion/version
  conflicts, manifest duplicate detection and the tracked manifest validation.
- **Manifest evaluation:** 34 sources, no duplicate source IDs or checksums, 0
  approved permissions, 0 sources allowed to ingest/publish/redistribute.
- **Existing vector/raster validation:** unchanged; all existing unit and
  integration tests pass.
- **Not run:** Khulna file geometry validity, feature counts, overlaps,
  containment, attribute completeness, raster CRS/pixel checks for real data.
  No arbitrary thresholds added.
- Single-qualification rule details and existing pipeline rule coverage:
  `docs/quality/mission-019-data-readiness.md` §5.

## 9. Provenance and licensing verification

- All 34 source records carry provider, dataset name, version, original
  producer, lineage, metadata evidence URLs with access date 2026-12-15.
- Licence evidence register records terms URLs, attribution, redistribution and
  access conditions. No legal conclusion beyond quoted terms is stated.
- Default-deny model unchanged: all real licences still deny all five actions;
  no synthetic fixture or ADR-008 rule was weakened.
- No real dataset/asset exists in storage or catalogue; no source restriction
  was relaxed to make ingestion succeed.
- The existing immutable bronze, checksum, fingerprint and publication gates
  were not modified.

## 10. Tests and CI results

Local results observed on 2026-12-15:

- Backend unit: `pytest -q -m "not integration"` → **300 passed, 12 skipped,
  211 deselected** (148.80 s; includes 22 new qualification tests).
  Skips: 11 OGC sample absent, 1 rasterio absent.
- Backend integration: fresh seeded disposable PostgreSQL 16.4 + PostGIS 3.4.3
  → **211 passed** (54.76 s).
- Frontend: `npm test -- --run` → **29 passed** (3 files); `npm run typecheck`
  and `npm run build` exit 0.
- Rust: `cargo test --release` → **11 passed**; `cargo clippy --release -- -D
  warnings` → exit 0 (clippy component installed locally).
- Rasterio: absent from host `.venv` (`ModuleNotFoundError`); local writer
  interoperability skipped as recorded; CI writer-interop job unchanged.
- Existing warnings: Starlette/FastAPI `httpx` deprecation, Starlette per-request
  cookies deprecation, pyproj PROJ-string warning in ingestion tests, one NumPy
  invalid-subtract warning in `test_rust_engine::test_nan_and_infinity`; not
  failures and not introduced by Mission 019.

CI: GitHub Actions run **49617038715** on commit `e2fab05`
(`https://github.com/razibulbari/TERRAMAP/actions/runs/49617038715`) completed
with conclusion **success**. All five jobs passed: `rust`, `backend`,
`writer-interop`, `frontend`, `migrations`. See §15.

## 11. Docker and backup/restore results

- `docker compose build --no-cache backend worker` completed exit 0; images
  rebuilt. Backend and worker recreated; backend healthy; `/api/v1/health` HTTP
  200; `/api/v1/ready` returned `{"db":true,"storage":true,"cache":true,
  "storage_range_test":true,"status":"ready"}`; frontend healthy; db healthy.
- Fresh disposable DB `terramap_m19test`: migrations `0001`…`0018` applied and
  seed loaded (`crs=4, license=9, publisher=4, region=17, dataset=4,
  dataset_version=4, settings=4`); DB dropped after integration tests.
- Runtime container: Python 3.12.16, NumPy 2.5.5, `terramap_spatial` absent
  (`find_spec` returns None). NumPy is the supported default.
- Backup/restore: `pg_dump -Fc` dump **737 389 bytes**, SHA-256
  `956912a5d6fb1cb3ff726958a1ba0fbd36f513ac06c8cb1bb1d8cc88bcede440`; restored
  to disposable `terramap_m19restore`. Source and restore fingerprints equal
  after normalising the database name: table counts `dataset 5,
  dataset_version 5, asset 13, layer 12, job 5, job_run 5, derived_product 5,
  derived_adoption 5, vector_source 8, vector_source_feature 20211,
  validation_report 231, version_permission 0, audit_log 23, user_account 2`;
  **12 layers, 13 storage objects, 6 168 655 bytes, manifest SHA-256
  `e192c441256cac7effa9458b9ffce664ee7861701bddeae9fb1341b44021e2a4`**;
  lineage `derived_product 5`; derived products buffer_geodesic, difference,
  intersection, repair_geometry, union each 1. Both disposable databases were
  dropped; main data and volumes were not overwritten.
- `terramap_m19test`/`terramap_m19restore` dropped; temporary backup files
  removed.

## 12. Performance and Mission 018 carry-forward status

- **500 000-feature profile:** re-run on a disposable seeded database (`terramap_m19bench`), host Python 3.14.5, 8 CPUs, PostgreSQL 16.4/PostGIS 3.4.3/GEOS 3.9.0. Results (`docs/quality/mission-019-bench-500k.json` / `.md`): **staging 242 294.59 ms**, peak Python memory **753 473 044 bytes (~753 MB)**, bbox p95 **101.34 ms**, attribute p95 **55.19 ms** (250 000 rows), join p95 **81.50 ms** (40 804 pairs), tile p95 **1 033.98 ms** (20 000 features, 935 743 bytes), area **775.31 ms**, distance **1 794.55 ms**, count **300.01 ms** (124 256). **0 ceiling failures**; GiST index used, 0 sequential scans. `buffer_geodesic` skipped above 10 000 features. Limits remain: staging time/memory, tile latency above 1 s p95 at 500 000, single-run synthetic data, no real dataset. The generated file's internal method title says Mission 018 because the Mission 018 script was reused; the run is Mission 019 and the output is stored under the Mission 019 name.
- **Rust local toolchain discrepancy:** resolved. Local `cargo 1.100.1` and
  `rustc 1.100.1` exist; 11 Rust tests and clippy passed. Mission 018's "cargo
  absent" observation is recorded as environment drift, not a code defect.
- **Rust runtime image:** still absent; NumPy remains supported default. Not
  changed.
- **Raster interoperability:** host rasterio absent; CI job remains the
  independent GDAL/Rasterio environment. No production GDAL/Rasterio dependency
  added.
- **Geometry independence:** Mission 018 analytic fixtures remain; Shapely and
  PostGIS both use GEOS and are not independent engines. No real-data accuracy
  claim.
- **Geodesic buffer:** polygonal approximation; segment-count dependent; demo 16
  segments, accuracy test 64 segments with about 0.098% vertex error at 100 m
  and area within 1% of circle (Mission 018). Not re-benchmarked here.
- **Benchmark environment:** Mission 018 report records PostgreSQL 16.4 /
  PostGIS 3.4.3 / GEOS 3.9.0 / Python 3.14.5 / 8 CPUs; Mission 019 Docker runtime
  versions and host CPU are recorded in §2 and §11. Mixed-environment
  comparisons are not made without labels.

## 13. Files created or modified

Created:

- `backend/app/modules/qualification/__init__.py`,
  `backend/app/modules/qualification/service.py`
- `backend/tests/unit/test_source_qualification.py`
- `backend/scripts/mission019_qualification.py`
- `backend/scripts/mission019_render_inventory.py`
- `docs/quality/mission-019-report.md`
- `docs/quality/mission-019-source-inventory.md`
- `docs/quality/mission-019-qualification-matrix.md`
- `docs/quality/mission-019-licence-register.md`
- `docs/quality/mission-019-boundary-report.md`
- `docs/quality/mission-019-crs-matrix.md`
- `docs/quality/mission-019-data-readiness.md`
- `docs/quality/mission-019-sources.json`
- `docs/quality/mission-019-qualification.json`
- `docs/quality/mission-019-bench-500k.json` / `.md` (completed, 0 ceiling
  failures)
- `docs/adr/ADR-019-source-qualification.md`

Modified:

- `docs/verification-tasks.md` (header, V-234, new section Q V-236…V-255)
- `docs/capability-matrix.md`
- `README.md`
- `docs/README.md` (source qualification note, Mission 019 report, ADR-019 row)
- `docs/quality/README.md` (Mission 019 evidence index)

No changes to existing backend runtime behaviour, ingestion guard, licence
permissions, storage, migrations or frontend code. No existing test was weakened.

## 14. Database migrations and ADRs

- **Migrations:** none. Head remains `0018`. Fresh migration chain `0001`…`0018`
  tested on disposable DB. No schema change was justified because no real
  dataset was approved; temporal metadata gaps and future reversible fields are
  documented in `docs/quality/mission-019-data-readiness.md` §4.
- **ADR:** `docs/adr/ADR-019-source-qualification.md` records the status model,
  technical/licence separation, default-deny gates and deferral of schema
  change. Existing ADR-007, ADR-008, ADR-010 and ADR-015 are preserved.

## 15. Git commits and remote push confirmation

- **Implementation commit:** `6799bd6` — `feat(qualification): add source qualification gates and evidence manifest` (qualification module, 22 unit tests, scripts, source/qualification manifests and 500 000-feature benchmark evidence).
- **Documentation/evidence commit:** `e2fab05f6afed0e365535ccbb6b5552e2dc518f8` — `docs(mission-019): record source inventory, boundary, CRS and readiness evidence` (this report, six evidence documents, ADR-019, updated README/capability/register).
- **CI:** GitHub Actions run **49617038715** on `e2fab05` completed `success`: `rust`, `backend`, `writer-interop`, `frontend` and `migrations` all passed. https://github.com/razibulbari/TERRAMAP/actions/runs/49617038715
- **Remote hash verification:** after `git push origin main`, `git ls-remote origin refs/heads/main` returned `e2fab05f6afed0e365535ccbb6b5552e2dc518f8`, equal to local HEAD. This follow-up docs-only commit records the CI result and triggers its own CI run; no implementation code changed after `6799bd6`.

## 16. Open blockers and risks

| ID / blocker | Effect | Next action |
|---|---|---|
| ADM-01 quarantine (V-03), HDX `isopen=false` (V-04), R1 lineage ruling | Blocks preferred Khulna boundary | Curator/governance decision; resolve `isopen`; do not bypass quarantine |
| Khulna file checks (V-242) | CRS, geometry, Khulna presence, P-code, topology all unverified | Authorised controlled download and inspection after gates |
| SoB/BBS written terms (V-06/V-54) | Authoritative boundary route blocked; terms forbid display | Written agreement; no contact initiated |
| Boundary version/authority and city-thana model | 2010 geometry and unit mismatch could mislead analysis | Resolve model conflict and boundary effective date before ingestion |
| Vertical datum/grid inventory (V-02) | All vertical conversion refused | Verified grids and `datum_transform` row; surveyed local control |
| DEM/delta accuracy | Global 30-90 m surface models cannot resolve Khulna embankments/tidal channels | Local validation; do not claim flood/drainage suitability |
| Hydrology licensing and data gaps | MERIT dual/share-alike; BWDB paid/restricted; no observed open discharge | Clarify terms; use only permitted inputs |
| BBS/BFIS/Kontur licensing uncertainty | Census/land-cover reuse unclear | Written permission / exact version confirmation |
| Real-data ingestion still guarded | No real data path enabled | Future authorised mission after technical/licence evidence and curator decisions |
| rasterio absent locally; 500k profile still a limit | Local independent writer check skipped; 500k latency/high staging cost | CI writer-interop; explicit environment labels; no performance guarantee without measurement |
| Rust runtime extension absent | No accelerated path in Docker | Keep NumPy default or package accelerator in a later mission |
| Human screen-reader audit (V-32) | Accessibility human check absent | Future accessibility audit |

## 17. Explicit capabilities TERRAMAP can and cannot claim

**TERRAMAP can claim after Mission 019:**

- A repeatable, tested source qualification process with separate technical and
  legal gates, explicit five-action permissions and default deny.
- A 34-source evidence inventory and licence register with URLs and access date.
- A documented Khulna boundary candidate assessment with explicit blockers and
  no invented identifiers or authority.
- A CRS/datum qualification matrix and refusal rules for unknown CRS and
  unverified vertical transforms.
- A terrain/hydrology readiness assessment that distinguishes observed data
  from model-derived products.
- Dataset-level duplicate-ingestion/version-conflict validation rules.
- Existing synthetic geospatial processing, vector/raster pipeline, tiles,
  catalogue, provenance, backup/restore and regression capabilities remain
  intact.

**TERRAMAP cannot claim after Mission 019:**

- That any real geographic dataset is ingested, qualified, approved, published
  or redistributable.
- That any Khulna administrative boundary is authoritative, current or
  geometrically verified.
- That any real DEM or hydrology product is validated for Khulna delta
  drainage, flood modelling, tidal analysis or discharge estimation.
- That any positional accuracy has been measured against an independent
  reference.
- That a permissive provider licence label is an approval or that public
  download/redistribution is allowed.
- That BUTM 2010, vertical datum conversion or mixed vertical datum analysis is
  supported.
- That the 500 000-feature profile or real-data ingestion path is complete
  unless the measured evidence in §12 says so.
