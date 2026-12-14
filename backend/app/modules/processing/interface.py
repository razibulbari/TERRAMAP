"""The unified processing input (Mission 013, Workstream A).

One object answers, for an eligible asset: what is it, what CRS does it declare,
what are its dimensions and bands, which overviews exist, what NoData does it
declare, and how do I read one window. The numerical work is delegated to the
existing pixel reader and raster operations; this module only opens the door.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, BinaryIO

from app.modules.ingestion.pixels import PixelBlock, RasterPixels, open_raster_stream
from app.modules.processing.operations import ProcessingError, SUPPORTED_DTYPES
from app.modules.storage.base import StorageBackend


@dataclass(slots=True)
class ProcessingInput:
    asset_id: str
    storage_key: str
    reader: RasterPixels
    handle: BinaryIO
    crs_srid: int
    origin: tuple[float, float] | None
    pixel_size: tuple[float, float] | None
    declared_nodata: float | None

    # -- inspection ------------------------------------------------------

    @property
    def width(self) -> int:
        return self.reader.width

    @property
    def height(self) -> int:
        return self.reader.height

    @property
    def bands(self) -> int:
        return self.reader.bands

    @property
    def dtype(self) -> str:
        return str(self.reader.dtype)

    @property
    def nodata(self) -> float | None:
        return self.reader.nodata if self.reader.nodata is not None else self.declared_nodata

    @property
    def bytes_read(self) -> int:
        return int(getattr(self.reader.source, "bytes_read", 0))

    def overview_levels(self) -> list[dict[str, int]]:
        return [
            {"level": level, "width": width, "height": height}
            for level, width, height in self.reader.overview_levels()
        ]

    def describe(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "crs": f"EPSG:{self.crs_srid}",
            "width": self.width,
            "height": self.height,
            "bands": self.bands,
            "dtype": self.dtype,
            "nodata": self.nodata,
            "origin": list(self.origin) if self.origin else None,
            "pixel_size": list(self.pixel_size) if self.pixel_size else None,
            "overviews": self.overview_levels(),
        }

    def level_size(self, level: int) -> tuple[int, int]:
        if level < 0 or level >= len(self.reader.levels):
            raise ProcessingError(
                "PROCESSING_LEVEL_NOT_FOUND",
                f"level {level} does not exist; the raster has {len(self.reader.levels)} level(s)",
                {"level": level},
            )
        entry = self.reader.levels[level]
        return entry.width, entry.height

    def read(
        self,
        column: int,
        row: int,
        width: int,
        height: int,
        *,
        level: int = 0,
        bands: tuple[int, ...] | None = None,
    ) -> PixelBlock:
        return self.reader.read_window(
            column, row, width, height, level=level, bands=bands
        )

    def close(self) -> None:
        try:
            self.reader.source.close()
        finally:
            self.handle.close()


def open_processing_input(
    storage: StorageBackend,
    *,
    asset_id: str,
    storage_key: str,
    crs_srid: int,
    transform: dict[str, Any] | None,
    nodata: float | None,
) -> ProcessingInput:
    """Open an asset for processing without copying it into memory."""
    handle = storage.get(storage_key)
    try:
        reader = open_raster_stream(handle)
    except Exception:
        handle.close()
        raise
    dtype = str(reader.dtype)
    if dtype not in SUPPORTED_DTYPES:
        reader.source.close()
        handle.close()
        raise ProcessingError(
            "RASTER_DTYPE_UNSUPPORTED",
            f"the processing pipeline does not support {dtype} samples",
            {"dtype": dtype, "supported": list(SUPPORTED_DTYPES)},
        )
    origin = None
    pixel_size = None
    if transform:
        raw_origin = transform.get("origin")
        raw_scale = transform.get("pixel_size")
        if isinstance(raw_origin, (list, tuple)) and len(raw_origin) == 2:
            origin = (float(raw_origin[0]), float(raw_origin[1]))
        if isinstance(raw_scale, (list, tuple)) and len(raw_scale) == 2:
            pixel_size = (float(raw_scale[0]), float(raw_scale[1]))
    return ProcessingInput(
        asset_id=asset_id,
        storage_key=storage_key,
        reader=reader,
        handle=handle,
        crs_srid=int(crs_srid),
        origin=origin,
        pixel_size=pixel_size,
        declared_nodata=nodata,
    )


__all__ = ["ProcessingInput", "open_processing_input"]
