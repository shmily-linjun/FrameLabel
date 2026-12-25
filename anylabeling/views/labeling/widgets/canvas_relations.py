"""Relation overlay geometry and painting helpers.

Relation data (the list of relation dicts and the current/preview selection)
stays owned by the Canvas.  These functions receive that state explicitly so
they can run without importing ``canvas`` and can be unit-tested with plain
shapes and relation dicts.
"""

import math

from PyQt6 import QtCore, QtGui


def relation_segments(shapes, relations):
    """Return ``(relation_index, start, end)`` link segments."""
    shapes_by_id = {
        shape.other_data.get("shape_id"): shape
        for shape in shapes
        if shape.other_data.get("shape_id")
        and shape.visible
        and shape.points
    }
    pairs = {}
    for index, relation in enumerate(relations):
        subject = relation.get("subject_id")
        obj = relation.get("object_id")
        if subject not in shapes_by_id or obj not in shapes_by_id:
            continue
        if subject == obj:
            continue
        pairs.setdefault(tuple(sorted((subject, obj))), []).append(index)
    segments = []
    for pair, indices in pairs.items():
        a = shapes_by_id[pair[0]].bounding_rect().center()
        b = shapes_by_id[pair[1]].bounding_rect().center()
        dx, dy = b.x() - a.x(), b.y() - a.y()
        length = math.hypot(dx, dy)
        if not length:
            continue
        for order, index in enumerate(indices):
            offset = (order - (len(indices) - 1) / 2) * 24.0
            shift = QtCore.QPointF(
                -dy * offset / length, dx * offset / length
            )
            start, end = a + shift, b + shift
            if relations[index]["subject_id"] != pair[0]:
                start, end = end, start
            segments.append((index, start, end))
    return segments


def focused_relation(relations, preview_relation, selected_relation):
    """Return the preview or selected relation if it still exists."""
    for candidate in (preview_relation, selected_relation):
        if candidate is not None and any(
            candidate is relation for relation in relations
        ):
            return candidate
    return None


def _visible_fn(is_visible):
    if is_visible is None:
        return lambda shape: True
    return is_visible


def paint_relation_endpoints(
    painter, relation, shapes, *, scale, is_visible=None
):
    """Draw highlighted outlines for a relation's endpoint shapes."""
    visible_fn = _visible_fn(is_visible)
    endpoint_ids = {relation.get("subject_id"), relation.get("object_id")}
    painter.save()
    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    for shape in shapes:
        if (
            shape.other_data.get("shape_id") not in endpoint_ids
            or not shape.visible
            or not visible_fn(shape)
            or not shape.points
        ):
            continue
        path = shape.make_path()
        if shape.shape_type == "point":
            path = QtGui.QPainterPath()
            path.addEllipse(
                shape.points[0], 5.0 / scale, 5.0 / scale
            )
        elif shape.shape_type in (
            "rectangle",
            "rotation",
            "polygon",
            "quadrilateral",
        ):
            path.closeSubpath()
        color = QtGui.QColor(shape.line_color)
        color.setAlpha(255)
        if color.hsvHue() >= 0:
            color.setHsv(
                color.hsvHue(),
                max(color.hsvSaturation(), 160),
                min(color.value(), 230),
            )
        for line_color, width in (
            ("#333333", 9.0),
            ("white", 7.0),
            (color, 4.0),
        ):
            pen = QtGui.QPen(QtGui.QColor(line_color))
            pen.setWidthF(width)
            pen.setCosmetic(True)
            pen.setJoinStyle(QtCore.Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.drawPath(path)
    painter.restore()


def relation_layout(
    shapes,
    relations,
    *,
    scale,
    label_font_size,
    show_labels,
    show_scores,
):
    """Compute label rectangles for all relation links."""
    if not show_labels:
        return []
    font = QtGui.QFont("Arial", label_font_size)
    metrics = QtGui.QFontMetrics(font)
    layout = []
    for index, start, end in relation_segments(shapes, relations):
        relation = relations[index]
        text = relation.get("label", "")
        if relation.get("score") is not None and show_scores:
            text += f" · {relation['score']:.2f}"
        bounds = QtCore.QRectF(
            0,
            0,
            (metrics.tightBoundingRect(text).width() + 8) / scale,
            (metrics.height() + 4) / scale,
        )
        bounds.moveCenter((start + end) / 2)
        layout.append((index, start, end, text, QtCore.QRectF(bounds)))
    return layout


def relation_label_at(
    shapes,
    relations,
    pos,
    *,
    scale,
    label_font_size,
    show_labels,
    show_scores,
    preview_relation,
    selected_relation,
):
    """Return the relation index whose label is under ``pos``."""
    margin = 5 / scale
    layout = relation_layout(
        shapes,
        relations,
        scale=scale,
        label_font_size=label_font_size,
        show_labels=show_labels,
        show_scores=show_scores,
    )
    focused = focused_relation(
        relations, preview_relation, selected_relation
    )
    if focused is not None:
        layout.sort(key=lambda item: relations[item[0]] is focused)
    for index, _, _, _, bounds in reversed(layout):
        if bounds.adjusted(-margin, -margin, margin, margin).contains(pos):
            return index
    return None


def paint_relations(
    painter,
    shapes,
    relations,
    *,
    preview_relation,
    selected_relation,
    show_linking,
    show_labels,
    show_scores,
    scale,
    label_font_size,
    is_visible=None,
):
    """Paint relation links, labels and endpoint highlights."""
    if not show_linking:
        return
    visible_fn = _visible_fn(is_visible)
    painter.save()
    focused = focused_relation(
        relations, preview_relation, selected_relation
    )
    opacity = painter.opacity()
    if focused is not None:
        paint_relation_endpoints(
            painter,
            focused,
            shapes,
            scale=scale,
            is_visible=visible_fn,
        )
    segments = relation_segments(shapes, relations)
    layout = relation_layout(
        shapes,
        relations,
        scale=scale,
        label_font_size=label_font_size,
        show_labels=show_labels,
        show_scores=show_scores,
    )
    if focused is not None:
        segments.sort(
            key=lambda item: relations[item[0]] is focused
        )
        layout.sort(key=lambda item: relations[item[0]] is focused)
    for index, start, end in segments:
        is_focused = relations[index] is focused
        painter.setOpacity(
            opacity if focused is None or is_focused else opacity * 0.25
        )
        pen = QtGui.QPen(QtGui.QColor("#00bcd4"))
        pen.setWidthF((3.5 if is_focused else 2.0) / scale)
        painter.setPen(pen)
        painter.setBrush(QtGui.QColor("#00bcd4"))
        painter.drawLine(start, end)
        angle = math.atan2(end.y() - start.y(), end.x() - start.x())
        size = 11.0 / scale
        tip = end
        painter.drawPolygon(
            QtGui.QPolygonF(
                [
                    tip,
                    QtCore.QPointF(
                        tip.x() - size * math.cos(angle - math.pi / 6),
                        tip.y() - size * math.sin(angle - math.pi / 6),
                    ),
                    QtCore.QPointF(
                        tip.x() - size * math.cos(angle + math.pi / 6),
                        tip.y() - size * math.sin(angle + math.pi / 6),
                    ),
                ]
            )
        )
    label_transform = painter.transform()
    painter.resetTransform()
    painter.setFont(QtGui.QFont("Arial", label_font_size))
    for index, start, end, text, bounds in layout:
        is_focused = relations[index] is focused
        painter.setOpacity(
            opacity if focused is None or is_focused else opacity * 0.25
        )
        bounds = label_transform.mapRect(bounds)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(0, 0, 0))
        painter.drawRoundedRect(bounds, 4, 4)
        painter.setPen(QtGui.QColor("white"))
        painter.drawText(
            bounds, QtCore.Qt.AlignmentFlag.AlignCenter, text
        )
        if is_focused:
            painter.setPen(QtGui.QPen(QtGui.QColor("#00bcd4"), 1))
            painter.setBrush(QtGui.QColor("white"))
            size = 6
            for point in (
                bounds.topLeft(),
                bounds.topRight(),
                bounds.bottomLeft(),
                bounds.bottomRight(),
            ):
                painter.drawRect(
                    QtCore.QRectF(
                        point.x() - size / 2,
                        point.y() - size / 2,
                        size,
                        size,
                    )
                )
    painter.restore()
