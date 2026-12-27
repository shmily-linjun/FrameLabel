import json
import os
from types import SimpleNamespace
from unittest import mock
from pathlib import Path

import yaml

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtWidgets

from anylabeling.views.labeling.utils.export import (
    _add_export_options,
    _dataset_annotation_data,
    _export_mask_files,
    _get_yolo_export_files,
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


class FakeRepository:
    """In-memory dataset repository stand-in driven by annotation entries.

    Entry keys are dataset-relative paths (``images/a.png``); values carry the
    row fields read by the exporter (``width``/``height``/``split``) and the
    annotation fields (``shapes``/``tags``/``extra``/``editor``/
    ``modified_at``).  This keeps the export tests independent of the JSON
    sidecar workflow removed in T29 Batch 4.
    """

    def __init__(self, entries=None, categories=()):
        self.entries = {
            rel_path: {"id": index + 1, **dict(entry)}
            for index, (rel_path, entry) in enumerate((entries or {}).items())
        }
        self.categories = list(categories)

    def find_image(self, rel_path):
        entry = self.entries.get(rel_path)
        if entry is None:
            return None
        return {
            "id": int(entry.get("id", 0)),
            "rel_path": rel_path,
            "width": entry.get("width", 0),
            "height": entry.get("height", 0),
            "split": entry.get("split", "none"),
        }

    def load_annotation(self, image_id):
        for entry in self.entries.values():
            if int(entry.get("id", 0)) != int(image_id):
                continue
            return SimpleNamespace(
                shapes=list(entry.get("shapes", [])),
                tags=list(entry.get("tags", [])),
                extra=dict(entry.get("extra", {})),
                editor=entry.get("editor", ""),
                modified_at=entry.get("modified_at", ""),
            )
        raise KeyError(image_id)

    def category_counts(self):
        return [{"name": name} for name in self.categories]

    def non_enabled_category_counts(self):
        return []


def db_rel(image, root):
    """Return the dataset-relative POSIX path used as a repository key."""
    return os.path.relpath(str(image), str(root)).replace(os.sep, "/")


def attach_dataset(widget, root, entries, categories=()):
    widget.dataset_repository = FakeRepository(entries, categories)
    widget.dataset_root = str(root)
    return widget


def _rectangle(label="defect"):
    return {
        "label": label,
        "shape_type": "rectangle",
        "points": [[10, 10], [90, 10], [90, 30], [10, 30]],
        "group_id": None,
    }


@pytest.mark.parametrize(
    ("include_null_images", "expected"),
    [
        (False, False),
        (True, True),
    ],
)
def test_export_mask_files_handles_images_without_labels(
    tmp_path, include_null_images, expected
):
    image_file = tmp_path / "image.png"
    image_file.touch()
    converter = mock.Mock()
    progress_dialog = mock.Mock()

    _export_mask_files(
        converter,
        [str(image_file)],
        str(tmp_path / "masks"),
        {"type": "grayscale", "colors": {}},
        include_null_images=include_null_images,
        annotations={},
        progress_dialog=progress_dialog,
    )

    assert converter.custom_image_to_empty_mask.called is expected
    converter.custom_to_mask.assert_not_called()


def test_export_mask_files_uses_database_annotations(tmp_path):
    image_file = tmp_path / "image.png"
    image_file.touch()
    sidecar = image_file.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "imageWidth": 8,
                "imageHeight": 8,
                "shapes": [_rectangle("stale")],
            }
        ),
        encoding="utf-8",
    )
    data = {
        "imagePath": "image.png",
        "imageWidth": 8,
        "imageHeight": 8,
        "shapes": [_rectangle("database")],
    }
    mapping_table = {"type": "grayscale", "colors": {"database": 1}}
    converter = mock.Mock()
    progress_dialog = mock.Mock()

    _export_mask_files(
        converter,
        [str(image_file)],
        str(tmp_path / "masks"),
        mapping_table,
        include_null_images=False,
        annotations={os.path.abspath(image_file): data},
        progress_dialog=progress_dialog,
    )

    converter.custom_to_mask.assert_called_once_with(
        "",
        str(tmp_path / "masks" / "image.png"),
        mapping_table,
        data=data,
    )
    converter.custom_image_to_empty_mask.assert_not_called()
    converter.read_json.assert_not_called()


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
        str(tmp_path / "masks"),
        {"type": "grayscale", "colors": {}},
        include_null_images=True,
        annotations={},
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

    widget = attach_dataset(
        QtWidgets.QWidget(),
        tmp_path,
        {
            db_rel(image_file, tmp_path): {
                "width": 10,
                "height": 10,
            }
        },
    )
    widget.filename = str(image_file)
    widget.image_list = [str(image_file)]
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

    widget = attach_dataset(
        QtWidgets.QWidget(),
        tmp_path,
        {
            db_rel(current_image, tmp_path): {"width": 10, "height": 10},
            db_rel(failed_image, tmp_path): {"width": 10, "height": 10},
        },
    )
    widget.filename = str(current_image)
    widget.image_list = [str(failed_image)]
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


def test_yolo_split_reads_database_and_ignores_sidecar(tmp_path):
    image = tmp_path / "images" / "a.png"
    image.parent.mkdir()
    image.touch()
    label = image.with_suffix(".json")
    label.write_text('{"split": "train"}', encoding="utf-8")
    host = SimpleNamespace(
        dataset_root=str(tmp_path),
        dataset_repository=FakeRepository(
            {db_rel(image, tmp_path): {"split": "val", "width": 10, "height": 10}}
        ),
    )

    assert _yolo_split_for_image(host, str(image)) == "val"

    host.dataset_repository = FakeRepository({})
    assert _yolo_split_for_image(host, str(image)) == "none"


def test_yolo_seg_export_uses_split_directories_and_data_yaml(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    images = []
    entries = {}
    splits = ("train", "val", "none")
    for name, split in zip(("a.png", "b.png", "c.png"), splits):
        image = image_dir / name
        image.touch()
        # The stale sidecar claims split "test"; only the database row counts.
        image.with_suffix(".json").write_text(
            json.dumps({"split": "test", "shapes": [_rectangle("stale")]}),
            encoding="utf-8",
        )
        images.append(str(image))
        entries[db_rel(image, tmp_path)] = {
            "width": 100,
            "height": 100,
            "split": split,
            "shapes": [],
        }

    widget = attach_dataset(QtWidgets.QWidget(), tmp_path, entries)
    widget.filename = images[0]
    widget.image_list = images
    widget.last_open_dir = str(image_dir)
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()
    converter.custom_to_yolo.return_value = False
    converter.classes = ["cat", "dog"]

    def write_label(_src, dst, *_args, **_kwargs):
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")
        return False

    converter.custom_to_yolo.side_effect = write_label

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
            side_effect=(True, False),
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
    entries = {}
    for image_file in (first_image, second_image):
        image_file.parent.mkdir(parents=True, exist_ok=True)
        image_file.touch()
        image_file.with_suffix(".json").write_text(
            json.dumps({"shapes": [_rectangle("stale")]}), encoding="utf-8"
        )
        entries[db_rel(image_file, tmp_path)] = {
            "width": 100,
            "height": 100,
            "shapes": [],
        }
    config_file = tmp_path / ("pose.yaml" if mode == "pose" else "classes.txt")
    config_file.write_text(
        "classes:\n  person:\n    - nose\n" if mode == "pose" else "person\n",
        encoding="utf-8",
    )

    widget = attach_dataset(QtWidgets.QWidget(), tmp_path, entries)
    widget.filename = str(first_image)
    widget.image_list = [str(first_image), str(second_image)]
    widget.last_open_dir = str(image_dir)
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()
    converter.custom_to_yolo.return_value = False
    converter.classes = ["person"]

    with (
        mock.patch.object(
            QtWidgets.QFileDialog,
            "getOpenFileName",
            return_value=(str(config_file), ""),
        ),
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch.object(
            QtWidgets.QCheckBox, "isChecked", side_effect=(True, False)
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
    expected_data = {
        "imagePath": "image.png",
        "imageWidth": 100,
        "imageHeight": 100,
        "shapes": [],
    }
    expected_calls = [
        mock.call(
            "",
            str(label_root / "first" / "image.txt"),
            mode,
            skip_empty_files=False,
            obb_boundary_policy="keep",
            data=expected_data,
        ),
        mock.call(
            "",
            str(label_root / "second" / "image.txt"),
            mode,
            skip_empty_files=False,
            obb_boundary_policy="keep",
            data=expected_data,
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

    widget = attach_dataset(
        QtWidgets.QWidget(),
        tmp_path,
        {
            db_rel(first_image, tmp_path): {"width": 10, "height": 10},
            db_rel(second_image, tmp_path): {"width": 10, "height": 10},
        },
    )
    widget.filename = str(first_image)
    widget.image_list = [str(first_image), str(second_image)]
    widget.last_open_dir = str(image_dir)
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


def test_export_options_contain_only_save_and_skip_empty():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(dialog)
    options = _add_export_options(layout)
    dialog.show()
    app.processEvents()
    assert [option.text() for option in options] == [
        "Save with images?",
        "Skip empty labels?",
    ]
    assert options[0].y() == options[1].y()
    assert options[0].x() < options[1].x()
    assert not any(option.isChecked() for option in options)
    assert not any("checked" in option.text().lower() for option in options)
    dialog.close()


@pytest.mark.parametrize("export_format", ["yolo", "voc"])
def test_export_ignores_sidecar_checked_status_and_uses_db_rows(
    tmp_path, export_format
):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    images = [image_dir / "a.png", image_dir / "b.png"]
    entries = {}
    for image in images:
        image.touch()
        image.with_suffix(".json").write_text(
            json.dumps(
                {"checked": False, "shapes": [_rectangle("stale")]}
            ),
            encoding="utf-8",
        )
        entries[db_rel(image, tmp_path)] = {
            "width": 100,
            "height": 100,
            "shapes": [_rectangle("database")],
        }
    widget = attach_dataset(QtWidgets.QWidget(), tmp_path, entries)
    widget.filename = str(images[0])
    widget.image_list = list(map(str, images))
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()
    converter.custom_to_yolo.return_value = False
    converter.custom_to_voc.return_value = False
    with (
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch.object(
            QtWidgets.QCheckBox, "isChecked",
            side_effect=(True, False),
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
            calls = converter.custom_to_yolo.call_args_list
            output_dir = (
                tmp_path / default_dataset_name() / "images" / "none"
            )
        else:
            export_voc_annotation(widget, "hbb")
            calls = converter.custom_to_voc.call_args_list
            output_dir = tmp_path / default_dataset_name()
    assert len(calls) == 2
    assert [
        call.kwargs["data"]["shapes"][0]["label"] for call in calls
    ] == ["database", "database"]
    assert (output_dir / "a.png").exists()
    assert (output_dir / "b.png").exists()
    widget.close()
    app.processEvents()


@pytest.mark.parametrize("export_format", ["yolo", "voc"])
def test_export_entry_requires_open_dataset(tmp_path, export_format):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    image = image_dir / "a.png"
    image.touch()
    sidecar = image.with_suffix(".json")
    sidecar.write_text(
        json.dumps({"shapes": [_rectangle("stale")]}), encoding="utf-8"
    )
    before = sidecar.read_bytes()

    widget = QtWidgets.QWidget()
    widget.filename = str(image)
    widget.image_list = [str(image)]
    widget.may_continue = mock.Mock(return_value=True)
    converter = mock.Mock()

    with (
        mock.patch(
            "anylabeling.views.labeling.utils.export.Popup"
        ) as popup,
        mock.patch(
            "anylabeling.views.labeling.utils.export.choose_export_destination"
        ) as choose,
        mock.patch(
            "anylabeling.views.labeling.utils.export.LabelConverter",
            return_value=converter,
        ),
    ):
        if export_format == "yolo":
            export_yolo_annotation(widget, "hbb")
        else:
            export_voc_annotation(widget, "hbb")

    assert popup.call_args.args[0] == "Open a dataset before opening images."
    choose.assert_not_called()
    converter.custom_to_yolo.assert_not_called()
    converter.custom_to_voc.assert_not_called()
    assert sidecar.read_bytes() == before
    assert list(image_dir.glob("*.json")) == [sidecar]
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
        "imagePath": "image.tif",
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
