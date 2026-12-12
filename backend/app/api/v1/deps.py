"""Request dependencies.

The optional actor dependency returns None for anonymous visitors. It never
raises: anonymous access is legitimate for public reads, and the services
apply the licence gate.
"""

from __future__ import annotations

import secrets

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.db.session import get_session
from app.modules.iam.policy import Actor
from app.modules.iam.service import resolve_session

SESSION_COOKIE = "terramap_session"
CSRF_COOKIE = "terramap_csrf"
CSRF_HEADER = "X-CSRF-Token"


def require_csrf(request: Request) -> None:
    """Double-submit CSRF check for state-changing requests.

    The token is a random value in a cookie the script can read, so a cross-site
    form cannot send the matching header. The value carries no authority: it is
    not the session token.
    """
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get(CSRF_HEADER)
    if not cookie or not header or not secrets.compare_digest(cookie, header):
        raise AppError(
            code=ErrorCode.CSRF_FAILED,
            message="csrf token missing or invalid",
            status=403,
        )


def get_optional_actor(
    request: Request, session: Session = Depends(get_session)
) -> Actor | None:
    token = request.cookies.get(SESSION_COOKIE)
    if token is None:
        header = request.headers.get("Authorization", "")
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
    if not token:
        return None
    return resolve_session(session, token)


def get_actor(actor: Actor | None = Depends(get_optional_actor)) -> Actor:
    """Required actor. Raises 401 with a stable code when absent."""
    if actor is None:
        raise AppError(
            code=ErrorCode.UNAUTHENTICATED, message="authentication required", status=401
        )
    return actor
