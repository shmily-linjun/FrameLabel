"""Shared training window shell (T17).

Every training framework shows the same window: data tab, environment field
with a probe, log, start/stop/export state machine and the "register the
exported model for auto-labeling" step.  Only the config page and the
framework-specific wiring come from a
:class:`~anylabeling.views.training.framework.TrainingFrameworkController`.

The shell deliberately knows no framework: it talks to the controller only
through that contract, so adding a model family never touches this file.
"""

import os
import sys

from PyQt6.QtCore import QCoreApplication, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.utils.style import (
    FONT_SMALL,
    qss_font,
)

from ...services.training.runtime.settings import (
    load_training_settings,
    save_training_settings,
)
from .dataset_panel import DatasetPanel
from .metrics_panel import TrainingMetricsPanel
from .sample_preview import TrainingPreview

#: Explicit translation context: subclasses (UltralyticsTrainingWindow) must
#: translate the inherited shell UI exactly like the base class does.
TRANSLATION_CONTEXT = "TrainingWindow"


class TrainingWindow(QWidget):
    """One window, one framework page (top-level, background-capable).

    It is a real top-level window (not a child dialog): Windows gives it a
    taskbar button and the usual minimize/maximize controls, so training can
    live in the background while labeling continues in the main window.
    """

    #: Background-training state for the host status bar:
    #: `{"state": "running|completed|error|stopped", "epoch": n, "total": m}`
    state_changed = pyqtSignal(dict)

    #: Internal marshalling: log/metrics may arrive from a worker thread.
    _log_requested = pyqtSignal(str)
    _metrics_requested = pyqtSignal(dict)

    def __init__(self, controller, settings_path="", parent=None):
        super().__init__(None)
        self.controller = controller
        self.settings_path = settings_path
        #: T23: the session this window owns (None for bare fake controllers).
        self.training_session = getattr(controller, "session", None)
        self.training_manager = controller.create_manager()
        self.config_widgets = {}
        self.host = parent
        self.dataset_root = getattr(parent, "dataset_root", None)
        self.best_weights = ""
        self._last_args = {}
        # T33 (fork.121): the platform-DB training run recorded for this window.
        # ``_lineage_run_uuid`` is empty when the run was not recorded (no
        # lineage support, unreadable dataset, platform DB unavailable, ...);
        # every lineage hook then silently skips and training is unaffected.
        self._lineage_run_uuid = ""
        self._lineage_run = None
        self._settings = (
            load_training_settings(settings_path) if settings_path else {}
        )
        self.setWindowTitle(self._window_title())
        # Top-level + explicit min/max/close buttons + taskbar entry.
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.resize(1200, 800)
        self.controller.prepare_window(self)
        self._log_requested.connect(
            self._append_log_message, Qt.ConnectionType.QueuedConnection
        )
        self._metrics_requested.connect(
            self._on_metrics, Qt.ConnectionType.QueuedConnection
        )
        self._build_ui()
        self._connect_signals()
        self._restore_settings()

    def _window_title(self):
        """Controller title, plus the session label for additional windows.

        The primary window keeps the historical title exactly; a second
        training window adds ``[S2]``... so taskbar entries are distinguishable
        without introducing a new translatable string (T23).
        """

        title = str(getattr(self.controller, "window_title", "") or "")
        session = getattr(self, "training_session", None)
        label = (
            str(getattr(session, "label", "") or "")
            if session is not None
            else ""
        )
        if (
            session is not None
            and not getattr(session, "primary", False)
            and label
        ):
            return f"{title} [{label}]".strip()
        return title

    # -- translation ---------------------------------------------------
    def _tr(self, text):
        """Translate in the shell context, independent of the subclass."""

        return QCoreApplication.translate(TRANSLATION_CONTEXT, text)

    # -- UI ------------------------------------------------------------
    def _build_ui(self):
        layout = QVBoxLayout(self)
        self.tab_widget = QTabWidget()
        layout.addWidget(self.tab_widget, 1)

        self.data_panel = DatasetPanel(self, self.config_widgets)
        try:
            # Database is the default source; a framework can override it from
            # its saved config in build_config_page().
            self.data_panel.restore_data_source({})
        except Exception as error:  # noqa: BLE001 - empty registry is normal
            logger.warning(f"Could not restore the dataset source: {error}")
        data_page = QWidget()
        data_layout = QVBoxLayout(data_page)
        data_layout.setContentsMargins(0, 0, 0, 0)
        data_layout.addWidget(self.data_panel, 1)
        self.preview = None
        if getattr(self.controller, "supports_preview", False):
            self.preview = TrainingPreview()
            data_layout.addWidget(self.preview)
        self.tab_widget.addTab(data_page, self._tr("Data"))

        env_group = self._build_environment_group()
        self.config_page = self.controller.build_config_page(self)
        config_container = QWidget()
        config_layout = QVBoxLayout(config_container)
        config_layout.setContentsMargins(0, 0, 0, 0)
        config_layout.addWidget(env_group)
        config_layout.addWidget(self.config_page, 1)
        self.tab_widget.addTab(config_container, self._tr("Config"))
        self.tab_widget.addTab(self._build_train_tab(), self._tr("Train"))

        layout.addLayout(self._build_action_bar())

    def _build_environment_group(self):
        """Framework-neutral environment block, at the top of the Config tab."""

        group = QGroupBox(self._tr("Training environment"))
        group.setObjectName("trainingEnvironmentGroup")
        layout = QVBoxLayout(group)
        row = QHBoxLayout()
        self.env_edit = QLineEdit(
            self._settings.get("python")
            or self.controller.default_python()
            or sys.executable
        )
        self.env_edit.setPlaceholderText(
            self._tr("Python executable that has the training stack installed")
        )
        row.addWidget(self.env_edit, 1)
        self.env_btn = QPushButton(self._tr("Browse"))
        self.probe_btn = QPushButton(self._tr("Check environment"))
        row.addWidget(self.env_btn)
        row.addWidget(self.probe_btn)
        layout.addLayout(row)
        self.probe_status = QLabel(self._tr("Not checked"))
        self.probe_status.setWordWrap(True)
        self.probe_status.setStyleSheet(qss_font(FONT_SMALL))
        layout.addWidget(self.probe_status)
        return group

    def _build_train_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        self.metrics_panel = TrainingMetricsPanel()
        self.status_label = self.metrics_panel.status_label
        self.log_view = self.metrics_panel.log_view
        layout.addWidget(self.metrics_panel, 1)
        return page

    def _build_action_bar(self):
        """One action bar for every framework (tabs are the only navigation)."""

        bar = QHBoxLayout()
        self.import_preset_btn = QPushButton(self._tr("Import Config"))
        self.export_preset_btn = QPushButton(self._tr("Export Config"))
        bar.addWidget(self.import_preset_btn)
        bar.addWidget(self.export_preset_btn)
        bar.addStretch(1)
        self.start_btn = QPushButton(self._tr("Start Training"))
        self.start_btn.setEnabled(False)
        self.start_btn.setToolTip(self._tr("Open the Train tab to start"))
        self.stop_btn = QPushButton(self._tr("Stop"))
        self.stop_btn.setEnabled(False)
        self.export_format_combo = QComboBox()
        self.export_format_combo.setObjectName("exportFormatCombo")
        self.export_format_combo.setToolTip(self._tr("Export format"))
        export_formats = self.export_format_options()
        for export_format in export_formats:
            self.export_format_combo.addItem(
                self._export_format_display_name(export_format), export_format
            )
        default_format = self._default_export_format(export_formats)
        default_index = self.export_format_combo.findData(default_format)
        if default_index >= 0:
            self.export_format_combo.setCurrentIndex(default_index)
        # A single format means there is nothing to choose (e.g. RF-DETR's
        # ONNX export): keep the item for ``selected_export_format`` but do
        # not leave an empty-looking selector in the action bar.
        self.export_format_combo.setVisible(len(export_formats) > 1)
        self.export_format_combo.setEnabled(False)
        self.export_btn = QPushButton(self.controller.export_label)
        self.export_btn.setEnabled(False)
        self.close_btn = QPushButton(self._tr("Close"))
        bar.addWidget(self.start_btn)
        bar.addWidget(self.stop_btn)
        bar.addWidget(self.export_format_combo)
        bar.addWidget(self.export_btn)
        bar.addWidget(self.close_btn)
        return bar

    # -- export format selector (T21) ----------------------------------
    def export_format_options(self):
        """Format keys advertised by the controller, in selector order.

        The shell never hard-codes a framework: ``controller.export_formats``
        drives the selector (ONNX only when the controller declares nothing).
        """

        options = []
        for key in getattr(self.controller, "export_formats", ()) or ():
            key = str(key or "").strip().lower()
            if key and key not in options:
                options.append(key)
        return tuple(options) or ("onnx",)

    def _default_export_format(self, options=None):
        options = tuple(options or self.export_format_options())
        default = str(
            getattr(self.controller, "default_export_format", "") or ""
        ).strip().lower()
        return default if default in options else options[0]

    def _export_format_display_name(self, export_format):
        """Translated label for one format key (literal calls keep i18n)."""

        labels = {
            "onnx": self._tr("ONNX"),
            "torchscript": self._tr("TorchScript"),
            "openvino": self._tr("OpenVINO"),
            "engine": self._tr("TensorRT"),
            "coreml": self._tr("CoreML"),
            "saved_model": self._tr("TensorFlow SavedModel"),
            "tflite": self._tr("TensorFlow Lite"),
            "edgetpu": self._tr("TensorFlow Edge TPU"),
            "tfjs": self._tr("TensorFlow.js"),
            "paddle": self._tr("PaddlePaddle"),
            "mnn": self._tr("MNN"),
            "ncnn": self._tr("NCNN"),
            "imx": self._tr("IMX500"),
            "rknn": self._tr("RKNN"),
        }
        key = str(export_format or "").strip().lower()
        return labels.get(key, key.upper())

    def selected_export_format(self):
        """The format key currently selected in the action bar."""

        combo = getattr(self, "export_format_combo", None)
        if combo is not None:
            current = combo.currentData()
            if current:
                return str(current)
        return self._default_export_format()

    def _set_export_enabled(self, enabled):
        """Keep the export button and its format selector in sync."""

        enabled = bool(enabled)
        self.export_btn.setEnabled(enabled)
        self.export_format_combo.setEnabled(enabled)

    # -- wiring --------------------------------------------------------
    def _connect_signals(self):
        self.training_manager.training_log.connect(self.append_log)
        self.training_manager.training_started.connect(self._on_started)
        self.training_manager.training_completed.connect(self._on_completed)
        self.training_manager.training_error.connect(self._on_error)
        self.training_manager.training_stopped.connect(self._on_stopped)
        self.training_manager.export_completed.connect(self._on_exported)
        metrics_signal = getattr(
            self.training_manager, "training_metrics", None
        )
        if metrics_signal is not None:
            metrics_signal.connect(self._on_metrics)

        self.env_btn.clicked.connect(self._choose_environment)
        self.probe_btn.clicked.connect(self._probe_environment)
        self.start_btn.clicked.connect(self.on_start_clicked)
        self.stop_btn.clicked.connect(self.on_stop_clicked)
        self.export_btn.clicked.connect(self.on_export_clicked)
        self.close_btn.clicked.connect(self.close)
        self.import_preset_btn.clicked.connect(self._import_preset)
        self.export_preset_btn.clicked.connect(self._export_preset)
        self.tab_widget.currentChanged.connect(self._on_tab_changed)
        if self.preview is not None:
            self.preview.image_activated.connect(self._open_previewed_image)

    # -- settings ------------------------------------------------------
    def _restore_settings(self):
        settings = self._settings
        if not settings:
            return
        python = settings.get("python", "")
        if python and self.env_edit.text().strip() != python:
            self.env_edit.setText(python)
        try:
            self.controller.apply_settings(settings)
        except Exception as error:  # noqa: BLE001 - bad settings must not block
            logger.warning(f"Could not restore training settings: {error}")
        self._refresh_preview()

    def _save_settings(self):
        if not self.settings_path:
            return
        settings = {
            "python": self.env_edit.text().strip(),
            **self.controller.collect_settings(),
        }
        save_training_settings(self.settings_path, settings)

    # -- preview / presets --------------------------------------------
    def _on_tab_changed(self, index):
        self._update_start_enabled()
        if index == 0:
            self._refresh_preview()

    def _update_start_enabled(self):
        """Start is only valid from the Train tab (avoids accidental runs)."""

        training = bool(
            getattr(self.training_manager, "is_training", False)
        )
        on_train_tab = self.tab_widget.currentIndex() == 2
        self.start_btn.setEnabled(on_train_tab and not training)
        self.start_btn.setToolTip(
            ""
            if on_train_tab and not training
            else self._tr("Open the Train tab to start")
        )

    def _refresh_preview(self):
        if self.preview is None:
            return
        try:
            images = self.controller.preview_images(6)
        except Exception as error:  # noqa: BLE001 - preview is best effort
            logger.warning(f"Could not load training preview: {error}")
            images = []
        self.preview.set_images(images)

    def _open_previewed_image(self, path):
        parent = self.host
        opener = getattr(parent, "load_file", None)
        if callable(opener):
            opener(path)
            return
        try:
            from PyQt6.QtCore import QUrl
            from PyQt6.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as error:  # noqa: BLE001 - opening is best effort
            logger.warning(f"Could not open preview image {path}: {error}")

    def _export_preset(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            self._tr("Export Config"),
            f"{self.controller.key}-config.json",
            "JSON Files (*.json)",
        )
        if not path:
            return
        preset = {
            "framework": self.controller.key,
            "python": self.env_edit.text().strip(),
            "settings": self.controller.collect_preset(),
        }
        if save_training_settings(path, preset):
            self.append_log(f"Config exported: {path}")
        else:
            QMessageBox.warning(
                self, self._tr("Error"), self._tr("Failed to export config")
            )

    def _import_preset(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._tr("Import Config"),
            "",
            "JSON Files (*.json);;All Files (*)",
        )
        if not path:
            return
        preset = load_training_settings(path)
        framework = preset.get("framework")
        if framework and framework != self.controller.key:
            QMessageBox.warning(
                self,
                self._tr("Error"),
                self._tr("This config belongs to %1").replace(
                    "%1", str(framework)
                ),
            )
            return
        settings = preset.get("settings")
        if not isinstance(settings, dict):
            QMessageBox.warning(
                self, self._tr("Error"), self._tr("Failed to import config")
            )
            return
        try:
            self.controller.apply_preset(settings)
        except Exception as error:  # noqa: BLE001 - reported to the UI
            QMessageBox.warning(
                self, self._tr("Error"), f"{self._tr('Failed to import config')}: {error}"
            )
            return
        python = preset.get("python", "")
        if python:
            self.env_edit.setText(python)
        self.append_log(f"Config imported: {path}")

    # -- actions -------------------------------------------------------
    def _choose_environment(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._tr("Select Python Executable"),
            self.env_edit.text(),
            "Python (python.exe python)",
        )
        if path:
            self.env_edit.setText(path)

    def _training_environment(self):
        configured = self.env_edit.text().strip()
        if not configured:
            return None, False
        if getattr(sys, "frozen", False) and os.path.normcase(
            configured
        ) == os.path.normcase(sys.executable):
            return None, False
        return configured, True

    def _probe_environment(self):
        manager = self.controller.create_environment_manager()
        if manager is None:
            self.probe_status.setText(self._tr("Not available"))
            return
        python, external = self._training_environment()
        manager.callbacks = [self._on_probe_event]
        self.probe_status.setText(self._tr("Checking environment..."))
        self.probe_btn.setEnabled(False)
        manager.probe(
            python or sys.executable,
            auto_install_packages=False,
            external_environment=external,
        )

    def _on_probe_event(self, event_type, data):
        self.probe_btn.setEnabled(True)
        if event_type == "environment_detected":
            device = data.get("device_name") or data.get("executable") or ""
            detail = data.get("framework", "")
            self.probe_status.setText(
                self._tr("Environment ready: %1").replace(
                    "%1", f"{detail} {device}".strip()
                )
            )
            self.append_log(f"Environment detected: {data}")
        elif event_type == "environment_error":
            self.probe_status.setText(
                self._tr("Environment error: %1").replace(
                    "%1", str(data.get("error", ""))
                )
            )
            self.append_log(f"Environment error: {data}")

    def on_start_clicked(self):
        args = self.controller.collect_args()
        problems = self.controller.validate_args(args)
        if problems:
            QMessageBox.warning(
                self, self._tr("Invalid Configuration"), "\n".join(problems)
            )
            return
        python, external = self._training_environment()
        self._last_args = args
        started, message = self.controller.start(
            self.training_manager, args, python, external
        )
        if not started:
            QMessageBox.warning(self, self._tr("Training Error"), message)
            return
        self._save_settings()

    def on_stop_clicked(self):
        if self.training_manager.stop_training():
            self.append_log(self._tr("Stopping training..."))

    def on_export_clicked(self):
        if not self.best_weights:
            QMessageBox.warning(
                self, self._tr("Export"), self._tr("Train a model before exporting")
            )
            return
        export_format = self.selected_export_format()
        args = dict(self._last_args or self.controller.collect_args())
        args["weights"] = self.best_weights
        args["export_format"] = export_format
        python, external = self._training_environment()
        starter = getattr(self.controller, "start_selected_export", None)
        if callable(starter):
            started, message = starter(
                self.training_manager, export_format, args, python, external
            )
        else:
            # Controllers without a format-aware entry point (e.g. RF-DETR,
            # which only exports ONNX) still receive the key in ``args``.
            started, message = self.controller.start_export(
                self.training_manager, args, python, external
            )
        if not started:
            QMessageBox.warning(self, self._tr("Export"), message)

    # -- manager events ------------------------------------------------
    def append_log(self, message):
        if not message:
            return
        if QThread.currentThread() != self.thread():
            self._log_requested.emit(str(message))
            return
        self._append_log_message(message)

    def _append_log_message(self, message):
        if message:
            self.metrics_panel.append_log(message)

    def _on_metrics(self, data):
        if QThread.currentThread() != self.thread():
            self._metrics_requested.emit(dict(data or {}))
            return
        self.metrics_panel.ingest(data)
        self._emit_state("running")

    def _on_started(self, _data):
        self.metrics_panel.clear()
        self.metrics_panel.set_total_epochs(
            self.controller.expected_epochs(self._last_args)
        )
        self.metrics_panel.set_status(self._tr("Training"))
        self._emit_state("running")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._set_export_enabled(False)
        self._record_lineage_start()

    # -- training lineage (T33, fork.121) -----------------------------
    def _lineage_source(self):
        """Assemble the dataset provenance the training lineage records.

        Best effort: an unreadable data panel or repository simply leaves
        fields out and the service falls back to the training arguments.
        """

        source = {}
        try:
            panel = self.data_panel
            mode = panel.current_data_source()
            snapshot = panel.snapshot()
            root = (
                getattr(snapshot, "root", "") if snapshot is not None else ""
            )
            source["mode"] = str(mode or "yaml")
            if root:
                source["dataset_root"] = str(root)
            repository = getattr(panel, "source_repository", None)
            if repository is not None and source["mode"] == "database":
                database = getattr(repository, "db", None)
                db_path = (
                    getattr(database, "path", "")
                    if database is not None
                    else ""
                )
                if db_path:
                    source["database_path"] = str(db_path)
                try:
                    uuid = str(repository.dataset().get("uuid") or "")
                except Exception:  # noqa: BLE001 - optional provenance
                    uuid = ""
                if uuid:
                    source["dataset_uuid"] = uuid
        except Exception as error:  # noqa: BLE001 - provenance is best effort
            logger.warning(
                f"Could not read the training dataset source: {error}"
            )
        try:
            field = (getattr(self, "config_widgets", None) or {}).get("data")
            text = field.text().strip() if field is not None else ""
            if text:
                source["source_data_yaml"] = text
        except Exception as error:  # noqa: BLE001 - optional provenance
            logger.warning(
                f"Could not read the selected dataset path: {error}"
            )
        return source

    def _record_lineage_start(self):
        """Capture the actual training input into ``platform.db``.

        Failures are logged and appended to the training log only: lineage is
        an audit aid and must never interrupt or alter a training run.
        """

        # A new run must never inherit the previous run's uuid: if this capture
        # fails, a later completed/error/stopped signal must not finish the
        # previous run.
        self._lineage_run_uuid = ""
        self._lineage_run = None
        args = dict(self._last_args or {})
        if not args:
            return
        try:
            from anylabeling.services.training import lineage
        except Exception as error:  # noqa: BLE001 - lineage is optional
            logger.warning(f"Training lineage is unavailable: {error}")
            self.append_log(f"Training lineage was not recorded: {error}")
            return
        try:
            source = self._lineage_source()
        except Exception as error:  # noqa: BLE001 - provenance is best effort
            logger.warning(
                f"Could not assemble the training dataset source: {error}"
            )
            source = {}
        operator_name = ""
        try:
            from anylabeling.services.identity import get_operator_service

            operator_name = get_operator_service().current_operator_name or ""
        except Exception:  # noqa: BLE001 - browse mode is valid
            operator_name = ""
        try:
            from anylabeling.app_info import __version__
        except Exception:  # noqa: BLE001 - version is informational
            __version__ = ""
        try:
            run = lineage.start_training_run(
                args,
                framework=str(getattr(self.controller, "key", "") or ""),
                source=source,
                operator_name=str(operator_name or ""),
                app_version=str(__version__ or ""),
            )
        except Exception as error:  # noqa: BLE001 - never break training
            logger.warning(f"Training lineage was not recorded: {error}")
            self.append_log(f"Training lineage was not recorded: {error}")
            return
        run_uuid = str(run.get("run_uuid") or "")
        self._lineage_run_uuid = run_uuid
        self._lineage_run = run
        count = int(run.get("image_count") or 0)
        self.append_log(
            f"Training lineage: run {run_uuid[:8]} ({count} images)"
        )

    def _finish_lineage(self, status, *, best_weights="", error=""):
        """Update the recorded run's terminal state (best effort)."""

        run_uuid = self._lineage_run_uuid
        if not run_uuid:
            return
        try:
            from anylabeling.services.training import lineage

            updated = lineage.finish_training_run(
                run_uuid,
                status,
                best_weights=best_weights,
                error=error,
            )
            if not updated:
                logger.warning(
                    f"Training lineage run {run_uuid} could not be updated"
                )
        except Exception as exc:  # noqa: BLE001 - never break training
            logger.warning(f"Training lineage was not updated: {exc}")

    def _record_lineage_export(self, model_path, config_path):
        """Record the exported model / registration config of the run."""

        run_uuid = self._lineage_run_uuid
        if not run_uuid:
            return
        if not model_path and not config_path:
            return
        try:
            from anylabeling.services.training import lineage

            updated = lineage.record_exported_model(
                run_uuid,
                model_path,
                model_config_path=config_path,
            )
            if not updated:
                logger.warning(
                    f"Training lineage run {run_uuid} could not record the "
                    "exported model"
                )
        except Exception as exc:  # noqa: BLE001 - never break export
            logger.warning(f"Training lineage was not updated: {exc}")

    def _on_completed(self, data):
        self.best_weights = data.get("best_weights", "")
        current, total, early = self.metrics_panel.finish_training()
        self._emit_state("completed", early=early)
        if early:
            self.metrics_panel.set_status(
                self._tr("Finished early at %1/%2")
                .replace("%1", str(current))
                .replace("%2", str(total))
            )
        else:
            self.metrics_panel.set_status(self._tr("Completed"))
        self._update_start_enabled()
        self.stop_btn.setEnabled(False)
        self._set_export_enabled(bool(self.best_weights))
        self.append_log(
            self._tr("Training finished: %1").replace("%1", self.best_weights)
        )
        self.tab_widget.setCurrentIndex(2)
        self._refresh_preview()
        self._finish_lineage("completed", best_weights=self.best_weights)

    def _on_error(self, message):
        self.metrics_panel.set_status(self._tr("Error"))
        self._emit_state("error", message=message)
        self._update_start_enabled()
        self.stop_btn.setEnabled(False)
        self._set_export_enabled(False)
        self.append_log(message)
        self._finish_lineage("failed", error=str(message))

    def _on_stopped(self):
        self._emit_state("stopped")
        current, total, _early = self.metrics_panel.finish_training(
            stopped=True
        )
        if total:
            self.metrics_panel.set_status(
                self._tr("Stopped at %1/%2")
                .replace("%1", str(current))
                .replace("%2", str(total))
            )
        else:
            self.metrics_panel.set_status(self._tr("Stopped"))
        self._update_start_enabled()
        self.stop_btn.setEnabled(False)
        self._set_export_enabled(False)
        self._finish_lineage("stopped")

    def _exported_format(self, data):
        """Format of an export event; older managers and RF-DETR omit it."""

        value = str((data or {}).get("format") or "").strip().lower()
        if value:
            return value
        return self.selected_export_format()

    def _on_exported(self, data):
        data = data or {}
        model_path = data.get("model_path", "")
        export_format = self._exported_format(data)
        self.append_log(
            self._tr("Exported model: %1").replace("%1", model_path)
        )
        if not model_path:
            return
        if export_format != "onnx":
            # Only ONNX has an auto-labeling config writer.  Other formats
            # are kept as artifacts: record the T33 lineage entry and log the
            # limitation, but never call register_export (the ONNX-only
            # writer would raise) or load the artifact into the panel.
            self._record_lineage_export(model_path, "")
            self.append_log(
                self._tr(
                    'Exported format "%s" is not registered for automatic '
                    "labeling; only ONNX exports are registered."
                )
                % export_format
            )
            return
        args = dict(self._last_args or self.controller.collect_args())
        try:
            config_path = self.controller.register_export(data, args)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, self._tr("Apply Error"), str(error))
            return
        self._record_lineage_export(model_path, config_path)
        parent = self.host
        widget = getattr(parent, "auto_labeling_widget", None)
        loaded = False
        try:
            loaded = widget is not None and widget.load_custom_model_config(
                config_path
            )
        except Exception as error:  # noqa: BLE001 - reported to the UI
            logger.error(f"Failed to load the exported model: {error}")
        if not loaded:
            QMessageBox.warning(
                self,
                self._tr("Apply Error"),
                self._tr("Failed to load the exported model"),
            )
            return
        self.append_log(f"Applied model configuration: {config_path}")
        try:
            if not widget.isVisible() and hasattr(
                parent, "toggle_auto_labeling_widget"
            ):
                parent.toggle_auto_labeling_widget()
        except Exception as error:  # noqa: BLE001 - cosmetic only
            logger.warning(f"Could not show the auto-labeling panel: {error}")

    def is_busy(self):
        export_manager = getattr(
            getattr(self, "controller", None), "export_manager", None
        )
        return bool(
            getattr(self.training_manager, "is_training", False)
            or getattr(export_manager, "is_exporting", False)
        )

    def focus_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def stop_training(self):
        try:
            self.training_manager.stop_training(wait=False)
        except Exception as error:  # noqa: BLE001 - stop is best effort
            logger.warning(f"Failed to stop the training process: {error}")

    def _emit_state(self, state, **extra):
        current, total = self.metrics_panel._progress_values()
        payload = {"state": state, "epoch": current, "total": total}
        payload.update(extra)
        self.state_changed.emit(payload)

    def closeEvent(self, event):
        """Closing hides the window; training keeps running in the background."""

        self._save_settings()
        if self.is_busy():
            self.hide()
            event.ignore()
            return
        try:
            # The panel may hold a read-only dataset-database handle.
            self.data_panel.clear_cache()
            self.data_panel.close_source()
        except Exception as error:  # noqa: BLE001 - closing must not fail
            logger.warning(f"Failed to release the dataset source: {error}")
        self.hide()
        event.ignore()

    def prepare_for_application_close(self):
        """Ask before the application stops a background task."""

        if not self.is_busy():
            return True
        parent = getattr(self, "host", None) or self
        reply = QMessageBox.question(
            parent,
            self._tr("Background Task Running"),
            self._tr(
                "A training or export task is still running. Stop it and exit?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False
        try:
            self.training_manager.stop_training(wait=True)
        except Exception as error:  # noqa: BLE001 - exit must continue
            logger.warning(f"Failed to stop the training process: {error}")
        return True


__all__ = ["TrainingWindow"]
