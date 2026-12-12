"""Opaque cursor pagination.

A cursor is base64url JSON holding the last row's sort key and id. Clients
must treat it as opaque. An unreadable cursor is a client error, not a
silent restart.
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any

from app.core.errors import ValidationError

MAX_CURSOR_LENGTH = 512


def encode_cursor(values: dict[str, Any]) -> str:
    payload = json.dumps(values, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    if len(raw) > MAX_CURSOR_LENGTH:
        raise ValidationError("cursor is too long")
    padded = raw + "=" * (-len(raw) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValidationError("cursor is not valid") from exc
    if not isinstance(payload, dict):
        raise ValidationError("cursor is not valid")
    return payload
