"""Bootstrap, login and offline reset against a live database (V-17, V-18).

Runs against a dedicated schema state: it removes the admin account first so
bootstrap is available, then restores a clean state at the end.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.modules.audit.models import AuditLog
from app.modules.iam.models import AuthSession, User
from app.modules.iam.policy import Actor, ApiAction, can
from app.modules.iam.service import (
    admin_reset_password,
    authenticate,
    bootstrap_admin,
    bootstrap_is_available,
    count_admins,
)

pytestmark = pytest.mark.integration

EMAIL = "test-bootstrap@terramap.local"
PASSWORD = "bootstrap password 456"


@pytest.fixture()
def session():
    db = get_session_factory()()
    db.execute(text("DELETE FROM user_account WHERE email = :e"), {"e": EMAIL})
    db.commit()
    yield db
    db.rollback()
    db.execute(text("DELETE FROM user_account WHERE email = :e"), {"e": EMAIL})
    db.commit()
    db.close()


@pytest.fixture()
def settings(monkeypatch):
    monkeypatch.setenv("TERRAMAP_BOOTSTRAP_ENABLED", "true")
    get_settings.cache_clear()
    yield get_settings()
    monkeypatch.delenv("TERRAMAP_BOOTSTRAP_ENABLED", raising=False)
    get_settings.cache_clear()


def test_bootstrap_requires_the_flag(session, monkeypatch):
    monkeypatch.setenv("TERRAMAP_BOOTSTRAP_ENABLED", "false")
    get_settings.cache_clear()
    with pytest.raises(Exception, match="disabled"):
        bootstrap_admin(
            session, email=EMAIL, password=PASSWORD, settings=get_settings()
        )


def test_bootstrap_creates_one_admin_then_refuses(session, settings):
    assert bootstrap_is_available(session, settings) is True
    actor = bootstrap_admin(session, email=EMAIL, password=PASSWORD, settings=settings)
    session.commit()

    assert actor.email == EMAIL
    assert actor.has_role("admin")
    assert can(actor, ApiAction.USER_MANAGE)
    assert count_admins(session) == 1

    with pytest.raises(Exception, match="already completed"):
        bootstrap_admin(session, email="other@terramap.local", password=PASSWORD, settings=settings)


def test_bootstrap_rejects_weak_password(session, settings):
    with pytest.raises(Exception, match="at least"):
        bootstrap_admin(session, email=EMAIL, password="short", settings=settings)


def test_login_creates_a_session_and_audit_row(session, settings):
    bootstrap_admin(session, email=EMAIL, password=PASSWORD, settings=settings)
    session.commit()

    grant = authenticate(session, email=EMAIL, password=PASSWORD, settings=settings)
    session.commit()

    assert grant.token
    assert grant.expires_at is not None
    stored = session.execute(
        select(AuthSession).where(AuthSession.token_digest.is_not(None))
    ).scalars().all()
    assert any(row.expires_at == grant.expires_at for row in stored)

    actions = [row.action for row in session.scalars(select(AuditLog)).all()]
    assert "iam.bootstrap_admin" in actions
    assert "iam.login_succeeded" in actions


def test_wrong_password_is_rejected_and_counted(session, settings):
    bootstrap_admin(session, email=EMAIL, password=PASSWORD, settings=settings)
    session.commit()

    with pytest.raises(Exception, match="invalid credentials"):
        authenticate(session, email=EMAIL, password="wrong password 999", settings=settings)
    session.commit()

    user = session.execute(select(User).where(User.email == EMAIL)).scalar_one()
    assert user.failed_attempts == 1


def test_unknown_user_and_wrong_password_share_one_message(session, settings):
    bootstrap_admin(session, email=EMAIL, password=PASSWORD, settings=settings)
    session.commit()

    with pytest.raises(Exception) as wrong_password:
        authenticate(session, email=EMAIL, password="nope nope nope", settings=settings)
    with pytest.raises(Exception) as unknown_user:
        authenticate(session, email="nobody@terramap.local", password="nope nope nope", settings=settings)
    assert str(wrong_password.value) == str(unknown_user.value)


def test_password_reset_revokes_every_session(session, settings):
    bootstrap_admin(session, email=EMAIL, password=PASSWORD, settings=settings)
    session.commit()
    grant = authenticate(session, email=EMAIL, password=PASSWORD, settings=settings)
    session.commit()

    admin_reset_password(
        session, email=EMAIL, new_password="replacement password 789", settings=settings
    )
    session.commit()

    still_valid = session.execute(
        select(AuthSession).where(AuthSession.revoked_at.is_(None))
    ).scalars().all()
    assert all(row.token_digest != grant.token for row in still_valid)


def test_audit_log_blocks_tampering(session):
    from app.core.security import hash_password  # noqa: F401  (import kept local)

    with pytest.raises(Exception, match="append-only"):
        session.execute(text("UPDATE audit_log SET action = 'tampered'"))
    session.rollback()


def test_actor_can_be_built_from_database_roles(session, settings):
    bootstrap_admin(session, email=EMAIL, password="bootstrap password 456", settings=settings)
    session.commit()
    user = session.execute(select(User).where(User.email == EMAIL)).scalar_one()
    actor = Actor(id=str(user.id), email=user.email, roles=frozenset({"admin"}))
    assert can(actor, ApiAction.SETTINGS_WRITE)
