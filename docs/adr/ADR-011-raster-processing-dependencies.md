# ADR-011 — Raster processing dependencies: GDAL and Rasterio

- **Status:** Accepted (Mission 010), amended by ADR-012 (Mission 011)
- **Date:** 2026-12-12
- **Amends:** ADR-010 (raster inspection without GDAL)
- **Evidence:** `docs/interoperability.md`,
  `docs/quality/mission-010-gdal-crosscheck.json`,
  `docs/quality/mission-010-dependencies.json`

## Context

Mission 009 inspected GeoTIFF headers with a small pure-Python reader and
deferred GDAL. Mission 010 tested that reader against files written by GDAL and
by tifffile, and measured what GDAL would cost. Two questions had to be settled:

1. Does the pure reader disagree with GDAL on anything that matters?
2. Should rasterio and GDAL become production dependencies now?

## Findings

Measured in a separate virtual environment (rasterio 1.5.2, GDAL 3.12.2,
Python 3.14.5, Windows 11):

| Item | Result |
|---|---|
| Metadata agreement with GDAL over 10 files | width, height, band count, dtype, compression, overview count and CRS agree on all 10 after two reader fixes |
| Reader fixes forced by external files | SubIFD overviews (tag 330, TIFF type 13) and mask IFDs counted as overviews; empty `GDAL_NODATA`; RATIONAL tag parsing |
| Installed size | rasterio plus dependencies 94.8 MiB; pyarrow 89.45 MiB; pyproj 24.47 MiB; shapely 6.16 MiB |
| Cold import time | rasterio 988 ms, rio-cogeo 1 716 ms, pyarrow 441 ms, shapely 444 ms, pyproj 436 ms |
| Peak traced memory on import | rasterio 15.2 MiB, pyarrow 10.3 MiB, shapely 9.4 MiB |
| GDAL metadata open, 4 096 × 4 096 file | 1.6 ms and 0.1 MiB traced; our reader reads the whole 16.8 MiB file, 0.5 ms and 16.8 MiB |
| Formal COG validation | rio-cogeo agrees with our layout test on the two true COGs and on the pyramid, and disagrees on two cases (below) |

Licensing is not a blocker: rasterio is BSD-3, GDAL is MIT/X, pyarrow is
Apache-2.0. The cost is weight, a second PROJ and GEOS copy, and a second
metadata authority.

## Decision

1. **Do not add rasterio or GDAL to the production dependencies now.** The
   application does not decode pixels, build overviews, reproject rasters or
   serve tiles. Metadata agreement with GDAL is proven for the formats in scope,
   so there is no correctness reason to carry 95 MiB and a second PROJ.
2. **Keep the pure reader as the metadata authority, with its limits stated.** It
   refuses BigTIFF and reads whole files. Both are recorded as limitations.
3. **Adopt rasterio, in one change, when any of these becomes true:**
   - pixel decoding or windowed reading is needed (a raster layer must serve data);
   - COG creation or formal COG certification is needed;
   - BigTIFF must be accepted;
   - a raster source ships a compression the inspector cannot describe.
   That change pins `rasterio` in `requirements.txt`, replaces
   `inspect_geotiff` behind the existing `RasterInspection` shape, and records
   the new PROJ and GEOS versions in the environment report.
4. **Formal COG validation stays outside the application.** rio-cogeo runs in a
   throwaway environment for measurements, not in production. A file is never
   labelled a COG by TERRAMAP; the API reports structural indicators only.
5. **GeoParquet is not added.** See `docs/interoperability.md` §5.

## Amendment (Mission 011)

ADR-012 revisits decision 1 with decoding in scope and keeps rasterio out, for
now, because the accepted formats decode correctly in this project. One trigger
is refined: "pixel decoding is needed" no longer applies on its own, because it
now exists. BigTIFF, JPEG-family compression and mask application remain the
reasons to adopt rasterio.

## Consequences

- Two known disagreements with rio-cogeo remain, and both are on our side of the
  line between "indicators" and "certification":
  our check requires overviews, so a tiny COG without overviews passes rio-cogeo
  and fails our indicator list; and our check does not model block size, so a
  2 048-pixel single-tile file passes our list and fails rio-cogeo.
  Neither affects ingestion, because a COG verdict is not used as a gate.
- A large raster still costs a full read to inspect. A 2 GB file needs 2 GB of
  memory today. That is acceptable while no raster is ingested and is the first
  item the rasterio decision would fix.
- The interop tests use tifffile and imagecodecs as development-only packages.
  They are absent from `requirements.txt`.
