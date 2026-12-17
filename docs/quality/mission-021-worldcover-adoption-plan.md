# Mission 021 — WorldCover adoption plan and seed reconciliation

- **Date:** 2026-12-17
- **Status:** Seed facts reconciled; real WorldCover adoption remains blocked
- **Guards:** `INGEST_SYNTHETIC_ONLY` stays active. No WorldCover asset or real
  data record was created.

## 1. Seed reconciliation

The seed row `env-02-esa-worldcover` / `2021-v200` had placeholder metadata:
description accuracy `75%`, no publication date, no observation end, no source
URL and no quality summary.

The seed now states:

| Fact | Value | Basis |
|---|---|---|
| Dataset description | Global 10 m land cover, 11 classes; global product accuracy **76.7% ± 0.5**, explicitly **not Khulna-local accuracy**; catalogue record only | Mission 020 PUM/PVR evidence |
| Version label | `2021-v200` unchanged | Existing row preserved |
| Status | `draft` preserved | No publication |
| Observation start / end | `2021-01-01` / `2021-12-31` | Yearly 2021 product |
| Publication date / precision | `2022-10-28` / `day` | Mission 020 release evidence |
| Source URL | `https://esa-worldcover.org/en/data-access` | Mission 020 source record |
| Quality summary | Global product accuracy `76.7% ± 0.5`; scope global, not local | Mission 020 |

`_reconcile_worldcover_metadata()` runs on every `seed()` call. It changes only
legacy placeholder values and writes one audit event
`seed.worldcover_metadata_reconciled` with before/after facts. A second seed
run makes no change and writes no new event. It never changes status, assets or
permissions. A row already edited by a curator to other values is not
overwritten.

## 2. What is known from Mission 020

- Tile inspected: `ESA_WorldCover_10m_2021_v200_N21E087_Map.tif`.
- Size 81,771,213 bytes; SHA-256
  `a652fbd8e327ceb600d309f1934223a8d95d7ab0902dbc524c830aba9587b160`.
- 36,000 × 36,000 uint8; EPSG:4326; extent `[87, 21, 90, 24]`.
- Global product accuracy 76.7% ± 0.5. No Khulna-local accuracy exists.
- Khulna AOI fits inside one tile `N21E087`.
- The full global tile inventory was not obtained. This plan does not invent
  tile names or claim coverage outside the inspected tile.
- Terms evidence: CC BY 4.0 attribution text `© ESA WorldCover project /
  Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover
  consortium`.

## 3. Planned multi-asset version (not stored)

If a curator later approves adoption, a **separate draft version** should be
created. Do not add assets to the existing metadata-only version.

Manifest shape to evaluate when permission exists:

```json
{
  "schema_version": 1,
  "expected_assets": [
    {
      "asset_key": "N21E087",
      "role": "tile",
      "required": true,
      "tile_id": "N21E087",
      "expected_filename": "ESA_WorldCover_10m_2021_v200_N21E087_Map.tif",
      "expected_sha256": "a652fbd8e327ceb600d309f1934223a8d95d7ab0902dbc524c830aba9587b160",
      "expected_size_bytes": 81771213,
      "crs_srid": 4326,
      "bbox_4326": [87, 21, 90, 24],
      "resolution_m": 10,
      "product_version": "v200",
      "acquisition_date": "2021-12-31"
    }
  ],
  "coverage_bbox_4326": [87, 21, 90, 24],
  "notes": "Planned Khulna AOI coverage from one inspected WorldCover tile. No global inventory is claimed."
}
```

## 4. Blockers before real adoption

1. Human licence review and approval of CC-BY-4.0 is not recorded. All
   permissions stay deny.
2. `INGEST_SYNTHETIC_ONLY` blocks real ingestion; it must not be bypassed.
3. No Khulna boundary is qualified, so the AOI coverage bbox is a plan only,
   not an authoritative boundary.
4. Real storage/acquisition procedure and provenance reference need curator
   approval.
5. Publication, download and redistribution need separate decisions. Public
   visibility, download and redistribution are not implied by CC BY 4.0 here.

## 5. Verdict

WorldCover seed/version facts are reconciled with audit. Multi-asset adoption
is technically prepared. Real WorldCover adoption is **blocked** pending human
governance decisions.
