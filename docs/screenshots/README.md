# Mission 005 screenshots

Captured from a live run on 2026-12-12: portable PostgreSQL on `127.0.0.1:55432`,
FastAPI on `127.0.0.1:8000`, Vite on `127.0.0.1:5173`. The account was
`analyst@terramap.local` with roles `curator, viewer`.

| File | Section | Theme | Viewport | Note |
|---|---|---|---|---|
| `01-overview-dark.png` | Overview | Dark | 1440 × 900 | Live `/health/ready` and `/version`; real dataset and region counts |
| `02-catalogue-empty-dark.png` | Data Catalogue | Dark | 1440 × 900 | Empty state: every seeded licence is unreviewed, so no record is visible |
| `03-regions-dark.png` | Regions | Dark | 1440 × 900 | 17 seeded regions, boundaries not loaded |
| `04-map-explorer-dark.png` | Map Explorer | Dark | 1440 × 900 | Placeholder; no map engine |
| `05-admin-dark.png` | Administration | Dark | 1440 × 900 | Account, roles, and the list of endpoints that do not exist yet |
| `06-overview-light.png` | Overview | Light | 1440 × 900 | Same data as 01 |
| `07-regions-tablet.png` | Regions | Dark | 820 × 1000 | Sidebar collapsed to a top bar; table scrolls horizontally |
| `08-error-state-dark.png` | Regions | Dark | 1440 × 900 | Simulated network failure for `/regions`; error state with retry |
| `09-login-dark.png` | Sign in | Dark | 1440 × 900 | Unauthenticated entry |

## Mission 006 additions

Captured during the controlled publication run. The account was
`analyst@terramap.local` with roles `curator, viewer`.

| File | What it shows |
|---|---|
| `10-curation-unreviewed.png` | Curation page before any decision; every licence unreviewed, decisions disabled until a note is written |
| `11-fixture-licence-approved.png` | `SYNTH-DEV-FIXTURE-1.0` approved with the review note; `internal_view` allowed, the other four actions denied |
| `12-fixture-published.png` | Dataset and version table: four real datasets still draft with unreviewed licences, the fixture `dev-0001` published |
| `13-catalogue-published-record.png` | Catalogue now shows one visible record, labelled SYNTHETIC |
| `14-dataset-detail-published.png` | Detail view of the published record: status, licence and review badge, version with CRS, vertical datum, resolution, provenance |

No real dataset was approved or published in this run.

The Freebuff badge in the top-left corner is the preview panel's own overlay,
not part of the application.

The catalogue is empty by design. Licence permissions stay deny-all and the
seeded datasets are still drafts, so an honest empty state is the correct
output; no row was added to make the table look populated.
