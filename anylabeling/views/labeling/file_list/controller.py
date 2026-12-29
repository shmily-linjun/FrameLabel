"""Controller for the labeling file list.

The controller owns the six-column file table, its row index, sorting and
column layout, thumbnails, the per-row split/state decorations and the
multi-row commands.  It is deliberately separate from
:class:`anylabeling.views.labeling.label_widget.LabelingWidget` so the
file-list rules can be read, tested and changed without touching the
annotation editing flow.

The host object passed to the constructor must provide this small surface
(``LabelingWidget`` does):

* ``_config`` -- application configuration dict;
* ``tr()`` -- translation helper;
* ``output_dir`` -- legacy annotation directory; only kept for the read-only
  ``label_file_for()`` compatibility helper (moving legacy sidecars alongside
  images), never used to read or write annotations;
* ``filename`` -- currently opened image path (read and written);
* ``actions`` -- action struct (unused here, kept for future row actions);
* ``load_file()`` / ``status()`` / ``copy_file_path()``;
* ``import_images_dialog()`` / ``import_folder_to_dataset_dialog()`` /
  ``new_empty_dataset_dialog()`` / ``open_folder_dialog()``;
* ``_refresh_statistics_if_visible()`` / ``update_browse_actions()``;
* ``_ensure_operator()`` / ``operator_service`` -- batch image-tag writes need
  a logged-in operator (tags are content under the attribution contract);
* ``image_path`` / ``other_data`` / ``image_tags_widget`` -- refresh the open
  image after a batch tag change;
* ``dataset_repository`` / ``dataset_root`` -- dataset metadata, split and
  tag writes (the only annotation store; JSON fallbacks were removed in T29
  Batch 3a);
* ``_no_selection_slot`` -- re-entrancy guard for selection changes;
* ``_ui_scale`` -- current interface scale used for row height.

Selection model: the table allows extended (Ctrl/Shift) selection, but only a
plain click or keyboard navigation may open the image.  ``FileTableWidget``
reports an extending press through ``selection_only_gesture()`` and
``LabelingWidget.file_selection_changed`` ignores that gesture.
"""

import os
import os.path as osp
import shutil
from datetime import datetime
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets

from ....services.identity.attribution import format_timestamp
from .. import utils
from ..logger import logger
from ..schema import IMAGE_TAGS_FIELD
from ..utils.batch_tags import (
    MODE_DELETE_ALL,
    MODE_REPLACE,
    apply_image_tags,
)
from ..utils.file_meta import (
    FileMeta,
    SPLIT_KEYS,
    SPLIT_NONE,
    STATE_KEYS,
    STATE_UNLABELED,
    format_import_time,
    normalize_state,
)
from ..utils.style import get_file_table_style
from ..utils.theme import get_theme
from ..utils.thumbnail import THUMBNAIL_SIZE, ThumbnailLoader
from .tags_dialog import BatchTagsDialog
from .constants import (
    FILE_COL_IMPORT_TIME,
    FILE_COL_INFERENCE,
    FILE_COL_NAME,
    FILE_COL_SHAPES,
    FILE_COL_SPLIT,
    FILE_COL_STATE,
    FILE_COL_NAME_WIDTH,
    FILE_COLUMN_COUNT,
    FILE_COLUMN_WIDTHS,
    FILE_PATH_ROLE,
    FILE_ROW_HEIGHT,
    FILE_ROW_HEIGHT_COMPACT,
    FILE_SORT_ROLE,
)
from .table import (
    FileNameDelegate,
    FileTableItem,
    FileTableWidget,
)
from anylabeling.views.file_dialogs import choose_directory

# pylupdate6 only records `tr()` calls inside class bodies.  These
# modules also translate text through `host.tr`/`self.tr` in free
# functions and helpers, where the receiver is the LabelingWidget; the
# constant tells `scripts/translation_scan.py` which context to use
# (see docs/dev/CODE_STRUCTURE_REPORT.md).
TR_CONTEXT = "LabelingWidget"


def _imported_at_timestamp(value):
    """Convert a database ``imported_at`` timestamp to a POSIX timestamp."""

    if not isinstance(value, str) or not value:
        return 0.0
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return moment.timestamp()
    except (OSError, OverflowError, TypeError, ValueError):
        return 0.0


class FileListController:
    """Own the file table and every row/column/selection rule around it."""

    def __init__(self, host):
        self.host = host
        self.fn_to_index = {}
        self._sort_column = None
        self._sort_order = QtCore.Qt.SortOrder.AscendingOrder
        self._show_thumbnails = True
        self._import_times = {}
        self._applying_file_columns = False
        self._thumbnail_loader = ThumbnailLoader(host)
        self._thumbnail_loader.thumbnail_ready.connect(
            self.on_thumbnail_ready
        )
        self._thumbnail_rows = set()
        self.table = self._create_table()
        self.delete_action = self._create_delete_action()
        self._thumbnail_timer = QtCore.QTimer(self.table)
        self._thumbnail_timer.setSingleShot(True)
        self._thumbnail_timer.timeout.connect(self.request_visible_thumbnails)
        self.table.verticalScrollBar().valueChanged.connect(
            self.request_visible_thumbnails
        )
        self.apply_config()

    def _create_delete_action(self):
        """T26/fork.130: Delete while the file table has focus trashes rows.

        The canvas Delete action is scoped to the canvas (see
        ``actions/builder.py``); this table-scoped action uses the same
        configurable ``delete_polygon`` shortcut so pressing Delete with the
        file list focused moves the selected rows to the dataset recycle bin
        (with confirmation), never deleting canvas objects.
        """

        host = self.host
        action = QtGui.QAction(host.tr("Move to Recycle Bin"), self.table)
        action.setShortcutContext(
            QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        action.setToolTip(host.tr("Move to Recycle Bin"))
        action.triggered.connect(self.delete_selected_rows)
        shortcut = (
            host._config.get("shortcuts", {}).get(
                "delete_polygon", "Delete"
            )
        )
        if isinstance(shortcut, (list, tuple)):
            action.setShortcuts(
                [QtGui.QKeySequence(str(item)) for item in shortcut if item]
            )
        elif shortcut:
            action.setShortcut(QtGui.QKeySequence(str(shortcut)))
        self.table.addAction(action)
        return action

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _create_table(self):
        host = self.host
        table = FileTableWidget()
        table.setObjectName("FileList")
        table.setColumnCount(FILE_COLUMN_COUNT)
        table.setHorizontalHeaderLabels(
            [
                host.tr("Files"),
                host.tr("Objects"),
                host.tr("Import Time"),
                host.tr("Inference"),
                host.tr("Split"),
                host.tr("Review"),
            ]
        )
        table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
        )
        table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        table.setShowGrid(False)
        table.setWordWrap(False)
        table.setVerticalScrollMode(
            QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        table.setHorizontalScrollMode(
            QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        table.verticalHeader().setVisible(True)
        table.verticalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeMode.Fixed
        )
        table.verticalHeader().setDefaultSectionSize(FILE_ROW_HEIGHT)
        table.verticalHeader().setMinimumWidth(22)
        header = table.horizontalHeader()
        header.setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeMode.Interactive
        )
        header.setStretchLastSection(False)
        for column in range(FILE_COLUMN_COUNT):
            table.setColumnWidth(
                column, self.default_column_width(column)
            )
        header.setSortIndicatorShown(True)
        header.setSectionsClickable(True)
        header.setMinimumSectionSize(40)
        header.sectionClicked.connect(self.sort_by_column)
        header.sectionResized.connect(self.on_column_resized)
        header.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu
        )
        header.customContextMenuRequested.connect(self.pop_header_menu)
        table.setItemDelegateForColumn(
            FILE_COL_NAME, FileNameDelegate(table)
        )
        table.setIconSize(QtCore.QSize(THUMBNAIL_SIZE, THUMBNAIL_SIZE))
        table.setStyleSheet(get_file_table_style())
        table.itemSelectionChanged.connect(host.file_selection_changed)
        table.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu
        )
        table.customContextMenuRequested.connect(self.pop_context_menu)
        return table

    def shutdown(self):
        """Stop the background thumbnail loader."""
        self._thumbnail_timer.stop()
        self._thumbnail_loader.shutdown()

    # ------------------------------------------------------------------
    # Row access
    # ------------------------------------------------------------------
    def label_file_for(self, file):
        """Return the legacy sidecar path of ``file`` (compatibility only).

        T29 Batch 3a removed every annotation read/write through this path:
        file-list metadata, split and tags go through the dataset database.
        It is kept as a pure path helper only for moving legacy sidecars
        alongside images; ``read_file_meta`` was removed in T29 Batch 4.
        """

        label_file = osp.splitext(file)[0] + ".json"
        if self.host.output_dir:
            label_file = osp.join(
                self.host.output_dir, osp.basename(label_file)
            )
        return label_file

    def path_at(self, row):
        item = self.table.item(row, FILE_COL_NAME)
        if item is None:
            return ""
        path = item.data(FILE_PATH_ROLE)
        return str(path) if path else item.text()

    def row_of(self, path):
        mapping = self.fn_to_index or {}
        if path is None:
            return None
        key = str(path)
        row = mapping.get(key)
        if row is not None:
            return row
        # A current image opened through Open File or a dataset shortcut may
        # carry a different path spelling (case, separators, relative form)
        # than the canonical row key.  Match normalized absolute paths so
        # Triage refreshes and radio sync still find the row.
        try:
            target = osp.normcase(osp.abspath(key))
        except (OSError, TypeError, ValueError):
            return None
        for candidate, candidate_row in mapping.items():
            try:
                if osp.normcase(osp.abspath(str(candidate))) == target:
                    return candidate_row
            except (OSError, TypeError, ValueError):
                continue
        return None

    def item_by_path(self, path):
        row = self.row_of(path)
        if row is None:
            return None
        return self.table.item(row, FILE_COL_NAME)

    def split_text(self, split):
        host = self.host
        return {
            SPLIT_NONE: host.tr("None"),
            "train": host.tr("Train"),
            "val": host.tr("Val"),
            "test": host.tr("Test"),
        }.get(split, host.tr("None"))

    def state_text(self, state):
        """Render a triage state for the state column and reminders."""
        host = self.host
        return {
            "unlabeled": host.tr("Unlabeled"),
            "labeling": host.tr("Labeling"),
            "review": host.tr("Pending Review"),
            "finalized": host.tr("Finalized"),
            "rejected": host.tr("Rejected"),
        }.get(normalize_state(state), host.tr("Unlabeled"))

    def state_color(self, state):
        """Return the review-state text colour (``None`` = default text).

        T32/fork.127: approved/finalized is green, rejected is red, pending review
        is amber/yellow; labeling and unlabeled keep the default black/white
        table text so "returned to labeling" is visually distinct from the
        three review decisions.
        """

        theme = get_theme()
        return {
            "finalized": QtGui.QColor(theme["success_text"]),
            "rejected": QtGui.QColor(theme["error_text"]),
            "review": QtGui.QColor(theme["warning_text"]),
        }.get(normalize_state(state))

    def _apply_state_color(self, item, state):
        color = self.state_color(state)
        if color is None:
            item.setData(QtCore.Qt.ItemDataRole.ForegroundRole, None)
        else:
            item.setForeground(QtGui.QBrush(color))

    def _state_tooltip(self, meta):
        """State (and editor, when known) shown on the state/name cells."""
        host = self.host
        tooltip = host.tr("Review: %s") % self.state_text(meta.state)
        if meta.editor:
            tooltip += "\n" + host.tr("Editor: %s") % meta.editor
        return tooltip

    def _name_tooltip(self, path, meta):
        """Path plus the state/editor details used by the name column."""
        return path + "\n" + self._state_tooltip(meta)

    # ------------------------------------------------------------------
    # Database row metadata
    # ------------------------------------------------------------------
    def _db_relative_path(self, file):
        root = getattr(self.host, "dataset_root", None)
        if not root or not file:
            return None
        try:
            return (
                Path(file)
                .resolve()
                .relative_to(Path(root).resolve())
                .as_posix()
            )
        except (TypeError, ValueError):
            return None

    def _db_file_meta(self, file):
        """Read one row's metadata from the dataset database.

        Returns ``None`` when the image is not part of the open dataset or
        cannot be resolved to a database row.
        """

        repository = getattr(self.host, "dataset_repository", None)
        if repository is None:
            return None
        relative = self._db_relative_path(file)
        if not relative:
            return None
        import_time = self._import_times.get(file)
        image = repository.find_image(relative)
        if image is None:
            return FileMeta(
                False,
                0,
                SPLIT_NONE,
                0.0 if import_time is None else import_time,
            )
        annotation = repository.load_annotation(int(image["id"]))
        if import_time is None:
            import_time = _imported_at_timestamp(image.get("imported_at"))
        split = image.get("split")
        if split not in SPLIT_KEYS:
            split = SPLIT_NONE
        return FileMeta(
            True,
            len(annotation.shapes),
            split,
            import_time or 0.0,
            tuple(annotation.tags),
            str(annotation.editor or image.get("editor") or ""),
            normalize_state(image.get("state")),
        )

    def _db_meta_or_default(self, file):
        try:
            meta = self._db_file_meta(file)
        except Exception as error:  # noqa: BLE001 - keep the table usable
            logger.warning(
                "Failed to read row metadata from the dataset database: %s",
                error,
            )
            meta = None
        if meta is not None:
            return meta
        return FileMeta(
            False,
            0,
            SPLIT_NONE,
            self._import_times.get(file, 0.0),
        )

    def _row_split(self, row):
        """Return the split currently shown in a row (row cache)."""

        item = self.table.item(row, FILE_COL_SPLIT)
        if item is None:
            return None
        key = item.data(FILE_SORT_ROLE)
        if isinstance(key, int) and 0 <= key < len(SPLIT_KEYS):
            return SPLIT_KEYS[key]
        return None

    def _row_state(self, row):
        """Return the triage state currently shown in a row (row cache)."""

        item = self.table.item(row, FILE_COL_STATE)
        if item is None:
            return None
        key = item.data(FILE_SORT_ROLE)
        if isinstance(key, int) and 0 <= key < len(STATE_KEYS):
            return STATE_KEYS[key]
        return None

    def _row_meta_from_cells(self, row, path):
        """Build metadata from the visible cells as a last-resort fallback."""

        name_item = self.table.item(row, FILE_COL_NAME)
        exists = (
            name_item is not None
            and name_item.checkState() == QtCore.Qt.CheckState.Checked
        )
        shapes_item = self.table.item(row, FILE_COL_SHAPES)
        shape_count = 0
        if shapes_item is not None:
            try:
                shape_count = int(shapes_item.text())
            except (TypeError, ValueError):
                shape_count = 0
        split = self._row_split(row)
        if split is None:
            split = SPLIT_NONE
        return FileMeta(
            exists,
            shape_count,
            split,
            self._import_times.get(path, 0.0),
            state=self._row_state(row) or STATE_UNLABELED,
        )

    def _meta_for_row(self, row, path):
        """Read row metadata from the dataset database or the row cache.

        JSON sidecars are never read (T29 Batch 3a).  Without a dataset
        repository the visible cells are the only remaining source, so the
        row keeps its current values instead of falling back to disk.
        """

        try:
            meta = self._db_file_meta(path)
        except Exception as error:  # noqa: BLE001 - fall back to visible cells
            logger.warning(
                "Failed to read row metadata from the dataset database: %s",
                error,
            )
            meta = None
        if meta is None:
            meta = self._row_meta_from_cells(row, path)
        return meta

    def _split_for_path(self, path, row=None):
        """Read the split of a row from the dataset database or the row cache.

        JSON sidecars are never read (T29 Batch 3a); without a repository the
        visible split cell (or ``none``) is returned.
        """

        repository = getattr(self.host, "dataset_repository", None)
        split = None
        if repository is not None:
            try:
                relative = self._db_relative_path(path)
                if relative:
                    image = repository.find_image(relative)
                    if image is not None:
                        split = image.get("split")
            except Exception as error:  # noqa: BLE001 - fall back to row cache
                logger.warning(
                    "Failed to read split from the dataset database: %s", error
                )
                split = None
        if split not in SPLIT_KEYS and row is not None:
            split = self._row_split(row)
        if split not in SPLIT_KEYS:
            split = SPLIT_NONE
        return split

    # ------------------------------------------------------------------
    # Row construction and refresh
    # ------------------------------------------------------------------
    def build_row_cells(self, file, label_file=None, meta=None):
        """Build the six cells of one file-table row.

        ``label_file`` is accepted only for legacy callers and ignored:
        metadata comes from the dataset database (or the row fallback), never
        from a JSON sidecar (T29 Batch 3a).
        """

        if meta is None:
            meta = self._db_meta_or_default(file)
        import_time = self._import_times.get(file)
        if import_time is None:
            import_time = meta.import_time or 0.0

        name_item = FileTableItem(file, sort_key=osp.basename(file).lower())
        name_item.setData(FILE_PATH_ROLE, file)
        name_item.setCheckState(
            QtCore.Qt.CheckState.Checked
            if meta.exists
            else QtCore.Qt.CheckState.Unchecked
        )
        # T29 Batch 3c removed the legacy image-level ``checked`` state: the
        # name cell carries only the path (``FILE_PATH_ROLE``) and the
        # "exists" check state, never a review status in ``UserRole`` or the
        # tooltip.  T32 ``asset.state`` is shown in its own state column.
        name_item.setToolTip(self._name_tooltip(file, meta))

        shapes_item = FileTableItem(
            str(meta.shape_count), sort_key=meta.shape_count
        )
        # The object count is a plain number now: the old review-status circle
        # was a leftover of the removed image-level ``checked`` indicator.
        shapes_item.setTextAlignment(
            QtCore.Qt.AlignmentFlag.AlignRight
            | QtCore.Qt.AlignmentFlag.AlignVCenter
        )

        time_item = FileTableItem(
            format_import_time(import_time), sort_key=import_time
        )

        inference_item = FileTableItem("—", sort_key="")

        split = meta.split if meta.split in SPLIT_KEYS else SPLIT_NONE
        split_item = FileTableItem(
            self.split_text(split), sort_key=SPLIT_KEYS.index(split)
        )

        state = normalize_state(meta.state)
        state_item = FileTableItem(
            self.state_text(state), sort_key=STATE_KEYS.index(state)
        )
        state_item.setToolTip(self._state_tooltip(meta))
        self._apply_state_color(state_item, state)
        cells = [
            name_item,
            shapes_item,
            time_item,
            inference_item,
            split_item,
            state_item,
        ]
        row_flags = (
            QtCore.Qt.ItemFlag.ItemIsEnabled
            | QtCore.Qt.ItemFlag.ItemIsSelectable
        )
        for cell in cells:
            cell.setFlags(row_flags)
        return cells

    def append_row(self, file, label_file=None):
        row = self.table.rowCount()
        self.table.insertRow(row)
        cells = self.build_row_cells(file, label_file)
        for column, item in enumerate(cells):
            self.table.setItem(row, column, item)
        self.fn_to_index[file] = row
        self._schedule_thumbnail_scan()
        self.invalidate_label_manager()
        return row

    def append_db_row(self, file, meta):
        """Append a row whose metadata came from the dataset database."""

        self._import_times[file] = meta.import_time
        row = self.table.rowCount()
        self.table.insertRow(row)
        cells = self.build_row_cells(file, meta=meta)
        for column, item in enumerate(cells):
            self.table.setItem(row, column, item)
        self.fn_to_index[file] = row
        self._schedule_thumbnail_scan()
        self.invalidate_label_manager()
        return row

    def invalidate_label_manager(self):
        """Let the label manager re-scan when the file list changes."""
        panel = getattr(self.host, "label_manager_widget", None)
        if panel is not None:
            panel.invalidate()

    def _apply_state_item(self, row, state):
        """Write ``state`` into the state column and its sort key."""

        state = normalize_state(state)
        state_item = self.table.item(row, FILE_COL_STATE)
        if state_item is None:
            return
        state_item.setText(self.state_text(state))
        state_item.setData(FILE_SORT_ROLE, STATE_KEYS.index(state))
        self._apply_state_color(state_item, state)
        # Keep the bottom-left review radios in step when the open image's
        # state changes through a file-list refresh (content save, batch
        # action, triage action...).
        path = self.path_at(row)
        current = getattr(self.host, "image_path", None) or getattr(
            self.host, "filename", None
        )
        if path and current and osp.normcase(
            osp.abspath(str(path))
        ) == osp.normcase(osp.abspath(str(current))):
            sync = getattr(self.host, "sync_review_controls", None)
            if callable(sync):
                sync()

    def apply_row_state(self, row, shape_count=None, state=None):
        """Update the object-count and triage-state cells for ``row``.

        ``shape_count``/``state`` may be passed when the caller already read
        the row metadata (``refresh_row``); otherwise the database (or the
        visible cells without a dataset) is read again so a state changed by
        the repository's content sync is reflected in the table.
        """

        path = self.path_at(row)
        if shape_count is None or state is None:
            meta = self._meta_for_row(row, path)
            if shape_count is None:
                shape_count = meta.shape_count
            if state is None:
                state = meta.state
        shapes_item = self.table.item(row, FILE_COL_SHAPES)
        if shapes_item is None:
            return
        shapes_item.setText(str(shape_count))
        shapes_item.setData(FILE_SORT_ROLE, shape_count)
        self._apply_state_item(row, state)

    def apply_inference_counts(self, counts_by_path):
        """Show evaluation prediction counts in the Inference column.

        ``counts_by_path`` maps absolute image paths to integer counts; rows
        absent from the mapping show the placeholder ``—``.  This only changes
        presentation; annotation counts and stored annotations are untouched.
        """

        counts = {
            osp.normcase(osp.abspath(str(path))): value
            for path, value in (counts_by_path or {}).items()
        }
        for row in range(self.table.rowCount()):
            path = self.path_at(row)
            item = self.table.item(row, FILE_COL_INFERENCE)
            if item is None:
                continue
            value = counts.get(osp.normcase(osp.abspath(path))) if path else None
            if value is None:
                item.setText("—")
                item.setData(FILE_SORT_ROLE, "")
            else:
                item.setText(str(int(value)))
                item.setData(FILE_SORT_ROLE, int(value))

    def clear_inference_counts(self):
        self.apply_inference_counts({})

    def refresh_row(self, row, shape_count=None):
        path = self.path_at(row)
        if not path:
            return
        meta = self._meta_for_row(row, path)
        name_item = self.table.item(row, FILE_COL_NAME)
        if name_item is not None:
            name_item.setCheckState(
                QtCore.Qt.CheckState.Checked
                if meta.exists
                else QtCore.Qt.CheckState.Unchecked
            )
            name_item.setToolTip(self._name_tooltip(path, meta))
        effective_count = (
            meta.shape_count if shape_count is None else shape_count
        )
        self.apply_row_state(row, effective_count, state=meta.state)
        state_item = self.table.item(row, FILE_COL_STATE)
        if state_item is not None:
            state_item.setToolTip(self._state_tooltip(meta))
        split_item = self.table.item(row, FILE_COL_SPLIT)
        if split_item is not None:
            split = meta.split if meta.split in SPLIT_KEYS else SPLIT_NONE
            split_item.setText(self.split_text(split))
            split_item.setData(FILE_SORT_ROLE, SPLIT_KEYS.index(split))
        time_item = self.table.item(row, FILE_COL_IMPORT_TIME)
        if time_item is not None:
            time_item.setText(format_import_time(meta.import_time))

    def rebuild_index(self):
        mapping = {}
        for row in range(self.table.rowCount()):
            item = self.table.item(row, FILE_COL_NAME)
            if item is None:
                continue
            path = item.data(FILE_PATH_ROLE)
            mapping[str(path if path else item.text())] = row
        self.fn_to_index = mapping

    # ------------------------------------------------------------------
    # Sorting and selection
    # ------------------------------------------------------------------
    def sort_by_column(self, column):
        if not 0 <= column < FILE_COLUMN_COUNT:
            return
        if self._sort_column == column:
            order = (
                QtCore.Qt.SortOrder.DescendingOrder
                if self._sort_order == QtCore.Qt.SortOrder.AscendingOrder
                else QtCore.Qt.SortOrder.AscendingOrder
            )
        else:
            order = QtCore.Qt.SortOrder.AscendingOrder
        self._sort_column = column
        self._sort_order = order
        self.sort(column, order)

    def sort(self, column, order):
        table = self.table
        rows = table.rowCount()
        if rows <= 1:
            return
        sortable = []
        for row in range(rows):
            item = table.item(row, column)
            key = item.data(FILE_SORT_ROLE) if item is not None else None
            if key is None:
                key = item.text() if item is not None else ""
            sortable.append((self.sort_key_value(key), row))
        sortable.sort(
            key=lambda pair: pair[0],
            reverse=order == QtCore.Qt.SortOrder.DescendingOrder,
        )
        order_rows = [row for _, row in sortable]
        table.blockSignals(True)
        try:
            taken = [
                [table.takeItem(row, col) for col in range(FILE_COLUMN_COUNT)]
                for row in range(rows)
            ]
            for new_row, old_row in enumerate(order_rows):
                for col, item in enumerate(taken[old_row]):
                    if item is not None:
                        table.setItem(new_row, col, item)
        finally:
            table.blockSignals(False)
        self.rebuild_index()
        table.horizontalHeader().setSortIndicator(column, order)
        self.sync_selection()
        self._thumbnail_rows.clear()
        self._schedule_thumbnail_scan()
        self.invalidate_label_manager()

    @staticmethod
    def sort_key_value(key):
        if isinstance(key, (int, float)) and not isinstance(key, bool):
            return (0, float(key), "")
        return (1, 0.0, str(key).lower())

    def reset_sort(self):
        self._sort_column = None
        self._sort_order = QtCore.Qt.SortOrder.AscendingOrder
        header = self.table.horizontalHeader()
        header.setSortIndicator(-1, QtCore.Qt.SortOrder.AscendingOrder)

    def sync_selection(self):
        row = self.row_of(str(self.host.filename))
        if row is None:
            return
        self.host._no_selection_slot = True
        try:
            self.table.setCurrentCell(row, FILE_COL_NAME)
        finally:
            self.host._no_selection_slot = False

    def context_target_rows(self, item):
        """Rows a context-menu command applies to.

        Right-clicking inside a multi-row selection keeps that selection as
        the command target; right-clicking any other row targets only that
        row, which mirrors how file managers behave.
        """
        selected = self.table.selected_rows()
        if item is not None:
            row = item.row()
            if len(selected) > 1 and row in selected:
                return sorted(selected)
            return [row]
        return sorted(selected)

    # ------------------------------------------------------------------
    # Thumbnails
    # ------------------------------------------------------------------
    def _schedule_thumbnail_scan(self):
        if self._show_thumbnails and not self._thumbnail_timer.isActive():
            self._thumbnail_timer.start(0)

    def request_visible_thumbnails(self):
        """Decode only thumbnails near the viewport, not every row.

        A 7000-row table used to enqueue 7000 thumbnail jobs during the first
        paint; that competed with the table construction and made reopening a
        dataset feel slow.  Scrolling extends the requested range lazily.
        """

        if not self._show_thumbnails:
            return
        rows = self.table.rowCount()
        if rows <= 0:
            return
        top = self.table.rowAt(0)
        bottom = self.table.rowAt(self.table.viewport().height())
        if top < 0:
            top = 0
        if bottom < 0:
            bottom = min(rows - 1, top + 40)
        start = max(0, top - 2)
        end = min(rows - 1, bottom + 3)
        for row in range(start, end + 1):
            if row in self._thumbnail_rows:
                continue
            path = self.path_at(row)
            if not path:
                continue
            self._thumbnail_rows.add(row)
            self.request_thumbnail(row, path)

    def request_thumbnail(self, row, path):
        if not self._show_thumbnails:
            return
        pixmap = self._thumbnail_loader.request(path)
        if pixmap is None:
            return
        item = self.table.item(row, FILE_COL_NAME)
        if item is not None:
            item.setIcon(QtGui.QIcon(pixmap))

    def on_thumbnail_ready(self, image_path, pixmap):
        if not self._show_thumbnails or pixmap is None or pixmap.isNull():
            return
        row = self.row_of(image_path)
        if row is None:
            return
        item = self.table.item(row, FILE_COL_NAME)
        if item is not None:
            item.setIcon(QtGui.QIcon(pixmap))

    def update_row_height(self):
        scale = getattr(self.host, "_ui_scale", 1.0) or 1.0
        base = (
            FILE_ROW_HEIGHT
            if self._show_thumbnails
            else FILE_ROW_HEIGHT_COMPACT
        )
        self.table.verticalHeader().setDefaultSectionSize(
            max(16, round(base * scale))
        )

    # ------------------------------------------------------------------
    # Column layout and persistence
    # ------------------------------------------------------------------
    def option(self, key, default=True):
        section = self.host._config.get("file_list")
        if not isinstance(section, dict):
            return default
        value = section.get(key, default)
        return default if value is None else bool(value)

    @staticmethod
    def default_column_width(column):
        if column == FILE_COL_NAME:
            return FILE_COL_NAME_WIDTH
        return FILE_COLUMN_WIDTHS.get(column, 80)

    def saved_column_widths(self):
        section = self.host._config.get("file_list")
        if not isinstance(section, dict):
            return {}
        widths = section.get("column_widths")
        if not isinstance(widths, dict):
            return {}
        cleaned = {}
        for column in range(FILE_COLUMN_COUNT):
            value = widths.get(str(column), widths.get(column))
            if isinstance(value, (int, float)) and value > 0:
                cleaned[column] = int(value)
        return cleaned

    def apply_config(self):
        for column, key in (
            (FILE_COL_IMPORT_TIME, "show_import_time"),
            (FILE_COL_INFERENCE, "show_inference"),
            (FILE_COL_SPLIT, "show_split"),
        ):
            self.table.setColumnHidden(
                column, not self.option(key, True)
            )
        saved_widths = self.saved_column_widths()
        self._applying_file_columns = True
        try:
            for column in range(FILE_COLUMN_COUNT):
                self.table.setColumnWidth(
                    column,
                    saved_widths.get(
                        column, self.default_column_width(column)
                    ),
                )
        finally:
            self._applying_file_columns = False
        if FILE_COL_NAME in saved_widths:
            self.table._auto_fill_name_column = False
        self.set_thumbnails_visible(
            self.option("show_thumbnails", True), persist=False
        )

    def on_column_resized(self, column, _old_size, new_size):
        if (
            self._applying_file_columns
            or self.table._adjusting_columns
            or new_size <= 0
        ):
            return
        if column == FILE_COL_NAME:
            # The user took manual control of the file column width.
            self.table._auto_fill_name_column = False
        else:
            self.table.fill_name_column()
        section = self.host._config.setdefault("file_list", {})
        if not isinstance(section, dict):
            return
        widths = section.get("column_widths")
        if not isinstance(widths, dict):
            widths = {}
            section["column_widths"] = widths
        widths[str(column)] = int(new_size)

    def set_column_visible(self, column, visible):
        if column == FILE_COL_NAME:
            return
        self.table.setColumnHidden(column, not visible)
        key = {
            FILE_COL_IMPORT_TIME: "show_import_time",
            FILE_COL_INFERENCE: "show_inference",
            FILE_COL_SPLIT: "show_split",
        }.get(column)
        if key:
            section = self.host._config.setdefault("file_list", {})
            if isinstance(section, dict):
                section[key] = bool(visible)

    def set_thumbnails_visible(self, visible, persist=True):
        self._show_thumbnails = bool(visible)
        self.table.setIconSize(
            QtCore.QSize(THUMBNAIL_SIZE, THUMBNAIL_SIZE)
            if self._show_thumbnails
            else QtCore.QSize(0, 0)
        )
        self.update_row_height()
        self._thumbnail_rows.clear()
        if self._show_thumbnails:
            self.request_visible_thumbnails()
        if persist:
            section = self.host._config.setdefault("file_list", {})
            if isinstance(section, dict):
                section["show_thumbnails"] = self._show_thumbnails

    # ------------------------------------------------------------------
    # Context menus
    # ------------------------------------------------------------------
    def pop_header_menu(self, point):
        header = self.table.horizontalHeader()
        menu = QtWidgets.QMenu(header)
        columns = (
            (FILE_COL_SHAPES, self.host.tr("Objects")),
            (FILE_COL_IMPORT_TIME, self.host.tr("Import Time")),
            (FILE_COL_INFERENCE, self.host.tr("Inference")),
            (FILE_COL_SPLIT, self.host.tr("Split")),
        )
        for column, title in columns:
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(column))
            action.setData(column)
        chosen = menu.exec(header.mapToGlobal(point))
        if chosen is not None:
            self.set_column_visible(chosen.data(), chosen.isChecked())

    def pop_context_menu(self, point):
        host = self.host
        repository = getattr(host, "dataset_repository", None)
        read_only = bool(getattr(host, "dataset_read_only", False))
        item = self.table.itemAt(point)
        menu = QtWidgets.QMenu(self.table)
        new_dataset_action = menu.addAction(
            utils.new_icon("folder-open", "svg"),
            host.tr("New Empty Dataset"),
        )
        import_images_action = menu.addAction(
            utils.new_icon("import-export", "svg"),
            host.tr("Import Images into Current Dataset"),
        )
        import_folder_action = menu.addAction(
            utils.new_icon("folder-open", "svg"),
            host.tr("Import Folder into Current Dataset"),
        )
        open_folder_action = menu.addAction(
            utils.new_icon("folder-open", "svg"),
            host.tr("Open New Folder (Switch Dataset)"),
        )
        new_dataset_action.setEnabled(not read_only)
        import_images_action.setEnabled(
            repository is not None and not read_only
        )
        import_folder_action.setEnabled(
            repository is not None and not read_only
        )

        targets = self.context_target_rows(item)
        paths = [self.path_at(row) for row in targets]
        paths = [path for path in paths if path]
        multi = len(paths) > 1
        inbox_active = False
        if repository is not None and getattr(host, "dataset_root", None):
            from anylabeling.services.dataset.inbox import is_inbox_path

            inbox_active = bool(is_inbox_path(host.dataset_root))
        split_actions = {}
        copy_name_action = None
        copy_path_action = None
        tags_action = None
        transfer_action = None
        move_action = None
        thumbnail_action = None
        remove_action = None
        trash_action = None
        triage_actions = {}
        training_history_action = None
        if targets:
            menu.addSeparator()
            copy_name_action = menu.addAction(
                utils.new_icon("copy", "svg"),
                host.tr("Copy File Names")
                if multi
                else host.tr("Copy File Name"),
            )
            copy_path_action = menu.addAction(
                utils.new_icon("copy", "svg"),
                host.tr("Copy File Paths")
                if multi
                else host.tr("Copy File Path"),
            )
            thumbnail_action = menu.addAction(
                host.tr("Hide Thumbnails")
                if self._show_thumbnails
                else host.tr("Show Thumbnails")
            )
            menu.addSeparator()
            split_menu = menu.addMenu(host.tr("Split"))
            split_menu.setEnabled(not read_only)
            split_group = QtGui.QActionGroup(split_menu)
            split_group.setExclusive(True)
            splits = {
                self._split_for_path(path, self.row_of(path))
                for path in paths
            }
            current_split = splits.pop() if len(splits) == 1 else None
            for split_key in ("train", "val", "test", SPLIT_NONE):
                split_action = split_menu.addAction(
                    self.split_text(split_key)
                )
                split_action.setCheckable(True)
                split_action.setChecked(split_key == current_split)
                split_action.setData(split_key)
                split_group.addAction(split_action)
                split_actions[split_action] = split_key

            tags_action = menu.addAction(
                utils.new_icon("tag", "svg"), host.tr("Set Tags…")
            )
            tags_action.setEnabled(not read_only)
            if repository is not None:
                triage_menu = menu.addMenu(host.tr("Triage"))
                triage_menu.setEnabled(not read_only)
                allowed_triage = self._allowed_triage_actions(targets)
                for key, text, tip in (
                    (
                        "submit",
                        host.tr("Submit for Review"),
                        host.tr(
                            "Move the selected images to review"
                        ),
                    ),
                    (
                        "approve",
                        host.tr("Approve and Finalize"),
                        host.tr(
                            "Approve the selected images as finalized"
                        ),
                    ),
                    (
                        "reject",
                        host.tr("Reject"),
                        host.tr("Reject the selected images"),
                    ),
                    (
                        "reopen",
                        host.tr("Return to Labeling"),
                        host.tr(
                            "Return the selected images to labeling"
                        ),
                    ),
                ):
                    triage_action = triage_menu.addAction(text)
                    triage_action.setToolTip(tip)
                    triage_action.setEnabled(
                        key in allowed_triage and not read_only
                    )
                    triage_actions[triage_action] = key
            # T33 read-only training lineage for the selected image(s).
            training_history_action = menu.addAction(
                utils.new_icon("list-checks", "svg"),
                host.tr("Training History…"),
            )
            if inbox_active:
                transfer_action = menu.addAction(
                    utils.new_icon("folder-tree", "svg"),
                    host.tr("Transfer to Project Dataset…"),
                )
                transfer_action.setEnabled(not read_only)
            menu.addSeparator()
            move_action = menu.addAction(
                utils.new_icon("folder-tree", "svg"),
                host.tr("Move to Folder…"),
            )
            move_action.setEnabled(not read_only)
            remove_action = menu.addAction(
                (
                    host.tr("Move %d Files to Recycle Bin") % len(paths)
                    if multi
                    else host.tr("Move to Recycle Bin")
                )
                if repository is not None
                else (
                    host.tr("Remove %d Files from List") % len(paths)
                    if multi
                    else host.tr("Remove from List")
                )
            )
            remove_action.setEnabled(not read_only)
            if repository is not None:
                trash_action = menu.addAction(host.tr("Open Recycle Bin"))
                trash_action.setEnabled(not read_only)
        elif repository is not None:
            menu.addSeparator()
            trash_action = menu.addAction(host.tr("Open Recycle Bin"))
            trash_action.setEnabled(not read_only)

        chosen = menu.exec(self.table.viewport().mapToGlobal(point))
        if chosen is None:
            return
        if chosen is new_dataset_action:
            host.new_empty_dataset_dialog()
            return
        if chosen is import_images_action:
            host.import_images_dialog()
            return
        if chosen is import_folder_action:
            host.import_folder_to_dataset_dialog()
            return
        if chosen is open_folder_action:
            host.open_folder_dialog()
            return
        if trash_action is not None and chosen is trash_action:
            host.show_trash_dialog()
            return
        if not targets:
            return
        if transfer_action is not None and chosen is transfer_action:
            host.transfer_inbox_images(paths)
            return
        if chosen in triage_actions:
            host.apply_triage_action(triage_actions[chosen], paths)
            return
        if chosen is training_history_action:
            host.show_training_lineage(
                self._training_history_path(paths)
            )
            return
        if chosen is copy_name_action:
            host.copy_file_path(
                "\n".join(osp.basename(path) for path in paths)
            )
        elif chosen is copy_path_action:
            host.copy_file_path("\n".join(paths))
        elif chosen is tags_action:
            self.set_tags_rows(targets)
        elif chosen is move_action:
            self.move_rows_to_folder(targets)
        elif chosen is thumbnail_action:
            self.set_thumbnails_visible(not self._show_thumbnails)
        elif chosen is remove_action:
            if repository is not None:
                self.trash_rows(targets)
            else:
                self.remove_rows(targets)
        elif chosen in split_actions:
            self.set_split_rows(targets, split_actions[chosen])

    def _allowed_triage_actions(self, rows):
        """Triage actions offered for ``rows`` (fork.128 direct selection).

        The review radios and Triage actions choose the result state directly
        from any current state, so every action is available whenever there
        is at least one target row.  Per-row applicability (same state or a
        path outside the dataset) is resolved when the action executes.
        """

        if not rows:
            return set()
        return {"submit", "approve", "reject", "reopen"}

    def _training_history_path(self, paths):
        """Image the ``Training History…`` entry asks about.

        The currently open image wins when it is one of the target rows;
        otherwise the first selected row is used (multi-selection).
        """

        paths = [str(path) for path in paths or () if path]
        if not paths:
            return ""
        current = getattr(self.host, "image_path", None) or getattr(
            self.host, "filename", None
        )
        if current:
            current_key = osp.normcase(osp.abspath(str(current)))
            for path in paths:
                if osp.normcase(osp.abspath(path)) == current_key:
                    return path
        return paths[0]

    # ------------------------------------------------------------------
    # Row mutations
    # ------------------------------------------------------------------
    def _read_only_blocked(self):
        """Return True when this window is viewing the dataset read-only."""

        if getattr(self.host, "dataset_read_only", False):
            self.host.status(
                self.host.tr("Read-only window: take over editing first.")
            )
            return True
        return False

    def set_split(self, row, split):
        self.set_split_rows([row], split)

    def _apply_split_item(self, row, split):
        item = self.table.item(row, FILE_COL_SPLIT)
        if item is None:
            return
        item.setText(self.split_text(split))
        item.setData(FILE_SORT_ROLE, SPLIT_KEYS.index(split))

    def set_split_rows(self, rows, split):
        """Store ``split`` for every row; one status message for the batch."""
        host = self.host
        if self._read_only_blocked():
            return
        targets = [
            row
            for row in dict.fromkeys(rows)
            if 0 <= row < self.table.rowCount()
        ]
        if not targets:
            return
        repository = getattr(host, "dataset_repository", None)
        root = getattr(host, "dataset_root", None)
        updated = 0
        failed = []
        for row in targets:
            file_path = self.path_at(row)
            if not file_path:
                continue
            relative = None
            if repository is not None and root:
                relative = osp.relpath(file_path, root).replace("\\", "/")
            image = (
                repository.find_image(relative)
                if repository is not None and relative
                else None
            )
            if image is not None and repository.set_split(image["id"], split):
                self._apply_split_item(row, split)
                if (
                    host.image_path
                    and osp.normcase(osp.abspath(file_path))
                    == osp.normcase(osp.abspath(host.image_path))
                ):
                    host.other_data["split"] = split
                updated += 1
            else:
                failed.append(file_path)
        host._refresh_statistics_if_visible()
        if failed:
            host.status(
                host.tr("Failed to update split for %s")
                % ", ".join(osp.basename(path) for path in failed)
            )
            return
        if updated == 1:
            host.status(
                host.tr("Split of %s set to %s")
                % (
                    osp.basename(self.path_at(targets[0])),
                    self.split_text(split),
                )
            )
            return
        host.status(
            host.tr("Split of %d files set to %s")
            % (updated, self.split_text(split))
        )

    def set_tags_rows(self, rows):
        """Apply one image-tag list to every row ("Set Tags…" menu entry).

        Image tags are content under the attribution contract, so the write
        needs a logged-in operator; the dialog lets the user add tags to the
        existing list or replace it.  Unchanged images are skipped.
        """
        if self._read_only_blocked():
            return
        targets = [
            row
            for row in dict.fromkeys(rows)
            if 0 <= row < self.table.rowCount()
        ]
        paths = [self.path_at(row) for row in targets]
        paths = [path for path in paths if path]
        if not paths:
            return
        self._set_tags_for_paths(paths)

    def set_tags_paths(self, paths, heading=""):
        """Apply one image-tag list to arbitrary image paths.

        Used after a folder import so the batch covers exactly the newly
        imported rows, even when the current search hides some of them.
        """

        if self._read_only_blocked():
            return
        unique = []
        for path in paths or ():
            if not path:
                continue
            value = str(path)
            if value not in unique:
                unique.append(value)
        if unique:
            self._set_tags_for_paths(unique, heading=heading)

    def _set_tags_for_paths(self, paths, heading=""):
        host = self.host
        ensure_operator = getattr(host, "_ensure_operator", None)
        if ensure_operator is not None and not ensure_operator():
            return
        refresh_tags = getattr(host, "_refresh_tag_library", None)
        if refresh_tags is not None:
            refresh_tags()
        library_tags = [
            tag
            for tag, _count in (
                getattr(host, "_tag_library_entries", None) or []
            )
        ]
        if heading:
            dialog = BatchTagsDialog(
                len(paths), library_tags, host, heading=heading
            )
        else:
            dialog = BatchTagsDialog(len(paths), library_tags, host)
        if (
            dialog.exec()
            != QtWidgets.QDialog.DialogCode.Accepted
        ):
            return
        mode = dialog.mode()
        tags = dialog.tags()
        old_tags = dialog.old_tags()
        if mode == MODE_DELETE_ALL:
            answer = QtWidgets.QMessageBox.question(
                host,
                host.tr("Batch Set Image Tags"),
                host.tr("Delete all image tags from %d files?")
                % len(paths),
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        elif mode == MODE_REPLACE and not old_tags:
            return
        service = getattr(host, "operator_service", None)
        session = getattr(service, "session", None)
        author = (
            session.operator_name
            if session is not None and session.is_logged_in
            else ""
        )
        result = apply_image_tags(
            paths,
            tags,
            mode=mode,
            old_tags=old_tags,
            repository=getattr(host, "dataset_repository", None),
            dataset_root=getattr(host, "dataset_root", None),
            author=author or None,
            modified_at=format_timestamp(),
        )
        self._sync_open_image_tags(result)
        # Adding/removing tags is an annotation content change: the repository
        # moves the image to ``labeling``, so re-read the state column of the
        # rows that were actually written (batch operations keep the state
        # column in sync with the database, not just the open image).
        self.refresh_state_rows(result.updated)
        if result.failed:
            host.status(
                host.tr("Failed to update tags for %d files")
                % len(result.failed)
            )
        elif result.updated:
            host.status(
                host.tr("Tags updated for %d files")
                % len(result.updated)
            )
        else:
            host.status(
                host.tr("Tags unchanged for %d files")
                % len(result.unchanged)
            )
        notify_tags = getattr(host, "_on_batch_tags_persisted", None)
        if notify_tags is not None:
            notify_tags(result.tags_by_path)

    def _sync_open_image_tags(self, result):
        """Refresh the open image when the batch included it."""
        host = self.host
        image_path = getattr(host, "image_path", None)
        if not image_path or not result.tags_by_path:
            return
        current = osp.normcase(osp.abspath(str(image_path)))
        for path, tags in result.tags_by_path.items():
            if osp.normcase(osp.abspath(path)) != current:
                continue
            host.other_data[IMAGE_TAGS_FIELD] = list(tags)
            widget = getattr(host, "image_tags_widget", None)
            if widget is not None:
                widget.set_tags(tags)
            return

    def refresh_state_rows(self, paths):
        """Re-read the state column of rows after a content write."""

        for path in paths or ():
            row = self.row_of(str(path))
            if row is not None:
                self.refresh_row(row)

    def trash_rows(self, rows, confirm=True):
        """Move dataset rows to the recycle bin (file list context menu)."""

        host = self.host
        if self._read_only_blocked():
            return
        repository = getattr(host, "dataset_repository", None)
        if repository is None:
            return self.remove_rows(rows, confirm=confirm)
        targets = sorted(
            {row for row in rows if 0 <= row < self.table.rowCount()}
        )
        paths = [self.path_at(row) for row in targets]
        paths = [path for path in paths if path]
        if not paths:
            return
        if confirm:
            if len(paths) == 1:
                question = host.tr(
                    'Move "%s" to the Recycle Bin?\n'
                    "The image and its annotation are moved to the dataset "
                    "recycle bin and can be restored."
                ) % osp.basename(paths[0])
            else:
                question = host.tr(
                    "Move %d files to the Recycle Bin?\n"
                    "The images and their annotations are moved to the "
                    "dataset recycle bin and can be restored."
                ) % len(paths)
            answer = QtWidgets.QMessageBox.question(
                host,
                host.tr("Move to Recycle Bin"),
                question,
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        move = getattr(host, "move_images_to_trash", None)
        if move is None:
            return
        moved, errors = move(paths)
        if errors:
            host.error_message(
                host.tr("Recycle Bin"),
                "\n".join(str(error) for error in errors),
            )
        if not moved:
            host.status(host.tr("No images were moved to the recycle bin."))

    def delete_selected_rows(self):
        """T26/fork.130: Delete with the file table focused -> recycle bin.

        Only the selected rows are targeted.  No dataset (legacy list) or no
        selection reports a status message and never touches disk files.
        """

        host = self.host
        if self._read_only_blocked():
            return
        repository = getattr(host, "dataset_repository", None)
        if repository is None:
            host.status(
                host.tr(
                    "Open a dataset before moving images to the recycle bin."
                )
            )
            return
        rows = sorted(self.table.selected_rows())
        if not rows:
            host.status(
                host.tr(
                    "Select one or more images to move to the recycle bin."
                )
            )
            return
        self.trash_rows(rows, confirm=True)

    def remove_row(self, row):
        self.remove_rows([row])

    def remove_rows(self, rows, confirm=True, advance=True):
        """Remove rows from the list (images and JSON files stay on disk)."""
        host = self.host
        if self._read_only_blocked():
            return
        targets = sorted(
            {row for row in rows if 0 <= row < self.table.rowCount()}
        )
        if not targets:
            return
        paths = [self.path_at(row) for row in targets]
        paths = [path for path in paths if path]
        if confirm:
            if len(paths) == 1:
                question = host.tr(
                    'Remove "%s" from the file list?\n'
                    "The image file and its annotation file will NOT be "
                    "deleted."
                ) % osp.basename(paths[0])
            else:
                question = host.tr(
                    "Remove %d files from the file list?\n"
                    "The image files and their annotation files "
                    "will NOT be deleted."
                ) % len(paths)
            answer = QtWidgets.QMessageBox.question(
                host,
                host.tr("Remove File"),
                question,
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        was_current = str(host.filename) in {str(path) for path in paths}
        first_row = targets[0]
        self.table.blockSignals(True)
        try:
            for row in reversed(targets):
                self.table.removeRow(row)
        finally:
            self.table.blockSignals(False)
        self.rebuild_index()
        if was_current:
            if advance and self.table.count() > 0:
                next_row = min(first_row, self.table.count() - 1)
                host.filename = None
                self.table.setCurrentCell(next_row, FILE_COL_NAME)
                next_path = self.path_at(next_row)
                if next_path:
                    host.load_file(next_path)
            else:
                host.filename = None
        elif str(host.filename) in self.fn_to_index:
            self.sync_selection()
        host.update_browse_actions()
        host._refresh_statistics_if_visible()
        self.invalidate_label_manager()
        invalidate_tags = getattr(host, "_invalidate_tag_library", None)
        if invalidate_tags is not None:
            invalidate_tags()

    def move_rows_to_folder(self, rows):
        """Move selected images and sidecars inside the dataset root."""
        host = self.host
        if self._read_only_blocked():
            return
        targets = sorted(
            {row for row in rows if 0 <= row < self.table.rowCount()}
        )
        if not targets:
            return
        paths = [self.path_at(row) for row in targets]
        paths = [path for path in paths if path]
        if not paths:
            return
        if str(host.filename) in paths:
            may_continue = getattr(host, "may_continue", None)
            if may_continue is not None and not may_continue():
                return
        ensure_operator = getattr(host, "_ensure_operator", None)
        if ensure_operator is not None and not ensure_operator():
            return
        destination = choose_directory(
            host,
            host.tr("Move to Folder"),
            osp.dirname(paths[0]),
            QtWidgets.QFileDialog.Option.ShowDirsOnly,
        )
        if not destination:
            return
        destination = osp.abspath(destination)
        root = getattr(host, "dataset_root", None) or getattr(
            host, "last_open_dir", None
        )
        if root:
            root = osp.abspath(root)

        def inside_dataset(path):
            if not root:
                return True
            try:
                return osp.commonpath([root, osp.abspath(path)]) == root
            except ValueError:
                return False

        keep_flags = {
            path: inside_dataset(destination) for path in paths
        }
        leaving = [path for path, keep in keep_flags.items() if not keep]
        if leaving:
            answer = QtWidgets.QMessageBox.question(
                host,
                host.tr("Move out of Dataset"),
                host.tr(
                    "%d file(s) will leave the dataset and be removed "
                    "from the current list. Continue?"
                )
                % len(leaving),
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return

        moved = 0
        left = 0
        failed = []
        current_removed = str(host.filename) in leaving
        for row, path in reversed(list(zip(targets, paths))):
            try:
                keep = keep_flags[path]
                self._move_one_file(
                    row, path, destination, keep_in_dataset=keep
                )
                moved += 1
                if not keep:
                    left += 1
            except Exception as error:  # noqa: BLE001 - per-file report
                logger.error("Failed to move %s: %s", path, error)
                failed.append(osp.basename(path))
        if current_removed and self.table.rowCount() > 0:
            host.filename = None
            self.table.setCurrentCell(0, FILE_COL_NAME)
            first_path = self.path_at(0)
            if first_path:
                host.load_file(first_path)
        if failed:
            host.status(
                host.tr("Failed to move: %s") % ", ".join(failed[:3])
            )
        elif moved:
            message = host.tr("Moved %d files") % moved
            if left:
                message += " " + host.tr(
                    "(%d moved out of the dataset)"
                ) % left
            host.status(message)

    def _move_one_file(
        self, row, path, destination, keep_in_dataset=True
    ):
        host = self.host
        new_path = osp.join(destination, osp.basename(path))
        if osp.normcase(osp.abspath(path)) == osp.normcase(
            osp.abspath(new_path)
        ):
            return
        if osp.exists(new_path):
            raise FileExistsError(new_path)
        old_label = self.label_file_for(path)
        new_label = self.label_file_for(new_path)
        if (
            old_label != new_label
            and osp.exists(old_label)
            and osp.exists(new_label)
        ):
            raise FileExistsError(new_label)
        shutil.move(path, new_path)
        label_moved = False
        try:
            if old_label != new_label and osp.exists(old_label):
                shutil.move(old_label, new_label)
                label_moved = True
            repository = getattr(host, "dataset_repository", None)
            root = getattr(host, "dataset_root", None)
            if repository is not None and root:
                old_rel = osp.relpath(
                    path, root
                ).replace(os.sep, "/")
                image = repository.find_image(old_rel)
                if image is None:
                    raise FileNotFoundError(old_rel)
                if keep_in_dataset:
                    new_rel = osp.relpath(
                        new_path, root
                    ).replace(os.sep, "/")
                    repository.move_image(image["id"], new_rel)
                else:
                    repository.delete_image(image["id"])
        except Exception:
            if label_moved:
                shutil.move(new_label, old_label)
            shutil.move(new_path, path)
            raise
        if keep_in_dataset:
            self._update_row_path(row, path, new_path)
        else:
            self.remove_rows([row], confirm=False, advance=False)

    def _update_row_path(self, row, old_path, new_path):
        host = self.host
        item = self.table.item(row, FILE_COL_NAME)
        if item is not None:
            item.setText(new_path)
            item.setData(FILE_PATH_ROLE, new_path)
            item.setToolTip(new_path)
        if self.fn_to_index.get(old_path) == row:
            self.fn_to_index.pop(old_path, None)
            self.fn_to_index[new_path] = row
        if old_path in self._import_times:
            self._import_times[new_path] = self._import_times.pop(old_path)
        if str(host.filename) == str(old_path):
            host.filename = None
            host.image_path = new_path
            host.load_file(new_path)
        invalidate_tags = getattr(host, "_invalidate_tag_library", None)
        if invalidate_tags is not None:
            invalidate_tags()
        self._thumbnail_loader.clear()
        self._schedule_thumbnail_scan()

    def remove_missing_path(self, path):
        """Remove a file whose image is gone, without a second prompt."""
        host = self.host
        if self._read_only_blocked():
            return
        path = str(path)
        row = self.fn_to_index.get(path)
        if row is None:
            return
        repository = getattr(host, "dataset_repository", None)
        root = getattr(host, "dataset_root", None)
        if repository is not None and root:
            relative = osp.relpath(path, root).replace(os.sep, "/")
            image = repository.find_image(relative)
            if image is not None:
                try:
                    repository.delete_image(image["id"])
                except Exception:  # noqa: BLE001 - keep the list usable
                    logger.exception("failed to remove missing image from DB")
        next_row = min(row, self.table.rowCount() - 2)
        self.remove_rows([row], confirm=False, advance=False)
        if self.table.rowCount() > 0:
            next_row = max(0, min(next_row, self.table.rowCount() - 1))
            host.filename = None
            self.table.setCurrentCell(next_row, FILE_COL_NAME)
            next_path = self.path_at(next_row)
            if next_path:
                host.load_file(next_path)
        else:
            host.filename = None
            host.update_browse_actions()

    def skip_missing_path(self, path):
        """Leave the row in place and select the next file."""
        host = self.host
        row = self.fn_to_index.get(str(path))
        if row is None or self.table.rowCount() <= 1:
            host.filename = None
            host.update_browse_actions()
            return
        next_row = (row + 1) % self.table.rowCount()
        host.filename = None
        self.table.setCurrentCell(next_row, FILE_COL_NAME)
        next_path = self.path_at(next_row)
        if next_path:
            host.load_file(next_path)

    def clear(self):
        self.table.blockSignals(True)
        try:
            self.table.clearContents()
            self.table.setRowCount(0)
        finally:
            self.table.blockSignals(False)
        self.fn_to_index.clear()
        self._import_times = {}
        self._thumbnail_rows.clear()
        self._thumbnail_timer.stop()
        self.reset_sort()
        self._thumbnail_loader.clear()
        self.invalidate_label_manager()
        invalidate_tags = getattr(self.host, "_invalidate_tag_library", None)
        if invalidate_tags is not None:
            invalidate_tags()
