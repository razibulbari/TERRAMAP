# ADR-005 — Vector feature threshold is provisional and configurable

- **Status:** Accepted (Phase 0)
- **Date:** 2026-12-12
- **Related:** ADR-001 (tile serving)

## Context

PostGIS holds vector features for query, filtering and analysis. Very large layers degrade query time, index size and backup size. Vector tiles serve large layers better.

No measurement exists yet. Any fixed number would be a guess presented as a fact.

## Decision

Use **200 000 features per layer** as a **provisional, configurable threshold**. It is stored in the `settings` table. It is not a universal system limit and must not be hardcoded.

### Behaviour

| Condition | Behaviour |
|---|---|
| At or below threshold | Features in PostGIS; GeoJSON endpoint with server-side pagination and filtering |
| Above threshold | PostGIS holds a simplified index layer; **PMTiles serves display**; analysis uses the archive or a sampled subset |
| Any size | Server-side pagination, filtering and spatial queries are mandatory |

### Benchmark requirement

Before the threshold is treated as settled:

1. Load representative Khulna layers: ADM-01 boundaries, HUM-08 buildings, HUM-09 roads, ENV-02 land cover polygons.
2. Measure: import time, index size, GeoJSON query latency at 1 000 / 5 000 / 50 000 features, tile latency, backup size.
3. Record results and the environment (hardware, PostgreSQL and PostGIS versions) in `docs/benchmarks/`.
4. Adjust the value and record the change in this ADR.

Until then the number is a **review threshold**, not a measured limit.

## Consequences

- One config value controls behaviour. Changing it is a settings change, not a release.
- The GeoJSON endpoint keeps a hard response cap (5 000 features) independent of this threshold.
- The threshold never blocks ingestion. It changes the serving path.
- Crossing the threshold in either direction is a curation decision with a recorded reason.

## Rejected options

- **A hard limit in code.** Wrong and untestable.
- **No threshold.** Silent performance failure on large layers.
