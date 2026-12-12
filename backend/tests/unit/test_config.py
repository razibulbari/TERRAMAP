from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import PLACEHOLDER_SECRET, Settings

GOOD_SECRET = "a" * 40


def _base(**overrides) -> dict:
    data = {
        "environment": "local",
        "session_secret": GOOD_SECRET,
        "database_url": "postgresql+psycopg://u:p@127.0.0.1:5432/db",
    }
    data.update(overrides)
    return data


def test_local_settings_accept_a_secret_of_minimum_length():
    settings = Settings(**_base())
    assert settings.environment == "local"
    assert settings.cors_origin_list == ["http://127.0.0.1:5173", "http://localhost:5173"]


def test_short_secret_is_rejected_even_locally():
    with pytest.raises(ValidationError, match="too short"):
        Settings(**_base(session_secret="short"))


def test_production_rejects_the_placeholder_secret():
    with pytest.raises(ValidationError, match="must be set outside"):
        Settings(**_base(environment="production", session_secret=PLACEHOLDER_SECRET))


def test_production_rejects_debug():
    with pytest.raises(ValidationError, match="DEBUG must be false"):
        Settings(**_base(environment="production", debug=True))


def test_production_rejects_bootstrap():
    with pytest.raises(ValidationError, match="BOOTSTRAP_ENABLED"):
        Settings(**_base(environment="production", bootstrap_enabled=True))


def test_unknown_setting_is_rejected():
    with pytest.raises(ValidationError):
        Settings(**_base(), unknown_field="x")


def test_describe_redacts_database_password():
    settings = Settings(**_base(database_url="postgresql+psycopg://terramap:secret@db:5432/tm"))
    described = settings.describe()
    assert "secret" not in str(described["database_url"])
    assert described["database_url"].endswith("db:5432/tm")


def test_cache_limits_must_be_positive():
    with pytest.raises(ValidationError):
        Settings(**_base(cache_max_bytes=0))
