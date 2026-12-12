# ADR-003 — Storage backend: filesystem adapter with object-storage abstraction

- **Status:** Accepted (Phase 0)
- **Date:** 2026-12-12
- **Related:** ADR-001 (tile serving), ADR-002 (cache). The mandatory backup rule is folded into this ADR.

## Context

The MVP runs on one machine. Production must be able to move to S3-compatible object storage without rewriting services.

Mission 001 also requires that original datasets are **preserved immutably**. That is a storage property, not a database property.

## Decision

Define **one Storage Backend interface**. Ship a **filesystem adapter** as the default. Support **S3** architecturally and **MinIO** optionally for tests.

### Interface

```
put(key, stream)          -> checksum
get(key)                  -> stream
head(key)                 -> exists, size, checksum
range(key, start, end)    -> bytes
delete(key)               -> void
capabilities()            -> { range: bool, signed_url: bool }
```

No method accepts a filesystem path. Keys are opaque strings.

### Namespaces

`bronze/` `silver/` `derived/` `tiles/` `stac/` `logs/` `cache/`

- `bronze/` is **write-once**. The adapter refuses a second `put` to an existing bronze key.
- `cache/` is the only namespace that eviction may touch.

### Capability rule

Byte-range support is a **required capability**. The filesystem adapter must implement it. At startup, a self-test reads a known range and compares it to a full read. Failure is a startup failure, not a runtime surprise.

Services must not test `capabilities()` to choose behaviour. If a capability is missing, the adapter is defective.

### Immutability

- Bronze objects are write-once at the adapter level.
- Application roles get no delete permission on bronze.
- Database records point to bronze by key and checksum. A checksum mismatch is a blocking data-quality fault.

## Backup (mandatory, consistent recovery set)

A database backup alone is **not** a TERRAMAP backup. Provenance rows can point to files that no longer exist.

A valid backup set contains:

1. A database dump taken with a recorded timestamp.
2. The storage tree (or object listing) for `bronze/`, `silver/`, `derived/`, `tiles/`, `stac/`. `cache/` is excluded — it is rebuildable.
3. A **manifest** listing backup time, dataset ids, version ids, file keys and SHA-256 checksums.
4. A record of the application and schema version.

Order of operations: quiesce writes → snapshot storage → dump database → write manifest → resume.

Restoration must be tested **periodically** (at least monthly) and the test result recorded. Retention policy is documented in `docs/phase-0-migration-plan.md` and reviewed each release.

## Consequences

- Services depend on the interface only. A path string in a service is a review failure.
- Local disk is a deployment detail.
- S3 gives signed URLs; filesystem does not, so the download endpoint streams through the API (see API contracts).
- Cross-store backup is an operational requirement, not an optional task.

## Rejected options

- **Database-only storage.** No, for rasters and originals.
- **S3 only.** Blocks local development and single-server deployment.
- **Direct filesystem calls in services.** Makes the production move a rewrite.
