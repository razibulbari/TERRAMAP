"""Audit writer.

The table is append-only at the database level (trigger in migration 0010).
This service is the only approved writer.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog


def record_audit(
    session: Session,
    *,
    action: str,
    entity_type: str,
    actor_id: str | None = None,
    entity_id: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
        ip=ip,
    )
    session.add(entry)
    session.flush()
    return entry
