# ADR-002 — Tile cache on local disk, version-aware

- **Status:** Accepted (Phase 0)
- **Date:** 2026-12-12
- **Related:** ADR-001 (tile serving), ADR-003 (storage)

## Context

Tiles are expensive to render and cheap to store. A cache is needed from day one. Production caching (object storage, CDN) is approved in principle but the production host is deferred, so the cache must not depend on one host.

A cache bug in this system is a **data-leak bug**: a draft tile served from a published entry would expose restricted data.

## Decision

Use a **local disk cache** initially, behind the same Storage Backend interface as everything else (ADR-003, namespace `cache/`).

### Defaults (configurable, not compiled in)

| Setting | Default |
|---|---|
| Maximum size | 20 GB |
| Eviction | Least recently used |
| Maximum age | 30 days |
| Location | Set by deployment setting only |

### Cache key

`scope | layer_slug | dataset_version_id | style_id | z | x | y | fmt`

The version id is always present. A new version is therefore born cold and can never return an old tile.

### Cache policy per layer

- **Published:** `public, max-age=31536000, immutable`.
- **Draft / internal:** `private, no-store`. Nothing is written to the shared cache for an internal-only layer.

Cache policy is a stored field on `layer` (`public_immutable` | `private_no_store`), reviewed at publication.

### Invalidation

1. **Publish** purges the namespace `layer_slug | old_version_ids`.
2. **Deprecate** purges the whole layer namespace.
3. **Style change** creates a new `style_id`, so old entries become unreachable.
4. A nightly **garbage collector** removes entries older than the maximum age and enforces the size limit.

### Safety rules

- Eviction may delete **only** entries under `cache/`. It must never touch `bronze/`, `silver/`, `derived/`, `tiles/` or `stac/`.
- The cache never holds the authoritative copy of anything.
- A cache miss is always recoverable by re-rendering. A cache hit is never a source of truth.

## Consequences

- Cache configuration is environment-driven; no path is hardcoded.
- Production can replace the disk namespace with object storage and a CDN without changing the Tile Provider.
- The cache must support byte-range and conditional requests so it can sit behind a CDN later.
- Tests must prove: a draft tile never returns a published entry, and a new version never returns an old tile.

## Rejected options

- **No cache.** Unacceptable latency for a map.
- **Cache in PostgreSQL.** Bloats the database and mixes concerns.
- **Cache without a version in the key.** Causes silent stale tiles and possible data leaks.
