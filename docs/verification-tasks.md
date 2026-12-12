# TERRAMAP — Verification task register

- **Status:** Open register, updated as tasks close
- **Purpose:** Track every operational and legal check that gates a release or a publication

Legend: **Gate** = release blocked until closed. **Task** = must close before the named phase ends.

---

## A. Data and licence

| ID | Task | Owner | Gate | Status |
|---|---|---|---|---|
| V-01 | Populate the licence register with the five permissions for each of the nine seeded licence rows. Use the actual source terms, not the label. | Curator + legal review | Yes, before any publication | Open |
| V-02 | Build the PROJ grid inventory. For each grid: file, checksum, version, licence, install state, round-trip test against a published reference point. | Geospatial engineering | Yes, before any vertical transform | Open |
| V-03 | ADM-01 curator review. Steps: (1) read source metadata and licence, (2) open the actual file, (3) inspect `.prj` and record CRS separately from licence, (4) record the permission decision, (5) approve publication permissions. A `.prj` file is not evidence of redistribution rights. | Curator | Yes, before ADM-01 is published | Open |
| V-04 | Resolve the HDX `isopen: false` flag against the stated CC BY 3.0 IGO licence. Record the outcome and the reasoning. | Curator | Yes, before ADM-01 publication | Open |
| V-05 | Resolve the HWSD licence conflict (CC BY-NC-SA 3.0 in metadata vs 4.0 at the linked page). Read the terms inside the downloaded package. | Curator | Yes, before HWSD use | Open |
| V-06 | Written terms from each request-only provider: BWDB, SRDI/BARC, LGED, SoB, DLRS, WARPO, BMD, GSB. Ask specifically about internal analysis, derived products and redistribution. | Curator | Yes, before that dataset is used | Open |
| V-07 | Legal review of the "internal analysis" boundary for restricted data. Confirm what may appear in an internal report and what may be published. | Legal | Yes, before Phase 4 | Open |
| V-08 | Confirm the union-level administrative count and source (69 current; 67 is internally inconsistent in the 2011 report). | Curator | No | Open |

---

## B. Geospatial engineering

| ID | Task | Owner | Gate | Status |
|---|---|---|---|---|
| V-09 | Storage adapter byte-range self-test implemented and proven for filesystem, MinIO and S3. | Backend | Yes, before tiles | Open |
| V-10 | Benchmark the 200 000 feature threshold on four Khulna layer types. Record hardware and versions. Update ADR-005 with measured values. | Geospatial engineering | Yes, before Phase 5 | Open |
| V-11 | Prove the PMTiles eligibility rule on one real published vector layer, including archive size and client load time. | Geospatial engineering | Yes, before Phase 3 exit | Open |
| V-12 | Pin the STAC projection extension version and schema URL from the official registry. Validate a generated Item against it. | Provenance | Yes, before STAC is enabled | Open |
| V-13 | Evaluate the STAC raster extension for compatibility and maturity. Record the decision. | Provenance | No | Open |
| V-14 | Confirm the delta-terrain caution flag behaviour with a test raster that has an unknown vertical datum. | Geospatial engineering | Yes, before Phase 4 exit | Open |

---

## C. Operations and security

| ID | Task | Owner | Gate | Status |
|---|---|---|---|---|
| V-15 | Document and test the cross-store backup: quiesce, storage snapshot, database dump, manifest with checksums. Restore into a clean environment. | Operations | Yes, before Phase 2 exit | Open |
| V-16 | Set retention for backups and for `audit_log` partitions. | Operations | Yes, before Phase 2 exit | Open |
| V-17 | Test the one-time admin bootstrap: no default credentials, bootstrap disables itself, restart is required. | Backend | Yes, before Phase 1 exit | Open |
| V-18 | Test offline admin password reset: audit entry written, all sessions revoked, new password required at next login. | Backend | Yes, before Phase 1 exit | Open |
| V-19 | Prove cache isolation: draft tile never returned from a published entry; new version never returns an old tile; eviction never touches `bronze/`. | Backend | Yes, before Phase 3 exit | Open |
| V-20 | Prove the permission matrix: 5 actions × 4 roles × 3 licence states, plus version overrides. | Backend | Yes, before any publication | Open |
| V-21 | SSRF test on URL ingestion: private, loopback and link-local addresses are refused. | Backend | Yes, before Phase 2 exit | Open |
| V-22 | Confirm no path, key or secret appears in any API response or log. | Backend | Yes, before Phase 1 exit | Open |

---

## D. Deferred by ruling

| Item | Status |
|---|---|
| Production host, CDN and object storage configuration | Deferred; MVP uses filesystem and local disk |
| Full OIDC integration | Deferred; interface only |
| Email-based password recovery | Not required for MVP |
| Union-level geometries | Blocked by V-08 |
| Any elevation product that mixes vertical datums | Blocked by V-02 |
