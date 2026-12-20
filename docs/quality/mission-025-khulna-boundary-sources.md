# Mission 025 — Khulna administrative boundary source comparison

Status: **BLOCKED — not resolved, not published**. The `9+1` versus `9+5`
discrepancy is best explained by administrative hierarchy and feature
packaging, not by five extra upazilas, but TERRAMAP does not claim a formal
resolution. No boundary geometry was acquired, published or qualified in
Mission 025.

## 1. Question

Mission 020 recorded two administrative representations for Khulna District:

- HDX COD-AB v03: one city corporation and nine upazilas (`9+1` packaging at
  ADM3);
- geoBoundaries gbOpen BGD: nine upazilas plus five city thanas (`9+5`,
  fourteen ADM3 children).

Mission 025 investigated whether this is a hierarchy/packaging difference, a
vintage/lineage difference, a boundary error, or a genuine boundary change.

## 2. Source comparison

Access date for web sources: 2026-12-20. Entries marked “Mission 020” were
inspected by file in that mission; this mission did not redownload them.

| Publisher | Dataset title | Publication date | Administrative level | Geographic coverage | Licence | Source URL | Version | Geometry available | Known limitations | Evidence supporting its interpretation |
|---|---|---|---|---|---|---|---|---|---|---|
| Bangladesh Bureau of Statistics (BBS) | Population and Housing Census 2022 — Khulna district report (secondary research discovery) | 2022 census; report URL discovered 2026-12-20 | District, upazila, city corporation, metropolitan thana | Khulna District | Not verified for reuse; do not redistribute until reviewed | https://objectstorage.ap-dcc-gazipur-1.oraclecloud15.com/n/axvjbnqprylg/b/V2Ministry/o/office-bbs/2026/4/f4c41bcc-cfd6-408e-870c-ce3c9bda38cb.pdf | 2022 census report | No (tabular report, not boundary geometry) | Not redownloaded or independently extracted in Mission 025; secondary research summary only; no geometry | Research indicates BBS reports one city corporation, nine upazilas and five metropolitan thanas, with the five thana populations summing to the Khulna City Corporation total (719,557). This separates the city corporation from its internal metropolitan thanas. |
| Khulna District Administration | Upazila Parishad list (official district website) | Not stated on page | Upazila list | Khulna District | Not verified for reuse | https://khulna.gov.bd/pages/static-pages/upazila-parisad-list-c3cd3b-69810876a31054345f1d80fe | Current page | No (list only) | List page only; no boundary geometry, boundary date or licence statement | Lists the district's upazila parishads; supports the nine-upazila picture but not the city-corporation/thana packaging. |
| OCHA / HDX (sourced from BBS) | COD-AB Bangladesh (Common Operational Datasets — Administrative Boundaries) | Metadata review 2025-06-01; feature `valid_from` 2023-05-21; Mission 020 lineage notes 2010-vintage source | ADM0–ADM3 | Bangladesh national, including Khulna ADM2 and ADM3 | CC BY-IGO (HDX `isopen=false` unresolved, V-04); no approval | https://data.humdata.org/dataset/cod-ab-bgd (metadata API: https://data.humdata.org/api/3/action/package_show?id=cod-ab-bgd) | v03 | Yes (GeoJSON/shapefile ZIPs) per Mission 020 inspection; quarantined, not qualified for publication | 507 ADM3 = 495 upazilas + 12 city corporations (national); Khulna ADM2 exists; hierarchy models Khulna City Corporation as one ADM3 and omits the five metropolitan thanas; 2010-vintage lineage; no local accuracy evidence; V-03/V-04/R1 governance gates open | Packaging is `9 upazilas + 1 city corporation`. Treats the city corporation as a single ADM3 unit; does not claim five extra upazilas. |
| geoBoundaries (William & Mary geoLab), republisher | gbOpen Bangladesh ADM2 / ADM3 | Build 2023-12-12; boundary year 2020 | ADM2 / ADM3 | Bangladesh national, including Khulna ADM2 and 14 Khulna ADM3 children | CC BY 3.0 IGO upstream (republished); no approval | https://www.geoboundaries.org/api/current/gbOpen/BGD/ADM2 and https://www.geoboundaries.org/api/current/gbOpen/BGD/ADM3 | gbOpen v6 build 2023-12-12 | Yes (GeoJSON) per Mission 020 inspection; quarantined, not qualified for publication | 64 ADM2 and 544 ADM3; Khulna's 14 ADM3 are 9 upazilas + 5 city thanas; cites legacy 2015 HDX lineage; national outline differs from HDX; `shapeISO` empty and no parent P-code field; not an independent survey | Packaging is `9 upazilas + 5 city thanas`; the five thanas are subdivisions of Khulna City Corporation, not five additional upazilas. Shows why counting ADM3 children yields “9+5”. |
| OpenStreetMap contributors | Khulna relation 14326913 (community boundary relation) | Rolling; no fixed vintage | OSM administrative relation | Khulna area (not verified for this mission) | ODbL 1.0 | https://www.openstreetmap.org/relation/14326913 | Rolling current relation | Available in OSM, not downloaded or inspected here | Community-mapped, variable completeness, no authoritative survey status, no verified lineage or date | Not authoritative. Not used to resolve the discrepancy. |
| World Bank | Official Boundaries — Admin 2 | Version 2 catalog metadata observed 2026-12-10 (Mission 020 noted v3); no fixed boundary vintage stated | ADM2 | Global; 64 Bangladesh ADM2 features in Mission 020 | CC BY 4.0; no approval | Mission 020 report citation (see docs/quality/mission-020-boundary-qualification.md) | v2 metadata (v3 noted earlier) | Yes (global GeoJSON) per Mission 020; not acquired in Mission 025; quarantined | Khulna geometry incompatible with HDX/geoBoundaries: area 2,034.619 km² vs 3,633.627 / 3,625.144 km²; centroid offset 25.7 km; Hausdorff 27.472 km; country lineage/vintage unstated | Does not support either hierarchy packaging; adds a third, incompatible geometry. Rejected for this pilot. |

## 3. Assessment

1. **Hierarchy and packaging is the strongest explanation.** BBS reports the
   five metropolitan thanas as subdivisions of Khulna City Corporation, and
   their 2022 populations sum to the KCC total. A representation that treats
   KCC as one unit yields `9+1`; a representation that splits KCC into five
   metropolitan thanas yields `9+5`. The five thanas are not five additional
   upazilas.
2. **Vintage and lineage also differ.** HDX COD-AB documents `valid_from`
   2023-05-21 but has a 2010-vintage lineage according to Mission 020;
   geoBoundaries v6 is a 2023-12-12 build citing a legacy 2015 HDX source.
   Neither is an independent survey and their national outlines differ.
3. **No evidence of a formal boundary change was found.** Nothing inspected in
   this mission shows a 9-to-14 upazila change; the counts differ because the
   unit being counted differs (city corporation vs metropolitan thanas).
4. **The discrepancy is not resolved for publication.** Final resolution
   requires primary evidence (BBS/authoritative administrative definition and
   qualified geometry) and cleared governance/licence gates. Mission 020
   already found HDX `isopen=false` unresolved (V-04), ADM-01 quarantine
   (V-03), the R1 lineage/licence ruling open, and incompatible geometry
   between sources.

## 4. Governance outcome

- Administrative boundary qualification remains **BLOCKED**.
- No boundary is published or used as a geographic mask, region row or layer.
- The acquisition manifest carries `boundary_status: blocked` and marks all
  Khulna subsets as provisional planning envelopes, never as authoritative
  boundaries.
- Resolving this in a later mission requires explicit human governance and
  licence decisions plus primary geometry verification; a newer source date
  alone is not sufficient.
