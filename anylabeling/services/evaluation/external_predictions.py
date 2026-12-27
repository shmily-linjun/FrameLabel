"""External prediction CSV evaluation (T30, Qt-free).

Turns an external tool's per-object CSV into frozen evaluation results stored
in the existing ``evaluation_run``/``evaluation_image``/``evaluation_prediction``
tables.  The v1 contract is:

* one row per predicted object; the task selects the geometry columns:
  ``detect`` uses pixel ``x1,y1,x2,y2`` and ``segment`` uses pixel ``points``
  (JSON ``[[x,y],...]`` or ``x,y;x,y``);
* the header is required, case-insensitive, order-independent and accepts a
  small alias set; reserved semantic columns and task/geometry conflicts fail
  the whole file before any run is created;
* row-level problems are skipped and reported with line numbers; unknown
  labels, duplicate rows and out-of-bounds predictions are kept and only
  counted/warned (never silently dropped, clipped or de-duplicated);
* the target image set is the current scope, not the CSV: target images
  without rows are evaluated as empty predictions;
* confidence is optional.  A missing confidence column or any valid row
  without a score makes the whole run's AP/mAP unavailable (``None``) while
  TP/FP/FN/P/R/F1/TN stay valid; missing scores are never replaced by ``1.0``;
* annotation tables and JSON sidecars are never touched and no schema change
  is required.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, NoReturn

from shapely.geometry import Polygon

from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.errors import DatasetNotFoundError
from anylabeling.services.dataset.repository import DatasetRepository

from .metrics import compute_metrics
from .snapshot import snapshot_hash
from .store import EvaluationStore

#: Authoritative ``evaluation_run.model_type`` marker for external CSV runs.
EXTERNAL_CSV_MODEL_TYPE = "external_csv"
#: Prefix of the stable source key: ``external_csv:<task>:<sha256[:16]>``.
EXTERNAL_CSV_KEY_PREFIX = "external_csv:"
#: Version of the CSV contract / provenance layout.
EXTERNAL_CSV_VERSION = 1
#: Tasks supported by external prediction CSV v1.
MVP_TASKS = ("detect", "segment")

#: Fixed matching IoU shared with model evaluation (``match_params``).
EXTERNAL_CSV_MATCH_IOU = 0.5
#: Row issues kept in the plan/run provenance; counts stay complete.
EXTERNAL_CSV_ISSUE_LIMIT = 100
#: Out-of-bounds tolerance in pixels (kept coordinates are never clipped).
EXTERNAL_CSV_BOUNDS_TOLERANCE = 1.0

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "image": ("image", "filename", "file", "image_path"),
    "label": ("label", "class", "category"),
    "confidence": ("confidence", "score", "conf"),
    "x1": ("x1", "xmin"),
    "y1": ("y1", "ymin"),
    "x2": ("x2", "xmax"),
    "y2": ("y2", "ymax"),
    "points": ("points", "polygon", "poly"),
}
_NAME_TO_SEMANTIC: dict[str, str] = {
    name: semantic
    for semantic, names in _HEADER_ALIASES.items()
    for name in names
}
_RESERVED_COLUMNS = ("shape_type", "holes", "keypoints", "flags")
_TASK_ALIASES = {
    "detect": "detect",
    "detection": "detect",
    "det": "detect",
    "segment": "segment",
    "segmentation": "segment",
    "seg": "segment",
}
_GEOMETRY_BY_TASK = {"detect": "bbox_xyxy", "segment": "polygon_points"}
_LAYOUT_BY_TASK = {"detect": "pixel_xyxy", "segment": "pixel_points"}
_TASK_PARAMETERS = ("image", "label")

#: Python's csv module caps one cell at 128 KiB by default.  A detailed
#: segmentation polygon can easily exceed that, so raise the process-wide
#: limit (only ever upwards) instead of rejecting a valid prediction cell as
#: a CSV parse error.  The file is already read into memory by this module.
_CSV_FIELD_LIMIT = 64 * 1024 * 1024
if csv.field_size_limit() < _CSV_FIELD_LIMIT:
    csv.field_size_limit(_CSV_FIELD_LIMIT)


class ExternalPredictionError(ValueError):
    """Structural CSV/task/scope error; no evaluation run is created.

    ``issues`` carries :class:`CsvIssue` samples (file-level errors use line
    ``0``) so a caller can show the same diagnostics as row-level issues.
    """

    def __init__(self, message: str, *, issues: Iterable["CsvIssue"] = ()):
        super().__init__(message)
        self.issues = tuple(issues or ())


class ExternalPredictionCancelled(Exception):
    """Raised when ``cancel_check()`` fires; the write transaction rolls back."""


@dataclass(frozen=True)
class CsvIssue:
    """One validation issue.  ``line`` is 1-based; ``0`` means file-level."""

    line: int
    code: str
    message: str


@dataclass(frozen=True)
class TargetImage:
    """A target image in the current evaluation scope."""

    id: int
    rel_path: str
    file_name: str
    width: int | None = None
    height: int | None = None


@dataclass
class ExternalRunPlan:
    """Read-only result of :func:`prepare_external_csv` (no DB/GT access)."""

    csv_path: str
    csv_name: str
    csv_sha256: str
    csv_size: int
    encoding: str
    task: str
    header: tuple[str, ...]
    geometry: str
    target_images: tuple[TargetImage, ...]
    predictions_by_image: dict[int, list[dict]]
    counts: dict[str, object]
    issues: tuple[CsvIssue, ...]
    confidence_available: bool
    mtime_ns: int = 0
    extra_columns: tuple[str, ...] = ()
    unknown_labels: tuple[str, ...] = ()


def _fail(
    message: str,
    *,
    code: str = "structural_error",
    line: int = 0,
    issues: Iterable[CsvIssue] | None = None,
) -> NoReturn:
    """Raise :class:`ExternalPredictionError` with at least one issue sample."""

    samples = list(issues or ())
    if not samples:
        samples = [CsvIssue(int(line), str(code), str(message))]
    raise ExternalPredictionError(str(message), issues=samples)


# -- small value helpers ---------------------------------------------------
def _normalize_task(task: Any) -> str:
    value = str(task or "").strip().lower()
    canonical = _TASK_ALIASES.get(value)
    if canonical is None:
        _fail(
            f"unsupported task {task!r}; external prediction CSV v1 supports: "
            f"{', '.join(MVP_TASKS)}",
            code="unsupported_task",
        )
    return canonical


def _normalize_encoding(encoding: Any) -> str:
    value = str(encoding or "auto").strip().lower().replace("_", "-")
    if value in ("", "auto"):
        return "auto"
    if value in ("utf-8-sig", "utf8-sig", "utf-8", "utf8"):
        return "utf-8-sig"
    if value in ("gb18030", "gbk", "gb2312", "cp936"):
        return "gb18030"
    _fail(
        f"unsupported CSV encoding {encoding!r}; use auto, utf-8 or gb18030",
        code="unsupported_encoding",
    )


def _normalize_header_cell(cell: Any) -> str:
    return str(cell or "").strip().lower()


def _normalize_reference(value: Any) -> str:
    text = str(value or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _is_absolute_reference(value: str) -> bool:
    if os.path.isabs(value):
        return True
    if value.startswith("\\\\") or value.startswith("//"):
        return True
    return bool(re.match(r"^[A-Za-z]:[\\/]", value))


def _is_blank_row(row: Iterable[Any]) -> bool:
    return all(not str(cell or "").strip() for cell in row)


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _app_version() -> str:
    try:
        from anylabeling.app_info import __version__

        return str(__version__)
    except Exception:  # noqa: BLE001 - provenance must never break evaluation
        return ""


def _object_count(predictions: Iterable[Mapping[str, Any]]) -> int:
    """Same counting rule as model evaluation (geometry-bearing shapes)."""

    return sum(
        1
        for shape in predictions or ()
        if shape.get("shape_type") not in ("point", "line", "linestrip")
    )


def _add_issue(
    issues: list[CsvIssue], line: int, code: str, message: str
) -> None:
    if len(issues) < EXTERNAL_CSV_ISSUE_LIMIT:
        issues.append(CsvIssue(int(line), str(code), str(message)))


def _issue_to_dict(issue: Any) -> dict[str, Any]:
    if isinstance(issue, Mapping):
        return {
            "line": int(issue.get("line") or 0),
            "code": str(issue.get("code") or ""),
            "message": str(issue.get("message") or ""),
        }
    return {
        "line": int(getattr(issue, "line", 0) or 0),
        "code": str(getattr(issue, "code", "") or ""),
        "message": str(getattr(issue, "message", "") or ""),
    }


# -- public identity helpers ----------------------------------------------
def external_csv_key(task: str, sha256_hex: str) -> str:
    """Return the stable source key ``external_csv:<task>:<sha256[:16]>``."""

    canonical = _normalize_task(task)
    digest = str(sha256_hex or "").strip().lower()
    return f"{EXTERNAL_CSV_KEY_PREFIX}{canonical}:{digest[:16]}"


def is_external_run(run: Any) -> bool:
    """True when ``run`` is an external CSV run (``model_type`` is authoritative)."""

    return (
        isinstance(run, Mapping)
        and str(run.get("model_type") or "") == EXTERNAL_CSV_MODEL_TYPE
    )


# -- reading / decoding ----------------------------------------------------
def _read_csv_bytes(csv_path: Any) -> tuple[Path, bytes, int]:
    """Read the CSV once (read-only) and return path, bytes and mtime_ns."""

    try:
        path = Path(os.path.abspath(os.fspath(csv_path)))
    except (TypeError, ValueError) as exc:
        raise ExternalPredictionError(
            f"invalid CSV path: {csv_path!r}",
            issues=(CsvIssue(0, "invalid_path", str(exc)),),
        ) from exc
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        _fail(f"CSV file not found: {path}", code="file_not_found")
    except OSError as exc:
        _fail(f"could not read CSV file {path}: {exc}", code="file_unreadable")
    if not data:
        _fail(f"CSV file is empty: {path}", code="empty_file")
    try:
        mtime_ns = int(path.stat().st_mtime_ns)
    except OSError:
        mtime_ns = 0
    return path, data, mtime_ns


def _decode_csv(data: bytes, encoding: Any) -> tuple[str, str]:
    """Strictly decode CSV bytes (UTF-8-SIG, then GB18030 on auto)."""

    normalized = _normalize_encoding(encoding)
    if normalized == "auto":
        try:
            return data.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass
        try:
            return data.decode("gb18030"), "gb18030"
        except UnicodeDecodeError as exc:
            raise ExternalPredictionError(
                "CSV could not be decoded as UTF-8 or GB18030 "
                "(strict decoding; no characters were replaced)",
                issues=(CsvIssue(0, "encoding_error", str(exc)),),
            ) from exc
    try:
        return data.decode(normalized), normalized
    except UnicodeDecodeError as exc:
        raise ExternalPredictionError(
            f"CSV could not be decoded as {normalized} "
            "(strict decoding; no characters were replaced)",
            issues=(CsvIssue(0, "encoding_error", str(exc)),),
        ) from exc


def _iter_csv_rows(text: str):
    """Yield ``(start_line, cells)`` for every physical CSV record.

    Blank lines are yielded as empty cell lists and ignored by callers.
    ``start_line`` is the first physical line of the record (1-based), which
    differs from the end line for quoted multi-line cells.
    """

    stream = io.StringIO(text, newline="")
    reader = csv.reader(stream)
    previous_line = 0
    try:
        while True:
            try:
                row = next(reader)
            except StopIteration:
                return
            start_line = previous_line + 1
            previous_line = reader.line_num
            yield start_line, row
    except csv.Error as exc:
        line = int(reader.line_num or previous_line)
        message = f"CSV parse error near line {line}: {exc}"
        raise ExternalPredictionError(
            message, issues=(CsvIssue(line, "csv_parse_error", message),)
        ) from exc


def _read_header(items):
    """Return ``(line, cells)`` of the first non-blank record."""

    for line, row in items:
        if _is_blank_row(row):
            continue
        return line, row
    _fail(
        "CSV has no header row (the file is empty or contains only blank lines)",
        code="missing_header",
    )


# -- header validation -----------------------------------------------------
def _column_hint(name: str) -> str:
    aliases = _HEADER_ALIASES[name]
    if len(aliases) == 1:
        return name
    return f"{name} (alias {', '.join(aliases[1:])})"


def _parse_header(
    header: tuple[str, ...], task: str, line: int
) -> tuple[dict[str, int], tuple[str, ...]]:
    """Validate the header and map semantics to column indexes."""

    normalized = [_normalize_header_cell(cell) for cell in header]
    seen: dict[str, int] = {}
    for index, name in enumerate(normalized):
        if not name:
            continue
        if name in seen:
            _fail(
                f"duplicate header column: {header[index]!r}",
                code="duplicate_header",
                line=line,
            )
        seen[name] = index
    reserved = [name for name in normalized if name in _RESERVED_COLUMNS]
    if reserved:
        _fail(
            "reserved column(s) are not supported in prediction CSV v1: "
            f"{', '.join(reserved)}; shape_type/holes/keypoints/flags are "
            "kept for a future version instead of being silently dropped",
            code="reserved_column",
            line=line,
        )
    semantics: dict[str, int] = {}
    conflicts: list[str] = []
    extra_indices: list[int] = []
    for index, name in enumerate(normalized):
        semantic = _NAME_TO_SEMANTIC.get(name) if name else None
        if semantic is None:
            extra_indices.append(index)
            continue
        if semantic in semantics:
            first = header[semantics[semantic]]
            conflicts.append(f"{semantic} ({first!r} and {header[index]!r})")
            continue
        semantics[semantic] = index
    if conflicts:
        _fail(
            "column alias conflict: "
            + "; ".join(conflicts)
            + "; each semantic column may appear only once",
            code="duplicate_semantic",
            line=line,
        )
    bbox_columns = [name for name in ("x1", "y1", "x2", "y2") if name in semantics]
    has_points = "points" in semantics
    if has_points and bbox_columns:
        _fail(
            "header contains both bbox columns "
            f"({', '.join(bbox_columns)}) and 'points'; mixed geometry is not "
            "supported in v1",
            code="mixed_geometry",
            line=line,
        )
    if task == "detect":
        if has_points:
            _fail(
                "task 'detect' expects x1,y1,x2,y2 but the header has a "
                "'points' column; choose task 'segment' or fix the CSV",
                code="geometry_mismatch",
                line=line,
            )
        required_geometry = ("x1", "y1", "x2", "y2")
    else:
        if bbox_columns:
            _fail(
                "task 'segment' expects a 'points' column but the header has "
                f"bbox columns ({', '.join(bbox_columns)}); choose task "
                "'detect' or fix the CSV",
                code="geometry_mismatch",
                line=line,
            )
        required_geometry = ("points",)
    missing = [
        name
        for name in _TASK_PARAMETERS + required_geometry
        if name not in semantics
    ]
    if missing:
        _fail(
            "missing required column(s): "
            + ", ".join(_column_hint(name) for name in missing),
            code="missing_columns",
            line=line,
        )
    extra_columns = tuple(str(header[index]).strip() for index in extra_indices)
    return semantics, extra_columns


def suggest_task(csv_path: Any, encoding: Any = "auto") -> str | None:
    """Suggest ``detect``/``segment`` from the CSV header, or ``None``.

    Only the header's geometry columns are inspected.  Missing/unreadable
    files and decoding failures raise :class:`ExternalPredictionError`;
    headers that carry both bbox and points (or neither) return ``None`` so
    the caller can ask the user and let ``prepare_external_csv`` report the
    structural error.
    """

    _path, data, _mtime = _read_csv_bytes(csv_path)
    text, _actual = _decode_csv(data, encoding)
    _header_line, raw_header = _read_header(_iter_csv_rows(text))
    names = {_normalize_header_cell(cell) for cell in raw_header}
    has_points = bool(names & set(_HEADER_ALIASES["points"]))
    bbox_names = set()
    for semantic in ("x1", "y1", "x2", "y2"):
        bbox_names.update(_HEADER_ALIASES[semantic])
    has_bbox = bool(names & bbox_names)
    if has_points and not has_bbox:
        return "segment"
    if has_bbox and not has_points:
        return "detect"
    return None


# -- image mapping ---------------------------------------------------------
def _build_active_index(active_images: Iterable[Mapping[str, Any]]):
    """Index active images by id, rel_path and basename (case-insensitive)."""

    by_id: dict[int, Mapping[str, Any]] = {}
    by_rel: dict[str, Mapping[str, Any]] = {}
    by_basename: dict[str, list[Mapping[str, Any]]] = {}
    for item in active_images or ():
        if not isinstance(item, Mapping) or item.get("is_deleted"):
            continue
        try:
            image_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        rel_path = _normalize_reference(item.get("rel_path"))
        if not rel_path:
            continue
        by_id[image_id] = item
        by_rel.setdefault(rel_path.casefold(), item)
        file_name = str(item.get("file_name") or PurePosixPath(rel_path).name)
        basename = PurePosixPath(
            file_name.replace("\\", "/")
        ).name.casefold()
        if not basename:
            continue
        bucket = by_basename.setdefault(basename, [])
        if not any(
            int(existing.get("id", -1)) == image_id for existing in bucket
        ):
            bucket.append(item)
    return by_id, by_rel, by_basename


def _resolve_root(dataset_root: Any) -> Path | None:
    if dataset_root is None or dataset_root == "":
        return None
    try:
        return Path(dataset_root).resolve()
    except (OSError, TypeError, ValueError):
        return None


def _resolve_image(
    reference: str,
    root: Path | None,
    by_rel: dict[str, Mapping[str, Any]],
    by_basename: dict[str, list[Mapping[str, Any]]],
) -> tuple[Mapping[str, Any] | None, str, str]:
    """Map one CSV ``image`` value to an active image.

    Returns ``(image, code, message)``; ``image`` is ``None`` for unknown or
    ambiguous references (with ``code`` ``unknown_image``/``ambiguous_image``).
    """

    raw = str(reference).strip()
    if _is_absolute_reference(raw):
        if root is None:
            return (
                None,
                "unknown_image",
                f"image {raw!r} is an absolute path and no dataset root is "
                "available",
            )
        try:
            candidate = Path(raw).resolve()
            relative = candidate.relative_to(root)
        except (OSError, RuntimeError, ValueError):
            return (
                None,
                "unknown_image",
                f"image {raw!r} is not inside the dataset root",
            )
        normalized = _normalize_reference(relative.as_posix())
        image = by_rel.get(normalized.casefold())
        if image is None:
            return (
                None,
                "unknown_image",
                f"image {raw!r} does not match an active dataset image",
            )
        return image, "", ""
    normalized = _normalize_reference(raw)
    image = by_rel.get(normalized.casefold())
    if image is not None:
        return image, "", ""
    if "/" not in normalized:
        matches = by_basename.get(normalized.casefold(), [])
        if len(matches) == 1:
            return matches[0], "", ""
        if len(matches) > 1:
            return (
                None,
                "ambiguous_image",
                f"basename {raw!r} matches {len(matches)} active images; "
                "use the relative path instead",
            )
    return (
        None,
        "unknown_image",
        f"image {raw!r} does not match an active dataset image",
    )


def _resolve_target_images(
    by_id: Mapping[int, Mapping[str, Any]], target_image_ids: Iterable[Any]
) -> tuple[TargetImage, ...]:
    targets: list[TargetImage] = []
    seen: set[int] = set()
    missing: list[Any] = []
    for raw in target_image_ids or ():
        try:
            image_id = int(raw)
        except (TypeError, ValueError):
            missing.append(raw)
            continue
        if image_id in seen:
            continue
        seen.add(image_id)
        image = by_id.get(image_id)
        if image is None:
            missing.append(image_id)
            continue
        rel_path = _normalize_reference(image.get("rel_path"))
        file_name = str(
            image.get("file_name") or PurePosixPath(rel_path).name
        )
        if not rel_path:
            rel_path = file_name
        targets.append(
            TargetImage(
                id=image_id,
                rel_path=rel_path,
                file_name=file_name,
                width=_positive_int(image.get("width")),
                height=_positive_int(image.get("height")),
            )
        )
    if missing:
        sample = ", ".join(str(item) for item in missing[:10])
        _fail(
            "target scope references "
            f"{len(missing)} image(s) that are not active in the dataset: "
            f"{sample}",
            code="inactive_target_image",
        )
    if not targets:
        _fail(
            "the target image scope is empty (no active target images to "
            "evaluate)",
            code="empty_scope",
        )
    return tuple(targets)


def _category_name_set(category_names: Any) -> set[str]:
    """Accept a name iterable, a name->name mapping or category dicts."""

    names: set[str] = set()
    if isinstance(category_names, Mapping):
        iterable: Iterable[Any] = list(category_names.values())
    else:
        iterable = category_names or ()
    for item in iterable:
        if isinstance(item, Mapping):
            item = item.get("name")
        if item is None:
            continue
        text = str(item).strip()
        if text:
            names.add(text)
    return names


# -- geometry parsing ------------------------------------------------------
def _coerce_point_pairs(parsed: Any) -> list[tuple[float, float]] | None:
    if not isinstance(parsed, list):
        return None
    points: list[tuple[float, float]] = []
    for item in parsed:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            return None
        x, y = _finite_number(item[0]), _finite_number(item[1])
        if x is None or y is None:
            return None
        points.append((x, y))
    return points


def _parse_semicolon_points(text: str) -> list[tuple[float, float]] | None:
    parts = [part.strip() for part in text.split(";")]
    while parts and not parts[-1]:
        parts.pop()
    if not parts:
        return None
    points: list[tuple[float, float]] = []
    for part in parts:
        values = [value.strip() for value in part.split(",")]
        if len(values) != 2 or not all(values):
            return None
        x, y = _finite_number(values[0]), _finite_number(values[1])
        if x is None or y is None:
            return None
        points.append((x, y))
    return points


def _polygon_has_area(points: list[tuple[float, float]]) -> bool:
    """True when shapely sees a non-degenerate polygon (buffer(0) safe)."""

    try:
        polygon = Polygon(points)
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        return (not polygon.is_empty) and polygon.area > 1e-12
    except Exception:  # noqa: BLE001 - malformed polygon geometry
        return False


def _parse_polygon_cell(raw: str) -> list[list[float]] | None:
    """Parse ``points`` as JSON pairs or a semicolon-separated coordinate list."""

    text = str(raw).strip()
    if not text:
        return None
    points: list[tuple[float, float]] | None = None
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, list):
            points = _coerce_point_pairs(parsed)
    if points is None:
        points = _parse_semicolon_points(text)
    if points is None:
        return None
    if len(points) > 3 and points[0] == points[-1]:
        points = points[:-1]
    if len(points) < 3:
        return None
    if len(set(points)) < 3:
        return None
    if not _polygon_has_area(points):
        return None
    return [[x, y] for x, y in points]


def _parse_detect_geometry(
    cells: Mapping[str, str],
) -> tuple[Any, str, str]:
    raw_values = [cells.get(name, "") for name in ("x1", "y1", "x2", "y2")]
    if not any(raw_values):
        return (
            None,
            "missing_geometry",
            "label is present but x1,y1,x2,y2 are all empty",
        )
    values: list[float] = []
    for name, raw in zip(("x1", "y1", "x2", "y2"), raw_values):
        if not raw:
            return (
                None,
                "invalid_geometry",
                f"detection box is incomplete: {name} is empty",
            )
        number = _finite_number(raw)
        if number is None:
            return (
                None,
                "invalid_geometry",
                f"detection coordinate {name}={raw!r} is not a finite number",
            )
        values.append(number)
    x1, y1, x2, y2 = values
    if x2 <= x1 or y2 <= y1:
        return (
            None,
            "invalid_geometry",
            "detection box requires x2 > x1 and y2 > y1 "
            f"(got x1={x1}, y1={y1}, x2={x2}, y2={y2})",
        )
    points = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
    key = (x1, y1, x2, y2)
    return (points, key, key), "", ""


def _parse_points_geometry(
    cells: Mapping[str, str],
) -> tuple[Any, str, str]:
    raw = cells.get("points", "")
    if not raw:
        return (
            None,
            "missing_geometry",
            "label is present but the points column is empty",
        )
    points = _parse_polygon_cell(raw)
    if points is None:
        return (
            None,
            "invalid_geometry",
            "points is not a polygon with at least 3 distinct vertices and "
            f"non-zero area: {raw[:80]!r}",
        )
    key = tuple((x, y) for x, y in points)
    return (points, key, points), "", ""


def _parse_geometry(
    task: str, cells: Mapping[str, str]
) -> tuple[Any, str, str]:
    if task == "detect":
        return _parse_detect_geometry(cells)
    return _parse_points_geometry(cells)


def _is_out_of_bounds(
    task: str, target: TargetImage, bounds: Any
) -> bool:
    """Compare pixel geometry with known image dimensions (tolerance 1 px)."""

    if target.width is None or target.height is None:
        return False
    width = float(target.width)
    height = float(target.height)
    tolerance = EXTERNAL_CSV_BOUNDS_TOLERANCE
    if task == "detect":
        x1, y1, x2, y2 = bounds
        return (
            x1 < -tolerance
            or y1 < -tolerance
            or x2 > width + tolerance
            or y2 > height + tolerance
        )
    for x, y in bounds:
        if (
            x < -tolerance
            or y < -tolerance
            or x > width + tolerance
            or y > height + tolerance
        ):
            return True
    return False


# -- row processing / plan building ---------------------------------------
class _PlanBuilder:
    """Accumulate validated predictions, warnings and counts for one CSV."""

    def __init__(
        self,
        *,
        task: str,
        targets: tuple[TargetImage, ...],
        header: tuple[str, ...],
        semantics: Mapping[str, int],
        category_names: set[str],
        by_rel: Mapping[str, Mapping[str, Any]],
        by_basename: Mapping[str, list[Mapping[str, Any]]],
        root: Path | None,
        csv_name: str,
        extra_columns: tuple[str, ...],
    ):
        self.task = task
        self.targets = targets
        self.target_by_id = {target.id: target for target in targets}
        self.scope = set(self.target_by_id)
        self.header = header
        self.semantics = semantics
        self.category_names = category_names
        self.by_rel = by_rel
        self.by_basename = by_basename
        self.root = root
        self.csv_name = csv_name
        self.extra_columns = extra_columns
        self.confidence_column = "confidence" in semantics
        self.predictions_by_image: dict[int, list[dict]] = {
            target.id: [] for target in targets
        }
        self.issues: list[CsvIssue] = []
        self.unknown_labels: set[str] = set()
        self._unknown_label_seen: set[str] = set()
        self._duplicate_keys: set[Any] = set()
        self._empty_marker_seen: set[int] = set()
        self._images_with_predictions: set[int] = set()
        self._out_of_bounds_images: set[int] = set()
        self._detect_boxes: list[tuple[float, float, float, float]] = []
        self.counts: dict[str, Any] = {
            "rows_total": 0,
            "rows_valid": 0,
            "rows_skipped": 0,
            "empty_marker_rows": 0,
            "duplicate_rows": 0,
            "duplicate_empty_markers": 0,
            "missing_confidence": 0,
            "target_images": len(targets),
            "images_with_rows": 0,
            "images_without_rows": 0,
            "rows_outside_scope": 0,
            "unknown_image_rows": 0,
            "ambiguous_image_rows": 0,
            "out_of_bounds": 0,
            "out_of_bounds_images": 0,
            "bounds_unchecked_images": sum(
                1
                for target in targets
                if target.width is None or target.height is None
            ),
            "unmapped_label_rows": 0,
            "confidence_out_of_range": 0,
            "extra_columns": len(extra_columns),
            "predictions": 0,
        }

    # -- row helpers -------------------------------------------------------
    def _skip(self, line: int, code: str, message: str) -> None:
        self.counts["rows_skipped"] += 1
        _add_issue(self.issues, line, code, message)

    def _is_empty_marker(self, cells: Mapping[str, str]) -> bool:
        if cells.get("label", "") or cells.get("confidence", ""):
            return False
        if self.task == "detect":
            return not any(
                cells.get(name, "") for name in ("x1", "y1", "x2", "y2")
            )
        return not cells.get("points", "")

    def _coordinate_warning(self) -> str | None:
        if self.task != "detect" or not self._detect_boxes:
            return None
        sized = [
            target
            for target in self.targets
            if target.width is not None and target.height is not None
        ]
        if not sized:
            return None
        max_dim = max(max(target.width, target.height) for target in sized)
        max_coord = max(max(box) for box in self._detect_boxes)
        min_coord = min(min(box) for box in self._detect_boxes)
        if min_coord >= 0.0 and max_coord <= 1.0 and max_dim > 1:
            return (
                "all detection boxes lie within [0, 1]; coordinates may be "
                "normalized rather than pixels (kept unchanged)"
            )
        if (
            min_coord >= 0.0
            and max_coord <= 100.0
            and max_coord >= 90.0
            and max_dim >= 500
        ):
            return (
                "all detection boxes lie within [0, 100] on large images; "
                "coordinates may be percentages rather than pixels (kept "
                "unchanged)"
            )
        if (
            min_coord >= 0.0
            and max_coord <= 1000.0
            and max_coord >= 900.0
            and max_dim >= 2000
        ):
            return (
                "all detection boxes lie within [0, 1000] on large images; "
                "coordinates may have been rescaled rather than pixels (kept "
                "unchanged)"
            )
        return None

    # -- row processing ----------------------------------------------------
    def add_row(self, line: int, row: list[str]) -> None:
        if _is_blank_row(row):
            return
        self.counts["rows_total"] += 1
        if len(row) != len(self.header):
            self._skip(
                line,
                "invalid_cell_count",
                f"expected {len(self.header)} cells for the header, "
                f"got {len(row)}",
            )
            return
        cells = {
            semantic: str(row[index]).strip()
            for semantic, index in self.semantics.items()
        }
        image_reference = cells.get("image", "")
        if not image_reference:
            self._skip(line, "missing_image", "the image column is empty")
            return
        image, map_code, map_message = _resolve_image(
            image_reference, self.root, self.by_rel, self.by_basename
        )
        if image is None:
            if map_code == "ambiguous_image":
                self.counts["ambiguous_image_rows"] += 1
            else:
                self.counts["unknown_image_rows"] += 1
            self._skip(line, map_code, map_message)
            return
        image_id = int(image["id"])
        if image_id not in self.scope:
            # A row for an active image outside the current scope is not an
            # error: it is ignored and counted separately.
            self.counts["rows_outside_scope"] += 1
            return
        target = self.target_by_id[image_id]
        label = cells.get("label", "")
        raw_confidence = cells.get("confidence", "")
        if self._is_empty_marker(cells):
            self.counts["empty_marker_rows"] += 1
            if image_id in self._empty_marker_seen:
                self.counts["duplicate_empty_markers"] += 1
                _add_issue(
                    self.issues,
                    line,
                    "duplicate_empty_marker",
                    "duplicate empty marker row for the same image "
                    "(only the coverage declaration is repeated)",
                )
            else:
                self._empty_marker_seen.add(image_id)
            return
        if not label:
            self._skip(
                line,
                "missing_label",
                "the label column is empty but prediction values are present",
            )
            return
        score: float | None = None
        confidence_out_of_range = False
        if raw_confidence:
            score = _finite_number(raw_confidence)
            if score is None:
                self._skip(
                    line,
                    "invalid_confidence",
                    f"confidence {raw_confidence!r} is not a finite number",
                )
                return
            confidence_out_of_range = not (0.0 <= score <= 1.0)
        geometry, geometry_code, geometry_message = _parse_geometry(
            self.task, cells
        )
        if geometry is None:
            self._skip(line, geometry_code, geometry_message)
            return
        points, geometry_key, bounds = geometry
        shape_type = "rectangle" if self.task == "detect" else "polygon"
        if _is_out_of_bounds(self.task, target, bounds):
            self.counts["out_of_bounds"] += 1
            self._out_of_bounds_images.add(image_id)
            _add_issue(
                self.issues,
                line,
                "out_of_bounds",
                "prediction is outside the image bounds "
                f"({target.width}x{target.height}); coordinates kept "
                "unclipped",
            )
        if confidence_out_of_range:
            self.counts["confidence_out_of_range"] += 1
            _add_issue(
                self.issues,
                line,
                "confidence_out_of_range",
                f"confidence {score} is outside [0, 1]; value kept as-is",
            )
        if label not in self.category_names:
            self.counts["unmapped_label_rows"] += 1
            if label not in self._unknown_label_seen:
                self._unknown_label_seen.add(label)
                self.unknown_labels.add(label)
                _add_issue(
                    self.issues,
                    line,
                    "unmapped_label",
                    f"label {label!r} is not in the dataset categories; "
                    "prediction kept as an unmapped FP and excluded from mAP",
                )
        duplicate_key = (image_id, label, shape_type, geometry_key, score)
        if duplicate_key in self._duplicate_keys:
            self.counts["duplicate_rows"] += 1
            _add_issue(
                self.issues,
                line,
                "duplicate_row",
                "duplicate prediction row kept (same image, label, geometry "
                "and confidence)",
            )
        else:
            self._duplicate_keys.add(duplicate_key)
        if score is None:
            self.counts["missing_confidence"] += 1
        payload = {
            "label": label,
            "score": score,
            "shape_type": shape_type,
            "points": points,
            "difficult": False,
            "flags": {},
            "source": "evaluation",
            "source_model": f"external_csv:{self.csv_name}",
        }
        self.predictions_by_image[image_id].append(payload)
        self.counts["rows_valid"] += 1
        self._images_with_predictions.add(image_id)
        if self.task == "detect":
            self._detect_boxes.append(bounds)

    # -- finish ------------------------------------------------------------
    def finish(
        self,
    ) -> tuple[dict[str, Any], tuple[CsvIssue, ...], dict[int, list[dict]], bool]:
        counts = self.counts
        target_total = counts["target_images"]
        images_with_rows = len(self._images_with_predictions)
        counts["images_with_rows"] = images_with_rows
        counts["images_without_rows"] = target_total - images_with_rows
        counts["predictions"] = counts["rows_valid"]
        counts["out_of_bounds_images"] = len(self._out_of_bounds_images)
        counts["missing_confidence_rows"] = counts["missing_confidence"]
        counts["target_images_with_predictions"] = images_with_rows
        counts["target_images_without_rows"] = counts["images_without_rows"]
        counts["out_of_bounds_rows"] = counts["out_of_bounds"]
        counts["unknown_labels"] = counts["unmapped_label_rows"]
        confidence_available = bool(
            self.confidence_column and counts["missing_confidence"] == 0
        )
        counts["confidence_available"] = confidence_available
        warning = self._coordinate_warning()
        if warning:
            issue = CsvIssue(0, "suspicious_coordinates", warning)
            self.issues.insert(0, issue)
            if len(self.issues) > EXTERNAL_CSV_ISSUE_LIMIT:
                del self.issues[EXTERNAL_CSV_ISSUE_LIMIT:]
        return (
            counts,
            tuple(self.issues),
            self.predictions_by_image,
            confidence_available,
        )


def prepare_external_csv(
    csv_path: Any,
    *,
    task: Any,
    encoding: Any = "auto",
    dataset_root: Any,
    active_images: Iterable[Mapping[str, Any]],
    target_image_ids: Iterable[Any],
    category_names: Any,
) -> ExternalRunPlan:
    """Validate a prediction CSV and build a read-only evaluation plan.

    Reads the CSV once and only uses the supplied active images/scope/category
    names; it never opens the database, reads ground truth or writes anything.
    Structural problems raise :class:`ExternalPredictionError`; row-level
    problems are skipped and listed in ``plan.issues``/``plan.counts``.
    """

    canonical_task = _normalize_task(task)
    path, data, mtime_ns = _read_csv_bytes(csv_path)
    text, actual_encoding = _decode_csv(data, encoding)
    csv_name = path.name
    items = _iter_csv_rows(text)
    header_line, raw_header = _read_header(items)
    header = tuple(str(cell).strip() for cell in raw_header)
    semantics, extra_columns = _parse_header(
        header, canonical_task, header_line
    )
    by_id, by_rel, by_basename = _build_active_index(active_images)
    targets = _resolve_target_images(by_id, target_image_ids)
    builder = _PlanBuilder(
        task=canonical_task,
        targets=targets,
        header=header,
        semantics=semantics,
        category_names=_category_name_set(category_names),
        by_rel=by_rel,
        by_basename=by_basename,
        root=_resolve_root(dataset_root),
        csv_name=csv_name,
        extra_columns=extra_columns,
    )
    for line, row in items:
        builder.add_row(line, row)
    counts, issues, predictions_by_image, confidence_available = builder.finish()
    return ExternalRunPlan(
        csv_path=str(path),
        csv_name=csv_name,
        csv_sha256=hashlib.sha256(data).hexdigest(),
        csv_size=len(data),
        encoding=actual_encoding,
        task=canonical_task,
        header=header,
        geometry=_GEOMETRY_BY_TASK[canonical_task],
        target_images=targets,
        predictions_by_image=predictions_by_image,
        counts=counts,
        issues=issues,
        confidence_available=confidence_available,
        mtime_ns=mtime_ns,
        extra_columns=extra_columns,
        unknown_labels=tuple(sorted(builder.unknown_labels)),
    )


# -- execution -------------------------------------------------------------
def _valid_label_names(plan: ExternalRunPlan) -> set[str]:
    labels: set[str] = set()
    for target in plan.target_images or ():
        for shape in (plan.predictions_by_image or {}).get(
            int(target.id), []
        ) or ():
            label = str(shape.get("label") or "").strip()
            if label:
                labels.add(label)
    return labels


def _append_external_notes(
    metrics: dict[str, Any],
    plan: ExternalRunPlan,
    unmapped_labels: list[str],
) -> None:
    """Add external-CSV-specific disclosures to ``metrics["notes"]``."""

    notes = list(metrics.get("notes") or [])
    counts = plan.counts or {}
    if unmapped_labels:
        row_count = int(
            counts.get("unmapped_label_rows")
            or counts.get("unknown_labels")
            or 0
        )
        notes.append(
            f"{row_count} prediction row(s) use unmapped label(s) "
            f"({', '.join(unmapped_labels)}); they are kept as predictions, "
            "count as FP when unmatched, and are excluded from mAP unless "
            "ground truth uses the same label."
        )
    if int((metrics.get("overall") or {}).get("num_gt") or 0) == 0:
        notes.append(
            "No ground-truth objects exist for the target images; mAP is "
            "undefined/0 by the current convention."
        )
    metrics["notes"] = notes


def _extra_columns_from_header(header: Iterable[Any]) -> tuple[str, ...]:
    known = set(_NAME_TO_SEMANTIC)
    extra: list[str] = []
    for cell in header or ():
        if _normalize_header_cell(cell) not in known:
            extra.append(str(cell).strip())
    return tuple(extra)


def _build_run_params(
    plan: ExternalRunPlan,
    task: str,
    elapsed_ms: float,
    unmapped_labels: list[str],
    target_images: tuple[TargetImage, ...],
) -> dict[str, Any]:
    counts = dict(plan.counts or {})
    counts.setdefault("confidence_available", bool(plan.confidence_available))
    extra_columns = list(getattr(plan, "extra_columns", None) or ())
    if not extra_columns and getattr(plan, "header", None):
        extra_columns = list(_extra_columns_from_header(plan.header))
    issues = [_issue_to_dict(issue) for issue in (plan.issues or ())]
    return {
        "source": EXTERNAL_CSV_MODEL_TYPE,
        "external_csv_version": EXTERNAL_CSV_VERSION,
        "task": task,
        "scope": {
            "image_ids": [int(target.id) for target in target_images],
            "image_count": len(target_images),
        },
        "csv": {
            "path": str(plan.csv_path),
            "name": str(plan.csv_name),
            "sha256": str(plan.csv_sha256),
            "size_bytes": int(plan.csv_size),
            "mtime_ns": int(getattr(plan, "mtime_ns", 0) or 0),
            "encoding": str(plan.encoding),
            "header": list(plan.header or ()),
            "geometry": str(
                getattr(plan, "geometry", "") or _GEOMETRY_BY_TASK[task]
            ),
            "layout": _LAYOUT_BY_TASK[task],
        },
        "counts": counts,
        "extra_columns": extra_columns,
        "issues": issues,
        "unmapped_labels": list(unmapped_labels),
        "confidence_available": bool(plan.confidence_available),
        "elapsed_ms": float(elapsed_ms),
    }


def execute_external_run(
    plan: ExternalRunPlan,
    db_path: Any,
    *,
    progress: Any = None,
    cancel_check: Any = None,
) -> dict[str, Any]:
    """Evaluate one external plan and store it in a single DB transaction.

    Opens its own :class:`DatasetDatabase` connection (safe on a worker
    thread), loads ground truth from the target images, computes the same
    metrics/snapshot hash as model evaluation, then writes ``evaluation_run``
    -> one ``evaluation_image`` row per target image (including 0-prediction
    images) -> ``evaluation_prediction`` rows -> ``finish_run`` in one
    transaction.  Cancellation raises :class:`ExternalPredictionCancelled`;
    any failure or cancellation rolls the whole run back.  The connection is
    always closed.

    Returns ``{"run_id", "model_key", "image_count", "metrics",
    "snapshot_hash"}``.
    """

    if plan is None:
        raise ExternalPredictionError("no external prediction plan was supplied")
    task = _normalize_task(plan.task)
    target_images = tuple(plan.target_images or ())
    if not target_images:
        raise ExternalPredictionError(
            "the external prediction plan has no target images",
            issues=(
                CsvIssue(
                    0,
                    "empty_scope",
                    "the external prediction plan has no target images",
                ),
            ),
        )
    predictions_by_image = plan.predictions_by_image or {}
    cancel = cancel_check or (lambda: False)
    report = progress or (lambda done, total: None)

    def check_cancel() -> None:
        if cancel():
            raise ExternalPredictionCancelled(
                "external prediction evaluation was cancelled"
            )

    started_at = time.perf_counter()
    check_cancel()
    database = DatasetDatabase.open(Path(db_path))
    try:
        repository = DatasetRepository(database)
        store = EvaluationStore(database)
        total = len(target_images)
        rows: list[dict[str, Any]] = []
        annotations: dict[int, dict[str, Any]] = {}
        records: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        for index, target in enumerate(target_images):
            check_cancel()
            image_id = int(target.id)
            if image_id in seen_ids:
                raise ExternalPredictionError(
                    f"duplicate target image id in plan: {image_id}",
                    issues=(
                        CsvIssue(
                            0,
                            "duplicate_target_image",
                            f"duplicate target image id in plan: {image_id}",
                        ),
                    ),
                )
            seen_ids.add(image_id)
            try:
                annotation = repository.load_annotation(image_id)
            except DatasetNotFoundError as exc:
                raise ExternalPredictionError(
                    f"target image {image_id} is no longer active in the "
                    "dataset; re-select the scope and import again",
                    issues=(
                        CsvIssue(0, "target_image_missing", str(exc)),
                    ),
                ) from exc
            annotations[image_id] = {
                "shapes": annotation.shapes,
                "flags": annotation.flags,
            }
            rows.append(
                {
                    "id": image_id,
                    "updated_at": "",
                    "object_count": len(annotation.shapes),
                }
            )
            records.append(
                {
                    "image_id": image_id,
                    "duration_ms": 0.0,
                    "image_width": _positive_int(target.width) or 0,
                    "image_height": _positive_int(target.height) or 0,
                    "predictions": list(
                        predictions_by_image.get(image_id, []) or []
                    ),
                    "result": {"flags": {}, "tags": [], "description": ""},
                    "ground_truth": annotation.shapes,
                    "ground_truth_flags": annotation.flags,
                }
            )
            report(index + 1, total)
        check_cancel()
        snapshot_value = snapshot_hash(rows, annotations)
        all_labels = _valid_label_names(plan)
        classes = sorted(all_labels)
        current_categories = {
            str(row.get("name") or "").strip()
            for row in repository.list_categories()
        }
        unmapped_labels = sorted(
            {label for label in all_labels if label not in current_categories}
            | set(getattr(plan, "unknown_labels", None) or ())
        )
        metrics = compute_metrics(
            records,
            task,
            model_load_ms=0.0,
            match_iou=EXTERNAL_CSV_MATCH_IOU,
            confidence_available=bool(plan.confidence_available),
        )
        _append_external_notes(metrics, plan, unmapped_labels)
        check_cancel()
        elapsed_ms = round((time.perf_counter() - started_at) * 1000.0, 3)
        model_key = external_csv_key(task, plan.csv_sha256)
        params = _build_run_params(
            plan, task, elapsed_ms, unmapped_labels, target_images
        )
        match_params = {
            "match_iou": EXTERNAL_CSV_MATCH_IOU,
            "tn_scope": "image",
            "task": task,
            "source": EXTERNAL_CSV_MODEL_TYPE,
        }
        with database.transaction():
            run = store.create_run(
                model_key=model_key,
                model_name=str(plan.csv_name),
                model_type=EXTERNAL_CSV_MODEL_TYPE,
                model_path=str(plan.csv_path),
                classes=classes,
                params=params,
                match_params=match_params,
                snapshot_hash=snapshot_value,
                image_count=total,
                app_version=_app_version(),
            )
            run_id = int(run["id"])
            for target in target_images:
                check_cancel()
                image_id = int(target.id)
                predictions = list(
                    predictions_by_image.get(image_id, []) or []
                )
                store.add_image_result(
                    run_id,
                    image_id=image_id,
                    status="completed",
                    error="",
                    object_count=_object_count(predictions),
                    duration_ms=0.0,
                    result={"flags": {}, "tags": [], "description": ""},
                    predictions=predictions,
                )
            check_cancel()
            store.finish_run(
                run_id,
                status="completed",
                metrics=metrics,
                duration_ms=0.0,
                model_load_ms=0.0,
            )
        return {
            "run_id": run_id,
            "model_key": model_key,
            "image_count": total,
            "metrics": metrics,
            "snapshot_hash": snapshot_value,
        }
    finally:
        database.close()


__all__ = [
    "CsvIssue",
    "EXTERNAL_CSV_KEY_PREFIX",
    "EXTERNAL_CSV_MODEL_TYPE",
    "EXTERNAL_CSV_VERSION",
    "ExternalPredictionCancelled",
    "ExternalPredictionError",
    "ExternalRunPlan",
    "MVP_TASKS",
    "TargetImage",
    "execute_external_run",
    "external_csv_key",
    "is_external_run",
    "prepare_external_csv",
    "suggest_task",
]
