"""Auto-labeling batch writes through the dataset database (T29 batch 1).

The JSON-mode tests live in ``test_image_tags.py`` and
``test_classification_flags.py`` and stay as compatibility coverage; these
tests exercise the database path, including the worker-thread connection used
by ``BatchProcessingThread``.
"""

import json
import os
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PyQt6 import QtCore, QtWidgets

from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.errors import DatasetNotFoundError
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils import batch
from anylabeling.views.labeling.utils.batch import (
    load_existing_shapes,
    save_auto_labeling_result,
)


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def dataset(tmp_path):
    root = tmp_path / "dataset"
    images = root / "images"
    images.mkdir(parents=True)
    first = images / "first.png"
    second = images / "second.png"
    for image in (first, second):
        Image.new("RGB", (8, 6)).save(image)
    database = DatasetDatabase.create(
        root / "xanylabeling.db", name="batch-test"
    )
    repository = DatasetRepository(database)
    first_id = repository.add_image(
        "images/first.png", width=8, height=6, split="val"
    )
    second_id = repository.add_image(
        "images/second.png", width=8, height=6, split="train"
    )
    try:
        yield SimpleNamespace(
            root=root,
            images=images,
            first=first,
            second=second,
            database=database,
            repository=repository,
            first_id=first_id,
            second_id=second_id,
        )
    finally:
        database.close()


def make_host(dataset, *, operator="bob", preserve=False):
    manager = SimpleNamespace(
        loaded_model_config={
            "type": "yolo",
            "name": "demo-model",
            "model": object(),
        },
        set_auto_labeling_reset_tracker=lambda: None,
    )
    auto_labeling = SimpleNamespace(
        model_manager=manager,
        initial_preserve_annotations_state=preserve,
    )
    return SimpleNamespace(
        dataset_repository=dataset.repository,
        dataset_root=str(dataset.root),
        output_dir=None,
        _config={"store_data": False},
        auto_labeling_widget=auto_labeling,
        operator_service=SimpleNamespace(
            session=SimpleNamespace(operator_name=operator)
        ),
    )


def make_shape(label, *, shape_id=None, difficult=False, attributes=None):
    data = {
        "label": label,
        "shape_type": "rectangle",
        "points": [[1, 1], [5, 1], [5, 5], [1, 5]],
        "group_id": 7,
        "score": 0.9,
        "difficult": difficult,
        "description": f"{label} description",
        "attributes": dict(attributes or {}),
    }
    if shape_id is not None:
        data["shape_id"] = shape_id
    return Shape().load_from_dict(data)


def make_existing_annotation():
    return ImageAnnotation(
        shapes=[
            {
                "label": "old",
                "shape_type": "rectangle",
                "points": [[0, 0], [2, 0], [2, 2], [0, 2]],
                "shape_id": "old-1",
            },
            {
                "label": "old",
                "shape_type": "rectangle",
                "points": [[3, 3], [4, 3], [4, 4], [3, 4]],
                "shape_id": "old-2",
            },
        ],
        flags={"reviewed": True, "cat": True},
        tags=["old-tag"],
        description="old description",
        split="val",
        relations=[
            {
                "subject_id": "old-1",
                "object_id": "old-2",
                "label": "next",
                "score": 0.5,
            }
        ],
        extra={"vqaData": {"q": "old"}},
        editor="alice",
        modified_at="2026-01-01T00:00:00+08:00",
    )


def seed_existing(dataset):
    dataset.repository.save_annotation(
        dataset.first_id,
        make_existing_annotation(),
        editor="alice",
        modified_at="2026-01-01T00:00:00+08:00",
    )


def test_batch_auto_labeling_replaces_database_annotation_without_json(
    dataset,
):
    repository = dataset.repository
    seed_existing(dataset)
    sidecar = dataset.first.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "shapes": [{"label": "stale"}],
                "description": "stale",
                "tags": ["stale"],
                "flags": {"stale": True},
            }
        ),
        encoding="utf-8",
    )
    before = sidecar.read_text(encoding="utf-8")

    host = make_host(dataset)
    result = AutoLabelingResult(
        [
            make_shape(
                "new-cat",
                shape_id="new-1",
                difficult=True,
                attributes={"color": "red"},
            )
        ],
        replace=True,
        description="new description",
        tags=[" new-tag ", "new-tag"],
        flags={"cat": False},
    )

    save_auto_labeling_result(host, str(dataset.first), result)

    loaded = repository.load_annotation(dataset.first_id)
    assert [shape["label"] for shape in loaded.shapes] == ["new-cat"]
    assert [shape["shape_id"] for shape in loaded.shapes] == ["new-1"]
    assert loaded.shapes[0]["source"] == "auto"
    assert loaded.shapes[0]["source_model"] == "demo-model"
    assert loaded.shapes[0]["difficult"] is True
    assert loaded.shapes[0]["attributes"] == {"color": "red"}
    assert loaded.shapes[0]["group_id"] == 7
    assert loaded.tags == ["new-tag"]
    assert loaded.flags == {"reviewed": True, "cat": False}
    assert loaded.description == "new description"
    assert loaded.relations == []
    assert loaded.extra == {"vqaData": {"q": "old"}}
    assert loaded.split == "val"
    assert loaded.editor == "bob"
    assert loaded.modified_at
    assert loaded.modified_at != "2026-01-01T00:00:00+08:00"
    assert {"old", "new-cat"} <= {
        category["name"] for category in repository.list_categories()
    }
    # DB mode neither reads nor rewrites the legacy sidecar.
    assert sidecar.read_text(encoding="utf-8") == before


def test_batch_auto_labeling_appends_database_annotation(dataset):
    repository = dataset.repository
    seed_existing(dataset)
    host = make_host(dataset)
    result = AutoLabelingResult(
        [
            make_shape("appended", shape_id="new-1"),
            make_shape("appended", shape_id="new-2"),
        ],
        replace=False,
        description=" +more",
        tags=None,
        flags={"cat": False, "dog": True},
        relations=[
            {
                "subject_id": "new-1",
                "object_id": "new-2",
                "label": "above",
                "score": 0.8,
            },
            {
                "subject_id": "new-1",
                "object_id": "missing",
                "label": "dangling",
            },
        ],
    )

    save_auto_labeling_result(host, str(dataset.first), result)

    loaded = repository.load_annotation(dataset.first_id)
    assert [shape["shape_id"] for shape in loaded.shapes] == [
        "old-1",
        "old-2",
        "new-1",
        "new-2",
    ]
    assert [shape["label"] for shape in loaded.shapes] == [
        "old",
        "old",
        "appended",
        "appended",
    ]
    assert loaded.shapes[2]["source"] == "auto"
    assert loaded.shapes[2]["source_model"] == "demo-model"
    assert loaded.shapes[0].get("source") is None
    assert loaded.description == "old description +more"
    # tags=None preserves the stored tags; flags merge over the stored map.
    assert loaded.tags == ["old-tag"]
    assert loaded.flags == {"reviewed": True, "cat": False, "dog": True}
    assert loaded.relations == [
        {
            "subject_id": "old-1",
            "object_id": "old-2",
            "label": "next",
            "score": 0.5,
        },
        {
            "subject_id": "new-1",
            "object_id": "new-2",
            "label": "above",
            "score": 0.8,
        },
    ]
    assert loaded.extra == {"vqaData": {"q": "old"}}
    assert loaded.split == "val"
    assert loaded.editor == "bob"
    assert not dataset.first.with_suffix(".json").exists()


def test_flags_only_auto_labeling_preserves_database_shapes(dataset):
    repository = dataset.repository
    seed_existing(dataset)
    host = make_host(dataset)
    result = AutoLabelingResult(
        [],
        replace=False,
        flags={"dog": True},
        tags=["class-tag"],
    )

    save_auto_labeling_result(host, str(dataset.first), result)

    loaded = repository.load_annotation(dataset.first_id)
    assert [shape["shape_id"] for shape in loaded.shapes] == [
        "old-1",
        "old-2",
    ]
    assert loaded.description == "old description"
    assert loaded.tags == ["class-tag"]
    assert loaded.flags == {"reviewed": True, "cat": True, "dog": True}
    assert loaded.relations == [
        {
            "subject_id": "old-1",
            "object_id": "old-2",
            "label": "next",
            "score": 0.5,
        }
    ]
    assert loaded.extra == {"vqaData": {"q": "old"}}
    assert loaded.split == "val"
    assert loaded.editor == "bob"
    assert not dataset.first.with_suffix(".json").exists()


def test_panel_preserve_default_forces_append_in_database(dataset):
    repository = dataset.repository
    seed_existing(dataset)
    host = make_host(dataset, preserve=True)
    result = AutoLabelingResult(
        [make_shape("appended", shape_id="new-1")],
        replace=True,
        description=" more",
    )

    save_auto_labeling_result(host, str(dataset.first), result)

    loaded = repository.load_annotation(dataset.first_id)
    assert [shape["shape_id"] for shape in loaded.shapes] == [
        "old-1",
        "old-2",
        "new-1",
    ]
    assert loaded.description == "old description more"


def test_none_result_clears_shapes_and_records_honest_author(dataset):
    repository = dataset.repository
    seed_existing(dataset)
    host = make_host(dataset, operator="")

    save_auto_labeling_result(host, str(dataset.first), None)

    loaded = repository.load_annotation(dataset.first_id)
    assert loaded.shapes == []
    assert loaded.description == ""
    assert loaded.tags == ["old-tag"]
    assert loaded.flags == {"reviewed": True, "cat": True}
    assert loaded.relations == []
    assert loaded.extra == {"vqaData": {"q": "old"}}
    assert loaded.split == "val"
    assert loaded.editor == "none"
    assert loaded.modified_at == ""


def test_database_write_failure_is_logged_and_raised(dataset, monkeypatch):
    host = make_host(dataset)

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(dataset.repository, "save_annotation", boom)
    errors = []
    monkeypatch.setattr(
        batch.logger,
        "error",
        lambda message: errors.append(message),
    )

    with pytest.raises(RuntimeError, match="disk full"):
        save_auto_labeling_result(
            host,
            str(dataset.first),
            AutoLabelingResult([make_shape("new")]),
        )

    assert any(
        "Failed to save auto labeling result" in str(message)
        for message in errors
    )
    assert not dataset.first.with_suffix(".json").exists()


def test_database_mode_rejects_unregistered_image(dataset, monkeypatch):
    host = make_host(dataset)
    missing = dataset.images / "missing.png"
    Image.new("RGB", (8, 6)).save(missing)
    errors = []
    monkeypatch.setattr(
        batch.logger,
        "error",
        lambda message: errors.append(message),
    )

    with pytest.raises(DatasetNotFoundError, match="not registered"):
        save_auto_labeling_result(
            host,
            str(missing),
            AutoLabelingResult([make_shape("new")]),
        )
    assert any(
        "Failed to save auto labeling result" in str(message)
        for message in errors
    )


def test_skip_detection_shapes_come_from_database(dataset):
    repository = dataset.repository
    repository.save_annotation(
        dataset.first_id,
        ImageAnnotation(
            shapes=[
                {
                    "label": "keep",
                    "shape_type": "rectangle",
                    "points": [[0, 0], [2, 0], [2, 2], [0, 2]],
                    "shape_id": "r1",
                },
                {
                    "label": "poly",
                    "shape_type": "polygon",
                    "points": [[0, 0], [2, 0], [2, 2]],
                    "shape_id": "p1",
                },
                {
                    "label": "ignored",
                    "shape_type": "point",
                    "points": [[1, 1]],
                    "shape_id": "d1",
                },
                {
                    "label": "rot",
                    "shape_type": "rotation",
                    "points": [[0, 0], [2, 0], [2, 2], [0, 2]],
                    "direction": 45,
                    "shape_id": "rot1",
                },
            ]
        ),
    )
    sidecar = dataset.first.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "shapes": [
                    {
                        "label": "json-only",
                        "shape_type": "rectangle",
                        "points": [[0, 0], [4, 0], [4, 4], [0, 4]],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    database_shapes = load_existing_shapes(
        str(dataset.first),
        repository=repository,
        dataset_root=str(dataset.root),
    )
    assert [shape.label for shape in database_shapes] == [
        "keep",
        "poly",
        "rot",
    ]
    assert all(shape.selected for shape in database_shapes)
    assert [
        shape.other_data.get("shape_id") for shape in database_shapes
    ] == ["r1", "p1", "rot1"]

    # JSON-mode compatibility: without a repository the sidecar is still read.
    json_shapes = load_existing_shapes(str(dataset.first))
    assert [shape.label for shape in json_shapes] == ["json-only"]


def test_batch_worker_writes_database_on_its_own_connection(dataset, qapp):
    repository = dataset.repository
    repository.save_annotation(
        dataset.first_id,
        ImageAnnotation(
            shapes=[
                {
                    "label": "old",
                    "shape_type": "rectangle",
                    "points": [[0, 0], [2, 0], [2, 2], [0, 2]],
                    "shape_id": "old-1",
                },
                {
                    "label": "ignored",
                    "shape_type": "point",
                    "points": [[1, 1]],
                    "shape_id": "p1",
                },
            ],
            description="old",
        ),
        editor="alice",
        modified_at="2026-01-01T00:00:00+08:00",
    )
    sidecar = dataset.first.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "shapes": [
                    {
                        "label": "json-only",
                        "shape_type": "rectangle",
                        "points": [[0, 0], [1, 1], [1, 1], [0, 0]],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    manager = SimpleNamespace(
        loaded_model_config={
            "type": "ppocr_v4",
            "name": "ocr",
            "model": object(),
        },
        predict_shapes=mock.Mock(
            return_value=AutoLabelingResult(
                [make_shape("recognized", shape_id="new-1")], replace=False
            )
        ),
        set_auto_labeling_reset_tracker=mock.Mock(),
    )
    host = SimpleNamespace(
        dataset_repository=repository,
        dataset_root=str(dataset.root),
        cancel_processing=False,
        image=object(),
        auto_labeling_widget=SimpleNamespace(
            model_manager=manager,
            button_skip_detection=SimpleNamespace(isChecked=lambda: True),
        ),
        operator_service=SimpleNamespace(
            session=SimpleNamespace(operator_name="bob")
        ),
    )
    thread = batch.BatchProcessingThread(
        host,
        [str(dataset.first)],
        0,
        "ppocr_v4",
        "",
        False,
        True,
    )
    errors = []
    finished = []
    thread.error_occurred.connect(errors.append)
    thread.processing_finished.connect(lambda: finished.append(True))
    loop = QtCore.QEventLoop()
    thread.finished.connect(loop.quit)
    QtCore.QTimer.singleShot(15000, loop.quit)
    thread.start()
    loop.exec()
    assert thread.wait(5000)

    assert errors == []
    assert finished == [True]
    call = manager.predict_shapes.call_args
    existing = call.kwargs["existing_shapes"]
    assert [shape.label for shape in existing] == ["old"]
    assert existing[0].selected is True
    loaded = repository.load_annotation(dataset.first_id)
    assert [shape["shape_id"] for shape in loaded.shapes] == [
        "old-1",
        "p1",
        "new-1",
    ]
    assert [shape["label"] for shape in loaded.shapes] == [
        "old",
        "ignored",
        "recognized",
    ]
    assert loaded.shapes[2]["source"] == "auto"
    assert loaded.shapes[2]["source_model"] == "ocr"
    assert loaded.description == "old"
    assert loaded.editor == "bob"
    assert loaded.modified_at
    # The worker never read or wrote the JSON sidecar.
    assert json.loads(sidecar.read_text(encoding="utf-8"))["shapes"][0][
        "label"
    ] == "json-only"


def test_batch_worker_reports_database_write_failure(
    dataset, qapp, monkeypatch
):
    manager = mock.Mock()
    manager.loaded_model_config = {
        "type": "yolo",
        "name": "demo-model",
        "model": object(),
    }
    manager.predict_shapes.return_value = AutoLabelingResult(
        [make_shape("new", shape_id="new-1")]
    )
    host = SimpleNamespace(
        dataset_repository=dataset.repository,
        dataset_root=str(dataset.root),
        cancel_processing=False,
        image=object(),
        auto_labeling_widget=SimpleNamespace(model_manager=manager),
        operator_service=SimpleNamespace(
            session=SimpleNamespace(operator_name="bob")
        ),
    )

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(batch, "_save_auto_labeling_result_to_database", boom)
    monkeypatch.setattr(batch.logger, "error", lambda message: None)
    thread = batch.BatchProcessingThread(
        host,
        [str(dataset.first)],
        0,
        "yolo",
        "",
        False,
        False,
    )
    errors = []
    finished = []
    thread.error_occurred.connect(errors.append)
    thread.processing_finished.connect(lambda: finished.append(True))
    loop = QtCore.QEventLoop()
    thread.finished.connect(loop.quit)
    QtCore.QTimer.singleShot(15000, loop.quit)
    thread.start()
    loop.exec()
    assert thread.wait(5000)

    assert errors and "disk full" in errors[0]
    assert finished == []
    assert not dataset.first.with_suffix(".json").exists()


def test_database_mode_disables_status_skipping(dataset, monkeypatch):
    images = []
    for index in range(3):
        path = dataset.images / f"image{index}.png"
        Image.new("RGB", (8, 6)).save(path)
        path.with_suffix(".json").write_text(
            json.dumps({"checked": index == 1}),
            encoding="utf-8",
        )
        images.append(str(path))
    manager = mock.Mock()
    manager.loaded_model_config = {"type": "yolo", "model": mock.Mock()}
    manager.predict_shapes.return_value = AutoLabelingResult([])
    dialog = mock.Mock()
    dialog.exec.return_value = QtWidgets.QDialog.DialogCode.Accepted
    dialog.from_input.value.return_value = 1
    dialog.to_input.value.return_value = 3
    dialog.selected_skip_statuses.return_value = [True, False, "failed"]
    widget = SimpleNamespace(
        may_continue=lambda: True,
        file_list_widget=mock.Mock(),
        settings=mock.Mock(
            value=lambda *args: ["pending", "passed", "failed"]
        ),
        image_list=images,
        filename=images[0],
        fn_to_index={path: index for index, path in enumerate(images)},
        image=object(),
        output_dir=None,
        dataset_repository=dataset.repository,
        dataset_root=str(dataset.root),
        auto_labeling_widget=SimpleNamespace(
            model_manager=manager,
            button_skip_detection=mock.Mock(isChecked=lambda: False),
        ),
        cancel_processing=False,
        tr=lambda text: text,
    )
    with (
        mock.patch.object(
            batch, "BatchRangeDialog", return_value=dialog
        ) as dialog_class,
        mock.patch.object(
            batch,
            "show_progress_dialog_and_process",
            side_effect=lambda app: batch.process_next_image(
                app, mock.Mock()
            ),
        ),
        mock.patch.object(
            batch.BatchProcessingThread,
            "start",
            new=batch.BatchProcessingThread.run,
        ),
        mock.patch.object(batch, "save_auto_labeling_result") as save,
        mock.patch.object(batch, "finish_processing"),
        mock.patch.object(batch.QtWidgets.QMessageBox, "information"),
    ):
        batch.run_all_images(widget)

    assert dialog_class.call_args.kwargs["allow_skip"] is False
    # JSON "checked" values never drive skipping in database mode.
    assert len(save.call_args_list) == 3
    assert widget.settings.setValue.call_count == 0
