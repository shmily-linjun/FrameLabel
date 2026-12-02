"""RF-DETR training dialog (T16).

Three tabs, same shape as the Ultralytics window so the two feel alike:

* **数据** — the shared :class:`DatasetPanel` (database / YOLO / COCO source,
  class mapping, split preview); it writes the dataset path into
  ``config_widgets["data"]``.
* **配置** — RF-DETR specifics from :mod:`config`: task, variant (segmentation
  by default), resolution with the variant's step, epochs/batch/accumulation,
  Env (external interpreter), device and learning rates.
* **训练** — log, start/stop and ONNX export.

The GUI process never imports ``rfdetr``; the manager starts ``rfdetr-worker``
in the selected environment.
"""

import os
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.utils.style import (
    FONT_CAPTION,
    FONT_LARGE,
    FONT_SMALL,
    qss_font,
)

from ...services.auto_training.rfdetr import config as rfdetr_config
from ...services.auto_training.rfdetr.environment import (
    get_default_training_python,
)
from ...services.auto_training.rfdetr.export_auto_labeling import (
    create_rfdetr_auto_labeling_config,
    trained_class_names,
)
from ...services.auto_training.rfdetr.trainer import RFDETRTrainingManager
from .dataset_panel import DatasetPanel


class RFDETRDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("RF-DETR Training"))
        self.resize(1200, 800)
        self.training_manager = RFDETRTrainingManager()
        self.config_widgets = {}
        self.training_data_directory = ""
        self.best_weights = ""
        self._build_ui()
        self._connect_signals()
        self._refresh_dataset_directory()

    # -- UI ------------------------------------------------------------
    def _build_ui(self):
        layout = QVBoxLayout(self)
        self.tab_widget = QTabWidget()
        layout.addWidget(self.tab_widget, 1)

        self.data_panel = DatasetPanel(self, self.config_widgets)
        data_page = QWidget()
        data_layout = QVBoxLayout(data_page)
        data_layout.setContentsMargins(0, 0, 0, 0)
        data_layout.addWidget(self.data_panel, 1)
        self.tab_widget.addTab(data_page, self.tr("Data"))

        self.tab_widget.addTab(self._build_config_tab(), self.tr("Config"))
        self.tab_widget.addTab(self._build_train_tab(), self.tr("Train"))

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.close_btn = QPushButton(self.tr("Close"))
        bottom.addWidget(self.close_btn)
        layout.addLayout(bottom)

    def _build_config_tab(self):
        page = QWidget()
        outer = QVBoxLayout(page)

        dataset_group = QGroupBox(self.tr("Dataset"))
        dataset_form = QFormLayout(dataset_group)
        self.dataset_dir_label = QLabel(self.tr("Not selected"))
        self.dataset_dir_label.setWordWrap(True)
        self.dataset_dir_label.setStyleSheet(qss_font(FONT_SMALL))
        dataset_form.addRow(self.tr("Dataset directory"), self.dataset_dir_label)

        self.output_edit = QLineEdit(rfdetr_config.get_default_project_dir())
        output_row = QHBoxLayout()
        output_row.addWidget(self.output_edit, 1)
        self.output_btn = QPushButton(self.tr("Browse"))
        output_row.addWidget(self.output_btn)
        dataset_form.addRow(self.tr("Output directory"), output_row)
        outer.addWidget(dataset_group)

        model_group = QGroupBox(self.tr("Model"))
        model_form = QFormLayout(model_group)
        self.task_combo = QComboBox()
        self.task_combo.addItems(
            [self.tr("Segment"), self.tr("Detect")]
        )
        self.task_combo.setToolTip(
            self.tr(
                "Segmentation is the primary task; Detect uses the same "
                "data page and pipeline"
            )
        )
        model_form.addRow(self.tr("Task"), self.task_combo)

        self.variant_combo = QComboBox()
        model_form.addRow(self.tr("Model variant"), self.variant_combo)

        self.resolution_combo = QComboBox()
        self.resolution_combo.setEditable(True)
        model_form.addRow(self.tr("Resolution"), self.resolution_combo)
        self.resolution_hint = QLabel()
        self.resolution_hint.setWordWrap(True)
        self.resolution_hint.setStyleSheet(qss_font(FONT_SMALL))
        model_form.addRow("", self.resolution_hint)
        outer.addWidget(model_group)

        train_group = QGroupBox(self.tr("Training"))
        train_form = QFormLayout(train_group)
        self.env_edit = QLineEdit(
            get_default_training_python() or sys.executable
        )
        self.env_edit.setPlaceholderText(
            self.tr("Python executable that has rfdetr installed")
        )
        env_row = QHBoxLayout()
        env_row.addWidget(self.env_edit, 1)
        self.env_btn = QPushButton(self.tr("Browse"))
        env_row.addWidget(self.env_btn)
        train_form.addRow(self.tr("Python environment"), env_row)

        self.device_combo = QComboBox()
        for device in rfdetr_config.DEVICE_OPTIONS:
            self.device_combo.addItem(
                device or self.tr("Auto"), device
            )
        train_form.addRow(self.tr("Device"), self.device_combo)

        self.epochs_spin = QSpinBox()
        self.epochs_spin.setRange(1, 10000)
        self.epochs_spin.setValue(rfdetr_config.DEFAULT_TRAINING_CONFIG["epochs"])
        train_form.addRow(self.tr("Epochs"), self.epochs_spin)

        self.batch_combo = QComboBox()
        self.batch_combo.setEditable(True)
        for value in ("auto", "1", "2", "4", "8", "16", "32"):
            self.batch_combo.addItem(value)
        self.batch_combo.setCurrentText("4")
        train_form.addRow(self.tr("Batch size"), self.batch_combo)

        self.accum_spin = QSpinBox()
        self.accum_spin.setRange(1, 1024)
        self.accum_spin.setValue(
            rfdetr_config.DEFAULT_TRAINING_CONFIG["grad_accum_steps"]
        )
        train_form.addRow(self.tr("Gradient accumulation"), self.accum_spin)

        self.lr_spin = QDoubleSpinBox()
        self.lr_spin.setDecimals(6)
        self.lr_spin.setRange(0.0, 1.0)
        self.lr_spin.setSingleStep(0.00001)
        self.lr_spin.setValue(rfdetr_config.DEFAULT_TRAINING_CONFIG["lr"])
        train_form.addRow(self.tr("Learning rate"), self.lr_spin)

        self.lr_encoder_spin = QDoubleSpinBox()
        self.lr_encoder_spin.setDecimals(6)
        self.lr_encoder_spin.setRange(0.0, 1.0)
        self.lr_encoder_spin.setSingleStep(0.00001)
        self.lr_encoder_spin.setValue(
            rfdetr_config.DEFAULT_TRAINING_CONFIG["lr_encoder"]
        )
        train_form.addRow(self.tr("Encoder learning rate"), self.lr_encoder_spin)

        self.ema_check = QCheckBox(self.tr("Use EMA weights"))
        self.ema_check.setChecked(True)
        train_form.addRow("", self.ema_check)
        self.early_check = QCheckBox(self.tr("Early stopping"))
        train_form.addRow("", self.early_check)
        self.tensorboard_check = QCheckBox(self.tr("TensorBoard logs"))
        self.tensorboard_check.setChecked(True)
        train_form.addRow("", self.tensorboard_check)
        outer.addWidget(train_group)

        advanced_group = QGroupBox(self.tr("Advanced"))
        advanced_group.setCheckable(True)
        advanced_group.setChecked(False)
        advanced_form = QFormLayout(advanced_group)
        self.backbone_label = QLabel()
        self.backbone_label.setWordWrap(True)
        self.backbone_label.setStyleSheet(qss_font(FONT_SMALL))
        advanced_form.addRow(self.tr("Backbone"), self.backbone_label)
        self.resume_edit = QLineEdit()
        self.resume_edit.setPlaceholderText(
            self.tr("Optional checkpoint (.pth/.ckpt) to resume from")
        )
        advanced_form.addRow(self.tr("Resume"), self.resume_edit)
        self.advanced_group = advanced_group
        outer.addWidget(advanced_group)

        outer.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        return scroll

    def _build_train_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        status_row = QHBoxLayout()
        self.status_label = QLabel(self.tr("Ready"))
        self.status_label.setStyleSheet(qss_font(FONT_LARGE))
        status_row.addWidget(self.status_label, 1)
        self.start_btn = QPushButton(self.tr("Start Training"))
        self.stop_btn = QPushButton(self.tr("Stop"))
        self.stop_btn.setEnabled(False)
        self.export_btn = QPushButton(self.tr("Export ONNX"))
        self.export_btn.setEnabled(False)
        status_row.addWidget(self.start_btn)
        status_row.addWidget(self.stop_btn)
        status_row.addWidget(self.export_btn)
        layout.addLayout(status_row)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet(qss_font(FONT_CAPTION))
        layout.addWidget(self.log_view, 1)
        return page

    # -- wiring --------------------------------------------------------
    def _connect_signals(self):
        self.training_manager.training_log.connect(self.append_log)
        self.training_manager.training_started.connect(self._on_started)
        self.training_manager.training_completed.connect(self._on_completed)
        self.training_manager.training_error.connect(self._on_error)
        self.training_manager.training_stopped.connect(self._on_stopped)
        self.training_manager.export_completed.connect(self._on_exported)

        self.task_combo.currentIndexChanged.connect(self._on_task_changed)
        self.variant_combo.currentIndexChanged.connect(
            self._on_variant_changed
        )
        self.output_btn.clicked.connect(self._choose_output_dir)
        self.env_btn.clicked.connect(self._choose_environment)
        self.start_btn.clicked.connect(self.on_start_clicked)
        self.stop_btn.clicked.connect(self.on_stop_clicked)
        self.export_btn.clicked.connect(self.on_export_clicked)
        self.close_btn.clicked.connect(self.close)
        self.tab_widget.currentChanged.connect(self._on_tab_changed)

        self._on_task_changed()
        self._on_variant_changed()

    def _on_tab_changed(self, index):
        if index == 1:
            self._refresh_dataset_directory()

    def _on_task_changed(self):
        task = "Segment" if self.task_combo.currentIndex() == 0 else "Detect"
        self.variant_combo.blockSignals(True)
        self.variant_combo.clear()
        for variant in rfdetr_config.variants_for_task(task):
            self.variant_combo.addItem(variant.display_name, variant.key)
        default_key = rfdetr_config.DEFAULT_VARIANTS[task]
        index = self.variant_combo.findData(default_key)
        self.variant_combo.setCurrentIndex(max(index, 0))
        self.variant_combo.blockSignals(False)
        self._on_variant_changed()

    def _current_variant(self):
        key = self.variant_combo.currentData()
        return rfdetr_config.get_variant(key) if key else None

    def _on_variant_changed(self):
        variant = self._current_variant()
        if variant is None:
            return
        task = variant.task
        presets = rfdetr_config.SUGGESTED_RESOLUTIONS.get(task, [])
        self.resolution_combo.blockSignals(True)
        self.resolution_combo.clear()
        self.resolution_combo.addItem(self.tr("Model default"), "")
        for value in presets:
            self.resolution_combo.addItem(str(value), str(value))
        self.resolution_combo.setCurrentIndex(0)
        self.resolution_combo.blockSignals(False)
        self.resolution_hint.setText(
            self.tr(
                "Must be divisible by %1; empty uses the model default"
            ).replace("%1", str(variant.resolution_step))
        )
        self.backbone_label.setText(
            self.tr(
                "Determined by the model variant (%1); pick another variant "
                "to change it"
            ).replace("%1", variant.class_name)
        )
        if self.resolution_combo.currentIndex() < 0:
            self.resolution_combo.setEditText("")

    def _refresh_dataset_directory(self):
        self.training_data_directory = self.dataset_directory()
        if self.training_data_directory:
            self.dataset_dir_label.setText(self.training_data_directory)
        else:
            self.dataset_dir_label.setText(self.tr("Not selected"))

    def dataset_directory(self):
        """The directory RF-DETR receives: the folder that holds data.yaml.

        ``DatasetPanel`` writes the picked ``data.yaml`` (or a COCO folder)
        into ``config_widgets["data"]``; RF-DETR's ``dataset_dir`` is the
        folder itself.
        """

        path = ""
        field = self.config_widgets.get("data")
        if field is not None:
            try:
                path = field.text().strip()
            except AttributeError:
                path = ""
        if not path:
            return ""
        if os.path.isdir(path):
            return path
        return os.path.dirname(os.path.abspath(path))

    # -- actions -------------------------------------------------------
    def _choose_output_dir(self):
        directory = QFileDialog.getExistingDirectory(
            self, self.tr("Select Output Directory"), self.output_edit.text()
        )
        if directory:
            self.output_edit.setText(directory)

    def _choose_environment(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Select Python Executable"),
            self.env_edit.text(),
            "Python (python.exe python)",
        )
        if path:
            self.env_edit.setText(path)

    def collect_train_args(self):
        variant = self._current_variant()
        resolution = 0
        data = self.resolution_combo.currentData()
        text = self.resolution_combo.currentText().strip()
        if data not in (None, ""):
            resolution = int(data)
        elif text and text != self.resolution_combo.itemText(0):
            try:
                resolution = int(text)
            except ValueError:
                resolution = -1
        batch_text = self.batch_combo.currentText().strip().lower()
        return {
            "task": variant.task if variant else "",
            "variant": variant.key if variant else "",
            "class_name": variant.class_name if variant else "",
            "dataset_dir": self.dataset_directory(),
            "output_dir": self.output_edit.text().strip(),
            "epochs": self.epochs_spin.value(),
            "batch_size": batch_text if batch_text else "auto",
            "grad_accum_steps": self.accum_spin.value(),
            "resolution": resolution,
            "device": self.device_combo.currentData() or "",
            "lr": self.lr_spin.value(),
            "lr_encoder": self.lr_encoder_spin.value(),
            "use_ema": self.ema_check.isChecked(),
            "early_stopping": self.early_check.isChecked(),
            "tensorboard": self.tensorboard_check.isChecked(),
            "resume": self.resume_edit.text().strip()
            if self.advanced_group.isChecked()
            else "",
        }

    def on_start_clicked(self):
        args = self.collect_train_args()
        problems = rfdetr_config.validate_train_args(args)
        if problems:
            QMessageBox.warning(
                self, self.tr("Invalid Configuration"), "\n".join(problems)
            )
            return
        python_executable, external = self._training_environment()
        started, message = self.training_manager.start_training(
            args,
            python_executable=python_executable,
            external=external,
        )
        if not started:
            QMessageBox.warning(
                self, self.tr("Training Error"), message
            )

    def _training_environment(self):
        configured = self.env_edit.text().strip()
        if not configured:
            return None, False
        if getattr(sys, "frozen", False) and os.path.normcase(
            configured
        ) == os.path.normcase(sys.executable):
            # The frozen app cannot run worker.py itself; use the CLI.
            return None, False
        return configured, True

    def on_stop_clicked(self):
        if self.training_manager.stop_training():
            self.append_log(self.tr("Stopping training..."))

    def on_export_clicked(self):
        if not self.best_weights:
            QMessageBox.warning(
                self,
                self.tr("Export"),
                self.tr("Train a model before exporting"),
            )
            return
        args = self.collect_train_args()
        python_executable, external = self._training_environment()
        started, message = self.training_manager.start_export(
            args["class_name"],
            self.best_weights,
            args["output_dir"],
            python_executable=python_executable,
            external=external,
        )
        if not started:
            QMessageBox.warning(self, self.tr("Export"), message)

    # -- manager events ------------------------------------------------
    def append_log(self, message):
        if message:
            self.log_view.append(message)

    def _on_started(self, _args):
        self.status_label.setText(self.tr("Training"))
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.export_btn.setEnabled(False)

    def _on_completed(self, data):
        self.best_weights = data.get("best_weights", "")
        self.status_label.setText(self.tr("Completed"))
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.export_btn.setEnabled(bool(self.best_weights))
        self.append_log(
            self.tr("Training finished: %1").replace("%1", self.best_weights)
        )
        self.tab_widget.setCurrentIndex(2)

    def _on_error(self, message):
        self.status_label.setText(self.tr("Error"))
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.append_log(message)

    def _on_stopped(self):
        self.status_label.setText(self.tr("Stopped"))
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

    def _on_exported(self, data):
        model_path = data.get("model_path", "")
        self.append_log(
            self.tr("Exported ONNX: %1").replace("%1", model_path)
        )
        if model_path:
            self._register_auto_labeling(model_path)

    def _register_auto_labeling(self, model_path):
        """Write the RF-DETR auto-labeling config and load it in the app."""

        args = self.collect_train_args()
        mapping = {}
        try:
            mapping = self.data_panel.class_mapping_plan()
        except Exception as error:  # noqa: BLE001 - fall back to empty mapping
            logger.warning(f"Class mapping unavailable: {error}")
        class_names = trained_class_names(mapping)
        source_name = os.path.basename(
            os.path.normpath(args.get("output_dir") or "")
        )
        try:
            config_path = create_rfdetr_auto_labeling_config(
                os.path.dirname(model_path),
                model_path,
                class_names,
                args.get("task", ""),
                display_name=f"{source_name} ({args.get('class_name', '')})",
            )
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, self.tr("Apply Error"), str(error))
            return

        parent = self.parent()
        widget = getattr(parent, "auto_labeling_widget", None)
        loaded = False
        try:
            loaded = widget is not None and widget.load_custom_model_config(
                config_path
            )
        except Exception as error:  # noqa: BLE001 - reported to the UI
            logger.error(f"Failed to load the exported RF-DETR model: {error}")
        if not loaded:
            QMessageBox.warning(
                self,
                self.tr("Apply Error"),
                self.tr("Failed to load the exported model"),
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

    def closeEvent(self, event):
        try:
            self.training_manager.stop_training(wait=True)
        except Exception as error:  # noqa: BLE001 - closing must not fail
            logger.warning(f"Failed to stop RF-DETR training: {error}")
        super().closeEvent(event)


__all__ = ["RFDETRDialog"]
