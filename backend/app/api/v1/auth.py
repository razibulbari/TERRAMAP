"""Authentication endpoints.

The session token is an opaque random string. It is stored only as a SHA-256
digest, sent only in an HttpOnly cookie, and never logged.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.v1.deps import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    get_actor,
    get_optional_actor,
    require_csrf,
)
from app.core.config import get_settings
from app.db.session import get_session
from app.modules.iam.policy import Actor
from app.modules.iam.schemas import ActorOut, LoginRequest, SessionOut
from app.modules.iam.service import authenticate, revoke_session_token

router = APIRouter(prefix="/auth", tags=["auth"])


def _actor_out(actor: Actor) -> ActorOut:
    return ActorOut(
        id=actor.id,
        email=actor.email,
        roles=sorted(actor.roles),
        is_service=actor.is_service,
    )


@router.post("/login", response_model=SessionOut, summary="Start a session")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> SessionOut:
    settings = get_settings()
    grant = authenticate(
        session,
        email=payload.email,
        password=payload.password,
        settings=settings,
        user_agent=request.headers.get("User-Agent"),
        ip_address=request.client.host if request.client else None,
    )
    # Persist the session before the response leaves: the browser starts its
    # authenticated reads as soon as the login response arrives.
    session.commit()
    response.set_cookie(
        key=SESSION_COOKIE,
        value=grant.token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=settings.is_production_like,
        samesite="lax",
        path="/",
    )
    # CSRF token: readable by the script, carries no authority on its own.
    response.set_cookie(
        key=CSRF_COOKIE,
        value=secrets.token_urlsafe(32),
        max_age=settings.session_ttl_minutes * 60,
        httponly=False,
        secure=settings.is_production_like,
        samesite="lax",
        path="/",
    )
    return SessionOut(actor=_actor_out(grant.actor), expires_at=grant.expires_at)


@router.post("/logout", status_code=204, summary="End the current session")
def logout(
    request: Request,
    response: Response,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
    _csrf: None = Depends(require_csrf),
) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        revoke_session_token(session, token, actor_id=actor.id if actor else None)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=ActorOut, summary="Current actor")
def me(actor: Actor = Depends(get_actor)) -> ActorOut:
    return _actor_out(actor)
