"""Lightweight QPainter charts shared by the dataset center and the training
window (fork.73).

The project ships PyQt6 only (no matplotlib, no QtCharts), so the two charts
this feature needs are drawn directly:

* :class:`BarChart` — horizontal bars; every bar can be split into coloured
  segments (used for class × split and tag × split).  ``normalized`` renders a
  100% bar per row instead of an absolute length.
* :class:`HeatmapChart` — a class × tag co-occurrence heat map.

All geometry decisions live in the small pure helpers at the top so they can be
tested without a QApplication.
"""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from ..labeling.utils.theme import get_theme

#: Palette used for the split segments (train/val/test/none), in that order.
SPLIT_COLORS = ("#3b82f6", "#22c55e", "#f59e0b", "#94a3b8")
#: Sequential palette for the heat map (low -> high).
HEAT_COLORS = ("#e8f0fe", "#93c5fd", "#3b82f6", "#1d4ed8", "#1e3a8a")

ROW_HEIGHT = 22
ROW_GAP = 6
LABEL_WIDTH = 140
VALUE_WIDTH = 56
PADDING = 8


def row_height(count: int) -> int:
    """Total height needed for ``count`` bars."""

    if count <= 0:
        return 0
    return count * ROW_HEIGHT + (count - 1) * ROW_GAP


def bar_segments(values, maximum: int, width: int) -> list[tuple]:
    """Pixel ``(x, length)`` of each segment of a stacked bar.

    ``values`` is a list of non-negative ints; ``maximum`` is the largest bar
    total (or ``sum(values)`` when normalised).  Zero-length segments are
    dropped so the painter never draws a zero-width rectangle.
    """

    total = sum(values)
    if maximum <= 0 or total <= 0 or width <= 0:
        return []
    segments = []
    offset = 0.0
    for value in values:
        length = value * width / float(maximum)
        if length > 0:
            segments.append((offset, length))
        offset += length
    return segments


def heat_color(value: int, maximum: int) -> QtGui.QColor:
    """Pick the heat-map colour of ``value`` between the palette steps."""

    if value <= 0 or maximum <= 0:
        return QtGui.QColor(HEAT_COLORS[0])
    ratio = min(value / float(maximum), 1.0)
    index = min(int(ratio * (len(HEAT_COLORS) - 1)), len(HEAT_COLORS) - 1)
    return QtGui.QColor(HEAT_COLORS[index])


class BarChart(QtWidgets.QWidget):
    """Horizontal stacked bars with a legend and value labels."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._legend = []
        self._normalized = False
        self.setMinimumHeight(120)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )

    def set_data(self, rows, legend=(), normalized=False):
        """``rows``: ``[(label, [(segment_label, value)])]``."""

        colors = SPLIT_COLORS
        self._rows = []
        for label, segments in rows_or_empty(rows):
            self._rows.append(
                (
                    str(label),
                    [
                        (str(name), int(value))
                        for name, value in segments
                    ],
                )
            )
        self._legend = [
            (str(name), QtGui.QColor(colors[index % len(colors)]))
            for index, name in enumerate(legend)
        ]
        self._normalized = bool(normalized)
        self.update()

    def paintEvent(self, event):  # noqa: N802 - Qt API
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        theme = get_theme()
        painter.fillRect(self.rect(), QtGui.QColor(theme["surface"]))

        metrics = self.fontMetrics()
        chart_width = self.width() - LABEL_WIDTH - VALUE_WIDTH - PADDING * 2
        chart_left = PADDING + LABEL_WIDTH
        y = PADDING + self._legend_height()

        self._paint_legend(painter, metrics, theme)

        totals = []
        for _label, segments in self._rows:
            total = sum(value for _name, value in segments)
            totals.append(total)
        maximum = max(totals) if totals else 0
        denominator = (
            max(totals) if self._normalized else maximum
        )
        denominator = max(denominator, 0)

        for (label, segments), total in zip(self._rows, totals):
            if y + ROW_HEIGHT > self.height():
                break
            painter.setPen(QtGui.QColor(theme["text_secondary"]))
            painter.drawText(
                QtCore.QRect(PADDING, y, LABEL_WIDTH - 8, ROW_HEIGHT),
                int(
                    QtCore.Qt.AlignmentFlag.AlignRight
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                ),
                metrics.elidedText(
                    label,
                    QtCore.Qt.TextElideMode.ElideMiddle,
                    LABEL_WIDTH - 12,
                ),
            )
            if self._normalized:
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.setBrush(QtGui.QColor(theme["border"]))
                painter.drawRoundedRect(
                    QtCore.QRectF(
                        chart_left, y, chart_width, ROW_HEIGHT
                    ),
                    4,
                    4,
                )
                drawn = 0.0
                for index, (_name, value) in enumerate(segments):
                    length = (
                        chart_width * value / float(total) if total else 0
                    )
                    if length <= 0:
                        continue
                    painter.setBrush(
                        QtGui.QColor(
                            SPLIT_COLORS[index % len(SPLIT_COLORS)]
                        )
                    )
                    painter.drawRect(
                        QtCore.QRectF(
                            chart_left + drawn, y, length, ROW_HEIGHT
                        )
                    )
                    drawn += length
                text = str(total)
            else:
                lengths = bar_segments(
                    [value for _name, value in segments],
                    maximum,
                    chart_width,
                )
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                for index, (offset, length) in enumerate(lengths):
                    painter.setBrush(
                        QtGui.QColor(
                            SPLIT_COLORS[index % len(SPLIT_COLORS)]
                        )
                    )
                    painter.drawRect(
                        QtCore.QRectF(
                            chart_left + offset, y, length, ROW_HEIGHT
                        )
                    )
                text = str(total)
            painter.setPen(QtGui.QColor(theme["text"]))
            painter.drawText(
                QtCore.QRect(
                    chart_left + chart_width + 6,
                    y,
                    VALUE_WIDTH - 6,
                    ROW_HEIGHT,
                ),
                int(
                    QtCore.Qt.AlignmentFlag.AlignLeft
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                ),
                text,
            )
            y += ROW_HEIGHT + ROW_GAP

    def _legend_height(self):
        return ROW_HEIGHT if self._legend else 0

    def _paint_legend(self, painter, metrics, theme):
        if not self._legend:
            return
        x = PADDING
        for name, color in self._legend:
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRect(QtCore.QRectF(x, PADDING + 6, 10, 10))
            painter.setPen(QtGui.QColor(theme["text_secondary"]))
            painter.drawText(
                QtCore.QRect(
                    x + 14,
                    PADDING,
                    metrics.horizontalAdvance(name) + 8,
                    ROW_HEIGHT,
                ),
                int(
                    QtCore.Qt.AlignmentFlag.AlignLeft
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                ),
                name,
            )
            x += metrics.horizontalAdvance(name) + 34


class HeatmapChart(QtWidgets.QWidget):
    """Class × tag co-occurrence heat map."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._columns = []
        self._cells = {}
        self.setMinimumHeight(120)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )

    def set_data(self, rows, columns, cells):
        """``cells``: ``{(row, column): value}``."""

        self._rows = [str(row) for row in rows or ()]
        self._columns = [str(column) for column in columns or ()]
        self._cells = {
            (str(row), str(column)): int(value)
            for (row, column), value in (cells or {}).items()
        }
        self.update()

    def paintEvent(self, event):  # noqa: N802 - Qt API
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        theme = get_theme()
        painter.fillRect(self.rect(), QtGui.QColor(theme["surface"]))
        metrics = self.fontMetrics()
        if not self._rows or not self._columns:
            painter.setPen(QtGui.QColor(theme["text_secondary"]))
            painter.drawText(
                self.rect(),
                int(QtCore.Qt.AlignmentFlag.AlignCenter),
                self.tr("No data to plot"),
            )
            return
        maximum = max(self._cells.values()) if self._cells else 0
        label_width = LABEL_WIDTH
        available = self.width() - label_width - PADDING * 2
        cell_width = available / float(len(self._columns))
        cell_height = ROW_HEIGHT
        header_y = PADDING
        for index, column in enumerate(self._columns):
            painter.setPen(QtGui.QColor(theme["text_secondary"]))
            x = label_width + PADDING + index * cell_width
            painter.drawText(
                QtCore.QRectF(x, header_y, cell_width, cell_height),
                int(
                    QtCore.Qt.AlignmentFlag.AlignCenter
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                ),
                metrics.elidedText(
                    column,
                    QtCore.Qt.TextElideMode.ElideRight,
                    int(cell_width) - 4,
                ),
            )
        y = header_y + cell_height + 4
        for row in self._rows:
            if y + cell_height > self.height():
                break
            painter.setPen(QtGui.QColor(theme["text_secondary"]))
            painter.drawText(
                QtCore.QRect(PADDING, int(y), label_width - 8, cell_height),
                int(
                    QtCore.Qt.AlignmentFlag.AlignRight
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                ),
                metrics.elidedText(
                    row,
                    QtCore.Qt.TextElideMode.ElideMiddle,
                    label_width - 12,
                ),
            )
            for index, column in enumerate(self._columns):
                value = self._cells.get((row, column), 0)
                color = heat_color(value, maximum)
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawRect(
                    QtCore.QRectF(
                        label_width + PADDING + index * cell_width,
                        y,
                        cell_width - 1,
                        cell_height - 1,
                    )
                )
                if value:
                    painter.setPen(
                        QtGui.QColor("#ffffff")
                        if value > maximum * 0.5
                        else QtGui.QColor(theme["text"])
                    )
                    painter.drawText(
                        QtCore.QRectF(
                            label_width
                            + PADDING
                            + index * cell_width,
                            y,
                            cell_width,
                            cell_height,
                        ),
                        int(QtCore.Qt.AlignmentFlag.AlignCenter),
                        str(value),
                    )
            y += cell_height + 2


def donut_angles(values) -> list:
    """``(start_deg, span_deg)`` of each ring segment, clockwise from 12 o'clock.

    Qt measures arcs counter-clockwise from 3 o'clock, so the segments are
    returned in Qt's own convention (16th of a degree is left to the painter).
    Zero or negative values get a zero span, which keeps the legend order.
    """

    total = sum(value for value in values if value > 0)
    if total <= 0:
        return [(90.0, 0.0) for _ in values]
    angles = []
    start = 90.0
    for value in values:
        span = 360.0 * max(value, 0) / total
        angles.append((start % 360.0, span))
        start -= span
    return angles


class DonutChart(QtWidgets.QWidget):
    """Ring chart: the total sits in the middle, one ring segment per row."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._total = 0
        self._center_label = ""
        self.setMinimumHeight(140)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )

    def set_data(self, rows, center_label="", total=None):
        self._rows = [
            (str(label), int(value)) for label, value in (rows or ())
        ]
        self._total = (
            int(total)
            if total is not None
            else sum(value for _label, value in self._rows)
        )
        self._center_label = str(center_label or "")
        self.update()

    def paintEvent(self, event):  # noqa: N802 - Qt API
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        theme = get_theme()
        painter.fillRect(self.rect(), QtGui.QColor(theme["surface"]))
        if not self._rows or self._total <= 0:
            painter.setPen(QtGui.QColor(theme["text_secondary"]))
            painter.drawText(
                self.rect(),
                int(QtCore.Qt.AlignmentFlag.AlignCenter),
                self.tr("No data to plot"),
            )
            return

        legend_width = min(260, max(140, self.width() // 2))
        size = min(
            self.height() - 2 * PADDING,
            self.width() - legend_width - 2 * PADDING,
        )
        size = max(size, 60)
        ring = QtCore.QRectF(
            PADDING,
            (self.height() - size) / 2.0,
            size,
            size,
        )
        thickness = max(12.0, size * 0.26)
        inner = ring.adjusted(
            thickness, thickness, -thickness, -thickness
        )
        outer_path = QtGui.QPainterPath()
        outer_path.addEllipse(ring)
        inner_path = QtGui.QPainterPath()
        inner_path.addEllipse(inner)
        ring_path = outer_path.subtracted(inner_path)

        angles = donut_angles([value for _label, value in self._rows])
        for index, ((_label, value), (start, span)) in enumerate(
            zip(self._rows, angles)
        ):
            if value <= 0 or span <= 0:
                continue
            color = QtGui.QColor(SPLIT_COLORS[index % len(SPLIT_COLORS)])
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(color)
            pie = QtGui.QPainterPath()
            pie.moveTo(ring.center())
            pie.arcTo(ring, start, -span)
            pie.closeSubpath()
            painter.drawPath(pie.intersected(ring_path))

        # centre: total + label
        painter.setPen(QtGui.QColor(theme["text"]))
        font = self.font()
        font.setPointSize(max(12, int(size * 0.11)))
        painter.setFont(font)
        painter.drawText(
            inner,
            int(QtCore.Qt.AlignmentFlag.AlignCenter),
            str(self._total),
        )
        if self._center_label:
            painter.setPen(QtGui.QColor(theme["text_secondary"]))
            label_font = self.font()
            label_font.setPointSize(max(8, int(size * 0.05)))
            painter.setFont(label_font)
            painter.drawText(
                QtCore.QRectF(
                    inner.left(),
                    inner.center().y() + size * 0.08,
                    inner.width(),
                    inner.height() / 2.0,
                ),
                int(QtCore.Qt.AlignmentFlag.AlignHCenter),
                self._center_label,
            )

        # legend with count + share
        metrics = self.fontMetrics()
        row_height = max(18, metrics.height() + 4)
        y = max(PADDING, (self.height() - row_height * len(self._rows)) / 2)
        x = PADDING + size + PADDING
        for index, (label, value) in enumerate(self._rows):
            color = QtGui.QColor(SPLIT_COLORS[index % len(SPLIT_COLORS)])
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(
                QtCore.QRectF(x, y + row_height / 2 - 5, 10, 10), 2, 2
            )
            share = value * 100.0 / self._total if self._total else 0.0
            painter.setPen(QtGui.QColor(theme["text"]))
            painter.drawText(
                QtCore.QRectF(
                    x + 16, y, legend_width - 20, row_height
                ),
                int(
                    QtCore.Qt.AlignmentFlag.AlignLeft
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                ),
                "%s  %d (%.1f%%)" % (label, value, share),
            )
            y += row_height


def rows_or_empty(rows):
    """Iterate ``rows`` defensively (``None`` behaves like an empty list)."""

    return rows or ()
