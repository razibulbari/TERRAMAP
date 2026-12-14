# TERRAMAP — Phase 0 migration plan

- **Status:** For final review
- **Scope:** Database schema creation, seed data, operational setup. **No application code in this phase.**
- **Rule:** every migration is reviewed for lock time. Forward-only in production.

---

## 1. Order of work

Migration order follows dependency. The database cannot reference a table that does not exist.

| Rev | Name | Contents | Destructive |
|---|---|---|---|
| 0001 | `extensions` | `postgis`, `pgcrypto`, `ltree`, `pg_trgm` | No |
| 0002 | `reference` | `crs`, `publisher`, `license`, `license_permission`, `proj_grid`, `datum_transform` | No |
| 0003 | `identity` | `user`, `role`, `user_role`, `api_key`, session table | No |
| 0004 | `region` | `region` with ltree path and boundary status | No |
| 0005 | `catalog` | `dataset`, `dataset_version`, `asset`, `raster_profile`, `version_permission`, `dataset_region` | No |
| 0006 | `validation` | `validation_report`, blocking and warning codes as a check constraint | No |
| 0007 | `publication` | `layer`, `layer_frame`, `layer_tileset`, `style`, `layer_region`, `stac_item` | No |
| 0008 | `features` | `vector_feature` with indexes and partition hook | No |
| 0009 | `jobs` | `job`, `job_run`, `lineage`, `settings` | No |
| 0010 | `audit` | `audit_log` with append-only trigger, monthly partitions | No |
| 0011 | `cache` | `cache_entry` | No |
| 0012 | `invariants` | Check constraints and the four publication invariants | No |
| 0013 | `pipeline rule codes` | Widens `validation_report.rule_code` to the ingestion vocabulary (Mission 009); index on `rule_code` | No |
| 0014 | `rule code namespaces` | Adds the Mission 010 rules and accepts new namespaced pipeline codes without a migration | No |

**Total: 14 revisions.** Each revision ships with a down-migration for development only.

---

## 2. Invariants to add in 0012

1. `layer.tile_mode = 'pmtiles'` requires `layer.status = 'published'` and an existing `layer_tileset` row.
2. `layer.is_public = true` requires an allowed `public_view` permission for the layer's current version, from either `license_permission` or `version_permission`.
3. `layer.cache_policy = 'public_immutable'` requires `layer.is_public = true`.
4. `dataset_version.crs_srid` is required when `status` is `validated` or later.
5. `asset.storage_key` starting with `bronze/` can be inserted once and never updated.

Constraints 1, 2 and 3 need a trigger rather than a check constraint, because they read other tables. The trigger is part of the migration, not application code.

---

## 3. Seed data (separate from migrations)

Seeds are idempotent and re-runnable. They contain **no spatial data**.

### S1. CRS registry
EPSG:4326, 32645, 32646, 3857, plus the vertical CRS entries actually used by the project. Only entries whose WKT is verified are inserted.

### S2. Licences — all `review_status = unreviewed`, **all permissions denied**

| Code | Source product (Mission 001) |
|---|---|
| `CC-BY-3.0-IGO` | ADM-01 COD-AB |
| `CC-BY-4.0` | ENV-02, PHY-16, HUM-03, HUM-05, ENV-20 |
| `ODbL-1.0` | ADM-05, HUM-08, HUM-09 |
| `PUBLIC-DOMAIN` | PHY-01, PHY-09, ENV-06 |
| `CC-BY-NC-SA-4.0` | PHY-06 |
| `CC-BY-NC-3.0-4.0-UNRESOLVED` | PHY-15 (blocked until resolved) |
| `REQUEST-ONLY` | HYD-01, PHY-14, ENV-15 |
| `VIEW-ONLY` | ENV-19, ADM-07 |
| `ALL-RIGHTS-RESERVED` | Default for unlabelled agency PDFs |

Deny-all is deliberate. The register must be reviewed before anything is published (ADR-008).

### S3. Region seed — Khulna District, **no geometry**

- Bangladesh (country), Khulna Division, Khulna District.
- 9 upazilas: Batiaghata, Dacope, Dighalia, Dumuria, Koyra, Paikgachha, Phultala, Rupsa, Terokhada.
- 5 city thanas: Daulatpur, Khalishpur, Khan Jahan Ali, Khulna Sadar, Sonadanga.
- All inserted with `boundary_status = none`, `geom = NULL`, `analysis_srid = 32645` on the district and its children.
- Union rows are **not** seeded. The count is disputed (69 current; 67 inconsistent in the 2011 report) and must come from an authoritative source.

A region without geometry cannot be used for clipping. That is intended until a boundary is verified.

### S4. Settings
`vector_feature_threshold` = 200000, `cache_max_bytes` = 21474836480, `cache_max_age_days` = 30, `api_feature_page_cap` = 5000, `tile_min_zoom` = 0, `tile_max_zoom` = 18.

---

## 4. Roles and privileges

| Role | Use | Rights |
|---|---|---|
| `terramap_app` | API and worker | DML on all tables; no DDL; no DELETE on `bronze` metadata rows |
| `terramap_migrator` | Migrations | DDL |
| `terramap_readonly` | Analytics and support | SELECT on catalogue views only |

`audit_log` has triggers that reject UPDATE and DELETE for every role, including `terramap_app`.

---

## 5. Exit criteria for Phase 0

1. All 12 migrations apply to an empty database and roll back in development.
2. All 12 migrations apply to a database restored from the previous release (tested once before Phase 2).
3. Seeds are idempotent: running twice changes nothing.
4. The four publication invariants reject their negative test cases.
5. `audit_log` rejects UPDATE and DELETE.
6. Region seed query returns 1 district, 9 upazilas and 5 thanas, all with `boundary_status = none`.
7. No dataset content is present. The database contains reference and seed data only.

---

## 6. Not in this phase

- No ingestion.
- No tile build.
- No STAC generation.
- No API endpoints beyond health.
- No frontend.

---

## 7. Open items carried into Phase 1

| Item | Why it is open |
|---|---|
| Union-level boundary rows | Source count disputed; no verified file |
| ADM-01 publication | Quarantined until curator inspection (V-03) |
| Vertical transform rows | No PROJ grid verified (V-02) |
| Raster extension for STAC | Under evaluation (ADR-006) |
| Production cache and CDN | Host deferred by ruling |
