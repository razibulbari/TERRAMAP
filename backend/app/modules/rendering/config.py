"""Raster display configuration (Mission 023).

A display configuration is separate from source raster values. It selects a
band (or three bands for RGB), a colour mapping and a display range. It never
changes the asset, the derived product or the stored pixels.

The configuration is stored as a versioned ``style`` row linked from the
published layer (``layer.default_style_id``). The JSON document lives under
the ``terramap_raster_render`` key of ``style.maplibre_style``; no schema
migration is needed and old style rows remain as history. Every configuration
change creates a new style row, so the cache key and the tile URL change.

Rules:

- Missing ranges are refused for continuous rasters. For an unsigned 8-bit RGB
  raster the full type range 0..255 is used and labelled as such.
- Categorical rendering needs an explicit category-to-colour mapping. A valid
  pixel whose value is not mapped is rendered transparent, never given an
  invented colour.
- Categorical mode refuses interpolating resampling.
- Colours are ``#rrggbb`` strings.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

STYLE_KEY = "terramap_raster_render"
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_CATEGORIES = 256
ALLOWED_RESAMPLING = ("nearest", "bilinear")
RENDER_MODES = ("grayscale", "ramp", "categorical", "rgb")

RGB = tuple[int, int, int]
RampStops = list[tuple[float, RGB]]

# Named display ramps. They are display choices, not measurements.
RAMPS: dict[str, RampStops] = {
    "greys": [(0.0, (0, 0, 0)), (1.0, (255, 255, 255))],
    "terrain": [
        (0.0, (0, 97, 71)),
        (0.25, (60, 140, 90)),
        (0.5, (220, 200, 120)),
        (0.75, (160, 110, 70)),
        (1.0, (255, 255, 255)),
    ],
    "blue_green": [
        (0.0, (8, 48, 107)),
        (0.5, (49, 163, 160)),
        (1.0, (237, 248, 177)),
    ],
    "magma": [
        (0.0, (0, 0, 4)),
        (0.35, (81, 18, 124)),
        (0.7, (227, 80, 92)),
        (1.0, (252, 253, 191)),
    ],
}


class RenderConfigError(ValueError):
    """A display configuration that cannot be used as written."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class RasterCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: float
    color: str = Field(min_length=7, max_length=7)
    label: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def _valid(self) -> "RasterCategory":
        if not isinstance(self.color, str) or not HEX_COLOR.match(self.color):
            raise ValueError("category color must be a #rrggbb string")
        if self.value != self.value:  # NaN
            raise ValueError("category value must be a finite number")
        return self


class RasterRenderConfig(BaseModel):
    """Validated display configuration for one published raster layer."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["grayscale", "ramp", "categorical", "rgb"] = "grayscale"
    band: int = Field(default=0, ge=0, le=63)
    bands: list[int] | None = Field(
        default=None, description="Three band indexes (R, G, B) for rgb mode"
    )
    ramp: str = "greys"
    categories: list[RasterCategory] | None = None
    display_min: float | None = None
    display_max: float | None = None
    resampling: Literal["nearest", "bilinear"] = "nearest"

    @model_validator(mode="after")
    def _validate_mode(self) -> "RasterRenderConfig":
        if self.display_min is not None and self.display_max is not None:
            if not (self.display_min < self.display_max):
                raise ValueError("display_min must be smaller than display_max")
            for value in (self.display_min, self.display_max):
                if value != value or value in (float("inf"), float("-inf")):
                    raise ValueError("display range values must be finite")
        if self.mode == "rgb":
            if self.bands is None or len(self.bands) != 3:
                raise ValueError("rgb mode needs exactly three band indexes in 'bands'")
            if any(isinstance(value, bool) or not isinstance(value, int) for value in self.bands):
                raise ValueError("rgb bands must be integer indexes")
            if self.categories is not None:
                raise ValueError("categories are not valid for rgb mode")
            if (self.display_min is None) != (self.display_max is None):
                raise ValueError("display_min and display_max must be given together")
        else:
            if self.bands is not None:
                raise ValueError("bands is only valid for rgb mode")
            if self.mode == "categorical":
                if not self.categories:
                    raise ValueError("categorical mode needs a non-empty categories mapping")
                if len(self.categories) > MAX_CATEGORIES:
                    raise ValueError(f"at most {MAX_CATEGORIES} categories are supported")
                seen: set[float] = set()
                for category in self.categories:
                    if category.value in seen:
                        raise ValueError(f"duplicate category value {category.value}")
                    seen.add(category.value)
                if self.resampling != "nearest":
                    raise ValueError(
                        "categorical mode refuses interpolating resampling; use nearest"
                    )
                if self.display_min is not None or self.display_max is not None:
                    raise ValueError("display range is not used by categorical mode")
            else:
                if self.categories is not None:
                    raise ValueError("categories are only valid for categorical mode")
                if self.display_min is None or self.display_max is None:
                    raise ValueError(
                        "grayscale and ramp modes need an explicit display_min and display_max"
                    )
                if self.mode == "ramp" and self.ramp not in RAMPS:
                    raise ValueError(
                        f"unknown ramp {self.ramp!r}; use one of {', '.join(sorted(RAMPS))}"
                    )
                if self.mode == "grayscale" and self.ramp not in RAMPS:
                    raise ValueError(
                        f"unknown ramp {self.ramp!r}; use one of {', '.join(sorted(RAMPS))}"
                    )
        return self

    @property
    def categorical(self) -> bool:
        return self.mode == "categorical"

    def display_range(self, dtype: str) -> tuple[float, float]:
        """The stretch range, or an explicit error when it is missing."""
        if self.display_min is not None and self.display_max is not None:
            return float(self.display_min), float(self.display_max)
        if self.mode == "rgb" and dtype == "uint8":
            return 0.0, 255.0
        raise RenderConfigError(
            "RENDER_CONFIG_INVALID",
            "the display range is missing and the raster is not an unsigned 8-bit RGB image",
            {"mode": self.mode, "dtype": dtype},
        )

    def validate_against(self, *, bands: int, dtype: str) -> None:
        """Check the configuration against the actual raster profile."""
        if bands <= 0:
            raise RenderConfigError("RENDER_CONFIG_INVALID", "the raster has no bands")
        if self.mode == "rgb":
            assert self.bands is not None
            for index in self.bands:
                if index < 0 or index >= bands:
                    raise RenderConfigError(
                        "RENDER_CONFIG_BAND_NOT_FOUND",
                        f"band {index} is outside the {bands} band(s) of the raster",
                        {"band": index, "bands": bands},
                    )
            if dtype != "uint8" and (
                self.display_min is None or self.display_max is None
            ):
                raise RenderConfigError(
                    "RENDER_CONFIG_INVALID",
                    "RGB rendering of a non-uint8 raster needs display_min and display_max",
                    {"dtype": dtype},
                )
        else:
            if self.band < 0 or self.band >= bands:
                raise RenderConfigError(
                    "RENDER_CONFIG_BAND_NOT_FOUND",
                    f"band {self.band} is outside the {bands} band(s) of the raster",
                    {"band": self.band, "bands": bands},
                )
            # Categorical rendering maps explicit values; it has no display
            # range and must not require one.
            if self.mode == "categorical":
                return
            self.display_range(dtype)

    def canonical_json(self) -> str:
        return json.dumps(
            self.model_dump(mode="json", exclude_none=True),
            sort_keys=True,
            separators=(",", ":"),
        )

    def config_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()[:16]

    def legend(self) -> dict[str, Any]:
        if self.mode == "categorical":
            assert self.categories is not None
            return {
                "kind": "categories",
                "entries": [
                    {
                        "label": item.label or f"Value {item.value:g}",
                        "color": item.color,
                        "value": item.value,
                    }
                    for item in self.categories
                ],
            }
        if self.mode == "grayscale" or self.mode == "ramp":
            stops = RAMPS[self.ramp if self.mode == "ramp" else "greys"]
            assert self.display_min is not None and self.display_max is not None
            return {
                "kind": "continuous",
                "ramp": "greys" if self.mode == "grayscale" else self.ramp,
                "minimum": self.display_min,
                "maximum": self.display_max,
                "entries": [
                    {"label": f"{self.display_min:g}", "color": _hex(stops[0][1])},
                    {"label": f"{self.display_max:g}", "color": _hex(stops[-1][1])},
                ],
            }
        return {
            "kind": "rgb",
            "bands": list(self.bands or []),
            "entries": [
                {"label": "Red band", "color": "#d64545"},
                {"label": "Green band", "color": "#3fa35b"},
                {"label": "Blue band", "color": "#3f6fd6"},
            ],
        }


def _hex(color: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)


def parse_hex(color: str) -> RGB:
    if not isinstance(color, str) or not HEX_COLOR.match(color):
        raise RenderConfigError("RENDER_CONFIG_INVALID", f"invalid colour {color!r}")
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def style_render_payload(config: RasterRenderConfig) -> dict[str, Any]:
    """The JSON document stored on a style row for a raster render config."""
    return {
        "version": 8,
        "sources": {},
        "layers": [],
        STYLE_KEY: config.model_dump(mode="json", exclude_none=True),
    }


def style_from_document(style: Any) -> RasterRenderConfig:
    """Read and validate the render config from one style row."""
    if style is None:
        raise RenderConfigError(
            "RASTER_RENDER_CONFIG_MISSING",
            "the published layer has no default style row, so it has no display configuration",
        )
    document = style.maplibre_style if hasattr(style, "maplibre_style") else style
    if not isinstance(document, dict) or STYLE_KEY not in document:
        raise RenderConfigError(
            "RASTER_RENDER_CONFIG_MISSING",
            "the default style has no raster rendering configuration",
        )
    raw = document[STYLE_KEY]
    if not isinstance(raw, dict):
        raise RenderConfigError(
            "RASTER_RENDER_CONFIG_INVALID", "the raster rendering configuration is not an object"
        )
    try:
        return RasterRenderConfig.model_validate(raw)
    except Exception as error:  # noqa: BLE001 - pydantic ValidationError and ValueErrors
        raise RenderConfigError(
            "RASTER_RENDER_CONFIG_INVALID",
            f"the stored raster rendering configuration is invalid: {error}",
        ) from None


@dataclass(frozen=True, slots=True)
class RenderKeyMaterial:
    layer_id: str
    version_id: str
    asset_sha256: str
    style_id: str
    style_version: int
    config_hash: str
    tile_size: int
    target_srid: int = 3857

    def layer_key(self) -> str:
        payload = "|".join(
            [
                self.layer_id,
                self.version_id,
                self.asset_sha256,
                self.style_id,
                str(self.style_version),
                self.config_hash,
                str(self.tile_size),
                f"EPSG:{self.target_srid}",
                "v1",
            ]
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def render_key(self) -> str:
        return self.layer_key()[:16]

    def tile_key(self, z: int, x: int, y: int) -> str:
        return f"{self.layer_key()}:{z}/{x}/{y}"

    def etag(self, z: int, x: int, y: int) -> str:
        digest = hashlib.sha256(f"{self.tile_key(z, x, y)}".encode("utf-8")).hexdigest()
        return '"' + digest[:32] + '"'


__all__ = [
    "ALLOWED_RESAMPLING",
    "MAX_CATEGORIES",
    "RAMPS",
    "RENDER_MODES",
    "RenderConfigError",
    "RenderKeyMaterial",
    "RasterCategory",
    "RasterRenderConfig",
    "STYLE_KEY",
    "parse_hex",
    "style_from_document",
    "style_render_payload",
]
