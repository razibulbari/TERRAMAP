"""Apply a display configuration to reprojected raster values.

The renderer receives values and a boolean validity mask from the resampling
step. It never reads source pixels and never changes them: the output is an
RGBA uint8 image for display only. NoData, uncovered pixels and unmapped
categorical values get alpha 0.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.modules.rendering.config import (
    RAMPS,
    RasterRenderConfig,
    parse_hex,
)


@dataclass(slots=True)
class RenderOutcome:
    rgba: np.ndarray
    valid_pixels: int
    transparent_pixels: int
    unmapped_pixels: int = 0


def _normalise(values: np.ndarray, minimum: float, maximum: float) -> np.ndarray:
    span = maximum - minimum
    scaled = (np.asarray(values, dtype=np.float64) - minimum) / span
    return np.clip(scaled, 0.0, 1.0)


def _ramp_colorise(normalised: np.ndarray, ramp: str) -> np.ndarray:
    stops = RAMPS[ramp]
    positions = np.array([position for position, _color in stops], dtype=np.float64)
    colours = np.array([colour for _position, colour in stops], dtype=np.float64)
    result = np.empty(normalised.shape + (3,), dtype=np.uint8)
    for channel in range(3):
        values = np.interp(normalised, positions, colours[:, channel])
        result[..., channel] = np.clip(np.rint(values), 0, 255).astype(np.uint8)
    return result


def render_rgba(
    values: np.ndarray,
    valid: np.ndarray,
    config: RasterRenderConfig,
    *,
    dtype: str,
) -> RenderOutcome:
    """Map reprojected values to an RGBA image according to ``config``."""
    data = np.asarray(values)
    mask = np.asarray(valid, dtype=bool)
    if data.ndim != 3 or mask.shape != data.shape:
        raise ValueError("values and valid mask must both be (height, width, bands)")
    height, width, bands = data.shape
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    unmapped = 0

    if config.mode == "rgb":
        assert config.bands is not None
        minimum, maximum = config.display_range(dtype)
        channel_valid = np.ones((height, width), dtype=bool)
        for output_channel, band_index in enumerate(config.bands):
            source = data[:, :, band_index]
            channel_valid &= mask[:, :, band_index]
            scaled = _normalise(source, minimum, maximum)
            rgba[:, :, output_channel] = np.clip(
                np.rint(scaled * 255.0), 0, 255
            ).astype(np.uint8)
        rgba[:, :, 3] = np.where(channel_valid, 255, 0)
        # A pixel is valid only when every displayed band is valid.
        valid_pixels = int(channel_valid.sum())
        return RenderOutcome(
            rgba=rgba,
            valid_pixels=valid_pixels,
            transparent_pixels=int(height * width - valid_pixels),
        )

    band = config.band
    source = data[:, :, band]
    band_valid = mask[:, :, band]

    if config.mode == "categorical":
        assert config.categories is not None
        mapped = np.zeros((height, width), dtype=bool)
        finite = np.isfinite(source) if np.issubdtype(source.dtype, np.floating) else np.ones_like(source, dtype=bool)
        for category in config.categories:
            colour = parse_hex(category.color)
            hit = band_valid & finite & (source == category.value)
            if not hit.any():
                continue
            rgba[hit, 0] = colour[0]
            rgba[hit, 1] = colour[1]
            rgba[hit, 2] = colour[2]
            rgba[hit, 3] = 255
            mapped |= hit
        unmapped = int((band_valid & ~mapped).sum())
        valid_pixels = int(mapped.sum())
        return RenderOutcome(
            rgba=rgba,
            valid_pixels=valid_pixels,
            transparent_pixels=int(height * width - valid_pixels),
            unmapped_pixels=unmapped,
        )

    minimum, maximum = config.display_range(dtype)
    normalised = _normalise(source, minimum, maximum)
    if config.mode == "grayscale":
        grey = np.clip(np.rint(normalised * 255.0), 0, 255).astype(np.uint8)
        rgba[:, :, 0] = grey
        rgba[:, :, 1] = grey
        rgba[:, :, 2] = grey
    else:
        rgba[:, :, :3] = _ramp_colorise(normalised, config.ramp)
    rgba[:, :, 3] = np.where(band_valid, 255, 0)
    valid_pixels = int(band_valid.sum())
    return RenderOutcome(
        rgba=rgba,
        valid_pixels=valid_pixels,
        transparent_pixels=int(height * width - valid_pixels),
    )


__all__ = ["RenderOutcome", "render_rgba"]
