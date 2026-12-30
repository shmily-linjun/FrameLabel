"""Regression tests for module-level imports missing after fork.112 split."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling import resources  # noqa: F401  register icon resources
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.widgets.canvas import Canvas


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def canvas(app):
    widget = Canvas(parent=None)
    widget.resize(200, 150)
    widget.pixmap = QtGui.QPixmap(200, 150)
    widget.pixmap.fill(QtGui.QColor("white"))
    yield widget
    widget.close()
    widget.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _run_canvas_paint(widget):
    widget._paint_canvas(QtGui.QPaintEvent(widget.rect()))


def test_polygon_fill_preview_paint_uses_module_copy(canvas, monkeypatch):
    """Reproduces canvas_renderer.py:195 copy.copy(self.current) NameError."""
    canvas.create_mode = "polygon"
    canvas.set_fill_drawing(True)
    current = Shape(label="", shape_type="polygon")
    current.points = [QtCore.QPointF(20, 20), QtCore.QPointF(60, 20)]
    canvas.current = current
    canvas.line.points = [QtCore.QPointF(60, 20), QtCore.QPointF(45, 55)]

    painted = []
    original_paint = Shape.paint

    def spy_paint(self, painter, opacity):
        painted.append((self is current, list(self.points), self.fill))
        return original_paint(self, painter, opacity)

    monkeypatch.setattr(Shape, "paint", spy_paint)
    _run_canvas_paint(canvas)

    preview_calls = [c for c in painted if not c[0] and c[2]]
    assert preview_calls, "polygon fill preview shape was not painted"
    assert len(preview_calls[-1][1]) == 3  # 2 vertices + cursor point from line[1]


def test_quadrilateral_fill_preview_paint_uses_module_copy(canvas, monkeypatch):
    """Covers canvas_renderer.py:206 (quadrilateral fill preview copy.copy)."""
    canvas.create_mode = "quadrilateral"
    canvas.set_fill_drawing(True)
    current = Shape(label="", shape_type="quadrilateral")
    current.points = [
        QtCore.QPointF(20, 20),
        QtCore.QPointF(60, 20),
        QtCore.QPointF(60, 50),
    ]
    canvas.current = current
    canvas.line.points = [QtCore.QPointF(60, 50), QtCore.QPointF(20, 50)]

    painted = []
    original_paint = Shape.paint

    def spy_paint(self, painter, opacity):
        painted.append((self is current, list(self.points), self.fill, self._closed))
        return original_paint(self, painter, opacity)

    monkeypatch.setattr(Shape, "paint", spy_paint)
    _run_canvas_paint(canvas)

    preview_calls = [c for c in painted if not c[0] and c[2] and c[3]]
    assert preview_calls, "quadrilateral fill preview shape was not painted"
    assert len(preview_calls[-1][1]) == 4


def test_brush_overlay_difficult_pen_style_uses_module_qt(canvas, monkeypatch):
    """Reproduces canvas_brush.py:998 Qt.PenStyle.DashLine NameError."""
    shape = Shape(label="difficult", shape_type="polygon")
    shape.visible = True
    shape.difficult = True
    shape._brush_using_mask = True
    shape.mask = np.ones((30, 30), dtype=np.uint8)
    canvas.shapes = [shape]

    path = QtGui.QPainterPath()
    path.addRect(5, 5, 20, 20)
    monkeypatch.setattr(
        canvas._brush_tool, "_get_brush_render_data", lambda s: path
    )
    canvas._brush_tool._brush_punch_active = False

    image = QtGui.QImage(64, 64, QtGui.QImage.Format.Format_ARGB32)
    image.fill(QtGui.QColor("white"))
    painter = QtGui.QPainter(image)
    try:
        canvas._brush_tool._paint_brush_overlays(painter)
        assert painter.pen().style() == QtCore.Qt.PenStyle.DashLine
    finally:
        painter.end()
