"""T12 plan B (fork.134): multiple main windows, different datasets.

Plan B scope:
* each main window owns its own dataset connection and view state;
* one dataset is exclusive to one window (a second window is sent to the
  owner); same-dataset concurrency/write conflicts are the next phase;
* application-level state (shortcuts, theme choice, process-wide operator
  session) is shared and stays in sync across windows;
* closing one window keeps the other windows and their datasets alive; the
  T23 "training sessions close with the application" rule only runs when the
  last main window closes.
"""

from __future__ import annotations

import copy
import os
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.views.labeling import appearance as appearance_module
from anylabeling.views.labeling import label_widget as label_widget_module
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.mainwindow import MainWindow
from anylabeling.views.window_manager import get_window_manager
from tests.test_labeling.db_ui_helpers import login_operator


def _make_images(root, *names):
    root.mkdir(parents=True, exist_ok=True)
    for name in names:
        Image.new("RGB", (32, 32), (10, 20, 30)).save(root / name)
    return root


def _close_all(app):
    manager = get_window_manager(app)
    for win in list(manager.windows()):
        try:
            win.labeling_widget.view.operator_service.session.logout()
        except Exception:  # noqa: BLE001 - cleanup must not mask failures
            pass
        try:
            win.labeling_widget.view.dirty = False
            win.close()
        except Exception:  # noqa: BLE001 - cleanup must not mask failures
            pass
    app.processEvents()
    for win in list(manager.windows()):
        try:
            app.removeEventFilter(win.labeling_widget.view)
            win.deleteLater()
        except Exception:  # noqa: BLE001
            pass
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()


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
    _close_all(app)


def _view(window):
    return window.labeling_widget.view


def test_new_window_action_creates_an_independent_window(window):
    app = QtWidgets.QApplication.instance()
    view = _view(window)
    manager = get_window_manager(app)
    assert window.new_window_action.text() == "New Window"
    assert window.new_window_action in view.menus.file.actions()
    assert manager.windows() == [window]

    window.new_window_action.trigger()
    app.processEvents()

    windows = manager.windows()
    assert len(windows) == 2
    second = next(item for item in windows if item is not window)
    second_view = _view(second)
    assert second.isVisible()
    assert second_view is not view
    assert second_view.dataset_root is None
    # Operator session is process-wide by design (T12: shared, not copied).
    assert second_view.operator_service is view.operator_service
    second_view.dirty = False
    second.close()
    app.processEvents()
    assert manager.windows() == [window]


def test_two_windows_open_different_datasets_with_independent_connections(
    window, tmp_path
):
    app = QtWidgets.QApplication.instance()
    manager = get_window_manager(app)
    first = _make_images(tmp_path / "dataset_a", "a1.png", "a2.png")
    second_root = _make_images(tmp_path / "dataset_b", "b1.png")
    second = window.open_new_window()
    app.processEvents()
    first_view = _view(window)
    second_view = _view(second)

    first_view.import_image_folder(str(first))
    second_view.import_image_folder(str(second_root))
    app.processEvents()

    assert first_view.dataset_root == str(first.resolve())
    assert second_view.dataset_root == str(second_root.resolve())
    assert first_view.dataset_repository is not second_view.dataset_repository
    assert first_view.dataset_database is not second_view.dataset_database
    assert (
        first_view.dataset_database.path
        != second_view.dataset_database.path
    )
    assert first_view.file_list_widget.rowCount() == 2
    assert second_view.file_list_widget.rowCount() == 1
    assert manager.dataset_owner(first) is window
    assert manager.dataset_owner(second_root) is second
    assert "dataset_a" in window.windowTitle()
    assert "dataset_b" in second.windowTitle()

    # A write in window 1 must not touch window 2's connection/dataset.
    repo = first_view.dataset_repository
    row = repo.list_images()[0]
    annotation = repo.load_annotation(row["id"])
    annotation.tags = ["only-a"]
    repo.save_annotation(row["id"], annotation)
    assert "only-a" in repo.load_annotation(row["id"]).tags
    other_repo = second_view.dataset_repository
    other_row = other_repo.list_images()[0]
    assert other_repo.load_annotation(other_row["id"]).tags == []

    second_view.dirty = False
    second.close()
    app.processEvents()
    assert manager.windows() == [window]
    assert manager.dataset_owner(second_root) is None
    assert first_view.dataset_repository is not None
    assert first_view.file_list_widget.rowCount() == 2


def test_same_dataset_is_blocked_in_second_window_until_released(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    manager = get_window_manager(app)
    dataset_a = _make_images(tmp_path / "dataset_a", "a1.png")
    dataset_b = _make_images(tmp_path / "dataset_b", "b1.png")
    second = window.open_new_window()
    app.processEvents()
    first_view = _view(window)
    second_view = _view(second)

    first_view.import_image_folder(str(dataset_a))
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is window

    messages = []
    monkeypatch.setattr(
        second_view,
        "status",
        lambda message, delay=5000: messages.append(message),
    )
    second_view.import_image_folder(str(dataset_a))
    app.processEvents()
    assert second_view.dataset_root is None
    assert messages[-1] == (
        "This dataset is already open in another window."
    )
    assert manager.dataset_owner(dataset_a) is window
    assert first_view.file_list_widget.rowCount() == 1

    # Switching the owning window to another dataset releases the first one.
    first_view.import_image_folder(str(dataset_b))
    app.processEvents()
    assert first_view.dataset_root == str(dataset_b.resolve())
    assert manager.dataset_owner(dataset_a) is None
    assert manager.dataset_owner(dataset_b) is window

    second_view.import_image_folder(str(dataset_a))
    app.processEvents()
    assert second_view.dataset_root == str(dataset_a.resolve())
    assert second_view.file_list_widget.rowCount() == 1
    assert manager.dataset_owner(dataset_a) is second
    assert first_view.dataset_root == str(dataset_b.resolve())

    second_view.dirty = False
    second.close()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is None


def test_closing_one_window_keeps_the_other_window_and_dataset(window, tmp_path):
    app = QtWidgets.QApplication.instance()
    manager = get_window_manager(app)
    dataset_a = _make_images(tmp_path / "dataset_a", "a1.png")
    dataset_b = _make_images(tmp_path / "dataset_b", "b1.png")
    second = window.open_new_window()
    app.processEvents()
    first_view = _view(window)
    second_view = _view(second)
    first_view.import_image_folder(str(dataset_a))
    second_view.import_image_folder(str(dataset_b))
    app.processEvents()
    assert manager.other_visible_windows(window) == [second]

    first_view.dirty = False
    window.close()
    app.processEvents()

    assert second.isVisible()
    assert manager.windows() == [second]
    assert manager.dataset_owner(dataset_a) is None
    assert manager.dataset_owner(dataset_b) is second
    assert second_view.dataset_repository is not None
    assert second_view.file_list_widget.rowCount() == 1
    second_view.dirty = False
    second.close()
    app.processEvents()
    assert manager.windows() == []


def test_saved_shortcuts_apply_to_every_open_window(window):
    app = QtWidgets.QApplication.instance()
    second = window.open_new_window()
    app.processEvents()
    first_view = _view(window)
    second_view = _view(second)
    first_view._settings_controller.update_field(
        "shortcuts.open_next", "Ctrl+Alt+F9", schedule_save=False
    )
    first_view._settings_controller.save_now()
    app.processEvents()

    fmt = QtGui.QKeySequence.SequenceFormat.PortableText
    assert first_view.actions.open_next_image.shortcut().toString(fmt) == (
        "Ctrl+Alt+F9"
    )
    assert second_view.actions.open_next_image.shortcut().toString(fmt) == (
        "Ctrl+Alt+F9"
    )
    assert first_view._config["shortcuts"]["open_next"] == "Ctrl+Alt+F9"
    assert second_view._config["shortcuts"]["open_next"] == "Ctrl+Alt+F9"


def test_theme_choice_syncs_to_other_windows(window):
    app = QtWidgets.QApplication.instance()
    second = window.open_new_window()
    app.processEvents()
    first_view = _view(window)
    second_view = _view(second)
    current = first_view._config.get("theme", "auto")
    target = "dark" if current != "dark" else "light"
    first_view._theme_actions[target].setChecked(True)

    with patch.object(
        QtWidgets.QDialog,
        "exec",
        return_value=QtWidgets.QDialog.DialogCode.Accepted,
    ), patch.object(appearance_module, "Popup") as popup:
        first_view._on_theme_changed(target)
    app.processEvents()

    assert first_view._config["theme"] == target
    assert second_view._config["theme"] == target
    assert first_view._theme_actions[target].isChecked()
    assert second_view._theme_actions[target].isChecked()
    if current in second_view._theme_actions:
        assert not second_view._theme_actions[current].isChecked()
    popup.return_value.show_popup.assert_called_once()


def test_operator_session_is_shared_across_windows(window):
    app = QtWidgets.QApplication.instance()
    second = window.open_new_window()
    app.processEvents()
    first_view = _view(window)
    second_view = _view(second)
    assert not second_view.operator_gate.logged_in()

    login_operator(first_view, name="tester")
    app.processEvents()
    assert second_view.operator_gate.logged_in()
    assert "tester" in second_view.operator_bar.state_label.text()

    first_view.operator_service.session.logout()
    app.processEvents()
    assert not second_view.operator_gate.logged_in()
    assert "Not logged in" in second_view.operator_bar.state_label.text()


def test_training_windows_close_only_with_the_last_main_window(
    window, monkeypatch
):
    """T23 exit handling stays app-exit scoped when several windows exist."""

    app = QtWidgets.QApplication.instance()
    second = window.open_new_window()
    app.processEvents()
    calls = []

    class _FakeTrainingWindow:
        def prepare_for_application_close(self):
            calls.append("prepare")
            return True

        def close(self):
            calls.append("close")

    monkeypatch.setattr(
        label_widget_module,
        "_training_window_candidates",
        lambda _host: [_FakeTrainingWindow()],
    )

    _view(window).dirty = False
    window.close()
    app.processEvents()
    assert calls == []
    assert second.isVisible()

    _view(second).dirty = False
    second.close()
    app.processEvents()
    assert calls == ["prepare", "close"]
