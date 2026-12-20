# TERRAMAP — Mission 024 Khulna OSM pilot qualification report

- **Date:** 2026-12-19
- **Status:** `pending_curator_approval` — technical qualification passed;
  governance gates block ingestion.
- **Evidence:** `docs/quality/mission-024-khulna-pilot-qualification.json`
- **Prepared admission payload:** `docs/quality/mission-024-khulna-pilot-admission-pending.json`
- **Script:** `backend/scripts/mission024_khulna_pilot.py` (SHA-256
  `1ca4fee6e5f6a1f10ac660853f4e0f4b88d5d4b2b488bcfbc3aa51b0288f7053`)
- **Governance:** No real OSM feature, asset, dataset, version, layer,
  permission, licence decision or approval record was created. The candidate
  file is kept outside the repository.

## 1. Objective

Prepare one narrow, reproducible, non-boundary Khulna OpenStreetMap pilot
candidate that can be reviewed by a human curator without implying that OSM is
an authoritative boundary source or a fixed-epoch observation series.

## 2. Source snapshot

| Item | Value |
|---|---|
| Source | Local OpenStreetMap API 0.6 map snapshot held in the system temp folder, not committed |
| Source URL context | `https://api.openstreetmap.org/api/0.6/map?bbox=89.550,22.810,89.565,22.820` |
| Snapshot size | 7,830,995 bytes |
| Snapshot SHA-256 | `e7ef1f182c4ab6f38bd6b811f39b35814ac419b52b54cbd7542b510a385dd7c1` |
| Requested bbox (W,S,E,N) | 89.550, 22.810, 89.565, 22.820 |
| CRS of candidate | EPSG:4326 (longitude, latitude) |
| Licence | ODbL-1.0 (OpenStreetMap contributors; attribution “© OpenStreetMap contributors”) |
| Licence status in TERRAMAP | `unreviewed`; all permissions false; no licence weakening |

The snapshot timestamp/name is not claimed as an observation date. OSM has no
fixed observation epoch or completeness guarantee. The source contains mapped
features edited between 2017 and 2018 in the snapshot; edit timestamps are
recorded only as OSM metadata, not as observation dates.

## 3. Selection rule and reproducibility

Selection is deterministic and restricted to closed ways with `natural=water`
or `leisure=park` that lie entirely inside the requested bbox. Boundary data is
explicitly outside scope: boundary relations and any boundary-tagged feature are
not selected. Ways with any coordinate outside the requested bbox are excluded
rather than clipped, so no geometry is invented or cut to fit a boundary.

Results from the recorded run:

| Item | Value |
|---|---|
| Selected features | 5 (3 `natural=water`, 2 `leisure=park`) |
| Selected vertices | 41 (31 water, 10 park) |
| Invalid geometries | 0 |
| Excluded bbox-crossing ways | 4 (OSM way ids 102025449, 355383788, 440894505, 547460129) |
| Candidate bbox (W,S,E,N) | `[89.550509, 22.8112312, 89.5638559, 22.8173958]` |
| Candidate format / size | GeoJSON FeatureCollection, Polygon geometries, 3,395 bytes |
| Candidate SHA-256 | `ce41a02a91af77b3f5d76b4e8acce21fcdb5ff8d571a6ee3f34b8b704df33d04` |
| Deterministic rerun | Same SHA-256 on the same snapshot and script |
| Candidate location | Kept in the system temp folder outside the repository; not committed |
| OSM edit timestamp range in selection | 2017-03-13T06:33:46Z to 2018-01-09T09:46:33Z (edit metadata only) |
| OSM way version range | 1 to 2 |

Geodesic areas (pyproj on the CRS ellipsoid; not degrees squared):

| Group | Features | Vertices | Geodesic area (m²) |
|---|---:|---:|---:|
| Water (`natural=water`) | 3 | 31 | 2,753.910 |
| Park (`leisure=park`) | 2 | 10 | 4,014.447 |
| Total | 5 | 41 | 6,768.356604 |

The exact candidate file and raw OSM snapshot are not in git. Reproduce the
candidate outside the repository with:

```bash
python backend/scripts/mission024_khulna_pilot.py \
  --snapshot <local-osm-xml> \
  --candidate-out <outside-repo-geojson>
```

## 4. Technical qualification result

Technical qualification **passed** for the preparation package:

- snapshot and candidate checksums and sizes are recorded;
- selection is non-boundary only and deterministic;
- all 5 selected geometries are valid closed polygons fully inside the requested
  bbox; 4 bbox-crossing ways were excluded;
- candidate CRS is explicit (EPSG:4326) with longitude/latitude order;
- candidate extent is narrower than the requested bbox;
- OSM edit timestamps are correctly separated from observation time and marked
  as not observation dates;
- no Khulna administrative boundary is used, inferred or adjusted; the 9+1 vs
  9+5 boundary discrepancy and ADM-09 rejection remain unchanged.

## 5. Governance gates (blocked)

The technical preparation package did **not** create an approval record. It
cannot be ingested or published under current governance:

1. **No explicit curator approval exists.** No curator or admin requested,
   approved or decided a pilot admission; no approval was impersonated.
2. **Licence review is not approved.** `ODbL-1.0` remains `unreviewed` in
   TERRAMAP and all five permission actions (`internal_view`,
   `internal_analysis`, `public_view`, `public_download`, `redistribution`) are
   `false`. Even an admission approval request would be refused while the
   licence is not approved and permissions do not cover the requested actions.
3. **`INGEST_SYNTHETIC_ONLY` remains active.** Real source permissions are
   false. A real source needs an approved, exact-match pilot admission; ordinary
   ingestion refuses it.
4. **ODbL share-alike obligations need a human decision.** Adapted databases and
   derived products may carry attribution/share-alike obligations; this is a
   licence decision, not an engineering choice.
5. **Single OSM snapshot is not a time series.** No observation start/end is
   recorded (`observation_precision: "unknown"`), and no real-world temporal
   comparison is claimed. OSM completeness and positional accuracy are not
   established by this package.

## 6. Required human actions before any ingestion

A human curator/admin must, in order:

1. review ODbL-1.0 and record a licence review decision and permission set in
   the reference records (attribution text `© OpenStreetMap contributors`,
   internal-only limits and share-alike implications reviewed);
2. explicitly submit and approve a `pilot_admission` for exactly this dataset
   slug, version label, licence, candidate SHA-256 and 3,395-byte size, bbox,
   and allowed actions limited to `internal_view` and `internal_analysis`;
3. ensure requester and decider are authorised roles and the decision is audited
   (`pilot.admission_requested`, `pilot.admission_decided`);
4. only after approval, run ingestion with the candidate bytes whose checksum
   matches the admission; any mismatch, changed bbox or unapproved action blocks
   with `PILOT_ADMISSION_MATCH` / `PILOT_ADMISSION_APPROVED` /
   `PILOT_SUBSET_APPROVED`;
5. review any draft derived product separately before publication; do not publish
   real Khulna data or claim a temporal series from this snapshot.

Until all steps exist, status remains **blocked / pending** and no real ingestion
or publication is authorised.
