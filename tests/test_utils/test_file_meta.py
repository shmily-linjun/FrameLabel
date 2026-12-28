"""Tests for the per-image metadata value object and split constants.

T29 Batch 3a removed every JSON write path from ``file_meta`` and Batch 3c
removed the legacy image-level ``checked`` field from :class:`FileMeta`.
T29 Batch 4 removed the last read-only transition helper ``read_file_meta()``
together with its import-time sidecar helpers: metadata now comes from the
dataset database only, and this module never opens or parses ``<image>.json``.
Only the shared value object, split constants and the pure
``format_import_time`` display helper remain.
"""

import ast
import dataclasses
import datetime
import pathlib

from anylabeling.views.labeling.utils import file_meta as file_meta_module
from anylabeling.views.labeling.utils.file_meta import (
    SPLIT_KEYS,
    SPLIT_LABELS,
    SPLIT_NONE,
    SPLIT_TRAIN,
    SPLIT_VAL,
    FileMeta,
    format_import_time,
)


def _module_tree():
    source = pathlib.Path(file_meta_module.__file__).read_text(
        encoding="utf-8"
    )
    return ast.parse(source)


def test_split_constants_are_stable():
    assert SPLIT_NONE == "none"
    assert SPLIT_TRAIN == "train"
    assert SPLIT_VAL == "val"
    assert SPLIT_KEYS == ("none", "train", "val", "test")
    for key in SPLIT_KEYS:
        assert set(SPLIT_LABELS[key]) == {"zh", "en"}
        assert SPLIT_LABELS[key]["zh"]
        assert SPLIT_LABELS[key]["en"]
    assert len({labels["zh"] for labels in SPLIT_LABELS.values()}) == 4
    assert len({labels["en"] for labels in SPLIT_LABELS.values()}) == 4


def test_file_meta_has_no_checked_field():
    """T29 Batch 3c removed ``FileMeta.checked`` and its normalizer."""

    names = [field.name for field in dataclasses.fields(FileMeta)]
    assert names == [
        "exists",
        "shape_count",
        "split",
        "import_time",
        "tags",
        "editor",
        # T32 appends the image-level triage state with an ``unlabeled``
        # default; ``checked`` stays absent.
        "state",
    ]
    assert not hasattr(file_meta_module, "_normalize_checked")


def test_format_import_time():
    timestamp = datetime.datetime(2024, 1, 2, 3, 4).timestamp()
    assert format_import_time(timestamp) == "2024-01-02 03:04"
    assert format_import_time(0) == "—"
    assert format_import_time(-1) == "—"
    assert format_import_time(None) == "—"
    assert format_import_time("not-a-number") == "—"


# -- T29 Batch 4: read-only sidecar transition removed --------------------
def test_read_file_meta_and_sidecar_helpers_were_removed():
    """No sidecar metadata reader remains; only pure helpers stay."""

    for name in (
        "read_file_meta",
        "write_split",
        "write_tags",
        "read_split",
        "read_import_time",
        "read_import_times",
        "ensure_import_times",
        "import_time_file_for",
        "IMPORT_TIME_FILENAME",
        "_atomic_write_json",
        "_build_minimal_label_file",
        "_read_import_time_sidecar",
        "_is_valid_split",
        "_normalize_split",
        "_to_path",
        "_default_label_file",
        "_stat_mtime",
        "_load_json",
    ):
        assert not hasattr(file_meta_module, name), name

    tree = _module_tree()
    functions = {
        node.name for node in tree.body if isinstance(node, ast.FunctionDef)
    }
    # T32 adds the pure ``normalize_state`` helper next to the split/time
    # helpers; no sidecar reader or writer returns.
    assert functions == {"format_import_time", "normalize_state"}


def test_module_does_not_read_sidecars():
    """The module imports no JSON/filesystem helper and never calls ``open``."""

    tree = _module_tree()
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported == {"dataclasses", "datetime"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "open", "file_meta must not open sidecars"

    names = {
        node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
    }
    assert "json" not in names
    assert "os" not in names
    assert "read_file_meta" not in names
