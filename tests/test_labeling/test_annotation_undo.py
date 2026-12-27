"""Annotation-history undo tests for the current image.

Ctrl+Z must cover object edit fields and relations, not only geometry:
label, flags, group, description, difficult, KIE, review status, attributes,
lock and the relation list are all part of the per-image annotation state.
"""

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.db_ui_helpers import (
    load_annotation,
    login_operator,
    make_dataset,
    open_dataset_image,
    open_image,
    write_image,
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
    window.resize(1400, 900)
    window.show()
    app.processEvents()
    yield window
    window.labeling_widget.view.dirty = False
    window.close()
    app.removeEventFilter(window.labeling_widget.view)
    window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _open(window, tmp_path, name="image.png", annotation=None):
    """Open one image through the dataset database (DB-only mode)."""

    path = open_dataset_image(
        window,
        tmp_path,
        name,
        size=(320, 240),
        color=(40, 40, 40),
        annotation=annotation,
        login=True,
    )
    return window.labeling_widget.view, path


def _rect(label, x, shape_id=None):
    shape = Shape(
        label=label,
        shape_type="rectangle",
        flags={"occluded": True},
        group_id=3,
        description="old description",
        difficult=True,
        kie_linking=[[3, 4]],
    )
    shape.points = [
        QtCore.QPointF(x, 20),
        QtCore.QPointF(x + 40, 20),
        QtCore.QPointF(x + 40, 60),
        QtCore.QPointF(x, 60),
    ]
    shape.other_data["review_status"] = "pending"
    shape.attributes = {"color": "red"}
    if shape_id is not None:
        shape.other_data["shape_id"] = shape_id
    shape.close()
    return shape


def test_object_edit_fields_are_undoable(window, tmp_path):
    view, _ = _open(window, tmp_path)
    view.load_shapes([_rect("cat", 20)])
    view.canvas.selected_shapes = [view.canvas.shapes[0]]
    view.shape_selection_changed(view.canvas.shapes)
    item = view.label_list.item(0)

    view.label_dialog.pop_up = lambda *args, **kwargs: (
        "dog",
        {"occluded": False},
        7,
        "new description",
        False,
        [[5, 6]],
    )
    view.label_dialog.get_review_status = lambda: "accepted"
    view.edit_label(item)

    edited = view.canvas.shapes[0]
    assert edited.label == "dog"
    assert edited.flags == {"occluded": False}
    assert edited.group_id == 7
    assert edited.description == "new description"
    assert edited.difficult is False
    assert edited.kie_linking == [[5, 6]]
    assert edited.other_data["review_status"] == "accepted"
    assert view.canvas.peek_undo_label() == view.tr("Edit object")

    view.undo_shape_edit()

    restored = view.canvas.shapes[0]
    assert restored.label == "cat"
    assert restored.flags == {"occluded": True}
    assert restored.group_id == 3
    assert restored.description == "old description"
    assert restored.difficult is True
    assert restored.kie_linking == [[3, 4]]
    assert restored.other_data["review_status"] == "pending"
    assert restored.attributes == {"color": "red"}


def test_attribute_edit_is_undoable(window, tmp_path):
    view, _ = _open(window, tmp_path)
    view.load_shapes([_rect("cat", 20)])
    shape = view.canvas.shapes[0]
    shape.attributes = {"color": "blue"}

    assert view.save_attributes(view.canvas.shapes)
    assert view.actions.undo.isEnabled()
    assert view.canvas.peek_undo_label() == view.tr(
        "Edit object attributes"
    )

    view.undo_shape_edit()

    assert view.canvas.shapes[0].attributes == {"color": "red"}


def test_multiple_object_edits_undo_one_at_a_time(window, tmp_path):
    # The image starts with one annotation; two edits must undo one at a time
    # and the loaded annotation is the baseline (nothing older to restore).
    view, _ = _open(
        window,
        tmp_path,
        annotation=ImageAnnotation(shapes=[_rect("cat", 20).to_dict()]),
    )
    view.canvas.selected_shapes = [view.canvas.shapes[0]]
    view.shape_selection_changed(view.canvas.shapes)
    labels = iter(("dog", "bird"))
    view.label_dialog.pop_up = lambda *args, **kwargs: (
        next(labels),
        {"occluded": False},
        7,
        "new description",
        False,
        [[5, 6]],
    )
    view.label_dialog.get_review_status = lambda: "accepted"

    view.edit_label(view.label_list.item(0))
    view.edit_label(view.label_list.item(0))
    assert view.canvas.shapes[0].label == "bird"

    view.undo_shape_edit()
    assert view.canvas.shapes[0].label == "dog"
    assert view.canvas.peek_undo_label() == view.tr("Edit object")

    view.undo_shape_edit()
    assert view.canvas.shapes[0].label == "cat"
    assert view.canvas.is_shape_restorable is False


def test_batch_edit_is_one_undo_step(window, tmp_path):
    view, _ = _open(window, tmp_path)
    shapes = [_rect("cat", 20), _rect("dog", 190)]
    view.load_shapes(shapes)
    view.canvas.selected_shapes = list(view.canvas.shapes)
    view.shape_selection_changed(view.canvas.shapes)
    view._batch_edit_warning_shown = True
    view.label_dialog.pop_up = lambda *args, **kwargs: (
        "horse",
        {},
        None,
        "",
        False,
        [],
    )
    view.label_dialog.get_review_status = lambda: "pending"

    view.edit_label()
    assert [shape.label for shape in view.canvas.shapes] == [
        "horse",
        "horse",
    ]

    view.undo_shape_edit()
    assert [shape.label for shape in view.canvas.shapes] == ["cat", "dog"]


def test_relation_edit_is_undoable(window, tmp_path):
    view, _ = _open(window, tmp_path)
    shapes = [_rect("person", 20), _rect("horse", 190)]
    view.load_shapes(shapes)
    view.shape_selection_changed(shapes)

    def create():
        dialog = QtWidgets.QApplication.activeModalWidget()
        dialog.findChild(QtWidgets.QLineEdit).setText("riding")
        dialog.accept()

    QtCore.QTimer.singleShot(0, create)
    view.create_relation()

    assert len(view.canvas.relations) == 1
    assert view.canvas.peek_undo_label() == view.tr("Edit relation")

    view.undo_shape_edit()

    assert view.canvas.relations == []
    assert view.other_data.get("relations") == []


def test_tool_switch_commits_brush_and_undoes_the_session(window, tmp_path):
    view, _ = _open(window, tmp_path)
    shape = _rect("brush", 20)
    view.load_shapes([shape])
    view.canvas.selected_shapes = [shape]
    view.canvas.set_editing(True)

    view.canvas.set_brush_mode(True)
    assert view.canvas.is_brush_mode
    view.canvas._apply_brush_to_mask(shape.mask, 40, 40, radius=3, add=False)
    view.canvas._brush_modified = True

    view.toggle_draw_mode(True, create_mode="rectangle")

    assert not view.canvas.is_brush_mode
    committed = view.canvas.shapes[0]
    assert committed.shape_type == "polygon"
    assert view.canvas.peek_undo_label() == view.tr("Edit brush")

    view.undo_shape_edit()

    restored = view.canvas.shapes[0]
    assert restored.shape_type == "rectangle"


def test_image_switch_commits_brush_before_loading(window, tmp_path):
    view = window.labeling_widget.view
    first_path = str(
        write_image(tmp_path / "first.png", (320, 240), (40, 40, 40))
    )
    second_path = str(
        write_image(tmp_path / "second.png", (100, 100), (0, 0, 0))
    )
    make_dataset(tmp_path, ["first.png", "second.png"])
    view.import_image_folder(str(tmp_path))
    open_image(view, first_path)
    login_operator(view)
    shape = _rect("brush", 20)
    view.load_shapes([shape])
    view.canvas.selected_shapes = [shape]
    view.canvas.set_editing(True)

    view.canvas.set_brush_mode(True)
    view.canvas._apply_brush_to_mask(shape.mask, 40, 40, radius=3, add=False)
    view.canvas._brush_modified = True

    open_image(view, second_path)

    saved = load_annotation(view, first_path)
    assert saved.shapes[0]["shape_type"] == "polygon"
    assert not (tmp_path / "first.json").exists()


def test_may_continue_commits_brush_before_close_or_image_change(
    window, tmp_path
):
    view, path = _open(window, tmp_path)
    shape = _rect("brush", 20)
    view.load_shapes([shape])
    view.canvas.selected_shapes = [shape]
    view.canvas.set_editing(True)

    view.canvas.set_brush_mode(True)
    view.canvas._apply_brush_to_mask(shape.mask, 40, 40, radius=3, add=False)
    view.canvas._brush_modified = True

    assert view.may_continue()
    assert not view.canvas.is_brush_mode

    saved = load_annotation(view, path)
    assert saved.shapes[0]["shape_type"] == "polygon"
    assert not (tmp_path / "image.json").exists()
