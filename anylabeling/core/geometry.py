"""Qt-free points and geometry helpers used by backend services."""

from __future__ import annotations

import math

import cv2
import numpy as np


class Point:
    """Minimal immutable point compatible with the ``x()``/``y()`` protocol.

    The horizontal/vertical geometry needs a value type that does not require
    a Qt binding.  Upstream code uses Qt's ``QPointF``; keeping the same
    accessors lets data objects move to the backend without dragging Qt
    along.
    """

    __slots__ = ("_x", "_y")

    def __init__(self, x=0.0, y=0.0):
        if isinstance(x, Point) and y == 0.0:
            x, y = x.x(), x.y()
        self._x = float(x)
        self._y = float(y)

    def x(self) -> float:
        return self._x

    def y(self) -> float:
        return self._y

    def __iter__(self):
        yield self._x
        yield self._y

    def __getitem__(self, index):
        return (self._x, self._y)[index]

    def __len__(self):
        return 2

    def __add__(self, other):
        return Point(self._x + other.x(), self._y + other.y())

    def __sub__(self, other):
        return Point(self._x - other.x(), self._y - other.y())

    def __mul__(self, scalar):
        return Point(self._x * scalar, self._y * scalar)

    __rmul__ = __mul__

    def __truediv__(self, scalar):
        return Point(self._x / scalar, self._y / scalar)

    def __neg__(self):
        return Point(-self._x, -self._y)

    def __eq__(self, other):
        try:
            return self._x == other.x() and self._y == other.y()
        except AttributeError:
            return NotImplemented

    def __hash__(self):
        return hash((self._x, self._y))

    def __repr__(self):
        return f"Point({self._x!r}, {self._y!r})"


def distance(p1, p2) -> float:
    return math.hypot(p1.x() - p2.x(), p1.y() - p2.y())


def square_dist(p, q) -> float:
    return (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2


def distance_to_line(point, line) -> float:
    """Shortest distance from ``point`` to the segment ``line``."""

    p1, p2 = line
    p1 = np.array([p1.x(), p1.y()])
    p2 = np.array([p2.x(), p2.y()])
    p3 = np.array([point.x(), point.y()])
    if np.dot((p3 - p1), (p2 - p1)) < 0:
        return float(np.linalg.norm(p3 - p1))
    if np.dot((p3 - p2), (p1 - p2)) < 0:
        return float(np.linalg.norm(p3 - p2))
    if np.linalg.norm(p2 - p1) == 0:
        return float(np.linalg.norm(p3 - p1))
    line_vector = p2 - p1
    point_vector = p1 - p3
    cross_product = (
        line_vector[0] * point_vector[1]
        - line_vector[1] * point_vector[0]
    )
    return float(abs(cross_product) / np.linalg.norm(line_vector))


def rectangle_from_diagonal(diagonal_vertices):
    """Expand two diagonal corners to ``[tl, tr, br, bl]``."""

    x1, y1 = diagonal_vertices[0]
    x2, y2 = diagonal_vertices[1]
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def is_possible_rectangle(points) -> bool:
    if len(points) != 4:
        return False
    dists = sorted(square_dist(points[i], points[(i + 1) % 4]) for i in range(4))
    return dists[0] == dists[1] and dists[2] == dists[3]


def get_bounding_boxes(contours):
    """Return horizontal and rotated bounding boxes from image contours."""

    x, y, w, h = cv2.boundingRect(contours)
    rectangle_box = np.array([x, y, x + w, y + h], dtype=np.int64)
    bounding_box = cv2.minAreaRect(contours)
    corner_points = cv2.boxPoints(bounding_box)
    cx, cy = np.mean(corner_points, axis=0)
    corner_points = sorted(
        corner_points, key=lambda p: np.arctan2(p[1] - cy, p[0] - cx)
    )
    rotation_box = np.int64(corner_points)
    return rectangle_box, rotation_box
