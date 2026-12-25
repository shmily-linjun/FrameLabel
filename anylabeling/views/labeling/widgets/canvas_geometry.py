"""Pure geometry helpers extracted from the labeling canvas.

The functions in this module operate on shapes / points / dimensions only.
They must not import :mod:`canvas` so the canvas can delegate to them without
creating a circular dependency.
"""

import math

from PyQt6 import QtCore, QtGui

from .. import utils
from . import canvas_cuboid


def close_enough(p1, p2, epsilon, scale):
    """Check if two points are close enough at the current canvas scale."""
    return utils.distance(p1 - p2) < (epsilon / scale)


def snap_line_pos(anchor, pos):
    """Snap a line endpoint to the horizontal or vertical axis."""
    dx = abs(pos.x() - anchor.x())
    dy = abs(pos.y() - anchor.y())
    if dx >= dy:
        return QtCore.QPointF(pos.x(), anchor.y())
    return QtCore.QPointF(anchor.x(), pos.y())


def get_cross_point(a1, b1, a2, b2):
    """Return the intersection of two lines in ``y = a*x + b`` form."""
    x = (b2 - b1) / (a1 - a2)
    y = (a1 * b2 - a2 * b1) / (a1 - a2)
    return QtCore.QPointF(x, y)


def get_adjoint_points(theta, p3, p1, index):
    """Compute the neighbouring rectangle vertices for a rotated vertex."""
    a1 = math.tan(theta)
    if a1 == 0:
        if index % 2 == 0:
            p2 = QtCore.QPointF(p3.x(), p1.y())
            p4 = QtCore.QPointF(p1.x(), p3.y())
        else:
            p4 = QtCore.QPointF(p3.x(), p1.y())
            p2 = QtCore.QPointF(p1.x(), p3.y())
    else:
        a3 = a1
        a2 = -1 / a1
        a4 = -1 / a1
        b1 = p1.y() - a1 * p1.x()
        b2 = p1.y() - a2 * p1.x()
        b3 = p3.y() - a1 * p3.x()
        b4 = p3.y() - a2 * p3.x()

        if index % 2 == 0:
            p2 = get_cross_point(a1, b1, a4, b4)
            p4 = get_cross_point(a2, b2, a3, b3)
        else:
            p4 = get_cross_point(a1, b1, a4, b4)
            p2 = get_cross_point(a2, b2, a3, b3)

    return p2, p3, p4


def make_rectangle_points(pt1, pt2):
    """Return the four corners of the axis-aligned rectangle."""
    min_x = min(pt1.x(), pt2.x())
    min_y = min(pt1.y(), pt2.y())
    max_x = max(pt1.x(), pt2.x())
    max_y = max(pt1.y(), pt2.y())
    return [
        QtCore.QPointF(min_x, min_y),
        QtCore.QPointF(max_x, min_y),
        QtCore.QPointF(max_x, max_y),
        QtCore.QPointF(min_x, max_y),
    ]


def rotate_point(p, center, theta):
    """Rotate ``p`` around ``center`` by ``theta`` radians."""
    order = p - center
    cos_theta = math.cos(theta)
    sin_theta = math.sin(theta)
    p_res_x = cos_theta * order.x() + sin_theta * order.y()
    p_res_y = -sin_theta * order.x() + cos_theta * order.y()
    return QtCore.QPointF(center.x() + p_res_x, center.y() + p_res_y)


def intersecting_edges(point1, point2, points):
    """Find intersecting edges.

    For each edge formed by ``points``, yield the intersection with the line
    segment ``point1 - point2`` and the distance to the edge midpoint, so the
    caller can pick the closest crossing.
    """
    x1, y1 = point1
    x2, y2 = point2
    for i in range(4):
        x3, y3 = points[i]
        x4, y4 = points[(i + 1) % 4]
        denom = (y4 - y3) * (x2 - x1) - (x4 - x3) * (y2 - y1)
        nua = (x4 - x3) * (y1 - y3) - (y4 - y3) * (x1 - x3)
        nub = (x2 - x1) * (y1 - y3) - (y2 - y1) * (x1 - x3)
        if denom == 0:
            # This covers two cases:
            #   nua == nub == 0: Coincident
            #   otherwise: Parallel
            continue
        ua, ub = nua / denom, nub / denom
        if 0 <= ua <= 1 and 0 <= ub <= 1:
            x = x1 + ua * (x2 - x1)
            y = y1 + ua * (y2 - y1)
            m = QtCore.QPointF((x3 + x4) / 2, (y3 + y4) / 2)
            d = utils.distance(m - QtCore.QPointF(x2, y2))
            yield d, i, (x, y)


def intersection_point(p1, p2, width, height):
    """Find where a segment from inside the image exits its border."""
    points = [
        (0, 0),
        (width - 1, 0),
        (width - 1, height - 1),
        (0, height - 1),
    ]
    # x1, y1 should be in the pixmap, x2, y2 should be out of the pixmap
    x1 = min(max(p1.x(), 0), width - 1)
    y1 = min(max(p1.y(), 0), height - 1)
    x2, y2 = p2.x(), p2.y()
    _, i, (x, y) = min(intersecting_edges((x1, y1), (x2, y2), points))
    x3, y3 = points[i]
    x4, y4 = points[(i + 1) % 4]
    x1, y1 = int(x1), int(y1)
    x2, y2 = int(x2), int(y2)
    x3, y3 = int(x3), int(y3)
    x4, y4 = int(x4), int(y4)
    if (x, y) == (x1, y1):
        # Handle cases where previous point is on one of the edges.
        if x3 == x4:
            return QtCore.QPointF(x3, min(max(0, y2), max(y3, y4)))
        # y3 == y4
        return QtCore.QPointF(min(max(0, x2), max(x3, x4)), y3)
    return QtCore.QPointF(int(x), int(y))


def clip_rectangle_to_pixmap(shape, width, height):
    """Clip a rectangle shape to image boundaries."""
    if shape.shape_type != "rectangle":
        return True

    points = shape.points
    if len(points) != 4:
        return True

    x_coords = [p.x() for p in points]
    y_coords = [p.y() for p in points]
    min_x, max_x = min(x_coords), max(x_coords)
    min_y, max_y = min(y_coords), max(y_coords)

    clipped_min_x = max(0, min_x)
    clipped_min_y = max(0, min_y)
    clipped_max_x = min(width, max_x)
    clipped_max_y = min(height, max_y)

    if (
        clipped_max_x - clipped_min_x < 1
        or clipped_max_y - clipped_min_y < 1
    ):
        return False

    shape.points = [
        QtCore.QPointF(clipped_min_x, clipped_min_y),
        QtCore.QPointF(clipped_max_x, clipped_min_y),
        QtCore.QPointF(clipped_max_x, clipped_max_y),
        QtCore.QPointF(clipped_min_x, clipped_max_y),
    ]
    return True


def clip_rotation_to_pixmap(shape, width, height):
    """Clip an unrotated rotation shape's bounding box to image boundaries."""
    if shape.shape_type != "rotation":
        return True
    if shape.direction != 0:
        return True
    if len(shape.points) != 4:
        return True

    x_coords = [p.x() for p in shape.points]
    y_coords = [p.y() for p in shape.points]
    min_x, max_x = min(x_coords), max(x_coords)
    min_y, max_y = min(y_coords), max(y_coords)

    clipped_min_x = max(0, min_x)
    clipped_min_y = max(0, min_y)
    clipped_max_x = min(width, max_x)
    clipped_max_y = min(height, max_y)

    if (
        clipped_max_x - clipped_min_x < 1
        or clipped_max_y - clipped_min_y < 1
    ):
        return False

    shape.points = [
        QtCore.QPointF(clipped_min_x, clipped_min_y),
        QtCore.QPointF(clipped_max_x, clipped_min_y),
        QtCore.QPointF(clipped_max_x, clipped_max_y),
        QtCore.QPointF(clipped_min_x, clipped_max_y),
    ]
    shape.center = QtCore.QPointF(
        (clipped_min_x + clipped_max_x) / 2,
        (clipped_min_y + clipped_max_y) / 2,
    )
    return True


def clip_quadrilateral_to_pixmap(shape, width, height):
    """Clamp quadrilateral vertices to image boundaries."""
    points = [
        QtCore.QPointF(
            min(max(point.x(), 0), width),
            min(max(point.y(), 0), height),
        )
        for point in shape.points
    ]
    bounds = QtGui.QPolygonF(points).boundingRect()
    if bounds.width() < 1 or bounds.height() < 1:
        return False
    shape.points = points
    return True


def clip_polyshape_to_pixmap(shape, width, height):
    """Clip a polygon / open polyline to image boundaries."""
    if shape.shape_type == "quadrilateral":
        return clip_quadrilateral_to_pixmap(shape, width, height)
    closed = shape.shape_type == "polygon"
    points = list(shape.points)
    for horizontal, limit in (
        (True, width),
        (False, height),
    ):
        cropped = []
        for index, point in enumerate(points):
            start = point.x() if horizontal else point.y()
            if 0 <= start <= limit:
                if not cropped or cropped[-1] != point:
                    cropped.append(point)
            if not closed and index == len(points) - 1:
                break
            following = points[(index + 1) % len(points)]
            end = following.x() if horizontal else following.y()
            if start == end:
                continue
            edges = (0, limit) if end > start else (limit, 0)
            for edge in edges:
                ratio = (edge - start) / (end - start)
                if not 0 <= ratio <= 1:
                    continue
                intersection = point + (following - point) * ratio
                if horizontal:
                    intersection.setX(edge)
                else:
                    intersection.setY(edge)
                if not cropped or cropped[-1] != intersection:
                    cropped.append(intersection)
        points = cropped
    if closed and len(points) > 1 and points[0] == points[-1]:
        points.pop()
    if len(points) < (3 if closed else 2):
        return False
    bounds = QtGui.QPolygonF(points).boundingRect()
    if closed:
        if bounds.width() < 1 and bounds.height() <= 1:
            return False
    elif bounds.width() < 1 and bounds.height() < 1:
        return False
    shape.points = points
    return True


def shape_hit_candidates(
    shapes, point, *, epsilon, scale, is_visible=None
):
    """Return shapes under a point in interaction priority order.

    The ordering must stay identical to the historical Canvas implementation:
    vertices first (nearest first), then edges, then shape interiors (larger
    areas first), with stack order used as the final tie-breaker.
    """
    visible_fn = is_visible or (lambda shape: True)
    candidates = []
    hit_epsilon = epsilon / scale
    for stack_index, shape in enumerate(shapes):
        if not visible_fn(shape):
            continue

        rect = shape.bounding_rect()
        area = max(0.0, rect.width()) * max(0.0, rect.height())
        vertex_distance = None
        if not shape.locked:
            if shape.shape_type == "cuboid" and len(shape.points) == 8:
                vertex_index = canvas_cuboid.nearest_cuboid_control(
                    shape, point, hit_epsilon
                )
                vertex = (
                    canvas_cuboid.cuboid_control_point(
                        shape, vertex_index
                    )
                    if vertex_index is not None
                    else None
                )
            else:
                vertex_index = shape.nearest_vertex(
                    point, hit_epsilon
                )
                vertex = (
                    shape.points[vertex_index]
                    if vertex_index is not None
                    else None
                )
            if vertex is not None:
                vertex_distance = utils.distance(vertex - point)

        if vertex_distance is not None:
            priority = (0, vertex_distance, area, -stack_index)
            candidates.append((priority, shape))
            continue

        if (
            not shape.locked
            and len(shape.points) > 1
            and shape.can_add_point()
            and shape.shape_type != "quadrilateral"
        ):
            edge_index = shape.nearest_edge(point, hit_epsilon)
            if edge_index is not None:
                line = [
                    shape.points[edge_index - 1],
                    shape.points[edge_index],
                ]
                edge_distance = utils.distance_to_line(point, line)
                priority = (1, edge_distance, area, -stack_index)
                candidates.append((priority, shape))
                continue

        if shape.shape_type in ["point", "line", "linestrip"]:
            vertex_index = shape.nearest_vertex(
                point, hit_epsilon * 3
            )
            if vertex_index is None:
                continue
            distance = utils.distance(
                shape.points[vertex_index] - point
            )
            priority = (1, distance, area, -stack_index)
            candidates.append((priority, shape))
            continue

        if shape.shape_type == "cuboid" and len(shape.points) == 8:
            front_path = canvas_cuboid.cuboid_face_path(
                shape, canvas_cuboid.CUBOID_FACE_FRONT
            )
            hit = (
                front_path is not None and front_path.contains(point)
            ) or (
                canvas_cuboid.cuboid_face_hit_test(shape, point)
                is not None
            )
        else:
            hit = len(shape.points) > 1 and shape.contains_point(
                point
            )
        if hit:
            priority = (2, area, 0.0, -stack_index)
            candidates.append((priority, shape))

    candidates.sort(key=lambda item: item[0])
    return [shape for _, shape in candidates]
