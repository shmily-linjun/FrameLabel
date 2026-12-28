"""Tests for the annotation upload flows (T10 / T29).

T29 Batch 3a removed every JSON sidecar write from ``utils.upload``; YOLO
uploads target the dataset database and are rejected without one.  T10 wired
the remaining formats (VOC/COCO/DOTA/MOT/MMGD/Mask/ODVG/PPOCR/VLM-R1) to
``services.dataset.format_import``: this module pins the UI half (dialog
filters, ``preserve_existing``, summary/refresh, error/cancel paths) with a
mocked importer; ``tests/test_labeling/test_non_yolo_upload_db.py`` runs the
same handlers against real temporary databases and real importers.

The ``_refresh_uploaded_file_items`` helper and the old background
``Upload*Thread`` classes are gone; the database path refreshes through the
file table/statistics hooks instead.
"""

import os
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets

from anylabeling.services.dataset.format_import import FormatImportResult
from anylabeling.views.labeling.utils import upload as upload_module
from anylabeling.views.labeling.utils.qt import new_icon_path
from anylabeling.views.labeling.utils.upload import (
    _class_source_text,
    _dataset_upload_context,
    _format_import_summary,
    upload_coco_annotation,
    upload_dota_annotation,
    upload_mask_annotation,
    upload_mmgd_annotation,
    upload_mot_annotation,
    upload_ppocr_annotation,
    upload_voc_annotation,
    upload_yolo_annotation,
)
from anylabeling.views.labeling.widgets.upload_dialogs import (
    UploadConfirmDialog,
)
from anylabeling.views.labeling.utils.yolo_import import (
    SOURCE_CLASSES,
    SOURCE_DATASET,
    ClassSource,
)

NO_DATASET_MESSAGE = "Open a dataset before importing images."
LABEL_DIR_MISSING = "Label folder does not exist: %s"

#: ``(function name, extra positional arguments)`` for every non-YOLO upload.
NON_YOLO_UPLOADS = (
    ("upload_vlm_r1_ovd_annotation", ()),
    ("upload_ppocr_annotation", ("rec",)),
    ("upload_odvg_annotation", ()),
    ("upload_mmgd_annotation", (128,)),
    ("upload_mot_annotation", (128,)),
    ("upload_mask_annotation", (128,)),
    ("upload_dota_annotation", ()),
    ("upload_coco_annotation", ("rectangle",)),
    ("upload_voc_annotation", ("rectangle",)),
)

#: File-picker based uploads: ``(function, args, import function, mode, title,
#: filter, number of file picks)``.  MOT is the only two-pick flow.
FILE_UPLOAD_CASES = (
    (
        "upload_coco_annotation",
        ("rectangle",),
        "import_coco",
        "rectangle",
        "Select a custom coco annotation file",
        "Attribute Files (*.json);;All Files (*)",
        1,
    ),
    (
        "upload_coco_annotation",
        ("polygon",),
        "import_coco",
        "polygon",
        "Select a custom coco annotation file",
        "Attribute Files (*.json);;All Files (*)",
        1,
    ),
    (
        "upload_coco_annotation",
        ("pose",),
        "import_coco",
        "pose",
        "Select a custom coco annotation file",
        "Attribute Files (*.json);;All Files (*)",
        1,
    ),
    (
        "upload_odvg_annotation",
        (),
        "import_odvg",
        None,
        "Select a specific OD file",
        "OD Files (*.json *.jsonl);;All Files (*)",
        1,
    ),
    (
        "upload_ppocr_annotation",
        ("rec",),
        "import_ppocr",
        "rec",
        "Select a custom annotation file (Label.txt)",
        "Attribute Files (*.txt);;All Files (*)",
        1,
    ),
    (
        "upload_ppocr_annotation",
        ("kie",),
        "import_ppocr",
        "kie",
        "Select a custom annotation file (ppocr_kie.json)",
        "Attribute Files (*.json);;All Files (*)",
        1,
    ),
    (
        "upload_vlm_r1_ovd_annotation",
        (),
        "import_vlm_r1",
        None,
        "Select a custom vlm_r1_ovd annotation file",
        "Attribute Files (*.jsonl);;All Files (*)",
        1,
    ),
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


# -- T10: non-YOLO uploads go to the dataset database ---------------------
@pytest.mark.parametrize(
    ("function_name", "args"), NON_YOLO_UPLOADS
)
def test_non_yolo_uploads_require_a_dataset_without_writing_json(
    tmp_path, function_name, args
):
    """Without a dataset every format warns and writes nothing (no sidecar)."""

    legacy_label = tmp_path / "image.json"
    legacy_label.write_text('{"shapes": [{"label": "legacy"}]}', encoding="utf-8")
    legacy_before = legacy_label.read_bytes()

    host = mock.Mock()
    host.tr.side_effect = lambda text: text
    host.dataset_repository = None
    host.dataset_root = None

    with (
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "choose_open_file") as chooser,
        mock.patch.object(upload_module, "UploadFolderDialog") as folder,
        mock.patch.object(upload_module, "UploadConfirmDialog") as confirm,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        getattr(upload_module, function_name)(host, *args)

    popup.assert_called_once()
    assert popup.call_args.args[0] == NO_DATASET_MESSAGE
    popup.return_value.show_popup.assert_called_once()
    chooser.assert_not_called()
    folder.assert_not_called()
    confirm.assert_not_called()
    assert format_import.mock_calls == []
    host.load_file.assert_not_called()
    assert legacy_label.read_bytes() == legacy_before
    assert sorted(tmp_path.rglob("*.json")) == [legacy_label]


@pytest.mark.parametrize(
    ("repository", "dataset_root"),
    [(None, None), ("repo", None), ("repo", "")],
)
def test_dataset_upload_context_requires_repository_and_root(
    qt_app, repository, dataset_root
):
    host = mock.Mock()
    host.tr.side_effect = lambda text: text
    host.dataset_repository = repository
    host.dataset_root = dataset_root

    with mock.patch.object(upload_module, "Popup") as popup:
        assert _dataset_upload_context(host) is None

    popup.assert_called_once()
    assert popup.call_args.args[0] == NO_DATASET_MESSAGE
    popup.return_value.show_popup.assert_called_once()


def test_dataset_upload_context_returns_the_open_dataset(qt_app):
    repository = mock.Mock()
    host = mock.Mock()
    host.dataset_repository = repository
    host.dataset_root = "D:/data/dataset"

    assert _dataset_upload_context(host) == (repository, "D:/data/dataset")


@pytest.mark.parametrize(
    (
        "function_name",
        "args",
        "import_name",
        "mode",
        "title",
        "file_filter",
        "pick_count",
    ),
    FILE_UPLOAD_CASES,
)
def test_file_uploads_call_dataset_importers(
    tmp_path,
    qt_app,
    function_name,
    args,
    import_name,
    mode,
    title,
    file_filter,
    pick_count,
):
    widget = make_db_widget(tmp_path)
    input_file = str(tmp_path / "annotation-input.dat")
    result = FormatImportResult(
        written=[(widget.filename, 2)],
        unmatched=["/data/unmatched.png"],
        no_annotation=["/data/empty.png"],
        failed=[],
    )
    importer = mock.Mock(return_value=result)
    confirm = mock.Mock()
    confirm.ask_annotations.return_value = True
    confirm.preserve_existing = False

    with (
        mock.patch.object(
            upload_module, "choose_open_file", return_value=input_file
        ) as chooser,
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ) as confirm_cls,
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        setattr(format_import, import_name, importer)
        getattr(upload_module, function_name)(widget, *args)

    chooser.assert_called_once()
    assert chooser.call_args.args[1] == title
    assert chooser.call_args.args[3] == file_filter
    confirm_cls.assert_called_once_with(widget)
    confirm.ask_annotations.assert_called_once_with(
        False, preserve_option=True
    )
    expected = [widget.dataset_repository, widget.dataset_root, input_file]
    if mode is not None:
        expected.append(mode)
    importer.assert_called_once_with(*expected, preserve_existing=False)
    assert_file_upload_summary(widget, popup, result)
    assert not list(tmp_path.rglob("*.json"))


def test_mot_upload_passes_classes_and_gt_files(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("person\n", encoding="utf-8")
    gt_file = tmp_path / "gt.txt"
    gt_file.write_text("1,1,10,10,20,20,1,0,1\n", encoding="utf-8")
    result = FormatImportResult(written=[(widget.filename, 1)])
    importer = mock.Mock(return_value=result)
    confirm = mock.Mock()
    confirm.ask_annotations.return_value = True
    confirm.preserve_existing = True

    with (
        mock.patch.object(
            upload_module,
            "choose_open_file",
            side_effect=[str(classes_file), str(gt_file)],
        ) as chooser,
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ),
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        format_import.import_mot = importer
        upload_mot_annotation(widget, 128)

    assert chooser.call_count == 2
    assert chooser.call_args_list[0].args[3] == (
        "Classes Files (*.txt);;All Files (*)"
    )
    assert chooser.call_args_list[1].args[3] == (
        "Gt Files (*.txt);;All Files (*)"
    )
    confirm.ask_annotations.assert_called_once_with(
        False, preserve_option=True
    )
    importer.assert_called_once_with(
        widget.dataset_repository,
        widget.dataset_root,
        str(classes_file),
        str(gt_file),
        preserve_existing=True,
    )
    assert_file_upload_summary(widget, popup, result)


def test_mot_upload_cancelling_gt_picker_does_nothing(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("person\n", encoding="utf-8")

    with (
        mock.patch.object(
            upload_module,
            "choose_open_file",
            side_effect=[str(classes_file), ""],
        ),
        mock.patch.object(upload_module, "UploadConfirmDialog") as confirm,
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        upload_mot_annotation(widget, 128)

    confirm.assert_not_called()
    popup.assert_not_called()
    assert format_import.mock_calls == []
    widget.files.invalidate_label_manager.assert_not_called()
    widget.load_file.assert_not_called()


@pytest.mark.parametrize("mode", ["rectangle", "polygon"])
def test_voc_upload_uses_folder_dialog_and_importer(
    tmp_path, qt_app, mode
):
    widget = make_db_widget(tmp_path)
    label_dir = tmp_path / "Annotations"
    label_dir.mkdir()
    folder = folder_dialog(label_dir, preserve=True)
    confirm = confirm_dialog(True)
    result = FormatImportResult(written=[(widget.filename, 2)])
    importer = mock.Mock(return_value=result)

    with (
        mock.patch.object(
            upload_module, "UploadFolderDialog", return_value=folder
        ) as folder_cls,
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ),
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        format_import.import_voc = importer
        upload_voc_annotation(widget, mode)

    assert folder_cls.call_args.kwargs["preserve_option"] is True
    assert folder_cls.call_args.kwargs["initial_path"] == str(tmp_path)
    confirm.ask_annotations.assert_called_once_with(True)
    importer.assert_called_once_with(
        widget.dataset_repository,
        widget.dataset_root,
        str(label_dir),
        mode,
        preserve_existing=True,
    )
    assert_file_upload_summary(widget, popup, result)


def test_dota_upload_uses_folder_dialog_and_importer(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    label_dir = tmp_path / "labels"
    label_dir.mkdir()
    folder = folder_dialog(label_dir, preserve=False)
    confirm = confirm_dialog(True)
    result = FormatImportResult(written=[(widget.filename, 1)])
    importer = mock.Mock(return_value=result)

    with (
        mock.patch.object(
            upload_module, "UploadFolderDialog", return_value=folder
        ) as folder_cls,
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ),
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        format_import.import_dota = importer
        upload_dota_annotation(widget)

    assert folder_cls.call_args.kwargs["preserve_option"] is True
    confirm.ask_annotations.assert_called_once_with(False)
    importer.assert_called_once_with(
        widget.dataset_repository,
        widget.dataset_root,
        str(label_dir),
        preserve_existing=False,
    )
    assert_file_upload_summary(widget, popup, result)


def test_mask_upload_picks_color_map_then_folder(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    color_map_file = tmp_path / "color_map.json"
    color_map_file.write_text('{"colors": {"person": [255, 0, 0]}}', encoding="utf-8")
    label_dir = tmp_path / "mask_labels"
    label_dir.mkdir()
    folder = folder_dialog(label_dir, preserve=True)
    confirm = confirm_dialog(True)
    result = FormatImportResult(written=[(widget.filename, 1)])
    importer = mock.Mock(return_value=result)

    with (
        mock.patch.object(
            upload_module,
            "choose_open_file",
            return_value=str(color_map_file),
        ) as chooser,
        mock.patch.object(
            upload_module, "UploadFolderDialog", return_value=folder
        ),
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ),
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        format_import.import_mask = importer
        upload_mask_annotation(widget, 128)

    assert chooser.call_args.args[1] == "Select a specific color_map file"
    assert chooser.call_args.args[3] == (
        "Attribute Files (*.json);;All Files (*)"
    )
    confirm.ask_annotations.assert_called_once_with(True)
    importer.assert_called_once_with(
        widget.dataset_repository,
        widget.dataset_root,
        str(color_map_file),
        str(label_dir),
        preserve_existing=True,
    )
    assert_file_upload_summary(widget, popup, result)


def test_mmgd_upload_keeps_category_threshold_controls(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("person\ncar\n", encoding="utf-8")
    label_dir = tmp_path / "mmgd_labels"
    label_dir.mkdir()
    folder = folder_dialog(label_dir, preserve=False)
    confirm = confirm_dialog(True)
    result = FormatImportResult(written=[(widget.filename, 1)])
    importer = mock.Mock(return_value=result)
    section = mock.Mock()
    section.selected.return_value = [("person", 0.5), ("car", 0.2)]

    with (
        mock.patch.object(
            upload_module,
            "choose_open_file",
            return_value=str(classes_file),
        ),
        mock.patch.object(
            upload_module, "UploadCategorySection", return_value=section
        ) as section_cls,
        mock.patch.object(
            upload_module, "UploadFolderDialog", return_value=folder
        ) as folder_cls,
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ),
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        format_import.import_mmgd = importer
        upload_mmgd_annotation(widget, 128)

    section_cls.assert_called_once_with(["person", "car"])
    assert folder_cls.call_args.kwargs["preserve_option"] is True
    # The category/threshold widget is placed inside the folder dialog body.
    builder = folder_cls.call_args.kwargs["extra_builder"]
    holder = mock.Mock()
    builder(holder)
    holder.body.addWidget.assert_called_once_with(section)
    confirm.ask_annotations.assert_called_once_with(False)
    importer.assert_called_once_with(
        widget.dataset_repository,
        widget.dataset_root,
        str(classes_file),
        str(label_dir),
        ["person", "car"],
        {"person": 0.5, "car": 0.2},
        preserve_existing=False,
    )
    assert_file_upload_summary(widget, popup, result)


def test_mmgd_upload_requires_a_selected_category(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("person\n", encoding="utf-8")
    label_dir = tmp_path / "mmgd_labels"
    label_dir.mkdir()
    folder = folder_dialog(label_dir, preserve=False)
    section = mock.Mock()
    section.selected.return_value = []

    with (
        mock.patch.object(
            upload_module,
            "choose_open_file",
            return_value=str(classes_file),
        ),
        mock.patch.object(
            upload_module, "UploadCategorySection", return_value=section
        ),
        mock.patch.object(
            upload_module, "UploadFolderDialog", return_value=folder
        ),
        mock.patch.object(upload_module, "UploadConfirmDialog") as confirm,
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        upload_mmgd_annotation(widget, 128)

    popup.assert_called_once()
    assert popup.call_args.args[0] == "Please select at least one category!"
    confirm.assert_not_called()
    assert format_import.mock_calls == []
    widget.files.invalidate_label_manager.assert_not_called()
    widget.load_file.assert_not_called()


def test_mmgd_upload_reports_unreadable_or_empty_classes(
    tmp_path, qt_app
):
    widget = make_db_widget(tmp_path)
    missing = tmp_path / "missing.txt"
    empty = tmp_path / "empty.txt"
    empty.write_text("\n\n", encoding="utf-8")

    with mock.patch.object(upload_module, "Popup") as popup:
        popup.reset_mock()
        with mock.patch.object(
            upload_module, "choose_open_file", return_value=str(missing)
        ):
            upload_mmgd_annotation(widget, 128)
        assert "Error reading classes file:" in popup.call_args.args[0]

        popup.reset_mock()
        with mock.patch.object(
            upload_module, "choose_open_file", return_value=str(empty)
        ):
            upload_mmgd_annotation(widget, 128)
        assert popup.call_args.args[0] == (
            "No class names found in: %s" % empty
        )


def test_file_upload_preserve_existing_is_passed_to_importer(
    tmp_path, qt_app
):
    widget = make_db_widget(tmp_path)
    cov = FormatImportResult(written=[(widget.filename, 1)])
    importer = mock.Mock(return_value=cov)
    confirm = confirm_dialog(True, preserve=True)

    with (
        mock.patch.object(
            upload_module, "choose_open_file", return_value="coco.json"
        ),
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ),
        mock.patch.object(upload_module, "Popup"),
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        format_import.import_coco = importer
        upload_coco_annotation(widget, "rectangle")

    confirm.ask_annotations.assert_called_once_with(
        False, preserve_option=True
    )
    importer.assert_called_once_with(
        widget.dataset_repository,
        widget.dataset_root,
        "coco.json",
        "rectangle",
        preserve_existing=True,
    )


def test_folder_upload_checks_the_annotation_folder_exists(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    missing = tmp_path / "missing-labels"
    folder = folder_dialog(missing, preserve=False)

    with (
        mock.patch.object(
            upload_module, "UploadFolderDialog", return_value=folder
        ),
        mock.patch.object(upload_module, "UploadConfirmDialog") as confirm,
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        upload_voc_annotation(widget, "rectangle")

    popup.assert_called_once()
    assert popup.call_args.args[0] == LABEL_DIR_MISSING % missing
    confirm.assert_not_called()
    assert format_import.mock_calls == []
    widget.files.invalidate_label_manager.assert_not_called()
    widget.load_file.assert_not_called()


@pytest.mark.parametrize(
    (
        "function_name",
        "args",
        "import_name",
        "mode",
        "title",
        "file_filter",
        "pick_count",
    ),
    FILE_UPLOAD_CASES,
)
def test_file_upload_cancel_has_no_side_effects(
    tmp_path,
    qt_app,
    function_name,
    args,
    import_name,
    mode,
    title,
    file_filter,
    pick_count,
):
    widget = make_db_widget(tmp_path)
    picks = [str(tmp_path / f"pick-{index}.dat") for index in range(pick_count)]
    confirm = confirm_dialog(False)

    with (
        mock.patch.object(
            upload_module, "choose_open_file", side_effect=picks
        ),
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ),
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        setattr(format_import, import_name, mock.Mock())
        getattr(upload_module, function_name)(widget, *args)

    popup.assert_not_called()
    assert format_import.mock_calls == []
    widget.files.invalidate_label_manager.assert_not_called()
    widget._refresh_statistics_if_visible.assert_not_called()
    widget.load_file.assert_not_called()
    assert not list(tmp_path.rglob("*.json"))


@pytest.mark.parametrize(
    ("function_name", "args", "import_name", "color_map"),
    [
        ("upload_voc_annotation", ("rectangle",), "import_voc", False),
        ("upload_dota_annotation", (), "import_dota", False),
        ("upload_mask_annotation", (128,), "import_mask", True),
    ],
)
def test_folder_upload_cancel_has_no_side_effects(
    tmp_path, qt_app, function_name, args, import_name, color_map
):
    widget = make_db_widget(tmp_path)
    folder = mock.Mock()
    folder.exec.return_value = QtWidgets.QDialog.DialogCode.Rejected
    folder.preserve_existing = True
    color_map_file = tmp_path / "color_map.json"
    color_map_file.write_text("{}", encoding="utf-8")

    with (
        mock.patch.object(
            upload_module,
            "choose_open_file",
            return_value=str(color_map_file),
        ) as chooser,
        mock.patch.object(
            upload_module, "UploadFolderDialog", return_value=folder
        ),
        mock.patch.object(upload_module, "UploadConfirmDialog") as confirm,
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        setattr(format_import, import_name, mock.Mock())
        getattr(upload_module, function_name)(widget, *args)

    if not color_map:
        chooser.assert_not_called()
    confirm.assert_not_called()
    popup.assert_not_called()
    assert format_import.mock_calls == []
    widget.files.invalidate_label_manager.assert_not_called()
    widget.load_file.assert_not_called()


def test_mmgd_upload_cancel_has_no_side_effects(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    classes_file = tmp_path / "classes.txt"
    classes_file.write_text("person\n", encoding="utf-8")

    # Cancelling the classes picker.
    with (
        mock.patch.object(upload_module, "choose_open_file", return_value=""),
        mock.patch.object(upload_module, "UploadFolderDialog") as folder,
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        upload_mmgd_annotation(widget, 128)
    folder.assert_not_called()
    popup.assert_not_called()
    assert format_import.mock_calls == []

    # Cancelling the folder dialog.
    folder_dialog_mock = mock.Mock()
    folder_dialog_mock.exec.return_value = QtWidgets.QDialog.DialogCode.Rejected
    section = mock.Mock()
    with (
        mock.patch.object(
            upload_module,
            "choose_open_file",
            return_value=str(classes_file),
        ),
        mock.patch.object(
            upload_module, "UploadCategorySection", return_value=section
        ),
        mock.patch.object(
            upload_module, "UploadFolderDialog", return_value=folder_dialog_mock
        ),
        mock.patch.object(upload_module, "UploadConfirmDialog") as confirm,
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        upload_mmgd_annotation(widget, 128)
    section.selected.assert_not_called()
    confirm.assert_not_called()
    popup.assert_not_called()
    assert format_import.mock_calls == []
    widget.files.invalidate_label_manager.assert_not_called()
    widget.load_file.assert_not_called()


def test_coco_upload_exception_is_reported_and_logged(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    confirm = confirm_dialog(True)

    with (
        mock.patch.object(
            upload_module, "choose_open_file", return_value="coco.json"
        ),
        mock.patch.object(
            upload_module, "UploadConfirmDialog", return_value=confirm
        ),
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "format_import") as format_import,
        mock.patch.object(upload_module.logger, "error") as log_error,
    ):
        format_import.import_coco = mock.Mock(
            side_effect=RuntimeError("broken annotations")
        )
        upload_coco_annotation(widget, "rectangle")

    popup.assert_called_once()
    assert popup.call_args.args[0] == (
        "Error occurred while uploading annotations: broken annotations"
    )
    assert popup.call_args.kwargs["icon"] == new_icon_path("error", "svg")
    log_error.assert_called_once()
    widget.files.invalidate_label_manager.assert_not_called()
    widget._refresh_statistics_if_visible.assert_not_called()
    widget.load_file.assert_not_called()


def test_ppocr_rejects_an_unknown_mode(tmp_path, qt_app):
    widget = make_db_widget(tmp_path)
    with (
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module, "choose_open_file") as chooser,
        mock.patch.object(upload_module, "format_import") as format_import,
    ):
        upload_ppocr_annotation(widget, "v4")

    chooser.assert_not_called()
    popup.assert_called_once()
    assert "unsupported PPOCR mode" in popup.call_args.args[0]
    assert format_import.mock_calls == []
    widget.load_file.assert_not_called()


def test_format_import_summary_reports_counts_errors_and_refreshes(qt_app):
    written = [("/data/images/a.jpg", 2), ("/data/images/b.jpg", 3)]
    failed = [
        ("bad.json", "boom"),
        ("two.json", "second"),
        ("three.json", "third"),
        ("four.json", "fourth"),
        ("five.json", "fifth"),
        ("six.json", "sixth"),
    ]
    result = FormatImportResult(
        written=written,
        unmatched=["/data/u1", "/data/u2"],
        no_annotation=["/data/n1"],
        failed=failed,
    )
    host = mock.Mock()
    host.tr.side_effect = lambda text: text
    host.files = mock.Mock()
    row = object()
    host.files.row_of.return_value = row
    host.filename = "/data/images/a.jpg"

    with (
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module.logger, "warning") as warning,
    ):
        _format_import_summary(host, result, title="COCO")

    host.files.row_of.assert_any_call("/data/images/a.jpg")
    assert host.files.apply_row_state.call_args_list == [
        mock.call(row, 2),
        mock.call(row, 3),
    ]
    host.files.invalidate_label_manager.assert_called_once()
    host._refresh_statistics_if_visible.assert_called_once()
    host.load_file.assert_called_once_with("/data/images/a.jpg")
    text = popup.call_args.args[0]
    lines = text.splitlines()
    assert lines[:4] == [
        "Uploaded: 2 images, 5 objects.",
        "Skipped (not in the dataset): 2 images.",
        "Skipped (no matching annotation): 1 images.",
        "Failed: 6 images.",
    ]
    assert lines[4] == ""
    assert lines[5] == "First errors:"
    assert lines[6:11] == [
        "bad.json: boom",
        "two.json: second",
        "three.json: third",
        "four.json: fourth",
        "five.json: fifth",
    ]
    assert len(lines) == 11
    assert popup.call_args.kwargs["icon"] == new_icon_path(
        "copy-green", "svg"
    )
    warning.assert_called_once()
    assert warning.call_args.args[2] == failed
    popup.return_value.show_popup.assert_called_once()


def test_format_import_summary_reports_an_empty_result(qt_app):
    result = FormatImportResult()
    host = mock.Mock()
    host.tr.side_effect = lambda text: text
    host.files = mock.Mock()
    host.filename = ""

    with (
        mock.patch.object(upload_module, "Popup") as popup,
        mock.patch.object(upload_module.logger, "warning") as warning,
    ):
        _format_import_summary(host, result, title="VOC")

    text = popup.call_args.args[0]
    assert text.splitlines() == [
        "Uploaded: 0 images, 0 objects.",
        "Skipped (not in the dataset): 0 images.",
        "Skipped (no matching annotation): 0 images.",
        "Failed: 0 images.",
    ]
    assert popup.call_args.kwargs["icon"] == new_icon_path("error", "svg")
    warning.assert_not_called()
    host.files.invalidate_label_manager.assert_called_once()
    host.load_file.assert_not_called()


def test_refresh_after_dataset_upload_without_a_current_image(qt_app):
    """Non-YOLO imports do not require a current image to refresh."""

    result = FormatImportResult(written=[("/data/images/a.jpg", 1)])
    host = mock.Mock()
    host.tr.side_effect = lambda text: text
    host.files = mock.Mock()
    host.filename = ""

    with mock.patch.object(upload_module, "Popup"):
        _format_import_summary(host, result, title="VOC")

    host.files.invalidate_label_manager.assert_called_once()
    host._refresh_statistics_if_visible.assert_called_once()
    host.load_file.assert_not_called()


def test_removed_json_upload_helpers_are_gone():
    """T29 Batch 3a / T10 deleted the JSON helpers and refusal hook."""
    for name in (
        "_refresh_uploaded_file_items",
        "_refresh_after_annotation_upload",
        "_read_existing_shapes",
        "_merge_existing_shapes",
        "_reject_dataset_mode_upload",
        "UploadPPOCRThread",
        "UploadOdvgThread",
        "UploadMotThread",
        "UploadCocoThread",
    ):
        assert not hasattr(upload_module, name), name


def test_upload_confirm_dialog_preserve_option_checkbox(qt_app):
    """File uploads get an unchecked merge switch, defaulting to replace."""

    dialog = UploadConfirmDialog()
    try:
        with mock.patch.object(
            QtWidgets.QMessageBox,
            "exec",
            return_value=QtWidgets.QMessageBox.StandardButton.Ok,
        ):
            accepted = dialog.ask_annotations(False, preserve_option=True)
        assert accepted is True
        assert dialog.checkBox() is not None
        assert dialog.checkBox().isChecked() is False
        assert dialog.preserve_existing is False
        assert dialog.text() == "Current annotation will be lost"

        dialog.checkBox().setChecked(True)
        assert dialog.preserve_existing is True
        assert dialog.text() == (
            "New annotations will be merged with existing ones"
        )
        assert dialog.informativeText() == (
            "You are going to add new annotations to this task. "
            "Existing annotations will be preserved. Continue?"
        )

        dialog.checkBox().setChecked(False)
        assert dialog.preserve_existing is False
        assert dialog.text() == "Current annotation will be lost"
        assert dialog.informativeText() == (
            "You are going to upload new annotations to this task. "
            "Continue?"
        )
    finally:
        dialog.deleteLater()
        qt_app.processEvents()


def test_upload_confirm_dialog_preserve_option_can_start_checked(qt_app):
    dialog = UploadConfirmDialog()
    try:
        with mock.patch.object(
            QtWidgets.QMessageBox,
            "exec",
            return_value=QtWidgets.QMessageBox.StandardButton.Ok,
        ):
            assert dialog.ask_annotations(True, preserve_option=True) is True
        assert dialog.checkBox().isChecked() is True
        assert dialog.preserve_existing is True
        assert dialog.text() == (
            "New annotations will be merged with existing ones"
        )
    finally:
        dialog.deleteLater()
        qt_app.processEvents()


def test_upload_confirm_dialog_legacy_calls_are_unchanged(qt_app):
    """Existing ``ask_annotations(preserve)`` calls keep their UI."""

    dialog = UploadConfirmDialog()
    try:
        with mock.patch.object(
            QtWidgets.QMessageBox,
            "exec",
            return_value=QtWidgets.QMessageBox.StandardButton.Ok,
        ):
            assert dialog.ask_annotations(False) is True
        assert dialog.checkBox() is None
        assert dialog.preserve_existing is False
        assert dialog.text() == "Current annotation will be lost"
        assert dialog.informativeText() == (
            "You are going to upload new annotations to this task. "
            "Continue?"
        )
    finally:
        dialog.deleteLater()
        qt_app.processEvents()

    merge_dialog = UploadConfirmDialog()
    try:
        with mock.patch.object(
            QtWidgets.QMessageBox,
            "exec",
            return_value=QtWidgets.QMessageBox.StandardButton.Ok,
        ):
            assert merge_dialog.ask_annotations(True) is True
        assert merge_dialog.checkBox() is None
        assert merge_dialog.preserve_existing is True
        assert merge_dialog.text() == (
            "New annotations will be merged with existing ones"
        )
        assert merge_dialog.informativeText() == (
            "You are going to add new annotations to this task. "
            "Existing annotations will be preserved. Continue?"
        )
    finally:
        merge_dialog.deleteLater()
        qt_app.processEvents()


# -- helpers --------------------------------------------------------------
@pytest.fixture()
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
    app.processEvents()


def assert_file_upload_summary(widget, popup, result):
    """Common assertions for a successful non-YOLO upload."""

    popup.assert_called_once()
    text = popup.call_args.args[0]
    lines = text.splitlines()
    assert lines[0] == "Uploaded: %d images, %d objects." % (
        result.written_count,
        result.object_count,
    )
    assert lines[1] == "Skipped (not in the dataset): %d images." % (
        result.unmatched_count,
    )
    assert lines[2] == "Skipped (no matching annotation): %d images." % (
        result.no_annotation_count,
    )
    assert lines[3] == "Failed: %d images." % result.failed_count
    assert popup.call_args.kwargs["icon"] == new_icon_path(
        "copy-green", "svg"
    )
    popup.return_value.show_popup.assert_called_once()
    widget.files.invalidate_label_manager.assert_called_once()
    widget._refresh_statistics_if_visible.assert_called_once()
    widget.load_file.assert_called_once_with(widget.filename)


def folder_dialog(label_dir, *, preserve):
    dialog = mock.Mock()
    dialog.exec.return_value = QtWidgets.QDialog.DialogCode.Accepted
    dialog.folder.return_value = str(label_dir)
    dialog.preserve_existing = preserve
    return dialog


def confirm_dialog(accepted, *, preserve=False):
    dialog = mock.Mock()
    dialog.ask_annotations.return_value = accepted
    dialog.preserve_existing = preserve
    return dialog


def make_db_widget(tmp_path, image_file=None):
    image_file = image_file or (tmp_path / "images" / "a.jpg")
    widget = make_widget(image_file)
    widget.dataset_repository = mock.Mock(name="repository")
    widget.dataset_root = str(tmp_path)
    widget.files = mock.Mock(name="files")
    widget.files.row_of.return_value = None
    return widget


def make_widget(image_file):
    widget = QtWidgets.QWidget()
    widget.filename = str(image_file)
    widget.output_dir = None
    widget.dataset_repository = None
    widget.dataset_root = None
    widget.may_continue = mock.Mock(return_value=True)
    widget.load_file = mock.Mock()
    widget._refresh_statistics_if_visible = mock.Mock()
    widget.unique_label_list = mock.Mock()
    widget.unique_label_list.find_items_by_label.return_value = [mock.Mock()]
    widget.file_list_widget = QtWidgets.QListWidget()
    widget.label_manager_widget = None
    return widget
