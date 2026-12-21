# TERRAMAP

Scientific GIS and spatial analysis platform. Current demonstration data is the
synthetic **Aster Vale** dataset (a fictional 4 km × 4 km area at 20° E,
60° N). TERRAMAP does not ship with real geographic data, and no real dataset
has been approved or ingested for use. Mission 020 inspected real files for five
candidates and gave overall verdict **B**: ESA WorldCover is technically valid
and suitable only for broad internal land-cover context, Copernicus DEM tiles
are horizontally valid only, and no Khulna boundary is qualified. All use
permissions remain denied. See `docs/quality/mission-020-report.md`.

Mission 026 acquired seven freely reusable Khulna/Bangladesh candidate
sources (OpenStreetMap, geoBoundaries, Natural Earth) into storage outside
Git, implemented metadata-derived attribution, licence-gated asset downloads
and SVG map export, and made catalogue download availability explicit. No
real dataset was approved, ingested, published or made exportable; ODbL-1.0,
CC-BY-3.0-IGO and the Natural Earth licence rows stay `unreviewed`. See
`docs/quality/mission-026-report.md` and `docs/exports-and-attribution.md`.

## Architecture

TERRAMAP is a modular monolith:

- **FastAPI** backend with typed configuration, error codes, structured logging
  and opaque session tokens.
- **PostgreSQL 16 + PostGIS 3.4** as the authoritative geometry engine. All
  spatial operations run in the database; no other geometry engine exists.
- **Filesystem storage** behind an object-storage abstraction (`bronze/`,
  `silver/`, `derived/`, `tiles/`, `stac/`, `logs/`, `cache/`). Bronze is
  write-once and immutable.
- **React + TypeScript** frontend with MapLibre GL for vector tiles.
- **Background worker** that claims jobs from the same PostgreSQL table
  (`FOR UPDATE SKIP LOCKED`), so several workers can run without a separate
  queue.
- **Optional Rust accelerator** (PyO3) for window statistics. Off by default;
  a missing extension is an error, never a silent fallback.

## Current capabilities

See `docs/capability-matrix.md` for the full matrix. In short:

- Implemented and verified: authentication, catalogue and region browsing,
  licence-gated layer discovery, raster processing pipeline with derived
  products and adoption, vector processing on PostGIS (staging, validation,
  repair, queries, joins, jobs, provenance), on-demand MVT vector tiles, the
  synthetic Aster Vale demonstration map, a geospatial correctness baseline
  (analytic vector/raster tests, explicit tolerances; see
  `docs/quality/mission-018-report.md`), and a source qualification gate model
  with a 34-source evidence manifest and reproducible real-file inspection
  (`docs/quality/mission-019-report.md`, `docs/quality/mission-020-report.md`).
  Missions 022–025 add raster delivery, temporal discovery/analysis, and a
  controlled real-data pilot workflow (structured licence evidence, candidate
  and readiness checks, exact-binding admission/ingestion provenance, curator
  map-layer creation and an offline acquisition manifest). Mission 025
  synthetic workflow tests and Khulna technical qualification pass; real
  Khulna remains unregistered, unapproved and un-ingested
  (`docs/quality/mission-025-report.md`). Mission 026 adds licence-gated
  original/GeoJSON/CSV downloads, SVG map export of permitted vector layers,
  metadata-derived attribution across catalogue/layers/features/exports and
  explicit availability states (`docs/quality/mission-026-report.md`).
- Deferred: PMTiles archive delivery (ADR-018), S3/MinIO storage adapters,
  STAC generation, rasterio/GDAL adoption.
- Blocked: real datasets and licence approval (V-01 to V-08). Mission 020
  found no qualified Khulna boundary, qualified only WorldCover for narrow
  internal context and Copernicus DEM horizontally, and approved or ingested
  nothing; all use permissions remain denied.

## Technology stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12+, FastAPI, SQLAlchemy 2, Alembic, psycopg |
| Database | PostgreSQL 16 + PostGIS 3.4 (+ pgcrypto, ltree, pg_trgm) |
| Frontend | React 19, TypeScript 5.6, Vite 6, MapLibre GL 5 |
| Geospatial | Shapely 2, pyproj 3 (bundled PROJ), NumPy |
| Optional | Rust (PyO3) accelerator, nginx (container image) |
| Tests | pytest, Vitest, Playwright, axe-core |

## Installation

```bash
# 1. Python environment
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash
pip install -r backend/requirements-dev.txt

# 2. Configuration
cp .env.example .env               # then edit the session secret
# Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"

# 3. Database
docker compose up -d db
cd backend && alembic upgrade head && python -m app.seed

# 4. First administrator (once)
cd backend
# .env: TERRAMAP_BOOTSTRAP_ENABLED=true
python -m app.cli bootstrap-admin --email admin@terramap.local
# then set TERRAMAP_BOOTSTRAP_ENABLED=false and restart

# 5. API
cd backend && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
# 5b. Processing worker (separate process)
cd backend && python -m app.modules.processing.worker --poll 2

# 6. Frontend
cd frontend && npm install && npm run dev
```

Full notes: `docs/dev-setup.md`. Ownership and contracts: `docs/agent-ownership.md`.

## Docker

A clean checkout can be built and started with Docker Compose:

```bash
cp .env.example .env
docker compose up --build
```

This starts PostgreSQL + PostGIS, a one-shot `migrate` service (applies the
migration chain before the API and worker start), the API, the worker and the
frontend. Data is kept in named volumes (`terramap-db-data`,
`terramap-storage`). For local development with hot reload use
`docker compose -f docker-compose.yml -f docker-compose.dev.yml up`. See
`docs/dev-setup.md` and the Docker section of `docs/operations.md`.

Docker images and the Compose lifecycle were built and verified with Docker
Desktop on 2026-12-15. See `docs/quality/mission-017-report.md`.

## Database configuration

- `TERRAMAP_DATABASE_URL` points at PostgreSQL 16 + PostGIS 3.4.
- Migrations live in `backend/migrations/versions/` (head `0021`; Mission 026 adds no migration).
- `alembic upgrade head` applies all migrations; `alembic upgrade head --sql`
  emits the SQL without applying it.
- The migrations expect the `postgis`, `pgcrypto`, `ltree` and `pg_trgm`
  extensions to be installable by the connecting role.

## Testing

```bash
cd backend
python -m pytest -q                 # unit tests, no database needed
python -m pytest -q -m integration  # needs TERRAMAP_DATABASE_URL
alembic upgrade head --sql > /dev/null

cd frontend
npm run typecheck
npm run test
npm run build
```

The CI workflow (`.github/workflows/ci.yml`) runs backend unit tests, the
migration chain and integration tests against a PostGIS service, the Rust
extension, a writer interoperability check and the frontend checks. The workflow passed on GitHub Actions (run 49257912138 for Mission 017; run 49617038715 for Mission 019; run 49852476872 for Mission 020; run 50649458586 for Mission 024; run 50661873097 for Mission 025; run 50722672686 for Mission 026); the Mission 018 result is in `docs/quality/mission-018-report.md` V-235 and the Mission 020 result is in `docs/quality/mission-020-report.md` §18.

## Current limitations

- No real datasets and no approved licences. Mission 020 inspected five
  candidates; no source is approved or ingested. Boundaries remain quarantined;
  WorldCover and Copernicus DEM are technically qualified only, with no
  intended-use approval. Mission 025 prepared ODbL 1.0 licence evidence and
  the Khulna candidate/readiness/acquisition plan for a human curator, but
  ODbL-1.0 stays `unreviewed` with all permissions false, all acquisition
  gates deny downloads, and the Khulna boundary remains blocked. Mission 026
  downloaded candidates and prepared provenance/candidate payloads only: no
  candidate is registered, approved, ingested, published or exportable.
- Synthetic data only (Aster Vale). It is not Khulna, not Bangladesh and not
  a real place.
- PMTiles archive delivery is deferred (ADR-018).
- S3 and MinIO storage adapters are not implemented.
- STAC generation is not implemented.
- The 200 000-feature threshold is provisional and varies by operation
  (see `docs/vector-processing.md`). The Mission 018 baseline covers up to
  200 000 features; 500 000 was not re-run.
- Raster georeferencing supports affine GeoTIFF tags only; ModelTransformation
  is unsupported. Geodesic buffers use a polygonal approximation. Copernicus
  DEM tiles declare no vertical geo-reference; PROJ geoid grids are absent and
  vertical conversion is refused (V-02).
- The Rust accelerator is not installed in the runtime Docker image; NumPy is
  the default backend there.
- A human screen-reader audit has not been performed.

## Licensing and publication safeguards

- Default deny on every licence action. Quarantine is the default for an
  unreviewed source.
- Publication needs a resolved licence permission. Internal viewing and
  analysis, public visualisation, download and redistribution are separate
  permissions.
- Bronze objects are immutable and cannot be overwritten or deleted.
- No real geographic data is published by this repository. Synthetic data is
  labelled synthetic in the licence code, dataset title and every layer title.
- Demo accounts use a generated or user-supplied password; no credential is
  committed.

## Documentation

- `docs/README.md` — architecture package index and ADR index.
- `docs/exports-and-attribution.md` — download, map export and attribution contracts.
- `docs/quality/` — per-mission reports and benchmark evidence.
- `docs/verification-tasks.md` — verification register (V-01 …).
- `docs/capability-matrix.md` — implemented / partial / deferred / blocked.