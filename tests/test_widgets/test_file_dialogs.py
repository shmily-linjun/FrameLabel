"""Tests for the native file-dialog helpers (fork.60)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtWidgets

from anylabeling.views.file_dialogs import (
    choose_directory,
    choose_open_file,
    choose_open_files,
    choose_save_file,
)


@pytest.fixture()
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _native(options):
    return not (
        options & QtWidgets.QFileDialog.Option.DontUseNativeDialog
    )


def test_choose_open_file_is_native(app, monkeypatch):
    seen = {}

    def fake(parent, title, directory, filters, options=0):
        seen["options"] = options
        return ("C:/data/a.png", "Images")

    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getOpenFileName", fake
    )
    assert choose_open_file(None, "Open", "C:/data", "Images (*.png)") == (
        "C:/data/a.png"
    )
    assert _native(seen["options"])


def test_choose_open_files_is_native(app, monkeypatch):
    seen = {}

    def fake(parent, title, directory, filters, options=0):
        seen["options"] = options
        return (["C:/a.png", "C:/b.png"], "Images")

    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getOpenFileNames", fake
    )
    assert choose_open_files(None, "Open", "", "Images (*.png)") == [
        "C:/a.png",
        "C:/b.png",
    ]
    assert _native(seen["options"])


def test_choose_directory_and_save_are_native(app, monkeypatch):
    seen = []

    def fake_directory(parent, title, directory, options=0):
        seen.append(("directory", options))
        return "C:/data"

    def fake_save(parent, title, directory, filters, options=0):
        seen.append(("save", options))
        return ("C:/data/a.json", "Labels")

    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getExistingDirectory", fake_directory
    )
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getSaveFileName", fake_save
    )
    assert choose_directory(None, "Pick") == "C:/data"
    assert choose_save_file(None, "Save", "C:/data", "Labels (*.json)") == (
        "C:/data/a.json"
    )
    assert all(_native(options) for _kind, options in seen)


def test_cancel_returns_empty_values(app, monkeypatch):
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getOpenFileName", lambda *a, **k: ("", "")
    )
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getExistingDirectory", lambda *a, **k: ""
    )
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: ("", "")
    )
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getOpenFileNames", lambda *a, **k: ([], "")
    )
    assert choose_open_file(None, "t") == ""
    assert choose_directory(None, "t") == ""
    assert choose_save_file(None, "t") == ""
    assert choose_open_files(None, "t") == []


def test_open_file_filters_images_and_routes_json_to_external_helper(
    app, monkeypatch
):
    """Only images open directly; JSON is input-only (T29 Batch 2)."""

    from anylabeling.views.labeling import file_session as module

    host = QtWidgets.QWidget()
    host.filename = ""
    host.last_open_dir = ""
    host.may_continue = lambda: True
    routed = []
    host.open_external_file = routed.append
    host.load_file = lambda filename: (_ for _ in ()).throw(
        AssertionError("JSON must not be loaded as an annotation document")
    )
    seen = {}
    monkeypatch.setattr(
        module,
        "choose_open_file",
        lambda parent, title, directory, filters: (
            seen.update(title=title, filters=filters) or "C:/a.json"
        ),
    )
    try:
        module.FileSession(host).open_file()
    finally:
        host.deleteLater()
        app.processEvents()
    assert routed == ["C:/a.json"]
    assert "*.json" not in seen["filters"]
    assert "*.png" in seen["filters"]
    assert seen["title"].endswith("Choose Image File")


def test_open_file_image_routes_to_external_helper(app, monkeypatch):
    """Images go through ``open_external_file`` (T31 destination flow)."""

    from anylabeling.views.labeling import file_session as module

    host = QtWidgets.QWidget()
    host.filename = ""
    host.last_open_dir = ""
    host.may_continue = lambda: True
    routed = []
    host.open_external_file = routed.append
    host.load_file = lambda filename: (_ for _ in ()).throw(
        AssertionError("load_file must not be called for images")
    )
    monkeypatch.setattr(
        module,
        "choose_open_file",
        lambda parent, title, directory, filters: "C:/a.png",
    )
    try:
        module.FileSession(host).open_file()
    finally:
        host.deleteLater()
        app.processEvents()
    assert routed == ["C:/a.png"]


def test_main_app_save_as_and_output_dir_apis_are_removed(app):
    """T29 close: the DB-only main app no longer exposes these file actions.

    Point-cloud keeps its own ``save_as`` in ``pointcloud_dialog.py``; the
    generic ``views.file_dialogs`` helpers above stay for the remaining
    open/export/point-cloud dialogs.
    """

    from anylabeling.views.labeling.file_session import FileSession
    from anylabeling.views.labeling.label_widget import LabelingWidget

    for name in (
        "save_file_as",
        "save_file_dialog",
        "change_output_dir_dialog",
    ):
        assert not hasattr(FileSession, name), name
        assert not hasattr(LabelingWidget, name), name
