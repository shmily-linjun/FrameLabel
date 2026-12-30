"""T36 view-adapter tests for FileSession.move_images_to_trash."""

from __future__ import annotations

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.mainwindow import MainWindow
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


def test_move_images_to_trash_tuple_and_legacy_error_strings(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, second, third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    view.dirty = False
    app.processEvents()

    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")
    # Make third registered in DB but missing on disk -> file_missing branch.
    third.unlink()
    # Make first fail at DB delete -> error detail branch with rollback.
    real_delete = view.dataset_repository.delete_image

    def flaky_delete(image_id):
        row = view.dataset_repository.get_image(image_id)
        if row and row["rel_path"] == "first.png":
            raise RuntimeError("injected db failure")
        return real_delete(image_id)

    monkeypatch.setattr(
        view.dataset_repository, "delete_image", flaky_delete
    )

    result = view.move_images_to_trash(
        [
            str(second),
            str(second),  # duplicate is deduplicated
            str(outside),
            str(third),
            str(first),
            str(tmp_path / "images" / "never_imported.png"),
        ]
    )

    assert isinstance(result, tuple) and len(result) == 2
    moved, errors = result
    assert isinstance(moved, int) and isinstance(errors, list)
    assert moved == 1
    assert not second.exists()
    assert first.exists()  # rolled back to original location
    assert outside.read_bytes() == b"outside"
    assert errors[0] == "outside.png: outside the dataset"
    assert errors[1] == "third.png: file is missing"
    assert errors[2].startswith("first.png: injected db failure")
    assert errors[3] == "never_imported.png: not in the dataset"
    assert len(errors) == 4
    view.dirty = False


def test_move_images_to_trash_cursor_uses_only_actually_moved_paths(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, second, third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    view.dirty = False
    app.processEvents()
    # Open middle row (row index 1 = second).
    view.file_list_widget.setCurrentRow(1)
    view.load_file(str(second))
    view.dirty = False
    app.processEvents()
    assert view.file_list_widget.currentRow() == 1

    real_delete = view.dataset_repository.delete_image

    def fail_first(image_id):
        row = view.dataset_repository.get_image(image_id)
        if row and row["rel_path"] == "first.png":
            raise RuntimeError("injected failure above cursor")
        return real_delete(image_id)

    monkeypatch.setattr(view.dataset_repository, "delete_image", fail_first)
    monkeypatch.setattr(
        view,
        "error_message",
        lambda *args, **kwargs: None,
        raising=False,
    )

    moved, errors = view.move_images_to_trash([str(first), str(second)])
    app.processEvents()

    assert moved == 1 and len(errors) == 1
    assert first.exists()  # failed image above cursor stayed
    assert not second.exists()  # current image was moved
    # Remaining rows are [first, third]; neighbour taking original slot 1 is third.
    assert view.filename == str(third)
    view.dirty = False
