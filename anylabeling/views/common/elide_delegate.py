"""Elide the middle of long text in a table cell (fork.74).

Paths and other long identifiers are unreadable when Qt clips them from the
right; ``ElideMiddleDelegate`` keeps both the drive/prefix and the file name
(``E:\\datasets\\xanylabeling.db`` -> ``E:\\…\\xanylabeling.db``).
It draws the normal item background (selection, alternating colours) itself and
then paints the elided text, so it works with any table style.
"""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

PADDING = 4


class ElideMiddleDelegate(QtWidgets.QStyledItemDelegate):
    """``QStyledItemDelegate`` that elides the cell text in the middle."""

    def paint(self, painter, option, index):  # noqa: N802 - Qt API
        view_option = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(view_option, index)
        text = view_option.text
        view_option.text = ""
        style = (
            view_option.widget.style()
            if view_option.widget is not None
            else QtWidgets.QApplication.style()
        )
        style.drawControl(
            QtWidgets.QStyle.ControlElement.CE_ItemViewItem,
            view_option,
            painter,
            view_option.widget,
        )
        if not text:
            return
        rectangle = option.rect.adjusted(PADDING, 0, -PADDING, 0)
        elided = option.fontMetrics.elidedText(
            text,
            QtCore.Qt.TextElideMode.ElideMiddle,
            rectangle.width(),
        )
        selected = bool(
            option.state & QtWidgets.QStyle.StateFlag.State_Selected
        )
        role = (
            QtGui.QPalette.ColorRole.HighlightedText
            if selected
            else QtGui.QPalette.ColorRole.Text
        )
        painter.save()
        painter.setClipRect(rectangle)
        painter.setPen(option.palette.color(role))
        painter.drawText(
            rectangle,
            int(
                QtCore.Qt.AlignmentFlag.AlignLeft
                | QtCore.Qt.AlignmentFlag.AlignVCenter
            ),
            elided,
        )
        painter.restore()
