"""T29 Batch 3b: image-classification DB boundaries (fork.118).

The classifier stores flags in ``image_file.flags_json`` and object
attributes in ``annotation_object.attributes_json``.  These tests drive a real
labeling window and real dataset database to pin:

* dialog flag reads/saves (auto-save path) and label-edit rewrites;
* statistics/export/navigation reading flags from the database;
* object attributes persisted through the regular DB save path;
* legacy ``<image>.json`` sidecars never read as flags or rewritten.
"""

import copy
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.widgets.classifier_dialog import (
    ClassifierDialog,
    StatisticsViewDialog,
)
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.db_ui_helpers import (
    json_snapshot,
    load_annotation,
    login_operator,
    make_dataset,
    open_image,
    write_image,
)


def _process_events():
    app = QtWidgets.QApplication.instance()
    if app is not None:
        app.processEvents()


def _shape(label="keep", shape_id="s1", attributes=None):
    return {
        "label": label,
        "score": None,
        "points": [
            [10.0, 10.0],
            [60.0, 10.0],
            [60.0, 60.0],
            [10.0, 60.0],
        ],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": dict(attributes or {}),
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


@pytest.fixture
def make_window(tmp_path, monkeypatch):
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
            str(tmp_path / "settings.ini"),
            settings_class.Format.IniFormat,
        ),
    )
    created = []

    def create(filename=None):
        window = MainWindow(
            app,
            config=copy.deepcopy(load_template_config()),
            filename=filename,
        )
        window.resize(1600, 1000)
        window.show()
        app.processEvents()
        created.append(window)
        return window

    yield create
    for window in reversed(created):
        view = window.labeling_widget.view
        try:
            view.dirty = False
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
        window.close()
        app.removeEventFilter(view)
        window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.fixture
def window(make_window):
    return make_window()


def _write_sidecar(root, name, flags, **extra):
    sidecar = root / f"{name}.json"
    payload = {"flags": flags, "shapes": [], "checked": True}
    payload.update(extra)
    sidecar.write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    return sidecar


def _open_dataset(window, root, image_name, annotations):
    image_path = write_image(root / image_name)
    make_dataset(
        root,
        images=[(image_name, 320, 240)],
        annotations=annotations,
    )
    view = window.labeling_widget.view
    view.import_image_folder(str(root))
    open_image(view, image_path)
    login_operator(view)
    return view, image_path


def test_classifier_reads_and_saves_db_flags_not_sidecar(window, tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    view, image_path = _open_dataset(
        window,
        root,
        "a.png",
        {
            "a.png": ImageAnnotation(
                shapes=[_shape("keep", "s1")],
                flags={"cat": True, "dog": False, "unrelated": True},
                tags=["keep"],
                description="keep",
                extra={"custom": 1},
            )
        },
    )
    sidecar = _write_sidecar(
        root,
        "a",
        {"cat": False, "dog": True, "legacy": True},
        shapes=[{"label": "sidecar"}],
        description="sidecar",
    )
    before = json_snapshot(root)

    # The host loaded flags from the database, ignoring the legacy sidecar.
    host_flags = {
        view.flag_widget.item(i).text(): (
            view.flag_widget.item(i).checkState()
            == QtCore.Qt.CheckState.Checked
        )
        for i in range(view.flag_widget.count())
    }
    assert host_flags["cat"] is True
    assert host_flags["dog"] is False
    assert host_flags["unrelated"] is True
    assert "legacy" not in host_flags

    dialog = ClassifierDialog(view)
    try:
        assert dialog.labels == ["cat", "dog", "unrelated"]
        assert dialog.checkbox_group.get_selected_flags() == {
            "cat": True,
            "dog": False,
            "unrelated": True,
        }
        # Multi-label so the unrelated flag stays true when dog is enabled.
        dialog.switch_to_multilabel()
        dialog.checkbox_group.checkboxes["dog"].setChecked(True)
        _process_events()

        saved = load_annotation(view, image_path)
        assert saved.flags == {
            "cat": True,
            "dog": True,
            "unrelated": True,
        }
        # Auto-save went through the host's DB save path: attribution,
        # shapes, tags, description and extra are all preserved.
        assert saved.editor == "tester"
        assert saved.modified_at
        assert [shape["label"] for shape in saved.shapes] == ["keep"]
        assert saved.tags == ["keep"]
        assert saved.description == "keep"
        assert saved.extra == {"custom": 1}
        assert dialog.is_image_labeled(str(image_path)) is True
    finally:
        dialog.close()
        dialog.deleteLater()
        _process_events()

    assert json_snapshot(root) == before
    assert sorted(root.rglob("*.json")) == [sidecar]


def test_classifier_label_edits_rewrite_db_flags_only(
    window, tmp_path, monkeypatch
):
    root = tmp_path / "ds"
    root.mkdir()
    write_image(root / "a.png")
    write_image(root / "b.png")
    write_image(root / "c.png")
    make_dataset(
        root,
        images=[
            ("a.png", 320, 240),
            ("b.png", 320, 240),
            ("c.png", 320, 240),
        ],
        annotations={
            "a.png": ImageAnnotation(
                shapes=[_shape("keep", "sa")],
                flags={"cat": True, "dog": False},
                tags=["keep"],
                extra={"custom": 1},
            ),
            "b.png": ImageAnnotation(
                flags={"cat": False, "dog": True},
            ),
        },
    )
    sidecars = [
        _write_sidecar(root, name, {"cat": True, "dog": True})
        for name in ("a", "b", "c")
    ]
    before = json_snapshot(root)
    view = window.labeling_widget.view
    view.import_image_folder(str(root))
    open_image(view, root / "a.png")
    login_operator(view)

    dialog = ClassifierDialog(view)
    try:
        assert dialog.labels == ["cat", "dog"]
        monkeypatch.setattr(
            "anylabeling.views.labeling.widgets.classifier_dialog.Popup",
            lambda *args, **kwargs: type(
                "Popup", (), {"show_popup": lambda self, *a, **k: None}
            )(),
        )
        # The delayed UI refresh is invoked explicitly below so the test does
        # not depend on a timer firing after the dialog is gone.
        monkeypatch.setattr(
            "anylabeling.views.labeling.widgets.classifier_dialog.QTimer",
            type(
                "QTimer",
                (),
                {"singleShot": staticmethod(lambda *a, **k: None)},
            ),
        )
        # Rename cat -> feline across annotated images; the unannotated c.png
        # is skipped (no sidecar existed to rewrite before).
        dialog.labels = ["feline", "dog"]
        dialog.update_label_files({"feline": "cat", "dog": "dog"})
        dialog._delayed_update_ui()
        a = load_annotation(view, root / "a.png")
        b = load_annotation(view, root / "b.png")
        assert a.flags == {"feline": True, "dog": False}
        assert b.flags == {"feline": False, "dog": True}
        assert a.shapes[0]["label"] == "keep"
        assert a.tags == ["keep"]
        assert a.extra == {"custom": 1}
        assert a.editor == "tester"
        assert b.editor == "tester"
        c = load_annotation(view, root / "c.png")
        assert c.flags == {}
        assert not c.shapes and not c.tags and not c.description

        # Adding a category writes it as False for annotated images.
        dialog.labels = ["feline", "dog", "bird"]
        dialog.update_label_files()
        dialog._delayed_update_ui()
        a = load_annotation(view, root / "a.png")
        b = load_annotation(view, root / "b.png")
        assert a.flags == {"feline": True, "dog": False, "bird": False}
        assert b.flags == {"feline": False, "dog": True, "bird": False}
        assert load_annotation(view, root / "c.png").flags == {}

        # Deleting categories removes their flags (replace, not merge).
        dialog.labels = ["dog"]
        dialog.update_label_files()
        dialog._delayed_update_ui()
        a = load_annotation(view, root / "a.png")
        b = load_annotation(view, root / "b.png")
        assert a.flags == {"dog": False}
        assert b.flags == {"dog": True}
        assert load_annotation(view, root / "c.png").flags == {}
        assert a.shapes[0]["label"] == "keep"
        assert a.tags == ["keep"]
        assert a.extra == {"custom": 1}
    finally:
        dialog.close()
        dialog.deleteLater()
        _process_events()

    # Sidecars are input-only and never rewritten; no new JSON appeared.
    assert json_snapshot(root) == before
    assert sorted(root.rglob("*.json")) == sorted(sidecars)


def test_classifier_flags_are_persisted_when_auto_save_is_disabled(
    window, tmp_path
):
    root = tmp_path / "ds"
    root.mkdir()
    view, image_path = _open_dataset(
        window,
        root,
        "a.png",
        {
            "a.png": ImageAnnotation(
                shapes=[_shape("keep", "s1")],
                flags={"cat": True, "dog": False},
                tags=["keep"],
                extra={"custom": 1},
            )
        },
    )
    sidecar = _write_sidecar(root, "a", {"cat": False, "dog": True})
    before = json_snapshot(root)
    view._config["auto_save"] = False

    dialog = ClassifierDialog(view)
    try:
        dialog.switch_to_multilabel()
        dialog.checkbox_group.checkboxes["dog"].setChecked(True)
        _process_events()

        saved = load_annotation(view, image_path)
        # Even with auto-save off, toggling a category writes the DB through
        # the host save path (no JSON sidecar fallback).
        assert saved.flags == {"cat": True, "dog": True}
        assert saved.editor == "tester"
        assert saved.modified_at
        assert [shape["label"] for shape in saved.shapes] == ["keep"]
        assert saved.tags == ["keep"]
        assert saved.extra == {"custom": 1}
        # Existing dirty-state behavior is preserved for the host.
        assert view.dirty is True
    finally:
        dialog.close()
        dialog.deleteLater()
        _process_events()

    assert json_snapshot(root) == before
    assert sorted(root.rglob("*.json")) == [sidecar]


def test_classifier_statistics_export_and_navigation_read_db_flags(
    window, tmp_path, monkeypatch
):
    root = tmp_path / "ds"
    root.mkdir()
    write_image(root / "a.png")
    write_image(root / "b.png")
    write_image(root / "c.png")
    make_dataset(
        root,
        images=[
            ("a.png", 320, 240),
            ("b.png", 320, 240),
            ("c.png", 320, 240),
        ],
        annotations={
            "a.png": ImageAnnotation(
                flags={"cat": True, "dog": False},
            ),
            "b.png": ImageAnnotation(
                flags={"cat": False, "dog": True},
            ),
        },
    )
    # Deliberately conflicting legacy sidecars: DB flags must win.
    for name in ("a", "b", "c"):
        _write_sidecar(
            root,
            name,
            {"cat": name == "c", "dog": name != "c", "legacy": True},
        )
    before = json_snapshot(root)
    view = window.labeling_widget.view
    view.import_image_folder(str(root))
    open_image(view, root / "a.png")
    login_operator(view)

    dialog = ClassifierDialog(view)
    stats = None
    try:
        assert dialog.labels == ["cat", "dog"]
        assert dialog.is_image_labeled(str(root / "a.png")) is True
        assert dialog.is_image_labeled(str(root / "b.png")) is True
        assert dialog.is_image_labeled(str(root / "c.png")) is False
        assert set(dialog.image_files) == {
            str(root / name) for name in ("a.png", "b.png", "c.png")
        }

        stats = StatisticsViewDialog(
            dialog.labels, dialog.image_files, None, dialog
        )
        assert stats.labeled_count == 2
        assert stats.label_counts == {"cat": 1, "dog": 1}

        class _ExportDialog:
            def __init__(self, default_path="classified", parent=None):
                self.default_path = default_path

            def exec(self):
                return QtWidgets.QDialog.DialogCode.Accepted

            def get_path(self):
                return "classified"

        monkeypatch.setattr(
            "anylabeling.views.labeling.widgets.classifier_dialog.ExportPathDialog",
            _ExportDialog,
        )
        # Ignore the modal info boxes.
        monkeypatch.setattr(
            QtWidgets.QMessageBox,
            "information",
            lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.Ok,
        )
        dialog.export_images()
        assert (root / "classified" / "cat" / "a.png").is_file()
        assert (root / "classified" / "dog" / "b.png").is_file()
        assert not (root / "classified" / "cat" / "b.png").exists()
        assert not (root / "classified" / "dog" / "a.png").exists()
        assert not list((root / "classified").rglob("c.png"))
    finally:
        if stats is not None:
            stats.close()
            stats.deleteLater()
        dialog.close()
        dialog.deleteLater()
        _process_events()

    # Export only copied images; the legacy sidecars are untouched and no
    # annotation JSON was created.
    assert json_snapshot(root) == before
    assert sorted(root.rglob("*.json")) == [
        root / f"{name}.json" for name in ("a", "b", "c")
    ]


def test_classifier_object_attributes_are_saved_to_database(window, tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    view, image_path = _open_dataset(
        window,
        root,
        "a.png",
        {
            "a.png": ImageAnnotation(
                shapes=[
                    _shape(
                        "car",
                        "s1",
                        attributes={"color": "blue", "other": "keep"},
                    )
                ],
                flags={"cat": True},
                tags=["keep"],
                extra={"custom": 1},
            )
        },
    )
    sidecar = _write_sidecar(root, "a", {"cat": False})
    before = json_snapshot(root)

    view.attributes = {"car": {"color": ["red", "blue"]}}
    view.attribute_widget_types = {}
    dialog = ClassifierDialog(view)
    try:
        dialog.switch_to_multitask()
        dialog.object_combo.setCurrentIndex(1)
        _process_events()
        combo = next(
            widget
            for widget in dialog.multitask_form.findChildren(
                QtWidgets.QComboBox
            )
        )
        assert combo.currentText() == "blue"
        combo.setCurrentText("red")
        _process_events()

        saved = load_annotation(view, image_path)
        assert saved.shapes[0]["label"] == "car"
        assert saved.shapes[0]["attributes"] == {
            "color": "red",
            "other": "keep",
        }
        assert saved.flags == {"cat": True}
        assert saved.tags == ["keep"]
        assert saved.extra == {"custom": 1}
        assert saved.editor == "tester"
        assert saved.modified_at
    finally:
        dialog.close()
        dialog.deleteLater()
        _process_events()

    assert json_snapshot(root) == before
    assert sorted(root.rglob("*.json")) == [sidecar]
