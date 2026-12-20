# TERRAMAP — Ingestion architecture

Mission 009. This document describes how a file becomes a catalogue record, what
is checked on the way, and what is deliberately not built. It contains no real
dataset and no licence decision. Every example is a synthetic fixture.

## 1. Scope and prohibitions

In force for this mission:

| Rule | Where it is enforced |
|---|---|
| Synthetic fixtures only | `SourceDescriptor.synthetic` must be true (`INGEST_SYNTHETIC_ONLY`) |
| No downloads | Acquisition reads a local file; a remote origin has no code path |
| No licence approval | Registration writes draft rows only; no permission row is created |
| No ADM-01 use | No boundary dataset is registered |
| No silent CRS assignment | Missing CRS is `unknown`, and unknown blocks the run |
| No destructive change to originals | Bronze is write-once; repairs produce new geometries, never new files |
| No publication | `dataset_version.status = 'draft'` is the only status registration writes |

## 2. Pipeline

```
SourceDescriptor (slug, title, domain, licence, filename, declared CRS)
  │
  ├─ 1 Discovery        rules on the descriptor and the local file
  ├─ 2 Acquisition      read bytes, SHA-256, write bronze/<slug>/<sha256>/<filename>
  ├─ 3 Integrity        recompute the hash from the stored object, compare
  ├─ 4 Validation       vector (CRS, geometry, attributes) or raster (TIFF structure)
  ├─ 5 Normalisation    repair invalid geometry, reproject to EPSG:4326 (vector only)
  └─ 6 Registration     dataset, version (draft), asset, validation_report rows
```

Each stage returns a `StageResult` with its own duration. Each rule returns a
`Check` with a rule code, a severity and a detail object. A blocking failure
stops the run; the run object then carries every check, so a reviewer sees all
the reasons at once, not only the first.

The seven-step shape requested for this mission maps to the code as follows:
discovery and acquisition are stages 1 and 2, immutable bronze storage is the
storage namespace written in stage 2, integrity verification is stage 3, spatial
validation is stage 4 (with `app.modules.spatial` for the database side),
normalisation is stage 5, registration is stage 6.

### 2.1 Discovery

Checks: synthetic flag, slug format, domain vocabulary, format has a reader,
the local file exists, the file is inside the size limit, a licence code is
declared. Nothing is read from the network and nothing is inferred.

### 2.2 Acquisition and immutable bronze storage

The key is `bronze/<dataset-slug>/<sha256>/<filename>`. Two properties follow:

1. Content addressing: the same bytes cannot produce two keys, so a retry
   re-uses the object instead of writing a second copy.
2. Immutability: the filesystem adapter refuses to overwrite or delete a
   `bronze/` key (`ObjectExistsError`, `ImmutableObjectError`), and the database
   refuses to delete an asset whose `storage_key` starts with `bronze/`
   (`terramap_bronze_asset_guard`).

The write is atomic: a temporary file in the same directory is renamed into
place, so an interrupted write leaves no partial object under the final key.
That is what makes retry safe after a crash.

### 2.3 Integrity

The hash is recomputed from the stored object, not from the source file, and
compared with the acquisition hash. An optional pinned hash in the descriptor is
compared too. A mismatch blocks the run before any parsing happens.

### 2.4 Validation

Vector and raster are separate pathways with separate rule names. Both produce
`blocking`, `warning` and `info` checks.

### 2.5 Normalisation

Vector only, and only through an executable transformation plan. Geometry is
repaired with `make_valid`, every repair is recorded, a repair that produces an
empty geometry drops the feature with a warning, and every output is re-checked
for validity after projection.

Raster is not reprojected. The authoritative raster keeps its native CRS, as the
GIS architecture requires. The extent is projected from the four corners of the
frame for the record only.

### 2.6 Registration

A plan is built first, then written. The plan names the dataset, the version
label, the asset and every validation report row. Registration:

- creates the dataset when the slug is new, otherwise re-uses it;
- refuses a version label that already exists (a version is immutable);
- re-uses an existing asset row with the same SHA-256 instead of inserting a
  duplicate;
- writes `draft` only, with no permission row and no publication step;
- refuses to run outside `local` and `ci`.

## 3. CRS service

`app/modules/crs/service.py` uses PROJ through pyproj.

- `identify()` accepts a SRID, `EPSG:n`, a URN, WKT or a proj4 string. Anything
  else is `unknown` with a reason. A missing declaration is never read as WGS 84.
- `compare_declarations()` reports a mismatch between what a caller states and
  what a file states. A mismatch is blocking.
- `plan_transformation()` asks PROJ for the operations between the source and
  EPSG:4326 with `allow_ballpark=False`, then refuses when the best operation
  needs a grid the host does not have, when no operation exists, or when the
  stated accuracy is worse than the limit (default 1 m).
- `transform_coordinates()` executes one coordinate through an executable plan
  and raises on a refused one. There is no other reprojection in the codebase.

Measured with PROJ 9.5.1 on this host:

| Source | Target | Result |
|---|---|---|
| EPSG:32631 (UTM 31N) | EPSG:4326 | ready, accuracy 0 m, no grid |
| EPSG:4326 | EPSG:4326 | identity |
| EPSG:27700 (British National Grid) | EPSG:4326 | refused, `CRS_GRID_UNAVAILABLE`, grid `uk_os_OSTN15_NTv2_OSGBtoETRS.tif` is absent |

The last row is the case the mission asks about: PROJ would fall back to a
lower-accuracy Helmert transformation. TERRAMAP refuses instead, and names the
missing grid in the report.

## 4. Spatial validation against PostGIS

`app/modules/spatial/service.py` is the database authority.

| Function | Purpose |
|---|---|
| `capabilities()` | PostGIS, GEOS and PROJ versions; geometry and geography support; SRID range |
| `srid_registered()` | the SRID exists in `spatial_ref_sys` |
| `crs_row_present()` | the SRID is documented in the `crs` table |
| `inspect_geometry()` | validity, emptiness, type, SRID, vertex count, envelope, invalid reason |
| `repair_geometry()` | `ST_MakeValid` reduced to the expected family, reported not applied |
| `spatial_index_present()` | a GiST index covers a known geometry column |
| `table_bbox()` | envelope of a known geometry column |
| `insert_features()` | batched insert of normalised features as `geometry(Geometry, 4326)` |
| `geometry_summary()` | count, invalid count, empty count and envelope for one layer |

Geometry types accepted at ingestion: `POINT`, `LINESTRING`, `POLYGON`,
`MULTIPOINT`, `MULTILINESTRING`, `MULTIPOLYGON`, `GEOMETRYCOLLECTION`. Storage is
`geometry(Geometry, 4326)` with a GiST index, so mixed types are allowed but the
SRID is not.

Geometry versus geography: the platform stores `geometry`, not `geography`.
`geography` is available in this PostGIS build (3.4.2) but supports only
EPSG:4326 and costs more per vertex; measurement is done in a projected CRS
anyway. Geography stays unused, and the capability report says so.

Dataset, version and layer stay separate: registration writes dataset and
version rows; features belong to a layer (`vector_feature.layer_id`); a layer
still owns no data of its own.

## 5. Vector pathway

| Format | Reader | Status |
|---|---|---|
| GeoJSON | built in, `json` + shapely | implemented and tested |
| GeoPackage | built in, `sqlite3` + GPKG blob header + WKB | implemented and tested |
| PostGIS | native, via `insert_features` | implemented and tested |
| GeoParquet | none | evaluated, deferred (§8.1) |

GeoJSON: the `crs` member is read. An absent member is recorded as undeclared
and blocks the run, because a silent default is indistinguishable from a missing
statement. RFC 7946 defines absence as WGS 84; this is a deliberate, documented
divergence, listed in §9.

GeoPackage: a file with one feature layer is read without a hint; a file with
more than one layer must name the layer, and the refusal lists what is available.
The reader takes `srs_id` from `gpkg_geometry_columns`, decodes the `GP` blob
header (envelope type included) and the WKB inside it, and reads the coordinate
dimension from the WKB type code. `srs_id = 0` and `-1` mean undefined, so the CRS
is unknown and the run is blocked. Rtree indexes, attribute-only tables and
extension metadata are not read. A GeoPackage is validated as data; its spatial
index is not copied.

Dimensions: a Z value is refused by default, because storage is two-dimensional
and the platform has no vertical datum policy (V-02). `allow_z_drop` accepts the
loss and the normalisation stage reports how many features lost Z. An M value is
detected from the WKB type code and dropped by the geometry library, so it is
reported as a warning with a count.

Checks: feature count, CRS declared, CRS identified, declared CRS matches an
expectation, geometry present, geometry non-empty, geometry type summary,
geometry family, validity (warning, repair planned), duplicate geometry,
duplicate feature, attribute columns, extent inside the CRS area of use.

## 6. Raster foundation

`app/modules/ingestion/raster.py` inspects the TIFF container: byte order, magic,
IFD chain, tags, GeoKeys, pixel scale, tiepoint, nodata, compression, block
layout and overview levels.

Mission 011 added pixel access in `app/modules/ingestion/pixels.py` and
`raster_ops.py`. A window is read block by block from a local file, from bytes or
over HTTP with byte ranges; only the blocks under the window are read and
decoded. The operations are raster statistics and a range mask. Full details,
including the format matrix and the error situations, are in
`docs/raster-processing.md`.

| Item | Decision |
|---|---|
| GeoTIFF | implemented (striped and tiled), little and big endian |
| Pixel decoding | implemented for none, LZW, DEFLATE and PackBits; 8 to 64-bit integers and floats; chunky and planar |
| Windowed reads | implemented, with the bytes read recorded per window |
| HTTP byte ranges | implemented as a separate source; a server without range support is refused |
| COG | structural indicators in the inspector; windowed and overview access in the pixel reader; formal validation stays outside the app (see §8.2) |
| Rasterio, GDAL | evaluated and not installed; see §8.3 and ADR-012 |
| BigTIFF | refused with a clear message |
| Mask bands | not applied; the count is reported |
| Statistics backend | NumPy by default; an optional Rust kernel can be selected explicitly (ADR-013) |
| Reprojection | never; the raster keeps its native CRS |

Checks: dimensions, georeference, CRS declared in GeoKeys, CRS identified,
model type projected or geographic, nodata, tiled layout, overview levels,
compression, COG structural indicators.

## 7. Synthetic fixtures

`app/modules/ingestion/synthetic.py` generates:

| Fixture | Shape | Purpose |
|---|---|---|
| `synthetic_geojson()` | 6 rectangles, EPSG:32631 | happy path; options for invalid, empty, duplicate, missing geometry and missing CRS |
| `write_geopackage()` | 4 to 5 rows | GeoPackage path, optional self-intersection |
| `write_geotiff()` | 32 to 512 px, tiled or striped, DEFLATE or none, optional overview | COG indicators, georeference, GeoKeys, nodata |

The geometry is placed near 2° east, 45° north, far from Bangladesh, so a mix-up
is obvious. Every feature carries `synthetic: true` and an `SYN-nnn` cell name,
and every layer name says SYNTHETIC. The fixtures are never loaded by
`app.seed`, and `synthetic_environment_guard()` refuses registration outside
`local` and `ci`.

## 8. Evaluations

### 8.1 GeoParquet — deferred

Not implemented. A reader needs a Parquet engine (pyarrow) plus the GeoParquet
metadata contract (primary column, CRS, encoding, bbox, geometry types). That is
a real dependency for a format the first real source (a shapefile, GeoPackage or
GeoJSON distribution) does not need. The pipeline refuses a `.parquet` file with
`UNSUPPORTED_FORMAT` and a message that says the format was evaluated and
deferred. Adding it later is one reader function plus one row in the format
table.

### 8.2 Cloud Optimized GeoTIFF — structural check only

A COG is a GeoTIFF with tiled blocks, an allowed compression, internal overviews,
and all metadata before the first pixel byte. Mission 010 added the fourth
indicator after external files showed that the first three were not enough, and
corrected the third: only reduced-resolution IFDs count, and SubIFDs are read.

The inspector reports these indicators and never claims that a file is a valid
COG. Mission 010 validated the same files with rio-cogeo and recorded two
remaining disagreements in `docs/interoperability.md` §3.3: our list requires
overviews even for a tiny file, and it does not model block size. A COG verdict
is not a gate anywhere in the pipeline.

### 8.3 Rasterio and GDAL — evaluated, not adopted

Reasons recorded here rather than lost:

- The Windows wheels for rasterio and GDAL carry a full PROJ and GEOS copy,
  roughly 30 to 60 MB, and a second PROJ database next to pyproj's. Two PROJ
  versions in one process is a real source of transformation disagreement.
- This mission needs metadata, validity and extent. It does not need to decode
  pixels, build overviews or reproject rasters, and all three of those are
  explicitly out of scope.
- The pure-Python reader is 300 lines, has no native dependency, and is tested
  against files it wrote itself, which is honest but limited: it does not prove
  interoperability with an arbitrary GeoTIFF from a third party. That is the
  price of the decision and it is listed in §9.

A future raster service that must read real imagery should adopt rasterio, and
the reader interface here (`inspect_geotiff` returning a `RasterInspection`) is
the seam to replace.

## 9. Limitations

1. Raster *inspection* still reads the whole object: a 20.9 MB file costs 20 MiB
   of peak memory, and a 2 GB GeoTIFF would need 2 GB. The *pixel* path is
   windowed (a 256 × 256 window of a 16.8 MB file costs 836 KiB and reads 6.25 %
   of it), but the two paths are not yet united.
2. The GeoTIFF readers are tested against 12 external TIFFs and 9 files written
   by GDAL and tifffile. Decoded values and window statistics agree exactly with
   GDAL on all 16 decodable fixtures. BigTIFF, JPEG-family compression, predictor
   3 and mask application are still refused or unimplemented.
3. A COG is never formally validated by the application; only structural
   indicators are reported by the inspector. Formal validation was done outside
   the application, with rio-cogeo, and recorded in `docs/raster-processing.md`
   §6.
4. A four-corner extent is exact only for a north-up raster with no rotation. A
   rotated raster keeps its native extent but records an approximate WGS 84 one.
5. GeoParquet is not read.
6. GeoPackage support is one geometry layer, no rtree metadata, no extensions.
7. A GeoJSON file with no `crs` member is refused although RFC 7946 would call it
   WGS 84. This is intentional and documented in `docs/ingestion-architecture.md`
   §5; a curator can supply the declaration explicitly in the descriptor.
8. Acquisition is local only. There is no downloader, no retry with backoff, no
   resume of a partially transferred file, and no SSRF surface, because no URL is
   ever fetched. V-21 (SSRF) stays not applicable.
9. Runs are in-process and synchronous. There is no queue, no job record and no
   progress endpoint; `job` and `job_run` tables exist but are unused.
10. Registration writes draft rows. Publishing, STAC generation, PMTiles builds
    and raster serving are out of scope and unimplemented.
11. Performance is measured on one machine with small fixtures. The 5 000-feature
    run says nothing about a 200 000-feature run, and the 200 000 threshold
    (ADR-005) is still unproven.
12. `IngestionRun.describe()` contains the bronze storage key. It is an operator
    report, not an API response; no HTTP route exposes it (V-22 stays closed).

## 10. Performance

Evidence: `docs/quality/mission-009-performance.json`, generated by
`backend/scripts/measure_mission009.py`. Synthetic input, warm process, median of
three runs, Windows 11, Python 3.14.5, PROJ 9.5.1, shapely 2.1.2, PostGIS 3.4.2.

| Measurement | Result |
|---|---|
| Vector pipeline, 6 features | 6.6 ms |
| Vector pipeline, 5 000 features (EPSG:32631 → 4326) | 1 675 ms, 0.34 ms per feature |
| Coordinate transform, 5 000 pairs | 6.0 ms, 0.0012 ms per pair |
| Raster inspection, 512 × 512 tiled COG-like | 7.8 ms |
| Raster inspection, 512 × 512 striped uncompressed | 9.9 ms |
| PostGIS insert, 5 000 features in 4326 | 239 ms, 0.048 ms per feature |

Stage breakdown for the 5 000-feature run: acquisition 28 ms, integrity 25 ms,
validation 577 ms, normalisation 964 ms, registration plan 0.05 ms. Normalisation
dominates because every geometry is repaired, projected and re-validated in
Python. Validation is the second cost because every geometry is checked with
shapely.

## 11. Tests

| Area | File | Count |
|---|---|---|
| Raster pixel decoding | `tests/unit/test_raster_pixels.py` | 28 |
| Raster operations | `tests/unit/test_raster_operations.py` | 14 |
| COG, HTTP range and tiles | `tests/unit/test_cog_access.py` | 7 |
| External GeoTIFF files | `tests/unit/test_external_geotiff.py` | 12 |
| Independent writer cross-check | `tests/unit/test_geotiff_independent.py` | 10 |
| Vector interoperability | `tests/unit/test_vector_interop.py` | 14 |
| CRS identification and plans | `tests/unit/test_crs.py` | 13 |
| Vector reading and validation | `tests/unit/test_vector_validation.py` | 16 |
| Raster inspection and validation | `tests/unit/test_raster_validation.py` | 8 |
| Pipeline stages, immutability, retry, interruption | `tests/unit/test_ingestion_pipeline.py` | 14 |
| PostGIS facts, repair, registration, feature storage | `tests/integration/test_ingestion_postgis.py` | 14 |

Requirements that the tests answer directly:

| Requirement | Test |
|---|---|
| Invalid geometry | `test_invalid_geometry_is_a_warning_not_a_silent_fix`, `test_inspect_geometry_reports_invalidity` |
| Empty geometry | `test_empty_geometry_is_blocking`, `test_inspect_geometry_reports_empty` |
| Invalid SRID | `test_srid_registry`, `test_plan_refuses_an_unknown_source` |
| Geometry repair reporting | `test_repair_is_reported_and_succeeds`, `test_repair_geometry_makes_it_valid` |
| Duplicate features | `test_duplicates_are_reported` |
| Missing metadata | `test_missing_crs_is_blocking_and_not_assumed`, `test_missing_geokeys_blocks_and_does_not_assume_wgs84` |
| Integrity hashes | `test_pinned_checksum_mismatch_is_blocking`, `test_tampered_bronze_object_is_detected` |
| Interrupted ingestion | `test_interrupted_acquisition_leaves_no_bronze_object` |
| Retry behaviour | `test_retry_reuses_the_bronze_object`, `test_interrupted_acquisition_leaves_no_bronze_object` |
| Immutable original storage | `test_bronze_objects_cannot_be_overwritten_or_deleted`, `test_registration_writes_draft_rows` |
| No silent CRS assignment | `test_missing_crs_is_unknown_and_never_wgs84`, `test_missing_crs_is_blocking_and_not_assumed` |
| Grid refusal | `test_plan_refuses_a_missing_grid_instead_of_using_a_ballpark` |
| Rule vocabulary is closed | `test_every_emitted_rule_code_is_registered` |

## 12. Schema change

Migration `0013_pipeline_rule_codes` widened the `validation_report.rule_code`
check constraint to the pipeline vocabulary and added an index on `rule_code`.
Mission 010 added three rules, and a migration per rule was already awkward, so
`0014_rule_code_namespaces` keeps the known list and also accepts any code that
matches the pipeline namespace pattern. The exact vocabulary stays in
`app/modules/ingestion/checks.py::RULE_CODES`, and a unit test compares it with
the migration: a new rule is reviewed in code, and a typo still fails the suite.

Registration also inserts a `crs` row when an EPSG code is not yet documented
there, copied from PROJ metadata. That row is reference data, not a permission
decision.

## 13. Mission 024 pilot admission gate

Migration `0020` adds the default-deny `pilot_admission` table and rule codes
`PILOT_ADMISSION_REQUIRED`, `PILOT_ADMISSION_MATCH`, `PILOT_ADMISSION_APPROVED`
and `PILOT_SUBSET_APPROVED`. The existing `INGEST_SYNTHETIC_ONLY` blocking rule
remains for every ordinary source.

A non-synthetic source passes discovery only with an approved admission matching
dataset slug, version label, licence code, exact source SHA-256 and byte size,
allowed actions (`internal_view`, `internal_analysis`) and, after extraction, a
dataset extent inside the admitted bbox. Approval requires the licence to be
approved and its default permissions to allow every requested action; ordinary
licence review and publication rules are not bypassed. No approval or real
admission was created in Mission 024; the Khulna OSM candidate remains a pending
qualification package under `docs/quality/mission-024-khulna-*.md/json`.

See ADR-024 and `docs/quality/mission-024-khulna-ingestion-report.md`.

## 14. Mission 025 candidate binding, provenance and acquisition gate

Migration `0021` adds `licence_review_evidence`, `pilot_candidate`,
`pilot_admission.candidate_id` and `dataset_version.pilot_admission_id`.
Structured licence evidence records citations only and never changes review
state or permissions.

A `pilot_candidate` stores exact package fields and TERRAMAP-recomputed
technical evidence (nine checks: hash format, size, feature count, geometry
validity, CRS, bbox, feature IDs, snapshot hash, observation fields). A
qualified candidate can request a pending admission bound to `candidate_id`;
approval still needs an approved licence with all requested actions allowed.
The HTTP ingestion route accepts a non-`SYNTH-` licence only with
`pilot_admission_id`, and refuses a `SYNTH-` licence that passes one.

`pipeline._pilot_checks` rechecks admission `approved` status, candidate
binding, exact target dataset/version/licence, allowed actions, SHA-256, byte
size and artifact bbox inside the admitted bbox before registration. On
success, `dataset_version.pilot_admission_id`, `quality_summary` (snapshot
checksum, source checksum, attribution, feature IDs, decision provenance) and
`asset.source_reference = pilot-admission:{id}:{filename}` retain the binding.
Failures roll back and leave no catalogue rows.

Acquisition is manifest-driven and offline: `app/modules/acquisition/manifest.py`
validates manifest structure, detects duplicates, estimates storage and refuses
automatic downloads until a human approves the licence and an authorised
download is configured. No new network fetch is performed by the module or by
Mission 025; see ADR-025 and `docs/quality/mission-025-khulna-acquisition.md`.
