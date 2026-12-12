"""Test configuration.

Environment is set before the application package reads settings.
"""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("TERRAMAP_ENVIRONMENT", "ci")
os.environ.setdefault("TERRAMAP_SESSION_SECRET", "test-session-secret-0123456789abcdef")
os.environ.setdefault("TERRAMAP_STORAGE_ROOT", tempfile.mkdtemp(prefix="terramap-test-"))

import pytest  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.modules.storage.factory import reset_storage_cache  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_settings():
    get_settings.cache_clear()
    reset_storage_cache()
    yield
    get_settings.cache_clear()
    reset_storage_cache()
