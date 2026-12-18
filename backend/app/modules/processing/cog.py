"""Cloud Optimized GeoTIFF writing with internal overviews (Mission 022).

This module writes a classic little-endian GeoTIFF with the COG layout:

- tiled storage (default 256 x 256);
- DEFLATE compression per tile;
- internal overviews in the IFD chain, each marked NewSubfileType = 1;
- every image file directory and every tag value before the first tile byte.

It is a reference implementation for synthetic and modest rasters. The input
array is held in memory and tiles are compressed in memory, so a caller must
keep the input within its memory budget; `CogSpec.max_bytes` refuses a larger
request with `COG_MEMORY_LIMIT` instead of silently exhausting memory. Streaming
tile-by-tile COG generation for very large assets is evaluated in the mission
document and deferred.

Overview resampling is explicit:

- ``nearest``: top-left sample of each 2x2 block; exact values are preserved.
- ``mode``: most frequent valid value in each 2x2 block; ties resolve to the
  smallest value. Suitable for categorical rasters.
- ``average``: mean of valid values; refused unless the data is floating point
  and ``continuous`` is true. Never used for categorical data.

Compliance is validated by independent readers in the tests (tifffile, and
rio-cogeo in the dedicated interoperability script); the module itself never
claims a file is a valid COG without that evidence.
"""

from __future__ import annotations

import hashlib
import math
import struct
import zlib
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.modules.processing.writer import SUPPORTED_DTYPES, WriterError

OVERVIEW_METHODS = ("nearest", "mode", "average")
COMPRESSION_DEFLATE = 8


class CogError(WriterError):
    """The COG writer refuses the requested output."""


@dataclass(frozen=True, slots=True)
class CogSpec:
    width: int
    height: int
    bands: int
    dtype: str
    srid: int
    origin: tuple[float, float]
    pixel_size: tuple[float, float]
    nodata: float | None = None
    tile_size: int = 256
    overview_method: str = "nearest"
    continuous: bool = False
    max_bytes: int = 512 * 1024 * 1024

    def __post_init__(self) -> None:
        if self.dtype not in SUPPORTED_DTYPES:
            raise CogError(f"the COG writer cannot store {self.dtype}")
        if self.width <= 0 or self.height <= 0:
            raise CogError("the output has no pixels")
        if not 1 <= self.bands <= 4:
            raise CogError("the COG writer supports 1 to 4 bands")
        if self.tile_size < 16 or self.tile_size > 4096 or self.tile_size % 16:
            raise CogError("tile_size must be a multiple of 16 between 16 and 4096")
        if self.srid is None or self.srid <= 0:
            raise CogError("the output needs a declared EPSG code")
        if self.overview_method not in OVERVIEW_METHODS:
            raise CogError(
                f"unknown overview method {self.overview_method!r}; use one of "
                + ", ".join(OVERVIEW_METHODS)
            )
        if self.overview_method == "average":
            if not self.dtype.startswith("float"):
                raise CogError("average overviews need a floating-point sample type")
            if not self.continuous:
                raise CogError(
                    "average overviews require continuous=true; categorical data is never averaged"
                )
        if self.pixel_size[0] <= 0 or self.pixel_size[1] == 0:
            raise CogError("pixel_size must have a positive x size and a non-zero y size")
        if self.width * self.height * self.bands * int(np.dtype(self.dtype).itemsize) > self.max_bytes:
            raise CogError(
                "COG_MEMORY_LIMIT: the raster exceeds the configured in-memory COG limit",
                [{"field": "raster", "message": f"limit {self.max_bytes} bytes"}],
            )

    @property
    def dtype_np(self) -> np.dtype:
        return np.dtype(self.dtype)


def _overview_dims(width: int, height: int) -> list[tuple[int, int]]:
    levels: list[tuple[int, int]] = []
    current_w, current_h = width, height
    while max(current_w, current_h) > 1:
        current_w = max(1, math.ceil(current_w / 2))
        current_h = max(1, math.ceil(current_h / 2))
        levels.append((current_w, current_h))
    return levels


def _valid_mask(data: np.ndarray, nodata: float | None) -> np.ndarray:
    valid = np.ones(data.shape, dtype=bool)
    if np.issubdtype(data.dtype, np.floating):
        valid &= ~np.isnan(data)
    if nodata is not None and not (isinstance(nodata, float) and np.isnan(nodata)):
        valid &= data != nodata
    return valid


def _downsample(
    data: np.ndarray, method: str, nodata: float | None
) -> np.ndarray:
    """Reduce a (rows, cols, bands) array by a factor of two."""
    rows, cols, bands = data.shape
    next_rows = max(1, math.ceil(rows / 2))
    next_cols = max(1, math.ceil(cols / 2))
    padded = np.empty((next_rows * 2, next_cols * 2, bands), dtype=data.dtype)
    if nodata is not None and not (isinstance(nodata, float) and np.isnan(nodata)):
        fill = data.dtype.type(nodata)
    elif np.issubdtype(data.dtype, np.floating):
        fill = data.dtype.type(np.nan)
    else:
        fill = data.dtype.type(0)
    padded[:] = fill
    padded[:rows, :cols, :] = data
    geometry_valid = np.zeros((next_rows * 2, next_cols * 2), dtype=bool)
    geometry_valid[:rows, :cols] = True
    geometry_valid = (
        geometry_valid.reshape(next_rows, 2, next_cols, 2)
        .transpose(0, 2, 1, 3)
        .reshape(next_rows, next_cols, 4)
    )
    blocks = padded.reshape(next_rows, 2, next_cols, 2, bands).transpose(0, 2, 1, 3, 4)
    blocks = blocks.reshape(next_rows, next_cols, 4, bands)
    if method == "nearest":
        return blocks[:, :, 0, :].copy()
    if method == "mode":
        result = np.empty((next_rows, next_cols, bands), dtype=data.dtype)
        for r in range(next_rows):
            for c in range(next_cols):
                for band in range(bands):
                    values = blocks[r, c, :, band]
                    keep = geometry_valid[r, c] & _valid_mask(values, nodata)
                    values = values[keep]
                    if values.size == 0:
                        result[r, c, band] = fill
                    else:
                        uniques, counts = np.unique(values, return_counts=True)
                        result[r, c, band] = uniques[int(np.argmax(counts))]
        return result
    # average (validated float + continuous)
    values = blocks.astype(np.float64)
    valid = geometry_valid[:, :, :, np.newaxis] & _valid_mask(blocks, nodata)
    counts = valid.sum(axis=2)
    totals = np.where(valid, values, 0.0).sum(axis=2)
    result = np.full((next_rows, next_cols, bands), fill, dtype=data.dtype)
    ok = counts > 0
    result[ok] = (totals[ok] / counts[ok]).astype(data.dtype)
    return result


def _overview_levels(
    data: np.ndarray, method: str, nodata: float | None
) -> list[np.ndarray]:
    rows, cols = data.shape[:2]
    levels: list[np.ndarray] = []
    current = data
    for _width, _height in _overview_dims(cols, rows):
        current = _downsample(current, method, nodata)
        levels.append(current)
    return levels


def _geokeys(srid: int) -> tuple[int, ...]:
    try:
        from pyproj import CRS

        crs = CRS.from_epsg(int(srid))
        geographic = bool(crs.is_geographic)
    except Exception:  # noqa: BLE001 - fall back to projected declaration
        geographic = False
    model_type = 2 if geographic else 1
    crs_key = 2048 if geographic else 3072
    unit_key = 2054 if geographic else 3076
    unit_value = 9122 if geographic else 9001  # degree (text) vs metre
    return (
        1, 1, 0, 4,
        1024, 0, 1, model_type,
        1025, 0, 1, 1,
        crs_key, 0, 1, int(srid),
        unit_key, 0, 1, unit_value,
    )


def _pack(kind: int, values: tuple[Any, ...]) -> bytes:
    if kind == 2:  # ASCII
        raw = str(values[0]).encode("ascii")
        return raw if raw.endswith(b"\x00") else raw + b"\x00"
    code = {3: "H", 4: "I", 12: "d"}[kind]
    return struct.pack("<" + code * len(values), *values)


def _encode_level(
    data: np.ndarray,
    tile_size: int,
    nodata: float | None,
) -> list[bytes]:
    rows, cols, bands = data.shape
    fill = np.array(
        nodata if nodata is not None else 0, dtype=data.dtype
    ) if nodata is not None else data.dtype.type(0)
    if np.issubdtype(data.dtype, np.floating) and nodata is not None and np.isnan(nodata):
        fill = data.dtype.type(np.nan)
    tiles: list[bytes] = []
    for tile_row in range(0, rows, tile_size):
        for tile_col in range(0, cols, tile_size):
            tile = np.full((tile_size, tile_size, bands), fill, dtype=data.dtype)
            source = data[
                tile_row : min(tile_row + tile_size, rows),
                tile_col : min(tile_col + tile_size, cols),
                :,
            ]
            tile[: source.shape[0], : source.shape[1], :] = source
            raw = np.ascontiguousarray(tile, dtype="<" + np.dtype(data.dtype).str[1:]).tobytes()
            tiles.append(zlib.compress(raw, 6))
    return tiles


def _level_entries(
    *,
    width: int,
    height: int,
    bands: int,
    dtype: str,
    srid: int,
    origin: tuple[float, float],
    pixel_size: tuple[float, float],
    nodata: float | None,
    tile_size: int,
    tile_offsets: tuple[int, ...],
    tile_counts: tuple[int, ...],
    overview: bool,
) -> list[tuple[int, int, tuple[Any, ...]]]:
    bits, sample_format = SUPPORTED_DTYPES[dtype]
    entries: list[tuple[int, int, tuple[Any, ...]]] = []
    if overview:
        entries.append((254, 4, (1,)))
    entries.extend(
        [
            (256, 4, (width,)),
            (257, 4, (height,)),
            (258, 3, (bits,) * bands),
            (259, 3, (COMPRESSION_DEFLATE,)),
            (262, 3, (1,)),
            (277, 3, (bands,)),
            (284, 3, (1,)),
            (322, 4, (tile_size,)),
            (323, 4, (tile_size,)),
            (324, 4, tile_offsets),
            (325, 4, tile_counts),
            (339, 3, (sample_format,) * bands),
            (33550, 12, (float(pixel_size[0]), abs(float(pixel_size[1])), 0.0)),
            (33922, 12, (0.0, 0.0, 0.0, float(origin[0]), float(origin[1]), 0.0)),
            (34735, 3, _geokeys(srid)),
        ]
    )
    if nodata is not None:
        entries.append((42113, 2, (repr(float(nodata)),)))
    entries.sort(key=lambda item: item[0])
    return entries


def _build_metadata(
    level_specs: list[dict[str, Any]],
    *,
    start_offset: int = 8,
) -> bytes:
    """Serialise all IFDs and tag payloads, chained with next-IFD pointers.

    Byte layout: IFD 0, its overflow payloads, IFD 1, its payloads, ... and so
    on. Every directory pointer and payload offset is absolute in the file.
    """
    directories: list[bytearray] = []
    overflow_sets: list[list[tuple[int, bytes]]] = []
    for spec in level_specs:
        entries = spec["entries"]
        directory = bytearray()
        directory += struct.pack("<H", len(entries))
        overflow: list[tuple[int, bytes]] = []
        for tag, kind, values in entries:
            payload = _pack(kind, values)
            count = len(values) if kind != 2 else len(payload)
            if len(payload) <= 4:
                directory += struct.pack("<HHI", tag, kind, count) + payload.ljust(4, b"\x00")
            else:
                position = len(directory)
                directory += struct.pack("<HHI", tag, kind, count) + b"\x00\x00\x00\x00"
                overflow.append((position, payload))
        directory += b"\x00\x00\x00\x00"
        directories.append(directory)
        overflow_sets.append(overflow)

    out = bytearray()
    for index, directory in enumerate(directories):
        if (start_offset + len(out)) % 2:
            out += b"\x00"
        ifd_offset = start_offset + len(out)
        payload_cursor = ifd_offset + len(directory)
        placements: list[tuple[int, int, bytes]] = []
        for position, payload in overflow_sets[index]:
            if payload_cursor % 2:
                payload_cursor += 1
            placements.append((position, payload_cursor, payload))
            payload_cursor += len(payload)
        next_offset = 0 if index + 1 == len(directories) else payload_cursor + (payload_cursor % 2)
        patched = bytearray(directory)
        for position, offset, _payload in placements:
            struct.pack_into("<I", patched, position + 8, offset)
        struct.pack_into("<I", patched, len(patched) - 4, next_offset)
        out += bytes(patched)
        for _position, offset, payload in placements:
            gap = offset - (start_offset + len(out))
            if gap > 0:
                out += b"\x00" * gap
            elif gap < 0:  # pragma: no cover - layout guard
                raise CogError("internal metadata overlap")
            out += payload
        if next_offset:
            gap = next_offset - (start_offset + len(out))
            if gap > 0:
                out += b"\x00" * gap
    return bytes(out)


def _assemble(
    data_by_level: list[tuple[dict[str, Any], list[bytes]]],
    *,
    tile_size: int,
    srid: int,
    origin: tuple[float, float],
    pixel_size: tuple[float, float],
    dtype: str,
    bands: int,
    nodata: float | None,
) -> bytes:
    level_specs: list[dict[str, Any]] = []
    for index, (shape, tiles) in enumerate(data_by_level):
        rows, cols = shape["height"], shape["width"]
        level_specs.append(
            {
                "width": cols,
                "height": rows,
                "tile_counts": tuple(len(tile) for tile in tiles),
                "tiles": tiles,
                "overview": index > 0,
            }
        )
    placeholder_entries = []
    for spec in level_specs:
        zero_offsets = (0,) * len(spec["tiles"])
        placeholder_entries.append(
            {
                "entries": _level_entries(
                    width=spec["width"],
                    height=spec["height"],
                    bands=bands,
                    dtype=dtype,
                    srid=srid,
                    origin=origin,
                    pixel_size=pixel_size,
                    nodata=nodata,
                    tile_size=tile_size,
                    tile_offsets=zero_offsets,
                    tile_counts=spec["tile_counts"],
                    overview=spec["overview"],
                )
            }
        )
    metadata_length = len(_build_metadata(placeholder_entries))
    data_start = 8 + metadata_length
    if data_start % 2:
        data_start += 1

    # COG layout: tile data is stored with the smallest overview first and the
    # full-resolution image last, so range readers reach overviews quickly and
    # the block offsets increase from the deepest overview to the main level.
    level_offsets: list[tuple[int, ...]] = [tuple() for _ in level_specs]
    cursor = data_start
    for index in range(len(level_specs) - 1, -1, -1):
        spec = level_specs[index]
        offsets: list[int] = []
        for tile in spec["tiles"]:
            offsets.append(cursor)
            cursor += len(tile)
        level_offsets[index] = tuple(offsets)

    final_entries = []
    for spec, offsets in zip(level_specs, level_offsets):
        final_entries.append(
            {
                "entries": _level_entries(
                    width=spec["width"],
                    height=spec["height"],
                    bands=bands,
                    dtype=dtype,
                    srid=srid,
                    origin=origin,
                    pixel_size=pixel_size,
                    nodata=nodata,
                    tile_size=tile_size,
                    tile_offsets=offsets,
                    tile_counts=spec["tile_counts"],
                    overview=spec["overview"],
                )
            }
        )
    metadata = _build_metadata(final_entries)
    if len(metadata) != metadata_length:
        raise CogError("internal metadata layout changed between passes")
    padding = b"\x00" * (data_start - 8 - len(metadata))
    body = bytearray()
    body += b"II" + struct.pack("<HI", 42, 8)
    body += metadata
    body += padding
    for index in range(len(level_specs) - 1, -1, -1):
        for tile in level_specs[index]["tiles"]:
            body += tile
    return bytes(body)


def write_cog(
    data: np.ndarray,
    spec: CogSpec,
    *,
    overview_method: str | None = None,
) -> bytes:
    """Write a tiled DEFLATE GeoTIFF with internal overviews. Returns bytes."""
    method = overview_method or spec.overview_method
    if method != spec.overview_method:
        # Re-validate the override with the same rules as the spec.
        if method not in OVERVIEW_METHODS:
            raise CogError(f"unknown overview method {method!r}")
        if method == "average" and (
            not spec.dtype.startswith("float") or not spec.continuous
        ):
            raise CogError(
                "average overviews need a floating-point sample type and continuous=true"
            )
    array = np.asarray(data)
    if array.ndim == 2:
        array = array[:, :, np.newaxis]
    if array.shape != (spec.height, spec.width, spec.bands):
        raise CogError(
            f"expected an array of shape {(spec.height, spec.width, spec.bands)}, got {array.shape}"
        )
    if str(array.dtype) != spec.dtype:
        raise CogError(f"data dtype {array.dtype} does not match spec dtype {spec.dtype}")

    prepared = [array]
    current = array
    for _width, _height in _overview_dims(spec.width, spec.height):
        current = _downsample(current, method, spec.nodata)
        prepared.append(current)

    encoded: list[tuple[dict[str, Any], list[bytes]]] = []
    for level_data in prepared:
        rows, cols = level_data.shape[0], level_data.shape[1]
        encoded.append(
            (
                {"width": cols, "height": rows},
                _encode_level(level_data, spec.tile_size, spec.nodata),
            )
        )
    return _assemble(
        encoded,
        tile_size=spec.tile_size,
        srid=spec.srid,
        origin=spec.origin,
        pixel_size=spec.pixel_size,
        dtype=spec.dtype,
        bands=spec.bands,
        nodata=spec.nodata,
    )


def cog_summary(payload: bytes, spec: CogSpec) -> dict[str, Any]:
    """Describe what was written. Not a compliance verdict by itself."""
    return {
        "width": spec.width,
        "height": spec.height,
        "bands": spec.bands,
        "dtype": spec.dtype,
        "srid": spec.srid,
        "tile_size": spec.tile_size,
        "compression": "DEFLATE",
        "overview_method": spec.overview_method,
        "overview_levels": _overview_dims(spec.width, spec.height),
        "size_bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


__all__ = [
    "CogError",
    "CogSpec",
    "OVERVIEW_METHODS",
    "cog_summary",
    "write_cog",
]
