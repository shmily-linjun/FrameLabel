import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import yaml
from PyQt6 import QtCore, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.mainwindow import MainWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_config, "_work_directory", str(tmp_path))
    config_file = tmp_path / ".xanylabelingrc"
    config_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        app_config, "current_config_file", str(config_file)
    )
    settings_class = QtCore.QSettings
    monkeypatch.setattr(
        QtCore,
        "QSettings",
        lambda *args: settings_class(
            str(tmp_path / "settings.ini"), settings_class.Format.IniFormat
        ),
    )
    main_window = MainWindow(
        app, config=copy.deepcopy(load_template_config())
    )
    main_window.resize(1400, 900)
    main_window.show()
    app.processEvents()
    yield main_window, config_file
    view = main_window.labeling_widget.view
    if getattr(view, "evaluation_panel", None) is not None:
        view.evaluation_panel.shutdown()
    view.dirty = False
    main_window.close()
    app.removeEventFilter(view)
    main_window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_custom_model_registration_survives_close(window, tmp_path):
    app = QtWidgets.QApplication.instance()
    main_window, config_file = window
    view = main_window.labeling_widget.view
    model_config = tmp_path / "custom.yaml"
    model_config.write_text(
        "\n".join(
            (
                "type: yolo11",
                "name: demo_model",
                "display_name: Demo Model",
                "model_path: fake.onnx",
                "classes:",
                "- bolt",
            )
        ),
        encoding="utf-8",
    )

    registered = view.auto_labeling_widget.import_custom_model_file(
        str(model_config), load=False
    )
    assert registered is not None
    assert view._config["custom_models"]

    view.dirty = False
    main_window.close()
    app.processEvents()
    persisted = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert [
        item.get("name") for item in persisted.get("custom_models", [])
    ] == ["demo_model"]
