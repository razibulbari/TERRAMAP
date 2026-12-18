# Mission 022 — Reprojection and resampling

- **Date:** 2026-12-18
- **Status:** Implemented with documented limitations and independently checked
  against GDAL/rasterio and an analytic plane. Horizontal transformation only;
  vertical datum conversion remains blocked (V-02).

## 1. Reprojection workflow

Module: `backend/app/modules/processing/resample.py`. Operation: `reproject`.
Parameters: `target_srid` (required), `resolution: [x, y]` in target CRS units
(required), `method` (`nearest`, `bilinear`, `average`, `mode`; default
`nearest`), `categorical` (default `true`), optional `extent`
`[minx, miny, maxx, maxy]` in target CRS, optional `output_nodata`.

Steps:

1. Require source CRS, stored origin and pixel size; refuse missing values
   (`REPROJECTION_SOURCE_CRS_MISSING`, `REPROJECTION_GEOREFERENCE_MISSING`).
2. Require a known target EPSG code and refuse any source or target with a
   vertical component, including compound CRSs
   (`REPROJECTION_VERTICAL_NOT_SUPPORTED`). Vertical datum conversion is not
   attempted or approximated.
3. Plan the horizontal transformation through
   `app.modules.crs.service.plan_transformation` (PROJ); refuse missing grids
   or ballpark fallbacks. Build and verify the reverse transformation through
   a separate `TransformerGroup` with `allow_ballpark=False` and missing-grid
   checks (`REPROJECTION_INVERSE_UNAVAILABLE`). The transformation description,
   PROJ pipeline description and accuracy are recorded in the job result.
4. Compute the output extent. If `extent` is given, use it; otherwise
   transform source bounds with PROJ `transform_bounds(..., densify_pts=21)`.
   Output origin is top-left; width/height are `ceil((max - min) / resolution)`.
   Pixel grid and extent are deterministic for the same inputs.
5. Reproject in output windows; read bounded source windows with edge clipping;
   write through the existing temp GeoTIFF writer; validate the first strip
   read-back; register a derived product with lineage to the source asset.

Assigning CRS metadata is never used as a substitute for coordinate movement:
the source CRS and target CRS are explicit, and the output pixels are sampled
at transformed coordinates.

## 2. Resampling methods and suitability

| Method | Suitable for | Behaviour |
|---|---|---|
| `nearest` | categorical and continuous | Nearest source pixel centre; exact value preservation; out-of-bounds → output NoData. Default and only method allowed for categorical besides `mode`. |
| `mode` | categorical | Most frequent valid source value in the output footprint; deterministic smallest-value tie break; exact values. |
| `bilinear` | continuous only | Weighted mean of four neighbouring source pixel centres; NoData/NaN neighbours dropped and remaining weights renormalised; no neighbour → output NoData. Refused when `categorical=true` (`REPROJECTION_INTERPOLATION_REFUSED`). |
| `average` | continuous only | Mean of valid source pixels in the footprint; float64; refused for categorical or non-floating data. Not a categorical aggregation. |
| Cubic | evaluated, not implemented | Deferred. Not claimed as supported. |

Categorical refusal is enforced by default: bilinear/average on categorical
data is an error, not a silent change of class values.

## 3. NoData, boundaries and edge handling

- Source declared NoData and NaN are excluded; no invalid pixel becomes a zero
  observation.
- Output NoData is explicit: the source NoData is inherited when available;
  otherwise an explicit `output_nodata` is required, otherwise the plan refuses
  (`REPROJECTION_NODATA_REQUIRED`). No sentinel is invented.
- Pixels that transform outside the source, or whose valid neighbours are
  absent, become output NoData.
- Window reads clamp to source bounds; a window partially outside the source is
  read safely. The nearest sampler clips out-of-bounds local indices before
  masking (an out-of-bounds `IndexError` found by the benchmark was fixed and
  covered by tests).
- Fully masked output is possible and is represented as all output NoData, not
  zero-filled.
- Source orientation must be north-up (positive x, negative y); other
  orientations are refused.

## 4. Numerical validation

Unit tests (`tests/unit/test_resample.py`, 8 tests) cover identity, projected
to geographic nearest analytic centres, bilinear plane and NoData exclusion,
average, mode tie-breaking, categorical interpolation refusal, vertical /
compound CRS refusal, invalid resolution, same-CRS non-identity resampling and
source NoData requirements. Integration tests cover a `reproject` job
(EPSG:32646 → EPSG:4326 nearest, categorical) with output validation and
lineage, and a vertical target EPSG:5773 that the runner refuses with
`REPROJECTION_VERTICAL_NOT_SUPPORTED`.

Independent validation (`docs/quality/mission-022-validation.json`):
rasterio 1.5.2 / GDAL 3.12.2, synthetic 64x48 float32 plane in EPSG:32646 with
NoData at two corners and one interior pixel, target EPSG:4326, 0.0004 degree
resolution, output 46 x 32.

| Method | Valid pixels compared | Pixel mismatches | Analytic plane max diff | Difference vs GDAL |
|---|---|---|---|---|
| `nearest` (categorical) | 1472 | 0 | — | max 0.0, mean 0.0 |
| `bilinear` (continuous) | 1472 | 1472 (all differ by small amounts) | 1.53e-5 (float32 rounding) | max 0.361, mean 0.030 (tolerance 0.5, about 0.1 % of the value range) |

Centre-coordinate transformation by pyproj and `rasterio.warp.transform`
differed by 0.0 degrees in both axes. The bilinear GDAL difference is recorded,
not hidden: GDAL's approximate warp transformer uses a default error threshold,
while TERRAMAP evaluates exact inverse coordinates and an analytic linear plane
matches to 1.5e-5. For nearest, pixels and NoData mask match exactly (0
mismatches). Both methods kept the NoData mask equal to GDAL.

Same-CRS resampling with a different resolution is a coordinate-resampling
operation, not a no-op; repeated reprojection is known to accumulate
resampling error and is not claimed to be lossless. No round-trip accuracy
claim is made.

## 5. Limitations

- Cubic resampling is deferred.
- Vertical and compound CRS conversion is refused; V-02 remains blocked.
- The reprojection path is a correctness-oriented windowed NumPy reference,
  not a GDAL replacement for very large rasters. A 1024 x 1024 float32 source
  took 174 ms (nearest) and 355 ms (bilinear) with 50 MB / 96 MB traced peak
  in the benchmark (`mission-022-bench.json`).
- Grids missing from PROJ still refuse; no grid download was added.
- No per-pixel transformation uncertainty field is produced; PROJ's stated
  accuracy is recorded as transformation metadata.
