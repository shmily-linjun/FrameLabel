import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.db_ui_helpers import (
    json_snapshot,
    load_annotation,
    open_image,
    write_image,
    write_xlabel_json,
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


def test_dataset_mode_review_state_is_disabled_and_never_persisted(
    window, tmp_path
):
    """T29 Batch 2: the JSON ``checked`` review state has no DB column.

    T32 owns the replacement review metadata.  Until then the legacy checked
    actions must be disabled in dataset mode, must never write a JSON sidecar
    and must not smuggle ``checked`` into the DB annotation payload.  An old
    XLABEL ``checked`` value is input-only and is not imported either.
    """

    widget = window.labeling_widget.view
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
                }
            ],
            "imagePath": path.name,
            "imageData": None,
            "imageHeight": 64,
            "imageWidth": 64,
            "checked": True,
        },
    )
    before = json_snapshot(folder)
    widget.import_image_folder(str(folder))
    open_image(widget, path)

    # The legacy checked value is not imported; actions are disabled.
    assert widget._annotation_checked() is False
    actions = (
        widget.actions.toggle_annotation_checked,
        widget.actions.fail_annotation_checked,
        widget.actions.clear_annotation_checked,
        widget.actions.open_next_unchecked_image,
        widget.actions.open_prev_unchecked_image,
    )
    assert all(not action.isEnabled() for action in actions)
    for action in actions:
        action.trigger()
    assert widget._annotation_checked() is False
    assert widget.actions.clear_annotation_checked.isChecked()
    assert not widget.actions.toggle_annotation_checked.isChecked()
    assert not widget.actions.fail_annotation_checked.isChecked()

    # Even the legacy setter cannot persist review state: the DB has no
    # checked column and the JSON input is left untouched.
    widget.set_annotation_checked(True)
    assert widget._annotation_checked() is True
    annotation = load_annotation(widget, path)
    assert "checked" not in annotation.extra
    assert "checked" not in annotation.flags
    assert not widget.dataset_database.has_column("image_file", "checked")

    widget.filename = None
    assert widget.load_file(str(path))
    assert widget._annotation_checked() is False
    assert json_snapshot(folder) == before
