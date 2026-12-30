"""Dataset center window (fork.53, T11/P0).

The center is an independent non-modal window: it lists the datasets known to
this installation, shows their overview, lets the operator write a note,
rename, open, relocate, remove the registry record or delete the dataset, and
starts a merge.  It is deliberately not a tab of the labeling sidebar: the
sidebar is per-image context, while this window manages dataset-level objects
(see design doc §4.7).

All user-visible text is translated with ``self.tr`` on this class, so the
extractor records it under ``DatasetCenterWindow`` and Qt looks it up with the
same context at run time.
"""

from __future__ import annotations

import os
import os.path as osp
import threading
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from ..services.dataset.connection import DatasetDatabase
from ..services.dataset.errors import DatasetError
from ..services.dataset.maintenance import (
    MaintenanceError,
    MaintenanceGuard,
    backup_dataset_db,
    delete_dataset,
    delete_dataset_files_now,
)
from ..services.dataset.registry import (
    STATE_ACTIVE,
    STATE_DELETED,
    STATE_MISSING,
    RegistryStore,
)
from ..services.dataset.repository import DatasetRepository
from ..services.identity.session import get_operator_service
from ..services.training.dataset.breakdown import (
    class_split_grid,
    rows_from_category_split,
    split_bar_rows,
)
from .common.charts import BarChart, DonutChart
from .common.elide_delegate import ElideMiddleDelegate
from .common.view_mode_switch import ViewModeSwitch
from .labeling.utils.style import (
    get_dialog_style,
    get_ok_btn_style,
)
from anylabeling.views.file_dialogs import choose_directory

logger = __import__("logging").getLogger(__name__)

COLUMN_STATE = 0
COLUMN_NAME = 1
COLUMN_IMAGES = 2
COLUMN_CATEGORIES = 3
COLUMN_TAGS = 4
COLUMN_LAST_OPENED = 5
COLUMN_PATH = 6

STATE_LABELS = {
    STATE_ACTIVE: "可用",
    STATE_MISSING: "缺失",
    STATE_DELETED: "已删除",
}


def _format_time(value: str) -> str:
    if not value:
        return ""
    return value.replace("T", " ")[:19]


class _SecondLoginDialog(QtWidgets.QDialog):
    """Ask for the current operator's password again before a destructive act."""

    def __init__(self, operator_name, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Confirm your password"))
        self.setModal(True)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(
            QtWidgets.QLabel(
                self.tr("Operator: %s") % (operator_name or "-")
            )
        )
        self.password_edit = QtWidgets.QLineEdit(self)
        self.password_edit.setEchoMode(
            QtWidgets.QLineEdit.EchoMode.Password
        )
        self.password_edit.setPlaceholderText(self.tr("Password"))
        layout.addWidget(self.password_edit)
        self._error = QtWidgets.QLabel(self)
        self._error.setStyleSheet("color: #d9534f;")
        layout.addWidget(self._error)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.setMinimumWidth(320)

    def password(self) -> str:
        return self.password_edit.text()

    def show_error(self, message: str) -> None:
        self._error.setText(message)


class DatasetCenterWindow(QtWidgets.QDialog):
    """Independent dataset manager."""

    open_requested = QtCore.pyqtSignal(str)
    #: Bound for any filesystem/SQLite access to a UNC dataset (fork.102).
    REMOTE_TIMEOUT = 2.0

    def __init__(
        self,
        registry: RegistryStore | None = None,
        operator_service=None,
        current_dataset_provider=None,
        parent=None,
    ):
        super().__init__(parent)
        self.registry = registry or RegistryStore()
        self.operator_service = operator_service or get_operator_service()
        self.current_dataset_provider = current_dataset_provider
        self._entries = []
        self._overview_cache = {}
        #: Remote entries whose check/overview timed out in the last refresh.
        #: Their paths must not be touched again on the UI thread (fork.102).
        self._timed_out_uuids: set[str] = set()
        #: Entries whose counters are still missing from the table.  Filled one
        #: dataset per event-loop turn so the window opens without aggregating
        #: every dataset first (fork.93).
        self._count_fill_queue = []
        self._count_fill_timer = QtCore.QTimer(self)
        self._count_fill_timer.setInterval(0)
        self._count_fill_timer.timeout.connect(self._fill_next_counters)
        self.setWindowTitle(self.tr("Dataset Center"))
        self.setModal(False)
        self.resize(1040, 620)
        self.setStyleSheet(get_dialog_style())
        self._build_ui()
        self.refresh()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setSpacing(6)
        self.new_button = QtWidgets.QPushButton(
            self.tr("New Empty Dataset"), self
        )
        self.new_button.clicked.connect(self._new_empty_dataset)
        self.add_button = QtWidgets.QPushButton(self.tr("Add Folder…"), self)
        self.add_button.clicked.connect(self._add_folder)
        self.refresh_button = QtWidgets.QPushButton(self.tr("Refresh"), self)
        self.refresh_button.clicked.connect(self.refresh)
        self.open_button = QtWidgets.QPushButton(
            self.tr("Open Dataset"), self
        )
        self.open_button.clicked.connect(self._open_selected)
        self.rename_button = QtWidgets.QPushButton(self.tr("Rename…"), self)
        self.rename_button.clicked.connect(self._rename_selected)
        self.relocate_button = QtWidgets.QPushButton(
            self.tr("Relocate…"), self
        )
        self.relocate_button.clicked.connect(self._relocate_selected)
        self.merge_button = QtWidgets.QPushButton(self.tr("Merge…"), self)
        self.merge_button.clicked.connect(self._merge_selected)
        self.trash_button = QtWidgets.QPushButton(
            self.tr("Recycle Bin…"), self
        )
        self.trash_button.clicked.connect(self._open_trash)
        self.delete_button = QtWidgets.QPushButton(
            self.tr("Delete Dataset…"), self
        )
        self.delete_button.clicked.connect(self._delete_selected)
        self.remove_button = QtWidgets.QPushButton(
            self.tr("Remove Record"), self
        )
        self.remove_button.clicked.connect(self._remove_selected)
        for button in (
            self.new_button,
            self.add_button,
            self.refresh_button,
            self.open_button,
            self.rename_button,
            self.relocate_button,
            self.merge_button,
            self.trash_button,
            self.delete_button,
            self.remove_button,
        ):
            button.setStyleSheet(get_ok_btn_style())
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        self.search_edit = QtWidgets.QLineEdit(self)
        self.search_edit.setPlaceholderText(self.tr("Search datasets…"))
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_filter)
        toolbar.addWidget(self.search_edit, 1)
        layout.addLayout(toolbar)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)
        self.table = QtWidgets.QTableWidget(self)
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("State"),
                self.tr("Name"),
                self.tr("Images"),
                self.tr("Classes"),
                self.tr("Tags"),
                self.tr("Last opened"),
                self.tr("Path"),
            ]
        )
        self.table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        # Paths are the longest cell: keep the drive and the file name visible
        # instead of clipping the right edge (fork.74).
        self.table.setItemDelegateForColumn(
            COLUMN_PATH, ElideMiddleDelegate(self.table)
        )
        self.table.horizontalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(
            COLUMN_PATH, QtWidgets.QHeaderView.ResizeMode.Stretch
        )
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.doubleClicked.connect(self._open_selected)
        splitter.addWidget(self.table)

        detail = QtWidgets.QWidget(self)
        detail_layout = QtWidgets.QVBoxLayout(detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(6)
        overview_box = QtWidgets.QGroupBox(self.tr("Overview"), detail)
        overview_layout = QtWidgets.QVBoxLayout(overview_box)
        self.overview_hint = QtWidgets.QLabel(
            self.tr("Select a dataset to see its overview."), overview_box
        )
        self.overview_hint.setWordWrap(True)
        self.overview_hint.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        overview_layout.addWidget(self.overview_hint)

        self.detail_tabs = QtWidgets.QTabWidget(overview_box)
        self.summary_table = QtWidgets.QTableWidget(0, 3, self.detail_tabs)
        self.summary_table.setHorizontalHeaderLabels(
            [self.tr("Metric"), self.tr("Value"), self.tr("Share")]
        )
        summary_page = QtWidgets.QWidget(self.detail_tabs)
        summary_layout = QtWidgets.QVBoxLayout(summary_page)
        summary_layout.setContentsMargins(0, 4, 0, 0)
        self.summary_switch = ViewModeSwitch(
            summary_page,
            labels={"table": self.tr("Table"), "chart": self.tr("Chart")},
        )
        summary_row = QtWidgets.QHBoxLayout()
        summary_row.addWidget(self.summary_switch)
        summary_row.addStretch(1)
        summary_layout.addLayout(summary_row)
        self.summary_chart = DonutChart(summary_page)
        self.summary_stack = QtWidgets.QStackedWidget(summary_page)
        self.summary_stack.addWidget(self.summary_table)
        self.summary_stack.addWidget(self.summary_chart)
        summary_layout.addWidget(self.summary_stack, 1)
        self.summary_switch.mode_changed.connect(
            self._on_summary_mode_changed
        )
        self.classes_table = QtWidgets.QTableWidget(
            0, 5, self.detail_tabs
        )
        self.classes_table.setHorizontalHeaderLabels(
            [
                self.tr("Category"),
                self.tr("Images"),
                self.tr("Objects"),
                self.tr("Image share"),
                self.tr("Object share"),
            ]
        )
        self.tags_table = QtWidgets.QTableWidget(0, 3, self.detail_tabs)
        self.tags_table.setHorizontalHeaderLabels(
            [self.tr("Tag"), self.tr("Images"), self.tr("Image share")]
        )
        # -- distribution tab: class x split, table or chart (fork.73) ------
        distribution_page = QtWidgets.QWidget(self.detail_tabs)
        distribution_layout = QtWidgets.QVBoxLayout(distribution_page)
        distribution_layout.setContentsMargins(0, 4, 0, 0)
        self.distribution_switch = ViewModeSwitch(
            distribution_page,
            labels={"table": self.tr("Table"), "chart": self.tr("Chart")},
        )
        switch_row = QtWidgets.QHBoxLayout()
        switch_row.addWidget(self.distribution_switch)
        switch_row.addStretch(1)
        distribution_layout.addLayout(switch_row)
        self.distribution_table = QtWidgets.QTableWidget(
            0, 7, distribution_page
        )
        self.distribution_table.setHorizontalHeaderLabels(
            [
                self.tr("Category"),
                self.tr("Train"),
                self.tr("Val"),
                self.tr("Test"),
                self.tr("None"),
                self.tr("Total"),
                self.tr("Notes"),
            ]
        )
        self.distribution_chart = BarChart(distribution_page)
        self.distribution_stack = QtWidgets.QStackedWidget(
            distribution_page
        )
        self.distribution_stack.addWidget(self.distribution_table)
        self.distribution_stack.addWidget(self.distribution_chart)
        distribution_layout.addWidget(self.distribution_stack, 1)
        self.distribution_switch.mode_changed.connect(
            self._on_distribution_mode_changed
        )
        for table in (
            self.summary_table,
            self.classes_table,
            self.tags_table,
            self.distribution_table,
        ):
            table.verticalHeader().setVisible(False)
            table.horizontalHeader().setStretchLastSection(True)
            table.setEditTriggers(
                QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
            )
            table.setSelectionBehavior(
                QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
            )
        self.detail_tabs.addTab(summary_page, self.tr("Summary"))
        self.detail_tabs.addTab(
            distribution_page, self.tr("Distribution")
        )
        self.detail_tabs.addTab(self.classes_table, self.tr("Classes"))
        self.detail_tabs.addTab(self.tags_table, self.tr("Tags"))
        self.detail_tabs.setCurrentIndex(0)
        overview_layout.addWidget(self.detail_tabs, 1)
        detail_layout.addWidget(overview_box, 1)

        note_box = QtWidgets.QGroupBox(self.tr("Dataset note"), detail)
        note_layout = QtWidgets.QVBoxLayout(note_box)
        self.note_edit = QtWidgets.QPlainTextEdit(note_box)
        self.note_edit.setPlaceholderText(
            self.tr("Notes about this dataset (requires login)")
        )
        note_layout.addWidget(self.note_edit)
        note_buttons = QtWidgets.QHBoxLayout()
        note_buttons.addStretch(1)
        self.save_note_button = QtWidgets.QPushButton(
            self.tr("Save Note"), note_box
        )
        self.save_note_button.setStyleSheet(get_ok_btn_style())
        self.save_note_button.clicked.connect(self._save_note)
        note_buttons.addWidget(self.save_note_button)
        note_layout.addLayout(note_buttons)
        detail_layout.addWidget(note_box)
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

        close_buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close, self
        )
        close_buttons.rejected.connect(self.reject)
        layout.addWidget(close_buttons)

    # -- data --------------------------------------------------------------
    @staticmethod
    def _is_remote_path(path) -> bool:
        """Return whether ``path`` is a UNC/network location."""
        return str(path or "").startswith("\\\\")

    def _check_registry_entry(self, entry, timeout: float | None = None):
        """Check one registry entry without blocking forever on a dead UNC.

        ``os.path.isfile`` / SQLite on a disconnected SMB path can block for
        a long time.  A short worker-thread timeout keeps the dataset center
        responsive; a timed-out entry is reported as missing on the next
        refresh when the share is reachable again.
        """
        if timeout is None:
            timeout = self.REMOTE_TIMEOUT
        if not self._is_remote_path(entry.db_path):
            return self.registry.check_dataset(entry.db_path)

        result = {}

        def check():
            try:
                result["value"] = self.registry.check_dataset(entry.db_path)
            except Exception as error:  # noqa: BLE001 - propagated below
                result["error"] = error

        worker = threading.Thread(target=check, daemon=True)
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            return None
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def refresh(self) -> None:
        self._register_current_dataset()
        self._timed_out_uuids.clear()
        try:
            self._entries = self.registry.list()
        except Exception as error:  # noqa: BLE001 - show it in the window
            logger.exception("failed to read the dataset registry")
            self._entries = []
            self._fill_table()
            self._clear_overview(str(error))
            return
        for entry in list(self._entries):
            if entry.state != STATE_ACTIVE:
                continue
            try:
                check = self._check_registry_entry(entry)
            except Exception:  # noqa: BLE001 - one bad entry must not crash the window
                logger.exception(
                    "failed to check dataset registry entry %s", entry.uuid
                )
                continue
            if check is None:
                self._timed_out_uuids.add(entry.uuid)
                logger.warning(
                    "dataset registry entry %s timed out; skipping this refresh",
                    entry.uuid,
                )
                continue
            if check.ok:
                continue
            logger.warning(
                "Dataset registry entry %s is missing: %s",
                entry.uuid,
                check.reason,
            )
            try:
                self.registry.mark_missing(
                    entry.uuid,
                    reason=check.reason,
                    operator_id=self._operator_id(),
                )
            except Exception:  # noqa: BLE001 - keep the remaining entries usable
                logger.exception(
                    "failed to mark dataset registry entry %s missing",
                    entry.uuid,
                )
        try:
            self._entries = self.registry.list()
        except Exception as error:  # noqa: BLE001 - show it in the window
            logger.exception("failed to re-read the dataset registry")
            self._entries = []
            self._fill_table()
            self._clear_overview(str(error))
            return
        self._overview_cache = {}
        self._fill_table()

    def _register_current_dataset(self) -> None:
        """Make sure the dataset opened in the labeling window is listed.

        Opening a folder always creates/opens the dataset database, so the
        center must never appear empty for it (fork.54).
        """

        root = self._current_dataset_root()
        if not root:
            return
        try:
            db_path = osp.join(root, "xanylabeling.db")
            if self.registry.get_by_path(db_path) is not None:
                return
            check = self.registry.check_dataset(db_path)
            if not check.ok:
                return
            self.registry.add_from_folder(
                root, operator_id=self._operator_id()
            )
        except Exception:  # noqa: BLE001 - listing must still work
            logger.exception("failed to register the open dataset")

    def _fill_table(self) -> None:
        self._count_fill_timer.stop()
        self._count_fill_queue = []
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for entry in self._entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            # The counters are filled lazily: aggregating every dataset here
            # made opening the center take seconds once the registry had many
            # entries.  The list only needs ``platform.db`` (fork.93).
            values = [
                STATE_LABELS.get(entry.state, entry.state),
                entry.display_name or entry.uuid[:8],
                "",
                "",
                "",
                _format_time(entry.last_opened_at),
                entry.db_path,
            ]
            for column, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(str(value))
                if column == COLUMN_STATE and entry.state != STATE_ACTIVE:
                    item.setForeground(QtCore.Qt.GlobalColor.red)
                if column == COLUMN_PATH:
                    item.setToolTip(str(entry.db_path))
                self.table.setItem(row, column, item)
            self.table.item(row, COLUMN_NAME).setData(
                QtCore.Qt.ItemDataRole.UserRole, entry.uuid
            )
        self.table.blockSignals(False)
        self._apply_filter(self.search_edit.text())
        if self._entries:
            selected_row = next(
                (
                    row
                    for row, entry in enumerate(self._entries)
                    if entry.uuid not in self._timed_out_uuids
                ),
                0,
            )
            self.table.selectRow(selected_row)
            self._on_selection_changed()
            self._start_counter_fill()
        else:
            self.overview_hint.setText(
                self.tr("No datasets yet. Use Add Folder… to register one.")
            )
            self.note_edit.clear()

    def _start_counter_fill(self) -> None:
        """Queue the datasets whose counters still have to be read."""

        self._count_fill_queue = [
            entry
            for entry in self._entries
            if entry.state == STATE_ACTIVE
            and not self._is_remote_path(entry.db_path)
        ]
        if self._count_fill_queue:
            self._count_fill_timer.start()

    def _fill_next_counters(self) -> None:
        """Fill one row's counters, then let the event loop run again.

        Repeated database aggregation in a tight loop would simply move the
        delay from "open" to "first paint"; one dataset per timer tick keeps
        the window responsive while the columns fill in (fork.93).
        """

        while self._count_fill_queue:
            entry = self._count_fill_queue.pop(0)
            overview = self._load_overview(entry)
            if overview is None:
                continue
            row = self._row_for_uuid(entry.uuid)
            if row is not None:
                self._set_row_counters(row, overview)
            break
        else:
            self._count_fill_timer.stop()
            self._apply_filter(self.search_edit.text())

    def _row_for_uuid(self, uuid):
        for row in range(self.table.rowCount()):
            item = self.table.item(row, COLUMN_NAME)
            if item is not None and item.data(
                QtCore.Qt.ItemDataRole.UserRole
            ) == uuid:
                return row
        return None

    def _set_row_counters(self, row, overview) -> None:
        totals = overview["totals"]
        for column, value in (
            (COLUMN_IMAGES, totals["images"]),
            (COLUMN_CATEGORIES, totals["categories"]),
            (COLUMN_TAGS, totals["tag_kinds"]),
        ):
            item = self.table.item(row, column)
            if item is not None:
                item.setText(str(value))

    def _apply_filter(self, text: str) -> None:
        needle = (text or "").strip().casefold()
        for row in range(self.table.rowCount()):
            values = []
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                if item is not None:
                    values.append(item.text().casefold())
            hidden = bool(needle) and not any(
                needle in value for value in values
            )
            self.table.setRowHidden(row, hidden)

    def _selected_entries(self) -> list:
        uuid_by_row = {}
        for row in range(self.table.rowCount()):
            item = self.table.item(row, COLUMN_NAME)
            if item is not None:
                uuid_by_row[row] = item.data(QtCore.Qt.ItemDataRole.UserRole)
        selections = {
            index.row() for index in self.table.selectionModel().selectedRows()
        }
        result = []
        for row in sorted(selections):
            uuid = uuid_by_row.get(row)
            if not uuid:
                continue
            for entry in self._entries:
                if entry.uuid == uuid:
                    result.append(entry)
                    break
        return result

    def _entry_for_row(self, row: int):
        item = self.table.item(row, COLUMN_NAME)
        if item is None:
            return None
        uuid = item.data(QtCore.Qt.ItemDataRole.UserRole)
        for entry in self._entries:
            if entry.uuid == uuid:
                return entry
        return None

    def _load_overview(self, entry):
        cached = self._overview_cache.get(entry.uuid)
        if cached is not None:
            return cached
        if entry.uuid in self._timed_out_uuids:
            return None
        if self._is_remote_path(entry.db_path):
            return self._load_remote_overview(entry)
        overview = self._read_overview(entry)
        if overview is not None:
            self._overview_cache[entry.uuid] = overview
        return overview

    def _read_overview(self, entry):
        """Read one dataset overview without caching (safe for a worker)."""

        try:
            database = DatasetDatabase.open_for_reading(entry.db_path)
        except Exception:  # noqa: BLE001 - missing entries are reported in UI
            return None
        try:
            repository = DatasetRepository(database)
            overview = repository.overview()
            overview["_category_split"] = repository.category_split_counts()
        except DatasetError:
            return None
        finally:
            database.close()
        return overview

    def _load_remote_overview(self, entry):
        """Read a UNC overview in a bounded worker; never block on dead shares."""

        result = {}

        def load():
            try:
                result["value"] = self._read_overview(entry)
            except Exception as error:  # noqa: BLE001 - reported as unavailable
                result["error"] = error

        worker = threading.Thread(target=load, daemon=True)
        worker.start()
        worker.join(self.REMOTE_TIMEOUT)
        if worker.is_alive():
            self._timed_out_uuids.add(entry.uuid)
            return None
        if "error" in result:
            logger.warning(
                "failed to read remote dataset overview %s: %s",
                entry.db_path,
                result["error"],
            )
            return None
        overview = result.get("value")
        if overview is not None:
            self._overview_cache[entry.uuid] = overview
        return overview

    # -- selection ---------------------------------------------------------
    def _set_rows(self, table, rows) -> None:
        table.setRowCount(len(rows))
        for row_index, values in enumerate(rows):
            for column, value in enumerate(values):
                table.setItem(
                    row_index,
                    column,
                    QtWidgets.QTableWidgetItem(str(value)),
                )
        table.resizeColumnsToContents()

    def _clear_overview(self, hint: str) -> None:
        self.overview_hint.setText(hint)
        self.summary_table.setRowCount(0)
        self.summary_chart.set_data([], total=0)
        self.classes_table.setRowCount(0)
        self.tags_table.setRowCount(0)
        self.distribution_table.setRowCount(0)
        self.distribution_chart.set_data([], [])
        self.note_edit.clear()

    def _on_distribution_mode_changed(self, mode) -> None:
        self.distribution_stack.setCurrentIndex(0 if mode == "table" else 1)

    def _on_summary_mode_changed(self, mode) -> None:
        self.summary_stack.setCurrentIndex(0 if mode == "table" else 1)

    def _on_selection_changed(self) -> None:
        entries = self._selected_entries()
        if len(entries) != 1:
            self._clear_overview(
                self.tr("%d datasets selected.") % len(entries)
                if entries
                else self.tr("Select a dataset to see its overview.")
            )
            return
        entry = entries[0]
        overview = (
            self._load_overview(entry)
            if entry.state == STATE_ACTIVE
            else None
        )
        if overview is None:
            if entry.uuid in self._timed_out_uuids:
                self._clear_overview(
                    self.tr(
                        "This dataset timed out; refresh to retry: %s"
                    )
                    % entry.db_path
                )
                return
            self._clear_overview(
                self.tr("This dataset is %s: %s")
                % (
                    STATE_LABELS.get(entry.state, entry.state),
                    entry.db_path,
                )
            )
            return
        row = self._row_for_uuid(entry.uuid)
        if row is not None:
            self._set_row_counters(row, overview)
        totals = overview["totals"]
        splits = overview["splits"]
        dataset = overview["dataset"]
        name = entry.display_name or dataset["name"] or "-"
        self.overview_hint.setText(
            self.tr("Name: %s") % name
            + " · "
            + self.tr("Path: %s") % entry.db_path
        )

        def share(count: int) -> str:
            if not totals["images"]:
                return "-"
            return "%.1f%%" % (count * 100.0 / totals["images"])

        rows = [
            (self.tr("Images"), totals["images"], ""),
            (self.tr("Recycle bin"), totals["trashed"], ""),
            (self.tr("Train"), splits["train"], share(splits["train"])),
            (self.tr("Val"), splits["val"], share(splits["val"])),
            (self.tr("Test"), splits["test"], share(splits["test"])),
            (self.tr("None"), splits["none"], share(splits["none"])),
            (self.tr("Objects"), totals["objects"], ""),
            (self.tr("Classes"), totals["categories"], ""),
            (self.tr("Tag kinds"), totals["tag_kinds"], ""),
        ]
        self._set_rows(self.summary_table, rows)
        self.summary_chart.set_data(
            [
                (self.tr("Train"), splits["train"]),
                (self.tr("Val"), splits["val"]),
                (self.tr("Test"), splits["test"]),
                (self.tr("None"), splits["none"]),
            ],
            center_label=self.tr("Images"),
            total=totals["images"],
        )

        def object_share(count: int) -> str:
            if not totals["objects"]:
                return "-"
            return "%.1f%%" % (count * 100.0 / totals["objects"])

        self._set_rows(
            self.classes_table,
            [
                (
                    row["name"],
                    row["image_count"],
                    row["object_count"],
                    share(row["image_count"]),
                    object_share(row["object_count"]),
                )
                for row in overview["categories"]
            ],
        )
        self._set_rows(
            self.tags_table,
            [
                (row["tag"], row["image_count"], share(row["image_count"]))
                for row in overview["tags"]
            ],
        )
        self._fill_distribution(overview, splits)
        self.note_edit.setPlainText(dataset.get("description", ""))

    def _fill_distribution(self, overview, splits) -> None:
        """Class × split matrix + chart of the selected dataset (fork.73)."""

        rows = rows_from_category_split(
            overview.get("_category_split", ()),
            extra_names=[row["name"] for row in overview["categories"]],
        )
        totals = {
            split: {
                "images": int(splits.get(split) or 0),
                "objects": sum(
                    row.value(split, "objects") for row in rows
                ),
            }
            for split in ("train", "val", "test", "none")
        }
        grid = class_split_grid(
            rows, totals, "objects", total_label=self.tr("Total")
        )
        body = []
        for name, values, total, warnings in grid.rows:
            body.append([name] + list(values) + [total, ""])
        if grid.footer is not None:
            label, cells = grid.footer
            body.append([label] + list(cells))
        self._set_rows(self.distribution_table, body)
        self.distribution_chart.set_data(
            split_bar_rows(rows, "objects"),
            legend=(
                self.tr("Train"),
                self.tr("Val"),
                self.tr("Test"),
                self.tr("None"),
            ),
            normalized=True,
        )

    # -- login helpers -----------------------------------------------------
    def _operator(self):
        return getattr(self.operator_service.session, "operator", None)

    def _operator_id(self):
        operator = self._operator()
        return getattr(operator, "id", None) if operator else None

    def _require_login(self):
        operator = self._operator()
        if operator is None:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Login required"),
                self.tr("Please log in before changing a dataset."),
            )
            return None
        return operator

    def _confirm_password(self, operator) -> bool:
        dialog = _SecondLoginDialog(operator.name, self)
        while dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            try:
                self.operator_service.store.authenticate(
                    operator.name, dialog.password()
                )
            except Exception as error:  # noqa: BLE001 - shown in the dialog
                dialog.show_error(str(error))
                continue
            return True
        return False

    # -- actions -----------------------------------------------------------
    def _new_empty_dataset(self) -> None:
        folder = choose_directory(
            self,
            self.tr("New Empty Dataset"),
            self._current_dataset_root() or "",
        )
        if not folder:
            return
        from ..app_info import __version__
        from ..services.dataset.creation import (
            DatasetCreationError,
            create_empty_dataset,
        )

        try:
            created = create_empty_dataset(
                folder,
                app_version=__version__,
                require_empty=True,
            )
        except DatasetCreationError as error:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Cannot create dataset"),
                self._creation_error_text(error),
            )
            return
        except Exception as error:  # noqa: BLE001 - shown to the operator
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Cannot create dataset"),
                str(error),
            )
            return
        try:
            self.registry.add_from_folder(
                created, operator_id=self._operator_id()
            )
        except Exception as error:  # noqa: BLE001 - still openable
            logger.exception("failed to register new empty dataset")
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Cannot register dataset"),
                str(error),
            )
            return
        self.open_requested.emit(created)
        self.accept()

    def _creation_error_text(self, error):
        code = getattr(error, "code", "")
        if code == "dataset_exists":
            return self.tr("This folder is already a dataset.")
        if code == "not_empty":
            return self.tr("Choose an empty folder for the new dataset.")
        if code == "unreadable":
            return self.tr("The selected folder cannot be read: %s") % error
        if code == "not_folder":
            return self.tr("The selected path is not a folder.")
        if code == "missing":
            return self.tr("The selected folder does not exist.")
        return self.tr("Could not create the dataset: %s") % error

    def _add_folder(self) -> None:
        folder = choose_directory(
            self, self.tr("Add Dataset Folder"), ""
        )
        if not folder:
            return
        try:
            self.registry.add_from_folder(
                folder, operator_id=self._operator_id()
            )
        except Exception as error:  # noqa: BLE001 - shown to the operator
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Cannot add dataset"),
                self.tr(
                    "The folder must contain an existing xanylabeling.db "
                    "dataset database.\n\n%s"
                )
                % error,
            )
            return
        self.refresh()

    def _open_trash(self) -> None:
        """Open the recycle bin of the selected dataset (fork.75).

        The center opens the database itself (read/write) so an operator can
        restore or purge without first opening the dataset in the labeling
        window; the dialog previews each trashed image.
        """

        from .labeling.widgets.trash_dialog import TrashDialog

        entries = self._selected_entries()
        if len(entries) != 1:
            self.overview_hint.setText(
                self.tr("Select exactly one dataset to open its recycle bin.")
            )
            return
        entry = entries[0]
        if entry.state != STATE_ACTIVE:
            self.overview_hint.setText(
                self.tr("The recycling bin is available for active datasets.")
            )
            return
        try:
            database = DatasetDatabase.open(entry.db_path)
            repository = DatasetRepository(database)
            row = repository.dataset()
            root = row.get("root_path") or osp.dirname(entry.db_path)
        except Exception as error:  # noqa: BLE001 - shown in the window
            self.overview_hint.setText(
                self.tr("Cannot open the dataset: %s") % error
            )
            return
        try:
            dialog = TrashDialog(
                repository=repository,
                root=root,
                parent=self,
                operator_service=self.operator_service,
            )
            dialog.exec()
            changed = dialog.changed
        finally:
            database.close()
        if changed:
            self._overview_cache.pop(entry.uuid, None)
            self.refresh()

    def _open_selected(self) -> None:
        entries = self._selected_entries()
        if len(entries) != 1:
            return
        entry = entries[0]
        if entry.state != STATE_ACTIVE:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Dataset unavailable"),
                self.tr("This dataset is missing or deleted."),
            )
            return
        if entry.uuid in self._timed_out_uuids:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Dataset unavailable"),
                self.tr("This dataset timed out; refresh to retry: %s")
                % entry.db_path,
            )
            return
        check = self._check_registry_entry(entry)
        if check is None:
            self._timed_out_uuids.add(entry.uuid)
            self._on_selection_changed()
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Dataset unavailable"),
                self.tr("This dataset timed out; refresh to retry: %s")
                % entry.db_path,
            )
            return
        if not check.ok:
            self.refresh()
            return
        self.registry.touch(entry.uuid, operator_id=self._operator_id())
        self._overview_cache.pop(entry.uuid, None)
        self.open_requested.emit(check.root)
        self.accept()

    def _rename_selected(self) -> None:
        operator = self._require_login()
        if operator is None:
            return
        entries = self._selected_entries()
        if len(entries) != 1:
            return
        entry = entries[0]
        value, accepted = QtWidgets.QInputDialog.getText(
            self,
            self.tr("Rename Dataset"),
            self.tr("New name:"),
            text=entry.display_name,
        )
        if not accepted:
            return
        try:
            self.registry.rename(entry.uuid, value, operator_id=operator.id)
        except Exception as error:  # noqa: BLE001 - shown to the operator
            QtWidgets.QMessageBox.warning(
                self, self.tr("Rename failed"), str(error)
            )
            return
        self.refresh()

    def _relocate_selected(self) -> None:
        operator = self._require_login()
        if operator is None:
            return
        entries = self._selected_entries()
        if len(entries) != 1:
            return
        folder = choose_directory(
            self, self.tr("Select the folder that contains xanylabeling.db")
        )
        if not folder:
            return
        try:
            self.registry.relocate(
                entries[0].uuid,
                osp.join(folder, "xanylabeling.db"),
                operator_id=operator.id,
            )
        except Exception as error:  # noqa: BLE001 - shown to the operator
            QtWidgets.QMessageBox.warning(
                self, self.tr("Relocate failed"), str(error)
            )
            return
        self.refresh()

    def _save_note(self) -> None:
        operator = self._require_login()
        if operator is None:
            return
        entries = self._selected_entries()
        if len(entries) != 1:
            return
        entry = entries[0]
        if entry.state != STATE_ACTIVE:
            return
        try:
            database = DatasetDatabase.open(entry.db_path)
        except Exception as error:  # noqa: BLE001 - shown to the operator
            QtWidgets.QMessageBox.warning(
                self, self.tr("Cannot save the note"), str(error)
            )
            return
        try:
            repository = DatasetRepository(database)
            repository.update_dataset_metadata(
                description=self.note_edit.toPlainText()
            )
        except DatasetError as error:
            QtWidgets.QMessageBox.warning(
                self, self.tr("Cannot save the note"), str(error)
            )
            return
        finally:
            database.close()
        self._overview_cache.pop(entry.uuid, None)
        self.refresh()

    def _current_dataset_root(self):
        if self.current_dataset_provider is None:
            return None
        try:
            return self.current_dataset_provider()
        except Exception:  # noqa: BLE001 - provider is best effort
            return None

    def _delete_selected(self) -> None:
        operator = self._require_login()
        if operator is None:
            return
        entries = self._selected_entries()
        if len(entries) != 1:
            return
        entry = entries[0]
        if entry.state == STATE_DELETED:
            return
        current_root = self._current_dataset_root()
        if current_root and os.path.normcase(
            osp.abspath(entry.root_path or "")
        ) == os.path.normcase(osp.abspath(current_root)):
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Dataset is open"),
                self.tr(
                    "This dataset is open in the labeling window. Switch to "
                    "another dataset before deleting it."
                ),
            )
            return
        if not self._confirm_password(operator):
            return
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(self.tr("Delete dataset"))
        box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        box.setText(
            self.tr("Delete “%s”?") % (entry.display_name or entry.uuid[:8])
        )
        box.setInformativeText(
            self.tr(
                "The database is backed up first. “Database and images” "
                "also deletes the image files and cannot be undone."
            )
        )
        db_only = box.addButton(
            self.tr("Database only"), QtWidgets.QMessageBox.ButtonRole.AcceptRole
        )
        with_images = box.addButton(
            self.tr("Database and images"),
            QtWidgets.QMessageBox.ButtonRole.DestructiveRole,
        )
        box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is db_only:
            mode = "database"
        elif clicked is with_images:
            mode = "database_and_images"
        else:
            return
        root_value = entry.root_path or osp.dirname(entry.db_path)
        open_roots = tuple(
            str(p) for p in (current_root, root_value) if p
        )
        guard = MaintenanceGuard(
            operator_id=operator.id,
            operator_name=operator.name or "",
            require_login=True,
            reauthenticated=True,
            require_reauth=True,
            open_dataset_roots=open_roots,
        )
        try:
            delete_dataset(
                entry.db_path,
                root_value,
                self.registry,
                entry.uuid,
                mode,
                operator_id=operator.id,
                operator_name=operator.name or "",
                guard=guard,
            )
        except MaintenanceError as error:  # noqa: BLE001 - shown to the operator
            if error.code == "backup_failed":
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Backup failed"),
                    self.tr("The dataset was not deleted.\n\n%s")
                    % (error.detail or str(error)),
                )
            else:
                QtWidgets.QMessageBox.warning(
                    self,
                    self.tr("Delete failed"),
                    self.tr("Backup: %s\n\n%s")
                    % (
                        error.backup_path,
                        error.detail or str(error),
                    ),
                )
            return
        self.refresh()

    def _backup_dataset(self, entry) -> Path:
        root = Path(entry.root_path or osp.dirname(entry.db_path))
        return backup_dataset_db(
            entry.db_path, root, backup_dir=root / ".backup"
        )

    def _delete_files(self, entry, mode: str) -> None:
        root = Path(entry.root_path or osp.dirname(entry.db_path))
        delete_dataset_files_now(entry.db_path, root, mode)

    def _remove_selected(self) -> None:
        operator = self._require_login()
        if operator is None:
            return
        entries = self._selected_entries()
        if not entries:
            return
        box = QtWidgets.QMessageBox.question(
            self,
            self.tr("Remove record"),
            self.tr(
                "Remove %d record(s) from the registry? The dataset files are "
                "not touched."
            )
            % len(entries),
        )
        if box != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        for entry in entries:
            try:
                self.registry.remove_record(
                    entry.uuid, operator_id=operator.id
                )
            except Exception:  # noqa: BLE001 - best effort per entry
                logger.exception("failed to remove registry entry %s", entry.uuid)
        self.refresh()

    def _merge_selected(self) -> None:
        operator = self._require_login()
        if operator is None:
            return
        entries = [
            entry
            for entry in self._selected_entries()
            if entry.state == STATE_ACTIVE
        ]
        if not entries:
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Merge datasets"),
                self.tr("Select at least one available dataset to merge."),
            )
            return
        timed_out = [
            entry for entry in entries if entry.uuid in self._timed_out_uuids
        ]
        if timed_out:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Merge datasets"),
                self.tr(
                    "Some selected datasets timed out; refresh before "
                    "merging: %s"
                )
                % ", ".join(entry.db_path for entry in timed_out),
            )
            return
        from .dataset_center_merge import MergeDialog

        dialog = MergeDialog(
            sources=entries,
            registry=self.registry,
            operator_service=self.operator_service,
            current_dataset_root=self._current_dataset_root(),
            parent=self,
        )
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        created_root = dialog.created_dataset_root
        self.refresh()
        if created_root:
            self.open_requested.emit(created_root)
            self.accept()
