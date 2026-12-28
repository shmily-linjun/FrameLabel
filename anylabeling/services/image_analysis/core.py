"""Image-analysis input handling, orchestration and export (T28/fork.131).

This module is intentionally independent from annotation, training and
evaluation code: it only needs Pillow + NumPy and takes image directories,
image manifests or a single image as input.  It writes JSON/CSV reports and
never touches a dataset database, annotations or Qt.
"""

from __future__ import annotations

import copy
import csv
import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .metrics import (
    ANALYSIS_VERSION,
    CONTRACT_VERSION,
    DEFINITIONS,
    brightness_metrics,
    histograms,
    laplacian_variance,
    rgb_to_gray,
    tenengrad,
)

DEFAULT_EXTENSIONS: tuple[str, ...] = (
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".tif",
    ".tiff",
    ".webp",
)
CSV_COLUMNS: tuple[str, ...] = (
    "path",
    "relative_path",
    "name",
    "width",
    "height",
    "source_mode",
    "mean_brightness",
    "min_brightness",
    "max_brightness",
    "contrast",
    "dynamic_range",
    "overexposed_fraction",
    "underexposed_fraction",
    "laplacian_variance",
    "tenengrad",
    "error",
)
SUMMARY_METRICS: tuple[str, ...] = (
    "mean_brightness",
    "min_brightness",
    "max_brightness",
    "contrast",
    "dynamic_range",
    "overexposed_fraction",
    "underexposed_fraction",
    "laplacian_variance",
    "tenengrad",
)


class ImageAnalysisError(ValueError):
    """Raised when the analysis input is missing or unsupported."""


@dataclass(frozen=True)
class ImageInput:
    """Resolved input set for :func:`analyze_images`."""

    kind: str
    input_path: Path
    root: Path
    images: tuple[Path, ...]
    recursive: bool

    def relative_path(self, image: Path) -> str:
        """Path relative to ``root`` when inside it, else absolute posix."""

        try:
            return (
                Path(image)
                .resolve()
                .relative_to(self.root.resolve())
                .as_posix()
            )
        except (OSError, ValueError):
            return Path(image).resolve().as_posix()


def _normalize_extensions(
    extensions: Iterable[str] | None,
) -> tuple[str, ...]:
    if extensions is None:
        return DEFAULT_EXTENSIONS
    normalized = []
    for raw in extensions:
        value = str(raw).strip().lower()
        if not value:
            continue
        if not value.startswith("."):
            value = "." + value
        if value not in normalized:
            normalized.append(value)
    if not normalized:
        raise ImageAnalysisError("at least one image extension is required")
    return tuple(normalized)


def _is_hidden(relative: Path) -> bool:
    return any(part.startswith(".") for part in relative.parts)


def _manifest_entries(manifest_path: Path) -> list[Path]:
    try:
        text = manifest_path.read_text(encoding="utf-8")
    except OSError as error:
        raise ImageAnalysisError(
            f"could not read manifest {manifest_path}: {error}"
        ) from error
    entries: list[Any]
    if manifest_path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except ValueError as error:
            raise ImageAnalysisError(
                f"manifest is not valid JSON: {manifest_path}"
            ) from error
        if isinstance(data, dict):
            data = data.get("images", [])
        if not isinstance(data, list):
            raise ImageAnalysisError(
                "JSON manifest must be a list or an object with an "
                "'images' list"
            )
        entries = data
    else:
        entries = [
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
    resolved: list[Path] = []
    for entry in entries:
        if isinstance(entry, dict):
            entry = entry.get("path")
        if not isinstance(entry, str) or not entry.strip():
            raise ImageAnalysisError(
                f"invalid image entry in manifest {manifest_path}: {entry!r}"
            )
        candidate = Path(entry.strip()).expanduser()
        if not candidate.is_absolute():
            candidate = manifest_path.parent / candidate
        resolved.append(candidate)
    return resolved


def collect_input(
    input_path: str | Path,
    *,
    recursive: bool = True,
    extensions: Iterable[str] | None = None,
) -> ImageInput:
    """Resolve a directory, image manifest or single image to an input set."""

    path = Path(str(input_path)).expanduser()
    if not path.exists():
        raise ImageAnalysisError(f"input does not exist: {input_path}")
    path = path.resolve()
    allowed = _normalize_extensions(extensions)

    if path.is_dir():
        iterator = path.rglob("*") if recursive else path.iterdir()
        images: list[Path] = []
        for candidate in iterator:
            if not candidate.is_file():
                continue
            if candidate.suffix.lower() not in allowed:
                continue
            relative = candidate.relative_to(path)
            if _is_hidden(relative) or ".trash" in relative.parts:
                continue
            images.append(candidate)
        images.sort(key=lambda item: item.relative_to(path).as_posix().casefold())
        return ImageInput(
            kind="directory",
            input_path=path,
            root=path,
            images=tuple(images),
            recursive=recursive,
        )

    if path.suffix.lower() in allowed:
        return ImageInput(
            kind="image",
            input_path=path,
            root=path.parent,
            images=(path,),
            recursive=False,
        )

    manifest_images = _manifest_entries(path)
    return ImageInput(
        kind="manifest",
        input_path=path,
        root=path.parent,
        images=tuple(manifest_images),
        recursive=False,
    )


def _timestamp(now: Any = None) -> str:
    if now is None:
        return (
            datetime.now(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
    if isinstance(now, datetime):
        return (
            now.astimezone(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
    return str(now)


def _round(value: float) -> float:
    return round(float(value), 6)


def _analyze_one(
    image_path: Path,
    relative_path: str,
    *,
    include_histograms: bool,
) -> dict[str, Any]:
    """Analyze one image; return a metric entry or raise."""

    with Image.open(image_path) as raw:
        image = ImageOps.exif_transpose(raw)
        image.load()
        width, height = image.size
        source_mode = image.mode
        if image.mode == "P" and "transparency" in image.info:
            # Avoid Pillow's palette-transparency warning and keep the
            # intended composited appearance before dropping alpha.
            rgb_image = image.convert("RGBA").convert("RGB")
        else:
            rgb_image = image.convert("RGB")
        rgb = np.asarray(rgb_image, dtype="float64")
    gray = rgb_to_gray(rgb)
    brightness = brightness_metrics(gray)
    entry: dict[str, Any] = {
        "path": str(image_path.resolve()),
        "relative_path": relative_path,
        "name": image_path.name,
        "width": int(width),
        "height": int(height),
        "source_mode": source_mode,
        "mean_brightness": _round(brightness["mean_brightness"]),
        "min_brightness": _round(brightness["min_brightness"]),
        "max_brightness": _round(brightness["max_brightness"]),
        "contrast": _round(brightness["contrast"]),
        "dynamic_range": _round(brightness["dynamic_range"]),
        "overexposed_fraction": _round(
            brightness["overexposed_fraction"]
        ),
        "underexposed_fraction": _round(
            brightness["underexposed_fraction"]
        ),
        "laplacian_variance": _round(laplacian_variance(gray)),
        "tenengrad": _round(tenengrad(gray)),
    }
    if include_histograms:
        entry["histograms"] = histograms(rgb, gray)
    return entry


def analyze_image(
    image_path: str | Path,
    *,
    include_histograms: bool = True,
) -> dict[str, Any]:
    """Analyze a single image and return its report entry.

    Raises :class:`ImageAnalysisError` when the image cannot be decoded.
    """

    path = Path(str(image_path)).expanduser().resolve()
    if not path.is_file():
        raise ImageAnalysisError(f"image does not exist: {image_path}")
    try:
        return _analyze_one(
            path,
            path.name,
            include_histograms=include_histograms,
        )
    except (
        OSError,
        UnidentifiedImageError,
        ValueError,
        Image.DecompressionBombError,
    ) as error:
        raise ImageAnalysisError(
            f"could not analyze {path.name}: {error}"
        ) from error


def _error_entry(image_path: Path, relative_path: str, error: Exception) -> dict[str, Any]:
    return {
        "path": str(Path(image_path).resolve()),
        "relative_path": relative_path,
        "name": Path(image_path).name,
        "error": f"{type(error).__name__}: {error}",
    }


def _summarize(entries: list[dict[str, Any]]) -> dict[str, Any]:
    if not entries:
        return {
            "image_count": 0,
            "failed_count": 0,
            "total_pixels": 0,
            "metrics": {},
        }
    metrics: dict[str, dict[str, float]] = {}
    for key in SUMMARY_METRICS:
        values = [float(entry[key]) for entry in entries]
        metrics[key] = {
            "mean": _round(sum(values) / len(values)),
            "min": _round(min(values)),
            "max": _round(max(values)),
        }
    return {
        "image_count": len(entries),
        "failed_count": 0,
        "total_pixels": sum(
            int(entry["width"]) * int(entry["height"]) for entry in entries
        ),
        "metrics": metrics,
    }


def analyze_images(
    input_path: str | Path,
    *,
    recursive: bool = True,
    extensions: Iterable[str] | None = None,
    include_histograms: bool = True,
    now: Any = None,
) -> dict[str, Any]:
    """Analyze a directory/manifest/image set and return a versioned report.

    Per-image failures are captured in ``images[*].error`` and counted in
    ``summary.failed_count`` so one unreadable file does not abort the batch.
    """

    spec = collect_input(
        input_path,
        recursive=recursive,
        extensions=extensions,
    )
    entries: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    for image in spec.images:
        relative = spec.relative_path(image)
        try:
            entry = _analyze_one(
                image,
                relative,
                include_histograms=include_histograms,
            )
        except Exception as error:  # noqa: BLE001 - per-image error report
            images.append(_error_entry(image, relative, error))
            continue
        entries.append(entry)
        images.append(entry)

    summary = _summarize(entries)
    summary["failed_count"] = len(images) - len(entries)
    return {
        "schema_version": CONTRACT_VERSION,
        "analysis_version": ANALYSIS_VERSION,
        "generated_at": _timestamp(now),
        "input": {
            "kind": spec.kind,
            "path": str(spec.input_path),
            "root": str(spec.root),
            "recursive": spec.recursive,
            "image_count": len(spec.images),
        },
        "definitions": copy.deepcopy(DEFINITIONS),
        "images": images,
        "summary": summary,
    }


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def write_json_report(report: dict[str, Any], output_path: str | Path) -> Path:
    """Write ``report`` as pretty UTF-8 JSON (atomic replace)."""

    path = Path(str(output_path)).expanduser()
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, payload)
    return path


def _csv_value(entry: dict[str, Any], column: str) -> str:
    value = entry.get(column, "")
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def write_csv_report(report: dict[str, Any], output_path: str | Path) -> Path:
    """Write one CSV row per discovered image (metrics + error column)."""

    path = Path(str(output_path)).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(CSV_COLUMNS)
            for entry in report.get("images", []):
                writer.writerow(
                    [
                        _csv_value(entry, column)
                        for column in CSV_COLUMNS
                    ]
                )
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    return path
