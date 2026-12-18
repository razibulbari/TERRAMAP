"""Minimal RGBA PNG encoder for raster tiles (Mission 023).

The application does not depend on Pillow or GDAL. Tiles are 256 x 256 RGBA
images, so a small standards-compliant encoder built on ``zlib`` is enough.
The output is an 8-bit truecolour-with-alpha PNG (colour type 6), filter 0.
"""

from __future__ import annotations

import struct
import zlib
from typing import Any

import numpy as np


def _chunk(kind: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def encode_rgba(pixels: np.ndarray) -> bytes:
    """Encode a (height, width, 4) uint8 array as a PNG document."""
    array = np.asarray(pixels)
    if array.dtype != np.uint8:
        raise ValueError("PNG tiles must be uint8")
    if array.ndim != 3 or array.shape[2] != 4:
        raise ValueError("PNG tiles must be RGBA with four channels")
    height, width = int(array.shape[0]), int(array.shape[1])
    if height <= 0 or width <= 0:
        raise ValueError("PNG tiles must have positive dimensions")
    rows = [b"\x00" + array[row].tobytes() for row in range(height)]
    compressed = zlib.compress(b"".join(rows), level=6)
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", compressed)
        + _chunk(b"IEND", b"")
    )


def decode_rgba(payload: bytes) -> tuple[np.ndarray, dict[str, Any]]:
    """Decode the encoder's own simple PNG output (used by tests)."""
    if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG")
    offset = 8
    width = height = 0
    idat = bytearray()
    while offset + 8 <= len(payload):
        (length,) = struct.unpack_from(">I", payload, offset)
        kind = payload[offset + 4 : offset + 8]
        data = payload[offset + 8 : offset + 8 + length]
        offset += 12 + length
        if kind == b"IHDR":
            width, height, depth, colour, compression, filter_method, interlace = struct.unpack(
                ">IIBBBBB", data
            )
            if (depth, colour, compression, filter_method, interlace) != (8, 6, 0, 0, 0):
                raise ValueError("unsupported PNG header")
        elif kind == b"IDAT":
            idat.extend(data)
        elif kind == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = width * 4 + 1
    if len(raw) != stride * height:
        raise ValueError("PNG data size does not match its header")
    rows = []
    for row in range(height):
        start = row * stride
        if raw[start] != 0:
            raise ValueError("unsupported PNG filter")
        rows.append(np.frombuffer(raw, dtype=np.uint8, count=width * 4, offset=start + 1))
    array = np.stack(rows).reshape(height, width, 4).copy()
    return array, {"width": width, "height": height, "bit_depth": 8, "colour_type": 6}


__all__ = ["decode_rgba", "encode_rgba"]
