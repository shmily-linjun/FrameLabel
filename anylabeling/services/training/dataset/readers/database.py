"""Dataset-database source for the training window (fork.69).

In database mode both the statistics and the training input come from the
dataset database.  This module

* turns repository aggregates into the same :class:`DatasetSnapshot` the YAML
  path produces, so the dialog renders both sources with one code path;
* renders YOLO label lines from ``annotation_object`` rows, mirroring the
  rules of ``LabelConverter.custom_to_yolo`` (hbb / seg / obb);
* lists the images that are missing on disk so materializing can fail loudly
  instead of silently training on fewer images.

It is Qt-free and translation-free.
"""

from __future__ import annotations

import datetime
import json
import os

from ..contract import CategoryRow, DatasetEntry, DatasetSnapshot, SplitRow
from ....formats.geometry import holes_to_slit

#: Training task -> ``LabelConverter`` mode.
TASK_MODES = {"Detect": "hbb", "Segment": "seg", "OBB": "obb"}

#: Splits that may appear in the database (mirrors ``dataset.SPLITS``).
DB_SPLITS = ("train", "val", "test", "none")

#: File name of the SQLite database created in a dataset root.
DATASET_DATABASE_NAMES = ("xanylabeling.db",)


def locate_dataset_database(path):
    """Return the dataset database for a file or folder path, if any."""

    if not path:
        return None
    path = os.path.abspath(str(path))
    if os.path.isfile(path):
        return path if path.lower().endswith(".db") else None
    if not os.path.isdir(path):
        return None
    for name in DATASET_DATABASE_NAMES:
        candidate = os.path.join(path, name)
        if os.path.isfile(candidate):
            return candidate
    return None


def clamp_points(points, width, height):
    """Same clamping as ``LabelConverter.clamp_points``."""

    return [
        [
            max(0, min(float(point[0]), width - 1)),
            max(0, min(float(point[1]), height - 1)),
        ]
        for point in points
    ]


def _outer_points(shape):
    """Outer points of a stored object."""

    points = shape.get("points")
    if isinstance(points, dict):
        return points.get("outer") or []
    return points or []


def _shape_holes(shape):
    """Interior rings of a stored object."""

    holes = shape.get("holes")
    if holes:
        return holes
    points = shape.get("points")
    if isinstance(points, dict):
        return points.get("holes") or []
    return []


def render_yolo_lines(
    objects, width, height, classes, mode="hbb"
):
    """Render one line per object in the given YOLO ``mode``.

    Returns ``(lines, skipped)`` where ``skipped`` counts objects that the
    format cannot represent (unknown class, wrong point count, out-of-bounds
    rotation box, or a shape type the mode does not support).
    """

    lines = []
    skipped = 0
    if not width or not height:
        return lines, len(objects)
    for shape in objects or ():
        label = shape.get("label")
        if label not in classes:
            skipped += 1
            continue
        class_index = classes.index(label)
        shape_type = shape.get("shape_type")
        points = _outer_points(shape)
        if mode == "hbb":
            if shape_type != "rectangle" or len(points) not in (2, 4):
                skipped += 1
                continue
            if len(points) == 2:
                (x0, y0), (x1, y1) = points
                points = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
            clamped = clamp_points(points, width, height)
            x_center = (clamped[0][0] + clamped[2][0]) / (2 * width)
            y_center = (clamped[0][1] + clamped[2][1]) / (2 * height)
            box_width = abs(clamped[2][0] - clamped[0][0]) / width
            box_height = abs(clamped[2][1] - clamped[0][1]) / height
            if box_width <= 0 or box_height <= 0:
                skipped += 1
                continue
            lines.append(
                "%d %.6f %.6f %.6f %.6f"
                % (class_index, x_center, y_center, box_width, box_height)
            )
        elif mode == "seg":
            if shape_type != "polygon" or len(points) < 3:
                skipped += 1
                continue
            clamped = clamp_points(points, width, height)
            holes = _shape_holes(shape)
            if holes:
                clamped_holes = [
                    clamp_points(ring, width, height)
                    for ring in holes
                    if isinstance(ring, (list, tuple)) and len(ring) >= 3
                ]
                if clamped_holes:
                    clamped = holes_to_slit(clamped, clamped_holes)
            coordinates = []
            for point in clamped:
                coordinates.append("%.6f" % (point[0] / width))
                coordinates.append("%.6f" % (point[1] / height))
            lines.append("%d %s" % (class_index, " ".join(coordinates)))
        elif mode == "obb":
            if shape_type != "rotation" or len(points) != 4:
                skipped += 1
                continue
            if any(
                point[0] < 0
                or point[0] > width
                or point[1] < 0
                or point[1] > height
                for point in points
            ):
                # OBB corners cannot be clamped without distorting the box.
                skipped += 1
                continue
            coordinates = []
            for point in points:
                coordinates.append("%s" % (point[0] / width))
                coordinates.append("%s" % (point[1] / height))
            lines.append("%d %s" % (class_index, " ".join(coordinates)))
        else:
            skipped += 1
    return lines, skipped


def split_overview(repository) -> dict:
    """``split -> {images, labeled_images, objects}`` for the database."""

    result = {split: {"images": 0, "labeled_images": 0, "objects": 0}
              for split in DB_SPLITS}
    for row in repository.db.query(
        "SELECT split, COUNT(*) AS images FROM image_file "
        "WHERE dataset_id = ? AND is_deleted = 0 GROUP BY split",
        (repository.dataset_id,),
    ):
        split = str(row["split"])
        result.setdefault(
            split, {"images": 0, "labeled_images": 0, "objects": 0}
        )["images"] = int(row["images"])
    # One image can carry several categories, so images and objects are counted
    # separately instead of summing the per-category rows.
    for row in repository.db.query(
        "SELECT f.split AS split, COUNT(DISTINCT f.id) AS labeled, "
        " COUNT(o.id) AS objects "
        "FROM image_file f "
        "JOIN annotation_object o "
        "  ON o.image_id = f.id AND o.is_deleted = 0 "
        "WHERE f.dataset_id = ? AND f.is_deleted = 0 "
        "GROUP BY f.split",
        (repository.dataset_id,),
    ):
        split = str(row["split"])
        bucket = result.setdefault(
            split, {"images": 0, "labeled_images": 0, "objects": 0}
        )
        bucket["labeled_images"] = int(row["labeled"])
        bucket["objects"] = int(row["objects"])
    return result


def snapshot_from_repository(repository) -> DatasetSnapshot:
    """Build the dialog snapshot of a dataset database."""

    root = dataset_root(repository)
    category_rows = repository.category_counts()
    names = [row["name"] for row in category_rows]
    status_by_name = {
        str(row["name"]): str(row.get("status") or "enabled")
        for row in category_rows
    }
    per_split = repository.category_split_counts()
    split_images: dict = {}
    split_objects: dict = {}
    for row in per_split:
        name = str(row["name"])
        split = str(row["split"])
        split_images.setdefault(name, {})[split] = int(
            row["image_count"] or 0
        )
        split_objects.setdefault(name, {})[split] = int(
            row["object_count"] or 0
        )
    categories = tuple(
        CategoryRow(
            name=str(name),
            image_count=sum(split_images.get(str(name), {}).values()),
            object_count=sum(split_objects.get(str(name), {}).values()),
            split_images=dict(split_images.get(str(name), {})),
            split_objects=dict(split_objects.get(str(name), {})),
            status=status_by_name.get(str(name), "enabled"),
        )
        for name in names
    )
    overview = split_overview(repository)
    splits = tuple(
        SplitRow(
            split=split,
            images=bucket["images"],
            objects=bucket["objects"],
            labeled_images=bucket["labeled_images"],
            missing_labels=0,
        )
        for split, bucket in overview.items()
        if bucket["images"] or split in DB_SPLITS
    )
    total_images = sum(bucket["images"] for bucket in overview.values())
    total_objects = sum(bucket["objects"] for bucket in overview.values())
    labeled_images = sum(
        bucket["labeled_images"] for bucket in overview.values()
    )
    return DatasetSnapshot(
        source=root,
        data_yaml=None,
        root=root,
        mode="database",
        names=tuple(str(name) for name in names),
        splits=splits,
        categories=categories,
        total_images=total_images,
        total_objects=total_objects,
        labeled_images=labeled_images,
        empty_label_images=max(0, total_images - labeled_images),
        missing_labels=0,
        unknown_class_ids=0,
    )


def dataset_root(repository) -> str:
    """Absolute dataset root for a repository.

    ``dataset.root_path`` may be empty (the database sits in the dataset root)
    or an absolute path; a relative value is resolved against the database
    directory.
    """

    row = repository.dataset()
    root_path = str(row.get("root_path") or "")
    database_dir = os.path.dirname(str(getattr(repository.db, "path", "")))
    if not root_path:
        return database_dir or os.getcwd()
    if os.path.isabs(root_path):
        return root_path
    return os.path.normpath(os.path.join(database_dir, root_path))


def database_entries(repository, task_type="Detect") -> tuple:
    """Images of the database as training-view entries with rendered labels.

    Returns ``(entries, stats)``; ``stats`` carries the counts the dialog and
    the manifest need (missing images, skipped objects, empty labels).
    """

    mode = TASK_MODES.get(task_type, "hbb")
    snapshot = snapshot_from_repository(repository)
    classes = list(snapshot.names)
    root = snapshot.root
    entries = []
    stats = {
        "missing_images": [],
        "skipped_objects": 0,
        "empty_label_images": 0,
        "rendered_objects": 0,
    }
    for row in repository.export_rows():
        image_path = os.path.join(root, str(row["rel_path"]))
        if not os.path.isfile(image_path):
            stats["missing_images"].append(str(row["rel_path"]))
            continue
        lines, skipped = render_yolo_lines(
            row["objects"],
            int(row["width"] or 0),
            int(row["height"] or 0),
            classes,
            mode,
        )
        stats["skipped_objects"] += skipped
        stats["rendered_objects"] += len(lines)
        if not lines:
            stats["empty_label_images"] += 1
        entries.append(
            DatasetEntry(
                image_path=image_path,
                split=str(row["split"] or "none"),
                label_lines=tuple(lines),
            )
        )
    return entries, stats


def write_manifest(
    view_dir, repository, snapshot, stats, task_type, fingerprint=""
):
    """Write ``source.json`` next to the materialized dataset (fork.69)."""

    row = repository.dataset()
    payload = {
        "source": "database",
        "database": str(repository.db.path),
        "dataset_uuid": str(row.get("uuid") or ""),
        "dataset_name": str(row.get("name") or ""),
        "dataset_updated_at": str(row.get("updated_at") or ""),
        "fingerprint": str(fingerprint),
        "task_type": task_type,
        "materialized_at": datetime.datetime.now().isoformat(
            timespec="seconds"
        ),
        "counts": {
            "images": int(snapshot.total_images),
            "objects": int(snapshot.total_objects),
            "rendered_objects": int(stats.get("rendered_objects", 0)),
            "skipped_objects": int(stats.get("skipped_objects", 0)),
            "empty_label_images": int(stats.get("empty_label_images", 0)),
            "missing_images": len(stats.get("missing_images", [])),
        },
    }
    path = os.path.join(view_dir, "source.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    return path
