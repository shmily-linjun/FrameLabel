"""T29 Batch 3c: JSON-only image-level ``checked`` is removed.

The legacy XLABEL ``checked`` field is input-only and is ignored: the dataset
database has no ``checked`` column, saving never writes one and an old value
does not reach the annotation payload.  The checked review actions, menu,
shortcuts, status helpers and the file-table checkbox/tooltip are gone.  T32
adds the replacement image-level review state (``image_file.state``, schema
v5) with its own Triage menu; object-level ``review_status`` is retained.
"""

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling import config as app_config
from anylabeling.app_info import __appname__
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset.schema import SCHEMA_VERSION
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.status import DocumentStatus
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.db_ui_helpers import (
    json_snapshot,
    load_annotation,
    login_operator,
    open_image,
    write_image,
    write_xlabel_json,
)

_REMOVED_ACTION_NAMES = (
    "toggle_annotation_checked",
    "clear_annotation_checked",
    "fail_annotation_checked",
    "open_next_unchecked_image",
    "open_prev_unchecked_image",
)

_REMOVED_WIDGET_API = (
    "_annotation_checked",
    "_annotation_checked_text",
    "_update_annotation_checked_action",
    "_update_current_file_checked_item",
    "_file_item_annotation_checked",
    "_label_file_checked",
    "_set_file_item_checked",
    "_sync_annotation_checked_state",
    "set_annotation_checked",
    "open_next_unchecked_image",
    "open_prev_unchecked_image",
)

_REMOVED_SHORTCUTS = (
    "Ctrl+Shift+A",
    "Ctrl+Shift+D",
    "Ctrl+Alt+U",
    "Ctrl+Alt+J",
    "Ctrl+Alt+K",
)

_REMOVED_SHORTCUT_KEYS = (
    "open_next_unchecked",
    "open_prev_unchecked",
    "toggle_annotation_checked",
    "clear_annotation_checked",
    "fail_annotation_checked",
)

_REMOVED_ACTION_TEXTS = (
    "Check Passed",
    "Check Failed",
    "Unchecked",
    "Check Status",
    "Next Unchecked Image",
    "Prev Unchecked Image",
)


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
    window.resize(1600, 1000)
    window.show()
    app.processEvents()
    yield window
    window.labeling_widget.view.dirty = False
    window.close()
    app.removeEventFilter(window.labeling_widget.view)
    window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _legacy_folder(tmp_path):
    """Write one legacy XLABEL image whose old ``checked`` values must be ignored."""

    folder = tmp_path / "legacy"
    path = write_image(folder / "image.png", (64, 64), (255, 255, 255))
    write_xlabel_json(
        folder / "image.json",
        {
            "version": "4.3.2",
            "flags": {},
            "shapes": [
                {
                    "label": "object_0",
                    "points": [[1, 1], [60, 1], [60, 60], [1, 60]],
                    "shape_type": "rectangle",
                    "flags": {},
                    "review_status": "missed",
                }
            ],
            "imagePath": path.name,
            "imageData": None,
            "imageHeight": 64,
            "imageWidth": 64,
            "checked": "failed",
        },
    )
    return folder, path


def test_legacy_checked_is_ignored_and_review_ui_is_removed(window, tmp_path):
    widget = window.labeling_widget.view
    folder, path = _legacy_folder(tmp_path)
    before = json_snapshot(folder)
    widget.import_image_folder(str(folder))
    open_image(widget, path)

    # 1. The old checked value is not imported and no checked payload is stored.
    annotation = load_annotation(widget, path)
    assert "checked" not in annotation.extra
    assert "checked" not in annotation.flags
    assert [shape["label"] for shape in annotation.shapes] == ["object_0"]
    assert "checked" not in widget.other_data
    assert not widget.dataset_database.has_column("image_file", "checked")
    # T32 adds image_file.state (schema v5); ``checked`` stays absent.
    assert SCHEMA_VERSION == 7
    assert widget.dataset_database.has_column("image_file", "state")

    # 2. The old checked actions, menu, status helpers and shortcuts are gone.
    for name in _REMOVED_ACTION_NAMES:
        assert not hasattr(widget.actions, name), name
    for name in _REMOVED_WIDGET_API:
        assert not hasattr(widget, name), name
        assert not hasattr(DocumentStatus, name), name
    assert not hasattr(widget, "annotation_check_menu")
    assert not hasattr(widget, "annotation_check_group")
    assert not hasattr(widget.canvas_adjustment, "status_buttons")
    assert not hasattr(widget.canvas_adjustment, "status_changed")
    assert not hasattr(widget.canvas_adjustment, "set_status")

    file_menu_texts = {action.text() for action in widget.menus.file.actions()}
    assert not any(
        text in file_menu_texts for text in _REMOVED_ACTION_TEXTS
    ), file_menu_texts
    action_texts = {
        action.text() for action in window.findChildren(QtGui.QAction)
    }
    assert not (set(_REMOVED_ACTION_TEXTS) & action_texts)
    menu_titles = {menu.title() for menu in window.findChildren(QtWidgets.QMenu)}
    assert "Check Status" not in menu_titles

    shortcut_texts = {
        action.shortcut().toString()
        for action in window.findChildren(QtGui.QAction)
        if not action.shortcut().isEmpty()
    }
    assert not (set(_REMOVED_SHORTCUTS) & shortcut_texts)
    for key in _REMOVED_SHORTCUT_KEYS:
        assert key not in widget._config["shortcuts"]

    # 3. The file table has no checked metadata, checkbox or tooltip.
    item = widget._file_item_by_path(str(path))
    assert item is not None
    assert item.data(QtCore.Qt.ItemDataRole.UserRole) is None
    assert not (item.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable)
    assert "Check" not in item.toolTip()
    assert item.toolTip().startswith(str(path))

    # 4. Window title / status text carry only document position and path.
    title = widget._window_title()
    assert title.startswith(__appname__ + " - ")
    for word in ("Check", "Unchecked", "Passed", "Failed"):
        assert word not in title
    assert "Check" not in window.windowTitle()

    # 5. A stale in-memory checked value cannot reach the DB or the JSON input.
    widget.other_data["checked"] = "failed"
    login_operator(widget)
    assert widget.save_file()
    saved = load_annotation(widget, path)
    assert "checked" not in saved.extra
    assert "checked" not in saved.flags
    assert json_snapshot(folder) == before


def test_object_review_status_is_preserved_without_checked(window, tmp_path):
    widget = window.labeling_widget.view
    folder, path = _legacy_folder(tmp_path)
    widget.import_image_folder(str(folder))
    open_image(widget, path)
    repository = widget.dataset_repository
    image_id = widget.dataset_image_id

    annotation = repository.load_annotation(image_id)
    assert annotation.shapes[0]["review_status"] == "missed"
    annotation.shapes[0]["review_status"] = "false_positive"
    repository.save_annotation(image_id, annotation)

    reloaded = repository.load_annotation(image_id)
    assert reloaded.shapes[0]["review_status"] == "false_positive"
    assert "checked" not in reloaded.extra
    assert "checked" not in reloaded.flags
    assert widget.dataset_database.has_column(
        "annotation_object", "review_status"
    )
    assert not widget.dataset_database.has_column(
        "annotation_object", "checked"
    )
