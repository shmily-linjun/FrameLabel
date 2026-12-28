"""Export format selector tests (T21, fork.123).

The training shell renders one selector entry per format its controller
advertises, hides the selector for single-format frameworks (RF-DETR),
forwards the selected key as ``export_format`` and keeps non-ONNX artifacts out
of the ONNX-only auto-labeling registration path while still recording the T33
export lineage.
"""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from anylabeling.services.training import lineage
from anylabeling.views.training import training_window as shell_module
from anylabeling.views.training.framework import (
    DEFAULT_EXPORT_FORMAT,
    EXPORT_FORMAT_KEYS,
    TrainingFrameworkController,
)
from anylabeling.views.training.rfdetr_dialog import RFDETRController
from anylabeling.views.training.training_window import TrainingWindow
from anylabeling.views.training.ultralytics_controller import (
    UltralyticsController,
)

#: English labels the shell must show for every advertised key.
EXPECTED_LABELS = {
    "onnx": "ONNX",
    "torchscript": "TorchScript",
    "openvino": "OpenVINO",
    "engine": "TensorRT",
    "coreml": "CoreML",
    "saved_model": "TensorFlow SavedModel",
    "tflite": "TensorFlow Lite",
    "edgetpu": "TensorFlow Edge TPU",
    "tfjs": "TensorFlow.js",
    "paddle": "PaddlePaddle",
    "mnn": "MNN",
    "ncnn": "NCNN",
    "imx": "IMX500",
    "rknn": "RKNN",
}

NON_ONNX_LOG = (
    'Exported format "%s" is not registered for automatic labeling; '
    "only ONNX exports are registered."
)


# --- fakes ------------------------------------------------------------------
class FakeManager(QObject):
    training_log = pyqtSignal(str)
    training_started = pyqtSignal(dict)
    training_completed = pyqtSignal(dict)
    training_error = pyqtSignal(str)
    training_stopped = pyqtSignal()
    export_completed = pyqtSignal(dict)
    training_metrics = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.is_training = False
        self.stopped = []
        self.started = []
        self.exported = []

    def stop_training(self, wait=False):
        self.stopped.append(wait)
        return True

    def start_training(self, args, python_executable=None, external=False):
        self.started.append((args, python_executable, external))
        self.is_training = True
        self.training_started.emit(dict(args))
        return True, ""

    def start_export(self, *args, **kwargs):
        self.exported.append((args, kwargs))
        return True, ""


class RecordingController(TrainingFrameworkController):
    """Shared fake: a config page, training args and export call recording."""

    key = "recording"
    window_title = "Multi Training"
    export_label = "Export"
    export_formats = EXPORT_FORMAT_KEYS
    default_export_format = "onnx"
    supports_preview = False

    def __init__(self, formats=None, default=None):
        if formats is not None:
            self.export_formats = tuple(formats)
        if default is not None:
            self.default_export_format = default
        self.args = {
            "dataset_dir": "x",
            "output_dir": "y",
            "class_name": "c",
        }
        self.manager = FakeManager()
        self.registered = []
        self.collect_args_calls = 0
        self.selected_calls = []
        self.export_calls = []
        self.page = None

    def build_config_page(self, parent):
        self.page = QLabel("config page")
        return self.page

    def collect_args(self):
        self.collect_args_calls += 1
        return dict(self.args)

    def collect_settings(self):
        return {}

    def default_python(self):
        return "C:/python.exe"

    def create_manager(self):
        return self.manager

    def start(self, manager, args, python, external):
        return manager.start_training(
            args, python_executable=python, external=external
        )

    def start_export(self, manager, args, python, external):
        self.export_calls.append((dict(args), python, external))
        return True, ""

    def register_export(self, export_data, args):
        self.registered.append((dict(export_data), dict(args)))
        return "C:/out/model.yaml"


class MultiFormatController(RecordingController):
    """Ultralytics-like controller: many formats and a format-aware export."""

    key = "multi"

    def start_selected_export(
        self, manager, export_format, args, python, external
    ):
        self.selected_calls.append(
            (export_format, dict(args), python, external)
        )
        return manager.start_export(export_format, args)


class FallbackController(RecordingController):
    """A controller without ``start_selected_export`` (RF-DETR's shape)."""

    key = "fallback"
    export_formats = ("onnx",)
    default_export_format = "onnx"


class FakeWidget:
    def __init__(self):
        self.loaded = []
        self.visible = True

    def load_custom_model_config(self, path):
        self.loaded.append(path)
        return True

    def isVisible(self):
        return self.visible


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _window(tmp_path, controller):
    host = QWidget()
    host.auto_labeling_widget = FakeWidget()
    window = TrainingWindow(
        controller, str(tmp_path / "settings.json"), host
    )
    return host, window


def _close(host, window):
    window.close()
    host.close()


# --- framework capability declarations -------------------------------------
def test_ultralytics_declares_the_multi_format_export_list():
    assert UltralyticsController.default_export_format == DEFAULT_EXPORT_FORMAT
    assert DEFAULT_EXPORT_FORMAT == "onnx"
    assert UltralyticsController.export_formats == EXPORT_FORMAT_KEYS
    for key in (
        "onnx",
        "engine",
        "openvino",
        "torchscript",
        "coreml",
        "saved_model",
        "tflite",
        "edgetpu",
        "paddle",
        "ncnn",
    ):
        assert key in UltralyticsController.export_formats
    assert UltralyticsController.export_label == "Export"


def test_rfdetr_declares_only_onnx_and_has_no_selected_export_hook():
    assert RFDETRController.export_formats == ("onnx",)
    assert RFDETRController.default_export_format == "onnx"
    assert RFDETRController.export_label == "Export ONNX"
    assert not hasattr(RFDETRController, "start_selected_export")


def test_base_controller_defaults_to_onnx_only():
    assert TrainingFrameworkController.export_formats == ("onnx",)
    assert TrainingFrameworkController.default_export_format == "onnx"
    assert TrainingFrameworkController.export_label == "Export"


def test_ultralytics_start_selected_export_forwards_the_format_to_the_manager(
    tmp_path,
):
    class FakeExportManager:
        def __init__(self):
            self.is_exporting = False
            self.calls = []
            self.configured = []

        def configure_environment(
            self, python_executable=None, auto_install_packages=True
        ):
            self.configured.append((python_executable, auto_install_packages))

        def start_export(self, project_path, export_format="onnx"):
            self.calls.append((project_path, export_format))
            return True, "Export started successfully"

    controller = UltralyticsController.__new__(UltralyticsController)
    manager = FakeExportManager()
    controller.export_manager = manager
    controller.current_project_path = str(tmp_path / "exp")
    controller.auto_install_packages = True
    controller.exported_onnx_path = "stale.onnx"

    ok, message = controller.start_selected_export(
        None, "engine", {"weights": "best.pt"}, "C:/python.exe", True
    )
    assert ok is True
    assert message == "Export started successfully"
    assert manager.calls == [(str(tmp_path / "exp"), "engine")]
    assert manager.configured == [("C:/python.exe", True)]
    assert controller.exported_onnx_path is None

    # Direct callers that omit ``export_format`` (pre-T21 flow) still get ONNX.
    ok, _message = controller.start_export(
        None, {"weights": "best.pt"}, "C:/python.exe", True
    )
    assert ok is True
    assert manager.calls[-1] == (str(tmp_path / "exp"), "onnx")


# --- shell selector rendering ----------------------------------------------
def test_shell_renders_every_advertised_format(app, tmp_path):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    try:
        combo = window.export_format_combo
        assert combo.objectName() == "exportFormatCombo"
        assert combo.toolTip() == "Export format"
        assert not combo.isHidden()
        assert combo.count() == len(EXPORT_FORMAT_KEYS)
        assert [
            combo.itemData(index) for index in range(combo.count())
        ] == list(EXPORT_FORMAT_KEYS)
        assert [
            combo.itemText(index) for index in range(combo.count())
        ] == [EXPECTED_LABELS[key] for key in EXPORT_FORMAT_KEYS]
        assert combo.currentData() == "onnx"
        assert window.selected_export_format() == "onnx"
        # Not trained yet: the format cannot be chosen or exported.
        assert not combo.isEnabled()
        assert not window.export_btn.isEnabled()
    finally:
        _close(host, window)


def test_ultralytics_window_shows_the_selector_with_its_formats(
    app, monkeypatch
):
    from anylabeling.views.training.ultralytics_dialog import (
        UltralyticsDialog,
    )
    from anylabeling.views.training.ultralytics_page import (
        UltralyticsConfigPage,
    )

    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    host.dataset_root = ""
    window = UltralyticsDialog(host)
    try:
        combo = window.export_format_combo
        assert not combo.isHidden()
        assert combo.count() == len(UltralyticsController.export_formats)
        assert [
            combo.itemData(index) for index in range(combo.count())
        ] == list(UltralyticsController.export_formats)
        assert combo.currentData() == "onnx"
        assert combo.itemText(combo.findData("engine")) == "TensorRT"
        assert combo.itemText(combo.findData("openvino")) == "OpenVINO"
        assert combo.toolTip() == "Export format"
        # The export action keeps its single, unchanged button.
        assert window.export_btn.text() == "Export"
    finally:
        window.close()
        host.close()


def test_rfdetr_window_hides_the_selector_and_stays_onnx(app, tmp_path):
    controller = RFDETRController()
    host = QWidget()
    host.dataset_root = ""
    window = TrainingWindow(
        controller, str(tmp_path / "settings.json"), host
    )
    try:
        combo = window.export_format_combo
        assert combo.isHidden()
        assert combo.count() == 1
        assert combo.itemData(0) == "onnx"
        assert combo.itemText(0) == "ONNX"
        assert window.selected_export_format() == "onnx"
        assert window.export_btn.text() == "Export ONNX"
    finally:
        _close(host, window)


def test_default_format_falls_back_to_the_first_option(app, tmp_path):
    controller = MultiFormatController(
        formats=("engine", "openvino"), default="onnx"
    )
    host, window = _window(tmp_path, controller)
    try:
        # Only the formats the controller advertises are rendered (no
        # hard-coded Ultralytics list in the shell).
        assert window.export_format_combo.count() == 2
        assert [
            window.export_format_combo.itemData(index)
            for index in range(window.export_format_combo.count())
        ] == ["engine", "openvino"]
        assert window.export_format_combo.findData("onnx") == -1
        assert window.export_format_combo.currentData() == "engine"
        assert window.selected_export_format() == "engine"
    finally:
        _close(host, window)


def test_single_non_onnx_format_is_hidden_too(app, tmp_path):
    controller = MultiFormatController(
        formats=("engine",), default="engine"
    )
    host, window = _window(tmp_path, controller)
    try:
        assert window.export_format_combo.isHidden()
        assert window.selected_export_format() == "engine"
    finally:
        _close(host, window)


# --- selector enablement and export forwarding ------------------------------
def test_export_selector_is_enabled_only_when_export_is_available(
    app, tmp_path, monkeypatch
):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        combo = window.export_format_combo
        assert not combo.isEnabled()
        assert not window.export_btn.isEnabled()

        # No trained weights: the existing warning fires, nothing is started.
        window.on_export_clicked()
        assert warnings == ["Train a model before exporting"]
        assert controller.selected_calls == []
        assert controller.export_calls == []

        # A new training run disables the button and the selector.
        window.on_start_clicked()
        assert controller.manager.started
        assert not combo.isEnabled()
        assert not window.export_btn.isEnabled()

        # Completion unlocks both.
        best_weights = str(tmp_path / "project" / "weights" / "best.pt")
        controller.manager.training_completed.emit(
            {"best_weights": best_weights}
        )
        assert window.best_weights == best_weights
        assert combo.isEnabled()
        assert window.export_btn.isEnabled()

        # Error and stop disable both again.
        controller.manager.training_error.emit("CUDA out of memory")
        assert not combo.isEnabled()
        assert not window.export_btn.isEnabled()

        controller.manager.training_completed.emit(
            {"best_weights": best_weights}
        )
        assert combo.isEnabled()
        controller.manager.training_stopped.emit()
        assert not combo.isEnabled()
        assert not window.export_btn.isEnabled()
    finally:
        _close(host, window)


def test_selected_format_is_forwarded_to_start_selected_export(
    app, tmp_path
):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    try:
        window.on_start_clicked()
        window._on_completed({"best_weights": "C:/out/best.pt"})
        engine_index = window.export_format_combo.findData("engine")
        assert engine_index >= 0
        window.export_format_combo.setCurrentIndex(engine_index)
        assert window.selected_export_format() == "engine"

        window.on_export_clicked()
        assert len(controller.selected_calls) == 1
        export_format, args, python, external = controller.selected_calls[0]
        assert export_format == "engine"
        assert args["export_format"] == "engine"
        assert args["weights"] == "C:/out/best.pt"
        # The training arguments (``_last_args``) are preserved and extended.
        assert args["class_name"] == "c"
        assert args["dataset_dir"] == "x"
        assert args["output_dir"] == "y"
        assert external is True
        assert python == "C:/python.exe"
        assert controller.export_calls == []
        # The format reached the framework manager through the controller.
        assert len(controller.manager.exported) == 1
        manager_args, manager_kwargs = controller.manager.exported[0]
        assert manager_args == ("engine", args)
        assert manager_kwargs == {}
    finally:
        _close(host, window)


def test_controller_without_selected_export_receives_export_format_in_args(
    app, tmp_path
):
    controller = FallbackController()
    assert not hasattr(controller, "start_selected_export")
    host, window = _window(tmp_path, controller)
    try:
        window.best_weights = "C:/out/best.onnx"
        window.on_export_clicked()
        assert len(controller.export_calls) == 1
        args, python, external = controller.export_calls[0]
        assert args["export_format"] == "onnx"
        assert args["weights"] == "C:/out/best.onnx"
        assert external is True
        assert python == "C:/python.exe"
    finally:
        _close(host, window)


def test_rfdetr_export_receives_onnx_in_args_without_a_selector(
    app, tmp_path, monkeypatch
):
    controller = RFDETRController()
    calls = []

    def fake_start_export(manager, args, python, external):
        calls.append((dict(args), python, external))
        return True, ""

    monkeypatch.setattr(controller, "start_export", fake_start_export)
    host = QWidget()
    host.dataset_root = ""
    window = TrainingWindow(
        controller, str(tmp_path / "settings.json"), host
    )
    try:
        window._last_args = {
            "class_name": "RFDETRSegSmall",
            "output_dir": str(tmp_path / "out"),
            "task": "Segment",
        }
        window.best_weights = "C:/out/best.onnx"
        window.on_export_clicked()
        assert len(calls) == 1
        args, _python, external = calls[0]
        assert args["export_format"] == "onnx"
        assert args["weights"] == "C:/out/best.onnx"
        assert args["class_name"] == "RFDETRSegSmall"
        assert external is True
        assert window.export_format_combo.isHidden()
    finally:
        _close(host, window)


def test_export_start_failure_uses_the_existing_export_warning(
    app, tmp_path, monkeypatch
):
    controller = MultiFormatController()
    controller.manager.start_export = lambda *args, **kwargs: (
        False,
        "Export failed",
    )
    host, window = _window(tmp_path, controller)
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, title, message: warnings.append((title, message)),
    )
    try:
        window.best_weights = "C:/out/best.pt"
        window.on_export_clicked()
        assert warnings == [("Export", "Export failed")]
        assert len(controller.selected_calls) == 1
    finally:
        _close(host, window)


# --- export completion: ONNX registration vs non-ONNX artifacts --------------
def test_onnx_export_still_registers_and_loads_the_model(
    app, tmp_path, monkeypatch
):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    lineage_calls = []
    monkeypatch.setattr(
        window,
        "_record_lineage_export",
        lambda model_path, config_path: lineage_calls.append(
            (model_path, config_path)
        ),
    )
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        window.export_format_combo.setCurrentIndex(
            window.export_format_combo.findData("onnx")
        )
        window._on_exported(
            {"model_path": "C:/out/best.onnx", "format": "onnx"}
        )
        assert len(controller.registered) == 1
        assert host.auto_labeling_widget.loaded == ["C:/out/model.yaml"]
        assert lineage_calls == [("C:/out/best.onnx", "C:/out/model.yaml")]
        assert warnings == []
        assert "Applied model configuration: C:/out/model.yaml" in (
            window.metrics_panel.log_text()
        )
    finally:
        _close(host, window)


def test_missing_format_is_treated_as_onnx(app, tmp_path, monkeypatch):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    lineage_calls = []
    monkeypatch.setattr(
        window,
        "_record_lineage_export",
        lambda model_path, config_path: lineage_calls.append(
            (model_path, config_path)
        ),
    )
    try:
        # RF-DETR and pre-T21 managers omit ``format``; both default to ONNX.
        window._on_exported({"model_path": "C:/out/best.onnx"})
        assert len(controller.registered) == 1
        assert host.auto_labeling_widget.loaded == ["C:/out/model.yaml"]
        assert lineage_calls == [("C:/out/best.onnx", "C:/out/model.yaml")]
    finally:
        _close(host, window)


def test_rfdetr_export_without_format_is_registered_as_onnx(
    app, tmp_path, monkeypatch
):
    controller = RFDETRController()
    registered = []

    def fake_register_export(export_data, args):
        registered.append((dict(export_data), dict(args)))
        return "C:/out/model.yaml"

    monkeypatch.setattr(controller, "register_export", fake_register_export)
    host = QWidget()
    host.dataset_root = ""
    host.auto_labeling_widget = FakeWidget()
    window = TrainingWindow(
        controller, str(tmp_path / "settings.json"), host
    )
    try:
        window._last_args = {
            "class_name": "RFDETRSegSmall",
            "output_dir": str(tmp_path / "out"),
        }
        # RF-DETR's manager emits no ``format``: it must take the ONNX path.
        window._on_exported({"model_path": "C:/out/best.onnx"})
        assert len(registered) == 1
        assert host.auto_labeling_widget.loaded == ["C:/out/model.yaml"]
        assert "Applied model configuration: C:/out/model.yaml" in (
            window.metrics_panel.log_text()
        )
    finally:
        _close(host, window)


def test_non_onnx_export_skips_registration_and_records_lineage(
    app, tmp_path, monkeypatch
):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    lineage_calls = []
    monkeypatch.setattr(
        window,
        "_record_lineage_export",
        lambda model_path, config_path: lineage_calls.append(
            (model_path, config_path)
        ),
    )
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        window.export_format_combo.setCurrentIndex(
            window.export_format_combo.findData("engine")
        )
        window._on_exported(
            {"model_path": "C:/out/best.engine", "format": "engine"}
        )

        # No ONNX-only auto-labeling registration, no dialog, no panel load.
        assert controller.registered == []
        assert controller.collect_args_calls == 0
        assert host.auto_labeling_widget.loaded == []
        assert warnings == []

        # T33 lineage still records the exported artifact (no config path).
        assert lineage_calls == [("C:/out/best.engine", "")]

        log = window.metrics_panel.log_text()
        assert "Exported model: C:/out/best.engine" in log
        assert NON_ONNX_LOG % "engine" in log
    finally:
        _close(host, window)


def test_export_event_format_takes_precedence_over_the_selection(
    app, tmp_path, monkeypatch
):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    lineage_calls = []
    monkeypatch.setattr(
        window,
        "_record_lineage_export",
        lambda model_path, config_path: lineage_calls.append(
            (model_path, config_path)
        ),
    )
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        # The event's ``format`` is authoritative, even when the selector
        # still shows ONNX (e.g. it changed while the export was running).
        assert window.selected_export_format() == "onnx"
        window._on_exported(
            {"model_path": "C:/out/best.engine", "format": "engine"}
        )
        assert controller.registered == []
        assert host.auto_labeling_widget.loaded == []
        assert lineage_calls == [("C:/out/best.engine", "")]

        # And an ONNX event registers even if the selector moved on.
        combo = window.export_format_combo
        combo.setCurrentIndex(combo.findData("engine"))
        window._on_exported(
            {"model_path": "C:/out/best.onnx", "format": "onnx"}
        )
        assert len(controller.registered) == 1
        assert host.auto_labeling_widget.loaded == ["C:/out/model.yaml"]
        assert lineage_calls[-1] == ("C:/out/best.onnx", "C:/out/model.yaml")
        assert warnings == []
    finally:
        _close(host, window)


def test_missing_format_uses_the_current_selection(app, tmp_path, monkeypatch):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    lineage_calls = []
    monkeypatch.setattr(
        window,
        "_record_lineage_export",
        lambda model_path, config_path: lineage_calls.append(
            (model_path, config_path)
        ),
    )
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        combo = window.export_format_combo
        combo.setCurrentIndex(combo.findData("openvino"))
        window._on_exported({"model_path": "C:/out/best_openvino_model"})
        assert controller.registered == []
        assert host.auto_labeling_widget.loaded == []
        assert warnings == []
        assert lineage_calls == [("C:/out/best_openvino_model", "")]
        assert NON_ONNX_LOG % "openvino" in window.metrics_panel.log_text()
    finally:
        _close(host, window)


def test_empty_model_path_logs_and_returns(app, tmp_path, monkeypatch):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    lineage_calls = []
    monkeypatch.setattr(
        window,
        "_record_lineage_export",
        lambda model_path, config_path: lineage_calls.append(
            (model_path, config_path)
        ),
    )
    warnings = []
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        window._on_exported({"model_path": "", "format": "engine"})
        assert controller.registered == []
        assert lineage_calls == []
        assert warnings == []
        log = window.metrics_panel.log_text()
        assert log.startswith("Exported model:")
        assert NON_ONNX_LOG % "engine" not in log
    finally:
        _close(host, window)


def test_lineage_failure_does_not_break_a_non_onnx_export(
    app, tmp_path, monkeypatch
):
    controller = MultiFormatController()
    host, window = _window(tmp_path, controller)
    warnings = []

    def boom(*args, **kwargs):
        raise RuntimeError("lineage exploded")

    monkeypatch.setattr(lineage, "record_exported_model", boom)
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        # Pretend the window recorded a run so the export hook takes the
        # real lineage path; the failure must be swallowed.
        window._lineage_run_uuid = "run-1234"
        window._on_exported(
            {"model_path": "C:/out/best.engine", "format": "engine"}
        )
        assert controller.registered == []
        assert warnings == []
        log = window.metrics_panel.log_text()
        assert "Exported model: C:/out/best.engine" in log
        assert NON_ONNX_LOG % "engine" in log
    finally:
        _close(host, window)
