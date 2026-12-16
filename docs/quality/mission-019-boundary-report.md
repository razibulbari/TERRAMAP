# Mission 019 — Khulna administrative boundary qualification report

- **Mission:** 019
- **Date:** 2026-12-15
- **Scope:** Khulna District, Bangladesh.
- **Outcome:** **no boundary dataset is qualified for ingestion, public
  visualization or redistribution.** No authoritative boundary source was
  confirmed. No file was downloaded or inspected in Mission 019.
- **Mission 020 update:** file-level checks of HDX COD-AB v03, geoBoundaries
  gbOpen BGD and World Bank Admin 2 were completed. V-242 is closed as a
  file-check task. The Khulna boundary is still not qualified. See
  `docs/quality/mission-020-boundary-qualification.md` for the current findings;
  the Mission 019 assessment below is retained as the metadata baseline.

## 1. Candidates assessed

| Candidate | Version | Original producer / lineage | Published counts | Declared CRS | Licence position | Status |
|---|---|---|---|---|---|---|
| HDX COD-AB Bangladesh | v03 | BBS → OCHA/HDX | 8 divisions, 64 districts, 507 COD ADM3 (495 upazilas + 12 city corporations); Khulna not feature-verified | not stated in HDX metadata; secondary page says EPSG:4326, unverified | CC BY-IGO; `isopen=false` unexplained; ADM-01 quarantined | Quarantined |
| geoBoundaries gbOpen BGD | v6 / ADM2-16705992, ADM3-5055444 | BBS/OCHA ROAP → geoBoundaries | 64 ADM2, 544 ADM3; boundary year 2020; build 2023-12-12 | not stated in API; method paper says WGS84, unverified | CC BY 3.0 IGO upstream; R1 lineage conflict | Quarantined |
| World Bank Official Boundaries | v3 | World Bank; country lineage not stated | Global Admin 0-2; Bangladesh/Khulna count not verified | not stated in reviewed catalog page | CC BY 4.0; possible HDX/BBS overlap | Quarantined |
| Survey of Bangladesh maps/GIS | product record 2023 (upazila GIS ongoing) | SoB | 64 district sheets, 492 upazila sheets; not polygon feature counts | BUTM 2010, WGS84 datum, Transverse Mercator (catalogue) | Purchase terms forbid reproduction, alteration/display and export without written permission | Quarantined |
| Bangladesh NSDI | portal | SoB with JICA / varied uploaders | Catalogue counts not boundary counts | varies; one entry says BUTM 2010 | portal terms only; no separate licence | Quarantined |
| FAO GAUL 2015 | 2015 | FAO | global ADM2; Khulna count not verified | not verified | restrictive; cannot distribute to general public | Rejected |
| GADM | 4.1 | GADM | global ADM0-ADM5; Khulna count not verified | not established | academic/non-commercial; redistribution needs permission | Rejected |
| OpenStreetMap / Geofabrik | rolling | OSM contributors | no fixed count | not verified for filtered extract | ODbL share-alike; completeness unverified | Rejected as authoritative |

Sources and full evidence: `docs/quality/mission-019-sources.json`,
`docs/quality/mission-019-source-inventory.md` and
`docs/quality/mission-019-licence-register.md`.

## 2. What was verified

- Provider identity and published metadata for the candidates above, accessed
  2026-12-15.
- Published national feature counts where the provider states them: COD-AB 64
  districts/507 ADM3; geoBoundaries 64 ADM2/544 ADM3.
- Licence statements and source URLs for each candidate.
- The existing TERRAMAP region model: Khulna District is modelled as 9 upazilas
  plus 5 city thanas (14 units); COD-AB/geoBoundaries ADM3 model Khulna City
  Corporation as one unit. This is a real modelling conflict, not a file defect.
- The existing ADM-01 quarantine and the seed catalogue record.

## 3. What was not verified

| Boundary check | Result |
|---|---|
| Khulna District feature exists in a candidate file | Not checked; no file downloaded |
| Khulna P-code or identifier | Not checked; no identifier invented |
| Feature count against file metadata | Not checked; only provider counts recorded |
| Polygon validity (`ST_IsValid`) | Not run |
| Geometry type and multipart representation | Not run |
| Duplicate identifiers or duplicate features | Not run |
| Unexpected overlaps between units | Not run |
| Spatial containment (district contains upazila) | Not run |
| Gaps in coverage | Not run |
| Geographic extent against independent reference | Not run |
| CRS and coordinate plausibility | Not run; no file |
| Names and spelling variants | Not checked against a file |
| Attribute completeness | Not checked against a file |
| Boundary effective date / vintage | Provider metadata only; no file evidence |
| Positional accuracy | No provider publishes a Khulna accuracy statement |

Visual inspection was not used as proof. No download was made because no source
passed the licensing/governance gates and no data-use approval exists.

## 4. Preferred candidate and why

If a governance decision and a controlled file inspection are authorised later,
**HDX COD-AB v03 is the preferred candidate for internal analysis** because:

- it names BBS as the original producer and uses a documented P-code system;
- it publishes a coherent administrative hierarchy and explains the COD ADM3
  composition (495 upazilas + 12 city corporations);
- its licence terms (CC BY-IGO) appear to permit use with attribution.

This preference is conditional. It is **not** an approval: ADM-01 is quarantined
(V-03), the `isopen=false` flag is unexplained (V-04), the CRS is not verified,
the geometry is 2010 vintage, and the city-corporation/city-thana hierarchy
conflict must be settled in writing. If public publication is required, the
authoritative route remains a written agreement with SoB/BBS; the purchase terms
currently forbid display and reproduction.

**Alternative if HDX cannot be used:** geoBoundaries ADM2 has clear upstream
lineage and licence metadata but shares the same BBS/OCHA source; it does not
resolve R1 and its ADM3 count differs. World Bank v3 has a clean CC BY 4.0 label
but country lineage is unstated. Neither is preferable without resolving those
questions.

## 5. Quarantined and rejected candidates

- **Quarantined:** HDX COD-AB (ADM-01), SoB (ADM-02), NSDI (ADM-03),
  geoBoundaries (ADM-04), World Bank (ADM-05).
- **Rejected:** GADM (ADM-06), FAO GAUL 2015 (ADM-07), OpenStreetMap as an
  authoritative boundary (ADM-09).
- **Metadata reviewed only:** FAO GAUL 2024/2025 (ADM-08); licence and file
  checks remain open.

## 6. Suitability conclusions

| Use | Is any candidate suitable now? | Reason |
|---|---|---|
| Internal analysis | **No, not yet** | Technical file checks and licence/governance approval are missing. HDX is the preferred candidate after those gates. |
| Public visualization | **No** | No source is both technically verified and approved for public view. HDX/geoBoundaries/World Bank have permissive labels but unresolved governance/lineage and no technical verification. |
| Public download | **No** | No source has redistribution approval; default deny. |
| Redistribution | **No** | No source has written permission or an approved redistribution decision. |
| Representing as official/authoritative boundary | **No** | No authoritative source was confirmed. No candidate may be labelled official. |

No boundary file was ingested, no row was added to the catalogue, no layer was
published and no Khulna geometry exists in TERRAMAP from this mission.
