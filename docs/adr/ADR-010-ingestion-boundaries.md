# ADR-010 — Ingestion pipeline boundaries

- **Status:** Accepted (Mission 009)
- **Date:** 2026-12-12
- **Supersedes:** nothing. Extends ADR-003 (storage), ADR-007 (CRS) and ADR-008
  (permissions).

## Context

TERRAMAP needs to turn a file into a catalogue record without weakening four
existing rules: originals are immutable, a transformation with a missing grid is
refused, publishing needs a resolved permission, and no metadata is fabricated.
Mission 009 authorises the machinery but not real data.

Three format questions needed a decision now: GeoParquet, Cloud Optimized
GeoTIFF validation, and whether to depend on GDAL through rasterio.

## Decisions

1. **Bronze first, always.** Every file is written once under
   `bronze/<slug>/<sha256>/<filename>` before it is parsed. Content addressing
   makes retry idempotent; the storage adapter and a database trigger both refuse
   to modify or delete the object.
2. **Local acquisition only.** No downloader exists in this release. A remote
   origin is a descriptor error, not a slow path, so there is no URL fetch, no
   redirect handling and no SSRF surface.
3. **Validate, then register, and register as draft.** Registration never writes
   a permission row and never publishes. A blocking check stops the run before
   any row is written.
4. **One CRS authority.** `app.modules.crs` is the only place that identifies a
   CRS or plans a transformation. Unknown means refused. A plan names its grids
   and its accuracy, and a missing grid is a refusal, not a ballpark.
5. **Raster is inspected without GDAL.** The TIFF container is parsed in Python.
   Rasterio and GDAL are evaluated and not adopted: they bring a second PROJ and
   GEOS, and this release needs metadata, not pixels. The reader interface is the
   seam to replace when real imagery arrives.
6. **A COG is reported structurally, never certified.** The inspector reports
   tiled blocks, compression and overview levels and says exactly that. Formal
   validation needs a writer-specific validator that is not installed.
7. **GeoParquet is deferred.** A `.parquet` file is refused with an explicit
   message. Adding the reader later touches one function and one table row.
8. **The rule vocabulary is closed in the database.** `validation_report`
   accepts only known rule codes; a new rule needs a migration and matching
   application constant.

## Consequences

- A crash mid-write leaves no bronze object, so a retry is always safe.
- Two copies of PROJ are avoided, at the cost of no third-party GeoTIFF
  interoperability proof yet.
- A large raster is read whole, because there is no windowed access.
- Publishing, tiling, STAC generation and raster serving remain unimplemented,
  as before.
- Adding a real dataset still needs the licence decision and the R1 ruling from
  `docs/source-qualification.md`; nothing in this ADR changes that.

## Amendment (Mission 010)

External validation refined two decisions. The rest stands unchanged; ADR-011
covers raster dependencies.

1. **Rule vocabulary (decision 8).** A migration per new rule was too expensive
   once interoperability work started adding rules. Migration 0014 keeps the known
   list and also accepts new codes in the pipeline namespace, so the database
   still rejects a malformed name, while `RULE_CODES` and a unit test enforce the
   exact vocabulary.
2. **COG indicators (decision 6).** A COG also needs its metadata before its
   pixel data, and only reduced-resolution IFDs count as overviews. The check now
   tests both. It still certifies nothing, and the remaining disagreements with
   rio-cogeo are recorded in `docs/interoperability.md`.
