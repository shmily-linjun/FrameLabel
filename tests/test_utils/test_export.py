import json
import os
from pathlib import Path
from unittest import mock

from types import SimpleNamespace

import yaml

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtWidgets

from anylabeling.views.labeling.utils.export import (
    _add_export_options,
    _dataset_annotation_data,
    _export_mask_files,
    _get_yolo_export_files,
    _skip_export_status,
    _show_yolo_export_error,
    _validate_yolo_export_path,
    _yolo_split_for_image,
    export_yolo_annotation,
    export_voc_annotation,
)
from anylabeling.views.labeling.label_converter import (
    LabelConverter,
    PoseClassError,
    PoseGroupError,
)
from anylabeling.services.export.destination import default_dataset_name
from anylabeling.views.labeling.widgets.export_destination_dialog import (
    ExportDestinationDialog,
    choose_export_destination,
)


@pytest.mark.parametrize(
    ("checked", "expected"),
    [
        (True, True),
        (False, False),
        ("false", False),
        (1, False),
        (None, False),
    ],
)
def test_export_mask_files_only_accepts_checked_true(
    tmp_path, checked, expected
):
    image_file = tmp_path / "image.png"
    label_file = tmp_path / "image.json"
    image_file.touch()
    label_file.touch()
    converter = mock.Mock()
    converter.read_json.return_value = {"checked": checked}
    progress_dialog = mock.Mock()

    _export_mask_files(
        converter,
        [str(image_file)],
        None,
        str(tmp_path / "masks"),
        {"type": "grayscale", "colors": {}},
        include_null_images=False,
        only_checked_images=True,
        progress_dialog=progress_dialog,
    )

    assert converter.custom_to_mask.called is expected


@pytest.mark.parametrize(
    ("include_null_images", "only_checked_images", "expected"),
    [
        (False, False, False),
        (True, False, True),
        (True, True, False),
    ],
)
def test_export_mask_files_handles_images_without_labels(
    tmp_path, include_null_images, only_checked_images, expected
):
    image_file = tmp_path / "image.png"
    image_file.touch()
    converter = mock.Mock()
    progress_dialog = mock.Mock()

    _export_mask_files(
        converter,
        [str(image_file)],
        None,
        str(tmp_path / "masks"),
        {"type": "grayscale", "colors": {}},
        include_null_images=include_null_images,
        only_checked_images=only_checked_images,
        progress_dialog=progress_dialog,
    )

    assert converter.custom_image_to_empty_mask.called is expected


def test_export_mask_files_stops_after_cancellation(tmp_path):
    image_files = [tmp_path / "first.png", tmp_path / "second.png"]
    for image_file in image_files:
        image_file.touch()
    converter = mock.Mock()
    progress_dialog = mock.Mock()
    progress_dialog.wasCanceled.return_value = True

    _export_mask_files(
        converter,
        [str(image_file) for image_file in image_files],
        None,
        str(tmp_path / "masks"),
        {"type": "grayscale", "colors": {}},
        include_null_images=True,
        only_checked_images=False,
        progress_dialog=progress_dialog,
    )

    converter.custom_image_to_empty_mask.assert_called_once()
    progress_dialog.setValue.assert_called_once_with(1)


def test_yolo_export_does_not_blame_last_image_for_popup_error(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    image_file = image_dir / "image.png"
    image_file.touch()
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("person\n", encoding="utf-8")

    widget = QtWidgets.QWidget()
    widget.filename = str(image_file)
    widget.image_list = [str(image_file)]
    widget.output_dir = str(image_dir)
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()
    converter.custom_to_yolo.return_value = False
    popup = mock.Mock()
    popup.show_popup.side_effect = RuntimeError("Popup failed")

    with (
        mock.patch.object(
            QtWidgets.QFileDialog,
            "getOpenFileName",
            return_value=(str(classes_file), ""),
        ),
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch(
            "anylabeling.views.labeling.utils.export.LabelConverter",
            return_value=converter,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export.Popup",
            return_value=popup,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export._show_yolo_export_error"
        ) as show_export_error,
    ):
        export_yolo_annotation(widget, "hbb")

    show_export_error.assert_called_once()
    parent, image_file, error = show_export_error.call_args.args
    assert parent is widget
    assert image_file is None
    assert isinstance(error, RuntimeError)
    widget.close()
    app.processEvents()


def test_yolo_export_reports_failed_image(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    current_image = image_dir / "current.png"
    failed_image = image_dir / "failed.png"
    current_image.touch()
    failed_image.touch()
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("person\n", encoding="utf-8")

    widget = QtWidgets.QWidget()
    widget.filename = str(current_image)
    widget.image_list = [str(failed_image)]
    widget.output_dir = str(image_dir)
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()
    converter.custom_to_yolo.side_effect = PoseGroupError(
        "group_id is None for pose annotation"
    )

    with (
        mock.patch.object(
            QtWidgets.QFileDialog,
            "getOpenFileName",
            return_value=(str(classes_file), ""),
        ),
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch(
            "anylabeling.views.labeling.utils.export.LabelConverter",
            return_value=converter,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export._show_yolo_export_error"
        ) as show_export_error,
    ):
        export_yolo_annotation(widget, "pose")

    show_export_error.assert_called_once_with(
        widget, str(failed_image), converter.custom_to_yolo.side_effect
    )
    widget.close()
    app.processEvents()


def test_yolo_split_export_strips_dataset_images_prefix(tmp_path):
    dataset_root = tmp_path / "dataset"
    image = dataset_root / "images" / "a.png"
    image.parent.mkdir(parents=True)
    image.touch()
    export_files = _get_yolo_export_files(
        [str(image)],
        str(dataset_root),
        str(tmp_path / "yolo_dataset"),
        {str(image): "train"},
    )
    _src, label, image_dst = export_files[0]
    assert label.endswith(
        os.path.join("labels", "train", "a.txt")
    )
    assert image_dst.endswith(
        os.path.join("images", "train", "a.png")
    )


def test_yolo_split_prefers_database_over_json(tmp_path):
    image = tmp_path / "images" / "a.png"
    image.parent.mkdir()
    image.touch()
    label = image.with_suffix(".json")
    label.write_text('{"split": "train"}', encoding="utf-8")
    host = mock.Mock()
    host.dataset_root = str(tmp_path)
    host.dataset_repository.find_image.return_value = {"split": "val"}
    converter = mock.Mock()
    converter.read_json.return_value = {"split": "train"}

    assert (
        _yolo_split_for_image(host, str(image), str(label), converter)
        == "val"
    )


def test_yolo_seg_export_uses_split_directories_and_data_yaml(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    images = []
    splits = ("train", "val", "none")
    for name, split in zip(("a.png", "b.png", "c.png"), splits):
        image = image_dir / name
        image.touch()
        image.with_suffix(".json").write_text(
            json.dumps({"split": split, "shapes": []}),
            encoding="utf-8",
        )
        images.append(str(image))

    widget = QtWidgets.QWidget()
    widget.filename = images[0]
    widget.image_list = images
    widget.last_open_dir = str(image_dir)
    widget.output_dir = None
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()
    converter.custom_to_yolo.return_value = False
    converter.classes = ["cat", "dog"]

    def write_label(_src, dst, *_args, **_kwargs):
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")
        return False

    converter.custom_to_yolo.side_effect = write_label
    converter.read_json.side_effect = lambda path: json.loads(
        Path(path).read_text(encoding="utf-8")
    )

    with (
        mock.patch.object(
            QtWidgets.QFileDialog,
            "getOpenFileName",
            return_value=(str(tmp_path / "classes.txt"), ""),
        ),
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch.object(
            QtWidgets.QCheckBox,
            "isChecked",
            side_effect=(True, False, False, False, False),
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export.LabelConverter",
            return_value=converter,
        ),
        mock.patch("anylabeling.views.labeling.utils.export.Popup"),
    ):
        export_yolo_annotation(widget, "seg")

    save_path = tmp_path / default_dataset_name()
    for split in ("train", "val", "test", "none"):
        assert (save_path / "images" / split).is_dir()
        assert (save_path / "labels" / split).is_dir()
    assert (save_path / "images" / "train" / "a.png").is_file()
    assert (save_path / "labels" / "train" / "a.txt").is_file()
    assert (save_path / "images" / "val" / "b.png").is_file()
    assert (save_path / "images" / "none" / "c.png").is_file()
    data = yaml.safe_load(
        (save_path / "data.yaml").read_text(encoding="utf-8")
    )
    assert Path(data["path"]) == save_path
    assert data["train"] == "images/train"
    assert data["val"] == "images/val"
    assert data["test"] == "images/test"
    assert data["names"] == {0: "cat", 1: "dog"}
    widget.close()
    app.processEvents()


@pytest.mark.parametrize("mode", ["hbb", "obb", "seg", "pose"])
def test_yolo_export_preserves_nested_directories(tmp_path, mode):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    first_image = image_dir / "first" / "image.png"
    second_image = image_dir / "second" / "image.png"
    for image_file in (first_image, second_image):
        image_file.parent.mkdir(parents=True, exist_ok=True)
        image_file.touch()
        image_file.with_suffix(".json").touch()
    config_file = tmp_path / ("pose.yaml" if mode == "pose" else "classes.txt")
    config_file.write_text(
        "classes:\n  person:\n    - nose\n" if mode == "pose" else "person\n",
        encoding="utf-8",
    )

    widget = QtWidgets.QWidget()
    widget.filename = str(first_image)
    widget.image_list = [str(first_image), str(second_image)]
    widget.last_open_dir = str(image_dir)
    widget.output_dir = None
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()
    converter.custom_to_yolo.return_value = False
    converter.classes = ["person"]
    converter.read_json.return_value = {
        "imageWidth": 100,
        "imageHeight": 100,
        "shapes": [],
    }

    with (
        mock.patch.object(
            QtWidgets.QFileDialog,
            "getOpenFileName",
            return_value=(str(config_file), ""),
        ),
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch.object(
            QtWidgets.QCheckBox, "isChecked", side_effect=(True, False, False, False, False)
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export.LabelConverter",
            return_value=converter,
        ),
        mock.patch("anylabeling.views.labeling.utils.export.Popup"),
    ):
        export_yolo_annotation(widget, mode)

    save_path = tmp_path / default_dataset_name()
    if mode in ("hbb", "obb", "seg"):
        label_root = save_path / "labels" / "none"
        image_root = save_path / "images" / "none"
    else:
        label_root = save_path
        image_root = save_path
    expected_calls = [
        mock.call(
            str(first_image.with_suffix(".json")),
            str(label_root / "first" / "image.txt"),
            mode,
            skip_empty_files=False,
            obb_boundary_policy="keep",
        ),
        mock.call(
            str(second_image.with_suffix(".json")),
            str(label_root / "second" / "image.txt"),
            mode,
            skip_empty_files=False,
            obb_boundary_policy="keep",
        ),
    ]
    assert converter.custom_to_yolo.call_args_list == expected_calls
    assert (label_root / "first").is_dir()
    assert (label_root / "second").is_dir()
    assert (image_root / "first" / "image.png").is_file()
    assert (image_root / "second" / "image.png").is_file()
    if mode in ("hbb", "obb", "seg"):
        assert (save_path / "data.yaml").is_file()
    else:
        assert not (save_path / "data.yaml").exists()
    widget.close()
    app.processEvents()


def test_yolo_export_rejects_conflicting_label_paths(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    first_image = image_dir / "image.jpg"
    second_image = image_dir / "image.png"
    first_image.touch()
    second_image.touch()
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("person\n", encoding="utf-8")

    widget = QtWidgets.QWidget()
    widget.filename = str(first_image)
    widget.image_list = [str(first_image), str(second_image)]
    widget.last_open_dir = str(image_dir)
    widget.output_dir = None
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()

    with (
        mock.patch.object(
            QtWidgets.QFileDialog,
            "getOpenFileName",
            return_value=(str(classes_file), ""),
        ),
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch(
            "anylabeling.views.labeling.utils.export.LabelConverter",
            return_value=converter,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export._show_yolo_export_error"
        ) as show_export_error,
    ):
        export_yolo_annotation(widget, "hbb")

    show_export_error.assert_called_once()
    parent, image_file, error = show_export_error.call_args.args
    assert parent is widget
    assert image_file is None
    assert isinstance(error, ValueError)
    assert str(first_image) in str(error)
    assert str(second_image) in str(error)
    converter.custom_to_yolo.assert_not_called()
    assert not (tmp_path / default_dataset_name()).exists()
    widget.close()
    app.processEvents()


@pytest.mark.parametrize("relative_path", [".", "nested", ".."])
def test_yolo_export_rejects_paths_overlapping_source(tmp_path, relative_path):
    source_root = tmp_path / "images"
    source_root.mkdir()
    save_path = source_root / relative_path

    with pytest.raises(ValueError):
        _validate_yolo_export_path(str(source_root), str(save_path))


def test_yolo_export_accepts_sibling_path(tmp_path):
    source_root = tmp_path / "images"
    source_root.mkdir()

    _validate_yolo_export_path(str(source_root), str(tmp_path / "labels"))


@pytest.mark.parametrize(
    ("error", "guidance"),
    [
        (
            PoseGroupError("Invalid pose group"),
            "Reason: Pose instance grouping is incomplete or mismatched.\n"
            "Please ensure that each instance has one bounding box and that "
            "its bounding box and keypoints use the same numeric group ID.",
        ),
        (
            PoseClassError("Invalid pose class"),
            "Reason: The bounding box label is not defined in the pose "
            "configuration.\nPlease ensure that the bounding box label is "
            "listed under classes in the pose YAML file.",
        ),
        (RuntimeError("Unexpected error"), "Reason: Unexpected error"),
    ],
)
def test_yolo_export_error_dialog_shows_actionable_guidance(
    tmp_path, error, guidance
):
    current_image = tmp_path / "current.png"
    failed_image = tmp_path / "failed.png"
    widget = mock.Mock()
    widget.filename = str(current_image)
    message_box = mock.Mock()

    with mock.patch(
        "anylabeling.views.labeling.utils.export.QtWidgets.QMessageBox",
        return_value=message_box,
    ) as message_box_class:
        _show_yolo_export_error(widget, str(failed_image), error)

    message_box_class.assert_called_once_with(widget)
    message_box.setWindowTitle.assert_called_once_with("Export Failed")
    expected_message = f"Failed on image: {failed_image}"
    if guidance:
        expected_message += f"\n\n{guidance}"
    message_box.setText.assert_called_once_with(expected_message)
    message_box.addButton.assert_called_once_with(
        message_box_class.StandardButton.Ok
    )
    widget.load_file.assert_called_once_with(str(failed_image))


@pytest.mark.parametrize(
    ("checked", "skip_statuses", "expected"),
    [
        (False, (True, False, False), True),
        (True, (False, True, False), True),
        ("failed", (False, False, True), True),
        (False, (False, True, True), False),
        (True, (True, False, True), False),
        ("failed", (True, True, False), False),
        (1, (True, False, False), True),
    ],
)
def test_export_skip_status(tmp_path, checked, skip_statuses, expected):
    import json

    label_file = tmp_path / "image.json"
    label_file.write_text(json.dumps({"checked": checked}), encoding="utf-8")
    assert _skip_export_status(str(label_file), skip_statuses) is expected
    label_file.unlink()
    assert _skip_export_status(str(label_file), skip_statuses) is skip_statuses[0]


def test_export_options_align_in_columns():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(dialog)
    options = _add_export_options(layout)
    dialog.show()
    app.processEvents()
    assert options[0].x() == options[2].x()
    assert options[1].x() == options[3].x()
    assert options[0].y() == options[1].y()
    assert options[2].y() == options[3].y() == options[4].y()
    assert not any(option.isChecked() for option in options)
    dialog.close()


@pytest.mark.parametrize("export_format", ["yolo", "voc"])
def test_export_skips_selected_status_and_image(tmp_path, export_format):
    import json

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    images = [image_dir / "passed.png", image_dir / "failed.png"]
    for image, checked in zip(images, [True, "failed"]):
        image.touch()
        image.with_suffix(".json").write_text(
            json.dumps({"checked": checked}), encoding="utf-8"
        )
    widget = QtWidgets.QWidget()
    widget.filename = str(images[0])
    widget.image_list = list(map(str, images))
    widget.output_dir = None
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()
    converter.custom_to_yolo.return_value = False
    converter.custom_to_voc.return_value = False
    with (
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch.object(
            QtWidgets.QCheckBox, "isChecked",
            side_effect=(True, False, False, False, True),
        ),
        mock.patch.object(
            QtWidgets.QFileDialog, "getOpenFileName", return_value=("classes.txt", "")
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.export.LabelConverter",
            return_value=converter,
        ),
        mock.patch("anylabeling.views.labeling.utils.export.Popup"),
    ):
        if export_format == "yolo":
            export_yolo_annotation(widget, "hbb")
            converter.custom_to_yolo.assert_called_once()
            output_dir = (
                tmp_path / default_dataset_name() / "images" / "none"
            )
        else:
            export_voc_annotation(widget, "hbb")
            converter.custom_to_voc.assert_called_once()
            output_dir = tmp_path / default_dataset_name()
    assert (output_dir / "passed.png").exists()
    assert not (output_dir / "failed.png").exists()
    widget.close()
    app.processEvents()


def test_custom_to_yolo_seg_converts_rectangles_and_polygons(tmp_path):
    converter = LabelConverter(classes=["defect"])
    data = {
        "imageWidth": 100,
        "imageHeight": 100,
        "shapes": [
            {
                "label": "defect",
                "shape_type": "rectangle",
                "points": [[10, 10], [90, 10], [90, 30], [10, 30]],
                "group_id": None,
            },
            {
                "label": "defect",
                "shape_type": "polygon",
                "points": [[0, 0], [10, 0], [10, 10]],
                "group_id": None,
            },
        ],
    }
    output = tmp_path / "seg.txt"

    empty = converter.custom_to_yolo(
        "missing.json", str(output), "seg", data=data
    )

    lines = output.read_text(encoding="utf-8").splitlines()
    assert empty is False
    assert len(lines) == 2
    assert lines[0].split()[0] == "0"
    assert len(lines[0].split()) == 9  # class + 4 points * 2
    assert len(lines[1].split()) == 7  # class + 3 points * 2


def test_dataset_annotation_data_reads_the_database_instead_of_json():
    shapes = [
        {
            "label": "defect",
            "shape_type": "rectangle",
            "points": [[0, 0], [1, 1]],
            "group_id": None,
        }
    ]
    repository = SimpleNamespace(
        find_image=lambda rel: {"id": 7, "width": 64, "height": 32},
        load_annotation=lambda image_id: SimpleNamespace(shapes=shapes),
    )
    host = SimpleNamespace(dataset_repository=repository, dataset_root="/root")

    data = _dataset_annotation_data(host, "/root/image.tif")

    assert data == {
        "imageWidth": 64,
        "imageHeight": 32,
        "shapes": shapes,
    }


def test_dataset_annotation_data_returns_none_without_a_database():
    assert _dataset_annotation_data(SimpleNamespace(), "/root/a.png") is None


def test_export_destination_dialog_validates_the_name_inline(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = ExportDestinationDialog(
        None,
        source_root=str(tmp_path / "images"),
        parent_dir=str(tmp_path),
        dataset_name="",
    )

    dialog.name_edit.setText("bad/name")
    dialog.accept()

    assert dialog.result() != QtWidgets.QDialog.DialogCode.Accepted
    assert "path separators" in dialog.error_label.text()

    dialog.name_edit.setText("dataset_20261207")
    dialog.accept()

    assert dialog.result() == QtWidgets.QDialog.DialogCode.Accepted
    assert dialog.final_path() == str(tmp_path / "dataset_20261207")
    dialog.close()
    app.processEvents()


def test_choosing_an_empty_directory_does_not_ask_to_merge(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    destination = tmp_path / "dataset_20261207"
    destination.mkdir()

    with (
        mock.patch.object(
            ExportDestinationDialog,
            "exec",
            return_value=QtWidgets.QDialog.DialogCode.Accepted,
        ),
        mock.patch(
            "anylabeling.views.labeling.widgets.export_destination_dialog."
            "_ask_existing_directory"
        ) as ask,
    ):
        chosen = choose_export_destination(
            None,
            source_root=str(tmp_path / "images"),
            default_parent=str(tmp_path),
            default_name="dataset_20261207",
        )

    ask.assert_not_called()
    assert chosen[0] == str(destination)
    app.processEvents()


def test_choosing_a_non_empty_directory_asks_to_merge(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    destination = tmp_path / "dataset_20261207"
    destination.mkdir()
    (destination / "old.txt").write_text("x", encoding="utf-8")

    with (
        mock.patch.object(
            ExportDestinationDialog,
            "exec",
            return_value=QtWidgets.QDialog.DialogCode.Accepted,
        ),
        mock.patch(
            "anylabeling.views.labeling.widgets.export_destination_dialog."
            "_ask_existing_directory",
            return_value="merge",
        ) as ask,
    ):
        chosen = choose_export_destination(
            None,
            source_root=str(tmp_path / "images"),
            default_parent=str(tmp_path),
            default_name="dataset_20261207",
        )

    ask.assert_called_once()
    assert chosen[0] == str(destination)
    app.processEvents()


def test_choosing_a_non_empty_directory_can_be_cancelled(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    destination = tmp_path / "dataset_20261207"
    destination.mkdir()
    (destination / "old.txt").write_text("x", encoding="utf-8")

    with (
        mock.patch.object(
            ExportDestinationDialog,
            "exec",
            return_value=QtWidgets.QDialog.DialogCode.Accepted,
        ),
        mock.patch(
            "anylabeling.views.labeling.widgets.export_destination_dialog."
            "_ask_existing_directory",
            return_value="cancel",
        ),
    ):
        assert (
            choose_export_destination(
                None,
                source_root=str(tmp_path / "images"),
                default_parent=str(tmp_path),
                default_name="dataset_20261207",
            )
            is None
        )
    app.processEvents()
