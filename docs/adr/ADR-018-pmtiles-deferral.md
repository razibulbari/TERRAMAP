# ADR-018 — PMTiles archive delivery is deferred

- **Status:** Accepted, deferral (Mission 016)
- **Date:** 2026-12-14
- **Builds on:** ADR-003 (storage), ADR-008 (licence permissions), ADR-017
  (vector tile delivery)
- **Evidence:** `docs/quality/mission-016-report.md`,
  `docs/quality/mission-016-bench.json`, `backend/tests/integration/test_vector_tiles.py`

## Context

Mission 016 asks to evaluate PMTiles for immutable published vector layers, and
to adopt it only where it is appropriate. The candidate is a published,
validated, immutable vector product that many readers view without editing.

The existing platform provides:

- an immutable raw asset and a checksummed derived product;
- a layer row with `tile_mode = 'pmtiles'` and a `layer_tileset` record (asset,
  zoom range, bbox, checksum);
- a storage abstraction with a filesystem backend that answers HTTP Range
  requests through the API (readiness probe `storage_range_test`);
- on-demand MVT generation from PostGIS (ADR-017).

## Decision

**PMTiles delivery is deferred. No archive is built, advertised or served in
Mission 016.** A layer with `tile_mode = 'pmtiles'` reports
`PMTILES_DELIVERY_DEFERRED` and is not renderable.

## Reasons, with evidence

1. **No eligible public layer exists.** The only demonstration dataset is
   internal-only: its licence (`SYNTH-ASTER-VALE-1.0`) allows `internal_view` and
   `internal_analysis` and denies `public_view`, `public_download` and
   `redistribution`. A shared, cacheable archive of that dataset would be a
   redistribution channel with no licence basis. The rule "a public archive is
   never generated from an internal-only dataset" cannot be satisfied by the data
   that is actually present.
2. **On-demand tiles already meet the measured delivery need.** The 20 000-point
   demonstration layer renders from PostGIS tiles within the query budget
   (`docs/quality/mission-016-bench.json`), and the browser check records the tile
   requests. A second delivery format would add a build pipeline, an archive
   format writer and a byte-range route without a measured problem to solve.
3. **The byte-range path is not verified for object storage.** The filesystem
   backend answers ranges, but no MinIO or S3 adapter exists (V-09). Adopting
   PMTiles would require proving range behaviour on the backend that would serve
   it; that backend does not exist yet.
4. **A new writer would be a new format risk.** Writing PMTiles v3 requires
   directory encoding, tile compression and archive-level validation. There is no
   reader in the project to cross-check the bytes, and the mission forbids adding
   a geometry or tiling engine without an ADR and measured justification. A
   half-verified archive is worse than a documented deferral.

## What would change the decision

- A published vector layer whose licence allows public view and redistribution,
  with curator review and a validated version.
- A verified object-storage backend with range support, exercised by an
  integration test.
- A measured case where on-demand tiles are slower or more expensive than a
  static archive (for example a cold 500 000-feature layer viewed repeatedly).
- An independent PMTiles reader to check the archive against the source.

## Consequences

- The registry keeps the `pmtiles` source type and its refusal reason, so a client
  cannot mistake an archive record for a serving pathway.
- `layer_tileset` stays in the schema; it is exercised by the layer tests.
- V-11 remains Partial. V-206 records this deferral.
- If PMTiles is adopted later, it will be a new ADR that supersedes this one, with
  a byte-range verification record and a browser delivery check.
