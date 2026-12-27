"""Read-only viewer for the inbox transfer ledger (T31).

The ledger lives in the platform database and is written by
``execute_inbox_transfer``.  This dialog only displays it: no rows are edited,
deleted or pruned here.  When the current dataset is the inbox the caller
passes ``filter_source_db_path`` so only transfers out of that inbox are shown.
"""

from __future__ import annotations

import os.path as osp

from PyQt6 import QtCore, QtWidgets

from anylabeling.services.dataset.inbox import is_inbox_path

from ..utils.style import (
    get_cancel_btn_style,
    get_export_option_style,
    get_ok_btn_style,
)

_COLUMNS = (
    "Time",
    "Operator",
    "Mode",
    "Source dataset",
    "Target dataset",
    "Source image",
    "Target path",
    "Result",
    "Note",
)


def _path_key(path):
    if not path:
        return ""
    return osp.normcase(osp.abspath(str(path)))


class InboxLedgerDialog(QtWidgets.QDialog):
    """Table view of the inbox transfer ledger (newest first)."""

    def __init__(
        self,
        parent=None,
        *,
        transfers=None,
        loader=None,
        filter_source_db_path=None,
        filter_label="",
    ):
        super().__init__(parent)
        self._transfers = list(transfers or [])
        self._loader = loader
        self._filter_source_db_path = (
            str(filter_source_db_path) if filter_source_db_path else None
        )
        self._filter_label = str(filter_label or "")
        self._rows = []

        self.setWindowTitle(self._window_title())
        self.setMinimumWidth(900)
        self.resize(1120, 560)
        self.setStyleSheet(get_export_option_style())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        self.header_label = QtWidgets.QLabel(self)
        self.header_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.header_label.setWordWrap(True)
        layout.addWidget(self.header_label)

        self.error_label = QtWidgets.QLabel(self)
        self.error_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.error_label.setStyleSheet("color: #c0392b;")
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        self.empty_label = QtWidgets.QLabel(
            self.tr(
                "No inbox transfers have been recorded yet. Transfers you make "
                "from the inbox to a project dataset will be listed here."
            ),
            self,
        )
        self.empty_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.empty_label.setWordWrap(True)
        self.empty_label.setStyleSheet(
            f"color: {self._theme_text_secondary()};"
        )
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

        self.table = QtWidgets.QTableWidget(self)
        self.table.setColumnCount(len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("Time"),
                self.tr("Operator"),
                self.tr("Mode"),
                self.tr("Source dataset"),
                self.tr("Target dataset"),
                self.tr("Source image"),
                self.tr("Target path"),
                self.tr("Result"),
                self.tr("Note"),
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
        for column in range(len(_COLUMNS)):
            header.setSectionResizeMode(
                column, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
            )
        for column in (3, 4, 5, 6, 8):
            header.setSectionResizeMode(
                column, QtWidgets.QHeaderView.ResizeMode.Interactive
            )
        self.table.setColumnWidth(3, 130)
        self.table.setColumnWidth(4, 140)
        self.table.setColumnWidth(5, 160)
        self.table.setColumnWidth(6, 200)
        self.table.setColumnWidth(8, 160)
        layout.addWidget(self.table, 1)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        buttons.setSpacing(8)
        self.refresh_button = QtWidgets.QPushButton(self.tr("Refresh"), self)
        self.refresh_button.setStyleSheet(get_cancel_btn_style())
        self.refresh_button.clicked.connect(self.refresh)
        self.close_button = QtWidgets.QPushButton(self.tr("Close"), self)
        self.close_button.setStyleSheet(get_ok_btn_style())
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.refresh_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

        self.refresh()

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _theme_text_secondary():
        from ..utils.theme import get_theme

        return get_theme()["text_secondary"]

    def _window_title(self):
        if self._filter_label:
            return self.tr("Inbox Transfer Ledger — %s") % self._filter_label
        return self.tr("Inbox Transfer Ledger")

    def _set_header(self):
        if self._filter_source_db_path:
            self.header_label.setText(
                self.tr("Transfers from this inbox (newest first):")
            )
        else:
            self.header_label.setText(
                self.tr(
                    "Inbox transfers (newest first, at most 200):"
                )
            )

    @staticmethod
    def _format_time(value):
        text = str(value or "").strip()
        if not text:
            return "—"
        text = text.replace("T", " ").rstrip("Z")
        return text[:19]

    def _dataset_label(self, row, prefix):
        details = row.get("details")
        if not isinstance(details, dict):
            details = {}
        root = str(details.get("%s_root" % prefix) or "")
        if not root:
            db_path = str(row.get("%s_db_path" % prefix) or "")
            root = osp.dirname(db_path) if db_path else ""
        if root and is_inbox_path(root):
            return self.tr("Inbox")
        return osp.basename(root.rstrip("\\/")) or root or "—"

    def _row_dataset_root(self, row, prefix):
        details = row.get("details")
        if isinstance(details, dict):
            root = str(details.get("%s_root" % prefix) or "")
            if root:
                return root
        db_path = str(row.get("%s_db_path" % prefix) or "")
        return osp.dirname(db_path) if db_path else ""

    def _mode_text(self, value):
        text = str(value or "")
        if text == "move":
            return self.tr("Move")
        if text == "copy":
            return self.tr("Copy")
        return text or "—"

    def _result_text(self, value):
        text = str(value or "")
        if text == "moved":
            return self.tr("Moved")
        if text == "copied":
            return self.tr("Copied")
        if text == "skipped":
            return self.tr("Skipped")
        if text == "error":
            return self.tr("Failed")
        return text or "—"

    def _filtered(self, rows):
        if not self._filter_source_db_path:
            return list(rows)
        target = _path_key(self._filter_source_db_path)
        result = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            source = row.get("source_db_path")
            if source and _path_key(source) != target:
                continue
            result.append(row)
        return result

    def _load_rows(self):
        if self._loader is not None:
            loaded = self._loader()
            return list(loaded or [])
        return list(self._transfers)

    # -- data --------------------------------------------------------------
    def refresh(self):
        """Reload (when a loader is set), apply the filter and repaint."""

        self.error_label.clear()
        self.error_label.setVisible(False)
        try:
            rows = self._load_rows()
        except Exception as error:  # noqa: BLE001 - shown in the dialog
            self._rows = []
            self.error_label.setText(
                self.tr("Could not load the transfer ledger: %s") % error
            )
            self.error_label.setVisible(True)
        else:
            self._rows = self._filtered(rows)
        self._set_header()
        self._populate()

    def _populate(self):
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(0)
            for row in self._rows:
                if not isinstance(row, dict):
                    continue
                self._append_row(row)
        finally:
            self.table.blockSignals(False)
        self.table.resizeColumnsToContents()
        count = self.table.rowCount()
        self.empty_label.setVisible(count == 0)
        self.table.setVisible(count > 0)

    def _append_row(self, row):
        index = self.table.rowCount()
        self.table.insertRow(index)
        source_root = self._row_dataset_root(row, "source")
        target_root = self._row_dataset_root(row, "target")
        source_image = str(
            row.get("source_rel_path") or row.get("source_file_name") or ""
        )
        target_path = str(row.get("target_rel_path") or "")
        values = (
            self._format_time(row.get("created_at")),
            str(row.get("operator_name") or "").strip() or "—",
            self._mode_text(row.get("mode")),
            self._dataset_label(row, "source"),
            self._dataset_label(row, "target"),
            source_image or "—",
            target_path or "—",
            self._result_text(row.get("result")),
            str(row.get("note") or "").strip() or "—",
        )
        tooltips = (
            str(row.get("created_at") or ""),
            str(row.get("operator_name") or ""),
            str(row.get("mode") or ""),
            source_root,
            target_root,
            "%s\n%s" % (source_image, row.get("transfer_uuid") or ""),
            target_path,
            str(row.get("result") or ""),
            str(row.get("note") or ""),
        )
        for column, (value, tip) in enumerate(zip(values, tooltips)):
            item = QtWidgets.QTableWidgetItem(value)
            item.setToolTip(tip.strip())
            if column in (0, 2, 3, 4, 7):
                item.setTextAlignment(
                    QtCore.Qt.AlignmentFlag.AlignLeft
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                )
            self.table.setItem(index, column, item)

    # -- accessors (tests / callers) --------------------------------------
    def transfers(self):
        return list(self._rows)

    def row_count(self):
        return self.table.rowCount()

    def cell_text(self, row, column):
        item = self.table.item(row, column)
        return item.text() if item is not None else ""
