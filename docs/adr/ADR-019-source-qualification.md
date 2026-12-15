# ADR-019 — Source qualification statuses and use-specific gates

- **Status:** Accepted
- **Date:** 2026-12-15
- **Mission:** 019
- **Related:** ADR-007 (CRS), ADR-008 (licence permissions), ADR-010 (ingestion), ADR-015 (derived adoption)

## Context

Mission 019 assesses real geographic sources for TERRAMAP, starting with Khulna
District, Bangladesh. The existing system already has:

- five explicit licence permissions with default deny (ADR-008);
- immutable bronze storage and draft-only registration (ADR-010);
- `INGEST_SYNTHETIC_ONLY` in the ingestion pipeline;
- CRS refusal for unknown/missing declarations and missing transformation grids
  (ADR-007).

Those mechanisms did not yet define a repeatable way to record whether a source
has been technically qualified, whether its terms have been examined, and which
use is approved. Without that separation, a permissive licence label could be
mistaken for technical evidence or for an approval decision.

## Decision

Add a source qualification model with these statuses:

`DISCOVERED`, `METADATA_REVIEWED`, `TECHNICALLY_QUALIFIED`, `LICENCE_REVIEWED`,
`INTERNAL_USE_APPROVED`, `PUBLICATION_APPROVED`, `REDISTRIBUTION_APPROVED`,
`QUARANTINED`, `REJECTED`.

The executable rules live in `app/modules/qualification/service.py`. The
evidence records live in `docs/quality/mission-019-sources.json`, and the
evaluated output lives in `docs/quality/mission-019-qualification.json`.

Rules:

1. **Technical and legal gates are independent.** A source can be
   `TECHNICALLY_QUALIFIED` without licence approval, or `LICENCE_REVIEWED`
   without technical qualification.
2. **Technical qualification requires file evidence.** `file_inspected = true`,
   an independently verified CRS with evidence and declaration/SRID, and a
   64-character SHA-256 checksum are required. A provider CRS declaration is not
   independent verification.
3. **Licence review requires evidence.** Licence name, URL or evidence, terms
   note and attribution are required. All five permission decisions and all five
   term assessments must be documented.
4. **Approval statuses require explicit permissions.** Internal approval needs
   `internal_view` and `internal_analysis` approved and supported by terms.
   Publication adds `public_view`. Redistribution adds `public_download` and
   `redistribution`. A status below approval cannot set an approved permission
   to true.
5. **Default deny is absolute.** `QUARANTINED` and `REJECTED` resolve to no
   permissions. Any blocking failure downgrades a claimed approval to
   `QUARANTINED`. A record never grants permission by merely being present.
6. **Terms and approvals are separate fields.** `terms_assessment` records what
   the terms appear to allow; `permissions` records TERRAMAP's approved use. In
   Mission 019 every source has all permissions false.
7. **Temporal dates stay distinct.** A record must state observation/boundary
   dates and publication/release dates separately, even when one is unknown.
8. **Duplicate ingestion is classified.** Same source/version/checksum is an
   idempotent reuse; same source/version with different content is a conflict;
   same checksum under another version or source is a duplicate-content conflict.
9. **Existing ingestion guard remains.** `INGEST_SYNTHETIC_ONLY` is unchanged.
   Real ingestion stays refused until a source reaches internal-use approval with
   technical and licence evidence and the guard is changed in a later authorised
   mission.
10. **No schema migration in Mission 019.** No real dataset is approved, so no
    new table or column is justified yet. Temporal metadata needs are documented
    in `docs/quality/mission-019-data-readiness.md`; a reversible migration is
    deferred until a real source is approved.

## Consequences

- Qualification evidence is versioned in the repository and reproducible with a
  script. It does not silently change catalogue rows, licence decisions or
  publication state.
- A future real-data mission must add technical evidence from an inspected file,
  resolve blockers in the quarantine/rejection register, record curator
  decisions through the existing licence workflow, and only then lift the
  synthetic-only ingestion guard.
- Misleading approvals are prevented: an approval claim without evidence is
  reported as a blocking failure and resolves to quarantine with no permission.
- The model preserves all existing licence, publication, immutability and
  provenance invariants.
