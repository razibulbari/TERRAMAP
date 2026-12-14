# ADR-012 — Raster pixel access without GDAL

- **Status:** Accepted (Mission 011)
- **Date:** 2026-12-13
- **Amends:** ADR-011 (raster processing dependencies)
- **Evidence:** `docs/raster-processing.md`,
  `docs/quality/mission-011-pixels.json`, `docs/quality/mission-011-cog.json`

## Context

Mission 010 decided not to adopt rasterio, on the ground that the platform only
inspected metadata. Mission 011 required decoded pixels, windowed reads and basic
statistics, so that decision had to be revisited with real decoding in scope.

Three options were on the table:

1. **rasterio and GDAL.** Complete decoding, BigTIFF, all compressions, windowed
   reads, masks, overviews, statistics and COG creation in one library.
2. **tifffile plus imagecodecs.** A pure decoder with a plugin model for codecs.
   Installed weight 49 MiB, of which imagecodecs is 46.7 MiB.
3. **A decoder in this project.** The container is a small format; four codecs
   cover the accepted files; numpy does the arithmetic.

## Decision

**Option 3.** TERRAMAP decodes classic TIFF itself, with the standard library and
numpy, for the formats in §2 of `docs/raster-processing.md`.

Why the evidence supports it:

- **Correctness is not a reason to take GDAL.** Over 16 decodable fixtures and
  four windows each, values and window statistics agree exactly with GDAL
  3.12.2. The two decoders that disagreed in this mission were both ours, and
  both were fixed: PlanarConfiguration 2 and sparse blocks.
- **The accepted format set is small.** Four compressions, eight sample types,
  strips, tiles, chunky and planar, one and two byte orders. That is roughly 900
  lines to decode, and it needs no plugin system.
- **Memory follows the window.** A 256 × 256 window of a 16.8 MB raster costs
  836 KiB and reads 6.25 % of the file; GDAL costs less, but 836 KiB is already
  acceptable. Footprint, not correctness, was the argument for GDAL, and the
  measurement no longer shows a problem at the sizes the platform will ingest.
- **Dependencies stay small.** rasterio adds 94.8 MiB installed and 988 ms of
  cold import, plus a second PROJ and GEOS. numpy adds nothing new: shapely
  already installs it, so it is promoted from transitive to direct and pinned.

**numpy becomes a direct dependency** (`numpy==2.5.5`). This adds no bytes to an
install, and it removes a class of hand-written arithmetic from the code.

## Alternatives rejected, and when they come back

| Need | What breaks | Response |
|---|---|---|
| BigTIFF | a real 4 GB raster cannot be read | adopt rasterio, or extend the container parser for 64-bit offsets |
| JPEG, WebP, LERC, ZSTD compression | common delivery formats are refused | adopt rasterio, or add a codec library |
| Mask bands | statistics on a masked COG differ from GDAL's | apply masks in the renderer, not the decoder |
| COG creation or certification | TERRAMAP cannot write a COG | rasterio plus rio-cogeo in a separate writer service |
| Overlapping or rotated windows, resampling, reprojection | not supported, by policy and by design | a processing service, with its own ADR |

The first three are format gaps, not design changes: the decoder refuses them
with a named situation code, so no caller can receive a wrong value. ADR-011's
triggers stand, with one refinement: "pixel decoding is needed" is no longer a
trigger by itself, because decoding now exists for the accepted formats.

## Consequences

- A raster in an unsupported form fails loudly. It never produces a plausible
  but wrong window.
- LZW decoding is a Python loop and is the slowest path. It is fast enough for
  the fixture sizes and for windowed reads; a full 4 000 × 4 000 LZW image would
  take seconds, and that is recorded as a limitation rather than hidden.
- The metadata inspector still reads whole files. The pixel path does not. Two
  code paths over one format is a maintenance cost, and uniting them is the next
  obvious task.
- If Mission 012 needs BigTIFF or JPEG-in-TIFF, this ADR is superseded by one
  that adds rasterio, not amended.
