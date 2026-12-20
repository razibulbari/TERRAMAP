# ADR-025 — Controlled real-data pilot workflow, candidate readiness and acquisition planning

Status: Accepted — 2026-12-20 (Mission 025)

## Context

Mission 024 added default-deny `pilot_admission` records and a qualified Khulna
OSM package. A curator still had no way to review structured licence evidence,
register a candidate, inspect readiness stages, bind an admission to candidate
evidence, ingest through that exact binding, or turn a published vector version
into a MapLibre layer without ad-hoc steps. A district-scale acquisition plan
was also needed before any further real-data work.

The governing limits stay unchanged: `INGEST_SYNTHETIC_ONLY` is default, no
real licence is approved, no curator approval is fabricated, Khulna boundary
work is blocked, and a single OSM snapshot is not a time series.

## Decision

1. **Structured licence evidence is separate from licence review.**
   Migration `0021` adds `licence_review_evidence`. `POST
   /api/v1/curation/licences/{code}/evidence` records citations and findings;
   it never changes `review_status` and never grants a permission. `GET
   /api/v1/curation/licences` returns the evidence list.
2. **Candidates are registered and technically recomputed from submitted
   evidence.** `pilot_candidate` stores exact package fields and nine technical
   checks recomputed by TERRAMAP (hash format, size, feature count, geometry
   validity, CRS, bbox, feature IDs, snapshot hash, observations/precision).
   A missing or mismatched artefact fails qualification. Registration creates
   no admission, dataset, asset or approval.
3. **Admission binds to a qualified candidate.** `pilot_admission.candidate_id`
   records the source candidate. `POST /pilot-candidates/{id}/request-admission`
   creates a pending admission only for a qualified candidate; duplicate
   pending/approved admissions for the same target are refused. Decision
   still needs an approved licence with all requested actions permitted;
   revoke/reject remain available and audited.
4. **Ingestion rechecks the whole binding.** Non-`SYNTH-` licences require
   `pilot_admission_id`; synthetic licences must not pass one. The pipeline
   rechecks admission status `approved`, candidate binding, exact target
   dataset slug/version/licence, declared allowed actions, SHA-256 and byte
   size, and artifact bbox inside the approved bbox. The HTTP route refuses
   before writing any draft row. `dataset_version.pilot_admission_id` and
   `quality_summary` preserve snapshot/checksum/attribution/feature IDs/
   decision provenance; `asset.source_reference` names the admission.
5. **Published vector versions become map layers only through curation.**
   `POST /api/v1/curation/datasets/{slug}/versions/{label}/layers` creates a
   style and published layer for a published EPSG:4326 vector version only,
   reuses the existing vector staging path, serves on-demand MVT, and never
   exposes a draft. Publication refuses if a linked pilot admission is
   missing or not approved.
6. **Acquisition is an offline, manifest-driven plan.**
   `backend/app/modules/acquisition/manifest.py` validates manifests,
   estimates storage and refuses every automatic acquisition gate until a
   human approves both licence and download. No network request happens in
   validation. Duplicate detection covers source id, dataset/version, URL+
   version and SHA-256. The Khulna district/acquisition manifest is planning
   only and marks boundary status blocked.
7. **Readiness is explicit, not implied.** `GET
   /pilot-candidates/{id}/readiness` reports six stages: technical
   qualification, licence review, permission selection, curator approval,
   ingestion readiness, publication readiness. Technical readiness never
   implies legal permission.
8. **Operator workaround for a PostGIS/PROJ build bug.** On the local
   PostGIS 3.7.0 / PROJ 9.8.1 build, calling `postgis_full_version()` or
   `postgis_proj_version()` after an `ST_Transform` makes later transforms in
   the same backend fail with `transform: Unknown error (code 4096)`.
   `spatial.service.capabilities()` probes these version functions on a
   short-lived direct connection that is discarded, so the pooled connection's
   PROJ context is not poisoned. This is a compatibility fix, not a feature.

## Consequences

- A qualified candidate can still stop at every gate (licence, permissions,
  curator decision, exact bytes, publication); readiness reports the blocker.
- Synthetic tests exercise the whole workflow through a non-`SYNTH-` test
  licence, but real Khulna remains unregistered, unapproved and un-ingested.
- Licence evidence and ODbL review docs are prepared; a human must post and
  decide them. No automatic approval path exists.
- `docs/quality/mission-025-khulna-boundary-sources.md` records the `9+1`
  vs `9+5` hierarchy/packaging finding; boundary publication remains blocked.
- Future district/national acquisition must use the manifest shape, wait for
  licence approval, record exact bytes and a new version label, and never
  reuse the planning bbox as a boundary.
