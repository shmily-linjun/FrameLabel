"""Tests for the pure Canvas helper modules and compatibility delegates."""

import ast
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.widgets import (
    canvas_cuboid,
    canvas_evaluation,
    canvas_geometry,
    canvas_mask,
)
from anylabeling.views.labeling.widgets.canvas import Canvas


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def canvas(app):
    widget = Canvas(parent=None)
    widget.resize(350, 120)
    widget.pixmap = QtGui.QPixmap(350, 120)
    widget.pixmap.fill(QtGui.QColor("white"))
    yield widget
    widget.close()
    widget.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def make_rect(label, x, y=20, width=30, height=30, shape_id=None):
    shape = Shape(label=label, shape_type="rectangle")
    shape.points = [
        QtCore.QPointF(x, y),
        QtCore.QPointF(x + width, y),
        QtCore.QPointF(x + width, y + height),
        QtCore.QPointF(x, y + height),
    ]
    if shape_id is not None:
        shape.other_data["shape_id"] = shape_id
    shape.close()
    return shape


def set_relations(canvas):
    canvas.shapes = [
        make_rect("a", 20, shape_id="a"),
        make_rect("b", 160, shape_id="b"),
        make_rect("c", 260, shape_id="c"),
    ]
    canvas.relations = [
        {
            "subject_id": "a",
            "object_id": "b",
            "label": "beside",
            "score": 0.7,
        },
        {
            "subject_id": "b",
            "object_id": "c",
            "label": "near",
            "score": 0.6,
        },
    ]
    return canvas.shapes, canvas.relations


def render_relations(canvas):
    image = QtGui.QImage(
        350, 120, QtGui.QImage.Format.Format_RGB32
    )
    image.fill(QtGui.QColor("white"))
    painter = QtGui.QPainter(image)
    canvas._paint_relations(painter)
    painter.end()
    return image


def test_geometry_helpers_clip_and_snap():
    polygon = Shape(shape_type="polygon")
    polygon.points = [
        QtCore.QPointF(-20, -20),
        QtCore.QPointF(120, -20),
        QtCore.QPointF(120, 100),
        QtCore.QPointF(-20, 100),
    ]
    polygon.close()

    assert canvas_geometry.clip_polyshape_to_pixmap(polygon, 100, 80)
    assert {(p.x(), p.y()) for p in polygon.points} == {
        (0, 0),
        (100, 0),
        (100, 80),
        (0, 80),
    }
    assert canvas_geometry.snap_line_pos(
        QtCore.QPointF(0, 0), QtCore.QPointF(10, 4)
    ) == QtCore.QPointF(10, 0)
    assert canvas_geometry.snap_line_pos(
        QtCore.QPointF(0, 0), QtCore.QPointF(2, 10)
    ) == QtCore.QPointF(0, 10)


def test_cuboid_module_does_not_need_a_canvas():
    shape = Shape(label="box", shape_type="cuboid")
    front = [
        QtCore.QPointF(20, 30),
        QtCore.QPointF(120, 30),
        QtCore.QPointF(120, 140),
        QtCore.QPointF(20, 140),
    ]
    canvas_cuboid.set_cuboid_points(
        shape,
        front,
        QtCore.QPointF(24, -24),
        [24.0, -24.0],
        5.0,
    )
    assert len(shape.points) == 8
    assert shape.get_cuboid_depth_vector() == pytest.approx([24.0, -24.0])
    assert canvas_cuboid.cuboid_constraint_margin(5.0) == 2.0


def test_mask_helpers_and_canvas_version_bump(canvas):
    mask = canvas_mask.polygon_to_mask(
        [(10, 10), (30, 10), (30, 30), (10, 30)], (40, 40)
    )
    assert mask[20, 20] == 255
    assert mask[0, 0] == 0
    components = canvas_mask.mask_components(mask)
    assert len(components) == 1
    assert canvas_mask.mask_to_polylines(mask)

    shape = Shape(label="polygon", shape_type="polygon")
    shape.points = [
        QtCore.QPointF(10, 10),
        QtCore.QPointF(50, 10),
        QtCore.QPointF(50, 50),
        QtCore.QPointF(10, 50),
    ]
    shape.close()
    shape.mask = np.zeros((100, 100), dtype=np.uint8)
    shape.mask[10:51, 10:51] = 255
    shape._brush_mask_version = 0
    canvas._brush_overlay_cache[shape] = (0, object())

    assert canvas._update_shape_points_from_mask(shape)
    assert shape._brush_mask_version == 1
    assert shape not in canvas._brush_overlay_cache


def test_evaluation_overlay_keeps_state_separate(canvas):
    prediction = make_rect("prediction", 20, 20, 60, 60)
    canvas.evaluation_shapes = [prediction]
    canvas.show_evaluation_predictions = False

    assert canvas.evaluation_shapes == [prediction]
    assert canvas.show_evaluation_predictions is False
    assert canvas.shapes == []

    canvas.clear_evaluation_shapes()
    assert canvas.evaluation_shapes == []

    overlay = canvas_evaluation.EvaluationOverlay()
    overlay.set_shapes([prediction])
    overlay.clear()
    assert overlay.shapes == [] and overlay.visible is True


def test_relation_helpers_and_canvas_wrappers(canvas):
    shapes, relations = set_relations(canvas)

    segments = canvas._relation_segments()
    assert len(segments) == 2
    assert segments[0][1].x() < segments[0][2].x()

    layout = canvas._relation_layout()
    assert [item[3] for item in layout] == [
        "beside · 0.70",
        "near · 0.60",
    ]
    assert canvas._relation_label_at(layout[0][4].center()) == 0
    assert canvas._focused_relation() is None

    canvas.selected_relation = relations[0]
    assert canvas._focused_relation() is relations[0]
    assert canvas._relation_label_at(layout[0][4].center()) == 0

    before = render_relations(canvas)
    assert before.pixelColor(260, 25) == QtGui.QColor("white")
    canvas.selected_relation = None
    canvas.preview_relation = relations[0]
    after = render_relations(canvas)
    assert after.pixelColor(20, 25) != QtGui.QColor("white")
    assert after.pixelColor(160, 25) != QtGui.QColor("white")
    assert after.pixelColor(260, 25) == QtGui.QColor("white")

    canvas.show_labels = False
    assert canvas._relation_layout() == []
    assert len(canvas._relation_segments()) == 2

    image = QtGui.QImage(
        350, 120, QtGui.QImage.Format.Format_RGB32
    )
    image.fill(QtGui.QColor("white"))
    painter = QtGui.QPainter(image)
    canvas._paint_relation_endpoints(painter, relations[0])
    painter.end()
    assert image.pixelColor(20, 25) != QtGui.QColor("white")
    assert image.pixelColor(260, 25) == QtGui.QColor("white")


def test_relation_label_click_selects_relation(canvas):
    shapes, relations = set_relations(canvas)
    assert shapes and relations
    canvas.set_editing(True)

    layout = canvas._relation_layout()
    point = (
        layout[0][4].center() + canvas.offset_to_center()
    ) * canvas.scale
    event = QtGui.QMouseEvent(
        QtCore.QEvent.Type.MouseButtonPress,
        point,
        point,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )
    canvas.mousePressEvent(event)

    assert canvas.selected_relation is relations[0]
    assert canvas._focused_relation() is relations[0]


def test_canvas_helper_modules_do_not_import_canvas():
    widgets_dir = (
        Path(__file__).resolve().parents[2]
        / "anylabeling"
        / "views"
        / "labeling"
        / "widgets"
    )
    for filename in (
        "canvas_geometry.py",
        "canvas_cuboid.py",
        "canvas_mask.py",
        "canvas_evaluation.py",
        "canvas_relations.py",
    ):
        tree = ast.parse((widgets_dir / filename).read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(
                    alias.name == "canvas"
                    or alias.name.endswith(".canvas")
                    for alias in node.names
                ), filename
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module == "canvas" or module.endswith(".canvas"):
                    raise AssertionError(filename)
                if module == "" and any(
                    alias.name == "canvas" for alias in node.names
                ):
                    raise AssertionError(filename)
