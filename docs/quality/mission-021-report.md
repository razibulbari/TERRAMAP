# Mission 021 — Multi-asset adoption, evidence and enforcement report

- **Date:** 2026-12-17
- **Baseline:** `main` at `1f0e662f3cf405f0ac421945278c5708eb6fa4b9` (Mission 020 CI confirmed successful first)
- **Migration head:** `0019`
- **Guards preserved:** `INGEST_SYNTHETIC_ONLY` active; no real data ingested; no real bronze asset or real data record created; no real permission or approval; default deny; no institution contacted; V-02 stays blocked; Khulna boundary stays unqualified; 9+1 versus 9+5 conflict unresolved.

## 1. Deliverables

| Area | Result |
|---|---|
| Multi-asset data model | Migration `0019_multi_asset_manifest.py`; expanded asset roles/fields, version `asset_manifest`, approval evidence/state columns, `VERSION_` rule codes |
| Manifest validation and completeness | `catalog/completeness.py`; manifest validation, matching, conflicts, qualification, coverage, lifecycle separation |
| Manifest API | `PUT /versions/{id}/asset-manifest`, `GET /versions/{id}/completeness`; `VersionDetailOut` includes completeness/lifecycle/manifest |
| WorldCover seed | Reconciled facts: 76.7% ± 0.5 global (not local), publication 2022-10-28, observation end 2021-12-31, ESA URL, quality summary; idempotent reconciliation audit |
| World Bank version | Reconciliation document; Version 2 observed current latest on 2026-12-16, Version 3 historical/still hosted; ADM-05 stays quarantined |
| Approval workflow | Optional `evidence_reference` on licence review, licence permission and version permission; `decision_state` `unreviewed`/`approved`/`denied`; frontend display/input |
| Permission enforcement | Per-version visibility on catalogue reads; layer asset version/dataset binding; public tile `must-revalidate`; effective-permission coherence check |
| HTTP ingestion | Curator-only raw-body `POST /curation/ingestions`, `SYNTH-` licence prefix only, size limit, temp cleanup, pipeline reuse, rollback on blocked run, audit |
| Frontend | Completeness/lifecycle panel on Versions page; evidence reference and decision state on Curation page |
| Tests | New unit manifest tests and integration tests for manifest/completeness/visibility/coherence/HTTP ingestion/seed reconciliation |

## 2. Documentation set

- `mission-021-multi-asset-architecture.md`
- `mission-021-worldcover-adoption-plan.md`
- `mission-021-worldbank-version-reconciliation.md`
- `mission-021-approval-workflow.md`
- `mission-021-ingestion-readiness.md`
- `mission-021-permission-enforcement.md`
- `mission-021-report.md` (this file)

## 3. Changes to existing behaviour

1. Validation of a version with no manifest still reports `VERSION_ASSET_MANIFEST` as an informational pass and does not fail publication.
2. A version with a manifest gets blocking `VERSION_` findings for missing/conflicting/checksum/CRS/coverage problems; a complete but unqualified required asset blocks qualification/publication readiness.
3. Published versions remain immutable: manifest change and adoption are refused.
4. Catalogue reads apply per-version effective permissions; hidden version returns 404.
5. Public vector tiles now use `public, max-age=0, must-revalidate` instead of immutable.
6. Licence permission rows now expose `decision_state` and evidence reference.
7. Existing single-asset ingestion and derived adoption still work; pipeline assets now record qualification, extent and non-secret source reference.

## 4. Checks actually run

| Check | Result |
|---|---|
| Python compileall on `backend/app` and migration 0019 | exit 0 |
| Backend unit suite including new `test_asset_manifest.py` | 323 passed, 12 skipped (rasterio/OGC fixtures unavailable) |
| Alembic upgrade head `0001`→`0019` on fresh disposable PostgreSQL 16.10 + PostGIS database | exit 0 |
| Alembic downgrade `0019`→`0018` then upgrade `0018`→`0019` | exit 0 (downgrade removes `VERSION_` findings and collapses new asset roles onto closest legacy roles; original role text is not kept) |
| Full integration suite on fresh migrated+seeded disposable database | 217 passed (after adding new tests; initial run found missing `DERIVED_` namespace in 0019 and a layer-version helper bug, both fixed) |
| Frontend `npm run typecheck` | exit 0 |
| Frontend `npm test -- --run` | 29 passed (3 files) |
| Frontend `npm run build` | exit 0; existing chunk-size warning |
| Docker Compose health/proxy/seed check | **Not run**: Docker daemon was not reachable (`dockerDesktopLinuxEngine` pipe absent) in this session |
| Real-data adoption, real licence approval, institution contact | **Not attempted by design** |

## 5. A–F verdicts

| Item | Verdict | Detail |
|---|---|---|
| A — Multi-asset adoption | **Implemented and tested; real adoption blocked** | Manifest validation, completeness states, qualification separation, manifest API and lifecycle view implemented. No real multi-tile dataset adopted. |
| B — WorldCover seed/version facts | **Reconciled and tested; adoption blocked** | Seed facts corrected with idempotent audit. Plan uses only Mission 020 inspected tile evidence and invents no global inventory. Real adoption waits for human approval and guards. |
| C — World Bank version discrepancy | **Evaluated; not resolved by provider confirmation** | Same dataset `0038272`; observed v2 current latest on 2026-12-16 while v3 is still hosted and was earlier labelled latest. File inspected is v2. ADM-05 stays quarantined. |
| D — Curator approval workflow | **Improved and tested; no real approval** | Evidence references and explicit decision state added; reviewer, timestamp, reason, note and audit preserved. Licence-wide approval scope and default deny unchanged. |
| E — HTTP ingestion readiness | **Implemented for synthetic data only and tested; real ingestion blocked** | Curator-only raw upload, `SYNTH-` only, limit and cleanup, pipeline reuse, draft-only and rollback. No URL fetch, no real data accepted. |
| F — Permission enforcement | **Gaps fixed and tested; no real permissions granted** | Version-level visibility, layer asset ownership binding, cache revalidation and effective-permission coherence verified by integration tests. |

## 6. Remaining blockers and limits

- Real licence review and all five permission decisions need an accountable human curator. No real licence is approved; no permission is granted.
- `INGEST_SYNTHETIC_ONLY` remains active. Real WorldCover, DEM, World Bank and HDX ingestion is blocked.
- Khulna boundary is not qualified; 9+1 versus 9+5 conflict is unresolved; V-02 vertical transformation stays blocked (missing PROJ grids).
- World Bank portal version truth needs provider confirmation if later authorised; no institution was contacted.
- Docker verification and backup/restore comparison were not executed in this session because the Docker daemon was unavailable. They must be run before deployment promotion.
- Host unit tests have the known skips: rasterio absent and OGC sample absent.
- Evidence references are text references, not signed or uploaded evidence files.
- Public cache revalidation relies on HTTP caches obeying `must-revalidate`.
