"""Qt-free export destination rules (naming, path safety, directory state).

The export dialogs are only shells: they collect a parent directory and a
dataset name and display the resulting path.  Everything that decides whether
that path is valid lives here, so every export format (YOLO/VOC/COCO/DOTA/MOT)
shares one implementation and can be tested without Qt.
"""

from __future__ import annotations

import os
import os.path as osp
import re
from datetime import datetime

#: Prefix of the default dataset name (``dataset_YYYYMMDD``).
DEFAULT_NAME_PREFIX = "dataset"

#: Maximum length of one Windows path component we are willing to create.
MAX_NAME_LENGTH = 100

_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}

#: Machine-readable reasons; the Qt dialog translates them.
EMPTY_PARENT = "empty_parent"
PARENT_NOT_DIRECTORY = "parent_not_directory"
EMPTY_NAME = "empty_name"
INVALID_NAME = "invalid_name"
NAME_TRAILING_DOT_OR_SPACE = "name_trailing_dot_or_space"
NAME_RESERVED = "name_reserved"
NAME_TOO_LONG = "name_too_long"
EMPTY_DESTINATION = "empty_destination"
DESTINATION_IS_FILE = "destination_is_file"
DESTINATION_IS_DIRECTORY = "destination_is_directory"
DESTINATION_INSIDE_SOURCE = "destination_inside_source"
DESTINATION_CONTAINS_SOURCE = "destination_contains_source"


class DestinationError(ValueError):
    """A destination the user must correct before exporting."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def default_dataset_name(now: datetime | None = None) -> str:
    """Return ``dataset_YYYYMMDD`` for today (or ``now`` in tests)."""

    moment = now or datetime.now()
    return f"{DEFAULT_NAME_PREFIX}_{moment:%Y%m%d}"


def normalize_dataset_name(name: str) -> str:
    return str(name or "").strip()


def validate_parent(parent: str) -> str:
    """Validate the parent directory field; return its absolute form."""

    value = str(parent or "").strip()
    if not value:
        raise DestinationError(EMPTY_PARENT)
    value = osp.abspath(osp.expanduser(value))
    if osp.exists(value) and not osp.isdir(value):
        raise DestinationError(PARENT_NOT_DIRECTORY)
    return value


def validate_dataset_name(name: str) -> str:
    """Validate one directory component and return its normalized form."""

    value = normalize_dataset_name(name)
    if not value:
        raise DestinationError(EMPTY_NAME)
    if value in (".", "..") or _INVALID_NAME_CHARS.search(value):
        raise DestinationError(INVALID_NAME)
    # Windows silently drops a trailing dot; reject it instead of creating a
    # directory whose real name differs from what the preview showed.
    if value.endswith(".") or value.endswith(" "):
        raise DestinationError(NAME_TRAILING_DOT_OR_SPACE)
    if value.split(".", 1)[0].strip().upper() in _RESERVED_NAMES:
        raise DestinationError(NAME_RESERVED)
    if len(value) > MAX_NAME_LENGTH:
        raise DestinationError(NAME_TOO_LONG)
    return value


def destination_path(parent: str, name: str) -> str:
    """Absolute final directory for a validated parent/name pair."""

    return osp.abspath(
        osp.join(validate_parent(parent), validate_dataset_name(name))
    )


def validate_file_name(name: str) -> str:
    """Validate one file name (same Windows safety rules as folders)."""

    return validate_dataset_name(name)


def file_destination_path(parent: str, name: str) -> str:
    """Absolute final **file** path for a validated parent/file-name pair."""

    return osp.abspath(
        osp.join(validate_parent(parent), validate_file_name(name))
    )


def validate_destination_path(source_root: str, path: str) -> str:
    """Validate an already resolved destination against the loaded folder.

    The destination may be a sibling of the loaded image directory, but it may
    neither live inside it nor contain it: exporting into the source would mix
    generated files with the dataset, and exporting above it would let a merge
    overwrite user files.
    """

    value = str(path or "").strip()
    if not value:
        raise DestinationError(EMPTY_DESTINATION)
    value = osp.abspath(osp.expanduser(value))
    if osp.exists(value) and not osp.isdir(value):
        raise DestinationError(DESTINATION_IS_FILE)
    if not source_root:
        return value
    source = osp.realpath(source_root)
    target = osp.realpath(value)
    try:
        common = osp.commonpath((source, target))
    except ValueError:
        return value
    if common == source:
        raise DestinationError(DESTINATION_INSIDE_SOURCE)
    if common == target:
        raise DestinationError(DESTINATION_CONTAINS_SOURCE)
    return value


def validate_file_destination_path(source_root: str, path: str) -> str:
    """Validate a single-file export destination (VLM-R1 OVD JSONL).

    A file destination may replace an existing file (the dialog asks first),
    but it may not point at an existing folder, nor live inside the loaded
    image directory.
    """

    value = str(path or "").strip()
    if not value:
        raise DestinationError(EMPTY_DESTINATION)
    value = osp.abspath(osp.expanduser(value))
    if osp.isdir(value):
        raise DestinationError(DESTINATION_IS_DIRECTORY)
    if not source_root:
        return value
    source = osp.realpath(source_root)
    target = osp.realpath(value)
    try:
        common = osp.commonpath((source, target))
    except ValueError:
        return value
    if common == source:
        raise DestinationError(DESTINATION_INSIDE_SOURCE)
    return value


def directory_state(path: str) -> str:
    """Return ``missing``, ``empty``, ``non_empty`` or ``file``."""

    if not osp.exists(path):
        return "missing"
    if not osp.isdir(path):
        return "file"
    try:
        with os.scandir(path) as entries:
            return "non_empty" if any(True for _ in entries) else "empty"
    except OSError:
        # Unreadable directories must not be treated as empty: merging into
        # them could silently fail halfway through.
        return "non_empty"


def file_state(path: str) -> str:
    """Return ``missing``, ``file`` or ``directory`` for a file destination."""

    if not osp.exists(path):
        return "missing"
    return "directory" if osp.isdir(path) else "file"


def prepare_destination(path: str) -> None:
    """Create the destination directory (and parents) if needed."""

    os.makedirs(path, exist_ok=True)


def prepare_file_destination(path: str) -> None:
    """Prepare a single-file destination.

    Only the parent folder is created and an existing **directory** is
    rejected.  An existing file is intentionally left untouched here: after
    the dialog's overwrite confirmation the format writer replaces it with
    its normal truncating write.  This keeps the old file intact if the
    converter fails to initialise and means export code never deletes a
    directory (fork.88/fork.132).
    """

    value = osp.abspath(osp.expanduser(str(path)))
    parent = osp.dirname(value)
    if parent:
        os.makedirs(parent, exist_ok=True)
    if osp.isdir(value):
        raise DestinationError(DESTINATION_IS_DIRECTORY)
