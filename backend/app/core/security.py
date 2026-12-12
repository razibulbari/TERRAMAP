"""Password hashing and opaque session tokens.

Argon2id is used because ADR-004 fixes it. No reversible storage.
Session tokens are random; only their SHA-256 digest is stored.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4, hash_len=32, salt_len=16)

SESSION_TOKEN_BYTES = 32


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("password must not be empty")
    return _hasher.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        return _hasher.verify(stored_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


def new_session_token() -> tuple[str, str]:
    """Return (token shown once to the client, digest stored in the database)."""
    token = secrets.token_urlsafe(SESSION_TOKEN_BYTES)
    return token, digest_token(token)


def digest_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def validate_password_strength(password: str, min_length: int = 12) -> list[str]:
    """Return a list of human-readable problems. Empty list means acceptable."""
    problems: list[str] = []
    if len(password) < min_length:
        problems.append(f"password must be at least {min_length} characters")
    if password.isalpha() or password.isdigit():
        problems.append("password must mix letters with digits or symbols")
    return problems
