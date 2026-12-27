"""Tests for the read-only file metadata helpers.

T29 Batch 3a removed every JSON write path from ``file_meta``:
``write_split``, ``write_tags``, ``read_split`` and the import-time sidecar
helpers are gone, and the module never writes to disk.  ``read_file_meta`` is
kept as a read-only transition helper, so the remaining tests only assert
reading legacy sidecars (and malformed input tolerance); nothing here expects
a sidecar to be created or modified.

T29 Batch 3c removed the legacy image-level ``checked`` field from
``FileMeta``: a ``checked`` value in an old sidecar is ignored.
"""

import dataclasses
import datetime
import json
import os
import pathlib
import shutil
import uuid

import pytest
from PIL import Image

from anylabeling.views.labeling.utils import file_meta as file_meta_module
from anylabeling.views.labeling.utils.file_meta import (
    SPLIT_KEYS,
    SPLIT_LABELS,
    SPLIT_NONE,
    SPLIT_TRAIN,
    SPLIT_VAL,
    FileMeta,
    format_import_time,
    read_file_meta,
)

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_TEMPORARY_ROOT = _REPO_ROOT / "temporary" / "pytest-utils"


@pytest.fixture()
def work_dir():
    # The pytest ``tmp_path`` fixture creates directories with mode 0o700,
    # which the Windows sandbox used for this repository cannot access; keep
    # all temporary files under the repository's own ``temporary`` folder
    # instead.
    directory = _TEMPORARY_ROOT / uuid.uuid4().hex
    directory.mkdir(parents=True)
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)
        try:
            _TEMPORARY_ROOT.rmdir()
        except OSError:
            pass


def _make_image(directory, name="image.png", size=(30, 20)):
    path = directory / name
    Image.new("RGB", size, "red").save(path)
    return str(path)


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)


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


def test_read_file_meta_missing_label_file(work_dir):
    image_path = _make_image(work_dir)

    meta = read_file_meta(image_path)

    assert isinstance(meta, FileMeta)
    assert meta.exists is False
    assert meta.shape_count == 0
    assert meta.split == SPLIT_NONE
    assert meta.import_time == pytest.approx(os.stat(image_path).st_mtime)
    assert meta.import_time > 0


def test_read_file_meta_derives_default_label_file(work_dir):
    image_path = _make_image(work_dir)
    _write_json(
        work_dir / "image.json",
        {"shapes": [{"label": "a"}], "checked": True, "split": SPLIT_TRAIN},
    )

    meta = read_file_meta(image_path)

    assert meta.exists is True
    assert meta.shape_count == 1
    assert meta.split == SPLIT_TRAIN


def test_read_file_meta_reads_all_fields(work_dir):
    image_path = _make_image(work_dir)
    label_path = work_dir / "image.json"
    _write_json(
        label_path,
        {
            "version": "4.3.2",
            "flags": {},
            "checked": "failed",
            "shapes": [{"label": "a"}, {"label": "b"}],
            "imagePath": "image.png",
            "imageData": None,
            "imageHeight": 20,
            "imageWidth": 30,
            "split": SPLIT_VAL,
        },
    )

    meta = read_file_meta(image_path, str(label_path))

    assert meta.exists is True
    assert meta.shape_count == 2
    assert meta.split == SPLIT_VAL
    assert meta.import_time == pytest.approx(os.stat(image_path).st_mtime)


def test_read_file_meta_ignores_legacy_checked(work_dir):
    """Old ``checked`` values are not surfaced by the read-only helper."""

    image_path = _make_image(work_dir)
    label_path = work_dir / "image.json"
    for checked in (True, False, "failed"):
        _write_json(
            label_path,
            {"shapes": [], "checked": checked, "split": SPLIT_TRAIN},
        )
        meta = read_file_meta(image_path, str(label_path))
        assert not hasattr(meta, "checked")
        assert meta.exists is True
        assert meta.shape_count == 0
        assert meta.split == SPLIT_TRAIN

    _write_json(label_path, {"shapes": []})
    meta = read_file_meta(image_path, str(label_path))
    assert not hasattr(meta, "checked")
    assert meta.split == SPLIT_NONE

    _write_json(label_path, {"shapes": None, "checked": False})
    meta = read_file_meta(image_path, str(label_path))
    assert not hasattr(meta, "checked")
    assert meta.shape_count == 0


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
    ]
    assert not hasattr(file_meta_module, "_normalize_checked")


def test_read_file_meta_tolerates_invalid_json(work_dir):
    image_path = _make_image(work_dir)
    label_path = work_dir / "image.json"
    label_path.write_text("{not valid json", encoding="utf-8")

    meta = read_file_meta(image_path, str(label_path))

    assert meta.exists is False
    assert meta.shape_count == 0
    assert meta.split == SPLIT_NONE


def test_read_file_meta_tolerates_non_dict_json(work_dir):
    image_path = _make_image(work_dir)
    label_path = work_dir / "image.json"
    label_path.write_text("[1, 2, 3]", encoding="utf-8")

    meta = read_file_meta(image_path, str(label_path))

    assert meta.exists is False
    assert meta.shape_count == 0
    assert meta.split == SPLIT_NONE


def test_read_file_meta_unknown_split_falls_back_to_none(work_dir):
    image_path = _make_image(work_dir)
    label_path = work_dir / "image.json"
    _write_json(label_path, {"shapes": [], "split": "validation"})

    assert read_file_meta(image_path, str(label_path)).split == SPLIT_NONE


def test_read_file_meta_missing_image_has_zero_import_time(work_dir):
    meta = read_file_meta(str(work_dir / "missing.png"))
    assert meta.import_time == 0.0


def test_format_import_time():
    timestamp = datetime.datetime(2024, 1, 2, 3, 4).timestamp()
    assert format_import_time(timestamp) == "2024-01-02 03:04"
    assert format_import_time(0) == "—"
    assert format_import_time(-1) == "—"
    assert format_import_time(None) == "—"
    assert format_import_time("not-a-number") == "—"


# -- T29 Batch 3a: read-only transition ----------------------------------
def test_read_file_meta_never_creates_or_rewrites_sidecars(work_dir):
    """Reading metadata must not touch the image, sidecar or directory."""
    image_path = _make_image(work_dir)
    label_path = work_dir / "image.json"
    original = {"shapes": [{"label": "a"}], "split": SPLIT_TRAIN}
    _write_json(label_path, original)
    label_before = label_path.read_bytes()
    image_before = pathlib.Path(image_path).read_bytes()

    meta = read_file_meta(image_path, str(label_path))

    assert meta.split == SPLIT_TRAIN
    assert meta.exists is True
    assert label_path.read_bytes() == label_before
    assert pathlib.Path(image_path).read_bytes() == image_before
    assert sorted(os.listdir(work_dir)) == ["image.json", "image.png"]

    # An image without an annotation must stay without one: no minimal label
    # file is created (the old ``write_split`` behaviour was removed).
    other_image = _make_image(work_dir, name="other.png")
    other_meta = read_file_meta(other_image)
    assert other_meta.exists is False
    assert other_meta.split == SPLIT_NONE
    assert not (work_dir / "other.json").exists()
    assert sorted(os.listdir(work_dir)) == [
        "image.json",
        "image.png",
        "other.png",
    ]


def test_write_and_import_time_helpers_were_removed():
    """T29 Batch 3a deleted every write/import-time helper from the module."""
    for name in (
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
    ):
        assert not hasattr(file_meta_module, name), name

    source = pathlib.Path(file_meta_module.__file__).read_text(
        encoding="utf-8"
    )
    for token in (
        "_atomic_write_json",
        "os.replace",
        "tempfile",
        "mkstemp",
        "fdopen",
        "write_split",
        "write_tags",
    ):
        assert token not in source, token
