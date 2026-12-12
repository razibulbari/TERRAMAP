from __future__ import annotations

import pytest

from app.core.security import (
    digest_token,
    hash_password,
    new_session_token,
    validate_password_strength,
    verify_password,
)


def test_password_round_trip():
    stored = hash_password("correct horse battery staple 7")
    assert stored.startswith("$argon2id$")
    assert verify_password("correct horse battery staple 7", stored)


def test_wrong_password_is_rejected():
    stored = hash_password("correct horse battery staple 7")
    assert not verify_password("wrong password", stored)


def test_hashes_are_salted():
    first = hash_password("same password 123")
    second = hash_password("same password 123")
    assert first != second


def test_session_token_digest_is_stable_and_opaque():
    token, digest = new_session_token()
    assert token not in digest
    assert digest_token(token) == digest
    assert len(digest) == 64


def test_empty_password_is_refused():
    with pytest.raises(ValueError):
        hash_password("")


def test_password_strength_rules():
    assert validate_password_strength("short") != []
    assert validate_password_strength("onlylettershere") != []
    assert validate_password_strength("valid password 123") == []
