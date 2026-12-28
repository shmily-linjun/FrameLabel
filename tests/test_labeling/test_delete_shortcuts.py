"""T26/fork.130: Delete / Ctrl+D focus rules.

* Delete with the canvas focused edits objects (existing behaviour).
* Delete with the file table focused moves the selected rows to the recycle
  bin (with confirmation) — plan B confirmed by the user.
* Delete in text fields keeps native editing.
* Ctrl+D duplicates objects only while the canvas owns the keyboard.
* The configurable ``delete_polygon`` shortcut drives both Delete actions.
"""

from __future__ import annotations

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QTest

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.views.labeling.file_list.constants import FILE_COL_NAME
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.db_ui_helpers import login_operator
from tests.test_labeling.test_triage_actions import _make_dataset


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
    window = MainWindow(app, config=copy.deepcopy(load_template_config()))
    window.resize(1500, 900)
    window.show()
    app.processEvents()
    yield window
    window.labeling_widget.view.dirty = False
    window.close()
    app.removeEventFilter(window.labeling_widget.view)
    window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _select_rows(view, rows):
    app = QtWidgets.QApplication.instance()
    table = view.file_list_widget
    view._no_selection_slot = True
    try:
        table.clearSelection()
        flags = (
            QtCore.QItemSelectionModel.SelectionFlag.Select
            | QtCore.QItemSelectionModel.SelectionFlag.Rows
        )
        for row in rows:
            table.selectionModel().select(
                table.model().index(row, FILE_COL_NAME), flags
            )
    finally:
        view._no_selection_slot = False
    table.setFocus()
    app.processEvents()


def _record_status(view, monkeypatch):
    messages = []
    monkeypatch.setattr(
        view,
        "status",
        lambda message, delay=5000: messages.append(message),
    )
    return messages


def test_delete_in_file_table_trashes_selected_rows(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, second, third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    view.dirty = False
    app.processEvents()
    table = view.file_list_widget
    repository = view.dataset_repository
    second_id = repository.find_image("second.png")["id"]
    third_id = repository.find_image("third.png")["id"]
    asked = []

    def confirm(*args, **kwargs):
        asked.append(args)
        return QtWidgets.QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QtWidgets.QMessageBox, "question", confirm)
    _select_rows(view, [1, 2])
    assert app.focusWidget() is table
    assert table.selected_rows() == [1, 2]

    QTest.keyClick(table, QtCore.Qt.Key.Key_Delete)
    app.processEvents()

    assert len(asked) == 1
    assert table.rowCount() == 1
    assert not second.exists() and not third.exists()
    assert (images / ".trash" / str(second_id) / "second.png").is_file()
    assert (images / ".trash" / str(third_id) / "third.png").is_file()
    assert repository.get_image(second_id) is None
    assert repository.get_image(third_id) is None
    assert view.filename == str(first)


def test_delete_in_file_table_can_be_cancelled(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, second, third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    view.dirty = False
    app.processEvents()
    table = view.file_list_widget
    asked = []

    def confirm(*args, **kwargs):
        asked.append(args)
        return QtWidgets.QMessageBox.StandardButton.No

    monkeypatch.setattr(QtWidgets.QMessageBox, "question", confirm)
    _select_rows(view, [1, 2])
    QTest.keyClick(table, QtCore.Qt.Key.Key_Delete)
    app.processEvents()

    assert len(asked) == 1
    assert table.rowCount() == 3
    assert second.exists() and third.exists()
    assert view.dataset_repository.find_image("second.png") is not None


def test_delete_with_canvas_focus_deletes_objects_not_files(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    login_operator(view)
    view.dirty = False
    app.processEvents()
    asked = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *args, **kwargs: asked.append(args)
        or QtWidgets.QMessageBox.StandardButton.Yes,
    )
    canvas = view.canvas
    canvas.setFocus()
    app.processEvents()
    assert app.focusWidget() is canvas
    before = len(canvas.shapes)
    assert before == 3
    canvas.select_shapes([canvas.shapes[0]])
    app.processEvents()
    QTest.keyClick(canvas, QtCore.Qt.Key.Key_Delete)
    app.processEvents()

    assert len(canvas.shapes) == before - 1
    assert view.file_list_widget.rowCount() == 3
    assert first.exists()
    assert asked == []


def test_delete_in_search_box_keeps_native_editing(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, _first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    view.dirty = False
    app.processEvents()
    asked = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *args, **kwargs: asked.append(args)
        or QtWidgets.QMessageBox.StandardButton.Yes,
    )
    search = view.file_search
    search.setText("abc")
    search.setCursorPosition(1)
    search.setFocus()
    app.processEvents()
    assert app.focusWidget() is search
    shapes_before = len(view.canvas.shapes)
    rows_before = view.file_list_widget.rowCount()

    QTest.keyClick(search, QtCore.Qt.Key.Key_Delete)
    app.processEvents()

    assert search.text() == "ac"
    assert len(view.canvas.shapes) == shapes_before
    assert view.file_list_widget.rowCount() == rows_before
    assert asked == []


def test_ctrl_d_only_duplicates_objects_on_canvas(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, _first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    login_operator(view)
    view.dirty = False
    app.processEvents()
    table = view.file_list_widget
    canvas = view.canvas
    canvas.select_shapes([canvas.shapes[0]])
    app.processEvents()
    before = len(canvas.shapes)

    # File table focus: Ctrl+D must not duplicate canvas objects.
    _select_rows(view, [0])
    assert app.focusWidget() is table
    QTest.keyClick(
        table, QtCore.Qt.Key.Key_D, QtCore.Qt.KeyboardModifier.ControlModifier
    )
    app.processEvents()
    assert len(canvas.shapes) == before
    assert table.rowCount() == 3

    # Canvas focus: Ctrl+D duplicates the selected object.
    canvas.setFocus()
    canvas.select_shapes([canvas.shapes[0]])
    app.processEvents()
    assert app.focusWidget() is canvas
    QTest.keyClick(
        canvas, QtCore.Qt.Key.Key_D, QtCore.Qt.KeyboardModifier.ControlModifier
    )
    app.processEvents()
    assert len(canvas.shapes) == before + 1
    assert view.file_list_widget.rowCount() == 3


def test_delete_shortcut_is_configurable_and_shared_with_file_table(
    window, tmp_path
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, _first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    app.processEvents()
    portable = QtGui.QKeySequence.SequenceFormat.PortableText
    # Qt normalizes the "Delete" key to its portable name "Del".
    assert view.actions.delete.shortcut().toString(portable) == "Del"
    assert view.files.delete_action.shortcut().toString(portable) == "Del"

    view._settings_runtime_applier.apply_shortcuts(
        "shortcuts.delete_polygon", "Backspace"
    )
    app.processEvents()
    assert view.actions.delete.shortcut().toString(portable) == "Backspace"
    assert view.files.delete_action.shortcut().toString(portable) == "Backspace"

    view._settings_runtime_applier.apply_shortcuts(
        "shortcuts.delete_polygon", ""
    )
    app.processEvents()
    assert view.actions.delete.shortcut().toString(portable) == ""
    assert view.files.delete_action.shortcut().toString(portable) == ""


def test_file_table_delete_without_selection_or_dataset_reports_status(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, _first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    view.dirty = False
    app.processEvents()
    table = view.file_list_widget
    statuses = _record_status(view, monkeypatch)
    asked = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *args, **kwargs: asked.append(args)
        or QtWidgets.QMessageBox.StandardButton.Yes,
    )

    table.clearSelection()
    table.setFocus()
    app.processEvents()
    QTest.keyClick(table, QtCore.Qt.Key.Key_Delete)
    app.processEvents()
    assert statuses[-1] == (
        "Select one or more images to move to the recycle bin."
    )
    assert asked == []
    assert table.rowCount() == 3

    view.files.delete_selected_rows()
    assert statuses[-1] == (
        "Select one or more images to move to the recycle bin."
    )

    # Without a dataset the shortcut is a safe no-op that never touches files.
    monkeypatch.setattr(view, "dataset_repository", None)
    view.files.delete_selected_rows()
    assert statuses[-1] == (
        "Open a dataset before moving images to the recycle bin."
    )
    assert asked == []
    assert table.rowCount() == 3
