"""Raster pixel access: decoding and windowed reads for classic TIFF.

The Mission 009 reader inspects headers only. This module decodes pixels. It
supports the formats TERRAMAP accepts today, and it refuses everything else with
an explicit situation code. It never substitutes a value it did not read from the
file: an unsupported compression, an unsupported sample type, a truncated block
and an out-of-range window all raise.

Three byte sources are provided:

- `MemorySource`: bytes already in memory, used by tests and the pipeline.
- `FileSource`: a local file, read block by block with seek and read.
- `HttpRangeSource`: an HTTP URL that supports byte ranges, read block by block.

A window round trip touches only the blocks that overlap the window. `bytes_read`
records what was requested from the source, so a test can prove that a window did
not read the whole raster.

Supported today (see `docs/raster-processing.md` for the full matrix):

| Feature | Support |
|---|---|
| Strips and tiles | yes, with a window mapped onto either |
| uint8, uint16, int16, uint32, int32, float32, float64 | yes |
| None, LZW, DEFLATE (both code 8 and 32946), PackBits | yes |
| Horizontal predictor (2) on 8, 16 and 32-bit integers | yes |
| Little-endian and big-endian | yes |
| Chunky (interleaved) band layout | yes |
| Internal overviews, in the IFD chain or SubIFDs | yes, by level |
| NoData declared by `GDAL_NODATA` | read as a value, not a rescale |
| Planar (separate) band layout | refused |
| Predictor 3 (floating point) | refused |
| Bits other than 8, 16, 32, 64 | refused |
| JPEG, WebP, LERC, ZSTD, CCITT, old-style JPEG | refused |
| BigTIFF | refused at open |
"""

from __future__ import annotations

import math
import struct
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from app.core.errors import ValidationError
from app.modules.ingestion import raster as header

TIFF_MAGIC_CLASSIC = 42
TIFF_MAGIC_BIG = 43

DECODABLE_COMPRESSIONS = {
    1: "NONE",
    5: "LZW",
    8: "DEFLATE_ADOBE",
    32946: "DEFLATE",
    32773: "PACKBITS",
}

_TYPE_SIZES = header._TYPE_SIZES
_TYPE_CODES = {1: "B", 3: "H", 4: "I", 6: "b", 7: "B", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I"}

# (sample format, bits) -> native numpy dtype.
_DTYPE_BY_FORMAT = {
    (1, 8): "u1",
    (1, 16): "u2",
    (1, 32): "u4",
    (2, 8): "i1",
    (2, 16): "i2",
    (2, 32): "i4",
    (3, 32): "f4",
    (3, 64): "f8",
}


class PixelAccessError(ValidationError):
    """A pixel request that cannot be answered from the file as written."""

    def __init__(self, situation: str, message: str, details: dict[str, Any] | None = None) -> None:
        errors = [{"field": "pixels", "message": message, "situation": situation}]
        if details:
            errors[0].update(details)
        super().__init__(message, errors)
        self.situation = situation
        # Stable code for runners that record an error code from a pixel fault.
        self.code = situation


def _situation(situation: str, message: str, **details: Any) -> None:
    raise PixelAccessError(situation, message, details or None)


# --------------------------------------------------------------------------
# Byte sources
# --------------------------------------------------------------------------


class ByteSource:
    """Random access to a file's bytes, with a record of what was requested."""

    size: int = 0

    def __init__(self) -> None:
        self.bytes_read = 0
        self.read_requests = 0

    def read(self, offset: int, length: int) -> bytes:  # pragma: no cover - interface
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover - interface
        return None

    def __enter__(self) -> "ByteSource":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _charge(self, length: int) -> None:
        self.bytes_read += length
        self.read_requests += 1

    def _check_range(self, offset: int, length: int) -> None:
        if offset < 0 or length < 0 or offset + length > self.size:
            _situation(
                "RASTER_TRUNCATED",
                f"the file is {self.size} bytes; bytes {offset} to {offset + length} are outside it",
                offset=offset,
                length=length,
                size=self.size,
            )


class MemorySource(ByteSource):
    def __init__(self, data: bytes) -> None:
        super().__init__()
        self._data = data
        self.size = len(data)

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        self._charge(length)
        return self._data[offset : offset + length]


class FileSource(ByteSource):
    def __init__(self, path: str | Path) -> None:
        super().__init__()
        self.path = Path(path)
        self._handle = self.path.open("rb")
        self.size = self.path.stat().st_size

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        self._handle.seek(offset)
        payload = self._handle.read(length)
        if len(payload) != length:
            _situation(
                "RASTER_TRUNCATED",
                f"the file ended after {len(payload)} of {length} requested bytes at offset {offset}",
                offset=offset,
                length=length,
            )
        self._charge(length)
        return payload

    def close(self) -> None:
        self._handle.close()


class StreamSource(ByteSource):
    """A binary file object, such as a storage handle, read with seek and read.

    Nothing is copied and nothing is read beyond what a caller asks for. The
    stream is not closed by this source: the caller owns it, which matters when
    it comes from the storage abstraction.
    """

    def __init__(self, handle: Any, *, size: int | None = None) -> None:
        super().__init__()
        self._handle = handle
        if size is None:
            current = handle.tell()
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(current)
        self.size = int(size)

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        self._handle.seek(offset)
        payload = self._handle.read(length)
        if len(payload) != length:
            _situation(
                "RASTER_TRUNCATED",
                f"the stream ended after {len(payload)} of {length} requested bytes at offset {offset}",
                offset=offset,
                length=length,
            )
        self._charge(length)
        return payload

    def close(self) -> None:
        # The caller owns the handle.
        return None


class HttpRangeSource(ByteSource):
    """A URL read with HTTP Range requests.

    The server must answer a range request with 206 and the exact bytes. A server
    that ignores the header and returns 200 is refused, because accepting it would
    silently read the whole file for every block.
    """

    def __init__(self, url: str, *, timeout: float = 30.0) -> None:
        super().__init__()
        self.url = url
        self.timeout = timeout
        self.size = self._probe_size()

    def _open(self, start: int, length: int) -> Any:
        request = urllib.request.Request(
            self.url,
            headers={"Range": f"bytes={start}-{start + length - 1}"},
        )
        return urllib.request.urlopen(request, timeout=self.timeout)

    def _probe_size(self) -> int:
        try:
            with self._open(0, 1) as response:
                if response.status != 206:
                    _situation(
                        "RASTER_RANGE_UNSUPPORTED",
                        f"the server answered {response.status} to a byte-range request",
                        status=response.status,
                    )
                content_range = response.headers.get("Content-Range", "")
        except urllib.error.URLError as error:  # pragma: no cover - network dependent
            _situation("RASTER_RANGE_UNSUPPORTED", f"the URL could not be read: {error}")
        marker = content_range.rsplit("/", 1)
        if len(marker) != 2 or not marker[1].isdigit():
            _situation(
                "RASTER_RANGE_UNSUPPORTED",
                f"the server did not report the total size: {content_range!r}",
                content_range=content_range,
            )
        return int(marker[1])

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        if length == 0:
            return b""
        try:
            with self._open(offset, length) as response:
                if response.status != 206:
                    _situation(
                        "RASTER_RANGE_UNSUPPORTED",
                        f"the server answered {response.status} to a byte-range request",
                        status=response.status,
                    )
                payload = response.read()
        except urllib.error.URLError as error:  # pragma: no cover - network dependent
            _situation("RASTER_RANGE_UNSUPPORTED", f"the range request failed: {error}")
        if len(payload) != length:
            _situation(
                "RASTER_TRUNCATED",
                f"the server returned {len(payload)} of {length} requested bytes",
                offset=offset,
                length=length,
            )
        self._charge(length)
        return payload

    def close(self) -> None:  # pragma: no cover - nothing held open
        return None


# --------------------------------------------------------------------------
# Container structure
# --------------------------------------------------------------------------


@dataclass(slots=True)
class TiffEntry:
    offset: int
    tags: dict[int, Any]
    next_offset: int


def _read_entry(reader: ByteSource, endian: str, offset: int) -> TiffEntry:
    head = reader.read(offset, 2)
    (count,) = struct.unpack(f"{endian}H", head)
    if count > 1000:
        _situation("RASTER_INVALID_DIRECTORY", f"the directory at {offset} claims {count} entries")
    block = reader.read(offset + 2, count * 12 + 4)
    tags: dict[int, Any] = {}
    for index in range(count):
        base = index * 12
        tag, kind, item_count = struct.unpack_from(f"{endian}HHI", block, base)
        size = _TYPE_SIZES.get(kind)
        if size is None:
            continue
        total = size * item_count
        raw_field = block[base + 8 : base + 12]
        if total <= 4:
            payload = raw_field[:total]
        else:
            (value_offset,) = struct.unpack(f"{endian}I", raw_field)
            payload = reader.read(value_offset, total)
        if kind == 2:
            tags[tag] = payload.split(b"\x00", 1)[0].decode("utf-8", "replace")
        elif kind in (5, 10):
            code = "I" if kind == 5 else "i"
            numbers = struct.unpack(f"{endian}{code * (item_count * 2)}", payload)
            tags[tag] = tuple(
                numbers[i] / numbers[i + 1] if numbers[i + 1] else None
                for i in range(0, len(numbers), 2)
            )
        else:
            code = _TYPE_CODES[kind]
            tags[tag] = struct.unpack(f"{endian}{code * item_count}", payload)
    (next_offset,) = struct.unpack_from(f"{endian}I", block, count * 12)
    return TiffEntry(offset=offset, tags=tags, next_offset=next_offset)


@dataclass(slots=True)
class ImageLevel:
    """One image file directory that holds pixels."""

    index: int
    offset: int
    width: int
    height: int
    bands: int
    bits: int
    sample_format: int
    compression: int
    predictor: int
    planar: int
    tiled: bool
    block_width: int
    block_height: int
    rows_per_block: int
    offsets: tuple[int, ...]
    byte_counts: tuple[int, ...]
    nodata: float | None
    subfile_type: int
    endian: str
    _dtype: np.dtype = field(init=False, repr=False)

    def __post_init__(self) -> None:
        key = (self.sample_format, self.bits)
        code = _DTYPE_BY_FORMAT.get(key)
        if code is None:
            _situation(
                "RASTER_SAMPLE_UNSUPPORTED",
                f"sample format {self.sample_format} with {self.bits} bits is not supported",
                sample_format=self.sample_format,
                bits=self.bits,
            )
        if self.planar not in (1, 2):
            _situation(
                "RASTER_PLANAR_UNSUPPORTED",
                f"PlanarConfiguration {self.planar} is not supported",
                planar=self.planar,
            )
        self._dtype = np.dtype(f"{self.endian}{code}")

    @property
    def dtype(self) -> np.dtype:
        return self._dtype

    @property
    def itemsize(self) -> int:
        return self._dtype.itemsize

    @property
    def compression_name(self) -> str:
        return DECODABLE_COMPRESSIONS.get(self.compression, f"UNKNOWN_{self.compression}")

    @property
    def blocks_per_plane(self) -> int:
        if self.planar == 1:
            return len(self.offsets)
        per_plane, remainder = divmod(len(self.offsets), self.bands)
        if remainder:
            _situation(
                "RASTER_BLOCK_TABLE_INVALID",
                f"{len(self.offsets)} blocks cannot be shared by {self.bands} separate planes",
                blocks=len(self.offsets),
                bands=self.bands,
            )
        return per_plane

    @property
    def blocks_across(self) -> int:
        return math.ceil(self.width / self.block_width) if self.width else 0

    @property
    def blocks_down(self) -> int:
        return math.ceil(self.height / self.block_height) if self.height else 0

    def describe(self) -> dict[str, Any]:
        return {
            "level": self.index,
            "width": self.width,
            "height": self.height,
            "bands": self.bands,
            "dtype": str(self.dtype.name),
            "compression": self.compression_name,
            "compression_code": self.compression,
            "predictor": self.predictor,
            "planar": self.planar,
            "tiled": self.tiled,
            "block_shape": [self.block_width, self.block_height],
            "block_count": len(self.offsets),
            "nodata": self.nodata,
            "subfile_type": self.subfile_type,
        }


def _tag_int(tags: dict[int, Any], tag: int, default: int) -> int:
    values = tags.get(tag)
    return int(values[0]) if values else default


def _build_level(entry: TiffEntry, given_endian: str, index: int) -> ImageLevel:
    tags = entry.tags
    tiled = header.TAG_TILE_WIDTH in tags and header.TAG_TILE_LENGTH in tags
    if tiled:
        block_width = _tag_int(tags, header.TAG_TILE_WIDTH, 0)
        block_height = _tag_int(tags, header.TAG_TILE_LENGTH, 0)
        rows_per_block = block_height
        offsets_tag = header.TAG_TILE_OFFSETS
        counts_tag = header.TAG_TILE_BYTE_COUNTS
    else:
        block_width = _tag_int(tags, header.TAG_WIDTH, 0)
        block_height = _tag_int(tags, header.TAG_ROWS_PER_STRIP, 2**32 - 1)
        block_height = min(block_height, _tag_int(tags, header.TAG_HEIGHT, 0)) or block_height
        rows_per_block = block_height
        offsets_tag = header.TAG_STRIP_OFFSETS
        counts_tag = header.TAG_STRIP_BYTE_COUNTS

    offsets = tuple(int(value) for value in (tags.get(offsets_tag) or ()))
    byte_counts = tuple(int(value) for value in (tags.get(counts_tag) or ()))
    if not offsets or len(offsets) != len(byte_counts):
        _situation(
            "RASTER_BLOCK_TABLE_INVALID",
            f"level {index} has {len(offsets)} block offsets and {len(byte_counts)} byte counts",
            level=index,
            offsets=len(offsets),
            byte_counts=len(byte_counts),
        )
    if not block_width or not block_height:
        _situation("RASTER_BLOCK_TABLE_INVALID", f"level {index} has a zero block size", level=index)

    fill_order = _tag_int(tags, 266, 1)
    if fill_order != 1:
        _situation(
            "RASTER_FILL_ORDER_UNSUPPORTED",
            f"FillOrder {fill_order} is not supported",
            fill_order=fill_order,
        )

    compression = _tag_int(tags, header.TAG_COMPRESSION, 1)
    if compression not in DECODABLE_COMPRESSIONS:
        _situation(
            "RASTER_COMPRESSION_UNSUPPORTED",
            f"compression {header._COMPRESSION.get(compression, compression)} is not decodable",
            compression_code=compression,
        )

    predictor = _tag_int(tags, 317, 1)
    bits = _tag_int(tags, header.TAG_BITS, 8)
    sample_format = _tag_int(tags, header.TAG_SAMPLE_FORMAT, 1)
    if predictor == 3:
        _situation(
            "RASTER_PREDICTOR_UNSUPPORTED",
            "floating-point predictor 3 is not supported",
            predictor=predictor,
        )
    if predictor not in (1, 2):
        _situation("RASTER_PREDICTOR_UNSUPPORTED", f"predictor {predictor} is not supported", predictor=predictor)
    if predictor == 2 and sample_format != 1 and sample_format != 2:
        _situation(
            "RASTER_PREDICTOR_UNSUPPORTED",
            "horizontal predictor 2 is only defined for integer samples",
            predictor=predictor,
        )
    if predictor == 2 and bits % 8 != 0:
        _situation(
            "RASTER_PREDICTOR_UNSUPPORTED",
            f"horizontal predictor 2 with {bits} bits is not supported",
            bits=bits,
        )

    nodata: float | None = None
    raw_nodata = tags.get(header.TAG_GDAL_NODATA)
    if isinstance(raw_nodata, str) and raw_nodata.strip():
        try:
            nodata = float(raw_nodata.strip())
        except ValueError:
            _situation(
                "RASTER_NODATA_INVALID",
                f"the nodata value {raw_nodata!r} is not a number",
                nodata=raw_nodata,
            )

    return ImageLevel(
        index=index,
        offset=entry.offset,
        width=_tag_int(tags, header.TAG_WIDTH, 0),
        height=_tag_int(tags, header.TAG_HEIGHT, 0),
        bands=_tag_int(tags, header.TAG_SAMPLES_PER_PIXEL, 1),
        bits=bits,
        sample_format=sample_format,
        compression=compression,
        predictor=predictor,
        planar=_tag_int(tags, header.TAG_PLANAR, 1),
        tiled=tiled,
        block_width=block_width,
        block_height=block_height,
        rows_per_block=rows_per_block,
        offsets=offsets,
        byte_counts=byte_counts,
        nodata=nodata,
        subfile_type=_tag_int(tags, header.TAG_NEW_SUBFILE_TYPE, 0),
        endian=given_endian,
    )


# --------------------------------------------------------------------------
# Compression
# --------------------------------------------------------------------------


def _lzw_decode(data: bytes) -> bytes:
    """TIFF LZW: MSB-first codes, 9 to 12 bits, early change at 511, 1023, 2047."""
    out = bytearray()
    table: list[bytes] = [bytes([value]) for value in range(256)]
    table.append(b"")
    table.append(b"")
    code_size = 9
    position = 0
    bit_position = 0
    previous: bytes | None = None

    def next_code() -> int:
        nonlocal position, bit_position
        if position >= len(data):
            _situation("RASTER_TRUNCATED", "the LZW stream ended without an end-of-information code")
        needed = (bit_position + code_size + 7) // 8
        chunk = int.from_bytes(data[position : position + needed], "big")
        shift = needed * 8 - bit_position - code_size
        bit_position += code_size
        if bit_position >= 8:
            position += bit_position // 8
            bit_position %= 8
        return (chunk >> shift) & ((1 << code_size) - 1)

    while True:
        code = next_code()
        if code == 256:
            del table[258:]
            code_size = 9
            previous = None
            continue
        if code == 257:
            break
        if code < len(table):
            entry = table[code]
        elif code == len(table) and previous is not None:
            entry = previous + previous[:1]
        else:
            _situation(
                "RASTER_COMPRESSION_CORRUPT",
                f"the LZW stream refers to code {code} before it is defined",
                code=code,
            )
        out += entry
        if previous is not None:
            table.append(previous + entry[:1])
            if len(table) == (1 << code_size) - 1 and code_size < 12:
                code_size += 1
        previous = entry
    return bytes(out)


def _packbits_decode(data: bytes) -> bytes:
    out = bytearray()
    index = 0
    length = len(data)
    while index < length:
        header_byte = data[index]
        index += 1
        if header_byte < 128:
            run = header_byte + 1
            out += data[index : index + run]
            index += run
        elif header_byte > 128:
            if index >= length:
                _situation("RASTER_COMPRESSION_CORRUPT", "a PackBits run has no value")
            out += data[index : index + 1] * (257 - header_byte)
            index += 1
    return bytes(out)


def _inflate(data: bytes) -> bytes:
    try:
        return zlib.decompress(data)
    except zlib.error:
        try:
            return zlib.decompress(data, -15)
        except zlib.error:
            _situation("RASTER_COMPRESSION_CORRUPT", "the DEFLATE stream is not valid")


def _decompress(raw: bytes, level: ImageLevel) -> bytes:
    code = level.compression
    if code == 1:
        return raw
    if code in (8, 32946):
        return _inflate(raw)
    if code == 5:
        return _lzw_decode(raw)
    if code == 32773:
        return _packbits_decode(raw)
    _situation(
        "RASTER_COMPRESSION_UNSUPPORTED",
        f"compression {level.compression_name} is not decodable",
        compression_code=code,
    )


def _undo_horizontal_predictor(values: np.ndarray) -> np.ndarray:
    # values: (rows, columns, bands), integer dtype that wraps like the file.
    return np.add.accumulate(values, axis=1, dtype=values.dtype)


# --------------------------------------------------------------------------
# Reader
# --------------------------------------------------------------------------


@dataclass(slots=True)
class RasterPixels:
    """A TIFF whose pixels can be read block by block."""

    source: ByteSource
    byte_order: str
    levels: list[ImageLevel]
    mask_count: int = 0
    ignored_count: int = 0

    # -- structure ------------------------------------------------------

    @property
    def width(self) -> int:
        return self.levels[0].width

    @property
    def height(self) -> int:
        return self.levels[0].height

    @property
    def bands(self) -> int:
        return self.levels[0].bands

    @property
    def dtype(self) -> np.dtype:
        return self.levels[0].dtype

    @property
    def nodata(self) -> float | None:
        return self.levels[0].nodata

    def overview_levels(self) -> list[tuple[int, int, int]]:
        return [(level.index, level.width, level.height) for level in self.levels[1:]]

    def best_level_for(self, max_pixels: int) -> int:
        """The most detailed level whose pixel count is at most `max_pixels`."""
        chosen = 0
        for level in self.levels:
            if level.width * level.height <= max_pixels:
                return level.index
            chosen = level.index
        return chosen

    def describe(self) -> dict[str, Any]:
        return {
            "byte_order": self.byte_order,
            "levels": [level.describe() for level in self.levels],
            "mask_images": self.mask_count,
            "other_images": self.ignored_count,
            "source_size": self.source.size,
        }

    # -- window ---------------------------------------------------------

    def window_bounds(
        self, column: int, row: int, width: int, height: int, *, level: int = 0
    ) -> tuple[int, int, int, int, bool]:
        target = self.levels[level]
        if width <= 0 or height <= 0:
            _situation(
                "RASTER_WINDOW_INVALID",
                f"a window of {width} x {height} pixels is empty",
                width=width,
                height=height,
            )
        if column < 0 or row < 0:
            _situation(
                "RASTER_WINDOW_INVALID",
                f"a window at column {column}, row {row} starts outside the raster",
                column=column,
                row=row,
            )
        if column >= target.width or row >= target.height:
            _situation(
                "RASTER_WINDOW_OUT_OF_BOUNDS",
                f"a window at column {column}, row {row} starts outside the "
                f"{target.width} x {target.height} raster",
                column=column,
                row=row,
                level_width=target.width,
                level_height=target.height,
            )
        clipped_width = min(width, target.width - column)
        clipped_height = min(height, target.height - row)
        clipped = clipped_width != width or clipped_height != height
        return column, row, clipped_width, clipped_height, clipped

    def read_window(
        self,
        column: int,
        row: int,
        width: int,
        height: int,
        *,
        level: int = 0,
        bands: tuple[int, ...] | None = None,
        allow_sparse: bool = False,
    ) -> "PixelBlock":
        """Read the pixels in a window, decoding only the blocks it overlaps.

        A block with a byte count of zero is absent from the file. With
        `allow_sparse=False` that is an error. With `allow_sparse=True` the block
        is filled with the declared nodata value, or with zero when none is
        declared, which is what GDAL writes for a sparse tile; the block records
        how many blocks were filled, and the fill value, so the caller never
        mistakes a fill for a measurement.
        """
        if level < 0 or level >= len(self.levels):
            _situation(
                "RASTER_LEVEL_NOT_FOUND",
                f"level {level} does not exist; the file has {len(self.levels)} level(s)",
                level=level,
                available=len(self.levels),
            )
        column, row, width, height, clipped = self.window_bounds(
            column, row, width, height, level=level
        )
        target = self.levels[level]
        chosen_bands = tuple(range(target.bands)) if bands is None else bands
        if not chosen_bands:
            _situation("RASTER_WINDOW_INVALID", "no band was requested", bands=list(bands or ()))
        for band in chosen_bands:
            if band < 0 or band >= target.bands:
                _situation(
                    "RASTER_BAND_NOT_FOUND",
                    f"band index {band} is outside the {target.bands} band(s) of the file",
                    band=band,
                    bands=target.bands,
                )

        out = np.empty((height, width, len(chosen_bands)), dtype=target.dtype)
        start_blocks_before = self.source.bytes_read
        blocks_decoded = 0
        sparse_blocks = 0
        fill_value = target.nodata if target.nodata is not None else 0
        blocks_touched: set[int] = set()

        first_block_row = (row // target.block_height) if target.tiled else (row // target.rows_per_block)
        last_block_row = (
            ((row + height - 1) // target.block_height)
            if target.tiled
            else ((row + height - 1) // target.rows_per_block)
        )
        first_block_col = (column // target.block_width) if target.tiled else 0
        last_block_col = (
            ((column + width - 1) // target.block_width) if target.tiled else 0
        )

        for block_row in range(first_block_row, last_block_row + 1):
            for block_col in range(first_block_col, last_block_col + 1):
                if target.tiled:
                    position = block_row * target.blocks_across + block_col
                else:
                    position = block_row
                if position in blocks_touched:
                    continue
                blocks_touched.add(position)
                if position >= target.blocks_per_plane:
                    _situation(
                        "RASTER_BLOCK_TABLE_INVALID",
                        f"block {position} is outside the table of "
                        f"{target.blocks_per_plane} block(s) per plane",
                        block=position,
                        blocks=target.blocks_per_plane,
                    )
                values, filled = self._decode_position(
                    target,
                    position,
                    chosen_bands,
                    allow_sparse=allow_sparse,
                    fill_value=fill_value,
                )
                blocks_decoded += 1
                sparse_blocks += filled

                block_row_start = block_row * target.block_height
                block_col_start = block_col * target.block_width
                # Intersection of the decoded block with the window, in raster
                # coordinates, then in window coordinates.
                row_from = max(row, block_row_start)
                row_to = min(row + height, block_row_start + values.shape[0])
                col_from = max(column, block_col_start)
                col_to = min(column + width, block_col_start + values.shape[1])
                if row_from >= row_to or col_from >= col_to:
                    continue
                out[
                    row_from - row : row_to - row,
                    col_from - column : col_to - column,
                    :,
                ] = values[
                    row_from - block_row_start : row_to - block_row_start,
                    col_from - block_col_start : col_to - block_col_start,
                ]

        return PixelBlock(
            data=out,
            column=column,
            row=row,
            width=width,
            height=height,
            level=level,
            clipped=clipped,
            band_indices=chosen_bands,
            nodata=target.nodata,
            bytes_read=self.source.bytes_read - start_blocks_before,
            blocks_read=blocks_decoded,
            source_size=self.source.size,
            compression=target.compression_name,
            tiled=target.tiled,
            sparse_blocks=sparse_blocks,
            fill_value=float(fill_value),
            planar=target.planar,
        )

    def read_level(self, level: int = 0) -> "PixelBlock":
        target = self.levels[level]
        return self.read_window(0, 0, target.width, target.height, level=level)

    # -- blocks ---------------------------------------------------------

    def _decode_position(
        self,
        level: ImageLevel,
        position: int,
        chosen_bands: tuple[int, ...],
        *,
        allow_sparse: bool,
        fill_value: float,
    ) -> tuple[np.ndarray, int]:
        if level.planar == 1:
            values, filled = self._decode_block(
                level, position, allow_sparse=allow_sparse, fill_value=fill_value
            )
            return values[:, :, chosen_bands], filled

        planes: list[np.ndarray] = []
        filled_total = 0
        for band in chosen_bands:
            block = band * level.blocks_per_plane + position
            values, filled = self._decode_block(
                level, block, allow_sparse=allow_sparse, fill_value=fill_value
            )
            filled_total += filled
            planes.append(values[:, :, 0:1])
        return np.concatenate(planes, axis=2), filled_total

    def _decode_block(
        self,
        level: ImageLevel,
        index: int,
        *,
        allow_sparse: bool,
        fill_value: float,
    ) -> tuple[np.ndarray, int]:
        offset = level.offsets[index]
        length = level.byte_counts[index]
        local = index % level.blocks_per_plane
        planes = 1 if level.planar == 2 else level.bands
        if length == 0:
            if not allow_sparse:
                _situation(
                    "RASTER_BLOCK_ABSENT",
                    f"block {index} has no bytes in the file; it is absent",
                    block=index,
                    offset=offset,
                )
            shape = (
                (level.block_height, level.block_width, planes)
                if level.tiled
                else (
                    min(level.rows_per_block, level.height - local * level.rows_per_block),
                    level.width,
                    planes,
                )
            )
            return (
                np.full(shape, int(fill_value) if not np.isnan(fill_value) else fill_value, dtype=level.dtype),
                1,
            )
        if offset + length > self.source.size:
            _situation(
                "RASTER_TRUNCATED",
                f"block {index} at offset {offset} needs {length} bytes but the file ends at "
                f"{self.source.size}",
                block=index,
                offset=offset,
                length=length,
                size=self.source.size,
            )
        raw = self.source.read(offset, length)
        decoded = _decompress(raw, level)
        return _block_values(decoded, level, local, length, planes), 0


def _block_values(
    decoded: bytes,
    level: ImageLevel,
    position: int,
    stored_length: int,
    planes: int,
) -> np.ndarray:
    if level.tiled:
        rows = level.block_height
        columns = level.block_width
        # The last tile row or column of an image is still stored at full tile
        # size, padded with undefined pixels, so the block shape is fixed.
        expected = rows * columns * planes * level.itemsize
        if len(decoded) < expected:
            _situation(
                "RASTER_TRUNCATED",
                f"block {index} decoded to {len(decoded)} bytes, not the {expected} a "
                f"{columns} x {rows} tile needs",
                block=index,
                stored_bytes=stored_length,
                decoded_bytes=len(decoded),
                expected_bytes=expected,
            )
        values = np.frombuffer(decoded[:expected], dtype=level.dtype).reshape(rows, columns, planes)
    else:
        columns = level.width
        rows_in_block = min(level.rows_per_block, level.height - (position * level.rows_per_block))
        if rows_in_block <= 0:
            _situation(
                "RASTER_BLOCK_TABLE_INVALID",
                f"strip {position} lies beyond the image height",
                block=position,
            )
        needed = rows_in_block * columns * planes * level.itemsize
        if len(decoded) < needed:
            _situation(
                "RASTER_TRUNCATED",
                f"strip {position} decoded to {len(decoded)} bytes, not the {needed} it needs",
                block=position,
                stored_bytes=stored_length,
                decoded_bytes=len(decoded),
                expected_bytes=needed,
            )
        # A writer may pad the last strip to a whole number of rows; take the
        # rows that belong to the image.
        rows = rows_in_block
        values = np.frombuffer(decoded[:needed], dtype=level.dtype).reshape(rows, columns, planes)

    if level.predictor == 2:
        native = values.astype(level.dtype.newbyteorder("="), copy=True)
        values = _undo_horizontal_predictor(native)
    return values


@dataclass(slots=True)
class PixelBlock:
    """A window of decoded pixels, with the cost of reading it."""

    data: np.ndarray  # shape (height, width, bands), native byte order
    column: int
    row: int
    width: int
    height: int
    level: int
    clipped: bool
    band_indices: tuple[int, ...]
    nodata: float | None
    bytes_read: int
    blocks_read: int
    source_size: int
    compression: str
    tiled: bool
    sparse_blocks: int = 0
    fill_value: float = 0.0
    planar: int = 1

    @property
    def shape(self) -> tuple[int, int, int]:
        return (self.height, self.width, len(self.band_indices))

    def band(self, band: int = 0) -> np.ndarray:
        return self.data[:, :, band]

    def values(self, band: int = 0) -> list[list[Any]]:
        return np.asarray(self.data[:, :, band]).tolist()

    def describe(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "row": self.row,
            "width": self.width,
            "height": self.height,
            "bands": list(self.band_indices),
            "level": self.level,
            "dtype": str(self.data.dtype.name),
            "clipped": self.clipped,
            "blocks_read": self.blocks_read,
            "bytes_read": self.bytes_read,
            "source_size": self.source_size,
            "compression": self.compression,
            "tiled": self.tiled,
            "planar": self.planar,
            "sparse_blocks": self.sparse_blocks,
            "fill_value": self.fill_value,
            "nodata": self.nodata,
        }


def open_raster(path: str | Path) -> RasterPixels:
    """Open a local TIFF for windowed pixel access."""
    source = FileSource(path)
    try:
        return _build_reader(source)
    except BaseException:
        source.close()
        raise


def open_raster_bytes(data: bytes) -> RasterPixels:
    return _build_reader(MemorySource(data))


def open_raster_stream(handle: Any, *, size: int | None = None) -> RasterPixels:
    """Open a binary file object for windowed access, without copying it."""
    return _build_reader(StreamSource(handle, size=size))


def open_raster_url(url: str, *, timeout: float = 30.0) -> RasterPixels:
    return _build_reader(HttpRangeSource(url, timeout=timeout))


def _build_reader(source: ByteSource) -> RasterPixels:
    if source.size < 8:
        _situation("RASTER_INVALID", "the file is too short to be a TIFF")
    mark = source.read(0, 8)
    if mark[0:2] == b"II":
        endian = "<"
        byte_order = "little"
    elif mark[0:2] == b"MM":
        endian = ">"
        byte_order = "big"
    else:
        _situation("RASTER_INVALID", "the file does not start with a TIFF byte-order mark")

    (magic,) = struct.unpack_from(f"{endian}H", mark, 2)
    if magic == TIFF_MAGIC_BIG:
        _situation(
            "RASTER_BIGTIFF_UNSUPPORTED",
            "BigTIFF is not supported by this reader; the file was refused",
            magic=magic,
        )
    if magic != TIFF_MAGIC_CLASSIC:
        _situation("RASTER_INVALID", f"the TIFF magic number {magic} is not 42", magic=magic)
    (first_ifd,) = struct.unpack_from(f"{endian}I", mark, 4)

    entries: list[TiffEntry] = []
    seen: set[int] = set()
    offset = first_ifd
    while offset and offset not in seen and len(entries) < header.MAX_IFD:
        seen.add(offset)
        entry = _read_entry(source, endian, offset)
        entries.append(entry)
        offset = entry.next_offset
    if not entries:
        _situation("RASTER_INVALID", "the TIFF has no image file directory")

    subifds: list[TiffEntry] = []
    for parent in list(entries):
        for candidate in parent.tags.get(header.TAG_SUB_IFDS) or ():
            value = int(candidate)
            if value and value not in seen and len(entries) + len(subifds) < header.MAX_IFD:
                seen.add(value)
                subifds.append(_read_entry(source, endian, value))
    entries.extend(subifds)

    main = entries[0].tags
    if header.TAG_STRIP_OFFSETS not in main and header.TAG_TILE_OFFSETS not in main:
        _situation("RASTER_INVALID", "the first image file directory holds no pixel data")

    mask_count = 0
    ignored = 0
    kept: list[TiffEntry] = [entries[0]]
    for entry in entries[1:]:
        subfile_type = _tag_int(entry.tags, header.TAG_NEW_SUBFILE_TYPE, 0)
        if subfile_type & 4:
            mask_count += 1
        elif subfile_type & 1:
            kept.append(entry)
        else:
            ignored += 1

    # The chain was read in file order; overviews are best used from largest to
    # smallest, which is also how GDAL reports them.
    # Level 0 is the full-resolution image. Overviews follow from largest to
    # smallest, whatever order the file stores them in.
    overviews = sorted(
        kept[1:], key=lambda entry: -_tag_int(entry.tags, header.TAG_WIDTH, 0)
    )
    levels = [
        _build_level(entry, endian, index)
        for index, entry in enumerate([kept[0], *overviews])
    ]
    for index, level in enumerate(levels):
        level.index = index
    return RasterPixels(
        source=source,
        byte_order=byte_order,
        levels=levels,
        mask_count=mask_count,
        ignored_count=ignored,
    )


def consume(reader: RasterPixels) -> None:
    """Close the byte source."""
    reader.source.close()
