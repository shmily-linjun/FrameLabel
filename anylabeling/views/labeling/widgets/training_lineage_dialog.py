"""Read-only training lineage viewer (T33).

The dialog answers two questions from the platform database:

* which training runs included a given image (the image does not have to be
  part of the currently open dataset), and
* which images a recorded training run used.

It is strictly read-only: every query goes through the read-only helpers of
:mod:`anylabeling.services.training.lineage`, which never create, migrate or
write the platform database.  The dialog offers no delete/cleanup action and
never touches annotations, JSON sidecars or the dataset database.  The
service module is imported lazily so opening the dialog stays cheap and the
queries can be replaced by a stand-in service in tests.
"""

from __future__ import annotations

import os.path as osp

from PyQt6 import QtCore, QtWidgets

from anylabeling.views.file_dialogs import choose_open_file

from ..utils.style import (
    get_cancel_btn_style,
    get_export_option_style,
    get_ok_btn_style,
)

#: At most this many runs are listed on the "Recent Runs" tab.
MAX_RECENT_RUNS = 50
#: At most this many images are listed for one run.
MAX_RUN_IMAGES = 200
#: Characters shown for run ids and content hashes; the full value is kept in
#: the cell tooltip.
SHORT_RUN_ID = 12
SHORT_SHA = 12
EMPTY = "—"


def _lineage_service():
    """Return the read-only lineage service module (lazy import)."""

    from anylabeling.services.training import lineage

    return lineage


class TrainingLineageDialog(QtWidgets.QDialog):
    """Read-only "which run used this image / which images did this run?"."""

    def __init__(
        self,
        parent=None,
        *,
        image_path="",
        platform_db_path=None,
    ):
        super().__init__(parent)
        self._platform_db_path = (
            str(platform_db_path) if platform_db_path else None
        )
        self._initial_image_path = str(image_path or "").strip()
        self._queried_path = ""
        self._image_rows = []
        self._run_rows = []
        self._run_image_rows = []
        self._run_image_total = 0
        self._selected_run = None
        self._selected_run_uuid = ""

        self.setWindowTitle(self.tr("Training Lineage"))
        self.setModal(False)
        self.setMinimumSize(900, 600)
        self.resize(1000, 660)
        self.setStyleSheet(get_export_option_style())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        self.tabs = QtWidgets.QTabWidget(self)
        self.tabs.addTab(self._build_image_tab(), self.tr("By Image"))
        self.tabs.addTab(self._build_runs_tab(), self.tr("Recent Runs"))
        self.tabs.setCurrentIndex(0 if self._initial_image_path else 1)
        layout.addWidget(self.tabs, 1)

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

    # -- construction ------------------------------------------------------
    def _build_image_tab(self):
        tab = QtWidgets.QWidget(self)
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.image_intro_label = QtWidgets.QLabel(
            self.tr(
                "Check whether an image was used in a training run. The image "
                "does not have to be part of the current dataset."
            ),
            tab,
        )
        self.image_intro_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.image_intro_label.setWordWrap(True)
        layout.addWidget(self.image_intro_label)

        path_row = QtWidgets.QHBoxLayout()
        path_row.setSpacing(8)
        self.image_path_edit = QtWidgets.QLineEdit(tab)
        self.image_path_edit.setPlaceholderText(self.tr("Image path"))
        self.image_path_edit.setText(self._initial_image_path)
        self.image_path_edit.setClearButtonEnabled(True)
        self.image_path_edit.returnPressed.connect(self._on_check_clicked)
        self.browse_button = QtWidgets.QPushButton(
            self.tr("Browse…"), tab
        )
        self.browse_button.setStyleSheet(get_cancel_btn_style())
        self.browse_button.clicked.connect(self._on_browse)
        self.query_button = QtWidgets.QPushButton(self.tr("Check"), tab)
        self.query_button.setStyleSheet(get_cancel_btn_style())
        self.query_button.clicked.connect(self._on_check_clicked)
        path_row.addWidget(self.image_path_edit, 1)
        path_row.addWidget(self.browse_button)
        path_row.addWidget(self.query_button)
        layout.addLayout(path_row)

        self.image_status_label = QtWidgets.QLabel(tab)
        self.image_status_label.setTextFormat(
            QtCore.Qt.TextFormat.PlainText
        )
        self.image_status_label.setWordWrap(True)
        self.image_status_label.setStyleSheet(
            f"color: {self._theme_text_secondary()};"
        )
        layout.addWidget(self.image_status_label)

        self.image_error_label = QtWidgets.QLabel(tab)
        self.image_error_label.setTextFormat(
            QtCore.Qt.TextFormat.PlainText
        )
        self.image_error_label.setWordWrap(True)
        self.image_error_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.image_error_label.setStyleSheet("color: #c0392b;")
        self.image_error_label.setVisible(False)
        layout.addWidget(self.image_error_label)

        self.image_table = QtWidgets.QTableWidget(tab)
        self._setup_table(
            self.image_table,
            [
                self.tr("Model"),
                self.tr("Run"),
                self.tr("Framework"),
                self.tr("Status"),
                self.tr("Started"),
                self.tr("Split"),
                self.tr("Content"),
                self.tr("Dataset"),
            ],
        )
        for column, width in (
            (0, 150),
            (1, 130),
            (2, 100),
            (3, 90),
            (4, 150),
            (5, 80),
            (6, 190),
        ):
            self.image_table.setColumnWidth(column, width)
        self.image_table.setVisible(False)
        layout.addWidget(self.image_table, 1)
        return tab

    def _build_runs_tab(self):
        tab = QtWidgets.QWidget(self)
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.runs_intro_label = QtWidgets.QLabel(
            self.tr(
                "The most recent training runs recorded on this machine "
                "(newest first)."
            ),
            tab,
        )
        self.runs_intro_label.setTextFormat(
            QtCore.Qt.TextFormat.PlainText
        )
        self.runs_intro_label.setWordWrap(True)
        layout.addWidget(self.runs_intro_label)

        self.runs_status_label = QtWidgets.QLabel(tab)
        self.runs_status_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.runs_status_label.setWordWrap(True)
        self.runs_status_label.setStyleSheet(
            f"color: {self._theme_text_secondary()};"
        )
        layout.addWidget(self.runs_status_label)

        self.runs_error_label = QtWidgets.QLabel(tab)
        self.runs_error_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.runs_error_label.setWordWrap(True)
        self.runs_error_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.runs_error_label.setStyleSheet("color: #c0392b;")
        self.runs_error_label.setVisible(False)
        layout.addWidget(self.runs_error_label)

        self.runs_table = QtWidgets.QTableWidget(tab)
        self._setup_table(
            self.runs_table,
            [
                self.tr("Run"),
                self.tr("Model"),
                self.tr("Framework"),
                self.tr("Status"),
                self.tr("Images"),
                self.tr("Started"),
                self.tr("Dataset"),
            ],
        )
        for column, width in (
            (0, 130),
            (1, 150),
            (2, 100),
            (3, 90),
            (4, 70),
            (5, 150),
        ):
            self.runs_table.setColumnWidth(column, width)
        self.runs_table.setVisible(False)
        self.runs_table.itemSelectionChanged.connect(
            self._on_run_selection_changed
        )
        layout.addWidget(self.runs_table, 2)

        self.run_images_label = QtWidgets.QLabel(tab)
        self.run_images_label.setTextFormat(
            QtCore.Qt.TextFormat.PlainText
        )
        self.run_images_label.setWordWrap(True)
        layout.addWidget(self.run_images_label)

        self.run_images_showing_label = QtWidgets.QLabel(tab)
        self.run_images_showing_label.setTextFormat(
            QtCore.Qt.TextFormat.PlainText
        )
        self.run_images_showing_label.setWordWrap(True)
        self.run_images_showing_label.setStyleSheet(
            f"color: {self._theme_text_secondary()};"
        )
        self.run_images_showing_label.setVisible(False)
        layout.addWidget(self.run_images_showing_label)

        self.run_images_error_label = QtWidgets.QLabel(tab)
        self.run_images_error_label.setTextFormat(
            QtCore.Qt.TextFormat.PlainText
        )
        self.run_images_error_label.setWordWrap(True)
        self.run_images_error_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.run_images_error_label.setStyleSheet("color: #c0392b;")
        self.run_images_error_label.setVisible(False)
        layout.addWidget(self.run_images_error_label)

        self.run_images_table = QtWidgets.QTableWidget(tab)
        self._setup_table(
            self.run_images_table,
            [
                self.tr("Image"),
                self.tr("Split"),
                self.tr("SHA-256"),
                self.tr("Source path"),
            ],
        )
        self.run_images_table.setColumnWidth(0, 190)
        self.run_images_table.setColumnWidth(1, 80)
        self.run_images_table.setColumnWidth(2, 130)
        self.run_images_table.setVisible(False)
        layout.addWidget(self.run_images_table, 2)
        return tab

    def _setup_table(self, table, headers):
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        for column in range(len(headers)):
            header.setSectionResizeMode(
                column, QtWidgets.QHeaderView.ResizeMode.Interactive
            )

    def _cell(self, value, tooltip=""):
        item = QtWidgets.QTableWidgetItem(str(value))
        tip = str(tooltip or "").strip()
        if tip:
            item.setToolTip(tip)
        item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
        return item

    # -- formatting helpers ------------------------------------------------
    @staticmethod
    def _theme_text_secondary():
        from ..utils.theme import get_theme

        return get_theme()["text_secondary"]

    @staticmethod
    def _text(value):
        return str(value or "").strip()

    @staticmethod
    def _short(value, length):
        text = str(value or "").strip()
        return text[:length] if text else EMPTY

    @staticmethod
    def _format_time(value):
        text = str(value or "").strip()
        if not text:
            return EMPTY
        text = text.replace("T", " ").rstrip("Z")
        return text[:19] or EMPTY

    def _model_label(self, run):
        name = self._text(run.get("model_name"))
        if name:
            return name
        for key in ("model_path", "exported_model_path", "model_config_path"):
            path = self._text(run.get(key))
            if path:
                base = osp.basename(path.rstrip("\\/"))
                if base:
                    return base
        return EMPTY

    def _model_tooltip(self, run):
        parts = []
        for key in ("model_path", "exported_model_path", "model_config_path"):
            value = self._text(run.get(key))
            if value and value not in parts:
                parts.append(value)
        return "\n".join(parts)

    def _dataset_label(self, run):
        root = self._text(run.get("dataset_root"))
        if root:
            base = osp.basename(root.rstrip("\\/"))
            if base:
                return base
        data_yaml = self._text(run.get("data_yaml"))
        if data_yaml:
            base = osp.basename(data_yaml.rstrip("\\/"))
            if base:
                return base
        dataset_uuid = self._text(run.get("dataset_uuid"))
        if dataset_uuid:
            return dataset_uuid[:SHORT_RUN_ID]
        return self._text(run.get("dataset_mode")) or EMPTY

    def _dataset_tooltip(self, run):
        parts = []
        for key in ("dataset_root", "data_yaml", "dataset_uuid"):
            value = self._text(run.get(key))
            if value and value not in parts:
                parts.append(value)
        return "\n".join(parts)

    def _status_text(self, status):
        value = self._text(status)
        key = value.lower()
        if not key:
            return EMPTY
        if key == "running":
            return self.tr("Running")
        if key == "completed":
            return self.tr("Completed")
        if key == "failed":
            return self.tr("Failed")
        if key == "stopped":
            return self.tr("Stopped")
        return value

    def _split_text(self, split):
        value = self._text(split)
        key = value.lower()
        if not key:
            return EMPTY
        if key == "train":
            return self.tr("Train")
        if key == "val":
            return self.tr("Val")
        if key == "test":
            return self.tr("Test")
        if key == "none":
            return self.tr("None")
        return value

    @staticmethod
    def _memberships(run):
        memberships = run.get("membership")
        if not isinstance(memberships, (list, tuple)):
            return []
        return [entry for entry in memberships if isinstance(entry, dict)]

    def _image_split_text(self, run):
        splits = []
        for entry in self._memberships(run):
            text = self._split_text(entry.get("split"))
            if text != EMPTY and text not in splits:
                splits.append(text)
        return ", ".join(splits) if splits else EMPTY

    def _image_split_tooltip(self, run):
        for entry in self._memberships(run):
            path = (
                self._text(entry.get("image_path"))
                or self._text(entry.get("source_path"))
                or self._text(entry.get("rel_path"))
            )
            if path:
                return path
        return ""

    def _content_matches(self, run):
        value = run.get("content_matches")
        if value is not None:
            return bool(value)
        flags = []
        for entry in self._memberships(run):
            flag = entry.get("content_matches")
            if flag is not None:
                flags.append(bool(flag))
        if not flags:
            return None
        return all(flags)

    def _content_text(self, run):
        matches = self._content_matches(run)
        if matches is None:
            return EMPTY
        if matches:
            return self.tr("Content matches")
        return self.tr("Content changed since training")

    def _content_tooltip(self, run):
        matched_by = self._text(run.get("matched_by"))
        if matched_by:
            return self.tr("Matched by: %s") % matched_by
        if self._content_matches(run) is None:
            return ""
        return self._content_text(run)

    @staticmethod
    def _split_total(run):
        keys = ("train_count", "val_count", "test_count", "none_count")
        if not any(key in run for key in keys):
            return None
        total = 0
        for key in keys:
            try:
                total += int(run.get(key) or 0)
            except (TypeError, ValueError):
                pass
        return total

    def _run_image_count(self, run):
        raw = run.get("image_count")
        try:
            count = int(raw)
        except (TypeError, ValueError):
            count = None
        split_total = self._split_total(run)
        if count is not None and count >= 0:
            if count > 0:
                return count
            if split_total:
                return split_total
            return count
        return split_total if split_total is not None else None

    def _run_image_count_text(self, run):
        count = self._run_image_count(run)
        return str(count) if count is not None else EMPTY

    def _run_image_total_for(self, run, shown):
        count = self._run_image_count(run)
        if count is None:
            return shown
        return max(count, shown)

    # -- data --------------------------------------------------------------
    def refresh(self):
        """Reload the recent runs and re-run the current By Image query."""

        self._load_recent_runs()
        self.query_image()

    def query_image(self, image_path=None):
        """Query the runs that included ``image_path`` and repaint."""

        if image_path is not None:
            self.image_path_edit.setText(str(image_path))
        path = self.image_path_edit.text().strip()
        self._queried_path = path
        self.image_error_label.clear()
        self.image_error_label.setVisible(False)

        if not path:
            self._image_rows = []
            self._populate_image_table([])
            self.image_status_label.setText(
                self.tr(
                    "Enter an image path to check its training history."
                )
            )
            self.image_status_label.setVisible(True)
            return []

        try:
            loaded = _lineage_service().runs_for_image(
                image_path=path,
                platform_db_path=self._platform_db_path,
            )
        except Exception as error:  # noqa: BLE001 - shown in the dialog
            self._image_rows = []
            self._populate_image_table([])
            self.image_status_label.clear()
            self.image_status_label.setVisible(False)
            self.image_error_label.setText(
                self.tr("Could not read training lineage: %s") % error
            )
            self.image_error_label.setVisible(True)
            return []

        rows = (
            [row for row in loaded if isinstance(row, dict)]
            if isinstance(loaded, (list, tuple))
            else []
        )
        self._image_rows = rows
        self._populate_image_table(rows)
        if len(rows) == 1:
            self.image_status_label.setText(
                self.tr("1 training run includes this image.")
            )
        elif rows:
            self.image_status_label.setText(
                self.tr("%d training runs include this image.") % len(rows)
            )
        else:
            self.image_status_label.setText(
                self.tr("No training run includes this image.")
            )
        self.image_status_label.setVisible(True)
        return rows

    def _populate_image_table(self, rows):
        self.image_table.blockSignals(True)
        try:
            self.image_table.setRowCount(0)
            for run in rows:
                if not isinstance(run, dict):
                    continue
                index = self.image_table.rowCount()
                self.image_table.insertRow(index)
                run_uuid = self._text(run.get("run_uuid"))
                started_at = self._text(run.get("started_at"))
                framework = self._text(run.get("framework"))
                status = self._text(run.get("status"))
                values = (
                    self._model_label(run),
                    self._short(run_uuid, SHORT_RUN_ID),
                    framework or EMPTY,
                    self._status_text(status),
                    self._format_time(started_at),
                    self._image_split_text(run),
                    self._content_text(run),
                    self._dataset_label(run),
                )
                tooltips = (
                    self._model_tooltip(run),
                    run_uuid,
                    framework,
                    status,
                    started_at,
                    self._image_split_tooltip(run),
                    self._content_tooltip(run),
                    self._dataset_tooltip(run),
                )
                for column, (value, tooltip) in enumerate(
                    zip(values, tooltips)
                ):
                    self.image_table.setItem(
                        index, column, self._cell(value, tooltip)
                    )
        finally:
            self.image_table.blockSignals(False)
        self.image_table.setVisible(self.image_table.rowCount() > 0)

    def _load_recent_runs(self):
        self.runs_error_label.clear()
        self.runs_error_label.setVisible(False)
        try:
            loaded = _lineage_service().list_runs(
                limit=MAX_RECENT_RUNS,
                platform_db_path=self._platform_db_path,
            )
        except Exception as error:  # noqa: BLE001 - shown in the dialog
            self._run_rows = []
            self._populate_runs([])
            self.runs_status_label.clear()
            self.runs_status_label.setVisible(False)
            self.runs_error_label.setText(
                self.tr("Could not read training lineage: %s") % error
            )
            self.runs_error_label.setVisible(True)
            return []

        rows = (
            [row for row in loaded if isinstance(row, dict)]
            if isinstance(loaded, (list, tuple))
            else []
        )
        self._run_rows = rows
        self._populate_runs(rows)
        if rows:
            self.runs_status_label.setText(
                self.tr("%d training run(s) recorded (newest first).")
                % len(rows)
            )
        else:
            self.runs_status_label.setText(
                self.tr("No training runs recorded yet.")
            )
        self.runs_status_label.setVisible(True)
        return rows

    def _populate_runs(self, rows):
        restore_uuid = self._selected_run_uuid
        self._selected_run_uuid = ""
        self._selected_run = None
        self._clear_run_images()
        self.runs_table.blockSignals(True)
        try:
            self.runs_table.setRowCount(0)
            for run in rows:
                if not isinstance(run, dict):
                    continue
                index = self.runs_table.rowCount()
                self.runs_table.insertRow(index)
                run_uuid = self._text(run.get("run_uuid"))
                started_at = self._text(run.get("started_at"))
                framework = self._text(run.get("framework"))
                status = self._text(run.get("status"))
                values = (
                    self._short(run_uuid, SHORT_RUN_ID),
                    self._model_label(run),
                    framework or EMPTY,
                    self._status_text(status),
                    self._run_image_count_text(run),
                    self._format_time(started_at),
                    self._dataset_label(run),
                )
                tooltips = (
                    run_uuid,
                    self._model_tooltip(run),
                    framework,
                    status,
                    self._dataset_tooltip(run),
                    started_at,
                    self._dataset_tooltip(run),
                )
                for column, (value, tooltip) in enumerate(
                    zip(values, tooltips)
                ):
                    self.runs_table.setItem(
                        index, column, self._cell(value, tooltip)
                    )
        finally:
            self.runs_table.blockSignals(False)
        self.runs_table.setVisible(self.runs_table.rowCount() > 0)
        if restore_uuid:
            self.select_run(restore_uuid)

    def select_run(self, run_uuid):
        """Select the run row for ``run_uuid`` (loads its images)."""

        target = self._text(run_uuid)
        if not target:
            return False
        for row, run in enumerate(self._run_rows):
            if self._text(run.get("run_uuid")) == target:
                self.runs_table.selectRow(row)
                return True
        return False

    def _on_run_selection_changed(self):
        selected = self.runs_table.selectionModel().selectedRows()
        row = selected[0].row() if selected else -1
        run = self._run_rows[row] if 0 <= row < len(self._run_rows) else None
        if run is None:
            self._selected_run = None
            self._selected_run_uuid = ""
            self._clear_run_images()
            return
        self._selected_run = run
        self._selected_run_uuid = self._text(run.get("run_uuid"))
        self._load_run_images(run)

    def _run_heading(self, run):
        return self.tr("Images in run %s:") % self._short(
            run.get("run_uuid"), SHORT_RUN_ID
        )

    def _load_run_images(self, run):
        self.run_images_error_label.clear()
        self.run_images_error_label.setVisible(False)
        run_uuid = self._text(run.get("run_uuid"))
        if not run_uuid:
            self._clear_run_images()
            return []
        try:
            loaded = _lineage_service().images_for_run(
                run_uuid,
                limit=MAX_RUN_IMAGES,
                platform_db_path=self._platform_db_path,
            )
        except Exception as error:  # noqa: BLE001 - shown in the dialog
            self._run_image_rows = []
            self._run_image_total = 0
            self._populate_run_images([])
            self.run_images_label.setText(self._run_heading(run))
            self.run_images_label.setVisible(True)
            self.run_images_showing_label.clear()
            self.run_images_showing_label.setVisible(False)
            self.run_images_error_label.setText(
                self.tr("Could not read training lineage: %s") % error
            )
            self.run_images_error_label.setVisible(True)
            return []

        all_count = len(loaded) if isinstance(loaded, (list, tuple)) else 0
        images = (
            [
                item
                for item in loaded[:MAX_RUN_IMAGES]
                if isinstance(item, dict)
            ]
            if isinstance(loaded, (list, tuple))
            else []
        )
        self._run_image_rows = images
        total = self._run_image_total_for(
            run, max(all_count, len(images))
        )
        self._run_image_total = total
        self._populate_run_images(images)
        if images:
            self.run_images_label.setText(self._run_heading(run))
        else:
            self.run_images_label.setText(
                self.tr("This training run has no recorded images.")
            )
        self.run_images_label.setVisible(True)
        if total > len(images):
            self.run_images_showing_label.setText(
                self.tr("Showing the first %d of %d images.")
                % (len(images), total)
            )
            self.run_images_showing_label.setVisible(True)
        else:
            self.run_images_showing_label.clear()
            self.run_images_showing_label.setVisible(False)
        return images

    def _populate_run_images(self, images):
        self.run_images_table.blockSignals(True)
        try:
            self.run_images_table.setRowCount(0)
            for image in images:
                if not isinstance(image, dict):
                    continue
                index = self.run_images_table.rowCount()
                self.run_images_table.insertRow(index)
                image_path = self._text(image.get("image_path"))
                source_path = self._text(image.get("source_path"))
                rel_path = self._text(image.get("rel_path"))
                label = rel_path or (
                    osp.basename(image_path.rstrip("\\/"))
                    if image_path
                    else ""
                )
                sha = self._text(image.get("content_sha256"))
                values = (
                    label or image_path or EMPTY,
                    self._split_text(image.get("split")),
                    self._short(sha, SHORT_SHA),
                    source_path or EMPTY,
                )
                tooltips = (
                    image_path or source_path or rel_path,
                    self._split_text(image.get("split")),
                    sha,
                    source_path,
                )
                for column, (value, tooltip) in enumerate(
                    zip(values, tooltips)
                ):
                    self.run_images_table.setItem(
                        index, column, self._cell(value, tooltip)
                    )
        finally:
            self.run_images_table.blockSignals(False)
        self.run_images_table.setVisible(
            self.run_images_table.rowCount() > 0
        )

    def _clear_run_images(self):
        self._run_image_rows = []
        self._run_image_total = 0
        self._populate_run_images([])
        self.run_images_error_label.clear()
        self.run_images_error_label.setVisible(False)
        self.run_images_showing_label.clear()
        self.run_images_showing_label.setVisible(False)
        self.run_images_label.setText(
            self.tr("Select a training run to see the images it used.")
        )
        self.run_images_label.setVisible(True)

    # -- actions -----------------------------------------------------------
    def _on_check_clicked(self):
        return self.query_image()

    def _on_browse(self):
        current = self.image_path_edit.text().strip()
        directory = osp.dirname(current) if current else ""
        path = choose_open_file(
            self,
            self.tr("Select Image"),
            directory,
            self.tr(
                "Images (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)"
                ";;All Files (*)"
            ),
        )
        if path:
            self.image_path_edit.setText(str(path))
            self.query_image()

    # -- accessors (tests / callers) --------------------------------------
    def queried_image_path(self):
        return self._queried_path

    def image_runs(self):
        return list(self._image_rows)

    def image_row_count(self):
        return self.image_table.rowCount()

    def image_cell_text(self, row, column):
        item = self.image_table.item(row, column)
        return item.text() if item is not None else ""

    def image_cell_tooltip(self, row, column):
        item = self.image_table.item(row, column)
        return item.toolTip() if item is not None else ""

    def runs(self):
        return list(self._run_rows)

    def run_row_count(self):
        return self.runs_table.rowCount()

    def run_cell_text(self, row, column):
        item = self.runs_table.item(row, column)
        return item.text() if item is not None else ""

    def run_cell_tooltip(self, row, column):
        item = self.runs_table.item(row, column)
        return item.toolTip() if item is not None else ""

    def selected_run_uuid(self):
        return self._selected_run_uuid

    def run_images(self):
        return list(self._run_image_rows)

    def run_image_total(self):
        return self._run_image_total

    def run_image_row_count(self):
        return self.run_images_table.rowCount()

    def run_image_cell_text(self, row, column):
        item = self.run_images_table.item(row, column)
        return item.text() if item is not None else ""

    def run_image_cell_tooltip(self, row, column):
        item = self.run_images_table.item(row, column)
        return item.toolTip() if item is not None else ""
