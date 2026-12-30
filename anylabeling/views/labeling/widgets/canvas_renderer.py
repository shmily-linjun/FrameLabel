"""Painting pipeline for the labeling canvas.

The renderer has no widget state of its own; it reads the host canvas through
``__getattr__`` so all historical attributes, compatibility wrappers and
monkeypatches keep working.  The painting order is intentionally identical to
the former ``Canvas._paint_canvas`` implementation.
"""

import copy
import math

import cv2
import numpy as np
from PyQt6 import QtCore, QtGui
from PyQt6.QtCore import Qt

from ..shape import Shape


class CanvasRenderer:
    """Draw the canvas image, annotation layers, overlays and labels."""

    def __init__(self, host):
        self.host = host

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.host, name)

    def _paint_bitmap(self, painter):
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(
            QtGui.QPainter.RenderHint.SmoothPixmapTransform, False
        )
        painter.setOpacity(1.0)
        painter.setClipRect(self.pixmap.rect())
        painter.fillRect(self.pixmap.rect(), Qt.GlobalColor.black)
        shapes = self.shapes + ([self.current] if self.current else [])
        for shape in shapes:
            if not shape.visible or not self.is_visible(shape):
                continue
            if shape._brush_using_mask and shape.mask is not None:
                mask = np.ascontiguousarray(shape.mask != 0, dtype=np.uint8)
                height, width = mask.shape
                image = QtGui.QImage(
                    mask.data,
                    width,
                    height,
                    mask.strides[0],
                    QtGui.QImage.Format.Format_Indexed8,
                )
                image.setColorTable([0, QtGui.qRgb(255, 255, 255)])
                painter.drawImage(0, 0, image)
                continue
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(Qt.GlobalColor.white)
            if shape.shape_type == "point" and shape.points:
                radius = shape.point_size / 2
                painter.drawEllipse(shape.points[0], radius, radius)
            elif shape.shape_type in ("line", "linestrip"):
                painter.setPen(
                    QtGui.QPen(Qt.GlobalColor.white, shape.line_width)
                )
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolyline(QtGui.QPolygonF(shape.points))
            elif (
                shape.shape_type in ("rectangle", "rotation")
                and len(shape.points) == 2
            ):
                painter.drawRect(shape.get_rect_from_line(*shape.points))
            elif shape.shape_type == "cuboid" and len(shape.points) >= 8:
                points = np.array(
                    [(point.x(), point.y()) for point in shape.points[:8]],
                    dtype=np.float32,
                )
                hull = cv2.convexHull(points).reshape(-1, 2)
                painter.drawPolygon(
                    QtGui.QPolygonF(
                        [QtCore.QPointF(float(x), float(y)) for x, y in hull]
                    )
                )
            else:
                painter.drawPath(shape.make_path())

    def paint_canvas(self, event):
        p = self._painter
        p.begin(self.host)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)

        p.scale(self.scale, self.scale)
        p.translate(self.offset_to_center())

        if self.display_mode == "bitmap":
            self.host._paint_bitmap(p)
            p.end()
            return

        p.drawPixmap(0, 0, self.pixmap)

        self._paint_compare_left(p)

        Shape.scale = self.scale

        if self._paint_loading(p):
            return

        self._paint_kie_links(p)

        self._paint_masks(p)

        self._paint_grid(p, event)

        # Draw degrees
        for shape in self.shapes:
            if (
                shape.selected or not self._hide_backround
            ) and self.is_visible(shape):
                shape.hovered = shape == self.h_shape
                shape.fill = (
                    self._fill_drawing
                    and (shape.selected or shape == self.h_shape)
                    and not (self.moving_shape and shape.selected)
                )
                # Brush-edited shapes are drawn from their mask instead.
                if not getattr(shape, "_brush_using_mask", False):
                    shape.paint(p, self.shape_opacity)

            if (
                shape.shape_type == "rotation"
                and len(shape.points) == 4
                and self.is_visible(shape)
            ):
                d = shape.point_size / shape.scale
                center = QtCore.QPointF(
                    (shape.points[0].x() + shape.points[2].x()) / 2,
                    (shape.points[0].y() + shape.points[2].y()) / 2,
                )
                if not (
                    self.show_degrees
                    or shape is self._rotation_drag_shape
                    or (self.rotating_shape and shape in self.selected_shapes)
                ):
                    cp = QtGui.QPainterPath()
                    cp.addRect(
                        int(center.x() - d / 2),
                        int(center.y() - d / 2),
                        int(d),
                        int(d),
                    )
                    p.drawPath(cp)
                    p.fillPath(cp, QtGui.QColor(255, 153, 0, 255))

        self._paint_relations(p)
        self._paint_rotation_handles(p)

        self._paint_groups(p)

        self._paint_evaluation_shapes(p)

        # Draw live brush-edit overlays on top of the regular shapes.
        self._paint_brush_overlays(p)
        self._paint_magic_wand_overlay(p)

        if self.current:
            self.current.paint(p, self.shape_opacity)
            self.line.paint(p, self.shape_opacity)

            if (
                self.create_mode == "quadrilateral"
                and len(self.current.points) == 3
                and len(self.line.points) >= 2
            ):
                color = (
                    self.current.select_line_color
                    if self.current.selected
                    else self.current.line_color
                )
                pen = QtGui.QPen(color)
                pen.setWidthF(float(self.current.line_width))
                pen.setCosmetic(True)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawLine(QtCore.QLineF(self.line[1], self.current.points[0]))
        if self.selected_shapes_copy:
            for s in self.selected_shapes_copy:
                s.paint(p, self.shape_opacity)

        if (
            self.fill_drawing()
            and self.create_mode == "polygon"
            and self.current is not None
            and len(self.current.points) >= 2
        ):
            drawing_shape = copy.copy(self.current)
            drawing_shape.points = self.current.points + [self.line[1]]
            drawing_shape.fill = True
            drawing_shape.paint(p, self.shape_opacity)
        if (
            self.fill_drawing()
            and self.create_mode == "quadrilateral"
            and self.current is not None
            and len(self.current.points) == 3
            and len(self.line.points) >= 2
        ):
            drawing_shape = copy.copy(self.current)
            drawing_shape.points = list(self.current.points) + [
                QtCore.QPointF(self.line[1].x(), self.line[1].y())
            ]
            drawing_shape.fill = True
            drawing_shape._closed = True
            drawing_shape.paint(p, self.shape_opacity)

        # Draw texts
        # Draw labels
        if (
            self.show_labels
            or self.show_texts
            or self.show_degrees
            or self._rotation_drag_shape is not None
            or self.rotating_shape
        ):
            label_transform = p.transform()
            p.save()
            p.resetTransform()
            p.setFont(QtGui.QFont("Arial", self.label_font_size))
            labels = []
            leaders = []
            label_bounds = self.visibleRegion().boundingRect()
            if label_bounds.isEmpty():
                label_bounds = self.rect()
            for shape in self.shapes:
                if not shape.visible:
                    continue
                if shape.label in [
                    "AUTOLABEL_OBJECT",
                    "AUTOLABEL_ADD",
                    "AUTOLABEL_REMOVE",
                ]:
                    continue
                fields = []
                if self.show_labels:
                    label = shape.label or ""
                    if shape.group_id is not None:
                        label = f"{label} ({shape.group_id})".strip()
                    if label:
                        fields.append(label)
                    if shape.score is not None and self.show_scores:
                        fields.append(f"{float(shape.score):.2f}")
                if (
                    shape.shape_type == "rotation"
                    and len(shape.points) == 4
                    and (
                        self.show_degrees
                        or shape is self._rotation_drag_shape
                        or (
                            self.rotating_shape
                            and shape in self.selected_shapes
                        )
                    )
                ):
                    degrees = math.degrees(shape.direction)
                    if abs(degrees - 360.0) < 0.1:
                        degrees = 0.0
                    fields.append(f"{degrees:.2f}°")
                if self.show_texts and shape.description:
                    fields.append(shape.description)
                label_text = " · ".join(fields)
                if not label_text:
                    continue
                fm = QtGui.QFontMetrics(p.font())
                text_rect = fm.tightBoundingRect(label_text)
                padding_x = 4
                padding_y = 2
                rect_width = text_rect.width() + 2 * padding_x
                rect_height = fm.height() + 2 * padding_y
                label_rotation = None

                if shape.shape_type in [
                    "rectangle",
                    "rotation",
                ]:
                    try:
                        bbox = shape.bounding_rect()
                    except IndexError:
                        continue
                    if (
                        shape.shape_type == "rotation"
                        and len(shape.points) == 4
                    ):
                        start = label_transform.map(shape.points[0])
                        end = label_transform.map(shape.points[1])
                        label_rotation = (
                            start,
                            math.degrees(
                                math.atan2(
                                    end.y() - start.y(), end.x() - start.x()
                                )
                            ),
                        )
                        point = QtCore.QPointF()
                    else:
                        point = label_transform.map(bbox.topLeft())
                    half_line_width = shape.line_width / 2
                    point.setX(point.x() - half_line_width)
                    point.setY(point.y() - rect_height + half_line_width)
                    rect = QtCore.QRect(
                        int(point.x()),
                        int(point.y()),
                        rect_width,
                        rect_height,
                    )
                    text_pos = QtCore.QPoint(
                        int(point.x() + padding_x),
                        int(
                            point.y() + rect_height - padding_y - fm.descent()
                        ),
                    )
                elif shape.shape_type in [
                    "polygon",
                    "quadrilateral",
                    "cuboid",
                    "circle",
                    "line",
                    "linestrip",
                    "point",
                ]:
                    if not shape.points:
                        continue
                    anchor = min(shape.points, key=lambda pt: (pt.y(), pt.x()))
                    if shape.shape_type == "circle":
                        if len(shape.points) < 2:
                            continue
                        center = shape.points[0]
                        radius = QtCore.QLineF(
                            center, shape.points[1]
                        ).length()
                        anchor = QtCore.QPointF(
                            center.x(), center.y() - radius
                        )
                    point = label_transform.map(anchor)
                    gap = 24
                    left = point.x() + gap
                    if left + rect_width > label_bounds.right():
                        left = point.x() - gap - rect_width
                    top = point.y() - gap - rect_height
                    if top < label_bounds.top():
                        top = point.y() + gap
                    left = max(
                        label_bounds.left(),
                        min(left, label_bounds.right() - rect_width + 1),
                    )
                    top = max(
                        label_bounds.top(),
                        min(top, label_bounds.bottom() - rect_height + 1),
                    )
                    rect = QtCore.QRect(
                        int(left), int(top), rect_width, rect_height
                    )
                    text_pos = QtCore.QPoint(
                        rect.left() + padding_x,
                        rect.bottom() + 1 - padding_y - fm.descent(),
                    )
                    end_x = (
                        rect.left()
                        if point.x() <= rect.center().x()
                        else rect.right()
                    )
                    end = QtCore.QPointF(end_x, rect.center().y())
                    elbow = QtCore.QPointF(
                        end.x() - 8 if end_x == rect.left() else end.x() + 8,
                        end.y(),
                    )
                    leaders.append((shape, point, elbow, end))
                else:
                    continue
                labels.append(
                    (shape, rect, text_pos, label_text, label_rotation)
                )

            for shape, start, elbow, end in leaders:
                color = QtGui.QColor(shape.line_color)
                color.setAlphaF(0.5)
                pen = QtGui.QPen(color, 1, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.drawPolyline(QtGui.QPolygonF([start, elbow, end]))

            p.setPen(Qt.PenStyle.NoPen)
            for shape, rect, _, _, label_rotation in labels:
                if not shape.visible:
                    continue
                p.save()
                if label_rotation is not None:
                    p.translate(label_rotation[0])
                    p.rotate(label_rotation[1])
                p.setBrush(shape.line_color)
                p.drawRoundedRect(QtCore.QRectF(rect), 4.0, 4.0)
                if shape.shape_type in ("rectangle", "rotation"):
                    p.fillRect(
                        QtCore.QRect(
                            rect.left(), rect.bottom() - 3, rect.width(), 4
                        ),
                        shape.line_color,
                    )
                p.restore()

            pen = QtGui.QPen(QtGui.QColor("#000000"), 8, Qt.PenStyle.SolidLine)
            p.setPen(pen)
            for shape, _, text_pos, label_text, label_rotation in labels:
                if not shape.visible:
                    continue
                p.save()
                if label_rotation is not None:
                    p.translate(label_rotation[0])
                    p.rotate(label_rotation[1])
                p.drawText(text_pos, label_text)
                p.restore()
            p.restore()

        self._paint_crosshair(p)

        self._paint_attributes(p)

        self._paint_compare_split(p)

        # Brush-size preview circle follows the cursor in brush mode.
        self._paint_brush_cursor(p)

        p.end()

    def _paint_compare_left(self, p):
        # Draw compare view: left side shows compare image, right side shows original
        # split_position: 0 = all original, 1 = all compare
        if (
            self.compare_pixmap is not None
            and not self.compare_pixmap.isNull()
        ):
            split_x = int(self.split_position * self.pixmap.width())
            if split_x > 0:
                p.drawPixmap(
                    0,
                    0,
                    self.compare_pixmap,
                    0,
                    0,
                    split_x,
                    self.pixmap.height(),
                )

    def _paint_loading(self, p):
        # Draw loading/waiting screen
        if self.is_loading:
            # Draw a semi-transparent rectangle
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 20))
            p.drawRect(self.pixmap.rect())

            # Draw a spinning wheel
            p.setPen(QtGui.QColor(255, 255, 255))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.save()
            p.translate(self.pixmap.width() / 2, self.pixmap.height() / 2 - 50)
            p.rotate(self.loading_angle)
            p.drawEllipse(-20, -20, 40, 40)
            p.drawLine(0, 0, 0, -20)
            p.restore()
            self.host.loading_angle += 30
            if self.loading_angle >= 360:
                self.host.loading_angle = 0

            # Draw the loading text
            p.setPen(QtGui.QColor(255, 255, 255))
            p.setFont(QtGui.QFont("Arial", 20))
            p.drawText(
                self.pixmap.rect(),
                Qt.AlignmentFlag.AlignCenter,
                self.loading_text,
            )
            p.end()
            self.update()
            return True
        return False

    def _paint_kie_links(self, p):
        # Draw KIE linking
        if self.show_linking:
            pen = QtGui.QPen(QtGui.QColor("#AAAAAA"), 2, Qt.PenStyle.SolidLine)
            p.setPen(pen)
            gid2point = {}
            linking_pairs = []
            group_color = (255, 128, 0)
            for shape in self.shapes:
                if not shape.visible:
                    continue

                try:
                    linking_pairs += shape.kie_linking
                except Exception:
                    pass

                if shape.group_id is None or shape.shape_type not in [
                    "rectangle",
                    "polygon",
                    "rotation",
                    "quadrilateral",
                    "cuboid",
                ]:
                    continue
                rect = shape.bounding_rect()
                cx = rect.x() + (rect.width() / 2.0)
                cy = rect.y() + (rect.height() / 2.0)
                gid2point[shape.group_id] = (cx, cy)

            for linking in linking_pairs:
                pen.setStyle(Qt.PenStyle.SolidLine)
                pen.setWidth(max(1, int(round(4.0 / Shape.scale))))
                pen.setColor(QtGui.QColor(*group_color))
                p.setPen(pen)
                key, value = linking
                # Adapt to the 'ungroup_selected_shapes' operation
                if key not in gid2point or value not in gid2point:
                    continue
                kp, vp = gid2point[key], gid2point[value]
                # Draw a link from key point to value point
                p.drawLine(QtCore.QPointF(*kp), QtCore.QPointF(*vp))
                # Draw the triangle arrowhead
                arrow_size = max(
                    1, int(round(10.0 / Shape.scale))
                )  # Size of the arrowhead
                angle = math.atan2(
                    vp[1] - kp[1], vp[0] - kp[0]
                )  # Angle towards the value point
                arrow_points = [
                    QtCore.QPointF(vp[0], vp[1]),
                    QtCore.QPointF(
                        vp[0] - arrow_size * math.cos(angle - math.pi / 6),
                        vp[1] - arrow_size * math.sin(angle - math.pi / 6),
                    ),
                    QtCore.QPointF(
                        vp[0] - arrow_size * math.cos(angle + math.pi / 6),
                        vp[1] - arrow_size * math.sin(angle + math.pi / 6),
                    ),
                ]
                p.drawPolygon(arrow_points)

    def _paint_masks(self, p):
        # Draw shape masks
        if self.show_masks:
            for shape in self.shapes:
                if not shape.visible:
                    continue
                # Shapes under live brush editing render their own overlay.
                if getattr(shape, "_brush_using_mask", False):
                    continue
                if shape.shape_type not in [
                    "polygon",
                    "rectangle",
                    "rotation",
                    "quadrilateral",
                    "circle",
                ]:
                    continue
                if shape.shape_type == "polygon" and len(shape.points) < 3:
                    continue
                if shape.shape_type == "rectangle" and len(shape.points) < 2:
                    continue
                if shape.shape_type == "rotation" and len(shape.points) < 2:
                    continue
                if (
                    shape.shape_type == "quadrilateral"
                    and len(shape.points) < 4
                ):
                    continue
                if shape.shape_type == "circle" and len(shape.points) < 2:
                    continue
                if not (
                    (shape.selected or not self._hide_backround)
                    and self.is_visible(shape)
                ):
                    continue

                mask_path = QtGui.QPainterPath()
                if shape.shape_type == "polygon":
                    mask_path.addPolygon(QtGui.QPolygonF(shape.points))
                    if shape.is_closed() or len(shape.points) >= 3:
                        mask_path.closeSubpath()
                    if shape.holes:
                        mask_path.setFillRule(
                            QtCore.Qt.FillRule.OddEvenFill
                        )
                        for ring in shape.holes:
                            if len(ring) < 3:
                                continue
                            mask_path.addPolygon(QtGui.QPolygonF(ring))
                            mask_path.closeSubpath()
                elif shape.shape_type == "rectangle":
                    if len(shape.points) == 2:
                        rectangle = shape.get_rect_from_line(*shape.points)
                        mask_path.addRect(rectangle)
                    elif len(shape.points) == 4:
                        mask_path.moveTo(shape.points[0])
                        for point in shape.points[1:]:
                            mask_path.lineTo(point)
                        mask_path.closeSubpath()
                elif shape.shape_type == "rotation":
                    if len(shape.points) == 2:
                        rectangle = shape.get_rect_from_line(*shape.points)
                        mask_path.addRect(rectangle)
                    elif len(shape.points) == 4:
                        mask_path.moveTo(shape.points[0])
                        for point in shape.points[1:]:
                            mask_path.lineTo(point)
                        mask_path.closeSubpath()
                elif shape.shape_type == "quadrilateral":
                    if len(shape.points) == 4:
                        mask_path.moveTo(shape.points[0])
                        for point in shape.points[1:]:
                            mask_path.lineTo(point)
                        mask_path.closeSubpath()
                elif shape.shape_type == "circle":
                    if len(shape.points) == 2:
                        rectangle = shape.get_circle_rect_from_line(
                            shape.points
                        )
                        mask_path.addEllipse(rectangle)

                fill_color = (
                    shape.select_line_color
                    if shape.selected
                    else shape.line_color
                )
                fill_color_alpha = QtGui.QColor(
                    fill_color.red(),
                    fill_color.green(),
                    fill_color.blue(),
                    round(self.mask_opacity * self.shape_opacity),
                )
                if not (self.moving_shape and shape.selected):
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(fill_color_alpha)
                    p.drawPath(mask_path)

                outline_color = (
                    shape.select_line_color
                    if shape.selected
                    else shape.line_color
                )
                pen = QtGui.QPen(outline_color)
                pen.setWidthF(float(shape.line_width))
                pen.setCosmetic(True)
                model_source = shape.other_data.get("source") in (
                    "auto",
                    "evaluation",
                )
                if shape.difficult:
                    pen.setStyle(
                        Qt.PenStyle.DashDotLine
                        if model_source
                        else Qt.PenStyle.DotLine
                    )
                elif model_source:
                    pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(mask_path)

    def _paint_grid(self, p, event):
        if self.grid_enabled:
            p.save()
            color = QtGui.QColor(self.grid_color)
            color.setAlphaF(self.grid_opacity / 100)
            pen = QtGui.QPen(color)
            pen.setWidthF(2.0 / self.scale)
            p.setPen(pen)
            size = self.grid_size
            width = math.ceil(self.pixmap.width() / size) * size
            height = math.ceil(self.pixmap.height() / size) * size
            visible = (
                p.transform()
                .inverted()[0]
                .mapRect(QtCore.QRectF(event.rect()))
                .intersected(QtCore.QRectF(0, 0, width + 1, height + 1))
            )
            for x in range(
                max(0, int(visible.left() // size)) * size,
                min(width, int(visible.right())) + 1,
                size,
            ):
                p.drawLine(x, 0, x, height)
            for y in range(
                max(0, int(visible.top() // size)) * size,
                min(height, int(visible.bottom())) + 1,
                size,
            ):
                p.drawLine(0, y, width, y)
            if self.grid_labels and size * self.scale >= 24:
                font = QtGui.QFont(p.font())
                font.setPixelSize(max(1, round(12 / self.scale)))
                p.setFont(font)
                margin = 4 / self.scale
                for row in range(
                    max(0, int(visible.top() // size)),
                    min(height // size, int(visible.bottom() // size) + 1),
                ):
                    for col in range(
                        max(0, int(visible.left() // size)),
                        min(width // size, int(visible.right() // size) + 1),
                    ):
                        index = col + 1
                        letters = ""
                        while index:
                            index, remainder = divmod(index - 1, 26)
                            letters = chr(65 + remainder) + letters
                        rect = QtCore.QRectF(
                            col * size + margin,
                            row * size + margin,
                            size - margin,
                            size - margin,
                        )
                        p.drawText(
                            rect,
                            Qt.AlignmentFlag.AlignTop
                            | Qt.AlignmentFlag.AlignLeft,
                            f"{letters}{row + 1}",
                        )
            p.restore()

    def _paint_crosshair(self, p):
        # Draw mouse coordinates
        if self.cross_line_show:
            cross_pos = self.prev_move_point
            if (
                self.drawing()
                and self.create_mode == "rectangle"
                and self.current
            ):
                cross_pos = self.line[1]
            pen = self._cross_line_pen()
            rect = self._cross_line_rect()
            p.setPen(pen)
            p.setOpacity(self.cross_line_opacity)
            p.drawLine(
                QtCore.QPointF(cross_pos.x(), rect.top()),
                QtCore.QPointF(cross_pos.x(), rect.bottom()),
            )
            p.drawLine(
                QtCore.QPointF(rect.left(), cross_pos.y()),
                QtCore.QPointF(rect.right(), cross_pos.y()),
            )

    def _paint_attributes(self, p):
        # Draw attributes
        if self.show_attributes:
            attribute_transform = p.transform()
            p.save()
            p.resetTransform()
            p.setFont(QtGui.QFont("Arial", self.attr_font_size))
            fm = QtGui.QFontMetrics(p.font())
            bounds = self.visibleRegion().boundingRect()
            if bounds.isEmpty():
                bounds = self.rect()

            for shape in self.shapes:
                if (
                    not shape.visible
                    or not shape.attributes
                    or not shape.points
                ):
                    continue
                if shape.label in [
                    "AUTOLABEL_OBJECT",
                    "AUTOLABEL_ADD",
                    "AUTOLABEL_REMOVE",
                ]:
                    continue
                if shape.shape_type not in [
                    "rectangle",
                    "polygon",
                    "rotation",
                    "quadrilateral",
                    "cuboid",
                    "circle",
                    "line",
                    "linestrip",
                    "point",
                ]:
                    continue

                lines = [
                    f"{key}: {value}"
                    for key, value in shape.attributes.items()
                ]
                padding_x = 4
                padding_y = 2
                width = (
                    max(fm.horizontalAdvance(line) for line in lines)
                    + 2 * padding_x
                )
                height = len(lines) * fm.height() + 2 * padding_y
                bbox = attribute_transform.mapRect(shape.bounding_rect())
                left = bbox.right() + 6
                if left + width > bounds.right() + 1:
                    left = bbox.left() - 6 - width
                left = max(
                    bounds.left(), min(left, bounds.right() - width + 1)
                )
                top = max(
                    bounds.top(), min(bbox.top(), bounds.bottom() - height + 1)
                )
                rect = QtCore.QRectF(left, top, width, height)

                pen = QtGui.QPen(QtGui.QColor(*self.attr_border_color), 1)
                p.setPen(pen)
                p.setBrush(QtGui.QColor(*self.attr_background_color))
                p.drawRoundedRect(rect, 4.0, 4.0)
                p.setPen(QtGui.QColor(*self.attr_text_color))
                for i, line in enumerate(lines):
                    p.drawText(
                        QtCore.QPointF(
                            left + padding_x,
                            top + padding_y + fm.ascent() + i * fm.height(),
                        ),
                        line,
                    )
            p.restore()

    def _paint_compare_split(self, p):
        # Draw compare view split line
        if (
            self.compare_pixmap is not None
            and not self.compare_pixmap.isNull()
        ):
            split_x = int(self.split_position * self.pixmap.width())
            img_h = self.pixmap.height()
            if 0 < split_x < self.pixmap.width():
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                line_pen = QtGui.QPen(QtGui.QColor(255, 255, 255, 180), 1.5)
                line_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(line_pen)
                p.drawLine(split_x, 0, split_x, img_h)
                handle_radius = 16
                handle_y = img_h // 2
                gradient = QtGui.QRadialGradient(
                    split_x, handle_y, handle_radius
                )
                gradient.setColorAt(0, QtGui.QColor(255, 255, 255, 200))
                gradient.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(gradient)
                p.drawEllipse(
                    split_x - handle_radius,
                    handle_y - handle_radius,
                    handle_radius * 2,
                    handle_radius * 2,
                )
                p.setBrush(QtGui.QColor(255, 255, 255, 200))
                p.drawEllipse(split_x - 8, handle_y - 8, 16, 16)
                arrow_pen = QtGui.QPen(QtGui.QColor(100, 100, 100, 180), 1.5)
                arrow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                arrow_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(arrow_pen)
                arrow_size = 4
                p.drawLine(
                    split_x - arrow_size, handle_y, split_x - 1, handle_y
                )
                p.drawLine(
                    split_x - arrow_size,
                    handle_y,
                    split_x - arrow_size + 2,
                    handle_y - 2,
                )
                p.drawLine(
                    split_x - arrow_size,
                    handle_y,
                    split_x - arrow_size + 2,
                    handle_y + 2,
                )
                p.drawLine(
                    split_x + 1, handle_y, split_x + arrow_size, handle_y
                )
                p.drawLine(
                    split_x + arrow_size,
                    handle_y,
                    split_x + arrow_size - 2,
                    handle_y - 2,
                )
                p.drawLine(
                    split_x + arrow_size,
                    handle_y,
                    split_x + arrow_size - 2,
                    handle_y + 2,
                )
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
