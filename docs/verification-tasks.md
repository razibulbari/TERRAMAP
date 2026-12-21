# TERRAMAP — Verification task register

Updated after Mission 021 (2026-12-17). Statuses reflect evidence, not
implementation intent.

Legend: **Closed** = evidence recorded. **Open** = no evidence yet.
**Partial** = part of the task is proven.

## A. Data and licence

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-01 | Populate licence permissions for the nine seeded licences | **Partial** | The curation workflow exists and is tested, but no real licence was approved. All nine real licences keep `allowed = false`. Only the synthetic fixture licence has a decision: `internal_view` allowed, four actions denied. Mission 008 adds the first real licence evidence: six quoted SoB purchase terms, the HDX `license_id`/`license_title`/`license_url` for COD-AB, geoBoundaries `boundaryLicense`, the GADM non-commercial clause and the World Bank CC BY 4.0 statement, with a proposed matrix. No decision was recorded. See `docs/licence-review.md` and `docs/source-qualification.md` |
| V-02 | PROJ grid inventory and vertical transform verification | **Open** | No grid registered; all vertical conversion refused. Mission 020: host and Docker pyproj 3.7.2 / PROJ 9.5.1 report no grid files; `EPSG:4979 -> EPSG:3855` names missing `us_nga_egm08_25.tif`, and `4979 -> 5773` names missing `us_nga_egm96_15.tif`. Copernicus DEM tiles carry no vertical GeoKey; vertical GeoKey reading was fixed and exposed. No conversion performed |
| V-03 | ADM-01 curator review | **Open** | Dataset seeded as draft; still quarantined. Mission 020 file checks pass, but no curator approval exists |
| V-04 | Resolve HDX `isopen: false` against CC BY 3.0 IGO | **Open** | The HDX API (`package_show`) returns `license_id = cc-by-igo`, `license_url` = CC BY 3.0 IGO legal code and `isopen = false`, while the page shows "Visibility: Public". `isopen` is not defined in the HDX metadata reference, so the flag is still unexplained. The licence field and its URL are the legal statement |
| V-05 | Resolve HWSD licence conflict | **Open** | Licence seeded as `HWSD-UNRESOLVED` |
| V-06 | Written terms from request-only providers | **Open** | Not contacted |
| V-07 | Legal review of internal-analysis boundary | **Open** | Not requested; no accountable curator approval in Mission 020. The demo curator account was not used for self-approval |
| V-08 | Confirm union-level count | **Open** | Unions not seeded |

## B. Geospatial engineering

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-09 | Storage adapter parity (filesystem, MinIO, S3) | **Open** | Only the filesystem adapter exists; the others raise a configuration error |
| V-10 | Benchmark the 200 000 feature threshold | **Closed 2026-12-14, synthetic scope, per operation** | `docs/quality/mission-016-bench.json` loads and measures 1 000 / 10 000 / 100 000 / 200 000 / 500 000 features. At 200 000: staging 108.4 s, validation 0.67 s, indexed bbox p95 8.0 ms, page p95 119 ms, attribute p95 332 ms, intersects join p95 305 ms (91 304 pairs), tile p95 195 ms; GiST index in every bbox and join plan, no sequential scan of `vector_source_feature`; 147.7 MB table and indexes. At 500 000: bbox 7.7 ms, join p95 482 ms, tile 214 ms, attribute 733 ms, staging 280.7 s with 753 MB peak Python memory. The 100 000 join that timed out in Mission 015 now completes in 145 ms; the cause was missing planner statistics, not the predicate (V-188). The 200 000 threshold stays the configured value. Not proven: real datasets, concurrent load, and the 500 000 attribute path, which is a scan over JSONB (V-203) |
| V-11 | Prove PMTiles eligibility on a real layer | **Partial** | No tile build exists. Mission 008 assesses eligibility from published metadata: 64 districts, 16 621 vertices on average (maximum 33 145), about 1.06 million vertices nationally. That is inside the review threshold for a published, immutable vector layer, but no archive was built and no file was read |
| V-12 | Pin the STAC projection extension and validate | **Open** | No STAC generation |
| V-13 | Evaluate the STAC raster extension | **Open** | Not started |
| V-14 | Delta-terrain caution flag behaviour | **Partial** | Field returned by the API and asserted `false` in tests; no real raster with an unknown datum |

## C. Operations and security

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-15 | Cross-store backup and restore | **Closed 2026-12-12** | `pg_dump` + `pg_restore` into a scratch database, exit 0, row counts matched for 6 tables; storage manifest written (empty storage). See `docs/operations.md` |
| V-16 | Retention for backups and audit partitions | **Partial** | Retention table documented in `docs/operations.md`; no approval; `audit_log` not partitioned |
| V-17 | Bootstrap against a live database | **Closed 2026-12-12** | `test_auth_flow.py`: flag gate, single admin, weak password rejection, second bootstrap refused |
| V-18 | Offline reset against a live database | **Closed 2026-12-12** | `test_auth_flow.py`: reset works, all sessions for the user are revoked, audit rows written |
| V-19 | Cache isolation and eviction | **Open** | No cache implementation; only the namespace and settings exist |
| V-20 | Complete permission matrix | **Closed 2026-12-12** | Unit: 12 API actions against 4 roles. Integration: 5 licence actions across public allow, deny-all, and version override. Default deny proven at the API boundary |
| V-21 | SSRF protection for URL ingestion | **Open, not applicable yet** | No URL ingestion endpoint exists; nothing to test |
| V-22 | No filesystem paths or keys in API responses | **Closed 2026-12-12** | Integration test scans 5 response bodies for `storage_key`, `bronze/`, drive paths and temp folders |

## D. Application interface and sessions (Mission 005)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-23 | Login, logout and session endpoint contract | **Closed 2026-12-12** | `test_auth_api.py`: 11 tests — login returns the actor, `/auth/me` returns 200 after login and 401 after logout or expiry, logout returns 204 and is idempotent |
| V-24 | Logout revokes the session on the server | **Closed 2026-12-12** | Integration test re-uses the pre-logout cookie and gets 401; repeated in a live browser, where the old cookie returned 401 from `/auth/me` after signing out |
| V-25 | Session token never reaches the response body | **Closed 2026-12-12** | Test asserts no token, digest or `password` field in any auth response; the token is only in the `HttpOnly` cookie |
| V-26 | Cookie hardening | **Closed 2026-12-12** | Test asserts `HttpOnly`, `SameSite=Lax`, `Path=/`, and that `Secure` is absent because the environment is local; `document.cookie` is empty in the browser |
| V-27 | Failed login does not reveal whether an account exists | **Closed 2026-12-12** | Unknown email and wrong password return the same 401 status and the same `detail` text, and neither sets a cookie. Response time was not measured |
| V-28 | Restricted dataset metadata never reaches the UI | **Closed 2026-12-12** | A published fixture record is visible to an authenticated viewer and returns 404 to an anonymous caller and to a viewer after a narrowing override. The public list and pagination exclude it. `test_curation_api.py` plus `LICENCE_NOT_APPROVED` and `OVERRIDE_WIDENS_LICENCE` refusals |
| V-29 | No fabricated values in the dashboard | **Closed 2026-12-12** | Overview reads `/health/ready`, `/version`, dataset and region counts; missing fields render as `Unavailable`. Asserted in `App.test.tsx`; screenshots 01 and 06 |
| V-30 | Honest empty and error states | **Closed 2026-12-12** | Empty catalogue explained in the UI and table; a failed regions request rendered the error state and a retry control (screenshot 08). Covered by `App.test.tsx` |
| V-31 | Responsive desktop and tablet layout | **Closed 2026-12-12** | No horizontal overflow at 1440 × 900 or 820 × 1000 in Chromium, Firefox and WebKit (`docs/quality/mission-006-browsers.json`). Sidebar becomes a top bar below the desktop breakpoint. Screenshot 07 |
| V-32 | Accessibility baseline | **Partial** | axe-core reports 0 violations on seven sections in both themes and in all three engines; keyboard order starts at the skip link in Chromium and Firefox; every control is labelled. Five contrast failures were found and fixed. A human screen-reader session has not been run |
| V-33 | Frontend test suite | **Closed 2026-12-12** | 10 UI tests (`App.test.tsx`) pass, including the curation gate and the review-note requirement. `tsc --noEmit` and `vite build` pass |
| V-34 | Dataset detail view against a real record | **Closed 2026-12-12** | The published fixture opened in the browser: publication status, licence with review badge, version row with CRS, vertical datum and resolution, provenance note. Screenshot 14 |
| V-35 | Curator endpoint contract and authority | **Closed 2026-12-12** | `GET /curation/licences`, `POST /curation/licences/{code}/review`, `PUT .../permissions/{action}`, `GET /curation/datasets`, `PUT .../versions/{label}/permissions/{action}`, `POST .../validate`, `POST .../publish`. Anonymous 401, viewer 403, curator allowed; the service applies `permission:decide`, `version:write` and `version:publish` |
| V-36 | CSRF strategy for state-changing requests | **Closed 2026-12-12** | Double-submit cookie `terramap_csrf` (readable) plus `X-CSRF-Token`. Missing or wrong header → `403 CSRF_FAILED` and the session survives; tested on logout and on curation, and sign-out passes in all three browsers |
| V-37 | Overrides cannot widen the licence | **Closed 2026-12-12** | Unit tests for `licence_ceiling`; SQL uses licence AND override; widening write refused with `409 OVERRIDE_WIDENS_LICENCE`; narrowing still works and hides the record again |
| V-38 | Synthetic fixture cannot reach a non-local environment | **Closed 2026-12-12** | `seed_dev_fixture` raises `ConfigurationError` unless `TERRAMAP_ENVIRONMENT=local`; the record is labelled SYNTHETIC in title, description, licence name and publisher |
| V-39 | Every curation decision is audited | **Closed 2026-12-12** | Audit rows `curation.license_reviewed`, `curation.license_permission_decided`, `curation.version_validated`, `curation.version_published`, `curation.version_permission_decided`, each with actor, before/after and the note |
| V-40 | Current Chromium, Firefox and WebKit | **Closed 2026-12-12** | One scripted journey per engine: sign in, seven sections, axe, keyboard order, two viewport sizes, sign out. 0 violations, 0 failures in Chromium 160, Firefox 162, WebKit 27.2. See `docs/quality/` |

## E. Map workspace (Mission 007)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-41 | Map engine initialises and is destroyed cleanly | **Closed 2026-12-12** | `MapWorkspace.test.tsx` mounts the component, asserts one engine instance, and asserts `remove()` on unmount. The live run in three engines shows a WebGL canvas |
| V-42 | Coordinate readout, zoom and scale | **Closed 2026-12-12** | Cursor readout formats WGS 84 with a hemisphere and shows `—` when the pointer leaves. Zoom readout follows the map. Scale bar from MapLibre in metres. Asserted in `MapWorkspace.test.tsx` and read from the live page in `docs/quality/mission-007-map-browsers.json` |
| V-43 | Layer discovery obeys the licence gate | **Closed 2026-12-12** | `test_layers_api.py`: anonymous sees none, a viewer sees the permitted layers, an unreviewed licence hides its layer, draft layers and layers on draft versions are absent, a forbidden single request is 404. Uses the same `_visibility_clause` as the catalogue |
| V-44 | Unsupported source types are never drawn | **Closed 2026-12-12** | Raster returns `cog` with `RASTER_SERVING_NOT_IMPLEMENTED`, pmtiles with a tileset returns `SERVING_NOT_IMPLEMENTED`, a non-EPSG:4326 version returns `CRS_NOT_SUPPORTED`, and every one is `renderable: false` with `source.url = null`. The client refuses any type other than `geojson` |
| V-45 | Layer visibility, order and opacity | **Closed 2026-12-12** | Pure-function tests for order and renumbering, component tests for toggle and opacity paint values, and the live journey toggles and sets 40% in three engines |
| V-46 | No basemap provider is contacted | **Closed 2026-12-12** | ADR-009 records the empty style. The browser check records every request and fails on any host other than `127.0.0.1`. Result: 0 external requests |
| V-47 | The synthetic map fixture stays local and labelled | **Closed 2026-12-12** | `seed_dev_fixture` raises outside `TERRAMAP_ENVIRONMENT=local`; the API marks `synthetic: true` from the `SYNTH-` licence prefix and refuses the data route with `SYNTHETIC_LOCAL_ONLY` outside the local environment. Labelled in title, description, licence, publisher and the data note |
| V-48 | Map workspace across browsers and viewports | **Closed 2026-12-12** | One scripted journey in Chromium, Firefox and WebKit; no horizontal overflow at 1440 × 900, 820 × 1000 and 390 × 844. See `docs/quality/mission-007-map-browsers.json` |
| V-49 | Map accessibility | **Closed 2026-12-12** | axe-core reports 0 violations on the map workspace in both themes and all three engines. Every control has a name: the map region, the toolbar buttons, the layer checkbox, the opacity slider, the move buttons and the theme toggle. The map canvas is keyboard focusable and MapLibre's own keyboard handler moves it. A screen-reader session is still not run (see V-32) |

## F. Deferred by ruling

| Item | Status |
|---|---|
| Production host, CDN, object storage | Deferred |
| Full OIDC integration | Deferred; interface only |
| Email password recovery | Not required |
| Union-level geometry | Blocked by V-08 |
| Any elevation product mixing vertical datums | Blocked by V-02 |

## G. Source qualification (Mission 008)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-50 | Candidate source inventory with provider identification | **Closed 2026-12-12** | Eight candidates assessed in `docs/source-qualification.md`. Each is identified as a dataset, a product or a portal, with URLs. SoB and NSDI are described as a product and a portal, not as downloads |
| V-51 | Licence evidence quoted from the provider | **Closed 2026-12-12** | Six SoB purchase terms quoted; HDX licence fields read from `package_show`; geoBoundaries `boundaryLicense` and `licenseSource` read from the API; GADM, World Bank, OSM and GAUL terms quoted. Nothing approved |
| V-52 | Khulna District and upazila presence in the candidate file | **Open** | No file was downloaded, so no feature was checked. District counts (64) support national coverage only. This is acceptance test 5 of the ingestion specification |
| V-53 | CRS and geometry verified against the file | **Open** | No candidate states its CRS in machine-readable metadata. SoB states BUTM 2010 / WGS84 / Transverse Mercator, which has no verified PROJ pipeline and no `crs` row |
| V-54 | Written terms from SoB or BBS | **Open** | Not requested. The purchase terms forbid reproduction, alteration and display, so a separate written agreement is the only authoritative route |
| V-55 | World Bank boundary lineage | **Open** | The catalogue page states CC BY 4.0 and Admin 0–2 but no lineage. A secondary catalogue says SALB, then HDX, then national providers. Not verified |
| V-56 | Ingestion specification approved before download | **Open** | A ten-step specification is proposed in `docs/source-qualification.md`; it is not approved and nothing was executed |

## H. Ingestion and processing (Mission 009)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-57 | Ingestion architecture documented | **Closed 2026-12-12** | `docs/ingestion-architecture.md` records the six stages, the rules table, the schema change and the limitations. ADR-010 records the decisions |
| V-58 | Vector validation pipeline | **Closed 2026-12-12** | GeoJSON and GeoPackage readers plus 13 rule codes; `tests/unit/test_vector_validation.py` (16 tests) and `tests/integration/test_ingestion_postgis.py` (14 tests). PostGIS insertion is covered by `test_features_are_stored_in_wgs84`: 6 features in EPSG:32631 became 6 valid rows at SRID 4326 |
| V-59 | Raster validation foundation | **Closed 2026-12-12** | `app/modules/ingestion/raster.py` parses the TIFF container and GeoKeys and reports 10 rule codes; `tests/unit/test_raster_validation.py` (8 tests). Both fixtures are files the writer produced, so third-party compatibility is unproven |
| V-60 | CRS identification with no silent assignment | **Closed 2026-12-12** | `tests/unit/test_crs.py`: a missing or invalid declaration is `unknown`, a mismatch is blocking, and a document with no CRS is refused (`test_missing_crs_is_blocking_and_not_assumed`, `test_missing_geokeys_blocks_and_does_not_assume_wgs84`) |
| V-61 | Transformation planning and grid refusal | **Closed 2026-12-12** | `test_plan_refuses_a_missing_grid_instead_of_using_a_ballpark`: EPSG:27700 to EPSG:4326 is refused with `CRS_GRID_UNAVAILABLE` and names `uk_os_OSTN15_NTv2_OSGBtoETRS.tif`; EPSG:32631 to EPSG:4326 is ready with 0 m stated accuracy. Vertical and geoid grids are still untested (V-02) |
| V-62 | Immutable raw storage and retry | **Closed 2026-12-12** | Bronze keys are content-addressed and write-once; `test_bronze_objects_cannot_be_overwritten_or_deleted` asserts `ObjectExistsError` and `ImmutableObjectError`; `test_retry_reuses_the_bronze_object` proves one object after two runs; `test_tampered_bronze_object_is_detected` proves a modified object blocks the next run |
| V-63 | Interrupted ingestion and retry | **Closed 2026-12-12** | `test_interrupted_acquisition_leaves_no_bronze_object`: a simulated write failure leaves no object under the final key, and the immediate retry succeeds |
| V-64 | Synthetic fixtures are labelled and never production | **Closed 2026-12-12** | `app/modules/ingestion/synthetic.py` labels every feature, layer name and note; geometry sits near 2°E 45°N, far from the study area; `synthetic_environment_guard()` refuses registration outside `local` and `ci`; the fixtures are not reachable from `app.seed` |
| V-65 | Registration writes draft rows only | **Closed 2026-12-12** | `test_registration_writes_draft_rows` asserts `status = 'draft'`, the pinned checksum, the bronze key, the `asset` immutability flag, report rows and a 4326 extent; `test_registration_refuses_a_reused_version_label` gets `409 INGESTION_BLOCKED`; no permission row is written |
| V-66 | PostGIS geometry, SRID, envelope and index validation | **Closed 2026-12-12** | `test_postgis_capabilities` (PostGIS 3.4.2, GEOS 3.12.1, geography supported for 4326 only, GiST available), `test_inspect_geometry_reads_facts` (validity, type, SRID, 5 vertices, envelope), `test_inspect_geometry_reports_invalidity`, `test_repair_geometry_makes_it_valid`, `test_required_spatial_indexes_exist` |
| V-67 | Performance measured | **Closed 2026-12-12** | `docs/quality/mission-009-performance.json`, produced by `backend/scripts/measure_mission009.py`: 5 000 synthetic features in 1 675 ms (0.34 ms per feature); 5 000 PostGIS inserts in 239 ms (0.048 ms per feature) inside a rolled-back transaction. One machine, warm process, median of three runs |
| V-68 | GeoParquet evaluated | **Closed 2026-12-12** | Evaluated and deferred in `docs/ingestion-architecture.md` §8.1; a `.parquet` file is refused with `UNSUPPORTED_FORMAT` (`test_geoparquet_is_refused_not_approximated`) |
| V-69 | Rasterio and GDAL evaluated | **Closed 2026-12-12** | Evaluated and not adopted in `docs/ingestion-architecture.md` §8.3 and ADR-010: a second PROJ and GEOS copy, and no pixel work in scope |
| V-70 | Real dataset ingestion | **Open** | Blocked by V-52 to V-56 and the R1 ruling. The pipeline refuses a non-synthetic source (`INGEST_SYNTHETIC_ONLY`) |

## K. Rust accelerator (Mission 012)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-112 | Baseline profiling separates cost | **Closed 2026-12-13** | Decode, NumPy statistics, mask and memory measured before any Rust was written; `docs/quality/mission-012-bench.json` |
| V-113 | Rust module builds reproducibly | **Closed 2026-12-13** | rustc 1.100.1, `Cargo.lock` committed, wheel 740 257 bytes; `docs/rust-engine.md` §7 |
| V-114 | Python invokes the extension | **Closed 2026-12-13** | `terramap_spatial` import, `accelerator.status()` reports 0.1.0; 40 Python-side tests |
| V-115 | Python implementation remains the default | **Closed 2026-12-13** | `TERRAMAP_RASTER_STATISTICS_BACKEND` defaults to `numpy`; no silent fallback; a test asserts the default |
| V-116 | Numerical agreement within documented tolerance | **Closed 2026-12-13** | Worst relative difference 2.0 × 10⁻¹⁶; tests use 1e-9; counts, minimum and maximum exact |
| V-117 | Mission 011 tests intact | **Closed 2026-12-13** | 229 unit tests pass; no Mission 011 test was weakened; one reference bug was fixed and a regression test added |
| V-118 | Rust tests cover types and edge cases | **Closed 2026-12-13** | 11 Rust tests plus 40 Python tests: eight types, NoData, NaN, infinity, empty, all-NoData, uint32 maxima, strided, concurrent |
| V-119 | No unsafe memory handling | **Closed 2026-12-13** | No `unsafe` block in the crate; input is borrowed as a checked slice; buffer compared before and after a call |
| V-120 | No unnecessary buffer copies | **Closed 2026-12-13** | Kernel borrows the input; 98 304 KiB traced for NumPy against 1 KiB for Rust on 4 M float64 values. A strided array costs one explicit copy in Python |
| V-121 | Benchmarks include unfavourable cases | **Closed 2026-12-13** | 4 096 elements: Rust 1.6× slower; 256 elements: equal; both reported |
| V-122 | Production decision is evidence-based | **Closed 2026-12-13** | ADR-013: opt-in; the decoder, not the kernel, dominates a single window |
| V-123 | Packaging and deployment reproducible | **Closed 2026-12-13** | Pinned `Cargo.lock`, wheel per platform, no binaries committed, `.gitignore` updated |
| V-124 | CI builds and tests the extension | **Open** | No CI job was added; the rest of the suite does not need it |
| V-125 | The accelerator is on a request path | **Open** | No HTTP route serves window statistics yet |
| V-126 | One-pass multi-band for all types | **Open** | The single-pass kernel is float64 only; other types use one call per band |

## L. Processing pipeline (Mission 013)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-127 | Unified processing interface with CRS, dimensions, bands and overview inspection | **Closed 2026-12-13** | `processing/interface.py`; unit tests open a streamed asset, expose metadata and refuse an unsupported dtype; no filesystem path in the description |
| V-128 | Persistent job lifecycle with immutable terminal states | **Closed 2026-12-13** | Migration 0015 adds `cancelling`, progress, backend, lock, retry and completion columns plus the `terramap_job_terminal_guard` trigger; integration tests cover queued/running/succeeded/failed/cancelled, and the trigger refuses a terminal transition unless `terramap.job_correction = on` |
| V-129 | Windowed processing within a memory budget | **Closed 2026-12-13** | Block-aligned windows, validated 16–4096 size, budget check; 12 windows and 48.0 MB read for a 48 MB raster; a budget below the minimum window is refused |
| V-130 | Initial operation set with declared contracts | **Closed 2026-12-13** | `summary_statistics`, `masked_statistics`, `range_mask`, `window_extract`; `GET /processing/operations` returns parameters, output, CRS/NoData behaviour, precision and failure conditions; contract tests assert every field |
| V-131 | Derived-product provenance | **Closed 2026-12-13** | `derived_product` plus a `lineage` row: parent asset, operation/version, parameters, backend, software versions, CRS, NoData, dtype, dimensions, SHA-256, size, validation, creator; asserted field by field in `test_range_mask_registers_a_derived_product_with_provenance` |
| V-132 | No incomplete or failed output is registered | **Closed 2026-12-13** | Output is written to a temp file, copied, validated by reopening, and registered in the same transaction as job success; failure and cancellation tests assert no product and no key |
| V-133 | Safe cancellation | **Closed 2026-12-13** | Queued cancellation is immediate; running cancellation is checked between windows and deletes the temp output; API returns 409 for terminal jobs |
| V-134 | Retry without duplicate outputs | **Closed 2026-12-13** | Storage-failure retry: job requeued, then succeeded with one product and two runs; `derived_product.job_id` is unique; a second execution of a succeeded job is a no-op |
| V-135 | Interrupted-job recovery | **Closed 2026-12-13** | `recover_stale` requeues an expired lock, completes a job whose product exists, and fails it when retries are exhausted; integration test covers both branches |
| V-136 | Resource limits and worker concurrency | **Closed 2026-12-13 (Mission 014)** | `docs/quality/mission-014-load.json`: 14 jobs at the configured limit of 2, 18.8 jobs/s, p95 0.13 s, no observed lock waiters, 187 MB peak RSS, storage and API timings recorded. Single-host limits documented |
| V-137 | Authenticated API without internal leakage | **Closed 2026-12-13** | Anonymous 401, analyst 403 on create, another curator 404, owner 201/200, CSRF 403; responses scanned for `storage_key` and `bronze/` |
| V-138 | Frontend reflects real processing state | **Closed 2026-12-13** | `ProcessingPage` lists, creates, polls, cancels and shows results from the real endpoints; `tsc` and `vite build` pass; the page was opened in Chromium against the live API and showed four real jobs (one cancelled), the derived SHA-256 and validation. `docs/quality/mission-013-processing-page.png` |
| V-139 | Explicit backend selection | **Closed 2026-12-13** | Backend is chosen at creation, recorded on job and run, never switched; a requested Rust backend without the extension is refused; NumPy/Rust results agree within 1e-12 in the integration test |
| V-140 | Source assets remain immutable | **Closed 2026-12-13** | Bronze SHA-256 and size compared before and after a derived job; no code path writes or deletes bronze; storage contract refuses both |
| V-141 | Full workflow and regression verification | **Closed 2026-12-13** | 376 passed, 12 skipped with PostgreSQL 16.10 + PostGIS 3.7; 23 new integration tests; no existing test weakened; migrations chain and schema tests updated to head 0015 |
| V-142 | Whole-operation performance measurement | **Closed 2026-12-13** | `docs/quality/mission-013-bench.json`: stats 720 ms NumPy / 478 ms Rust, mask 275 ms, extract 53 ms; 48 MB read, window count and peak memory recorded |
| V-143 | Derived outputs cannot be published or inherit permissions | **Closed 2026-12-13** | Products are `draft`, are not `asset` rows, appear in no catalogue query and grant no permission; API returns only a summary with `unpublished: true` |
| V-144 | No real data, no licence or publication change | **Closed 2026-12-13** | Synthetic rasters only; ADM-01 untouched; licence and publication gates unchanged; the processing gate adds `internal_analysis`, it does not remove one |
| V-145 | Writer GDAL cross-check | **Closed 2026-12-13 (Mission 014)** | Rasterio 1.5.2 / GDAL 3.12.2 in an isolated venv read five synthetic writer outputs: pixels, dtype, bands, NoData, CRS, transform, compression and strips agree; Rasterio output reads back through the TERRAMAP reader. `docs/quality/mission-014-writer-interop.json`; no production dependency |
| V-146 | Derived-product adoption into the catalogue | **Closed 2026-12-13 (Mission 014)** | `derived_adoption` plus a derived asset in a draft version; checksum, job, source, CRS and artifact checks; idempotent repeat, conflict on another version, audit event; `test_version_adoption.py` |
| V-147 | CI job for the processing integration suite | **Partial** | `.github/workflows/ci.yml` now seeds reference data, runs the full integration suite (including processing and adoption), a load test, Rust tests/clippy and the writer interop job. The workflow was not executed here: no GitHub runner is available locally |

## M. Version integration and publication readiness (Mission 014)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-148 | Explicit derived-product adoption workflow | **Closed 2026-12-13** | Migration 0016 adds `derived_adoption` (unique product, unique asset, destination version, validation run, actor, note, time); `catalog/versions.py::adopt_product` is the only writer |
| V-149 | Only completed and validated products are adopted | **Closed 2026-12-13** | Service checks job `succeeded`, job input equals source, product `draft`, read-back `passed`, lineage row and storage checksum; the adoption trigger repeats the job/product checks; failure test leaves no row |
| V-150 | Destination version eligibility and CRS match | **Closed 2026-12-13** | Draft only; a published version gives `VERSION_IMMUTABLE`, another status `VERSION_INELIGIBLE`; a null or different version CRS is refused with `ADOPTION_BLOCKED`. No inference, no reprojection |
| V-151 | No silent overwrite; deterministic duplicates | **Closed 2026-12-13** | Repeated adoption into the same version returns the same asset (`already_adopted: true`); another version is `ADOPTION_CONFLICT`; a different product with the same SHA-256/storage key is refused by unique constraints and mapped to the same code; concurrent test leaves one row |
| V-152 | Source asset stays immutable | **Closed 2026-12-13** | Adoption reads the source and writes a separate derived asset row; bronze trigger and storage contract unchanged; the provenance test compares source checksum before and after |
| V-153 | Traceable asset relationship and audit | **Closed 2026-12-13** | Asset role `derived` with adoption row; `adoption.asset_adopted` audit includes product, asset, job, source, checksum, validation run and `permissions_granted: false` |
| V-154 | Published versions immutable | **Closed 2026-12-13** | Service refusals in adoption, validation and permission decisions; `trg_published_version_guard` and `trg_asset_version_guard` refuse SQL changes. Tests assert the database errors and the API refusal |
| V-155 | Version states and ownership | **Closed 2026-12-13** | Draft/validated/published transitions unchanged; create and manage need `version:write`; adoption resets the destination to `draft`; validation needs a registered CRS; a new version is the correction path |
| V-156 | Version creation API | **Closed 2026-12-13** | `POST /curation/datasets/{slug}/versions` with label, explicit CRS, datum, access route and optional supersedes; duplicate label 409; no permission row is created; CSRF and role checks tested |
| V-157 | Extended provenance survives supersession | **Closed 2026-12-13** | Detail joins product, job, source asset/version and adoption: operation/version, parameters, backend, software versions, source and output checksums, CRS, NoData, timestamps, validation reference. History lists `supersedes_id`; records are pointers, not filenames |
| V-158 | Five-outcome raster validation with stable codes | **Closed 2026-12-13** | `catalog/derived_validation.py`: 25 `DERIVED_` rules; verdicts valid, valid_with_warnings, invalid, unsupported, unable_to_verify; findings persisted in `validation_report` under one run id; namespace test |
| V-159 | No repair, resampling or CRS inference in validation | **Closed 2026-12-13** | Validation head/read is read-only; a missing GeoKey CRS is `DERIVED_CRS_DECLARED` blocking; mismatches are reported, not corrected; tampered artifact test |
| V-160 | Version validation covers assets and blocks publication | **Closed 2026-12-13** | `_evaluate` adds asset presence/checksum and deep derived findings; blocking keeps status `draft`; `publish_version` checks the latest run only; tests cover invalid artifact, unsupported/unverifiable detail and the publish refusal |
| V-161 | Publication readiness without collapsing entities | **Closed 2026-12-13** | Detail returns readiness checks (licence, status, findings, assets, adoption links) and separate permission decisions; `publish_ready` is advisory; layer/tileset tables untouched; no publication performed |
| V-162 | Licence permissions are never widened | **Closed 2026-12-13** | Adoption copies no `VersionPermission`; destination overrides and licence ceiling still resolve independently; audit records `permissions_granted: false`; existing non-widening tests still pass |
| V-163 | Authenticated API endpoints | **Closed 2026-12-13** | Version create/detail/adopt/validate/validation/publish routes; `version:write`; CSRF on mutations; analyst 403 and missing-CSRF 403 tested; no storage key or path in responses |
| V-164 | Frontend version management | **Closed 2026-12-13** | `VersionsPage`: dataset/version select, draft creation, adoption by product id, validation, readiness, findings, assets with provenance, history. Strictly API data. `tsc` and `vite build` pass; page opened against the live API (see quality report) |
| V-165 | Writer interoperability and CI/load closure | **Closed 2026-12-13** | Rasterio 1.5.2 / GDAL 3.12.2 cross-check: 5 cases, 0 disagreements; reverse read of Rasterio output passes; load report at limit 2; CI workflow adds Rust, interop, seed and load jobs (not executed locally) |
| V-166 | Full regression | **Closed 2026-12-13** | Backend **389 passed, 12 skipped** (OGC sample absent) on PostgreSQL 16.10 + PostGIS 3.7; frontend typecheck, unit tests and build pass; migrations head 0016 |

## N. Vector processing and synthetic demonstration (Mission 015)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-167 | Read authorization on vector routes | **Closed 2026-12-14** | `GET /vector/operations`, `/sources` and `/sources/{id}` require `analysis:run` and effective `internal_analysis`; a denied source returns 404, not 403. `test_vector_processing.py` covers viewer/anonymous refusal and the licence-denied 404 |
| V-168 | Frontend job permission matches the API | **Closed 2026-12-14** | `VectorPage` separates `canStage` (analyst+) from `canCreateJob` (curator/admin); a viewer sees neither form; tested through the API in the same suite. Backend authorization was not weakened |
| V-169 | Property names are never SQL | **Closed 2026-12-14** | Filters, sort keys and join attribute keys are schema-checked and bound (`properties ->> :k`, `:a0left`); quotes, spaces, Unicode, reserved words, SQL fragments and empty names are accepted as data or refused. `test_vector_processing.py` runs them against PostGIS |
| V-170 | Migration-chain test naming | **Closed 2026-12-14** | Renamed to `test_all_eighteen_revisions_exist`; revisions 1..18 and their parent links are asserted |
| V-171 | Migration 0017/0018 applied and verified | **Closed 2026-12-14** | Applied on disposable PostgreSQL 16.10 + PostGIS 3.7.0. `test_schema.py` checks the three tables, GiST/GIN indexes, SRID/2-D/job/derived constraints and `layer.asset_id`; downgrade 0018→0017→0016→0017 ran on `terramap_migrate`, then the chain was rebuilt from clean |
| V-172 | Ingestion and staging coverage | **Closed 2026-12-14** | GeoJSON, single- and multi-layer GeoPackage selection, geometry/dimension inspection, CRS identification, counts/schema, null/empty/invalid/mixed geometry, immutable source, checksum verification, idempotent re-staging, conflict and interrupted staging |
| V-173 | Validation and auditable repair | **Closed 2026-12-14** | Ten validation rules including empty, invalid, SRID mismatch, dimensions, mixed families, duplicate refs and schema; repair via `ST_MakeValid` records checksums, algorithm/version, type/dimension changes and before/after validation; the source row is unchanged |
| V-174 | Every declared operation | **Closed 2026-12-14** | Area, length, distance, count, buffer, geodesic buffer, clip, intersection, difference, symmetric difference, union, simplify and repair; CRS refusal, units, empty results, invalid inputs and failure codes tested |
| V-175 | Queries | **Closed 2026-12-14** | Equality/comparison/range/null/text filters, bbox, predicates, sorting, stable pagination, counts, feature cap, timeout mapping and injection resistance; the bbox plan names `ix_vector_source_feature_geom` |
| V-176 | Joins | **Closed 2026-12-14** | Intersects, within and nearest; up to three attribute matches; deterministic nearest ordering; one-to-many and many-to-many; CRS mismatch refused; pair limit and timeout enforced |
| V-177 | Job lifecycle | **Closed 2026-12-14** | Creation, worker claim, progress, cancellation, retry, stale recovery, duplicate prevention and a deliberately failing job; outcomes recorded on job and run |
| V-178 | Adoption and version validation | **Closed 2026-12-14** | The demonstration adopts five products into `demo-0001`, validates it (0 blocking, 2 warnings: no spatial extent, unknown vertical datum) and publishes it; 10 assets, 5 derived |
| V-179 | CRS and measurement integrity | **Closed 2026-12-14** | Planar mode for projected CRS; geodesic mode only for EPSG:4326; other geographic CRS refused; buffer/simplify require a projected CRS; the 300 m demo buffer and 3 977 274 m² area report metres, not degrees |
| V-180 | Deterministic synthetic dataset | **Closed 2026-12-14** | Five fixtures near 20° E 60° N, generated by one function; `docs/quality/mission-015-fixtures.json` records SHA-256, sizes, counts and geometry types; licence `SYNTH-ASTER-VALE-1.0` (internal view/analysis only) |
| V-181 | Real pipeline to a published version | **Closed 2026-12-14** | `scripts/mission015_demo.py`: 5 staged and validated sources, 5 `vector_process` jobs succeeded, 5 products adopted, version validated and published, 9 layers. No geometry is authored by the frontend |
| V-182 | Layer delivery and provenance | **Closed 2026-12-14** | `/layers/{slug}/data` serves staged features from PostGIS and verified derived artifacts, with `origin`, `operation`, `feature_count`, `truncated`, `validation`, `asset_sha256`; layer rows point at `asset_id`; unrenderable layers refuse |
| V-183 | Interactive demonstration map | **Closed 2026-12-14** | `frontend/scripts/check-demo.mjs`: 9 independent layers visible, toggle, opacity 40%, reorder, reset, cursor/zoom/scale readouts, 5-row feature inspection, no external request. Chromium 160.0.8195.19, **0 axe violations** |
| V-184 | Screenshot evidence | **Closed 2026-12-14** | `mission-015-demo-map.png`, `-layer-panel.png`, `-feature-inspector.png`, `-vector-jobs.png`, `-demo-source-only.png`, `-provenance.png`, `-adoption.png`, `-validation-findings.png`, `-derived-provenance.png` |
| V-185 | Benchmark and query plans | **Closed 2026-12-14** | `docs/quality/mission-015-bench.json`: 1k/10k/100k staging, validation, bbox, attribute, join, overlay, geodesic buffer, area/length, artifact size and memory; plan nodes name the GiST index (Index Scan at 1k/10k, Bitmap Index Scan at 100k); the 100k join is refused by the 5 s timeout; machine, PostgreSQL/PostGIS versions and settings recorded. V-10 stays partial |
| V-186 | Full regression after Mission 015 | **Closed 2026-12-14** | Backend **393 passed, 50 skipped** (Rust extension and OGC sample absent) on PostgreSQL 16.10 + PostGIS 3.7.0; frontend 27 tests, typecheck and production build pass; raster suites still pass |
| V-187 | CI, demo seeding and raster baseline | **Partial** | The CI workflow was not executed locally (no runner). Demo seeding is a script plus browser verification, not a pytest fixture. The raster baseline comparison is the unchanged raster suite plus Mission 014's counts; no new raster regression run against a stored baseline image |
| V-188 | 100 000-feature join root cause | **Closed 2026-12-14** | `docs/quality/mission-016-plans.json`. With statistics, the count is 9.3 ms and the page 9.0 ms, using a nested loop with `Index Scan using ix_vector_source_feature_geom`; estimate 436 against 30 704 actual pairs. A controlled copy of the table with the same indexes and no `ANALYZE` produced a parallel scan plus bitmap probe per row and a count of about 2 790 ms. Root cause: no planner statistics on `vector_source_feature` after bulk staging, not poor index selectivity. Fixed by `ANALYZE` after staging and an explicit `&&` prefilter; service call 40 ms on the same data |
| V-189 | Join determinism and bounds | **Closed 2026-12-14** | Exact `ST_Intersects`/`ST_Within` still decides every pair after the box prefilter; `candidate_pairs` is reported; `TERRAMAP_VECTOR_JOIN_MAX_CANDIDATES` refuses with `VECTOR_JOIN_CANDIDATE_LIMIT` (tests assert the code, status and message); nearest stays one-per-source with a distance and id tie-break; ordered pagination unchanged |
| V-190 | Benchmark framework and reproducibility | **Closed 2026-12-14** | `scripts/mission016_bench.py`: deterministic data, five profiles, five sizes, median/p95/first-run, plans, buffers, memory, output size, machine and database versions; JSON and generated Markdown; absolute documented ceilings with a `failures` list (empty in this run); `TERRAMAP_BENCH_SIZES` narrows the run |
| V-191 | PostGIS index effectiveness across sizes | **Closed 2026-12-14** | GiST `ix_vector_source_feature_geom` is in every bbox plan (Index Scan at 1 000, Bitmap Index Scan from 10 000) with 0 sequential scans of `vector_source_feature`; the join plan is a nested loop over two index scans at every size up to 500 000; shared reads 0 (all hit in cache) and no temporary blocks written |
| V-192 | Server-side MVT delivery | **Closed 2026-12-14** | `GET /layers/{slug}/tiles/{z}/{x}/{y}.mvt` renders with `ST_AsMVT`/`ST_AsMVTGeom`/`ST_TileEnvelope`; `test_vector_tiles.py` decodes real tiles; 20 000-point demo layer renders through MapLibre; 100 000-feature tile p95 155 ms, 500 000 p95 214 ms |
| V-193 | Tile correctness | **Closed 2026-12-14** | Point position within 2 tile units of the independently computed Web Mercator pixel; polygon vertices inside extent + buffer; a line appears in two adjacent tiles with the same `feature_ref`; attributes preserved, numeric attributes stay numeric; an unsafe attribute name is absent from tags and present in the feature-detail record; empty tile 404 with `X-Tile-Features: 0` (MapLibre reads 404 as empty and 204 as a load error); invalid coordinates and out-of-range zoom 422 |
| V-194 | Delivery-mode selection | **Closed 2026-12-14** | The API returns `source.type` and, for MVT, the URL template and the MVT `source-layer`; `on_demand` without a staged source is `NO_STAGED_SOURCE`; `pmtiles` is `PMTILES_DELIVERY_DEFERRED`; raster is unchanged; frontend tests assert a tiled layer is drawn from a vector source without a document and is skipped when unlabelled |
| V-195 | PMTiles decision | **Closed 2026-12-14, deferred** | ADR-018. No eligible public layer (the only demonstration dataset is internal-only), no verified byte-range object-storage backend (V-09), and on-demand tiles already meet the measured need. No archive was built or served; V-11 stays Partial |
| V-196 | Cache, invalidation and authorization | **Closed 2026-12-14** | Tile route resolves the layer (published, dataset, licence) before rendering; internal response is `private, no-store`, `Vary: Cookie`, no ETag; a public immutable layer sends `public, max-age, immutable` with a version-bound ETag and answers `If-None-Match` with 304; anonymous access to an internal layer is 404 for layer, data, tile, feature list and feature detail |
| V-197 | Feature inspection through the API | **Closed 2026-12-14** | Click collects candidates by layer and `feature_ref`; the inspector reads `/layers/{slug}/features/{feature_ref}` and shows `authoritative`; tile geometry is labelled a display copy; a missing feature is 404; the list route is bounded to 200 and reports `truncated` |
| V-198 | Keyboard and text alternative | **Closed 2026-12-14** | The Feature list panel lists up to 50 features in the current view as buttons with `aria-pressed`; the browser check focuses and selects one by keyboard and opens the authoritative record; axe reports 0 violations. A human screen-reader session was not run |
| V-199 | Extended synthetic demonstration | **Closed 2026-12-14** | `docs/quality/mission-016-demo.json` and `-fixtures.json`: 8 deterministic sources (20 000 points, 120 complex polygons, 40 long lines added), 5 jobs, 12 layers, `demo-0001` published; the three large layers are `on_demand` MVT; the persistent synthetic warning is unchanged |
| V-200 | Measured delivery panel | **Closed 2026-12-14** | The panel shows the live zoom, per-layer tile request count, last tile latency and errors from map source events; counts and versions come from the layer API. No value is fabricated. `docs/quality/mission-016-browser.json` records the panel and the tile activity |
| V-201 | Licence and publication controls after Mission 016 | **Closed 2026-12-14** | Internal-only dataset is invisible and unroutable to anonymous callers on every route; no public cache header on an authenticated tile; no storage key or path in tile bodies or headers; publication and validation paths unchanged |
| V-202 | Full regression after Mission 016 | **Closed 2026-12-14** | Backend **413 passed, 50 skipped** on PostgreSQL 16.10 + PostGIS 3.7.0; frontend 29 tests, typecheck and production build pass; migration chain unchanged (0018 is the head; no schema change was needed) |
| V-203 | Remaining performance limits | **Open** | Attribute filters scan a JSONB expression, so 500 000 features cost 733 ms p95 and 100 000 dense attributes 430 ms; staging holds the whole document in Python (753 MB peak at 500 000, 280.7 s); tiles are capped at 20 000 features and truncate; concurrency, real datasets and a hardware GPU were not measured |
| V-204 | PMTiles byte-range and browser delivery | **Open** | Deferred with ADR-018; no archive, no range verification against object storage, no browser delivery check |

## O. Stabilization and reproducibility (Mission 017)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-205 | Commit organisation for Missions 009–016 | **Closed 2026-12-14** | Logical commits by mission; see `git log` |
| V-206 | Secret and credential audit before publication | **Closed 2026-12-14** | No committed secret; demo password removed from the repository and generated or read from `TERRAMAP_DEMO_PASSWORD`; `backend/data/` ignored; `.env` ignored; `.env.example` holds placeholders only |
| V-207 | GitHub Actions execution on a runner | **Closed 2026-12-14** | Run 49257912138 on `main` (commit 6fe603f): all jobs (backend, migrations, rust, writer-interop, frontend) passed; https://github.com/razibulbari/TERRAMAP/actions/runs/49257912138 |
| V-208 | README and capability matrix | **Closed 2026-12-14** | `README.md`, `docs/capability-matrix.md` |
| V-209 | Mission 002 historical reconstruction | **Closed 2026-12-14** | `docs/mission-002-reconstruction.md`, uncertainty marked |
| V-210 | Concurrency at 1, 2, 4 and 8 users | **Closed 2026-12-14** | `docs/quality/mission-017-concurrency.json`: 50 000 features, 0 errors at every level, throughput 8.49 → 30.87 ops/s, cache hit ratio 0.999–1.0, no lock waits, no temporary disk use |
| V-211 | V-10 reassessment per operation | **Closed 2026-12-14** | Direct GeoJSON delivery 13.9 ms p95; MVT tile 217 ms p95 at 1 user, 702 ms at 8 users; feature detail 196 ms p95; attribute filter 323 ms p95 at 1 user, 921 ms at 8 users; spatial join 209 ms p95; result size capped at 5 000 rows per request |
| V-212 | Failure and recovery | **Closed 2026-12-14** | Duplicate submission returns one job; interrupted job recovered by `recover_stale` and finishes once with one derived product; connection loss raises and reports failure; a refused operation creates no job |
| V-213 | Docker build and Compose lifecycle | **Closed 2026-12-15** | Docker Desktop 4.102.0 installed on `D:/Development/Tools/Docker`; data on `D:/Docker` (no VHDX on C:). `docker compose up --build -d` on empty volumes builds all images, `migrate` applies 0001–0018, db/backend/frontend healthy, worker runs. Health, ready, version, seed, PostGIS, storage self-test, frontend proxy, backup/restore fingerprint and Docker Desktop restart persistence passed. Fixes: `/data` ownership in image, one-shot `migrate` service, worker health check disabled. Detail in `docs/quality/mission-017-report.md` §10 |
| V-214 | Fresh database initialisation and full migration chain | **Closed 2026-12-14** | `createdb` + `alembic upgrade head` in 5.08 s, head `0018`, on PostgreSQL 16.10 + PostGIS 3.7.0 |
| V-215 | Backup and restore in a disposable environment | **Closed 2026-12-14** | `pg_dump`/`pg_restore` (dump 718 KB, restore 4.3 s); 12 layers, 13 stored objects, 48 tile digests identical between source and restore |
| V-216 | Accessibility: automated axe and keyboard | **Partial** | `frontend/scripts/check-demo.mjs`: 0 axe violations on the demo workspace; human screen-reader audit not performed (V-32) |
| V-217 | Production readiness assessment | **Closed 2026-12-15** | Level 1 achieved; Level 2 achieved for single-host Docker Compose on synthetic data (lifecycle verified 2026-12-15); Level 3 not achieved; report in `docs/quality/mission-017-report.md` |
| V-218 | GitHub publication | **Closed 2026-12-14** | Published to https://github.com/razibulbari/TERRAMAP (main); 13 commits pushed; CI run 49257912138 succeeded |

## P. Geospatial correctness and scientific reliability baseline (Mission 018)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-219 | Demo adoption conflict root cause and fix | **Closed 2026-12-15** | The Mission 017 conflict came from complementary overlays that partitioned the parcel extent, not from the adoption layer. Overlays made distinct; demo now yields buffer 13, intersection 6 (0.00016268 deg², sha `8d3a78b11587…`), difference 20 (0.0007072 deg², sha `4d60046f36aa…`), repair 2, union 1; 12 layers. `docs/quality/mission-018-demo.json`; unit tests in `test_geospatial_correctness` |
| V-220 | Analytic vector operation correctness | **Closed 2026-12-15** | `test_geospatial_correctness_postgis.py`: rectangle algebra for `intersection`, `difference`, `symmetric_difference`, `union`, `clip`, `count_within`; planar area/length/distance, projected buffer ring, simplify, empty results, attribute/bbox queries and joins |
| V-221 | Invalid-input refusal enforced for measurements and simplify | **Closed 2026-12-15** | `runner._refuse_invalid_geometries` raises `VECTOR_GEOMETRY_INVALID` with `invalid_count` and writes no product for `area`, `length`, `distance`, `simplify`; `test_declared_invalid_input_refusal_is_enforced` |
| V-222 | Polygon length returns perimeter | **Closed 2026-12-15** | `measurement.py` uses `ST_Perimeter` for polygons/multipolygons; analytic length test expects total 66 including polygon perimeters; old zero result fixed |
| V-223 | CRS, axis, unit and transform fail-safe behaviour | **Closed 2026-12-15** | UTM 31N central meridian `(500000, 0)` within 1e-5 m; WGS 84 round trip within 1e-9° including Bangladesh zones; missing/unknown CRS refused (`CRS_UNKNOWN`); non-4326 geographic and projected-only refusals; `test_utm_control_point_on_the_central_meridian`, `test_transform_round_trip_within_tolerance_and_bangladesh_zones`, `test_crs_kinds_and_units_are_not_silently_assumed`, `test_missing_crs_and_unusable_measurement_modes_fail_safely` |
| V-224 | Datum declaration and transformation, missing grid refusal | **Closed 2026-12-15** | EPSG:27700 is refused with `CRS_GRID_UNAVAILABLE` naming the grid; declaration and transformation are distinct; `test_missing_transformation_grid_is_refused_not_ballparked`, `test_datum_declaration_and_transformation_remain_distinct` |
| V-225 | Raster metadata, pixels, windows and NoData/NaN parity | **Closed 2026-12-15** | Synthetic GeoTIFF metadata and windows exact; stats match independent NumPy; NaN excluded with or without declared NoData and either `ignore_nodata`; NumPy/Rust parity within 1e-12; `test_synthetic_geotiff_metadata_is_exact`, `test_synthetic_pixels_and_windows_are_exact`, `test_nodata_and_nan_are_never_measurements` |
| V-226 | Integrity, provenance, immutability and failed-job no-product | **Closed 2026-12-15** | Staging preserves coordinates and refuses missing CRS; invalid jobs write no product; source checksums unchanged; adoption suite (70 tests) and full integration suite pass; no schema change (head 0018) |
| V-227 | MVT clipping, buffer coverage, count and attributes | **Closed 2026-12-15** | `tiles.py` expands source envelope by tile buffer, filters `ST_AsMVTGeom(...) IS NOT NULL` before order/limit, counts kept rows only; decoded tile matches independent Web Mercator pixel calculation; `test_mvt_tile_counts_only_clipped_features_and_keeps_attributes` |
| V-228 | Tolerance policy and equivalence categories | **Closed 2026-12-15** | Byte/structural/coordinate/topological/measurement categories distinct (`test_equivalence_categories_are_distinct`); explicit tolerances recorded in `docs/quality/mission-018-report.md` §4; equatorial geodesic control value checked |
| V-229 | Authorization and security boundaries on analytical routes | **Closed 2026-12-15** | `test_authorization_on_analytical_routes_is_enforced`; anonymous/viewer refusals and internal-only 404s on vector routes and tiles; no storage key or path leakage; licence/publication gates unchanged |
| V-230 | Performance baseline and regression thresholds | **Closed 2026-12-15** | `docs/quality/mission-018-bench.json` / `.md`: 1k/10k/100k/200k synthetic features, 0 ceiling failures; raster 512² windows; Mission 016 reference included; geodesic buffer skipped above 10k; 500 000 not re-run (V-234) |
| V-231 | Docker clean build, fresh database, demo and backup regression | **Closed 2026-12-15** | `docker compose build --no-cache backend worker` exit 0; backend/worker healthy; health and ready true; fresh DB migrations 0001–0018 and seed pass; backup/restore equal (737 389-byte dump, 13 objects, 12 layers, 13 assets, 20 211 features; manifest sha `e192c441…`); disposable DBs dropped |
| V-232 | Full regression after Mission 018 | **Closed 2026-12-15** | Backend unit 278 passed, 12 skipped, 211 deselected; integration 211 passed (46 s); frontend 29 passed, typecheck and build pass; new tests: 16 unit + 22 integration; no existing test weakened |
| V-233 | Documentation and fixture manifest | **Closed 2026-12-15** | `docs/quality/mission-018-report.md`, `mission-018-fixtures.json` (8 fixtures, tracked files unchanged), bench evidence; `docs/vector-processing.md`, `README.md`, `docs/capability-matrix.md`, this register. No new ADR needed |
| V-234 | Remaining correctness and environment limitations | **Open** | Mission 019: local `cargo 1.100.1` / `rustc 1.100.1` now present; 11 Rust tests and clippy pass (clippy installed); `terramap_spatial` still not installed in the runtime Docker image (NumPy is the supported default); 500 000-feature result recorded in Mission 019 report; geodesic buffer polygonal; ModelTransformation unsupported; four raster operations only; local rasterio absent (V-250) |
| V-235 | GitHub Actions and publication after Mission 018 | **Closed 2026-12-15** | Three logical commits pushed to `main` (implementation `b36e887`). CI run 49531107882 on `b36e887` concluded `success`: migrations, backend, frontend, rust, writer-interop all passed; https://github.com/razibulbari/TERRAMAP/actions/runs/49531107882. Remote hash verified against local. `docs/quality/mission-018-report.md` §9 |

## Q. Dataset readiness and geographic data qualification (Mission 019)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-236 | Repository and baseline audit before Mission 019 | **Closed 2026-12-15** | Branch `main` at `973a8a7`; working tree clean at start; migration head `0018`; 34 sources researched from public metadata; no file downloaded. Runtime: Docker 29.10.1, PostgreSQL 16.4, PostGIS 3.4.3/GEOS 3.9.0, Python 3.12.16 in container, local Python 3.14.5, NumPy 2.5.5, pyproj 3.7.2, Shapely 2.1.2. `docs/quality/mission-019-report.md` |
| V-237 | Bangladesh source inventory (34 sources, six themes) | **Closed 2026-12-15** | `docs/quality/mission-019-source-inventory.md` and `mission-019-sources.json`: administrative, terrain, hydrology, land cover, satellite imagery and population/census sources with coverage, resolution, temporal, format, declared/actual CRS, licence, attribution, redistribution, access, lineage, status, evidence URLs and outstanding questions. Access date 2026-12-15. Existing candidates ADM-01, HYD-06, ENV-02, HUM-03 reassessed |
| V-238 | Repeatable qualification process and default-deny gates | **Closed 2026-12-15** | `backend/app/modules/qualification/service.py`; status model, technical/licence separation, use-specific approval gates, quarantine/rejection resolution, duplicate-ingestion classification; 22 unit tests in `test_source_qualification.py` pass; manifest evaluation reports no source allowed to ingest, publish or redistribute |
| V-239 | Licence evidence register and source lineage | **Closed 2026-12-15** | `docs/quality/mission-019-licence-register.md` and qualification matrix: exact terms URLs, attribution, redistribution, access and lineage families; no licence approved, no permission granted; all seeded real licences remain deny-all. V-01, V-03, V-04, V-05, V-06, V-07 remain open |
| V-240 | Khulna administrative boundary qualification assessment | **Closed 2026-12-15** | `docs/quality/mission-019-boundary-report.md`: eight candidate families assessed; HDX COD-AB v03 is preferred conditionally because BBS lineage/P-codes are documented, but ADM-01 quarantine, `isopen=false`, unverified CRS/geometry, 2010 vintage and city-corporation/city-thana mismatch block it. No authoritative boundary confirmed; no candidate suitable for public visualization or redistribution |
| V-241 | CRS and datum qualification matrix | **Closed 2026-12-15** | `docs/quality/mission-019-crs-matrix.md`: declared/actual CRS per family, axis/units, horizontal/vertical datums, UTM 45N/46N limits, BUTM 2010 refusal, recommended strategies; no CRS relabelling or vertical conversion; V-02 remains open |
| V-242 | Khulna boundary file-level checks (count, validity, overlaps, containment, identifiers, CRS) | **Closed 2026-12-15 (file checks; boundary still unqualified)** | `docs/quality/mission-020-boundary-qualification.md` and `mission-020-file-inspection.json`: HDX COD-AB v03 (64 ADM2/507 ADM3, valid, 0 overlaps, exact containment, Khulna 3,633.627 km2), geoBoundaries v6 (64/544, valid, 0 overlaps, Khulna 3,625.144 km2, 14 children match 9+5 model) and World Bank Admin 2 (64 BGD ADM2, 2 overlaps, BOM attributes, Khulna 2,034.619 km2) checked for counts, validity, overlaps, containment, identifiers and CRS. No boundary qualified: HDX has 9+1 model and V-03/V-04/R1 blockers; geoBoundaries has R1/ISO/P-code/national-outline issues; World Bank is incompatible |
| V-243 | Controlled real-data ingestion gate and blockers | **Closed 2026-12-15 (no ingestion)** | No source passed technical and licensing gates (34 assessed: 18 LICENCE_REVIEWED, 1 METADATA_REVIEWED, 12 QUARANTINED, 3 REJECTED; 0 approved). Existing `INGEST_SYNTHETIC_ONLY` guard retained; qualification module and duplicate-ingestion classification tested; no real data ingested, no immutable source changed |
| V-244 | Temporal dataset metadata assessment | **Closed 2026-12-15** | `mission-019-data-readiness.md` §4: observation/boundary, publication/release and ingestion dates are represented; version date, processing date and validity/effective dates are missing first-class fields. No schema change in Mission 019 (no approved source); head stays `0018`; future reversible migration fields identified |
| V-245 | Terrain and hydrology readiness matrix | **Closed 2026-12-15** | `mission-019-data-readiness.md` §1-2: DEM resolution/datum/accuracy/edge limits; model-derived vs observed hydrology; upstream Brahmaputra-Ganges-Tista and coastal/tidal extent; no qualified real terrain/hydrology input; no observed discharge claim |
| V-246 | Dataset-level validation rules and duplicate-ingestion tests | **Closed 2026-12-15** | Qualification rules cover identity, metadata, temporal separation, file/CRS verification, licence evidence, five permissions, approval gates, restrictive statuses, duplicate content and version conflicts; 22 unit tests pass. Existing vector/raster rules unchanged. Administrative hierarchy/duplicate-ID/required-attribute rules recorded as future work until a qualified schema exists |
| V-247 | Scientific independence and accuracy claims | **Closed 2026-12-15** | `mission-019-data-readiness.md` §6 distinguishes provider metadata agreement, technical validity, geometric plausibility and independent positional accuracy; no Khulna accuracy claim; Shapely/PostGIS are not claimed independent; no second copy of provider data used as accuracy evidence |
| V-248 | Carry-forward: local Rust toolchain and tests | **Closed 2026-12-15** | Local `cargo 1.100.1` and `rustc 1.100.1` found (Mission 018 reported absent); `cargo test --release` 11 passed; clippy component installed and `cargo clippy --release -- -D warnings` passed. Discrepancy recorded |
| V-249 | Carry-forward: Docker runtime accelerator path | **Closed 2026-12-15 (documented limitation)** | Runtime container check: `terramap_spatial` absent (`find_spec` returns None), NumPy 2.5.5 present; NumPy remains the supported default; no change to optional accelerator policy |
| V-250 | Carry-forward: raster interoperability environment | **Closed 2026-12-15** | Local host `.venv` lacks rasterio (`ModuleNotFoundError`); existing skips recorded. CI `writer-interop` job remains the GDAL/Rasterio environment (Rasterio installed only in that job) and passes in CI |
| V-251 | Carry-forward: 500 000-feature performance profile | **Closed 2026-12-15** | Re-run on disposable seeded PostgreSQL 16.4/PostGIS 3.4.3, host Python 3.14.5, 8 CPUs: staging 242 294.59 ms, peak Python 753 473 044 bytes, bbox p95 101.34 ms, attribute p95 55.19 ms, join p95 81.50 ms, tile p95 1 033.98 ms, area 775.31 ms, distance 1 794.55 ms, count 300.01 ms; 0 ceiling failures; buffer_geodesic skipped above 10 000. `docs/quality/mission-019-bench-500k.json` / `.md`; staging time/memory and tile latency remain limits (V-203/V-234) |
| V-252 | Regression after Mission 019 | **Closed 2026-12-15** | Backend unit: **300 passed, 12 skipped, 211 deselected**; integration: **211 passed** in 54.76 s on a fresh seeded disposable PostgreSQL 16.4/PostGIS 3.4.3 database; frontend: **29 passed**, typecheck and production build exit 0; new qualification tests 22 passed; no existing test weakened |
| V-253 | Docker clean build, fresh migrations and backup/restore regression | **Closed 2026-12-15** | `docker compose build --no-cache backend worker` exit 0 (images rebuilt); backend/worker recreated healthy; health 200 and ready all true; fresh DB migrations 0001-0018 and seed applied; backup/restore fingerprints equal (dump 737 389 bytes, sha `956912a5…`, 12 layers, 13 objects, 20 211 features, manifest sha `e192c441…`); disposable DBs dropped; runtime lacks `terramap_spatial` |
| V-254 | Mission 019 documentation and ADR | **Closed 2026-12-15** | Seven required quality documents, source/qualification JSON manifests, ADR-019, updated capability matrix, README, docs indexes and this register; no empty placeholder document |
| V-255 | GitHub Actions and publication after Mission 019 | **Closed 2026-12-15** | Commits `6799bd6` (implementation) and `e2fab05` (documentation/evidence) pushed to `main`; CI run 49617038715 on `e2fab05` concluded `success` with `rust`, `backend`, `writer-interop`, `frontend`, `migrations` all passed; https://github.com/razibulbari/TERRAMAP/actions/runs/49617038715. Remote `refs/heads/main` equals local HEAD `e2fab05f6afed0e365535ccbb6b5552e2dc518f8`; docs-only follow-up records the result |

## R. Real candidate file verification and boundary qualification (Mission 020)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-256 | Repository, environment and starting-state audit | **Closed 2026-12-15** | Branch `main` at `8aab96e11e454179b5eae6610b3468ad103a318e`, clean tree, migration head `0018`, baseline focused tests 36 passed. Host Python 3.14.5, pyproj 3.7.2/PROJ 9.5.1, Shapely 2.1.2/GEOS 3.13.1, NumPy 2.5.5; Docker 29.10.1. `docs/quality/mission-020-report.md` §2 |
| V-257 | Candidate file acquisition and reproducible file audit | **Closed 2026-12-15** | Original downloads inspected in temporary folder: HDX GeoJSON/SHP ZIPs, geoBoundaries ADM2/ADM3, World Bank Admin 2 global file, 3 Copernicus DEM tiles, 1 WorldCover tile. `backend/scripts/mission020_file_audit.py`; `mission-020-file-inspection.json` (69,488 bytes, generated 2026-12-15T19:56:35+00:00). No prohibited download, no institution contact |
| V-258 | Khulna boundary file-level qualification (V-242) | **Closed 2026-12-15 (no boundary qualified)** | `docs/quality/mission-020-boundary-qualification.md` and `mission-020-file-inspection.json`: all counts, validity, overlaps, containment, identifiers, CRS and pairwise metrics recorded. HDX and geoBoundaries pass technical checks; World Bank fails geography/attributes. No authoritative boundary confirmed; V-03/V-04/R1/9+1 vs 9+5 model/vintage blockers remain |
| V-259 | WorldCover (ENV-02) file verification and qualification | **Closed 2026-12-15 (narrow geographic pass; no approval)** | `mission-020-dataset-verification.md` §2: 36,000 x 36,000 uint8 COG, EPSG:4326, nodata 0, 0 blocking/warnings, 98,438,180 bbox pixels all valid classes; CC BY 4.0 and attribution confirmed; global accuracy 76.7% +/- 0.5%, no Khulna-local accuracy; qualified for broad internal context only; all permissions false |
| V-260 | Copernicus DEM (TER-01) file verification and qualification | **Closed 2026-12-15 (horizontal only; no approval)** | `mission-020-dataset-verification.md` §3: 3 tiles N21/N22/N23 E089, 3,600 x 3,600 float32, EPSG:4326 horizontal, no vertical GeoKey (4096 absent), 0 blocking, warning `RASTER_NODATA_DECLARED`, bbox covered; PROJ lacks EGM2008/EGM96 grids; vertical use blocked by V-02; all permissions false |
| V-261 | World Bank Admin 2 boundary file inspection | **Closed 2026-12-15 (quarantined)** | `mission-020-boundary-qualification.md` §4: 41,020 global features, 64 BGD ADM2; BOM in all raw property names/values; 2 small overlaps; no ADM3; Khulna 2,034.619 km2 vs HDX 3,633.627 km2; live page observed Version 2 (Latest), metadata date 2026-12-10 vs Mission 019 v3 note |
| V-262 | File-level qualification engine, CRS and vertical GeoKey changes | **Closed 2026-12-15** | `qualification/inspection.py`, stricter `qualification/service.py` technical/geographic evidence and independent `stages`; explicit CRS84 aliases in `crs/service.py`; correct vertical GeoKeys and `vertical_crs_srid` in `ingestion/raster.py`; `RASTER_VERTICAL_REFERENCE` in `RULE_CODES` and 0014 vocabulary; no new migration, head `0018`; focused tests 62 passed including rule-code registry test |
| V-263 | Licence and permission decision for inspected candidates | **Closed 2026-12-15 (no approval)** | All five permissions false for all 34 sources; no curator review, permission row or real-licence audit row; CC BY 4.0 licence-wide approval issue recorded; V-01/V-07 open; no institution contacted |
| V-264 | Real-data ingestion and schema outcome | **Closed 2026-12-15 (no ingestion)** | No real dataset ingested; `INGEST_SYNTHETIC_ONLY` retained; no HTTP ingestion endpoint; seed already has `env-02-esa-worldcover` `2021-v200`; multi-tile provenance unresolved; head stays `0018`; no immutable source changed |
| V-265 | CRS/vertical update and Mission 018/019 carry-forward audit | **Closed 2026-12-15** | `mission-019-crs-matrix.md` §5 and `mission-019-data-readiness.md` §8: actual CRS per file; no vertical GeoKey; PROJ grid probe; independent geometry limits; ModelTransformation unchanged; rasterio absent; geodesic buffer limit retained; Rust absent in Docker; Mission 019 500,000-feature baseline retained without rerun |
| V-266 | Regression tests after Mission 020 | **Closed 2026-12-15** | Backend unit: **318 passed, 12 skipped, 211 deselected** (7.76 s); integration: **211 passed** (31.04 s) on fresh seeded disposable PostgreSQL 16.10/PostGIS 3.7.0/GEOS 3.15.1 database; migrations 0001-0018 and seed exit 0; frontend: **29 passed**, typecheck and build exit 0; compileall exit 0; migration SQL 989 lines; no existing test weakened |
| V-267 | Docker build, health, readiness, proxy and migration check | **Closed 2026-12-15** | Docker 29.10.1; `docker compose build backend worker` exit 0; stack up with db/backend/frontend healthy and worker up; `/api/v1/health` 200, `/api/v1/ready` 200 all true, frontend root 200, proxy health/ready 200; container `alembic current` = `0018 (head)`; 0 allowed real-licence permissions. Backup/restore not run: no real ingestion, storage mutation or schema change; prior baseline retained |
| V-268 | Mission 020 documentation and ADR | **Closed 2026-12-15** | Required boundary qualification, dataset verification and 18-section report; updated source inventory, CRS matrix, licence register, qualification matrix, data readiness, verification register, capability matrix, README and docs indexes; ADR-020; generated JSON manifests; no placeholder document |
| V-269 | GitHub Actions and publication after Mission 020 | **Closed 2026-12-15** | Commits `7da7c46f4de04244e5bbbe93b237c7a2671afe00` (implementation/evidence) and `3aeb2bec9023f5cd853dc93391e71fa43327653d` (documentation) pushed to `main`; CI run 49852476872 on `3aeb2be` concluded `success` with `backend`, `migrations`, `rust`, `writer-interop` and `frontend` all passed; https://github.com/razibulbari/TERRAMAP/actions/runs/49852476872. Remote ref `refs/heads/main` verified after the docs-only follow-up commit records this result; `docs/quality/mission-020-report.md` §18 |

## J. Raster pixel access (Mission 011)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-86 | Integer and floating-point sample decoding | **Closed 2026-12-13** | uint8, uint16, uint32, int8, int16, int32, float32, float64. Values agree exactly with GDAL 3.12.2 over 16 fixtures. `test_raster_pixels.py`; `docs/quality/mission-011-pixels.json` |
| V-87 | Signed and unsigned samples | **Closed 2026-12-13** | Negative int16 values preserved (`gdal_int16_strips.tif`) |
| V-88 | Multiple bands | **Closed 2026-12-13** | Chunky and separate planes, 3 bands, per-band windows equal to GDAL |
| V-89 | Strips and tiles | **Closed 2026-12-13** | Strip windows read one strip; tile windows read one tile; no full read. `test_tiled_window_reads_only_needed_tiles` |
| V-90 | Compression codecs | **Closed 2026-12-13** | None, LZW, DEFLATE (tags 8 and 32946), PackBits. Any other code raises `RASTER_COMPRESSION_UNSUPPORTED` |
| V-91 | Predictor handling | **Closed 2026-12-13** | Predictor 2 on 8- and 16-bit samples verified against GDAL writes; predictor 3 raises `RASTER_PREDICTOR_UNSUPPORTED` |
| V-92 | NoData interpretation | **Closed 2026-12-13** | `GDAL_NODATA` read as a value, including `nan`; no rescale; empty tag means none |
| V-93 | Internal overviews | **Closed 2026-12-13** | IFD chain and SubIFDs, read by level, largest first; a COG overview costs less than the full image |
| V-94 | Windowed read avoids the whole file | **Closed 2026-12-13** | Window of a 16.8 MB raster reads 1.0 MB (6.25 %); COG window reads 18 %; `bytes_read` is recorded per window |
| V-95 | Bytes read and memory recorded | **Closed 2026-12-13** | `PixelBlock.bytes_read` and `blocks_read`; peak traced memory in `docs/quality/mission-011-cog.json` |
| V-96 | Local filesystem access | **Closed 2026-12-13** | `FileSource` with seek and read; used by every test |
| V-97 | HTTP byte-range access | **Closed 2026-12-13** | Loopback server with 206 support: values equal local, 15 requests for a 256 × 256 window. A server that answers 200 is refused. No public host contacted |
| V-98 | Statistics operations | **Closed 2026-12-13** | Min, max, mean, population standard deviation, counts, nodata-aware, two-pass variance. `test_raster_operations.py` |
| V-99 | Masking evaluation | **Closed 2026-12-13** | Inclusive range, invertible, nodata never selected; selected and excluded counts reported |
| V-100 | COG access evaluation | **Closed 2026-12-13** | Full read, windowed local read, HTTP range read, overview selection and tile access measured. rio-cogeo says `is_cog: true` with no errors |
| V-101 | Dependency decision revisited | **Closed 2026-12-13** | ADR-012: own decoder plus numpy, no GDAL; adoption triggers named. numpy promoted to a direct dependency, adding no install bytes |
| V-102 | Independent pixel-value comparison | **Closed 2026-12-13** | 16 of 16 files agree exactly over 4 windows each, plus statistics; `docs/quality/mission-011-pixels.json` |
| V-103 | Invalid and truncated files | **Closed 2026-12-13** | Truncated file refused, bad tile offset refused, unknown compression refused, BigTIFF refused, sparse block refused unless opted in |
| V-104 | Large dimensions | **Closed 2026-12-13** | 4 096 × 4 096 uncompressed, windowed read at 836 KiB peak. BigTIFF of that size still refused |
| V-105 | Window boundaries | **Closed 2026-12-13** | Edge windows are clipped and say so; empty, negative and outside windows are refused with distinct situation codes |
| V-106 | Memory usage of windowed operations | **Closed 2026-12-13** | Window memory follows the window, not the file: 836 KiB for a window of a 16.8 MB raster against 17 158 KiB for the whole read |
| V-107 | OGC GeoPackage fixture distribution | **Closed 2026-12-13** | No licence file and no stated terms, so the bytes are not committed. Manifest records `distributed: false`; tests skip when absent; a labelled synthetic multi-layer fixture replaces it |
| V-108 | Mask bands applied to statistics | **Open** | Not implemented. Mask count is reported; a masked COG gives different numbers than GDAL's masked read |
| V-109 | BigTIFF pixel access | **Open** | Refused. This is the main gap for large real rasters |
| V-110 | JPEG, WebP, LERC, ZSTD decoding | **Open** | Named and refused; no decoder |
| V-111 | HTTP retry, cache and parallel ranges | **Open** | One request per read, no retry, no cache, sequential |

## I. Interoperability (Mission 010)

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-71 | External GeoTIFF compatibility | **Closed 2026-12-12** | 12 TIFFs written by GDAL read and compared field by field with GDAL 3.12.2 through rasterio 1.5.2. All fields agree over 10 compared files; `docs/quality/mission-010-gdal-crosscheck.json` and `docs/interoperability.md` §2 |
| V-72 | Byte order, data types, compression, multi-band | **Closed 2026-12-12** | Big-endian and little-endian, uint8/uint16/int16/int32/float32/float64, none/LZW/DEFLATE/PackBits, 1 to 3 bands. `test_external_geotiff.py`, `test_geotiff_independent.py`; each case compared with tifffile's own reading |
| V-73 | Missing and malformed metadata | **Closed 2026-12-12** | Empty `GDAL_NODATA`, unknown compression code 65535, missing GeoKeys, unusable tile offset, no georeference: each is reported, none is guessed. `empty_nodata.tif`, `unknown_compression.tif`, `tiled_bad_offset.tif` |
| V-74 | BigTIFF identification and rejection | **Closed 2026-12-12** | Both byte orders of BigTIFF, from GDAL and from tifffile, raise `VALIDATION_FAILED` with "BigTIFF" and the magic number in the detail |
| V-75 | COG structural indicators | **Closed 2026-12-12** | Four indicators now: tiled, allowed compression, reduced-resolution overviews (IFD chain or SubIFD), metadata before pixel data. `test_subifd_pyramid_overviews_are_counted`, `test_gdal_cog_layout_is_recognised` |
| V-76 | Formal COG validation | **Closed 2026-12-12** | rio-cogeo 7.0.4 in a throwaway environment: agrees on the two true COGs and the pyramid, disagrees on a tiny file without overviews and a 2 048-pixel single tile. Both disagreements recorded in `docs/interoperability.md` §3.3 |
| V-77 | Byte-range and windowed raster reading | **Open** | Not implemented. The reader takes a whole byte string; no range route exists. Measured cost: 20.9 MB file → 20 MiB peak memory |
| V-78 | Independent vector files | **Closed 2026-12-12** | OGC GeoPackage 1.2 sample with 16 feature layers, all geometry types, 2D and 3D. Multi-layer files must name a layer; `srs_id` 0 and -1 are undefined and blocking. `test_vector_interop.py` |
| V-79 | Mixed geometry, Multi\*, GeometryCollection | **Closed 2026-12-12** | Read, counted by type, and refused when a polygon family is required. `test_mixed_geometry_geojson`, `test_geometry_collection_layer_is_read` |
| V-80 | Z and M dimensions | **Closed 2026-12-12** | Z is blocking unless `allow_z_drop` is set, and the drop is counted in the normalisation stage; M is detected from the WKB type code and reported as a loss. Vertical handling itself stays V-02 |
| V-81 | Large feature collections | **Closed 2026-12-12** | 1 500 features through validation and 5 000 through the whole pipeline in 1 675 ms. `test_large_synthetic_collection`, `docs/quality/mission-009-performance.json` |
| V-82 | GeoParquet evaluation | **Closed 2026-12-12** | Built and read with pyarrow 26.0.1: 1 500 polygons in 13.6 KB, full read and WKB decode in 408 ms, 89 MiB installed. Not in the initial format set. `docs/quality/mission-010-geoparquet.json` |
| V-83 | GDAL and Rasterio architecture decision | **Closed 2026-12-12** | ADR-011: not adopted now, with four named triggers; measured cost rasterio 94.8 MiB installed and 988 ms cold import |
| V-84 | Memory and performance benchmarks | **Closed 2026-12-12** | `docs/quality/mission-010-dependencies.json` and the crosscheck file: per-file time and peak memory for both readers, dependency weight and import cost |
| V-85 | External fixture provenance and terms | **Closed 2026-12-12** | `backend/tests/fixtures/external/manifest.json` records URL, SHA-256, size, purpose and terms per file. The OGC sample has no explicit licence file; that gap is recorded rather than assumed |

## Closed by Mission 004

V-15, V-17, V-18, V-20, V-22. Five tasks, each with a named test or a recorded
drill.

## Closed by Mission 005

V-23 to V-27, V-29, V-30, V-33. Eight tasks, each with a named test, a live
check, or a screenshot.

## Closed by Mission 006

V-28, V-31, V-34 to V-40. V-01 is now partial: the workflow is proven, the real
licences are still unreviewed. V-32 stays partial because no screen-reader
session was run.

## Closed by Mission 007

V-41 to V-49. The map workspace is functional and honest: it draws only a
published, permitted, EPSG:4326 layer, and it draws no basemap. V-11 (PMTiles
eligibility on a real layer) and V-13 (STAC raster extension) stay open.

## Closed by Mission 013

V-127 to V-135, V-137 to V-144. The processing pipeline is one
integrated path: an eligible synthetic raster goes from a queued job through
bounded, block-aligned windows to a derived product with full provenance, and
the source object is byte-for-byte unchanged. Cancellation, retry, duplicate
execution, stale locks and authorisation are exercised against a live database.
Whole-operation benchmarking shows Rust 1.51× faster than NumPy on a 48 MB
statistics job while staying opt-in. Three defects were found and fixed: writer
strip consistency, retrying deterministic faults, and a stale-session duplicate
transition. V-136 (load at the concurrency limit), V-145 (GDAL cross-check when rasterio is
present), V-146 (adoption) and V-147 (CI) stay open.

## Closed by Mission 012

V-112 to V-123. The Rust kernel is correct, removes the float64 copy, and is
1.3–1.7× faster above 65 536 elements, while being slower on small arrays. It stays
opt-in: a single window is dominated by decoding, and the toolchain cost applies
to every build. Two defects were found and fixed in the process — the mask
complement selecting NoData, and infinity becoming NaN in the compensated sum.
V-124 to V-126 stay open: CI, the request path, and one-pass multi-band for every
type.

## Closed by Mission 011

V-86 to V-107. The platform now reads pixels, not just headers, and the values
agree with GDAL on every file it can decode. Windows read only the blocks they
overlap, over a local file or over HTTP with byte ranges, and the cost is
recorded. Four issues were found by the new work and fixed: PlanarConfiguration
2, sparse blocks, extended (PostGIS) WKB dimension flags, and a synthetic GeoPackage
that wrote extended WKB where the standard requires ISO. V-108 to V-111 stay
open: mask application, BigTIFF, JPEG-family compression, and HTTP robustness.

## Closed by Mission 010

V-71 to V-76 and V-78 to V-85. The readers now agree with GDAL on every compared
metadata field, and four real gaps were found and fixed by files the project did
not write: SubIFD overviews, mask IFDs, empty NODATA and RATIONAL tags. Two COG
disagreements with rio-cogeo are recorded, not hidden. V-77 (range and windowed
reading) stays open and is the trigger for adopting rasterio.

## Closed by Mission 009

V-57 to V-69. The ingestion machinery exists and is tested with synthetic
fixtures only: 65 new backend tests, 203 in total. V-70 stays open because a
real dataset still needs the licence decision, the R1 ruling and V-52 to V-56.
V-02 (grid inventory beyond the tested horizontal case), V-10 (the 200 000
feature threshold), V-11 (PMTiles eligibility) and V-21 (SSRF, still not
applicable: no URL is fetched) are unchanged.

## Mission 021

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-252 | Multi-asset expected manifest and completeness rules | **Closed 2026-12-17** | Migration `0019`; `catalog/completeness.py`; unit tests; integration tests in `test_multi_asset_version.py`; `mission-021-multi-asset-architecture.md`. No manifest keeps `not_defined` |
| V-253 | WorldCover seed/version metadata reconciliation | **Closed 2026-12-17** | Seed facts corrected with idempotent `seed.worldcover_metadata_reconciled` audit; `test_worldcover_seed_reconciliation_is_idempotent_and_audited`; `mission-021-worldcover-adoption-plan.md`; real adoption blocked |
| V-254 | World Bank version 2/3 discrepancy | **Evaluated 2026-12-17; provider confirmation open** | Live portal on 2026-12-16 shows v2 latest and retains v3 files; inspected file is v2; ADM-05 quarantined; `mission-021-worldbank-version-reconciliation.md` |
| V-255 | Curator approval evidence and decision state | **Closed 2026-12-17** | Optional evidence references and `decision_state` in APIs/schema/frontend/audit; no real approval; `mission-021-approval-workflow.md` |
| V-256 | Version-level permission visibility and layer asset binding | **Closed 2026-12-17** | Per-version effective action checks on catalogue reads and map layers; mismatch/forbidden 404; integration test; `mission-021-permission-enforcement.md` |
| V-257 | Public tile cache revalidation after permission change | **Closed 2026-12-17** | Public tiles return `public, max-age=0, must-revalidate`; updated tile test checks no `immutable` and ETag 304 |
| V-258 | Synthetic-only curator HTTP ingestion | **Closed 2026-12-17 (synthetic only)** | `POST /curation/ingestions`, `SYNTH-` prefix, streaming size limit, cleanup, pipeline reuse, rollback/audit, tests; no URL fetch; `mission-021-ingestion-readiness.md` |
| V-259 | Real multi-asset adoption, real licence approval and boundary resolution | **Open / blocked** | Human governance required; `INGEST_SYNTHETIC_ONLY` stays active; V-02, V-03/V-04 and 9+1 vs 9+5 conflict remain open |
| V-260 | Mission 021 Docker stack and backup/restore promotion check | **Closed 2026-12-18 for stack/runtime check** | Docker Desktop started; backend/worker/migrate images built and recreated; migrations head `0019`; db/backend/worker/frontend healthy; `/api/v1/health`, `/ready`, `/version` and proxy health 200 after frontend restart; synthetic ingestion, `INGEST_SYNTHETIC_ONLY` refusal, reprojection job and derived product verified in disposable DB (`docs/quality/mission-022-docker.json`). No backup/restore because no schema/storage structure changed. Frontend image rebuild stopped at `npm ci`; existing healthy image used |

## Mission 022

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-261 | Multi-tile raster manifest fields and consistency checks | **Closed 2026-12-18** | `catalog/completeness.py`, `version_schemas.py`, `VERSION_RASTER_CONSISTENT`; `test_asset_manifest.py` and `test_multi_asset_version.py`; `mission-022-multitile-raster-architecture.md` |
| V-262 | Synthetic multi-tile fixtures and completeness conflict cases | **Closed 2026-12-18** | Deterministic unit/integration fixtures and `mission022_validation.py` recorded hashes; adjacent, overlap, gap, misaligned, different NoData/dtype/bands/CRS cases; no real data |
| V-263 | Windowed mosaic operation and virtual mosaic abstraction | **Closed 2026-12-18** | `processing/mosaic.py`; policies `first/priority/last/min/max/mean`; mean refused for integers/categorical; integration job and lineage; 0 mismatches vs rasterio-based reference; `mission-022-mosaicking-evaluation.md` |
| V-264 | Horizontal reprojection/resampling with numerical validation | **Closed 2026-12-18 (horizontal only)** | `processing/resample.py`; nearest exact vs GDAL, bilinear analytic diff 1.5e-5 / GDAL max 0.36; vertical/compound CRS refused; categorical interpolation refused; `mission-022-reprojection-resampling.md`; V-02 remains open |
| V-265 | Raster NoData and edge handling | **Closed 2026-12-18** | Mosaic gap NoData not zero; different per-tile NoData mapped; reproject NoData/out-of-bounds mask equals GDAL; nearest out-of-bounds indexing bug fixed; unit/integration/independent checks in `mission-022-report.md` §7 |
| V-266 | COG writer, overviews and independent validation | **Closed 2026-12-18** | `processing/cog.py`; `rio-cogeo` strict valid (0 errors/warnings) categorical and continuous; rasterio pixel round-trip and tifffile read; overview layout fixed to smallest-first tile data; `mission-022-cog-overview-evaluation.md` |
| V-267 | Raster metadata, exact windowed statistics and categorical histograms | **Closed 2026-12-18** | `ingestion/raster_ops.py` `windowed_statistics`, `categorical_histogram`, `sampled_statistics` (estimated flag); stats match rasterio/numpy reference; histogram refuses > max bins; `test_raster_statistics.py` |
| V-268 | Large-raster benchmarks and memory ceilings | **Closed 2026-12-18 (documented ceilings)** | Synthetic 1–64 MB cases, 1–3 bands, uint8/uint16/float32; exact stats peak 6.3–10.5 MB, 8192x8192 uint8 2.95 s; mosaic full window 115 MB vs 512-window 5.25 MB; COG 2048² 357 ms; `mission-022-bench.json`, report §10 |
| V-269 | Raster delivery and MapLibre raster layer | **Evaluated and deferred 2026-12-18** | `mission-022-raster-delivery.md`; no raster endpoint/layer added; `RASTER_SERVING_NOT_IMPLEMENTED` preserved; default-deny unchanged |
| V-270 | Independent scientific and interoperability validation | **Closed 2026-12-18** | `backend/scripts/mission022_validation.py` with rasterio 1.5.2 / GDAL 3.12.2 / rio-cogeo 7.1.0 / tifffile 2026.12.12; all checks passed; `mission-022-validation.json`; tools test-only |
| V-271 | Mission 022 Docker runtime verification | **Closed 2026-12-18 (frontend image rebuild note)** | `backend/scripts/mission022_docker_smoke.py` in backend container against disposable DB; ingestion draft, synthetic guard, summary/reproject jobs, derived product, non-synthetic bronze assets 0; `mission-022-docker.json`; frontend host build passed |
| V-272 | Real-data raster readiness | **Architecture ready; real ingestion blocked** | Synthetic-only guard active; no WorldCover/Copernicus/real bronze asset/permission; V-01/V-02 and human approval remain open |

## Mission 023

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-273 | Raster delivery architecture evaluation and ADR | **Closed 2026-12-18** | `docs/adr/ADR-023-raster-delivery.md`; evaluated XYZ/TMS/WMTS/pre-generated/COG/hybrid; on-demand XYZ chosen; rejections, limitations and revisit triggers recorded |
| V-274 | Secure raster tile endpoint, layer resolution and render configuration | **Closed 2026-12-18 (synthetic)** | `rendering/` module; `GET /layers/{slug}/tiles/{z}/{x}/{y}.png`, `PUT /layers/{slug}/render`; versioned `Style` row, no migration (`0019`); 35 targeted backend tests pass; `mission-023-docker-smoke.json` |
| V-275 | CRS, NoData, categorical, RGB and bilinear independent validation | **Closed 2026-12-18 (horizontal only)** | `mission023_validation.py`, `mission-023-validation.json` passed with rasterio 1.5.2/GDAL 3.12.2/analytic references; 0 mismatches categorical 4326/32634 and RGB, ramp analytic ≤1.08e-5; vertical/compound refused (V-02) |
| V-276 | Authorization, cache identity and invalidation | **Closed 2026-12-18 (synthetic)** | Per-request checks before cache; private `no-store`/`Vary: Cookie`/no ETag; public path gated by DB constraint; render update stale URL 409; revoke/unpublish 404 after warm hit; viewer 200, analyst/viewer PUT 403; `mission-023-docker-smoke.json` |
| V-277 | Mission 022 bilinear discrepancy investigation | **Closed 2026-12-18** | `mission023_bilinear_investigation.py`, `mission-023-bilinear-investigation.json`: GDAL downsample kernel widening; fixed 2×2 kernel matches GDAL with XSCALE=YSCALE=1/tolerance=0 at 0.0; TERRAMAP vs analytic plane ≤1.53e-5; no product code change or tolerance loosening |
| V-278 | Raster delivery performance, memory ceiling and concurrency benchmarks | **Closed 2026-12-18 (host synthetic ceilings)** | `mission023_benchmark.py`, `mission-023-bench.json`: 5 cases cold 17–49 ms, warm ~0.2 ms, 9/9 tiles with 4 workers, overview low-budget success, over-budget refusal 422 no key leak; host measurements only |
| V-279 | Automated backend and frontend tests | **Closed 2026-12-18** | Backend targeted 35 passed (portable PostgreSQL 16.10/PostGIS); frontend typecheck exit 0 and 39 tests passed; CI result recorded in `mission-023-ci.json` and final response |
| V-280 | Fresh frontend Docker build diagnosis and fix | **Closed 2026-12-18** | Missing `frontend/.dockerignore` caused host `node_modules`/`dist` context and stalled `npm ci`; `.dockerignore` + skip Playwright download + npm cache mount; fresh image `294ea4f5...`; `mission-023-docker-build.json` |
| V-281 | Docker Compose smoke (synthetic lifecycle, permissions, cache, guard) | **Closed 2026-12-18 (synthetic)** | `mission023_docker_smoke.py` passed in backend container on disposable DB: migrations/seed, 4 synthetic layers, manifest mismatch then match, all tiles 200 opaque, permissions, render v1→v2 stale 409, revoke/unpublish 404/restore 200, `INGEST_SYNTHETIC_ONLY`, 6 `SYNTH-M023-DEMO` assets, 0 real; `mission-023-docker-smoke.json` |
| V-282 | Browser validation against Dockerized app | **Closed 2026-12-18 (synthetic)** | `frontend/scripts/check-raster.mjs`, `mission-023-browser.json` passed: 4 layers, tile delivery through proxy for all 4, private headers, opacity/toggle/reorder/remove/restore, metadata dates/CRS/dtype/NoData/provenance/SHA-256, render update new key, read-only viewer, 0 axe violations, 0 external requests, 0 unexpected console errors; screenshots saved |
| V-283 | Mission 023 report, capability, docs and data-readiness updates | **Closed 2026-12-18** | `mission-023-report.md` (20 sections, A–Q), ADR-023, `mission-023-data-readiness.md`, README index, capability matrix, API/raster/operations docs, verification register; no history rewrite |
| V-284 | Real raster delivery and vertical/compound support | **Open / blocked** | `INGEST_SYNTHETIC_ONLY` active; no real licence/approval/permission or real asset; V-02 vertical policy open; Khulna boundary unqualified; no WorldCover/Copernicus data |

## Mission 024

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-285 | Temporal metadata model, `temporal_process` jobs, `temporal_table` products and reversible migration `0020` | **Closed 2026-12-19** | `backend/migrations/versions/0020_temporal_gis.py`; fresh DB `terramap_m024_migrate` upgrade→0019 downgrade→0020 upgrade exit 0; `test_migrations_chain.py`, `test_schema.py` head `0020` |
| V-286 | Temporal discovery, period/gap semantics, date query without latest fallback, licence gates | **Closed 2026-12-19 (synthetic)** | `/api/v1/temporal/datasets*`; `test_temporal_api.py`; demo discovery 2021/2022/2024/2025 gap 2023; smoke 2023→0, 2024→1; anonymous/viewer checks |
| V-287 | Reproducible temporal jobs, exact inputs/version/parameters/checksums, draft-only outputs and worker execution | **Closed 2026-12-19 (synthetic)** | `/api/v1/temporal/jobs*`; `temporal/{analysis,runner,service}.py`; worker startup model registry fix; smoke 4 jobs succeeded as drafts, layer count 8 unchanged, 4 draft products |
| V-288 | Continuous difference modes, percentage zero denominator, threshold rule, NoData exclusion and refusals | **Closed 2026-12-19 (synthetic independently validated)** | Validation 4 modes max diff 0.0; zero-denominator case; 13 refusal cases; GeoTIFF readback; unit/integration tests; benchmark matches |
| V-289 | Categorical/land-cover transition matrix, changed counts, areas, reconciliation and GeoTIFF output | **Closed 2026-12-19 (synthetic independently validated)** | Validation 4 periods missing 2023, truth matrices, geodesic/projected areas, 0.0 m² diff vs pyproj, rasterio readback; smoke land_cover_transition geometry/area/reconciliation |
| V-290 | Windowed temporal statistics, bounded median, OLS trend on actual dates and significance guards | **Closed 2026-12-19 (synthetic independently validated)** | Validation NumPy/Simpson p-value match, 2-observation and constant-series guards; benchmark median budget; smoke/UI stats/trend |
| V-291 | Synthetic multi-year validation and independent reference comparisons | **Closed 2026-12-19** | `mission024_validation.py`; `mission-024-validation.json` reference Python 3.14.5, rasterio 1.5.2/GDAL 3.12.2, pyproj 3.8.0, NumPy 2.5.5; **synthetic only, not real-world validation** |
| V-292 | Temporal change/statistics benchmarks, strip budgets and result-limit refusal | **Closed 2026-12-19 (host ceilings)** | `mission024_benchmark.py`; `mission-024-bench.json`: 512²–4096² continuous/categorical, median budget, 512/16-row strips, impossible width `TEMPORAL_RESULT_LIMIT`; host wall-clock/tracemalloc only |
| V-293 | Frontend temporal timeline, gap display, explicit A/B comparison, shared render-config apply, job UI, viewer read-only and axe | **Closed 2026-12-19 (browser synthetic)** | `TemporalPanel.tsx`/tests; `check-temporal.mjs` browser passed timeline/comparison/shared rendering/job/stats/viewer, 0 axe violations, 0 unexpected console errors; 4 screenshots |
| V-294 | Default-deny pilot admission, approval prerequisites, revocation, bbox subset and `INGEST_SYNTHETIC_ONLY` guard | **Closed 2026-12-19 (synthetic/live guard)** | Migration `pilot_admission`; `temporal/service.py`, `ingestion/pipeline.py`; unit/integration tests; smoke ODbL unreviewed/all permissions false, `pilot_admission_count` 0, non-synthetic blocked with `PILOT_ADMISSION_REQUIRED`+`INGEST_SYNTHETIC_ONLY` |
| V-295 | Khulna OSM non-boundary pilot qualification package | **Closed 2026-12-19 (package only)** | `mission024_khulna_pilot.py`; snapshot SHA-256 `e7ef1f18…85dd7c1`; 5 features (3 water 2 park), 4 bbox-crossing excluded, 0 invalid, candidate 3,395 bytes SHA-256 `ce41a02a…df33d04`, candidate outside repo; edit timestamps not observation dates; `mission-024-khulna-qualification.md/json` |
| V-296 | Khulna approval-pending package and blocked real ingestion status | **Closed 2026-12-19 as preparation; real ingestion blocked** | `mission-024-khulna-pilot-admission-pending.json` not submitted; no curator impersonation; ODbL unreviewed/all permissions false; `INGEST_SYNTHETIC_ONLY`; `mission-024-khulna-ingestion-report.md` |
| V-297 | Synthetic multi-year demo host and Docker with reset | **Closed 2026-12-19** | `mission024_demo.py`; `mission-024-demo.json`, `mission-024-demo-docker.json`: 2 datasets, 4 periods, 8 layers, gap 2023, licence `SYNTH-M024-DEMO`; reset `removed_objects: 8` |
| V-298 | Docker build, stack health and disposable-database smoke | **Closed 2026-12-19** | final images in `mission-024-docker-build.json`; db/backend/frontend healthy, worker running; proxy root/health/ready 200; `mission024_docker_smoke.py` passed on `terramap_m024_smoke` migration 0020 |
| V-299 | Browser validation against Dockerized temporal UI | **Closed 2026-12-19 (synthetic)** | `frontend/scripts/check-temporal.mjs`; `mission-024-browser.json` all checks pass; axe 0; screenshots map/timeline/result/viewer saved; expected boundary 404s and anonymous auth probe classified |
| V-300 | Full local regression, ADR/methodology/report (23 sections, A–T), README/capability/API/operations docs and verification records | **Closed 2026-12-19 (local); CI passed 2026-12-20** | backend unit 371 passed/13 skipped; integration 240 passed; frontend 45 passed, typecheck/build exit 0; ADR-024, methodology, Khulna reports, `mission-024-report.md`, README/capability/API/operations updates; CI run 50649458586 success (backend, migrations, rust, writer-interop, frontend) on `0d8dc7dd`; `mission-024-ci.json`; no history rewrite |
| V-301 | Real Khulna ingestion/publication, real-world temporal validation, boundary and vertical support | **Open / blocked** | No explicit curator approval; ODbL-1.0 unreviewed/all permissions false; `INGEST_SYNTHETIC_ONLY` active; single OSM snapshot not a time series; Khulna boundary 9+1 vs 9+5 unresolved; V-02/V-284 open; V-02 vertical/compound refused |

## Mission 025

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-302 | Migration `0021` adds structured licence evidence, candidate, candidate-bound admission and version admission provenance; reversible and at head | **Closed 2026-12-20** | `backend/migrations/versions/0021_pilot_workflow.py`; local DB downgrade `0021→0020` + upgrade `0020→0021` exit 0; `test_migrations_chain.py` (1..21), `test_schema.py` head `0021` |
| V-303 | Structured licence evidence API/UI records citations without changing review state or permissions | **Closed 2026-12-20 (synthetic fixture)** | `POST /curation/licences/{code}/evidence`; `GET /curation/licences` evidence list; `CurationPage` evidence display; `test_mission025_pilot.py` asserts `review_status == unreviewed`; ODbL prepared evidence not posted |
| V-304 | Candidate registration recomputes technical checks from evidence; no approval/data created | **Closed 2026-12-20 (synthetic fixture; Khulna prepared)** | `PilotCandidate`, `/temporal/pilot-candidates`; 9 checks recomputed; `mission025_khulna_verify.py` 21/21, API preflight `qualified`; no DB candidate row for Khulna |
| V-305 | Six readiness stages expose blockers without implying legal permission | **Closed 2026-12-20 (synthetic fixture)** | `GET /temporal/pilot-candidates/{id}/readiness`; stages `technical_qualification`, `licence_review`, `permission_selection`, `curator_approval`, `ingestion_readiness`, `publication_readiness`; integration assertions |
| V-306 | Candidate-bound admission request/approval/reject/revoke; approval requires approved licence and permitted actions | **Closed 2026-12-20 (synthetic fixture)** | `request-admission` binds `candidate_id`; early approval 409 `LICENCE_NOT_APPROVED`; revoked admission blocks ingestion; audit and `decided_by` preserved |
| V-307 | Admission-aware ingestion rechecks status/binding/target/licence/actions/SHA-256/size/bbox, rolls back failures and stores provenance | **Closed 2026-12-20 (synthetic fixture)** | `_pilot_checks`; tampered bytes → `PILOT_ADMISSION_MATCH`; wrong target/permission withdrawal/revoke/pending → no dataset rows; duplicate → 409; `pilot_admission_id`, `quality_summary`, asset `source_reference`, audit row verified |
| V-308 | Publication checks linked admission; curator layer creation only for published EPSG:4326 vector; MVT/features/vector query work | **Closed 2026-12-20 (synthetic fixture)** | `POST /curation/datasets/{slug}/versions/{label}/layers`; staged on-demand MVT; layer registry, feature detail, tile z12/2275/1189 and vector query assertions; draft never exposed |
| V-309 | Frontend candidate registration/evidence/readiness/admission/layer controls and tests | **Closed 2026-12-20 (mock tests only)** | `CurationPage.tsx`, `lib/api.ts`, `App.test.tsx`; frontend tests 45 passed, typecheck/build exit 0; UI not browser-verified in Mission 025 |
| V-310 | Khulna package preserved/unmodified and re-qualified; deficiencies disclosed | **Closed 2026-12-20 (package only)** | `mission025_khulna_verify.py` 21/21; raw XML 7,830,995 bytes SHA `e7ef1f18…85dd7c1`; candidate 3,395 bytes SHA `ce41a02a…df33d04`; K25-D1/D2/D3 documented; real ingestion pending/denied |
| V-311 | ODbL 1.0 review prepared with authoritative sources and structured evidence, no fabricated approval | **Closed as preparation; licence decision open** | `mission-025-odbl-licence-review.md`, `mission-025-odbl-evidence.json`; 7 citations accessed 2026-12-20; ODbL-1.0 remains `unreviewed`, all permissions false |
| V-312 | Khulna boundary `9+1` vs `9+5` source comparison; no false resolution/publication | **Closed as investigation; boundary blocked** | `mission-025-khulna-boundary-sources.md`: hierarchy/packaging + vintage differs; no formal resolution; no geometry acquired; boundary gates unchanged |
| V-313 | Offline acquisition manifest/validator/gates, unit tests and acquisition plan | **Closed 2026-12-20 (planning only)** | `app/modules/acquisition/manifest.py`; `test_acquisition_manifest.py` 8 passed; manifest 4 sources valid, 3 warnings, 0 duplicates, all expansion gates denied; no network call |
| V-314 | Synthetic vector analysis via PostGIS + independent reference comparison | **Closed 2026-12-20 (synthetic only)** | `mission025_vector_analysis.py`; `mission-025-vector-analysis.json`: 21/21 comparisons passed (pyproj Geod/Shapely/UTM/AEQD; TEMP table); real Khulna marked pending; not a real-world validation |
| V-315 | Ingestion dry-run benchmark with time/memory/throughput and no persistent DB writes | **Closed 2026-12-20 (host, synthetic)** | `mission025_benchmark.py`; `mission-025-bench.json`: 5/2,000/20,000 features; 0.1516/2.2667/24.4571 s; 1.2/4.9/49.5 MB peak; 0 DB rows/growth; rollback cited to integration tests |
| V-316 | Full local regression, migration cycle, docs/report/ADR and remote CI | **Closed 2026-12-20** | Unit 379 passed/13 skipped; integration 242 passed (fresh seeded DB, PostGIS 3.7.0/PROJ 9.8.1); frontend 45 passed, typecheck/build exit 0; migration `0021→0020→0021` exit 0; report/ADR/docs updated; remote CI run 50661873097 passed all five jobs on `54fb297`; `mission-025-ci.json`; no history rewrite |
| V-317 | Mission 025 Docker/browser re-verification | **Deferred/open** | Docker daemon unavailable on this host (`docker version` failed to connect); no Mission 025 Docker/browser run or screenshot claimed; prior Mission 024 operational evidence remains valid only for Mission 024 code |
| V-318 | Mission 026 free-source investigation and permitted acquisition with provenance/checksums | **Closed 2026-12-21 (downloaded/prepared only)** | `mission026_acquire.py`: 7 sources acquired, 0 failed; `mission-026-acquisition-record.json`; raw files outside Git; candidate payloads in `docs/quality/mission-026-candidates/`; no approval/ingestion/publication |
| V-319 | Metadata-derived attribution system across catalogue, layers, features, downloads and map export | **Closed (code + synthetic integration)** | `catalog/attribution.py`; `test_mission026_exports.py` attribution/catalogue/layer assertions; no hardcoded per-screen attribution; real licence rows remain unreviewed |
| V-320 | Licence-gated asset download endpoint (`original`, GeoJSON, CSV) and limits | **Closed (synthetic integration)** | `GET /assets/{id}/download`; 9 Mission 026 integration tests pass: 403 without `public_download`, 200 original/GeoJSON/CSV, override narrowing, unsupported format, missing asset, export feature limit |
| V-321 | Server-side SVG map export with per-layer licence refusal | **Closed (synthetic vector integration)** | `POST /map-exports/`; composition/attribution assertions and 403 for restricted visible layer; raster map export not implemented |
| V-322 | Catalogue availability states and attribution UI | **Closed as code/tests; Docker/browser evidence in report** | `CataloguePage.tsx`, `lib/api.ts`, `format.ts`; label "Open access", separate Download column/reason; frontend 45 tests, typecheck/build pass; see Mission 026 report for Docker/browser check |
| V-323 | Real Khulna/boundary ingestion and publication | **Blocked — human action required** | No approved licence/permission; ODbL-1.0/CC-BY-3.0-IGO/Natural Earth remain unreviewed; boundary `9+1` vs `9+5` unresolved; V-02 vertical limitation open |
| V-324 | Mission 026 full regression, migrations, documentation, commit/push and remote CI | **Closed 2026-12-21** | Unit 379 passed/13 skipped; integration 251 passed on fresh seeded DB; frontend 45 passed, typecheck/build exit 0; migration head unchanged `0021`; report/ADR/docs updated; remote CI record in `mission-026-ci.json` |

## Mission 008 note

No new licences, no data and no schema. V-01 and V-11 move to stronger partial
states with cited evidence; V-04 is documented but unresolved. V-50 and V-51 are
closed. V-52 to V-56 are open and block any download.
