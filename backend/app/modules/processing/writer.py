"""A streaming GeoTIFF writer for derived rasters.

The writer takes one strip of rows at a time, so a derived product of any size is
written with memory bounded by one strip. Pixel data is written first and the
image file directory after it, which is legal TIFF and keeps the writer to one
pass over the data.

What it writes, and nothing else: uncompressed, little-endian, chunky, strips,
1 to 4 bands, uint8, uint16, uint32, int8, int16, int32, float32, float64, with
GeoKeys for a projected CRS, a pixel scale, a tiepoint and an optional GDAL
nodata tag. It refuses anything outside that set rather than writing a file it
cannot describe.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any, BinaryIO

import numpy as np

SUPPORTED_DTYPES: dict[str, tuple[int, int]] = {
    "uint8": (8, 1),
    "uint16": (16, 1),
    "uint32": (32, 1),
    "int8": (8, 2),
    "int16": (16, 2),
    "int32": (32, 2),
    "float32": (32, 3),
    "float64": (64, 3),
}

MAX_BANDS = 4
_TYPE_ASCII = 2
_TYPE_SHORT = 3
_TYPE_LONG = 4
_TYPE_DOUBLE = 12

GEOKEY_MODEL_TYPE = 1024
GEOKEY_RASTER_TYPE = 1025
GEOKEY_GEOGRAPHIC_TYPE = 2048
GEOKEY_ANGULAR_UNITS = 2054
GEOKEY_PROJECTED_TYPE = 3072
GEOKEY_LINEAR_UNITS = 3076


class WriterError(ValueError):
    """The writer cannot express the requested output."""


@dataclass(frozen=True, slots=True)
class GeoTiffSpec:
    width: int
    height: int
    bands: int
    dtype: str
    srid: int
    origin: tuple[float, float]
    pixel_size: tuple[float, float]
    nodata: float | None = None
    strip_rows: int = 64

    def __post_init__(self) -> None:
        if self.dtype not in SUPPORTED_DTYPES:
            raise WriterError(f"the writer cannot store {self.dtype}")
        if self.width <= 0 or self.height <= 0:
            raise WriterError("the output has no pixels")
        if not 1 <= self.bands <= MAX_BANDS:
            raise WriterError(f"the writer supports 1 to {MAX_BANDS} bands")
        if self.strip_rows <= 0 or self.strip_rows > self.height:
            raise WriterError("strip_rows must be between 1 and the image height")
        if self.srid is None or self.srid <= 0:
            raise WriterError("the output needs a declared EPSG code")

    @property
    def itemsize(self) -> int:
        return int(np.dtype(self.dtype).itemsize)


def _pack_values(kind: int, values: tuple[Any, ...]) -> bytes:
    if kind == _TYPE_ASCII:
        raw = str(values[0]).encode("ascii")
        return raw if raw.endswith(b"\x00") else raw + b"\x00"
    code = {_TYPE_SHORT: "H", _TYPE_LONG: "I", _TYPE_DOUBLE: "d"}[kind]
    return struct.pack("<" + code * len(values), *values)


class StreamingGeoTiffWriter:
    """Write a GeoTIFF one strip at a time."""

    def __init__(self, sink: BinaryIO, spec: GeoTiffSpec) -> None:
        self._sink = sink
        self._spec = spec
        self._rows_written = 0
        self._offsets: list[int] = []
        self._byte_counts: list[int] = []
        self._closed = False
        self._sink.write(b"II" + struct.pack("<HI", 42, 0))
        self._position = 8

    @property
    def rows_written(self) -> int:
        return self._rows_written

    @property
    def strips_written(self) -> int:
        return len(self._offsets)

    def write_rows(self, rows: np.ndarray) -> None:
        """Append rows with shape (rows, width, bands) in the output dtype."""
        if self._closed:
            raise WriterError("the writer is closed")
        array = np.ascontiguousarray(rows, dtype=self._spec.dtype)
        expected = (self._spec.width, self._spec.bands)
        if array.ndim != 3 or array.shape[1:] != expected:
            raise WriterError(
                f"expected a block of shape (rows, {expected[0]}, {expected[1]}), "
                f"got {array.shape}"
            )
        if self._rows_written + array.shape[0] > self._spec.height:
            raise WriterError("the block would write past the bottom of the image")
        payload = array.tobytes(order="C")
        if not payload:
            raise WriterError("an empty block cannot be written")
        self._offsets.append(self._position)
        self._byte_counts.append(len(payload))
        self._sink.write(payload)
        self._position += len(payload)
        self._rows_written += int(array.shape[0])

    def close(self) -> None:
        if self._closed:
            return
        spec = self._spec
        if self._rows_written != spec.height:
            raise WriterError(
                f"the image needs {spec.height} rows but {self._rows_written} were written"
            )
        self._write_directory()
        self._closed = True

    # -- image file directory -------------------------------------------

    def _write_directory(self) -> None:
        spec = self._spec
        bits, sample_format = SUPPORTED_DTYPES[spec.dtype]
        geographic = False
        try:
            from pyproj import CRS

            geographic = bool(CRS.from_epsg(int(spec.srid)).is_geographic)
        except Exception:  # noqa: BLE001 - keep the projected declaration
            geographic = False
        keys = [
            1,
            1,
            0,
            4,
            GEOKEY_MODEL_TYPE,
            0,
            1,
            2 if geographic else 1,
            GEOKEY_RASTER_TYPE,
            0,
            1,
            1,
            GEOKEY_GEOGRAPHIC_TYPE if geographic else GEOKEY_PROJECTED_TYPE,
            0,
            1,
            spec.srid,
            GEOKEY_ANGULAR_UNITS if geographic else GEOKEY_LINEAR_UNITS,
            0,
            1,
            9122 if geographic else 9001,
        ]
        entries: list[tuple[int, int, tuple[Any, ...]]] = [
            (256, _TYPE_LONG, (spec.width,)),
            (257, _TYPE_LONG, (spec.height,)),
            (258, _TYPE_SHORT, (bits,) * spec.bands),
            (259, _TYPE_SHORT, (1,)),
            (262, _TYPE_SHORT, (1,)),
            (273, _TYPE_LONG, tuple(self._offsets)),
            (277, _TYPE_SHORT, (spec.bands,)),
            (278, _TYPE_LONG, (spec.strip_rows,)),
            (279, _TYPE_LONG, tuple(self._byte_counts)),
            (284, _TYPE_SHORT, (1,)),
            (339, _TYPE_SHORT, (sample_format,) * spec.bands),
            (33550, _TYPE_DOUBLE, (spec.pixel_size[0], spec.pixel_size[1], 0.0)),
            (
                33922,
                _TYPE_DOUBLE,
                (0.0, 0.0, 0.0, spec.origin[0], spec.origin[1], 0.0),
            ),
            (34735, _TYPE_SHORT, tuple(keys)),
        ]
        if spec.nodata is not None:
            entries.append((42113, _TYPE_ASCII, (repr(float(spec.nodata)),)))

        entries.sort(key=lambda item: item[0])
        directory = bytearray()
        directory += struct.pack("<H", len(entries))
        overflow: list[tuple[int, bytes]] = []
        for tag, kind, values in entries:
            payload = _pack_values(kind, values)
            count = len(values) if kind != _TYPE_ASCII else len(payload)
            if len(payload) <= 4:
                directory += struct.pack("<HHI", tag, kind, count) + payload.ljust(4, b"\x00")
            else:
                position = len(directory)
                directory += struct.pack("<HHI", tag, kind, count) + b"\x00\x00\x00\x00"
                overflow.append((position, payload))
        directory += b"\x00\x00\x00\x00"  # no next directory

        ifd_offset = self._position
        base = ifd_offset + len(directory)
        for position, payload in overflow:
            # Each payload needs an even offset.
            pad = base % 2
            if pad:
                base += 1
            struct.pack_into("<I", directory, position + 8, base)
            base += len(payload)
        self._sink.write(bytes(directory))

        cursor = ifd_offset + len(directory)
        for _position, payload in overflow:
            if cursor % 2:
                self._sink.write(b"\x00")
                cursor += 1
            self._sink.write(payload)
            cursor += len(payload)
        self._position = cursor

        self._sink.seek(4)
        self._sink.write(struct.pack("<I", ifd_offset))
        self._sink.seek(self._position)
