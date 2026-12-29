"""T12 multi-window tests (plan B fork.134 + phase 2A fork.137).

Plan B scope:
* each main window owns its own dataset connection and view state;
* T12 phase 2A adds same-dataset viewing: the first window is the single
  writer, additional windows open the dataset read-only and refresh from the
  writer; "Take Over Editing" transfers the writer role explicitly;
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
from anylabeling.views.labeling.schema import IMAGE_TAGS_FIELD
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


def test_second_window_opens_same_dataset_read_only_and_refreshes(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    manager = get_window_manager(app)
    dataset_a = _make_images(tmp_path / "dataset_a", "a1.png", "a2.png")
    second = window.open_new_window()
    app.processEvents()
    first_view = _view(window)
    second_view = _view(second)

    first_view.import_image_folder(str(dataset_a))
    app.processEvents()
    second_view.import_image_folder(str(dataset_a))
    app.processEvents()

    # The first window keeps the single writer role; the second is a viewer.
    assert manager.dataset_owner(dataset_a) is window
    assert manager.dataset_readers(dataset_a) == [second]
    assert manager.dataset_mode(window, dataset_a) == "writer"
    assert manager.dataset_mode(second, dataset_a) == "reader"
    assert first_view.dataset_read_only is False
    assert second_view.dataset_read_only is True
    assert second_view.dataset_database.read_only is True
    assert first_view.dataset_database.read_only is False
    assert second_view.file_list_widget.rowCount() == 2
    assert "dataset_a" in second.windowTitle()
    assert "[Read-only]" in second.windowTitle()
    assert second.take_over_action.isEnabled()
    assert second.refresh_action.isEnabled()
    assert second_view.actions.export_yolo_hbb_annotation.isEnabled()
    assert second_view.actions.ultralytics_train.isEnabled()
    assert not second_view.actions.save.isEnabled()
    assert not second_view.actions.import_files.isEnabled()
    assert not second_view.actions.open.isEnabled()
    assert not second_view.actions.dataset_center.isEnabled()
    assert not second_view.actions.show_trash.isEnabled()
    assert not second_view.actions.upload_yolo_hbb_annotation.isEnabled()
    assert not second_view.actions.delete_image_file.isEnabled()
    assert not second_view.actions.triage_approve.isEnabled()
    assert not second_view.actions.toggle_auto_labeling_widget.isEnabled()
    assert not second_view.actions.run_all_images.isEnabled()
    assert second_view.canvas.is_read_only()
    assert all(
        not radio.isEnabled()
        for radio in second_view.canvas_adjustment.review_radios.values()
    )

    # Read-only mutation entry points are blocked (not only the QActions).
    messages = []
    monkeypatch.setattr(
        second_view,
        "status",
        lambda message, delay=5000: messages.append(message),
    )
    second_view.files.set_split(0, "val")
    assert messages[-1] == "Read-only window: take over editing first."
    assert second_view.dataset_repository.list_images()[0]["split"] == "none"
    assert second_view.save_file() is False
    assert messages[-1] == "Read-only window: take over editing first."
    assert second_view.apply_triage_action("approve") is None
    assert second_view.import_images_dialog() is None
    assert second_view.delete_file() is False
    assert second_view.files.trash_rows([0]) is None
    second_view.files.set_tags_rows([0])
    second_view.auto_labeling_widget.run_prediction()
    assert messages[-1] == "Read-only window: take over editing first."
    assert second_view.evaluation_panel.run_button.isEnabled() is False
    assert second_view.dataset_repository.list_images()[0]["state"] == "unlabeled"

    # Login must not unlock a read-only viewer.
    login_operator(second_view, name="viewer")
    app.processEvents()
    assert second_view.operator_gate.logged_in()
    assert not second_view.actions.edit.isEnabled()
    assert not second_view.actions.save.isEnabled()
    assert second_view.canvas.is_read_only()
    assert second_view._ensure_operator() is False
    assert messages[-1] == "Read-only window: take over editing first."
    second_view.operator_service.session.logout()
    app.processEvents()

    # The writer commits; the viewer catches up on demand and via polling.
    first_view.files.set_split(0, "val")
    app.processEvents()
    second.refresh_action.trigger()
    app.processEvents()
    assert second_view.files.table.item(0, 4).text() == second_view.files.split_text(
        "val"
    )
    assert second_view.dataset_repository.list_images()[0]["split"] == "val"
    assert second_view.filename == second_view._file_path_at(0)

    # A writer commit refreshes the active viewer inside one timer tick.
    image = second_view.dataset_repository.list_images()[0]
    annotation = first_view.dataset_repository.load_annotation(image["id"])
    annotation.tags = ["from-writer"]
    first_view.dataset_repository.save_annotation(image["id"], annotation)
    monkeypatch.setattr(second, "isActiveWindow", lambda: True)
    second._poll_read_only_dataset()
    app.processEvents()
    assert second_view.other_data[IMAGE_TAGS_FIELD] == ["from-writer"]

    # Current image and search filter survive a refresh.
    second_view.file_search.setText("a1")
    second_view.file_search_changed()
    app.processEvents()
    assert second_view.file_list_widget.rowCount() == 1
    second_view.file_list_widget.setCurrentRow(0)
    app.processEvents()
    current = second_view.filename
    assert current is not None
    first_view.files.set_split(0, "test")
    app.processEvents()
    second.refresh_action.trigger()
    app.processEvents()
    assert second_view.filename == current
    assert second_view.file_search.text() == "a1"
    assert second_view.file_list_widget.rowCount() == 1
    assert second_view.files.table.item(0, 4).text() == second_view.files.split_text(
        "test"
    )

    second_view.dirty = False
    second.close()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is window
    assert manager.dataset_readers(dataset_a) == []

    # Closing the writer leaves the viewer read-only until it takes over.
    first_view.dirty = False
    window.close()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is None


def test_take_over_editing_transfers_writer_role(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    manager = get_window_manager(app)
    dataset_a = _make_images(tmp_path / "dataset_a", "a1.png")
    second = window.open_new_window()
    app.processEvents()
    first_view = _view(window)
    second_view = _view(second)
    first_view.import_image_folder(str(dataset_a))
    second_view.import_image_folder(str(dataset_a))
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is window
    assert second_view.dataset_read_only is True

    # The old writer's unsaved edits cancel takeover; roles stay unchanged.
    original_may_continue = first_view.may_continue
    monkeypatch.setattr(
        second_view,
        "status",
        lambda message, delay=5000: setattr(
            second_view, "_last_status", message
        ),
    )
    first_view.dirty = True
    monkeypatch.setattr(first_view, "may_continue", lambda: False)
    second_view.take_over_editing()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is window
    assert second_view.dataset_read_only is True
    assert first_view.dataset_read_only is False
    assert getattr(second_view, "_last_status", "").startswith(
        "Take over editing cancelled."
    )
    first_view.dirty = False
    monkeypatch.setattr(first_view, "may_continue", original_may_continue)

    # Training/evaluation in the old writer blocks takeover.
    monkeypatch.setattr(first_view, "has_active_training", lambda: True)
    second_view.take_over_editing()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is window
    assert getattr(second_view, "_last_status", "").startswith(
        "Another window is training or evaluating"
    )
    monkeypatch.setattr(first_view, "has_active_training", lambda: False)

    # Explicit takeover transfers the writer role and updates both windows.
    # Simulate "Discard" in the old writer's unsaved-edits prompt: the dirty
    # buffer must not block the demotion.
    first_view.dirty = True
    monkeypatch.setattr(first_view, "may_continue", lambda: True)
    second.take_over_action.trigger()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is second
    assert manager.dataset_mode(second, dataset_a) == "writer"
    assert manager.dataset_mode(window, dataset_a) == "reader"
    assert second_view.dataset_read_only is False
    assert first_view.dataset_read_only is True
    assert first_view.dirty is False
    assert second.take_over_action.isEnabled() is False
    assert first_view.actions.save.isEnabled() is False
    assert "[Read-only]" in window.windowTitle()
    assert "[Read-only]" not in second.windowTitle()
    assert first_view.canvas.is_read_only() is True
    assert second_view.actions.import_files.isEnabled()
    assert not first_view.actions.import_files.isEnabled()

    # The new writer can write; the demoted window is blocked.
    second_view.files.set_split(0, "val")
    app.processEvents()
    assert second_view.dataset_repository.list_images()[0]["split"] == "val"
    messages = []
    monkeypatch.setattr(
        first_view,
        "status",
        lambda message, delay=5000: messages.append(message),
    )
    first_view.files.set_split(0, "test")
    assert first_view.dataset_repository.list_images()[0]["split"] == "val"
    assert messages[-1] == "Read-only window: take over editing first."

    # A demoted writer can take the role back.
    first_view.take_over_editing()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is window
    assert second_view.dataset_read_only is True
    assert first_view.dataset_read_only is False

    # The viewer remains read-only when the writer closes, and can then take
    # over without an old writer to demote.
    first_view.dirty = False
    window.close()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is None
    assert second_view.dataset_read_only is True
    second_view.take_over_editing()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is second
    assert second_view.dataset_read_only is False
    assert second_view.dataset_database.read_only is False
    second_view.dirty = False
    second.close()
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is None


def test_reader_switching_dataset_keeps_original_writer(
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
    second_view.import_image_folder(str(dataset_a))
    app.processEvents()

    # A reader that opens an unowned dataset becomes that dataset's writer
    # without disturbing the first writer.
    second_view.import_image_folder(str(dataset_b))
    app.processEvents()
    assert second_view.dataset_root == str(dataset_b.resolve())
    assert second_view.dataset_read_only is False
    assert manager.dataset_owner(dataset_b) is second
    assert manager.dataset_owner(dataset_a) is window
    assert manager.dataset_readers(dataset_a) == []
    assert first_view.dataset_root == str(dataset_a.resolve())

    # Switching the original writer away releases dataset A, so the reader
    # can reopen it as writer.
    first_view.import_image_folder(str(dataset_b))
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is None
    assert manager.dataset_readers(dataset_b) == [window]
    second_view.import_image_folder(str(dataset_a))
    app.processEvents()
    assert manager.dataset_owner(dataset_a) is second
    assert second_view.dataset_read_only is False
    assert first_view.dataset_read_only is True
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
