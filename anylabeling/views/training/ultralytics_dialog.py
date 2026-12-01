import csv
import datetime
import glob
import os
import platform
import re
import shutil
import subprocess
from types import SimpleNamespace

from PyQt6.QtCore import Qt, QTimer, QSize, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QTabWidget,
    QWidget,
    QPushButton,
    QLabel,
    QMessageBox,
    QScrollArea,
    QGroupBox,
    QHeaderView,
    QInputDialog,
    QFormLayout,
    QGridLayout,
    QProgressBar,
    QTableWidgetItem,
    QTextEdit,
    QApplication,
    QSizePolicy,
    QFrame,
    QStackedWidget,
)

from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.utils.qt import new_icon
from anylabeling.views.labeling.utils.theme import get_theme
from anylabeling.views.training.widgets.ultralytics_widgets import *
from anylabeling.services.auto_training.ultralytics._io import *
from anylabeling.services.auto_training.ultralytics.config import *
from anylabeling.services.auto_training.ultralytics.dataset_breakdown import (
    class_split_grid,
    class_tag_grid,
    heatmap_model,
    objectless_row,
    rows_from_snapshot,
    rows_from_tag_split,
    split_bar_rows,
    tag_split_grid,
)
from anylabeling.views.labeling.utils.dataset_statistics import (
    OBJECTLESS_ROW_LABEL,
)
from anylabeling.services.auto_training.ultralytics.dataset_view import (
    clear_cache as clear_dataset_cache,
    inspect_dataset,
    locate_dataset_yaml,
)
from anylabeling.services.auto_training.ultralytics.exporter import (
    ExportEventRedirector,
    ExportLogRedirector,
    create_auto_labeling_config,
    get_export_manager,
)
from anylabeling.services.auto_training.ultralytics.environment import (
    get_default_training_python,
    get_environment_manager,
    prepare_training_data_directory,
    resolve_training_data_directory,
    resolve_training_python,
)
from anylabeling.services.auto_training.ultralytics.general import (
    resolve_prepared_dataset,
)
from anylabeling.services.auto_training.ultralytics.style import *
from anylabeling.services.auto_training.ultralytics.trainer import (
    TrainingEventRedirector,
    TrainingLogRedirector,
    get_training_manager,
)
from anylabeling.services.auto_training.ultralytics.training_view import (
    build_database_training_view,
    build_training_view,
)
from anylabeling.services.auto_training.ultralytics.validators import (
    validate_basic_config,
)
from anylabeling.views.common.charts import BarChart, HeatmapChart
from anylabeling.views.common.view_mode_switch import ViewModeSwitch
from anylabeling.views.file_dialogs import choose_directory, choose_open_file

#: Split key -> translatable column title.
_SPLIT_TITLES = {
    "train": "Train",
    "val": "Val",
    "test": "Test",
    "none": "None",
}

#: How many tag columns the class × tag grid shows before "Show all tags".
TAG_COLUMN_LIMIT = 30


class _TrainingLogContainer(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.actions_widget = None

    def set_actions_widget(self, actions_widget):
        self.actions_widget = actions_widget
        self._position_actions()

    def _position_actions(self):
        if self.actions_widget is None:
            return
        self.actions_widget.adjustSize()
        x = self.width() - self.actions_widget.width() - 20
        self.actions_widget.move(max(0, x), 8)
        self.actions_widget.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_actions()

    def enterEvent(self, event):
        if self.actions_widget is not None:
            self.actions_widget.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self.actions_widget is not None:
            self.actions_widget.setVisible(False)
        super().leaveEvent(event)


class _TrainingImagesScrollArea(QScrollArea):
    resized = pyqtSignal()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()

    def wheelEvent(self, event):
        scroll_bar = self.horizontalScrollBar()
        if scroll_bar.maximum() <= scroll_bar.minimum():
            super().wheelEvent(event)
            return

        pixel_delta = event.pixelDelta()
        distance = pixel_delta.x() or pixel_delta.y()
        if not distance:
            angle_delta = event.angleDelta()
            distance = angle_delta.x() or angle_delta.y()
        if not distance:
            super().wheelEvent(event)
            return

        scroll_bar.setValue(scroll_bar.value() - distance)
        event.accept()


class UltralyticsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(DEFAULT_WINDOW_TITLE)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.resize(*DEFAULT_WINDOW_SIZE)
        self.setMinimumSize(*DEFAULT_WINDOW_SIZE)

        self.selected_task_type = None
        self.config_widgets = {}
        self.dataset_snapshot = None
        self.class_mapping = {}
        self._mapping_source = None
        self._populating_classes = False
        self._auto_project = True
        self._config_tab_initialized = False
        self._train_tab_initialized = False
        self.task_type_buttons = {}
        self.names = []

        # Training related attributes
        self.log_redirector = TrainingLogRedirector()
        self.log_redirector.log_signal.connect(
            self.append_training_log, Qt.ConnectionType.QueuedConnection
        )
        self.event_redirector = TrainingEventRedirector()
        self.event_redirector.training_event_signal.connect(
            self.on_training_event, Qt.ConnectionType.QueuedConnection
        )
        self.training_manager = get_training_manager()
        self.training_manager.callbacks = [
            self.event_redirector.emit_training_event
        ]

        # Export related attributes
        self.export_log_redirector = ExportLogRedirector()
        self.export_log_redirector.log_signal.connect(
            self.append_training_log, Qt.ConnectionType.QueuedConnection
        )
        self.export_event_redirector = ExportEventRedirector()
        self.export_event_redirector.export_event_signal.connect(
            self.on_export_event, Qt.ConnectionType.QueuedConnection
        )
        self.export_manager = get_export_manager()
        self.export_manager.callbacks = [
            self.export_event_redirector.emit_export_event
        ]
        self.export_dialog = None
        self.exported_onnx_path = None

        self.progress_timer = QTimer()
        self.progress_timer.timeout.connect(self.update_training_progress)
        self.image_timer = QTimer()
        self.image_timer.timeout.connect(self.update_training_images)
        self.current_project_path = None
        self._loaded_existing_model = False
        self._application_closing = False
        self._default_source_fallback = False
        self.training_status = "idle"  # idle, training, completed, error
        self.current_epochs = 0

        saved_config = load_config()
        saved_basic_config = saved_config.get("basic", {})
        if "env" in saved_basic_config:
            configured_python = saved_basic_config.get("env") or None
        else:
            configured_python = get_default_training_python()
        self.training_python_setting = configured_python
        self.external_environment = bool(configured_python)
        self.training_python = resolve_training_python(configured_python)
        self.training_data_directory = resolve_training_data_directory(None)
        self.auto_install_packages = True
        configure_trainer_root_dir(self.training_data_directory)
        self.training_manager.configure_environment(
            configured_python,
            self.auto_install_packages,
        )
        self.export_manager.configure_environment(
            configured_python,
            self.auto_install_packages,
        )
        self.environment_manager = get_environment_manager()
        self.environment_manager.callbacks = [
            self.event_redirector.emit_training_event
        ]
        self.environment_result = None
        self.environment_error = None
        self.environment_error_type = None
        self.environment_ready = False

        self.init_ui()
        self.setStyleSheet(get_ultralytics_dialog_style())
        self.restore_data_source(saved_basic_config)
        self.reload_dataset()
        self.detect_environment()

    def init_ui(self):
        self.data_tab = QWidget()
        self.config_tab = QWidget()
        self.train_tab = QWidget()

        self.tab_widget = QTabWidget()
        self.tab_widget.addTab(self.data_tab, self.tr("Data"))
        self.tab_widget.addTab(self.config_tab, self.tr("Config"))
        self.tab_widget.addTab(self.train_tab, self.tr("Train"))
        self.tab_widget.tabBar().setEnabled(False)
        main_layout = QVBoxLayout(self)
        main_layout.addWidget(self.tab_widget)

        self.init_data_tab()
        self.ensure_train_tab_initialized()

    def ensure_config_tab_initialized(self):
        if self._config_tab_initialized:
            return
        self.init_config_tab()
        self._config_tab_initialized = True

    def ensure_train_tab_initialized(self):
        if self._train_tab_initialized:
            return
        self.init_train_tab()
        self._train_tab_initialized = True

    def save_training_logs_to_file(self):
        """Save training logs to a local file with timestamp"""
        if (
            not hasattr(self, "log_display")
            or not self.log_display.toPlainText().strip()
        ):
            return

        if not os.path.exists(self.current_project_path):
            return
        log_dir_path = os.path.join(self.current_project_path, "logs")
        os.makedirs(log_dir_path, exist_ok=True)

        try:
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"training_log_{self.training_status}_{timestamp}.txt"
            log_file_path = os.path.join(log_dir_path, filename)

            with open(log_file_path, "w", encoding="utf-8") as f:
                f.write(self.log_display.toPlainText())

            logger.info(f"Training logs saved to: {log_file_path}")

        except Exception as e:
            logger.error(f"Failed to save training logs: {str(e)}")

    def load_latest_training_log(self):
        log_pattern = os.path.join(
            self.current_project_path, "logs", "training_log_*.txt"
        )
        log_files = glob.glob(log_pattern)
        if not log_files:
            return False

        try:
            latest_log_file = max(log_files, key=os.path.getmtime)
            with open(latest_log_file, "r", encoding="utf-8") as f:
                self.log_display.setPlainText(f.read())
            return True
        except OSError as e:
            logger.warning(f"Failed to load training logs: {str(e)}")
            return False

    def closeEvent(self, event):
        """Handle window close event"""
        if not self._prepare_to_close(event):
            return

        super().closeEvent(event)

    def _prepare_to_close(self, event):
        background_task_active = (
            self.training_manager.is_training
            or self.export_manager.is_exporting
        )
        if background_task_active and not self._application_closing:
            self.hide()
            event.ignore()
            return False

        if self.training_status in [
            "completed",
            "error",
            "stop",
        ] and not getattr(self, "_loaded_existing_model", False):
            self.save_training_logs_to_file()

        self.clear_cache()
        close_source = getattr(self, "_close_source_database", None)
        if close_source is not None:
            close_source()
        self.environment_manager.cancel()
        return True

    def prepare_for_application_close(self):
        training_active = self.training_manager.is_training
        export_active = self.export_manager.is_exporting
        if training_active or export_active:
            reply = QMessageBox.question(
                self.parent() or self,
                self.tr("Background Task Running"),
                self.tr(
                    "A training or export task is still running. Stop it and exit?"
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False
            if training_active:
                self.training_manager.stop_training(wait=True)
                self.training_status = "stop"
            if export_active:
                self.export_manager.stop_export(wait=True)
        self._application_closing = True
        return True

    def go_to_specific_tab(self, index):
        """Go to specific tab by index"""
        if index >= 1:
            self.ensure_config_tab_initialized()
        if index >= 2:
            self.ensure_train_tab_initialized()
        self.tab_widget.setCurrentIndex(index)

    # Data Tab
    def show_pose_config(self):
        """Show the pose config field"""
        if hasattr(self, "pose_config_label"):
            self.pose_config_label.setVisible(True)
            self.config_widgets["pose_config"].setVisible(True)

            for i in range(self.pose_config_layout.count()):
                widget = self.pose_config_layout.itemAt(i).widget()
                if widget:
                    widget.setVisible(True)

    def hide_pose_config(self):
        """Hide the pose config field"""
        if hasattr(self, "pose_config_label"):
            self.pose_config_label.setVisible(False)
            self.config_widgets["pose_config"].setVisible(False)

            for i in range(self.pose_config_layout.count()):
                widget = self.pose_config_layout.itemAt(i).widget()
                if widget:
                    widget.setVisible(False)

    def on_task_type_selected(self, task_type):
        normalized_task_type = None
        for task in TASK_TYPES:
            if task.lower() == task_type.lower():
                normalized_task_type = task
                break

        if normalized_task_type is None:
            logger.warning(f"Unknown task type: {task_type}")
            return

        task_type = normalized_task_type

        if task_type not in self.task_type_buttons:
            logger.warning(f"Task type button not found: {task_type}")
            return

        if self.selected_task_type == task_type:
            self.selected_task_type = None
            self.task_type_buttons[task_type].set_selected(False)
            self.hide_pose_config()
        else:
            if self.selected_task_type:
                self.task_type_buttons[self.selected_task_type].set_selected(
                    False
                )
            self.selected_task_type = task_type
            self.task_type_buttons[task_type].set_selected(True)

            if task_type.lower() == "pose":
                self.show_pose_config()
            else:
                self.hide_pose_config()

        self.apply_default_project()

    def apply_default_project(self):
        """Point ``project`` at the per task default while it is untouched."""

        if "project" not in self.config_widgets:
            return
        if not self._auto_project:
            return
        task = (
            self.selected_task_type.lower()
            if self.selected_task_type
            else "detect"
        )
        self.config_widgets["project"].setText(
            os.path.join(get_default_project_dir(), task)
        )

    def create_task_handler(self, task_type):
        def handler():
            self.on_task_type_selected(task_type)

        return handler

    def init_task_configuration(self, parent_layout):
        config_widget = QWidget()
        config_layout = QVBoxLayout(config_widget)

        task_type_layout = QHBoxLayout()
        task_type_layout.addWidget(QLabel(self.tr("Task Type:")))
        for task_type in TASK_TYPES:
            button = CustomQPushButton(self.tr(task_type))
            button.clicked.connect(self.create_task_handler(task_type))
            task_type_layout.addWidget(button)
            self.task_type_buttons[task_type] = button

        task_type_layout.addStretch()
        config_layout.addLayout(task_type_layout)
        parent_layout.addWidget(config_widget)

    # -- dataset tab -------------------------------------------------------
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

        from anylabeling.services.auto_training.ultralytics.db_dataset import (
            locate_dataset_database,
        )

        if path and locate_dataset_database(path):
            return True
        if self.dataset_center_entries():
            return True
        root = getattr(self.parent(), "dataset_root", None)
        return bool(root and locate_dataset_database(root))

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
        from anylabeling.services.auto_training.ultralytics.db_dataset import (
            locate_dataset_database,
            snapshot_from_repository,
        )
        from anylabeling.services.dataset.connection import DatasetDatabase
        from anylabeling.services.dataset.repository import DatasetRepository

        database_path = locate_dataset_database(path)
        if database_path is None:
            self.dataset_snapshot = None
            self._clear_dataset_tables()
            self.dataset_status_label.setText(
                self.tr(
                    "No dataset database found at %s; pick the dataset folder "
                    "that contains xanylabeling.db or the .db file itself."
                )
                % (path or "")
            )
            self.update_ratio_state(None)
            return
        try:
            database = DatasetDatabase.open_for_reading(database_path)
            repository = DatasetRepository(database)
            snapshot = snapshot_from_repository(repository)
        except Exception as error:  # noqa: BLE001 - surfaced to the operator
            logger.exception("Failed to open the dataset database")
            self.dataset_snapshot = None
            self._clear_dataset_tables()
            self.dataset_status_label.setText(
                self.tr("Dataset error: %s") % error
            )
            self.update_ratio_state(None)
            return
        self.source_database = database
        self.source_repository = repository
        self.dataset_snapshot = snapshot
        self.sync_class_mapping(snapshot)
        self.load_overview_rows(snapshot)
        self.load_mapping_rows(snapshot)
        self.load_class_matrix(snapshot)
        self.load_tag_matrix(snapshot)
        self.load_category_tag_rows(snapshot)
        self.dataset_status_label.setText(
            self.describe_dataset(snapshot)
        )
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
        self.export_hint.setVisible(False)
        self.update_ratio_state(snapshot)

    def _dataset_path_for_inspection(self, path):
        """Resolve path variants (for example WSL UNC paths) before reading."""

        resolved, _ = resolve_prepared_dataset(path)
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
        self.append_training_log(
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
        self.append_training_log(
            "Excluded classes: " + ", ".join(names)
        )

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
            f"color: {get_theme()['text_secondary']}; font-size: 11px;"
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
            f"color: {get_theme()['text_secondary']}; font-size: 11px;"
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
            f"color: {get_theme()['text_secondary']}; font-size: 11px;"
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
            f"color: {get_theme()['text_secondary']}; font-size: 11px;"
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
            f"color: {get_theme()['text_secondary']}; font-size: 11px;"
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
            from anylabeling.services.auto_training.ultralytics.db_dataset import (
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

    def proceed_to_config(self):
        if not self.config_widgets["data"].text().strip():
            QMessageBox.warning(
                self,
                self.tr("Validation Error"),
                self.tr(
                    "Select the training dataset first: export the project "
                    "with the Export menu, then pick data.yaml here."
                ),
            )
            return
        self.ensure_config_tab_initialized()
        self.go_to_specific_tab(1)

    def init_data_actions(self, parent_layout):
        actions_layout = QHBoxLayout()
        actions_layout.addStretch()

        self.next_button = PrimaryButton(self.tr("Next"))
        self.next_button.clicked.connect(self.proceed_to_config)
        actions_layout.addWidget(self.next_button)
        parent_layout.addLayout(actions_layout)

    def init_data_tab(self):
        layout = QVBoxLayout(self.data_tab)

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

        self.init_data_actions(layout)

    # Config Tab
    def browse_model_file(self):
        file_path = choose_open_file(
            self,
            self.tr("Select Model File"),
            "",
            "Model Files (*.pt);;All Files (*)",
        )
        if file_path:
            self.config_widgets["model"].setText(file_path)

    def browse_pose_config_file(self):
        file_path = choose_open_file(
            self,
            self.tr("Select Pose Config File"),
            "",
            "YAML Files (*.yaml *.yml);;All Files (*)",
        )
        if file_path:
            self.config_widgets["pose_config"].setText(file_path)

    def browse_training_environment(self):
        current_path = self.config_widgets["env"].text().strip()
        file_path = choose_open_file(
            self,
            self.tr("Select Python Executable"),
            current_path,
            self.tr("All Files (*)"),
        )
        if file_path:
            self.config_widgets["env"].setText(file_path)
            self.configure_training_environment(file_path)

    def configure_training_environment(self, value):
        configured_python = value.strip() if isinstance(value, str) else ""
        configured_python = configured_python or None
        if configured_python == self.training_python_setting:
            return False

        self.training_python_setting = configured_python
        self.external_environment = bool(configured_python)
        self.training_python = resolve_training_python(configured_python)
        self.training_manager.configure_environment(
            configured_python, self.auto_install_packages
        )
        self.export_manager.configure_environment(
            configured_python, self.auto_install_packages
        )
        self.detect_environment()
        return True

    def setup_cuda_checkboxes(self, gpus, selected_indices=None):
        if not hasattr(self, "_cuda_layout") or not self._cuda_layout:
            if self.device_checkboxes.layout() is None:
                self._cuda_layout = QHBoxLayout(self.device_checkboxes)
            else:
                self._cuda_layout = self.device_checkboxes.layout()
            self._cuda_layout.setContentsMargins(0, 0, 0, 0)
            self._cuda_layout.setSpacing(5)
        else:
            while self._cuda_layout.count():
                child = self._cuda_layout.takeAt(0)
                if child.widget():
                    child.widget().setParent(None)

        for gpu in gpus:
            index = gpu["index"]
            checkbox = CustomCheckBox(
                self.tr("GPU %d: %s") % (index, gpu["name"])
            )
            checkbox.setProperty("gpu_index", index)
            checkbox.setMaximumHeight(20)
            is_available = bool(gpu.get("available"))
            checkbox.setChecked(
                is_available
                and (selected_indices is None or index in selected_indices)
            )
            checkbox.setEnabled(is_available)
            if gpu.get("error"):
                checkbox.setToolTip(gpu["error"])
            self._cuda_layout.addWidget(checkbox)

    def on_device_changed(self, device_text):
        self.device_checkboxes.setVisible(
            device_text == "cuda"
            and bool(self.environment_result)
            and bool(self.environment_result.get("cuda_available"))
        )

    def apply_environment_result(self):
        if "device" not in self.config_widgets:
            return
        device_widget = self.config_widgets["device"]
        device_widget.blockSignals(True)
        device_widget.clear()
        if self.environment_ready and self.environment_result:
            result = self.environment_result
            preferred = getattr(self, "_pending_device_selection", None)
            preferred_is_valid = False
            if result.get("cuda_available"):
                device_widget.addItem("cuda")
                selected_indices = None
                if preferred and preferred[0] == "cuda":
                    available_indices = {
                        gpu["index"]
                        for gpu in result.get("gpus", [])
                        if gpu.get("available")
                    }
                    selected_indices = set(preferred[1])
                    preferred_is_valid = bool(selected_indices) and (
                        selected_indices <= available_indices
                    )
                self.setup_cuda_checkboxes(
                    result.get("gpus", []),
                    selected_indices if preferred_is_valid else None,
                )
            if result.get("mps_available"):
                device_widget.addItem("mps")
                preferred_is_valid = preferred_is_valid or bool(
                    preferred and preferred[0] == "mps"
                )
            if result.get("cpu_available"):
                device_widget.addItem("cpu")
                preferred_is_valid = preferred_is_valid or bool(
                    preferred and preferred[0] == "cpu"
                )
            if preferred and preferred_is_valid:
                device_widget.setCurrentText(preferred[0])
            elif preferred and result.get("cpu_available"):
                device_widget.setCurrentText("cpu")
            self._pending_device_selection = None
            device_widget.setEnabled(device_widget.count() > 0)
        else:
            device_widget.addItem(
                self.tr("Unavailable")
                if self.environment_error
                else self.tr("Detecting...")
            )
            device_widget.setEnabled(False)
        device_widget.blockSignals(False)
        self.on_device_changed(device_widget.currentText())
        if hasattr(self, "start_training_button"):
            self.start_training_button.setEnabled(self.environment_ready)

    def detect_environment(self):
        if self.environment_ready and "device" in getattr(
            self, "config_widgets", {}
        ):
            device = self.config_widgets["device"].currentText()
            selected_indices = []
            if device == "cuda" and self.device_checkboxes.layout():
                for index in range(self.device_checkboxes.layout().count()):
                    widget = (
                        self.device_checkboxes.layout().itemAt(index).widget()
                    )
                    if widget and widget.isEnabled() and widget.isChecked():
                        selected_indices.append(
                            int(widget.property("gpu_index"))
                        )
                if not selected_indices:
                    device = "cpu"
            self._pending_device_selection = (
                device,
                tuple(selected_indices),
            )
        self.environment_result = None
        self.environment_error = None
        self.environment_error_type = None
        self.environment_ready = False
        self.apply_environment_result()
        self.environment_manager.probe(
            self.training_python,
            self.auto_install_packages,
            external_environment=self.external_environment,
        )

    def init_basic_settings(self, parent_layout):
        group = QGroupBox(self.tr("Basic Settings"))
        layout = QFormLayout(group)
        layout.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow
        )
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)

        self.config_widgets["project"] = CustomLineEdit()
        selected_task_type = (
            self.selected_task_type.lower()
            if self.selected_task_type
            else "detect"
        )
        text_project = os.path.join(
            get_default_project_dir(), selected_task_type
        )
        self.config_widgets["project"].setText(text_project)
        self.config_widgets["project"].textEdited.connect(
            self._on_project_edited
        )
        layout.addRow(self.tr("Project:"), self.config_widgets["project"])

        self.config_widgets["name"] = CustomLineEdit()
        self.config_widgets["name"].setText("exp")
        layout.addRow(self.tr("Name:"), self.config_widgets["name"])

        env_layout = QHBoxLayout()
        self.config_widgets["env"] = CustomLineEdit()
        self.config_widgets["env"].setText(self.training_python_setting or "")
        self.config_widgets["env"].editingFinished.connect(
            lambda: self.configure_training_environment(
                self.config_widgets["env"].text()
            )
        )
        env_browse_btn = SecondaryButton(self.tr("Browse"))
        env_browse_btn.clicked.connect(self.browse_training_environment)
        env_layout.addWidget(self.config_widgets["env"])
        env_layout.addWidget(env_browse_btn)
        layout.addRow(self.tr("Env:"), env_layout)

        model_layout = QHBoxLayout()
        self.config_widgets["model"] = CustomLineEdit()
        model_browse_btn = SecondaryButton(self.tr("Browse"))
        model_browse_btn.clicked.connect(self.browse_model_file)
        model_layout.addWidget(self.config_widgets["model"])
        model_layout.addWidget(model_browse_btn)
        layout.addRow(self.tr("Model:"), model_layout)

        pose_config_layout = QHBoxLayout()
        self.config_widgets["pose_config"] = CustomLineEdit()
        pose_config_browse_btn = SecondaryButton(self.tr("Browse"))
        pose_config_browse_btn.clicked.connect(self.browse_pose_config_file)
        pose_config_layout.addWidget(self.config_widgets["pose_config"])
        pose_config_layout.addWidget(pose_config_browse_btn)

        self.pose_config_label = QLabel(self.tr("Pose Config:"))
        layout.addRow(self.pose_config_label, pose_config_layout)
        self.pose_config_layout = pose_config_layout

        self.pose_config_label.setVisible(False)
        self.config_widgets["pose_config"].setVisible(False)
        pose_config_browse_btn.setVisible(False)

        device_layout = QHBoxLayout()
        self.config_widgets["device"] = CustomComboBox()
        self.device_checkboxes = QWidget()
        self.device_checkboxes.setVisible(False)
        self.config_widgets["device"].currentTextChanged.connect(
            self.on_device_changed
        )
        device_layout.addWidget(self.config_widgets["device"])
        device_layout.addWidget(self.device_checkboxes)
        layout.addRow(self.tr("Device:"), device_layout)
        self.apply_environment_result()

        parent_layout.addWidget(group)

    def _on_project_edited(self, _text):
        """Stop overriding the project path once the operator types in it."""

        self._auto_project = False

    def toggle_advanced_settings(self):
        """Toggle the visibility of advanced settings"""
        if self.advanced_content_widget.isVisible():
            self.advanced_content_widget.setVisible(False)
            self.advanced_toggle_btn.setIcon(
                QIcon(new_icon("caret-down", "svg"))
            )
        else:
            self.advanced_content_widget.setVisible(True)
            self.advanced_toggle_btn.setIcon(
                QIcon(new_icon("caret-up", "svg"))
            )

    def init_train_settings(self, parent_layout):
        group = QGroupBox(self.tr("Train Settings"))
        layout = QVBoxLayout(group)

        # Basic settings
        basic_group = QGroupBox(self.tr("Basic"))
        basic_layout = QHBoxLayout(basic_group)
        basic_layout.addWidget(QLabel(self.tr("Epochs:")))
        self.config_widgets["epochs"] = CustomSpinBox()
        self.config_widgets["epochs"].setRange(1, 10000)
        self.config_widgets["epochs"].setValue(
            DEFAULT_TRAINING_CONFIG["epochs"]
        )
        basic_layout.addWidget(self.config_widgets["epochs"])

        basic_layout.addWidget(QLabel(self.tr("Batch:")))
        self.config_widgets["batch"] = CustomSpinBox()
        self.config_widgets["batch"].setRange(-1, 8192)
        self.config_widgets["batch"].setValue(DEFAULT_TRAINING_CONFIG["batch"])
        basic_layout.addWidget(self.config_widgets["batch"])

        basic_layout.addWidget(QLabel(self.tr("Image Size:")))
        self.config_widgets["imgsz"] = CustomSpinBox()
        self.config_widgets["imgsz"].setRange(32, 8192)
        self.config_widgets["imgsz"].setValue(DEFAULT_TRAINING_CONFIG["imgsz"])
        basic_layout.addWidget(self.config_widgets["imgsz"])

        basic_layout.addWidget(QLabel(self.tr("Workers:")))
        self.config_widgets["workers"] = CustomSpinBox()
        self.config_widgets["workers"].setRange(0, NUM_WORKERS)
        self.config_widgets["workers"].setValue(
            DEFAULT_TRAINING_CONFIG["workers"]
        )
        basic_layout.addWidget(self.config_widgets["workers"])

        self.config_widgets["single_cls"] = CustomCheckBox(
            self.tr("Single Class")
        )
        self.config_widgets["single_cls"].setChecked(
            DEFAULT_TRAINING_CONFIG["single_cls"]
        )
        basic_layout.addWidget(self.config_widgets["single_cls"])

        basic_layout.addStretch()
        layout.addWidget(basic_group)

        # Advanced settings
        advanced_container = QWidget()
        advanced_container_layout = QVBoxLayout(advanced_container)
        advanced_container_layout.setContentsMargins(0, 0, 0, 0)

        header_widget = QWidget()
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(5)

        advanced_label = QLabel(self.tr("Advanced Settings"))
        advanced_label.setStyleSheet("font-weight: bold;")
        header_layout.addWidget(advanced_label)

        # Collapse/Expand button
        self.advanced_toggle_btn = QPushButton()
        self.advanced_toggle_btn.setFixedSize(*ICON_SIZE_NORMAL)
        self.advanced_toggle_btn.setStyleSheet(get_advanced_toggle_btn_style())
        self.advanced_toggle_btn.setIcon(QIcon(new_icon("caret-down", "svg")))
        self.advanced_toggle_btn.clicked.connect(self.toggle_advanced_settings)
        header_layout.addWidget(self.advanced_toggle_btn)
        header_layout.addStretch()
        advanced_container_layout.addWidget(header_widget)

        self.advanced_content_widget = QWidget()
        self.advanced_content_widget.setVisible(False)
        advanced_layout = QVBoxLayout(self.advanced_content_widget)

        # 1. Training Strategy
        strategy_group = QGroupBox(self.tr("Training Strategy"))
        strat_layout = QHBoxLayout(strategy_group)
        strat_layout.addWidget(QLabel(self.tr("Time (h):")))
        self.config_widgets["time"] = CustomDoubleSpinBox()
        self.config_widgets["time"].setValue(DEFAULT_TRAINING_CONFIG["time"])
        self.config_widgets["time"].setSpecialValueText(self.tr("None"))
        strat_layout.addWidget(self.config_widgets["time"])

        strat_layout.addWidget(QLabel(self.tr("Patience:")))
        self.config_widgets["patience"] = CustomSpinBox()
        self.config_widgets["patience"].setRange(1, 10000)
        self.config_widgets["patience"].setValue(
            DEFAULT_TRAINING_CONFIG["patience"]
        )
        strat_layout.addWidget(self.config_widgets["patience"])

        strat_layout.addWidget(QLabel(self.tr("Close Mosaic:")))
        self.config_widgets["close_mosaic"] = CustomSpinBox()
        self.config_widgets["close_mosaic"].setRange(0, 1000)
        self.config_widgets["close_mosaic"].setValue(
            DEFAULT_TRAINING_CONFIG["close_mosaic"]
        )
        strat_layout.addWidget(self.config_widgets["close_mosaic"])

        strat_layout.addWidget(QLabel(self.tr("Optimizer:")))
        self.config_widgets["optimizer"] = CustomComboBox()
        self.config_widgets["optimizer"].addItems(OPTIMIZER_OPTIONS)
        strat_layout.addWidget(self.config_widgets["optimizer"])

        self.config_widgets["cos_lr"] = CustomCheckBox(self.tr("Cosine LR"))
        self.config_widgets["cos_lr"].setChecked(
            DEFAULT_TRAINING_CONFIG["cos_lr"]
        )
        strat_layout.addWidget(self.config_widgets["cos_lr"])
        self.config_widgets["amp"] = CustomCheckBox(self.tr("AMP"))
        self.config_widgets["amp"].setChecked(DEFAULT_TRAINING_CONFIG["amp"])
        strat_layout.addWidget(self.config_widgets["amp"])
        self.config_widgets["multi_scale"] = CustomCheckBox(
            self.tr("Multi Scale")
        )
        self.config_widgets["multi_scale"].setChecked(
            DEFAULT_TRAINING_CONFIG["multi_scale"]
        )
        strat_layout.addWidget(self.config_widgets["multi_scale"])
        strat_layout.addStretch()
        advanced_layout.addWidget(strategy_group)

        # 2. Learning Rate
        lr_group = QGroupBox(self.tr("Learning Rate"))
        lr_layout = QHBoxLayout(lr_group)
        lr_layout.addWidget(QLabel(self.tr("LR0:")))
        self.config_widgets["lr0"] = CustomDoubleSpinBox()
        self.config_widgets["lr0"].setDecimals(6)
        self.config_widgets["lr0"].setValue(DEFAULT_TRAINING_CONFIG["lr0"])
        lr_layout.addWidget(self.config_widgets["lr0"])

        lr_layout.addWidget(QLabel(self.tr("LRF:")))
        self.config_widgets["lrf"] = CustomDoubleSpinBox()
        self.config_widgets["lrf"].setDecimals(6)
        self.config_widgets["lrf"].setValue(DEFAULT_TRAINING_CONFIG["lrf"])
        lr_layout.addWidget(self.config_widgets["lrf"])

        lr_layout.addWidget(QLabel(self.tr("Momentum:")))
        self.config_widgets["momentum"] = CustomDoubleSpinBox()
        self.config_widgets["momentum"].setDecimals(3)
        self.config_widgets["momentum"].setValue(
            DEFAULT_TRAINING_CONFIG["momentum"]
        )
        lr_layout.addWidget(self.config_widgets["momentum"])

        lr_layout.addWidget(QLabel(self.tr("Weight Decay:")))
        self.config_widgets["weight_decay"] = CustomDoubleSpinBox()
        self.config_widgets["weight_decay"].setDecimals(6)
        self.config_widgets["weight_decay"].setValue(
            DEFAULT_TRAINING_CONFIG["weight_decay"]
        )
        lr_layout.addWidget(self.config_widgets["weight_decay"])
        lr_layout.addStretch()
        advanced_layout.addWidget(lr_group)

        # 3. Warmup Parameters
        warmup_group = QGroupBox(self.tr("Warmup Parameters"))
        warmup_layout = QHBoxLayout(warmup_group)
        warmup_layout.addWidget(QLabel(self.tr("Warmup Epochs:")))
        self.config_widgets["warmup_epochs"] = CustomDoubleSpinBox()
        self.config_widgets["warmup_epochs"].setDecimals(1)
        self.config_widgets["warmup_epochs"].setValue(
            DEFAULT_TRAINING_CONFIG["warmup_epochs"]
        )
        warmup_layout.addWidget(self.config_widgets["warmup_epochs"])

        warmup_layout.addWidget(QLabel(self.tr("Warmup Momentum:")))
        self.config_widgets["warmup_momentum"] = CustomDoubleSpinBox()
        self.config_widgets["warmup_momentum"].setDecimals(3)
        self.config_widgets["warmup_momentum"].setValue(
            DEFAULT_TRAINING_CONFIG["warmup_momentum"]
        )
        warmup_layout.addWidget(self.config_widgets["warmup_momentum"])

        warmup_layout.addWidget(QLabel(self.tr("Warmup Bias LR:")))
        self.config_widgets["warmup_bias_lr"] = CustomDoubleSpinBox()
        self.config_widgets["warmup_bias_lr"].setDecimals(3)
        self.config_widgets["warmup_bias_lr"].setValue(
            DEFAULT_TRAINING_CONFIG["warmup_bias_lr"]
        )
        warmup_layout.addWidget(self.config_widgets["warmup_bias_lr"])
        warmup_layout.addStretch()
        advanced_layout.addWidget(warmup_group)

        # 4. Augmentation Settings
        augment_group = QGroupBox(self.tr("Augmentation Settings"))
        augment_layout = QVBoxLayout(augment_group)
        augment_params = [
            (
                "hsv_h",
                self.tr("HSV Hue:"),
                DEFAULT_TRAINING_CONFIG["hsv_h"],
                0.0,
                1.0,
                3,
            ),
            (
                "hsv_s",
                self.tr("HSV Saturation:"),
                DEFAULT_TRAINING_CONFIG["hsv_s"],
                0.0,
                1.0,
                3,
            ),
            (
                "hsv_v",
                self.tr("HSV Value:"),
                DEFAULT_TRAINING_CONFIG["hsv_v"],
                0.0,
                1.0,
                3,
            ),
            (
                "degrees",
                self.tr("Rotation Degrees:"),
                DEFAULT_TRAINING_CONFIG["degrees"],
                -180.0,
                180.0,
                1,
            ),
            (
                "translate",
                self.tr("Translate:"),
                DEFAULT_TRAINING_CONFIG["translate"],
                0.0,
                1.0,
                3,
            ),
            (
                "scale",
                self.tr("Scale:"),
                DEFAULT_TRAINING_CONFIG["scale"],
                0.0,
                2.0,
                3,
            ),
            (
                "shear",
                self.tr("Shear:"),
                DEFAULT_TRAINING_CONFIG["shear"],
                -45.0,
                45.0,
                1,
            ),
            (
                "perspective",
                self.tr("Perspective:"),
                DEFAULT_TRAINING_CONFIG["perspective"],
                0.0,
                0.001,
                6,
            ),
        ]

        grid_layout = QGridLayout()
        grid_layout.setHorizontalSpacing(10)
        grid_layout.setVerticalSpacing(5)
        for i, (
            param,
            label,
            default,
            min_val,
            max_val,
            decimals,
        ) in enumerate(augment_params):
            row = i // 4
            col = (i % 4) * 2

            label_widget = QLabel(label)
            label_widget.setMinimumWidth(80)
            grid_layout.addWidget(label_widget, row, col)

            widget = CustomDoubleSpinBox()
            widget.setRange(min_val, max_val)
            widget.setDecimals(decimals)
            widget.setValue(default)
            widget.setMinimumWidth(80)
            self.config_widgets[param] = widget
            grid_layout.addWidget(widget, row, col + 1)

        for col in range(8, 10):
            grid_layout.setColumnStretch(col, 1)
        augment_layout.addLayout(grid_layout)
        advanced_layout.addWidget(augment_group)

        # 5. Regularization
        reg_group = QGroupBox(self.tr("Regularization"))
        reg_layout = QHBoxLayout(reg_group)
        reg_layout.addWidget(QLabel(self.tr("Dropout:")))
        self.config_widgets["dropout"] = CustomDoubleSpinBox()
        self.config_widgets["dropout"].setDecimals(3)
        self.config_widgets["dropout"].setValue(
            DEFAULT_TRAINING_CONFIG["dropout"]
        )
        reg_layout.addWidget(self.config_widgets["dropout"])

        reg_layout.addWidget(QLabel(self.tr("Fraction:")))
        self.config_widgets["fraction"] = CustomDoubleSpinBox()
        self.config_widgets["fraction"].setDecimals(3)
        self.config_widgets["fraction"].setValue(
            DEFAULT_TRAINING_CONFIG["fraction"]
        )
        reg_layout.addWidget(self.config_widgets["fraction"])

        self.config_widgets["rect"] = CustomCheckBox(self.tr("Rectangular"))
        self.config_widgets["rect"].setChecked(DEFAULT_TRAINING_CONFIG["rect"])
        reg_layout.addWidget(self.config_widgets["rect"])
        reg_layout.addStretch()
        advanced_layout.addWidget(reg_group)

        # 6. Loss Weights
        loss_group = QGroupBox(self.tr("Loss Weights"))
        loss_layout = QHBoxLayout(loss_group)
        loss_layout.addWidget(QLabel(self.tr("Box:")))
        self.config_widgets["box"] = CustomDoubleSpinBox()
        self.config_widgets["box"].setDecimals(2)
        self.config_widgets["box"].setValue(DEFAULT_TRAINING_CONFIG["box"])
        loss_layout.addWidget(self.config_widgets["box"])

        loss_layout.addWidget(QLabel(self.tr("Cls:")))
        self.config_widgets["cls"] = CustomDoubleSpinBox()
        self.config_widgets["cls"].setDecimals(2)
        self.config_widgets["cls"].setValue(DEFAULT_TRAINING_CONFIG["cls"])
        loss_layout.addWidget(self.config_widgets["cls"])

        loss_layout.addWidget(QLabel(self.tr("DFL:")))
        self.config_widgets["dfl"] = CustomDoubleSpinBox()
        self.config_widgets["dfl"].setDecimals(2)
        self.config_widgets["dfl"].setValue(DEFAULT_TRAINING_CONFIG["dfl"])
        loss_layout.addWidget(self.config_widgets["dfl"])

        loss_layout.addWidget(QLabel(self.tr("Pose:")))
        self.config_widgets["pose"] = CustomDoubleSpinBox()
        self.config_widgets["pose"].setDecimals(2)
        self.config_widgets["pose"].setValue(DEFAULT_TRAINING_CONFIG["pose"])
        loss_layout.addWidget(self.config_widgets["pose"])

        loss_layout.addWidget(QLabel(self.tr("Kobj:")))
        self.config_widgets["kobj"] = CustomDoubleSpinBox()
        self.config_widgets["kobj"].setDecimals(2)
        self.config_widgets["kobj"].setValue(DEFAULT_TRAINING_CONFIG["kobj"])
        loss_layout.addWidget(self.config_widgets["kobj"])
        loss_layout.addStretch()
        advanced_layout.addWidget(loss_group)

        # 7. Checkpoint and Validation
        ckpt_group = QGroupBox(self.tr("Checkpoint and Validation"))
        ckpt_layout = QHBoxLayout(ckpt_group)
        ckpt_layout.addWidget(QLabel(self.tr("Save Period:")))
        self.config_widgets["save_period"] = CustomSpinBox()
        self.config_widgets["save_period"].setRange(-1, 1000)
        self.config_widgets["save_period"].setValue(
            DEFAULT_TRAINING_CONFIG["save_period"]
        )
        self.config_widgets["save_period"].setSpecialValueText(
            self.tr("Disabled")
        )
        ckpt_layout.addWidget(self.config_widgets["save_period"])

        self.config_widgets["val"] = CustomCheckBox(self.tr("Validation"))
        self.config_widgets["val"].setChecked(DEFAULT_TRAINING_CONFIG["val"])
        ckpt_layout.addWidget(self.config_widgets["val"])
        self.config_widgets["plots"] = CustomCheckBox(self.tr("Plots"))
        self.config_widgets["plots"].setChecked(
            DEFAULT_TRAINING_CONFIG["plots"]
        )
        ckpt_layout.addWidget(self.config_widgets["plots"])
        self.config_widgets["save"] = CustomCheckBox(self.tr("Save"))
        self.config_widgets["save"].setChecked(DEFAULT_TRAINING_CONFIG["save"])
        ckpt_layout.addWidget(self.config_widgets["save"])
        self.config_widgets["resume"] = CustomCheckBox(self.tr("Resume"))
        self.config_widgets["resume"].setChecked(
            DEFAULT_TRAINING_CONFIG["resume"]
        )
        ckpt_layout.addWidget(self.config_widgets["resume"])
        self.config_widgets["cache"] = CustomCheckBox(self.tr("Cache"))
        self.config_widgets["cache"].setChecked(
            DEFAULT_TRAINING_CONFIG["cache"]
        )
        ckpt_layout.addWidget(self.config_widgets["cache"])
        ckpt_layout.addStretch()
        advanced_layout.addWidget(ckpt_group)

        advanced_container_layout.addWidget(self.advanced_content_widget)
        layout.addWidget(advanced_container)
        parent_layout.addWidget(group)

    def load_config_to_ui(self, config, skip=()):
        def set_widget_value(key, value):
            if key not in self.config_widgets:
                return

            widget = self.config_widgets[key]
            widget_type = type(widget).__name__

            try:
                if widget_type == "CustomLineEdit":
                    widget.setText(str(value) if value is not None else "")
                elif widget_type in ["CustomSpinBox", "CustomDoubleSpinBox"]:
                    widget.setValue(value)
                elif widget_type == "CustomComboBox":
                    if isinstance(value, str):
                        index = widget.findText(value)
                        if index >= 0:
                            widget.setCurrentIndex(index)
                    else:
                        widget.setCurrentIndex(value)
                elif widget_type == "CustomCheckBox":
                    widget.setChecked(bool(value))
                elif widget_type == "CustomSlider":
                    widget.setValue(value)
            except Exception as e:
                logger.warning(f"Failed to set value for widget {key}: {e}")

        sections_to_process = [
            "basic",
            "train",
            "augment",
            "strategy",
            "learning_rate",
            "warmup",
            "regularization",
            "loss_weights",
            "checkpoint",
        ]
        for section in sections_to_process:
            if section in config:
                for key, value in config[section].items():
                    if key in skip:
                        continue
                    if key == "dataset_ratio":
                        if 0 <= value <= 1:
                            self.config_widgets[key].setValue(int(value * 100))
                            self.dataset_ratio_label.setText(str(value))
                        else:
                            self.config_widgets[key].setValue(int(value))
                            self.dataset_ratio_label.setText(
                                str(value / 100.0)
                            )
                    elif key == "device":
                        index = self.config_widgets[key].findText(str(value))
                        if index >= 0:
                            self.config_widgets[key].setCurrentIndex(index)
                            self.on_device_changed(str(value))
                    elif key == "optimizer":
                        index = self.config_widgets[key].findText(str(value))
                        if index >= 0:
                            self.config_widgets[key].setCurrentIndex(index)
                    elif key == "pose_config":
                        if value:
                            self.config_widgets[key].setText(value)
                    else:
                        set_widget_value(key, value)

        for key, value in config.items():
            if key in skip:
                continue
            if key not in sections_to_process and key in self.config_widgets:
                set_widget_value(key, value)

        basic_config = config.get("basic", {})
        if "env" in basic_config:
            self.configure_training_environment(basic_config["env"])
        self.reload_dataset()

    def import_config(self):
        file_path = choose_open_file(
            self,
            self.tr("Import Config"),
            "",
            "JSON Files (*.json);;All Files (*)",
        )
        if file_path:
            config = load_config_from_file(file_path)
            if config:
                self.load_config_to_ui(config)
                QMessageBox.information(
                    self,
                    self.tr("Success"),
                    self.tr("Config imported successfully"),
                )
            else:
                QMessageBox.warning(
                    self, self.tr("Error"), self.tr("Failed to import config")
                )

    def get_current_config(self):
        def get_widget_value(key):
            if key not in self.config_widgets:
                return None
            widget = self.config_widgets[key]
            widget_type = type(widget).__name__
            try:
                if widget_type == "CustomLineEdit":
                    return widget.text()
                elif widget_type in ["CustomSpinBox", "CustomDoubleSpinBox"]:
                    return widget.value()
                elif widget_type == "CustomComboBox":
                    return widget.currentText()
                elif widget_type == "CustomCheckBox":
                    return widget.isChecked()
                elif widget_type == "CustomSlider":
                    return widget.value()
            except Exception:
                return None
            return None

        config = {
            "basic": {
                "project": get_widget_value("project"),
                "name": get_widget_value("name"),
                "env": get_widget_value("env").strip(),
                "model": get_widget_value("model").strip('"'),
                "data": get_widget_value("data").strip('"'),
                "data_source": self.current_data_source(),
                "device": get_widget_value("device"),
                "dataset_ratio": (
                    get_widget_value("dataset_ratio") / 100.0
                    if get_widget_value("dataset_ratio") is not None
                    else 0.8
                ),
                "pose_config": get_widget_value("pose_config"),
            },
            "train": {
                "epochs": get_widget_value("epochs"),
                "batch": get_widget_value("batch"),
                "imgsz": get_widget_value("imgsz"),
                "workers": get_widget_value("workers"),
                "single_cls": get_widget_value("single_cls"),
            },
            "strategy": {
                "time": get_widget_value("time"),
                "patience": get_widget_value("patience"),
                "close_mosaic": get_widget_value("close_mosaic"),
                "optimizer": get_widget_value("optimizer"),
                "cos_lr": get_widget_value("cos_lr"),
                "amp": get_widget_value("amp"),
                "multi_scale": get_widget_value("multi_scale"),
            },
            "learning_rate": {
                "lr0": get_widget_value("lr0"),
                "lrf": get_widget_value("lrf"),
                "momentum": get_widget_value("momentum"),
                "weight_decay": get_widget_value("weight_decay"),
            },
            "warmup": {
                "warmup_epochs": get_widget_value("warmup_epochs"),
                "warmup_momentum": get_widget_value("warmup_momentum"),
                "warmup_bias_lr": get_widget_value("warmup_bias_lr"),
            },
            "augment": {
                "hsv_h": get_widget_value("hsv_h"),
                "hsv_s": get_widget_value("hsv_s"),
                "hsv_v": get_widget_value("hsv_v"),
                "degrees": get_widget_value("degrees"),
                "translate": get_widget_value("translate"),
                "scale": get_widget_value("scale"),
                "shear": get_widget_value("shear"),
                "perspective": get_widget_value("perspective"),
            },
            "regularization": {
                "dropout": get_widget_value("dropout"),
                "fraction": get_widget_value("fraction"),
                "rect": get_widget_value("rect"),
            },
            "loss_weights": {
                "box": get_widget_value("box"),
                "cls": get_widget_value("cls"),
                "dfl": get_widget_value("dfl"),
                "pose": get_widget_value("pose"),
                "kobj": get_widget_value("kobj"),
            },
            "checkpoint": {
                "save_period": get_widget_value("save_period"),
                "val": get_widget_value("val"),
                "plots": get_widget_value("plots"),
                "save": get_widget_value("save"),
                "resume": get_widget_value("resume"),
                "cache": get_widget_value("cache"),
            },
        }

        return config

    def save_current_config(self):
        try:
            save_config(self.get_current_config())
            template = self.tr("Configuration saved successfully to %s")
            msg_test = template % get_settings_config_path()
            QMessageBox.information(self, self.tr("Success"), msg_test)
        except Exception as e:
            QMessageBox.warning(
                self, self.tr("Error"), f"Failed to save config: {str(e)}"
            )

    def validate_training_dataset(self, data_path):
        """Return ``(snapshot, "")`` or ``(None, message)`` for the dataset."""

        if not self.selected_task_type:
            return None, self.tr("Please select a task type first")
        source_getter = getattr(self, "current_data_source", None)
        if callable(source_getter) and source_getter() == "database":
            return self._validate_database_dataset()
        if not data_path:
            return None, self.tr(
                "Select the training dataset first: export the project with "
                "the Export menu, then pick data.yaml here."
            )
        snapshot = inspect_dataset(
            self._dataset_path_for_inspection(data_path)
        )
        if not snapshot.ok:
            return None, "%s\n%s" % (
                self.tr("The selected dataset is not usable."),
                snapshot.error,
            )
        if not snapshot.names:
            return None, self.tr("The dataset defines no class name.")
        if not snapshot.total_images:
            return None, self.tr("The dataset contains no image.")
        if self.selected_task_type == "Classify" and snapshot.mode != (
            "imagefolder"
        ):
            return None, self.tr(
                "A classification task needs a folder whose sub folders are "
                "the classes."
            )
        if self.selected_task_type != "Classify" and snapshot.mode == (
            "imagefolder"
        ):
            return None, self.tr(
                "This dataset is a classification folder; pick a data.yaml "
                "for detection, segmentation, OBB or pose."
            )
        if not snapshot.prepared and snapshot.total_images < 2:
            return None, self.tr(
                "The dataset has no train/val split and only one image, so it "
                "cannot be partitioned."
            )
        return snapshot, ""

    def _validate_database_dataset(self):
        """Validation of the database source (fork.69)."""

        if self.selected_task_type == "Classify":
            return None, self.tr(
                "The dataset database can be materialized for Detect, Segment "
                "and OBB only; pick a classification folder for Classify."
            )
        repository = getattr(self, "source_repository", None)
        snapshot = self.dataset_snapshot
        if repository is None or snapshot is None:
            return None, self.tr(
                "Select a dataset database (xanylabeling.db) first."
            )
        if not snapshot.names:
            return None, self.tr("The dataset defines no class name.")
        if not snapshot.total_images:
            return None, self.tr("The dataset contains no image.")
        if not snapshot.prepared and snapshot.total_images < 2:
            return None, self.tr(
                "The dataset has no train/val split and only one image, so it "
                "cannot be partitioned."
            )
        return snapshot, ""

    def start_training(self):
        if self.training_status == "training":
            QMessageBox.warning(
                self,
                self.tr("Training in Progress"),
                self.tr(
                    "Training is currently in progress. Please stop the training first if you need to reconfigure."
                ),
            )
            return

        config = self.get_current_config()
        self.configure_training_environment(config["basic"].get("env"))
        if not self.environment_ready:
            message = self.environment_error or self.tr(
                "Training environment detection is still in progress"
            )
            QMessageBox.warning(self, self.tr("Environment Error"), message)
            return

        data_path = config["basic"].get("data", "").strip()
        snapshot, error_message = self.validate_training_dataset(data_path)
        if snapshot is None:
            QMessageBox.warning(
                self, self.tr("Validation Error"), error_message
            )
            self.append_training_log(f"Validation Error: {error_message}")
            return
        self.names = list(snapshot.names)

        try:
            prepare_training_data_directory(self.training_data_directory)
        except OSError as exc:
            message = self.tr(
                "Training data directory is not writable: {path}\n{error}"
            ).format(path=self.training_data_directory, error=exc)
            QMessageBox.warning(
                self, self.tr("Training Directory Error"), message
            )
            return

        is_valid, error_message = validate_basic_config(
            config, allow_model_name=self.external_environment
        )
        if is_valid == "directory_exists":
            project_dir = error_message
            potential_model_path = os.path.join(
                project_dir, "weights", "best.pt"
            )

            if os.path.exists(potential_model_path):
                reply = QMessageBox.question(
                    self,
                    self.tr("Existing Model Detected"),
                    self.tr(
                        "A trained model already exists at this location.\n\n"
                        "Do you want to:\n"
                        "Yes - Export the existing model directly\n"
                        "No - Continue to retrain (will overwrite)"
                    ),
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )

                if reply == QMessageBox.StandardButton.Yes:
                    self.current_project_path = project_dir
                    self._loaded_existing_model = True
                    self.training_status = "completed"
                    save_config(config)
                    self.go_to_specific_tab(2)
                    self.update_training_status_display()
                    self.start_training_button.setVisible(False)
                    self.export_button.setVisible(True)
                    self.previous_button.setVisible(True)
                    if not self.load_latest_training_log():
                        self.append_training_log(
                            f"Loaded existing model from: {potential_model_path}"
                        )
                    QTimer.singleShot(0, self.update_training_images)
                    return

            reply = QMessageBox.question(
                self,
                self.tr("Directory Exists"),
                self.tr(
                    "Project directory already exists! Do you want to overwrite it?\nIf not, please manually modify the `Name` field value."
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )

            if reply == QMessageBox.StandardButton.Yes:
                try:
                    shutil.rmtree(error_message)
                    self.append_training_log(
                        f"Removed existing directory: {error_message}"
                    )
                except Exception as e:
                    error_msg = f"Failed to remove directory: {str(e)}"
                    logger.error(error_msg)
                    return
            else:
                return
        elif not is_valid:
            QMessageBox.warning(
                self, self.tr("Validation Error"), error_message
            )
            self.append_training_log(f"Validation Error: {error_message}")
            return

        if self.selected_task_type.lower() == "pose":
            pose_config = config["basic"].get("pose_config", "")
            if not pose_config or not os.path.exists(pose_config):
                QMessageBox.warning(
                    self,
                    self.tr("Error"),
                    self.tr(
                        "Please select a valid pose configuration file for pose detection tasks"
                    ),
                )
                return

        if self.training_status in ["completed", "error"]:
            reply = QMessageBox.question(
                self,
                self.tr("Reset Training"),
                self.tr(
                    "Training traces detected. Do you want to reset the training tab?"
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.reset_train_tab()
        elif self.training_status == "stop":
            self.start_training_button.setVisible(True)
            self.training_status = "idle"

        save_config(config)
        self.go_to_specific_tab(2)

    def init_config_buttons(self, parent_layout):
        button_layout = QHBoxLayout()

        import_btn = SecondaryButton(self.tr("Import Config"))
        import_btn.clicked.connect(self.import_config)
        button_layout.addWidget(import_btn)

        save_btn = SecondaryButton(self.tr("Save Config"))
        save_btn.clicked.connect(self.save_current_config)
        button_layout.addWidget(save_btn)
        button_layout.addStretch()

        previous_btn = SecondaryButton(self.tr("Previous"))
        previous_btn.clicked.connect(lambda: self.go_to_specific_tab(0))
        button_layout.addWidget(previous_btn)

        train_btn = PrimaryButton(self.tr("Next"))
        train_btn.clicked.connect(self.start_training)
        button_layout.addWidget(train_btn)

        parent_layout.addLayout(button_layout)

    def load_default_config(self):
        config = load_config()
        # The dataset is picked in the "Data" tab, which the operator may have
        # used before opening this tab; restoring the saved path over it would
        # silently switch the training input.
        skip = (
            ("data", "dataset_ratio")
            if self.config_widgets.get("data") is not None
            and self.config_widgets["data"].text().strip()
            else ()
        )
        self.load_config_to_ui(config, skip=skip)

    def init_config_tab(self):
        layout = QVBoxLayout(self.config_tab)

        scroll_area = QScrollArea()
        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)

        self.init_task_configuration(scroll_layout)
        self.init_basic_settings(scroll_layout)
        self.init_train_settings(scroll_layout)

        scroll_layout.addStretch()
        scroll_area.setWidget(scroll_widget)
        scroll_area.setWidgetResizable(True)
        layout.addWidget(scroll_area)

        self.init_config_buttons(layout)
        self.load_default_config()

    # Train tab
    def update_training_status_display(self):
        color = TRAINING_STATUS_COLORS.get(self.training_status, "#6c757d")
        text = self.tr(
            TRAINING_STATUS_TEXTS.get(self.training_status, "Unknown status")
        )
        self.status_label.setText(text)
        self.status_label.setStyleSheet(get_status_label_style(color))

    def update_training_progress(self):
        if not self.current_project_path:
            return

        results_file = os.path.join(self.current_project_path, "results.csv")
        if os.path.exists(results_file):
            try:
                with open(results_file, "r", encoding="utf-8") as f:
                    reader = csv.reader(f)
                    rows = list(reader)
                    if len(rows) > 1:  # Skip header
                        self.current_epochs = len(rows) - 1
                        progress = min(
                            100,
                            int(
                                (self.current_epochs / self.total_epochs) * 100
                            ),
                        )
                        self.progress_bar.setValue(progress)
                        self.progress_bar.setFormat(
                            f"{self.current_epochs}/{self.total_epochs}"
                        )
            except Exception as e:
                logger.warning(f"Failed to read results.csv: {e}")

    def update_training_images(self):
        if not self.current_project_path:
            return

        def find_images_by_pattern(patterns, max_count=3):
            found_files = []
            for pattern in patterns:
                matches = glob.glob(
                    os.path.join(self.current_project_path, pattern)
                )
                matches.sort()
                found_files.extend(matches)
                if len(found_files) >= max_count:
                    break
            return found_files[:max_count]

        if self.selected_task_type == "Classify":
            image_configs = [
                {"patterns": ["train_batch*.jpg"], "max_count": 3},
                {
                    "patterns": [
                        "val_batch0_labels.jpg",
                        "val_batch0_pred.jpg",
                        "results.png",
                    ],
                    "max_count": 3,
                },
            ]
        else:
            image_configs = [
                {"patterns": ["train_batch*.jpg"], "max_count": 3},
                {
                    "patterns": [
                        "*PR_curve.png",
                        "*F1_curve.png",
                        "results.png",
                    ],
                    "max_count": 3,
                },
            ]

        all_images = []
        for config in image_configs:
            all_images.extend(
                find_images_by_pattern(config["patterns"], config["max_count"])
            )

        selected_images = set(all_images)
        image_extensions = {".bmp", ".jpeg", ".jpg", ".png", ".webp"}
        for file_path in sorted(
            glob.glob(os.path.join(self.current_project_path, "*"))
        ):
            if (
                os.path.isfile(file_path)
                and os.path.splitext(file_path)[1].lower() in image_extensions
                and file_path not in selected_images
            ):
                all_images.append(file_path)

        self.set_training_image_slot_count(max(6, len(all_images)))

        for i, image_label in enumerate(self.image_labels):
            if i < len(all_images):
                image_path = all_images[i]
                try:
                    pixmap = QPixmap(image_path)
                    if not pixmap.isNull():
                        scaled_pixmap = pixmap.scaled(
                            150,
                            150,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                        image_label.setPixmap(scaled_pixmap)
                        image_label.setText("")
                        image_label.setToolTip(os.path.basename(image_path))
                        self.image_paths[i] = image_path
                    else:
                        image_label.clear()
                        image_label.setText(self.tr("No image"))
                        image_label.setToolTip("")
                        self.image_paths[i] = None
                except Exception as e:
                    logger.warning(f"Failed to load image {image_path}: {e}")
                    image_label.clear()
                    image_label.setText(self.tr("No image"))
                    image_label.setToolTip("")
                    self.image_paths[i] = None
            else:
                image_label.clear()
                image_label.setText(self.tr("No image"))
                image_label.setToolTip("")
                self.image_paths[i] = None

    def create_training_image_slot(self):
        index = len(self.image_labels)
        image_label = QLabel()
        image_label.setFixedHeight(150)
        image_label.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        image_label.setStyleSheet(get_image_label_style())
        image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image_label.setText(self.tr("No image"))
        image_label.setScaledContents(False)
        image_label.mousePressEvent = (
            lambda event, idx=index: self.on_image_clicked(idx)
        )
        self.image_labels.append(image_label)
        self.image_paths.append(None)
        self.images_row_layout.addWidget(image_label)

    def set_training_image_slot_count(self, count):
        while len(self.image_labels) < count:
            self.create_training_image_slot()
        while len(self.image_labels) > count:
            image_label = self.image_labels.pop()
            self.image_paths.pop()
            self.images_row_layout.removeWidget(image_label)
            image_label.deleteLater()
        self.update_training_image_layout()

    def update_training_image_layout(self):
        viewport_width = self.training_images_scroll_area.viewport().width()
        spacing = self.images_row_layout.spacing()
        card_width = max(150, (viewport_width - spacing * 5) // 6)
        for image_label in self.image_labels:
            image_label.setFixedWidth(card_width)
        content_width = card_width * len(self.image_labels) + spacing * max(
            0, len(self.image_labels) - 1
        )
        self.images_widget.setMinimumWidth(content_width)
        scroll_height = 162 if content_width > viewport_width else 150
        self.training_images_scroll_area.setFixedHeight(scroll_height)

    def on_training_event(self, event_type, data):
        if event_type == "environment_detected":
            self.environment_result = data
            self.environment_error = None
            self.environment_error_type = None
            self.environment_ready = bool(
                data.get("cpu_available")
                and data.get("torch_version")
                and data.get("ultralytics_version")
            )
            self.apply_environment_result()
            return
        if event_type == "environment_error":
            self.environment_result = data.get("environment")
            self.environment_error = data.get("error", "Unknown error")
            self.environment_error_type = data.get("error_type")
            if data.get("details"):
                self.environment_error += "\n" + data["details"]
            self.environment_ready = False
            self.apply_environment_result()
            return
        if event_type == "training_started":
            self._loaded_existing_model = False
            self.training_status = "training"
            self.total_epochs = data["total_epochs"]
            self.current_epochs = 0
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat(f"0/{self.total_epochs}")
            self.update_training_status_display()
            self.start_training_button.setVisible(False)
            self.stop_training_button.setVisible(True)
            self.export_button.setVisible(False)
            self.previous_button.setVisible(False)
            self.progress_timer.start(1000)
            self.image_timer.start(5000)
            self.append_training_log(self.tr("Training is about to start..."))
        elif event_type == "training_completed":
            self.training_status = "completed"
            self.update_training_status_display()
            self.stop_training_button.setVisible(False)
            self.start_training_button.setVisible(False)
            self.previous_button.setVisible(True)
            self.export_button.setVisible(True)
            self.progress_timer.stop()
            self.image_timer.stop()
            self.update_training_progress()
            self.update_training_images()
            self.append_training_log(
                self.tr("Training completed successfully!")
            )
        elif event_type == "training_error":
            self.training_status = "error"
            self.update_training_status_display()
            self.start_training_button.setVisible(False)
            self.previous_button.setVisible(True)
            self.stop_training_button.setVisible(False)
            self.export_button.setVisible(False)
            self.progress_timer.stop()
            self.image_timer.stop()
            error_msg = data.get("error", "Unknown error occurred")
            self.append_training_log(f"ERROR: {error_msg}")
        elif event_type == "training_stopped":
            self.training_status = "stop"
            self.update_training_status_display()
            self.start_training_button.setVisible(False)
            self.previous_button.setVisible(True)
            self.stop_training_button.setVisible(False)
            self.export_button.setVisible(False)
            self.progress_timer.stop()
            self.image_timer.stop()
            self.append_training_log(self.tr("Training stopped by user"))
        elif event_type == "training_log":
            log_message = data.get("message", "")
            if log_message:
                self.append_training_log(log_message)

    def append_training_log(self, text):
        def clean_ansi_codes(text: str) -> str:
            ansi_escape = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
            return ansi_escape.sub("", text)

        if hasattr(self, "log_display"):
            text = clean_ansi_codes(text)
            self.log_display.append(text.strip())

    def init_training_status(self, parent_layout):
        status_group = QGroupBox(self.tr("Training Status"))
        status_layout = QVBoxLayout(status_group)

        self.status_label = QLabel(self.tr("Ready to train"))
        self.status_label.setStyleSheet(get_status_label_style())
        status_layout.addWidget(self.status_label)

        progress_layout = QHBoxLayout()
        progress_layout.addWidget(QLabel(self.tr("Progress:")))
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("0/0")
        self.progress_bar.setStyleSheet(get_progress_bar_style())
        progress_layout.addWidget(self.progress_bar)
        status_layout.addLayout(progress_layout)
        parent_layout.addWidget(status_group)

    def clear_training_logs(self):
        if hasattr(self, "log_display"):
            reply = QMessageBox.question(
                self,
                self.tr("Clear Logs"),
                self.tr("Are you sure you want to clear all training logs?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.log_display.clear()

    def copy_training_logs(self):
        if hasattr(self, "log_display"):
            text = self.log_display.toPlainText()
            if text:
                clipboard = QApplication.clipboard()
                clipboard.setText(text)
                self.copy_logs_button.setIcon(new_icon("check", "svg"))
                QTimer.singleShot(1000, self.reset_copy_logs_button)

    def reset_copy_logs_button(self):
        self.copy_logs_button.setIcon(new_icon("copy", "svg"))

    def init_training_logs(self, parent_layout):
        logs_group = QGroupBox(self.tr("Training Logs"))
        logs_layout = QVBoxLayout(logs_group)

        self.training_log_container = _TrainingLogContainer()
        container_layout = QVBoxLayout(self.training_log_container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        self.log_display = QTextEdit()
        self.log_display.setReadOnly(True)
        self.log_display.setMinimumHeight(250)
        self.log_display.setStyleSheet(get_log_display_style())
        container_layout.addWidget(self.log_display)

        self.training_log_actions = QWidget(self.training_log_container)
        self.training_log_actions.setObjectName("trainingLogActions")
        action_layout = QHBoxLayout(self.training_log_actions)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(6)

        self.copy_logs_button = QPushButton()
        self.copy_logs_button.setIcon(new_icon("copy", "svg"))
        self.copy_logs_button.setIconSize(QSize(16, 16))
        self.copy_logs_button.setFixedSize(20, 20)
        self.copy_logs_button.setToolTip(self.tr("Copy"))
        self.copy_logs_button.clicked.connect(self.copy_training_logs)
        action_layout.addWidget(self.copy_logs_button)

        self.clear_logs_button = QPushButton()
        self.clear_logs_button.setIcon(new_icon("trash", "svg"))
        self.clear_logs_button.setIconSize(QSize(16, 16))
        self.clear_logs_button.setFixedSize(20, 20)
        self.clear_logs_button.setToolTip(self.tr("Clear"))
        self.clear_logs_button.clicked.connect(self.clear_training_logs)
        action_layout.addWidget(self.clear_logs_button)

        self.training_log_actions.setStyleSheet(get_log_action_button_style())
        self.training_log_actions.setVisible(False)
        self.training_log_container.set_actions_widget(
            self.training_log_actions
        )
        logs_layout.addWidget(self.training_log_container)
        parent_layout.addWidget(logs_group, 1)

    def init_training_images(self, parent_layout):
        images_group = QGroupBox(self.tr("Training Images"))
        images_layout = QVBoxLayout(images_group)
        images_layout.setContentsMargins(5, 5, 5, 5)

        self.image_labels = []
        self.image_paths = []
        self.images_widget = QWidget()
        self.images_row_layout = QHBoxLayout(self.images_widget)
        self.images_row_layout.setSpacing(10)
        self.images_row_layout.setContentsMargins(0, 0, 0, 0)

        self.training_images_scroll_area = _TrainingImagesScrollArea()
        self.training_images_scroll_area.setObjectName(
            "trainingImagesScrollArea"
        )
        self.training_images_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.training_images_scroll_area.setWidgetResizable(True)
        self.training_images_scroll_area.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.training_images_scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.training_images_scroll_area.setWidget(self.images_widget)
        self.training_images_scroll_area.resized.connect(
            self.update_training_image_layout
        )
        self.set_training_image_slot_count(6)

        images_layout.addWidget(self.training_images_scroll_area, 1)
        parent_layout.addWidget(images_group)

    def on_image_clicked(self, index):
        if self.image_paths[index]:
            self.open_image_file(self.image_paths[index])

    def open_image_file(self, image_path):
        try:
            is_wsl2 = False
            try:
                if (
                    hasattr(os, "uname")
                    and "microsoft" in os.uname().release.lower()
                ):
                    is_wsl2 = True
            except (AttributeError, OSError):
                pass

            if is_wsl2:  # WSL2
                windows_path = (
                    subprocess.check_output(["wslpath", "-w", image_path])
                    .decode()
                    .strip()
                )
                subprocess.run(
                    [
                        "powershell.exe",
                        "-c",
                        f'Start-Process "{windows_path}"',
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            elif os.name == "nt":  # Windows
                os.startfile(image_path)
            elif platform.system() == "Darwin":  # macOS
                subprocess.run(["open", image_path])
            elif os.name == "posix":  # Linux
                subprocess.run(["xdg-open", image_path])
        except Exception as e:
            logger.warning(f"Failed to open image {image_path}: {e}")

    def open_training_directory(self):
        if self.current_project_path and os.path.exists(
            self.current_project_path
        ):
            try:
                is_wsl2 = False
                try:
                    if (
                        hasattr(os, "uname")
                        and "microsoft" in os.uname().release.lower()
                    ):
                        is_wsl2 = True
                except (AttributeError, OSError):
                    pass

                if is_wsl2:  # WSL2
                    wsl_path = self.current_project_path
                    windows_path = (
                        subprocess.check_output(["wslpath", "-w", wsl_path])
                        .decode()
                        .strip()
                    )
                    subprocess.run(["explorer.exe", windows_path])
                elif os.name == "nt":  # Windows
                    os.startfile(self.current_project_path)
                elif platform.system() == "Darwin":  # macOS
                    subprocess.run(["open", self.current_project_path])
                elif os.name == "posix":  # Linux
                    subprocess.run(["xdg-open", self.current_project_path])
            except Exception as e:
                self.append_training_log(f"Failed to open directory: {str(e)}")
                QMessageBox.information(
                    self,
                    self.tr("Info"),
                    f"Directory path: {self.current_project_path}",
                )
        else:
            QMessageBox.information(
                self,
                self.tr("Info"),
                self.tr("No training directory available"),
            )

    def stop_training(self):
        reply = QMessageBox.question(
            self,
            self.tr("Confirm Stop"),
            self.tr("Are you sure you want to stop the training?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            success = self.training_manager.stop_training()
            if success:
                self.append_training_log(self.tr("Stopping training..."))
            else:
                self.append_training_log(self.tr("Cancel to stop training"))

    def get_current_class_mapping(self):
        return {
            name: dict(entry) for name, entry in self.class_mapping.items()
        }

    def get_training_args(self, config):
        try:
            if config["basic"].get("data_source") == "database":
                view = build_database_training_view(
                    repository=self.source_repository,
                    dest_root=self.training_data_directory,
                    task_type=self.selected_task_type or "Detect",
                    mapping=self.get_current_class_mapping(),
                    ratio=config["basic"].get("dataset_ratio", 0.8),
                )
            else:
                snapshot = inspect_dataset(
                    self._dataset_path_for_inspection(config["basic"]["data"])
                )
                view = build_training_view(
                    snapshot=snapshot,
                    mapping=self.get_current_class_mapping(),
                    ratio=config["basic"].get("dataset_ratio", 0.8),
                    dest_root=self.training_data_directory,
                    task_type=self.selected_task_type or "Detect",
                )
            for note in view.notes:
                self.append_training_log(note)
            data_path = view.data_yaml

            device_value = config["basic"]["device"]
            if device_value == "cuda" and hasattr(self, "device_checkboxes"):
                selected_gpus = []
                if hasattr(self, "_cuda_layout") and self._cuda_layout:
                    for i in range(self._cuda_layout.count()):
                        widget = self._cuda_layout.itemAt(i).widget()
                        if (
                            widget
                            and hasattr(widget, "isChecked")
                            and widget.isChecked()
                        ):
                            selected_gpus.append(
                                int(widget.property("gpu_index"))
                            )
                device_value = selected_gpus if selected_gpus else "cpu"

            train_args = {
                "data": data_path,
                "model": config["basic"]["model"],
                "project": config["basic"]["project"],
                "name": config["basic"]["name"],
                "device": device_value,
            }

            # Add advanced parameters
            advanced_params = {}
            for section in [
                "train",
                "strategy",
                "learning_rate",
                "warmup",
                "augment",
                "regularization",
                "loss_weights",
                "checkpoint",
            ]:
                advanced_params.update(config.get(section, {}))
            for key, value in advanced_params.items():
                train_args[key] = value
            self.total_epochs = train_args.get("epochs", 100)

            # Log the training command
            cmd_parts = ["yolo", self.selected_task_type.lower(), "train"]
            for key, value in train_args.items():
                cmd_parts.append(f"{key}={value}")
            self.append_training_log(
                f"Training command: {' '.join(cmd_parts)}"
            )

            return train_args

        except Exception as e:
            self.append_training_log(
                f"Error preparing training args: {str(e)}"
            )
            raise

    def start_training_from_train_tab(self):
        if not self.environment_ready:
            message = self.environment_error or self.tr(
                "Training environment detection is still in progress"
            )
            QMessageBox.warning(self, self.tr("Environment Error"), message)
            return
        config = self.get_current_config()
        project_path = config["basic"]["project"]
        name = config["basic"]["name"]
        self.current_project_path = os.path.join(project_path, name)

        try:
            snapshot = inspect_dataset(
                self._dataset_path_for_inspection(config["basic"]["data"])
            )
            self.append_training_log(
                "Dataset: %s (%d images, %d classes)"
                % (
                    snapshot.data_yaml or snapshot.root,
                    snapshot.total_images,
                    len(snapshot.names),
                )
            )
            self.append_training_log(self.tr("Preparing training..."))
            train_args = self.get_training_args(config)
            success, message = self.training_manager.start_training(train_args)
            if not success:
                self.append_training_log(
                    f"Failed to start training: {message}"
                )
                QMessageBox.critical(self, self.tr("Training Error"), message)
                return

        except Exception as e:
            error_msg = f"Failed to start training: {str(e)}"
            self.append_training_log(f"ERROR: {error_msg}")
            QMessageBox.critical(self, self.tr("Training Error"), error_msg)

    def init_training_actions(self, parent_layout):
        actions_layout = QHBoxLayout()

        self.open_dir_button = SecondaryButton(self.tr("Open Directory"))
        self.open_dir_button.clicked.connect(self.open_training_directory)
        actions_layout.addWidget(self.open_dir_button)
        actions_layout.addStretch()

        self.stop_training_button = SecondaryButton(self.tr("Stop Training"))
        self.stop_training_button.clicked.connect(self.stop_training)
        self.stop_training_button.setVisible(False)
        actions_layout.addWidget(self.stop_training_button)

        self.previous_button = SecondaryButton(self.tr("Previous"))
        self.previous_button.clicked.connect(
            lambda: self.go_to_specific_tab(1)
        )
        self.previous_button.setVisible(True)
        actions_layout.addWidget(self.previous_button)

        self.start_training_button = PrimaryButton(self.tr("Start Training"))
        self.start_training_button.clicked.connect(
            self.start_training_from_train_tab
        )
        actions_layout.addWidget(self.start_training_button)
        self.start_training_button.setEnabled(self.environment_ready)

        self.export_button = PrimaryButton(self.tr("Export"))
        self.export_button.clicked.connect(self.on_export_button_clicked)
        self.export_button.setVisible(False)
        actions_layout.addWidget(self.export_button)

        parent_layout.addLayout(actions_layout)

    def init_train_tab(self):
        layout = QVBoxLayout(self.train_tab)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)

        self.init_training_status(scroll_layout)
        self.init_training_logs(scroll_layout)
        self.init_training_images(scroll_layout)

        scroll_layout.addStretch()
        scroll_area.setWidget(scroll_widget)
        layout.addWidget(scroll_area)

        self.init_training_actions(layout)

    def on_export_event(self, event_type, data):
        if event_type == "export_started":
            self.append_training_log(self.tr("Export started..."))
            export_dialog = getattr(self, "export_dialog", None)
            if export_dialog is not None:
                export_dialog.set_exporting(self.external_environment)
            if self.external_environment:
                self.export_button.setText(self.tr("Stop Export"))
                self.export_button.setEnabled(True)
            else:
                self.export_button.setEnabled(False)
        elif event_type == "export_completed":
            exported_path = data.get("exported_path", "")
            export_format = data.get("format", "onnx")
            self.append_training_log(
                self.tr("Export completed successfully! File saved to: %s")
                % exported_path
            )
            export_dialog = getattr(self, "export_dialog", None)
            if export_format == "onnx" and export_dialog is not None:
                self.exported_onnx_path = exported_path
                export_dialog.set_apply_ready()
            else:
                QMessageBox.information(
                    self,
                    self.tr("Export Successful"),
                    self.tr(
                        "Model successfully exported to %s format:\n%s"
                    )
                    % (export_format.upper(), exported_path),
                )
                if export_dialog is not None:
                    export_dialog.accept()
            self.reset_export_button()
        elif event_type == "export_error":
            error_msg = data.get("error", "Unknown error occurred")
            self.append_training_log(f"ERROR: {error_msg}")
            QMessageBox.warning(self, self.tr("Export Error"), error_msg)
            export_dialog = getattr(self, "export_dialog", None)
            if export_dialog is not None:
                export_dialog.reset_export()
            self.reset_export_button()
        elif event_type == "export_stopped":
            self.append_training_log(self.tr("Export stopped by user"))
            export_dialog = getattr(self, "export_dialog", None)
            if export_dialog is not None:
                export_dialog.reset_export()
            self.reset_export_button()
        elif event_type == "export_log":
            log_message = data.get("message", "")
            if log_message:
                self.append_training_log(log_message)

    def start_export(self):
        if not self.current_project_path:
            QMessageBox.warning(
                self,
                self.tr("Error"),
                self.tr("No training project available for export"),
            )
            return

        weights_path = os.path.join(
            self.current_project_path, "weights", "best.pt"
        )
        if not self.external_environment and not os.path.exists(weights_path):
            QMessageBox.warning(
                self,
                self.tr("Model Not Found"),
                self.tr("Model weights not found at: %s") % weights_path,
            )
            return

        export_dialog = ExportFormatDialog(self)
        export_dialog.export_requested.connect(self.start_selected_export)
        export_dialog.stop_requested.connect(self.stop_export)
        export_dialog.apply_requested.connect(self.apply_exported_model)
        self.export_dialog = export_dialog
        export_dialog.exec()
        if self.export_dialog is export_dialog:
            self.export_dialog = None

    def start_selected_export(self, export_format):
        self.exported_onnx_path = None
        success, message = self.export_manager.start_export(
            self.current_project_path, export_format
        )
        if success:
            if self.export_dialog is not None:
                self.export_dialog.set_exporting(self.external_environment)
            return
        QMessageBox.critical(self, self.tr("Export Error"), message)
        self.append_training_log(f"Failed to start export: {message}")

    def apply_exported_model(self):
        if not self.exported_onnx_path:
            return

        config = self.get_current_config()
        try:
            config_path = create_auto_labeling_config(
                self.current_project_path,
                self.exported_onnx_path,
                config["basic"].get("pose_config"),
            )
        except (OSError, ValueError) as error:
            QMessageBox.warning(
                self,
                self.tr("Apply Error"),
                str(error),
            )
            return

        parent = self.parent()
        auto_labeling_widget = getattr(parent, "auto_labeling_widget", None)
        try:
            loaded = auto_labeling_widget is not None and (
                auto_labeling_widget.load_custom_model_config(config_path)
            )
        except Exception as error:
            logger.error(f"Failed to apply exported model: {error}")
            loaded = False
        if not loaded:
            QMessageBox.warning(
                self,
                self.tr("Apply Error"),
                self.tr("Failed to load the exported model"),
            )
            return

        self.append_training_log(f"Applied model configuration: {config_path}")
        if self.export_dialog is not None:
            self.export_dialog.accept()
        self.close()
        if not auto_labeling_widget.isVisible():
            parent.toggle_auto_labeling_widget()

    def on_export_button_clicked(self):
        if self.export_manager.is_exporting:
            self.stop_export()
            return
        self.start_export()

    def reset_export_button(self):
        self.export_button.setText(self.tr("Export"))
        self.export_button.setEnabled(True)

    def stop_export(self):
        reply = QMessageBox.question(
            self,
            self.tr("Confirm Stop"),
            self.tr("Are you sure you want to stop the export?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if not self.export_manager.stop_export():
            self.append_training_log(self.tr("No export is in progress"))
            self.reset_export_button()

    def reset_train_tab(self):
        self.training_status = "idle"
        self.current_project_path = None
        self.current_epochs = 0
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("0/0")
        self.update_training_status_display()

        if hasattr(self, "log_display"):
            self.log_display.clear()

        self.set_training_image_slot_count(6)
        for i, image_label in enumerate(self.image_labels):
            image_label.clear()
            image_label.setText(self.tr("No image"))
            image_label.setToolTip("")
            self.image_paths[i] = None

        self.previous_button.setVisible(True)
        self.start_training_button.setVisible(True)
        self.reset_export_button()
        self.export_button.setVisible(False)
        self.stop_training_button.setVisible(False)
