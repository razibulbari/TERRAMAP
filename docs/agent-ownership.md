# Agent ownership and integration contracts

Mission 003. Paths are owned. A change outside your paths needs the owner's
review.

## Ownership map

| Owner | Paths | Must not |
|---|---|---|
| Architecture | `docs/adr/`, `docs/architecture-specification.md` | Change schema or endpoints without an ADR |
| Database | `backend/migrations/`, `backend/app/db/`, `*/*/models.py` | Change API shapes |
| Backend | `backend/app/api/`, `backend/app/core/`, `backend/app/main.py`, `backend/app/cli.py` | Hand-write SQL; skip migrations |
| Geospatial engineering | `backend/app/modules/storage/`, `backend/app/modules/processing/` (future) | Publish layers; change licence policy |
| Frontend | `frontend/` | Call the API without the shared client; reproject data |
| Reviewer | none (review only) | Push implementation commits directly |

## Frozen contracts

1. **OpenAPI** is the single source of truth for HTTP. The frontend client is
   generated from it once code generation is set up (Phase 2).
2. **Errors** are RFC 9457 `application/problem+json` with a code from
   `app/core/errors.py`. Codes are never reused.
3. **Jobs**: `POST /jobs` returns `202` with an id. Polling only in Phase 1.
4. **Tiles**: Web Mercator `{z}/{x}/{y}`; `X-Terramap-Version` on every tile.
5. **Provenance**: every published layer resolves through `lineage` to a
   checksummed asset and a version with both dates.
6. **Regions**: coverage is declared in `dataset_region`. No implicit global.
7. **Storage**: services use `StorageBackend`. A path string in a service is a
   review failure.
8. **Policy**: routers never decide access. Services call
   `app.modules.iam.policy`.
9. **Naming**: `dataset.legacy_code` keeps the Mission 001 id (`HYD-01`).

## Dependency rule (enforced by review now, linter in Phase 2)

```
api → modules/*/service → modules/*/repository → db
core ← everything
modules/* must not import api
worker must not import api
analysis reads catalog only through catalog.service
iam must not import catalog
```

## Commit conventions

- One reviewable change per commit.
- Subject line: `type(area): summary` where type is `chore`, `feat`, `fix`,
  `docs`, `test` or `refactor`.
- Body states what changed and what was verified. State clearly when a check
  could not run.

## Gate rules that no agent may change alone

1. Originals are immutable.
2. WGS84 is not used for measurement.
3. Publishing needs a resolved licence permission.
4. An unverified vertical transform is refused, not approximated.
5. No microservices.
6. No fabricated metadata or dataset availability.
