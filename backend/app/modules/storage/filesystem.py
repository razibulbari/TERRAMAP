"""Filesystem storage adapter. The default for local development and the MVP."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import BinaryIO

from app.modules.storage.base import (
    Capabilities,
    ImmutableObjectError,
    KeyInvalidError,
    ObjectExistsError,
    ObjectMetadata,
    ObjectNotFoundError,
    StorageBackend,
    validate_key,
)

CHUNK = 1024 * 1024


class FilesystemStorage(StorageBackend):
    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).expanduser().resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        for namespace in ("bronze", "silver", "derived", "tiles", "stac", "logs", "cache"):
            (self._root / namespace).mkdir(exist_ok=True)

    @property
    def root(self) -> Path:
        """Exposed for tests and operations only. Services must not use it."""
        return self._root

    def capabilities(self) -> Capabilities:
        return Capabilities(supports_range=True, supports_signed_url=False)

    def _path(self, key: str) -> Path:
        validate_key(key)
        candidate = (self._root / key).resolve()
        # Defence in depth: the resolved path must stay inside the root.
        if self._root not in candidate.parents and candidate != self._root:
            raise KeyInvalidError("resolved path escapes the storage root")
        return candidate

    def _write_atomic(self, path: Path, data: bytes | BinaryIO) -> tuple[int, str]:
        path.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        handle, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
        try:
            with os.fdopen(handle, "wb") as sink:
                if isinstance(data, bytes):
                    sink.write(data)
                    digest.update(data)
                    size = len(data)
                else:
                    while True:
                        chunk = data.read(CHUNK)
                        if not chunk:
                            break
                        sink.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
            os.replace(temp_name, path)
        except Exception:
            Path(temp_name).unlink(missing_ok=True)
            raise
        return size, digest.hexdigest()

    def put(self, key: str, data: bytes | BinaryIO, *, content_type: str | None = None) -> ObjectMetadata:
        path = self._path(key)
        if key.startswith("bronze/") and path.exists():
            raise ObjectExistsError(f"bronze object already exists: {key}")
        size, checksum = self._write_atomic(path, data)
        return ObjectMetadata(key=key, size=size, sha256=checksum, content_type=content_type)

    def get(self, key: str) -> BinaryIO:
        path = self._path(key)
        if not path.is_file():
            raise ObjectNotFoundError(key)
        return path.open("rb")

    def read(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise ObjectNotFoundError(key)
        return path.read_bytes()

    def read_range(self, key: str, start: int, end: int) -> bytes:
        if start < 0 or end < start:
            raise ValueError("invalid byte range")
        path = self._path(key)
        if not path.is_file():
            raise ObjectNotFoundError(key)
        with path.open("rb") as handle:
            handle.seek(start)
            return handle.read(end - start)

    def head(self, key: str) -> ObjectMetadata | None:
        path = self._path(key)
        if not path.is_file():
            return None
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(CHUNK):
                digest.update(chunk)
        return ObjectMetadata(key=key, size=path.stat().st_size, sha256=digest.hexdigest())

    def delete(self, key: str) -> None:
        if key.startswith("bronze/"):
            raise ImmutableObjectError("bronze objects cannot be deleted")
        path = self._path(key)
        if not path.is_file():
            raise ObjectNotFoundError(key)
        path.unlink()

    def verify_range_support(self) -> bool:
        key = "cache/_selftest/range.bin"
        payload = b"terramap-range-selftest-0123456789"
        try:
            self.put(key, payload)
            middle = self.read_range(key, 5, 12)
            return middle == payload[5:12]
        except Exception:
            return False
        finally:
            try:
                self.delete(key)
            except Exception:
                pass
