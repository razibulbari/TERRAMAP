# Mission 021 — Permission enforcement verification

- **Date:** 2026-12-17
- **Status:** Enforcement gaps fixed and tested; no real permissions granted

## 1. Findings and fixes

### 1.1 Version visibility

Before Mission 021 the catalogue checked that a dataset had at least one
published visible version, then returned published versions and assets without
applying the action gate to each version. A version override could hide one
version while the dataset-level response still exposed it.

Now `get_dataset`, `list_versions`, `get_version` and `list_assets` apply the
effective action permission to every version (licence default plus version
override, override may only narrow). Hidden versions return 404. Dataset
visibility and latest-version selection use the same per-version gate.

### 1.2 Map layer asset ownership

A map layer linked to an asset must use that asset's own version and dataset.
The version must be published and permitted for the caller's read action. A
cross-dataset asset, missing version, unpublished version or forbidden version
gives 404, not a rendered layer or data leak. Layers without an asset retain
the latest visible published version path.

### 1.3 Public tile cache revalidation

Public tiles previously used `public, max-age=3600, immutable`. A revoked
permission could remain in a shared cache. Public tiles now return
`public, max-age=0, must-revalidate` and keep a versioned ETag for conditional
requests. Every request rechecks origin permissions. Authenticated tiles stay
`private, no-store`.

### 1.4 Permission coherence

Version overrides are checked for coherence against effective permissions, not
licence defaults alone. For example a `public_download` override with no
effective `public_view` is refused with `PERMISSION_INCOHERENT`. Asset
permissions remain inherited only from dataset/version; there are no
contradictory asset-level grants.

## 2. Preserved rules

- Default deny.
- 404 for missing and forbidden resources (no existence leak).
- Version overrides cannot widen the licence.
- No real permission, approval or publication was created.
- Existing synthetic fixtures and real licence-wide restriction evidence are
  unchanged.

## 3. Tests run

- New integration test: version override hides only its own version; dataset
  stays visible when another version permits the action; hidden version and
  asset lists return 404.
- Existing tile cache test updated and passing: public response uses
  `must-revalidate` and no `immutable`; ETag revalidation returns 304;
  authenticated response stays `private, no-store`.
- Full integration suite: 217 passed against disposable PostgreSQL 16.10 /
  PostGIS with migration head `0019`.
- Full frontend tests: 29 passed; typecheck and build passed.

## 4. Limit

Public cache revalidation depends on caches obeying HTTP `must-revalidate`;
the origin enforces permissions on every revalidation. A cache that ignores
HTTP directives is outside application control.
