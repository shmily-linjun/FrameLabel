"""T5/fork.129: `.xalp` project file lifecycle in the labeling window."""

from __future__ import annotations

import copy
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from anylabeling import config as app_config
from anylabeling.app_info import __version__
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.importer import import_xlabel_folder
from anylabeling.services.dataset.project_file import ensure_project_file
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.test_triage_actions import _make_dataset


@pytest.fixture
def window_factory(tmp_path, monkeypatch):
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
    windows = []

    def make(filename=None):
        window = MainWindow(
            app,
            config=copy.deepcopy(load_template_config()),
            filename=filename,
        )
        window.resize(1400, 900)
        window.show()
        app.processEvents()
        windows.append(window)
        return window

    yield make

    for window in windows:
        window.labeling_widget.view.dirty = False
        window.close()
        app.removeEventFilter(window.labeling_widget.view)
        window.deleteLater()
    app.processEvents()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _read_project(images):
    return json.loads(
        (images / "images.xalp").read_text(encoding="utf-8")
    )


def test_opening_dataset_folder_creates_and_repairs_project_file(
    window_factory, tmp_path
):
    app = QtWidgets.QApplication.instance()
    window = window_factory()
    view = window.labeling_widget.view
    images, first, _second, _third = _make_dataset(tmp_path)

    view.import_image_folder(str(images))
    app.processEvents()

    project = images / "images.xalp"
    assert project.is_file()
    data = _read_project(images)
    assert data["format_version"] == 1
    assert data["database"] == "xanylabeling.db"
    assert data["app_version"] == __version__
    assert data["name"] == view.dataset_repository.dataset()["name"]
    assert data["project_uuid"] == view.dataset_repository.dataset()["uuid"]
    assert data["created_at"] and data["updated_at"]

    # A stale/corrupt manifest is repaired on the next open; the dataset
    # content and rows stay untouched.
    project.write_text(
        json.dumps({"name": "old", "database": "missing.db"}),
        encoding="utf-8",
    )
    row_count = view.file_list_widget.rowCount()
    view.import_image_folder(str(images))
    app.processEvents()
    repaired = _read_project(images)
    assert repaired["name"] == data["name"]
    assert repaired["database"] == "xanylabeling.db"
    assert repaired["project_uuid"] == data["project_uuid"]
    assert repaired["format_version"] == 1
    assert view.file_list_widget.rowCount() == row_count
    assert view.dataset_repository.find_image("first.png")["id"]

    # Deleting the project file recreates it without touching the database.
    project.unlink()
    view.import_image_folder(str(images))
    app.processEvents()
    assert project.is_file()
    assert _read_project(images)["database"] == "xanylabeling.db"


def test_project_file_opens_via_external_entry_and_open_file_filter(
    window_factory, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    images, first, _second, _third = _make_dataset(tmp_path)
    import_xlabel_folder(images, app_version=__version__)
    database = DatasetDatabase.open(images / "xanylabeling.db")
    try:
        dataset = DatasetRepository(database).dataset()
    finally:
        database.close()
    project = images / "images.xalp"
    ensure_project_file(
        images,
        db_path=images / "xanylabeling.db",
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version=__version__,
    )
    window = window_factory()
    view = window.labeling_widget.view

    # Dropping/opening a .xalp path resolves its dataset folder.
    view.open_external_file(str(project))
    app.processEvents()
    assert view.dataset_root == str(images.resolve())
    assert view.file_list_widget.rowCount() == 3
    assert view.dataset_repository is not None

    # import_image_folder also accepts the project path directly.
    view.import_image_folder(str(project))
    app.processEvents()
    assert view.dataset_root == str(images.resolve())
    assert view.file_list_widget.rowCount() == 3

    # File -> Open File offers .xalp in its filter and routes it through the
    # same external-open path.
    captured = {}

    def choose(host, title, path, filters):
        captured["filters"] = filters
        return str(project)

    import anylabeling.views.labeling.file_session as file_session_module

    monkeypatch.setattr(file_session_module, "choose_open_file", choose)
    view.open_file()
    app.processEvents()
    assert "*.xalp" in captured["filters"]
    assert view.dataset_root == str(images.resolve())
    assert view.file_list_widget.rowCount() == 3


def test_startup_with_xalp_argument_loads_and_repairs_project(
    window_factory, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    images, _first, _second, _third = _make_dataset(tmp_path)
    import_xlabel_folder(images, app_version=__version__)
    database = DatasetDatabase.open(images / "xanylabeling.db")
    try:
        dataset = DatasetRepository(database).dataset()
    finally:
        database.close()
    project = images / "images.xalp"
    ensure_project_file(
        images,
        db_path=images / "xanylabeling.db",
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version=__version__,
    )
    # Simulate a double-click on a damaged manifest: the app must still open
    # the dataset folder and repair the project file.
    project.write_text("{broken", encoding="utf-8")

    window = window_factory(str(project))
    view = window.labeling_widget.view
    for _ in range(20):
        app.processEvents()
        QTest.qWait(20)
    assert view.dataset_root == str(images.resolve())
    assert view.file_list_widget.rowCount() == 3
    assert view.filename is not None
    repaired = _read_project(images)
    assert repaired["database"] == "xanylabeling.db"
    assert repaired["format_version"] == 1


def test_project_file_can_be_opened_from_cli_normalization(tmp_path):
    """T5 double-click: the first positional .xalp becomes --filename."""

    from anylabeling.services.dataset.project_file import normalize_cli_argv
    from anylabeling.services.dataset.xalp_association import (
        build_open_command,
    )

    images, _first, _second, _third = _make_dataset(tmp_path)
    project = images / "images.xalp"
    project.write_text("{}", encoding="utf-8")
    command = build_open_command(
        python_executable=tmp_path / "python.exe",
        app_path=tmp_path / "app.py",
    )
    assert command.endswith('"%1"')
    assert normalize_cli_argv(["app.py", str(project)]) == [
        "app.py",
        "--filename",
        str(project),
    ]
