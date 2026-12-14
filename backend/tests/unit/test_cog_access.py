"""COG access: local windows, HTTP ranges, overviews and tile reads.

A local HTTP server with byte-range support stands in for a COG host. The values
read over HTTP must equal the values read from the file, and a server that
ignores ranges must be refused rather than read whole.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.modules.ingestion.pixels import PixelAccessError, open_raster, open_raster_url
from tests.support.range_server import serve

pytestmark = pytest.mark.unit

GENERATED = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "external" / "generated"
COG = GENERATED / "gdal_cog_uint16.tif"
requires_cog = pytest.mark.skipif(not COG.exists(), reason="the generated COG fixture is not present")


@requires_cog
def test_a_window_reads_a_small_part_of_the_cog():
    reader = open_raster(COG)
    size = COG.stat().st_size
    block = reader.read_window(256, 256, 256, 256)
    assert block.bytes_read < size * 0.35
    assert block.blocks_read == 1
    assert block.describe()["tiled"] is True
    reader.source.close()


@requires_cog
def test_a_window_matches_the_same_region_of_a_full_read():
    reader = open_raster(COG)
    window = reader.read_window(300, 200, 64, 48)
    full = reader.read_level(0)
    assert np.array_equal(window.band(0), full.band(0)[200:248, 300:364])
    reader.source.close()


@requires_cog
def test_an_overview_costs_less_than_the_full_resolution_read():
    reader = open_raster(COG)
    full = reader.read_level(0)
    overview = reader.read_level(2)
    assert overview.shape[:2] == (128, 128)
    assert overview.bytes_read < full.bytes_read
    reader.source.close()


@requires_cog
def test_the_best_level_is_chosen_for_a_pixel_budget():
    reader = open_raster(COG)
    assert reader.best_level_for(512 * 512) == 0
    assert reader.best_level_for(256 * 256) == 1
    assert reader.best_level_for(128 * 128) == 2
    reader.source.close()


@requires_cog
def test_http_range_access_matches_local_access():
    local = open_raster(COG)
    expected = local.read_window(128, 320, 96, 64)
    server, base = serve(GENERATED)
    try:
        remote = open_raster_url(f"{base}/{COG.name}")
        assert remote.source.size == COG.stat().st_size
        block = remote.read_window(128, 320, 96, 64)
        assert np.array_equal(block.data, expected.data)
        assert remote.source.read_requests > 1
        assert block.bytes_read < COG.stat().st_size
        # The same request twice reads the same values.
        again = remote.read_window(128, 320, 96, 64)
        assert np.array_equal(again.data, block.data)
        remote.source.close()
    finally:
        server.shutdown()
        server.server_close()
    local.source.close()


@requires_cog
def test_a_server_that_ignores_ranges_is_refused():
    server, base = serve(GENERATED, ignore_ranges=True)
    try:
        with pytest.raises(PixelAccessError) as caught:
            open_raster_url(f"{base}/{COG.name}")
        assert caught.value.situation == "RASTER_RANGE_UNSUPPORTED"
    finally:
        server.shutdown()
        server.server_close()


@requires_cog
def test_http_read_of_a_missing_path_fails_explicitly():
    server, base = serve(GENERATED)
    try:
        with pytest.raises((PixelAccessError, OSError)):
            open_raster_url(f"{base}/not-a-file.tif")
    finally:
        server.shutdown()
        server.server_close()
