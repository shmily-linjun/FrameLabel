"""Versioned image-analysis metrics (T28/fork.131, Qt-free).

All formulas are intentionally explicit and dependency-light (NumPy only):

* RGB is converted to luma with ITU-R BT.601: ``Y = 0.299 R + 0.587 G +
  0.114 B`` on float values in ``[0, 255]``.
* Brightness / exposure / contrast / dynamic range are computed from ``Y``.
* Laplacian variance and Tenengrad use 3x3 stencils on **interior** pixels
  (the 1-pixel border is excluded, so no padding convention leaks into the
  score).  Images smaller than 3x3 in either dimension report ``0.0``.
* Histograms are 256-bin counts over uint8 channels; the gray histogram uses
  the rounded, clipped luma.

The constants below are written into every report (``definitions``) together
with ``ANALYSIS_VERSION``/``CONTRACT_VERSION``; changing any formula or
threshold requires bumping ``ANALYSIS_VERSION`` and documenting the change.
"""

from __future__ import annotations

from typing import Any

import numpy as np

ANALYSIS_VERSION = "1.0.0"
CONTRACT_VERSION = 1
OVEREXPOSED_THRESHOLD = 250.0
UNDEREXPOSED_THRESHOLD = 5.0
GRAYSCALE_WEIGHTS = (0.299, 0.587, 0.114)
HISTOGRAM_BINS = 256

DEFINITIONS: dict[str, Any] = {
    "grayscale": (
        "ITU-R BT.601 luma Y = 0.299*R + 0.587*G + 0.114*B "
        "(RGB in [0,255], Y in [0,255])"
    ),
    "mean_brightness": "mean(Y)",
    "contrast": "population standard deviation of Y",
    "dynamic_range": "max(Y) - min(Y) in [0,255]",
    "overexposed_threshold": OVEREXPOSED_THRESHOLD,
    "overexposed_fraction": (
        "fraction of pixels with Y >= "
        f"{OVEREXPOSED_THRESHOLD:g}"
    ),
    "underexposed_threshold": UNDEREXPOSED_THRESHOLD,
    "underexposed_fraction": (
        "fraction of pixels with Y <= "
        f"{UNDEREXPOSED_THRESHOLD:g}"
    ),
    "laplacian_variance": (
        "population variance of the 3x3 4-neighbour Laplacian "
        "(0,1,0 / 1,-4,1 / 0,1,0) over interior Y pixels; 0.0 if "
        "width or height < 3"
    ),
    "tenengrad": (
        "mean(Gx^2 + Gy^2) of 3x3 Sobel gradients over interior Y "
        "pixels; 0.0 if width or height < 3"
    ),
    "histograms": (
        "256-bin uint8 counts: r/g/b from the RGB channels; gray from "
        "clip(round(Y), 0, 255)"
    ),
    "orientation": (
        "EXIF orientation applied before analysis; alpha discarded; "
        "images converted to 8-bit RGB"
    ),
    "versions": {
        "contract_version": CONTRACT_VERSION,
        "analysis_version": ANALYSIS_VERSION,
    },
}


class MetricError(ValueError):
    """Raised when metric input arrays have an unsupported shape/type."""


def _as_gray(gray: Any) -> np.ndarray:
    array = np.asarray(gray, dtype=np.float64)
    if array.ndim != 2:
        raise MetricError(f"gray image must be 2-D, got shape {array.shape}")
    if array.size == 0:
        raise MetricError("gray image is empty")
    return array


def rgb_to_gray(rgb: Any) -> np.ndarray:
    """Convert an ``(H, W, 3)`` RGB array in [0,255] to float luma."""

    array = np.asarray(rgb, dtype=np.float64)
    if array.ndim != 3 or array.shape[2] != 3:
        raise MetricError(f"RGB image must have shape (H, W, 3), got {array.shape}")
    if array.size == 0:
        raise MetricError("RGB image is empty")
    weights = np.asarray(GRAYSCALE_WEIGHTS, dtype=np.float64)
    return array @ weights


def brightness_metrics(
    gray: Any,
    *,
    overexposed_threshold: float = OVEREXPOSED_THRESHOLD,
    underexposed_threshold: float = UNDEREXPOSED_THRESHOLD,
) -> dict[str, float]:
    """Return brightness/exposure/contrast/dynamic-range metrics for luma."""

    luma = _as_gray(gray)
    total = luma.size
    return {
        "mean_brightness": float(np.mean(luma)),
        "min_brightness": float(np.min(luma)),
        "max_brightness": float(np.max(luma)),
        "contrast": float(np.std(luma)),
        "dynamic_range": float(np.max(luma) - np.min(luma)),
        "overexposed_fraction": float(
            np.count_nonzero(luma >= overexposed_threshold) / total
        ),
        "underexposed_fraction": float(
            np.count_nonzero(luma <= underexposed_threshold) / total
        ),
    }


def laplacian_variance(gray: Any) -> float:
    """Population variance of the interior 3x3 Laplacian response."""

    luma = _as_gray(gray)
    height, width = luma.shape
    if height < 3 or width < 3:
        return 0.0
    response = (
        4.0 * luma[1:-1, 1:-1]
        - luma[:-2, 1:-1]
        - luma[2:, 1:-1]
        - luma[1:-1, :-2]
        - luma[1:-1, 2:]
    )
    return float(np.var(response))


def tenengrad(gray: Any) -> float:
    """Mean squared Sobel gradient magnitude (gradient energy)."""

    luma = _as_gray(gray)
    height, width = luma.shape
    if height < 3 or width < 3:
        return 0.0
    top, middle, bottom = luma[:-2], luma[1:-1], luma[2:]
    gx = (
        (top[:, 2:] + 2.0 * middle[:, 2:] + bottom[:, 2:])
        - (top[:, :-2] + 2.0 * middle[:, :-2] + bottom[:, :-2])
    )
    gy = (
        (bottom[:, :-2] + 2.0 * bottom[:, 1:-1] + bottom[:, 2:])
        - (top[:, :-2] + 2.0 * top[:, 1:-1] + top[:, 2:])
    )
    return float(np.mean(gx * gx + gy * gy))


def _counts(channel: np.ndarray) -> list[int]:
    values = np.clip(np.rint(channel), 0, 255).astype(np.uint8)
    return [int(value) for value in np.bincount(values.ravel(), minlength=256)]


def histograms(rgb: Any, gray: Any) -> dict[str, list[int]]:
    """Return 256-bin RGB + rounded-luma histograms as plain int lists."""

    image = np.asarray(rgb, dtype=np.float64)
    if image.ndim != 3 or image.shape[2] != 3:
        raise MetricError(f"RGB image must have shape (H, W, 3), got {image.shape}")
    luma = _as_gray(gray)
    if luma.shape != image.shape[:2]:
        raise MetricError("gray and RGB shapes do not match")
    return {
        "gray": _counts(luma),
        "r": _counts(image[:, :, 0]),
        "g": _counts(image[:, :, 1]),
        "b": _counts(image[:, :, 2]),
    }
