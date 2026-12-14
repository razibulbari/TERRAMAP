"""A small Mapbox Vector Tile reader for tests (MVT 2.1, protobuf wire format).

It reads the parts this project asserts on: layer names, feature ids, tag
key/value pairs, feature types and decoded geometry in tile coordinates. It is a
test helper only and is not used by the application, so the application keeps a
single geometry engine: PostGIS.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

GEOMETRY_TYPES = {0: "unknown", 1: "point", 2: "linestring", 3: "polygon"}


@dataclass
class Feature:
    id: int | None
    type: str
    tags: dict[str, object]
    geometry: list[list[tuple[int, int]]] = field(default_factory=list)


@dataclass
class Layer:
    name: str
    extent: int
    version: int
    features: list[Feature] = field(default_factory=list)


def _varint(data: bytes, index: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        byte = data[index]
        index += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, index
        shift += 7


def _fields(data: bytes):
    index = 0
    while index < len(data):
        key, index = _varint(data, index)
        number, wire = key >> 3, key & 0x07
        if wire == 0:
            value, index = _varint(data, index)
        elif wire == 1:
            value, index = data[index : index + 8], index + 8
        elif wire == 2:
            length, index = _varint(data, index)
            value, index = data[index : index + length], index + length
        elif wire == 5:
            value, index = data[index : index + 4], index + 4
        else:  # pragma: no cover - malformed input
            raise ValueError(f"unsupported wire type {wire}")
        yield number, wire, value


def _zigzag(value: int) -> int:
    return (value >> 1) ^ (-(value & 1))


def _geometry(commands: list[int]) -> list[list[tuple[int, int]]]:
    parts: list[list[tuple[int, int]]] = []
    current: list[tuple[int, int]] = []
    x = y = 0
    index = 0
    while index < len(commands):
        command = commands[index]
        index += 1
        identifier = command & 0x7
        count = command >> 3
        if identifier in (1, 2):  # MoveTo, LineTo
            for _ in range(count):
                x += _zigzag(commands[index])
                y += _zigzag(commands[index + 1])
                index += 2
                if identifier == 1:
                    if current:
                        parts.append(current)
                    current = [(x, y)]
                else:
                    current.append((x, y))
        elif identifier == 7:  # ClosePath
            if current:
                current.append(current[0])
        else:  # pragma: no cover - malformed input
            raise ValueError(f"unsupported geometry command {identifier}")
    if current:
        parts.append(current)
    return parts


def _value(data: bytes) -> object:
    for number, _wire, raw in _fields(data):
        if number == 1:
            return raw.decode("utf-8")
        if number == 2:
            return struct.unpack("<f", raw)[0]
        if number == 3:
            return struct.unpack("<d", raw)[0]
        if number == 4:
            return struct.unpack("<q", raw)[0]
        if number == 5:
            return struct.unpack("<Q", raw)[0]
        if number == 6:
            return _zigzag(struct.unpack("<q", raw)[0])
        if number == 7:
            return bool(raw)
    return None


def _packed(raw: bytes) -> list[int]:
    values: list[int] = []
    index = 0
    while index < len(raw):
        value, index = _varint(raw, index)
        values.append(value)
    return values


def _feature(data: bytes, keys: list[str], values: list[object]) -> Feature:
    identifier: int | None = None
    tags: list[int] = []
    geometry_type = 0
    commands: list[int] = []
    for number, _wire, raw in _fields(data):
        if number == 1:
            identifier = int(raw) if isinstance(raw, int) else None
        elif number == 2:
            tags = _packed(raw) if isinstance(raw, bytes) else [raw]
        elif number == 3:
            geometry_type = int(raw) if isinstance(raw, int) else 0
        elif number == 4:
            commands = _packed(raw) if isinstance(raw, bytes) else [raw]
    pairs = {
        keys[tags[index]]: values[tags[index + 1]]
        for index in range(0, len(tags) - 1, 2)
        if tags[index] < len(keys) and tags[index + 1] < len(values)
    }
    return Feature(
        id=identifier,
        type=GEOMETRY_TYPES.get(geometry_type, "unknown"),
        tags=pairs,
        geometry=_geometry(commands),
    )


def _layer(data: bytes) -> Layer:
    name = ""
    extent = 4096
    version = 1
    keys: list[str] = []
    values: list[object] = []
    raw_features: list[bytes] = []
    for number, _wire, raw in _fields(data):
        if number == 1:
            name = raw.decode("utf-8")
        elif number == 2:
            raw_features.append(raw)
        elif number == 3:
            keys.append(raw.decode("utf-8"))
        elif number == 4:
            values.append(_value(raw))
        elif number == 5:
            extent = int(raw)
        elif number == 15:
            version = int(raw)
    layer = Layer(name=name, extent=extent, version=version)
    layer.features = [_feature(item, keys, values) for item in raw_features]
    return layer


def read_tile(payload: bytes) -> list[Layer]:
    layers: list[Layer] = []
    for number, _wire, raw in _fields(payload):
        if number == 3:
            layers.append(_layer(raw))
    return layers


__all__ = ["Feature", "GEOMETRY_TYPES", "Layer", "read_tile"]
