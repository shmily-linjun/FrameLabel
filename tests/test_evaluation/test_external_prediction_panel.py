"""UI/integration tests for external prediction CSV evaluation (T30)."""

import copy
import hashlib
import os
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.evaluation import external_predictions
from anylabeling.services.evaluation import snapshot as snapshot_module
from anylabeling.services.evaluation.external_predictions import (
    ExternalPredictionCancelled,
    external_csv_key,
    is_external_run,
    prepare_external_csv,
)
from anylabeling.services.evaluation.store import EvaluationStore
from anylabeling.views.labeling import (
    external_prediction_controller as controller_module,
)
from anylabeling.views.labeling.file_list.constants import FILE_COL_INFERENCE
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.widgets import evaluation_panel as panel_module
from anylabeling.views.labeling.widgets.external_prediction_import_dialog import (
    ExternalPredictionImportDialog,
)
from anylabeling.views.mainwindow import MainWindow

DETECT_CSV = (
    "image,label,confidence,x1,y1,x2,y2\n"
    "img.png,bolt,0.9,4,4,24,24\n"
    "img.png,ghost,0.8,30,30,50,50\n"
    "img2.png,bolt,0.7,5,5,20,20\n"
)

MODEL_METRICS = {
    "task": "detect",
    "overall": {
        "mAP50": 0.5,
        "mAP50_95": 0.25,
        "precision": 1.0,
        "recall": 0.5,
        "f1": 0.667,
        "tp": 1,
        "fp": 0,
        "fn": 1,
        "image_tn": 1,
        "match_iou": 0.5,
    },
    "per_class": {
        "bolt": {
            "gt": 2,
            "predictions": 1,
            "tp": 1,
            "fp": 0,
            "fn": 1,
            "precision": 1.0,
            "recall": 0.5,
            "f1": 0.667,
            "ap50": 0.5,
        }
    },
    "timing": {
        "total_ms": 1500.0,
        "model_load_ms": 100.0,
        "mean_ms": 750.0,
    },
    "notes": [],
}


@pytest.fixture
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    return app


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_config, "_work_directory", str(tmp_path))
    config_file = tmp_path / "config.yaml"
    config_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(app_config, "current_config_file", str(config_file))
    settings_class = QtCore.QSettings
    monkeypatch.setattr(
        QtCore,
        "QSettings",
        lambda *args: settings_class(
            str(tmp_path / "settings.ini"), settings_class.Format.IniFormat
        ),
    )
    main_window = MainWindow(app, config=copy.deepcopy(load_template_config()))
    main_window.resize(1400, 900)
    main_window.show()
    app.processEvents()
    yield main_window
    view = main_window.labeling_widget.view
    if getattr(view, "evaluation_panel", None) is not None:
        view.evaluation_panel.shutdown()
    view.dirty = False
    main_window.close()
    app.removeEventFilter(view)
    main_window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _rect_shape(label="bolt", score=0.9):
    shape = Shape(label=label, shape_type="rectangle", score=score)
    shape.points = [
        QtCore.QPointF(4, 4),
        QtCore.QPointF(24, 4),
        QtCore.QPointF(24, 24),
        QtCore.QPointF(4, 24),
    ]
    shape.close()
    return shape


def _build_dataset(root):
    """Create a two-image dataset: img.png has one GT box, img2.png none."""

    root.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), (128, 128, 128)).save(root / "img.png")
    Image.new("RGB", (64, 64), (128, 128, 128)).save(root / "img2.png")
    database = DatasetDatabase.create(root / "xanylabeling.db", name="demo")
    try:
        repository = DatasetRepository(database)
        image1 = repository.add_image("img.png", width=64, height=64)
        image2 = repository.add_image("img2.png", width=64, height=64)
        repository.save_annotation(
            image1,
            ImageAnnotation(
                shapes=[_rect_shape(score=None).to_dict()], flags={}
            ),
            editor="tester",
            modified_at="2026-12-21T00:00:00Z",
        )
        repository.save_annotation(
            image2,
            ImageAnnotation(shapes=[], flags={}),
            editor="tester",
            modified_at="2026-12-21T00:00:00Z",
        )
        repository.ensure_category("bolt")
    finally:
        database.close()
    return image1, image2


def _write_csv(path, text, encoding="utf-8"):
    path.write_bytes(text.encode(encoding))


def _add_image_row(root, rel_path="img3.png", width=64, height=64):
    Image.new("RGB", (width, height), (128, 128, 128)).save(root / rel_path)
    database = DatasetDatabase.open(root / "xanylabeling.db")
    try:
        repository = DatasetRepository(database)
        return repository.add_image(
            rel_path, width=width, height=height
        )
    finally:
        database.close()


def _dialog_inputs(root):
    database = DatasetDatabase.open(root / "xanylabeling.db")
    try:
        repository = DatasetRepository(database)
        active = repository.image_summaries()
        categories = [
            str(row["name"])
            for row in repository.list_categories()
            if row.get("name")
        ]
    finally:
        database.close()
    return active, categories


def _wait_until(predicate, timeout_ms=15000):
    app = QtWidgets.QApplication.instance()
    elapsed = QtCore.QElapsedTimer()
    elapsed.start()
    while elapsed.elapsed() < timeout_ms:
        if app is not None:
            app.processEvents()
        if predicate():
            return True
        QTest.qWait(5)
    if app is not None:
        app.processEvents()
    return bool(predicate())


def _click_csv_import(app, panel):
    """Click the CSV import button and auto-accept the modal dialog."""

    captured = {}

    def accept_dialog():
        dialog = QtWidgets.QApplication.activeModalWidget()
        if dialog is None:
            return
        captured["plan"] = getattr(dialog, "plan", None)
        captured["summary"] = dialog.summary_view.toPlainText()
        captured["task"] = dialog.task_combo.currentData()
        captured["dialog"] = dialog
        dialog.accept()

    QtCore.QTimer.singleShot(0, accept_dialog)
    panel.csv_import_button.click()
    return captured


def _add_model(view, name="fake_eval", display_name="Fake Eval"):
    manager = view.auto_labeling_widget.model_manager
    cfg = {
        "name": name,
        "type": "yolo11",
        "is_custom_model": True,
        "display_name": display_name,
        "model_path": "fake.onnx",
        "classes": ["bolt"],
        "config_file": f"{name}.yaml",
    }
    manager.model_configs.append(cfg)
    view.evaluation_panel._add_model_to_dataset_list(cfg)
    manager.model_configs_changed.emit(manager.model_configs)


def _snapshot_for(view):
    repository = view.dataset_repository
    annotations = {}
    rows = []
    for row in repository.image_summaries():
        image_id = int(row["id"])
        annotation = repository.load_annotation(image_id)
        annotations[image_id] = {
            "shapes": annotation.shapes,
            "flags": annotation.flags,
        }
        rows.append(
            {
                "id": image_id,
                "updated_at": "",
                "object_count": len(annotation.shapes),
            }
        )
    return snapshot_module.snapshot_hash(rows, annotations)


def _prepare_plan(view, root, csv_path, task="detect"):
    repository = view.dataset_repository
    active = repository.image_summaries()
    categories = [
        str(row["name"])
        for row in repository.list_categories()
        if row.get("name")
    ]
    target_ids = [int(row["id"]) for row in active]
    return prepare_external_csv(
        csv_path,
        task=task,
        encoding="auto",
        dataset_root=str(root),
        active_images=active,
        target_image_ids=target_ids,
        category_names=categories,
    )


def _inference_texts(view):
    texts = {}
    for row in range(view.files.table.rowCount()):
        path = view.files.path_at(row)
        texts[Path(path).name] = view.files.table.item(
            row, FILE_COL_INFERENCE
        ).text()
    return texts


# -- dialog ----------------------------------------------------------------
def test_import_dialog_previews_counts_and_task_mismatch(qapp, tmp_path):
    root = tmp_path / "dataset"
    _build_dataset(root)
    active, categories = _dialog_inputs(root)
    target_ids = [int(row["id"]) for row in active]
    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)

    dialog = ExternalPredictionImportDialog(
        csv_path,
        dataset_root=str(root),
        active_images=active,
        target_image_ids=target_ids,
        category_names=categories,
    )
    try:
        assert dialog.task_combo.currentData() == "detect"
        assert dialog.encoding_combo.currentData() == "auto"
        assert dialog.plan is not None
        assert dialog.confirm_button.isEnabled()
        assert dialog.confirm_button.text() == "Import and Evaluate"
        summary = dialog.summary_view.toPlainText()
        assert "Rows: 3 total, 3 valid, 0 skipped" in summary
        assert (
            "Target images: 2 | With predictions: 2 | "
            "Without predictions: 0"
        ) in summary
        assert "Unknown labels: 1" in summary
        assert "Outside scope rows: 0" in summary
        assert "Missing confidence: 0" in summary
        assert "Predictions: 3" in summary
        assert "mAP: available" in summary
        assert "Columns: image, label, confidence, x1, y1, x2, y2" in summary
        assert dialog.error_label.isHidden()
        # Previewing a plan never writes to the dataset database.
        database = DatasetDatabase.open(root / "xanylabeling.db")
        try:
            assert EvaluationStore(database).list_runs() == []
        finally:
            database.close()

        # Selecting the wrong task is a structural error: no plan, confirm off.
        dialog.task_combo.setCurrentIndex(
            dialog.task_combo.findData("segment")
        )
        assert dialog.plan is None
        assert not dialog.confirm_button.isEnabled()
        assert dialog.error_label.text()
        assert not dialog.error_label.isHidden()
        assert dialog.summary_view.toPlainText() == ""

        dialog.task_combo.setCurrentIndex(
            dialog.task_combo.findData("detect")
        )
        assert dialog.plan is not None
        assert dialog.confirm_button.isEnabled()
        dialog.accept()
        assert (
            dialog.result()
            == QtWidgets.QDialog.DialogCode.Accepted
        )
    finally:
        dialog.deleteLater()


def test_import_dialog_structural_error_and_empty_scope(
    qapp, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    _build_dataset(root)
    active, categories = _dialog_inputs(root)
    target_ids = [int(row["id"]) for row in active]

    bad_csv = tmp_path / "bad.csv"
    _write_csv(
        bad_csv,
        "image,confidence,x1,y1,x2,y2\nimg.png,0.9,4,4,24,24\n",
    )
    dialog = ExternalPredictionImportDialog(
        bad_csv,
        dataset_root=str(root),
        active_images=active,
        target_image_ids=target_ids,
        category_names=categories,
    )
    try:
        assert dialog.plan is None
        assert not dialog.confirm_button.isEnabled()
        assert dialog.error_label.text()
        assert not dialog.error_label.isHidden()
        dialog.accept()
        assert (
            dialog.result()
            != QtWidgets.QDialog.DialogCode.Accepted
        )
    finally:
        dialog.deleteLater()

    # No target images in the current scope: clear message, no confirmation.
    no_scope = ExternalPredictionImportDialog(
        bad_csv,
        dataset_root=str(root),
        active_images=active,
        target_image_ids=[],
        category_names=categories,
    )
    try:
        assert no_scope.plan is None
        assert not no_scope.confirm_button.isEnabled()
        assert "scope" in no_scope.error_label.text().lower()
        no_scope.accept()
        assert (
            no_scope.result()
            != QtWidgets.QDialog.DialogCode.Accepted
        )
    finally:
        no_scope.deleteLater()


def test_import_dialog_requires_confirmation_for_zero_predictions(
    qapp, tmp_path, monkeypatch
):
    root = tmp_path / "dataset"
    _build_dataset(root)
    active, categories = _dialog_inputs(root)
    target_ids = [int(row["id"]) for row in active]
    csv_path = tmp_path / "header_only.csv"
    _write_csv(csv_path, "image,label,confidence,x1,y1,x2,y2\n")

    dialog = ExternalPredictionImportDialog(
        csv_path,
        dataset_root=str(root),
        active_images=active,
        target_image_ids=target_ids,
        category_names=categories,
    )
    answers = [QtWidgets.QMessageBox.StandardButton.No]
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *args, **kwargs: answers[0],
    )
    try:
        assert dialog.plan is not None
        assert dialog.confirm_button.isEnabled()
        assert (
            dialog.confirm_button.text() == "Evaluate with 0 predictions"
        )
        assert "Predictions: 0" in dialog.summary_view.toPlainText()
        dialog.accept()
        assert (
            dialog.result()
            != QtWidgets.QDialog.DialogCode.Accepted
        )
        answers[0] = QtWidgets.QMessageBox.StandardButton.Yes
        dialog.accept()
        assert (
            dialog.result()
            == QtWidgets.QDialog.DialogCode.Accepted
        )
    finally:
        dialog.deleteLater()


def test_import_dialog_reports_skipped_rows_and_issues(qapp, tmp_path):
    root = tmp_path / "dataset"
    _build_dataset(root)
    active, categories = _dialog_inputs(root)
    target_ids = [int(row["id"]) for row in active]
    csv_path = tmp_path / "skipped.csv"
    _write_csv(
        csv_path,
        "image,label,confidence,x1,y1,x2,y2,object_id\n"
        "img.png,bolt,0.9,4,4,24,24,1\n"
        "img.png,bolt,0.8,10,10,5,5,2\n",
    )
    dialog = ExternalPredictionImportDialog(
        csv_path,
        dataset_root=str(root),
        active_images=active,
        target_image_ids=target_ids,
        category_names=categories,
    )
    try:
        assert dialog.plan is not None
        assert dialog.confirm_button.isEnabled()
        summary = dialog.summary_view.toPlainText()
        assert "Rows: 2 total, 1 valid, 1 skipped" in summary
        assert "Issues (first 1 of 1 shown):" in summary
        assert "Line 3 [" in summary
        assert "Unknown labels: 0" in summary
        assert "Ignored extra columns: object_id" in summary
        assert dialog.plan.extra_columns == ("object_id",)
    finally:
        dialog.deleteLater()


def test_import_dialog_gb18030_auto_fallback_and_manual_encoding(
    qapp, tmp_path
):
    root = tmp_path / "dataset"
    _build_dataset(root)
    active, _categories = _dialog_inputs(root)
    target_ids = [int(row["id"]) for row in active]
    csv_path = tmp_path / "gbk.csv"
    _write_csv(
        csv_path,
        "image,label,confidence,x1,y1,x2,y2\n"
        "img.png,螺栓,0.9,4,4,24,24\n",
        encoding="gb18030",
    )
    dialog = ExternalPredictionImportDialog(
        csv_path,
        dataset_root=str(root),
        active_images=active,
        target_image_ids=target_ids,
        category_names=["螺栓"],
    )
    try:
        assert dialog.plan is not None
        summary = dialog.summary_view.toPlainText()
        assert "Encoding: GB18030" in summary
        assert "Unknown labels: 0" in summary

        dialog.encoding_combo.setCurrentIndex(
            dialog.encoding_combo.findData("utf-8-sig")
        )
        assert dialog.plan is None
        assert not dialog.confirm_button.isEnabled()
        assert dialog.error_label.text()

        dialog.encoding_combo.setCurrentIndex(
            dialog.encoding_combo.findData("gb18030")
        )
        assert dialog.plan is not None
        assert dialog.confirm_button.isEnabled()
    finally:
        dialog.deleteLater()


# -- panel integration -----------------------------------------------------
def test_external_csv_import_source_controls_and_summary(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "ext_dataset"
    image1, _image2 = _build_dataset(root)
    view.import_image_folder(str(root))
    app.processEvents()

    panel = view.evaluation_panel
    assert panel.store is not None
    assert panel.model_combo.findData("fake_eval") < 0  # no custom models
    assert panel.csv_import_button.isEnabled()
    assert not panel.csv_import_button.icon().isNull()
    assert (
        panel.csv_import_button.toolButtonStyle()
        == QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly
    )
    assert (
        panel.csv_import_button.width()
        == panel.csv_import_button.height()
        == panel.import_button.height()
    )

    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)
    monkeypatch.setattr(
        panel_module, "choose_open_file", lambda *a, **k: str(csv_path)
    )
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("all"))

    captured = _click_csv_import(app, panel)
    assert captured, "the CSV import dialog was not shown"
    assert captured["task"] == "detect"
    assert captured["plan"] is not None
    assert "Rows: 3 total, 3 valid, 0 skipped" in captured["summary"]
    assert (
        "Target images: 2 | With predictions: 2 | "
        "Without predictions: 0"
    ) in captured["summary"]
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()

    sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    key = external_csv_key("detect", sha256)
    assert key in panel._external_sources
    assert key not in panel._model_configs
    assert panel.model_combo.currentData() == key
    assert panel.model_combo.currentText() == (
        f"CSV · preds.csv [{sha256[:8]}]"
    )
    assert panel._window is None  # importing never opens the comparison window
    run = panel._active_run
    assert run is not None
    assert is_external_run(run)
    assert run["model_key"] == key
    assert run["model_type"] == external_predictions.EXTERNAL_CSV_MODEL_TYPE
    assert run["model_path"] == str(csv_path)
    assert run["snapshot_hash"] == _snapshot_for(view)

    # External source is read-only: confidence/run/use disabled, view actions on.
    assert not panel.conf_spin.isEnabled()
    assert not panel.run_button.isEnabled()
    assert not panel.use_button.isEnabled()
    assert not panel.cancel_button.isEnabled()
    assert panel.compare_button.isEnabled()
    assert panel.copy_button.isEnabled()
    assert panel.csv_import_button.isEnabled()
    assert panel.model_combo.isEnabled()
    assert panel.overlay_button.isEnabled()

    # Summary: P/R/F1 + counts work; timing and mAP use the shared logic.
    assert panel.metrics_labels["images"].text() == "2"
    assert panel.metrics_labels["map50"].text() == "1.000"
    assert panel.metrics_labels["map5095"].text() == "1.000"
    assert panel.metrics_labels["prf"].text() == "0.333 / 1.000 / 0.500"
    assert panel.metrics_labels["counts"].text() == "1 / 2 / 0 / 0"
    assert panel.metrics_labels["time_mean"].text() == "—"
    assert panel.metrics_labels["time_total"].text() == "—"
    assert panel.metrics_labels["classes"].text() == "2"

    # Overlay and the "Inference" column show the external predictions.
    current_id = view.dataset_image_id
    expected_labels = (
        {"bolt", "ghost"} if current_id == image1 else {"bolt"}
    )
    assert {
        shape.label for shape in view.canvas.evaluation_shapes
    } == expected_labels
    assert all(
        not shape.selected for shape in view.canvas.evaluation_shapes
    )
    assert _inference_texts(view) == {"img.png": "2", "img2.png": "1"}

    # Guards: Run does not start model inference; Use for Auto is refused.
    panel.run_evaluation()
    assert "Import a prediction CSV" in panel.status_label.text()
    assert panel._worker is None
    panel.use_for_auto_labeling()
    assert "External CSV" in panel.status_label.text()
    app.processEvents()
    assert panel._worker is None
    assert panel.store.latest_completed_run("fake_eval") is None
    assert len(panel.store.list_runs(status="completed")) == 1

    # A model-library change must keep the external source and selection.
    _add_model(view)
    app.processEvents()
    assert key in panel._external_sources
    assert panel.model_combo.currentData() == key
    assert panel.model_combo.findData("fake_eval") >= 0
    # Model sources come first, external CSV sources after them.
    assert panel.model_combo.findData("fake_eval") < panel.model_combo.findData(
        key
    )
    assert not panel.conf_spin.isEnabled()
    assert not panel.run_button.isEnabled()

    # Switching back to a model restores the model controls and summary.
    panel.model_combo.setCurrentIndex(
        panel.model_combo.findData("fake_eval")
    )
    app.processEvents()
    assert not panel._is_external_selected()
    assert panel.conf_spin.isEnabled()
    assert panel.run_button.isEnabled()
    assert panel.use_button.isEnabled()
    assert not panel.cancel_button.isEnabled()
    assert panel.copy_button.isEnabled() is False
    assert panel.metrics_labels["counts"].text() == "—"
    assert panel.metrics_labels["time_total"].text() == "—"

    # Selecting the external source again reloads its latest run.
    panel.model_combo.setCurrentIndex(panel.model_combo.findData(key))
    app.processEvents()
    assert panel._is_external_selected()
    assert not panel.conf_spin.isEnabled()
    assert not panel.run_button.isEnabled()
    assert panel.metrics_labels["counts"].text() == "1 / 2 / 0 / 0"
    assert panel.metrics_labels["time_total"].text() == "—"


def test_external_csv_without_confidence_shows_dashes_for_map(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "noconf_dataset"
    _build_dataset(root)
    view.import_image_folder(str(root))
    app.processEvents()
    panel = view.evaluation_panel

    csv_path = tmp_path / "noconf.csv"
    _write_csv(
        csv_path,
        "image,label,x1,y1,x2,y2\n"
        "img.png,bolt,4,4,24,24\n",
    )
    monkeypatch.setattr(
        panel_module, "choose_open_file", lambda *a, **k: str(csv_path)
    )
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("all"))
    captured = _click_csv_import(app, panel)
    assert captured and captured["plan"] is not None
    assert "Predictions: 1" in captured["summary"]
    assert "mAP: unavailable" in captured["summary"]
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()

    run = panel._active_run
    assert run is not None and is_external_run(run)
    assert run["metrics"]["overall"]["mAP50"] is None
    assert run["metrics"]["overall"]["mAP50_95"] is None
    # mAP is unavailable, but object counts and image-level TN stay valid.
    assert panel.metrics_labels["map50"].text() == "—"
    assert panel.metrics_labels["map5095"].text() == "—"
    assert panel.metrics_labels["counts"].text() == "1 / 0 / 0 / 1"
    assert panel.metrics_labels["time_mean"].text() == "—"
    assert panel.metrics_labels["time_total"].text() == "—"
    assert panel.metrics_labels["images"].text() == "2"
    assert panel.metrics_labels["classes"].text() == "1"

    panel.copy_button.click()
    app.processEvents()
    copied = app.clipboard().text()
    assert "mAP@0.5\t—" in copied
    assert "mAP@0.5:0.95\t—" in copied
    assert "1 / 0 / 0 / 1" in copied

    # The comparison window shows — for mAP/AP and does not lose the row.
    panel.open_comparison_window()
    app.processEvents()
    win = panel._window
    assert win is not None
    assert win.runs_table.item(0, 3).text() == "—"
    assert win.runs_table.item(0, 4).text() == "—"
    win.runs_table.selectRow(0)
    app.processEvents()
    assert win.class_table.item(0, 9).text() == "—"
    assert "mAP is unavailable" in win.detail_label.text() or (
        "no confidence" in win.detail_label.text().lower()
    )


def test_reimporting_same_csv_loads_the_new_latest_run(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "reimport_dataset"
    _build_dataset(root)
    view.import_image_folder(str(root))
    app.processEvents()
    panel = view.evaluation_panel

    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)
    monkeypatch.setattr(
        panel_module, "choose_open_file", lambda *a, **k: str(csv_path)
    )
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("all"))

    first = _click_csv_import(app, panel)
    assert first and first["plan"] is not None
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()
    sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    key = external_csv_key("detect", sha256)
    first_run = panel.store.latest_completed_run(key)
    assert first_run is not None
    assert panel._active_run["id"] == first_run["id"]

    second = _click_csv_import(app, panel)
    assert second and second["plan"] is not None
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()

    runs = panel.store.list_runs(status="completed")
    assert len(runs) == 2
    second_run = panel.store.latest_completed_run(key)
    assert second_run["id"] > first_run["id"]
    # Same source key: still one combo entry, now pointing at the newer run.
    assert len(panel._external_sources) == 1
    assert panel.model_combo.currentData() == key
    assert panel._active_run["id"] == second_run["id"]
    assert panel.metrics_labels["counts"].text() == "1 / 2 / 0 / 0"


def test_scope_subset_shows_zero_and_dash_in_inference_column(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "scope_dataset"
    _build_dataset(root)
    _add_image_row(root, "img3.png")
    view.import_image_folder(str(root))
    app.processEvents()
    panel = view.evaluation_panel
    assert Path(view.filename).name == "img.png"

    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)
    monkeypatch.setattr(
        panel_module, "choose_open_file", lambda *a, **k: str(csv_path)
    )
    # Scope = all listed images: img3.png has no CSV row -> 0 predictions.
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("all"))
    first = _click_csv_import(app, panel)
    assert first and first["plan"] is not None
    assert (
        "Target images: 3 | With predictions: 2 | "
        "Without predictions: 1"
    ) in first["summary"]
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()
    assert panel.metrics_labels["images"].text() == "3"
    assert _inference_texts(view) == {
        "img.png": "2",
        "img2.png": "1",
        "img3.png": "0",
    }

    # Scope = current image only: rows for other active images are outside
    # scope, so their Inference cells fall back to "—".
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("current"))
    second = _click_csv_import(app, panel)
    assert second and second["plan"] is not None
    summary = second["summary"]
    assert (
        "Target images: 1 | With predictions: 1 | "
        "Without predictions: 0"
    ) in summary
    assert "Outside scope rows: 1" in summary
    assert "Predictions: 2" in summary
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()

    sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    key = external_csv_key("detect", sha256)
    assert panel.model_combo.currentData() == key
    assert panel._active_run["image_count"] == 1
    assert panel.metrics_labels["images"].text() == "1"
    assert panel.metrics_labels["counts"].text() == "1 / 1 / 0 / 0"
    assert _inference_texts(view) == {
        "img.png": "2",
        "img2.png": "—",
        "img3.png": "—",
    }
    assert len(view.canvas.evaluation_shapes) == 2


def test_model_library_change_during_external_import_refreshes_after(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "pending_dataset"
    _build_dataset(root)
    view.import_image_folder(str(root))
    app.processEvents()
    panel = view.evaluation_panel

    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)
    monkeypatch.setattr(
        panel_module, "choose_open_file", lambda *a, **k: str(csv_path)
    )
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("all"))
    captured = _click_csv_import(app, panel)
    assert captured and captured["plan"] is not None
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()
    sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    key = external_csv_key("detect", sha256)

    plan = _prepare_plan(view, root, csv_path)
    started = threading.Event()
    release = threading.Event()

    def slow(plan, db_path, *, progress=None, cancel_check=None):
        started.set()
        release.wait(5)
        return {"model_key": key, "run_id": 0}

    monkeypatch.setattr(
        controller_module, "execute_external_run", slow
    )
    panel._start_external_run(plan)
    assert _wait_until(started.is_set)
    # The model library changes while the external import is still running.
    _add_model(view)
    app.processEvents()
    assert panel._model_refresh_pending is True
    assert panel.model_combo.findData("fake_eval") < 0
    release.set()
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()

    assert panel._model_refresh_pending is False
    assert panel.model_combo.findData("fake_eval") >= 0
    assert panel.model_combo.currentData() == key
    assert key in panel._external_sources
    assert panel._is_external_selected()
    assert not panel.run_button.isEnabled()
    assert panel.metrics_labels["counts"].text() == "1 / 2 / 0 / 0"
    assert len(panel.store.list_runs(status="completed")) == 1


def test_comparison_window_external_rows_activation_and_delete(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "compare_dataset"
    _build_dataset(root)
    view.import_image_folder(str(root))
    app.processEvents()

    panel = view.evaluation_panel
    _add_model(view)
    app.processEvents()
    panel._refresh_models()
    expected_snapshot = _snapshot_for(view)
    model_run = panel.store.create_run(
        model_key="fake_eval",
        model_name="Fake Eval",
        model_type="yolo11",
        model_path="fake.onnx",
        classes=["bolt"],
        params={"conf": 0.25},
        match_params={"match_iou": 0.5, "tn_scope": "image"},
        snapshot_hash=expected_snapshot,
        image_count=2,
        app_version="test",
    )
    panel.store.finish_run(
        int(model_run["id"]),
        status="completed",
        metrics=MODEL_METRICS,
        duration_ms=1500.0,
        model_load_ms=100.0,
    )
    panel._load_latest_run()

    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)
    monkeypatch.setattr(
        panel_module, "choose_open_file", lambda *a, **k: str(csv_path)
    )
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("all"))
    captured = _click_csv_import(app, panel)
    assert captured and captured["plan"] is not None
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()

    sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    external_key = external_csv_key("detect", sha256)
    external_run = panel.store.latest_completed_run(external_key)
    assert external_run is not None
    assert external_run["snapshot_hash"] == expected_snapshot

    panel.open_comparison_window()
    app.processEvents()
    win = panel._window
    assert win is not None
    assert win.runs_table.rowCount() == 2

    def row_for(prefix):
        for row in range(win.runs_table.rowCount()):
            if win.runs_table.item(row, 0).text().startswith(prefix):
                return row
        raise AssertionError(f"no comparison row starting with {prefix!r}")

    ext_row = row_for("CSV: preds.csv")
    model_row = row_for("Fake Eval")
    assert win.runs_table.item(ext_row, 0).text() == "CSV: preds.csv"
    assert (
        win.runs_table.item(ext_row, 1).text()
        == "External CSV (detect)"
    )
    assert win.runs_table.item(ext_row, 12).text() == "—"
    assert win.runs_table.item(ext_row, 8).text() == "1"
    assert win.runs_table.item(ext_row, 9).text() == "2"
    assert win.runs_table.item(model_row, 12).text() == "1.5 s"

    # Selecting the external row shows CSV provenance, not a 0.0 s model time.
    win.runs_table.selectRow(ext_row)
    app.processEvents()
    detail = win.detail_label.text()
    assert "Source: External CSV" in detail
    assert "preds.csv" in detail
    assert f"SHA-256: {sha256}" in detail
    assert "Snapshot: " in detail
    assert "0.0 s" not in detail
    assert win.class_table.rowCount() == 2
    class_rows = {
        win.class_table.item(row, 0).text(): row
        for row in range(win.class_table.rowCount())
    }
    assert win.class_table.item(class_rows["bolt"], 9).text() == "1.000"
    # An unmapped label has no GT: it stays a per-class FP row with AP 0.000
    # (mAP only averages classes with GT).
    assert win.class_table.item(class_rows["ghost"], 9).text() == "0.000"

    # Double-click activation selects the external source in the panel.
    panel.model_combo.setCurrentIndex(
        panel.model_combo.findData("fake_eval")
    )
    app.processEvents()
    assert panel.model_combo.currentData() == "fake_eval"
    win._activate_run(ext_row, 0)
    app.processEvents()
    assert panel.model_combo.currentData() == external_key
    assert panel._active_run is not None
    assert panel._active_run["id"] == external_run["id"]
    assert not win.isVisible()

    # Deleting the external run refreshes the window and the panel sources.
    win.refresh()
    app.processEvents()
    ext_row = row_for("CSV: preds.csv")
    win.runs_table.selectRow(ext_row)
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.Yes,
    )
    win.delete_selected_run()
    app.processEvents()
    assert win.runs_table.rowCount() == 1
    assert external_key not in panel._external_sources
    assert panel.model_combo.findData(external_key) < 0
    assert panel.model_combo.currentData() == "fake_eval"
    assert panel.run_button.isEnabled()
    assert panel.conf_spin.isEnabled()
    assert panel._active_run is not None
    assert not is_external_run(panel._active_run)


# -- background task failure / cancellation --------------------------------
def test_external_import_failure_restores_controls(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "failure_dataset"
    _build_dataset(root)
    view.import_image_folder(str(root))
    app.processEvents()
    panel = view.evaluation_panel
    _add_model(view)
    app.processEvents()
    panel._refresh_models()
    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)
    plan = _prepare_plan(view, root, csv_path)

    def boom(plan, db_path, *, progress=None, cancel_check=None):
        raise RuntimeError("prediction import exploded")

    monkeypatch.setattr(
        controller_module, "execute_external_run", boom
    )
    panel._start_external_run(plan)
    assert panel._is_busy()
    assert not panel.run_button.isEnabled()
    assert not panel.model_combo.isEnabled()
    assert not panel.csv_import_button.isEnabled()
    assert not panel.compare_button.isEnabled()
    assert not panel.use_button.isEnabled()
    assert panel.cancel_button.isEnabled()

    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()
    assert "prediction import exploded" in panel.status_label.text()
    assert panel.model_combo.currentData() == "fake_eval"
    assert panel.run_button.isEnabled()
    assert panel.conf_spin.isEnabled()
    assert panel.model_combo.isEnabled()
    assert panel.csv_import_button.isEnabled()
    assert panel.compare_button.isEnabled()
    assert not panel.cancel_button.isEnabled()
    assert panel.store.list_runs() == []
    assert panel._external_sources == {}


def test_external_import_cancel_and_dataset_change(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "cancel_dataset"
    _build_dataset(root)
    view.import_image_folder(str(root))
    app.processEvents()
    panel = view.evaluation_panel
    _add_model(view)
    app.processEvents()
    panel._refresh_models()
    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)
    plan = _prepare_plan(view, root, csv_path)

    started = threading.Event()

    def slow(plan, db_path, *, progress=None, cancel_check=None):
        started.set()
        if progress is not None:
            progress(0, 2)
        while not (cancel_check and cancel_check()):
            time.sleep(0.01)
        raise ExternalPredictionCancelled("cancelled by test")

    monkeypatch.setattr(
        controller_module, "execute_external_run", slow
    )

    # 1) Cancel button: no run is left behind and controls return.
    panel._start_external_run(plan)
    assert _wait_until(started.is_set)
    assert panel._is_busy()
    assert panel.cancel_button.isEnabled()
    assert not panel.progress.isHidden()
    assert panel.progress.maximum() == 2
    assert _wait_until(
        lambda: "Importing predictions" in panel.status_label.text()
    )
    # Model evaluation and a second CSV import are mutually exclusive.
    panel.run_evaluation()
    assert panel._worker is None
    assert panel._external_controller.is_running()
    panel._start_external_run(plan)
    assert panel._external_controller.is_running()
    assert len(panel.store.list_runs()) == 0
    panel.cancel_evaluation()
    assert "Cancelling" in panel.status_label.text()
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()
    assert "cancelled" in panel.status_label.text().lower()
    assert not panel.cancel_button.isEnabled()
    assert panel.run_button.isEnabled()
    assert panel.store.list_runs() == []
    assert panel._external_sources == {}

    # 2) Dataset change while importing cancels, defers and then refreshes.
    started.clear()
    panel._start_external_run(plan)
    assert _wait_until(started.is_set)
    panel.on_dataset_changed()
    assert panel._dataset_refresh_pending is True
    assert _wait_until(lambda: not panel._is_busy())
    app.processEvents()
    assert panel._dataset_refresh_pending is False
    assert panel.store.list_runs() == []
    assert panel.model_combo.currentData() == "fake_eval"
    assert panel.run_button.isEnabled()
    assert not panel.cancel_button.isEnabled()


def test_panel_shutdown_cancels_running_external_import(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "shutdown_dataset"
    _build_dataset(root)
    view.import_image_folder(str(root))
    app.processEvents()
    panel = view.evaluation_panel
    _add_model(view)
    app.processEvents()
    panel._refresh_models()
    csv_path = tmp_path / "preds.csv"
    _write_csv(csv_path, DETECT_CSV)
    plan = _prepare_plan(view, root, csv_path)

    started = threading.Event()

    def slow(plan, db_path, *, progress=None, cancel_check=None):
        started.set()
        while not (cancel_check and cancel_check()):
            time.sleep(0.01)
        raise ExternalPredictionCancelled("stop on close")

    monkeypatch.setattr(
        controller_module, "execute_external_run", slow
    )
    panel._start_external_run(plan)
    assert _wait_until(started.is_set)
    assert panel._is_busy()
    panel.shutdown()
    assert not panel._is_busy()
    assert not panel._external_controller.is_running()
    app.processEvents()
    # The cancelled job rolled back: no partial run is visible.
    assert panel.store.list_runs() == []


# -- controller unit -------------------------------------------------------
def test_external_controller_forwards_progress_and_result(
    qapp, monkeypatch
):
    progress = []
    succeeded = []
    failed = []
    cancelled = []

    def fake_execute(plan, db_path, *, progress=None, cancel_check=None):
        progress(1, 2)
        progress(2, 2)
        return {
            "run_id": 7,
            "model_key": "external_csv:detect:0123456789abcdef",
            "image_count": 2,
        }

    monkeypatch.setattr(
        controller_module, "execute_external_run", fake_execute
    )
    controller = controller_module.ExternalPredictionController()
    controller.progress_changed.connect(
        lambda done, total: progress.append((done, total))
    )
    controller.succeeded.connect(succeeded.append)
    controller.failed.connect(failed.append)
    controller.cancelled.connect(lambda: cancelled.append(True))
    plan = type("Plan", (), {"task": "detect", "csv_sha256": "0" * 64})()
    assert controller.start(plan, "unused.db") is True
    assert controller.start(plan, "unused.db") is False
    assert controller.is_running() is True
    assert _wait_until(lambda: succeeded)
    assert progress == [(1, 2), (2, 2)]
    assert succeeded[0]["run_id"] == 7
    assert failed == []
    assert cancelled == []
    assert controller.is_running() is False
    assert controller.start(plan, "unused.db") is True
    assert _wait_until(lambda: len(succeeded) == 2)
    controller.shutdown()


def test_external_controller_shutdown_cancels_and_waits(
    qapp, monkeypatch
):
    started = threading.Event()
    cancelled = []

    def slow(plan, db_path, *, progress=None, cancel_check=None):
        started.set()
        while not (cancel_check and cancel_check()):
            time.sleep(0.01)
        raise ExternalPredictionCancelled("stop")

    monkeypatch.setattr(
        controller_module, "execute_external_run", slow
    )
    controller = controller_module.ExternalPredictionController()
    controller.cancelled.connect(lambda: cancelled.append(True))
    plan = type("Plan", (), {"task": "detect", "csv_sha256": "0" * 64})()
    assert controller.start(plan, "unused.db") is True
    assert _wait_until(started.is_set)
    controller.shutdown()
    assert controller.is_running() is False
    assert controller.cancel() is False
    app = QtWidgets.QApplication.instance()
    app.processEvents()
    # Shutdown tears the runner down without a terminal UI signal.
    assert cancelled == []


# -- shared snapshot hash --------------------------------------------------
def test_panel_snapshot_hash_matches_shared_helper():
    rows = [
        {"id": 2, "updated_at": "", "object_count": 0},
        {"id": 1, "updated_at": "", "object_count": 1},
    ]
    annotations = {
        1: {
            "shapes": [{"label": "bolt", "shape_type": "rectangle"}],
            "flags": {"checked": True},
        }
    }
    expected = snapshot_module.snapshot_hash(rows, annotations)
    assert panel_module._snapshot_hash(rows, annotations) == expected
    # The old local algorithm is what the shared helper must keep.
    import json

    digest = hashlib.sha256()
    for row in sorted(rows, key=lambda item: int(item["id"])):
        digest.update(str(row["id"]).encode("utf-8"))
        digest.update(str(row.get("updated_at") or "").encode("utf-8"))
        digest.update(str(row.get("object_count") or 0).encode("utf-8"))
        annotation = annotations.get(int(row["id"]), {})
        digest.update(
            json.dumps(
                {
                    "shapes": annotation.get("shapes", []),
                    "flags": annotation.get("flags", {}),
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        )
    assert expected == digest.hexdigest()
