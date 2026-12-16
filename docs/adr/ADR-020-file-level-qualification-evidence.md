# ADR-020 — File-level qualification evidence and independent stage flags

- **Status:** Accepted
- **Date:** 2026-12-15
- **Mission:** 020
- **Related:** ADR-007 (CRS), ADR-008 (licence permissions), ADR-010 (ingestion), ADR-019 (source qualification)

## Context

Mission 019 defined the source qualification status model and gate rules. In
Mission 020, real candidate files were obtained and inspected for the first
time. The inspection found four gaps in the executable qualification process:

1. **OGC:CRS84 was not mapped explicitly.** GeoJSON files declare
   `urn:ogc:def:crs:OGC:1.3:CRS84`; this is WGS 84 longitude,latitude and
   corresponds to EPSG:4326 axis semantics. Refusing it would reject valid
   GeoJSON; silently assuming WGS 84 for a missing CRS would violate ADR-007.
2. **Vertical GeoKeys were read with wrong key numbers.** The GeoTIFF vertical
   keys are 4096 (vertical CRS), 4097 (citation), 4098 (datum) and 4099
   (units). The reader used different constants, so a vertical reference could
   be missed or confused with another key. A separate `vertical_crs_srid` and
   an informational `RASTER_VERTICAL_REFERENCE` check were needed.
3. **Technical evidence was too weak.** Checksum, format, declared CRS and an
   inspection flag alone could pass without a positive verified CRS SRID, a
   valid geographic extent, dataset kind, or vector/raster structure facts.
   There was no explicit geographic qualification evidence or per-stage view.
4. **Inspection was not reproducible.** Manifest evidence was hand-written and
   not derived from actual file bytes.

## Decision

- Add `backend/app/modules/qualification/inspection.py` with reusable
  GeoJSON and GeoTIFF inspection functions. It returns SHA-256, size, format,
  declared and actual CRS evidence, extent, vector counts/validity/duplicates
  and raster header/georeference facts. It never repairs or reprojects a file.
- Add `backend/scripts/mission020_file_audit.py` to inspect the original
  Mission 020 downloads and write `docs/quality/mission-020-file-inspection.json`.
  Add `backend/scripts/mission020_qualification.py` to overlay that evidence on
  the Mission 019 manifest and evaluate it into Mission 020 manifests.
- Strengthen `_technical_evidence` in the qualification service: require a
  positive verified CRS SRID, a valid EPSG:4326 extent, a dataset kind
  (`vector` or `raster`), vector counts/geometry types and zero invalid, empty,
  missing or duplicate features, or raster dimensions, band count, dtype,
  georeference and CRS agreement. Reject incomplete file identity evidence even
  when a record does not claim technical qualification.
- Add explicit `geographic` evidence (AOI, coverage completeness, suitability,
  evidence text). An approval status now requires it. Add per-source `stages`
  flags so metadata review, licence review, file acquisition, file inspection,
  technical qualification, geographic qualification, permission approval and
  ingestion approval remain independent.
- Map OGC:CRS84 aliases explicitly to EPSG:4326 with longitude/latitude axis
  order and keep `declared_as`. A missing CRS still gets no default.
- Fix GeoTIFF vertical GeoKey constants, expose `vertical_crs_srid`, and emit
  the informational `RASTER_VERTICAL_REFERENCE` check. Add the code to the
  ingestion rule vocabulary; the existing 0014 namespace constraint already
  accepts `RASTER_*` names, so no database migration is needed.
- Do not change the permission model, default deny, `INGEST_SYNTHETIC_ONLY`, the
  publication gates or the data schema.

## Consequences

- Technical qualification now needs reproducible file-level facts, not just a
  manifest claim. Licence approval remains a separate gate; every Mission 020
  permission is still `false`.
- CRS84 files are accepted with explicit evidence; unknown CRS remains refused.
- Vertical references in files are reported honestly. A missing vertical
  GeoKey stays unknown; handbook declarations are not silently assumed. V-02
  remains open.
- A per-source stage view makes clear the difference between "file inspected",
  "technically qualified", "geographically qualified" and "approved for use".
- No real dataset is ingested in Mission 020. Lifting `INGEST_SYNTHETIC_ONLY`
  remains a separate, deliberate future change tied to an approved manifest.
