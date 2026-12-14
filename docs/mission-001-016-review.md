# TERRAMAP — review of Missions 001 to 016

Date: 2026-12-14
Purpose: one document that lets a reviewer judge the whole programme, not one
mission.
Basis: the repository only. Every number was read from a file in this repository
on 2026-12-14; none is estimated.

Synthetic data only from Mission 009 onward. No real dataset, boundary or
observation was downloaded, staged or published at any point.

---

## 1. What the programme built

TERRAMAP is a scientific GIS and spatial-analysis platform for Khulna District,
Bangladesh. The first region was chosen, but no real dataset has been cleared
for use. The system is therefore proven end to end on a synthetic study area,
Aster Vale, at 20° E 60° N.

| Layer | Technology |
| --- | --- |
| Backend | Python 3.14, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL 16.10 with PostGIS 3.7.0 (sole geometry engine) |
| Frontend | React, TypeScript, Vite, MapLibre GL, axe-core |
| Storage | Filesystem behind an object-storage interface (S3/MinIO refused) |
| Optional | Rust / PyO3 statistics kernel, built but not required |
| Evidence | JSON, Markdown and PNG records in `docs/quality/` |

Size at the end of Mission 016:

| Measure | Value |
| --- | ---: |
| Backend application code | 22 256 lines |
| Backend tests | 8 971 lines |
| Frontend TypeScript (source and tests) | 6 123 lines |
| Migrations | 18 (head `0018`) |
| ADRs | 18 |
| Documents in `docs/` | 45 |
| Backend suite | 413 passed, 50 skipped |
| Frontend suite | 29 passed; typecheck and build pass |

The skips are conditional: the Rust extension when it is not built, and the OGC
GeoPackage sample that is not distributed with the repository. No test is
skipped to hide a failure.

---

## 2. Mission ledger

| Mission | Theme | Main outcome | Health |
| --- | --- | --- | --- |
| 001 | Source audit and requirements | Real sources, licences and CRS hazards identified; no data taken | Strong |
| 002 | Architecture decisions | ADR-001 to ADR-010 written (no separate mission record) | Documented as ADRs |
| 003 | Foundation | Models, 12 migrations, storage, identity, API shell, UI shell | Strong |
| 004 | Live database and operations | Live PostGIS suite, catalogue endpoints, operations runbook | Strong |
| 005 | Application interface and sessions | Login, session, CSRF, dashboard, catalogue browsing | Strong |
| 006 | Licence review and curation | Curator review, validation, publication, three-browser check | Strong |
| 007 | Map workspace | Read-only MapLibre view, licence-gated layers, no basemap | Strong |
| 008 | Source qualification | Seven boundary candidates assessed; still no approval | Deliberately incomplete |
| 009 | Ingestion architecture | Bronze-first staging, integrity, validation, normalisation | Strong |
| 010 | Interoperability | GDAL cross-check of metadata; four real gaps found | Strong |
| 011 | Raster pixel access | Own decoder, windowed reads, COG over HTTP | Strong |
| 012 | Rust accelerator | Correct and faster on large arrays; slower on small; opt-in | Correct, marginal |
| 013 | Processing pipeline | Jobs, windows, derived products, worker, retries | Strong |
| 014 | Version integration | Adoption, 25 validation rules, immutable published versions | Strong |
| 015 | Vector processing | PostGIS staging, operations, joins, synthetic demo | Good, one performance gap |
| 016 | Performance and tile delivery | Join fixed, MVT tiles, keyboard selection, PMTiles deferred | Strong |

---

## 3. Mission by mission

### Mission 001 — source audit and requirements

The audit looked for Khulna data before any code existed. It found that the
source stack is harder than it looks:

- at least eight different licence situations (CC BY 3.0 IGO, CC BY 4.0, ODbL,
  public domain, non-commercial, request-only, research-only, all rights reserved);
- at least six vertical references (EGM96, EGM2008, MSL, BTM, PWD gauge datum,
  unknown) in a district whose terrain is 0–2 m;
- incomplete source metadata, so a catalogue that invents fields would be worse
  than none.

Result: dataset codes such as `HYD-01` are kept in `dataset.legacy_code`; GADM is
excluded; original data must be preserved immutably. No dataset was approved.

### Mission 002 — architecture decisions

No separate mission record exists in the repository. The output of this phase is
the ADR set dated Phase 0, ADR-001 to ADR-010. Those decisions still govern the
system: hybrid tile serving, a version-keyed local cache, filesystem storage
behind an abstraction, local identity with OIDC readiness, a provisional
200 000-feature threshold, STAC Core 1.1.0, PROJ with strict vertical checks,
five licence permissions with default deny, no basemap provider, and bronze-first
ingestion.

**Review note:** Mission 002 is the only mission with no traceable record of its
own work. A reader cannot see what was considered and dropped, only the
decisions that survived.

### Mission 003 — foundation

The reviewable baseline: repository skeleton and CI workflow, typed
configuration, error codes, logging, password hashing, ORM models with twelve
approved migrations, a storage adapter with a filesystem implementation, an
identity policy, an API shell, and a React + TypeScript status page.

The first commit contains no application logic by design. Every later mission
builds on these tables and never rewrites them; migrations 0013 to 0018 only
widen vocabularies and add new tables.

### Mission 004 — live database and operations

The system was connected to a real PostgreSQL 16.10 + PostGIS instance on a
machine with no Docker, using portable binaries. The integration suite runs
against the live database. Region and dataset catalogue read endpoints apply the
licence gate from the first request. The operations runbook, ownership map and
setup guide were written.

Closed: storage path handling, offline reset, the permission matrix (12 actions
× 4 roles, default deny proven at the API boundary), and a scan that no
filesystem path or storage key appears in a response.

### Mission 005 — application interface and sessions

Login, logout, session expiry, CSRF on state changes, and an authenticated
dashboard with catalogue and region browsing. The session token lives only in an
`HttpOnly` cookie; logout revokes it on the server; unknown email and wrong
password give the same response, so account existence does not leak.

Eight register tasks closed with tests or a live check. The interface is a
scientific catalogue, not a dashboard of invented numbers: missing values render
as `Unavailable`.

### Mission 006 — licence review and curation

The curator workflow: review, validate, and publish a dataset. A licence is
reviewed as five permissions, not one boolean. The synthetic fixture licence
`SYNTH-ASTER-VALE-1.0` allows internal view only; four actions are denied.

Also the accessibility baseline: axe-core reports 0 violations on seven sections
in two themes and three engines, and five contrast failures were found and fixed
before that result was recorded.

Limitation carried to the end: no human screen-reader session was run.

### Mission 007 — map workspace

MapLibre draws only a published, permitted, EPSG:4326 layer. No basemap provider
is contacted; the background is neutral with a generated graticule. The browser
check fails on any request to a host other than `127.0.0.1`, which proves that
rule rather than asserting it.

Closed: layer discovery through the licence gate, toggles, opacity, ordering,
cursor/zoom/scale readouts, two themes, three engines. Open: PMTiles eligibility
on a real layer (V-11) and the STAC raster extension (V-13).

### Mission 008 — source qualification

Seven boundary candidates were assessed from provider pages and APIs. Results:
geoBoundaries is the preferred candidate, conditional; World Bank is the
alternative; OCHA/HDX is qualified by licence but blocked by the ADM-01 ruling;
SoB is paid and forbids reproduction; GADM is rejected (non-commercial, no
redistribution); GAUL is rejected or incomplete.

**No dataset was approved. No data was downloaded.** This is the correct outcome:
the mission's value is that it did not manufacture permission.

### Mission 009 — ingestion architecture

A file becomes a catalogue record through discovery, acquisition (SHA-256,
bronze key), integrity re-check, validation, and normalisation. Rules enforced in
code: synthetic fixtures only, no downloads, no licence approval, no silent CRS
assignment, bronze is write-once, and registration writes draft rows only.

65 new backend tests (203 total at the time), five thousand features through the
whole pipeline. Open: a real dataset still needs the licence decision and the
R1 ruling.

### Mission 010 — interoperability

Everything here was measured against files this project did not write, compared
with GDAL 3.12.2 through rasterio and with tifffile. Four real gaps were found
and fixed by those foreign files: SubIFD overviews, mask IFDs, empty NODATA and
RATIONAL tags. Two COG disagreements with rio-cogeo are recorded, not hidden.

GDAL and rasterio were evaluated and not adopted (ADR-011), with four named
triggers that would change the decision. Measured cost: rasterio 94.8 MiB
installed, 988 ms cold import.

### Mission 011 — raster pixel access

The platform learned to read pixels, not just headers. The own decoder agrees
with GDAL on every file it can decode. Windows read only the blocks they
overlap, locally and over HTTP with byte ranges.

Four defects were found by the new work and fixed: `PlanarConfiguration` 2,
sparse blocks, extended (PostGIS) WKB dimension flags, and a synthetic GeoPackage
that wrote extended WKB where the standard requires ISO. Open: mask application,
BigTIFF, JPEG-family compression, HTTP robustness.

### Mission 012 — Rust accelerator

A PyO3 kernel for window statistics, verified against NumPy on eight data types:
counts, minimum and maximum exact; mean, deviation, sums within 1e-9 relative
(worst measured 2e-16). Three defects were found, two of them in behaviour:
NoData was selected by the mask complement, and infinity became NaN in the
compensated sum. Both are fixed and pinned by tests.

Performance is mixed and reported as such: 1.6× slower at 4 096 elements,
1.3–1.7× faster above 65 536. Decision: opt-in, NumPy stays default, because a
single window is decode-bound and the toolchain cost applies everywhere.

### Mission 013 — processing pipeline

One path from a queued job to a derived product: block-aligned windows, a memory
budget, per-window cancellation, temporary file → derived key → read-back
validation, and product plus lineage plus job success in one transaction. Worker
claims with `FOR UPDATE SKIP LOCKED`; stale locks recovered; retries do not
duplicate outputs.

The first implementation read 384 MB for a 48 MB file because a square window
re-decoded every full-width strip. Aligning windows to the source block grid
removed the amplification; the recorded numbers are after the fix.

Three defects fixed: writer strip consistency, retrying deterministic faults, and
a stale-session duplicate transition.

### Mission 014 — version integration

Adoption of a derived product into a draft version, with checksum, size, TIFF
structure, pixels, CRS, NoData and lineage checks. 25 stable `DERIVED_` rules
with five verdicts; missing CRS is never inferred and nothing is repaired.
Published versions cannot be changed: the service refuses and the database
refuses through triggers.

Independent check: Rasterio 1.5.2 / GDAL 3.12.2 read five writer outputs with
zero pixel or metadata disagreements, and the TERRAMAP reader read files written
by Rasterio. Load: 14 jobs at the configured limit of 2, 21.2 jobs/s, p95 0.124 s.

Four defects fixed, including one that mattered: historical findings blocked
publishing, so a corrected version stayed blocked until it checked the latest run.

### Mission 015 — vector processing

PostGIS becomes the only geometry engine: staging copies with checksum checks, a
separate validation and repair step, bound property names, explicit measurement
mode and unit, and layers that point at the asset they render. Migration 0017
and 0018.

The Aster Vale demonstration: 5 sources, 5 PostGIS jobs, 5 adopted products,
version `demo-0001` published, 9 layers in MapLibre. The browser check records
toggles, opacity, ordering, feature inspection, 0 axe violations and no external
request.

Honest negative result: at 100 000 features the intersects join hit the 5 s
timeout and was refused. The mission recorded the refusal instead of raising the
limit. V-10 stayed partial.

### Mission 016 — performance and scalable delivery

Root cause of the Mission 015 timeout: `vector_source_feature` had no planner
statistics after bulk staging, and the join had no explicit box prefilter. With
statistics the count runs in 9.3 ms on a GiST nested loop; a controlled copy
without `ANALYZE` took about 2 790 ms. Fixed with `ANALYZE` after staging,
`geom && …`, a reported candidate count and a candidate budget.

| Features | Join p95 | Tile p95 | Attribute p95 | Staging |
| ---: | ---: | ---: | ---: | ---: |
| 100 000 | 154 ms | 155 ms | 172 ms | 48.9 s |
| 200 000 | 305 ms | 195 ms | 332 ms | 108.4 s |
| 500 000 | 482 ms | 214 ms | 733 ms | 280.7 s (753 MB peak) |

Delivery: PostGIS renders MVT on request with one bounded statement per tile.
The backend chooses the delivery mode; tiles are display copies; the
authoritative record stays in PostGIS and is opened by `feature_ref`. Internal
tiles are `private, no-store`; a public immutable layer would get a version-bound
ETag and 304. PMTiles is deferred with ADR-018 for three stated reasons.

Three defects were found by doing the work: missing statistics, a relative tile
URL that MapLibre cannot parse in its worker, and an empty tile returned as 204
(which MapLibre reports as a load error) instead of 404.

Result: 12 layers, 0 axe violations, 0 failed tile requests, keyboard selection
of features in a text list.

---

## 4. Cross-mission evaluation

### What is strong

1. **Evidence discipline.** Every claim names a test, a script output or a browser
   run. Where a claim cannot be made, the document says so. The register records
   188 V-IDs with a status and a citation.
2. **Negative results are kept.** The 100 000-feature timeout, Rust being slower
   on small arrays, the 384 MB read amplification, the GADM rejection, the
   unresolved HDX `isopen` flag, and the two COG disagreements are all in the
   record. This is the single best property of the programme.
3. **Gates hold under pressure.** Default-deny licensing, draft-only registration,
   immutable published versions, bronze write-once, and licence-gated tiles were
   never weakened to make a demonstration work. The synthetic licence is why the
   demo is internal-only — a weaker team would have "fixed" the licence.
4. **Foreign-file testing.** Missions 010, 011, 012 and 014 test against files and
   readers the project did not write. That is what found the real defects.
5. **Reproducibility.** Benchmarks record machine, versions, settings, method and
   ceilings, and the scripts are in the repository.

### What is weak

1. **Missions 009 to 016 are uncommitted.** The last commit is Mission 008. The
   working tree has 164 entries: 131 untracked and 33 modified. A reviewer cannot
   diff these missions against a baseline, and a lost working tree loses eight
   missions. This is the largest risk in the programme.
2. **CI was never executed.** `.github/workflows/ci.yml` includes the suites, but
   every recorded result is local. The workflow is unproven.
3. **One machine, one operator.** Every timing comes from one Windows 11 machine
   with 8 CPUs and a local database. No concurrent-load test exists for the
   vector path; Mission 014's load test covers the raster worker only.
4. **No human accessibility audit.** axe reports 0 violations, but no
   screen-reader session was run for any mission. The map canvas is pointer-first;
   Mission 016 adds a keyboard list, which narrows but does not close the gap.
5. **Mission 002 has no record.** The ADRs survive; the reasoning that produced
   them does not.
6. **The 200 000-feature threshold is still a configuration value.** Mission 016
   measured past it, but did not change it. That is defensible; it is also a
   decision that now needs an owner.
7. **Synthetic-only means the hard parts are untested.** Real CRS mixtures,
   vertical datums, invalid geometry at scale, and real licence edge cases are
   exactly what the synthetic fixtures cannot contain.
8. **The README is stale.** It still says "Database migrations (15)", "Datasets,
   layers, tiling: not started", and describes Mission 003. A new reader is
   misled by the first file they open.

### Recurring pattern worth noting

Each mission that wrote a test against something external found two to four real
defects. Missions that only extended their own code found fewer. The programme's
quality comes from contact with foreign inputs, not from process.

---

## 5. Open items and risk

| Item | State | Risk |
| --- | --- | --- |
| Uncommitted Missions 009–016 | Open | High |
| CI never run | Open | High |
| Real dataset and licence approval | Open (V-01 partial, V-03 to V-08) | High, blocking any production use |
| Screen-reader audit | Open | Medium |
| Vector concurrency and load | V-203 open | Medium |
| Storage parity (S3/MinIO) | V-09 open | Medium |
| PMTiles delivery | V-204 open, ADR-018 defers it | Low |
| Antimeridian tiles | Not handled | Low for Khulna |
| STAC generation | V-12, V-13 open | Low |
| README accuracy | Stale | Low, but first impression |

The programme is technically sound and legally blocked. That is the correct state:
the blockers are a licence decision and a boundary ruling, not code.

---

## 6. Recommended next steps, in order

1. Commit Missions 009 to 016 in reviewable slices, so the work has a baseline.
2. Run the CI workflow once on a runner and record the result.
3. Update `README.md` to match the system that exists.
4. Write the missing Mission 002 record, or state in the register that the ADRs
   are its only output.
5. Obtain the licence decision (V-01) and the ADM-01 ruling (V-03). Every real
   dataset depends on both.
6. Run one human accessibility session on the map and feature list.
7. Measure the vector path under concurrency before any claim about users.

---

## 7. How to audit this review

| Claim | Where to check |
| --- | --- |
| Test counts | `docs/quality/mission-016-report.md`; rerun `pytest` and `vitest` |
| Benchmark numbers | `docs/quality/mission-016-bench.json`, `-plans.json` |
| Licences and sources | `docs/source-qualification.md`, `docs/licence-review.md` |
| Register statuses | `docs/verification-tasks.md` |
| Decisions | `docs/adr/ADR-001` to `ADR-018` |
| Browser evidence | `docs/quality/mission-015-browser.json`, `mission-016-browser.json`, PNG screenshots |
| Git state | `git log` and `git status` |
| Limits | each mission report's final sections; V-203, V-204 |

Every mission report is in `docs/quality/mission-0NN-report.md` from 012 onward;
Missions 001 to 011 are recorded in the register and in their design documents,
not in per-mission reports. That difference is itself a documentation gap.
