"""Both training windows must share one shell (T18/T19 regression).

The user-visible contract: same tabs, same bottom action bar, one
framework-neutral environment block in the Config tab (never in Train), and
labels translated with the shell context even for the Ultralytics subclass.
"""

import pytest
from PyQt6.QtCore import Qt, QTranslator
from PyQt6.QtWidgets import QApplication, QGroupBox, QWidget

from anylabeling.views.training.rfdetr_dialog import RFDETRController
from anylabeling.views.training.training_window import TrainingWindow
from anylabeling.views.training.ultralytics_dialog import UltralyticsDialog
from anylabeling.views.training.ultralytics_page import UltralyticsConfigPage


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _ultralytics(monkeypatch):
    monkeypatch.setattr(
        UltralyticsConfigPage, "detect_environment", lambda self: None
    )
    host = QWidget()
    host.dataset_root = ""
    return host, UltralyticsDialog(host)


def _rfdetr(tmp_path):
    host = QWidget()
    host.dataset_root = ""
    window = TrainingWindow(
        RFDETRController(),
        settings_path=str(tmp_path / "settings.json"),
        parent=host,
    )
    return host, window


def test_both_windows_are_the_same_shell(app, monkeypatch, tmp_path):
    host1, ultra = _ultralytics(monkeypatch)
    host2, rfdetr = _rfdetr(tmp_path)
    try:
        assert isinstance(ultra, TrainingWindow)
        assert isinstance(rfdetr, TrainingWindow)
        ultra_tabs = [
            ultra.tab_widget.tabText(index)
            for index in range(ultra.tab_widget.count())
        ]
        rfdetr_tabs = [
            rfdetr.tab_widget.tabText(index)
            for index in range(rfdetr.tab_widget.count())
        ]
        assert ultra_tabs == rfdetr_tabs
    finally:
        ultra.close()
        rfdetr.close()
        host1.close()
        host2.close()


def test_environment_block_lives_in_the_config_tab(app, monkeypatch, tmp_path):
    host1, ultra = _ultralytics(monkeypatch)
    host2, rfdetr = _rfdetr(tmp_path)
    try:
        for window in (ultra, rfdetr):
            config_tab = window.tab_widget.widget(1)
            train_tab = window.tab_widget.widget(2)
            group = window.findChild(QGroupBox, "trainingEnvironmentGroup")
            assert group is not None
            assert config_tab.isAncestorOf(group)
            assert not train_tab.isAncestorOf(group)
            assert not train_tab.isAncestorOf(window.env_edit)
            assert config_tab.isAncestorOf(window.env_edit)
    finally:
        ultra.close()
        rfdetr.close()
        host1.close()
        host2.close()


def test_ultralytics_labels_use_the_shell_translation_context(
    app, monkeypatch, tmp_path
):
    translator = QTranslator()
    assert translator.load("anylabeling/resources/translations/zh_CN.qm")
    app.installTranslator(translator)
    host, window = _ultralytics(monkeypatch)
    try:
        labels = [
            window.tab_widget.tabText(index)
            for index in range(window.tab_widget.count())
        ]
        assert labels == ["数据", "配置", "训练"]
        assert window.start_btn.text() == "开始训练"
        assert window.env_btn.text() == "浏览"
        assert window.probe_btn.text() == "检测环境"
    finally:
        window.close()
        host.close()
        app.removeTranslator(translator)


def test_start_is_enabled_only_on_the_train_tab(app, monkeypatch, tmp_path):
    host, window = _ultralytics(monkeypatch)
    try:
        assert not window.start_btn.isEnabled()
        window.tab_widget.setCurrentIndex(1)
        assert not window.start_btn.isEnabled()
        window.tab_widget.setCurrentIndex(2)
        assert window.start_btn.isEnabled()
        window.tab_widget.setCurrentIndex(0)
        assert not window.start_btn.isEnabled()
    finally:
        window.close()
        host.close()


def test_training_window_is_a_real_top_level_window(app, monkeypatch):
    host, window = _ultralytics(monkeypatch)
    try:
        assert window.parent() is None
        flags = window.windowFlags()
        assert flags & Qt.WindowType.Window
        assert flags & Qt.WindowType.WindowMinMaxButtonsHint
        assert flags & Qt.WindowType.WindowCloseButtonHint
    finally:
        window.close()
        host.close()
