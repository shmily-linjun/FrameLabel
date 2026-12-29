"""Qt-free export data preparation (T25/fork.132).

The GUI export entries used to keep image ordering, dataset-database reads,
YOLO path mapping and tlabel attribution helpers inside
``views/labeling/utils/export.py``.  They are pure data logic, so they live
here and can be tested without Qt.  Every annotation still comes from the
dataset database only (T29 Batch 4); JSON sidecars are never consulted.
"""

from __future__ import annotations

import logging
import os
import os.path as osp

import yaml

from anylabeling.services.export.destination import validate_destination_path

logger = logging.getLogger(__name__)

YOLO_SPLITS = ("train", "val", "test", "none")
_SPLIT_KEYS = ("none", "train", "val", "test")


def _normalize_split(value) -> str:
    return value if isinstance(value, str) and value in _SPLIT_KEYS else "none"


def ordered_unique_images(host):
    """Return the export image list, deduplicated and order-preserving."""

    raw = host.image_list if host.image_list else [host.filename]
    images = []
    seen = set()
    for image_file in raw:
        if not image_file:
            continue
        key = osp.normcase(osp.abspath(image_file))
        if key in seen:
            continue
        seen.add(key)
        images.append(image_file)
    return images


def dataset_category_names(host):
    """Return the Classes-tab order for a DB dataset, or an empty list."""

    repository = getattr(host, "dataset_repository", None)
    if repository is None:
        return []
    try:
        return [
            str(row["name"])
            for row in repository.category_counts()
            if row.get("name")
        ]
    except Exception as error:  # noqa: BLE001 - preserve the export path
        logger.warning("Failed to read dataset categories: %s", error)
        return []


def dataset_annotation_data(host, image_file):
    """Return XLABEL-shaped annotation data from the dataset database.

    This is the only annotation source for GUI export (T29 Batch 4): the
    helper never reads a JSON sidecar, and ``None`` means the image is not
    registered (or its annotation/image size cannot be read).
    """

    repository = getattr(host, "dataset_repository", None)
    root = getattr(host, "dataset_root", None)
    if repository is None or not root:
        return None
    try:
        relative = osp.relpath(image_file, root).replace(os.sep, "/")
        row = repository.find_image(relative)
    except Exception as error:  # noqa: BLE001 - export must not stop here
        logger.warning(
            "Failed to locate %s in the dataset: %s", image_file, error
        )
        row = None
    if row is None:
        logger.warning("Image is not registered in the dataset: %s", image_file)
        return None
    try:
        annotation = repository.load_annotation(int(row["id"]))
    except Exception as error:  # noqa: BLE001 - export must not stop here
        logger.warning(
            "Failed to read the annotation of %s: %s", image_file, error
        )
        return None
    width = int(row.get("width") or 0)
    height = int(row.get("height") or 0)
    if width <= 0 or height <= 0:
        try:
            from PIL import Image

            with Image.open(image_file) as image:
                width, height = image.size
        except Exception as error:  # noqa: BLE001 - skip this image
            logger.warning(
                "Failed to read the image size of %s: %s", image_file, error
            )
            return None
    return {
        "imagePath": osp.basename(image_file),
        "imageWidth": int(width),
        "imageHeight": int(height),
        "shapes": list(annotation.shapes),
    }


def collect_dataset_annotations(host, image_list):
    """Snapshot ``{abspath(image_file): XLABEL data}`` on the GUI thread."""

    annotations = {}
    for image_file in image_list:
        data = dataset_annotation_data(host, image_file)
        if data is None:
            continue
        annotations[osp.abspath(image_file)] = data
    return annotations


def empty_annotation_data(image_file):
    """XLABEL data with no shapes for an image absent from the dataset."""

    width, height = 0, 0
    try:
        from PIL import Image

        with Image.open(image_file) as image:
            width, height = image.size
    except Exception as error:  # noqa: BLE001 - reported as an empty export
        logger.warning(
            "Failed to read the image size of %s: %s", image_file, error
        )
    return {
        "imagePath": osp.basename(image_file),
        "imageWidth": int(width),
        "imageHeight": int(height),
        "shapes": [],
    }


def get_yolo_source_root(filename, last_open_dir):
    source_root = osp.dirname(osp.abspath(filename))
    if not last_open_dir:
        return source_root

    last_open_dir = osp.abspath(last_open_dir)
    try:
        if osp.commonpath((last_open_dir, source_root)) == last_open_dir:
            return last_open_dir
    except ValueError:
        pass
    return source_root


def validate_yolo_export_path(source_root, save_path):
    """Validate a YOLO destination and raise user-facing ValueErrors."""

    try:
        validate_destination_path(source_root, save_path)
    except ValueError as error:
        code = getattr(error, "code", "")
        if code == "empty_destination":
            raise ValueError(
                "Please select an export root directory."
            ) from error
        if code == "destination_is_file":
            raise ValueError(
                "The export root path must be a directory."
            ) from error
        if code == "destination_inside_source":
            raise ValueError(
                "The export root directory cannot be the loaded image "
                "directory or one of its subdirectories."
            ) from error
        if code == "destination_contains_source":
            raise ValueError(
                "The export root directory cannot contain the loaded image "
                "directory."
            ) from error
        raise


def strip_images_prefix(relative_path):
    """Drop a leading ``images`` component from a dataset-relative path."""

    parts = relative_path.replace("/", os.sep).split(os.sep)
    if len(parts) > 1 and parts[0].lower() == "images":
        return osp.join(*parts[1:])
    return relative_path


def get_yolo_export_files(
    image_list, source_root, save_path, split_by_image=None
):
    export_files = []
    label_destinations = {}
    split_layout = split_by_image is not None
    for image_file in image_list:
        try:
            relative_image_path = osp.relpath(image_file, source_root)
        except ValueError:
            relative_image_path = osp.basename(image_file)
        if (
            relative_image_path == osp.pardir
            or relative_image_path.startswith(osp.pardir + osp.sep)
        ):
            relative_image_path = osp.basename(image_file)
        relative_image_path = strip_images_prefix(relative_image_path)
        relative_label_path = (
            osp.splitext(relative_image_path)[0] + ".txt"
        )
        if split_layout:
            split = split_by_image.get(image_file, "none")
            relative_label_path = osp.join(
                "labels", split, relative_label_path
            )
            relative_image_path = osp.join(
                "images", split, relative_image_path
            )
        destination_key = osp.normcase(osp.normpath(relative_label_path))
        if destination_key in label_destinations:
            raise ValueError(
                "Multiple images map to the same YOLO label file "
                f"'{relative_label_path}':\n"
                f"{label_destinations[destination_key]}\n{image_file}"
            )
        label_destinations[destination_key] = image_file
        export_files.append(
            (
                image_file,
                osp.join(save_path, relative_label_path),
                osp.join(save_path, relative_image_path),
            )
        )
    return export_files


def yolo_split_for_image(host, image_file):
    """Return the dataset split for one image from the dataset database."""

    repository = getattr(host, "dataset_repository", None)
    dataset_root = getattr(host, "dataset_root", None)
    if repository is None or not dataset_root:
        return "none"
    try:
        relative = osp.relpath(image_file, dataset_root).replace(os.sep, "/")
        row = repository.find_image(relative)
    except Exception as error:  # noqa: BLE001 - split must not block export
        logger.warning("Failed to read the split of %s: %s", image_file, error)
        return "none"
    if row is None:
        return "none"
    return _normalize_split(row.get("split"))


def write_yolo_data_yaml(save_path, classes):
    """Write the Ultralytics ``data.yaml`` for a split-aware export."""

    if not isinstance(classes, (list, tuple)):
        classes = ()
    names = {
        index: str(name)
        for index, name in enumerate(classes)
    }
    payload = {
        "path": osp.abspath(save_path),
        "train": "images/train",
        "val": "images/val",
        "test": "images/test",
        "nc": len(names),
        "names": names,
    }
    text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
    text += (
        "# none: images/none (unassigned images; not used for training)\n"
    )
    with open(osp.join(save_path, "data.yaml"), "w", encoding="utf-8") as stream:
        stream.write(text)


def tlabel_source(host, image_file):
    """Annotation data of one image plus its tags/extra/attribution."""

    repository = getattr(host, "dataset_repository", None)
    root = getattr(host, "dataset_root", None)
    if repository is None or not root:
        return None
    try:
        relative = osp.relpath(image_file, root).replace(os.sep, "/")
        row = repository.find_image(relative)
    except Exception as error:  # noqa: BLE001 - export must not stop here
        logger.warning(
            "Failed to locate %s in the dataset: %s", image_file, error
        )
        return None
    if row is None:
        logger.warning("Image is not registered in the dataset: %s", image_file)
        return None
    try:
        annotation = repository.load_annotation(int(row["id"]))
    except Exception as error:  # noqa: BLE001 - export must not stop here
        logger.warning(
            "Failed to read the annotation of %s: %s", image_file, error
        )
        return None
    return {
        "shapes": list(annotation.shapes),
        "tags": list(annotation.tags),
        "extra": dict(annotation.extra),
        "editor": annotation.editor or "",
        "modified_at": annotation.modified_at or "",
        "width": int(row.get("width") or 0),
        "height": int(row.get("height") or 0),
    }


def tlabel_image_size(image_file, source):
    width = int(source.get("width") or 0)
    height = int(source.get("height") or 0)
    if width > 0 and height > 0:
        return width, height
    try:
        from PIL import Image

        with Image.open(image_file) as image:
            return image.size
    except Exception:  # noqa: BLE001 - reported as a per-file failure
        return 0, 0


def tlabel_grade_tag_count(tags):
    from anylabeling.services.formats import tlabel as tlabel_format

    prefix = f"{tlabel_format.GRADE_DIMENSION}{tlabel_format.TAG_SEPARATOR}"
    return sum(
        1
        for tag in tags
        if isinstance(tag, str)
        and tag.startswith(prefix)
        and tag[len(prefix):].lstrip("-").isdigit()
    )
