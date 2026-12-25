"""Read-only evaluation overlay for the labeling canvas.

The overlay deliberately owns a separate shape list from the editable
annotation document.  Its state is presentation-only: predictions never
enter object lists, undo history, saves, statistics or exports.
"""

from PyQt6 import QtCore, QtGui


class EvaluationOverlay:
    """Hold and paint the read-only prediction overlay."""

    def __init__(self):
        self.shapes = []
        self.visible = True

    def set_shapes(self, shapes):
        self.shapes = list(shapes or [])

    def clear(self):
        self.shapes = []

    def paint(self, painter, *, scale, shape_opacity):
        """Paint predictions as a dashed overlay above the annotation layer."""
        if not self.shapes or not self.visible:
            return
        color = QtGui.QColor(0, 170, 255)
        visible_shapes = []
        for shape in self.shapes:
            if not getattr(shape, "visible", True):
                continue
            shape.line_color = QtGui.QColor(color)
            shape.select_line_color = QtGui.QColor(color)
            shape.selected = False
            shape.hovered = False
            shape.fill = False
            shape.paint(painter, shape_opacity)
            visible_shapes.append(shape)
        if not visible_shapes:
            return
        painter.save()
        font = QtGui.QFont(painter.font())
        font.setPixelSize(max(1, round(11 / max(scale, 1e-6))))
        painter.setFont(font)
        painter.setPen(color)
        for shape in visible_shapes:
            text = str(shape.label or "")
            if shape.score is not None:
                text = f"{text} {float(shape.score):.2f}".strip()
            if not text:
                continue
            try:
                rect = shape.bounding_rect()
            except Exception:  # noqa: BLE001 - malformed prediction
                continue
            offset = QtCore.QPointF(0, -3 / max(scale, 1e-6))
            painter.drawText(rect.topLeft() + offset, text)
        painter.restore()
