# TERRAMAP — Verification task register

Updated after Mission 008 (2026-12-12). Statuses reflect evidence, not
implementation intent.

Legend: **Closed** = evidence recorded. **Open** = no evidence yet.
**Partial** = part of the task is proven.

## A. Data and licence

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-01 | Populate licence permissions for the nine seeded licences | **Partial** | The curation workflow exists and is tested, but no real licence was approved. All nine real licences keep `allowed = false`. Only the synthetic fixture licence has a decision: `internal_view` allowed, four actions denied. Mission 008 adds the first real licence evidence: six quoted SoB purchase terms, the HDX `license_id`/`license_title`/`license_url` for COD-AB, geoBoundaries `boundaryLicense`, the GADM non-commercial clause and the World Bank CC BY 4.0 statement, with a proposed matrix. No decision was recorded. See `docs/licence-review.md` and `docs/source-qualification.md` |
| V-02 | PROJ grid inventory and vertical transform verification | **Open** | No grid registered; all vertical conversion refused |
| V-03 | ADM-01 curator review | **Open** | Dataset seeded as draft; still quarantined |
| V-04 | Resolve HDX `isopen: false` against CC BY 3.0 IGO | **Open** | The HDX API (`package_show`) returns `license_id = cc-by-igo`, `license_url` = CC BY 3.0 IGO legal code and `isopen = false`, while the page shows "Visibility: Public". `isopen` is not defined in the HDX metadata reference, so the flag is still unexplained. The licence field and its URL are the legal statement |
| V-05 | Resolve HWSD licence conflict | **Open** | Licence seeded as `HWSD-UNRESOLVED` |
| V-06 | Written terms from request-only providers | **Open** | Not contacted |
| V-07 | Legal review of internal-analysis boundary | **Open** | Not requested |
| V-08 | Confirm union-level count | **Open** | Unions not seeded |

## B. Geospatial engineering

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-09 | Storage adapter parity (filesystem, MinIO, S3) | **Open** | Only the filesystem adapter exists; the others raise a configuration error |
| V-10 | Benchmark the 200 000 feature threshold | **Open** | No vector data loaded |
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

## Mission 008 note

No new licences, no data and no schema. V-01 and V-11 move to stronger partial
states with cited evidence; V-04 is documented but unresolved. V-50 and V-51 are
closed. V-52 to V-56 are open and block any download.
