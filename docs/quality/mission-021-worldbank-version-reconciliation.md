# Mission 021 — World Bank version reconciliation

- **Date:** 2026-12-17
- **Dataset:** World Bank `0038272` (Bangladesh administrative boundaries; ADM-05)
- **Status:** Evaluated; ADM-05 remains quarantined; no data ingested

## 1. Question

Mission 019 observed the World Bank portal showing Version 3 (Latest, dated
21 October 2026) for the infrastructure-data path. Mission 020 inspected a file
from the `/2/` path (`WB_GAD_ADM2.geojson`). Which version is current, and does
the file inspected represent the latest release?

## 2. Evidence checked (retrieved 2026-12-16)

- The dataset identifier is the same: `0038272`.
- Live main portal page and the `/infrastructure-data/...` page both showed
  **Version 2 (Latest)** with metadata last updated **2026-12-10**.
- An earlier search-index snippet for the infrastructure-data path showed
  **Version 3 (Latest), 21 October 2026**. Mission 019 observed the same
  Oct 21 / v3 state.
- Version 3 file paths still exist and serve files (for example
  `DR0095371` paths). The portal also retains Version 2 files.
- The maintenance-log file name is `20260710_GAD_v2_Maintenance_Log.xlsx`.
- Mission 020 inspected `/2/.../WB_GAD_ADM2.geojson`: SHA-256
  `3170146a5fbe5ed0408a6a51414950ab0c932a131234fc06ce86bd9efdc09d9b`,
  497,995,795 bytes, 41,020 global features, 64 Bangladesh ADM2 features,
  CRS84, BOM attributes, 2 small overlaps, no ADM3. Khulna area
  2,034.619 km² versus HDX 3,633.627 km².

## 3. Finding

The portal's "Latest" label and the `/2/` and `/3/` file trees disagree across
time or deployment environment. The observed state on 2026-12-16 is Version 2
as the portal's current latest, while Version 3 remains hosted and was
previously labelled latest. This is consistent with a publication rollback or
a portal environment/timing difference. The evidence does **not** prove which
version is scientifically authoritative.

The file inspected in Mission 020 is Version 2. It must not be described as
Version 3, and Version 3 must not be assumed newer or better because of its
number or its earlier "Latest" label.

## 4. Decision

- Keep `ADM-05` **quarantined**.
- Do not ingest or publish World Bank boundary data.
- Do not resolve the Khulna boundary model conflict (9+1 versus 9+5).
- Record the version label and retrieval date with any future file inspection.
- If the World Bank is contacted in a later authorised mission, ask which
  version is authoritative and whether Version 2 or Version 3 supersedes the
  other. No institution was contacted in Mission 021.
- No World Bank data or permission was created or changed.

## 5. Verdict

Version discrepancy **investigated and documented**, not resolved by external
confirmation. ADM-05 remains blocked/quarantined; Khulna boundary remains
unqualified.
