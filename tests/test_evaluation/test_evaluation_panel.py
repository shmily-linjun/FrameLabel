import copy
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.inference import session as inference_session
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.settings.runtime_applier import (
    SettingsRuntimeApplier,
)
from anylabeling.views.mainwindow import MainWindow
from anylabeling.views.labeling.file_list.constants import FILE_COL_INFERENCE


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


class _DummyModel:
    def __init__(self, config, on_message=None):
        self.config = config

    def predict_shapes(self, image, image_path=None):
        if image is None:
            return []
        return AutoLabelingResult([_rect_shape()], replace=False)

    def unload(self):
        pass


def _open_handoff_dataset(view, root):
    root.mkdir()
    Image.new("RGB", (64, 64), (128, 128, 128)).save(root / "img.png")
    database = DatasetDatabase.create(root / "xanylabeling.db", name="demo")
    repository = DatasetRepository(database)
    image_id = repository.add_image("img.png", width=64, height=64)
    repository.save_annotation(
        image_id,
        ImageAnnotation(shapes=[_rect_shape(score=None).to_dict()], flags={}),
        editor="tester",
        modified_at="2026-12-21T00:00:00Z",
    )
    database.close()
    view.import_image_folder(str(root))


def _install_handoff_models(manager):
    manager.model_configs.extend(
        [
            {
                "name": "fake_eval",
                "type": "yolo11",
                "provider": "Others",
                "is_custom_model": True,
                "display_name": "Fake Eval",
                "model_path": "fake.onnx",
                "classes": ["bolt"],
                "config_file": "fake.yaml",
            },
            {
                "name": "fake_sam",
                "type": "segment_anything",
                "provider": "Others",
                "is_custom_model": True,
                "display_name": "Fake SAM",
                "model_path": "fake_sam.onnx",
                "classes": ["bolt"],
                "config_file": "fake_sam.yaml",
            },
            {
                "name": "fake_builtin",
                "type": "yolo11",
                "provider": "Others",
                "display_name": "Fake Builtin",
                "model_path": "fake_builtin.onnx",
                "classes": ["bolt"],
                "config_file": "fake_builtin.yaml",
            },
        ]
    )
    manager.model_configs_changed.emit(manager.model_configs)


def test_evaluation_panel_runs_and_displays_read_only_results(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "dataset"
    root.mkdir()
    Image.new("RGB", (64, 64), (128, 128, 128)).save(root / "img.png")
    database = DatasetDatabase.create(root / "xanylabeling.db", name="demo")
    repository = DatasetRepository(database)
    image_id = repository.add_image("img.png", width=64, height=64)
    gt = _rect_shape(score=None).to_dict()
    repository.save_annotation(
        image_id,
        ImageAnnotation(shapes=[gt], flags={}),
        editor="tester",
        modified_at="2026-12-21T00:00:00Z",
    )
    database.close()

    view.import_image_folder(str(root))
    app.processEvents()
    manager = view.auto_labeling_widget.model_manager
    manager.model_configs.append(
        {
            "name": "fake_eval",
            "type": "yolo11",
            "is_custom_model": True,
            "display_name": "Fake Eval",
            "model_path": "fake.onnx",
            "input_width": 640,
            "input_height": 640,
            "classes": ["bolt"],
            "config_file": "fake.yaml",
        }
    )
    monkeypatch.setattr(
        inference_session, "get_model_class", lambda model_type: _DummyModel
    )
    panel = view.evaluation_panel
    panel._refresh_models()
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("fake_eval"))
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("current"))
    panel.run_evaluation()
    deadline = time.time() + 10
    while (
        (panel._pending_run_id is not None or panel._worker is not None)
        and time.time() < deadline
    ):
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    assert panel._pending_run_id is None
    assert panel._worker is None
    run = panel.store.latest_completed_run("fake_eval")
    assert run is not None
    assert run["status"] == "completed"
    assert run["metrics"]["overall"]["tp"] == 1
    assert run["metrics"]["overall"]["fp"] == 0
    assert panel.metrics_labels["counts"].text() == "1 / 0 / 0 / 0"
    mean_text = panel.metrics_labels["time_mean"].text()
    assert "ms (" in mean_text
    assert "640×640" in mean_text
    assert "64×64" in mean_text
    assert panel.metrics_labels["classes"].text() == "1"
    assert (
        panel.metrics_labels["map50"].textInteractionFlags()
        != QtCore.Qt.TextInteractionFlag.NoTextInteraction
    )
    assert panel.copy_button.isEnabled()
    panel.copy_button.click()
    app.processEvents()
    copied = app.clipboard().text()
    assert "mAP@0.5\t" in copied
    assert "640×640" in copied
    assert "64×64" in copied
    assert "1 / 0 / 0 / 0" in copied
    row = view.fn_to_index[str(view.filename)]
    assert view.files.table.item(row, FILE_COL_INFERENCE).text() == "1"
    assert len(view.canvas.evaluation_shapes) == 1
    assert all(
        not shape.selected for shape in view.canvas.evaluation_shapes
    )
    overlay_action = view.actions.show_evaluation_predictions
    assert overlay_action in view.menus.view.actions()
    assert overlay_action.shortcut().toString() == "Ctrl+Shift+E"
    assert overlay_action.isChecked()
    assert panel.overlay_button.isChecked()
    assert view.canvas.show_evaluation_predictions
    panel.overlay_button.click()
    app.processEvents()
    assert not overlay_action.isChecked()
    assert not panel.overlay_button.isChecked()
    assert not view.canvas.show_evaluation_predictions
    assert view._config["show_evaluation_predictions"] is False
    # Hiding the overlay keeps the read-only predictions and counts intact.
    assert len(view.canvas.evaluation_shapes) == 1
    assert view.files.table.item(row, FILE_COL_INFERENCE).text() == "1"
    overlay_action.trigger()
    app.processEvents()
    assert overlay_action.isChecked()
    assert panel.overlay_button.isChecked()
    assert view.canvas.show_evaluation_predictions
    assert view._config["show_evaluation_predictions"] is True
    assert len(view.canvas.evaluation_shapes) == 1
    # The evaluation is read-only: annotation objects stay identical.
    annotation = view.dataset_repository.load_annotation(image_id)
    assert len(annotation.shapes) == 1
    assert annotation.shapes[0]["label"] == "bolt"
    # Reopening the dataset restores the latest model result and its counts.
    view.import_image_folder(str(root))
    app.processEvents()
    row = view.fn_to_index[str(view.filename)]
    assert view.files.table.item(row, FILE_COL_INFERENCE).text() == "1"
    assert len(view.canvas.evaluation_shapes) == 1
    panel.open_comparison_window()
    app.processEvents()
    assert panel._window is not None
    assert panel._window.runs_table.rowCount() == 1
    assert repository is not None


def test_model_library_changes_refresh_both_views_and_open_evaluation(
    window, tmp_path
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    _open_handoff_dataset(view, tmp_path / "handoff_sync")
    app.processEvents()
    manager = view.auto_labeling_widget.model_manager
    _install_handoff_models(manager)
    app.processEvents()

    panel = view.evaluation_panel
    assert not hasattr(panel, "title_label")
    assert "fake_eval" in panel._model_configs
    assert "fake_builtin" not in panel._model_configs
    assert "fake_sam" not in panel._model_configs
    assert "fake_eval" in view.auto_labeling_widget.model_info
    assert "fake_builtin" in view.auto_labeling_widget.model_info
    assert "fake_sam" in view.auto_labeling_widget.model_info
    item = view.auto_labeling_widget.model_dropdown.model_items["fake_eval"]
    builtin = view.auto_labeling_widget.model_dropdown.model_items[
        "fake_builtin"
    ]
    unsupported = view.auto_labeling_widget.model_dropdown.model_items["fake_sam"]
    assert item.evaluate_button is not None
    assert builtin.evaluate_button is None
    assert unsupported.evaluate_button is None

    item.evaluate_button.click()
    app.processEvents()
    assert view.right_tabs.currentWidget() is panel
    assert panel.model_combo.currentData() == "fake_eval"
    assert panel.scroll_area.widget() is panel.scroll_content
    assert (
        panel.scroll_area.verticalScrollBarPolicy()
        == QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    assert (
        panel.scroll_area.horizontalScrollBarPolicy()
        == QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )
    assert (
        panel.minimumSizeHint().height()
        < panel.scroll_content.sizeHint().height()
    )
    assert panel.import_button.width() == panel.import_button.height()
    assert panel.import_button.height() == panel.model_combo.height()
    assert not panel.import_button.icon().isNull()
    assert (
        panel.import_button.toolButtonStyle()
        == QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly
    )
    # The external CSV import entry sits beside the model import button and
    # matches its square, combo-height geometry.
    assert panel.csv_import_button.width() == panel.csv_import_button.height()
    assert panel.csv_import_button.height() == panel.model_combo.height()
    assert not panel.csv_import_button.icon().isNull()
    assert (
        panel.csv_import_button.toolButtonStyle()
        == QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly
    )

    def center_y(widget):
        return widget.mapTo(panel.scroll_content, widget.rect().center()).y()

    assert abs(center_y(panel.conf_label) - center_y(panel.conf_spin)) <= 2
    assert abs(center_y(panel.run_button) - center_y(panel.cancel_button)) <= 2
    assert abs(center_y(panel.compare_button) - center_y(panel.use_button)) <= 2

    manager.model_configs[:] = [
        config
        for config in manager.model_configs
        if config.get("name") not in {"fake_eval", "fake_sam"}
    ]
    manager.model_configs_changed.emit(manager.model_configs)
    app.processEvents()
    assert "fake_eval" not in panel._model_configs
    assert "fake_eval" not in view.auto_labeling_widget.model_info
    assert "fake_builtin" not in panel._model_configs
    assert "fake_builtin" in view.auto_labeling_widget.model_info


def test_evaluation_lists_custom_models_without_dataset(window):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    manager = view.auto_labeling_widget.model_manager
    _install_handoff_models(manager)
    app.processEvents()

    panel = view.evaluation_panel
    assert panel.store is None
    assert panel.model_combo.findData("fake_eval") >= 0
    assert "fake_builtin" not in panel._model_configs
    assert "fake_sam" not in panel._model_configs
    assert not panel.run_button.isEnabled()
    assert not panel.copy_button.isEnabled()


def test_evaluation_overlay_shortcut_is_remappable(window):
    view = window.labeling_widget.view
    applier = SettingsRuntimeApplier(view)
    applier.build_shortcut_action_map()
    applier.apply_shortcuts(
        "shortcuts.show_evaluation_predictions", "Ctrl+Alt+E"
    )
    assert (
        view.actions.show_evaluation_predictions.shortcut().toString()
        == "Ctrl+Alt+E"
    )


def test_use_for_auto_labeling_selects_without_running_inference(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    _open_handoff_dataset(view, tmp_path / "handoff_use")
    app.processEvents()
    manager = view.auto_labeling_widget.model_manager
    _install_handoff_models(manager)
    app.processEvents()

    selected = []
    monkeypatch.setattr(
        view.auto_labeling_widget,
        "on_model_selected",
        lambda provider, name: selected.append((provider, name)),
    )
    panel = view.evaluation_panel
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("fake_eval"))
    panel.use_for_auto_labeling()
    app.processEvents()

    assert selected == [("Custom", "fake_eval")]
    assert (
        view.auto_labeling_widget.model_dropdown.models_data["Custom"][
            "fake_eval"
        ]["selected"]
        is True
    )
    assert view.auto_labeling_widget.isVisible()
    assert panel._worker is None
    assert panel.store.latest_completed_run("fake_eval") is None
