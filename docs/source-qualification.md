# TERRAMAP — Real data source qualification

- **Mission:** 008
- **Date:** 2026-12-12
- **Scope:** research, source inspection and technical qualification only
- **Result:** **no dataset is approved**. One candidate is conditionally preferred,
  one alternative is named, and one authoritative route needs written permission.
- **No data was downloaded. No row was changed. No licence was approved.**

Evidence levels used below:

| Level | Meaning |
|---|---|
| **Direct** | Read in this mission from the provider's own page or API |
| **Reported** | Quoted by the source but not re-read here (page behind a login, or a third-party statement) |
| **Unverified** | Not stated by the provider; must be checked against the file |

---

## 1. Candidate source inventory

| # | Provider | Product | Type | Access | Outcome |
|---|---|---|---|---|---|
| A | Survey of Bangladesh (SoB) | 1:25,000 GIS database, district and upazila maps | Paid GDB/SHP and map sheets | Portal login, purchase | **Not qualified.** Terms forbid reproduction, alteration and display |
| B | Bangladesh NSDI (SoB with JICA) | Catalogue plus 384 registered data items, "Boundary" category | Portal | Free account | **Not qualified alone.** No SoB boundary dataset with reuse terms |
| C | OCHA / HDX | COD-AB Bangladesh, version 03 | GDB, SHP, GeoJSON, XLSX | Public download | **Qualified licence, blocked by the ADM-01 ruling** |
| D | geoBoundaries (William & Mary) | gbOpen BGD ADM0–ADM4 | GeoJSON, TopoJSON | Public download | **Preferred candidate, conditional** |
| E | World Bank | Official Boundaries, Admin 0/1/2 | SHP, GPKG, Parquet, GeoJSON | Public download | **Alternative, conditional on lineage** |
| F | GADM | Bangladesh ADM0–ADM5, version 4.1 | GPKG, SHP | Public download | **Rejected.** Non-commercial, no redistribution |
| G | FAO GAUL | 2015 and 2024 | SHP, GPKG | Public download | **Rejected** (2015); 2024 has no upazila level |
| H | OpenStreetMap | Boundary relations | GeoJSON via Overpass | Public | **Rejected as authoritative.** Share-alike, completeness unverified |

---

## 2. Provider and dataset identification

### A. Survey of Bangladesh

The SoB data service sells "12 types of data", including **"GIS Data: 1:25,000 Scale
(980 Sheets) in GDB, shp format"** and **"Digital Maps of Division, Districts,
Upazilla"**. Source: <https://data.sob.gov.bd/> and <https://sob.gov.bd/> (Direct).

The NSDI catalogue holds the product record **"GIS Database for Upazila Map"**:
ESRI Geodatabase, **BUTM 2010, datum WGS84, Transverse Mercator**, 495 upazilas,
prepared 2023 (ongoing), about 30 MB per upazila, security class "Non Restricted".
The "Sample" field is blank, and there is no download link.
Source: <https://new.nsdi.gov.bd/datacatalog> (Direct).

**Finding:** SoB sells boundary data; it does not publish an open polygon download.
The catalogue entry is a product description, not a dataset.

### B. Bangladesh NSDI

A real portal with a resource centre: 384 data items, 162 maps, 6 services.
Most data items are user uploads (cyclone clips, GeoJSON buffers), not authoritative
boundaries. The FAQ says data is "free to download and use, although specific usage
terms may vary depending on the data provider", and that SoB topographic maps may be
used as a basemap "when integrating these maps into their projects" **subject to SoB's
licensing and usage policies**.
Sources: <https://nsdi.gov.bd/iportal/web-ui/resource-center/data> and
<https://new.nsdi.gov.bd/faqs> (Direct).

**Finding:** NSDI is a discovery layer. It does not grant rights that the provider
has not granted. The JICA completion report confirms SoB shared raster basemaps
(zoom 7–15) and three vector 1:25,000 sheets, not district polygons (Reported).

### C. HDX COD-AB, version 03

Dataset id `401d3fae-4262-48c9-891f-461fd776d49b`. Description: administrative
levels 0–3, **8 divisions, 64 districts, 507 ADM3 features (495 upazilas and 12 city
corporations)**. Source organisation: **Bangladesh Bureau of Statistics (BBS)**.
Dates: boundaries created 2010-01-01, valid from 2023-05-21, reviewed 2025-06-01.
Files: Geodatabase 15.8 MB, SHP 33.1 MB, GeoJSON 37.8 MB, XLSX 633 KB.
Source: <https://data.humdata.org/api/3/action/package_show?id=cod-ab-bgd> (Direct).

The XLSX structure check lists `bgd_admin2` with **65 rows** (64 districts plus a
header row) and `bgd_admin3` with **508 rows** (507 units plus a header). The field
list includes `adm2_name`, `adm2_pcode`, `adm1_name`, `adm1_pcode`, `area_sqkm`,
`valid_on`, `valid_to`, `center_lat`, `center_lon`. Same source (Direct).

**This is the dataset the catalogue already holds as ADM-01.** The mission forbids
its use, so it is assessed and then excluded, not recommended.

### D. geoBoundaries gbOpen BGD ADM2

API record `BGD-ADM2-16705992`: canonical level **district**, **64 units**,
boundary year 2020, build date 2023-12-12, source **"Bangladesh Bureau of Statistics
(BBS), OCHA ROAP"**.
Source: <https://www.geoboundaries.org/api/current/gbOpen/BGD/ADM2/> (Direct).

Published geometry statistics, same record (Direct):

| Measure | Mean | Min | Max |
|---|---|---|---|
| Vertices per unit | 16 621 | 6 189 | 33 145 |
| Perimeter (km) | 482.07 | 194.04 | 1 489.53 |
| Area (km²) | 2 185.19 | 703.55 | 5 762.96 |

The province level (ADM1) is a *different* release: 8 divisions, source
"geoBoundaries, Wikimedia Commons", licence **CC0**. So the licence differs by level.
Level counts: ADM0 1, ADM1 8, ADM2 64, ADM3 544, ADM4 5 160.

### E. World Bank Official Boundaries

**Admin 0, 1 and 2**, formats Shapefile, GeoPackage, Parquet and GeoJSON, with an
ocean mask and additional attribute tables. Metadata last updated 2026-12-10,
version 2 or 3 depending on the page served. Classification **Public**, licence
**Creative Commons Attribution 4.0**.
Source: <https://datacatalog.worldbank.org/search/dataset/0038272/world-bank-official-boundaries> (Direct).

Lineage is **not stated on the page**. A secondary catalogue says the boundaries were
compiled from **SALB, then HDX, then national providers, then legacy World Bank
data**. Source: <https://gee-community-catalog.org/projects/wb_gad> (Reported).
That order matters: for Bangladesh the first two sources are UN and OCHA products.

### F. GADM

Version 4.1, Bangladesh is listed for download. Levels 0–5 are advertised globally;
the Bangladesh level count was not verified. Source: <https://gadm.org/data.html> (Reported).

### G. FAO GAUL

GAUL 2015 covers ADM0–ADM2 plus deeper levels "where available"; GAUL 2024 covers
**ADM1 and ADM2 only**. Source: <https://data.apps.fao.org/catalog/dataset/global-administrative-unit-layers-gaul-2024> (Reported).

### H. OpenStreetMap

Boundary relations with Bangladesh `admin_level` conventions. No official dataset
release; extraction is user-built. Source: <https://www.openstreetmap.org/copyright> (Reported).

---

## 3. Licence evidence and proposed permission matrix

### A. Survey of Bangladesh — the purchase terms

Everyone who buys SoB data must accept these terms before payment. Quoted from
<https://data.sob.gov.bd/district_map.php> (Direct):

> "1. The data/maps/documents will be treated as confidential in person and I shall
> take every possible precaution to prevent it from being lost.
> 2. No data/maps/documents will be reproduced in part, or in whole, either by
> photography or by other means.
> 3. I shall not export any data/maps/documents, their enlargement or reduction or
> traces to any foreign countries by air, land and sea routes without the permission
> in writing from Survey of Bangladesh or Ministry of Defence of Government of
> Bangladesh.
> 4. No data/maps/documents will be handed over to any unauthorized persons.
> 5. I shall not sell any data/maps/documents to anyone purchased from Survey of
> Bangladesh.
> 6. I shall not alter/modify data/maps/documents and display for any purpose."

**Reading:** term 2 forbids reproduction. Term 6 forbids modification **and display**.
Term 3 requires written permission to move data out of the country, which a hosted
platform does by design. This is a purchase agreement, not a licence, and it cannot
support a public map layer. Only term 6 alone is enough to refuse.

### B. NSDI

No separate licence. The FAQ's "free to download" sentence is followed by "specific
usage terms may vary depending on the data provider" and by a reminder to follow
SoB's policies (Direct). It grants nothing on its own.

### C. HDX COD-AB

Dataset metadata (Direct):

- `license_id`: `cc-by-igo`
- `license_title`: "Creative Commons Attribution for Intergovernmental Organisations (CC BY-IGO)"
- `license_url`: `http://creativecommons.org/licenses/by/3.0/igo/legalcode`
- `isopen`: **false**
- visibility on the page: **Public**

HDX's own description of CC BY-IGO (Direct,
<https://docs.humdata.org/about/data-licenses>):

> "you are free to share (copy and redistribute the material in any medium or format)
> and or adapt (remix, transform, and build upon the material) for any purpose, even
> commercially … you must give appropriate credit, provide a link to the license, and
> indicate if changes were made."

`isopen` is not defined on the HDX metadata reference page (Direct). It is a
classification flag, not a licence. The licence field and its URL are the legal
statement; the flag must still be explained before approval, because our catalogue
already records it as an open question in V-04.

### D. geoBoundaries

The record for ADM2 states `boundaryLicense` = **CC BY 3.0 IGO** and points
`licenseSource` at the HDX Bangladesh dataset (Direct). geoBoundaries' own site says
gbOpen is "available under licenses compatible with CC-BY 4.0 or ODbL" and that
"Attribution to geoBoundaries is required" (Reported, <https://www.geoboundaries.org/>).

**Two claims are in play:** the upstream licence (CC BY 3.0 IGO, from OCHA/BBS) and
the republisher's requirement (attribution to geoBoundaries). Both must be honoured.
The stricter one wins, which is CC BY 3.0 IGO.

### E. World Bank

"License: Creative Commons Attribution 4.0" and "This dataset is licensed under
Creative Commons Attribution 4.0" (Direct). The page also says Bank **staff** must
obtain cartographic clearance for external maps; that is an internal staff rule, not
a term for external users.

### F. GADM

> "The data are freely available for academic use and other non-commercial use.
> Redistribution or commercial use is not allowed without prior permission."

Source: <https://gadm.org/license.html> (Direct). This fails every publication
scenario that is not academic.

### G. FAO GAUL

2015: the FAO catalogue labels it CC BY-NC-SA 4.0 and states it is for non-commercial
use only and "cannot be distributed to the general public" (Reported). 2024: CC BY 4.0,
but only ADM1–ADM2 (Reported).

### H. OpenStreetMap

> "You are free to copy, distribute, transmit and adapt our data, as long as you credit
> OpenStreetMap and its contributors. If you alter or build upon our data, you may
> distribute the result only under the same license."

Source: <https://www.openstreetmap.org/copyright> (Reported). ODbL share-alike would
reach any derived database, which conflicts with keeping TERRAMAP's own derived
products under its current terms.

### Proposed permission matrix

`allow` means the terms appear to permit it. **Nothing is approved.** A curator must
decide each row in the curation app, with a note and evidence.

| Action | SoB | NSDI | COD-AB | geoBoundaries | World Bank | GADM | GAUL 2015 | OSM |
|---|---|---|---|---|---|---|---|---|
| Internal viewing | purchase only | free | allow | allow | allow | allow | allow | allow |
| Internal analysis | purchase only | unclear | allow | allow | allow | allow | allow | allow |
| Public visualization | **deny** (term 6) | unclear | allow with attribution | allow with attribution | allow with attribution | **deny** | **deny** | allow, share-alike |
| Public download | **deny** | unclear | allow with attribution | allow with attribution | allow with attribution | **deny** | **deny** | allow, share-alike |
| Redistribution | **deny** | unclear | allow with attribution | allow with attribution | allow with attribution | **deny** | **deny** | allow, share-alike |
| Attribution required | n/a | n/a | yes: BBS, OCHA/HDX, licence link | yes: BBS/OCHA, geoBoundaries, licence link | yes: World Bank | yes | yes | yes: OSM contributors |
| Modification / derivatives | **deny** | n/a | allowed, must state changes | allowed, must state changes | allowed, must state changes | denied | denied | allowed, share-alike |
| Geographic or temporal limit | export needs written permission | none stated | none stated | none stated | none stated | none stated | non-commercial | none stated |
| Registration required | yes, purchase account | free account | no | no | no | no | no | no |

---

## 4. Geographic coverage assessment

| Item | COD-AB | geoBoundaries ADM2 | World Bank ADM2 | SoB |
|---|---|---|---|---|
| Levels | ADM0–ADM3 (+ADM4 non-COD) | ADM0–ADM4 | ADM0–ADM2 | district, upazila sheets |
| Districts | 64 (stated) | 64 (API count) | not counted | 64 sheets |
| Khulna District present | expected from national coverage; **not verified feature by feature** | same | same | sold as a sheet |
| Khulna upazilas | 507 ADM3 nationally: 495 upazilas + 12 city corporations | 544 ADM3 nationally | none (no ADM3) | 495 upazila sheets |
| Extent | national | national | global product | national |

**Hierarchy problem found.** TERRAMAP's seed models Khulna District as 9 upazilas
plus 5 city thanas (14 units). The COD and geoBoundaries ADM3 layers model the
**Khulna City Corporation as one unit**, not five thanas. So the national ADM3 layer
will not match our region table at city-thana level. This is a modelling conflict to
settle before ingestion, not a data fault.

---

## 5. CRS and geometry assessment

| Item | COD-AB | geoBoundaries | World Bank | SoB |
|---|---|---|---|---|
| CRS in provider metadata | **not stated** | **not stated** (API) | **not stated** | BUTM 2010, WGS84 datum, Transverse Mercator |
| CRS evidence | secondary page says EPSG:4326 (Reported) | method paper says standardised to WGS 84 (Reported) | none found | catalogue record (Direct) |
| Axis order | unknown | unknown | unknown | easting, northing |
| Geometry type | unknown; layer is polygon per resource description | unknown; area and perimeter fields imply polygons | unknown | polygons and lines per product |
| Positional accuracy | not published | not published | not published | map scale 1:25 000; no accuracy statement |
| Topology | not published; COD edge-matching applies to the global dataset | project method includes topology correction; no Bangladesh report | not published | not published |

**Rule applied:** a CRS is not assumed from the file format, the country, or another
release. Each candidate needs its own inspection at ingestion.

SoB's **BUTM 2010** is a local projected grid. It has no EPSG code in our `crs`
table, and no verified PROJ pipeline. Under ADR-007 and V-02 it would be refused
until that pipeline exists.

---

## 6. Data quality assessment

| Question | Status |
|---|---|
| Published scale | SoB 1:25 000. The open candidates publish no scale. |
| Resolution | Not applicable (vector). Average district perimeter 482 km, average area 2 185 km². |
| Publication date | COD-AB reviewed 2025-06-01. geoBoundaries build 2023-12-12, boundary year 2020. World Bank updated 2026-12-10. |
| Observation date | COD-AB states boundaries created 2010-01-01. So the geometry is 2010 vintage, reviewed in 2025. |
| Completeness | National counts are stated (64 / 507). Feature-level completeness is **unverified**. |
| Known issues | COD notes 600 raw ADM3 features, of which only 495 upazilas and 12 city corporations are used. ADM4 is "not officially confirmed". |
| Coastal change | Khulna is a delta and Sundarbans district. A 2010-vintage shoreline is a real accuracy risk for coastal unions. Not quantified by any provider. |

The 2010 geometry date is the most important quality finding: the licence may be
current, but the line work is old.

---

## 7. PMTiles and PostGIS feasibility

Using the **published** geometry statistics (no file was read):

| Question | Assessment |
|---|---|
| Feature count | 64 districts nationally; 1 district and about 10–14 units for Khulna |
| Vertex volume | 64 × 16 621 ≈ **1.06 million vertices** nationally, maximum 33 145 per unit |
| PostGIS | MultiPolygon in EPSG:4326, GiST index, 64 rows. Trivial load; spatial filter `ST_Intersects` with the district polygon. |
| Vector tiles | Zoom 4–12 is enough for a district boundary. No generalisation needed at these counts. |
| PMTiles | Well inside the eligibility rules: published, immutable, vector, far under the 10 000 000 feature review threshold. One archive per version. Estimated archive size in single-digit MB, but **not measured**. |
| MapLibre | Fill plus outline works with the current empty style. **Labels need a glyph source, which this build does not have.** A self-hosted font is required before place names can be drawn. |
| Reprojection | Required only if the file is not EPSG:4326. Not performed, and refused until verified. |

**V-11** moves from "no evidence" to "assessed on published metadata": PMTiles is
suitable, but no archive exists, so the task stays open.

---

## 8. Recommended first dataset

**Recommendation: no dataset is approved for ingestion.**

The preferred candidate is **geoBoundaries gbOpen BGD ADM2 (districts)**, subject to
four conditions:

1. a ruling that the ADM-01 quarantine does not extend to a separately published
   copy of the same BBS geometry (see risk R1);
2. verification of `EPSG:4326`, geometry type and 64 features against the file;
3. a check that Khulna District is present, with its P-code and name;
4. attribution text that names BBS, OCHA and geoBoundaries.

If public publication is required and condition 1 cannot be met, then **no qualified
source has been found**, and the authoritative route is a written agreement with
SoB or BBS.

**Alternative:** World Bank Official Boundaries ADM2 (CC BY 4.0). Clean licence,
but no upazila level, no stated lineage, and a real risk that its Bangladesh source
is the same HDX product.

**Rejected:** SoB (terms forbid display and reproduction), GADM (non-commercial),
GAUL 2015 (non-commercial), OSM (share-alike, not authoritative).

---

## 9. Unresolved risks and blockers

| ID | Risk | Effect | Owner |
|---|---|---|---|
| R1 | geoBoundaries and World Bank both derive from BBS/OCHA, the same lineage as ADM-01. Using them may circumvent the ADM-01 ruling. | Governance, not technical | Project owner |
| R2 | `isopen: false` on the HDX dataset is unexplained (V-04) | Blocks COD-AB approval | Curator |
| R3 | No candidate states its CRS in machine-readable metadata | Blocks ingestion until inspected | GIS engineer |
| R4 | Khulna District presence is not verified for any candidate | Blocks acceptance test | GIS engineer |
| R5 | ADM3 models city corporations, our regions model city thanas | Hierarchy mismatch | Data architect |
| R6 | SoB terms forbid display; a written agreement may never be granted | Blocks the authoritative route | Project owner |
| R7 | Geometry vintage 2010 for coastal Khulna | Scientific accuracy | Domain reviewer |
| R8 | No glyph source for map labels | Blocks labelled boundary maps | Frontend engineer |
| R9 | BUTM 2010 has no verified PROJ pipeline and no CRS row | Blocks SoB data even with permission | GIS engineer |
| R10 | No positional accuracy statement from any provider | Limits claims in the UI | Domain reviewer |

---

## 10. Proposed ingestion specification (not executed)

For the preferred candidate, after explicit authorization:

1. **Authorisation gate.** A curator records the licence decision in the app, with
   evidence URLs and a note. No permission row is enabled before that.
2. **Acquisition.** Download the named release from the recorded URL. Record the
   release identifier, build date, byte size and SHA-256 in `checksum_manifest`.
   Do not follow "current" links; pin the release.
3. **Storage.** Write the archive to `bronze/bgd-admin2/<version>/` and mark it
   immutable. Never overwrite; a new release is a new version.
4. **Inspection before load.** Confirm: file list, geometry type, CRS (must be
   EPSG:4326), 64 features, attribute names, bounding box inside Bangladesh.
   If the CRS is not 4326, stop: no reprojection is authorised.
5. **Khulna check.** Require one feature named `Khulna` at ADM2, with its P-code.
   Store the P-code, not just the name.
6. **Load.** Insert `dataset`, `dataset_version` (status `draft`), `asset` rows, and
   link `dataset_region` to Khulna District. `spatial_extent` is the union of the
   loaded features, computed from the file, never typed by hand.
7. **Validation.** `ST_IsValid` per feature; no overlaps inside Khulna; the district
   contains each upazila; names matched against the 14 seeded regions and the ADM3
   model conflict (R5) resolved in writing.
8. **Publication.** Version `validated` then `published`; layer `kind = vector`,
   `tile_mode = pmtiles`; min/max zoom 4–12; `cache_policy = private_no_store` until
   a public decision exists.
9. **Attribution.** The exact licence string, shown in the map attribution control
   and the dataset detail view.
10. **Acceptance test.** Layer appears in `/api/v1/layers`, draws in MapLibre, and the
    extent matches the computed extent. Record a screenshot and a checksum.

Estimated volume: one district, about 16 600 vertices mean, one PMTiles archive in
single-digit MB. Exact figures come from the file, not from this estimate.

---

## Independent audit

The findings above were challenged on these points:

1. **"Does the dataset exist?"** COD-AB: yes, four resources with sizes and hashes in
   the HDX API. geoBoundaries: yes, an API record with a pinned commit and download
   links. SoB: the *product* exists; an open boundary file does not. NSDI: the portal
   exists; an authoritative boundary dataset with reuse terms does not.
2. **"Is the provider correctly identified?"** COD-AB's source is **BBS**, published
   by OCHA/HDX. Calling it "OCHA data" would be wrong. geoBoundaries re-publishes
   BBS/OCHA geometry; it is not an independent survey.
3. **"Are coverage claims supported?"** District counts are stated. Khulna presence is
   **not** verified for any candidate, and this report says so instead of assuming it.
4. **"Are CRS claims supported?"** No. The `EPSG:4326` claim for COD-AB comes from a
   third-party library page, and the geoBoundaries methodology statement is about the
   project workflow. Both are marked as unverified.
5. **"Do the licence conclusions cite actual terms?"** Yes for SoB (six quoted terms),
   COD-AB (`license_id`, `license_title`, `license_url`), geoBoundaries
   (`boundaryLicense`, `licenseSource`), GADM and the World Bank. The `isopen` flag is
   left open on purpose.
6. **"Is this being confused with a portal?"** NSDI was checked and explicitly marked
   as a portal, not a source. SoB's catalogue record was checked and marked as a
   product description, not a download.
7. **Challenge to our own recommendation:** geoBoundaries is a *derived* copy. Its
   licence metadata is an assertion by the republisher, not a new grant from BBS.
   Recommending it while ADM-01 is quarantined is a governance question, and it is
   recorded as risk R1 rather than resolved here.

## Conclusion

No real dataset is qualified for ingestion today. The open licence question is
answerable; the governance question (R1) and the file-level checks (CRS, Khulna,
topology) are not. Both need a decision before any download.
