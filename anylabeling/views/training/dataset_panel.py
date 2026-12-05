"""The “data” page of a training window (P2).

The page was ~1400 lines inside ``UltralyticsDialog``: data-source selection,
the dataset picker, the overview, the split × class / split × tag / class × tag
matrices and the class mapping.  None of that knows about Ultralytics, so it
lives here and every training framework composes the same page (RF-DETR is the
next consumer).

Rules kept from the dialog:

* it only *reads* a dataset; the training framework decides what to do with the
  snapshot (``snapshot()``) and the class mapping (``class_mapping()``);
* it never opens a storage API itself: the kernel's
  ``open_dataset_source()`` does, so this page does not import
  ``services/dataset/connection.py`` anymore;
* text uses ``self.tr`` (context ``DatasetPanel``); the old
  ``UltralyticsDialog`` context entries are restored by the translation memory
  of ``scripts/generate_languages.py`` by source text.
"""

from __future__ import annotations

import os
from types import SimpleNamespace

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QSizePolicy,
    QStackedWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QScrollArea,
)

from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.utils.dataset_statistics import (
    OBJECTLESS_ROW_LABEL,
)
from anylabeling.views.labeling.utils.style import FONT_SMALL, qss_font
from anylabeling.views.labeling.utils.theme import get_theme
from anylabeling.views.training.widgets.ultralytics_widgets import (
    CustomCheckBox,
    CustomLineEdit,
    CustomSlider,
    CustomTable,
    EditableTable,
    PrimaryButton,
    SecondaryButton,
)
from anylabeling.views.common.charts import BarChart, HeatmapChart
from anylabeling.views.common.view_mode_switch import ViewModeSwitch
from anylabeling.views.file_dialogs import choose_directory, choose_open_file
from anylabeling.services.training.dataset.breakdown import (
    class_split_grid,
    class_tag_grid,
    heatmap_model,
    objectless_row,
    rows_from_snapshot,
    rows_from_tag_split,
    split_bar_rows,
    tag_split_grid,
)
from anylabeling.services.training.dataset.readers.yolo import (
    clear_cache as clear_dataset_cache,
    inspect_dataset,
    locate_dataset_yaml,
)
from anylabeling.services.training.dataset.source import (
    ERROR_MISSING_DATABASE,
    open_dataset_source,
)

#: Split key -> translatable column title.
_SPLIT_TITLES = {
    "train": "Train",
    "val": "Val",
    "test": "Test",
    "none": "None",
}

#: How many tag columns the class × tag grid shows before "Show all tags".
TAG_COLUMN_LIMIT = 30


class DatasetPanel(QWidget):
    """The “数据” tab: data source, overview, matrices and class mapping."""

    #: Operator-facing log lines (class merge/exclude); the hosting training
    #: window decides where they go, so this page does not know about a log.
    log_message = pyqtSignal(str)

    def __init__(self, parent=None, config_widgets=None, path_resolver=None):
        super().__init__(parent)
        self.setObjectName("trainingDatasetPanel")
        # Shared with the dialog: ``config_widgets["data"]`` is the path field
        # and the training config reads it through ``get_current_config()``.
        self.config_widgets = (
            config_widgets if config_widgets is not None else {}
        )
        #: Optional ``(path) -> (resolved_path, error)`` used before inspecting.
        #: The Ultralytics dialog passes its WSL/relative ``data.yaml``
        #: normalizer; a framework without one leaves it as None.
        self.path_resolver = path_resolver
        self.dataset_snapshot = None
        self.class_mapping = {}
        self._mapping_source = None
        self._populating_classes = False
        self._default_source_fallback = False
        self.source_database = None
        self.source_repository = None
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        scroll_area = QScrollArea()
        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)

        self.init_export_hint(scroll_layout)
        self.init_dataset_source(scroll_layout)
        self.init_dataset_tables(scroll_layout)

        scroll_layout.addStretch()
        scroll_area.setWidget(scroll_widget)
        scroll_area.setWidgetResizable(True)
        layout.addWidget(scroll_area)

    def snapshot(self):
        """The current ``DatasetSnapshot`` (None when nothing is loaded)."""

        return self.dataset_snapshot

    def class_mapping_plan(self):
        """``{source: {target, enabled}}`` of the current page."""

        return self.get_current_class_mapping()

    def close_source(self):
        """Release the read-only database handle owned by this page."""

        self._close_source_database()

    def current_data_source(self):
        """``"yaml"`` (exported dataset) or ``"database"`` (dataset database)."""

        combo = getattr(self, "dataset_source_combo", None)
        if combo is None:
            return "yaml"
        return combo.currentData() or "yaml"

    def set_data_source(self, source):
        """Select ``"yaml"`` or ``"database"`` programmatically."""

        index = self.dataset_source_combo.findData(source)
        if index >= 0:
            self.dataset_source_combo.setCurrentIndex(index)

    def _apply_data_source_labels(self):
        database = self.current_data_source() == "database"
        button = getattr(self, "select_file_btn", None)
        if button is not None:
            button.setText(
                self.tr("Select Database…")
                if database
                else self.tr("Select YAML…")
            )
        picker = getattr(self, "dataset_picker_combo", None)
        if picker is not None:
            picker.setVisible(database)
            if database:
                self.refresh_dataset_picker()

    def restore_data_source(self, basic_config):
        """Restore the last data source, defaulting to the database (fork.71).

        The database is the full-information source; the YAML export is only a
        compatibility path.  When no database is reachable at all the dialog
        falls back to the file source instead of showing an empty picker.
        """

        source = str(basic_config.get("data_source") or "database")
        path = str(basic_config.get("data") or "").strip()
        if path and os.path.exists(path):
            self.config_widgets["data"].setText(path)
        if source == "database" and not self._database_available(path):
            source = "yaml"
            self._default_source_fallback = True
        self.set_data_source(source)
        self._apply_data_source_labels()

    def _database_available(self, path=None):
        """Whether any dataset database is reachable right now."""

        from anylabeling.services.training.dataset.readers.database import (
            locate_dataset_database,
        )

        if path and locate_dataset_database(path):
            return True
        if self.dataset_center_entries():
            return True
        # The panel is reparented into the data tab once it is added to a
        # layout, so look up the widget tree for the host's dataset root.
        widget = self.parent()
        while widget is not None:
            root = getattr(widget, "dataset_root", None)
            if root:
                return bool(locate_dataset_database(root))
            widget = widget.parent() if hasattr(widget, "parent") else None
        return False

    def on_dataset_source_changed(self, _index=None):
        self._apply_data_source_labels()
        self.reload_dataset(force=True)

    def dataset_center_entries(self):
        """Known datasets from the registry, most recently opened first."""

        try:
            from anylabeling.services.dataset.registry import RegistryStore

            entries = RegistryStore().list()
        except Exception as error:  # noqa: BLE001 - the picker must not break
            logger.warning(f"Failed to read the dataset registry: {error}")
            entries = self._registry_entries_read_only()
        entries = [
            entry for entry in entries if entry.db_path and entry.state != (
                "deleted"
            )
        ]
        return entries

    @staticmethod
    def _registry_entries_read_only():
        """Fallback when the registry database is not writable.

        ``RegistryStore`` ensures its schema on open, which fails on a
        read-only media; the picker only needs a read, so query the registry
        table directly instead of leaving the dropdown empty.
        """

        import sqlite3

        from anylabeling.services.dataset.registry import default_database_path

        try:
            path = str(default_database_path())
            connection = sqlite3.connect(
                "file:%s?mode=ro" % path.replace("\\", "/"), uri=True
            )
        except Exception:  # noqa: BLE001 - no registry is acceptable
            return []
        try:
            rows = connection.execute(
                "SELECT db_path, display_name, state FROM dataset_registry "
                "ORDER BY last_opened_at DESC, id DESC"
            ).fetchall()
        except Exception:  # noqa: BLE001 - table may not exist yet
            return []
        finally:
            connection.close()
        return [
            SimpleNamespace(
                db_path=row[0], display_name=row[1], state=row[2]
            )
            for row in rows
        ]

    def refresh_dataset_picker(self):
        """Fill the database picker with the datasets of the dataset center."""

        picker = getattr(self, "dataset_picker_combo", None)
        if picker is None:
            return
        current = self.config_widgets["data"].text().strip()
        previous = picker.currentData() or ""
        picker.blockSignals(True)
        try:
            picker.clear()
            picker.addItem(
                self.tr("Select a dataset from the dataset center…"), ""
            )
            selected_index = 0
            for entry in self.dataset_center_entries():
                label = entry.display_name or os.path.basename(
                    os.path.dirname(entry.db_path)
                )
                if entry.state == "missing":
                    label = "%s (%s)" % (label, self.tr("missing"))
                picker.addItem(label, entry.db_path)
                if entry.db_path == current:
                    selected_index = picker.count() - 1
            picker.addItem(self.tr("Browse other databases…"), "__browse__")
            picker.setCurrentIndex(selected_index)
            if not previous:
                pass
        finally:
            picker.blockSignals(False)

    def on_dataset_picker_changed(self, _index=None):
        picker = getattr(self, "dataset_picker_combo", None)
        if picker is None:
            return
        path = picker.currentData() or ""
        if not path or path == "__browse__":
            if path == "__browse__":
                self.browse_dataset_file()
                picker.blockSignals(True)
                picker.setCurrentIndex(0)
                picker.blockSignals(False)
            return
        self.set_dataset_path(path)

    def _close_source_database(self):
        database = getattr(self, "source_database", None)
        self.source_database = None
        self.source_repository = None
        if database is not None:
            try:
                database.close()
            except Exception:  # noqa: BLE001 - closing must never raise
                logger.warning("Failed to close the dataset database")

    def _load_database_source(self, path):
        """Load a dataset database through the training-kernel facade (P1a).

        The dialog used to open ``DatasetDatabase``/``DatasetRepository``
        itself; now it only gets a snapshot, so a second training framework can
        reuse the same entry point without knowing the storage API.
        """

        self._close_source_database()
        source = open_dataset_source(path, "database")
        if not source.ok:
            self.dataset_snapshot = None
            self._clear_dataset_tables()
            if source.error_kind == ERROR_MISSING_DATABASE:
                self.dataset_status_label.setText(
                    self.tr(
                        "No dataset database found at %s; pick the dataset "
                        "folder that contains xanylabeling.db or the .db file "
                        "itself."
                    )
                    % (path or "")
                )
            else:
                logger.warning(
                    "Failed to open the dataset database: %s",
                    source.snapshot.error,
                )
                self.dataset_status_label.setText(
                    self.tr("Dataset error: %s") % source.snapshot.error
                )
            self.update_ratio_state(None)
            return
        snapshot = source.snapshot
        self.source_database = source.database
        self.source_repository = source.repository
        self.dataset_snapshot = snapshot
        self.sync_class_mapping(snapshot)
        self.load_overview_rows(snapshot)
        self.load_mapping_rows(snapshot)
        self.load_class_matrix(snapshot)
        self.load_tag_matrix(snapshot)
        self.load_category_tag_rows(snapshot)
        self.dataset_status_label.setText(self.describe_dataset(snapshot))
        self._update_status_warning(snapshot)
        self.export_hint.setVisible(False)
        self.update_ratio_state(snapshot)
        if hasattr(self, "dataset_picker_combo"):
            self.refresh_dataset_picker()

    def reload_dataset(self, force=False):
        """Inspect the selected data source and refill the overview tables."""

        path = self.config_widgets["data"].text().strip()
        close_source = getattr(self, "_close_source_database", None)
        if close_source is not None:
            close_source()
        if not path:
            self.dataset_snapshot = None
            self.class_mapping = {}
            self._mapping_source = None
            self._clear_dataset_tables()
            if getattr(self, "_default_source_fallback", False):
                self.dataset_status_label.setText(
                    self.tr(
                        "No dataset database was found, so the data source "
                        "fell back to an exported data.yaml. Pick a dataset "
                        "in the dataset center, or select a data.yaml here."
                    )
                )
            else:
                self.dataset_status_label.setText(
                    self.tr(
                        "No dataset selected. Export the project first, then "
                        "pick the generated data.yaml or folder here."
                    )
                )
            self.export_hint.setVisible(True)
            self.update_ratio_state(None)
            return

        if self.current_data_source() == "database":
            self._load_database_source(path)
            return

        snapshot = inspect_dataset(
            self._dataset_path_for_inspection(path), force=force
        )
        self.dataset_snapshot = snapshot
        if not snapshot.ok:
            self._clear_dataset_tables()
            self.dataset_status_label.setText(
                self.tr("Dataset error: %s") % snapshot.error
            )
            self.export_hint.setVisible(True)
            self.update_ratio_state(None)
            return

        self.sync_class_mapping(snapshot)
        self.load_overview_rows(snapshot)
        self.load_mapping_rows(snapshot)
        self.load_class_matrix(snapshot)
        self.load_tag_matrix(snapshot)
        self.load_category_tag_rows(snapshot)
        self.dataset_status_label.setText(self.describe_dataset(snapshot))
        self._update_status_warning(snapshot)
        self.export_hint.setVisible(False)
        self.update_ratio_state(snapshot)

    def _dataset_path_for_inspection(self, path):
        """Resolve path variants (for example WSL UNC paths) before reading.

        The normalizer is supplied by the training framework (the Ultralytics
        dialog passes ``resolve_prepared_dataset``), so this page stays
        independent of that framework's data directory.
        """

        if self.path_resolver is None:
            return path
        resolved, _ = self.path_resolver(path)
        return resolved or path

    def describe_dataset(self, snapshot):
        if snapshot.mode == "database":
            mode = self.tr("Dataset database")
        elif snapshot.mode == "yaml":
            mode = self.tr("YOLO dataset")
        else:
            mode = self.tr("Classification folder")
        return self.tr("%s: %d images, %d objects, %d classes") % (
            mode,
            snapshot.total_images,
            snapshot.total_objects,
            len(snapshot.names),
        )

    def describe_status_warning(self, snapshot):
        """Warn about non-enabled categories that still own objects.

        The class order (and therefore the training class index) is not
        filtered by status, so such categories keep taking part in training
        (fork.85).  This is a non-blocking hint, not an error.
        """

        rows = [
            category
            for category in getattr(snapshot, "categories", ())
            if getattr(category, "status", "enabled") != "enabled"
            and int(getattr(category, "object_count", 0) or 0) > 0
        ]
        if not rows:
            return ""
        names = ", ".join(
            f"{category.name} ({category.object_count})"
            for category in rows[:5]
        )
        if len(rows) > 5:
            names += " …"
        return self.tr(
            "%d non-enabled categories still have objects and keep their "
            "class order: %s"
        ) % (len(rows), names)

    def _update_status_warning(self, snapshot):
        text = ""
        if snapshot is not None and snapshot.ok:
            text = self.describe_status_warning(snapshot)
        self.dataset_status_warning.setText(text)
        self.dataset_status_warning.setVisible(bool(text))

    def sync_class_mapping(self, snapshot):
        """Keep the per class mapping while the same dataset stays selected."""

        if self._mapping_source != snapshot.source:
            self.class_mapping = {}
            self._mapping_source = snapshot.source
        for name in snapshot.names:
            self.class_mapping.setdefault(
                name, {"target": name, "enabled": True}
            )
        for name in list(self.class_mapping):
            if name not in snapshot.names:
                del self.class_mapping[name]

    def _clear_dataset_tables(self):
        for table in (
            self.overview_table,
            self.classes_table,
            self.class_matrix_table,
            self.tag_matrix_table,
            self.category_tag_table,
        ):
            table.clear()
            table.setRowCount(0)
            table.setColumnCount(0)
        self.tags_source_label.setText("")
        self.class_matrix_hint.setText("")
        self.category_tag_source_label.setText("")
        self.dataset_status_warning.setText("")
        self.dataset_status_warning.setVisible(False)

    def _share(self, count, total):
        if not total:
            return "-"
        return "%.1f%%" % (count * 100.0 / total)

    def update_ratio_state(self, snapshot):
        """Enable the ratio only when the dataset has no usable split."""

        slider = self.config_widgets.get("dataset_ratio")
        if slider is None:
            return
        if snapshot is None or not snapshot.ok:
            slider.setEnabled(True)
            self.dataset_ratio_hint.setText("")
            return
        if snapshot.prepared:
            slider.setEnabled(False)
            self.dataset_ratio_hint.setText(
                self.tr(
                    "The dataset already has %d train and %d val images, so "
                    "the ratio is not used."
                )
                % (
                    snapshot.split_images("train"),
                    snapshot.split_images("val"),
                )
            )
        else:
            slider.setEnabled(True)
            self.dataset_ratio_hint.setText(
                self.tr(
                    "No train/val split: images are partitioned by this ratio."
                )
            )

    def load_overview_rows(self, snapshot):
        total = snapshot.total_images
        rows = [
            [self.tr("Images"), snapshot.total_images, ""],
            [
                self.tr("Train"),
                snapshot.split_images("train"),
                self._share(snapshot.split_images("train"), total),
            ],
            [
                self.tr("Val"),
                snapshot.split_images("val"),
                self._share(snapshot.split_images("val"), total),
            ],
            [
                self.tr("Test"),
                snapshot.split_images("test"),
                self._share(snapshot.split_images("test"), total),
            ],
            [
                self.tr("None"),
                snapshot.split_images("none"),
                self._share(snapshot.split_images("none"), total),
            ],
            [self.tr("Objects"), snapshot.total_objects, ""],
            [self.tr("Classes"), len(snapshot.names), ""],
            [
                self.tr("Labeled images"),
                snapshot.labeled_images,
                self._share(snapshot.labeled_images, total),
            ],
            [self.tr("Empty label files"), snapshot.empty_label_images, ""],
            [self.tr("Missing label files"), snapshot.missing_labels, ""],
        ]
        if snapshot.unknown_class_ids:
            rows.append(
                [
                    self.tr("Objects with an unknown class id"),
                    snapshot.unknown_class_ids,
                    "",
                ]
            )
        headers = [self.tr("Item"), self.tr("Count"), self.tr("Share")]
        self.overview_table.load_data([headers] + rows)

    def load_mapping_rows(self, snapshot):
        headers = [
            self.tr("Class"),
            self.tr("Images"),
            self.tr("Objects"),
            self.tr("Image share"),
            self.tr("Object share"),
            self.tr("Training class"),
            self.tr("Included"),
        ]
        table = self.classes_table
        self._populating_classes = True
        try:
            table.clear()
            table.setColumnCount(len(headers))
            table.setHorizontalHeaderLabels(headers)
            table.setRowCount(len(snapshot.categories))
            for row, category in enumerate(snapshot.categories):
                values = [
                    category.name,
                    str(category.image_count),
                    str(category.object_count),
                    self._share(category.image_count, snapshot.total_images),
                    self._share(
                        category.object_count, snapshot.total_objects
                    ),
                ]
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    alignment = (
                        Qt.AlignmentFlag.AlignLeft
                        if column == 0
                        else Qt.AlignmentFlag.AlignCenter
                    )
                    item.setTextAlignment(
                        alignment | Qt.AlignmentFlag.AlignVCenter
                    )
                    item.setFlags(
                        item.flags() & ~Qt.ItemFlag.ItemIsEditable
                    )
                    table.setItem(row, column, item)
                entry = self.class_mapping.get(
                    category.name,
                    {"target": category.name, "enabled": True},
                )
                target_item = QTableWidgetItem(entry["target"])
                target_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignCenter
                    | Qt.AlignmentFlag.AlignVCenter
                )
                target_item.setFlags(
                    target_item.flags() | Qt.ItemFlag.ItemIsEditable
                )
                table.setItem(row, 5, target_item)
                included_item = QTableWidgetItem()
                included_item.setFlags(
                    Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                included_item.setCheckState(
                    Qt.CheckState.Checked
                    if entry["enabled"]
                    else Qt.CheckState.Unchecked
                )
                table.setItem(row, 6, included_item)
            table.resizeColumnsToContents()
            header = table.horizontalHeader()
            # Let the class name take the spare width and keep the two editing
            # columns at a readable, fixed size on the right: a stretched last
            # section collapses to nothing (or to a huge empty box) otherwise.
            header.setStretchLastSection(False)
            header.setMinimumSectionSize(80)
            header.setSectionResizeMode(
                0, QHeaderView.ResizeMode.Stretch
            )
            for column in (1, 2, 3, 4):
                header.setSectionResizeMode(
                    column, QHeaderView.ResizeMode.ResizeToContents
                )
            for column, minimum in ((5, 150), (6, 96)):
                header.setSectionResizeMode(
                    column, QHeaderView.ResizeMode.Interactive
                )
                table.setColumnWidth(
                    column, max(table.columnWidth(column), minimum)
                )
        finally:
            self._populating_classes = False

    def load_class_matrix(self, snapshot):
        """Class × split matrix of the dataset being trained on (fork.68/70)."""

        metric = self.class_metric_combo.currentData() or "objects"
        rows = rows_from_snapshot(snapshot) if snapshot is not None else []
        background = (
            objectless_row(snapshot, self.tr(OBJECTLESS_ROW_LABEL))
            if snapshot is not None
            else None
        )
        if background is not None:
            rows = list(rows) + [background]
        self.class_matrix_hint.setText(
            self.tr(
                "Background images without any object are listed as “%s”, "
                "like the right-side statistics. The totals row is the real "
                "total of each split (a multi-class image is not counted "
                "twice); shares are percentages of images."
            )
            % self.tr(OBJECTLESS_ROW_LABEL)
        )
        totals = self._split_totals(snapshot)
        grid = class_split_grid(
            rows, totals, metric, total_label=self.tr("Total")
        )
        self._render_grid(self.class_matrix_table, grid, self.tr("Class"))
        chart_metric = metric if metric in ("objects", "images") else "images"
        self.class_matrix_chart.set_data(
            split_bar_rows(rows, chart_metric),
            legend=(
                self.tr("Train"),
                self.tr("Val"),
                self.tr("Test"),
                self.tr("None"),
            ),
            normalized=True,
        )

    def on_view_mode_changed(self, stack, mode):
        """Switch a table/chart page (fork.73)."""

        stack.setCurrentIndex(0 if mode == "table" else 1)

    def _split_totals(self, snapshot):
        """``split -> {"images", "objects"}`` from the dataset snapshot."""

        totals = {}
        for row in getattr(snapshot, "splits", ()) or ():
            totals[row.split] = {
                "images": int(row.images),
                "objects": int(row.objects),
            }
        return totals

    def on_class_metric_changed(self, _index=None):
        if self.dataset_snapshot is None:
            return
        self.load_class_matrix(self.dataset_snapshot)

    def _render_grid(self, table, grid, first_header):
        if all(name in _SPLIT_TITLES for name in grid.headers):
            headers = [first_header] + [
                self.tr(_SPLIT_TITLES[name]) for name in grid.headers
            ]
        else:
            headers = [first_header] + list(grid.headers)
        headers += [self.tr("Total"), self.tr("Notes")]
        body = []
        for name, values, total, warnings in grid.rows:
            notes = "，".join(
                self._format_matrix_warning(warning) for warning in warnings
            )
            body.append([name] + list(values) + [total, notes])
        if grid.footer is not None:
            label, cells = grid.footer
            body.append([label] + list(cells))
        table.load_data([headers] + body)
        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(64)
        for column in range(len(headers) - 1):
            header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )

    def _format_matrix_warning(self, warning):
        kind, value = warning
        if kind == "missing_split":
            return self.tr("%s = 0") % self.tr(str(value).capitalize())
        if kind == "train_heavy":
            return self.tr("Train share %s") % ("%.0f%%" % (value * 100))
        return ""

    def load_tag_matrix(self, snapshot):
        """Split × tag matrix (database source only, fork.68/70).

        Tags are image-level metadata and are never written by the YOLO export,
        so this matrix only exists when the data source is a dataset database.
        """

        headers = [
            self.tr("Tag"),
            self.tr("Train"),
            self.tr("Val"),
            self.tr("Test"),
            self.tr("None"),
            self.tr("Images"),
        ]
        repository = getattr(self, "source_repository", None)
        if repository is None:
            self.tags_source_label.setText(
                self.tr(
                    "Image tags live in the dataset database. Switch the data "
                    "source to “Dataset database” to see the split × tag table."
                )
            )
            self.tag_matrix_table.load_data(
                [
                    headers,
                    [self.tr("Available in database mode only."), "", "",
                     "", "", ""],
                ]
            )
            return
        self.tags_source_label.setText(
            self.tr(
                "Co-occurrence is not additive: an image with three tags "
                "appears in three rows, so the column sums are not the number "
                "of images. Shares are percentages of images."
            )
        )
        try:
            tag_rows = repository.tag_split_counts()
        except Exception as error:  # noqa: BLE001 - the table must not break
            logger.warning(f"Failed to read image tags: {error}")
            tag_rows = []
        rows = rows_from_tag_split(tag_rows)
        if not rows:
            self.tag_matrix_table.load_data(
                [
                    headers,
                    [self.tr("No image tag in this dataset."), "", "", "",
                     "", ""],
                ]
            )
            return
        metric = self.tag_metric_combo.currentData() or "images"
        grid = tag_split_grid(rows, self._split_totals(snapshot), metric)
        self._render_grid(self.tag_matrix_table, grid, self.tr("Tag"))
        self.tag_matrix_chart.set_data(
            split_bar_rows(rows, "images"),
            legend=(
                self.tr("Train"),
                self.tr("Val"),
                self.tr("Test"),
                self.tr("None"),
            ),
            normalized=True,
        )

    def on_tag_metric_changed(self, _index=None):
        if self.dataset_snapshot is None:
            return
        self.load_tag_matrix(self.dataset_snapshot)

    def load_category_tag_rows(self, snapshot):
        """Class × tag co-occurrence grid (database source only, fork.69/70)."""

        repository = getattr(self, "source_repository", None)
        if repository is None:
            self.category_tag_source_label.setText(
                self.tr(
                    "Class × tag needs the dataset database: switch the data "
                    "source to “Dataset database”."
                )
            )
            self.category_tag_table.load_data(
                [
                    [
                        self.tr("Class"),
                        self.tr("Tag"),
                        self.tr("Co-occurring images"),
                    ],
                    [self.tr("Available in database mode only."), "", ""],
                ]
            )
            return
        try:
            rows = repository.category_tag_counts()
        except Exception as error:  # noqa: BLE001 - the table must not break
            logger.warning(f"Failed to read class/tag counts: {error}")
            rows = []
        if not rows:
            self.category_tag_source_label.setText(
                self.tr(
                    "No class/tag combination in this dataset: add image tags "
                    "in the labeling window to compare a class with a working "
                    "condition."
                )
            )
            self.category_tag_table.load_data(
                [
                    [
                        self.tr("Class"),
                        self.tr("Tag"),
                        self.tr("Co-occurring images"),
                    ],
                    [self.tr("No class/tag combination in this dataset."),
                     "", ""],
                ]
            )
            return

        class_images = {
            category.name: category.image_count
            for category in (snapshot.categories if snapshot else ())
        }
        tag_images = {}
        background = {}
        try:
            for row in repository.tag_coverage():
                tag = str(row["tag"])
                total = int(row["image_count"] or 0)
                labeled = int(row["labeled_images"] or 0)
                tag_images[tag] = total
                if total > labeled:
                    background[tag] = total - labeled
        except Exception as error:  # noqa: BLE001 - the table must not break
            logger.warning(f"Failed to read image tags: {error}")

        tags = sorted(
            tag_images,
            key=lambda tag: (-tag_images.get(tag, 0), tag.casefold()),
        )
        limit = None if self.show_all_tags_check.isChecked() else TAG_COLUMN_LIMIT
        shown = tags[:limit] if limit else tags
        hidden = len(tags) - len(shown)

        metric = self.category_tag_metric_combo.currentData() or "count"
        transpose = self.transpose_tag_check.isChecked()
        grid = class_tag_grid(
            rows,
            class_images,
            tag_images,
            metric,
            transpose=transpose,
            total_label=(
                self.tr("All classes")
                if transpose
                else self.tr("All tags")
            ),
            background=background,
            background_label=self.tr(OBJECTLESS_ROW_LABEL),
            tag_order=shown,
        )
        self._render_category_tag_grid(grid, transpose, hidden)
        heat_classes, heat_tags, heat_cells = heatmap_model(
            rows,
            [
                category.name
                for category in (snapshot.categories if snapshot else ())
            ],
            shown,
            background=background,
            background_label=self.tr(OBJECTLESS_ROW_LABEL),
        )
        if transpose:
            self.category_tag_chart.set_data(
                heat_tags,
                heat_classes,
                {
                    (tag, name): value
                    for (name, tag), value in heat_cells.items()
                },
            )
        else:
            self.category_tag_chart.set_data(
                heat_classes, heat_tags, heat_cells
            )

    def _render_category_tag_grid(self, grid, transpose, hidden):
        first = self.tr("Tag") if transpose else self.tr("Class")
        headers = (
            [first]
            + list(grid.headers)
            + [self.tr("Images"), self.tr("Notes")]
        )
        body = []
        for name, values, total, _warnings in grid.rows:
            body.append([name] + list(values) + [total, ""])
        if grid.footer is not None:
            label, cells = grid.footer
            body.append([label] + list(cells))
        self.category_tag_table.load_data([headers] + body)
        self.category_tag_source_label.setText(
            self.tr(
                "Images that contain at least one object of the class and "
                "carry the tag. Cells are co-occurrences, so rows and columns "
                "overlap; “%s” counts the images with the tag but no object, "
                "and the bottom row is the de-duplicated tag total."
            )
            % self.tr(OBJECTLESS_ROW_LABEL)
            + (
                "\n"
                + self.tr(
                    "%d more tag(s) are hidden; tick “Show all tags” to list "
                    "them."
                )
                % hidden
                if hidden
                else ""
            )
        )
        table = self.category_tag_table
        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(64)
        for column in range(len(headers) - 1):
            header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )

    def on_category_tag_metric_changed(self, _index=None):
        if self.dataset_snapshot is None:
            return
        self.load_category_tag_rows(self.dataset_snapshot)

    def on_class_item_changed(self, item):
        if self._populating_classes:
            return
        name_item = self.classes_table.item(item.row(), 0)
        if name_item is None:
            return
        name = name_item.text()
        entry = self.class_mapping.setdefault(
            name, {"target": name, "enabled": True}
        )
        if item.column() == 5:
            entry["target"] = item.text().strip() or name
            self._populating_classes = True
            try:
                item.setText(entry["target"])
            finally:
                self._populating_classes = False
        elif item.column() == 6:
            entry["enabled"] = item.checkState() == Qt.CheckState.Checked

    def selected_class_names(self):
        rows = sorted(
            {index.row() for index in self.classes_table.selectedIndexes()}
        )
        names = []
        for row in rows:
            item = self.classes_table.item(row, 0)
            if item is not None:
                names.append(item.text())
        return names

    def merge_selected_classes(self):
        """Point every selected class at one shared training class name."""

        if not self._require_dataset():
            return
        names = self.selected_class_names()
        if len(names) < 2:
            QMessageBox.information(
                self,
                self.tr("Merge Classes"),
                self.tr("Select at least two classes to merge."),
            )
            return
        default = self.class_mapping.get(names[0], {}).get("target", "")
        target, accepted = QInputDialog.getText(
            self,
            self.tr("Merge Classes"),
            self.tr("Training class name:"),
            text=default or names[0],
        )
        target = target.strip()
        if not accepted or not target:
            return
        for name in names:
            entry = self.class_mapping.setdefault(
                name, {"target": name, "enabled": True}
            )
            entry["target"] = target
            entry["enabled"] = True
        self.load_mapping_rows(self.dataset_snapshot)
        self.log_message.emit(
            "Class mapping: %s -> %s" % (", ".join(names), target)
        )

    def exclude_selected_classes(self):
        """Drop the selected classes from the training view."""

        if not self._require_dataset():
            return
        names = self.selected_class_names()
        if not names:
            QMessageBox.information(
                self,
                self.tr("Exclude Classes"),
                self.tr("Select at least one class."),
            )
            return
        for name in names:
            entry = self.class_mapping.setdefault(
                name, {"target": name, "enabled": True}
            )
            entry["enabled"] = False
        self.load_mapping_rows(self.dataset_snapshot)
        self.log_message.emit("Excluded classes: " + ", ".join(names))

    def reset_class_mapping(self):
        """Restore the identity mapping (every class keeps its own name)."""

        if not self._require_dataset():
            return
        self.class_mapping = {
            name: {"target": name, "enabled": True}
            for name in self.dataset_snapshot.names
        }
        self.load_mapping_rows(self.dataset_snapshot)

    def _require_dataset(self):
        if self.dataset_snapshot is not None and self.dataset_snapshot.ok:
            return True
        QMessageBox.information(
            self,
            self.tr("No Dataset"),
            self.tr("Select a usable dataset first."),
        )
        return False

    def clear_cache(self):
        clear_dataset_cache()
        self.dataset_snapshot = None
        self._mapping_source = None

    def init_export_hint(self, parent_layout):
        theme = get_theme()
        self.export_hint = QLabel(
            self.tr(
                "Training reads an exported dataset. Export this project "
                "first with the Export menu (YOLO HBB / OBB / Seg), then "
                "select the generated data.yaml or folder here."
            )
        )
        self.export_hint.setObjectName("trainingExportHint")
        self.export_hint.setWordWrap(True)
        self.export_hint.setStyleSheet(
            "QLabel#trainingExportHint {"
            f"color: {theme['warning_text']};"
            f"background: {theme['surface']};"
            f"border: 1px solid {theme['warning']};"
            "border-radius: 6px;"
            "padding: 8px;"
            "}"
        )
        parent_layout.addWidget(self.export_hint)

    def init_dataset_source(self, parent_layout):
        group = QGroupBox(self.tr("Dataset"))
        group_layout = QVBoxLayout(group)
        group_layout.setSpacing(6)

        form_widget = QWidget()
        layout = QFormLayout(form_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow
        )
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)

        source_layout = QHBoxLayout()
        self.dataset_source_combo = QComboBox()
        self.dataset_source_combo.addItem(
            self.tr("Dataset database (xanylabeling.db)"), "database"
        )
        self.dataset_source_combo.addItem(
            self.tr("Exported dataset file (data.yaml)"), "yaml"
        )
        self.dataset_source_combo.currentIndexChanged.connect(
            self.on_dataset_source_changed
        )
        source_layout.addWidget(self.dataset_source_combo)
        self.dataset_picker_combo = QComboBox()
        self.dataset_picker_combo.setMinimumWidth(220)
        self.dataset_picker_combo.addItem(
            self.tr("Select a dataset from the dataset center…"), ""
        )
        self.dataset_picker_combo.currentIndexChanged.connect(
            self.on_dataset_picker_changed
        )
        source_layout.addWidget(self.dataset_picker_combo, 1)
        source_layout.addStretch()
        layout.addRow(self.tr("Data source:"), source_layout)

        path_layout = QHBoxLayout()
        self.config_widgets["data"] = CustomLineEdit()
        self.config_widgets["data"].editingFinished.connect(
            self.reload_dataset
        )
        path_layout.addWidget(self.config_widgets["data"])

        self.select_file_btn = SecondaryButton(self.tr("Select YAML…"))
        self.select_file_btn.clicked.connect(self.browse_dataset_file)
        path_layout.addWidget(self.select_file_btn)

        self.select_folder_btn = SecondaryButton(self.tr("Select Folder…"))
        self.select_folder_btn.clicked.connect(self.browse_dataset_folder)
        path_layout.addWidget(self.select_folder_btn)

        open_btn = SecondaryButton(self.tr("Open Folder"))
        open_btn.clicked.connect(self.open_dataset_folder)
        path_layout.addWidget(open_btn)

        refresh_btn = SecondaryButton(self.tr("Refresh"))
        refresh_btn.clicked.connect(lambda: self.reload_dataset(force=True))
        path_layout.addWidget(refresh_btn)
        layout.addRow(self.tr("Dataset:"), path_layout)

        ratio_layout = QHBoxLayout()
        self.config_widgets["dataset_ratio"] = CustomSlider(
            Qt.Orientation.Horizontal
        )
        self.config_widgets["dataset_ratio"].setRange(5, 95)
        self.config_widgets["dataset_ratio"].setValue(80)
        self.dataset_ratio_label = QLabel("0.8")
        self.config_widgets["dataset_ratio"].valueChanged.connect(
            lambda value: self.dataset_ratio_label.setText(
                str(value / 100.0)
            )
        )
        ratio_layout.addWidget(self.config_widgets["dataset_ratio"])
        ratio_layout.addWidget(self.dataset_ratio_label)
        layout.addRow(self.tr("Dataset Ratio:"), ratio_layout)
        group_layout.addWidget(form_widget)

        # The status block is a full-width widget instead of a form field: a
        # wrapped QLabel inside QFormLayout collapses to one clipped line.
        line_height = self.fontMetrics().lineSpacing() + 4
        self.dataset_ratio_hint = QLabel()
        self.dataset_ratio_hint.setWordWrap(True)
        self.dataset_ratio_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.dataset_ratio_hint.setMinimumHeight(line_height)
        self.dataset_ratio_hint.setStyleSheet(
            f"color: {get_theme()['text_secondary']}; " + qss_font(FONT_SMALL)
        )
        group_layout.addWidget(self.dataset_ratio_hint)

        self.dataset_status_label = QLabel()
        self.dataset_status_label.setWordWrap(True)
        self.dataset_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.dataset_status_label.setMinimumHeight(line_height)
        self.dataset_status_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum
        )
        group_layout.addWidget(self.dataset_status_label)

        # Non-blocking status warning (fork.85): non-enabled categories still
        # take part in the class order, so the user must see them before
        # starting a training run.
        self.dataset_status_warning = QLabel()
        self.dataset_status_warning.setWordWrap(True)
        self.dataset_status_warning.setTextFormat(Qt.TextFormat.PlainText)
        self.dataset_status_warning.setMinimumHeight(line_height)
        self.dataset_status_warning.setStyleSheet(
            f"color: {get_theme()['warning_text']}; " + qss_font(FONT_SMALL)
        )
        self.dataset_status_warning.setVisible(False)
        group_layout.addWidget(self.dataset_status_warning)
        parent_layout.addWidget(group)

    def init_dataset_tables(self, parent_layout):
        self.dataset_tabs = QTabWidget()

        overview_page = QWidget()
        overview_layout = QVBoxLayout(overview_page)
        overview_layout.setContentsMargins(0, 4, 0, 0)
        self.overview_table = CustomTable()
        overview_layout.addWidget(self.overview_table)

        # --- split x class matrix (fork.68) ---------------------------
        classes_page = QWidget()
        classes_layout = QVBoxLayout(classes_page)
        classes_layout.setContentsMargins(0, 4, 0, 0)
        class_bar = QHBoxLayout()
        class_bar.setSpacing(6)
        class_bar.addWidget(QLabel(self.tr("Show")))
        self.class_metric_combo = QComboBox()
        self.class_metric_combo.addItem(self.tr("Objects"), "objects")
        self.class_metric_combo.addItem(self.tr("Images"), "images")
        self.class_metric_combo.addItem(
            self.tr("Share of the split (images)"), "share_col"
        )
        self.class_metric_combo.addItem(
            self.tr("Share of the class (images)"), "share_row"
        )
        self.class_metric_combo.currentIndexChanged.connect(
            self.on_class_metric_changed
        )
        class_bar.addWidget(self.class_metric_combo)
        class_bar.addStretch()
        classes_layout.addLayout(class_bar)
        self.class_matrix_hint = QLabel()
        self.class_matrix_hint.setWordWrap(True)
        self.class_matrix_hint.setStyleSheet(
            f"color: {get_theme()['text_secondary']}; " + qss_font(FONT_SMALL)
        )
        classes_layout.addWidget(self.class_matrix_hint)
        self.class_matrix_table = CustomTable()
        self.class_matrix_chart = BarChart()
        self.class_matrix_stack = QStackedWidget()
        self.class_matrix_stack.addWidget(self.class_matrix_table)
        self.class_matrix_stack.addWidget(self.class_matrix_chart)
        self.class_view_switch = ViewModeSwitch(
            labels={"table": self.tr("Table"), "chart": self.tr("Chart")}
        )
        self.class_view_switch.mode_changed.connect(
            lambda mode: self.on_view_mode_changed(
                self.class_matrix_stack, mode
            )
        )
        class_bar.addWidget(self.class_view_switch)
        classes_layout.addWidget(self.class_matrix_stack)

        # --- split x tag matrix (fork.68, database view) --------------
        tags_page = QWidget()
        tags_layout = QVBoxLayout(tags_page)
        tags_layout.setContentsMargins(0, 4, 0, 0)
        tag_bar = QHBoxLayout()
        tag_bar.setSpacing(6)
        tag_bar.addWidget(QLabel(self.tr("Show")))
        self.tag_metric_combo = QComboBox()
        self.tag_metric_combo.addItem(self.tr("Images"), "images")
        self.tag_metric_combo.addItem(
            self.tr("Share of the split (images)"), "share_col"
        )
        self.tag_metric_combo.addItem(
            self.tr("Share of the tag (images)"), "share_row"
        )
        self.tag_metric_combo.currentIndexChanged.connect(
            self.on_tag_metric_changed
        )
        tag_bar.addWidget(self.tag_metric_combo)
        tag_bar.addStretch()
        tags_layout.addLayout(tag_bar)
        self.tags_source_label = QLabel()
        self.tags_source_label.setWordWrap(True)
        self.tags_source_label.setStyleSheet(
            f"color: {get_theme()['text_secondary']}; " + qss_font(FONT_SMALL)
        )
        tags_layout.addWidget(self.tags_source_label)
        self.tag_matrix_table = CustomTable()
        self.tag_matrix_chart = BarChart()
        self.tag_matrix_stack = QStackedWidget()
        self.tag_matrix_stack.addWidget(self.tag_matrix_table)
        self.tag_matrix_stack.addWidget(self.tag_matrix_chart)
        self.tag_view_switch = ViewModeSwitch(
            labels={"table": self.tr("Table"), "chart": self.tr("Chart")}
        )
        self.tag_view_switch.mode_changed.connect(
            lambda mode: self.on_view_mode_changed(
                self.tag_matrix_stack, mode
            )
        )
        tag_bar.addWidget(self.tag_view_switch)
        tags_layout.addWidget(self.tag_matrix_stack)

        # --- class x tag co-occurrence (fork.69, database only) -------
        category_tag_page = QWidget()
        category_tag_layout = QVBoxLayout(category_tag_page)
        category_tag_layout.setContentsMargins(0, 4, 0, 0)
        category_tag_bar = QHBoxLayout()
        category_tag_bar.setSpacing(6)
        category_tag_bar.addWidget(QLabel(self.tr("Show")))
        self.category_tag_metric_combo = QComboBox()
        self.category_tag_metric_combo.addItem(
            self.tr("Co-occurring images"), "count"
        )
        self.category_tag_metric_combo.addItem(
            self.tr("Share of the class (images)"), "share_row"
        )
        self.category_tag_metric_combo.addItem(
            self.tr("Share of the tag (images)"), "share_col"
        )
        self.category_tag_metric_combo.currentIndexChanged.connect(
            self.on_category_tag_metric_changed
        )
        category_tag_bar.addWidget(self.category_tag_metric_combo)
        self.transpose_tag_check = CustomCheckBox(
            self.tr("Swap rows and columns")
        )
        self.transpose_tag_check.stateChanged.connect(
            self.on_category_tag_metric_changed
        )
        category_tag_bar.addWidget(self.transpose_tag_check)
        self.show_all_tags_check = CustomCheckBox(
            self.tr("Show all tags (default: top %d)") % TAG_COLUMN_LIMIT
        )
        self.show_all_tags_check.stateChanged.connect(
            self.on_category_tag_metric_changed
        )
        category_tag_bar.addWidget(self.show_all_tags_check)
        category_tag_bar.addStretch()
        category_tag_layout.addLayout(category_tag_bar)
        self.category_tag_source_label = QLabel()
        self.category_tag_source_label.setWordWrap(True)
        self.category_tag_source_label.setStyleSheet(
            f"color: {get_theme()['text_secondary']}; " + qss_font(FONT_SMALL)
        )
        category_tag_layout.addWidget(self.category_tag_source_label)
        self.category_tag_table = CustomTable()
        self.category_tag_chart = HeatmapChart()
        self.category_tag_stack = QStackedWidget()
        self.category_tag_stack.addWidget(self.category_tag_table)
        self.category_tag_stack.addWidget(self.category_tag_chart)
        self.category_tag_view_switch = ViewModeSwitch(
            labels={"table": self.tr("Table"), "chart": self.tr("Chart")}
        )
        self.category_tag_view_switch.mode_changed.connect(
            lambda mode: self.on_view_mode_changed(
                self.category_tag_stack, mode
            )
        )
        category_tag_bar.addWidget(self.category_tag_view_switch)
        category_tag_layout.addWidget(self.category_tag_stack)

        # --- class mapping -------------------------------------------
        mapping_page = QWidget()
        classes_layout = QVBoxLayout(mapping_page)
        classes_layout.setContentsMargins(0, 4, 0, 0)
        mapping_hint = QLabel(
            self.tr(
                "Map annotation classes to training classes here: select rows "
                "and merge or exclude them, or edit the “Training class” cell "
                "directly. The mapping is written to class_map.yaml next to "
                "the training view."
            )
        )
        mapping_hint.setWordWrap(True)
        mapping_hint.setStyleSheet(
            f"color: {get_theme()['text_secondary']}; " + qss_font(FONT_SMALL)
        )
        classes_layout.addWidget(mapping_hint)

        mapping_toolbar = QHBoxLayout()
        mapping_toolbar.setSpacing(6)
        self.merge_classes_button = SecondaryButton(
            self.tr("Merge Selected…")
        )
        self.merge_classes_button.clicked.connect(
            self.merge_selected_classes
        )
        mapping_toolbar.addWidget(self.merge_classes_button)
        self.exclude_classes_button = SecondaryButton(
            self.tr("Exclude Selected")
        )
        self.exclude_classes_button.clicked.connect(
            self.exclude_selected_classes
        )
        mapping_toolbar.addWidget(self.exclude_classes_button)
        self.reset_mapping_button = SecondaryButton(self.tr("Reset Mapping"))
        self.reset_mapping_button.clicked.connect(self.reset_class_mapping)
        mapping_toolbar.addWidget(self.reset_mapping_button)
        mapping_toolbar.addStretch()
        classes_layout.addLayout(mapping_toolbar)

        self.classes_table = EditableTable()
        self.classes_table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.classes_table.itemChanged.connect(self.on_class_item_changed)
        classes_layout.addWidget(self.classes_table)

        self.mapping_page = mapping_page
        self.class_distribution_page = classes_page
        self.dataset_tabs.addTab(overview_page, self.tr("Overview"))
        self.dataset_tabs.addTab(
            classes_page, self.tr("Class distribution")
        )
        self.dataset_tabs.addTab(tags_page, self.tr("Tag distribution"))
        self.dataset_tabs.addTab(
            category_tag_page, self.tr("Class × tag")
        )
        self.dataset_tabs.addTab(mapping_page, self.tr("Class mapping"))
        parent_layout.addWidget(self.dataset_tabs, 1)

    def browse_dataset_file(self):
        if self.current_data_source() == "database":
            file_path = choose_open_file(
                self,
                self.tr("Select Dataset Database"),
                self.config_widgets["data"].text().strip(),
                self.tr("SQLite Database (*.db);;All Files (*)"),
            )
        else:
            file_path = choose_open_file(
                self,
                self.tr("Select Dataset YAML"),
                "",
                self.tr("YAML Files (*.yaml *.yml);;All Files (*)"),
            )
        if file_path:
            self.set_dataset_path(file_path)

    def browse_dataset_folder(self):
        folder = choose_directory(
            self,
            self.tr("Select Dataset Folder"),
            self.config_widgets["data"].text().strip(),
        )
        if not folder:
            return
        if self.current_data_source() == "database":
            from anylabeling.services.training.dataset.readers.database import (
                locate_dataset_database,
            )

            self.set_dataset_path(
                locate_dataset_database(folder) or folder
            )
            return
        self.set_dataset_path(locate_dataset_yaml(folder) or folder)

    def set_dataset_path(self, path):
        """Set the path and keep the data source in sync with its kind."""

        text = str(path or "")
        if text.lower().endswith(".db"):
            self.set_data_source("database")
        elif text and not os.path.isdir(text):
            # A file that is not a database is a data.yaml (or another label
            # file); the database source would reject it.
            self.set_data_source("yaml")
        self.config_widgets["data"].setText(path)
        self.reload_dataset()

    def open_dataset_folder(self):
        path = self.config_widgets["data"].text().strip()
        if not path:
            return
        if os.path.isfile(path):
            path = os.path.dirname(path)
        if self.current_data_source() == "database":
            # Show the dataset root, not the .db file's directory guess.
            snapshot = self.dataset_snapshot
            if snapshot is not None and snapshot.mode == "database":
                path = snapshot.root
        if os.path.isdir(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def get_current_class_mapping(self):
        return {
            name: dict(entry) for name, entry in self.class_mapping.items()
        }
