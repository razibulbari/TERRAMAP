"""Authentication endpoint tests against a live database."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.security import digest_token, hash_password
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.iam.models import AuthSession, Role, User, UserRole

pytestmark = pytest.mark.integration

EMAIL = "test-api-user@terramap.local"
PASSWORD = "endpoint password 321"


@pytest.fixture(scope="module")
def session():
    db = get_session_factory()()
    db.execute(text("DELETE FROM user_account WHERE email = :e"), {"e": EMAIL})
    for name in ("viewer", "analyst", "curator", "admin"):
        if db.get(Role, name) is None:
            db.add(Role(name=name, description=name))
    db.flush()
    user = User(email=EMAIL, password_hash=hash_password(PASSWORD))
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role_name="viewer"))
    db.commit()
    yield db
    db.rollback()
    db.execute(text("DELETE FROM user_account WHERE email = :e"), {"e": EMAIL})
    db.commit()
    db.close()


@pytest.fixture()
def client(session):
    """Depends on the database fixture so the account exists before any request."""
    with TestClient(create_app()) as test_client:
        yield test_client


def test_login_sets_an_httponly_cookie_and_returns_the_actor(client):
    response = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert body["actor"]["email"] == EMAIL
    assert body["actor"]["roles"] == ["viewer"]
    assert "expires_at" in body

    cookie = response.headers["set-cookie"]
    assert "terramap_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie
    # Secure is added only outside the local environment.
    assert "Secure" not in cookie
    # The raw token must not appear in the JSON body.
    token = cookie.split("terramap_session=")[1].split(";")[0]
    assert token not in response.text


def test_login_rejects_a_wrong_password(client):
    response = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": "wrong one"})
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"
    assert "set-cookie" not in {key.lower() for key in response.headers}


def test_login_does_not_reveal_whether_an_account_exists(client):
    known = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": "wrong one"})
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "nobody@terramap.local", "password": "wrong one"}
    )
    assert known.status_code == unknown.status_code == 401
    assert known.json()["detail"] == unknown.json()["detail"]


def test_login_validates_the_payload(client):
    response = client.post("/api/v1/auth/login", json={"email": "not-an-email", "password": "x"})
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"


def test_me_requires_a_session(client):
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_me_returns_the_actor_after_login(client):
    client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["email"] == EMAIL


def test_logout_revokes_the_session(client, session):
    client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert client.get("/api/v1/auth/me").status_code == 200

    logout = client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": client.cookies.get("terramap_csrf")}
    )
    assert logout.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401

    revoked = session.execute(
        select(AuthSession).where(AuthSession.revoked_at.is_not(None))
    ).scalars().all()
    assert revoked, "logout must mark the session revoked in the database"


def test_expired_session_is_rejected(client, session):
    user = session.execute(select(User).where(User.email == EMAIL)).scalar_one()
    token = "expired-token-for-test"
    session.add(
        AuthSession(
            user_id=user.id,
            token_digest=digest_token(token),
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
    )
    session.commit()

    response = client.get("/api/v1/auth/me", cookies={"terramap_session": token})
    assert response.status_code == 401


def test_revoked_session_is_rejected(client, session):
    user = session.execute(select(User).where(User.email == EMAIL)).scalar_one()
    token = "revoked-token-for-test"
    session.add(
        AuthSession(
            user_id=user.id,
            token_digest=digest_token(token),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            revoked_at=datetime.now(UTC),
        )
    )
    session.commit()

    response = client.get("/api/v1/auth/me", cookies={"terramap_session": token})
    assert response.status_code == 401


def test_logout_without_csrf_is_refused(client):
    client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    response = client.post("/api/v1/auth/logout")
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_FAILED"
    # The session must survive a refused logout.
    assert client.get("/api/v1/auth/me").status_code == 200


def test_logout_with_a_wrong_csrf_token_is_refused(client):
    client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    response = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "wrong-token"})
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_FAILED"


def test_login_and_logout_are_audited(client, session):
    client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": client.cookies.get("terramap_csrf")}
    )
    actions = [row.action for row in session.scalars(select(AuditLog)).all()]
    assert "iam.login_succeeded" in actions
    assert "iam.logout" in actions


def test_login_response_never_contains_a_password_hash(client):
    response = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert "argon2" not in response.text.lower()
    assert "password" not in response.text.lower()
