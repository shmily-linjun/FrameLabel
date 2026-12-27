"""Per-image metadata types and split display constants.

The dataset database is the only internal annotation store (T29), so every
caller reads metadata from ``DatasetRepository``.  This module keeps the
:class:`FileMeta` value object and the shared ``SPLIT_*`` constants plus the
pure :func:`format_import_time` display helper used by the file table.

It never reads or writes ``<image>.json`` sidecars.  The former read-only
transition helper ``read_file_meta()`` and its import-time sidecar helpers
were removed in T29 Batch 4; file-list, tag, search and statistics code must
not reintroduce a JSON fallback here.  T29 Batch 3c removed the legacy
image-level ``checked`` metadata as well.
"""

import dataclasses
import datetime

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
    shape_count: int
    split: str
    import_time: float
    tags: tuple = ()
    editor: str = ""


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
