"""Tests for the annotation upload flows after T29 Batch 3a.

Batch 3a removed every JSON sidecar write from ``utils.upload``: YOLO uploads
must target the dataset database and are rejected without one, and the
non-YOLO formats (which have no database importer yet) always show the
documented refusal popup instead of writing ``<image>.json``.  The
``_refresh_uploaded_file_items`` helper is gone; the database path refreshes
through the file table/statistics hooks instead.
"""

import os
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets

from anylabeling.views.labeling.utils import upload as upload_module
from anylabeling.views.labeling.utils.upload import (
    _class_source_text,
    _reject_dataset_mode_upload,
    upload_yolo_annotation,
)
from anylabeling.views.labeling.utils.yolo_import import (
    SOURCE_CLASSES,
    SOURCE_DATASET,
    ClassSource,
)

NO_DATASET_MESSAGE = "Open a dataset before importing images."
UNSUPPORTED_DB_MESSAGE = (
    "This annotation format cannot be imported into a dataset yet.\n"
    "Dataset import currently supports YOLO detection, segmentation, "
    "OBB and pose uploads only."
)

#: ``(function name, extra positional arguments)`` for every non-YOLO upload.
NON_YOLO_UPLOADS = (
    ("upload_vlm_r1_ovd_annotation", ()),
    ("upload_ppocr_annotation", ("v4",)),
    ("upload_odvg_annotation", ()),
    ("upload_mmgd_annotation", (128,)),
    ("upload_mot_annotation", (128,)),
    ("upload_mask_annotation", (128,)),
    ("upload_dota_annotation", ()),
    ("upload_coco_annotation", ("detect",)),
    ("upload_voc_annotation", ("detect",)),
)


def test_class_source_text_formats_in_chinese():
    """Regression: the zh_CN template must survive ``%`` formatting.

    fork.49 shipped ``类别：来自 %s 的 %d 个`` for ``Classes: %d from %s``,
    which raised ``TypeError`` as soon as the upload dialog was opened.
    """

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    translator = QtCore.QTranslator()
    translations = (
        Path(__file__).resolve().parents[2]
        / "anylabeling/resources/translations/zh_CN.qm"
    )
    assert translator.load(str(translations))
    app.installTranslator(translator)
    try:
        widget = QtWidgets.QWidget()
        picked = ClassSource(
            ("face", "person"), SOURCE_CLASSES, "D:/data/classes.txt"
        )
        text = _class_source_text(widget, picked)
        assert "2" in text
        assert "classes.txt" in text

        dataset = ClassSource(("face",), SOURCE_DATASET)
        dataset_text = _class_source_text(widget, dataset)
        assert "1" in dataset_text

        widget.close()
        app.processEvents()
    finally:
        app.removeTranslator(translator)


@pytest.mark.parametrize(
    ("mode", "converter_method"),
    [
        ("hbb", "yolo_to_custom"),
        ("obb", "yolo_obb_to_custom"),
        ("seg", "yolo_to_custom"),
        ("pose", "yolo_pose_to_custom"),
    ],
)
def test_yolo_upload_writes_database_for_every_format(
    tmp_path, mode, converter_method
):
    """All four YOLO formats go through ``store_annotation`` and write no JSON."""

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images" / "train"
    label_dir = tmp_path / "labels" / "train"
    image_dir.mkdir(parents=True)
    label_dir.mkdir(parents=True)
    image_file = image_dir / "image.jpg"
    image_file.touch()
    (label_dir / "image.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )
    config_file = tmp_path / ("pose.yaml" if mode == "pose" else "classes.txt")
    config_file.write_text(
        "classes:\n  person:\n    - nose\n" if mode == "pose" else "person\n",
        encoding="utf-8",
    )

    widget = make_widget(image_file)
    widget.dataset_repository = mock.Mock()
    widget.dataset_root = str(tmp_path)

    converter = mock.Mock()
    converter.classes = ["person"]
    converter.pose_classes = {"person": ["nose"]}
    payload = {"shapes": [{"label": "person", "points": [[0, 0]]}]}
    getattr(converter, converter_method).return_value = payload

    with (
        mock.patch.object(
            QtWidgets.QFileDialog,
            "getOpenFileName",
            return_value=(str(config_file), ""),
        ),
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch.object(
            QtWidgets.QLineEdit, "text", return_value=str(label_dir)
        ),
        mock.patch.object(
            QtWidgets.QCheckBox, "isChecked", return_value=False
        ),
        mock.patch.object(
            QtWidgets.QMessageBox,
            "exec",
            return_value=QtWidgets.QMessageBox.StandardButton.Ok,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.upload.LabelConverter",
            return_value=converter,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.upload.store_annotation",
            return_value=("written", 1, ""),
        ) as store,
        mock.patch("anylabeling.views.labeling.utils.upload.Popup"),
    ):
        upload_yolo_annotation(widget, mode, 128)

    store.assert_called_once()
    call = getattr(converter, converter_method).call_args
    assert call.kwargs["write"] is False
    assert call.kwargs["output_file"] is None
    # The labels landed in the database: no sidecar may be created anywhere.
    assert not list(tmp_path.rglob("*.json"))
    widget.load_file.assert_called_once_with(str(image_file))
    widget.file_list_widget.close()
    widget.close()
    app.processEvents()


def test_yolo_upload_writes_database_instead_of_json(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images" / "train"
    label_dir = tmp_path / "labels" / "train"
    image_dir.mkdir(parents=True)
    label_dir.mkdir(parents=True)
    image_file = image_dir / "image.jpg"
    image_file.touch()
    (label_dir / "image.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )
    (tmp_path / "classes.txt").write_text("person\n", encoding="utf-8")

    widget = make_widget(image_file)
    widget.dataset_repository = mock.Mock()
    widget.dataset_root = str(tmp_path)

    converter = mock.Mock()
    converter.classes = ["person"]
    converter.yolo_to_custom.return_value = {"shapes": [{"label": "person"}]}

    with (
        mock.patch.object(QtWidgets.QDialog, "exec", return_value=1),
        mock.patch.object(
            QtWidgets.QLineEdit, "text", return_value=str(label_dir)
        ),
        mock.patch.object(
            QtWidgets.QCheckBox, "isChecked", return_value=False
        ),
        mock.patch.object(
            QtWidgets.QMessageBox,
            "exec",
            return_value=QtWidgets.QMessageBox.StandardButton.Ok,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.upload.LabelConverter",
            return_value=converter,
        ),
        mock.patch(
            "anylabeling.views.labeling.utils.upload.store_annotation",
            return_value=("written", 1, ""),
        ) as store,
        mock.patch("anylabeling.views.labeling.utils.upload.Popup"),
    ):
        upload_yolo_annotation(widget, "seg", 128)

    store.assert_called_once()
    assert converter.yolo_to_custom.call_args.kwargs["write"] is False
    assert not (image_dir / "image.json").exists()
    widget.load_file.assert_called_once_with(str(image_file))
    widget.file_list_widget.close()
    widget.close()
    app.processEvents()


@pytest.mark.parametrize("mode", ["hbb", "obb", "seg", "pose"])
def test_yolo_upload_rejects_without_dataset_database(tmp_path, mode):
    """YOLO upload must not fall back to JSON without a dataset database."""

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    image_dir = tmp_path / "images" / "train"
    image_dir.mkdir(parents=True)
    image_file = image_dir / "image.jpg"
    image_file.touch()
    legacy_label = image_dir / "image.json"
    legacy_label.write_text('{"shapes": [{"label": "legacy"}]}', encoding="utf-8")
    legacy_before = legacy_label.read_bytes()

    widget = make_widget(image_file)
    widget.dataset_repository = None
    widget.dataset_root = None

    with (
        mock.patch("anylabeling.views.labeling.utils.upload.Popup") as popup,
        mock.patch(
            "anylabeling.views.labeling.utils.upload.LabelConverter"
        ) as converter,
        mock.patch(
            "anylabeling.views.labeling.utils.upload.store_annotation"
        ) as store,
    ):
        upload_yolo_annotation(widget, mode, 128)

    popup.assert_called_once()
    assert popup.call_args.args[0] == NO_DATASET_MESSAGE
    converter.assert_not_called()
    store.assert_not_called()
    widget.load_file.assert_not_called()
    # The legacy sidecar is neither read nor rewritten.
    assert legacy_label.read_bytes() == legacy_before
    assert sorted(tmp_path.rglob("*.json")) == [legacy_label]
    widget.file_list_widget.close()
    widget.close()
    app.processEvents()


@pytest.mark.parametrize(
    ("function_name", "args"), NON_YOLO_UPLOADS
)
@pytest.mark.parametrize("has_database", [False, True])
def test_non_yolo_uploads_reject_without_writing_json(
    tmp_path, function_name, args, has_database
):
    """Every former JSON upload only shows the refusal popup (no sidecars)."""

    legacy_label = tmp_path / "image.json"
    legacy_label.write_text('{"shapes": [{"label": "legacy"}]}', encoding="utf-8")
    legacy_before = legacy_label.read_bytes()

    host = mock.Mock()
    host.tr.side_effect = lambda text: text
    host.dataset_repository = mock.Mock() if has_database else None

    with mock.patch("anylabeling.views.labeling.utils.upload.Popup") as popup:
        getattr(upload_module, function_name)(host, *args)

    popup.assert_called_once()
    expected = UNSUPPORTED_DB_MESSAGE if has_database else NO_DATASET_MESSAGE
    assert popup.call_args.args[0] == expected
    assert popup.return_value.show_popup.call_count == 1
    host.load_file.assert_not_called()
    assert legacy_label.read_bytes() == legacy_before
    assert sorted(tmp_path.rglob("*.json")) == [legacy_label]


def test_yolo_upload_rejects_unsupported_format_in_dataset_mode():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    widget = mock.Mock()
    widget.tr.side_effect = lambda text: text
    widget.dataset_repository = mock.Mock()
    with mock.patch("anylabeling.views.labeling.utils.upload.Popup") as popup:
        assert _reject_dataset_mode_upload(widget) is True
        popup.assert_called_once()
        assert popup.call_args.args[0] == UNSUPPORTED_DB_MESSAGE
    app.processEvents()


def test_removed_json_upload_helpers_are_gone():
    """T29 Batch 3a deleted the JSON upload/refresh helpers."""
    for name in (
        "_refresh_uploaded_file_items",
        "_refresh_after_annotation_upload",
        "_read_existing_shapes",
        "_merge_existing_shapes",
        "UploadPPOCRThread",
        "UploadOdvgThread",
        "UploadMotThread",
        "UploadCocoThread",
    ):
        assert not hasattr(upload_module, name), name


def make_widget(image_file):
    widget = QtWidgets.QWidget()
    widget.filename = str(image_file)
    widget.output_dir = None
    widget.dataset_repository = None
    widget.dataset_root = None
    widget.may_continue = mock.Mock(return_value=True)
    widget.load_file = mock.Mock()
    widget._refresh_statistics_if_visible = mock.Mock()
    widget._label_file_checked = mock.Mock(return_value=False)
    widget._set_file_item_checked = mock.Mock()
    widget.unique_label_list = mock.Mock()
    widget.unique_label_list.find_items_by_label.return_value = [mock.Mock()]
    widget.file_list_widget = QtWidgets.QListWidget()
    widget.label_manager_widget = None
    return widget
