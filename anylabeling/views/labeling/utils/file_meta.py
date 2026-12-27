"""Read-only per-image metadata helpers for legacy annotation JSON files.

The dataset database is the only internal annotation store (T29).  Batch 3a
removed every JSON write path from this module: ``split``/``tags`` are no
longer written to ``<image>.json`` sidecars and the
``.xanylabeling_import_time.json`` sidecar is gone.

``read_file_meta()`` is kept as a **read-only transition** for
:mod:`anylabeling.views.labeling.utils.batch`, which still inspects legacy
sidecars until T29 Batch 3b migrates it.  File-list, tag, search and
statistics code must read metadata from ``DatasetRepository`` instead.  This
module never writes to disk.
"""

import dataclasses
import datetime
import json
import os
import os.path as osp
from typing import Union

from .image_tags import normalize_image_tags

SPLIT_NONE = "none"
SPLIT_TRAIN = "train"
SPLIT_VAL = "val"
SPLIT_TEST = "test"

SPLIT_KEYS = (SPLIT_NONE, SPLIT_TRAIN, SPLIT_VAL, SPLIT_TEST)

SPLIT_LABELS = {
    SPLIT_NONE: {"zh": "未划分", "en": "None"},
    SPLIT_TRAIN: {"zh": "训练", "en": "Train"},
    SPLIT_VAL: {"zh": "验证", "en": "Val"},
    SPLIT_TEST: {"zh": "测试", "en": "Test"},
}

_EMPTY_TIME_LABEL = "—"
_TIME_FORMAT = "%Y-%m-%d %H:%M"


@dataclasses.dataclass
class FileMeta:
    """Metadata shown for one image in the file list."""

    exists: bool
    checked: Union[bool, str]
    shape_count: int
    split: str
    import_time: float
    tags: tuple = ()
    editor: str = ""


def read_file_meta(image_path, label_file=None):
    """Collect :class:`FileMeta` from a legacy annotation JSON file.

    Read-only transition helper: only ``utils/batch.py`` still calls it until
    T29 Batch 3b.  ``label_file`` defaults to the sidecar JSON path derived
    from the image path.  A missing, unreadable or malformed annotation file
    is not an error: ``exists`` is ``False`` and all other fields keep their
    empty defaults.  ``import_time`` is the image ``mtime``; the database's
    ``imported_at`` is authoritative in DB mode.
    """
    import_time = _stat_mtime(image_path)
    if label_file is None:
        label_file = _default_label_file(image_path)
    path = _to_path(label_file)
    if not path:
        return FileMeta(False, False, 0, SPLIT_NONE, import_time)

    data = _load_json(path)
    if not isinstance(data, dict):
        return FileMeta(False, False, 0, SPLIT_NONE, import_time)

    shapes = data.get("shapes") or []
    try:
        shape_count = len(shapes)
    except TypeError:
        shape_count = 0
    checked = _normalize_checked(data.get("checked", False))
    split = _normalize_split(data.get("split", SPLIT_NONE))
    tags = tuple(normalize_image_tags(data.get("tags")))
    editor = data.get("author") or data.get("editor") or ""
    return FileMeta(
        True, checked, shape_count, split, import_time, tags, str(editor)
    )


def format_import_time(ts):
    """Render an ``mtime`` timestamp for display, or ``"—"`` if unusable."""
    try:
        value = float(ts)
    except (TypeError, ValueError):
        return _EMPTY_TIME_LABEL
    if value <= 0:
        return _EMPTY_TIME_LABEL
    try:
        return datetime.datetime.fromtimestamp(value).strftime(_TIME_FORMAT)
    except (OSError, OverflowError, ValueError):
        return _EMPTY_TIME_LABEL


# -- helpers ------------------------------------------------------------
def _is_valid_split(split):
    return isinstance(split, str) and split in SPLIT_KEYS


def _normalize_split(value):
    return value if _is_valid_split(value) else SPLIT_NONE


def _normalize_checked(value):
    if value == "failed":
        return "failed"
    return value is True


def _to_path(value):
    if value is None:
        return ""
    try:
        path = os.fspath(value)
    except TypeError:
        path = value
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    if not isinstance(path, str):
        path = str(path)
    return path


def _default_label_file(image_path):
    path = _to_path(image_path)
    if not path:
        return ""
    if path.lower().endswith(".json"):
        return path
    return osp.splitext(path)[0] + ".json"


def _stat_mtime(image_path):
    path = _to_path(image_path)
    if not path:
        return 0.0
    try:
        return float(os.stat(path).st_mtime)
    except (OSError, ValueError):
        return 0.0


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError, TypeError):
        return None
    return data
