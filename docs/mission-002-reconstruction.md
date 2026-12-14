# Mission 002 — historical record (reconstructed)

**Status:** Reconstructed. No Mission 002 report or commit exists in the
repository. This document was built from surviving ADRs, design documents and
git history. Every statement below is sourced; where the source is missing, the
gap is marked as unknown.

## What survives

- ADR-001 to ADR-010 (decisions recorded 2026-12-12, Phase 0).
- `docs/architecture-specification.md`, `database-design.md`, `api-contracts.md`,
  `phase-0-migration-plan.md`, `verification-tasks.md`.
- Git commits `1ee9641` (repository skeleton) through `b3992c3` (Mission 008).
- `docs/agent-ownership.md`.

## What is missing

- A Mission 002 report file. None exists in `docs/quality/`.
- A Mission 002 commit message. The commit subjects jump from
  `1ee9641 chore: initialise repository skeleton and tooling config` to
  `114e661 feat(backend): typed configuration, error codes, logging and password
  hashing`, with no Mission 002 label.
- Dates for individual decisions. Only the Phase 0 package date (2026-12-12)
  survives.

## Inferred scope (from the ADR set)

Mission 002 almost certainly produced the architecture package and the first
ten decisions:

| ADR | Decision | Source |
|---|---|---|
| ADR-001 | Hybrid tile serving (PMTiles, on-demand, dynamic, one provider interface) | `docs/adr/ADR-001-tile-serving.md` |
| ADR-002 | Local disk cache, version-keyed, 20 GB, LRU, 30 days | `docs/adr/ADR-002-tile-cache.md` |
| ADR-003 | Filesystem storage behind an object-storage abstraction; mandatory cross-store backup | `docs/adr/ADR-003-storage-backend.md` |
| ADR-004 | Local identity with OIDC-ready interface; bootstrap and offline reset | `docs/adr/ADR-004-identity.md` |
| ADR-005 | 200 000 feature threshold, provisional and configurable | `docs/adr/ADR-005-feature-threshold.md` |
| ADR-006 | STAC Core 1.1.0, pinned projection extension | `docs/adr/ADR-006-stac.md` |
| ADR-007 | PROJ transformations with strict vertical datum checks | `docs/adr/ADR-007-datum-and-crs.md` |
| ADR-008 | Five-permission licence model, default deny, quarantine | `docs/adr/ADR-008-licence-permissions.md` |
| ADR-009 | No basemap provider; neutral background and generated graticule | `docs/adr/ADR-009-basemap-policy.md` |
| ADR-010 | Ingestion boundaries: bronze first, local acquisition, draft-only registration, no GDAL, GeoParquet deferred | `docs/adr/ADR-010-ingestion-boundaries.md` |

## Uncertainty

- The exact mapping of ADRs to missions is not recorded. ADR-001 to ADR-010
  are treated as the Phase 0 decision set; whether they were all written in
  Mission 002, or split across Missions 001 and 002, is unknown.
- No dates, authors or reviewers are recorded for individual ADRs beyond the
  Phase 0 package date.
- No evidence exists that Mission 002 produced code; the first code commit is
  `114e661`. Mission 002 is therefore treated as documentation and decision
  work only.

## Cross-references

- `docs/README.md` ADR index.
- `docs/phase-0-migration-plan.md` (twelve migrations, seeds, roles, exit
  criteria).
- `docs/verification-tasks.md` (register V-01 …).