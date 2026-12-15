# Mission 017 — Repository Stabilization, CI Verification, GitHub Publication and Docker Readiness

Date: 2026-12-14. Status: Level 1 partial, Level 2 not achieved, Level 3 not achieved.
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
- No Docker runtime was available on the build machine, so the images were not
  built and the lifecycle was not executed. Level 2 is not claimed.

## 10. Docker lifecycle test results

In progress. The Windows features `Microsoft-Windows-Subsystem-Linux` and
`VirtualMachinePlatform` were enabled successfully; a reboot is required before
WSL2 and Docker Desktop can start. The Docker Desktop installer (577 MB) is
downloaded. On 2026-12-15 the installer was moved to
`D:/Development/Installers/DockerDesktopInstaller.exe` and the development
environment was relocated to D: (see
`docs/quality/development-environment-migration.md`). After the reboot,
install Docker Desktop with its installation and WSL data paths on D:, start
Docker Desktop, then run `docker compose up --build` and walk the 17 steps in
the mission. The images and Compose lifecycle have not yet been executed.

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

- Level 1 (development): partially. Clean checkout builds the backend and
  frontend; the Docker image was not built.
- Level 2 (integration): not achieved. Docker lifecycle and backup/restore
  evidence exists for the database and storage, but the containerized
  application lifecycle was not executed.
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

- GitHub repository destination and authorization (V-218).
- Docker runtime for image build and lifecycle verification (V-213).
- GitHub runner execution (V-207).
- Human screen-reader audit (V-32).
- Real datasets and licence approval (V-01 to V-08).
- PMTiles delivery (V-204), S3/MinIO adapters (V-09), STAC generation
  (V-12, V-13).

## 16. Register IDs

Closed: V-205, V-206, V-208, V-209, V-210, V-211, V-212, V-214, V-215.
Partial: V-216, V-217.
Open: V-207, V-213, V-218. V-01 to V-08, V-09, V-11, V-12, V-13, V-21,
V-32, V-77, V-203, V-204 remain unchanged.