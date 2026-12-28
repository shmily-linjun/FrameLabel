"""30-day unresolved review reminder (T32).

The dialog only displays the summary produced by
``triage.inbox_reminder()``: the total count, the per-state breakdown, the
oldest waiting time and the oldest unresolved images.  It never reads or
writes dataset rows, never mutates states and never creates the inbox; the
only action besides closing is opening the existing inbox (T31
``open_inbox``), which the caller connects to ``open_inbox_requested``.
"""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from ..utils.file_meta import STATE_KEYS
from ..utils.style import (
    get_cancel_btn_style,
    get_export_option_style,
    get_ok_btn_style,
)

#: At most this many unresolved images are listed; the header still shows the
#: full total so a large backlog is not hidden.
MAX_REMINDER_ROWS = 20


class TriageReminderDialog(QtWidgets.QDialog):
    """Read-only summary of images that have not been handled for 30+ days."""

    open_inbox_requested = QtCore.pyqtSignal()

    def __init__(
        self,
        summary,
        parent=None,
        *,
        state_text=None,
        inbox_exists=None,
    ):
        super().__init__(parent)
        self._summary = dict(summary or {})
        self._state_text = state_text if callable(state_text) else None
        self._inbox_exists = (
            bool(self._summary.get("exists", False))
            if inbox_exists is None
            else bool(inbox_exists)
        )
        self._shown_rows = 0

        self.setWindowTitle(self.tr("Review Reminder"))
        self.setModal(False)
        self.setMinimumWidth(620)
        self.resize(780, 480)
        self.setStyleSheet(get_export_option_style())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        self.header_label = QtWidgets.QLabel(self)
        self.header_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.header_label.setWordWrap(True)
        layout.addWidget(self.header_label)

        self.summary_label = QtWidgets.QLabel(self)
        self.summary_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.oldest_label = QtWidgets.QLabel(self)
        self.oldest_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.oldest_label.setWordWrap(True)
        layout.addWidget(self.oldest_label)

        self.showing_label = QtWidgets.QLabel(self)
        self.showing_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.showing_label.setWordWrap(True)
        self.showing_label.setStyleSheet(
            f"color: {self._theme_text_secondary()};"
        )
        layout.addWidget(self.showing_label)

        self.empty_label = QtWidgets.QLabel(self)
        self.empty_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.empty_label.setWordWrap(True)
        self.empty_label.setStyleSheet(
            f"color: {self._theme_text_secondary()};"
        )
        layout.addWidget(self.empty_label)

        self.table = QtWidgets.QTableWidget(self)
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("Image"),
                self.tr("State"),
                self.tr("Days"),
            ]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.Stretch
        )
        header.setSectionResizeMode(
            1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        header.setSectionResizeMode(
            2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        layout.addWidget(self.table, 1)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        buttons.setSpacing(8)
        self.open_inbox_button = QtWidgets.QPushButton(
            self.tr("Open Inbox"), self
        )
        self.open_inbox_button.setStyleSheet(get_cancel_btn_style())
        self.open_inbox_button.clicked.connect(self._on_open_inbox)
        if not self._inbox_exists:
            self.open_inbox_button.setEnabled(False)
            self.open_inbox_button.setToolTip(
                self.tr("The inbox has not been created yet.")
            )
        self.close_button = QtWidgets.QPushButton(self.tr("Close"), self)
        self.close_button.setStyleSheet(get_ok_btn_style())
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.open_inbox_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

        self.refresh()

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _theme_text_secondary():
        from ..utils.theme import get_theme

        return get_theme()["text_secondary"]

    def _state_label(self, state):
        value = str(state or "")
        if self._state_text is not None:
            try:
                return str(self._state_text(value))
            except Exception:  # noqa: BLE001 - never break the dialog
                pass
        return value or "—"

    def _by_state_text(self):
        counts = self._summary.get("by_state")
        if not isinstance(counts, dict) or not counts:
            return ""
        keys = [key for key in STATE_KEYS if key in counts]
        keys += [
            key for key in counts if key not in STATE_KEYS
        ]
        parts = []
        for key in keys:
            try:
                count = int(counts.get(key, 0) or 0)
            except (TypeError, ValueError):
                count = 0
            if count <= 0:
                continue
            parts.append(
                self.tr("%s: %d") % (self._state_label(key), count)
            )
        return " · ".join(parts)

    @staticmethod
    def _as_int(value):
        try:
            return max(0, int(float(value)))
        except (TypeError, ValueError):
            return 0

    # -- data --------------------------------------------------------------
    def refresh(self):
        """Rebuild the labels and table from the summary."""

        summary = self._summary
        days = self._as_int(summary.get("days", 30)) or 30
        total = self._as_int(summary.get("total", 0))
        if total > 0:
            self.header_label.setText(
                self.tr(
                    "%d images have been waiting more than %d days."
                )
                % (total, days)
            )
        else:
            self.header_label.setText(
                self.tr(
                    "No images have been waiting more than %d days."
                )
                % days
            )

        by_state = self._by_state_text()
        self.summary_label.setText(by_state)
        self.summary_label.setVisible(bool(by_state))

        oldest = summary.get("oldest_days")
        if total > 0 and oldest is not None:
            self.oldest_label.setText(
                self.tr("Oldest waiting time: %d days")
                % self._as_int(oldest)
            )
            self.oldest_label.setVisible(True)
        else:
            self.oldest_label.clear()
            self.oldest_label.setVisible(False)

        self.empty_label.setText(
            self.tr(
                "No images have been waiting more than %d days."
            )
            % days
        )
        self.empty_label.setVisible(total == 0)

        reminders = summary.get("reminders")
        if not isinstance(reminders, (list, tuple)):
            reminders = []
        rows = [
            item for item in reminders if isinstance(item, dict)
        ][:MAX_REMINDER_ROWS]
        self._shown_rows = len(rows)
        self._populate(rows)

        self.table.setVisible(bool(rows))
        if total > self._shown_rows:
            self.showing_label.setText(
                self.tr("Showing the %d oldest images.") % self._shown_rows
            )
            self.showing_label.setVisible(True)
        else:
            self.showing_label.clear()
            self.showing_label.setVisible(False)
        self.open_inbox_button.setEnabled(self._inbox_exists)

    def _populate(self, rows):
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(0)
            for reminder in rows:
                index = self.table.rowCount()
                self.table.insertRow(index)
                rel_path = str(
                    reminder.get("rel_path")
                    or reminder.get("file_name")
                    or ""
                )
                state = str(reminder.get("state") or "")
                days = reminder.get(
                    "days_unresolved", reminder.get("days", 0)
                )
                values = (
                    rel_path or "—",
                    self._state_label(state),
                    str(self._as_int(days)),
                )
                for column, value in enumerate(values):
                    item = QtWidgets.QTableWidgetItem(value)
                    item.setToolTip(rel_path if column == 0 else value)
                    self.table.setItem(index, column, item)
        finally:
            self.table.blockSignals(False)

    # -- actions -----------------------------------------------------------
    def _on_open_inbox(self):
        if not self._inbox_exists:
            return
        self.open_inbox_requested.emit()
        self.accept()

    # -- accessors (tests / callers) --------------------------------------
    def summary(self):
        return dict(self._summary)

    def reminder_rows(self):
        return self._shown_rows

    def row_count(self):
        return self.table.rowCount()

    def cell_text(self, row, column):
        item = self.table.item(row, column)
        return item.text() if item is not None else ""
