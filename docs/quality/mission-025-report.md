# TERRAMAP — Mission 025 report: controlled real-world pilot workflow and Khulna readiness

Date: 2026-12-20

## 1. Executive summary

Mission 025 turns the Mission 024 pilot gate into a controlled, auditable
workflow while preserving every default-deny and non-fabrication rule:

1. Structured licence evidence is recorded separately from review state.
2. A candidate package is registered and its technical checks are recomputed
   by TERRAMAP (nine checks; never trusted as approval).
3. A six-stage readiness view shows technical, licence, permission, curator,
   ingestion and publication blockers.
4. A curator can request/approve/reject/revoke a candidate-bound admission.
5. Non-`SYNTH-` ingestion requires that approved exact-binding admission;
   the pipeline rechecks licence, permissions, target, SHA-256, size and bbox
   and stores provenance on the version, asset and audit log.
6. Publication checks the linked admission; a published EPSG:4326 vector
   version can be turned into a MapLibre on-demand MVT layer only through
   curation, and drafts are never exposed.
7. An offline acquisition manifest plans Khulna District expansion and denies
   every automatic gate until a human approves licence and download.
8. ODbL 1.0 evidence (7 authoritative citations) and a conservative
   action-by-action review are prepared for a human curator.
9. Khulna boundary source comparison explains `9+1` vs `9+5` as hierarchy/
   packaging plus vintage differences; the boundary stays blocked.
10. The Khulna pilot package is re-verified 21/21 and remains unregistered,
    unapproved and un-ingested.

**No real Khulna data was registered, approved, ingested, analysed or
published.** `INGEST_SYNTHETIC_ONLY` stays active, ODbL-1.0 stays `unreviewed`
with all permissions false, and no approval was fabricated.

## 2. 22 final-delivery items

| # | Delivery item | Status / evidence |
|---|---|---|
| 1 | Migration `0021` for structured licence evidence, candidate, candidate-bound admission and version admission provenance | `backend/migrations/versions/0021_pilot_workflow.py`; applied; downgrade/upgrade cycle verified |
| 2 | Structured licence evidence API and curation display without automatic review | `POST /curation/licences/{code}/evidence`; `GET /curation/licences`; integration test asserts status stays `unreviewed` |
| 3 | Candidate registration with recomputed nine technical checks | `/temporal/pilot-candidates`; `temporal/service.py`; duplicate and bad-hash tests |
| 4 | Six-stage candidate readiness view | `GET /temporal/pilot-candidates/{id}/readiness`; unit/integration/UI; `mission025_khulna_verify.py` preflight |
| 5 | Candidate-bound admission request and decision/revocation with approval prerequisites | `/request-admission`, `/pilot-admissions/{id}/decision`; early approval 409; revocation blocks ingestion |
| 6 | Admission-aware ingestion recheck and exact binding | `ingestion/pipeline.py`, `api/v1/ingestion.py`; tampered bytes/wrong target/pending/revoked/withdrawn permission all refused with zero dataset rows |
| 7 | Ingestion provenance on version, asset and audit log | `dataset_version.pilot_admission_id`, `quality_summary`, `asset.source_reference`, audit row verified |
| 8 | Publication refuses missing/non-approved linked admission | `catalog/curation.py`; integration and existing publication tests |
| 9 | Curator layer creation for published EPSG:4326 vector versions with staging and on-demand MVT | `POST /curation/datasets/{slug}/versions/{label}/layers`; registry/features/tile/vector-query assertions |
| 10 | Curation UI for evidence, JSON candidate registration/template, readiness, admission decisions and layer creation | `frontend/src/features/curation/CurationPage.tsx`, `lib/api.ts`; 45 frontend tests/typecheck/build pass; not browser-viewed |
| 11 | Khulna package preserved and re-qualified 21/21 with disclosed deficiencies | `mission025_khulna_verify.py`; `mission-025-khulna-qualification.json/.md`; candidate 3,395 bytes SHA-256 `ce41a02a…df33d04` unchanged |
| 12 | ODbL 1.0 licence review with sources, citations and action-by-action assessment | `mission-025-odbl-licence-review.md`; 7 citations; `mission-025-odbl-evidence.json` prepared, not posted |
| 13 | Khulna boundary source comparison and non-resolution statement | `mission-025-khulna-boundary-sources.md`; hierarchy/packaging finding; boundary remains blocked |
| 14 | Acquisition module, manifest validator, storage estimates, duplicate detection and default-deny gates | `app/modules/acquisition/manifest.py`; 8 unit tests; `mission025_acquisition.py`; 4 sources valid, all gates denied |
| 15 | Khulna pilot/district acquisition plan and operator/curator runbook | `mission-025-acquisition.md`; `mission-025-acquisition-manifest.json`; `mission-025-acquisition-validation.json` |
| 16 | Synthetic vector analysis with PostGIS and independent references | `mission025_vector_analysis.py`; `mission-025-vector-analysis.json`: 21/21 comparisons passed; real Khulna marked pending |
| 17 | Synthetic ingestion/analysis benchmark with time, memory, throughput and no persistent DB writes | `mission025_benchmark.py`; `mission-025-bench.json`: 5/2,000/20,000 features; 0 DB growth; rollback referenced to integration tests |
| 18 | New and updated automated tests | `test_mission025_pilot.py` (2 integration), `test_acquisition_manifest.py` (8 unit), updated migration/schema tests, updated frontend mock/tests |
| 19 | Full local regression: compile, backend unit/integration, frontend typecheck/build/tests | Unit 379 passed/13 skipped; integration 242 passed on a fresh seeded DB; frontend 45 passed; typecheck/build exit 0 |
| 20 | Migration reversibility and schema tests | `0021→0020→0021` exit 0; `test_migrations_chain.py` (1..21), `test_schema.py` head `0021` |
| 21 | Documentation updates: README, API contracts, architecture, ingestion, capability, verification, operations, licence review, ADR-025 and evidence docs | All listed in §20; `docs/README.md` index updated; no history rewrite |
| 22 | Git commit/push to `origin/main` and remote CI verification | Commits and CI outcome recorded in §22 after push/run |

## 3. Starting state and continuation

Baseline commit: `1ffd28f916dcac6b3e3bb50cebc882e464508782` (Mission 024
CI record). The existing Khulna package and raw snapshot were preserved
unchanged outside the repository. Mission 025 changes were uncommitted until
the delivery commit; no history rewrite or force push was used.

## 4. Governance and non-claims

- `INGEST_SYNTHETIC_ONLY` remains active. Real Khulna remains unregistered,
  unapproved and un-ingested; `pilot_admission_count` for real data is 0.
- No curator approval, licence approval, permission grant, boundary
  resolution, CRS/vertical extension, observation date or acquisition
  timestamp was invented.
- The Khulna candidate and raw snapshot remain outside the repository; only
  preserved evidence/summary JSON is committed.
- Synthetic workflow tests, synthetic vector analysis and synthetic benchmarks
  do not count as real-world validation or as Khulna geography.
- No boundary geometry was acquired, published or qualified in Mission 025.
- Single OSM snapshot is not a time series; temporal analysis on Khulna
  remains disabled and unclaimed.
- V-02 vertical/compound policy remains unchanged.

## 5. Architecture and migration `0021`

`0021_pilot_workflow.py` adds:

- `licence_review_evidence`: citations (`topic`, `title`, `source_url`,
  `accessed_on`, `finding`, `supports`) linked to a licence; no review-state
  mutation;
- `pilot_candidate`: exact package fields, submitted evidence, recomputed
  technical status/checks, creator, timestamps; unique target binding;
- `pilot_admission.candidate_id`: binds an admission to its qualified
  candidate;
- `dataset_version.pilot_admission_id`: preserves admission provenance on an
  ingested version.

Models affected: `temporal/models.py`, `catalog/models.py`,
`reference/models.py`. The migration downgrades cleanly back to `0020` and
re-upgrades to `0021` on the local live database. The CI migration job covers
the full chain `0001..0021`. `app/seed.py` now imports the temporal model
module so SQLAlchemy mapper configuration includes `pilot_admission` before
seeding a fresh database.

## 6. Licence evidence and ODbL 1.0 preparation

`POST /api/v1/curation/licences/{code}/evidence` (curator/admin + CSRF) stores
one citation record and returns the licence listing including all evidence.
It never changes `review_status` and never grants a permission. The curation
UI shows evidence records in the licence detail.

For the Khulna OSM pilot, `mission-025-odbl-licence-review.md` assesses eight
actions/obligations against seven sources accessed 2026-12-20: OSM copyright
page, ODbL 1.0 text, OSMF attribution guidelines, legal FAQ, community
guidelines, produced-work guideline and the proposal-stage trivial
transformations guideline. The conservative position is:

- internal storage/processing may be considered only after explicit curator
  approval; retain copyright/ODbL notices;
- public visualization needs visible “© OpenStreetMap contributors” credit
  and a verified map UI before `public_view`;
- public download/redistribution and derived-database publication can trigger
  ODbL notice/share-alike/offer obligations and stay denied until a curator
  records a compliance route;
- the five-feature extract is treated as ODbL-relevant data, not automatically
  as a produced work; no exemption is claimed.

`mission-025-odbl-evidence.json` contains seven payload records matching the
evidence API. It is **prepared, not posted**; ODbL-1.0 stays `unreviewed` and
all five permissions stay `false`.

## 7. Khulna technical qualification and readiness

`backend/scripts/mission025_khulna_verify.py` passed **21/21 checks** and
produced `mission-025-khulna-qualification.json` and
`mission-025-khulna-candidate.json`. It recomputed candidate features from the
raw OSM XML and re-evaluated the API's candidate technical checks in memory
(`technical_status = qualified`) without creating a database row.

Preserved identities:

| Artifact | Size | SHA-256 |
|---|---|---|
| Raw OSM snapshot | 7,830,995 bytes | `e7ef1f182c4ab6f38bd6b811f39b35814ac419b52b54cbd7542b510a385dd7c1` |
| Khulna candidate GeoJSON | 3,395 bytes | `ce41a02a91af77b3f5d76b4e8acce21fcdb5ff8d571a6ee3f34b8b704df33d04` |

Disclosed deficiencies:

- **K25-D1**: no acquisition timestamp in metadata/raw XML; access date
  2026-12-19 is recorded, file mtime is not evidence.
- **K25-D2**: no observation date; OSM edit timestamps are not surveys; single
  snapshot, not a time series.
- **K25-D3**: ODbL-1.0 unreviewed/all permissions false.

Readiness stages: technical qualification complete; licence review blocked;
permission selection blocked; curator approval not started; ingestion and
publication readiness blocked. The actual admission was never requested.

## 8. Candidate, readiness, admission and ingestion controls

- **Candidate registration** recomputes nine checks (hash format, size,
  feature count, geometry validity, CRS, bbox, feature IDs, snapshot hash,
  observation/precision). A mismatched hash fails qualification and cannot
  request admission. Duplicate candidate targets return 409.
- **Request admission** is allowed only for a qualified candidate and creates
  a pending admission bound to `candidate_id`; duplicate pending/approved
  target is refused.
- **Decision** still requires `approved` licence and all requested actions
  allowed. `approved` copies candidate-bound exact fields; `rejected` and
  `revoked` are audited. Approval before review returns 409
  `LICENCE_NOT_APPROVED`.
- **Ingestion HTTP** (`POST /curation/ingestions`) accepts a non-`SYNTH-`
  licence only with `pilot_admission_id`; a `SYNTH-` licence passing an
  admission is refused.
- **Pipeline recheck** verifies approved status, licence review/permissions,
  candidate binding, exact dataset slug/version/licence, allowed actions,
  SHA-256, size, and artifact bbox inside the admitted bbox. Pending,
  tampered, wrong-target, revoked and permission-withdrawn cases all leave
  zero dataset/version rows. Duplicate ingestion returns 409 and adds no row.
- **Provenance** stored: `dataset_version.pilot_admission_id`,
  `quality_summary` (`pilot_admission` id/candidate/decision, licence code,
  source checksum, source lineage snapshot hash, attribution, feature IDs),
  `asset.source_reference = pilot-admission:{id}:{filename}`, and audit
  `ingestion.http_submitted` row.
- **Publication** refuses when a linked pilot admission is missing or not
  approved.
- **Layer creation** (`POST .../versions/{label}/layers`) accepts only a
  published EPSG:4326 vector version, creates a style and published layer,
  stages the raw asset through existing vector staging, serves on-demand MVT
  and exposes features/vector query. A draft version cannot use the route.
- **Readiness after success** in the synthetic test reaches ingestion and
  publication complete; real Khulna never reaches this because no approval
  exists.

## 9. Frontend curation interface

`CurationPage.tsx` and `lib/api.ts` now support structured licence evidence,
candidate JSON file registration with a template download, nine technical
check display, five/six readiness stages, pending admission request,
approve/reject/revoke actions, and creating a map layer from a published
EPSG:4326 vector version. `App.test.tsx` mocks the new endpoint. Frontend
typecheck, production build and 45 tests pass. The UI was **not browser-viewed**
in Mission 025 (Docker daemon unavailable); no Mission 025 screenshot or
browser claim is made.

## 10. Acquisition manifest and district plan

`backend/app/modules/acquisition/manifest.py` and
`mission025_acquisition.py` produce `mission-025-acquisition-manifest.json`
(4 sources) and `mission-025-acquisition-validation.json`:

- manifest valid, 0 errors, 3 network-gate warnings, 0 duplicates;
- all four acquisition gates `allowed: false`;
- sources: existing Khulna pilot snapshot, planned Khulna District OSM extract
  (provisional envelope, ~168 MB planning estimate for 50,000 features),
  blocked HDX COD-AB and blocked geoBoundaries BGD;
- boundary status `blocked`, district-scale ready `false`;
- no network request, download, DB write or approval occurred.

`test_acquisition_manifest.py` has 8 passing unit tests covering validation,
duplicate detection, storage estimate, gate refusal/approval transition and
no-network behavior. Expansion rules (`District → Division → National`) and
the exact human runbook are in `mission-025-khulna-acquisition.md`.

## 11. Khulna boundary source comparison

`mission-025-khulna-boundary-sources.md` compares BBS 2022 secondary research,
Khulna District Administration upazila list, HDX COD-AB v03, geoBoundaries
gbOpen BGD v6, OSM relation 14326913 and prior World Bank evidence.

Finding: `9 upazilas + 1 city corporation` versus `9 upazilas + 5 city thanas`
is best explained by **hierarchy/feature packaging** (five metropolitan thanas
are subdivisions inside Khulna City Corporation, whose 2022 populations sum to
the KCC total 719,557) plus differing vintage/lineage, not five extra
upazilas. No evidence of a formal boundary change was found. This is **not a
formal resolution**: primary authoritative geometry/licence review was not
done; HDX `isopen=false` (V-04), ADM-01 quarantine (V-03), R1 lineage/licence
and source geometry incompatibility remain open. Boundary publication stays
blocked; no boundary is used as a mask, region or layer.

## 12. Synthetic vector analysis

`backend/scripts/mission025_vector_analysis.py` creates a synthetic EPSG:4326
fixture (5 polygons, 3 water / 2 park) in a PostGIS TEMP table and uses the
existing `measurement_plan(4326)`/measurement SQL. It compares 21 outputs
(validity, feature counts, geodesic areas/perimeters, distances, intersection
and buffered areas, bbox) against independent pyproj `Geod`, Shapely
predicates/AEQD buffer and local UTM 34N calculations.

Result: `synthetic_validation_passed`, **21/21 comparisons passed**,
`failed: []`; output `mission-025-vector-analysis.json`. All geometries are
near 20°E, 60°N and are explicitly labelled synthetic/not Khulna. Real Khulna
analysis is recorded as `khulna_pilot_analysis_executed: false`,
`pending_curator_approval`, and this is not real-world validation. No
persistent rows are written (TEMP table only).

## 13. Benchmarks and limits

`backend/scripts/mission025_benchmark.py` ran the ingestion pipeline dry run
on deterministic synthetic GeoJSON inside a temporary storage root:

| Case | Features | Duration | Throughput | Peak Python allocation |
|---|---:|---:|---:|---:|
| small_pilot | 5 | 0.1516 s | 33.0 /s | 1,226,148 bytes |
| medium_district | 2,000 | 2.2667 s | 882.3 /s | 4,932,869 bytes |
| large_stress | 20,000 | 24.4571 s | 817.8 /s | 49,469,288 bytes |

All three runs `status: passed`. Catalogue rows written: 0; database growth:
0 bytes by design (dry run, temporary storage). Failure/transaction recovery
is covered by integration assertions (blocked/tampered/wrong-target/revoked/
duplicate cases leave zero or one row), not by destructive production
benchmarks. Limits: host wall-clock/tracemalloc only, Python validation/
normalisation only (not PostGIS staging or tile rendering), 20,000-feature
stress ceiling is not a capacity guarantee, district estimates are in the
manifest.

## 14. Blocked real-world actions and exact human actions

**Blocked (correctly enforced, not failures hidden as passes):**

- Real Khulna ODbL licence approval/permissions: human curator only.
- Real Khulna candidate registration/admission/ingestion/analysis/publication:
  blocked by missing approval; no DB rows or objects exist.
- Khulna boundary qualification: blocked (`9+1` vs `9+5` formally unresolved,
  V-03/V-04/R1 open).
- District-scale acquisition/downloads: all gates denied.
- Real-world temporal validation: impossible with one snapshot; no observation
  date.
- V-02 vertical/compound support: unchanged/open.

**Exact human actions required** (full commands/runbook:
`mission-025-khulna-acquisition.md`):

1. Curator reads ODbL sources, optionally posts prepared citations, records
   licence review note and decides each of five permissions.
2. Curator registers `mission-025-khulna-candidate.json` as a candidate,
   checks nine technical checks/readiness, requests admission, then approves
   or rejects with a note.
3. Only after approval, authorised operator uploads the exact unchanged
   3,395-byte candidate with `pilot_admission_id`; reviews draft validation;
   publishes only if permissions allow; creates the layer via curation.
4. Keep boundary and single-snapshot temporal claims blocked until separately
   qualified; keep `INGEST_SYNTHETIC_ONLY` until explicit governance change.

## 15. Docker and browser verification

Docker daemon was unavailable on this host (`docker version` could not connect
to `dockerDesktopLinuxEngine`). No Mission 025 Docker build/smoke, browser
check, screenshot or human accessibility run was performed or claimed. Prior
Mission 024 Docker/browser evidence covers Mission 024 code only. Mission 025
uses additive endpoints/migration and synthetic integration tests; this is
recorded as open V-317, not as a pass.

## 16. Test and regression results

Host: Windows, Git Bash, portable PostgreSQL 16.10 / PostGIS 3.7.0 / PROJ 9.8.1.

| Check | Command / context | Result |
|---|---|---|
| Backend compile | `python -m compileall -q app migrations` | exit 0 |
| Backend unit | `pytest tests/unit -q` | **379 passed, 13 skipped** (rasterio/OGC sample skips unchanged) |
| Backend integration | `pytest tests/integration -q` on a fresh seeded `terramap_m025_test` DB (`alembic upgrade head` then `python -m app.seed`) | **242 passed** |
| Frontend typecheck | `npm run typecheck` | exit 0 |
| Frontend build | `npm run build` | exit 0 |
| Frontend tests | `npm test -- --run` | **45 passed** (4 files) |
| Migration cycle | `alembic downgrade 0020 && alembic upgrade head` on local `terramap_m023` | exit 0 (`0021→0020→0021`, current head `0021`) |
| Khulna verification | `python scripts/mission025_khulna_verify.py` | 21/21 checks, `technically_qualified_pending_curator_approval` |
| Acquisition validation | `python scripts/mission025_acquisition.py` | valid, 4 sources, 3 warnings, 0 duplicates, all gates denied |
| Synthetic vector analysis | `python scripts/mission025_vector_analysis.py` | 21/21 comparisons passed, synthetic only |
| Benchmark | `python scripts/mission025_benchmark.py` | 3/3 cases passed, no DB writes |

Integration coverage specifically added:

- `test_mission025_pilot.py`: 2 tests covering viewer refusal, evidence
  recording without approval, candidate qualification, duplicate refusal,
  failed-hash refusal, pending admission, early-approval refusal, default-deny
  upload, licence review + explicit permission decisions, readiness stages,
  approval, tampered bytes, wrong target, permission withdrawal, successful
  ingestion with provenance, duplicate refusal, validation, publication,
  layer creation, layer registry, feature list/detail, MVT tile, vector query,
  readiness completion, direct mapping parity, revocation and candidate
  binding block.
- `test_acquisition_manifest.py`: 8 unit tests.
- Updated `test_migrations_chain.py` (chain 1..21) and `test_schema.py`
  (head `0021`, pilot workflow tables/columns).

## 17. Bugs found and fixed during verification

1. **Shared-database audit pollution in the new integration test:** the new
   Mission 025 synthetic test wrote audit rows that remained for later full
   suite runs and broke the existing `test_every_decision_is_in_the_audit_log`
   assumption about the last published row. `_purge` now removes only
   fixture-owned audit rows (specific actor ids and `test-25-`/
   `TEST-25-PILOT`/`synthetic-m025` payload patterns) under the existing
   test-only replication-role cleanup, leaving production append-only audit
   untouched.
2. **Seed mapper failure after migration `0021`:** `python -m app.seed` failed
   with `NoReferencedTableError` for `dataset_version.pilot_admission_id`
   because `pilot_admission` was not imported into the mapper registry.
   `app/seed.py` now imports the temporal model module; fresh seeded DB test
   passes.
3. **Local PostGIS 3.7.0 / PROJ 9.8.1 context bug:** calling
   `postgis_full_version()` or `postgis_proj_version()` after an
   `ST_Transform` in the same backend made later transforms fail with
   `transform: Unknown error (code 4096)`. This caused MVT tile rendering to
   fail only after `capabilities()` ran in earlier tests. `capabilities()`
   now probes version functions on a short-lived direct connection that is
   discarded, leaving the pooled connection's PROJ context untouched. A tile
   render failure now also logs the server-side exception for diagnosis.

## 18. Limitations and non-claims

- Real Khulna candidate is technically qualified only; not registered,
  approved or ingested. No real-world validation, accuracy, completeness or
  representativeness claim.
- ODbL review is a structured evidence summary, not legal advice; the human
  curator must decide.
- Boundary source comparison is secondary research and prior evidence, not a
  primary survey or formal resolution.
- Synthetic vector analysis and benchmarks are host-only; no persistent DB
  write, tile-render or district-scale performance guarantee.
- Docker/browser/accessibility not re-run in Mission 025; frontend tested by
  unit/mock tests only.
- Acquisition manifest uses provisional planning envelopes, not boundaries;
  district-scale storage estimates are planning figures only.

## 19. Evidence register

| Evidence | Path |
|---|---|
| Khulna qualification | `docs/quality/mission-025-khulna-qualification.json` / `.md` |
| Khulna candidate payload | `docs/quality/mission-025-khulna-candidate.json` |
| ODbL licence review | `docs/quality/mission-025-odbl-licence-review.md` |
| ODbL prepared evidence | `docs/quality/mission-025-odbl-evidence.json` |
| Boundary source comparison | `docs/quality/mission-025-khulna-boundary-sources.md` |
| Acquisition plan/runbook | `docs/quality/mission-025-khulna-acquisition.md` |
| Acquisition manifest/validation | `docs/quality/mission-025-acquisition-manifest.json`, `mission-025-acquisition-validation.json` |
| Synthetic vector analysis | `docs/quality/mission-025-vector-analysis.json` |
| Benchmark | `docs/quality/mission-025-bench.json` |
| ADR | `docs/adr/ADR-025-controlled-pilot-workflow-and-acquisition.md` |
| CI record | `docs/quality/mission-025-ci.json` (recorded after remote run) |
| Verification register | `docs/verification-tasks.md` (V-302–V-317) |
| Report | `docs/quality/mission-025-report.md` |

## 20. Acceptance matrix A–T

| ID | Acceptance criterion | Status | Evidence / note |
|---|---|---|---|
| A | Structured licence evidence is recorded with source/date/finding and cannot change review status or permissions automatically; migration is reversible and at head | **Implemented and verified** | Migration `0021`; evidence API/UI; integration asserts `unreviewed`; migration cycle exit 0; schema/migration tests pass |
| B | Candidate registration recomputes technical qualification from evidence; failed/mismatched candidates cannot proceed; no admission/data created by registration | **Implemented and tested (synthetic); Khulna prepared** | 9 checks, bad-hash test, duplicate 409, readiness; Khulna `mission025_khulna_verify.py` 21/21, no DB row |
| C | Readiness reports technical, licence, permission, curator, ingestion and publication stages with explicit blockers | **Implemented and tested** | Six-stage endpoint; integration before/after admission/ingestion/publication; UI displays stages |
| D | Admission binds to candidate, requires approved licence/permitted actions, supports reject/revoke and audit | **Implemented and tested (synthetic fixture)** | `candidate_id`; early approval 409; revoked blocks ingestion; decision note/decided_by/audit verified |
| E | Non-`SYNTH-` ingestion requires approved exact-binding admission; rechecks permissions/target/SHA-256/size/bbox; failures roll back and duplicates refused | **Implemented and tested (synthetic fixture; real denied)** | `PILOT_ADMISSION_*` refusals, zero rows on failures, duplicate 409; real Khulna upload denied by default-deny |
| F | Ingestion provenance preserves admission/candidate/decision, snapshot/checksum, attribution, feature IDs and asset source reference | **Implemented and tested** | `dataset_version.pilot_admission_id`, `quality_summary`, `asset.source_reference`, audit row assertions |
| G | Publication refuses missing/non-approved linked admission; published EPSG:4326 vector version can become a curated on-demand MVT layer without exposing drafts | **Implemented and tested (synthetic)** | Publication gate + `POST .../layers`; registry/features/MVT/vector query/direct mapping assertions |
| H | Curation UI supports licence evidence, candidate registration, readiness, admission decisions and layer creation; tests/typecheck/build pass | **Implemented and mock-tested; not browser-viewed** | `CurationPage.tsx`, `lib/api.ts`, `App.test.tsx`; 45 tests, typecheck/build exit 0; V-317 open for browser run |
| I | Khulna ODbL 1.0 review prepared with authoritative sources and structured evidence; no fabricated review/permission | **Prepared; decision open** | 7 citations accessed 2026-12-20; `mission-025-odbl-licence-review.md`, evidence JSON not posted; ODbL-1.0 unreviewed/all false |
| J | Khulna boundary `9+1` vs `9+5` source comparison performed; no unqualified boundary published/claimed | **Investigated; boundary blocked** | `mission-025-khulna-boundary-sources.md`; hierarchy/packaging finding; no geometry acquired; V-03/V-04/R1 open |
| K | Acquisition manifest validates sources, detects duplicates, estimates storage and refuses automatic gates without network requests | **Implemented and tested (planning only)** | 8 unit tests; manifest valid/4 sources/3 warnings/0 duplicates; all gates denied; 3 planned network sources not downloaded |
| L | Khulna pilot/district acquisition plan and exact human curator/operator instructions documented | **Delivered; actions pending** | `mission-025-khulna-acquisition.md`; manifest/validation JSON; exact steps for evidence/review/candidate/admission/ingest/publish/layer |
| M | Khulna package verified against preserved raw snapshot with exact hashes/features/geometry; deficiencies and legal classification disclosed | **Verified 21/21 (package only)** | Raw SHA `e7ef1f18…85dd7c1`; candidate SHA `ce41a02a…df33d04`; 5 valid polygons; K25-D1/D2/D3 disclosed |
| N | Synthetic vector analysis uses PostGIS measurement path and independent scientific references; real Khulna analysis stays pending and unclaimed | **Passed (synthetic only)** | `mission-025-vector-analysis.json`: 21/21 pyproj/Shapely/UTM/AEQD comparisons; real Khulna `pending_curator_approval`; TEMP table only |
| O | Benchmarks record time/memory/throughput, transaction/failure behavior, avoid persistent DB writes and state limits | **Passed (host, synthetic)** | `mission-025-bench.json`: 5/2,000/20,000 features; 0 DB rows/growth; rollback evidence referenced; limits documented |
| P | Default-deny and non-fabrication constraints hold: no real Khulna registration/approval/ingestion/publication; no fake approval/licence/date/CRS/boundary; synthetic not called real-world validation | **Passed governance verification** | `INGEST_SYNTHETIC_ONLY`; ODbL unreviewed/all false; no real DB rows/assets/layers; raw/candidate preserved outside repo; all docs state non-claims |
| Q | Full local regression passes: compile, backend unit/integration, frontend typecheck/build/tests and new tests | **Passed local** | Compile exit 0; unit 379 passed/13 skipped; integration 242 passed (fresh seeded DB); frontend 45 passed; typecheck/build exit 0 |
| R | Migration `0021` upgrade/downgrade/re-upgrade and migration/schema tests pass | **Passed** | Local `0021→0020→0021` exit 0; `test_migrations_chain.py` 1..21; `test_schema.py` head `0021` |
| S | README, ADR-025, API/architecture/ingestion/capability/verification/operations/licence-review docs and report (22 items + A–T) are complete | **Passed local** | Docs in §19; `docs/README.md` index and ADR index updated; verification register V-302–V-317 |
| T | Changes committed and pushed to `origin/main` without history rewrite; remote CI verified and recorded; Docker/browser limitation disclosed rather than hidden | **Passed remote CI** | Commit `54fb297` pushed to `origin/main`; CI run 50661873097 all five jobs success; `mission-025-ci.json`; Docker unavailable → V-317 open, not hidden; no force push/history rewrite |

## 21. Verdict

**Mission 025 is complete for all work permitted under current governance.**
The controlled pilot workflow, licence evidence, candidate/readiness/admission
binding, admission-aware ingestion provenance, publication/layer pathway,
curation UI, acquisition plan, ODbL preparation, boundary comparison,
synthetic vector analysis/benchmarks, tests and documentation are delivered.
Real Khulna ingestion/publication remains **blocked** at explicit human
licence review and curator approval, with the boundary and single-snapshot
temporal claims still blocked. No real data was ingested or published.

## 22. Commit, push and remote CI result

- Delivery commit: `54fb29746f363d97cd99fcaeb2613d2bd4541a0f`
  (`Mission 025: controlled real-data pilot workflow and Khulna readiness`),
  pushed to `origin/main` without force or history rewrite
  (`1ffd28f..54fb297  main -> main`).
- Remote GitHub Actions CI run **50661873097** on `54fb2974`: **completed,
  success**. Jobs: migrations, backend, rust, frontend, writer-interop — all
  five `success`. Record: `docs/quality/mission-025-ci.json`; URL:
  `https://github.com/razibulbari/TERRAMAP/actions/runs/50661873097`.
- A docs-only follow-up commit adds the CI record and this report update; its
  CI confirmation is reported in the final delivery response.
- Local host test DB for final integration was a fresh seeded
  `terramap_m025_test` database (portable PostgreSQL 16.10 / PostGIS 3.7.0 /
  PROJ 9.8.1); the existing local `terramap_m023` database was not rewritten
  and `.env` was restored after testing.
