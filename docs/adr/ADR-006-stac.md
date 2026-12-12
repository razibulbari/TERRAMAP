# ADR-006 — STAC export (Core 1.1.0)

- **Status:** Accepted (Phase 0)
- **Date:** 2026-12-12
- **Related:** ADR-007 (CRS and datum), ADR-003 (storage)

## Context

TERRAMAP is designed to expand to more districts and countries. A standard catalogue format makes versions exchangeable and gives external tools a stable entry point.

Mission 001 showed that **source metadata is often incomplete**. A catalogue that invents fields would be worse than no catalogue.

## Decision

Generate **one STAC Item per `dataset_version`** and **one Collection per domain and region scope**.

### Baseline

- **STAC Core 1.1.0.**
- **Projection extension:** pinned and validated. The exact version and schema URL are recorded in this ADR at implementation time, from the official extension registry. Do not guess the version.
- **Raster extension:** **evaluated first, not mandatory.** Adopt only after compatibility and maturity review. Raster information otherwise stays in `raster_profile` and is exposed through the API.
- **Item-assets extension:** **not added separately.** Its function is included in STAC 1.1.0 core.

### Metadata rules

1. Temporal fields come from `observation_start` and `observation_end`.
2. Publication date maps to `properties.created`. It never fills an observation field.
3. `proj:epsg` is written **only** when the CRS is known from the file header or sidecar.
4. A version with an unknown CRS gets **no Item**; the API returns `409`.
5. Licence maps to `license` only when a valid identifier exists. Otherwise the licence URL is used and a warning is recorded.
6. Missing fields are **omitted**, never filled with placeholders, zeros or empty strings.
7. Every generated document is validated against its pinned schema before storage.

### Storage

- The Item is stored as an immutable asset with role `stac_item` and a SHA-256 checksum.
- A regeneration produces a new asset; the old one is retained.

## Consequences

- Catalogue exchange works without exposing restricted data: Item metadata follows the same permission gate as the version.
- Warnings are auditable. A curator can see which fields were missing.
- A schema version change requires a new ADR, not a quiet edit.

## Rejected options

- **STAC 1.0.0.** The ruling sets 1.1.0.
- **Item-assets as a separate extension.** Redundant under 1.1.0.
- **Filling missing metadata.** Would fabricate facts.
