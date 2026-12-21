# TERRAMAP — Phase 0 architecture package

- **Status:** Complete, awaiting final review
- **Date:** 2026-12-12
- **Implementation authorization:** **not granted.** This package contains documents and contracts only.

## Contents

| Document | Purpose |
|---|---|
| `architecture-specification.md` | System shape, modules, dependency rules, pipeline, CRS policy, phases |
| `database-design.md` | Tables, columns, constraints, invariants, growth and migration rules |
| `api-contracts.md` | Endpoints, envelopes, error codes, headers, limits |
| `openapi.yaml` | Machine-readable skeleton contract |
| `phase-0-migration-plan.md` | 12 migrations, seeds, roles, exit criteria |
| `verification-tasks.md` | Open operational and legal checks, with gates |
| `mission-001-016-review.md` | Whole-programme review: mission ledger, cross-mission evaluation, open risk and audit paths |
| `mission-002-reconstruction.md` | Reconstructed historical record for Mission 002, with uncertainty marked (Mission 017) |
| `capability-matrix.md` | Capability matrix: implemented/verified, partial, experimental, deferred, unsupported, blocked |
| `gis-architecture.md` | Dataset, version, layer and source contracts; map layer API (Mission 007) |
| `source-qualification.md` | Candidate boundary sources, licence evidence and the ingestion specification (Mission 008; historical baseline reassessed in Mission 019) |
| `quality/mission-019-report.md` | Mission 019 dataset readiness, qualification evidence, Khulna boundary assessment, CRS/datum matrix, validation and limits |
| `quality/mission-020-report.md` | Mission 020 real candidate file verification, Khulna boundary qualification, dataset gates, CRS/vertical update, tests, Docker limits and verdict B |
| `quality/mission-021-report.md` | Mission 021 multi-asset manifest/completeness, WorldCover seed reconciliation, World Bank version review, approval evidence, guarded synthetic HTTP ingestion, permission enforcement and A–F verdicts |
| `quality/mission-021-multi-asset-architecture.md` | Multi-asset version model, completeness states, lifecycle separation and curator endpoints |
| `quality/mission-021-worldcover-adoption-plan.md` | Reconciled WorldCover seed facts and blocked real adoption plan |
| `quality/mission-021-worldbank-version-reconciliation.md` | World Bank dataset `0038272` version 2/3 discrepancy evidence and quarantine decision |
| `quality/mission-021-approval-workflow.md` | Licence/permission evidence references and explicit decision state |
| `quality/mission-021-ingestion-readiness.md` | Synthetic-only curator HTTP ingestion readiness and limits |
| `quality/mission-021-permission-enforcement.md` | Version visibility, layer ownership, cache revalidation and coherence fixes |
| `quality/mission-022-report.md` | Mission 022 raster infrastructure, independent validation, benchmarks, Docker, tests and A–I verdicts |
| `quality/mission-022-multitile-raster-architecture.md` | Raster manifest extension, completeness checks and synthetic multi-tile fixtures |
| `quality/mission-022-mosaicking-evaluation.md` | Windowed physical mosaic, overlap policies, virtual mosaic evaluation and validation |
| `quality/mission-022-reprojection-resampling.md` | Explicit horizontal reprojection, resampling methods, categorical/NoData rules and numerical validation |
| `quality/mission-022-cog-overview-evaluation.md` | COG writer, internal overviews, rio-cogeo validation and storage/delivery evaluation |
| `quality/mission-022-raster-delivery.md` | Raster tile/window delivery options, MapLibre readiness and deferral decision |
| `quality/mission-023-report.md` | Mission 023 secure raster delivery, rendering config, MapLibre integration, bilinear investigation, independent validation, benchmarks, Docker/browser checks and A–Q verdicts |
| `quality/mission-023-data-readiness.md` | Mission 023 synthetic delivery readiness, blocked real-data gates and deferred delivery options |
| `adr/ADR-023-raster-delivery.md` | On-demand XYZ PNG raster delivery, versioned rendering config, cache/auth model, CRS limits and revisit triggers |
| `quality/mission-024-report.md` | Mission 024 temporal GIS, reproducible change detection/statistics/trend, synthetic validation, benchmarks, Khulna pilot qualification/blocked ingestion, Docker/browser/regression results and A–T matrix |
| `quality/mission-024-change-methodology.md` | Temporal change-detection equations, grid/NoData/categorical/area/statistics/trend methods, validation and limits |
| `quality/mission-024-khulna-qualification.md` | Khulna OSM non-boundary water/park candidate qualification, source/candidate hashes, ODbL and governance gates |
| `quality/mission-024-khulna-ingestion-report.md` | Default-deny pilot admission readiness and blocked real-ingestion status; no approval or ingestion |
| `adr/ADR-024-temporal-gis.md` | Temporal metadata, reproducible analysis jobs, shared comparison UI and default-deny pilot admission decisions |
| `quality/mission-025-report.md` | Mission 025 controlled pilot workflow, Khulna qualification/ODbL/boundary/acquisition evidence, synthetic vector analysis/benchmark, tests, CI and A–T matrix |
| `quality/mission-026-report.md` | Mission 026 real-world acquisition, licence-gated downloads, SVG map export, attribution, catalogue availability, tests, Docker/browser and A–T matrix |
| `exports-and-attribution.md` | Download formats/permissions, map export contract and structured attribution sources |
| `adr/ADR-026-real-world-acquisition-licensed-exports.md` | No-migration attribution builder, licence-gated downloads and vector SVG map export; acquired candidates stay unapproved |
| `quality/mission-025-khulna-qualification.md` | Khulna OSM pilot technical qualification (21/21 checks), preserve/don't-modify statement, deficiencies K25-D1–D3 and gates |
| `quality/mission-025-odbl-licence-review.md` | ODbL 1.0 source review, action-by-action assessment and conservative default-deny recommendation; prepared evidence not posted |
| `quality/mission-025-odbl-evidence.json` | Prepared structured evidence payloads for the curator (never auto-approves) |
| `quality/mission-025-khulna-boundary-sources.md` | Khulna `9+1` vs `9+5` source comparison (hierarchy/packaging finding; boundary still blocked) |
| `quality/mission-025-khulna-acquisition.md` | Acquisition manifest summary, gates, expansion rules and exact human curator/operator runbook |
| `adr/ADR-025-controlled-pilot-workflow-and-acquisition.md` | Structured licence evidence, candidate-bound admission, provenance, layer creation, offline acquisition and PostGIS/PROJ workaround |
| `ingestion-architecture.md` | Pipeline stages, CRS service, vector and raster pathways, register of limitations and performance (Mission 009) |
| `interoperability.md` | External GeoTIFF and COG validation, vector format matrix, dependency weights, recommended production formats (Mission 010) |
| `raster-processing.md` | Pixel decoding, windowed reads, operations, COG access, format matrix and benchmarks (Mission 011) |
| `rust-engine.md` | Optional Rust statistics accelerator: interface, operation matrix, build, packaging and decision (Mission 012) |
| `processing-pipeline.md` | Processing jobs, operations, derived products and the worker (Mission 013) |
| `version-integration.md` | Adoption, version validation, publication readiness, provenance and immutability (Mission 014) |
| `vector-processing.md` | Staging, PostGIS schema, validation and repair, operations, CRS rules, queries, joins, jobs, provenance, map delivery, join-plan evidence, benchmarks, vector tiles, feature inspection and cache behaviour (Missions 015 and 016) |
| `mission-016-report` and benchmark records | `quality/mission-016-report.md`, `quality/mission-016-bench.json`, `quality/mission-016-bench-report.md`, `quality/mission-016-plans.json`, `quality/mission-016-browser.json` |
| `licence-review.md` | How a licence is reviewed and decided |
| `adr/` | ADR-001 to ADR-025 |

## ADR index

| ADR | Decision |
|---|---|
| ADR-001 | Hybrid tile serving: PMTiles, on-demand, dynamic, behind one provider interface |
| ADR-002 | Local disk cache, version-keyed, 20 GB, LRU, 30 days, configurable |
| ADR-003 | Filesystem storage behind an object-storage abstraction; mandatory cross-store backup |
| ADR-004 | Local identity with OIDC-ready interface; bootstrap and offline reset |
| ADR-005 | 200 000 feature threshold is provisional and configurable |
| ADR-006 | STAC Core 1.1.0, pinned projection extension, raster extension under evaluation |
| ADR-007 | PROJ transformations with strict vertical datum checks; unverified transforms disabled |
| ADR-008 | Five-permission licence model with default deny and quarantine |
| ADR-009 | No basemap provider: neutral background and a generated graticule |
| ADR-010 | Ingestion boundaries: bronze first, local acquisition, draft-only registration, no GDAL, GeoParquet deferred |
| ADR-011 | Raster processing dependencies: GDAL and Rasterio evaluated and not adopted; adoption triggers named |
| ADR-012 | Raster pixel access: own decoder with numpy, no GDAL; format gaps and the adoption path recorded |
| ADR-013 | Rust accelerator: PyO3 extension for window statistics, opt-in only; evidence and thresholds recorded |
| ADR-014 | Unified processing pipeline: existing job table, windowed operations, derived products, worker and recovery |
| ADR-015 | Derived-product adoption: explicit record, draft-only destination, deterministic duplicates, five-outcome validation, immutable published versions, GDAL stays evaluation-only |
| ADR-016 | Vector processing on PostGIS: PostGIS is the only geometry engine, staging copies with checksum checks, validation and repair are separate, property names are bound, measurement mode and unit are explicit, layers point at the asset they render, 200 000-feature threshold stays provisional |
| ADR-017 | Vector tile delivery: PostGIS renders MVT on request, the backend chooses the delivery mode, tiles are display copies, authorization runs before rendering, cache policy follows the licence |
| ADR-018 | PMTiles archive delivery deferred: no eligible public layer, no verified byte-range backend, on-demand tiles already meet the measured need |
| ADR-019 | Source qualification statuses and use-specific gates: technical qualification separate from legal permission, default deny, file/CRS evidence required, no schema change in Mission 019 |
| ADR-020 | File-level qualification evidence and independent stage flags: reproducible GeoJSON/GeoTIFF inspection, stricter technical evidence, explicit geographic gate, OGC:CRS84 aliases and vertical GeoKey reporting; no new migration |
| ADR-021 | Multi-asset version manifests, approval evidence and guarded synthetic HTTP ingestion |
| ADR-022 | Raster infrastructure: manifest consistency, windowed mosaic, horizontal reprojection, exact statistics and COG writer; NumPy stays default, GDAL/Rasterio test-only, raster delivery deferred |
| ADR-023 | Secure on-demand XYZ PNG raster delivery for MapLibre: immutable asset/version resolution, versioned rendering style, version-aware cache, default-deny permissions and horizontal-only EPSG:3857 display |
| ADR-024 | Temporal GIS metadata, exact-grid reproducible change/statistics/trend jobs, shared MapLibre A/B comparison and default-deny pilot admission; synthetic-only governance preserved |
| ADR-025 | Controlled real-data pilot workflow: structured licence evidence without auto-review, candidate technical qualification/readiness, candidate-bound admission/ingestion provenance, curator layer creation and offline default-deny acquisition manifest |
| ADR-026 | Metadata-derived attribution, `public_download`-gated original/GeoJSON/CSV asset downloads and licensed vector SVG map export; no migration, acquired candidates stay unapproved |

## Reading order for a new development agent

1. `architecture-specification.md` — what exists and why
2. `api-contracts.md` — what the HTTP surface looks like
3. `database-design.md` — what the data looks like
4. the ADR that governs your module
5. `verification-tasks.md` — what must be proven before your module ships

## Rules that no agent may change alone

1. Originals are immutable.
2. WGS84 is not used for measurement.
3. Publishing needs a resolved licence permission.
4. An unverified vertical transform is refused, not approximated.
5. No microservices.
6. No fabricated metadata or dataset availability.

## Next step

Final review of this package. On approval, Phase 1 authorises the skeleton, database migrations and identity bootstrap only.
