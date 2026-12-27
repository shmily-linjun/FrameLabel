"""Auto-labeling batch range and database-only execution (T29 Batch 3b).

The batch runner processes the selected range through the dataset database:
legacy ``checked`` statuses never skip images, the range dialog has no status
skip controls, and a missing repository fails explicitly instead of writing
JSON sidecars.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PyQt6 import QtWidgets

from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils import batch

IMAGE_LIST_SIZE = 5


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def dataset(tmp_path):
    root = tmp_path / "dataset"
    images = root / "images"
    images.mkdir(parents=True)
    database = DatasetDatabase.create(
        root / "xanylabeling.db", name="batch-range-test"
    )
    repository = DatasetRepository(database)
    paths = []
    for index in range(IMAGE_LIST_SIZE):
        path = images / f"image{index}.png"
        Image.new("RGB", (8, 6)).save(path)
        repository.add_image(
            f"images/image{index}.png", width=8, height=6
        )
        paths.append(str(path))
    try:
        yield SimpleNamespace(
            root=root,
            images=images,
            paths=paths,
            database=database,
            repository=repository,
        )
    finally:
        database.close()


def make_shape(label="auto"):
    return Shape().load_from_dict(
        {
            "label": label,
            "shape_type": "rectangle",
            "points": [[1, 1], [5, 1], [5, 5], [1, 5]],
        }
    )


def make_manager(model_type):
    manager = Mock()
    manager.loaded_model_config = {
        "type": model_type,
        "name": "demo-model",
        "model": Mock(),
    }
    manager.predict_shapes.side_effect = (
        lambda image, image_file, **kwargs: AutoLabelingResult(
            [make_shape()], replace=True
        )
    )
    return manager


def make_widget(dataset, manager, *, image_list=None, filename=None):
    image_list = list(dataset.paths if image_list is None else image_list)
    filename = image_list[0] if filename is None else filename
    return SimpleNamespace(
        may_continue=lambda: True,
        image_list=image_list,
        filename=filename,
        fn_to_index={path: index for index, path in enumerate(image_list)},
        image=object(),
        dataset_repository=dataset.repository,
        dataset_root=str(dataset.root),
        auto_labeling_widget=SimpleNamespace(
            model_manager=manager,
            button_skip_detection=Mock(isChecked=lambda: False),
            initial_preserve_annotations_state=True,
        ),
        cancel_processing=False,
        load_file=Mock(),
        tr=lambda text: text,
    )


def make_dialog(first, last):
    dialog = Mock()
    dialog.exec.return_value = QtWidgets.QDialog.DialogCode.Accepted
    dialog.from_input.value.return_value = first
    dialog.to_input.value.return_value = last
    return dialog


def make_progress():
    return Mock()


def run_range(widget, first, last, *, dialog=None, progress=None, patches=()):
    """Run ``run_all_images`` synchronously with a mocked range dialog."""

    dialog = dialog or make_dialog(first, last)
    progress = progress or make_progress()
    dialog_class = Mock(return_value=dialog)
    stack = (
        patch.object(batch, "BatchRangeDialog", dialog_class),
        patch.object(
            batch,
            "show_progress_dialog_and_process",
            side_effect=lambda app: batch.process_next_image(app, progress),
        ),
        patch.object(
            batch.BatchProcessingThread,
            "start",
            new=batch.BatchProcessingThread.run,
        ),
        patch.object(batch, "finish_processing"),
    )
    patchers = [*stack, *patches]
    for patcher in patchers:
        patcher.start()
    try:
        batch.run_all_images(widget)
    finally:
        for patcher in reversed(patchers):
            patcher.stop()
    return dialog_class, progress


def labels_for(dataset, path):
    relative = f"images/{Path(path).name}"
    image = dataset.repository.find_image(relative)
    assert image is not None
    annotation = dataset.repository.load_annotation(int(image["id"]))
    return [shape["label"] for shape in annotation.shapes]


class FakePopup:
    calls = []

    def __init__(self, text, parent=None, msec=3000, icon=None):
        self.text = text
        self.calls.append(text)

    def show_popup(self, *args, **kwargs):
        return None


def test_range_inputs_keep_inclusive_bounds(qapp):
    dialog = batch.BatchRangeDialog(10, 4)
    try:
        assert dialog.from_input.value() == 4
        assert dialog.to_input.value() == 10
        dialog.to_input.setValue(5)
        dialog.from_input.setValue(8)
        assert dialog.to_input.value() == 8
        dialog.from_input.setValue(1)
        dialog.to_input.setValue(1)
        assert dialog.to_input.value() == 1
        dialog.to_input.setValue(100)
        assert dialog.to_input.value() == 10
    finally:
        dialog.close()


def test_range_dialog_has_no_status_skip_controls(qapp):
    dialog = batch.BatchRangeDialog(3, 1)
    try:
        dialog.show()
        qapp.processEvents()
        labels = [
            label.text() for label in dialog.findChildren(QtWidgets.QLabel)
        ]
        assert "Skip statuses:" not in labels
        assert "Pending" not in labels
        assert "Passed" not in labels
        assert "Failed" not in labels
        assert dialog.findChildren(QtWidgets.QCheckBox) == []
        assert not hasattr(dialog, "status_checkboxes")
        assert not hasattr(dialog, "selected_skip_statuses")
        summary = next(
            label
            for label in dialog.findChildren(QtWidgets.QLabel)
            if label.objectName() == "rangeSummary"
        )
        assert summary.text() == "3 of 3 images selected"
        dialog.from_input.setValue(2)
        dialog.to_input.setValue(3)
        assert summary.text() == "2 of 3 images selected"
    finally:
        dialog.close()

    # The classifier dialog reuses the range picker with only count/start.
    parent = QtWidgets.QWidget()
    try:
        classifier_dialog = batch.BatchRangeDialog(4, 2, parent=parent)
        try:
            assert classifier_dialog.from_input.value() == 2
            assert classifier_dialog.to_input.value() == 4
        finally:
            classifier_dialog.close()
    finally:
        parent.close()


@pytest.mark.parametrize(
    "model_type",
    ["yolo", batch._BATCH_PROCESSING_VIDEO_MODELS[0]],
)
@pytest.mark.parametrize("first,last", [(2, 4), (3, 3), (1, 5)])
def test_auto_run_processes_only_selected_images(
    dataset, qapp, model_type, first, last
):
    manager = make_manager(model_type)
    widget = make_widget(
        dataset, manager, filename=dataset.paths[2]
    )
    run_range(widget, first, last)

    expected = dataset.paths[first - 1 : last]
    assert [
        call.args[1] for call in manager.predict_shapes.call_args_list
    ] == expected
    assert widget.current_index == 2
    assert widget.image_index == last
    for path in dataset.paths:
        sidecar = Path(path).with_suffix(".json")
        assert not sidecar.exists()

    if model_type == "yolo":
        # Non-video batches write each selected image through the database
        # and never call load_file.
        assert widget.load_file.call_args_list == []
        for path in dataset.paths:
            expected_labels = ["auto"] if path in expected else []
            assert labels_for(dataset, path) == expected_labels
    else:
        expected_loads = [call.args[0] for call in widget.load_file.call_args_list]
        assert expected_loads == expected
        # Video/propagation runs on the canvas; the batch loop itself does not
        # write the database.
        for path in dataset.paths:
            assert labels_for(dataset, path) == []


def test_legacy_checked_statuses_never_skip_images(dataset, qapp):
    statuses = (False, True, "failed", False, True)
    snapshots = {}
    for path, status in zip(dataset.paths, statuses):
        sidecar = Path(path).with_suffix(".json")
        sidecar.write_text(
            json.dumps({"checked": status}), encoding="utf-8"
        )
        snapshots[str(sidecar)] = sidecar.read_text(encoding="utf-8")
    manager = make_manager("yolo")
    widget = make_widget(dataset, manager)

    dialog_class, progress = run_range(widget, 1, 4)

    expected = dataset.paths[:4]
    assert [
        call.args[1] for call in manager.predict_shapes.call_args_list
    ] == expected
    assert dialog_class.call_count == 1
    assert dialog_class.call_args.args == (IMAGE_LIST_SIZE, 1)
    assert dialog_class.call_args.kwargs == {"parent": widget}
    for path in dataset.paths:
        expected_labels = ["auto"] if path in expected else []
        assert labels_for(dataset, path) == expected_labels
    # The legacy checked field is neither read nor rewritten.
    for sidecar_path, before in snapshots.items():
        assert Path(sidecar_path).read_text(encoding="utf-8") == before
    progress.setValue.assert_called_with(4)


def test_run_all_respects_the_current_image_list(dataset, qapp):
    current_list = [dataset.paths[3], dataset.paths[4]]
    manager = make_manager("yolo")
    widget = make_widget(
        dataset,
        manager,
        image_list=current_list,
        filename=dataset.paths[3],
    )

    run_range(widget, 1, 2)

    assert [
        call.args[1] for call in manager.predict_shapes.call_args_list
    ] == current_list
    for path in dataset.paths:
        expected_labels = ["auto"] if path in current_list else []
        assert labels_for(dataset, path) == expected_labels


def test_cancel_flag_stops_batch_before_next_image(dataset, qapp):
    manager = make_manager("yolo")
    widget = make_widget(dataset, manager)
    widget.cancel_processing = True

    _, progress = run_range(widget, 1, 3)

    assert manager.predict_shapes.call_count == 0
    assert widget.image_index == 0
    assert progress.setValue.call_count == 0
    for path in dataset.paths:
        assert labels_for(dataset, path) == []
        assert not Path(path).with_suffix(".json").exists()


@pytest.mark.parametrize(
    "model_type",
    ["yolo", batch._BATCH_PROCESSING_VIDEO_MODELS[0]],
)
def test_run_all_without_repository_fails_without_json(
    tmp_path, qapp, model_type
):
    images = []
    for index in range(2):
        path = tmp_path / f"image{index}.png"
        Image.new("RGB", (8, 6)).save(path)
        images.append(str(path))
    sidecar = Path(images[0]).with_suffix(".json")
    sidecar.write_text(
        json.dumps({"checked": True, "shapes": [{"label": "legacy"}]}),
        encoding="utf-8",
    )
    before = sidecar.read_text(encoding="utf-8")
    manager = make_manager(model_type)
    widget = SimpleNamespace(
        may_continue=lambda: True,
        image_list=images,
        filename=images[0],
        fn_to_index={path: index for index, path in enumerate(images)},
        image=object(),
        dataset_repository=None,
        dataset_root=None,
        auto_labeling_widget=SimpleNamespace(
            model_manager=manager,
            button_skip_detection=Mock(isChecked=lambda: False),
            initial_preserve_annotations_state=True,
        ),
        cancel_processing=False,
        load_file=Mock(),
        tr=lambda text: text,
    )
    progress = make_progress()
    errors = []
    FakePopup.calls = []

    def record_error(message):
        errors.append(message)

    with patch.object(batch.logger, "error", side_effect=record_error):
        run_range(
            widget,
            1,
            2,
            progress=progress,
            patches=(
                patch.object(batch, "Popup", FakePopup),
            ),
        )

    # The worker fails before inference or any JSON write.
    assert manager.predict_shapes.call_count == 0
    assert errors and "repository" in errors[0]
    assert "Error occurred while processing images!" in FakePopup.calls
    progress.close.assert_called_once()
    assert sidecar.read_text(encoding="utf-8") == before
    assert not Path(images[1]).with_suffix(".json").exists()
    assert sorted(path.name for path in tmp_path.glob("*.json")) == [
        "image0.json"
    ]
