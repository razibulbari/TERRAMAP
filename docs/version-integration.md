# Dataset-version integration and raster publication readiness (Mission 014)

This document describes the path from a processing output to a validated
dataset version. It does not describe a published map layer: that is a separate
curator action with its own permissions.

## The lifecycle

```
source asset (bronze, immutable)
  -> processing job (succeeded)
  -> derived product (draft, checksum, lineage)
  -> adoption (explicit, audited)
  -> derived asset in a draft dataset version
  -> version validation (metadata + every artifact)
  -> publication readiness
  -> publication (separate action, separately authorised)
```

A derived product is not an asset until adoption. Adoption does not publish it,
does not create a layer, and does not grant a permission.

## API

All routes are authenticated. The service requires `version:write` (curator or
admin) and every mutation needs the CSRF header.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/curation/datasets/{slug}/versions` | Create a draft version |
| POST | `/api/v1/versions/{version_id}/assets/adopt` | Adopt one validated product |
| GET | `/api/v1/versions/{version_id}` | Overview, assets, provenance, readiness, history |
| POST | `/api/v1/versions/{version_id}/validate` | Run the version validation gate |
| GET | `/api/v1/versions/{version_id}/validation` | Latest run and its findings |
| POST | `/api/v1/versions/{version_id}/publish` | Existing publication gate by id |

The existing slug/label curation routes remain. These routes adapt the mission's
suggested surface to the repository conventions (`/curation/...` for
administration, a resource route for a version by id) and do not duplicate the
validation or publication logic: both call the existing curation functions.

`GET /api/v1/curation/datasets` now includes each version's `id`, so a client
can navigate without guessing labels.

### Create a version

```json
POST /api/v1/curation/datasets/synthetic-example/versions
{ "label": "v2", "crs": "EPSG:32646", "vertical_datum": "EGM96",
  "access_route": "open", "supersedes": "v1" }
```

Rules: unique label within the dataset, a valid access route, an explicit CRS
or none, and no permission row. The new version is `draft`; deny stays default.

### Adopt a product

```json
POST /api/v1/versions/{version_id}/assets/adopt
{ "product_id": "…", "note": "synthetic range mask, checked" }
```

Refusals use stable codes:

| Situation | Status | Code |
|---|---|---|
| Product missing | 404 | `NOT_FOUND` |
| Job not succeeded, product not draft, read-back not passed | 409 | `ADOPTION_BLOCKED` |
| Artifact missing, checksum/size/CRS/NoData/pixel failure | 409 | `ADOPTION_BLOCKED` (with findings) |
| Version CRS missing or different | 409 | `ADOPTION_BLOCKED` |
| Product already adopted elsewhere | 409 | `ADOPTION_CONFLICT` |
| Checksum or storage key already an asset | 409 | `ADOPTION_CONFLICT` |
| Destination not draft | 409 | `VERSION_INELIGIBLE` |
| Destination published | 409 | `VERSION_IMMUTABLE` |
| No `version:write` | 403 | `DATA_ACCESS_DENIED` |
| No CSRF header | 403 | — |

Adoption of the same product into the same version is idempotent: the response
has `already_adopted: true` and the same asset.

## Validation rules

Version rules keep the existing codes (`LICENCE_UNREVIEWED`, `CRS_MISSING`,
`CRS_UNKNOWN_SRID`, `VERT_DATUM_MISSING`, `EXTENT_EMPTY`) and add:

- `PIPELINE_ASSET_MEMBERSHIP` (info: a version with no asset is validated on
  metadata alone);
- `PIPELINE_ASSET_PRESENT`, `PIPELINE_ASSET_CHECKSUM_MATCH` for every asset.

Derived assets are checked with the `DERIVED_` namespace:

| Rule | Severity | Checks |
|---|---|---|
| `DERIVED_PRODUCT_PRESENT`, `DERIVED_PRODUCT_STATUS`, `DERIVED_PRODUCT_VALIDATED` | blocking | the product exists, is a draft, and its run passed read-back |
| `DERIVED_JOB_SUCCEEDED`, `DERIVED_JOB_INPUT_MATCH` | blocking | job succeeds and its input is the recorded source |
| `DERIVED_LINEAGE_PRESENT`, `DERIVED_SOURCE_PRESENT` | blocking | the `derived_from` edge and the source asset exist |
| `DERIVED_ADOPTION_MISSING` | blocking | a derived asset has an adoption record |
| `DERIVED_ARTIFACT_PRESENT`, `DERIVED_CHECKSUM_MATCH`, `DERIVED_SIZE_MATCH` | blocking | storage object, SHA-256 and size agree |
| `DERIVED_CONTAINER_READABLE` | blocking | the TIFF parses |
| `DERIVED_DIMENSIONS`, `DERIVED_BANDS`, `DERIVED_DTYPE` | blocking | metadata matches the artifact |
| `DERIVED_CRS_DECLARED`, `DERIVED_CRS_CONSISTENT` | blocking | the artifact declares a CRS and it matches; a missing CRS is never inferred |
| `DERIVED_NODATA` | blocking | NoData value agrees |
| `DERIVED_PIXELS_READABLE` | blocking | a 64 × 64 window decodes |
| `DERIVED_COMPRESSION` | warning | compression matches the record (the writer writes `NONE`) |
| `DERIVED_OVERVIEWS` | warning | none are written, so this is not a COG claim |
| `DERIVED_EXTENT` | warning | origin and pixel size are recorded |
| `DERIVED_LAYOUT` | info | strip/tile layout evidence |
| `DERIVED_STORAGE_NAMESPACE`, `DERIVED_PROVENANCE_COMPLETE` | blocking | `derived/` key and complete provenance fields |

Verdicts: `valid`, `valid_with_warnings`, `invalid`, `unsupported`,
`unable_to_verify`. Unsupported and unverifiable are blocking: they stop
publication with an explicit reason.

## Publication readiness

`GET /api/v1/versions/{id}` returns `readiness` checks and a `publish_ready`
flag. Mandatory checks are: approved licence, `validated` status, zero blocking
findings in the latest run, at least one asset, and every derived asset linked to
an adoption. Permission checks are shown separately for internal view, internal
analysis, public view, public download and redistribution.

`publish_ready` is advisory. The publish endpoint re-evaluates the real gates.
A successfully adopted asset is still not a map layer.

## Immutability

A published version cannot be changed through the service or SQL:

- `UPDATE`/`DELETE` on its `dataset_version` row is refused by
  `trg_published_version_guard`;
- asset insert/update/delete is refused by `trg_asset_version_guard`;
- `adopt_product`, `validate_version` and `decide_version_permission` refuse it
  first with `409 VERSION_IMMUTABLE`.

The only override is the session setting `terramap.version_correction = on` for
an operator correction. No API exposes it. Use a new version with
`supersedes_id` instead.

## Provenance

`derived_adoption` records actor, note, destination and validation run.
The asset detail joins product, job and source asset, and returns: dataset and
version, source asset and checksum, product id, job id and status, operation and
operation version, parameters, backend, software versions, output checksum, CRS,
NoData, creation and adoption timestamps. These records stay after the source
version is superseded, because the adoption points at records, not filenames.

## Frontend

The **Versions** section (curator only) lists datasets and versions, creates a
draft, adopts a product by id, validates, and shows readiness, findings, assets
with provenance, and version history. Every value comes from these API
responses; there is no fixture path.

## Limits

- Adoption is one product per request; there is no bulk adoption.
- Only a draft version is eligible. A validated version must be superseded or
  revalidated; the workflow never mutates it implicitly.
- Asset checksum uniqueness is global, so identical bytes cannot exist twice in
  the catalogue. A repeated identical processing product is refused, not merged.
- Validation reads the whole derived artifact to parse the container. Outputs
  are small in this phase; a large-artifact header-only path is future work.
- No overviews are written, so derived rasters are not COGs.
- Rasterio/GDAL are evaluation tools, not dependencies. See
  `docs/quality/mission-014-writer-interop.json`.
