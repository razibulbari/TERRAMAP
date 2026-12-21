# TERRAMAP — Operations: database and storage

Mission 004 status. The local development database is a portable PostgreSQL 16.10
with PostGIS 3.4.2, bound to `127.0.0.1` only.

## 1. Verified environment

| Item | Value |
|---|---|
| PostgreSQL | 16.10 (Visual C++ build 1944, 64-bit) |
| PostGIS | 3.4.2 |
| GEOS | 3.12.1 |
| PROJ | 8.2.1 |
| Schema head | `0014` |
| Tables | 36 (34 application tables + `spatial_ref_sys` + `alembic_version`) |
| Triggers | `trg_audit_log_immutable`, `trg_bronze_asset_guard`, `trg_layer_pmtiles_guard` |
| Indexes | 73 |
| Constraints | 113 |

## 2. Migration lifecycle (tested 2026-12-12)

1. `alembic upgrade head` on an empty database: all 14 revisions apply, head `0014`.
2. `alembic downgrade base`: all revisions reverse cleanly. Two tables remain:
   `spatial_ref_sys` (PostGIS-owned) and `alembic_version`.
3. `alembic upgrade head` again: returns to `0014`.

Revisions `0013` and `0014` (Missions 009 and 010) are forward migrations only on
a live database: they widen the `validation_report.rule_code` vocabulary. `0014`
keeps the known list and adds the pipeline namespace pattern, so a new rule in a
pipeline namespace does not need a migration, while a typo still fails the
application test suite. Test cleanup that must delete a bronze asset row switches
`session_replication_role` to `replica` inside one transaction; the trigger is
restored at the end of that transaction.

Extensions are never dropped by a downgrade. This is deliberate.

## 3. Backup procedure

A database dump alone is **not** a TERRAMAP backup. A valid set contains the
dump, the storage tree for `bronze/ silver/ derived/ tiles/ stac/`, and a
manifest with checksums.

```bash
# 1. Quiesce writes (stop the API and worker)
# 2. Storage snapshot, excluding the rebuildable cache
find data -type f -not -path '*/cache/*' -print0 | xargs -0 sha256sum > storage-manifest.txt
# 3. Database dump
pg_dump -Fc -f terramap.dump "$DATABASE_URL"
# 4. Restore drill into a scratch database, then compare row counts
createdb terramap_restore
pg_restore -d terramap_restore terramap.dump
```

Verified on 2026-12-12: dump 88 kB, restore exit 0, row counts matched for
`region` (17), `dataset` (4), `dataset_version` (4), `license` (9),
`license_permission` (45), `settings` (4).

## 4. Retention (proposed, needs approval)

| Item | Proposed retention |
|---|---|
| Daily backup set | 14 days |
| Weekly backup set | 8 weeks |
| Quarterly backup set | 2 years |
| `audit_log` | Never deleted; monthly partitions when volume needs it |
| `cache/` | Evicted by age and size; never backed up |

`audit_log` is currently a single table. Monthly partitioning is still open.

## 5. Restore test schedule

Run a restore drill at least monthly, and before every release. Record the
date, the dump size, and the row-count comparison result. A failed drill is a
release blocker.

## 6. Local portable instance (development only)

The Mission 004 machine had no Docker and no installed PostgreSQL. A portable
instance was extracted into the system temp folder, initialised with trust
authentication, and bound to localhost. It is not a production pattern.

```bash
# start
pgsql/bin/pg_ctl -D data -o "-p 55432 -c listen_addresses=127.0.0.1" -l server.log start
# stop
pgsql/bin/pg_ctl -D data stop
```

Trust authentication is acceptable only because the server listens on
loopback and holds no production data.

## 7. Running the application (Mission 005)

Two processes, both bound to loopback:

```bash
# API on 127.0.0.1:8000
cd backend
TERRAMAP_DATABASE_URL="postgresql+psycopg://terramap@127.0.0.1:55432/terramap" \
  ../.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Web client on 127.0.0.1:5173 (Vite proxies /api/v1 to the API)
cd frontend
npm install
npm run dev
```

Frontend checks: `npm run typecheck`, `npm run test`, `npm run build`.

### Local accounts

The API's bootstrap flag is `false`, so accounts are created with the
development utility. It refuses to run unless the environment is `local`.

```bash
cd backend
export TERRAMAP_DATABASE_URL="postgresql+psycopg://terramap@127.0.0.1:55432/terramap"
../.venv/Scripts/python scripts/dev_user.py \
  --email analyst@terramap.local --roles viewer,curator
```

The password is read from the terminal, or from stdin with `--password-stdin`
for scripted local setup. No password is echoed or logged.

### Synthetic fixture (local only)

```bash
cd backend
export TERRAMAP_DATABASE_URL="postgresql+psycopg://terramap@127.0.0.1:55432/terramap"
../.venv/Scripts/python -m app.seed --dev-fixture
```

Creates `syn-01-dev-fixture` with its own licence `SYNTH-DEV-FIXTURE-1.0`.
The function refuses to run unless `TERRAMAP_ENVIRONMENT=local`. The record says
SYNTHETIC in its title, description, publisher and licence name. It has no
geometry and no assets.

The same command also creates the map fixture:

- `syn-02-map-fixture`, version `map-0001`, EPSG:4326, licence
  `SYNTH-DEV-FIXTURE-1.0`, version starts as `draft`;
- layer `syn-demo-grid`, `tile_mode = dynamic`, published, with a legend;
- a 5 x 5 grid between 0 and 1 degrees, generated by the API, not stored.

The map fixture is hidden until a curator validates and publishes `map-0001`:

```bash
curl -X POST -b cookies.txt -H "X-CSRF-Token: $CSRF" \
  http://127.0.0.1:8000/api/v1/curation/datasets/syn-02-map-fixture/versions/map-0001/validate
curl -X POST -b cookies.txt -H "X-CSRF-Token: $CSRF" \
  http://127.0.0.1:8000/api/v1/curation/datasets/syn-02-map-fixture/versions/map-0001/publish
```

Then check the discovery endpoint:

```bash
curl -s -b cookies.txt http://127.0.0.1:8000/api/v1/layers | python -m json.tool
```

Outside `TERRAMAP_ENVIRONMENT=local` the data route answers
`SYNTHETIC_LOCAL_ONLY`, so a synthetic grid cannot appear in a deployed site.

### Map layer discovery

`GET /api/v1/layers` lists published layers that the caller may see. It applies
the same licence gate as the catalogue, so an anonymous visitor sees only layers
whose licence allows `public_view`. `GET /api/v1/layers/{slug}/data` serves the
GeoJSON document for a dynamic vector layer only.

A layer is listed even when it cannot be drawn, with `renderable: false` and a
reason code. The client shows the reason instead of drawing a placeholder.

Browser check for the map (needs both servers and a published fixture):

```bash
cd frontend
node scripts/check-map.mjs
```

It writes `docs/quality/mission-007-map-browsers.json` and, for Chromium, the
screenshots 15 to 17.

### Curation workflow

1. `POST /api/v1/curation/licences/{code}/review` with a note of at least 10
   characters. Approving records the review; it grants nothing.
2. `PUT /api/v1/curation/licences/{code}/permissions/{action}` one action at a
   time. `public_download` needs `public_view`; `redistribution` needs
   `public_download`.
3. `POST /api/v1/curation/datasets/{slug}/versions/{label}/validate` runs the
   gates and writes `validation_report` rows.
4. `POST /api/v1/curation/datasets/{slug}/versions/{label}/publish` needs a
   `validated` version and an approved licence, else 409.

Every call is curator-only and needs the CSRF header (see below).

### CSRF protection

State-changing requests send `X-CSRF-Token`, which must equal the readable
`terramap_csrf` cookie that login sets. A mismatch is `403 CSRF_FAILED` and the
session is untouched. The token grants no authority; it only proves the request
came from the page.

### Session behaviour

The session is an opaque random token in an `HttpOnly`, `SameSite=Lax` cookie
named `terramap_session`, valid for 720 minutes by default. `Secure` is added
outside the local environment. Signing out revokes the token on the server, so
replaying the cookie returns 401. Login commits the session before the response
returns so immediate authenticated reads see it (Mission 023 fix).

## 8. Docker Compose build and Mission 023 raster verification

- **Frontend clean build:** `frontend/.dockerignore` excludes host
  `node_modules`, `dist`, coverage and local caches; the Dockerfile sets
  `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`, disables npm audit/fund and uses a
  BuildKit npm cache mount. Without `.dockerignore`, the Docker context included
  host `node_modules` and `npm ci` stalled (the Mission 022 carry-forward issue).
- **Build and start:** `docker compose build backend frontend` and
  `docker compose up -d --no-build`. Existing worker/migrate images run
  unchanged code paths; migration head stays `0019`.
- **Health checks:** `docker compose ps`; frontend root
  `http://127.0.0.1:5173/`; proxy health/ready
  `http://127.0.0.1:5173/api/v1/health` and `/api/v1/ready`; container alembic
  current/heads = `0019 (head)`.
- **Synthetic demo seed/reset (local only):** from the Compose backend container,
  `python -m scripts.mission023_demo --reset --report /tmp/mission-023-demo.json`.
  It recreates only synthetic `syn-m023-*` layers and demo accounts; it never
  touches real data. The demo password comes from `TERRAMAP_DEMO_PASSWORD` in
  `.env` and is never printed or committed.
- **Docker smoke (disposable database):**
  `docker compose exec -T backend python scripts/mission023_docker_smoke.py --report /tmp/mission-023-docker-smoke.json`.
  It drops/recreates `terramap_m023_smoke`, migrates/seeds, runs the complete
  synthetic raster lifecycle and HTTP permission/cache checks, and writes JSON.
  Never point it at a database with data you need.
- **Browser check against Compose:** with the demo seeded, run
  `node scripts/check-raster.mjs` from `frontend/` (Playwright host dependencies).
  It signs in as the synthetic demo curator, checks all four raster layers,
  metadata, controls, render update, viewer read-only state, axe and console,
  and writes `docs/quality/mission-023-browser.json` plus screenshots. Expected
  tile-boundary 404s and the anonymous `/auth/me` 401 probe are classified
  separately from unexpected console errors.
- **Limits:** raster tile memory/cache/zoom settings are configuration
  (`TERRAMAP_RASTER_TILE_SIZE`, `TERRAMAP_RASTER_TILE_CACHE_MB`,
  `TERRAMAP_RASTER_TILE_MEMORY_BUDGET_MB`); see ADR-023 and the Mission 023
  report for measured synthetic ceilings and blocked real-data gates.

## 9. Mission 024 Docker build and temporal verification

- **Migration head:** `0020` (temporal metadata, `pilot_admission`,
  `temporal_process` job type, `temporal_table` derived kind). Upgrade,
  downgrade to `0019` and re-upgrade were verified on a disposable database
  (`terramap_m024_migrate`); run `alembic upgrade head` before starting the
  rebuilt stack.
- **Build and start:** `docker compose build backend worker migrate frontend`
  and `docker compose up -d --no-build`. Rebuild all four images after temporal
  changes: the worker imports all ORM model modules at startup so derived-product
  foreign keys resolve; the frontend image contains the temporal panel and
  accessibility/shared-rendering fixes. Final image IDs and health/HTTP records
  are in `docs/quality/mission-024-docker-build.json`.
- **Health checks:** `docker compose ps`; `http://127.0.0.1:5173/`,
  `http://127.0.0.1:5173/api/v1/health` and
  `http://127.0.0.1:8000/api/v1/ready` should answer 200. The worker has no
  Compose healthcheck; confirm it processed a temporal job or inspect its logs.
- **Synthetic demo seed/reset (local only):**
  `docker compose exec -T backend python -m scripts.mission024_demo --reset --report /tmp/mission-024-demo.json`
  (or from host `backend`: `.venv/Scripts/python.exe backend/scripts/mission024_demo.py`).
  It creates only synthetic `syn-24-land-cover` and `syn-24-continuous`
  versions/years 2021, 2022, 2024, 2025 (missing 2023), 8 layers under
  `SYNTH-M024-DEMO`; rerun cleans up (`removed_objects: 8`). Never point it at a
  database with real data you need. Demo password comes from
  `TERRAMAP_DEMO_PASSWORD` in `.env` and is never printed or committed.
- **Docker smoke (disposable database):**
  `docker compose exec -T backend python /app/scripts/mission024_docker_smoke.py --report /tmp/mission-024-docker-smoke.json`
  (use `MSYS2_ARG_CONV_EXCL='*'` in Git Bash for container paths starting `/`).
  It drops/recreates `terramap_m024_smoke`, migrates/seeds, runs the demo,
  discovery/date/gap checks, private tile headers, shared rendering, four
  temporal jobs, draft-only state, synthetic-only guard, ODbL unreviewed state
  and role permission checks. Never point it at a database with data you need.
  Copy the report out with `docker compose cp backend:/tmp/mission-024-docker-smoke.json docs/quality/`.
- **Browser check against Compose:** with the demo seeded and the stack healthy,
  run `node scripts/check-temporal.mjs` from `frontend/` (Playwright host
  dependencies and `.env` present). It signs in as the synthetic curator and
  checks timeline/gap display, explicit A/B comparison, shared rendering apply,
  UI job through worker, statistics/trend, viewer read-only, axe, external
  requests and console; it writes `docs/quality/mission-024-browser.json` and
  four screenshots. Expected tile-boundary 404s and the anonymous `/auth/me`
  401 probe are classified separately from unexpected console errors.
- **Governance settings:** `INGEST_SYNTHETIC_ONLY` stays active. Real-data
  pilot admission endpoints require curator/admin roles, CSRF and an approved
  licence/permission set; do not enable real ingestion without the explicit
  human approval process in `docs/quality/mission-024-khulna-ingestion-report.md`
  and ADR-024. Temporal analysis memory/result limits use the existing
  processing memory budget (`TERRAMAP_PROCESSING_MEMORY_BUDGET_MB`) and fixed
  median sample budget; impossible row widths are refused with
  `TEMPORAL_RESULT_LIMIT`.
- **Evidence:** `docs/quality/mission-024-{validation,bench,demo,demo-docker,docker-smoke,docker-build,browser}.json`
  and `docs/quality/mission-024-report.md`. The Khulna candidate and raw OSM
  snapshot stay outside the repository; only qualification/pending JSON records
  are committed.

## 10. Mission 025 controlled pilot workflow and acquisition operations

- **Curation UI/API:** licence detail shows structured evidence; curators can
  register a candidate from a JSON file (template download), inspect its nine
  technical checks and six readiness stages, request/approve/reject/revoke the
  candidate-bound admission, and create a MapLibre layer from a published
  EPSG:4326 vector version. All writes need curator/admin role and CSRF; a
  viewer remains read-only/denied.
- **Structured licence evidence:** `POST /api/v1/curation/licences/{code}/evidence`
  records citations and never changes review status or permissions. For ODbL
  1.0, prepared (unposted, unapproved) evidence is in
  `docs/quality/mission-025-odbl-evidence.json` with analysis in
  `docs/quality/mission-025-odbl-licence-review.md`.
- **Exact-byte ingestion:** only an approved admission bound to a qualified
  candidate permits a non-`SYNTH-` upload. Supply `pilot_admission_id` on
  `POST /api/v1/curation/ingestions`; the pipeline rechecks target, licence,
  permissions, SHA-256, size and bbox. Keep `INGEST_SYNTHETIC_ONLY` active.
- **Layer creation:** after validation/publication, call
  `POST /api/v1/curation/datasets/{slug}/versions/{label}/layers`; only a
  published EPSG:4326 vector version is accepted. It creates a style and
  published layer, stages through the existing vector path and serves
  on-demand MVT; draft versions are never exposed.
- **Acquisition:** `python backend/scripts/mission025_acquisition.py`
  regenerates the manifest and validation offline (no download). Gates stay
  denied until licence approval and authorised download configuration.
- **Full curator/operator runbook:** `docs/quality/mission-025-khulna-acquisition.md`;
  boundary status: `docs/quality/mission-025-khulna-boundary-sources.md`
  (blocked). No real Khulna row, asset, version, layer or approval exists.
- **Verification scripts:** `mission025_khulna_verify.py`,
  `mission025_vector_analysis.py` (synthetic only), `mission025_benchmark.py`
  (dry run, no DB writes). Outputs: `docs/quality/mission-025-*.json`.

## 11. Mission 026 acquisition, downloads and map export operations

- **Acquisition:** `python backend/scripts/mission026_acquire.py` (run with
  backend Python; network access required, raw data stored at
  `D:/Development/terramap-m026-data` outside Git) regenerates
  `docs/quality/mission-026-acquisition-record.json` and prepared payloads in
  `docs/quality/mission-026-candidates/`. It never registers, approves,
  ingests or publishes. Raw files remain unchanged outside the repository.
- **Downloads:** `GET /api/v1/assets/{id}/download?format=original|geojson|csv`.
  Requires effective `public_download` for a published version; do not grant
  it without the licence review process. Limits: `TERRAMAP_EXPORT_MAX_BYTES`
  (100 MB), `TERRAMAP_EXPORT_MAX_FEATURES` (50,000). Generated GeoTIFF is
  refused; original stored GeoTIFF bytes are downloadable with
  `format=original` when licensed.
- **Map export:** `POST /api/v1/map-exports/` with JSON title, layer slugs and
  bbox. Requires `public_download` on every requested published EPSG:4326
  vector layer; restricted layers return `403` with reasons. Limit
  `TERRAMAP_MAP_EXPORT_MAX_FEATURES` (20,000). Output is SVG; no basemap is
  contacted. Raster map export is not implemented.
- **Attribution:** generated from metadata; check catalogue/layer/feature
  responses and download/map-export headers. No hardcoded per-screen text.
- **Curator actions for a real dataset:** review licence and permissions,
  decide ODbL-1.0/CC-BY-3.0-IGO/Natural Earth rows explicitly, register the
  prepared candidate via `/temporal/pilot-candidates`, request and approve an
  exact-binding admission, ingest with `pilot_admission_id` and optional
  `source_url`, validate/publish, then create a layer. Until then all real
  candidates stay pending and non-downloadable.
- **Verification:** new integration tests
  `backend/tests/integration/test_mission026_exports.py`; full regression
  commands in `docs/quality/mission-026-report.md`.
