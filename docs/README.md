# TERRAMAP — Phase 0 architecture package

- **Status:** Complete, awaiting final review
- **Date:** 2026-12-12
- **Implementation authorization:** **not granted.** This package contains documents and contracts only.

## Contents

| Document | Purpose |
|---|---|
| `architecture-specification.md` | System shape, modules, dependency rules, pipeline, CRS policy, phases |
| `database-design.md` | Tables, columns, constraints, invariants, growth and migration rules |
| `api-contracts.md` | Endpoints, envelopes, error codes, headers, limits |
| `openapi.yaml` | Machine-readable skeleton contract |
| `phase-0-migration-plan.md` | 12 migrations, seeds, roles, exit criteria |
| `verification-tasks.md` | Open operational and legal checks, with gates |
| `gis-architecture.md` | Dataset, version, layer and source contracts; map layer API (Mission 007) |
| `source-qualification.md` | Candidate boundary sources, licence evidence and the ingestion specification (Mission 008) |
| `licence-review.md` | How a licence is reviewed and decided |
| `adr/` | ADR-001 to ADR-009 |

## ADR index

| ADR | Decision |
|---|---|
| ADR-001 | Hybrid tile serving: PMTiles, on-demand, dynamic, behind one provider interface |
| ADR-002 | Local disk cache, version-keyed, 20 GB, LRU, 30 days, configurable |
| ADR-003 | Filesystem storage behind an object-storage abstraction; mandatory cross-store backup |
| ADR-004 | Local identity with OIDC-ready interface; bootstrap and offline reset |
| ADR-005 | 200 000 feature threshold is provisional and configurable |
| ADR-006 | STAC Core 1.1.0, pinned projection extension, raster extension under evaluation |
| ADR-007 | PROJ transformations with strict vertical datum checks; unverified transforms disabled |
| ADR-008 | Five-permission licence model with default deny and quarantine |
| ADR-009 | No basemap provider: neutral background and a generated graticule |

## Reading order for a new development agent

1. `architecture-specification.md` — what exists and why
2. `api-contracts.md` — what the HTTP surface looks like
3. `database-design.md` — what the data looks like
4. the ADR that governs your module
5. `verification-tasks.md` — what must be proven before your module ships

## Rules that no agent may change alone

1. Originals are immutable.
2. WGS84 is not used for measurement.
3. Publishing needs a resolved licence permission.
4. An unverified vertical transform is refused, not approximated.
5. No microservices.
6. No fabricated metadata or dataset availability.

## Next step

Final review of this package. On approval, Phase 1 authorises the skeleton, database migrations and identity bootstrap only.
