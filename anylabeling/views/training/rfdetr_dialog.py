"""RF-DETR training UI: config page + shell controller (T17).

The window itself is the shared
:class:`~anylabeling.views.training.training_window.TrainingWindow`; this module
only supplies the RF-DETR config page and the controller that binds it to the
RF-DETR process manager, exporter and auto-labeling registration.
"""

import glob
import os
import sys

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from anylabeling.views.labeling.utils.qt import new_icon
from anylabeling.views.labeling.utils.style import FONT_SMALL, qss_font
from .widgets.ultralytics_widgets.style import get_advanced_toggle_btn_style

from ...services.auto_training.rfdetr import config as rfdetr_config
from ...services.auto_training.ultralytics.config import ICON_SIZE_NORMAL
from ...services.auto_training.rfdetr import environment as rfdetr_env
from ...services.auto_training.rfdetr.export_auto_labeling import (
    create_rfdetr_auto_labeling_config,
    trained_class_names,
)
from ...services.training.runtime.session import TrainingSessionRegistry
from .rfdetr_manager import RFDETRTrainingManager
from .framework import DEFAULT_EXPORT_FORMAT, TrainingFrameworkController
from .training_window import TrainingWindow

_TR = "RFDETRDialog"


class RFDETRConfigPage(QWidget):
    """RF-DETR specific form (task/variant/resolution/hyper-parameters)."""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.window = parent
        self._build_ui()

    # -- UI ------------------------------------------------------------
    def _build_ui(self):
        page = QWidget()
        outer = QVBoxLayout(page)

        dataset_group = QGroupBox(self.tr("Data & Output"))
        self.data_output_group = dataset_group
        dataset_form = QFormLayout(dataset_group)
        self.dataset_dir_label = QLabel(self.tr("Not selected"))
        self.dataset_dir_label.setWordWrap(True)
        self.dataset_dir_label.setStyleSheet(qss_font(FONT_SMALL))
        dataset_form.addRow(
            self.tr("Dataset directory"), self.dataset_dir_label
        )
        # T23: the default runs root belongs to this window's session; the
        # legacy framework default remains the fallback for controller stubs.
        default_output_dir = (
            getattr(self.controller, "default_project_dir", "") or ""
        ) or rfdetr_config.get_default_project_dir()
        self.output_edit = QLineEdit(default_output_dir)
        output_row = QHBoxLayout()
        output_row.addWidget(self.output_edit, 1)
        self.output_btn = QPushButton(self.tr("Browse"))
        output_row.addWidget(self.output_btn)
        dataset_form.addRow(self.tr("Output directory"), output_row)
        outer.addWidget(dataset_group)

        model_group = QGroupBox(self.tr("Model"))
        self.model_group = model_group
        model_form = QFormLayout(model_group)
        self.task_combo = QComboBox()
        self.task_combo.addItems([self.tr("Segment"), self.tr("Detect")])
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
        self.training_group = train_group
        train_form = QFormLayout(train_group)
        self.device_combo = QComboBox()
        for device in rfdetr_config.DEVICE_OPTIONS:
            self.device_combo.addItem(device or self.tr("Auto"), device)
        train_form.addRow(self.tr("Device"), self.device_combo)

        self.epochs_spin = QSpinBox()
        self.epochs_spin.setRange(1, 10000)
        self.epochs_spin.setValue(
            rfdetr_config.DEFAULT_TRAINING_CONFIG["epochs"]
        )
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
        train_form.addRow(
            self.tr("Encoder learning rate"), self.lr_encoder_spin
        )

        early_row = QWidget()
        early_layout = QHBoxLayout(early_row)
        early_layout.setContentsMargins(0, 0, 0, 0)
        early_layout.setSpacing(6)
        self.early_check = QCheckBox(self.tr("Early stopping"))
        self.patience_label = QLabel(self.tr("Patience:"))
        self.patience_spin = QSpinBox()
        self.patience_spin.setRange(1, 100000)
        self.patience_spin.setValue(
            rfdetr_config.DEFAULT_TRAINING_CONFIG[
                "early_stopping_patience"
            ]
        )
        early_layout.addWidget(self.early_check)
        early_layout.addWidget(self.patience_label)
        early_layout.addWidget(self.patience_spin)
        early_layout.addStretch()
        train_form.addRow("", early_row)
        self.early_check.toggled.connect(self._update_patience_enabled)
        self._update_patience_enabled(self.early_check.isChecked())
        outer.addWidget(train_group)

        # Advanced settings: same collapsible header/button style as YOLO.
        advanced_container = QWidget()
        self.advanced_container = advanced_container
        advanced_container_layout = QVBoxLayout(advanced_container)
        advanced_container_layout.setContentsMargins(0, 0, 0, 0)

        header_widget = QWidget()
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(5)
        advanced_label = QLabel(self.tr("Advanced"))
        self.advanced_header_label = advanced_label
        advanced_label.setStyleSheet("font-weight: bold;")
        header_layout.addWidget(advanced_label)
        self.advanced_toggle_btn = QPushButton()
        self.advanced_toggle_btn.setFixedSize(*ICON_SIZE_NORMAL)
        self.advanced_toggle_btn.setStyleSheet(
            get_advanced_toggle_btn_style()
        )
        self.advanced_toggle_btn.setIcon(
            QIcon(new_icon("caret-down", "svg"))
        )
        self.advanced_toggle_btn.clicked.connect(
            self.toggle_advanced_settings
        )
        header_layout.addWidget(self.advanced_toggle_btn)
        header_layout.addStretch()
        advanced_container_layout.addWidget(header_widget)

        self.advanced_content_widget = QWidget()
        self.advanced_content_widget.setVisible(False)
        advanced_content_layout = QVBoxLayout(
            self.advanced_content_widget
        )

        strategy_group = QGroupBox(self.tr("Training Strategy"))
        strategy_form = QFormLayout(strategy_group)
        self.ema_check = QCheckBox(self.tr("Use EMA weights"))
        self.ema_check.setChecked(True)
        strategy_form.addRow("", self.ema_check)
        self.tensorboard_check = QCheckBox(self.tr("TensorBoard logs"))
        self.tensorboard_check.setChecked(True)
        strategy_form.addRow("", self.tensorboard_check)
        advanced_content_layout.addWidget(strategy_group)

        advanced_model_group = QGroupBox(self.tr("Model"))
        advanced_model_form = QFormLayout(advanced_model_group)
        self.backbone_label = QLabel()
        self.backbone_label.setWordWrap(True)
        self.backbone_label.setStyleSheet(qss_font(FONT_SMALL))
        advanced_model_form.addRow(self.tr("Backbone"), self.backbone_label)
        self.resume_edit = QLineEdit()
        self.resume_edit.setPlaceholderText(
            self.tr("Optional checkpoint (.pth/.ckpt) to resume from")
        )
        advanced_model_form.addRow(self.tr("Resume"), self.resume_edit)
        advanced_content_layout.addWidget(advanced_model_group)

        advanced_container_layout.addWidget(
            self.advanced_content_widget
        )
        outer.addWidget(advanced_container)
        self.advanced_group = self.advanced_content_widget

        outer.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(scroll)

        self.task_combo.currentIndexChanged.connect(self._on_task_changed)
        self.variant_combo.currentIndexChanged.connect(
            self._on_variant_changed
        )
        self.output_btn.clicked.connect(self._choose_output_dir)
        self._on_task_changed()

    # -- variant/resolution -------------------------------------------
    def _on_task_changed(self):
        task = "Segment" if self.task_combo.currentIndex() == 0 else "Detect"
        self.variant_combo.blockSignals(True)
        self.variant_combo.clear()
        for variant in rfdetr_config.variants_for_task(task):
            self.variant_combo.addItem(variant.display_name, variant.key)
        index = self.variant_combo.findData(
            rfdetr_config.DEFAULT_VARIANTS[task]
        )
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
        presets = rfdetr_config.SUGGESTED_RESOLUTIONS.get(variant.task, [])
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

    def _choose_output_dir(self):
        directory = QFileDialog.getExistingDirectory(
            self, self.tr("Select Output Directory"), self.output_edit.text()
        )
        if directory:
            self.output_edit.setText(directory)

    def _update_patience_enabled(self, enabled):
        """Patience only matters while early stopping is enabled."""

        self.patience_spin.setEnabled(bool(enabled))
        self.patience_label.setEnabled(bool(enabled))

    def toggle_advanced_settings(self):
        """Collapse/expand the advanced section (same look as YOLO)."""

        visible = self.advanced_content_widget.isHidden()
        self.advanced_content_widget.setVisible(visible)
        self.advanced_toggle_btn.setIcon(
            QIcon(new_icon("caret-up" if visible else "caret-down", "svg"))
        )

    # -- data path -----------------------------------------------------
    def dataset_directory(self):
        """The folder RF-DETR receives: the folder that holds data.yaml."""

        path = ""
        if self.window is not None and getattr(
            self.window, "config_widgets", None
        ):
            field = self.window.config_widgets.get("data")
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

    def refresh_dataset_directory(self):
        directory = self.dataset_directory()
        self.dataset_dir_label.setText(
            directory or self.tr("Not selected")
        )

    # -- args/settings -------------------------------------------------
    def collect_args(self):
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
            "early_stopping_patience": self.patience_spin.value(),
            "tensorboard": self.tensorboard_check.isChecked(),
            "resume": self.resume_edit.text().strip()
            if not self.advanced_content_widget.isHidden()
            else "",
        }

    def collect_settings(self):
        return {
            "task": self.task_combo.currentIndex(),
            "variant": self.variant_combo.currentData(),
            "resolution": self.resolution_combo.currentData() or "",
            "output_dir": self.output_edit.text().strip(),
            "device": self.device_combo.currentData() or "",
            "epochs": self.epochs_spin.value(),
            "batch_size": self.batch_combo.currentText().strip(),
            "grad_accum_steps": self.accum_spin.value(),
            "lr": self.lr_spin.value(),
            "lr_encoder": self.lr_encoder_spin.value(),
            "use_ema": self.ema_check.isChecked(),
            "early_stopping": self.early_check.isChecked(),
            "early_stopping_patience": self.patience_spin.value(),
            "tensorboard": self.tensorboard_check.isChecked(),
        }

    def apply_settings(self, settings):
        task = settings.get("task")
        if isinstance(task, int) and 0 <= task <= 1:
            self.task_combo.setCurrentIndex(task)
        variant = settings.get("variant")
        if variant:
            index = self.variant_combo.findData(variant)
            if index >= 0:
                self.variant_combo.setCurrentIndex(index)
        resolution = settings.get("resolution")
        if resolution:
            index = self.resolution_combo.findData(str(resolution))
            if index >= 0:
                self.resolution_combo.setCurrentIndex(index)
        if settings.get("output_dir"):
            self.output_edit.setText(settings["output_dir"])
        device_index = self.device_combo.findData(settings.get("device") or "")
        if device_index >= 0:
            self.device_combo.setCurrentIndex(device_index)
        for key, widget in (
            ("epochs", self.epochs_spin),
            ("grad_accum_steps", self.accum_spin),
            ("early_stopping_patience", self.patience_spin),
        ):
            value = settings.get(key)
            if isinstance(value, int) and value >= 1:
                widget.setValue(value)
        batch_size = settings.get("batch_size")
        if batch_size:
            self.batch_combo.setCurrentText(str(batch_size))
        for key, widget, caster in (
            ("lr", self.lr_spin, float),
            ("lr_encoder", self.lr_encoder_spin, float),
        ):
            value = settings.get(key)
            if isinstance(value, (int, float)):
                widget.setValue(caster(value))
        for key, widget in (
            ("use_ema", self.ema_check),
            ("early_stopping", self.early_check),
            ("tensorboard", self.tensorboard_check),
        ):
            if isinstance(settings.get(key), bool):
                widget.setChecked(settings[key])


class RFDETRController(TrainingFrameworkController):
    """Binds the RF-DETR page to its manager, exporter and registration."""

    key = "rfdetr"
    window_title = QCoreApplication.translate(_TR, "RF-DETR Training")
    export_label = QCoreApplication.translate(_TR, "Export ONNX")
    # T21: RF-DETR only exports ONNX, so the shell hides the format selector
    # and always passes ``export_format="onnx"``.
    export_formats = (DEFAULT_EXPORT_FORMAT,)
    default_export_format = DEFAULT_EXPORT_FORMAT
    supports_preview = True

    def __init__(self, session=None):
        # T23: each RF-DETR window gets its own session (settings file,
        # default runs root); omitting it keeps the historical base paths.
        self.session = session or TrainingSessionRegistry().standalone(
            "rfdetr"
        )
        self.settings_path = self.session.settings_path
        self.default_project_dir = self.session.default_project_dir
        self.page = None

    def preview_images(self, limit=6):
        """Dataset samples (the shell's optional preview strip)."""

        dataset = self.page.dataset_directory() if self.page else ""
        if not dataset:
            return []
        extensions = {".bmp", ".jpeg", ".jpg", ".png", ".webp"}
        found = []
        for pattern in (
            "images/train/*",
            "train/images/*",
            "train/*",
            "images/val/*",
            "val/images/*",
            "valid/images/*",
        ):
            for path in sorted(glob.glob(os.path.join(dataset, pattern))):
                if os.path.splitext(path)[1].lower() in extensions:
                    found.append(path)
            if len(found) >= limit:
                break
        return found[:limit]

    def build_config_page(self, parent):
        self.page = RFDETRConfigPage(self, parent)
        return self.page

    def collect_args(self):
        self.page.refresh_dataset_directory()
        return self.page.collect_args()

    def validate_args(self, args):
        return rfdetr_config.validate_train_args(args)

    def collect_settings(self):
        return self.page.collect_settings()

    def apply_settings(self, settings):
        self.page.apply_settings(settings)

    def default_python(self):
        return rfdetr_env.get_default_training_python()

    def create_environment_manager(self):
        return rfdetr_env.get_environment_manager()

    def create_manager(self):
        return RFDETRTrainingManager()

    def start(self, manager, args, python, external):
        return manager.start_training(
            args, python_executable=python, external=external
        )

    def start_export(self, manager, args, python, external):
        # ``args["export_format"]`` is the shell's ONNX selection; the RF-DETR
        # exporter has no format argument and always writes ONNX.
        return manager.start_export(
            args.get("class_name", ""),
            args.get("weights", ""),
            args.get("output_dir", ""),
            python_executable=python,
            external=external,
        )

    def register_export(self, export_data, args):
        mapping = {}
        if self.page is not None and self.page.window is not None:
            panel = getattr(self.page.window, "data_panel", None)
            if panel is not None:
                try:
                    mapping = panel.class_mapping_plan()
                except Exception:  # noqa: BLE001 - fall back to no classes
                    mapping = {}
        class_names = trained_class_names(mapping)
        source_name = os.path.basename(
            os.path.normpath(args.get("output_dir") or "")
        )
        model_path = export_data.get("model_path", "")
        return create_rfdetr_auto_labeling_config(
            os.path.dirname(model_path),
            model_path,
            class_names,
            args.get("task", ""),
            display_name=f"{source_name} ({args.get('class_name', '')})",
        )


def RFDETRDialog(parent=None, session=None):
    """Backwards-compatible factory: build the shell with the RF-DETR page.

    ``session`` (T23) isolates settings and default runs per window; omitting
    it keeps the historical base paths.
    """

    controller = RFDETRController(session=session)
    settings_path = (
        session.settings_path
        if session is not None
        else controller.settings_path
    )
    window = TrainingWindow(
        controller,
        settings_path=settings_path,
        parent=parent,
    )
    window.training_session = session or controller.session
    return window


__all__ = ["RFDETRConfigPage", "RFDETRController", "RFDETRDialog"]
