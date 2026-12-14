"""Format facts for the external ``.tlabel`` annotation format (fork.90).

The format is produced by a third-party industrial-vision labeling tool and has
no public specification, so the contract below is *measured* from 10,578 real
files (specimen dataset: OPPO 中框 阳极后 E3 混色 v38) rather than derived from
a document.  Everything here is Qt-free, translation-free and read-only with
respect to the source files: importing an ``.tlabel`` never rewrites, moves or
deletes it.

Observed layout (``version`` is always ``"v4.0"`` in the specimen)::

    {
      "imageWidth": 2448, "imageHeight": 2048,
      "sourceFileName": "<image>.jpg",
      "bboxes": [{"ybox": [cx, cy, w, h], "objectId": 0, "objectName": "...",
                  "objectCode": "", "gradeId": 0, "confidence": 0.0,
                  "mutilLabel": [{"dimen": "缺陷", "dvalue": "..."}]}],
      "segments": [{"points": [[{"x": .., "y": ..} x4]], "rbox": {...},
                    "objectId": 0, "objectName": "...", "shapeType": "quadbox",
                    "gradeId": 0, "confidence": 0.0, "mask": null, ...}],
      "tags": {"V": "", ... 35 fixed keys ...},
      "labels": {"isLabeled": true, "isLabelOK": false, ...},
      "isMutilLabel": true, "version": "v4.0",
      "annotatedBy": "...", "annotatedAt": "2026/10/21 23:34:34",
      "imageHash": "<MD5 of the image bytes>"
    }

Measured facts that the conversion depends on:

* Every coordinate is normalized to ``0..1``.  ``ybox`` is YOLO-style
  ``(center_x, center_y, width, height)``; ``points`` holds polygon corners.
  1 file in the specimen uses ``[{"p": [x, y]}]`` instead of ``{"x", "y"}``.
* ``rbox`` is unreliable: 6560 of 10481 segments carry ``{0, 0, 0, 0}`` and the
  remaining ones merely repeat the point bounding box.  It is therefore never
  read on import and always recomputed on export.
* ``objectName`` is the authoritative class string.  ``objectId`` is only its
  index into the tool's ``obj.names``, which is frequently stale; 1282
  segments in the specimen reference names that the file does not contain.
* ``annotatedBy`` / ``annotatedAt`` are the only attribution fields, and
  ``imageHash`` is the MD5 of the image bytes (verified byte-for-byte).
* ``json.dumps(indent=2, ensure_ascii=False)`` with CRLF line endings and no
  trailing newline reproduces the specimen byte-for-byte, so the writer keeps
  exactly that layout.

The specimen also shows that ``bboxes[i]`` and ``segments[i]`` describe the
same physical defect (their bounding boxes and ``gradeId`` match 10461/10461
pairs), and that 37.5% of the segments carry the tool's default class
(``obj.names[0]``).  Import therefore treats them as two independent task
representations: ``hbb`` reads ``bboxes``, ``obb``/``seg`` read ``segments``
and take the class from the paired bbox (user decision, 2026-12-07).
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from .geometry import holes_to_slit

#: ``import_session.source_format`` / ``image_file.source_label_format`` value.
SOURCE_FORMAT = "tlabel"

#: Annotation file suffix handled by this module (lower case, with the dot).
FILE_SUFFIX = ".tlabel"

#: Mode -> XLABEL ``shape_type``.  ``hbb`` reads ``bboxes``, the other two read
#: ``segments``.
SHAPE_TYPES = {
    "hbb": "rectangle",
    "obb": "rotation",
    "seg": "polygon",
}
MODES = tuple(SHAPE_TYPES)

#: The multi-label dimensions, in the order the tool joins them into
#: ``objectName`` with ``@``.
DIMENSIONS = ("缺陷", "位置", "形状", "程度", "颜色")

#: Object-level grade becomes an image tag (user decision, 2026-12-07).
GRADE_DIMENSION = "等级"

#: Tag separator.  ``-`` is not in the search escape set
#: (``file_search._ESCAPE_CHARS``), so ``tags::位置-RT`` matches without
#: escaping; ``:`` would have to be written ``\\:``.
TAG_SEPARATOR = "-"

#: Fallback ``version`` when the source omits it.
DEFAULT_VERSION = "v4.0"

#: The 35 metadata keys observed in every specimen file.  They are carried as
#: empty strings there; the writer re-emits them when the source had them so the
#: other tool still sees its own schema.
DEFAULT_TAG_KEYS = (
    "V", "PJC", "MS", "FC", "PCC", "PDL", "PC", "PDM", "SID", "ST",
    "SV", "PDC", "S", "RN", "PN", "CN", "PDP", "CT", "LT", "CG",
    "CB", "C", "Exp", "VL", "P", "PSN", "XA", "YA", "ZA", "R1A",
    "R2A", "R3A", "DTS", "TSS", "LG",
)

#: Fallback ``labels`` object when the source omits it.
DEFAULT_LABELS = {
    "isLabeled": True,
    "isLabelOK": False,
    "region": "",
    "position": "",
    "codeFormat": "",
}

#: Top-level keys this module understands; anything else is kept in ``extra``
#: so a later export can put it back.
KNOWN_TOP_LEVEL_KEYS = {
    "imageWidth",
    "imageHeight",
    "sourceFileName",
    "bboxes",
    "segments",
    "tags",
    "labels",
    "isMutilLabel",
    "version",
    "annotatedBy",
    "annotatedAt",
    "imageHash",
}

#: Key holding this module's image-level leftovers inside ``image_file.extra_json``.
EXTRA_KEY = "tlabel"


class TLabelError(ValueError):
    """Raised when a ``.tlabel`` document cannot be interpreted."""


@dataclass
class TLabelObject:
    """One ``bboxes[]`` or ``segments[]`` entry, coordinates normalized."""

    kind: str  # "bbox" | "segment"
    label: str
    grade_id: int | None
    #: Normalized polygon corners.  A bbox becomes four corners.
    points: list[tuple[float, float]]
    dimensions: dict[str, str] = field(default_factory=dict)
    object_id: int | None = None


@dataclass
class TLabelAnnotation:
    """A parsed ``.tlabel`` document."""

    width: int | None = None
    height: int | None = None
    source_file_name: str = ""
    bboxes: list[TLabelObject] = field(default_factory=list)
    segments: list[TLabelObject] = field(default_factory=list)
    tags: dict[str, Any] = field(default_factory=dict)
    labels: dict[str, Any] = field(default_factory=dict)
    is_mutil_label: bool = False
    version: str = DEFAULT_VERSION
    annotated_by: str = ""
    annotated_at: str = ""
    image_hash: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    #: Recoverable problems found while parsing; the caller reports them.
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    if result != result or result in (float("inf"), float("-inf")):
        return None
    return result


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value == int(value):
        return int(value)
    return None


def bbox_corners(ybox: Iterable[Any]) -> list[tuple[float, float]] | None:
    """Convert ``[cx, cy, w, h]`` (normalized) into four corners.

    The centre form was verified against 10469 real boxes: the alternative
    top-left reading is impossible for 1034 of them, this reading never fails.
    """

    values = list(ybox)
    if len(values) != 4:
        return None
    cx, cy, width, height = (_as_float(value) for value in values)
    if None in (cx, cy, width, height):
        return None
    if width < 0 or height < 0:
        return None
    left = cx - width / 2.0
    top = cy - height / 2.0
    return [
        (left, top),
        (left + width, top),
        (left + width, top + height),
        (left, top + height),
    ]


def _parse_segment_points(raw: Any) -> list[tuple[float, float]]:
    """Read ``points`` in either observed shape.

    ``[[{"x": .., "y": ..}, ...]]`` is the normal form; a single
    ``[{"p": [x, y]}, ...]`` occurrence is tolerated as well.
    """

    if not isinstance(raw, (list, tuple)) or not raw:
        return []
    first = raw[0]
    if isinstance(first, (list, tuple)):
        items = list(first)
    else:
        items = list(raw)
    points: list[tuple[float, float]] = []
    for item in items:
        if not isinstance(item, Mapping):
            return []
        if "p" in item:
            pair = item.get("p")
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                return []
            x, y = _as_float(pair[0]), _as_float(pair[1])
        else:
            x, y = _as_float(item.get("x")), _as_float(item.get("y"))
        if x is None or y is None:
            return []
        points.append((x, y))
    return points


def _dimen_map(raw: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    if not isinstance(raw, (list, tuple)):
        return result
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        dimen = entry.get("dimen")
        dvalue = entry.get("dvalue")
        if isinstance(dimen, str) and dimen and isinstance(dvalue, str):
            result[dimen] = dvalue
    return result


def _parse_bbox(item: Any, warnings: list[str]) -> TLabelObject | None:
    if not isinstance(item, Mapping):
        warnings.append("bbox entry is not an object")
        return None
    corners = bbox_corners(item.get("ybox") or [])
    if corners is None:
        warnings.append("bbox has an invalid ybox")
        return None
    label = item.get("objectName")
    if not isinstance(label, str) or not label.strip():
        warnings.append("bbox has no objectName")
        return None
    return TLabelObject(
        kind="bbox",
        label=label.strip(),
        grade_id=_as_int(item.get("gradeId")),
        points=corners,
        dimensions=_dimen_map(item.get("mutilLabel")),
        object_id=_as_int(item.get("objectId")),
    )


def _parse_segment(item: Any, warnings: list[str]) -> TLabelObject | None:
    if not isinstance(item, Mapping):
        warnings.append("segment entry is not an object")
        return None
    points = _parse_segment_points(item.get("points"))
    if len(points) < 3:
        warnings.append("segment has fewer than three points")
        return None
    label = item.get("objectName")
    if not isinstance(label, str) or not label.strip():
        warnings.append("segment has no objectName")
        return None
    return TLabelObject(
        kind="segment",
        label=label.strip(),
        grade_id=_as_int(item.get("gradeId")),
        points=points,
        object_id=_as_int(item.get("objectId")),
    )


def parse_tlabel(data: Mapping[str, Any]) -> TLabelAnnotation:
    """Parse a decoded ``.tlabel`` document.

    Unreadable entries are skipped and recorded in ``warnings`` instead of
    aborting the whole image; a document that is not an object at all raises
    :class:`TLabelError`.
    """

    if not isinstance(data, Mapping):
        raise TLabelError("tlabel document must be a JSON object")
    annotation = TLabelAnnotation()
    warnings = annotation.warnings

    width = _as_int(data.get("imageWidth"))
    height = _as_int(data.get("imageHeight"))
    annotation.width = width if width and width > 0 else None
    annotation.height = height if height and height > 0 else None

    source_name = data.get("sourceFileName")
    annotation.source_file_name = source_name if isinstance(source_name, str) else ""

    for item in data.get("bboxes") or []:
        parsed = _parse_bbox(item, warnings)
        if parsed is not None:
            annotation.bboxes.append(parsed)
    for item in data.get("segments") or []:
        parsed = _parse_segment(item, warnings)
        if parsed is not None:
            annotation.segments.append(parsed)

    tags = data.get("tags")
    annotation.tags = dict(tags) if isinstance(tags, Mapping) else {}
    labels = data.get("labels")
    annotation.labels = dict(labels) if isinstance(labels, Mapping) else {}
    annotation.is_mutil_label = bool(data.get("isMutilLabel"))
    version = data.get("version")
    annotation.version = version if isinstance(version, str) and version else DEFAULT_VERSION
    annotated_by = data.get("annotatedBy")
    annotation.annotated_by = annotated_by if isinstance(annotated_by, str) else ""
    annotated_at = data.get("annotatedAt")
    annotation.annotated_at = annotated_at if isinstance(annotated_at, str) else ""
    image_hash = data.get("imageHash")
    annotation.image_hash = image_hash if isinstance(image_hash, str) else ""
    annotation.extra = {
        key: value
        for key, value in data.items()
        if key not in KNOWN_TOP_LEVEL_KEYS
    }
    return annotation


def load_tlabel_file(path: str) -> TLabelAnnotation:
    """Read and parse one ``.tlabel`` file (never writes to it)."""

    try:
        with open(path, "rb") as stream:
            raw = stream.read()
    except OSError as error:
        raise TLabelError(f"cannot read {path}: {error}") from error
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as error:
        raise TLabelError(f"invalid JSON in {path}: {error}") from error
    return parse_tlabel(data)


# ---------------------------------------------------------------------------
# Import: .tlabel -> XLABEL payload
# ---------------------------------------------------------------------------


def objects_for_mode(annotation: TLabelAnnotation, mode: str) -> list[TLabelObject]:
    if mode == "hbb":
        return list(annotation.bboxes)
    if mode in ("obb", "seg"):
        return list(annotation.segments)
    raise TLabelError(f"unsupported tlabel import mode: {mode!r}")


def paired_labels(annotation: TLabelAnnotation) -> dict[int, str]:
    """Segment index -> class name taken from the paired bbox.

    ``bboxes[i]`` and ``segments[i]`` describe the same defect in the specimen
    (bounding boxes and ``gradeId`` match for 10461/10461 pairs), while 37.5%
    of the segments keep the tool's default class.  Using the bbox name fixes
    those; segments without a bbox partner keep their own name.
    """

    return {
        index: bbox.label
        for index, bbox in enumerate(annotation.bboxes)
        if index < len(annotation.segments)
    }


def dimension_tags(annotation: TLabelAnnotation) -> list[str]:
    """Image-level tags derived from the object-level attributes.

    ``user decision (2026-12-07)``: grade and the multi-label dimensions are
    promoted to image tags so they become searchable and usable as working-
    condition distributions.  Values are unioned (an image with two grades gets
    two tags); per-object association is intentionally not kept.
    """

    grades: set[int] = set()
    values: dict[str, set[str]] = {name: set() for name in DIMENSIONS}
    for obj in annotation.bboxes:
        if obj.grade_id is not None:
            grades.add(obj.grade_id)
        for dimen, dvalue in obj.dimensions.items():
            if dimen in values and dvalue:
                values[dimen].add(dvalue)
    if not annotation.bboxes:
        # OBB/SEG data without bboxes still carries a grade on the segment.
        for obj in annotation.segments:
            if obj.grade_id is not None:
                grades.add(obj.grade_id)

    tags: list[str] = []
    for grade in sorted(grades):
        tags.append(f"{GRADE_DIMENSION}{TAG_SEPARATOR}{grade}")
    for dimen in DIMENSIONS:
        for dvalue in sorted(values[dimen]):
            tags.append(f"{dimen}{TAG_SEPARATOR}{dvalue}")
    return tags


def _pixel_points(
    points: Iterable[tuple[float, float]],
    width: int,
    height: int,
) -> list[list[float]]:
    """Normalized -> absolute pixels, clamped to the image."""

    result: list[list[float]] = []
    for x, y in points:
        px = min(max(x * width, 0.0), float(width))
        py = min(max(y * height, 0.0), float(height))
        result.append([px, py])
    return result


def image_extra(annotation: TLabelAnnotation) -> dict[str, Any]:
    """Image-level leftovers stored in ``image_file.extra_json[EXTRA_KEY]``."""

    payload: dict[str, Any] = {}
    if annotation.version:
        payload["version"] = annotation.version
    if annotation.is_mutil_label:
        payload["is_mutil_label"] = True
    if annotation.labels:
        payload["labels"] = dict(annotation.labels)
    if annotation.tags:
        payload["tag_keys"] = list(annotation.tags)
    if annotation.image_hash:
        payload["image_hash"] = annotation.image_hash
    if annotation.annotated_at:
        payload["annotated_at"] = annotation.annotated_at
    if annotation.source_file_name:
        payload["source_file_name"] = annotation.source_file_name
    if annotation.extra:
        payload["extra"] = dict(annotation.extra)
    return payload


def build_payload(
    annotation: TLabelAnnotation,
    *,
    mode: str,
    width: int,
    height: int,
) -> dict[str, Any]:
    """Build the XLABEL payload ``store_annotation()`` expects.

    ``width``/``height`` are the *real* image dimensions: coordinates are
    normalized in the source, so they must be scaled by the frame the canvas
    actually displays, not by the value declared in the file (the two differ
    for 3 of 10578 specimen files).
    """

    if mode not in SHAPE_TYPES:
        raise TLabelError(f"unsupported tlabel import mode: {mode!r}")
    if width <= 0 or height <= 0:
        raise TLabelError("image size must be positive")

    shape_type = SHAPE_TYPES[mode]
    pairs = paired_labels(annotation) if mode != "hbb" else {}
    shapes: list[dict[str, Any]] = []
    for index, obj in enumerate(objects_for_mode(annotation, mode)):
        label = pairs.get(index) or obj.label
        points = _pixel_points(obj.points, width, height)
        if mode in ("hbb", "obb") and len(points) != 4:
            annotation.warnings.append(
                f"{obj.kind} #{index} does not have four points"
            )
            continue
        shapes.append(
            {
                "label": label,
                "points": points,
                "shape_type": shape_type,
                "group_id": None,
                "difficult": False,
                "flags": {},
                "attributes": {},
                "description": "",
                "score": None,
            }
        )

    stored = image_extra(annotation)
    extra = {EXTRA_KEY: stored} if stored else {}
    return {
        "shapes": shapes,
        "tags": dimension_tags(annotation),
        "flags": {},
        "description": "",
        "split": "none",
        "relations": [],
        "extra": extra,
        "editor": annotation.annotated_by,
        "modified_at": annotated_at_to_iso(annotation.annotated_at),
    }


# ---------------------------------------------------------------------------
# Timestamps
# ---------------------------------------------------------------------------


def annotated_at_to_iso(value: str) -> str:
    """``2026/10/21 23:34:34`` -> ISO-8601 with the local UTC offset.

    The source value has no timezone, so it is interpreted in the machine's
    local zone (same production site, same zone).  Unparsable values are
    dropped instead of being invented.
    """

    if not isinstance(value, str) or not value.strip():
        return ""
    text = value.strip().replace("/", "-")
    for template in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text, template)
        except ValueError:
            continue
        return parsed.astimezone().isoformat(timespec="seconds")
    return ""


def iso_to_annotated_at(value: str) -> str:
    """ISO-8601 -> ``2026/10/21 23:34:34`` (local time)."""

    if not isinstance(value, str) or not value.strip():
        return ""
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone().strftime("%Y/%m/%d %H:%M:%S")


def now_annotated_at() -> str:
    return datetime.now().strftime("%Y/%m/%d %H:%M:%S")


# ---------------------------------------------------------------------------
# Export: XLABEL shapes -> .tlabel document
# ---------------------------------------------------------------------------


def file_md5(path: str) -> str:
    """MD5 of the image bytes, the value the source tool stores in imageHash."""

    digest = hashlib.md5()
    try:
        with open(path, "rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return ""
    return digest.hexdigest()


def grade_from_tags(tags: Iterable[str]) -> int:
    """The single ``等级-N`` tag, or 0 when absent/ambiguous.

    Object-level grades are not stored (user decision), so a multi-grade image
    cannot be rebuilt per object; those objects are exported as ``0`` and the
    exporter reports the count.
    """

    prefix = f"{GRADE_DIMENSION}{TAG_SEPARATOR}"
    grades = {
        int(tag[len(prefix):])
        for tag in tags
        if isinstance(tag, str)
        and tag.startswith(prefix)
        and tag[len(prefix):].lstrip("-").isdigit()
    }
    return grades.pop() if len(grades) == 1 else 0


def dimension_lookup(tags: Iterable[str]) -> dict[str, set[str]]:
    """Map dimension name -> the values that the image tags declare.

    The importer stores the object dimensions as ``缺陷-压伤`` style tags, so
    the export can recover which dimension a class-name part belongs to instead
    of guessing by position (a name may omit e.g. 位置, which shifts every
    later part).
    """

    lookup: dict[str, set[str]] = {}
    for tag in tags or ():
        if not isinstance(tag, str):
            continue
        for dimen in DIMENSIONS:
            prefix = f"{dimen}{TAG_SEPARATOR}"
            if tag.startswith(prefix):
                lookup.setdefault(dimen, set()).add(tag[len(prefix):])
    return lookup


def dimensions_from_label(
    label: str, lookup: Mapping[str, set[str]] | None = None
) -> list[dict[str, str]]:
    """Rebuild ``mutilLabel`` from the class name.

    The tool joins the dimensions with ``@`` in the order 缺陷, 位置, 形状,
    程度; that holds for 10296/10469 (98.3%) of the specimen, but only 55% of
    the names carry *all* of their dimensions, so mapping by position alone
    mislabels e.g. ``脏污@块状@轻微`` (缺陷/形状/程度).  When ``lookup`` is
    available each part is matched to the dimension whose tag value equals it;
    parts that cannot be matched fall back to the first unused dimension in
    order.  Extra parts are dropped rather than invented, and a name without
    ``@`` becomes a single 缺陷 entry.
    """

    if not isinstance(label, str):
        return []
    parts = [part for part in label.split("@") if part]
    if not parts:
        return []

    assigned: dict[str, str] = {}
    pending: list[str] = []
    for part in parts:
        matched = [
            dimen
            for dimen in DIMENSIONS
            if dimen not in assigned and part in (lookup or {}).get(dimen, ())
        ]
        if len(matched) == 1:
            assigned[matched[0]] = part
        else:
            pending.append(part)
    for part in pending:
        for dimen in DIMENSIONS:
            if dimen not in assigned:
                assigned[dimen] = part
                break
    return [
        {"dimen": dimen, "dvalue": assigned[dimen]}
        for dimen in DIMENSIONS
        if dimen in assigned
    ]


def _shape_points(shape: Mapping[str, Any]) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for point in shape.get("points") or []:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        x, y = _as_float(point[0]), _as_float(point[1])
        if x is None or y is None:
            continue
        points.append((x, y))
    holes = shape.get("holes") or []
    if points and holes:
        clamped = [
            [
                (x, y)
                for x, y in (
                    (_as_float(point[0]), _as_float(point[1]))
                    for point in ring
                    if isinstance(point, (list, tuple)) and len(point) >= 2
                )
                if x is not None and y is not None
            ]
            for ring in holes
        ]
        clamped = [ring for ring in clamped if len(ring) >= 3]
        if clamped:
            points = holes_to_slit(points, clamped)
    return points


def _rbox(points: Iterable[tuple[float, float]], width: int, height: int) -> dict[str, float]:
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    left, top = min(xs), min(ys)
    return {
        "x": left / width,
        "y": top / height,
        "w": (max(xs) - left) / width,
        "h": (max(ys) - top) / height,
    }


def tlabel_document(
    shapes: Iterable[Mapping[str, Any]],
    *,
    image_name: str,
    width: int,
    height: int,
    tags: Iterable[str] = (),
    extra: Mapping[str, Any] | None = None,
    editor: str = "",
    modified_at: str = "",
    image_hash: str = "",
    class_index: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Build a ``v4.0`` document from XLABEL shapes.

    The key order matches the source files so an untouched image diffs cleanly.
    ``class_index`` maps a class name to the ``objectId`` the file should carry;
    when it is missing the index defaults to ``0``.
    """

    if width <= 0 or height <= 0:
        raise TLabelError("image size must be positive")
    stored = dict(extra or {})
    grade = grade_from_tags(tags)
    tag_keys = stored.get("tag_keys")
    if not isinstance(tag_keys, (list, tuple)) or not tag_keys:
        tag_keys = DEFAULT_TAG_KEYS
    labels = stored.get("labels")
    if not isinstance(labels, Mapping):
        labels = DEFAULT_LABELS
    is_mutil = stored.get("is_mutil_label")
    if not isinstance(is_mutil, bool):
        is_mutil = True
    version = stored.get("version")
    if not isinstance(version, str) or not version:
        version = DEFAULT_VERSION
    index_of = class_index or {}
    lookup = dimension_lookup(tags)

    bboxes: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []
    for shape in shapes or ():
        label = shape.get("label")
        if not isinstance(label, str) or not label.strip():
            continue
        label = label.strip()
        shape_type = shape.get("shape_type") or "polygon"
        points = _shape_points(shape)
        if len(points) < 2:
            continue
        object_id = index_of.get(label, 0)
        dimensions = dimensions_from_label(label, lookup)
        if shape_type == "rectangle":
            xs = [x for x, _ in points]
            ys = [y for _, y in points]
            left, top = min(xs), min(ys)
            right, bottom = max(xs), max(ys)
            bboxes.append(
                {
                    "ybox": [
                        (left + right) / 2.0 / width,
                        (top + bottom) / 2.0 / height,
                        (right - left) / width,
                        (bottom - top) / height,
                    ],
                    "objectId": object_id,
                    "objectName": label,
                    "objectCode": "",
                    "gradeId": grade,
                    "confidence": 0.0,
                    "mutilLabel": dimensions,
                }
            )
            continue
        if shape_type in ("polygon", "rotation", "quadrilateral") and len(points) >= 3:
            segments.append(
                {
                    "points": [
                        [{"x": x / width, "y": y / height} for x, y in points]
                    ],
                    "rbox": _rbox(points, width, height),
                    "objectId": object_id,
                    "objectName": label,
                    "objectCode": "",
                    "groupId": 0,
                    "shapeId": 0,
                    "shapeType": "quadbox",
                    "gradeId": grade,
                    "confidence": 0.0,
                    "mask": None,
                    "selected": True,
                    "defectFeatures": None,
                    "gradeFeatures": None,
                    "learningFeatures": None,
                    "mutilLabelGroup": None,
                }
            )

    return {
        "imageWidth": int(width),
        "imageHeight": int(height),
        "sourceFileName": image_name,
        "bboxes": bboxes,
        "segments": segments,
        "tags": {str(key): "" for key in tag_keys},
        "labels": dict(labels),
        "isMutilLabel": is_mutil,
        "version": version,
        "annotatedBy": editor or "",
        "annotatedAt": iso_to_annotated_at(modified_at) or now_annotated_at(),
        "imageHash": image_hash or None,
    }


def dump_tlabel(document: Mapping[str, Any]) -> str:
    """Serialize exactly like the source tool: indent 2, CRLF, no final newline."""

    return json.dumps(document, indent=2, ensure_ascii=False).replace("\n", "\r\n")


def write_tlabel_file(path: str, document: Mapping[str, Any]) -> None:
    """Write one ``.tlabel`` file (UTF-8, no BOM)."""

    text = dump_tlabel(document)
    with open(path, "wb") as stream:
        stream.write(text.encode("utf-8"))


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def tlabel_path_for(image_path: str) -> str:
    """The ``.tlabel`` that belongs next to an image (same folder, same stem)."""

    stem = os.path.splitext(image_path)[0]
    return stem + FILE_SUFFIX


def find_tlabel_for_image(image_path: str) -> str | None:
    """Return the sibling ``.tlabel`` of an image, honouring case differences.

    The specimen has one file whose ``sourceFileName`` omits a ``_Flipud``
    suffix, so the *file name* is authoritative and ``sourceFileName`` is only
    informational.
    """

    candidate = tlabel_path_for(image_path)
    if os.path.isfile(candidate):
        return candidate
    folder = os.path.dirname(image_path) or "."
    stem = os.path.splitext(os.path.basename(image_path))[0].lower()
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in names:
        if not name.lower().endswith(FILE_SUFFIX):
            continue
        if os.path.splitext(name)[0].lower() == stem:
            return os.path.join(folder, name)
    return None


def iter_tlabel_files(folder: str) -> Iterable[str]:
    """Yield ``.tlabel`` files directly inside ``folder`` (non recursive)."""

    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return
    for name in names:
        if name.lower().endswith(FILE_SUFFIX):
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                yield path
