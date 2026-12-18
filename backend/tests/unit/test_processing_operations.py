"""The declared operation set and its parameter rules."""

from __future__ import annotations

import numpy as np
import pytest

from app.modules.ingestion.pixels import PixelBlock
from app.modules.processing.operations import (
    MASK_NODATA,
    OPERATIONS,
    ProcessingError,
    get_operation,
    mask_array,
    validate_parameters,
)


def _block(values: np.ndarray, nodata: float | None) -> PixelBlock:
    return PixelBlock(
        data=values[:, :, np.newaxis],
        column=0,
        row=0,
        width=int(values.shape[1]),
        height=int(values.shape[0]),
        level=0,
        clipped=False,
        band_indices=(0,),
        nodata=nodata,
        bytes_read=0,
        blocks_read=0,
        source_size=0,
        compression="NONE",
        tiled=False,
    )


def test_every_operation_declares_its_contract():
    assert set(OPERATIONS) == {
        "summary_statistics",
        "masked_statistics",
        "range_mask",
        "window_extract",
        "mosaic",
        "reproject",
    }
    for spec in OPERATIONS.values():
        described = spec.describe()
        for key in ("name", "version", "output", "parameters", "crs", "nodata",
                    "memory", "precision", "failures"):
            assert key in described
        assert described["failures"], spec.name
        assert described["parameters"], spec.name
        if spec.output_kind == "raster":
            assert spec.output_dtype
            if spec.name in ("range_mask", "window_extract"):
                assert spec.output_bands == 1
            else:
                assert spec.output_bands is None


def test_unknown_operation_is_refused():
    with pytest.raises(ProcessingError) as raised:
        get_operation("warp")
    assert raised.value.code == "UNKNOWN_OPERATION"


def test_unknown_parameters_are_refused():
    with pytest.raises(ProcessingError) as raised:
        validate_parameters("range_mask", {"minimum": 1, "smooth": True})
    assert raised.value.code == "PROCESSING_PARAMETER_INVALID"
    assert "smooth" in raised.value.message


def test_range_mask_needs_a_bound_and_a_consistent_range():
    with pytest.raises(ProcessingError):
        validate_parameters("range_mask", {})
    with pytest.raises(ProcessingError):
        validate_parameters("range_mask", {"minimum": 10, "maximum": 5})
    normalized = validate_parameters("range_mask", {"maximum": 5})
    assert normalized == {"band": 0, "outside": False, "maximum": 5.0}


def test_numbers_must_be_numbers():
    with pytest.raises(ProcessingError):
        validate_parameters("range_mask", {"minimum": "1"})
    with pytest.raises(ProcessingError):
        validate_parameters("range_mask", {"minimum": True})


def test_window_extract_requires_width_and_height():
    with pytest.raises(ProcessingError) as raised:
        validate_parameters("window_extract", {"column": 0, "row": 0})
    assert raised.value.code == "PROCESSING_PARAMETER_INVALID"
    params = validate_parameters(
        "window_extract", {"column": 3, "row": 4, "width": 10, "height": 11}
    )
    assert params == {"column": 3, "row": 4, "width": 10, "height": 11, "level": 0}


def test_statistics_bands_are_sorted_and_deduplicated():
    params = validate_parameters("summary_statistics", {"bands": [2, 0, 2]})
    assert params["bands"] == [0, 2]
    assert params["level"] == 0
    assert params["ignore_nodata"] is True


def test_mask_array_separates_nodata_from_out_of_range():
    values = np.array([[1, 2, 50], [65535, 3, 0]], dtype="uint16")
    block = _block(values, 65535.0)
    mask = mask_array(block, {"band": 0, "minimum": 2, "maximum": 10})
    assert mask.shape == (2, 3, 1)
    assert mask[0, 0, 0] == 0  # below the range
    assert mask[0, 1, 0] == 1  # inside
    assert mask[0, 2, 0] == 0  # above the range
    assert mask[1, 0, 0] == MASK_NODATA  # nodata
    assert mask[1, 1, 0] == 1
    assert mask[1, 2, 0] == 0


def test_mask_array_treats_nan_as_nodata():
    values = np.array([[np.nan, 5.0]], dtype="float32")
    block = _block(values, None)
    mask = mask_array(block, {"band": 0, "minimum": 0, "maximum": 10})
    assert mask[0, 0, 0] == MASK_NODATA
    assert mask[0, 1, 0] == 1


def test_outside_mode_still_never_selects_nodata():
    values = np.array([[1, 2, 65535]], dtype="uint16")
    block = _block(values, 65535.0)
    mask = mask_array(block, {"band": 0, "minimum": 1, "maximum": 1, "outside": True})
    assert mask[0, 0, 0] == 0
    assert mask[0, 1, 0] == 1
    assert mask[0, 2, 0] == MASK_NODATA
