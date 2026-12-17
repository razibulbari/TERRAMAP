# Mission 021 — Curator approval workflow

- **Date:** 2026-12-17
- **Status:** Improved and tested; no real approval performed

## 1. Changes

### Licence review evidence

`POST /api/v1/curation/licences/{code}/review` accepts optional
`evidence_reference` (max 1000 characters). The licence row stores
`review_evidence_reference` and the latest `review_note`. The audit event
`curation.license_reviewed` includes the note and evidence reference. The
existing requirement for a note and `permission:decide` is unchanged.

### Permission decisions

Licence permission rows now have:

- `evidence_reference` (optional);
- `decision_state`: `unreviewed` (default), `approved` or `denied`.

`unreviewed` stays distinct from `denied`. A permission row without a reviewed
decision is not shown as an approved decision. Existing rows with a recorded
decider are backfilled to `approved` or `denied` from their `allowed` value;
rows without a decider stay `unreviewed`.

The API returns both fields in licence curation responses. The curation page
shows optional evidence reference input and displays `decision_state` with the
evidence reference. The reviewer, timestamp, reason/condition and audit trail
are preserved.

### Version permission evidence

`PUT /api/v1/curation/datasets/{slug}/versions/{label}/permissions/{action}`
accepts optional `evidence_reference` and stores it on `version_permission`.
The decision is audited with the evidence reference. A version override still
cannot widen the licence and cannot hide or bypass dataset/version visibility.

## 2. Preserved rules

- Default deny.
- No self-approval. The reviewer is the authenticated curator recorded by the
  existing actor mechanism; Mission 021 did not use the demo curator to approve
  any real licence.
- Licence-wide approval scope is unchanged. Granting one action grants nothing
  else. `public_download` still needs `public_view`; `redistribution` still
  needs `public_download`.
- Version overrides may narrow, never widen.
- Publication still needs approved licence, validated status, passing
  validation run and `version:publish`.

## 3. Verification

- Existing permission, override, validation and publication integration tests
  pass (217 integration tests in Mission 021 runs).
- New test verifies permission coherence refusal, evidence persistence and
  audit.
- Frontend typecheck, tests (29) and production build pass.
- No real permission row was granted; all real licences remain unapproved and
  deny by default.

## 4. Limits

Evidence references are text references, not uploaded evidence files or a
digital signature. Human review of the referenced document remains outside the
system.
