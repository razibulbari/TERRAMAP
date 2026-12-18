# TERRAMAP — Raster pixel access and windowed processing

Mission 011. This document describes what TERRAMAP can decode, how a window is
read, what it costs, and what was checked against GDAL. It states what is not
supported as clearly as what is.

Evidence files:

- `docs/quality/mission-011-pixels.json` — pixel and statistics agreement with
  GDAL for every fixture.
- `docs/quality/mission-011-cog.json` — COG validation, local and HTTP access,
  overview reads, memory.
- `docs/quality/mission-010-dependencies.json` — dependency weight, from
  Mission 010.

## 1. What exists now

| Piece | Module | Purpose |
|---|---|---|
| Pixel decoder | `app/modules/ingestion/pixels.py` | decode strips and tiles of classic TIFF |
| Byte sources | same | memory, local file, HTTP with byte ranges |
| Windowed reader | same | read only the blocks a window overlaps |
| Operations | `app/modules/ingestion/raster_ops.py` | statistics and masking on a window |
| COG measurement | `scripts/mission011_cog.py` | local, HTTP, overview and tile costs |
| Pixel comparison | `scripts/mission011_pixels.py` | our values against GDAL |
| Fixtures | `tests/fixtures/external/generated/` | written by GDAL and tifffile |

The decoder uses only the standard library and numpy. numpy was already present
because shapely requires it; it is now a direct dependency (ADR-012). No GDAL, no
rasterio, no imagecodecs at runtime.

## 2. Format matrix

### 2.1 Supported

| Feature | Values | Notes |
|---|---|---|
| Container | classic TIFF, little-endian and big-endian | BigTIFF refused |
| Layout | strips and tiles, any block size | a window maps onto either |
| Band layout | chunky (PlanarConfiguration 1) and separate (2) | both verified against GDAL |
| Sample types | uint8, uint16, uint32, int8, int16, int32, float32, float64 | derived from BitsPerSample and SampleFormat |
| Compression | none, LZW, DEFLATE (tags 8 and 32946), PackBits | streams decoded, not described |
| Predictor | 1 (none), 2 (horizontal) on 8, 16 and 32-bit integers | 3 refused |
| Overviews | in the IFD chain and in SubIFDs | readable by level, largest first |
| NoData | `GDAL_NODATA` as a numeric value, including `nan` | a value, not a rescale |
| Sparse blocks | absent blocks (byte count 0) | refused by default; opt-in fill with the declared nodata or zero, and the fill is counted |

### 2.2 Refused, with the situation code in the error

| Feature | Situation code |
|---|---|
| BigTIFF | `RASTER_BIGTIFF_UNSUPPORTED` |
| Not a TIFF, or no image directory for pixels | `RASTER_INVALID` |
| Compression other than the four above (JPEG, WebP, LERC, ZSTD, CCITT) | `RASTER_COMPRESSION_UNSUPPORTED` |
| Bits other than 8, 16, 32, 64, or an unknown sample format | `RASTER_SAMPLE_UNSUPPORTED` |
| PlanarConfiguration other than 1 or 2 | `RASTER_PLANAR_UNSUPPORTED` |
| Predictor 3, or a predictor used on a non-integer sample | `RASTER_PREDICTOR_UNSUPPORTED` |
| FillOrder 2 (bit-reversed bytes) | `RASTER_FILL_ORDER_UNSUPPORTED` |
| Block table missing or inconsistent | `RASTER_BLOCK_TABLE_INVALID` |
| Block offset and byte count outside the file | `RASTER_TRUNCATED` |
| LZW or DEFLATE stream that does not decode | `RASTER_COMPRESSION_CORRUPT` |
| Absent block without opt-in | `RASTER_BLOCK_ABSENT` |
| Window empty, negative or starting outside | `RASTER_WINDOW_INVALID`, `RASTER_WINDOW_OUT_OF_BOUNDS` |
| Band or level index that does not exist | `RASTER_BAND_NOT_FOUND`, `RASTER_LEVEL_NOT_FOUND` |
| Server that ignores byte ranges | `RASTER_RANGE_UNSUPPORTED` |

Not supported by design, not by omission:

- Mask bands are not applied. The reader reports how many mask images a file has
  (`describe()["mask_images"]`); statistics are computed on pixel values, so a
  masked COG gives different numbers than GDAL's masked read. This is deliberate:
  applying a mask is a policy decision for a renderer, not a decoder.
- Colour tables and palettes are not expanded.
- Pixel values are never rescaled, offset or converted, except the exact widening
  to the file's own type.
- Sandboxed TIFF (TIFF/EP georeference) is not read.

## 3. How a window is read

1. The container is parsed from the source with small reads: header, directories
   and the block tables. Nothing else is read.
2. The window is converted to block indices. Only blocks that overlap the window
   are read and decoded.
3. Each block is decompressed, the horizontal predictor is undone, and the bytes
   are viewed as the file's numeric type. No copy of the whole raster is made.
4. The block is placed into an output array of exactly the window size. Pixels
   outside the image at the right and bottom edges are not included; the block
   tells the caller it was `clipped`.
5. `PixelBlock` records `bytes_read` (what was requested from the source),
   `blocks_read`, `sparse_blocks` and the fill value.

Byte sources:

- `FileSource` seeks and reads. A 4 096 × 4 096 uncompressed file costs 1 MiB to
  read a 256 × 256 window instead of 16.8 MB.
- `HttpRangeSource` sends one `Range` request per read and refuses a server that
  answers 200, because accepting it would silently read the whole file.
- `MemorySource` is for bytes already in hand and for tests.

## 4. Operations

Only two operations are implemented, and both are deterministic:

| Operation | Definition |
|---|---|
| `band_statistics` | count, valid count, nodata count, minimum, maximum, mean, sum, sum of squares, population standard deviation |
| `MaskRule` + `mask_statistics` | inclusive range on one band, optionally inverted, nodata never selected; statistics of the selected pixels and the counts |

Rules:

- All arithmetic is in float64.
- NoData is excluded by default, and an all-nodata window returns `null` fields
  rather than zero.
- NaN is never a measurement: it is excluded even when no nodata value is
  declared.
- The variance is computed in two passes. A one-pass formula loses digits when
  the values are large, such as projected coordinates near 5 million metres; a
  test pins that case.
- `stddev` is the population standard deviation (divisor N). `valid_count` and
  `sum_of_squares` are reported so a sample estimate can be derived.

Not implemented: histograms, percentiles, majority statistics, focal filters,
reprojection, resampling and rendering.

## 5. Independent pixel verification

17 fixtures, 16 decodable, 4 windows each, compared with GDAL 3.12.2 through
rasterio 1.5.2:

| Fixture | Content | Result |
|---|---|---|
| `byte.tif`, `int16.tif`, `float32.tif` | classic GDAL files | exact |
| `rgbsmall.tif` | 3 bands, separate planes | exact |
| `cog_strile_...tif` | LZW COG whose blocks are zeroified | exact, with sparse fill |
| `classictiff_*` | big-endian, two strips | exact |
| `empty_nodata.tif` | 1 × 1 | exact |
| `gdal_lzw_predictor.tif` | LZW, tiled, predictor 2 | exact |
| `gdal_lzw_predictor16.tif` | LZW, strips, predictor 2, uint16 | exact |
| `gdal_deflate_rgb.tif` | DEFLATE, strips of 32 rows, 3 bands | exact |
| `gdal_packbits.tif` | PackBits, strips of 64 rows | exact |
| `gdal_int16_strips.tif` | int16 with negative values | exact |
| `gdal_rgb_planar.tif` | PlanarConfiguration 2 | exact |
| `gdal_cog_uint16.tif` | COG from GDAL's COG driver, 2 overviews | exact |
| `tifffile_lzw_pyramid.tif` | LZW pyramid in SubIFDs | exact |
| `truncated_byte.tif` | a valid file cut in half | refused, `RASTER_TRUNCATED` |

Window statistics agree with GDAL's masked read on minimum, maximum and valid
count for all 16 files. The four windows per file include the origin, an interior
window, one that crosses block boundaries, and one that ends at the far edge.

The decoder is also checked against the formula that wrote each generated
fixture, so a test does not compare the decoder with itself.

## 6. COG access evaluation

The COG is `generated/gdal_cog_uint16.tif`: 512 × 512 uint16, DEFLATE, 256-pixel
tiles, two overviews, 126 649 bytes. rio-cogeo 7.0.4 says `is_cog: true`, with no
errors and no warnings. TERRAMAP's own structural check is not used as evidence.

| Access | Cost | Bytes read |
|---|---|---|
| Full read, level 0 | 0.99 ms, 1 127 KiB peak | 91 622 |
| One 256-pixel tile | 0.24 ms, 615 KiB peak | 22 905 |
| Window 256 × 256 at (256, 256) | 0.19 ms, 615 KiB peak | 22 906 (18 % of the file) |
| Overview level 1 (256 × 256) | 0.20 ms | 22 874 |
| Overview level 2 (128 × 128) | 0.15 ms | 11 001 |
| HTTP range, same window | 2.85 ms, 15 requests | 22 906 |

Overview selection is deterministic: `best_level_for(128 * 128)` returns level 2,
`best_level_for(256 * 256)` returns level 1, and a full-resolution budget returns
level 0.

A server that ignores `Range` is refused with `RASTER_RANGE_UNSUPPORTED` instead
of reading the whole file. That was tested against a local server that answers
200 to every request.

HTTP access was tested against a local server on loopback only. No public host was
contacted, and no geographic data was downloaded.

## 7. Memory and performance

| Case | Result |
|---|---|
| 4 096 × 4 096 uncompressed, 16.8 MB, window 256 × 256 | 0.8 ms, **836 KiB peak**, 1.0 MB read (6.25 % of the file) |
| The same file read whole | 9.4 ms, **17 158 KiB peak** |
| 512 × 512 COG, window 256 × 256 | 0.19 ms, 615 KiB peak |
| 512 × 512 COG read whole | 0.99 ms, 1 127 KiB peak |

The window peak is dominated by the output array and the decompressed block, not
by the file. Window size, not raster size, sets the memory cost. A strip layout
reads whole-width strips, so the strip height multiplies the cost; a tile layout
reads only tiles that overlap the window.

## 8. Limitations

1. BigTIFF is still refused. That is the main format a real large raster needs.
2. JPEG, WebP, LERC and ZSTD compression are named but not decoded.
3. Mask bands are not applied, so statistics on a masked file differ from GDAL's
   masked statistics. The difference is reported, not hidden.
4. The metadata inspector (`inspect_geotiff`) still takes the whole file as bytes;
   the windowed path is the pixel reader. A 2 GB file can be windowed, but not
   inspected. This should be united in a later mission.
5. HTTP access has no retry, no cache and no parallel range requests. A real COG
   host would want all three.
6. The decoder is pure Python for the container and numpy for the arithmetic.
   LZW is the slowest path: it is a Python loop over codes.
7. Windows can only be axis-aligned rectangles in pixel space.
8. There is no tiling route, no PMTiles and no renderer, so none of this is
   visible in the map yet. The reason code `RASTER_SERVING_NOT_IMPLEMENTED`
   still stands.
9. No real geographic raster was read. Every fixture is small, synthetic or a
   format test file, and none of it is Khulna data.

## 9. Reproduce

```bash
cd backend

# a throwaway environment with GDAL, for the independent checks only
python -m venv /tmp/rioenv
/tmp/rioenv/Scripts/python -m pip install rasterio==1.5.2 rio-cogeo==7.0.4 \
    tifffile==2025.10.16 imagecodecs==2025.11.11 shapely==2.1.2 pyproj==3.7.2

# rewrite the fixtures, then decode and compare with GDAL
/tmp/rioenv/Scripts/python scripts/mission011_fixtures.py
/tmp/rioenv/Scripts/python scripts/mission011_pixels.py \
    --out docs/quality/mission-011-pixels.json

# COG and HTTP measurements
../.venv/Scripts/python scripts/mission011_cog.py \
    --out docs/quality/mission-011-cog.json

# tests
../.venv/Scripts/python -m pytest -q tests/unit/test_raster_pixels.py \
    tests/unit/test_raster_operations.py tests/unit/test_cog_access.py
```

## Mission 022 — metadata, statistics and derivative operations

Mission 022 extends this foundation without replacing the decoder or NumPy
pipeline. See `docs/quality/mission-022-report.md` for the full evidence.

- **Raster manifest metadata:** optional `width`, `height`, `bands`, `dtype`,
  `nodata`, `pixel_size`, `origin` and `pixel_interpretation` on expected
  manifest assets. Completeness reports profile mismatches, band/dtype/NoData/
  pixel-interpretation conflicts, grid misalignments and coverage gaps;
  blocking rule `VERSION_RASTER_CONSISTENT` records these in version validation.
- **Metadata/statistics:** `raster_ops.windowed_statistics` computes exact
  per-band statistics from bounded windows, including `valid_percentage` and an
  optional exact categorical histogram. `categorical_histogram` refuses more
  than `max_bins` distinct values (`RASTER_HISTOGRAM_TOO_MANY_BINS`) instead of
  truncating. `sampled_statistics` is explicitly marked `estimated: true` and
  is never reported as exact. NaN and NoData are excluded from every statistic.
- **Windowed operations:** six operations now exist: `summary_statistics`,
  `masked_statistics`, `range_mask`, `window_extract`, `mosaic` and `reproject`.
  `mosaic` requires one CRS and an aligned pixel grid, supports
  `first/priority/last/min/max/mean` overlap policies, refuses `mean` for
  integer/categorical data and records every source in lineage. `reproject`
  uses explicit PROJ plans, refuses vertical/compound CRSs (V-02) and refuses
  bilinear/average for categorical data by default; supported methods are
  `nearest`, `bilinear`, `average` and `mode`. Cubic resampling is deferred.
- **COG writer:** `processing/cog.py` writes tiled DEFLATE classic GeoTIFFs
  with internal halving overviews (`nearest`, `mode`, `average` with
  float+continuous guard), metadata before data and an explicit in-memory
  `max_bytes` limit. `rio-cogeo` strict validation and rasterio round-trip pass
  on synthetic fixtures. Streaming COG generation, BigTIFF and mask bands are
  deferred.
- **Mission 023 delivery (implemented, synthetic only):** `GET /api/v1/layers/{slug}/tiles/{z}/{x}/{y}.png` renders 256×256 RGBA EPSG:3857 display tiles from the layer's bound immutable asset and exact version. `?v={render_key}` is version-aware; stale keys return `409 RENDER_CONFIG_STALE`; outside-extent tiles return 404; malformed/out-of-range zoom return 422. Rendering configuration is a versioned `Style` row (`style.maplibre_style["terramap_raster_render"]`, `layer.default_style_id` points current) with grayscale, ramp (`greys/terrain/blue_green/magma`), categorical (explicit colours, unmapped transparent, nearest only) and RGB modes; source data are never modified. Reprojection uses explicit horizontal PROJ plans (vertical/compound refused, V-02); over-budget source windows select an overview or return `422 RASTER_TILE_SOURCE_LIMIT`. Cache/auth: checks run before a bounded in-process LRU (`TERRAMAP_RASTER_TILE_CACHE_MB`, default 64); private/internal tiles use `private, no-store`, `Vary: Cookie`, no ETag; only anonymous public-immutable layers get `public, max-age=0, must-revalidate` with ETag/304. MapLibre workspace adds raster layers, opacity/visibility/reorder/remove/restore, metadata and curator rendering controls. Evidence: ADR-023, `docs/quality/mission-023-report.md`, `mission-023-validation.json`, `mission-023-bench.json`, `mission-023-docker-smoke.json`, `mission-023-browser.json`. No real data was ingested; `INGEST_SYNTHETIC_ONLY` stays active.
