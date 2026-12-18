"""The initial raster operation set (Mission 013, Workstream D).

Each operation declares its inputs, output, NoData behaviour, CRS behaviour,
memory profile, precision expectation and failure conditions. The declarations
are part of the API: `GET /processing/operations` returns them, so a client never
has to guess what an operation needs.

No operation reprojects. No operation invents a value. When an operation cannot
do what was asked, it raises with a stable code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

from app.modules.ingestion.raster_ops import MaskRule
from app.modules.ingestion.pixels import PixelBlock
from app.modules.processing.mosaic import POLICIES as MOSAIC_POLICIES
from app.modules.processing.resample import METHODS as RESAMPLING_METHODS

SUPPORTED_DTYPES = (
    "uint8",
    "uint16",
    "int16",
    "uint32",
    "int32",
    "float32",
    "float64",
)

OUTPUT_MASK = "uint8"
MASK_NODATA = 255.0


class ProcessingError(Exception):
    """A processing failure with a stable code and optional detail."""

    def __init__(self, code: str, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


@dataclass(frozen=True, slots=True)
class OperationSpec:
    name: str
    version: str
    title: str
    description: str
    output_kind: Literal["result", "raster"]
    output_dtype: str | None
    output_bands: int | None
    parameters: dict[str, str]
    crs_behaviour: str
    nodata_behaviour: str
    memory_note: str
    precision_note: str
    failure_conditions: tuple[str, ...]

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "title": self.title,
            "description": self.description,
            "output": {
                "kind": self.output_kind,
                "dtype": self.output_dtype,
                "bands": self.output_bands,
            },
            "parameters": self.parameters,
            "crs": self.crs_behaviour,
            "nodata": self.nodata_behaviour,
            "memory": self.memory_note,
            "precision": self.precision_note,
            "failures": list(self.failure_conditions),
        }


_CRS_SAME = "output uses the source CRS; no reprojection is performed or implied"
_NODATA_SKIP = "declared NoData and NaN are excluded from every statistic"
_MEMORY = (
    "the source is read in bounded windows; peak memory is one decoded window "
    "plus one working copy, never the whole raster"
)

OPERATIONS: dict[str, OperationSpec] = {
    "summary_statistics": OperationSpec(
        name="summary_statistics",
        version="1.0.0",
        title="Raster summary statistics",
        description="Count, range, mean and population standard deviation per band.",
        output_kind="result",
        output_dtype=None,
        output_bands=None,
        parameters={
            "bands": "optional list of band indexes (0-based); default all bands",
            "level": "overview level to read; default 0 (full resolution)",
            "ignore_nodata": "exclude NoData and NaN; default true",
        },
        crs_behaviour="not applicable; no output raster is written",
        nodata_behaviour=_NODATA_SKIP,
        memory_note=_MEMORY,
        precision_note=(
            "statistics are computed in float64; window means and variances are "
            "merged with the parallel Chan update, so a large offset does not "
            "erase the spread"
        ),
        failure_conditions=(
            "the band index is outside the raster",
            "the level does not exist",
            "the file is not decodable by the pixel reader",
        ),
    ),
    "masked_statistics": OperationSpec(
        name="masked_statistics",
        version="1.0.0",
        title="Masked statistics",
        description=(
            "Statistics for the pixels inside an inclusive value range of one band, "
            "and the count outside it."
        ),
        output_kind="result",
        output_dtype=None,
        output_bands=None,
        parameters={
            "band": "band index (0-based); default 0",
            "minimum": "inclusive lower bound; optional",
            "maximum": "inclusive upper bound; optional",
            "outside": "select outside the range instead of inside; default false",
            "level": "overview level to read; default 0",
            "ignore_nodata": "exclude NoData and NaN; default true",
        },
        crs_behaviour="not applicable; no output raster is written",
        nodata_behaviour="NoData and NaN are never selected, in either mode",
        memory_note=_MEMORY,
        precision_note="as summary_statistics",
        failure_conditions=(
            "neither minimum nor maximum is given",
            "minimum is greater than maximum",
            "the band index is outside the raster",
        ),
    ),
    "range_mask": OperationSpec(
        name="range_mask",
        version="1.0.0",
        title="NoData-aware range mask",
        description=(
            "Write a uint8 mask of one band: 1 inside the inclusive range, 0 outside, "
            f"{int(MASK_NODATA)} where the source is NoData or NaN."
        ),
        output_kind="raster",
        output_dtype=OUTPUT_MASK,
        output_bands=1,
        parameters={
            "band": "band index (0-based); default 0",
            "minimum": "inclusive lower bound; optional",
            "maximum": "inclusive upper bound; optional",
            "outside": "select outside the range instead of inside; default false",
        },
        crs_behaviour=_CRS_SAME,
        nodata_behaviour=(
            f"NoData and NaN become {int(MASK_NODATA)} in the output; a real value "
            "outside the range becomes 0, so the two are never confused"
        ),
        memory_note=_MEMORY,
        precision_note="the comparison uses the source sample values, widened to float64",
        failure_conditions=(
            "neither minimum nor maximum is given",
            "minimum is greater than maximum",
            "the source dtype is not supported",
            "the source CRS is missing",
        ),
    ),
    "window_extract": OperationSpec(
        name="window_extract",
        version="1.0.0",
        title="Window extraction",
        description="Copy one rectangular window to a new GeoTIFF in the source dtype.",
        output_kind="raster",
        output_dtype="source dtype",
        output_bands=1,
        parameters={
            "column": "window left edge, in pixels; default 0",
            "row": "window top edge, in pixels; default 0",
            "width": "window width in pixels; required",
            "height": "window height in pixels; required",
            "level": "overview level to read; default 0",
        },
        crs_behaviour=(
            "the output carries the source CRS and georeferencing shifted to the "
            "window origin; no reprojection"
        ),
        nodata_behaviour="the declared NoData value is copied unchanged",
        memory_note=_MEMORY,
        precision_note="pixel values are copied without arithmetic, so they are exact",
        failure_conditions=(
            "the window starts outside the raster",
            "width or height is not positive",
            "the window is clipped by the raster edge; ask for a window inside it",
            "the source CRS or georeferencing is missing",
        ),
    ),
    "mosaic": OperationSpec(
        name="mosaic",
        version="1.0.0",
        title="Windowed raster mosaic",
        description=(
            "Combine aligned rasters into one GeoTIFF on their common grid with an "
            "explicit overlap policy."
        ),
        output_kind="raster",
        output_dtype="source dtype (floating point for mean)",
        output_bands=None,
        parameters={
            "sources": "optional ordered list of asset UUIDs; must include the job asset; the primary asset alone when omitted",
            "overlap_policy": "first, priority, last, min, max or mean; default first",
            "continuous": "must be true for mean overlap; default false",
            "output_nodata": "number used where no source has a valid pixel; optional",
        },
        crs_behaviour=(
            "all sources must share one CRS and one pixel grid; the output keeps that "
            "CRS and no reprojection is performed"
        ),
        nodata_behaviour=(
            "each source's NoData/NaN is excluded; pixels with no valid source become "
            "the explicit output NoData value"
        ),
        memory_note=(
            "one output window plus one source window per intersecting source; source "
            "pixels outside the window are not decoded"
        ),
        precision_note=(
            "first/last/min/max keep exact source values; mean is float64 and only "
            "allowed for continuous floating-point data"
        ),
        failure_conditions=(
            "sources differ in CRS, pixel size, grid alignment, band count or sample type",
            "mean is requested for integer or categorical data",
            "no output NoData value can be determined",
            "a source is outside the raster or unreadable",
        ),
    ),
    "reproject": OperationSpec(
        name="reproject",
        version="1.0.0",
        title="Raster reprojection and resampling",
        description=(
            "Transform a raster to an explicit target CRS and grid with a declared "
            "resampling method."
        ),
        output_kind="raster",
        output_dtype="source dtype",
        output_bands=None,
        parameters={
            "target_srid": "target EPSG code; required",
            "resolution": "[x, y] positive output pixel size in target CRS units; required",
            "method": "nearest, bilinear, average or mode; default nearest",
            "categorical": "true refuses interpolating methods; default true",
            "extent": "optional [minx, miny, maxx, maxy] in the target CRS",
            "output_nodata": "number for pixels with no valid source sample; optional",
        },
        crs_behaviour=(
            "an explicit horizontal coordinate transformation through the PROJ plan; "
            "vertical/compound CRS conversion is refused (V-02)"
        ),
        nodata_behaviour=(
            "source NoData/NaN is excluded; samples with no valid source become the "
            "explicit output NoData value"
        ),
        memory_note=(
            "windowed output reads bounded source windows; the reference path is not a "
            "performance replacement for GDAL on very large rasters"
        ),
        precision_note=(
            "nearest preserves values exactly; bilinear/average are float64 and only "
            "allowed for continuous data; mode is exact for categorical data"
        ),
        failure_conditions=(
            "the transformation needs an unavailable grid or is refused",
            "a vertical or compound CRS is requested",
            "an interpolating method is requested for categorical data",
            "no output NoData value can be determined",
        ),
    ),
}


def get_operation(name: str) -> OperationSpec:
    try:
        return OPERATIONS[name]
    except KeyError:
        raise ProcessingError(
            "UNKNOWN_OPERATION",
            f"unknown operation {name!r}; available: {', '.join(sorted(OPERATIONS))}",
            {"operation": name},
        ) from None


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProcessingError(
            "PROCESSING_PARAMETER_INVALID", f"{name} must be a number", {"parameter": name}
        )
    return float(value)


def _integer(value: Any, name: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProcessingError(
            "PROCESSING_PARAMETER_INVALID", f"{name} must be an integer", {"parameter": name}
        )
    if minimum is not None and value < minimum:
        raise ProcessingError(
            "PROCESSING_PARAMETER_INVALID",
            f"{name} must be at least {minimum}",
            {"parameter": name, "value": value},
        )
    return value


def _reject_unknown(parameters: dict[str, Any], spec: OperationSpec) -> None:
    unknown = sorted(set(parameters) - set(spec.parameters))
    if unknown:
        raise ProcessingError(
            "PROCESSING_PARAMETER_INVALID",
            f"unknown parameter(s) for {spec.name}: {', '.join(unknown)}",
            {"unknown": unknown},
        )


def validate_parameters(name: str, parameters: dict[str, Any] | None) -> dict[str, Any]:
    """Return normalised parameters, or raise with a stable code."""
    spec = get_operation(name)
    raw = dict(parameters or {})
    _reject_unknown(raw, spec)

    if name == "summary_statistics":
        normalized: dict[str, Any] = {
            "level": _integer(raw.get("level", 0), "level", minimum=0),
            "ignore_nodata": bool(raw.get("ignore_nodata", True)),
        }
        bands = raw.get("bands")
        if bands is not None:
            if not isinstance(bands, list) or not bands:
                raise ProcessingError(
                    "PROCESSING_PARAMETER_INVALID",
                    "bands must be a non-empty list of band indexes",
                    {"parameter": "bands"},
                )
            normalized["bands"] = sorted(
                {_integer(band, "bands", minimum=0) for band in bands}
            )
        return normalized

    if name in ("masked_statistics", "range_mask"):
        minimum = raw.get("minimum")
        maximum = raw.get("maximum")
        if minimum is None and maximum is None:
            raise ProcessingError(
                "PROCESSING_PARAMETER_INVALID",
                "at least one of minimum or maximum is required",
                {"operation": name},
            )
        normalized = {
            "band": _integer(raw.get("band", 0), "band", minimum=0),
            "outside": bool(raw.get("outside", False)),
        }
        if minimum is not None:
            normalized["minimum"] = _number(minimum, "minimum")
        if maximum is not None:
            normalized["maximum"] = _number(maximum, "maximum")
        if (
            "minimum" in normalized
            and "maximum" in normalized
            and normalized["minimum"] > normalized["maximum"]
        ):
            raise ProcessingError(
                "PROCESSING_PARAMETER_INVALID",
                "minimum is greater than maximum",
                {"minimum": normalized["minimum"], "maximum": normalized["maximum"]},
            )
        if name == "masked_statistics":
            normalized["level"] = _integer(raw.get("level", 0), "level", minimum=0)
            normalized["ignore_nodata"] = bool(raw.get("ignore_nodata", True))
        return normalized

    if name == "window_extract":
        return {
            "column": _integer(raw.get("column", 0), "column", minimum=0),
            "row": _integer(raw.get("row", 0), "row", minimum=0),
            "width": _integer(raw["width"], "width", minimum=1) if "width" in raw else _raise_missing("width"),
            "height": _integer(raw["height"], "height", minimum=1) if "height" in raw else _raise_missing("height"),
            "level": _integer(raw.get("level", 0), "level", minimum=0),
        }

    if name == "mosaic":
        import uuid as _uuid

        normalized_mosaic: dict[str, Any] = {
            "overlap_policy": raw.get("overlap_policy", "first"),
            "continuous": bool(raw.get("continuous", False)),
        }
        if normalized_mosaic["overlap_policy"] not in MOSAIC_POLICIES:
            raise ProcessingError(
                "PROCESSING_PARAMETER_INVALID",
                "overlap_policy must be one of " + ", ".join(MOSAIC_POLICIES),
                {"parameter": "overlap_policy"},
            )
        if "continuous" in raw and not isinstance(raw["continuous"], bool):
            raise ProcessingError(
                "PROCESSING_PARAMETER_INVALID",
                "continuous must be a boolean",
                {"parameter": "continuous"},
            )
        sources = raw.get("sources")
        if sources is not None:
            if not isinstance(sources, list) or not sources or len(sources) > 512:
                raise ProcessingError(
                    "PROCESSING_PARAMETER_INVALID",
                    "sources must be a non-empty list of at most 512 asset ids",
                    {"parameter": "sources"},
                )
            canonical: list[str] = []
            for item in sources:
                if not isinstance(item, str):
                    raise ProcessingError(
                        "PROCESSING_PARAMETER_INVALID",
                        "each source must be an asset id string",
                        {"parameter": "sources"},
                    )
                try:
                    parsed = str(_uuid.UUID(item))
                except ValueError:
                    raise ProcessingError(
                        "PROCESSING_PARAMETER_INVALID",
                        "each source must be a UUID",
                        {"parameter": "sources", "value": item},
                    ) from None
                if parsed in canonical:
                    raise ProcessingError(
                        "PROCESSING_PARAMETER_INVALID",
                        "a source asset is listed more than once",
                        {"parameter": "sources", "value": parsed},
                    )
                canonical.append(parsed)
            normalized_mosaic["sources"] = canonical
        else:
            normalized_mosaic["sources"] = []
        if raw.get("output_nodata") is not None:
            normalized_mosaic["output_nodata"] = _number(raw["output_nodata"], "output_nodata")
        return normalized_mosaic

    if name == "reproject":
        if "target_srid" not in raw:
            _raise_missing("target_srid")
        target_srid = _integer(raw["target_srid"], "target_srid", minimum=1)
        resolution = raw.get("resolution")
        if (
            not isinstance(resolution, (list, tuple))
            or len(resolution) != 2
        ):
            raise ProcessingError(
                "PROCESSING_PARAMETER_INVALID",
                "resolution must be a list of two positive numbers",
                {"parameter": "resolution"},
            )
        res_x = _number(resolution[0], "resolution")
        res_y = _number(resolution[1], "resolution")
        if res_x <= 0 or res_y <= 0:
            raise ProcessingError(
                "PROCESSING_PARAMETER_INVALID",
                "resolution values must be positive",
                {"parameter": "resolution"},
            )
        method = raw.get("method", "nearest")
        if method not in RESAMPLING_METHODS:
            raise ProcessingError(
                "PROCESSING_PARAMETER_INVALID",
                "method must be one of " + ", ".join(RESAMPLING_METHODS),
                {"parameter": "method"},
            )
        categorical = raw.get("categorical", True)
        if not isinstance(categorical, bool):
            raise ProcessingError(
                "PROCESSING_PARAMETER_INVALID",
                "categorical must be a boolean",
                {"parameter": "categorical"},
            )
        normalized_reproject: dict[str, Any] = {
            "target_srid": target_srid,
            "resolution": [res_x, res_y],
            "method": method,
            "categorical": categorical,
        }
        if raw.get("extent") is not None:
            extent = raw["extent"]
            if not isinstance(extent, (list, tuple)) or len(extent) != 4:
                raise ProcessingError(
                    "PROCESSING_PARAMETER_INVALID",
                    "extent must be [minx, miny, maxx, maxy]",
                    {"parameter": "extent"},
                )
            bounds = [_number(item, "extent") for item in extent]
            if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
                raise ProcessingError(
                    "PROCESSING_PARAMETER_INVALID",
                    "extent min values must be below max values",
                    {"parameter": "extent"},
                )
            normalized_reproject["extent"] = bounds
        if raw.get("output_nodata") is not None:
            normalized_reproject["output_nodata"] = _number(
                raw["output_nodata"], "output_nodata"
            )
        return normalized_reproject

    raise ProcessingError("UNKNOWN_OPERATION", f"unknown operation {name!r}")


def _raise_missing(name: str) -> int:
    raise ProcessingError(
        "PROCESSING_PARAMETER_INVALID",
        f"{name} is required",
        {"parameter": name},
    )


def mask_rule(parameters: dict[str, Any]) -> MaskRule:
    return MaskRule(
        minimum=parameters.get("minimum"),
        maximum=parameters.get("maximum"),
        outside=bool(parameters.get("outside", False)),
    )


def mask_array(block: PixelBlock, parameters: dict[str, Any]) -> np.ndarray:
    """The mask block for one window: 1 selected, 0 not selected, 255 NoData.

    The caller reads the single band to mask, so the block has one band even when
    the parameter names a band in the source raster.
    """
    if block.data.shape[2] == 1:
        values = block.data[:, :, 0]
    else:
        values = block.data[:, :, parameters["band"]]
    rule = mask_rule(parameters)
    selected = rule.apply(values, nodata=block.nodata)
    nodata = np.zeros(values.shape, dtype=bool)
    if block.nodata is not None:
        nodata |= np.asarray(values, dtype=np.float64) == block.nodata
    if np.issubdtype(values.dtype, np.floating):
        nodata |= np.isnan(values)
    output = np.zeros(values.shape, dtype=np.uint8)
    output[selected] = 1
    output[nodata] = int(MASK_NODATA)
    return output[:, :, np.newaxis]


__all__ = [
    "MASK_NODATA",
    "OPERATIONS",
    "OUTPUT_MASK",
    "OperationSpec",
    "ProcessingError",
    "SUPPORTED_DTYPES",
    "get_operation",
    "mask_array",
    "mask_rule",
    "validate_parameters",
]
