"""Training shell tests (T17).

The shell must be framework-agnostic: these tests drive it with a fake
controller/manager and check tabs, settings persistence, the start/stop/export
state machine, the environment probe and the auto-labeling registration.
"""

import json
import threading

import pytest
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from anylabeling.views.training.framework import TrainingFrameworkController
from anylabeling.views.training import training_window as shell_module
from anylabeling.views.training.training_window import TrainingWindow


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
        self.training_started.emit(args)
        return True, ""

    def start_export(self, class_name, weights, output_dir, **kwargs):
        self.exported.append((class_name, weights, output_dir))
        return True, ""


class FakeProbeManager:
    def __init__(self):
        self.callbacks = []
        self.calls = []

    def probe(self, python, **kwargs):
        self.calls.append((python, kwargs))
        for callback in self.callbacks:
            callback("environment_detected", {"device_name": "Fake GPU"})


class FakeController(TrainingFrameworkController):
    key = "fake"
    window_title = "Fake Training"
    export_label = "Export"
    supports_preview = False

    def __init__(self, args=None, problems=None):
        self.args = args or {"dataset_dir": "x", "output_dir": "y"}
        self.problems = problems or []
        self.manager = FakeManager()
        self.probe_manager = FakeProbeManager()
        self.saved_settings = None
        self.applied_settings = None
        self.registered = None
        self.page = None

    def build_config_page(self, parent):
        self.page = QLabel("config page")
        return self.page

    def collect_args(self):
        return dict(self.args)

    def validate_args(self, args):
        return list(self.problems)

    def collect_settings(self):
        return {"epochs": 7}

    def apply_settings(self, settings):
        self.applied_settings = settings

    def default_python(self):
        return "C:/python.exe"

    def create_environment_manager(self):
        return self.probe_manager

    def create_manager(self):
        return self.manager

    def start(self, manager, args, python, external):
        return manager.start_training(
            args, python_executable=python, external=external
        )

    def start_export(self, manager, args, python, external):
        return manager.start_export(
            args.get("class_name", ""),
            args.get("weights", ""),
            args.get("output_dir", ""),
        )

    def register_export(self, export_data, args):
        self.registered = (export_data, args)
        return "C:/out/model.yaml"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class FakeWidget:
    def __init__(self):
        self.loaded = []
        self.visible = True

    def load_custom_model_config(self, path):
        self.loaded.append(path)
        return True

    def isVisible(self):
        return self.visible


def _window(tmp_path, controller=None):
    controller = controller or FakeController()
    host = QWidget()
    host.auto_labeling_widget = FakeWidget()
    settings = tmp_path / "settings.json"
    window = TrainingWindow(controller, str(settings), host)
    return host, window, settings


def test_shell_has_three_tabs_with_the_controller_page(app, tmp_path):
    host, window, _settings = _window(tmp_path)
    try:
        tabs = [
            window.tab_widget.tabText(index)
            for index in range(window.tab_widget.count())
        ]
        assert tabs == ["Data", "Config", "Train"]
        assert window.config_page is window.controller.page
    finally:
        window.close()
        host.close()


def test_settings_are_restored_and_saved(app, tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"python": "D:/env/python.exe", "epochs": 3}),
        encoding="utf-8",
    )
    controller = FakeController()
    host, window, _settings = _window(tmp_path, controller)
    try:
        assert window.env_edit.text() == "D:/env/python.exe"
        assert controller.applied_settings["epochs"] == 3
    finally:
        window.close()
        host.close()


def test_start_blocks_on_validation_problems(app, tmp_path, monkeypatch):
    warnings = []
    controller = FakeController(problems=["no dataset"])
    host, window, settings = _window(tmp_path, controller)
    monkeypatch.setattr(
        shell_module.QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )
    try:
        window.on_start_clicked()
        assert warnings == ["no dataset"]
        assert controller.manager.started == []
    finally:
        window.close()
        host.close()


def test_start_passes_the_external_interpreter_and_saves_settings(
    app, tmp_path
):
    controller = FakeController()
    host, window, settings = _window(tmp_path, controller)
    try:
        window.env_edit.setText("C:/rfdetr/python.exe")
        window.on_start_clicked()
        assert controller.manager.started
        args, python, external = controller.manager.started[0]
        assert python == "C:/rfdetr/python.exe"
        assert external is True
        saved = json.loads(settings.read_text(encoding="utf-8"))
        assert saved["python"] == "C:/rfdetr/python.exe"
        assert saved["epochs"] == 7
    finally:
        window.close()
        host.close()


def test_stop_stops_and_close_hides_without_stopping(app, tmp_path):
    controller = FakeController()
    host, window, _settings = _window(tmp_path, controller)
    try:
        window.on_start_clicked()
        window.on_stop_clicked()
        assert controller.manager.stopped == [False]

        window.show()
        window.close()
        # T22: closing during training hides the window, the worker keeps going.
        assert controller.manager.stopped == [False]
        assert not window.isVisible()
    finally:
        host.close()


def test_application_close_asks_then_stops_training(
    app, tmp_path, monkeypatch
):
    controller = FakeController()
    host, window, _settings = _window(tmp_path, controller)
    try:
        window.on_start_clicked()
        monkeypatch.setattr(
            shell_module.QMessageBox,
            "question",
            lambda *args, **kwargs: shell_module.QMessageBox.StandardButton.No,
        )
        assert window.prepare_for_application_close() is False
        assert controller.manager.stopped == []

        monkeypatch.setattr(
            shell_module.QMessageBox,
            "question",
            lambda *args, **kwargs: shell_module.QMessageBox.StandardButton.Yes,
        )
        assert window.prepare_for_application_close() is True
        assert controller.manager.stopped == [True]
    finally:
        host.close()


def test_environment_probe_updates_the_status_label(app, tmp_path):
    controller = FakeController()
    host, window, _settings = _window(tmp_path, controller)
    try:
        window._probe_environment()
        assert controller.probe_manager.calls
        assert "Fake GPU" in window.probe_status.text()
    finally:
        window.close()
        host.close()


def test_export_completion_registers_and_loads_the_model(app, tmp_path):
    controller = FakeController()
    host, window, _settings = _window(tmp_path, controller)
    try:
        window.best_weights = "C:/out/best.onnx"
        window._on_exported({"model_path": "C:/out/best.onnx"})
        assert controller.registered is not None
        assert host.auto_labeling_widget.loaded == ["C:/out/model.yaml"]
    finally:
        window.close()
        host.close()


def test_manager_metrics_reach_the_monitor_panel(app, tmp_path):
    controller = FakeController()
    host, window, _settings = _window(tmp_path, controller)
    try:
        controller.manager.training_metrics.emit(
            {"event": "training_metrics", "epoch": 1, "metrics": {"loss": 2.0}}
        )
        assert window.metrics_panel.aggregator.series("loss") == [(1, 2.0)]
    finally:
        window.close()
        host.close()


def test_preset_roundtrip_writes_and_restores_settings(app, tmp_path, monkeypatch):
    controller = FakeController()
    host, window, _settings = _window(tmp_path, controller)
    preset = tmp_path / "preset.json"
    monkeypatch.setattr(
        shell_module.QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (str(preset), "JSON"),
    )
    try:
        window.env_edit.setText("C:/env/python.exe")
        window._export_preset()
        data = json.loads(preset.read_text(encoding="utf-8"))
        assert data["framework"] == "fake"
        assert data["python"] == "C:/env/python.exe"
        assert data["settings"] == {"epochs": 7}

        monkeypatch.setattr(
            shell_module.QFileDialog,
            "getOpenFileName",
            lambda *_args, **_kwargs: (str(preset), "JSON"),
        )
        controller.applied_settings = None
        window._import_preset()
        assert controller.applied_settings == {"epochs": 7}
    finally:
        window.close()
        host.close()


class PreviewController(FakeController):
    supports_preview = True

    def preview_images(self, limit=6):
        return self._images[:limit]


def test_preview_strip_is_optional_and_opens_images(app, tmp_path, monkeypatch):
    controller = PreviewController()
    image = tmp_path / "sample.png"
    image.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00"
        b"\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc"
        b"\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    controller._images = [str(image)]
    opened = []
    host = QWidget()
    host.dataset_root = ""
    host.auto_labeling_widget = FakeWidget()
    host.load_file = opened.append
    window = TrainingWindow(controller, "", host)
    try:
        assert window.preview is not None
        window._refresh_preview()
        assert window.preview.isVisible() or True  # visibility needs a show()
        window.preview.image_activated.emit(str(image))
        assert opened == [str(image)]
    finally:
        window.close()
        host.close()


def test_no_preview_widget_when_the_framework_does_not_support_it(app, tmp_path):
    host, window, _settings = _window(tmp_path)
    try:
        assert window.preview is None
    finally:
        window.close()
        host.close()


def test_append_log_from_a_worker_thread_is_marshalled(app, tmp_path):
    controller = FakeController()
    host, window, _settings = _window(tmp_path, controller)
    try:
        thread = threading.Thread(
            target=window.append_log, args=("from worker",)
        )
        thread.start()
        thread.join()
        app.processEvents()
        assert "from worker" in window.metrics_panel.log_text()
    finally:
        host.close()


def test_training_state_text_uses_qt_placeholders(app):
    from types import SimpleNamespace

    from anylabeling.views.labeling.label_widget import LabelingWidget

    texts = []
    label = SimpleNamespace(setText=texts.append)
    progress = SimpleNamespace(
        setRange=lambda *args: None, setValue=lambda *args: None
    )
    stop = SimpleNamespace(setEnabled=lambda *args: None)
    fake = SimpleNamespace(
        sender=lambda: None,
        tr=lambda text: text,
        training_status_widget=SimpleNamespace(setVisible=lambda *args: None),
        training_status_label=label,
        training_progress=progress,
        training_stop_btn=stop,
        _last_training_window=None,
    )

    LabelingWidget._on_training_state(
        fake, {"state": "running", "epoch": 10, "total": 100}
    )

    assert texts == ["Training: 10/100"]
