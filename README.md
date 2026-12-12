# TERRAMAP

Scientific GIS and spatial analysis platform. Initial region: Khulna District, Bangladesh.

Phase 0 architecture is in `docs/`. Mission 003 builds the foundation only: no datasets, no published layers.

## Quick start

```bash
# 1. Python environment
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash
pip install -r backend/requirements-dev.txt

# 2. Configuration
cp .env.example .env               # then edit the session secret

# 3. Database (needs Docker)
docker compose up -d
cd backend && alembic upgrade head

# 4. One-time admin bootstrap
cd backend && python -m app.cli bootstrap-admin --email admin@terramap.local

# 5. API
cd backend && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 6. Frontend
cd frontend && npm install && npm run dev
```

Full setup notes: `docs/dev-setup.md`.
Ownership and contracts: `docs/agent-ownership.md`.

## Status

| Item | State |
|---|---|
| Repository and CI | done |
| Configuration and validation | done |
| Database migrations (12) | written, offline SQL verified |
| Storage abstraction + filesystem adapter | done |
| Authentication bootstrap and policy | done |
| Frontend shell | done |
| Datasets, layers, tiling | not started, not authorised |
