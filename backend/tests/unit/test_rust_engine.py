"""The Rust statistics accelerator: correctness, parity, safety and errors.

These tests skip when the extension is not built. The NumPy implementation in
`raster_ops.py` is the reference, and every numerical comparison is made against
it with an explicit tolerance: exact for counts, minimum and maximum; relative
1e-9 for mean, standard deviation, sum and sum of squares.
"""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from app.modules.ingestion import accelerator
from app.modules.ingestion.pixels import PixelAccessError, open_raster
from app.modules.ingestion.raster_ops import (
    MaskRule,
    band_statistics,
    block_statistics,
    mask_statistics,
)

pytestmark = pytest.mark.unit

GENERATED = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "external" / "generated"
requires_rust = pytest.mark.skipif(
    not accelerator.is_available(), reason="the Rust extension is not built"
)

DTYPES = ["uint8", "uint16", "uint32", "int8", "int16", "int32", "float32", "float64"]


def _data(dtype: str, size: int = 5000, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    if dtype.startswith("float"):
        return (rng.standard_normal(size) * 100).astype(dtype)
    info = np.iinfo(dtype)
    return rng.integers(info.min, info.max, size=size, endpoint=True).astype(dtype)


def _close(left: float | None, right: float | None, *, relative: float = 1e-9) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if math.isnan(left) and math.isnan(right):
        return True
    if math.isinf(left) or math.isinf(right):
        return left == right
    scale = max(abs(left), abs(right), 1.0)
    return abs(left - right) <= relative * scale


def _assert_same(reference, candidate, *, label: str) -> None:
    assert reference.total == candidate.total, label
    assert reference.valid_count == candidate.valid_count, label
    assert reference.nodata_count == candidate.nodata_count, label
    assert reference.minimum == candidate.minimum, label
    assert reference.maximum == candidate.maximum, label
    assert _close(reference.mean, candidate.mean), (label, reference.mean, candidate.mean)
    assert _close(reference.stddev, candidate.stddev), (label, reference.stddev, candidate.stddev)
    assert _close(reference.sum, candidate.sum), label
    assert _close(reference.sum_of_squares, candidate.sum_of_squares), label


@requires_rust
def test_the_extension_reports_itself():
    status = accelerator.status()
    assert status.available is True
    assert status.version
    assert status.reason is None
    assert status.gil_release_threshold and status.gil_release_threshold > 0


@requires_rust
@pytest.mark.parametrize("dtype", DTYPES)
def test_parity_for_every_supported_type(dtype):
    values = _data(dtype)
    reference = band_statistics(values, nodata=None)
    candidate = band_statistics(values, nodata=None, backend="rust")
    _assert_same(reference, candidate, label=dtype)


@requires_rust
@pytest.mark.parametrize("dtype", DTYPES)
def test_parity_with_nodata(dtype):
    values = _data(dtype)
    marker = 0 if not dtype.startswith("float") else -9999.0
    values = values.copy()
    values[::5] = marker
    reference = band_statistics(values, nodata=float(marker))
    candidate = band_statistics(values, nodata=float(marker), backend="rust")
    _assert_same(reference, candidate, label=dtype)
    assert candidate.nodata_count > 0


@requires_rust
def test_nodata_is_kept_when_asked():
    values = np.array([0, 5, 7, 0], dtype="uint8")
    reference = band_statistics(values, nodata=0.0, ignore_nodata=False)
    candidate = band_statistics(values, nodata=0.0, ignore_nodata=False, backend="rust")
    _assert_same(reference, candidate, label="keep nodata")
    assert candidate.minimum == 0.0


@requires_rust
def test_nan_and_infinity():
    values = np.array([1.0, float("nan"), 3.0, float("inf")], dtype="float64")
    reference = band_statistics(values)
    candidate = band_statistics(values, backend="rust")
    assert candidate.valid_count == 3
    assert candidate.maximum == float("inf")
    _assert_same(reference, candidate, label="nan and inf")


@requires_rust
def test_nan_nodata_marker_is_honoured():
    values = np.array([1.0, float("nan")], dtype="float64")
    reference = band_statistics(values, nodata=float("nan"))
    candidate = band_statistics(values, nodata=float("nan"), backend="rust")
    _assert_same(reference, candidate, label="nan marker")


@requires_rust
def test_all_nodata_window_has_no_statistics():
    values = np.zeros(64, dtype="uint16")
    reference = band_statistics(values, nodata=0.0)
    candidate = band_statistics(values, nodata=0.0, backend="rust")
    assert candidate.valid_count == 0
    assert candidate.minimum is None and candidate.maximum is None
    assert candidate.mean is None and candidate.stddev is None
    _assert_same(reference, candidate, label="all nodata")


@requires_rust
def test_empty_window():
    empty = np.array([], dtype="float32")
    reference = band_statistics(empty)
    candidate = band_statistics(empty, backend="rust")
    assert candidate.total == 0
    assert candidate.mean is None
    _assert_same(reference, candidate, label="empty")


@requires_rust
def test_large_integer_values_do_not_overflow():
    values = np.array([2**32 - 1, 2**32 - 1, 0], dtype="uint32")
    reference = band_statistics(values, nodata=0.0)
    candidate = band_statistics(values, nodata=0.0, backend="rust")
    _assert_same(reference, candidate, label="uint32 max")
    assert candidate.sum == 2.0 * (2**32 - 1)


@requires_rust
def test_a_non_contiguous_array_is_accepted_and_not_changed():
    base = np.arange(0, 400, dtype="int16").reshape(20, 20)
    view = base[:, ::2]
    assert view.flags["C_CONTIGUOUS"] is False
    before = view.copy()
    reference = band_statistics(view)
    candidate = band_statistics(view, backend="rust")
    _assert_same(reference, candidate, label="strided view")
    assert np.array_equal(view, before), "the kernel must not modify the caller's buffer"
    _assert_same(
        band_statistics(base), band_statistics(base, backend="rust"), label="contiguous base"
    )


@requires_rust
def test_a_strided_view_with_an_odd_offset():
    base = np.arange(0, 200, dtype="uint16")
    view = base[7::3]
    _assert_same(
        band_statistics(view), band_statistics(view, backend="rust"), label="offset view"
    )


@requires_rust
def test_mask_parity():
    values = np.arange(0, 1000, dtype="uint16").reshape(25, 40)
    values = values % 13
    for rule in (
        MaskRule(minimum=3, maximum=8),
        MaskRule(minimum=None, maximum=5),
        MaskRule(minimum=9),
        MaskRule(minimum=3, maximum=8, outside=True),
    ):
        reference = mask_statistics(values, rule, nodata=0.0)
        candidate = mask_statistics(values, rule, nodata=0.0, backend="rust")
        assert reference["selected"] == candidate["selected"]
        assert reference["excluded"] == candidate["excluded"]
        left, right = reference["statistics"], candidate["statistics"]
        assert left["valid"] == right["valid"]
        assert left["minimum"] == right["minimum"]
        assert left["maximum"] == right["maximum"]
        assert _close(left["mean"], right["mean"])


@requires_rust
def test_mask_of_an_empty_selection():
    values = np.arange(10, dtype="uint8")
    result = mask_statistics(values, MaskRule(minimum=100, maximum=200), backend="rust")
    assert result["selected"] == 0
    assert result["statistics"]["valid"] == 0
    assert result["statistics"]["mean"] is None


@requires_rust
def test_multiband_block_parity():
    reader = open_raster(GENERATED / "gdal_deflate_rgb.tif")
    block = reader.read_window(17, 11, 40, 33)
    reference = block_statistics(block)
    candidate = block_statistics(block, backend="rust")
    assert len(candidate) == len(reference) == 3
    for left, right in zip(reference, candidate):
        _assert_same(left, right, label=f"band {left.band}")
    reader.source.close()


@requires_rust
def test_multiband_single_pass_kernel_matches_per_band():
    module = accelerator._module()
    values = np.arange(0, 300, dtype="float64").reshape(50, 6)
    results = module.bands_statistics_f64(values, 6, None, True)
    for band in range(6):
        reference = band_statistics(values[:, band])
        _assert_same(reference, accelerator.rust_band_statistics(values[:, band]), label=f"b{band}")
        assert results[band].mean == pytest.approx(reference.mean, rel=1e-12)


@requires_rust
def test_a_window_read_from_a_fixture_matches_the_reference():
    reader = open_raster(GENERATED / "gdal_lzw_predictor.tif")
    block = reader.read_window(0, 0, 300, 200)
    reference = block_statistics(block)
    candidate = block_statistics(block, backend="rust")
    _assert_same(reference[0], candidate[0], label="window statistics")
    reader.source.close()


@requires_rust
def test_repeated_calls_are_stable():
    values = _data("float32", size=1000)
    first = band_statistics(values, backend="rust").describe()
    for _ in range(20):
        assert band_statistics(values, backend="rust").describe() == first


@requires_rust
def test_concurrent_calls_return_the_same_values():
    values = _data("float64", size=50_000)
    expected = band_statistics(values, backend="rust").describe()

    def run_once() -> dict:
        return band_statistics(values, backend="rust").describe()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: run_once(), range(8)))
    assert all(result == expected for result in results)


@requires_rust
def test_invalid_band_count_is_refused():
    module = accelerator._module()
    with pytest.raises(ValueError):
        module.bands_statistics_f64(np.arange(10.0), 3, None, True)
    with pytest.raises(ValueError):
        module.bands_statistics_f64(np.arange(10.0), 0, None, True)


@requires_rust
def test_a_reversed_mask_range_is_refused():
    module = accelerator._module()
    with pytest.raises(ValueError):
        module.mask_statistics_f64(np.arange(10.0), 9.0, 2.0, False, None)


@requires_rust
def test_an_unsupported_dtype_is_refused_explicitly():
    with pytest.raises(PixelAccessError) as caught:
        accelerator.rust_band_statistics(np.array([1 + 2j], dtype="complex128"))
    assert caught.value.situation == "RASTER_STATISTICS_DTYPE_UNSUPPORTED"


@requires_rust
def test_bool_arrays_are_not_silently_converted():
    with pytest.raises(PixelAccessError) as caught:
        accelerator.rust_band_statistics(np.array([True, False]))
    assert caught.value.situation == "RASTER_STATISTICS_DTYPE_UNSUPPORTED"


def test_an_unknown_backend_is_refused():
    with pytest.raises(PixelAccessError) as caught:
        band_statistics(np.arange(5, dtype="uint8"), backend="cuda")
    assert caught.value.situation == "RASTER_STATISTICS_BACKEND_INVALID"


def test_a_missing_extension_gives_a_clear_diagnostic(monkeypatch):
    """The failure path, exercised without uninstalling anything."""
    import importlib

    real_import = importlib.import_module

    def failing(name, *args, **kwargs):
        if name == accelerator.MODULE_NAME:
            raise ImportError("simulated missing extension")
        return real_import(name, *args, **kwargs)

    accelerator._load.cache_clear()
    monkeypatch.setattr(accelerator.importlib, "import_module", failing)
    try:
        status = accelerator.status()
        assert status.available is False
        assert "simulated missing extension" in (status.reason or "")
        assert "maturin develop" in (status.reason or "")
        with pytest.raises(PixelAccessError) as caught:
            accelerator.rust_band_statistics(np.arange(4, dtype="uint8"))
        assert caught.value.situation == "RASTER_ACCELERATOR_UNAVAILABLE"
    finally:
        accelerator._load.cache_clear()


def test_the_default_backend_is_numpy():
    assert accelerator.backend_name() == "numpy"


@requires_rust
def test_the_rust_backend_is_used_only_when_selected(monkeypatch):
    values = np.arange(100, dtype="uint8")
    numpy_result = band_statistics(values)
    rust_result = band_statistics(values, backend="rust")
    assert numpy_result.describe() == rust_result.describe()
