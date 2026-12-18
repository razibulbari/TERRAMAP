# Mission 022 — Raster mosaicking and virtual mosaics

- **Date:** 2026-12-18
- **Status:** Physical windowed mosaic implemented and validated against an
  independent rasterio-based reference. Virtual mosaic planning exists as a
  read-only abstraction; no external raster service was introduced.

## 1. Options considered

| Approach | Assessment | Decision |
|---|---|---|
| Physical mosaic file | Needed when a downstream product or COG delivery needs one raster. Copies pixels. | Implemented as processing operation `mosaic`. |
| Virtual mosaic representation | Avoids copying pixels; needs source lookup, intersection filtering, window selection and version consistency. | Implemented at module level (`MosaicPlan`, `SourceExtent`, `intersecting_sources`, `read_mosaic_window`). No new catalogue table or HTTP raster service. |
| Windowed multi-source reads | Core of both physical and virtual paths; reads only intersecting sources. | Implemented and used by the physical operation. |
| On-demand composition in map delivery | Requires raster tile renderer and authorization/cache integration. | Deferred with raster delivery (see `mission-022-raster-delivery.md`). |

## 2. Physical mosaicking

Module: `backend/app/modules/processing/mosaic.py`. Operation: `mosaic`
(`operations.py`, `service.py`, `runner.py`).

### Input rules

- Every source must be a readable eligible raster asset with the same CRS,
  positive x / negative y pixel orientation, same pixel size, same band count
  and same sample type (`MOSAIC_CRS_MISMATCH`, `MOSAIC_PIXEL_SIZE_MISMATCH`,
  `MOSAIC_ORIENTATION_UNSUPPORTED`, `MOSAIC_BANDS_MISMATCH`,
  `MOSAIC_DTYPE_MISMATCH`).
- Origins must fall on the same pixel grid within a small tolerance;
  otherwise `MOSAIC_GRID_MISALIGNED` is raised. No implicit resampling is
  performed. Reprojection or resampling must be an explicit earlier step.
- The job's asset must be present in `sources`; up to 512 sources are allowed.
  Each source passes the existing raw/format/licence/profile/dtype/CRS gates in
  `processing.service.create_job`.

### Deterministic output grid and overlap policy

- Output origin is the minimum top-left corner of all sources; output extent is
  the integer-pixel bounding box of all sources. `plan.extents` records each
  source's column/row offset.
- `overlap_policy`: `first`, `priority`, `last`, `min`, `max`, `mean`
  (default `first`). `priority` uses the `sources` order; `first`/`last` refer
  to source order and valid pixels only.
- `mean` requires `continuous=true` and floating-point data; integer and
  categorical datasets are refused with `MOSAIC_MEAN_REQUIRES_CONTINUOUS`.
  `first`/`last`/`priority` keep exact values; `min`/`max` keep exact values;
  `mean` is computed in float64 and cast to the output dtype.
- NoData: each source's declared NoData and NaN are excluded before applying
  the policy. When a source uses a different NoData value it is mapped to the
  output NoData; no sentinel is treated as data. If no source has a NoData
  value and no explicit `output_nodata` is given, the plan is refused with
  `MOSAIC_NODATA_REQUIRED`. A pixel with no valid source contribution is
  written as the explicit output NoData, never silently zero.
- Result metadata (`job.result`): `overlap_policy`, `continuous`, `sources`,
  `source_extents`, `overlap_pixels`, `covered_pixels`, `uncovered_pixels`,
  `coverage_complete`, `origin`, `pixel_size`, `output_nodata`, `validation`.
- Provenance: the runner writes one lineage row per source asset
  (`lineage_parents`), so a mosaic is traceable to every input tile.
- Output: one striped GeoTIFF written in temp storage, validated by reading the
  first strip back, then registered as a derived product through the existing
  pipeline. No source asset is modified.

### Windowed reads and memory

`read_mosaic_window(plan, column, row, width, height)` decodes only the
intersecting portion of each source and reports `contributing_sources` plus
per-window counts. It does not hold complete source rasters in memory unless
the caller requests a window equal to the whole source.

## 3. Virtual mosaic abstraction

- `plan_mosaic` validates and computes the logical mosaic grid without writing
  pixels or copying source data.
- `MosaicPlan.intersecting_sources(...)` filters sources by spatial
  intersection for each requested window.
- `read_mosaic_window` composes on demand from immutable source readers and
  reports contributing source ids.
- Missing sources are refused at plan time or raise a read error; there is no
  silent fallback to a zero fill.
- Caching is not added. Source-version consistency comes from resolving every
  source to its current asset/version at job creation; no long-lived virtual
  mosaic handle exists that could outlive a version change.
- No tile index table, HTTP endpoint or external raster service was added.
  For a very large tile count, a spatial index and manifest-driven lookup are
  future work.

## 4. Validation

### Unit and integration tests

- `tests/unit/test_mosaic.py` (10 tests): adjacent tiles, gaps, overlap
  policies, mean refusal for integers, min/max/mean values, different NoData
  mapping, CRS/pixel/band/dtype/alignment refusals, window-based subset reads.
- `tests/integration/test_processing_pipeline.py`: `mosaic` job over two
  synthetic overlapping tiles, output dimensions 60 x 30, overlap count
  `30 * 10 - 1` valid overlap pixels (one NoData pixel), left values preserved
  where valid, right values in the non-overlap strip, both parent assets in
  lineage; `sources` must include the job asset.

### Independent validation (`docs/quality/mission-022-validation.json`)

Reference: NumPy composition built from `rasterio` 1.5.2 / GDAL 3.12.2 reads
of the same synthetic files, checking transforms, CRS, NoData and pixels.

| Fixture | Plan output | Result |
|---|---|---|
| Two overlapping 64x40 and 40x40 uint8 tiles (12-column overlap, 30 m pixels, EPSG:32646) | 92 x 40, origin (500000, 2500000), pixel (30, -30) | 0 pixel mismatches out of 3680; overlap 478 pixels (480 overlap cells minus 2 NoData); covered 3679, uncovered 1 (the left NoData corner) |
| Left tile plus right tile with a 4-column gap | 88 x 40 | coverage incomplete; gap and NoData columns all output NoData 255, never 0; uncovered 162 = 160 gap cells + 2 left NoData pixels |

The reference reads were made with rasterio, not with TERRAMAP's reader. The
composed pixel grid, origin and pixel size matched exactly.

## 5. Limitations

- Mosaic requires already aligned grids and one CRS; it does not reproject or
  resample. Use `reproject` explicitly first.
- `sources` is limited to 512 assets per job.
- The physical mosaic writes a full output tile set sequentially through the
  existing runner; there is no streaming COG-overviews mosaic output yet.
- One source-window buffer per overlapping source is held during a window
  read; memory scales with window size and overlap depth.
- No persistent virtual mosaic catalogue or HTTP window endpoint exists.
