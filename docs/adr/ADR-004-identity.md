# ADR-004 — Local identity, OIDC-ready, with administrative bootstrap

- **Status:** Accepted (Phase 0)
- **Date:** 2026-12-12
- **Related:** ADR-008 (licence permissions)

## Context

The MVP needs secure login, roles and an audit trail. A full OIDC integration would add an external dependency and stall Phase 0. Email is not available, so password recovery must work offline.

## Decision

**Local accounts now. OIDC later, behind an interface.**

### Identity Provider interface

```
authenticate(credentials) -> actor_id | failure
get_actor(actor_id)       -> actor attributes
verify_session(token)     -> actor_id | failure
```

The initial implementation is local. An OIDC adapter is a planned second implementation. Business modules depend on the interface, not on the implementation.

### Authentication rules

- Passwords hashed with **Argon2id** (no reversible storage, no plaintext, no default accounts).
- Session cookie: `HttpOnly`, `Secure`, `SameSite=Lax`, rotating on login.
- CSRF token required for browser writes.
- Lockout after repeated failures, with the event written to the audit log.
- API keys for service clients, stored hashed, with a name, scope and expiry.

### Authorisation

- Roles: `viewer`, `analyst`, `curator`, `admin`.
- The **policy module** is separate from identity and from business modules.
- Signature: `can(actor, action, resource_attributes) -> bool`.
- The policy is **pure**. It takes ids and plain attributes, never ORM objects. This prevents an import cycle between `iam` and `catalog`.
- Routers make no access decisions.

### Administrative bootstrap

- One-time command creates the first admin.
- **No default credentials ship.** The command requires a secure password typed at the terminal or read from a protected setting.
- After success the bootstrap is **disabled** and the fact is recorded.
- Starting the app with no admin and no bootstrap enabled is allowed; nothing privileged works until bootstrap is run.

### Password recovery without email

- **Offline administrative reset** procedure: an operator with host access runs a command.
- The action is written to the audit log with actor, target, time and reason.
- **All existing sessions for the target are revoked.**
- The user must set a new password at next login.

## Consequences

- Adding OIDC later is an adapter, not a refactor.
- No mail dependency in the MVP.
- The audit log must be append-only at the database level, or the recovery trail is worthless.
- Identity and authorisation logic appear in no business module.

## Rejected options

- **Full OIDC in Phase 0.** Premature, and no provider is chosen.
- **Shared admin account.** Destroys the audit trail.
- **Email reset.** No mail service is available.
