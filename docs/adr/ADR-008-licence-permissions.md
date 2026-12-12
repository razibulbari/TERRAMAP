# ADR-008 — Licence permission model

- **Status:** Accepted (Phase 0)
- **Date:** 2026-12-12
- **Related:** ADR-004 (identity), ADR-006 (STAC)

## Context

Mission 001 found at least eight different licence situations: CC BY 3.0 IGO, CC BY 4.0, ODbL, public domain, non-commercial, request-only, research-only, all rights reserved. One boolean cannot express what each one permits.

A wrong default here is a legal exposure, not a bug.

## Decision

Replace the single redistribution flag with **five explicit permissions**.

| Action | Meaning |
|---|---|
| `internal_view` | A logged-in user may see it on screen |
| `internal_analysis` | A logged-in user may compute with it |
| `public_view` | An unauthenticated visitor may see it |
| `public_download` | A file may be downloaded by the public |
| `redistribution` | Derived or original data may leave the system |

### Storage

- `license_permission` holds the default for each licence, one row per action.
- `version_permission` holds a curator override when actual source terms are stricter or looser than the licence label.
- **Default is deny.** A missing row means "not allowed".

### Resolution order

1. `version_permission` for the exact action, if present.
2. Else `license_permission` for the licence.
3. Else deny.

`redistribution` implies `public_download`. It never implies the reverse. No permission passes automatically between versions.

### Rules

1. **No automatic publication.** Registering or processing a dataset never makes it public.
2. **Internal analysis is not a blanket right.** It must follow the actual licence or source agreement. Where terms are unclear, a curator or legal review is required before the use is enabled.
3. **Internal analytical use does not by itself permit publishing derived products.** A derived product needs its own `redistribution` decision.
4. **Store the original identifier and version.** Record the licence name, version and URL exactly as published. Do not normalise "CC BY 4.0" and "CC-BY-4.0" into one row without keeping the source string.
5. **Curator review is mandatory** for ambiguous or restricted licences. The review reason is written to the audit log.
6. **Licence labels are not evidence.** The register must reflect the source terms of the specific product, not a generic assumption from the label. Example: HDX COD-AB carries an open licence but also an `isopen: false` metadata flag; both facts are recorded.
7. **Derived products inherit the strictest permission** of all parents, unless a curator records a justified override.
8. **Quarantine.** A version can be registered, validated and stored while every permission is denied. It simply cannot be published or viewed.

### Enforcement point

A single function, `authorize_data_access(actor, version_id, action)`, called by services. It is not called by routers and not trusted by the UI. The UI only explains refusals.

## Consequences

- The licence register is a reviewed artefact and a release gate.
- Mission 001's GADM exclusion stands.
- ADM-01 stays quarantined until a curator inspects the file and the terms.
- Every refusal returns `403` with `DATA_ACCESS_DENIED` and the action name. It never reveals whether data exists.

## Rejected options

- **One boolean.** Cannot express the five actions.
- **Assuming CC BY means everything is allowed.** Ignores the actual source terms.
- **Enforcement in the UI.** Trivially bypassed.
