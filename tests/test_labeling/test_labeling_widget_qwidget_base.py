"""T34 regression tests: LabelingWidget inherits QWidget, not LabelDialog."""

from __future__ import annotations

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401 - register Qt icons
from anylabeling.views.labeling.label_widget import LabelingWidget
from anylabeling.views.labeling.label_wrapper import LabelingWrapper
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.widgets.label_dialog import LabelDialog

# Custom methods that previously leaked from LabelDialog onto LabelingWidget.
LEAKED_METHOD_SAMPLE = (
    "pop_up",
    "validate",
    "label_double_clicked",
    "label_clicked",
    "set_category_order",
    "set_dataset_labels",
    "add_label_history",
    "get_flags",
    "set_flags",
)


@pytest.fixture
def wrapper(tmp_path, monkeypatch):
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
    # Production chain: MainWindow(menuBar) <- LabelingWrapper -> LabelingWidget;
    # LW.menu() calls self.parent.parent.menuBar() (wrapper.parent -> QMainWindow).
    outer = QtWidgets.QMainWindow()
    w = LabelingWrapper(outer, config=copy.deepcopy(load_template_config()))
    w._test_outer = outer
    w.resize(1000, 700)
    w.show()
    app.processEvents()
    yield w
    view = w.view
    view.dirty = False
    if getattr(view, "evaluation_panel", None) is not None:
        view.evaluation_panel.shutdown()
    view.closeEvent(QtGui.QCloseEvent())
    w.deleteLater()
    outer.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()


def test_mro_uses_qwidget_not_labeldialog_or_qdialog():
    assert LabelingWidget.__bases__ == (QtWidgets.QWidget,)
    assert issubclass(LabelingWidget, QtWidgets.QWidget)
    assert not issubclass(LabelingWidget, LabelDialog)
    assert LabelDialog not in LabelingWidget.__mro__
    assert QtWidgets.QDialog not in LabelingWidget.__mro__


def test_instance_has_no_leaked_methods_and_child_dialog_intact(wrapper):
    lw = wrapper.view
    assert isinstance(lw, QtWidgets.QWidget)
    assert not isinstance(lw, QtWidgets.QDialog)
    for name in LEAKED_METHOD_SAMPLE:
        assert not hasattr(lw, name), f"leaked method still present: {name}"
    assert not hasattr(lw, "exec")
    assert not hasattr(lw, "accept")

    # The real label-editing child dialog composition is untouched.
    assert isinstance(lw.label_dialog, LabelDialog)
    for name in ("pop_up", "validate", "set_category_order"):
        assert hasattr(lw.label_dialog, name)
    assert lw.label_dialog.pop_up.__self__ is lw.label_dialog
    assert lw.parentWidget() is wrapper


def test_super_init_parent_sets_qt_parent_immediately(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_config, "_work_directory", str(tmp_path))
    monkeypatch.setattr(
        app_config,
        "current_config_file",
        str(tmp_path / "config.yaml"),
    )
    (tmp_path / "config.yaml").write_text("{}", encoding="utf-8")
    settings_class = QtCore.QSettings
    monkeypatch.setattr(
        QtCore,
        "QSettings",
        lambda *args: settings_class(
            str(tmp_path / "settings.ini"), settings_class.Format.IniFormat
        ),
    )
    # LW expects parent to be a LabelingWrapper whose .parent has menuBar().
    outer = QtWidgets.QMainWindow()
    parent = LabelingWrapper(outer, config=copy.deepcopy(load_template_config()))
    lw = LabelingWidget(parent=parent, config=copy.deepcopy(load_template_config()))
    try:
        # Direct constructor (no addWidget/layout yet): parent must already be set
        # by super().__init__(parent).
        assert lw.parentWidget() is parent
        assert isinstance(lw, QtWidgets.QWidget)
        assert not isinstance(lw, QtWidgets.QDialog)
    finally:
        lw.dirty = False
        lw.evaluation_panel.shutdown()
        lw.closeEvent(QtGui.QCloseEvent())
        lw.deleteLater()
        parent.deleteLater()
        outer.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        app.processEvents()


def test_keypress_escape_and_super_paths_work_without_dialog_base(wrapper):
    lw = wrapper.view
    # Escape cancels edit_brush_mode via LW's own branch and accepts event.
    lw.actions.edit_brush_mode.setChecked(True)
    esc = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress,
        Qt.Key.Key_Escape,
        Qt.KeyboardModifier.NoModifier,
    )
    lw.keyPressEvent(esc)
    assert esc.isAccepted()
    assert not lw.actions.edit_brush_mode.isChecked()

    # Non-Escape keys delegate to super().keyPressEvent (QWidget) without error.
    a_key = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress,
        Qt.Key.Key_A,
        Qt.KeyboardModifier.NoModifier,
    )
    lw.keyPressEvent(a_key)

    # Direct Delete reaching keyPressEvent is no longer swallowed by
    # LabelDialog.keyPressEvent's linking_list branch; it forwards cleanly.
    delete_key = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress,
        Qt.Key.Key_Delete,
        Qt.KeyboardModifier.NoModifier,
    )
    lw.keyPressEvent(delete_key)
    # QWidget.keyPressEvent ignores unhandled keys (event.isAccepted() False);
    # previously LabelDialog.keyPressEvent swallowed Delete without ignore().
    assert not delete_key.isAccepted()


def test_labeling_wrapper_close_and_qwidget_lifecycle(wrapper):
    lw = wrapper.view
    lw.dirty = False
    # wrapper.close() triggers QCloseEvent -> LabelingWrapper.closeEvent ->
    # LabelingWidget.closeEvent and returns True when accepted.
    assert wrapper.close() is True
    app = QtWidgets.QApplication.instance()
    app.processEvents()
