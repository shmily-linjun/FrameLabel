"""Delegate that paints the category status next to the class name (fork.85).

The object-edit dialog keeps a single-column ``QListWidget``: its item text is
the class name, and the sync logic, the completer model and the class-list
upload all depend on that (``findItems``, ``item.text()``).  A real second
column would mean replacing the widget with a ``QTableWidget`` and rewriting
those call sites, so the second column is painted by a Qt delegate instead --
delegates are the official extension point for item rendering, and this keeps
the class name as the item text.

The role carrying the status is :data:`LABEL_STATUS_ROLE`; non-enabled items
are also disabled by the dialog so they cannot be picked for a new object.
"""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from ..utils.label_status import (
    LABEL_ID_ROLE,
    LABEL_STATUS_ROLE,
    status_color,
)

#: Padding around the painted status and id columns.
STATUS_PADDING = 6
ID_PADDING = 4


class LabelStatusDelegate(QtWidgets.QStyledItemDelegate):
    """Paint ``name`` on the left and a coloured status on the right."""

    def __init__(self, labels=None, parent=None):
        super().__init__(parent)
        #: ``{status value: translated label}`` provided by the dialog, so the
        #: strings stay in the dialog's translation context.
        self._labels = dict(labels or {})

    def set_labels(self, labels):
        self._labels = dict(labels or {})

    def _status_text(self, status):
        if not status:
            return ""
        return self._labels.get(str(status), "")

    @staticmethod
    def _text_width(font, text):
        return QtGui.QFontMetrics(font).horizontalAdvance(text)

    def _status_width(self, option, index):
        text = self._status_text(index.data(LABEL_STATUS_ROLE))
        if not text:
            return 0
        return self._text_width(option.font, text) + 2 * STATUS_PADDING

    def _id_width(self, option, index):
        """Width of the painted id column (0 when the item has no id)."""

        value = index.data(LABEL_ID_ROLE)
        if value in (None, ""):
            return 0
        model = index.model()
        widest = str(model.rowCount()) if model is not None else "000"
        return (
            self._text_width(option.font, widest) + 2 * ID_PADDING
        )

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        extra = self._status_width(option, index) + self._id_width(
            option, index
        )
        if extra:
            hint.setWidth(hint.width() + extra)
        return hint

    def paint(self, painter, option, index):
        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        # Draw the row (selection/focus background) without the text; the name
        # and the status are painted manually so the status column can use its
        # own colour without touching the item text.
        opt.text = ""
        widget = opt.widget
        style = (
            widget.style()
            if widget is not None
            else QtWidgets.QApplication.style()
        )
        style.drawControl(
            QtWidgets.QStyle.ControlElement.CE_ItemViewItem,
            opt,
            painter,
            widget,
        )

        rect = opt.rect
        status = index.data(LABEL_STATUS_ROLE)
        status_text = self._status_text(status)
        status_rect = None
        if status_text:
            text_width = self._text_width(opt.font, status_text)
            status_rect = QtCore.QRect(
                rect.right() - STATUS_PADDING - text_width + 1,
                rect.top(),
                text_width,
                rect.height(),
            )

        id_width = self._id_width(option, index)
        id_rect = None
        if id_width:
            id_rect = QtCore.QRect(
                rect.left() + ID_PADDING,
                rect.top(),
                id_width - 2 * ID_PADDING,
                rect.height(),
            )

        name_rect = QtCore.QRect(rect)
        name_rect.setLeft(
            rect.left()
            + (id_width if id_width else STATUS_PADDING)
            + STATUS_PADDING
        )
        if status_rect is not None:
            name_rect.setRight(status_rect.left() - STATUS_PADDING)
        else:
            name_rect.setRight(rect.right() - STATUS_PADDING)
        name = QtGui.QFontMetrics(opt.font).elidedText(
            text,
            QtCore.Qt.TextElideMode.ElideRight,
            max(0, name_rect.width()),
        )

        enabled = bool(
            index.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled
        )
        group = (
            QtGui.QPalette.ColorGroup.Normal
            if enabled
            else QtGui.QPalette.ColorGroup.Disabled
        )
        name_color = opt.palette.color(group, QtGui.QPalette.ColorRole.Text)

        painter.save()
        painter.setFont(opt.font)
        if id_rect is not None:
            id_color = opt.palette.color(
                group, QtGui.QPalette.ColorRole.PlaceholderText
            )
            painter.setPen(id_color)
            painter.drawText(
                id_rect,
                QtCore.Qt.AlignmentFlag.AlignRight
                | QtCore.Qt.AlignmentFlag.AlignVCenter,
                str(index.data(LABEL_ID_ROLE)),
            )
        painter.setPen(name_color)
        painter.drawText(
            name_rect,
            QtCore.Qt.AlignmentFlag.AlignLeft
            | QtCore.Qt.AlignmentFlag.AlignVCenter,
            name,
        )
        if status_rect is not None:
            painter.setPen(QtGui.QColor(status_color(status)))
            painter.drawText(
                status_rect,
                QtCore.Qt.AlignmentFlag.AlignRight
                | QtCore.Qt.AlignmentFlag.AlignVCenter,
                status_text,
            )
        painter.restore()


def status_column_width(labels, font):
    """Width reserved for the status column (used by layout tests)."""

    metrics = QtGui.QFontMetrics(font)
    width = max(
        (metrics.horizontalAdvance(text) for text in (labels or {}).values()),
        default=0,
    )
    return width + 2 * STATUS_PADDING if width else 0
