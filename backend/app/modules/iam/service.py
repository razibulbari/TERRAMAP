"""Identity service: bootstrap, login, session revocation, admin reset.

Business modules call these functions. Routers do not implement identity logic.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.core.security import (
    digest_token,
    hash_password,
    needs_rehash,
    new_session_token,
    validate_password_strength,
    verify_password,
)
from app.modules.audit.service import record_audit
from app.modules.iam.models import AuthSession, Role, User, UserRole
from app.modules.iam.policy import ROLES, Actor

BOOTSTRAP_ROLE = "admin"


@dataclass(frozen=True, slots=True)
class SessionGrant:
    token: str
    expires_at: datetime
    actor: Actor


class IdentityError(AppError):
    def __init__(self, message: str, code: str = ErrorCode.VALIDATION_FAILED, status: int = 400):
        super().__init__(code=code, message=message, status=status)


def _now() -> datetime:
    return datetime.now(tz=UTC)


def count_admins(session: Session) -> int:
    stmt = (
        select(User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .where(UserRole.role_name == BOOTSTRAP_ROLE, User.is_active.is_(True))
    )
    return len(session.execute(stmt).all())


def bootstrap_is_available(session: Session, settings: Settings) -> bool:
    """Bootstrap is allowed once, and only while the feature flag is on."""
    return settings.bootstrap_enabled and count_admins(session) == 0


def _load_actor(session: Session, user: User) -> Actor:
    roles = session.execute(
        select(UserRole.role_name).where(UserRole.user_id == user.id)
    ).scalars().all()
    return Actor(
        id=str(user.id),
        email=user.email,
        roles=frozenset(roles),
        is_active=user.is_active,
        is_service=user.is_service,
    )


def bootstrap_admin(
    session: Session,
    *,
    email: str,
    password: str,
    display_name: str | None = None,
    settings: Settings,
    actor_id: str | None = None,
) -> Actor:
    if not settings.bootstrap_enabled:
        raise IdentityError("bootstrap is disabled (TERRAMAP_BOOTSTRAP_ENABLED is false)")
    if count_admins(session) > 0:
        raise IdentityError("bootstrap already completed; an active admin exists")
    problems = validate_password_strength(password, settings.password_min_length)
    if problems:
        raise IdentityError("; ".join(problems))

    for role_name in ROLES:
        if session.get(Role, role_name) is None:
            session.add(Role(name=role_name, description=f"{role_name} role"))
    session.flush()

    user = User(
        email=email.strip().lower(),
        password_hash=hash_password(password),
        display_name=display_name or "Initial administrator",
        is_active=True,
    )
    session.add(user)
    session.flush()
    session.add(UserRole(user_id=user.id, role_name=BOOTSTRAP_ROLE))
    session.flush()

    record_audit(
        session,
        actor_id=actor_id,
        action="iam.bootstrap_admin",
        entity_type="user_account",
        entity_id=str(user.id),
        after={"email": user.email, "role": BOOTSTRAP_ROLE},
    )
    return _load_actor(session, user)


def authenticate(
    session: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> SessionGrant:
    normalised = email.strip().lower()
    user = session.execute(select(User).where(User.email == normalised)).scalar_one_or_none()

    if user is None:
        # Same message for unknown user and wrong password. No user enumeration.
        raise IdentityError("invalid credentials", code=ErrorCode.UNAUTHENTICATED, status=401)

    now = _now()
    if user.locked_until and user.locked_until > now:
        raise IdentityError("account is temporarily locked", code=ErrorCode.UNAUTHENTICATED,
                            status=401)
    if not user.is_active:
        raise IdentityError("account is not active", code=ErrorCode.UNAUTHENTICATED, status=401)

    if not verify_password(password, user.password_hash):
        user.failed_attempts += 1
        if user.failed_attempts >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
        record_audit(
            session,
            actor_id=None,
            action="iam.login_failed",
            entity_type="user_account",
            entity_id=str(user.id),
            after={"failed_attempts": user.failed_attempts},
        )
        session.flush()
        raise IdentityError("invalid credentials", code=ErrorCode.UNAUTHENTICATED, status=401)

    user.failed_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    token, digest = new_session_token()
    expires_at = now + timedelta(minutes=settings.session_ttl_minutes)
    session.add(
        AuthSession(
            user_id=user.id,
            token_digest=digest,
            expires_at=expires_at,
            user_agent=(user_agent or "")[:400] or None,
            ip_address=(ip_address or "")[:64] or None,
        )
    )
    record_audit(
        session,
        actor_id=str(user.id),
        action="iam.login_succeeded",
        entity_type="user_account",
        entity_id=str(user.id),
    )
    session.flush()
    return SessionGrant(token=token, expires_at=expires_at, actor=_load_actor(session, user))


def resolve_session(session: Session, token: str) -> Actor | None:
    digest = digest_token(token)
    row = session.execute(
        select(AuthSession).where(AuthSession.token_digest == digest)
    ).scalar_one_or_none()
    if row is None or row.revoked_at is not None or row.expires_at <= _now():
        return None
    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    return _load_actor(session, user)


def revoke_sessions(session: Session, user_id, *, reason: str, actor_id: str | None = None) -> int:
    result = session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    record_audit(
        session,
        actor_id=actor_id,
        action="iam.sessions_revoked",
        entity_type="user_account",
        entity_id=str(user_id),
        after={"reason": reason, "count": result.rowcount},
    )
    return result.rowcount or 0


def revoke_session_token(session: Session, token: str, *, actor_id: str | None = None) -> bool:
    """Revoke one session by its raw token. Returns True when a session was revoked."""
    digest = digest_token(token)
    row = session.execute(
        select(AuthSession).where(AuthSession.token_digest == digest)
    ).scalar_one_or_none()
    if row is None or row.revoked_at is not None:
        return False
    row.revoked_at = _now()
    record_audit(
        session,
        actor_id=actor_id,
        action="iam.logout",
        entity_type="auth_session",
        entity_id=str(row.id),
    )
    session.flush()
    return True


def admin_reset_password(
    session: Session,
    *,
    email: str,
    new_password: str,
    settings: Settings,
    actor_id: str | None = None,
) -> None:
    """Offline recovery (ADR-004): audit, revoke sessions, force a new password."""
    user = session.execute(
        select(User).where(User.email == email.strip().lower())
    ).scalar_one_or_none()
    if user is None:
        raise IdentityError("user not found", code=ErrorCode.NOT_FOUND, status=404)
    problems = validate_password_strength(new_password, settings.password_min_length)
    if problems:
        raise IdentityError("; ".join(problems))

    user.password_hash = hash_password(new_password)
    user.failed_attempts = 0
    user.locked_until = None
    session.flush()
    revoked = revoke_sessions(session, user.id, reason="admin_password_reset", actor_id=actor_id)
    record_audit(
        session,
        actor_id=actor_id,
        action="iam.admin_password_reset",
        entity_type="user_account",
        entity_id=str(user.id),
        after={"sessions_revoked": revoked},
    )
    session.flush()
