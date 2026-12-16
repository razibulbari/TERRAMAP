# Mission 019 — Dataset qualification matrix

- **Mission:** 019
- **Date:** 2026-12-15
- **Machine-readable records:** `docs/quality/mission-019-sources.json`
- **Gate evaluation:** `docs/quality/mission-019-qualification.json`
- **Decision:** **no source is approved for internal use, publication or redistribution.**
  No source passed technical qualification because no file was inspected.

## 1. Status model

The model preserves the existing default-deny permission architecture (ADR-008).
Technical qualification and legal permission are separate gates. A source can be
technically qualified while remaining legally unapproved, or licence-reviewed
while remaining technically unqualified.

| Status | Meaning | Required evidence | Effect on use |
|---|---|---|---|
| `DISCOVERED` | Source identified, not yet assessed | Source identity | No permission |
| `METADATA_REVIEWED` | Provider metadata examined | Coverage, format, lineage, separate temporal fields, metadata evidence | No permission |
| `TECHNICALLY_QUALIFIED` | Technical characteristics verified from the file | File inspected, CRS independently verified, SHA-256 and file evidence | Still no permission |
| `LICENCE_REVIEWED` | Terms examined and all five permission decisions documented | Licence name, URL/evidence, terms note, attribution, all five term assessments and approved decisions (all false until approval) | Still no approval |
| `INTERNAL_USE_APPROVED` | Internal view and analysis explicitly approved | Technical + licence evidence, internal permissions true, terms support internal use | Internal view/analysis only |
| `PUBLICATION_APPROVED` | Public visualization approved | Internal approval plus `public_view` approved and supported by terms | Adds public view |
| `REDISTRIBUTION_APPROVED` | Download/redistribution approved | Publication approval plus `public_download` and `redistribution` approved and supported by terms | Adds download and redistribution |
| `QUARANTINED` | Material uncertainty or known restriction | Any blocking gate failure or a recorded quarantine reason | No permission; cannot publish |
| `REJECTED` | Unsuitable for the intended use | Documented reason | No permission; cannot publish |

The executable rules are in `backend/app/modules/qualification/service.py`.
`terms_assessment` records what the source terms appear to say. `permissions`
records approved uses. Every record in the manifest has all five permissions set
to `false`, and the gate evaluation reports `any_allowed_to_ingest = false`,
`any_allowed_to_publish = false`, `any_allowed_to_redistribute = false`.

## 2. Status summary

| Effective status | Count | Source IDs |
|---|---:|---|
| `LICENCE_REVIEWED` | 18 | TER-01, TER-02, TER-03, TER-04, TER-05, HYD-01, HYD-02, HYD-03, HYD-05, ENV-02, ENV-03, ENV-04, ENV-05, SAT-01, SAT-02, HUM-03, HUM-04, HUM-05 |
| `METADATA_REVIEWED` | 1 | ADM-08 |
| `QUARANTINED` | 12 | ADM-01, ADM-02, ADM-03, ADM-04, ADM-05, TER-06, HYD-04, HYD-06, HYD-07, ENV-06, HUM-06, HUM-07 |
| `REJECTED` | 3 | ADM-06, ADM-07, ADM-09 |
| **Approved statuses** | **0** | none |

`LICENCE_REVIEWED` does not mean approved. It means the provider terms were
examined and the five use decisions were documented. Each of those sources is
still blocked at technical qualification and at explicit approval.

## 3. Use-specific permission matrix

Legend for documented terms: **P** = permitted, **R** = restricted/conditional,
**U** = unclear, **X** = prohibited. The `Approved` column is the actual
TERRAMAP decision; every row is `none`.

| Source ID | Status | Internal view | Internal analysis | Public view | Public download | Redistribution | Approved |
|---|---|---|---|---|---|---|---|
| ADM-01 | QUARANTINED | P | P | P | P | P | none |
| ADM-02 | QUARANTINED | X | X | X | X | X | none |
| ADM-03 | QUARANTINED | U | U | U | U | U | none |
| ADM-04 | QUARANTINED | P | P | P | P | P | none |
| ADM-05 | QUARANTINED | P | P | P | P | P | none |
| ADM-06 | REJECTED | R | R | X | X | X | none |
| ADM-07 | REJECTED | R | R | X | X | X | none |
| ADM-08 | METADATA_REVIEWED | U | U | U | U | U | none |
| ADM-09 | REJECTED | P | P | R | R | R | none |
| TER-01 | LICENCE_REVIEWED | P | P | P | P | P | none |
| TER-02 | LICENCE_REVIEWED | P | P | P | P | P | none |
| TER-03 | LICENCE_REVIEWED | P | P | P | P | P | none |
| TER-04 | LICENCE_REVIEWED | P | P | P | P | P | none |
| TER-05 | LICENCE_REVIEWED | P | P | P | P | P | none |
| TER-06 | QUARANTINED | R | R | R | R | R | none |
| HYD-01 | LICENCE_REVIEWED | P | P | R | R | R | none |
| HYD-02 | LICENCE_REVIEWED | P | P | R | R | R | none |
| HYD-03 | LICENCE_REVIEWED | P | P | R | R | R | none |
| HYD-04 | QUARANTINED | R | R | R | R | R | none |
| HYD-05 | LICENCE_REVIEWED | P | P | P | P | P | none |
| HYD-06 | QUARANTINED | X | X | X | X | X | none |
| HYD-07 | QUARANTINED | R | R | U | U | U | none |
| ENV-02 | LICENCE_REVIEWED | P | P | P | P | P | none |
| ENV-03 | LICENCE_REVIEWED | P | P | P | P | P | none |
| ENV-04 | LICENCE_REVIEWED | P | P | P | P | P | none |
| ENV-05 | LICENCE_REVIEWED | P | P | P | P | P | none |
| ENV-06 | QUARANTINED | R | R | X | X | X | none |
| SAT-01 | LICENCE_REVIEWED | P | P | P | P | P | none |
| SAT-02 | LICENCE_REVIEWED | P | P | P | P | P | none |
| HUM-03 | LICENCE_REVIEWED | P | P | P | P | P | none |
| HUM-04 | LICENCE_REVIEWED | P | P | P | P | P | none |
| HUM-05 | LICENCE_REVIEWED | P | P | P | P | P | none |
| HUM-06 | QUARANTINED | U | U | U | U | U | none |
| HUM-07 | QUARANTINED | R | R | U | U | U | none |

The provider terms being permissive is not an approval. Publication still needs
`PUBLICATION_APPROVED`; download and redistribution still need
`REDISTRIBUTION_APPROVED`; both require technical qualification and a curator
decision.

## 4. Reasons for each blocked or rejected source

| Source ID | Decision | Reason | Next step |
|---|---|---|---|
| ADM-01 | Quarantined | Existing ADM-01 quarantine (V-03); HDX `isopen=false` unexplained (V-04); CRS and Khulna geometry not file-verified; 2010 boundary vintage; city corporation/city thana mismatch | Resolve V-03/V-04; obtain a curator ruling; inspect the file only after approval |
| ADM-02 | Quarantined | SoB purchase terms forbid reproduction, alteration/display and export without written permission; BUTM 2010 has no verified PROJ pipeline | Written agreement from SoB/BBS; verified BUTM pipeline |
| ADM-03 | Quarantined | Discovery portal; no separate licence; rights depend on the data provider; no authoritative boundary dataset with reuse terms | Identify a specific product and its provider terms |
| ADM-04 | Quarantined | Same BBS/OCHA lineage as ADM-01 (R1); ADM3 count 544 differs from COD-AB 507; CRS and Khulna presence not file-verified | Resolve R1; verify the file and unit composition |
| ADM-05 | Quarantined | Bangladesh lineage, CRS, vintage and Khulna feature count not verified; possible overlap with HDX/BBS upstream | Check release lineage and inspect the file |
| ADM-06 | Rejected | GADM licence allows academic/non-commercial use only; redistribution and commercial use need prior permission | Do not use for TERRAMAP publication |
| ADM-07 | Rejected | GAUL 2015 terms are restrictive/conflicting and say the data cannot be distributed to the general public | Do not use unless FAO written permission is obtained |
| ADM-08 | Metadata reviewed | Licence, CRS, Khulna presence and boundary vintage for GAUL 2024/2025 not verified | Review the specific release |
| ADM-09 | Rejected | OSM is not an authoritative survey; completeness unverified; ODbL share-alike reaches adapted databases | Do not represent as an official boundary |
| TER-06 | Quarantined | Dual CC BY-NC 4.0 / ODbL licence; ODbL share-alike; original full-dataset redistribution needs written permission; registration required | Curator decision on licence route; check delta suitability |
| HYD-04 | Quarantined | Dual CC BY-NC 4.0 / ODbL; share-alike and written-permission conditions; documented delta/bifurcation limitations | Curator decision; local validation before any delta hydrology |
| HYD-06 | Quarantined | Existing ALL-RIGHTS-RESERVED quarantine; licence evidence and CRS not re-verified; single-event extent | Written terms; inspect CRS if permitted |
| HYD-07 | Quarantined | Paid and residency-restricted BWDB access; no open licence found; BRIMS data provisional | Clarify terms; use only as external validation if permitted |
| ENV-06 | Quarantined | BFD/BFIS copyright; commercial reproduction/resale needs prior written permission; class accuracy varies widely | Written permission; do not publish |
| HUM-06 | Quarantined | Exact CC BY version unresolved; release vintage unclear; commercial Atlas/API terms differ; no Khulna accuracy assessment | Confirm terms and vintage |
| HUM-07 | Quarantined | No open BBS licence found; aggregate table reuse unclear; microdata restricted to on-site/NDA use | Written BBS permission |

## 5. Source lineage register

| Lineage family | Sources | Producer / intermediaries | Finding |
|---|---|---|---|
| BBS administrative geometry | ADM-01, ADM-04 | Bangladesh Bureau of Statistics → OCHA/HDX → geoBoundaries | geoBoundaries is a derived copy, not an independent survey. R1 remains unresolved. |
| National official mapping | ADM-02, ADM-03, ADM-08 | Survey of Bangladesh / NSDI / FAO | SoB product terms forbid display; NSDI is a portal; FAO releases need separate review. |
| World Bank compilation | ADM-05 | World Bank (country lineage unstated) | Country-specific lineage must be checked before treating it as independent of HDX/BBS. |
| GADM / OSM community | ADM-06, ADM-09 | GADM / OSM contributors | Not suitable for authoritative public boundary use. |
| TanDEM-X / radar / optical DEMs | TER-01, TER-02, TER-03, TER-04, TER-05 | DLR/Airbus/ASTER/SRTM/AW3D30 with gap filling | All are surface models (DSM or radar surface), not bare-earth surveyed terrain. |
| MERIT | TER-06, HYD-04 | University of Tokyo, derived from SRTM/AW3D30 and water masks | Bias-reduced/model-derived; dual licence and share-alike restrictions. |
| HydroSHEDS family | HYD-01, HYD-02, HYD-03 | WWF/McGill from SRTM conditioning | Model-derived routing; not observed flow or gauged discharge. |
| Observed water/rainfall | HYD-05, HYD-07 | JRC from Landsat; BWDB from gauges | JRC is observed/classified surface water; BWDB is in-situ but paid/restricted. |
| Satellite land cover | ENV-02, ENV-03, ENV-04, ENV-05, SAT-01, SAT-02 | ESA/CLMS/Google-WRI/NASA/USGS | Provider metadata reviewed; no Khulna file validation. |
| National land cover | ENV-06 | Bangladesh Forest Department/BFIS | Copyrighted; permission required. |
| Population models / census | HUM-03, HUM-04, HUM-05, HUM-06, HUM-07 | WorldPop/JRC/Meta-CIESIN/Kontur/BBS | Models redistribute estimates, not source census records. BBS census reuse is restricted/unclear. |

## 6. Quarantine and rejection register

- **Quarantined (12):** ADM-01, ADM-02, ADM-03, ADM-04, ADM-05, TER-06, HYD-04,
  HYD-06, HYD-07, ENV-06, HUM-06, HUM-07.
- **Rejected (3):** ADM-06, ADM-07, ADM-09.
- **Not approved for any use (34):** all sources.

The qualification module enforces the rule that a quarantined, rejected,
licence-reviewed or metadata-reviewed source resolves to no permission. A
quarantined or rejected source cannot silently enter a publication workflow.

## 7. Repeatable process

1. Add or update a record in the manifest with provider, dataset, coverage,
   temporal dates, format, declared CRS, lineage, licence evidence, terms
   assessment and outstanding questions.
2. Run `python scripts/mission019_qualification.py` from `backend/` to validate
   the record against the rules and regenerate the evaluation.
3. Run `python -m pytest -q tests/unit/test_source_qualification.py`.
4. A curator records any real approval through the existing curation workflow
   (licence review plus one permission at a time) and only after the source has
   technical evidence from an inspected file.
5. The existing `INGEST_SYNTHETIC_ONLY` guard stays active until a source has
   passed all applicable gates. No real ingestion is authorised in Mission 019.

## 8. Mission 020 update — file-verified statuses

Mission 020 supersedes the status summary above with file-level evidence:

- Updated manifest and evaluation: `docs/quality/mission-020-sources.json` and
  `docs/quality/mission-020-qualification.json`.
- Status counts (34 sources): `TECHNICALLY_QUALIFIED` 2 (TER-01, ENV-02),
  `LICENCE_REVIEWED` 16, `METADATA_REVIEWED` 1, `QUARANTINED` 12, `REJECTED` 3;
  approved statuses 0; allowed to ingest/publish/redistribute all `false`.
- Each assessment now has a `stages` object with nine independent flags:
  `source_discovered`, `metadata_reviewed`, `licence_reviewed`, `file_obtained`,
  `file_inspected`, `technical_qualified`, `geographic_qualified`,
  `intended_use_permissions_approved`, `ingestion_approved`.
- ADM-01 and ADM-04 pass file inspection and technical qualification but remain
  `QUARANTINED` (geographic/governance gates not met); ADM-05 fails technical
  and geographic qualification; TER-01 passes horizontal technical qualification
  only; ENV-02 passes technical and narrow geographic qualification.
- The repeatable process is now:
  1. `python scripts/mission020_file_audit.py --input-dir <downloaded files>`
     writes `docs/quality/mission-020-file-inspection.json`;
  2. `python scripts/mission020_qualification.py` overlays evidence and evaluates
     the manifests;
  3. run the qualification and inspection unit tests.
- No permissions were approved. Technical qualification is still separate from
  licence approval and no source may be labelled approved.
