"""YOLO dataset layout facts (T13/P1b).

Consumers:

* ``services/training/dataset/readers/yolo.py`` — the training window's
  statistics (``names``, split directories, label file of an image);
* ``services/dataset/yolo_dataset.py`` — importing ``data.yaml`` into a dataset
  database (same facts, plus its own "Pose is rejected" policy);
* ``views/labeling/utils/yolo_import.py`` — the upload path's class source and
  label-directory inference (its precedence rules stay there).

Everything here is Qt-free and translation-free.  Nothing writes to disk.
"""

from __future__ import annotations

import os
from typing import Iterator

from .yaml_io import load_yaml_config

#: Splits the export contract can produce.
SPLITS = ("train", "val", "test", "none")
#: File names accepted as a YOLO dataset description.
YAML_NAMES = ("data.yaml", "data.yml", "dataset.yaml", "dataset.yml")
#: Image suffixes counted as dataset images.
IMAGE_EXTENSIONS = frozenset(
    {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
)
#: Directory names of the export layout.
IMAGE_DIR_NAME = "images"
LABEL_DIR_NAME = "labels"


def names_from_data(data) -> list[str]:
    """Return the ``names`` of a parsed ``data.yaml`` in index order."""

    if not isinstance(data, dict):
        return []
    names = data.get("names")
    if isinstance(names, dict):
        def sort_key(item):
            try:
                return (0, int(item[0]), "")
            except (TypeError, ValueError):
                return (1, 0, str(item[0]))

        return [str(value) for _, value in sorted(names.items(), key=sort_key)]
    if isinstance(names, (list, tuple)):
        return [str(value) for value in names]
    return []


def read_dataset_names(path) -> list[str]:
    """Read ``names`` from a YAML file; ``[]`` when absent or unreadable."""

    return names_from_data(load_yaml_config(str(path)))


def resolve_root(data, yaml_path) -> str:
    """Absolute dataset root: ``path`` if present, else the YAML's directory."""

    yaml_dir = os.path.dirname(os.path.abspath(str(yaml_path)))
    value = data.get("path") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.strip():
        return yaml_dir
    value = os.path.expanduser(os.path.expandvars(value))
    if not os.path.isabs(value):
        value = os.path.join(yaml_dir, value)
    return os.path.normpath(value)


def split_dirs(data, root, flat_images_split=None) -> dict[str, str]:
    """Map split name -> image directory for a parsed ``data.yaml``.

    Explicit ``train``/``val``/``test`` keys win; sub directories of
    ``images/`` are added next.  ``flat_images_split`` (the training window
    uses ``"none"``) also maps the ``images`` directory itself when it holds
    images and no other split claimed that key.
    """

    directories: dict[str, str] = {}
    for split in ("train", "val", "test"):
        value = data.get(split) if isinstance(data, dict) else None
        if not isinstance(value, str) or not value.strip():
            continue
        directory = resolve_dir(root, value)
        if os.path.isdir(directory):
            directories.setdefault(split, directory)
    images_root = os.path.join(root, IMAGE_DIR_NAME)
    if os.path.isdir(images_root):
        try:
            entries = sorted(os.listdir(images_root))
        except OSError:
            entries = []
        for entry in entries:
            directory = os.path.join(images_root, entry)
            if os.path.isdir(directory) and entry not in directories:
                directories[entry] = directory
        if (
            flat_images_split
            and flat_images_split not in directories
            and next(iter_images(images_root), None)
        ):
            directories[flat_images_split] = images_root
    return directories


def resolve_dir(root, value) -> str:
    """Resolve a directory value of ``data.yaml`` against the dataset root."""

    value = os.path.expanduser(os.path.expandvars(str(value)))
    if not os.path.isabs(value):
        value = os.path.join(str(root), value)
    return os.path.normpath(value)


def find_dataset_yaml(path, depth: int = 0) -> str | None:
    """Return the ``data.yaml`` of a file or directory path, if any.

    ``depth=1`` also searches one sub directory level, which is what the
    training window needs for ``<root>/<task>/data.yaml`` exports; the
    database importer keeps ``depth=0`` so its accepted inputs do not change.
    """

    if not path:
        return None
    path = os.path.abspath(str(path))
    if os.path.isfile(path):
        return path
    if not os.path.isdir(path):
        return None
    for name in YAML_NAMES:
        candidate = os.path.join(path, name)
        if os.path.isfile(candidate):
            return candidate
    if depth <= 0:
        return None
    try:
        entries = sorted(os.listdir(path))
    except OSError:
        return None
    for entry in entries:
        sub = os.path.join(path, entry)
        if not os.path.isdir(sub):
            continue
        for name in YAML_NAMES:
            candidate = os.path.join(sub, name)
            if os.path.isfile(candidate):
                return candidate
    return None


def label_path_for(image_path, root=None) -> str:
    """Return the YOLO label path of an image (``images`` -> ``labels``).

    ``root`` selects the dataset-root-relative rule used by the in-place
    dataset importer: a path outside ``images/`` is placed under ``labels/``
    at the same relative position (``train/a.jpg`` -> ``labels/train/a.txt``).
    Without ``root`` the historical path-based rule is kept: an ``images``
    directory component maps to ``labels`` and any other image keeps its
    sidecar path.  Both rules live here so the importer and the training
    reader agree on the layout; the difference for non-``images`` layouts is
    recorded as a decision point in the task report.
    """

    normalized = os.path.normpath(str(image_path))
    if root is not None:
        root_path = os.path.abspath(str(root))
        image_abs = os.path.abspath(normalized)
        try:
            relative = os.path.relpath(image_abs, root_path)
        except ValueError:
            relative = ""
        if relative and relative != os.pardir and not relative.startswith(
            os.pardir + os.sep
        ):
            parts = relative.split(os.sep)
            if parts and parts[0] == IMAGE_DIR_NAME:
                parts[0] = LABEL_DIR_NAME
            else:
                parts = [LABEL_DIR_NAME, *parts]
            stem, _ = os.path.splitext(parts[-1])
            return os.path.join(root_path, *parts[:-1], stem + ".txt")
    marker = f"{os.sep}images{os.sep}"
    if marker in normalized:
        head, _, tail = normalized.rpartition(marker)
        stem, _ = os.path.splitext(tail)
        return f"{head}{os.sep}labels{os.sep}{stem}.txt"
    parent = os.path.dirname(normalized)
    stem, _ = os.path.splitext(os.path.basename(normalized))
    if os.path.basename(parent).lower() == IMAGE_DIR_NAME:
        return os.path.join(
            os.path.dirname(parent), LABEL_DIR_NAME, stem + ".txt"
        )
    return os.path.join(parent, stem + ".txt")


def iter_images(directory) -> Iterator[str]:
    """Yield the image files of ``directory`` (non recursive, unsorted)."""

    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                except OSError:
                    continue
                if os.path.splitext(entry.name)[1].lower() in IMAGE_EXTENSIONS:
                    yield entry.path
    except OSError:
        return
