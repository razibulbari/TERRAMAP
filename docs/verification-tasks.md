# TERRAMAP — Verification task register

Updated after Mission 004 (2026-12-12). Statuses reflect evidence, not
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

## D. Deferred by ruling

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
