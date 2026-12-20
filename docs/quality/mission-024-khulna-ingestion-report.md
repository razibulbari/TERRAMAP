# TERRAMAP — Mission 024 Khulna ingestion readiness and pending admission report

- **Date:** 2026-12-19
- **Status:** **Blocked — approval pending; no real ingestion performed.**
- **Qualification report:** `docs/quality/mission-024-khulna-qualification.md`
- **Pending payload record:** `docs/quality/mission-024-khulna-pilot-admission-pending.json`
- **Qualification evidence:** `docs/quality/mission-024-khulna-pilot-qualification.json`

## 1. Summary

Mission 024 implements the controlled path for one exact real dataset pilot and
prepares the Khulna OSM water/park candidate for human review. It does **not**
submit, approve or execute real ingestion. The live stack remains synthetic
only:

- `INGEST_SYNTHETIC_ONLY` is active in the live configuration and as a blocking
  ingestion rule;
- `pilot_admission` table contains **0** rows in the Docker operational check;
- `ODbL-1.0` licence review status is `unreviewed` and all five licence
  permissions are `false`;
- there are **0** non-synthetic bronze assets and **0** real Khulna rows,
  datasets, versions, layers or permissions;
- no curator decision or approval record exists; no audit claim of one exists.

## 2. Pending approval payload (not submitted)

The prepared request would be:

| Field | Value |
|---|---|
| `source_id` | `PILOT-24-OSM-WATER-PARK` |
| `provider` | `OpenStreetMap contributors (OpenStreetMap API 0.6 map snapshot)` |
| `dataset_slug` | `khulna-osm-water-parks-snapshot` |
| `version_label` | `snapshot-2026-12-19` |
| `licence_code` | `ODbL-1.0` |
| `expected_sha256` | `ce41a02a91af77b3f5d76b4e8acce21fcdb5ff8d571a6ee3f34b8b704df33d04` |
| `file_size_bytes` | `3395` |
| `source_url` | `https://api.openstreetmap.org/api/0.6/map?bbox=89.550,22.810,89.565,22.820` |
| Candidate bbox (W,S,E,N) | `89.550509, 22.8112312, 89.5638559, 22.8173958` |
| `observation_start` / `observation_end` | `null` / `null` (not claimed) |
| `observation_precision` | `unknown` |
| `allowed_actions` | `["internal_view", "internal_analysis"]` |
| `qualification_evidence` | `docs/quality/mission-024-khulna-pilot-qualification.json; snapshot sha256 e7ef1f…; candidate sha256 ce41a0…` |
| Intended admission status | `pending` only if a human with `VERSION_WRITE` explicitly submits it |

The candidate GeoJSON itself (3,395 bytes, SHA-256
`ce41a02a…df33d04`) remains in the system temp folder outside the repository.
The raw OSM XML snapshot (7,830,995 bytes, SHA-256 `e7ef1f18…85dd7c1`) is also
outside the repository. Neither is a committed dataset asset.

## 3. Guardrails already implemented and tested

### 3.1 Default-deny pilot admission

Migration `0020` adds `pilot_admission` with checks for SHA-256 shape, positive
size, ordered valid bbox, allowed actions, and status
`pending/approved/rejected/revoked`. Service endpoints:

- `GET /api/v1/temporal/pilot-admissions` (curator/admin) lists admissions;
- `POST /api/v1/temporal/pilot-admissions` (requires `VERSION_WRITE` and CSRF)
  creates only a `pending` row and writes audit `pilot.admission_requested`;
- `POST /api/v1/temporal/pilot-admissions/{id}/decision` (requires
  `PERMISSION_DECIDE` and CSRF) approves/rejects/revokes with audit
  `pilot.admission_decided`.

Approval is refused unless:

- the admission is still `pending`;
- the licence exists, `review_status == 'approved'`, and its default licence
  permissions allow `internal_view`, `internal_analysis` and every requested
  action (otherwise `LICENCE_NOT_APPROVED` or `OVERRIDE_WIDENS_LICENCE`);
- `qualification_evidence` is present.

### 3.2 Ingestion pipeline gate

For every non-synthetic source, the existing pipeline blocks unless an approved
admission matches all of: dataset slug, version label, licence code, exact local
bytes SHA-256, exact byte size, allowed actions include internal view and
analysis, and extracted dataset extent fits inside the admitted bbox. Failure
rule codes are `PILOT_ADMISSION_REQUIRED`, `PILOT_ADMISSION_MATCH`,
`PILOT_ADMISSION_APPROVED`, `PILOT_SUBSET_APPROVED` alongside the retained
`INGEST_SYNTHETIC_ONLY` check. A revoked admission is not approved and blocks.
Synthetic sources are unaffected and continue to pass the synthetic rule.

### 3.3 Tested evidence

- Unit/integration tests in `backend/tests/unit/test_ingestion_pipeline.py`,
  `backend/tests/unit/test_temporal_analysis.py` and
  `backend/tests/integration/test_temporal_api.py` cover pilot admission
  default-deny, exact-match and mismatch cases, approval prerequisites, audit,
  revocation and synthetic-only refusal.
- Docker smoke (`docs/quality/mission-024-docker-smoke.json`) records:
  `ingest_synthetic_only: true`; synthetic-only guard attempt blocked with rule
  codes `PILOT_ADMISSION_REQUIRED` and `INGEST_SYNTHETIC_ONLY`;
  `pilot_admission_count: 0`; ODbL licence present with `review_status:
  unreviewed`, all five permissions false, 0 allowed permissions; all 8 demo
  assets under synthetic licence `SYNTH-M024-DEMO`; 0 non-synthetic bronze
  assets; 0 WorldCover/Copernicus assets.

## 4. Why ingestion is blocked

1. No explicit curator approval exists or has been requested in the live
   system.
2. `ODbL-1.0` is not licence-approved; its permissions are all false. Approval
   is designed to fail closed until a human licence review updates these.
3. `INGEST_SYNTHETIC_ONLY` stays active and real source permissions remain
   false.
4. ODbL attribution and share-alike compatibility for adapted databases and
   derived outputs need a curator/licence decision.
5. A single OSM snapshot cannot support real temporal comparison; observation
   date is unknown, and OSM has no fixed epoch or completeness guarantee.
6. The administrative boundary is out of scope and unqualified; the candidate
   contains only non-boundary water/park polygons.

## 5. What would happen after explicit human approval

Only after a human curator/admin completes licence review, permissions and an
approved admission for this exact checksum, size, slug/version and bbox could an
authorised operator ingest the prepared file. The pipeline would:

1. re-verify the file SHA-256 and byte size against the approved admission;
2. extract features and verify the full extent lies inside the approved bbox;
3. ingest as a new dataset/version under `ODbL-1.0` with explicit attribution
   and internal-only allowed actions (no public download/redistribution);
4. keep the raw asset immutable and record lineage/checksums;
5. produce only draft products until separate publication and licence review
   decisions occur.

Any mismatch at any step fails closed. Until the human gates above are
satisfied, this report and the pending payload are the complete deliverable, and
the real-ingestion/publication requirement stays **blocked** rather than
fabricated.
