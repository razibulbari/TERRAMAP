"""Storage backend selection.

Only filesystem is implemented in Mission 003. The s3 and minio names are
reserved so configuration can be written now and wired later.
"""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.core.errors import ConfigurationError
from app.modules.storage.base import StorageBackend
from app.modules.storage.filesystem import FilesystemStorage


@lru_cache(maxsize=1)
def get_storage() -> StorageBackend:
    settings = get_settings()
    if settings.storage_backend == "filesystem":
        return FilesystemStorage(settings.storage_root)
    raise ConfigurationError(
        f"storage backend '{settings.storage_backend}' is not implemented in this release; "
        "the interface exists but only 'filesystem' is available"
    )


def reset_storage_cache() -> None:
    get_storage.cache_clear()
