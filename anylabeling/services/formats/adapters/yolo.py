"""YOLO codec and in-process adapter (first format of the adapter layer).

The module has three layers:

* pure row/payload primitives extracted from the historical
  ``LabelConverter`` and the training materializer: ``parse_yolo_rows``,
  ``read_label_payload``, ``count_label_rows``, ``encode_lines``,
  ``encode_pose_lines`` and ``remap_yolo_lines``;
* :class:`YoloAdapter`, the stateless ``FormatAdapter`` used through the
  static registry;
* the :data:`YOLO_SPEC` capability declaration (tasks, directions, class
  sources and options).

Nothing here imports Qt, ``views`` or the dataset database.  ``PIL`` is
imported lazily inside the image-size probe so listing capabilities stays
cheap.

Two existing YOLO writers intentionally have different semantics today:

* the export path (``LabelConverter.custom_to_yolo``) writes polygon rows with
  raw float strings, accepts rectangles in segment mode and does not skip
  zero-size boxes;
* the training materializer (``readers/database.render_yolo_lines``) writes
  six-decimal coordinates, only accepts polygons in segment mode and skips
  degenerate boxes.

``encode_lines(..., profile="export" | "training")`` keeps both golden outputs
byte-for-byte while sharing the coordinate/class/holes logic.  Converging the
two profiles is a decision for the lead; see the final task report.
"""

from __future__ import annotations

import math
import os
import shutil
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

from ....core.schema import create_xlabel_template
from ..contract import (
    CodecConfig,
    ExportResult,
    ExportTarget,
    FormatRecord,
    FormatSpec,
    ImageRef,
    ImportInput,
    ImportResult,
    FormatIssue,
    PoseSchema,
)
from ..errors import (
    FormatConfigError,
    FormatError,
    FormatParseError,
    FormatUnsupportedError,
    FormatValidationError,
    FormatWriteError,
)
from ..geometry import holes_to_slit, split_slit_ring
from ..yaml_io import load_yaml_config
from ..yolo import (
    find_dataset_yaml,
    iter_images,
    label_path_for,
    names_from_data,
    resolve_root,
    split_dirs,
)

FORMAT_ID = "yolo"

#: Canonical task -> YOLO mode.
TASK_MODES = {
    "detect": "hbb",
    "segment": "seg",
    "obb": "obb",
    "pose": "pose",
}
#: YOLO mode -> canonical task.
MODE_TASKS = {
    "hbb": "detect",
    "seg": "segment",
    "obb": "obb",
    "pose": "pose",
}
#: Historical mode names accepted on input.
MODE_ALIASES = {
    **TASK_MODES,
    "hbb": "hbb",
    "seg": "seg",
    "obb": "obb",
    "pose": "pose",
}

YOLO_SPEC = FormatSpec(
    format_id=FORMAT_ID,
    display_key="format.yolo",
    tasks=("detect", "segment", "obb", "pose"),
    directions=frozenset({"import", "export"}),
    granularity="image",
    class_sources={
        "import": ("dataset", "classes_file", "data_yaml", "pose_cfg"),
        "export": ("dataset", "classes_file", "pose_cfg"),
    },
    task_aliases={"hbb": "detect", "seg": "segment"},
    target_kind="dir",
    extensions=(".txt", ".yaml", ".yml"),
    options=(
        "split_layout",
        "save_images",
        "skip_empty",
        "write_dataset_yaml",
        "obb_boundary_policy",
    ),
    supports_layout=True,
    limitations=("pose_dataset_layout",),
)


def resolve_mode(task: str) -> str:
    """Return the YOLO mode (``hbb``/``seg``/``obb``/``pose``) for ``task``."""

    try:
        return MODE_ALIASES[str(task)]
    except KeyError as exc:
        raise FormatUnsupportedError(
            f"unsupported YOLO task: {task!r}", code="unsupported_task"
        ) from exc


def canonical_task(task: str) -> str:
    """Return the canonical task id for a YOLO task/mode."""

    return MODE_TASKS[resolve_mode(task)]


# ---------------------------------------------------------------------------
# Geometry / image helpers
# ---------------------------------------------------------------------------


def _clamp(points: Iterable[Sequence[float]], width: int, height: int):
    return [
        [
            max(0, min(float(point[0]), width - 1)),
            max(0, min(float(point[1]), height - 1)),
        ]
        for point in points
    ]


def _rectangle_from_diagonal(vertices):
    (x1, y1), (x2, y2) = vertices[0], vertices[1]
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def _outer_points(shape: Mapping[str, Any]):
    points = shape.get("points")
    if isinstance(points, dict):
        return points.get("outer") or []
    return points or []


def _shape_holes(shape: Mapping[str, Any]):
    holes = shape.get("holes")
    if holes:
        return holes
    points = shape.get("points")
    if isinstance(points, dict):
        return points.get("holes") or []
    return []


def _rotation_theta(points) -> float:
    x1, y1 = points[0]
    x2, y2 = points[1]
    try:
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    except (TypeError, ValueError, IndexError):
        return 0.0
    if angle < 0:
        angle += 360
    return angle / 360 * (2 * math.pi)


def _probe_image_size(path: str, width: int = 0, height: int = 0):
    """Return positive image dimensions, probing the file only when needed."""

    if width and height:
        return int(width), int(height)
    try:
        from PIL import Image

        with Image.open(str(path)) as image:
            return int(image.width), int(image.height)
    except Exception:  # noqa: BLE001 - caller reports the unusable image
        return 0, 0


# ---------------------------------------------------------------------------
# Row parsing (strict for import, lenient for training statistics)
# ---------------------------------------------------------------------------


def parse_yolo_rows(
    path,
    *,
    minimum_values: int,
    maximum_values: int | None = None,
):
    """Parse a YOLO ``.txt`` file into ``(line, class_index, values)``.

    Blank lines are skipped, separators are any whitespace.  A bad row raises
    :class:`FormatParseError` naming the file, the 1-based line and the
    reason, matching the historical ``YoloAnnotationError`` messages.
    """

    name = os.path.basename(str(path))
    try:
        with open(str(path), "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError as exc:
        raise FormatParseError(
            f"{name}: cannot read the label file ({exc})",
            source=str(path),
            code="yolo_read",
        ) from exc
    rows = []
    for line_number, raw in enumerate(lines, 1):
        tokens = raw.split()
        if not tokens:
            continue
        try:
            class_index = int(float(tokens[0]))
        except ValueError as exc:
            raise FormatParseError(
                f"{name}:{line_number}: class index {tokens[0]!r} "
                "is not a number",
                source=str(path),
                line=line_number,
                code="yolo_class_index",
            ) from exc
        values = []
        for token in tokens[1:]:
            try:
                values.append(float(token))
            except ValueError as exc:
                raise FormatParseError(
                    f"{name}:{line_number}: {token!r} is not a number",
                    source=str(path),
                    line=line_number,
                    code="yolo_number",
                ) from exc
        if len(values) < minimum_values:
            raise FormatParseError(
                f"{name}:{line_number}: expected at least "
                f"{minimum_values} values, found {len(values)}",
                source=str(path),
                line=line_number,
                code="yolo_values",
            )
        if maximum_values is not None and len(values) > maximum_values:
            raise FormatParseError(
                f"{name}:{line_number}: expected {maximum_values} values, "
                f"found {len(values)}",
                source=str(path),
                line=line_number,
                code="yolo_values",
            )
        rows.append((line_number, class_index, values))
    return rows


def count_label_rows(label_path: str) -> tuple[int, list[int]]:
    """Return ``(object_count, class_ids)``; ``-1`` means "no label file".

    This is the lenient parser used by the training statistics: unlike the
    import path it skips malformed rows and only looks at the class column.
    """

    try:
        with open(str(label_path), "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return -1, []
    class_ids: list[int] = []
    for line in lines:
        parts = line.split()
        if not parts:
            continue
        try:
            class_ids.append(int(float(parts[0])))
        except ValueError:
            continue
    return len(class_ids), class_ids


def remap_yolo_lines(
    lines: Sequence[str], index_to_target: Mapping[int, int]
) -> tuple[list[str], int, int]:
    """Map the class column of YOLO rows.

    Returns ``(output_lines, remapped, skipped)``.  Empty lines are ignored,
    malformed class columns and unmapped ids count as skipped, and the rest of
    the row is preserved token-for-token.
    """

    output: list[str] = []
    remapped = 0
    skipped = 0
    for line in lines or ():
        parts = line.split()
        if not parts:
            continue
        try:
            class_id = int(float(parts[0]))
        except (TypeError, ValueError):
            skipped += 1
            continue
        target = index_to_target.get(class_id)
        if target is None:
            skipped += 1
            continue
        if target != class_id:
            remapped += 1
        parts[0] = str(target)
        output.append(" ".join(parts))
    return output, remapped, skipped


# ---------------------------------------------------------------------------
# Pose schema
# ---------------------------------------------------------------------------


def parse_pose_schema(data: Any) -> PoseSchema:
    """Validate and parse a YOLO pose YAML mapping."""

    if not isinstance(data, Mapping):
        raise FormatConfigError(
            "Invalid pose config: root node must be a mapping.",
            code="pose_config",
        )
    classes = data.get("classes")
    if not isinstance(classes, Mapping) or not classes:
        raise FormatConfigError(
            "Invalid pose config: missing or invalid 'classes' mapping.",
            code="pose_config",
        )
    parsed: dict[str, tuple[str, ...]] = {}
    for class_name, keypoints in classes.items():
        if not isinstance(class_name, str) or not class_name.strip():
            raise FormatConfigError(
                "Invalid pose config: class names must be non-empty strings.",
                code="pose_config",
            )
        if not isinstance(keypoints, (list, tuple)) or not keypoints or any(
            not isinstance(name, str) or not name for name in keypoints
        ):
            raise FormatConfigError(
                f"Invalid pose config: class {class_name!r} needs a "
                "non-empty keypoint name list.",
                code="pose_config",
            )
        parsed[class_name.strip()] = tuple(keypoints)
    return PoseSchema(
        classes=parsed,
        has_visible=bool(data.get("has_visible", True)),
    )


def load_pose_schema(path: str) -> PoseSchema:
    """Read a YOLO pose config YAML file."""

    try:
        with open(str(path), "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle.read())
    except OSError as exc:
        raise FormatConfigError(
            f"cannot read pose config {path}: {exc}",
            source=str(path),
            code="pose_config",
        ) from exc
    except yaml.YAMLError as exc:
        raise FormatConfigError(
            f"Invalid pose config: {exc}",
            source=str(path),
            code="pose_config",
        ) from exc
    if data is None:
        data = {}
    return parse_pose_schema(data)


# ---------------------------------------------------------------------------
# Read: YOLO rows -> canonical payload
# ---------------------------------------------------------------------------


def _class_name(
    class_index: int,
    classes: Sequence[str],
    source: str,
    path,
    line_number: int,
) -> str:
    class_source = source or "class list"
    if class_index < 0 or class_index >= len(classes):
        raise FormatParseError(
            f"{os.path.basename(str(path))}:{line_number}: class index "
            f"{class_index} is out of range for {len(classes)} class names "
            f"({class_source})",
            source=str(path),
            line=line_number,
            code="yolo_class_range",
        )
    return classes[class_index]


def _image_paths_for_read(image_path: str, width: int, height: int):
    img_w, img_h = _probe_image_size(image_path, width, height)
    if img_w <= 0 or img_h <= 0:
        raise FormatConfigError(
            f"cannot determine the image size of {image_path}",
            source=str(image_path),
            code="image_size",
        )
    return img_w, img_h


def read_label_payload(
    label_file,
    image_file,
    *,
    task: str,
    classes: Sequence[str] = (),
    pose: PoseSchema | None = None,
    classes_source: str = "",
    width: int = 0,
    height: int = 0,
) -> dict:
    """Read one YOLO label file into an XLABEL-shaped payload.

    Mirrors the output of the historical ``yolo_to_custom`` /
    ``yolo_obb_to_custom`` / ``yolo_pose_to_custom`` helpers, including their
    shape dictionaries and ``imagePath``/``imageWidth``/``imageHeight`` keys.
    """

    mode = resolve_mode(task)
    label_name = os.path.basename(str(label_file))

    if mode == "pose":
        if pose is None:
            raise FormatConfigError(
                "YOLO pose requires a pose configuration (classes + "
                "keypoints)",
                code="pose_config",
            )
        class_names = tuple(pose.classes.keys())
        source = classes_source or "pose config"
        rows = parse_yolo_rows(label_file, minimum_values=4)
        img_w, img_h = _image_paths_for_read(image_file, width, height)
        interval = 3 if pose.has_visible else 2
        shapes = []
        for index, (line_number, class_index, values) in enumerate(rows):
            label = _class_name(
                class_index, class_names, source, label_file, line_number
            )
            keypoints = values[4:]
            if len(keypoints) % interval:
                raise FormatParseError(
                    f"{label_name}:{line_number}: keypoint values are not a "
                    f"multiple of {interval}",
                    source=str(label_file),
                    line=line_number,
                    code="pose_keypoints",
                )
            cx, cy, nw, nh = values[:4]
            xmin = int((cx - nw / 2) * img_w)
            ymin = int((cy - nh / 2) * img_h)
            xmax = int((cx + nw / 2) * img_w)
            ymax = int((cy + nh / 2) * img_h)
            points = [
                [xmin, ymin],
                [xmax, ymin],
                [xmax, ymax],
                [xmin, ymax],
            ]
            shapes.append(
                {
                    "label": label,
                    "shape_type": "rectangle",
                    "flags": {},
                    "points": points,
                    "group_id": index,
                    "description": None,
                    "difficult": False,
                    "attributes": {},
                }
            )
            keypoint_names = pose.classes[label]
            for offset in range(0, len(keypoints), interval):
                x = keypoints[offset] * img_w
                y = keypoints[offset + 1] * img_h
                flag = (
                    int(keypoints[offset + 2])
                    if pose.has_visible
                    else 0
                )
                if (x == 0 and y == 0) or (flag == 0 and pose.has_visible):
                    continue
                shapes.append(
                    {
                        "label": keypoint_names[offset // interval],
                        "shape_type": "point",
                        "flags": {},
                        "points": [[x, y]],
                        "group_id": index,
                        "description": None,
                        "difficult": bool(
                            interval == 3 and flag == 1
                        ),
                        "attributes": {},
                    }
                )
        return create_xlabel_template(
            shapes=shapes,
            image_path=os.path.basename(str(image_file)),
            image_height=img_h,
            image_width=img_w,
        )

    class_names = tuple(classes)
    if not class_names:
        raise FormatConfigError(
            f"YOLO {mode} import requires class names",
            code="classes_required",
        )
    source = classes_source or "class list"

    if mode == "obb":
        rows = parse_yolo_rows(
            label_file, minimum_values=8, maximum_values=8
        )
        img_w, img_h = _image_paths_for_read(image_file, width, height)
        shapes = []
        for line_number, class_index, values in rows:
            label = _class_name(
                class_index, class_names, source, label_file, line_number
            )
            x0, y0, x1, y1, x2, y2, x3, y3 = values
            points = [
                [x0 * img_w, y0 * img_h],
                [x1 * img_w, y1 * img_h],
                [x2 * img_w, y2 * img_h],
                [x3 * img_w, y3 * img_h],
            ]
            shapes.append(
                {
                    "label": label,
                    "shape_type": "rotation",
                    "flags": {},
                    "points": points,
                    "group_id": None,
                    "description": None,
                    "difficult": False,
                    "direction": _rotation_theta(points),
                    "attributes": {},
                }
            )
        return create_xlabel_template(
            shapes=shapes,
            image_path=os.path.basename(str(image_file)),
            image_height=img_h,
            image_width=img_w,
        )

    if mode == "seg":
        rows = parse_yolo_rows(label_file, minimum_values=6)
    else:
        rows = parse_yolo_rows(
            label_file, minimum_values=4, maximum_values=4
        )
    img_w, img_h = _image_paths_for_read(image_file, width, height)
    shapes = []
    for line_number, class_index, values in rows:
        label = _class_name(
            class_index, class_names, source, label_file, line_number
        )
        if mode == "hbb":
            shape_type = "rectangle"
            cx, cy, nw, nh = values
            xmin = (cx - nw / 2) * img_w
            ymin = (cy - nh / 2) * img_h
            xmax = (cx + nw / 2) * img_w
            ymax = (cy + nh / 2) * img_h
            points = [
                [xmin, ymin],
                [xmax, ymin],
                [xmax, ymax],
                [xmin, ymax],
            ]
        else:
            shape_type = "polygon"
            if len(values) % 2:
                raise FormatParseError(
                    f"{label_name}:{line_number}: a polygon needs an even "
                    f"number of coordinates, found {len(values)}",
                    source=str(label_file),
                    line=line_number,
                    code="yolo_seg_odd",
                )
            points = [
                [x * img_w, y * img_h]
                for x, y in zip(values[0::2], values[1::2])
            ]
        shape = {
            "label": label,
            "shape_type": shape_type,
            "flags": {},
            "points": points,
            "group_id": None,
            "description": None,
            "difficult": False,
            "attributes": {},
        }
        if shape_type == "polygon":
            # YOLO segment rows cannot carry holes, so exporters write a
            # weakly-simple ring with zero-width bridges.  Recover the material
            # outer ring and the holes here, where every YOLO upload and
            # "open YOLO dataset" path enters.  Plain polygons are returned
            # unchanged and keep the exact legacy payload (no extra key).
            outer, holes = split_slit_ring(points)
            if holes:
                shape["points"] = [[x, y] for x, y in outer]
                shape["holes"] = [
                    [[x, y] for x, y in ring] for ring in holes
                ]
        shapes.append(shape)
    return create_xlabel_template(
        shapes=shapes,
        image_path=os.path.basename(str(image_file)),
        image_height=img_h,
        image_width=img_w,
    )


# ---------------------------------------------------------------------------
# Write: canonical shapes -> YOLO rows
# ---------------------------------------------------------------------------


def encode_lines(
    objects: Iterable[Mapping[str, Any]],
    width: int,
    height: int,
    classes: Sequence[str],
    mode: str = "hbb",
    *,
    profile: str = "export",
    obb_boundary_policy: str = "skip",
) -> tuple[list[str], int]:
    """Encode shapes to YOLO rows.

    ``profile`` selects the historical consumer semantics:

    * ``"export"`` — ``LabelConverter.custom_to_yolo``: rectangles are accepted
      as polygons in segment mode, segment coordinates use raw ``str(float)``,
      and zero-size boxes are not skipped;
    * ``"training"`` — ``readers.database.render_yolo_lines``: segment mode
      only accepts polygons, all coordinates use six decimals and degenerate
      boxes are skipped.

    The shared implementation keeps both golden outputs byte-for-byte; the
    profile split is an explicit decision point, not an accident.
    """

    if profile not in ("export", "training"):
        raise ValueError(f"unknown YOLO line profile: {profile!r}")
    mode = resolve_mode(mode)
    if mode == "pose":
        raise FormatUnsupportedError(
            "pose rows use encode_pose_lines()", code="pose_lines"
        )
    training = profile == "training"
    objects = list(objects or ())
    if not width or not height:
        return [], len(objects)
    class_list = list(classes)
    lines: list[str] = []
    skipped = 0
    for shape in objects:
        label = shape.get("label")
        if label not in class_list:
            skipped += 1
            continue
        class_index = class_list.index(label)
        shape_type = shape.get("shape_type")
        points = _outer_points(shape)
        if mode == "hbb":
            if shape_type != "rectangle" or len(points) not in (2, 4):
                skipped += 1
                continue
            if len(points) == 2:
                points = _rectangle_from_diagonal(points)
            clamped = _clamp(points, width, height)
            x_center = (clamped[0][0] + clamped[2][0]) / (2 * width)
            y_center = (clamped[0][1] + clamped[2][1]) / (2 * height)
            box_width = abs(clamped[2][0] - clamped[0][0]) / width
            box_height = abs(clamped[2][1] - clamped[0][1]) / height
            if training and (box_width <= 0 or box_height <= 0):
                skipped += 1
                continue
            lines.append(
                f"{class_index} {x_center:.6f} {y_center:.6f} "
                f"{box_width:.6f} {box_height:.6f}"
            )
        elif mode == "seg":
            if training:
                if shape_type != "polygon" or len(points) < 3:
                    skipped += 1
                    continue
            elif shape_type not in (
                "polygon",
                "rectangle",
                "quadrilateral",
            ):
                skipped += 1
                continue
            elif shape_type == "rectangle" and len(points) == 2:
                points = _rectangle_from_diagonal(points)
            if len(points) < 3:
                skipped += 1
                continue
            clamped = _clamp(points, width, height)
            holes = _shape_holes(shape)
            if holes:
                clamped_holes = [
                    _clamp(ring, width, height)
                    for ring in holes
                    if isinstance(ring, (list, tuple)) and len(ring) >= 3
                ]
                if clamped_holes:
                    clamped = holes_to_slit(clamped, clamped_holes)
            coordinates = []
            for point in clamped:
                if training:
                    coordinates.append("%.6f" % (point[0] / width))
                    coordinates.append("%.6f" % (point[1] / height))
                else:
                    coordinates.append(str(point[0] / width))
                    coordinates.append(str(point[1] / height))
            lines.append(f"{class_index} " + " ".join(coordinates))
        elif mode == "obb":
            if shape_type != "rotation" or len(points) != 4:
                skipped += 1
                continue
            skip_oob = training or obb_boundary_policy == "skip"
            if skip_oob and any(
                point[0] < 0
                or point[0] > width
                or point[1] < 0
                or point[1] > height
                for point in points
            ):
                skipped += 1
                continue
            coordinates = []
            for point in points:
                coordinates.append(str(point[0] / width))
                coordinates.append(str(point[1] / height))
            lines.append(f"{class_index} " + " ".join(coordinates))
        else:  # pragma: no cover - resolve_mode rejects unknown tasks
            skipped += 1
    return lines, skipped


def encode_pose_lines(
    shapes: Iterable[Mapping[str, Any]],
    width: int,
    height: int,
    pose: PoseSchema,
    *,
    source: str = "",
) -> tuple[list[str], int]:
    """Encode YOLO pose rows (rectangle + keypoints grouped by ``group_id``).

    The output mirrors ``LabelConverter.custom_to_yolo(..., mode="pose")``.
    ``skipped`` counts shapes whose type is not rectangle/point.
    """

    shapes = list(shapes or ())
    if not width or not height:
        return [], len(shapes)
    if pose is None:
        raise FormatConfigError(
            "YOLO pose export requires a pose configuration (classes + "
            "keypoints)",
            code="pose_config",
        )
    if not pose.classes:
        raise FormatConfigError(
            "YOLO pose configuration has no classes", code="pose_config"
        )
    pose_data: dict[int, dict[str, Any]] = {}
    skipped = 0
    for shape in shapes:
        shape_type = shape.get("shape_type")
        if shape_type not in ("rectangle", "point"):
            skipped += 1
            continue
        group_id = shape.get("group_id")
        if group_id is None:
            raise FormatValidationError(
                f"group_id is None for {shape!r} in {source}.",
                source=source,
                code="pose_group",
            )
        label = shape.get("label")
        points = _clamp(shape.get("points") or [], width, height)
        try:
            group_id = int(group_id)
        except (TypeError, ValueError) as exc:
            raise FormatValidationError(
                f"Invalid group_id {group_id!r} for pose annotation in "
                f"{source}. Group IDs must be integers.",
                source=source,
                code="pose_group",
            ) from exc
        entry = pose_data.setdefault(
            group_id, {"rectangle": [], "keypoints": {}}
        )
        if shape_type == "rectangle":
            if len(points) == 2:
                points = _rectangle_from_diagonal(points)
            entry["rectangle"] = points
            entry["box_label"] = label
        else:
            x, y = points[0]
            difficult = shape.get("difficult", False)
            visible = 1 if difficult is True else 2
            entry["keypoints"][label] = [x, y, visible]
    classes = list(pose.classes.keys())
    max_keypoints = max(len(kpts) for kpts in pose.classes.values())
    lines: list[str] = []
    for group_id, data in pose_data.items():
        if "box_label" not in data or not data.get("rectangle"):
            raise FormatValidationError(
                f"Missing rectangle/box_label for pose group_id={group_id} "
                f"in {source}. Each pose instance needs a rectangle with "
                "the class label.",
                source=source,
                code="pose_group",
            )
        box_label = data["box_label"]
        if box_label not in classes:
            raise FormatValidationError(
                f"Unknown box_label {box_label!r} for pose group_id="
                f"{group_id} in {source}. Expected one of: {classes}",
                source=source,
                code="pose_class",
            )
        box_index = classes.index(box_label)
        kpt_names = pose.classes[box_label]
        rectangle = data["rectangle"]
        x_center = (rectangle[0][0] + rectangle[2][0]) / (2 * width)
        y_center = (rectangle[0][1] + rectangle[2][1]) / (2 * height)
        box_width = abs(rectangle[2][0] - rectangle[0][0]) / width
        box_height = abs(rectangle[2][1] - rectangle[0][1]) / height
        x = round(x_center, 6)
        y = round(y_center, 6)
        w = round(box_width, 6)
        h = round(box_height, 6)
        row = f"{box_index} {x} {y} {w} {h}"
        keypoints = data["keypoints"]
        for name in kpt_names:
            if name not in keypoints:
                row += " 0 0 0" if pose.has_visible else " 0 0"
            else:
                px, py, visible = keypoints[name]
                px = round((int(px) / width), 6)
                py = round((int(py) / height), 6)
                if pose.has_visible:
                    row += f" {px} {py} {visible}"
                else:
                    row += f" {px} {py}"
        for _ in range(max_keypoints - len(kpt_names)):
            row += " 0 0 0" if pose.has_visible else " 0 0"
        lines.append(row)
    return lines, skipped


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------


def _images_from_input(source: ImportInput) -> list[ImageRef]:
    if source.images:
        return list(source.images)
    if source.image_dir:
        base = os.path.abspath(str(source.image_dir))
        return [
            ImageRef(
                path=str(path),
                relative_path=os.path.relpath(str(path), base),
            )
            for path in iter_images(base)
        ]
    return []


def _relative_for_source(image: ImageRef, source: ImportInput) -> str:
    if image.relative_path:
        return image.relative_path
    if source.image_dir:
        try:
            return os.path.relpath(image.path, source.image_dir)
        except ValueError:
            pass
    return os.path.basename(image.path)


def _issue_from_error(error: FormatError, fallback_source: str = "") -> FormatIssue:
    return FormatIssue(
        source=error.source or fallback_source,
        message=str(error),
        code=error.code,
        line=error.line,
    )


def _call_progress(config: CodecConfig, index: int, total: int) -> bool:
    if config.progress is not None:
        if config.progress(index, total):
            return True
    if config.cancel_check is not None and config.cancel_check():
        return True
    return False


def _class_names_for(config: CodecConfig, mode: str) -> tuple[str, ...]:
    if mode == "pose":
        if config.pose is None:
            raise FormatConfigError(
                "YOLO pose requires a pose configuration (classes + "
                "keypoints)",
                code="pose_config",
            )
        return tuple(config.pose.classes.keys())
    classes = tuple(config.classes)
    if not classes:
        raise FormatConfigError(
            f"YOLO {mode} requires class names", code="classes_required"
        )
    return classes


class YoloAdapter:
    """Stateless YOLO adapter used through the format registry."""

    spec = YOLO_SPEC

    def read_label(
        self,
        label_file: str,
        image_file: str,
        *,
        task: str = "detect",
        classes: Sequence[str] = (),
        pose: PoseSchema | None = None,
        classes_source: str = "",
        width: int = 0,
        height: int = 0,
    ) -> dict:
        """Read one YOLO label file; useful for per-image import loops."""

        return read_label_payload(
            label_file,
            image_file,
            task=task,
            classes=classes,
            pose=pose,
            classes_source=classes_source,
            width=width,
            height=height,
        )

    def read(
        self, source: ImportInput, config: CodecConfig
    ) -> ImportResult:
        mode = resolve_mode(config.task)
        if source.dataset:
            return self._read_dataset(source.dataset, config, mode)
        return self._read_images(source, config, mode)

    def write(
        self,
        records: Sequence[FormatRecord],
        target: ExportTarget,
        config: CodecConfig,
    ) -> ExportResult:
        mode = resolve_mode(config.task)
        if mode == "pose":
            if config.pose is None:
                raise FormatConfigError(
                    "YOLO pose export requires a pose configuration "
                    "(classes + keypoints)",
                    code="pose_config",
                )
            classes = tuple(config.pose.classes.keys())
        else:
            classes = tuple(config.classes)
            if not classes:
                raise FormatConfigError(
                    f"YOLO {mode} export requires class names",
                    code="classes_required",
                )
        root = str(target.path or "").strip()
        if not root:
            raise FormatWriteError("YOLO export target is empty", code="target")
        try:
            os.makedirs(root, exist_ok=True)
        except OSError as exc:
            raise FormatWriteError(
                f"cannot create export directory {root}: {exc}",
                source=root,
                code="target",
            ) from exc
        options = dict(config.options or {})
        split_layout = bool(options.get("split_layout", mode != "pose"))
        write_yaml = bool(
            options.get("write_dataset_yaml", split_layout)
        )
        save_images = bool(options.get("save_images", False))
        skip_empty = bool(options.get("skip_empty", False))
        obb_policy = str(options.get("obb_boundary_policy", "skip"))
        if split_layout:
            for split in ("train", "val", "test", "none"):
                try:
                    os.makedirs(
                        os.path.join(root, "images", split), exist_ok=True
                    )
                    os.makedirs(
                        os.path.join(root, "labels", split), exist_ok=True
                    )
                except OSError as exc:
                    raise FormatWriteError(
                        f"cannot create export directory {root}: {exc}",
                        source=root,
                        code="target",
                    ) from exc

        result = ExportResult()
        seen: set[str] = set()
        records = list(records or ())
        total = len(records)
        for index, record in enumerate(records, 1):
            if _call_progress(config, index, total):
                break
            payload = record.payload
            image = record.image
            split = image.split if image.split in (
                "train",
                "val",
                "test",
                "none",
            ) else "none"
            relative = _safe_relative(
                image.relative_path or os.path.basename(image.path)
            )
            relative = _relative_for_layout(
                relative, split, split_layout
            )
            stem, _extension = os.path.splitext(relative)
            if split_layout:
                label_rel = os.path.join("labels", split, stem + ".txt")
                image_rel = os.path.join("images", split, relative)
            else:
                label_rel = stem + ".txt"
                image_rel = relative
            label_path = os.path.join(root, label_rel)
            if label_path in seen:
                result.issues.append(
                    FormatIssue(
                        source=label_path,
                        message=(
                            "multiple images map to the same YOLO label "
                            f"file: {label_path}"
                        ),
                        code="duplicate_output",
                    )
                )
                continue

            lines: list[str] = []
            skipped = 0
            if payload is not None:
                width = int(payload.get("imageWidth") or 0)
                height = int(payload.get("imageHeight") or 0)
                if not width or not height:
                    width = image.width
                    height = image.height
                width, height = _probe_image_size(image.path, width, height)
                if width <= 0 or height <= 0:
                    result.issues.append(
                        FormatIssue(
                            source=image.path,
                            message=(
                                "cannot determine the image size of "
                                f"{image.path}"
                            ),
                            code="image_size",
                        )
                    )
                    continue
                shapes = payload.get("shapes") or []
                try:
                    if mode == "pose":
                        lines, skipped = encode_pose_lines(
                            shapes,
                            width,
                            height,
                            config.pose,
                            source=image.path,
                        )
                    else:
                        lines, skipped = encode_lines(
                            shapes,
                            width,
                            height,
                            classes,
                            mode,
                            profile="export",
                            obb_boundary_policy=obb_policy,
                        )
                except FormatError as exc:
                    result.issues.append(
                        _issue_from_error(exc, fallback_source=image.path)
                    )
                    continue
            result.skipped += skipped
            if not lines and skip_empty:
                continue
            try:
                os.makedirs(os.path.dirname(label_path), exist_ok=True)
                with open(label_path, "w", encoding="utf-8") as handle:
                    if lines:
                        handle.write("\n".join(lines) + "\n")
            except OSError as exc:
                result.issues.append(
                    FormatIssue(
                        source=label_path,
                        message=f"cannot write {label_path}: {exc}",
                        code="write",
                    )
                )
                continue
            seen.add(label_path)
            result.written.append(label_path)
            result.objects += len(lines)
            if save_images:
                image_path = os.path.join(root, image_rel)
                try:
                    os.makedirs(os.path.dirname(image_path), exist_ok=True)
                    if not os.path.isfile(image_path):
                        shutil.copy2(image.path, image_path)
                except OSError as exc:
                    result.issues.append(
                        FormatIssue(
                            source=image.path,
                            message=f"cannot copy {image.path}: {exc}",
                            code="copy",
                        )
                    )

        if write_yaml:
            try:
                _write_dataset_yaml(root, classes)
            except OSError as exc:
                raise FormatWriteError(
                    f"cannot write data.yaml in {root}: {exc}",
                    source=root,
                    code="write",
                ) from exc
        return result

    # -- import: per-image labels ----------------------------------------
    def _read_images(
        self, source: ImportInput, config: CodecConfig, mode: str
    ) -> ImportResult:
        images = _images_from_input(source)
        if not images:
            raise FormatConfigError(
                "YOLO import requires images (or an image directory)",
                code="missing_images",
            )
        if source.label_file and len(images) != 1:
            raise FormatConfigError(
                "a single label_file can only be used with one image",
                code="label_file",
            )
        classes = _class_names_for(config, mode)
        classes_source = config.classes_source or "class list"
        result = ImportResult(classes=classes, pose=config.pose, total=len(images))
        for index, image in enumerate(images, 1):
            if _call_progress(config, index, total=len(images)):
                break
            relative = _relative_for_source(image, source)
            width, height = _probe_image_size(
                image.path, image.width, image.height
            )
            if source.label_file:
                label_path = str(source.label_file)
            elif source.label_dir:
                stem = os.path.splitext(os.path.basename(image.path))[0]
                label_path = os.path.join(
                    str(source.label_dir), stem + ".txt"
                )
            else:
                label_path = label_path_for(image.path)
            record_image = ImageRef(
                path=image.path,
                width=width,
                height=height,
                relative_path=relative,
                split=image.split or "none",
                image_id=image.image_id,
            )
            record = FormatRecord(image=record_image, source=label_path)
            if not os.path.isfile(label_path):
                result.missing += 1
                result.records.append(record)
                continue
            try:
                payload = read_label_payload(
                    label_path,
                    image.path,
                    task=mode,
                    classes=classes,
                    pose=config.pose,
                    classes_source=classes_source,
                    width=width,
                    height=height,
                )
            except FormatError as exc:
                result.issues.append(
                    _issue_from_error(exc, fallback_source=label_path)
                )
                result.records.append(record)
                continue
            record.payload = payload
            result.records.append(record)
        return result

    # -- import: dataset layout (data.yaml) ------------------------------
    def _read_dataset(
        self, dataset_path: str, config: CodecConfig, mode: str
    ) -> ImportResult:
        if mode == "pose":
            raise FormatUnsupportedError(
                "Pose datasets use a different export layout and are not "
                "supported by this import yet",
                code="pose_dataset_layout",
            )
        yaml_path, root, names, entries = _load_dataset_layout(dataset_path)
        class_names = tuple(names)
        source = str(yaml_path)
        classes_source = source
        result = ImportResult(
            classes=class_names, pose=None, total=len(entries)
        )
        total = len(entries)
        for index, (split, image_path) in enumerate(entries, 1):
            if _call_progress(config, index, total):
                break
            image = Path(image_path)
            try:
                relative = image.relative_to(root).as_posix()
            except ValueError:
                result.issues.append(
                    FormatIssue(
                        source=str(image),
                        message=f"{image}: outside the dataset root",
                        code="outside_root",
                    )
                )
                continue
            split_name = split if split in ("train", "val", "test") else "none"
            label_path = label_path_for(str(image), root=str(root))
            width, height = _probe_image_size(str(image))
            record_image = ImageRef(
                path=str(image),
                width=width,
                height=height,
                relative_path=relative,
                split=split_name,
            )
            record = FormatRecord(image=record_image, source=label_path)
            if not os.path.isfile(label_path):
                result.missing += 1
                result.records.append(record)
                continue
            try:
                payload = read_label_payload(
                    label_path,
                    str(image),
                    task=mode,
                    classes=class_names,
                    classes_source=classes_source,
                    width=width,
                    height=height,
                )
            except FormatError as exc:
                result.issues.append(
                    _issue_from_error(exc, fallback_source=label_path)
                )
                result.records.append(record)
                continue
            record.payload = payload
            result.records.append(record)
        return result


# ---------------------------------------------------------------------------
# Helpers shared with the consumer modules
# ---------------------------------------------------------------------------


def _load_dataset_layout(dataset_path: str):
    path = os.path.abspath(str(dataset_path))
    if os.path.isdir(path):
        found = find_dataset_yaml(path)
        if not found:
            raise FormatParseError(
                f"no data.yaml in {path}", source=path, code="missing_yaml"
            )
        yaml_path = found
    else:
        yaml_path = path
    if not os.path.isfile(yaml_path):
        raise FormatParseError(
            f"file does not exist: {yaml_path}",
            source=yaml_path,
            code="missing_file",
        )
    data = load_yaml_config(yaml_path)
    if not isinstance(data, dict):
        raise FormatParseError(
            f"not a YOLO dataset YAML: {yaml_path}",
            source=yaml_path,
            code="invalid_yaml",
        )
    if data.get("kpt_shape"):
        raise FormatUnsupportedError(
            "Pose datasets use a different export layout and are not "
            "supported by this import yet",
            source=yaml_path,
            code="pose_dataset_layout",
        )
    root = Path(resolve_root(data, yaml_path)).resolve()
    if not root.is_dir():
        raise FormatParseError(
            f"dataset root does not exist: {root}",
            source=yaml_path,
            code="missing_root",
        )
    names = names_from_data(data)
    if not names:
        raise FormatConfigError(
            f"dataset YAML has no 'names': {yaml_path}",
            source=yaml_path,
            code="missing_names",
        )
    split_map = split_dirs(data, str(root))
    if not split_map:
        raise FormatParseError(
            "dataset has no image folder: expected images/<split> or "
            f"train/val keys pointing at existing folders under {root}",
            source=yaml_path,
            code="missing_splits",
        )
    entries = []
    for split, directory in split_map.items():
        for image in sorted(iter_images(directory)):
            entries.append((split, image))
    return yaml_path, root, tuple(names), entries


def _safe_relative(value: str) -> str:
    text = str(value or "").replace("\\", "/")
    text = text.lstrip("/")
    drive, _sep, rest = text.partition(":")
    if drive and len(drive) == 1:
        text = rest.lstrip("/")
    normalized = os.path.normpath(text).replace("\\", "/")
    if normalized in ("", ".") or normalized == os.pardir or normalized.startswith(
        os.pardir + "/"
    ):
        return os.path.basename(str(value or "image"))
    return normalized


def _strip_images_prefix(relative_path: str) -> str:
    parts = relative_path.replace("\\", "/").split("/")
    if len(parts) > 1 and parts[0].lower() == "images":
        return "/".join(parts[1:])
    return relative_path


def _relative_for_layout(
    relative_path: str, split: str, split_layout: bool
) -> str:
    """Remove the parts the YOLO layout re-adds.

    Dataset-root records look like ``images/train/a.jpg``.  The split layout
    adds ``images/<split>/`` itself, so the leading ``images`` is dropped and,
    when the remaining path already starts with the same split directory, that
    directory is dropped too.  Without this the dataset-root round-trip would
    produce ``images/train/train/a.jpg``; source-root records
    (``first/a.jpg``) are unchanged.
    """

    relative = _strip_images_prefix(relative_path)
    if split_layout and split in ("train", "val", "test", "none"):
        prefix = split + "/"
        if relative.startswith(prefix):
            relative = relative[len(prefix):]
    return relative


def _write_dataset_yaml(root: str, classes: Sequence[str]) -> None:
    names = {index: str(name) for index, name in enumerate(classes)}
    payload = {
        "path": os.path.abspath(root),
        "train": "images/train",
        "val": "images/val",
        "test": "images/test",
        "nc": len(names),
        "names": names,
    }
    text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
    text += "# none: images/none (unassigned images; not used for training)\n"
    with open(os.path.join(root, "data.yaml"), "w", encoding="utf-8") as handle:
        handle.write(text)


__all__ = [
    "FORMAT_ID",
    "MODE_ALIASES",
    "MODE_TASKS",
    "TASK_MODES",
    "YOLO_SPEC",
    "YoloAdapter",
    "canonical_task",
    "count_label_rows",
    "encode_lines",
    "encode_pose_lines",
    "load_pose_schema",
    "parse_pose_schema",
    "parse_yolo_rows",
    "read_label_payload",
    "remap_yolo_lines",
    "resolve_mode",
]
