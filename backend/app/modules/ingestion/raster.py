"""Raster foundation: GeoTIFF and Cloud Optimized GeoTIFF inspection.

The reader parses the TIFF header, image file directories, tags and GeoKeys
directly. It needs no GDAL, which keeps the deployment small and the behaviour
identical on every host. It is an inspection tool, not a renderer, a decoder or
a reprojector: pixel data is never decoded and never modified.

A COG is a GeoTIFF with a specific byte layout: tiled blocks, an allowed
compression, internal overviews, and all metadata before the first pixel byte.
This module reports those four structural indicators and never claims that a
file is a valid COG. The layout indicator was added in Mission 010 after an
external GDAL COG and a tifffile pyramid exposed two gaps: SubIFD overviews were
not counted, and a file with pixel data between the image directories passed the
earlier, weaker check. A definitive verdict still needs a writer-specific
validator; see `docs/interoperability.md`.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any

from app.core.errors import ValidationError
from app.modules.crs.service import identify
from app.modules.ingestion.checks import BLOCKING, INFO, WARNING, CheckList

RASTER_SUFFIXES = (".tif", ".tiff")

_TYPE_SIZES = {
    1: 1,  # BYTE
    2: 1,  # ASCII
    3: 2,  # SHORT
    4: 4,  # LONG
    5: 8,  # RATIONAL
    6: 1,  # SBYTE
    7: 1,  # UNDEFINED
    8: 2,  # SSHORT
    9: 4,  # SLONG
    10: 8,  # SRATIONAL
    11: 4,  # FLOAT
    12: 8,  # DOUBLE
    13: 4,  # IFD (used by the SubIFDs tag)
    16: 8,  # LONG8
    17: 8,  # SLONG8
    18: 8,  # IFD8
}

_COMPRESSION = {
    1: "NONE",
    2: "CCITT_RLE",
    3: "CCITT_G3",
    4: "CCITT_G4",
    5: "LZW",
    6: "JPEG_OLD",
    7: "JPEG",
    8: "DEFLATE_ADOBE",
    32773: "PACKBITS",
    32946: "DEFLATE",
    34887: "LERC",
    50000: "ZSTD",
    50001: "WEBP",
}

_COMPRESSIONS_ALLOWED_IN_COG = ("LZW", "DEFLATE", "DEFLATE_ADOBE", "ZSTD", "LERC", "WEBP", "JPEG")

TAG_WIDTH = 256
TAG_HEIGHT = 257
TAG_BITS = 258
TAG_COMPRESSION = 259
TAG_PHOTOMETRIC = 262
TAG_STRIP_OFFSETS = 273
TAG_SAMPLES_PER_PIXEL = 277
TAG_ROWS_PER_STRIP = 278
TAG_STRIP_BYTE_COUNTS = 279
TAG_PLANAR = 284
TAG_TILE_WIDTH = 322
TAG_TILE_LENGTH = 323
TAG_TILE_OFFSETS = 324
TAG_TILE_BYTE_COUNTS = 325
TAG_SAMPLE_FORMAT = 339
TAG_MODEL_PIXEL_SCALE = 33550
TAG_MODEL_TIEPOINT = 33922
TAG_MODEL_TRANSFORMATION = 34264
TAG_GEO_KEY_DIRECTORY = 34735
TAG_GEO_DOUBLE_PARAMS = 34736
TAG_GEO_ASCII_PARAMS = 34737
TAG_GDAL_METADATA = 42112
TAG_GDAL_NODATA = 42113
TAG_SUB_IFDS = 330
TAG_NEW_SUBFILE_TYPE = 254

GEOKEY_MODEL_TYPE = 1024
GEOKEY_RASTER_TYPE = 1025
GEOKEY_GEOGRAPHIC_TYPE = 2048
GEOKEY_ANGULAR_UNITS = 2054
GEOKEY_PROJECTED_TYPE = 3072
GEOKEY_LINEAR_UNITS = 3076
GEOKEY_VERTICAL_CS_TYPE = 4096
GEOKEY_VERTICAL_CITATION = 4097
GEOKEY_VERTICAL_DATUM = 4098
GEOKEY_VERTICAL_UNITS = 4099

MODEL_PROJECTED = 1
MODEL_GEOGRAPHIC = 2
MODEL_GEOCENTRIC = 3

MAX_IFD = 16


@dataclass(slots=True)
class TiffIfd:
    offset: int
    tags: dict[int, Any]
    next_offset: int
    metadata_end: int


def _read_ifd(data: bytes, offset: int, endian: str) -> TiffIfd:
    if offset + 2 > len(data):
        raise ValidationError("the TIFF image file directory is outside the file")
    (count,) = struct.unpack_from(f"{endian}H", data, offset)
    entries_start = offset + 2
    entries_end = entries_start + count * 12
    if entries_end + 4 > len(data):
        raise ValidationError("the TIFF image file directory is truncated")

    tags: dict[int, Any] = {}
    metadata_end = entries_end + 4
    for index in range(count):
        base = entries_start + index * 12
        tag, kind, item_count = struct.unpack_from(f"{endian}HHI", data, base)
        size = _TYPE_SIZES.get(kind)
        if size is None:
            continue
        total = size * item_count
        field = data[base + 8 : base + 12]
        if total <= 4:
            payload = field[:total]
        else:
            (value_offset,) = struct.unpack_from(f"{endian}I", field, 0)
            if value_offset + total > len(data):
                raise ValidationError(
                    f"TIFF tag {tag} points outside the file", [{"field": "offset", "message": str(value_offset)}]
                )
            payload = data[value_offset : value_offset + total]
            metadata_end = max(metadata_end, value_offset + total)

        if kind == 2:
            tags[tag] = payload.split(b"\x00", 1)[0].decode("utf-8", "replace")
        elif kind in (5, 10):
            # RATIONAL / SRATIONAL: two numbers per value.
            rational_code = "I" if kind == 5 else "i"
            numbers = struct.unpack(f"{endian}{rational_code * (item_count * 2)}", payload)
            tags[tag] = tuple(numbers[i] / numbers[i + 1] if numbers[i + 1] else None for i in range(0, len(numbers), 2))
        else:
            code = {
                1: "B",
                3: "H",
                4: "I",
                6: "b",
                7: "B",
                8: "h",
                9: "i",
                11: "f",
                12: "d",
                13: "I",
                16: "Q",
                17: "q",
                18: "Q",
            }[kind]
            tags[tag] = struct.unpack(f"{endian}{code * item_count}", payload)

    (next_offset,) = struct.unpack_from(f"{endian}I", data, entries_end)
    return TiffIfd(
        offset=offset,
        tags=tags,
        next_offset=next_offset,
        metadata_end=metadata_end,
    )


def _parse_geokeys(tags: dict[int, Any]) -> dict[str, Any]:
    directory = tags.get(TAG_GEO_KEY_DIRECTORY)
    doubles = tags.get(TAG_GEO_DOUBLE_PARAMS) or ()
    ascii_params = tags.get(TAG_GEO_ASCII_PARAMS) or ""
    if not directory or len(directory) < 4:
        return {}
    key_count = directory[3]
    keys: dict[int, Any] = {}
    for index in range(key_count):
        base = 4 + index * 4
        if base + 3 >= len(directory):
            break
        key_id, location, count, value = directory[base : base + 4]
        if location == 0:
            keys[key_id] = value
        elif location == TAG_GEO_DOUBLE_PARAMS:
            keys[key_id] = tuple(doubles[value : value + count])
        elif location == TAG_GEO_ASCII_PARAMS:
            keys[key_id] = ascii_params[value : value + count].split("|")[0]
    return keys


@dataclass(slots=True)
class RasterInspection:
    byte_order: str
    bigtiff: bool
    width: int
    height: int
    band_count: int
    bits_per_sample: tuple[int, ...]
    sample_format: tuple[int, ...]
    dtype: str
    compression_code: int
    compression: str
    tiled: bool
    block_shape: tuple[int, int] | None
    strip_count: int
    overview_count: int
    ifd_count: int
    overview_source: str
    first_data_offset: int | None
    max_metadata_offset: int | None
    header_before_data: bool
    photometric: int | None
    nodata: str | None
    model_type: int | None
    crs_srid: int | None
    vertical_crs_srid: int | None
    geokeys: dict[str, Any]
    pixel_size: tuple[float, float] | None
    origin: tuple[float, float] | None
    has_model_transformation: bool
    file_size: int
    notes: list[str] = field(default_factory=list)

    @property
    def georeferenced(self) -> bool:
        return self.pixel_size is not None and (
            self.origin is not None or self.has_model_transformation
        )

    @property
    def projected(self) -> bool:
        return self.model_type == MODEL_PROJECTED

    @property
    def cog_indicators(self) -> dict[str, bool]:
        return {
            "tiled": self.tiled,
            "compressed": self.compression not in ("NONE",),
            "compression_allowed": self.compression in _COMPRESSIONS_ALLOWED_IN_COG,
            "has_overviews": self.overview_count > 0,
            "header_before_data": self.header_before_data,
            "bigtiff": self.bigtiff,
        }

    def describe(self) -> dict[str, Any]:
        return {
            "byte_order": self.byte_order,
            "bigtiff": self.bigtiff,
            "width": self.width,
            "height": self.height,
            "band_count": self.band_count,
            "bits_per_sample": list(self.bits_per_sample),
            "sample_format": list(self.sample_format),
            "dtype": self.dtype,
            "compression": self.compression,
            "compression_code": self.compression_code,
            "tiled": self.tiled,
            "block_shape": list(self.block_shape) if self.block_shape else None,
            "strip_count": self.strip_count,
            "overview_count": self.overview_count,
            "overview_source": self.overview_source,
            "ifd_count": self.ifd_count,
            "first_data_offset": self.first_data_offset,
            "max_metadata_offset": self.max_metadata_offset,
            "header_before_data": self.header_before_data,
            "photometric": self.photometric,
            "nodata": self.nodata,
            "model_type": self.model_type,
            "crs_srid": self.crs_srid,
            "vertical_crs_srid": self.vertical_crs_srid,
            "geokeys": {str(key): value for key, value in self.geokeys.items()},
            "pixel_size": list(self.pixel_size) if self.pixel_size else None,
            "origin": list(self.origin) if self.origin else None,
            "has_model_transformation": self.has_model_transformation,
            "georeferenced": self.georeferenced,
            "file_size": self.file_size,
            "cog_indicators": self.cog_indicators,
            "notes": self.notes,
        }


def _dtype_of(bits: tuple[int, ...], formats: tuple[int, ...]) -> str:
    if not bits:
        return "unknown"
    width = bits[0]
    fmt = formats[0] if formats else 1
    prefix = {1: "uint", 2: "int", 3: "float"}.get(fmt, "uint")
    return f"{prefix}{width}"


def inspect_geotiff(data: bytes) -> RasterInspection:
    """Parse a TIFF container and report its geospatial metadata."""
    if len(data) < 8:
        raise ValidationError("the file is too short to be a TIFF")
    if data[0:2] == b"II":
        endian, byte_order = "<", "little"
    elif data[0:2] == b"MM":
        endian, byte_order = ">", "big"
    else:
        raise ValidationError("the file does not start with a TIFF byte-order mark")

    (magic,) = struct.unpack_from(f"{endian}H", data, 2)
    if magic == 42:
        bigtiff = False
        (first_ifd,) = struct.unpack_from(f"{endian}I", data, 4)
    elif magic == 43:
        raise ValidationError(
            "BigTIFF is not supported by this reader; the file was refused",
            [{"field": "file", "message": "BigTIFF magic 43"}],
        )
    else:
        raise ValidationError(f"the TIFF magic number {magic} is not 42")

    ifds: list[TiffIfd] = []
    seen: set[int] = set()
    offset = first_ifd
    while offset and offset not in seen and len(ifds) < MAX_IFD:
        seen.add(offset)
        ifd = _read_ifd(data, offset, endian)
        ifds.append(ifd)
        offset = ifd.next_offset
    if not ifds:
        raise ValidationError("the TIFF has no image file directory")

    # A pyramid may live in SubIFDs instead of the next-IFD chain. Both forms
    # are legal and both are used in the wild, so both are read.
    overview_source = "ifd_chain" if len(ifds) > 1 else "none"
    subifd_offsets: list[int] = []
    for parent in list(ifds):
        for candidate in parent.tags.get(TAG_SUB_IFDS) or ():
            value = int(candidate)
            if value and value not in seen and len(ifds) < MAX_IFD:
                seen.add(value)
                subifd_offsets.append(value)
                ifds.append(_read_ifd(data, value, endian))
    if subifd_offsets:
        overview_source = "subifd" if overview_source == "none" else "ifd_chain+subifd"

    # An extra image file directory is an overview only when NewSubfileType says
    # "reduced resolution" (bit 0). A transparency mask (bit 2) and a second
    # full-resolution image are not overviews, and GDAL agrees.
    def _subfile_type(entry: TiffIfd) -> int:
        values = entry.tags.get(TAG_NEW_SUBFILE_TYPE) or ()
        return int(values[0]) if values else 0

    overview_count = sum(1 for entry in ifds[1:] if _subfile_type(entry) & 1)
    mask_count = sum(1 for entry in ifds[1:] if _subfile_type(entry) & 4)
    other_internal = len(ifds) - 1 - overview_count - mask_count

    data_offsets: list[int] = []
    for ifd in ifds:
        for tag in (TAG_STRIP_OFFSETS, TAG_TILE_OFFSETS):
            for value in ifd.tags.get(tag) or ():
                if int(value) > 0:
                    data_offsets.append(int(value))
    first_data_offset = min(data_offsets) if data_offsets else None
    max_metadata_offset = max(ifd.metadata_end for ifd in ifds)
    header_before_data = bool(
        first_data_offset is not None and max_metadata_offset <= first_data_offset
    )

    main = ifds[0].tags
    width = int((main.get(TAG_WIDTH) or (0,))[0])
    height = int((main.get(TAG_HEIGHT) or (0,))[0])
    band_count = int((main.get(TAG_SAMPLES_PER_PIXEL) or (1,))[0])
    bits = tuple(int(value) for value in (main.get(TAG_BITS) or (8,)))
    formats = tuple(int(value) for value in (main.get(TAG_SAMPLE_FORMAT) or (1,)))
    compression_code = int((main.get(TAG_COMPRESSION) or (1,))[0])
    photometric_values = main.get(TAG_PHOTOMETRIC)
    photometric = int(photometric_values[0]) if photometric_values else None

    tiled = TAG_TILE_WIDTH in main and TAG_TILE_LENGTH in main
    block_shape = None
    strip_count = 0
    if tiled:
        block_shape = (
            int(main[TAG_TILE_WIDTH][0]),
            int(main[TAG_TILE_LENGTH][0]),
        )
    else:
        strip_count = len(main.get(TAG_STRIP_OFFSETS) or ())

    notes: list[str] = []
    nodata_raw = main.get(TAG_GDAL_NODATA)
    nodata = None
    if isinstance(nodata_raw, str):
        stripped = nodata_raw.strip()
        if stripped:
            nodata = stripped
        else:
            notes.append("the GDAL_NODATA tag is present but empty; no nodata value is used")
    elif nodata_raw is not None:
        nodata = str(nodata_raw).strip() or None
    scale = main.get(TAG_MODEL_PIXEL_SCALE)
    tiepoint = main.get(TAG_MODEL_TIEPOINT)
    pixel_size = (float(scale[0]), float(scale[1])) if scale and len(scale) >= 2 else None
    origin = None
    if tiepoint and len(tiepoint) >= 6 and pixel_size:
        origin = (
            float(tiepoint[3]) - float(tiepoint[0]) * pixel_size[0],
            float(tiepoint[4]) + float(tiepoint[1]) * pixel_size[1],
        )
    has_model_transformation = TAG_MODEL_TRANSFORMATION in main
    if has_model_transformation:
        notes.append(
            "a ModelTransformation tag is present; the reader reports its presence only "
            "and does not derive pixel size from it"
        )

    geokeys = _parse_geokeys(main)
    model_type = geokeys.get(GEOKEY_MODEL_TYPE)
    crs_srid = geokeys.get(GEOKEY_PROJECTED_TYPE) or geokeys.get(GEOKEY_GEOGRAPHIC_TYPE)
    if crs_srid in (32767, 0, None):
        if crs_srid == 32767:
            notes.append("the GeoKey CRS is user-defined (32767); no EPSG code is available")
        crs_srid = None
    vertical_crs_srid = geokeys.get(GEOKEY_VERTICAL_CS_TYPE)
    if vertical_crs_srid in (32767, 0, None):
        if vertical_crs_srid == 32767:
            notes.append(
                "the vertical GeoKey is user-defined (32767); no EPSG code is available"
            )
        vertical_crs_srid = None

    if not geokeys:
        notes.append("no GeoKey directory: the file carries no CRS key")
    if mask_count:
        notes.append(
            f"{mask_count} internal image(s) are transparency masks, not overviews"
        )
    if other_internal:
        notes.append(
            f"{other_internal} extra image file director(ies) are not marked reduced "
            "resolution and are not counted as overviews"
        )

    return RasterInspection(
        byte_order=byte_order,
        bigtiff=bigtiff,
        width=width,
        height=height,
        band_count=band_count,
        bits_per_sample=bits,
        sample_format=formats,
        dtype=_dtype_of(bits, formats),
        compression_code=compression_code,
        compression=_COMPRESSION.get(compression_code, f"UNKNOWN_{compression_code}"),
        tiled=tiled,
        block_shape=block_shape,
        strip_count=strip_count,
        overview_count=overview_count,
        ifd_count=len(ifds),
        overview_source=overview_source,
        first_data_offset=first_data_offset,
        max_metadata_offset=max_metadata_offset,
        header_before_data=header_before_data,
        photometric=photometric,
        nodata=nodata,
        model_type=model_type,
        crs_srid=int(crs_srid) if crs_srid else None,
        vertical_crs_srid=int(vertical_crs_srid) if vertical_crs_srid else None,
        geokeys=geokeys,
        pixel_size=pixel_size,
        origin=origin,
        has_model_transformation=has_model_transformation,
        file_size=len(data),
        notes=notes,
    )


@dataclass(slots=True)
class RasterValidation:
    checks: CheckList
    inspection: RasterInspection

    def describe(self) -> dict[str, Any]:
        return {
            "inspection": self.inspection.describe(),
            "checks": self.checks.describe(),
            "summary": self.checks.summary(),
        }


def validate_raster(inspection: RasterInspection) -> RasterValidation:
    checks = CheckList()

    checks.add(
        "RASTER_DIMENSIONS",
        BLOCKING,
        inspection.width > 0 and inspection.height > 0,
        f"{inspection.width} x {inspection.height} pixels",
        {"width": inspection.width, "height": inspection.height},
    )
    checks.add(
        "RASTER_GEOREFERENCED",
        BLOCKING,
        inspection.georeferenced,
        "a pixel scale and an origin are present"
        if inspection.georeferenced
        else "the file has no pixel scale or origin: it cannot be placed on the earth",
        {"pixel_size": list(inspection.pixel_size) if inspection.pixel_size else None},
    )
    checks.add(
        "RASTER_CRS_DECLARED",
        BLOCKING,
        inspection.crs_srid is not None,
        f"the GeoKeys declare EPSG:{inspection.crs_srid}"
        if inspection.crs_srid
        else "the GeoKeys declare no EPSG code; no CRS is assumed",
        {"geokeys": {str(key): value for key, value in inspection.geokeys.items()}},
    )
    crs = identify(inspection.crs_srid) if inspection.crs_srid else identify(None)
    checks.add(
        "RASTER_CRS_IDENTIFIED",
        BLOCKING,
        crs.identified,
        f"identified {crs.code} ({crs.name})" if crs.identified else crs.reason or "unknown CRS",
        {"code": crs.code},
    )
    checks.add(
        "RASTER_VERTICAL_REFERENCE",
        INFO,
        True,
        (
            f"the GeoKeys declare vertical EPSG:{inspection.vertical_crs_srid}"
            if inspection.vertical_crs_srid
            else "no vertical CRS GeoKey is declared; horizontal CRS only"
        ),
        {"vertical_crs_srid": inspection.vertical_crs_srid},
    )
    checks.add(
        "RASTER_MODEL_TYPE",
        BLOCKING,
        inspection.model_type in (MODEL_PROJECTED, MODEL_GEOGRAPHIC),
        "the raster is in a projected or geographic model"
        if inspection.model_type in (MODEL_PROJECTED, MODEL_GEOGRAPHIC)
        else f"model type {inspection.model_type} is not projected or geographic",
        {"model_type": inspection.model_type},
    )
    checks.add(
        "RASTER_NODATA_DECLARED",
        WARNING,
        inspection.nodata is not None,
        f"nodata = {inspection.nodata}" if inspection.nodata is not None else "no nodata value is declared",
        {"nodata": inspection.nodata},
    )
    checks.add(
        "RASTER_TILED",
        WARNING,
        inspection.tiled,
        "the image is stored in tiles" if inspection.tiled else "the image is stored in strips",
        {"block_shape": list(inspection.block_shape) if inspection.block_shape else None},
    )
    checks.add(
        "RASTER_HAS_OVERVIEWS",
        WARNING,
        inspection.overview_count > 0,
        f"{inspection.overview_count} overview level(s)"
        if inspection.overview_count
        else "the file has no overview level",
        {"overview_count": inspection.overview_count},
    )
    checks.add(
        "RASTER_COMPRESSION",
        INFO,
        inspection.compression in _COMPRESSIONS_ALLOWED_IN_COG,
        f"compression is {inspection.compression}",
        {"compression": inspection.compression, "code": inspection.compression_code},
    )
    required = {
        "tiled blocks": inspection.cog_indicators["tiled"],
        "an allowed compression": inspection.cog_indicators["compression_allowed"],
        "internal overviews": inspection.cog_indicators["has_overviews"],
        "metadata before pixel data": inspection.cog_indicators["header_before_data"],
    }
    absent = [name for name, present in required.items() if not present]
    checks.add(
        "RASTER_COG_STRUCTURE",
        INFO,
        not absent,
        "the structural indicators of a COG are present"
        if not absent
        else "structural indicators absent: " + ", ".join(absent),
        {**inspection.cog_indicators, "absent": absent},
    )
    return RasterValidation(checks=checks, inspection=inspection)
