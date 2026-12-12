# TERRAMAP — Verification task register

Updated after Mission 005 (2026-12-12). Statuses reflect evidence, not
implementation intent.

Legend: **Closed** = evidence recorded. **Open** = no evidence yet.
**Partial** = part of the task is proven.

## A. Data and licence

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-01 | Populate licence permissions for the nine seeded licences | **Open** | Register is deny-all by design. 45 permission rows exist, all `allowed = false` |
| V-02 | PROJ grid inventory and vertical transform verification | **Open** | No grid registered; all vertical conversion refused |
| V-03 | ADM-01 curator review | **Open** | Dataset seeded as draft; still quarantined |
| V-04 | Resolve HDX `isopen: false` against CC BY 3.0 IGO | **Open** | Flag recorded in dataset description only |
| V-05 | Resolve HWSD licence conflict | **Open** | Licence seeded as `HWSD-UNRESOLVED` |
| V-06 | Written terms from request-only providers | **Open** | Not contacted |
| V-07 | Legal review of internal-analysis boundary | **Open** | Not requested |
| V-08 | Confirm union-level count | **Open** | Unions not seeded |

## B. Geospatial engineering

| ID | Task | Status | Evidence |
|---|---|---|---|
| V-09 | Storage adapter parity (filesystem, MinIO, S3) | **Open** | Only the filesystem adapter exists; the others raise a configuration error |
| V-10 | Benchmark the 200 000 feature threshold | **Open** | No vector data loaded |
| V-11 | Prove PMTiles eligibility on a real layer | **Open** | No tile build exists |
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
| V-28 | Restricted dataset metadata never reaches the UI | **Partial** | Catalogue SQL filters by effective permission (Mission 004) and the UI renders only response rows, so nothing hidden can be drawn. Not exercised against an existing hidden dataset, because all nine licences are deny-all |
| V-29 | No fabricated values in the dashboard | **Closed 2026-12-12** | Overview reads `/health/ready`, `/version`, dataset and region counts; missing fields render as `Unavailable`. Asserted in `App.test.tsx`; screenshots 01 and 06 |
| V-30 | Honest empty and error states | **Closed 2026-12-12** | Empty catalogue explained in the UI and table; a failed regions request rendered the error state and a retry control (screenshot 08). Covered by `App.test.tsx` |
| V-31 | Responsive desktop and tablet layout | **Partial** | Checked at 1440, 820 and 480 CSS px: no horizontal overflow at any width, the sidebar becomes a top bar below the desktop breakpoint, tables scroll inside their own container. Screenshot 07. No cross-browser testing |
| V-32 | Accessibility baseline | **Partial** | Automated DOM checks pass: one `h1`, `header`/`nav`/`main`/`complementary` landmarks, skip link, every control labelled, table caption and `scope` on all headers, `role="status"` on loading text. No screen-reader session and no axe scan |
| V-33 | Frontend test suite | **Closed 2026-12-12** | 8 UI tests (`App.test.tsx`) pass: auth gate, sign-in, unavailable-vs-zero, empty catalogue, error and empty states, theme toggle, and the dataset detail view. `tsc --noEmit` and `vite build` pass |
| V-34 | Dataset detail view against a real record | **Open** | The panel renders versions, CRS, vertical datum, resolution, licence and a provenance note, but no record is visible to open: every licence is unreviewed and every version is a draft. Proven only with a mocked API payload in `App.test.tsx` |

## E. Deferred by ruling

| Item | Status |
|---|---|
| Production host, CDN, object storage | Deferred |
| Full OIDC integration | Deferred; interface only |
| Email password recovery | Not required |
| Union-level geometry | Blocked by V-08 |
| Any elevation product mixing vertical datums | Blocked by V-02 |

## Closed by Mission 004

V-15, V-17, V-18, V-20, V-22. Five tasks, each with a named test or a recorded
drill.

## Closed by Mission 005

V-23 to V-27, V-29, V-30, V-33. Eight tasks, each with a named test, a live
check, or a screenshot. V-28, V-31 and V-32 remain partial and are carried into
Mission 006.
