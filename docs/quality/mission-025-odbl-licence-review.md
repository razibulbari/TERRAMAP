# Mission 025 — ODbL 1.0 licence review for the Khulna OSM pilot

Status: **technical evidence prepared; no licence decision made**. `ODbL-1.0` stays
`unreviewed` and every one of its five permissions stays `false`. A human
curator must read the sources, record structured evidence and decide each
permission through the curation API/UI. Recording this document or posting the
evidence JSON never approves a licence.

## 1. Scope and artifact identity

| Field | Value |
|---|---|
| Dataset slug | `khulna-osm-water-parks-snapshot` |
| Version label | `snapshot-2026-12-19` |
| Candidate bytes | 3,395 bytes, SHA-256 `ce41a02a91af77b3f5d76b4e8acce21fcdb5ff8d571a6ee3f34b8b704df33d04` |
| Raw OSM snapshot | 7,830,995 bytes, SHA-256 `e7ef1f182c4ab6f38bd6b811f39b35814ac419b52b54cbd7542b510a385dd7c1` |
| Source | OpenStreetMap API 0.6 map call, bbox `89.550,22.810,89.565,22.820` |
| Contents | Five closed OSM ways: three `natural=water` polygons, two `leisure=park` polygons |
| Attribution in package | `© OpenStreetMap contributors` |
| Licence URL in raw XML | `http://opendatacommons.org/licenses/odbl/1-0/` |
| Retrieval/access date | 2026-12-19 (acquisition timestamp not recorded — deficiency K25-D1) |
| Observation date | Unknown; OSM element timestamps are edits, not surveys (K25-D2) |

## 2. Authoritative sources consulted

Access date for every URL below: **2026-12-20**.

| ID | Source | URL | What it establishes |
|---|---|---|---|
| OSM-COPY | OpenStreetMap copyright page | https://www.openstreetmap.org/copyright | OSM data is available under the Open Database License (ODbL) 1.0; credit must read “© OpenStreetMap contributors” and link to the copyright page; explains share-alike for adapted databases. |
| ODBL-1.0 | Open Data Commons Open Database License 1.0 | https://opendatacommons.org/licenses/odbl/1-0/ | Full licence text. Key clauses: attribution/notice requirements, share-alike for adapted databases, keeping notices, and technical/offer obligations when distributing the database or adapted database. |
| OSMF-ATTR | OSM Foundation attribution guidelines | https://osmfoundation.org/wiki/Licence/Attribution_Guidelines | How OSM attribution must be displayed, where it must appear, and how to link to the licence/copyright. |
| OSMF-FAQ | OSM Foundation licence and legal FAQ | https://osmfoundation.org/wiki/Licence/Licence_and_Legal_FAQ | Answers on internal use, produced works, derivative databases and when share-alike applies. |
| OSMF-COMM | OSM Foundation community guidelines | https://osmfoundation.org/wiki/Licence/Community_Guidelines | Community interpretation of produced works vs derivative databases; guidelines are not a substitute for legal advice. |
| OSMF-PW | Produced Work guideline | https://osmfoundation.org/wiki/Licence/Community_Guidelines/Produced_Work_-_Guideline | Rendered maps/tiles may be produced works; attribution still applies and extracting the underlying data keeps ODbL obligations. |
| OSMF-TRIV | Trivial Transformations guideline (proposal stage) | https://osmfoundation.org/wiki/Licence/Community_Guidelines/Trivial_Transformations_-_Guideline | Proposal-stage guidance only; not settled law and not approved here. |

These are public web sources. This mission did not download any additional OSM
data to resolve the licence question, and did not contact OSMF or a lawyer.
Where the sources leave room for interpretation, TERRAMAP takes the
conservative default-deny position.

## 3. Artifact classification

The package is a **derived extract of the OpenStreetMap database**: five OSM
ways, their node coordinates and selected tags, exported to a GeoJSON
FeatureCollection. It is not a standalone third-party layer and it is not a
rendered produced work such as a map tile.

- The raw XML and the candidate will be stored and processed inside TERRAMAP.
- The candidate file itself is a database extract.
- Any analytical output that copies substantial parts of the geometry or
  attributes, joins the data to other data, or writes derived attributes back
  into a distributable database table may be an adapted database or derivative
  database. A GeoJSON export of the same features is still an extract.
- A rendered map (MapLibre tiles/screenshot) can be a produced work, but that
  does **not** make an underlying downloadable GeoJSON/CSV file a produced work.

The legal classification of the five-feature extract (including whether a
curator treats any output as insubstantial or a trivial transformation) is a
question for the human curator, informed by the sources above. TERRAMAP does
not assert that any exemption applies.

## 4. Action-by-action assessment (input to the curator, not a decision)

| # | Action | Evidence and obligations | Recommended default for the curator |
|---|---|---|---|
| 1 | **Internal storage** | ODbL applies to the database; attribution and notice obligations should still be preserved when the extract is kept. Attribution guidelines concern public communication; internal storage alone does not publish the database. | Can remain denied until the curator records an explicit decision. If allowed, keep copyright, ODbL URL and checksum notices with the package. |
| 2 | **Internal processing** | Analysis inside TERRAMAP is not distribution, but adapted/derived data produced inside the platform may inherit ODbL obligations if later shared. TERRAMAP derived products are unpublished drafts until explicitly published. | Curator may allow only after licence approval and a recorded condition; no public output inherits granted permission automatically. |
| 3 | **Public visualization** | OSM copyright page and attribution guidelines require visible “© OpenStreetMap contributors” credit and a link to the copyright page where the data is shown; produced-work guideline applies to rendered maps, but MapLibre feature data and tile responses derive from ODbL data. | Do **not** allow until attribution UI/service is configured and verified and the curator explicitly approves `public_view`. |
| 4 | **Public redistribution** | Distributing the database/extract, including downloads of the GeoJSON/CSV, triggers ODbL attribution, notice and share-alike/offer obligations (ODbL 1.0). | Keep **denied** unless the curator records how TERRAMAP will satisfy ODbL distribution terms and accepts share-alike. |
| 5 | **Derived database publication** | Analytical outputs that join/extract/adapt the OSM data can be adapted databases under ODbL. TERRAMAP's current derived-product terms do not establish ODbL share-alike compliance. | Keep **denied**; classify each output before any public download. |
| 6 | **Downloadable analytical outputs** | A downloadable file can be a database extract/adapted database rather than a produced work. Attribution alone is not enough if share-alike applies. | Keep **denied** until a curator classifies the output and records a compliance decision. |
| 7 | **Attribution requirements** | Required credit: “© OpenStreetMap contributors”, with a link to https://www.openstreetmap.org/copyright (and ODbL link). Attribution must be visible to the intended audience and retained in notices. | Satisfied in package metadata; map UI must be verified before any public view; retain notices in all outputs. |
| 8 | **Share-alike obligations** | ODbL share-alike applies to adapted databases made public; obligations can include licensing the adapted database under ODbL and offering it as required by ODbL 1.0. | No approval; keep `public_download` and `redistribution` false until the curator records a compliance route. |

## 5. Structured evidence prepared for the curator

`docs/quality/mission-025-odbl-evidence.json` contains seven evidence records
matching `POST /api/v1/curation/licences/ODbL-1.0/evidence`. They are
**prepared, not posted**: posting would write to the audit log under the
curator's identity and is reserved for the authorised human curator. The JSON
contains no `review_status` change and no permission decision.

## 6. What the curator must do

1. Read the ODbL 1.0 text and OSMF guidance; decide whether internal storage
   and internal analysis are permitted for this exact checksum-bound extract.
2. Record any additional evidence through `POST /api/v1/curation/licences/ODbL-1.0/evidence`.
3. Decide the review via `POST /api/v1/curation/licences/ODbL-1.0/review` with
   a substantive note and evidence reference.
4. Decide each of the five permissions individually via
   `PUT /api/v1/curation/licences/ODbL-1.0/permissions/{action}`. Keep
   `public_view`, `public_download` and `redistribution` denied unless the
   attribution/share-alike conditions can actually be met and are accepted.
5. Register the candidate package (`docs/quality/mission-025-khulna-candidate.json`),
   request admission, approve/reject/revoke with a note, and only then upload
   the exact package with `pilot_admission_id`.

No step in this document substitutes for the curator's decision.

## 7. Technical vs legal distinction

Technical qualification of the artifact (checksum, geometry, CRS, extent,
feature IDs, raw snapshot provenance) is complete and separate from licence
approval. Technical readiness does not imply legal permission. No real-world
validation or ingestion is claimed.
