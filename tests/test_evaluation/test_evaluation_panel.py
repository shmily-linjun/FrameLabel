import copy
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from pathlib import Path
from PyQt6 import QtCore, QtGui, QtWidgets
import yaml

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.auto_labeling.types import AutoLabelingResult
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.dataset.project_file import find_project_file
from anylabeling.services.evaluation.model_library import list_dataset_model_entries
from anylabeling.views.labeling.widgets.evaluation_panel import EvaluationPanel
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
    model_cfg = {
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
    manager.model_configs.append(model_cfg)
    monkeypatch.setattr(
        inference_session, "get_model_class", lambda model_type: _DummyModel
    )
    panel = view.evaluation_panel
    panel._add_model_to_dataset_list(model_cfg)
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
    # fork.140: with a dataset open, global library changes alone do NOT inject
    # models into the dataset's evaluation list until explicitly added.
    assert "fake_eval" not in panel._model_configs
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
    # Clicking auto-labeling's "evaluate" adds this custom compatible model to
    # the current dataset's list; builtin models still cannot be added.
    assert "fake_eval" in panel._model_configs
    assert len(list_dataset_model_entries(panel.store.db)) == 1
    assert panel.focus_model("fake_builtin") is False
    assert "fake_builtin" not in panel._model_configs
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
    # fork.141: dataset model list lives in the dataset DB and does NOT get
    # removed when the global auto-labeling library removes/evicts the model.
    assert "fake_eval" in panel._model_configs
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
    fake_eval_cfg = next(c for c in manager.model_configs if c["name"] == "fake_eval")
    panel._add_model_to_dataset_list(fake_eval_cfg)
    panel._refresh_models()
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
def _write_disk_model(folder, stem, display=None):
    import yaml as _yaml

    folder.mkdir(parents=True, exist_ok=True)
    onnx = folder / f"{stem}.onnx"
    onnx.write_bytes(b"placeholder-onnx")
    raw_name = f"onnx_{stem}_test"
    cfg = {
        "type": "yolo11",
        "name": raw_name,
        "provider": "Imported ONNX",
        "display_name": display or stem,
        "model_path": str(onnx),
        "classes": ["bolt"],
        "conf_threshold": 0.25,
        "input_width": 64,
        "input_height": 64,
    }
    yaml_path = folder / f"{stem}.yaml"
    yaml_path.write_text(
        _yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8"
    )
    shown = dict(cfg)
    shown["name"] = f"_custom_{raw_name}"
    shown["config_file"] = str(yaml_path.resolve())
    shown["is_custom_model"] = True
    return shown


def _install_queue_import(monkeypatch, provider, manager, queue):
    def fake_import(path=None, load=True):
        item = queue.pop(0)
        if item not in manager.model_configs:
            manager.model_configs.insert(0, item)
        return dict(item)

    monkeypatch.setattr(
        provider, "import_custom_model_file", fake_import, raising=False
    )


def _dispose_panel(app, panel):
    panel.close()
    panel.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_evaluation_models_isolated_per_dataset_and_restored_on_reopen(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root_a = tmp_path / "eval_ds_a"
    root_b = tmp_path / "eval_ds_b"
    _open_handoff_dataset(view, root_a)
    app.processEvents()
    panel = view.evaluation_panel
    assert panel.store is not None
    assert panel._model_configs == {}

    provider = view.auto_labeling_widget
    manager = provider.model_manager
    m1 = _write_disk_model(tmp_path / "models", "alpha_1", "Alpha One")
    m2 = _write_disk_model(tmp_path / "models", "alpha_2", "Alpha Two")
    mb = _write_disk_model(tmp_path / "models", "beta_1", "Beta One")
    _install_queue_import(
        monkeypatch, provider, manager, [m1, m2, mb]
    )

    panel._import_model()
    panel._import_model()
    app.processEvents()
    a_names = {m1["name"], m2["name"]}
    assert set(panel._model_configs) == a_names
    assert len(list_dataset_model_entries(panel.store.db)) == 2

    # Switch to dataset B: global custom library still has A's models in
    # manager.model_configs, but evaluation tab for B must NOT show them.
    _open_handoff_dataset(view, root_b)
    app.processEvents()
    assert panel.store is not None
    assert panel._model_configs == {}
    assert panel.model_combo.count() == 0

    panel._import_model()  # imports mb into B
    app.processEvents()
    assert set(panel._model_configs) == {mb["name"]}

    # Switch back to dataset A -> only A's two models come back.
    view.import_image_folder(str(root_a))
    app.processEvents()
    assert set(panel._model_configs) == a_names

    # Simulate app restart / new panel + eviction from global ModelManager:
    # a brand-new panel resolves models purely from .xalp + YAML on disk.
    manager.model_configs[:] = [
        c for c in manager.model_configs if c not in (m1, m2, mb)
    ]
    Path(m1["config_file"]).unlink()
    Path(m2["config_file"]).unlink()
    fresh = EvaluationPanel(view)
    try:
        assert set(fresh._model_configs) == a_names
        assert fresh.model_combo.count() == 2
    finally:
        _dispose_panel(app, fresh)
    view.dirty = False


def test_evaluation_model_import_read_only_does_not_write_db(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root_a = tmp_path / "eval_ro_ds"
    _open_handoff_dataset(view, root_a)
    app.processEvents()
    panel = view.evaluation_panel
    xalp = find_project_file(view.dataset_root)
    assert xalp is not None
    before_bytes = xalp.read_bytes()

    provider = view.auto_labeling_widget
    manager = provider.model_manager
    mr = _write_disk_model(tmp_path / "models_ro", "ro_model", "ReadOnly M")
    _install_queue_import(monkeypatch, provider, manager, [mr])

    monkeypatch.setattr(view, "dataset_read_only", True)
    panel._import_model()
    app.processEvents()
    # Visible in the current session, but .xalp on disk is untouched.
    assert mr["name"] in panel._model_configs
    assert list_dataset_model_entries(panel.store.db) == []
    assert xalp.read_bytes() == before_bytes
    assert list_dataset_model_entries(panel.store.db) == []

    fresh = EvaluationPanel(view)
    try:
        assert mr["name"] not in fresh._model_configs
    finally:
        _dispose_panel(app, fresh)
    view.dirty = False


def test_evaluation_model_import_without_dataset_not_attached_later(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    panel = view.evaluation_panel
    assert panel.store is None

    provider = view.auto_labeling_widget
    manager = provider.model_manager
    mx = _write_disk_model(tmp_path / "models_pre", "pre_ds", "Pre DS")
    _install_queue_import(monkeypatch, provider, manager, [mx])

    panel._import_model()
    app.processEvents()
    assert mx["name"] in panel._model_configs  # global browsing preview

    root_a = tmp_path / "eval_late_ds"
    _open_handoff_dataset(view, root_a)
    app.processEvents()
    assert mx["name"] not in panel._model_configs
    assert panel._model_configs == {}
    view.dirty = False
def test_legacy_xalp_models_migrate_into_db_once_per_dataset(
    window, tmp_path, monkeypatch
):
    import json as _json

    from anylabeling.services.dataset.project_file import (
        find_project_file,
        read_project_file,
    )

    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root_a = tmp_path / "legacy_ds_a"
    _open_handoff_dataset(view, root_a)
    app.processEvents()
    panel = view.evaluation_panel
    assert list_dataset_model_entries(panel.store.db) == []

    # Write a fork.140-style legacy entry into this dataset's .xalp by hand.
    m = _write_disk_model(tmp_path / "legacy_models", "legacy_one", "Legacy One")
    # build raw yaml view so migration reads YAML and model_key = m["name"]
    yaml_cfg = {
        "type": m["type"],
        "name": "onnx_legacy_raw",
        "display_name": m["display_name"],
        "model_path": m["model_path"],
        "classes": m["classes"],
        "input_width": 64,
        "input_height": 64,
    }
    Path(m["config_file"]).write_text(_yaml_dump(yaml_cfg), encoding="utf-8")

    xalp = find_project_file(view.dataset_root)
    manifest = read_project_file(xalp)
    manifest["evaluation_models"] = [
        {"config_file": m["config_file"], "name": m["name"], "display_name": "Legacy One"}
    ]
    xalp.write_text(_json.dumps(manifest), encoding="utf-8")

    # A fresh panel triggers one-time migration in _refresh_dataset.
    fresh = EvaluationPanel(view)
    try:
        assert m["name"] in fresh._model_configs
        assert len(list_dataset_model_entries(fresh.store.db)) == 1
        after = read_project_file(xalp)
        assert "evaluation_models" not in after
    finally:
        _dispose_panel(app, fresh)

    # Clear DB rows -> opening fresh panel again must NOT resurrect from .xalp.
    panel.store.db.execute("DELETE FROM evaluation_model")
    fresh2 = EvaluationPanel(view)
    try:
        assert list_dataset_model_entries(fresh2.store.db) == []
        assert m["name"] not in fresh2._model_configs
    finally:
        _dispose_panel(app, fresh2)
    view.dirty = False


def _yaml_dump(data):
    import yaml as _y

    return _y.safe_dump(data, sort_keys=False)


class _PixelCountDummyModel:
    """Returns 1 box on dark images, 2 boxes on bright images (path-independent)."""

    def __init__(self, config, on_message=None):
        self.config = config

    def _shape(self, x0):
        s = Shape(label="bolt", shape_type="rectangle", score=0.9)
        s.points = [
            QtCore.QPointF(x0, 4),
            QtCore.QPointF(x0 + 20, 4),
            QtCore.QPointF(x0 + 20, 24),
            QtCore.QPointF(x0, 24),
        ]
        s.close()
        return s

    def predict_shapes(self, image, image_path=None):
        mean_val = float(image.mean()) if image is not None else 0.0
        shapes = [self._shape(4)] if mean_val < 120 else [self._shape(4), self._shape(28)]
        return AutoLabelingResult(shapes, replace=False)

    def unload(self):
        pass


def test_current_image_scope_runs_keep_previous_images_results(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root = tmp_path / "accum_dataset"
    root.mkdir()
    img_a = root / "a.png"
    img_b = root / "b.png"
    img_c = root / "c.png"
    Image.new("RGB", (64, 64), (20, 20, 20)).save(str(img_a))
    Image.new("RGB", (64, 64), (230, 230, 230)).save(str(img_b))
    Image.new("RGB", (64, 64), (100, 100, 100)).save(str(img_c))

    database = DatasetDatabase.create(root / "xanylabeling.db", name="accum")
    repository = DatasetRepository(database)
    id_a = repository.add_image("a.png", width=64, height=64)
    id_b = repository.add_image("b.png", width=64, height=64)
    id_c = repository.add_image("c.png", width=64, height=64)
    repository.save_annotation(
        id_a, ImageAnnotation(shapes=[_rect_shape(score=None).to_dict()], flags={})
    )
    box2 = _rect_shape(score=None).to_dict()
    box2["points"] = [[28, 4], [48, 4], [48, 24], [28, 24]]
    repository.save_annotation(
        id_b, ImageAnnotation(shapes=[_rect_shape(score=None).to_dict(), box2], flags={})
    )
    repository.save_annotation(
        id_c, ImageAnnotation(shapes=[_rect_shape(score=None).to_dict()], flags={})
    )
    database.close()

    view.import_image_folder(str(root))
    app.processEvents()
    manager = view.auto_labeling_widget.model_manager
    model_cfg = {
        "name": "accum_model",
        "type": "yolo11",
        "is_custom_model": True,
        "display_name": "Accum Model",
        "model_path": "fake.onnx",
        "input_width": 64,
        "input_height": 64,
        "classes": ["bolt"],
        "config_file": "accum_model.yaml",
    }
    manager.model_configs.append(model_cfg)
    panel = view.evaluation_panel
    panel._add_model_to_dataset_list(model_cfg)
    panel._refresh_models()
    monkeypatch.setattr(
        inference_session, "get_model_class", lambda model_type: _PixelCountDummyModel
    )
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("accum_model"))
    panel.scope_combo.setCurrentIndex(panel.scope_combo.findData("current"))

    def cell_text(path):
        for r in range(view.files.table.rowCount()):
            if view.files.path_at(r) == str(path):
                return view.files.table.item(r, FILE_COL_INFERENCE).text()
        raise AssertionError(f"row not found for {path}")

    def run_and_wait():
        panel.run_evaluation()
        deadline = time.time() + 15
        while (
            (panel._pending_run_id is not None or panel._worker is not None)
            and time.time() < deadline
        ):
            app.processEvents()
            time.sleep(0.02)
        app.processEvents()
        assert panel._worker is None and panel._pending_run_id is None

    # 1) Evaluate current image A -> A has 1 prediction.
    view.load_file(str(img_a))
    app.processEvents()
    run_and_wait()
    assert cell_text(img_a) == "1"

    # 2) Evaluate current image B -> A's inference must NOT be lost; B has 2.
    view.load_file(str(img_b))
    app.processEvents()
    run_and_wait()
    assert cell_text(img_a) == "1", "image A inference count lost after running B"
    assert cell_text(img_b) == "2"
    assert cell_text(img_c) == "—"
    assert len(view.canvas.evaluation_shapes) == 2
    assert panel.metrics_labels["images"].text() == "2"
    assert panel.metrics_labels["counts"].text() == "3 / 0 / 0 / 0"

    # 3) Switching back to A shows A's own overlay predictions again; C (never
    #    evaluated) shows neither A nor B's predictions.
    view.load_file(str(img_a))
    app.processEvents()
    assert len(view.canvas.evaluation_shapes) == 1
    view.load_file(str(img_c))
    app.processEvents()
    assert len(view.canvas.evaluation_shapes) == 0
    assert cell_text(img_c) == "—"

    # 4) A brand-new panel instance also restores the merged per-image state.
    view.load_file(str(img_a))
    app.processEvents()
    fresh = EvaluationPanel(view)
    try:
        assert fresh._latest_summary is not None
        assert len(view.canvas.evaluation_shapes) == 1
        assert cell_text(img_a) == "1" and cell_text(img_b) == "2"
    finally:
        _dispose_panel(app, fresh)
    view.dirty = False
