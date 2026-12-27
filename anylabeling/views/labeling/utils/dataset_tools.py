"""Shared dataset-database helpers for the core Tools dialogs (T29 Batch 3c).

``OverviewDialog``, ``ShapeConverterDialog``, ``ShapeModifyDialog`` and
``GroupIDModifyDialog`` used to read and rewrite ``<image>.json`` sidecars.
The dataset database is the only annotation store now, so these helpers
resolve the current file list against ``DatasetRepository.image_summaries()``
and return ``(image_path, row)`` pairs in the list's display order.  The
dialogs then load and save annotations through the repository and never touch
legacy sidecars.
"""

from __future__ import annotations

import os.path as osp
from pathlib import Path

from anylabeling.views.labeling.logger import logger


def dataset_root(host) -> str:
    """Return the open dataset root as a string, or ``""``."""

    root = getattr(host, "dataset_root", None)
    return str(root) if root else ""


def dataset_repository(host):
    """Return the host's open ``DatasetRepository``, or ``None``."""

    return getattr(host, "dataset_repository", None)


def _path_key(path) -> str:
    """Comparable absolute path key (case-insensitive on Windows)."""

    try:
        return osp.normcase(osp.abspath(str(path)))
    except (OSError, TypeError, ValueError):
        return str(path)


def listed_image_paths(host) -> list[str]:
    """Return image paths in the current file list's display order."""

    files = getattr(host, "files", None)
    table = getattr(files, "table", None) if files is not None else None
    if (
        files is not None
        and table is not None
        and hasattr(files, "path_at")
    ):
        try:
            row_count = int(table.rowCount())
        except Exception:  # noqa: BLE001 - fall through to the widget scan
            row_count = 0
        paths = []
        for row in range(row_count):
            try:
                path = files.path_at(row)
            except Exception:  # noqa: BLE001 - keep the dialog usable
                path = ""
            if isinstance(path, str) and path:
                paths.append(path)
        if paths:
            return paths

    widget = getattr(host, "file_list_widget", None)
    if widget is None:
        return []
    try:
        row_count = (
            widget.count() if hasattr(widget, "count") else widget.rowCount()
        )
    except Exception:  # noqa: BLE001 - keep the dialog usable
        return []
    paths = []
    for row in range(int(row_count)):
        try:
            item = widget.item(row)
            text = item.text() if item is not None else ""
        except Exception:  # noqa: BLE001 - keep the dialog usable
            text = ""
        if text:
            paths.append(str(text))
    return paths


def dataset_image_entries(
    host, *, repository=None, use_file_list: bool = True
) -> list[tuple[str, dict]]:
    """Return ``[(image_path, image_row)]`` for active dataset images.

    ``use_file_list=True`` follows the file list's display order (and search
    filter), matching dialogs that used to walk the file list.  With
    ``use_file_list=False`` every active dataset image is returned in
    repository order, matching the legacy "all ``<image>.json`` files"
    directory scan of the shape converter.  When the file list is empty or
    unavailable the repository order is used as a fallback.
    """

    if repository is None:
        repository = getattr(host, "dataset_repository", None)
    if repository is None:
        return []
    try:
        summaries = list(repository.image_summaries())
    except Exception as exc:  # noqa: BLE001 - dialogs show an empty state
        logger.error(f"Could not read the dataset image list: {exc}")
        return []
    root = dataset_root(host)
    if not root:
        return [
            (str(row.get("rel_path") or ""), row) for row in summaries
        ]
    root_path = Path(root)
    ordered_entries = []
    entries_by_key = {}
    for row in summaries:
        image_path = root_path / str(row.get("rel_path") or "")
        entry = (str(image_path), row)
        ordered_entries.append(entry)
        entries_by_key[_path_key(image_path)] = entry
    if not use_file_list:
        return ordered_entries
    entries = []
    seen = set()
    for image_path in listed_image_paths(host):
        key = _path_key(image_path)
        entry = entries_by_key.get(key)
        if entry is None or key in seen:
            continue
        seen.add(key)
        entries.append(entry)
    if entries:
        return entries
    return ordered_entries


def image_path_for_row(host, row) -> str:
    """Return the absolute image path for a dataset image row."""

    root = dataset_root(host)
    rel_path = str(row.get("rel_path") or "")
    if not root:
        return rel_path
    return str(Path(root) / rel_path)


def apply_row_shape_count(host, image_path, shape_count) -> None:
    """Refresh the file table's object counter after a database rewrite."""

    files = getattr(host, "files", None)
    if files is None:
        return
    try:
        row = files.row_of(image_path)
        if row is None:
            mapping = getattr(files, "fn_to_index", None) or {}
            key = _path_key(image_path)
            for candidate, index in mapping.items():
                if _path_key(candidate) == key:
                    row = index
                    break
        if row is not None:
            files.apply_row_state(row, int(shape_count))
    except Exception as exc:  # noqa: BLE001 - presentation-only refresh
        logger.error(f"Could not refresh the file row for {image_path}: {exc}")
