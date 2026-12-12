"""Storage backend contract (ADR-003).

Rules:
- Keys are opaque strings. No method accepts a filesystem path.
- Byte range is a required capability, not an optional one.
- bronze/ is write-once. cache/ is the only namespace that eviction may touch.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import BinaryIO

NAMESPACES = ("bronze", "silver", "derived", "tiles", "stac", "logs", "cache")
EVICTABLE_NAMESPACES = ("cache",)
MAX_KEY_LENGTH = 600
_ALLOWED_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/")


class StorageError(Exception):
    """Base class for storage faults."""


class KeyInvalidError(StorageError):
    """The key is not a legal storage key."""


class ObjectExistsError(StorageError):
    """A write-once object already exists."""


class ObjectNotFoundError(StorageError):
    """The key does not exist."""


class ImmutableObjectError(StorageError):
    """The operation would modify or remove a preserved object."""


@dataclass(frozen=True, slots=True)
class Capabilities:
    supports_range: bool
    supports_signed_url: bool


@dataclass(frozen=True, slots=True)
class ObjectMetadata:
    key: str
    size: int
    sha256: str
    content_type: str | None = None


def validate_key(key: str) -> str:
    """Return the key if it is legal, else raise. Never normalises silently."""
    if not key or len(key) > MAX_KEY_LENGTH:
        raise KeyInvalidError("key must be 1..600 characters")
    if key.startswith("/") or "\\" in key:
        raise KeyInvalidError("key must not start with '/' or contain '\\'")
    if any(char not in _ALLOWED_CHARS for char in key):
        raise KeyInvalidError("key contains a character outside the allowed set")
    segments = key.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        raise KeyInvalidError("key must not contain empty, '.' or '..' segments")
    if len(segments) < 2:
        raise KeyInvalidError("key must include a namespace, for example bronze/<id>/file.zip")
    if segments[0] not in NAMESPACES:
        raise KeyInvalidError(f"unknown namespace '{segments[0]}'")
    return key


def namespace_of(key: str) -> str:
    return validate_key(key).split("/", 1)[0]


class StorageBackend(ABC):
    """All application storage access goes through this interface."""

    @abstractmethod
    def capabilities(self) -> Capabilities: ...

    @abstractmethod
    def put(self, key: str, data: bytes | BinaryIO, *, content_type: str | None = None) -> ObjectMetadata:
        """Write an object. bronze/ writes are refused if the key already exists."""

    @abstractmethod
    def get(self, key: str) -> BinaryIO:
        """Open an object for reading."""

    @abstractmethod
    def read(self, key: str) -> bytes:
        """Read a whole object."""

    @abstractmethod
    def read_range(self, key: str, start: int, end: int) -> bytes:
        """Read bytes in [start, end). End is exclusive."""

    @abstractmethod
    def head(self, key: str) -> ObjectMetadata | None:
        """Return metadata, or None when the key is absent."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete an object. Refused for bronze/."""

    @abstractmethod
    def verify_range_support(self) -> bool:
        """Self-test used at startup. False means the adapter is defective."""
