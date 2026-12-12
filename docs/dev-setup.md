# Local development and setup

Mission 003 foundation. No datasets, no layers, no tiling.

## Requirements

| Tool | Version used | Notes |
|---|---|---|
| Python | 3.14.5 tested; 3.12 minimum | Use a virtual environment |
| Node.js | 22.20 | npm 10 |
| Docker | optional | Needed for PostgreSQL + PostGIS |
| PostgreSQL | 16 + PostGIS 3.4 | Or use `docker compose up -d` |

## 1. Backend environment

```bash
python -m venv .venv
source .venv/Scripts/activate        # Windows Git Bash
pip install -r backend/requirements-dev.txt
```

## 2. Configuration

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # paste into TERRAMAP_SESSION_SECRET
```

Rules enforced at startup:

- `TERRAMAP_SESSION_SECRET` must be at least 32 characters.
- Outside `local`, the placeholder secret, `debug` and `bootstrap` are refused.
- Unknown `TERRAMAP_*` settings are rejected, so a typo fails fast.

Check the effective configuration without secrets:

```bash
cd backend && python -m app.cli show-config
```

## 3. Database

```bash
docker compose up -d
cd backend
alembic upgrade head
```

Without Docker, generate the SQL and apply it yourself:

```bash
cd backend
alembic upgrade head --sql > /tmp/terramap_schema.sql
psql "$TERRAMAP_DATABASE_URL" -f /tmp/terramap_schema.sql
```

The migrations expect `postgis`, `pgcrypto`, `ltree` and `pg_trgm` to be
installable by the connecting role.

## 4. First administrator

Bootstrap runs once. There are no default credentials.

```bash
# .env: TERRAMAP_BOOTSTRAP_ENABLED=true
cd backend
python -m app.cli bootstrap-admin --email admin@terramap.local
# then set TERRAMAP_BOOTSTRAP_ENABLED=false and restart
```

Offline password recovery:

```bash
python -m app.cli reset-password --email admin@terramap.local
```

This revokes all sessions for the user and writes an audit entry.

## 5. Run the API

```bash
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

| Endpoint | Meaning |
|---|---|
| `GET /api/v1/health` | Process is alive |
| `GET /api/v1/ready` | Database, storage and byte-range self-test |
| `GET /api/v1/version` | App version and environment |
| `GET /api/docs` | OpenAPI UI (not served outside local) |

`ready` returns `degraded` with `db: false` when PostgreSQL is absent. That is
expected on a machine without a database; the process still serves health.

## 6. Frontend

```bash
cd frontend
npm install
npm run dev        # http://127.0.0.1:5173, proxies /api to 127.0.0.1:8000
```

The shell shows API status and the explicit build scope. MapLibre is not
installed yet: there is nothing to render before Phase 3.

## 7. Tests and checks

```bash
cd backend
python -m pytest -q                 # unit tests, no database needed
python -m pytest -q -m integration  # needs TERRAMAP_DATABASE_URL, else skipped
alembic upgrade head --sql > /dev/null   # migration compile check

cd frontend
npm run typecheck
npm run test
npm run build
```

## 8. Storage

The filesystem adapter writes under `TERRAMAP_STORAGE_ROOT` (default `./data`)
with these namespaces: `bronze/ silver/ derived/ tiles/ stac/ logs/ cache/`.

- `bronze/` is write-once. A second write to the same key is refused, and the
  database trigger blocks update or delete.
- `cache/` is the only namespace that eviction may touch.
- Keys are validated. Absolute paths, `..`, backslashes and unknown namespaces
  are rejected.

Self-test:

```bash
cd backend && python -m app.cli check-storage
```

## 9. Troubleshooting

| Symptom | Cause |
|---|---|
| Startup fails with "byte-range self-test failed" | Storage root is not writable |
| `ready` shows `db: false` | PostgreSQL is not running, or the URL is wrong |
| `alembic` says no such command | Run it from `backend/`, with the venv active |
| Frontend shows "API not reachable" | Backend is not on 127.0.0.1:8000 |
| Bootstrap refused | Already completed, or the flag is false |

## 10. Windows notes

- Use Git Bash. Paths use forward slashes.
- The virtual environment interpreter is `.venv/Scripts/python.exe`.
- `docker compose` needs Docker Desktop running.
