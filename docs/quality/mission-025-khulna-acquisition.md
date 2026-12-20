# Mission 025 — Khulna pilot and district acquisition plan

Status: **planning only; no network request, download, approval or ingestion**.
Manifest: `docs/quality/mission-025-acquisition-manifest.json` (4 sources).
Validation: `docs/quality/mission-025-acquisition-validation.json` (`valid: true`,
0 errors, 3 warnings, 0 duplicates, all acquisition gates denied).

## 1. Manifest and gates

`backend/app/modules/acquisition/manifest.py` implements:

- schema/field validation, bbox and source-id checks;
- duplicate checks on source id, `dataset_slug` + `version_label`, download
  URL + version and non-null content SHA-256;
- `estimate_storage()` for planning subsets (vertices, attribute bytes, index
  factor 1.35, reserve 1.5);
- `acquisition_gate()` default-deny: an automatic download is refused unless
  the licence has an approved review, an authorised automatic download is
  configured, and (for planned sources) expected SHA-256 and byte size are
  recorded before acquisition.

Three network-planned sources carry warnings that curator licence approval is
required first. No fetcher is called by the validator or test suite.
`backend/tests/unit/test_acquisition_manifest.py` has 8 passing tests covering
validation, duplicates, storage estimate, gate refusal, approval transition
and no network calls.

## 2. Planned sources

| Source id | Scope | Licence | Status |
|---|---|---|---|
| `PILOT-24-OSM-WATER-PARK` | Existing five-feature Khulna OSM water/park snapshot (3,395 bytes, SHA-256 `ce41a02a…df33d04`) | ODbL 1.0 `unreviewed` | Tech qualified; admission pending; acquisition denied; **do not re-download** until approved |
| `K25-OSM-KHULNA-DISTRICT-PLANNED` | Future district OSM extract inside provisional envelope `[89.0, 21.6, 89.9, 23.0]`; estimated 50,000 features / ~168 MB planning estimate | ODbL 1.0 `unreviewed` | Not acquired; denied (`expected_sha256`/size unrecorded); not a boundary |
| `K25-HDX-COD-AB-BGD` | HDX COD-AB Bangladesh administrative boundaries, Khulna subset | CC-BY-3.0-IGO `unreviewed` (HDX `isopen=false` unresolved) | Boundary blocked; not acquired; denied |
| `K25-GEOBOUNDARIES-BGD` | geoBoundaries gbOpen BGD ADM2/ADM3, Khulna subset | CC-BY-3.0-IGO `unreviewed` | Boundary blocked (`9+1` vs `9+5` unresolved); not acquired; denied |

The planning envelope is not an authoritative boundary and must never be used
as an admin mask, region row or boundary claim. Khulna district-scale readiness
is `false` for three recorded reasons: no approved real licence, unresolved
boundary publication, no acquired/qualified district dataset.

## 3. Expansion path

`Khulna District → Khulna Division → Bangladesh national`. Reuse the manifest
shape per level. For each new acquisition:

1. fix the source, exact subset definition, CRS, schema and licence;
2. get explicit human licence approval and per-action permissions;
3. record expected SHA-256 and byte size when a provider publishes them, or
   bind the actual bytes to a new version label after a human-approved
   download;
4. keep every snapshot immutable; never overwrite a version;
5. no bulk download of national datasets without a qualified subset and
   licence approval; respect provider registration, access controls and paid/
   request-only routes.

## 4. Curator and operator runbook (only after genuine human decisions)

No step below may be performed by an agent or impersonated. Use a real
curator/admin account with CSRF token and session cookie. Paths assume
`API=http://127.0.0.1:8000/api/v1`.

### A. Review ODbL and record licence evidence/decision

1. Read `docs/quality/mission-025-odbl-licence-review.md` and the cited
   sources. Post prepared citations if accepted:
   ```bash
   # One record per evidence item in docs/quality/mission-025-odbl-evidence.json
   curl -X POST "$API/curation/licences/ODbL-1.0/evidence" \
     -H "Content-Type: application/json" -H "X-CSRF-Token: $CSRF" -b cookies.txt \
     -d '{"topic":"...","title":"...","source_url":"...","accessed_on":"2026-12-20","finding":"...","supports":["internal_view"]}'
   ```
2. Record the review with a substantive note and evidence reference:
   `POST /curation/licences/ODbL-1.0/review` (`review_status`: `approved` or
   `rejected`; approved alone grants no permission).
3. Decide each permission separately:
   `PUT /curation/licences/ODbL-1.0/permissions/{action}` with `allowed`,
   `condition_text`, `evidence_reference`. Keep `public_download` and
   `redistribution` denied unless terms are accepted; public visualization
   requires visible attribution and verified UI before `public_view`.

### B. Register the Khulna candidate and request admission

4. Register `docs/quality/mission-025-khulna-candidate.json` via
   `POST /temporal/pilot-candidates` (add `"evidence"` from the qualification
   JSON if not already present). Confirm `technical_status = qualified` and
   nine technical checks.
5. `GET /temporal/pilot-candidates/{candidate_id}/readiness` — expect licence
   stage blocked until step 1–3 complete.
6. `POST /temporal/pilot-candidates/{candidate_id}/request-admission`
   creates a pending admission. A curator/admin then calls
   `POST /temporal/pilot-admissions/{id}/decision` with `decision: approved`
   and a note. Approval refuses if licence is not approved or requested actions
   are not permitted.

### C. Ingest exact bytes, validate, publish, map

7. Only after admission is `approved`, upload the unchanged candidate file
   (3,395 bytes, SHA-256 `ce41a02a…df33d04`) to
   `POST /curation/ingestions?filename=...&slug=khulna-osm-water-parks-snapshot&title=...&domain=...&licence_code=ODbL-1.0&version_label=snapshot-2026-12-19&declared_crs=EPSG:4326&pilot_admission_id={admission_id}`.
   The pipeline rechecks admission, licence, permissions, target, checksum,
   size and bbox; failure rolls back with no rows.
8. Review the draft version; run `POST
   /curation/datasets/{slug}/versions/{label}/validate`. Do not publish unless
   the licence permissions and pilot admission support publication.
9. `POST .../publish`, then `POST .../layers` (EPSG:4326 published vector
   version) to create the on-demand MVT layer. Draft versions are never
   exposed; publication refuses a missing/non-approved linked admission.

### D. Keep blocked items blocked

- Do **not** change `INGEST_SYNTHETIC_ONLY` without explicit human governance.
- Do **not** ingest or publish the boundary manifest sources until boundary
  resolution and licence approvals in `mission-025-khulna-boundary-sources.md`.
- Do **not** run temporal change analysis on the single OSM snapshot; it has
  no observation date and is not a time series.
- OSM edits are not survey observations; never claim real-world validation
  from synthetic tests or from this five-feature technical pilot.
