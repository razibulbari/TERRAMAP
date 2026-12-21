# Licence review record (Mission 006)

Status: one synthetic fixture licence reviewed. No real provider licence has been
approved, and no real licence restriction has been weakened.

## 1. What was approved

| Field | Value |
|---|---|
| Licence code | `SYNTH-DEV-FIXTURE-1.0` |
| Name | TERRAMAP synthetic development fixture licence (not a real licence) |
| Source | Created by `app/seed.py` (`seed_dev_fixture`), local environment only |
| Review status | approved |
| Reviewer role | curator |
| Decision recorded | `curation.license_reviewed`, note stored in the audit row |
| Permissions granted | `internal_view` only |
| Permissions denied | `internal_analysis`, `public_view`, `public_download`, `redistribution` |

The licence is deliberately named "not a real licence". Its dataset
(`syn-01-dev-fixture`) is titled `SYNTHETIC FIXTURE - curation pipeline test
record (no geographic data)` and carries no geometry, no assets and no
measurements. It exists to test the pipeline, not to describe Khulna District.

## 2. Why a synthetic fixture (option B)

Option A needed a real dataset whose licence and permissions were independently
verified. None qualifies:

- ADM-01 is quarantined (V-03) and its CRS is unverified.
- HYD-06 is all rights reserved; redistribution and public download are not
  granted in writing (V-06).
- HWSD has an unresolved licence version conflict (V-05).
- ENV-02 and HUM-03 look open (CC BY 4.0), but no one has reviewed them yet
  (V-01), so approving them now would be an unverified approval.

Mission 006 forbids unverified licence approvals and forbids weakening the
permission model. A separate fixture licence meets both rules: the nine real
licences keep their deny-all rows.

## 3. Conditions recorded for the fixture

| Condition | Text |
|---|---|
| Attribution | Not required; the record names its own publisher. |
| Redistribution | Not granted. The dataset must not leave the platform. |
| Public visibility | Not granted. Anonymous callers get 404. |
| Internal view | Granted for authenticated accounts, as the test target. |

## 4. Version-level overrides cannot weaken the licence

The policy now applies the licence as a ceiling:

- `resolve_data_permission` (read path) returns `licence_ceiling` with
  `allowed = false` when an override tries to allow what the licence denies.
- The catalogue SQL uses `licence_default AND (override is null OR override is
  true)`, so listing, detail, version, asset and permission endpoints all agree.
- The curation write path refuses a widening override with
  `409 OVERRIDE_WIDENS_LICENCE`.

Narrowing still works: a curator can deny an action on one version even when the
licence allows it. The integration tests cover both directions.

## 5. Process for a real licence (still open)

Mission 025 adds structured citation recording; it does not change the
approval rules.

1. Read the provider's own licence text, not a portal summary.
2. Record structured evidence through `POST /api/v1/curation/licences/{code}/evidence`:
   `topic`, `title`, `source_url`, `accessed_on`, `finding` and optional
   `supports` actions. Evidence records citations only; `review_status` stays
   unchanged and no permission is granted automatically.
3. Decide the five actions one at a time; never grant `public_download` or
   `redistribution` without written terms. Keep attribution, notice and
   share-alike obligations explicit in `condition_text`.
4. Keep `internal_analysis` separate from `redistribution`: analysis inside the
   platform is not publication.
5. Record the decision through `POST /api/v1/curation/licences/{code}/review`;
   the note, evidence reference and reviewer land in `audit_log`.

For the Khulna OSM pilot, prepared ODbL 1.0 citations and a conservative
action-by-action review are in `docs/quality/mission-025-odbl-licence-review.md`
and `docs/quality/mission-025-odbl-evidence.json`. They are **not posted and not
approved**: ODbL-1.0 stays `unreviewed` with all permissions false until a
human curator acts. Real-data ingestion also requires a qualified candidate,
an approved exact-binding pilot admission and a curator decision; see
`docs/quality/mission-025-khulna-acquisition.md`.

Until these steps happen for a real licence, the catalogue stays empty for real
datasets. That is the designed default, not a fault.

## 6. Mission 026 download, export and attribution rules

- Attribution is generated from structured metadata by
  `app/modules/catalog/attribution.py`; it never invents a source or licence.
  ODbL/OSM data carries `© OpenStreetMap contributors` and the licence URL.
- Attribution does not grant permission. Download and map export both require
  the effective `public_download` permission; view or analysis rights never
  imply download or redistribution rights. Version overrides can only narrow
  the licence ceiling.
- Original asset bytes are checksum-verified and immutable; generated GeoJSON
  and CSV are limited to stored GeoJSON assets; generated GeoTIFF is refused.
  Map export is SVG for published EPSG:4326 vector layers only and refuses the
  whole composition if any requested layer is restricted.
- Mission 026 acquired OSM (ODbL-1.0), geoBoundaries (CC-BY-3.0-IGO) and
  Natural Earth (public domain) candidates with recorded URLs, snapshots,
  checksums and attribution requirements. The licence rows stay `unreviewed`
  with all permissions false; natural Earth public-domain status still requires
  a curator decision in TERRAMAP. No candidate is approved, ingested,
  published or exportable. See `docs/exports-and-attribution.md` and
  `docs/quality/mission-026-report.md`.
