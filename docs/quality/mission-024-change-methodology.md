# TERRAMAP — Mission 024 change-detection methodology

- **Date:** 2026-12-19
- **Algorithm version:** `1.0.0` (`TEMPORAL_ALGORITHM_VERSION`)
- **Scope:** Synthetic validation only. No result in this document describes real
  geography or Khulna. Real-data use needs a separate curator-approved pilot.
- **Evidence:** `docs/quality/mission-024-validation.json`,
  `docs/quality/mission-024-bench.json`, `docs/adr/ADR-024-temporal-gis.md`.

## 1. Purpose and non-claims

This document defines the numerical methods used by the temporal analysis
runner and the checks that bound their interpretation. The methods are
implemented with NumPy in the TERRAMAP backend. rasterio/GDAL, pyproj and an
independent NumPy truth implementation are used only by the validation script
as reference checks; they are not production dependencies.

The synthetic fixtures are deterministic rasters near the fictional Aster Vale
grid (20 E, 60 N in EPSG:4326; projected EPSG:32646 near 500000 E, 2400000 N).
They validate algorithm behaviour and numerical consistency. They do not
validate real sensor accuracy, classification accuracy, OSM completeness,
tidal/datum effects or any real place.

## 2. Preconditions and alignment contract

Two-input operations (`continuous_difference`, `categorical_transition`,
`land_cover_transition`) require one exact native grid. The service resolves each
input to an immutable asset and version, then checks:

| Check | Refusal code |
|---|---|
| Both rasters declare a CRS and CRS SRIDs are equal | `TEMPORAL_CRS_MISMATCH` |
| Both rasters have a stored grid origin and origins agree within relative `1e-9` tolerance | `TEMPORAL_ORIGIN_MISMATCH` |
| Both rasters have a stored pixel size and pixel sizes agree within relative `1e-9` tolerance | `TEMPORAL_RESOLUTION_MISMATCH` |
| Width and height are equal | `TEMPORAL_ALIGNMENT_REQUIRED` |
| North-up grid with positive x and negative y pixel size | `TEMPORAL_GRID_MISMATCH` |
| Selected bands exist; band index is valid | `TEMPORAL_BANDS_MISMATCH` / `TEMPORAL_INPUT_INVALID` |
| Numeric, non-complex samples | `TEMPORAL_DTYPE_INCOMPATIBLE` |
| Categorical inputs use integer dtype and explicit valid class schema | `TEMPORAL_CATEGORICAL_MISMATCH` / `TEMPORAL_CLASS_SCHEMA_INVALID` |
| Version has an explicit observation date | `TEMPORAL_OBSERVATION_TIME_MISSING` |

No implicit reprojection, warping, shift, resampling, CRS inference or band
fallback occurs. If grids differ, the request is refused and must be preceded by
an explicit alignment/reprojection step. In validation the records show
`decision: "native_grid_identical"` and `resampling: "none"`.

Continuous inputs may be integer or floating point. NaNs are treated as missing.
Categorical inputs require an explicit `class_schema` of unique integer codes
with non-empty labels (maximum class count enforced). Codes are labels, never
numbers to subtract. NoData cannot also be a class code, and any raster value
outside the declared schema is refused rather than silently mapped.

## 3. Missing data and excluded pixels

For every two-input operation:

```
valid = not_nodata_or_nan(earlier) AND not_nodata_or_nan(later)
excluded_pixels = total_pixels - valid_pixels
```

A pixel excluded in either input is excluded from changed/unchanged counts,
transition matrix and area totals. Excluded counts are reported separately, and
pixel conservation is checked:

```
valid_pixels + excluded_pixels == total_pixels
```

Persistent and transient NoData are therefore distinguishable in the structured
result: a pixel valid in one period but NoData in the other is excluded, not
counted as change. `percentage_change` excludes valid pixels whose earlier value
is exactly `0` in addition to NoData/NaN, because the percentage is undefined
there.

## 4. Continuous change detection

All arithmetic uses float64 working values; GeoTIFF output for difference modes
is float32 with default NoData `NaN` (configurable explicit output NoData).
`threshold_change` writes uint8 with values `0` (valid, unchanged), `1` (changed)
and default NoData `255` (configurable integer 0..255).

| Mode | Definition | Additional exclusion |
|---|---|---|
| `difference` | `later - earlier` | NoData/NaN in either input |
| `absolute_difference` | `abs(later - earlier)` | NoData/NaN in either input |
| `percentage_change` | `(later - earlier) / abs(earlier) * 100` | NoData/NaN in either input; `earlier == 0` |
| `threshold_change` | `1` if `abs(later - earlier) > threshold`, else `0`; valid unchanged pixels are `0` | NoData/NaN in either input; threshold must be finite and `>= 0` |

The threshold comparison is strictly greater (`>`), not greater-or-equal.
Threshold `0` therefore marks any non-zero absolute difference as changed.
Validity counts refer to pixels that remain valid after mode-specific
exclusions (for example zero denominators in percentage mode).

## 5. Categorical and land-cover transition analysis

### 5.1 Transition matrix and raster

For each valid pixel with earlier class index `i` and later class index `j`, the
accumulator increments `matrix[i, j]`. Rows are earlier classes, columns are
later classes. `changed_pixels` counts `i != j`; `unchanged_pixels` counts
`i == j`. The transition raster stores `i * n + j + 1` as int32, with `0` as
NoData; this index is an aid to map symbology, not a class value.

The structured result lists the class schema, per-class counts, matrix of pixel
counts, valid/changed/unchanged/excluded pixels and a transition-raster checksum.
A transition raster is read back with rasterio in validation and compared
pixel-for-pixel against the independent truth.

### 5.2 Area method

Area is never inferred from degree values as if they were metres.

- **Projected CRS:** constant pixel area = `abs(pixel_size_x * pixel_size_y) *
  unit_conversion_factor^2`, where the factor comes from the CRS first axis.
  The recorded method is `projected_crs_pixel_area`.
- **Geographic CRS (e.g. EPSG:4326):** ellipsoidal area of every grid cell is
  computed as a geodesic polygon with pyproj `Geod` using the CRS ellipsoid's
  semi-major axis and inverse flattening (`geodesic_cell_area`). Row areas vary
  with latitude and are applied to matrix cells by row of origin. The recorded
  grid/PROJ ellipsoid parameters and row summaries accompany the result.

For synthetic EPSG:32646 validation: pixel size 30 m gives 900 m² per pixel,
including cells whose origins are outside the projected CRS area. For synthetic
EPSG:4326 validation (0.01 degree cells near 60 N), geodesic row areas vary from
about 619,906 m² to 624,199 m²; both the production row areas and matrix total
match an independent pyproj recalculation with 0.0 m² difference.

### 5.3 Class balance and reconciliation

For each class `c` with area matrix `A[i, j]` (m²):

- area at A: `sum_j A[c, j]`;
- area at B: `sum_i A[i, c]`;
- persistence: `A[c, c]`;
- gross gain: `area_B - persistence`;
- gross loss: `area_A - persistence`;
- net change: `area_B - area_A`;
- persistence fraction of A: `persistence / area_A` or `null` if A has zero area.

`changed_area_m2 = valid_area_m2 - sum_c persistence_m2`.
Area conservation checks `abs(sum(A) - valid_area_m2) <= tolerance`, with
tolerance `max(absolute tolerance, relative tolerance * max(1, valid_area_m2))`
as recorded in each result. Pixel conservation is checked separately. Any
non-finite result is serialized as a string and rejected by JSON validation
rather than emitted as invalid JSON.

## 6. Temporal statistics and trend

### 6.1 Per-pixel statistics over 1–24 observations

Inputs must share CRS, origin, pixel size, shape and selected band index; they
are processed in grid strips sized from the configured processing memory budget
with a conservative working-copy estimate. A strip that cannot fit even one row
is refused with `TEMPORAL_RESULT_LIMIT`; no unbounded whole-array fallback is
used.

For each observed pixel over the `n` observations where it is valid:

- `count` = number of valid observations (0..24);
- `minimum`, `maximum`, `mean`;
- `population_stddev` = sqrt of population variance (divisor `count`);
- `median` where the total valid pixels fit within the fixed median sample
  budget (1,000,000 valid samples in the benchmarked build); otherwise
  `median_available: false` and median is `null`;
- `total_pixels` and `excluded_pixels` (per observation and overall as recorded).

A pixel with no valid observations is excluded from statistical summaries.
Statistics use exact accumulation in float64; median uses explicit value
storage only while the sample budget allows it.

### 6.2 Trend model

For a pixel series with at least three observations at distinct observation
dates, time is converted to decimal years from the first date using 365.25
days/year. The estimate fits ordinary least squares (OLS):

```
value = intercept + slope * years_since_first_observation
```

Reported fields: `observation_count`, `slope_per_year`, `intercept`, `r_squared`,
two-sided Student-t `p_value` with `df = n - 2`, `alpha = 0.05`,
`statistically_significant`, and `minimum_observations = 3`. If fewer than three
observations or fewer than three distinct dates exist, `available: false` with a
reason and null trend fields. If total variance is zero, slope is `0`/undefined
as recorded and significance is not asserted without a valid p-value. A p-value
is never produced without a valid t statistic and degrees of freedom.

Using actual observation dates means a missing year (2023 in the demo) widens
the time interval; the algorithm does not fill the gap, shift dates or treat
observations as equally spaced. The trend is a statistical description of the
supplied series, not a causal claim or a forecast. With very few observations,
p-values are sensitive to assumptions and must be read with `alpha` and
`observation_count`.

The Student-t p-value is computed in pure Python using a regularized incomplete
beta continued fraction. Validation compares the p-value with an independent
implementation (scipy/Student-t where available in the reference environment)
and records `p_value_matches_independent` in `mission-024-validation.json`.

## 7. Reproducibility and provenance

Every job result records:

- algorithm version `1.0.0` and operation name;
- ordered input version labels, version ids, observation periods and asset
  SHA-256;
- parameters (mode/threshold/class schema/band/output NoData) and alignment
  decision;
- input/output counts, excluded pixels, reconciliation flags and area metadata;
- derived-product checksums, storage keys and lineage;
- draft/unpublished status.

The same deterministic synthetic inputs and parameters reproduce the same
structured values and checksums (apart from wall-clock timestamps). Outputs are
stored as draft derived products; publication remains a separate curator action.

## 8. Independent validation summary

`backend/scripts/mission024_validation.py` (reference Python with rasterio
1.5.2 / GDAL 3.12.2 / pyproj) passed on 2026-12-19. Key checks:

| Area | Check | Result |
|---|---|---|
| Categorical | Four periods 2021, 2022, 2024, 2025 with known transitions, persistent and transient NoData; transition matrices match independent truth for all adjacent pairs and 2021→2025; transition GeoTIFF read back by rasterio matches; area balance and reconciliation true; area difference 0.0 m² in projected case | Passed |
| Continuous | Four modes on 2021→2025 match independent NumPy truth with 0.0 max absolute difference; NoData/NaN and zero denominator excluded; threshold pixel count matches; difference GeoTIFF read back with rasterio matches metadata and values | Passed |
| Statistics/trend | Per-observation stats and per-pixel temporal stats match independent NumPy reference; median budget behavior checked; OLS slope/R²/p-value match independent calculation on actual dates; gaps handled | Passed |
| Geodesic area | 24×24 grid near 60 N; row and matrix areas match independent pyproj recalculation (0.0 m² difference); not degrees squared; reconciliation true | Passed |
| Refusals/gaps | CRS/resolution/origin/shape mismatch, float categorical, NoData/class clash, missing/duplicate/non-integer class schema, band range, missing observation time, resampling refusal, unknown operation and invalid inputs return expected stable codes; date queries return no 2023 match and 2024 matches; gaps report 2023 missing | Passed |

Limitations: reference tools validate numerical agreement on synthetic fixtures,
not real-world accuracy. rasterio/GDAL/pyproj are not production dependencies.
No vertical/compound CRS transformation is implemented; such inputs are refused
by the existing CRS/vertical policy rather than approximated.

## 9. Benchmark summary

`backend/scripts/mission024_benchmark.py` passed on 2026-12-19 (single-host
Windows measurements; tracemalloc Python allocation peak, not process RSS).
Windowed runs use 64-row strips on the same inputs as whole-array references.
The whole-array reference measures additional output temporaries and is not a
memory ceiling for reading an entire raster into memory.

| Operation | Extent | Whole-array time / peak | Windowed time / peak | Numerical match |
|---|---|---|---|---|
| Continuous difference | 512², 1024², 2048², 4096² | 5.6 / 17.0 / 70.0 / 280.5 ms; 9.2 / 37.0 / 148.0 / 592.0 MB | 3.6 / 25.4 / 123.8 / 447.0 ms; 1.4 / 2.9 / 5.8 / 11.5 MB | sums, valid and excluded counts match |
| Categorical transition | 512², 1024², 2048², 4096² | 24.5 / 128.8 / 404.2 / 1662.9 ms; 11.7 / 47.0 / 187.9 / 751.8 MB | 21.0 / 131.9 / 410.0 / 1680.8 ms; 1.5 / 2.9 / 5.9 / 11.8 MB | matrix matches whole-array; pixel and area conservation true |
| Temporal statistics | 512², 1024², 2048² | 2.9 / 18.4 / 104.7 ms; 2.5 / 9.0 / 10.0 MB | n/a (statistics always windowed) | median available at 512² (262k pixels); unavailable at 1024²/2048² beyond 1M sample budget; error/shape checks pass |

Memory-budget checks: 64 MB budget at width 2048 accepts 512-row strips; 1 MB
budget accepts 16-row strips; an impossible 10,000,000-pixel-wide row under a
1 MB budget is refused with `TEMPORAL_RESULT_LIMIT`. These are documented
ceilings and bottlenecks, not throughput guarantees. Times are single-host wall
clock values; CI runners may differ. The benchmark measures windowed processing
of arrays already loaded in the script for comparison, not production I/O.

## 10. Interpretation limits

- Synthetic transitions and trends are constructed; agreement with truth shows
  implementation correctness, not scientific accuracy on real imagery.
- A single OSM snapshot has no fixed observation date; no temporal change is
  computed for Khulna. OSM edit timestamps are edit metadata only.
- Grid identity is mandatory; real multi-source time series will need an explicit
  alignment/reprojection workflow and a V-02 decision before analysis.
- Result JSON and rasters remain draft until a curator evaluates licence
  obligations (including ODbL share-alike where relevant) and publishes them.
- Statistical significance with 3–4 synthetic observations is illustrative only
  and does not validate a real trend.
