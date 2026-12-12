# ADR-007 — PROJ transformations with strict vertical datum checks

- **Status:** Accepted (Phase 0)
- **Date:** 2026-12-12
- **Related:** ADR-006, ADR-005, `docs/architecture-specification.md` §CRS policy

## Context

Khulna District is a 0–2 m tidal delta. Mission 001 found at least six vertical references in the candidate stack: EGM96, EGM2008, MSL, BTM, PWD gauge datum, and unknown. Differences between them are the same size as the terrain signal.

A silent vertical conversion would produce defensible-looking but wrong science.

## Decision

Use **PROJ** for all coordinate and vertical transformation, with strict validation.

### Rules

1. **Preserve the source.** Every asset and version stores `crs_srid`, `vertical_datum`, `vertical_srid` where known, and the unit. Originals are never reprojected.
2. **Storage CRS is EPSG:4326** for interchange. Measurement uses `region.analysis_srid` (Khulna District: EPSG:32645).
3. **Record provenance.** Every transform writes a `lineage` row with source SRID, target SRID, PROJ pipeline, PROJ version and grid ids.
4. **Verify grids.** Before a transform runs, every required grid must exist in `proj_grid` with `installed = true` and a checksum. Missing grid means **reject**, not approximate.
5. **Verified pipelines only.** A vertical transform needs a `datum_transform` row with `verified = true`, approved by a curator. Ad-hoc pipeline strings are refused.
6. **No silent compatibility.** Differencing two elevations with different or unknown datums is blocked unless a verified transform row exists.
7. **Delta caution flag.** Elevation, flood and drainage products carry `delta_terrain_caution = true` until validated against surveyed control tied to a local tidal datum. The API returns the flag and the UI must show it.

### Verification procedure for installed PROJ grids

1. List required grids for each permitted transform.
2. Confirm the file exists, is readable and has the expected checksum.
3. Run a known-point round trip; compare against the published reference value.
4. Record grid version, licence, checksum, check date and operator in `proj_grid`.
5. Re-run the check after any PROJ or GDAL upgrade.

### Current state

No transform is verified yet. Therefore **all vertical conversion is disabled** by design. This is a data-quality gate and must not block unrelated development.

## Consequences

- Horizontal transformation of unrelated layers is unaffected.
- Vertical work waits for a verified grid inventory and surveyed control points.
- A rejection is reported with a stable error code, not a generic failure.
