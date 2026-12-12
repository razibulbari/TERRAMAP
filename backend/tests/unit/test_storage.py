from __future__ import annotations

import pytest

from app.modules.storage.base import (
    ImmutableObjectError,
    KeyInvalidError,
    ObjectExistsError,
    ObjectNotFoundError,
    validate_key,
)
from app.modules.storage.filesystem import FilesystemStorage


@pytest.fixture()
def storage(tmp_path):
    return FilesystemStorage(tmp_path)


@pytest.mark.parametrize(
    "key",
    [
        "bronze/../etc/passwd",
        "bronze/a/../../x",
        "/bronze/file",
        "bronze\\file",
        "unknown/file",
        "bronze/",
        "bronze//file",
        "",
        "bronze/" + "a" * 700,
    ],
)
def test_illegal_keys_are_rejected(key):
    with pytest.raises(KeyInvalidError):
        validate_key(key)


def test_legal_key_is_accepted():
    assert validate_key("bronze/dataset-1/file.zip") == "bronze/dataset-1/file.zip"


def test_put_and_read_round_trip(storage):
    meta = storage.put("bronze/v1/file.bin", b"abcdefghij")
    assert meta.size == 10
    assert len(meta.sha256) == 64
    assert storage.read("bronze/v1/file.bin") == b"abcdefghij"


def test_range_read(storage):
    storage.put("tiles/v1/a.pmtiles", b"0123456789")
    assert storage.read_range("tiles/v1/a.pmtiles", 2, 5) == b"234"


def test_bronze_is_write_once(storage):
    storage.put("bronze/v1/file.bin", b"one")
    with pytest.raises(ObjectExistsError):
        storage.put("bronze/v1/file.bin", b"two")
    assert storage.read("bronze/v1/file.bin") == b"one"


def test_bronze_cannot_be_deleted(storage):
    storage.put("bronze/v1/file.bin", b"one")
    with pytest.raises(ImmutableObjectError):
        storage.delete("bronze/v1/file.bin")
    assert storage.head("bronze/v1/file.bin") is not None


def test_cache_can_be_deleted(storage):
    storage.put("cache/x/y.png", b"tile")
    storage.delete("cache/x/y.png")
    assert storage.head("cache/x/y.png") is None


def test_missing_object_raises(storage):
    with pytest.raises(ObjectNotFoundError):
        storage.read("bronze/missing.bin")


def test_range_self_test_passes(storage):
    assert storage.verify_range_support() is True
    assert storage.head("cache/_selftest/range.bin") is None


def test_capabilities_declare_range_support(storage):
    capabilities = storage.capabilities()
    assert capabilities.supports_range is True
    assert capabilities.supports_signed_url is False
