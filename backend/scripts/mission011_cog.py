"""Measure COG access: local windows, HTTP ranges, overviews and tile reads.

    .venv/Scripts/python backend/scripts/mission011_cog.py --out docs/quality/mission-011-cog.json

The COG is validated with rio-cogeo when that tool is available, so the file is
not called a COG on the strength of this project's own indicators. HTTP access
uses a local server that supports byte ranges, which is the behaviour a COG host
must have; the script also records what happens when a server ignores ranges.
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
import tempfile
import time
import tracemalloc
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "tests" / "fixtures" / "external" / "generated"
sys.path.insert(0, str(ROOT))

from app.modules.ingestion.pixels import (  # noqa: E402
    PixelAccessError,
    open_raster,
    open_raster_url,
)
from tests.support.range_server import serve  # noqa: E402

COG = GENERATED / "gdal_cog_uint16.tif"


def timed(function):  # noqa: ANN001, ANN201
    tracemalloc.start()
    started = time.perf_counter()
    try:
        result = function()
    finally:
        elapsed = (time.perf_counter() - started) * 1000
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    return result, elapsed, peak / 1024


def validate_cog(path: Path) -> dict:
    """Ask rio-cogeo for a verdict, if it is installed."""
    try:
        from rio_cogeo.cogeo import cog_validate
    except ImportError:
        return {"available": False, "reason": "rio-cogeo is not installed in this environment"}
    valid, errors, warnings = cog_validate(str(path), quiet=True)
    return {
        "available": True,
        "is_cog": bool(valid),
        "errors": list(errors),
        "warnings": list(warnings),
    }


def make_large_raster(directory: Path, width: int = 4096, height: int = 4096) -> Path:
    """A clearly synthetic uncompressed raster, used only for the memory test."""
    import struct

    path = directory / "synthetic-large.tif"
    row = bytes((x * 7) % 251 for x in range(width))
    rows_per_strip = 64
    strip_count = (height + rows_per_strip - 1) // rows_per_strip
    strips = [row * min(rows_per_strip, height - index * rows_per_strip) for index in range(strip_count)]

    header_size = 8
    ifd_size = 2 + 10 * 12 + 4 + (strip_count * 4 * 2)
    data_start = header_size + ifd_size
    offsets = []
    position = data_start
    for strip in strips:
        offsets.append(position)
        position += len(strip)

    body = bytearray(b"II" + struct.pack("<HI", 42, 8))
    tags = [
        (256, 4, (width,)),
        (257, 4, (height,)),
        (258, 3, (8,)),
        (259, 3, (1,)),
        (262, 3, (1,)),
        (273, 4, tuple(offsets)),
        (277, 3, (1,)),
        (278, 4, (rows_per_strip,)),
        (279, 4, tuple(len(strip) for strip in strips)),
        (284, 3, (1,)),
    ]
    body += struct.pack("<H", len(tags))
    overflow: list[tuple[int, bytes]] = []
    for tag, kind, values in tags:
        payload = struct.pack("<" + ("H" if kind == 3 else "I") * len(values), *values)
        if len(payload) <= 4:
            body += struct.pack("<HHI", tag, kind, len(values)) + payload.ljust(4, b"\x00")
        else:
            position = len(body)
            body += struct.pack("<HHI", tag, kind, len(values)) + b"\x00\x00\x00\x00"
            overflow.append((position, payload))
    body += b"\x00\x00\x00\x00"
    for position, payload in overflow:
        struct.pack_into("<I", body, position + 8, len(body))
        body += payload
    body += b"\x00" * (data_start - len(body))
    for strip in strips:
        body += strip
    path.write_bytes(bytes(body))
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    payload: dict = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "cog": str(COG.relative_to(ROOT)),
    }

    if COG.exists():
        payload["validation"] = validate_cog(COG)
        reader = open_raster(COG)
        payload["structure"] = reader.describe()
        payload["overview_levels"] = reader.overview_levels()

        full, full_ms, full_peak = timed(lambda: reader.read_level(0))
        payload["local_full_read"] = {
            "ms": round(full_ms, 3),
            "peak_kib": round(full_peak, 1),
            "bytes_read": full.bytes_read,
            "file_bytes": COG.stat().st_size,
        }
        window, window_ms, window_peak = timed(lambda: reader.read_window(256, 256, 256, 256))
        payload["local_window_256"] = {
            "ms": round(window_ms, 3),
            "peak_kib": round(window_peak, 1),
            "bytes_read": window.bytes_read,
            "blocks_read": window.blocks_read,
            "fraction_of_file": round(window.bytes_read / COG.stat().st_size, 4),
        }
        tile, tile_ms, tile_peak = timed(lambda: reader.read_window(0, 0, 256, 256))
        payload["local_single_tile"] = {
            "ms": round(tile_ms, 3),
            "peak_kib": round(tile_peak, 1),
            "bytes_read": tile.bytes_read,
            "blocks_read": tile.blocks_read,
        }
        overviews = {}
        for level, level_width, level_height in reader.overview_levels():
            block, elapsed, peak = timed(lambda level=level: reader.read_level(level))
            overviews[str(level)] = {
                "size": [level_width, level_height],
                "ms": round(elapsed, 3),
                "peak_kib": round(peak, 1),
                "bytes_read": block.bytes_read,
            }
        payload["overview_reads"] = overviews
        payload["best_level_for_128x128"] = reader.best_level_for(128 * 128)

        # HTTP range access against a local range-capable server.
        server, base = serve(COG.parent)
        try:
            url = f"{base}/{COG.name}"
            remote = open_raster_url(url)
            block, elapsed, peak = timed(lambda: remote.read_window(256, 256, 256, 256))
            payload["http_range"] = {
                "supported": True,
                "ms": round(elapsed, 3),
                "peak_kib": round(peak, 1),
                "bytes_read": block.bytes_read,
                "http_requests": remote.source.read_requests,
                "same_values_as_local": bool((block.data == window.data).all()),
                "url": "http://127.0.0.1:<ephemeral>/" + COG.name,
            }
            remote.source.close()
        finally:
            server.shutdown()
            server.server_close()
        reader.source.close()
    else:
        payload["validation"] = {"available": False, "reason": "the COG fixture is not present"}

    # A windowed read on a large uncompressed file: memory must follow the
    # window, not the file.
    with tempfile.TemporaryDirectory() as temporary:
        large = make_large_raster(Path(temporary))
        reader = open_raster(large)
        block, elapsed, peak = timed(lambda: reader.read_window(2048, 2048, 256, 256))
        full, full_elapsed, full_peak = timed(lambda: reader.read_window(0, 0, 4096, 4096))
        payload["large_uncompressed"] = {
            "file_bytes": large.stat().st_size,
            "window_256_ms": round(elapsed, 3),
            "window_256_peak_kib": round(peak, 1),
            "window_256_bytes_read": block.bytes_read,
            "window_256_fraction": round(block.bytes_read / large.stat().st_size, 5),
            "full_ms": round(full_elapsed, 3),
            "full_peak_kib": round(full_peak, 1),
        }
        reader.source.close()

    # A server that ignores ranges must be refused, not silently read whole.
    with tempfile.TemporaryDirectory() as temporary:
        copy = Path(temporary) / COG.name
        shutil.copy(COG, copy)
        server, base = serve(Path(temporary), ignore_ranges=True)
        try:
            try:
                open_raster_url(f"{base}/{COG.name}")
                payload["http_range_ignored"] = {"refused": False}
            except PixelAccessError as error:
                payload["http_range_ignored"] = {
                    "refused": True,
                    "situation": error.situation,
                    "message": error.errors[0]["message"] if error.errors else str(error),
                }
        finally:
            server.shutdown()
            server.server_close()

    Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in payload.items() if key not in {"structure"}}, indent=2)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
