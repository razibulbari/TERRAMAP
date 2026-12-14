# TERRAMAP — Interoperability and external format validation

Mission 010. Everything here was measured against files this project did not
write, and against tooling it does not use at runtime. No real geographic dataset
was acquired, no boundary was published, and no CRS was assigned without a
declaration.

## 1. What was tested against what

| Side | Tool | Version | Role |
|---|---|---|---|
| Our reader | `app/modules/ingestion/raster.py` | this commit | the code under test |
| External files | GDAL autotest data set (`autotest/gcore/data`) | tree of 2026-12-12 | 12 TIFFs written by GDAL or classical encoders |
| Generated fixtures | GDAL 3.12.2 through rasterio, and tifffile | Mission 011 | 9 files: LZW with predictor, PackBits, planar, COG with overviews, a tifffile pyramid, a truncated copy |
| External file (not committed) | OGC GeoPackage implementation sample | 1.2, from geopackage.org | 16 feature layers, 2D and 3D, all geometry types. No licence file accompanies it, so its bytes are not redistributed; see §4 |
| Independent writer and reader | tifffile | 2025.10.16 | writes TIFFs with its own encoder; values compared with ours |
| Independent decoder | imagecodecs | 2025.11.11 | gives tifffile LZW and PackBits encoding |
| Established GIS tooling | GDAL through rasterio | GDAL 3.12.2, rasterio 1.5.2 | second opinion on every metadata field |
| Formal COG validator | rio-cogeo | 7.0.4 | COG requirements, not our own indicators |

The fixture set is recorded file by file in
`backend/tests/fixtures/external/manifest.json`: URL, SHA-256, size, purpose and
the terms recorded for it. Every file is under 1 MB except the generated
20.9 MB memory fixture, which is not committed. None of them is Khulna data, an
administrative boundary or a dataset of a named place.

Evidence files:

- `docs/quality/mission-010-gdal-crosscheck.json` — per file: our reading, the
  GDAL reading, the rio-cogeo verdict, disagreements, time and traced memory.
- `docs/quality/mission-010-dependencies.json` — installed size, cold import
  time and peak memory for each candidate dependency.
- `docs/quality/mission-010-geoparquet.json` — the GeoParquet experiment.

## 2. External GeoTIFF compatibility report

### 2.1 What the reader got right, and what it learned

Ten files were read and compared field by field with GDAL. After four fixes, all
ten agree on width, height, band count, data type, compression, overview count
and CRS. No field is inferred.

| File | Content | Result |
|---|---|---|
| `byte.tif` | 20 × 20 uint8, stripped, EPSG:26711, 60 m pixels | read; 0 blocking checks |
| `float32.tif` | 20 × 20 float32, stripped, EPSG:26711 | read; data type correct |
| `int16.tif` | 20 × 20 int16, stripped, EPSG:26711 | read; signed type correct |
| `rgbsmall.tif` | 50 × 50 RGB, DEFLATE, EPSG:4326, 3 bands | read; band count and geographic model correct |
| `classictiff_one_strip_be_long.tif` | 1 × 1, **big-endian** | read; byte order reported as `big`; no GeoKeys, refused on CRS |
| `classictiff_two_strip_short.tif` | 1 × 2, two strips | read; strip count 2 |
| `bigtiff_one_strip_long.tif` | BigTIFF, little-endian | refused with an explicit BigTIFF message |
| `bigtiff_one_strip_be_long.tif` | BigTIFF, big-endian | refused with an explicit BigTIFF message |
| `empty_nodata.tif` | `GDAL_NODATA` tag present but empty | nodata reported as absent, with a note |
| `unknown_compression.tif` | compression code 65535 | reported as `UNKNOWN_65535`, never mapped to a known code |
| `tiled_bad_offset.tif` | tiled, first tile offset unusable | metadata read; the reader never follows an offset |
| `cog_strile_arrays_zeroified_when_possible.tif` | 20 × 20 RGB LZW, GDAL COG with a mask | read; mask not counted as an overview |

### 2.2 Gaps the external files exposed, all fixed

| Gap | Found by | Fix |
|---|---|---|
| RATIONAL tags crashed the parser (`repeat count` error) | any tifffile file with a rational tag | the value count is multiplied correctly |
| SubIFDs (tag 330, TIFF type 13) were invisible, so a pyramid looked flat | tifffile pyramid | SubIFD offsets are followed and counted |
| A transparency mask was counted as an overview | GDAL COG with a mask IFD | only `NewSubfileType` bit 0 counts as reduced resolution |
| An empty `GDAL_NODATA` tag was treated as a value | `empty_nodata.tif` | an empty tag means no nodata value, and the report says so |
| A file with pixel data between the image directories passed the COG check | tifffile pyramid, our own writer | metadata-before-data is now a required indicator |

### 2.3 Supported features

| Feature | Supported | Notes |
|---|---|---|
| Little-endian and big-endian TIFF | yes | both verified against independent files |
| Strips and tiles | yes | block shape reported |
| Strips or tiles with several blocks | yes | offsets are counted, never followed |
| uint8, uint16, int16, int32, float32, float64 | yes | derived from BitsPerSample and SampleFormat |
| Multi-band (1 to 3 bands verified) | yes | band count reported; RGB photometric value read |
| No compression, LZW, DEFLATE (both tags), PackBits | described | the reader names the code; it does not decode pixels |
| JPEG, WebP, LERC, ZSTD in TIFF | named only | code is reported; no decode |
| GeoKeys with projected or geographic EPSG code | yes | user-defined code 32767 is reported as no EPSG code |
| ModelPixelScale + ModelTiepoint | yes | pixel size and origin |
| ModelTransformation | presence only | not converted to pixel size; stated in the report |
| `GDAL_NODATA` | yes | empty tag handled |
| Internal overviews in the IFD chain | yes | reduced-resolution IFDs counted |
| Internal overviews in SubIFDs | yes | Scene 010 fix |
| Masks and extra full-resolution IFDs | separated | reported, not counted as overviews |
| BigTIFF | **no** | identified and refused |
| Pixel decoding, any compression | **no** | needs GDAL or Rasterio |
| Reprojection of raster data | **no** | by policy (ADR-007, ADR-010) |
| COG certification | **no** | indicators only; see §3 |

### 2.4 What needs GDAL or Rasterio

- Reading pixels, and therefore windowed reads, masks, palettes and colour tables.
- Any compression strategy beyond naming the code.
- BigTIFF.
- Building overviews, reformatting a GeoTIFF as a COG, and formal COG validation.
- Reading a raster's own statistics or scale/offset metadata.

None of these is needed to register a raster, which is why they stay out of the
application for now. ADR-011 records when that changes.

## 3. COG validation report

### 3.1 What the check does now

A COG has four structural properties that matter for range-based serving:

1. tiled blocks;
2. a compression that a COG reader accepts (LZW, DEFLATE, ZSTD, LERC, WEBP, JPEG);
3. internal overviews;
4. all image file directories and tag values **before** the first pixel byte.

The fourth was added in this mission. Property 3 was also corrected: only
reduced-resolution IFDs count, and SubIFDs are read.

The reader reports these as indicators and never writes "this is a COG".

### 3.2 Formal verdict, from rio-cogeo

| File | Our indicators | rio-cogeo verdict | Agreement |
|---|---|---|---|
| GDAL COG with mask, 20 × 20 | incomplete: no overviews | valid | no (see §3.3) |
| `empty_nodata.tif`, 1 × 1 | incomplete: not tiled, no overviews | valid | no (see §3.3) |
| Our 32 × 32 fixture | complete | valid | yes |
| tifffile SubIFD pyramid, 64 × 64 | incomplete: metadata after data | invalid | yes |
| Our 2 048 × 2 048 fixture | complete | invalid: block too large | no (see §3.3) |
| `byte.tif`, stripped | incomplete | invalid | yes |
| `rgbsmall.tif`, stripped | incomplete | invalid | yes |
| `synthetic-4096-raw.tif`, uncompressed | incomplete | invalid | yes |

### 3.3 Recorded disagreements

These are kept, not smoothed over.

1. **Tiny files without overviews.** rio-cogeo accepts a 1 × 1 or 20 × 20 file
   without overviews, because overviews are pointless at that size. Our indicator
   list requires them. Our check is therefore conservative: it answers "would
   this serve well at scale", not "is this a valid COG".
2. **Block size.** Our 2 048-pixel single-tile file satisfies every indicator we
   test, and rio-cogeo rejects it. rio-cogeo models block size and the ordering
   of the main image relative to its overviews more strictly than we do.
3. **The mask IFD, resolved in GDAL's favour.** Our first reading counted a mask
   as an overview; GDAL and the TIFF specification say otherwise. The reader now
   follows `NewSubfileType`.

Consequence: a COG verdict is not a gate anywhere in the ingestion pipeline. The
indicator list is advisory, and the API report says what is missing rather than
claiming compliance.

### 3.4 Byte-range access, HTTP ranges and windowed reading

Not implemented and not claimed. The reader takes a whole byte string, so no
range request has a user. A COG without a range-capable serving route behaves
like any other GeoTIFF with a tidy header. The tile-serving route remains
unbuilt (Mission 007 reason code `RASTER_SERVING_NOT_IMPLEMENTED`).

## 4. Vector format compatibility matrix

| Format | Read | Write | CRS declaration | Geometry | Result |
|---|---|---|---|---|---|
| GeoJSON (RFC 7946 and 2008 `crs` member) | yes | test fixtures only | `crs` member, or an explicit descriptor declaration | Point, LineString, Polygon, Multi\*, GeometryCollection, Z | supported |
| GeoPackage 1.2 | yes | test fixtures only | `gpkg_geometry_columns.srs_id`; 0 and -1 handled as undefined | 16 layers of the OGC sample read: every simple, multi and collection type, 2D and 3D | supported with a named layer |
| PostGIS | yes, native | yes | column SRID | all types | supported |
| GeoParquet 1.1 | no | no | `geo` metadata, `crs` as PROJJSON or null | WKB | evaluated, deferred (§5) |
| Shapefile | no | no | `.prj` sidecar | — | not supported; no reader |

Details that matter in practice:

- **Layers.** A GeoPackage can hold many layers with different CRS values. The
  OGC sample has 16 feature layers, 13 of them with `srs_id = 0`. The reader now
  refuses a multi-layer file and names the layers; a single-layer file is read
  without a hint. Nothing is picked at random any more.
- **Undefined CRS.** `srs_id = 0` (undefined geographic) and `-1` (undefined
  Cartesian) produce no CRS and therefore a blocking check. The note records the
  value.
- **Null geometry.** The OGC sample has one per layer. It is reported as a
  blocking `VECTOR_GEOMETRY_PRESENT` failure, counted, and never dropped
  silently.
- **Z.** Detected from the GeoJSON position and from the WKB type code in
  GeoPackage. A 3D file is refused by default, because the platform stores 2D
  geometry and has no vertical datum policy (V-02). `allow_z_drop` accepts the
  loss, and the normalisation stage records how many features lost Z.
- **M.** Detected from the WKB type code, because the geometry library drops M.
  Reported as a warning with a count; M is not stored.
- **Mixed geometry.** A GeometryCollection, a MultiPolygon and a MultiLineString
  in one document are read and reported by type. A layer that must be polygonal
  fails a family check.
- **Large collections.** 1 500 and 5 000 features run through the full pipeline;
  see §6.

### 4.1 Fixture distribution, resolved in Mission 011

The OGC GeoPackage sample states no terms and ships no licence file. Its bytes
are therefore not committed. `tests/fixtures/external/manifest.json` keeps the
record with `"distributed": false` and the source URL, and the tests that need it
skip when the file is absent. The committed multi-layer fixture is generated by
`write_multilayer_geopackage`, is labelled synthetic, and covers the same
structures: several layers, a null geometry, an undefined `srs_id` and a 3D
point. No other fixture in the set is unlicensed; the GDAL autotest files carry
the GDAL repository's MIT licence.

## 5. GeoParquet evaluation

Measured with pyarrow 26.0.1 and shapely 2.1.2 in a throwaway environment:

| Item | Value |
|---|---|
| Dependency | pyarrow, 29.8 MB wheel, 89.45 MiB installed, 441 ms cold import |
| 1 500 polygons, WKB, ZSTD | 13.6 KB; write 3 ms |
| Read metadata only | 6 ms, 3.7 KiB traced |
| Read all rows and decode WKB | 408 ms, all 1 500 geometries valid |
| Contract | the `geo` metadata key: version, primary column, encoding, geometry types, CRS as PROJJSON or null, optional bbox and covering columns |

Verdict: **not in the initial production set.** The qualified sources distribute
shapefile, GeoPackage or GeoJSON. A reader would add one large binary dependency
and a second metadata contract for no current source. It becomes worthwhile when
a source offers GeoParquet, or when a row-group filter is needed to read a
feature subset from a large file without a database.

A `.parquet` file is refused with `UNSUPPORTED_FORMAT` today, and the message
says the format was evaluated and deferred.

## 6. Memory and performance benchmarks

Measured on Windows 11, Python 3.14.5, warm process where stated.

### 6.1 Reader against GDAL

| File | Size | Our reader | GDAL (rasterio) |
|---|---|---|---|
| `byte.tif` | 0.7 KB | 0.7 ms, 4.7 KiB | 25.6 ms, 19.1 KiB (first open, includes driver init) |
| `rgbsmall.tif` | 5.4 KB | 0.3 ms, 4.1 KiB | 1.9 ms, 4.8 KiB |
| `empty_nodata.tif` | 0.2 KB | 0.2 ms, 3.4 KiB | 2.5 ms |
| 2 048 × 2 048 DEFLATE | 24 KB | 4.6 ms | 2.6 ms |
| 4 096 × 4 096, uncompressed | 20.9 MB | 13.6 ms, **20.0 MiB peak** | 2.5 ms, **~0 MiB peak** |

The last row is the important one. GDAL reads the header and stops; our reader
takes the whole file, so memory grows with file size. That is the cost of not
carrying GDAL, and it is why a large raster is not yet practical.

### 6.2 Dependency weight

| Package | Wheel | Installed | Cold import | Peak traced |
|---|---|---|---|---|
| rasterio (+ deps) | 31.5 MB | 94.8 MiB | 988 ms | 15.2 MiB |
| rio-cogeo | 21 KB | 0.14 MiB | 1 716 ms | 25.4 MiB |
| pyarrow | 29.8 MB | 89.45 MiB | 441 ms | 10.3 MiB |
| pyproj (in use) | — | 24.47 MiB | 436 ms | 8.8 MiB |
| shapely (in use) | — | 6.16 MiB | 444 ms | 9.4 MiB |
| tifffile (test only) | 231 KB | 2.51 MiB | 484 ms | 11.8 MiB |
| imagecodecs (test only) | 19.1 MB | 46.72 MiB | 373 ms | 8.4 MiB |

### 6.3 Pipeline with external-style input

Unchanged from Mission 009 for vector throughput, and now measured on a larger
collection: 5 000 features through the whole pipeline in 1 675 ms. The OGC
GeoPackage sample layers add no measurable cost (two rows each).

## 7. Recommended production format support

Vector:

1. **GeoJSON** with an explicit CRS declaration. RFC 7946 default is recorded but
   still refused, as before.
2. **GeoPackage** with a named layer. Multi-layer files must name the layer.
3. **PostGIS** as the native store.
4. Not supported: Shapefile, GeoParquet, KML, FileGDB.
5. Refused: Z without an explicit decision, M without a decision, undefined CRS,
   null geometry.

Raster:

1. **GeoTIFF and COG**, classic TIFF container, little or big endian, strips or
   tiles, 1–4 bands, uint8/uint16/uint32/int8/int16/int32/float32/float64, no
   compression, LZW, DEFLATE, PackBits, chunky or separate planes.
2. Required metadata: GeoKeys with an EPSG code, and pixel scale plus tiepoint.
3. Refused: BigTIFF, no GeoKeys, user-defined CRS, missing georeference.
4. Named but not decoded: JPEG, WebP, LERC, ZSTD compression.
5. From Mission 011 the accepted set is also decodable and window-readable; the
   full matrix and the error situations are in `docs/raster-processing.md`.

## 8. Limitations

1. BigTIFF is refused. There is no workaround short of GDAL.
2. Raster inspection loads the whole file. A 20.9 MB file costs 20 MiB of peak
   memory; a 2 GB file would cost 2 GB.
3. The reader never decodes pixels, so it cannot confirm that pixel data is
   readable, that tile offsets are correct, or that a compression stream is sound.
   `tiled_bad_offset.tif` is read as metadata and would fail on a pixel read.
4. COG indicators are not certification. Two disagreements with rio-cogeo are
   recorded in §3.3 and not hidden.
5. The GeoPackage reader reads one layer, needs a name for a multi-layer file,
   does not read rtree indexes, and ignores GeoPackage extensions.
6. M values are detected and then dropped by the geometry library. The warning is
   the only record.
7. Z is refused by default; a decision on vertical handling is still V-02.
8. The HTTP range path, PMTiles and raster tile serving are still unbuilt, so the
   COG advantage is theoretical for this project today.
9. Test coverage of external files is 12 TIFFs and one GeoPackage. That is wider
   than the Mission 009 self test and still small.
10. imagecodecs and tifffile are development-only; a machine without them skips
    the independent-writer tests rather than failing.
11. The external fixture set is 12 TIFFs plus one GeoPackage, chosen for edge
    cases rather than for breadth. It does not cover tiled BigTIFF, JPEG-in-TIFF
    pixels, palettes, colour tables, rotated rasters, or a GeoPackage with
    extensions.

## 10. Tests added

36 new tests, 239 in total. New files: `test_external_geotiff.py` (12),
`test_geotiff_independent.py` (10), `test_vector_interop.py` (14). Four Mission
009 tests were updated for the corrected COG indicators and the rule vocabulary.

## 9. Reproduce

```bash
# application environment
cd backend
PYTHONPATH=. ../.venv/Scripts/python scripts/mission010_ours.py /tmp/mission010_ours.json

# throwaway environment with GDAL and the COG validator
python -m venv /tmp/rioenv
/tmp/rioenv/Scripts/python -m pip install rasterio==1.5.2 rio-cogeo==7.0.4
/tmp/rioenv/Scripts/python backend/scripts/mission010_crosscheck.py \
    --ours /tmp/mission010_ours.json --out docs/quality/mission-010-gdal-crosscheck.json

# dependency weight
/tmp/rioenv/Scripts/python backend/scripts/mission010_dependencies.py \
    --label gdal-venv --out docs/quality/mission-010-dependencies.json rasterio pyarrow rio_cogeo

# tests
TERRAMAP_DATABASE_URL=... ../.venv/Scripts/python -m pytest -q
```
