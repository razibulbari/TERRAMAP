"""Storage abstraction and adapters."""

from app.modules.storage.base import (
    Capabilities,
    ImmutableObjectError,
    KeyInvalidError,
    ObjectExistsError,
    ObjectMetadata,
    ObjectNotFoundError,
    StorageBackend,
    StorageError,
    validate_key,
)
from app.modules.storage.filesystem import FilesystemStorage

__all__ = [
    "Capabilities",
    "FilesystemStorage",
    "ImmutableObjectError",
    "KeyInvalidError",
    "ObjectExistsError",
    "ObjectMetadata",
    "ObjectNotFoundError",
    "StorageBackend",
    "StorageError",
    "validate_key",
]
