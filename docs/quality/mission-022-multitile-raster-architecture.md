# Mission 022 — Multi-tile raster architecture

- **Date:** 2026-12-18
- **Status:** Raster manifest extensions, consistency checks and synthetic
  multi-tile fixtures implemented and tested. No real multi-tile dataset was
  ingested or approved.

## 1. Existing raster architecture (evaluated before changes)

| Concern | Implementation before Mission 022 | Finding |
|---|---|---|
| File inspection | `app/modules/ingestion/raster.py` (`inspect_geotiff`, `validate_raster`) | Classic TIFF only. GeoKeys, ModelPixelScale/ModelTiepoint, GDAL_NODATA, strips/tiles, overviews. BigTIFF and ModelTransformation are refused or unsupported. |
| Pixel access | `app/modules/ingestion/pixels.py` (`open_raster`, `RasterPixels.read_window`) | Own NumPy decoder. Bound checks, sparse-block policy, byte-range HTTP source, byte accounting. No GDAL dependency. |
| Statistics | `app/modules/ingestion/raster_ops.py` (`band_statistics`, `mask_statistics`) | Two-pass float64 statistics, NoData/NaN exclusion. |
| Ingestion | `app/modules/ingestion/pipeline.py`, `registration.py` | Synthetic-only guard (`INGEST_SYNTHETIC_ONLY`), immutable bronze object, SHA-256 verification, draft registration, raster profile row in `raster_profile`. |
| Processing | `app/modules/processing/operations.py`, `runner.py`, `service.py`, `worker.py` | Four raster operations (`summary_statistics`, `masked_statistics`, `range_mask`, `window_extract`); bounded windows; temp output; derived product; lineage; retry/cancel. |
| Writer | `app/modules/processing/writer.py` (`GeoTiffSpec`, `StreamingGeoTiffWriter`) | Striped classic GeoTIFF; projected GeoKeys already existed; geographic GeoKeys were added in Mission 022. |
| Delivery | `app/modules/mapping/service.py` | Vector tiles work. Raster map layers reach `_resolve_source` and return `RASTER_SERVING_NOT_IMPLEMENTED`; no raster tiles or raster frontend layer exist. |
| CRS service | `app/modules/crs/service.py` | Explicit PROJ plan, missing grids and ballpark fallbacks refused; vertical/horizontal separation already enforced for other paths. |

Known limits carried forward: GDAL/Rasterio are absent from the production
environment and stay evaluation tools only; the Rust accelerator is not in the
Docker runtime and NumPy remains the default; vertical datum conversion remains
blocked (V-02); ModelTransformation georeferencing and BigTIFF remain
unsupported.

## 2. Raster asset manifest extension

The Mission 021 manifest lives in `dataset_version.asset_manifest` (JSONB, no
new migration). Each expected-asset entry now accepts optional raster fields:

| Field | Meaning | Rule |
|---|---|---|
| `width`, `height` | raster dimensions in pixels | positive integer |
| `bands` | band count | positive integer |
| `dtype` | sample type | one of `uint8`, `int8`, `uint16`, `int16`, `uint32`, `int32`, `float32`, `float64` |
| `nodata` | declared NoData value | finite number (or null) |
| `pixel_size` | `[x, y]` signed pixel sizes | two non-zero numbers; `x > 0` |
| `origin` | `[x, y]` top-left corner | two finite numbers |
| `pixel_interpretation` | e.g. `land_cover_class`, `elevation` | non-empty string; free text so no vocabulary is invented |

Generic fields (dataset/version identity, asset key, role, tile id, bbox, CRS,
checksums, size, acquisition date, product version, qualification status,
provenance reference) stay in the existing Mission 021 model and are not
duplicated. `ExpectedAssetIn` in `version_schemas.py` now accepts these fields;
full normalisation and cross-field validation run in
`catalog.completeness.validate_asset_manifest`.

## 3. Completeness and consistency checks

`evaluate_completeness()` now reports, in addition to Mission 021 missing,
duplicate, checksum, size, CRS and coverage results:

- `profile_mismatches` — stored `RasterProfile` or `Asset.band_count` differs
  from the manifest (width, height, dtype, nodata, transform, band count);
- `bands_conflicts`, `dtype_conflicts`, `nodata_conflicts`,
  `pixel_interpretation_conflicts` — matched assets disagree with each other
  or with the manifest;
- `grid_misalignments` — origin offsets are not an integer number of pixels
  from the reference origin, or pixel size differs beyond tolerance;
- `coverage_gaps` — the union of matched spatial extents does not cover the
  declared `coverage_bbox_4326` (area and bounds via Shapely difference);
- `coverage_gaps`, conflicts and misalignments contribute to the conflict
  state, but do not replace `state` values from Mission 021
  (`not_defined`, `incomplete`, `conflict`, `complete`).

`catalog/curation.py` adds blocking rule `VERSION_RASTER_CONSISTENT` when a
version with raster metadata has profile, band, dtype, NoData, grid or pixel
interpretation conflicts. It fits the existing `VERSION_` namespace; no new
migration was needed (head remains `0019`).

### Lifecycle separation kept explicit

| Question | Field / mechanism |
|---|---|
| Asset available? | matched `Asset` row for the manifest entry |
| Asset technically valid? | `Asset.qualification_status` and stored profile checks |
| Asset spatially compatible? | `profile_mismatches`, conflict lists and `grid_misalignments` |
| Dataset coverage complete? | `state == complete` and `coverage_gaps` empty |
| Dataset version qualified? | existing Mission 021 qualification checks, including `VERSION_RASTER_CONSISTENT` |
| Dataset version approved? | separate curator approval / permission rows; never implied by completeness |

A collection of individually valid rasters with different grids, NoData or
sample types is reported as `conflict`, not as a valid mosaic.

## 4. Synthetic multi-tile fixtures

All fixtures are deterministic and synthetic; no WorldCover, Copernicus DEM or
other real data is used.

| Fixture | Location | Cases covered |
|---|---|---|
| Manifest raster-field unit cases | `backend/tests/unit/test_asset_manifest.py` | field normalisation and invalid width/height/bands/dtype/nodata/pixel_size/origin/pixel_interpretation refusals |
| Aligned and conflicting multi-tile version | `test_multi_asset_version.py::test_raster_tile_manifest_checks_grid_metadata_and_profile` | two adjacent tiles complete and aligned; second version with misaligned origin, different NoData, dtype and band count yields `conflict` and all conflict lists |
| Mosaic planner fixtures | `tests/unit/test_mosaic.py` | adjacent tiles, overlapping tiles, gaps, different NoData conventions, grid/CRS/resolution/band/dtype refusals, policies |
| Processing job fixture | `test_processing_pipeline.py` (`_add_overlapping_tile`) | overlapping synthetic tile in the same version, mosaic job output, multi-parent lineage |
| Independent fixture set | `backend/scripts/mission022_validation.py` | left/right categorical tiles, a continuous float plane with NoData, a gap tile; SHA-256 recorded in `mission-022-validation.json` |

Deterministic generation uses fixed seeds and the application's own writer
(`GeoTiffSpec`/`StreamingGeoTiffWriter`) so fixtures can be recreated. Fixture
provenance is preserved by the test constructs and by recorded SHA-256 values;
these are synthetic test objects, not catalogue assets.

## 5. Limits and deferred work

- No persistent "tile index" table was added. Tile lookup uses the manifest
  and per-asset `spatial_extent` / stored transform; a dataset with hundreds
  of thousands of tiles would need a spatial index beyond this mission.
- Raster manifest fields are optional; a manifest without them keeps Mission
  021 behaviour.
- No real multi-tile version, real bronze asset, real licence approval or
  permission was created. `INGEST_SYNTHETIC_ONLY` remains active.
- Misaligned grids and different CRS are detected and refused; they are not
  automatically reprojected into a common dataset by the manifest checks.

Evidence: `backend/tests/unit/test_asset_manifest.py`,
`backend/tests/integration/test_multi_asset_version.py`,
`docs/quality/mission-022-validation.json`.
