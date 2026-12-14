"""Polygon interior rings (holes) in the annotation model."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtGui  # noqa: E402

from anylabeling.views.labeling.shape import Shape  # noqa: E402


def make_ring():
    shape = Shape(label="ring", shape_type="polygon")
    shape.points = [
        QtCore.QPointF(*point)
        for point in [(10, 10), (90, 10), (90, 90), (10, 90)]
    ]
    shape.holes = [
        [
            QtCore.QPointF(*point)
            for point in [(40, 40), (40, 60), (60, 60), (60, 40)]
        ]
    ]
    shape.close()
    return shape


def test_holes_round_trip_and_are_omitted_when_empty():
    shape = make_ring()
    data = shape.to_dict()
    assert data["holes"] == [
        [[40.0, 40.0], [40.0, 60.0], [60.0, 60.0], [60.0, 40.0]]
    ]

    restored = Shape().load_from_dict(data)
    assert len(restored.holes) == 1
    assert [(p.x(), p.y()) for p in restored.holes[0]] == [
        (40.0, 40.0),
        (40.0, 60.0),
        (60.0, 60.0),
        (60.0, 40.0),
    ]

    plain = Shape(label="plain", shape_type="polygon")
    plain.points = shape.points
    plain.close()
    assert "holes" not in plain.to_dict()


def test_invalid_holes_are_dropped_on_load():
    data = {
        "label": "ring",
        "points": [[0, 0], [10, 0], [10, 10]],
        "shape_type": "polygon",
        "holes": [[[1, 1], [2, 2]], "bad", [[1, 1], [2, 2], [3, 3]]],
    }
    shape = Shape().load_from_dict(data)
    assert len(shape.holes) == 1


def test_non_polygon_holes_are_ignored():
    data = {
        "label": "box",
        "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
        "shape_type": "rectangle",
        "holes": [[[1, 1], [2, 1], [2, 2]]],
    }
    shape = Shape().load_from_dict(data)
    assert shape.holes == []


def test_hit_testing_and_bounding_box_respect_holes():
    shape = make_ring()
    assert shape.contains_point(QtCore.QPointF(20, 50)) is True
    assert shape.contains_point(QtCore.QPointF(50, 50)) is False
    assert shape.bounding_rect() == QtCore.QRectF(10, 10, 80, 80)


def test_fill_painting_leaves_the_hole_empty():
    shape = make_ring()
    shape.fill = True
    shape.line_color = QtGui.QColor(0, 255, 0, 255)
    shape.fill_color = QtGui.QColor(0, 255, 0, 255)

    image = QtGui.QImage(100, 100, QtGui.QImage.Format.Format_ARGB32)
    image.fill(QtGui.QColor("white"))
    painter = QtGui.QPainter(image)
    shape.paint(painter)
    painter.end()

    assert image.pixelColor(20, 50).green() > 200
    assert image.pixelColor(50, 50) == QtGui.QColor("white")


def test_move_and_copy_keep_holes_in_sync():
    shape = make_ring()
    shape.move_by(QtCore.QPointF(5, 7))
    assert (shape.holes[0][0].x(), shape.holes[0][0].y()) == (45, 47)

    cloned = shape.copy()
    assert cloned.holes[0][0] is not shape.holes[0][0]
    cloned.move_by(QtCore.QPointF(-5, -7))
    assert (cloned.holes[0][0].x(), cloned.holes[0][0].y()) == (40, 40)
    assert (shape.holes[0][0].x(), shape.holes[0][0].y()) == (45, 47)
