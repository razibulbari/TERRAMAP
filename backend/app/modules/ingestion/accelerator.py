"""Optional Rust accelerator for raster window statistics.

The NumPy implementation in `raster_ops.py` is the reference. This module adds a
second, faster path through the compiled extension `terramap_spatial`, and it is
**never used unless it is selected explicitly**:

- `TERRAMAP_RASTER_STATISTICS_BACKEND=rust` selects it for the application.
- A direct call to `rust_band_statistics` selects it for one call.

If the extension is missing or broken, the result is an explicit error. There is
no silent fallback, because a caller must not believe it used a backend it did
not use. A parity test compares both paths on every supported data type.

Interface, kept deliberately small:

| Function | Input | Output |
|---|---|---|
| `status()` | none | availability, version, reason, module path |
| `rust_band_statistics(values, nodata, ignore_nodata)` | 1-D NumPy array | `BandStatistics` |
| `rust_block_statistics(block, ignore_nodata)` | `PixelBlock` | `BandStatistics` per band |
| `rust_mask_statistics(values, rule, nodata, band)` | 1-D array and a `MaskRule` | mask result dict |
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from functools import lru_cache
from types import ModuleType
from typing import Any

import numpy as np

from app.modules.ingestion.pixels import PixelAccessError

MODULE_NAME = "terramap_spatial"
BUILD_HINT = (
    "Build the extension from backend/rust/terramap-spatial with "
    "`python -m maturin develop --release`, or set "
    "TERRAMAP_RASTER_STATISTICS_BACKEND=numpy."
)

# dtype name -> exported Rust function. The generic float64 function is used for
# float64 so the interface has one obvious name for the common case.
_RUST_FUNCTIONS: dict[str, str] = {
    "uint8": "band_statistics_u8",
    "uint16": "band_statistics_u16",
    "uint32": "band_statistics_u32",
    "int8": "band_statistics_i8",
    "int16": "band_statistics_i16",
    "int32": "band_statistics_i32",
    "float32": "band_statistics_f32",
    "float64": "band_statistics",
}

SUPPORTED_DTYPES = tuple(_RUST_FUNCTIONS)


@dataclass(frozen=True, slots=True)
class AcceleratorStatus:
    available: bool
    version: str | None
    reason: str | None
    module_file: str | None
    gil_release_threshold: int | None

    def describe(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "module": MODULE_NAME,
            "version": self.version,
            "reason": self.reason,
            "module_file": self.module_file,
            "gil_release_threshold": self.gil_release_threshold,
        }


@lru_cache(maxsize=1)
def _load() -> tuple[ModuleType | None, str | None]:
    try:
        module = importlib.import_module(MODULE_NAME)
    except ImportError as error:
        return None, f"{MODULE_NAME} is not installed: {error}. {BUILD_HINT}"
    except Exception as error:  # noqa: BLE001 - a broken build must be reported
        return None, f"{MODULE_NAME} failed to import: {type(error).__name__}: {error}. {BUILD_HINT}"
    return module, None


def _module() -> ModuleType:
    module, reason = _load()
    if module is None:
        raise PixelAccessError(
            "RASTER_ACCELERATOR_UNAVAILABLE",
            reason or f"{MODULE_NAME} is not available",
        )
    return module


def status() -> AcceleratorStatus:
    module, reason = _load()
    if module is None:
        return AcceleratorStatus(
            available=False,
            version=None,
            reason=reason,
            module_file=None,
            gil_release_threshold=None,
        )
    return AcceleratorStatus(
        available=True,
        version=str(getattr(module, "__version__", module.version())),
        reason=None,
        module_file=str(getattr(module, "__file__", None)),
        gil_release_threshold=int(getattr(module, "gil_release_threshold", lambda: 0)()),
    )


def is_available() -> bool:
    return status().available


def backend_name() -> str:
    """The configured statistics backend: `numpy` by default, or `rust`."""
    from app.core.config import get_settings

    return get_settings().raster_statistics_backend


# --------------------------------------------------------------------------
# Calls
# --------------------------------------------------------------------------


def _as_float_array(values: Any) -> np.ndarray:
    array = np.asarray(values)
    if array.dtype.name not in _RUST_FUNCTIONS:
        raise PixelAccessError(
            "RASTER_STATISTICS_DTYPE_UNSUPPORTED",
            f"the Rust statistics kernel does not support {array.dtype.name}; "
            f"supported types are {', '.join(SUPPORTED_DTYPES)}",
            {"dtype": array.dtype.name},
        )
    return array


def _contiguous(array: np.ndarray) -> tuple[np.ndarray, bool]:
    """Return a C-contiguous array. A copy is made only when it is needed."""
    if array.flags["C_CONTIGUOUS"]:
        return array, False
    return np.ascontiguousarray(array), True


def _call(function: str, *args: Any, **kwargs: Any) -> Any:
    try:
        return getattr(_module(), function)(*args, **kwargs)
    except PixelAccessError:
        raise
    except (TypeError, ValueError) as error:
        raise PixelAccessError(
            "RASTER_STATISTICS_INVALID",
            f"the Rust statistics kernel refused the input: {error}",
        ) from error


def rust_band_statistics(
    values: Any,
    *,
    band: int = 0,
    nodata: float | None = None,
    ignore_nodata: bool = True,
) -> Any:
    """One band through the Rust kernel. Results match `band_statistics`."""
    from app.modules.ingestion.raster_ops import BandStatistics

    array = _as_float_array(values)
    if array.ndim != 1:
        array = array.reshape(-1)
    contiguous, _copied = _contiguous(array)
    result = _call(
        _RUST_FUNCTIONS[contiguous.dtype.name],
        contiguous,
        nodata=nodata,
        ignore_nodata=ignore_nodata,
    )
    nodata_count = int(result.total - result.valid)
    return BandStatistics(
        band=band,
        total=int(result.total),
        valid_count=int(result.valid),
        nodata_count=nodata_count,
        minimum=result.minimum,
        maximum=result.maximum,
        mean=result.mean,
        stddev=result.stddev,
        sum=result.sum,
        sum_of_squares=result.sum_of_squares,
    )


def rust_block_statistics(block: Any, *, ignore_nodata: bool = True) -> list[Any]:
    """Every band of a window, one kernel call per band."""
    return [
        rust_band_statistics(
            block.data[:, :, index],
            band=block.band_indices[index],
            nodata=block.nodata,
            ignore_nodata=ignore_nodata,
        )
        for index in range(block.data.shape[2])
    ]


def rust_mask_statistics(
    values: Any,
    rule: Any,
    *,
    nodata: float | None = None,
    band: int = 0,
) -> dict[str, Any]:
    """The MaskRule evaluation through the Rust kernel."""
    array = _as_float_array(values)
    if array.ndim != 1:
        array = array.reshape(-1)
    contiguous, _copied = _contiguous(array)
    if contiguous.dtype.name != "float64":
        # The mask kernel is float64 only. The conversion is explicit and it is
        # the caller's array, never the caller's buffer.
        contiguous = contiguous.astype("float64")
    result = _call(
        "mask_statistics_f64",
        contiguous,
        minimum=rule.minimum,
        maximum=rule.maximum,
        outside=rule.outside,
        nodata=nodata,
    )
    statistics = result.statistics
    return {
        "mask": {
            "minimum": rule.minimum,
            "maximum": rule.maximum,
            "outside": rule.outside,
        },
        "selected": int(result.selected),
        "excluded": int(result.excluded),
        "statistics": {
            "band": band,
            "total": int(statistics.total),
            "valid": int(statistics.valid),
            "nodata": int(statistics.total - statistics.valid),
            "minimum": statistics.minimum,
            "maximum": statistics.maximum,
            "mean": statistics.mean,
            "stddev": statistics.stddev,
            "sum": statistics.sum,
            "sum_of_squares": statistics.sum_of_squares,
        },
    }
