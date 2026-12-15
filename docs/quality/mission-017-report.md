# Mission 017 — Repository Stabilization, CI Verification, GitHub Publication and Docker Readiness

Date: 2026-12-14. Updated: 2026-12-15. Status: Level 1 achieved, Level 2 achieved (Docker Compose, synthetic data), Level 3 not achieved.
Synthetic data only (Aster Vale). No real dataset, licence decision or
measurement beyond the synthetic scope.

## 1. Repository stabilization

- Branch: `main`, HEAD `b3992c3` ("docs: qualify boundary sources, record
  licence evidence, no approval").
- Working tree before this mission: 165 entries (132 untracked, 33 modified).
- After commit organisation: see `git log`. Missions 009–016 are committed in
  logical slices; no shared history was rewritten.
- Database migrations: head `0018` (`0018_vector_provenance_and_layer_asset`),
  18 files in `backend/migrations/versions/`.
- Tests: backend 449 passed, 12 skipped (unit + integration, `ci` environment);
  frontend 29 passed, typecheck and production build pass.
- Backend size: 22 256 lines of application code, 8 971 lines of tests.

## 2. Security and secret audit

- Scanned the working tree and git history for tokens, keys, passwords and
  session secrets.
- One committed-by-default credential was found and removed:
  `DEMO_PASSWORD_DEFAULT = "aster vale demo 1500"` in
  `backend/app/modules/vector/demo.py` and the matching fallback in
  `frontend/scripts/check-demo.mjs`. The demonstration now requires
  `TERRAMAP_DEMO_PASSWORD` or prints a one-time generated password.
- `backend/data/` (storage root) is now ignored; it held 3.1 MB of synthetic
  bronze and derived objects and was never meant to be committed.
- `.env` and `.env.*` are ignored; `.env.example` holds placeholders only and
  gained a `TERRAMAP_DEMO_PASSWORD=` entry.
- No other secret, token or private key was found in the tree or history.
- No credential was published.

## 3. CI execution

- Workflow: `.github/workflows/ci.yml` (backend, migrations, rust, writer-interop,
  frontend).
- Local equivalent run with `TERRAMAP_ENVIRONMENT=ci`,
  `TERRAMAP_SESSION_SECRET=ci-session-secret-not-production`, PostgreSQL 16.10 +
  PostGIS 3.7.0:
  - backend unit tests: 449 passed, 12 skipped (rasterio and OGC sample absent).
  - integration tests: pass (included in the 449 above when run with a database).
  - frontend: 29 passed, typecheck and build pass.
- The workflow was executed on a GitHub runner: run 49257912138 (commit 6fe603f)
  concluded `success` for all five jobs (backend, migrations, rust,
  writer-interop, frontend). The workflow file was extended with a vector
  concurrency smoke step.

## 4. README and documentation

- `README.md` rewritten to describe the current application, stack, Docker
  setup, testing and limitations.
- `docs/capability-matrix.md` added.
- `docs/mission-002-reconstruction.md` added (reconstructed, uncertainty
  marked).
- `docs/verification-tasks.md` header updated to Mission 017; section O added
  (V-205 … V-218).

## 5. Mission 002 reconstruction

See `docs/mission-002-reconstruction.md`. The ADR set ADR-001 to ADR-010 is
the only surviving artifact. Dates, authors and the exact mission boundary are
unknown and are marked as such.

## 6. Vector concurrency

Evidence: `docs/quality/mission-017-concurrency.json`.
Dataset: 50 000 synthetic points near 20° E 60° N plus 16 zones. Operations:
attribute query, bounding-box query, page retrieval, intersects join, MVT render.

| Users | Ops | Throughput (ops/s) | Errors | Attribute p95 (ms) | Bbox p95 (ms) | Join p95 (ms) | Tile p95 (ms) |
|---|---|---|---|---|---|---|---|
| 1 | 171 | 8.49 | 0 | 323.46 | 13.90 | 209.05 | 217.00 |
| 2 | 291 | 14.50 | 0 | 252.04 | 16.90 | 243.93 | 200.40 |
| 4 | 390 | 19.36 | 0 | 456.48 | 18.39 | 352.76 | 368.88 |
| 8 | 629 | 30.87 | 0 | 920.99 | 18.22 | 451.99 | 702.29 |

- Cache hit ratio 0.999–1.000; no temporary disk use; no lock waits.
- Peak connections 11 → 20; peak active 3 → 12.
- PostgreSQL working set 280 MB → 592 MB across the run.
- Staging 50 000 features: 13.98 s; validation: 0.56 s.

## 7. V-10 reassessment

The single universal 200 000-feature threshold is replaced by per-operation
limits:

| Operation | p95 at 50 000 features, 1 user | Limit |
|---|---|---|
| Direct GeoJSON delivery (page) | 195.53 ms | 5 000 rows per request |
| MVT tile | 217.00 ms | 20 000 features per tile (truncate) |
| Feature detail | 195.53 ms | single record |
| Attribute filter | 323.46 ms | 5 000 rows per request |
| Spatial join | 209.05 ms | 5 000 rows per request |
| Bounding-box query | 13.90 ms | unchanged |

At 8 users the attribute filter reaches 920.99 ms p95 and the tile 702.29 ms
p95; both stay under the 5 s guard. The 200 000-feature configured value
remains the staging threshold; V-203 still tracks the 500 000-feature attribute
path and staging memory.

## 8. Accessibility

- Automated axe scan on the demo workspace: 0 violations (Chromium 160,
  `frontend/scripts/check-demo.mjs`).
- Keyboard selection, toggles, opacity and reorder were exercised by the same
  script.
- A human screen-reader audit was not performed (V-32 remains open).

## 9. Docker architecture and implementation

Files added: `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`,
`docker-compose.yml`, `docker-compose.dev.yml`, `.dockerignore`,
`backend/.dockerignore`.

- Services: `db` (PostGIS 16-3.4), `backend`, `worker`, `frontend`.
- Multi-stage builds, non-root user in the backend image, health checks,
  named volumes for database and storage, environment-based configuration,
  loopback-only published ports.
- No Docker runtime was available when these files were authored. On
  2026-12-15 Docker Desktop was installed on D: and the images and Compose
  lifecycle were built and verified; see section 10. Three defects were found
  and fixed there.

## 10. Docker lifecycle test results

Date: 2026-12-15. Status: passed, with the limitation in step 18.

Environment:

- Docker Desktop 4.102.0, Docker Engine 29.10.1, Docker Compose v5.8.1.
- Installer: `D:/Development/Installers/DockerDesktopInstaller.exe` (SHA-256
  `2316010B90643B9B762B57BB3B1711994A1B508478513D24CB63D6B24A9E2862`).
- Application directory: `D:/Development/Tools/Docker` (3.2 GB).
- Docker data: `D:\Docker\wsl\disk\docker_data.vhdx` and
  `D:\Docker\wsl\main\ext4.vhdx`. No VHDX file exists under
  `C:\Users\Kitsune\AppData\Local\Docker`.
- Commands ran from `D:/Development/TERRAMAP` with an ignored local `.env`
  that holds generated session and demo secrets.

| # | Check | Result |
|---|---|---|
| 1 | `docker version` | Client and server 29.10.1 |
| 2 | `docker compose version` | v5.8.1 |
| 3 | `docker compose config` (main and dev override) | valid |
| 4 | `docker compose up --build -d` on empty volumes | all images built; db from `postgis/postgis:16-3.4` |
| 5 | One-shot `migrate` service on a fresh database | waited for database, applied 0001 to 0018, exit 0 |
| 6 | Service health | `db`, `backend`, `frontend` healthy; `worker` running; `migrate` exited 0 |
| 7 | `GET /api/v1/health` | `{"status":"ok"}` |
| 8 | `GET /api/v1/ready` | db, storage, cache and range self-test true; status `ready` |
| 9 | `GET /api/v1/version` | app 0.1.0, environment local, API `/api/v1` |
| 10 | Frontend `http://127.0.0.1:5173/` and `/api/v1/health` through nginx | HTTP 200; `{"status":"ok"}` |
| 11 | Reference seed `python -m app.seed` | crs=4, license=9, publisher=4, region=17, dataset=4, dataset_version=4, settings=4 |
| 12 | Storage self-test `python -m app.cli check-storage` | byte-range self-test ok |
| 13 | PostGIS checks | PostGIS 3.4.3; EPSG:4326 present; 0.01 degree at 60 N measures 558.0 m |
| 14 | Backup and restore | dump 725,570 bytes restored into `terramap_restore`; table counts, lineage, derived products, 13 storage objects (6,169,792 bytes) and manifest SHA-256 `18629e1e...` equal |
| 15 | Docker Desktop restart | engine ready; containers restarted automatically; dataset=4, license=9, alembic=0018 and `/api/v1/ready` still present |
| 16 | Storage location | VHDX files remain on D: after restart; no VHDX on C: |
| 17 | Logs | no worker crashes after the fixes below |
| 18 | Mission 016 demo builder in the container | failed: `ADOPTION_CONFLICT` because intersection and difference outputs are byte-identical under PostGIS 3.4.3/GEOS 3.9 |

Defects found and fixed during the lifecycle run:

- `backend/Dockerfile`: `/data` is now created and owned by `terramap` in the
  runtime image. Without this, a fresh named volume was root-owned and the
  backend could not create `bronze/`.
- `docker-compose.yml`: added a one-shot `migrate` service with a database wait
  loop. `backend` and `worker` now start only after migrations complete. This
  fixes the worker crash loop on a fresh database and the race with database
  initialization.
- `docker-compose.yml`: the worker disables the image HTTP health check,
  because the worker does not serve HTTP.

Limitation: the Mission 016 demonstration fixture calls `adopt_product` for
both `intersection` and `difference`; on PostGIS 3.4.3 the two results have the
same bytes, and the asset checksum constraint correctly refuses the duplicate.
The reference seed, PostGIS operations, API, storage and backup checks passed.
The demo fixture needs a geometry/schema adjustment for the PostGIS 3.4 target;
it is tracked as follow-up work, not part of the Docker lifecycle.

## 11. Backup and restore

Evidence: `docs/quality/` fingerprints `fp-source.json` and `fp-restore.json`.

- Source database: `terramap_demo17` (fresh init, head `0018`), 12 layers,
  13 stored objects, 6.0 MB storage.
- `pg_dump -Fc` produced a 718 KB archive; `pg_restore` into
  `terramap_restore17` took 4.3 s.
- Comparison: all table counts equal (dataset 5, dataset_version 5, asset 13,
  layer 12, job 5, derived_product 5, vector_source 8, vector_source_feature
  20 211, validation_report 231, audit_log 23, user_account 2), lineage equal,
  derived products equal, layer metadata equal, storage manifest identical
  (13 objects, 6 169 779 bytes), 6 tile digests identical across source and
  restore.
- The primary development database was not overwritten.

## 12. Production readiness assessment

- Level 1 (development): achieved. Clean checkout builds the backend,
  frontend and Docker images on this machine.
- Level 2 (integration): achieved for the single-host Docker Compose stack on
  synthetic data. Build, migrations, health checks, seed, PostGIS checks,
  frontend proxy, backup/restore and restart persistence passed on
  2026-12-15.
- Level 3 (production): not achieved. Missing: hardened image pinning and
  scanning, secret management beyond env files, operational monitoring,
  tested backup and recovery on the real deployment target, resource limits,
  deployment and rollback procedures, security review. These are reported as
  blockers, not marked complete.

## 13. GitHub publication

Published to https://github.com/razibulbari/TERRAMAP (branch `main`). Thirteen
commits (Missions 009–017) were pushed after merging the repository's initial
commit with `--allow-unrelated-histories`. The remote is configured as `origin`.
No force-push was used.

## 14. GitHub Actions execution results

Executed on a GitHub runner. Run 49257912138 (commit 6fe603f) completed with
conclusion `success`: backend, migrations, rust, writer-interop and frontend
jobs all passed. Earlier run 49257173778 failed in the backend unit-test step
because the job ran the full suite without a database; fixed by restricting the
backend job to `-m "not integration"` and re-pushing.
https://github.com/razibulbari/TERRAMAP/actions/runs/49257912138

## 15. Remaining blockers and deferred work

- Mission 016 demo fixture collision on PostGIS 3.4.3 (see section 10).
- Human screen-reader audit (V-32).
- Real datasets and licence approval (V-01 to V-08).
- PMTiles delivery (V-204), S3/MinIO adapters (V-09), STAC generation
  (V-12, V-13).

## 16. Register IDs

Closed: V-205, V-206, V-207, V-208, V-209, V-210, V-211, V-212, V-213,
V-214, V-215, V-217, V-218.
Partial: V-216.
Open: V-01 to V-08, V-09, V-11, V-12, V-13, V-21, V-32, V-77, V-203, V-204.