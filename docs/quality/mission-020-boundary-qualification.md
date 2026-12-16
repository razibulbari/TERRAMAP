# Mission 020 — Khulna District boundary qualification report

- **Mission:** 020
- **Date:** 2026-12-15 (UTC)
- **Scope:** Khulna District, Bangladesh; administrative boundary candidates.
- **Files inspected:** HDX COD-AB v03, geoBoundaries gbOpen BGD ADM2/ADM3,
  World Bank Official Boundaries ADM2 (Bangladesh subset).
- **Outcome:** **no boundary dataset is qualified for ingestion, publication or
  redistribution.** No authoritative boundary is confirmed.
- **V-242:** **closed.** The file-level checks requested by V-242 were run and
  recorded. The boundary itself remains unqualified because of governance,
  hierarchy, vintage and accuracy blockers.
- **Evidence:** `docs/quality/mission-020-file-inspection.json` and
  `docs/quality/mission-020-qualification.json`.

## 1. Candidate status after file inspection

| Candidate | Version / release | Files obtained | Geometry / CRS result | Geographic result | Licence / governance | Status |
|---|---|---|---|---|---|---|
| HDX COD-AB Bangladesh | v03; reviewed 2025-06-01; valid_from 2023-05-21 on all features | Yes: GeoJSON and shapefile ZIPs; all four GeoJSON levels read | CRS84 (EPSG:4326 lon/lat); 507 ADM3, 64 ADM2, 8 ADM1, 1 ADM0; all valid; no duplicates; 0 overlaps; containment exact | Khulna ADM2 exists; hierarchy models Khulna City Corporation as one ADM3, not five city thanas; 2010-vintage lineage, no local accuracy | CC BY-IGO; HDX `isopen=false` unresolved (V-04); V-03 quarantine; R1 governance ruling open; no approval | `QUARANTINED` |
| geoBoundaries gbOpen BGD | v6 build 2023-12-12; API boundary year 2020 | Yes: ADM2 and ADM3 GeoJSON | CRS84 (EPSG:4326 lon/lat); 64 ADM2 and 544 ADM3; all valid; no duplicates; 0 overlaps; containment complete | Khulna ADM2 exists; 14 Khulna ADM3 children match TERRAMAP's 9 upazilas + 5 city thanas; national outline differs from HDX; `shapeISO` empty; no parent P-code field; R1 lineage unresolved | CC BY 3.0 IGO upstream; republisher; R1 unresolved; no approval | `QUARANTINED` |
| World Bank Official Boundaries | Version 2 (Latest); catalog metadata date 2026-12-10 observed; Mission 019 recorded v3 | Yes: global Admin 2 GeoJSON (497,995,795 bytes); 64 Bangladesh features extracted for checks | CRS84; 64 BGD ADM2; all valid; 2 tiny overlaps; every raw property name and value has U+FEFF BOMs; no ADM3 | Khulna geometry is incompatible with HDX/geoBoundaries (area 2034.619 km2 vs 3633.627/3625.144 km2; centroid 25.7 km offset; Hausdorff 27.472 km) | CC BY 4.0; country lineage/vintage unstated; no approval | `QUARANTINED` |
| Survey of Bangladesh | Product record 2023 | No; purchase terms forbid display/reproduction | Not inspected | Not verified | Written permission required; V-06/V-54 open | `QUARANTINED` |
| Bangladesh NSDI | Portal | No | Not inspected | Not verified | Portal without separate licence | `QUARANTINED` |
| GADM | 4.1 | No | Not inspected | Not verified | Academic/non-commercial; redistribution needs permission | `REJECTED` |
| FAO GAUL 2015 | 2015 | No | Not inspected | Not verified | Restrictive; no public distribution | `REJECTED` |
| OpenStreetMap / Geofabrik | Rolling | No | Not inspected | Not verified | ODbL share-alike; not authoritative | `REJECTED` |

No file was downloaded where terms forbid the intended download or use. No
institution was contacted. The World Bank version label differs from Mission
019's note (v3); the observed live page label and metadata date are recorded
instead of repeating the old label.

## 2. HDX COD-AB v03 — file evidence

**Downloads inspected (original bytes):**

| Archive / member | Size (bytes) | SHA-256 |
|---|---:|---|
| `bgd_admin_boundaries.geojson.zip` | 25,105,440 | `49cfc8f8de5e88c97ce9dd23dc0b7739abca46224bdcf7107922fe2be30ef1d5` |
| `bgd_admin_boundaries.shp.zip` | 25,399,791 | `ba16f446c95b785099966dbe7aece3f7b305f9404359896eaeb3aa802f808294` |
| member `bgd_admin0.geojson` | 1,536,238 | `b80a72dc2e281648a96c51d9a336bd3327b891a3a4cfba89105b677afb608ac5` |
| member `bgd_admin1.geojson` | 3,564,648 | `63a39dd6bb4c4dffc4154f0b9816254ae48d875f6240ef44906197fe5a412bc6` |
| member `bgd_admin2.geojson` | 13,138,690 | `5a4c530dfd0da7a40edf617267a00b640a90264e3381c775e03f0d6eaf671aa7` |
| member `bgd_admin3.geojson` | 37,681,004 | `1cad16a1bf6ed1291f3c982765696334d76f12f9af7d0e155bda6ddf0b348579` |

Both ZIP archives pass CRC checks. The shapefile `.prj` is
`GEOGCS["GCS_WGS_1984", ...]` and identifies as EPSG:4326 with
longitude/latitude axis order; the DBF record counts are 64 (ADM2) and 507
(ADM3). The GeoJSON members explicitly carry `urn:ogc:def:crs:OGC:1.3:CRS84`
and are verified as EPSG:4326 with longitude/latitude order.

**Counts and topology:**

| Layer | Features | Geometry types | Invalid | Duplicate features | Overlaps > 0.001 km2 | Geodesic area sum (km2) | Union gap / overflow vs ADM0 (km2) |
|---|---:|---|---:|---:|---:|---:|---|
| ADM1 | 8 | MultiPolygon 8 | 0 | 0 | 0 | 140,222.683 | 0 / 0 |
| ADM2 | 64 | MultiPolygon 64 | 0 | 0 | 0 | 140,222.683 | 0 / 0 |
| ADM3 | 507 | MultiPolygon 507 | 0 | 0 | 0 | 140,222.683 | 0 / 0 |

- Feature counts match the published COD-AB counts: 8 divisions, 64 districts,
  507 ADM3 units.
- Every ADM3 feature has a valid ADM2 parent P-code. Parent-minus-children and
  children-minus-parent maximum areas are 0.0 km2 for every district.
- Every feature has `valid_from = 2023-05-21`; `valid_to` is empty. This effective
  date is later than the provider's "boundaries created 2010" statement and
  does not by itself prove the geometry survey date.
- Attribute gaps: `adm3_type` is null for all 507 ADM3 features; `adm2_type` is
  null for all 64 ADM2 features; multilingual name fields and several metadata
  fields are empty for every feature. The file cannot classify an ADM3 unit as
  upazila or city corporation from `adm3_type`.
- Coordinate ranges and extents are plausible for Bangladesh
  ([88.008589, 20.585249, 92.680664, 26.634243]); coordinates are longitude,
  latitude in CRS84.

**Khulna District (ADM2 `BGD.004.005`):**

- Name: Khulna; ADM1: Khulna (`BGD.004`); ADM0: Bangladesh (`BGD`).
- Bounding box: [89.235525, 21.696090, 89.755063, 23.011732].
- Declared attribute area: 3,633.632 km2; geodesic area: 3,633.627 km2.
- ADM3 children (10): Batiaghata (`BGD.004.005.001`), Dacope
  (`...002`), Dumuria (`...003`), Dighalia (`...004`), Koyra (`...005`),
  Paikgachha (`...006`), Phultala (`...007`), Rupsa (`...008`), Terokhada
  (`...009`), Khulna City Corporation (`...010`).
- The ten children exactly cover the ADM2 polygon: gap 0.0 km2 and overflow 0.0
  km2. The nine upazilas match TERRAMAP's region list. The tenth unit is one
  Khulna City Corporation polygon (attribute area 46.618 km2), not the five city
  thanas (Daulatpur, Khalishpur, Khan Jahan Ali, Khulna Sadar, Sonadanga) that
  TERRAMAP's seed region model lists.

**HDX assessment:** technically well-formed and internally coherent at ADM0–ADM3
for the BD national hierarchy. It is the strongest candidate for internal
analysis because it names BBS as source and carries a documented P-code system.
It still fails geographic qualification for TERRAMAP's intended Khulna district
+ thana model. It is quarantined (V-03), its `isopen=false` flag is still
unexplained against CC BY-IGO (V-04), the R1 governance ruling is open, local
positional accuracy is unknown, and the boundary survey vintage is not proven
by the file.

## 3. geoBoundaries gbOpen BGD — file evidence

| File | Size (bytes) | SHA-256 |
|---|---:|---|
| `geoBoundaries-BGD-ADM2.geojson` | 46,553,859 | `793fc0b2afcc3310d85777a7cc71ec6e9c0ca4cd24fd9c1695956257f46086e5` |
| `geoBoundaries-BGD-ADM3.geojson` | 124,736,352 | `6938a8a7100ffd19934f34f785c2508b1729c1484f2df61563ed166155006ef2` |

- Both files declare `urn:ogc:def:crs:OGC:1.3:CRS84`; verified EPSG:4326
  longitude/latitude. Coordinates are plausible for Bangladesh.
- Feature counts: 64 ADM2 (44 Polygon, 20 MultiPolygon) and 544 ADM3 (486
  Polygon, 58 MultiPolygon). Counts match the provider API statement and differ
  from COD-AB's 507 ADM3 units.
- No invalid, empty or missing geometries; no duplicate IDs or duplicate
  features; nearest-neighbour overlap query returns 0 overlaps above 0.001 km2.
- Attribute schema: `shapeGroup`, `shapeID`, `shapeISO`, `shapeName`,
  `shapeType`. `shapeISO` is empty for all 64 ADM2 and all 544 ADM3 features.
  There is no parent P-code field; ADM3 parentage is determined by geometry.
- Using representative points, all 544 ADM3 features fall within one ADM2 (0
  unassigned). Maximum parent-minus-children gap is 0.000467 km2; no parent gap
  exceeds 0.001 km2 and no overflow exists.
- National area sum / union: 139,852.019 km2 for ADM2 and ADM3. Measured against
  the HDX ADM0 outline (140,222.683 km2), the geoBoundaries union misses
  2,004.969 km2 and extends 1,634.304 km2 outside it. The two national outlines
  are not geometrically identical.

**Khulna District:**

- ADM2: shapeName Khulna; shapeID `16705992B21968895988188`; shapeGroup BGD;
  shapeType ADM2; shapeISO empty. Geodesic area 3,625.144 km2.
- ADM3 children (14) match TERRAMAP's modelled units: Batiaghata, Dacope,
  Dighalia, Dumuria, Koyra, Paikgachha, Phultala, Rupsa, Terokhada plus
  Daulatpur, Khalishpur, Khan Jahan Ali, Khulna Sadar and Sonadanga.
- Parent-minus-children and children-minus-parent areas are 0.0 km2.
- Comparison with HDX Khulna ADM2: intersection 3,513.850 km2, symmetric
  difference 231.074 km2 (UTM 45N 231.26 km2), Jaccard 0.9383, Hausdorff
  distance 15.872 km, centroid offset 1,007.6 m.

**geoBoundaries assessment:** technically valid and the only inspected boundary
file whose Khulna ADM3 composition matches TERRAMAP's 9 upazilas + 5 city
thanas. It remains quarantined: it shares the BBS/OCHA lineage (R1 not
resolved), it has no ISO codes or parent P-code fields, its national geometry
differs from HDX by about 2,000–1,600 km2, and the 15.9 km local Hausdorff
difference shows that the two "same lineage" files are not interchangeable.
No positional accuracy or survey vintage is proven.

## 4. World Bank Official Boundaries Admin 2 — file evidence

- Source: `WB_GAD_ADM2.geojson` (global Admin 2), URL on World Bank Data
  Catalog; 497,995,795 bytes; SHA-256
  `3170146a5fbe5ed0408a6a51414950ab0c932a131234fc06ce86bd9efdc09d9b`.
- The file is line-oriented GeoJSON with a FeatureCollection header that
  declares CRS84. It contains 41,020 global features; 64 are Bangladesh.
- Every raw property name and every string value in the Bangladesh features
  carries a U+FEFF byte-order mark (BOM). The BGD subset was extracted and BOMs
  were stripped only for inspection; the original file hash remains the source
  identity hash. The 64-feature inspection subset has its own hash
  `d24290cbb35e95052d0550f388e539f70c89bbe3bd3a83b376b01a4f1128c909`.
- BGD subset: 64 ADM2 features (32 Polygon, 32 MultiPolygon), all valid, no
  duplicates, CRS84 verified EPSG:4326, bbox
  [88.008614, 20.588879, 92.680873, 26.634178], no missing IDs after BOM strip.
- Two small overlaps above 0.001 km2: `BGD003001`/`BGD003009` = 0.0032 km2 and
  `BGD001001`/`BGD001005` = 0.0019 km2.
- No ADM3 layer exists. There is no standard P-code field; `ADM2CD_c` (after
  BOM stripping) matches HDX district codes for all 64 districts.
- National union area is 133,397.185 km2. Against the HDX ADM0 outline, it
  misses 7,269.709 km2 and adds 444.207 km2.
- All 64 districts differ from HDX by more than 1 km2 symmetric difference; the
  largest are Naogaon 5,328.455 km2 and Jaipurhat 4,396.064 km2.
- Khulna (`BGD004005`): area 2,034.619 km2 vs HDX 3,633.627 km2 and
  geoBoundaries 3,625.144 km2. Symmetric difference vs HDX is 1,636.552 km2
  (Jaccard 0.5519); Hausdorff distance 27.472 km; centroid offset 25,746.4 m.
  Attributes: NAM_0 Bangladesh, NAM_1 Khulna, NAM_2 Khulna, ADM1CD_c BGD004.

**World Bank assessment:** not technically/geographically suitable for Khulna
boundary use. The Khulna geometry is grossly incompatible with both other
candidates; the attributes are BOM-corrupted in the original file; two overlaps
exist; and there is no ADM3 level. The earlier Mission 019 version note (v3)
also conflicts with the live page observation (Version 2 Latest; metadata date
2026-12-10). Keep ADM-05 quarantined.

## 5. Cross-candidate comparison

Pairwise metrics use the actual Khulna ADM2 polygons. UTM zone 45N
(EPSG:32645) is used only for local distances and areas; geodesic areas are
computed on the WGS84 ellipsoid.

| Pair | A area (km2) | B area (km2) | Intersection (km2) | Symmetric difference (km2) | Jaccard | Hausdorff UTM45 (km) | Centroid offset (m) |
|---|---:|---:|---:|---:|---:|---:|---:|
| HDX vs geoBoundaries | 3,633.627 | 3,625.144 | 3,513.850 | 231.074 | 0.9383 | 15.872 | 1,007.6 |
| HDX vs World Bank | 3,633.627 | 2,034.619 | 2,015.847 | 1,636.552 | 0.5519 | 27.472 | 25,746.4 |
| geoBoundaries vs World Bank | 3,625.144 | 2,034.619 | 2,015.436 | 1,628.892 | 0.5530 | 27.688 | 24,774.1 |

No candidate is an independent survey control. Agreement between two copies of
the same BBS/OCHA lineage is not positional accuracy evidence. Disagreement
between them (HDX vs geoBoundaries) is direct evidence that lineage labels do
not establish geometry identity.

## 6. Boundary qualification by criterion

| Criterion | HDX COD-AB v03 | geoBoundaries v6 | World Bank Admin 2 |
|---|---|---|---|
| Intended administrative geography | Khulna District yes; 5 city thanas no (one city corporation) | Khulna District and 14 ADM3 units match TERRAMAP model | Khulna name/code yes; geometry incompatible |
| Defensible hierarchy | ADM0–ADM3 P-code hierarchy coherent; 0 gaps/overlaps | 64/544 hierarchy coherent by geometry; no parent P-code field | ADM2 only; no ADM3 |
| Geographic completeness | National union equals ADM0; all features present | National outline differs from HDX; all features present | National outline missing 7,270 km2 vs HDX; no ADM3 |
| Geometry technical validity | Valid, no duplicates/overlaps, exact containment | Valid, no duplicates/overlaps, containment 0.000467 km2 max gap | Valid, two tiny overlaps, BOM attributes |
| CRS identifiable/verified | CRS84 / EPSG:4326 verified from file | CRS84 / EPSG:4326 verified from file | CRS84 verified; original attributes corrupted |
| Source lineage documented | BBS → OCHA/HDX; lineage documented but R1 ruling open | BBS/OCHA → geoBoundaries; not independent; R1 open | World Bank; country lineage/vintage not established |
| Licence supports proposed use | Terms appear permissive (CC BY-IGO), but V-03/V-04 unresolved; no approval | Terms appear permissive (CC BY 3.0 IGO), but R1/unresolved; no approval | CC BY 4.0 label, but lineage/vintage unresolved; no approval |
| Positional accuracy / vintage | Not independently established; valid_from 2023-05-21 vs 2010 creation claim | Not independently established; API boundary year 2020 | Not established; geometry outlier |
| Authoritative claim | Not confirmed; cannot label official | Not confirmed; cannot label official | Not confirmed; cannot label official |

## 7. Conclusion and blockers

**No authoritative Khulna boundary source was confirmed. No candidate is
suitable for approval for internal analysis, public visualization, public
download or redistribution.** The only technically and geographically plausible
candidates are HDX COD-AB and geoBoundaries:

- Use **HDX COD-AB v03** as the preferred reference for internal investigation
  because it has coherent P-codes, 0 topology defects and BBS lineage. Do not
  ingest it until V-03 (ADM-01 curator review), V-04 (HDX `isopen=false`), R1
  lineage ruling and the Khulna 9+5 vs 9+1 model conflict are resolved in
  writing.
- **geoBoundaries ADM3** is the only inspected layer that matches TERRAMAP's
  14-unit Khulna model. It is not independent of HDX, its national outline
  differs, and it lacks ISO codes and parent P-codes. Do not ingest it until R1
  and authority/vintage are resolved.
- **World Bank Admin 2** is not suitable and remains quarantined.

**V-242 closure:** the checks "count, validity, overlaps, containment,
identifiers, CRS" were run on the three obtainable boundary files and recorded
in `mission-020-file-inspection.json`. V-242 is closed as a file-check task.
The boundary qualification remains blocked by V-03, V-04, R1, the city-thana
model conflict, vintage/accuracy evidence and missing licence approval. No
boundary was ingested, no catalogue row was added and no layer was published.
