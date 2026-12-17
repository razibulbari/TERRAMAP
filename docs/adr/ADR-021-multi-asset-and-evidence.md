# ADR-021 — Multi-asset version manifests, approval evidence and guarded HTTP ingestion

- **Status:** Accepted
- **Date:** 2026-12-17
- **Mission:** 021
- **Related:** ADR-008 (licence permissions), ADR-010 (ingestion boundaries), ADR-015 (derived adoption), ADR-020 (file-level qualification)

## Context

Real datasets such as WorldCover are logical versions made of several files.
Mission 021 needed to prepare multi-asset versions without ingesting real data,
record why an approval was decided, and allow a curator to submit synthetic
files without bypassing the ingestion guard. It also needed to close
permission-enforcement gaps in version reads, map layers and public tile
caches.

## Decision

- Keep one `dataset_version` as the logical release and `asset` as each file.
  Add optional `asset_manifest` (expected inventory) and per-asset provenance,
  extent, tile id and qualification status.
- Evaluate completeness separately from technical qualification, licence
  permission and publication. No manifest means old behaviour (`not_defined`).
- Keep approval evidence as optional text references and add an explicit
  `decision_state`; default remains deny/unreviewed. No self-approval and no
  automatic grant.
- Apply effective per-version permission to catalogue reads and map layers;
  layers bound to an asset must use that asset's published, permitted version.
- Public tiles revalidate on every request; no immutable public cache.
- Expose a curator-only raw-body synthetic HTTP ingestion route that reuses the
  existing pipeline and `INGEST_SYNTHETIC_ONLY` guard, with a size limit and
  rollback on blocked runs. It does not accept URLs.

## Consequences

Migration `0019` is reversible. Existing single-asset records continue to
validate with `not_defined` completeness. Real multi-asset adoption still
requires human approval and removal of governance blockers; this ADR does not
authorise real-data ingestion or publication.
