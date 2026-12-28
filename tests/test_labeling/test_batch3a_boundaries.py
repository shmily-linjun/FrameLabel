"""T29 Batch 3a data-layer boundaries (fork.117).

The dataset database is the only annotation store: file metadata, split,
tags, search, statistics, category rewrites and YOLO uploads must not read or
write ``<image>.json`` sidecars.  T10 extended the upload boundary to the
non-YOLO formats: COCO (and the other formats) store their objects in the
database and never read or rewrite a sidecar.  These tests pin the
cross-module boundaries with real temporary databases and legacy sidecars on
disk; UI-level coverage (controller rows, ``_tag_library_source``, the
label-manager panel migrations) lives in ``test_file_table.py`` /
``test_label_manager.py``.
"""

import hashlib
import importlib.util
import json
import os
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtWidgets

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.right_sidebar import RightSidebarTabs
from anylabeling.views.labeling.utils import upload as upload_module
from anylabeling.views.labeling.utils.batch_tags import apply_image_tags
from anylabeling.views.labeling.utils.file_search import (
    matches_label_attribute,
    matches_query_label_data,
    parse_search_pattern,
    parse_search_query,
)
from anylabeling.views.labeling.widgets.label_manager import LabelManagerPanel
from anylabeling.views.labeling.widgets.statistics_table import StatisticsTable

AUTHOR = "alice"
STAMP = "2026-11-23T10:00:00+08:00"


@pytest.fixture()
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
    app.processEvents()


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _shape(label, shape_id):
    return {
        "label": label,
        "score": None,
        "points": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def _write_image(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not-a-real-image")
    return path


def _make_repository(root, name="boundary"):
    database = DatasetDatabase.create(root / "xanylabeling.db", name=name)
    return database, DatasetRepository(database)


# -- tag library ----------------------------------------------------------
def test_tag_library_module_removed_and_vocabulary_is_database_backed(
    tmp_path,
):
    """``TagCatalog`` is gone; the tag vocabulary comes from ``tag_counts()``."""
    assert (
        importlib.util.find_spec(
            "anylabeling.views.labeling.utils.tag_library"
        )
        is None
    )

    root = tmp_path
    image = _write_image(root / "a.png")
    # A legacy sidecar carrying tags must not be read by the DB vocabulary.
    sidecar = image.with_suffix(".json")
    sidecar.write_text(
        json.dumps({"shapes": [], "tags": ["from-sidecar"]}),
        encoding="utf-8",
    )
    sidecar_before = _sha256(sidecar)

    database, repository = _make_repository(root, name="tags")
    try:
        image_id = repository.add_image("a.png")
        repository.save_annotation(
            image_id, ImageAnnotation(tags=["defect", "blur"])
        )
        assert repository.tag_counts() == [
            {"tag": "blur", "image_count": 1},
            {"tag": "defect", "image_count": 1},
        ]
    finally:
        database.close()

    assert _sha256(sidecar) == sidecar_before


# -- search ---------------------------------------------------------------
def test_search_never_reads_or_rewrites_sidecars(tmp_path):
    root = tmp_path
    image = _write_image(root / "images" / "a.jpg")
    sidecar = image.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "split": "train",
                "tags": ["defect"],
                "author": "张三",
                "shapes": [{"label": "person"}],
            }
        ),
        encoding="utf-8",
    )
    before = _sha256(sidecar)
    image_path = str(image)

    payload = {
        "split": "train",
        "tags": ["defect"],
        "author": "张三",
        "shapes": [{"label": "person"}],
    }
    train_query = parse_search_query("split::train")
    label_query = parse_search_query("label::person")
    shape_query = parse_search_query("shape::0")
    tag_query = parse_search_query("tags::defect")
    pattern = parse_search_pattern("split::train")

    # Any attempt to open a file (e.g. the sidecar) fails the test.
    with mock.patch(
        "builtins.open", side_effect=AssertionError("search opened a file")
    ) as opened:
        # Without an in-memory payload the image counts as "no annotation".
        assert train_query.matches(image_path) is False
        assert train_query.matches(image_path, None) is False
        assert matches_query_label_data(train_query, image_path, None) is False
        assert shape_query.matches(image_path, None) is True
        assert label_query.matches(image_path, None) is False
        assert tag_query.matches(image_path, None) is False
        assert (
            matches_label_attribute(image_path, None, pattern) is False
        )

        # The DB payload makes the same queries match.
        assert train_query.matches(image_path, payload) is True
        assert label_query.matches(image_path, payload) is True
        assert tag_query.matches(image_path, payload) is True
        assert matches_query_label_data(train_query, image_path, payload)
        assert matches_label_attribute(image_path, payload, pattern) is True
    opened.assert_not_called()
    assert _sha256(sidecar) == before


# -- statistics -----------------------------------------------------------
def test_statistics_without_database_is_empty_and_ignores_sidecars(
    tmp_path, qt_app
):
    root = tmp_path
    image = _write_image(root / "images" / "a.jpg")
    labels = root / "labels"
    labels.mkdir()
    sidecars = {
        labels / "a.json": {"split": "train", "shapes": [{"label": "person"}]},
        image.with_suffix(".json"): {
            "split": "val",
            "shapes": [{"label": "adjacent"}],
        },
    }
    for path, payload in sidecars.items():
        path.write_text(json.dumps(payload), encoding="utf-8")
    before = {path: _sha256(path) for path in sidecars}

    table = StatisticsTable()
    try:
        host = SimpleNamespace(
            statistics_table=table,
            dataset_repository=None,
            dataset_root=None,
            image_list=[str(image)],
            output_dir=str(labels),
        )
        panel = RightSidebarTabs(host)
        with mock.patch(
            "builtins.open",
            side_effect=AssertionError("statistics opened a file"),
        ) as opened:
            panel._refresh_statistics()
        opened.assert_not_called()

        assert table.rowCount() == 2
        stats = table.statistics
        assert stats.classes == ()
        assert stats.class_totals == {}
        assert stats.total == 0
        assert stats.entry_count == 0
        assert stats.is_empty is True
    finally:
        table.close()
        table.deleteLater()
        qt_app.processEvents()

    for path, digest in before.items():
        assert _sha256(path) == digest


def test_statistics_rows_come_from_database_not_sidecars(tmp_path, qt_app):
    root = tmp_path
    image = _write_image(root / "images" / "a.jpg")
    sidecar = image.with_suffix(".json")
    # A deliberately different legacy sidecar: the table must show the DB row.
    sidecar.write_text(
        json.dumps({"split": "test", "shapes": [{"label": "sidecar-class"}]}),
        encoding="utf-8",
    )
    sidecar_before = _sha256(sidecar)

    database, repository = _make_repository(root, name="statistics")
    try:
        image_id = repository.add_image("images/a.jpg", split="train")
        repository.save_annotation(
            image_id,
            ImageAnnotation(shapes=[_shape("person", "s1")]),
        )

        table = StatisticsTable()
        try:
            host = SimpleNamespace(
                statistics_table=table,
                dataset_repository=repository,
                dataset_root=str(root),
                image_list=[str(image)],
                output_dir=str(root / "labels"),
            )
            panel = RightSidebarTabs(host)
            with mock.patch(
                "builtins.open",
                side_effect=AssertionError("statistics opened a file"),
            ) as opened:
                panel._refresh_statistics()
            opened.assert_not_called()

            stats = table.statistics
            assert stats.classes == ("person",)
            assert stats.count_for("person", "train") == 1
            assert stats.split_totals["train"] == 1
            assert stats.total == 1
            assert stats.entry_count == 1
            assert table.item(0, 0).text() == "person"
            assert table.item(0, 1).text() == "1"
            assert table.item(1, 0).text() == "(No objects)"
        finally:
            table.close()
            table.deleteLater()
            qt_app.processEvents()
    finally:
        database.close()

    assert _sha256(sidecar) == sidecar_before


# -- batch tags -----------------------------------------------------------
def test_batch_tags_write_database_only_and_leave_legacy_sidecar(tmp_path):
    root = tmp_path
    image = _write_image(root / "a.png")
    sidecar = image.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "split": "train",
                "shapes": [{"label": "car"}],
                "tags": ["old"],
            }
        ),
        encoding="utf-8",
    )
    sidecar_before = _sha256(sidecar)

    database, repository = _make_repository(root, name="batch-tags")
    try:
        image_id = repository.add_image("a.png")
        repository.save_annotation(
            image_id,
            ImageAnnotation(shapes=[_shape("car", "s1")], tags=["old"]),
        )

        result = apply_image_tags(
            [str(image)],
            ["new"],
            repository=repository,
            dataset_root=str(root),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == [str(image)]
        assert result.failed == []
        annotation = repository.load_annotation(image_id)
        assert annotation.tags == ["old", "new"]
        assert [shape["label"] for shape in annotation.shapes] == ["car"]
        row = database.query_one(
            "SELECT editor, modified_at FROM image_file WHERE id = ?",
            (image_id,),
        )
        assert row["editor"] == AUTHOR
        assert row["modified_at"] == STAMP
    finally:
        database.close()

    # The legacy sidecar is untouched and no new JSON file was created.
    assert _sha256(sidecar) == sidecar_before
    assert sorted(root.rglob("*.json")) == [sidecar]


# -- category rename / delete --------------------------------------------
def test_category_rename_and_delete_rewrite_database_and_keep_source_json_hash(
    tmp_path,
):
    """DB-only category rewrites leave the source ``<image>.json`` untouched."""
    root = tmp_path
    sources = {
        "a.png": ["cat", "dog"],
        "b.png": ["cat"],
    }
    image_paths = []
    sidecars = {}
    for name, labels in sources.items():
        image = _write_image(root / name)
        image_paths.append(str(image))
        sidecar = image.with_suffix(".json")
        sidecar.write_text(
            json.dumps(
                {
                    "shapes": [
                        {"label": label, "points": [[0, 0]]}
                        for label in labels
                    ]
                }
            ),
            encoding="utf-8",
        )
        sidecars[sidecar] = _sha256(sidecar)
    before = dict(sidecars)

    database, repository = _make_repository(root, name="label-manager")
    try:
        image_ids = []
        for index, (name, labels) in enumerate(sources.items()):
            image_id = repository.add_image(name)
            repository.save_annotation(
                image_id,
                ImageAnnotation(
                    shapes=[
                        _shape(label, f"{index}-{position}")
                        for position, label in enumerate(labels)
                    ]
                ),
            )
            image_ids.append(image_id)

        panel = LabelManagerPanel.__new__(LabelManagerPanel)
        panel.host = SimpleNamespace(
            dataset_repository=repository,
            dataset_root=str(root),
        )

        # Rename cat -> feline and delete dog in a single DB-only rewrite.
        assert panel._rewrite_files(
            image_paths, {"cat": "feline"}, {"dog"}
        ) is True

        labels_by_image = [
            [
                shape["label"]
                for shape in repository.load_annotation(image_id).shapes
            ]
            for image_id in image_ids
        ]
        assert labels_by_image == [["feline"], ["feline"]]
        category_names = [row["name"] for row in repository.category_counts()]
        assert category_names == ["feline"]

        # Source JSON sidecars are never rewritten by the DB path.
        for sidecar, digest in before.items():
            assert _sha256(sidecar) == digest

        # Without a database the rewrite fails and writes nothing.
        snapshot = {
            sidecar: _sha256(sidecar) for sidecar in sidecars
        }
        db_snapshot = [
            [
                shape["label"]
                for shape in repository.load_annotation(image_id).shapes
            ]
            for image_id in image_ids
        ]
        panel.host = SimpleNamespace(
            dataset_repository=None, dataset_root=str(root)
        )
        assert (
            panel._rewrite_files(
                image_paths, {"feline": "cat"}, set()
            )
            is False
        )
        assert {sidecar: _sha256(sidecar) for sidecar in sidecars} == snapshot
        assert [
            [
                shape["label"]
                for shape in repository.load_annotation(image_id).shapes
            ]
            for image_id in image_ids
        ] == db_snapshot
    finally:
        database.close()


# -- YOLO upload ----------------------------------------------------------
def _make_upload_host(image_file, repository, root):
    widget = QtWidgets.QWidget()
    widget.filename = str(image_file)
    widget.output_dir = None
    widget.dataset_repository = repository
    widget.dataset_root = str(root)
    widget.may_continue = mock.Mock(return_value=True)
    widget.load_file = mock.Mock()
    widget._refresh_statistics_if_visible = mock.Mock()
    widget.unique_label_list = mock.Mock()
    widget.unique_label_list.find_items_by_label.return_value = [mock.Mock()]
    widget.file_list_widget = QtWidgets.QListWidget()
    widget.label_manager_widget = None
    widget.files = mock.Mock()
    widget.files.row_of.return_value = None
    return widget


def test_yolo_upload_stores_annotation_in_database_without_json(
    tmp_path, qt_app
):
    root = tmp_path
    image_dir = root / "images" / "train"
    label_dir = root / "labels" / "train"
    image_dir.mkdir(parents=True)
    label_dir.mkdir(parents=True)
    image_file = _write_image(image_dir / "image.jpg")
    (label_dir / "image.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )

    database, repository = _make_repository(root, name="yolo-upload")
    try:
        # The dataset category table is the class source (no classes.txt).
        repository.ensure_category("person")
        image_id = repository.add_image("images/train/image.jpg")

        widget = _make_upload_host(image_file, repository, root)
        converter = mock.Mock()
        converter.classes = ["person"]
        converter.yolo_to_custom.return_value = {
            "shapes": [
                {
                    "label": "person",
                    "shape_id": "s1",
                    "shape_type": "rectangle",
                    "points": [[1.0, 1.0], [9.0, 1.0], [9.0, 9.0], [1.0, 9.0]],
                }
            ]
        }

        folder_dialog = mock.Mock()
        folder_dialog.exec.return_value = 1
        folder_dialog.folder.return_value = str(label_dir)
        folder_dialog.preserve_existing = False
        confirm_dialog = mock.Mock()
        confirm_dialog.ask_annotations.return_value = True
        progress = mock.Mock()
        progress.wasCanceled.return_value = False

        with (
            mock.patch.object(
                upload_module,
                "UploadFolderDialog",
                return_value=folder_dialog,
            ),
            mock.patch.object(
                upload_module,
                "UploadConfirmDialog",
                return_value=confirm_dialog,
            ),
            mock.patch.object(
                upload_module,
                "UploadProgressDialog",
                return_value=progress,
            ),
            mock.patch.object(
                upload_module, "LabelConverter", return_value=converter
            ),
            mock.patch.object(upload_module, "Popup") as popup,
        ):
            upload_module.upload_yolo_annotation(widget, "hbb", 128)

        popup.assert_called_once()
        converter.yolo_to_custom.assert_called_once()
        assert converter.yolo_to_custom.call_args.kwargs["write"] is False
        assert converter.yolo_to_custom.call_args.kwargs["output_file"] is None
        # The class source was the dataset categories, not a classes.txt file.
        assert converter.yolo_to_custom.call_args.kwargs["image_file"] == str(
            image_file
        )

        annotation = repository.load_annotation(image_id)
        assert [shape["label"] for shape in annotation.shapes] == ["person"]
        assert len(annotation.shapes) == 1
        assert not list(root.rglob("*.json"))
        widget.load_file.assert_called_once_with(str(image_file))
        widget.file_list_widget.close()
        widget.close()
        qt_app.processEvents()
    finally:
        database.close()


def test_non_yolo_upload_stores_annotation_in_database_without_json(
    tmp_path, qt_app
):
    """T10: a non-YOLO upload writes the database and no JSON sidecar.

    The legacy ``<image>.json`` next to the dataset image and the COCO input
    are read-only sources: both keep their hashes and no new JSON appears.
    """

    root = tmp_path
    image = _write_image(root / "images" / "a.jpg")
    legacy_sidecar = root / "image.json"
    legacy_sidecar.write_text(
        json.dumps({"shapes": [{"label": "legacy"}]}), encoding="utf-8"
    )
    legacy_before = _sha256(legacy_sidecar)
    coco_file = root / "coco.json"
    coco_file.write_text(
        json.dumps(
            {
                "images": [
                    {
                        "id": 1,
                        "width": 100,
                        "height": 80,
                        "file_name": "a.jpg",
                    }
                ],
                "annotations": [
                    {
                        "id": 1,
                        "image_id": 1,
                        "category_id": 1,
                        "bbox": [10, 10, 20, 20],
                        "segmentation": [],
                        "ignore": 0,
                    }
                ],
                "categories": [{"id": 1, "name": "person"}],
            }
        ),
        encoding="utf-8",
    )
    coco_before = _sha256(coco_file)

    database, repository = _make_repository(root, name="non-yolo-upload")
    try:
        image_id = repository.add_image(
            "images/a.jpg", width=100, height=80
        )
        widget = _make_upload_host(image, repository, root)
        confirm = mock.Mock()
        confirm.ask_annotations.return_value = True
        confirm.preserve_existing = False

        with (
            mock.patch.object(
                upload_module,
                "choose_open_file",
                return_value=str(coco_file),
            ),
            mock.patch.object(
                upload_module, "UploadConfirmDialog", return_value=confirm
            ),
            mock.patch.object(upload_module, "Popup") as popup,
        ):
            upload_module.upload_coco_annotation(widget, "rectangle")

        annotation = repository.load_annotation(image_id)
        assert [shape["label"] for shape in annotation.shapes] == ["person"]
        assert annotation.shapes[0]["shape_type"] == "rectangle"
        assert len(annotation.shapes) == 1
        popup.assert_called_once()
        message = popup.call_args.args[0]
        assert "Uploaded: 1 images, 1 objects." in message
        assert "Skipped (no matching annotation): 0 images." in message
        widget.files.invalidate_label_manager.assert_called_once()
        widget.load_file.assert_called_once_with(str(image))
        widget.file_list_widget.close()
        widget.close()
        qt_app.processEvents()
    finally:
        database.close()

    # Neither source file was rewritten and no sidecar was created.
    assert _sha256(legacy_sidecar) == legacy_before
    assert _sha256(coco_file) == coco_before
    assert sorted(root.rglob("*.json")) == sorted(
        [legacy_sidecar, coco_file]
    )
