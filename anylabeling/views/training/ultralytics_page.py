"""Ultralytics config page (T18 2b).

The window shell lives in :class:`views.training.training_window.TrainingWindow`;
this module only supplies the YOLO config tab: task type, basic/model settings,
training/advanced hyper-parameters, the environment field with its CUDA
selection and probe, and the config import/export + validation helpers.

The page never imports the shell.  It talks to the hosting window through the
duck-typed ``self.window`` (set from the parent passed by
``build_config_page``) and to the controller through ``self.controller``.
"""

import os

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.utils.qt import new_icon
from anylabeling.views.training.widgets.ultralytics_widgets import (
    CustomCheckBox,
    CustomComboBox,
    CustomDoubleSpinBox,
    CustomLineEdit,
    CustomQPushButton,
    CustomSpinBox,
    SecondaryButton,
)
from anylabeling.views.training.widgets.ultralytics_widgets.style import (
    get_advanced_toggle_btn_style,
)
from anylabeling.services.auto_training.ultralytics._io import (
    load_config,
    load_config_from_file,
    save_config_to_file,
)
from anylabeling.services.auto_training.ultralytics.config import (
    DEFAULT_TRAINING_CONFIG,
    ICON_SIZE_NORMAL,
    NUM_WORKERS,
    OPTIMIZER_OPTIONS,
    TASK_TYPES,
    get_default_project_dir,
    get_settings_config_path,
)
from anylabeling.services.auto_training.ultralytics.environment import (
    resolve_training_python,
)
from anylabeling.services.training.dataset.readers.yolo import inspect_dataset
from anylabeling.services.training.dataset.view import (
    build_database_training_view,
    build_training_view,
)
from anylabeling.views.file_dialogs import choose_directory, choose_open_file

#: Translation context kept from the old one-file dialog.  Moving the strings
#: to new classes must not change their context, or the existing ``.qm`` files
#: would stop translating them.  ``_tr`` + ``TRANSLATION_CONTEXT`` is the
#: supplemental scan's documented way to keep that context.
_TR_CONTEXT = "UltralyticsDialog"
TRANSLATION_CONTEXT = "UltralyticsDialog"
_MISSING = object()


def _project_default_dir(page):
    """Runs root for a window (T23: session-aware, legacy fallback).

    Kept as a module helper because a few callers/tests exercise
    ``init_basic_settings``/``apply_default_project`` on a bare namespace.
    """

    controller = getattr(page, "controller", None)
    configured = getattr(controller, "default_project_dir", "") or ""
    return configured or get_default_project_dir()


class UltralyticsConfigPage(QWidget):
    """The YOLO "Config" tab (task/basic/model/training/environment)."""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.window = parent
        self.selected_task_type = None
        self._auto_project = True
        self.task_type_buttons = {}
        self.names = []

        # Fallback container only used when the page is built without a shell
        # (tests); production always shares ``self.window.config_widgets``.
        self._empty_config_widgets = {}

        saved_basic_config = (
            getattr(controller, "saved_basic_config", {}) or {}
        )
        self.training_python_setting = getattr(
            controller, "training_python_setting", None
        )
        self.external_environment = bool(
            getattr(controller, "external_environment", False)
        )
        self.training_python = getattr(
            controller,
            "training_python",
            resolve_training_python(self.training_python_setting),
        )
        self.training_data_directory = getattr(
            controller, "training_data_directory", ""
        )
        self.auto_install_packages = getattr(
            controller, "auto_install_packages", True
        )
        self.environment_result = None
        self.environment_error = None
        self.environment_error_type = None
        self.environment_ready = False
        self._pending_device_selection = None
        self._cuda_layout = None
        self.total_epochs = 0

        self._build_ui()

        panel = self._data_panel()
        if panel is not None:
            panel.restore_data_source(saved_basic_config)
            panel.reload_dataset()

    # -- shell access --------------------------------------------------
    def _tr(self, text):
        """Keep the old ``UltralyticsDialog`` translation context."""

        return QCoreApplication.translate(_TR_CONTEXT, text)

    @property
    def config_widgets(self):
        """The shell's widget map; the page keeps no separate copy."""

        window = self.window
        if window is not None and getattr(
            window, "config_widgets", None
        ) is not None:
            return window.config_widgets
        return self._empty_config_widgets

    def _data_panel(self):
        return getattr(self.window, "data_panel", None)

    def append_training_log(self, text):
        """Route page log lines through the controller onto the shell log."""

        self.controller.append_log(text)

    def _load_saved_config(self):
        """Saved config for this window's session (T23)."""

        loader = getattr(self.controller, "load_session_config", None)
        if callable(loader):
            try:
                return loader() or {}
            except Exception as error:  # noqa: BLE001 - defaults are safe
                logger.warning(
                    f"Could not load the saved training config: {error}"
                )
        return load_config() or {}

    # -- UI ------------------------------------------------------------
    def _build_ui(self):
        layout = QVBoxLayout(self)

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

        self.load_default_config()

    # -- task type -----------------------------------------------------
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
            os.path.join(_project_default_dir(self), task)
        )

    def create_task_handler(self, task_type):
        def handler():
            self.on_task_type_selected(task_type)

        return handler

    def init_task_configuration(self, parent_layout):
        config_widget = QWidget()
        config_layout = QVBoxLayout(config_widget)

        task_type_layout = QHBoxLayout()
        task_type_layout.addWidget(QLabel(self._tr("Task Type:")))
        for task_type in TASK_TYPES:
            button = CustomQPushButton(self._tr(task_type))
            button.clicked.connect(self.create_task_handler(task_type))
            task_type_layout.addWidget(button)
            self.task_type_buttons[task_type] = button

        task_type_layout.addStretch()
        config_layout.addLayout(task_type_layout)
        parent_layout.addWidget(config_widget)

    # -- data/output + model settings ---------------------------------
    def browse_project_dir(self):
        current = self.config_widgets["project"].text().strip()
        directory = choose_directory(
            self,
            self._tr("Select Project Directory"),
            current,
        )
        if not directory:
            return
        self.config_widgets["project"].setText(directory)
        # An explicitly picked folder is the operator's choice: stop following
        # the per-task default, exactly like editing the field by hand
        # (fork.94).
        self._auto_project = False

    def browse_model_file(self):
        file_path = choose_open_file(
            self,
            self._tr("Select Model File"),
            "",
            "Model Files (*.pt);;All Files (*)",
        )
        if file_path:
            self.config_widgets["model"].setText(file_path)

    def browse_pose_config_file(self):
        file_path = choose_open_file(
            self,
            self._tr("Select Pose Config File"),
            "",
            "YAML Files (*.yaml *.yml);;All Files (*)",
        )
        if file_path:
            self.config_widgets["pose_config"].setText(file_path)

    def browse_training_environment(self):
        current_path = self.config_widgets["env"].text().strip()
        file_path = choose_open_file(
            self,
            self._tr("Select Python Executable"),
            current_path,
            self._tr("All Files (*)"),
        )
        if file_path:
            self.config_widgets["env"].setText(file_path)
            self.configure_training_environment(file_path)
            self._sync_window_environment(file_path)

    def _sync_window_environment(self, value):
        """Keep the shell's environment field in step with the config page."""

        env_edit = getattr(self.window, "env_edit", None)
        if env_edit is None:
            return
        text = value.strip() if isinstance(value, str) else ""
        if env_edit.text().strip() != text:
            env_edit.setText(text)

    def _on_env_edited(self):
        changed = self.configure_training_environment(
            self.config_widgets["env"].text()
        )
        if changed:
            self._sync_window_environment(self.config_widgets["env"].text())

    def configure_training_environment(self, value):
        configured_python = value.strip() if isinstance(value, str) else ""
        configured_python = configured_python or None
        if configured_python == self.training_python_setting:
            return False

        self.training_python_setting = configured_python
        self.external_environment = bool(configured_python)
        self.training_python = resolve_training_python(configured_python)
        self.controller.training_manager.configure_environment(
            configured_python, self.auto_install_packages
        )
        self.controller.export_manager.configure_environment(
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
                self._tr("GPU %d: %s") % (index, gpu["name"])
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
                self._tr("Unavailable")
                if self.environment_error
                else self._tr("Detecting...")
            )
            device_widget.setEnabled(False)
        device_widget.blockSignals(False)
        self.on_device_changed(device_widget.currentText())

    def detect_environment(self):
        if getattr(self, "window", _MISSING) is None:
            # The page is only probed through its shell; a standalone page
            # (tests) has no place to show the result.
            return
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
        self.controller.environment_manager.probe(
            self.training_python,
            self.auto_install_packages,
            external_environment=self.external_environment,
        )

    def on_environment_event(self, event_type, data):
        """Apply a probe event forwarded by the controller (main thread)."""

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
        elif event_type == "environment_error":
            self.environment_result = data.get("environment")
            self.environment_error = data.get("error", "Unknown error")
            self.environment_error_type = data.get("error_type")
            if data.get("details"):
                self.environment_error += "\n" + data["details"]
            self.environment_ready = False
            self.apply_environment_result()

    def init_basic_settings(self, parent_layout):
        """Create the ``Data & Output`` and ``Model`` section groups.

        The shell-owned environment field is still bound here (its value is
        part of the saved config), while the device selector now lives in the
        ``Training`` group built by :meth:`init_train_settings`.
        """

        data_output_group = QGroupBox(self._tr("Data & Output"))
        data_output_layout = QFormLayout(data_output_group)
        data_output_layout.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow
        )
        data_output_layout.setRowWrapPolicy(
            QFormLayout.RowWrapPolicy.DontWrapRows
        )

        self.config_widgets["project"] = CustomLineEdit()
        selected_task_type = (
            self.selected_task_type.lower()
            if self.selected_task_type
            else "detect"
        )
        text_project = os.path.join(
            _project_default_dir(self), selected_task_type
        )
        self.config_widgets["project"].setText(text_project)
        self.config_widgets["project"].textEdited.connect(
            self._on_project_edited
        )
        # The project is a directory (Ultralytics writes ``project/name``), so it
        # needs a folder picker: typing or pasting the path was the only way to
        # change it before fork.94.
        project_layout = QHBoxLayout()
        project_browse_btn = SecondaryButton(self._tr("Browse"))
        project_browse_btn.setToolTip(
            self._tr("Select the output directory of the training runs")
        )
        project_browse_btn.clicked.connect(self.browse_project_dir)
        project_layout.addWidget(self.config_widgets["project"])
        project_layout.addWidget(project_browse_btn)
        data_output_layout.addRow(self._tr("Project:"), project_layout)

        self.config_widgets["name"] = CustomLineEdit()
        self.config_widgets["name"].setText("exp")
        data_output_layout.addRow(
            self._tr("Name:"), self.config_widgets["name"]
        )

        # The environment field is shell-owned (one place for every framework);
        # the page only reads/writes the same widget so config save/load keeps
        # working.
        window = getattr(self, "window", None)
        self.config_widgets["env"] = getattr(
            window, "env_edit", CustomLineEdit()
        )

        self.data_output_group = data_output_group
        parent_layout.addWidget(data_output_group)

        model_group = QGroupBox(self._tr("Model"))
        model_layout = QFormLayout(model_group)
        model_layout.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow
        )
        model_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)

        model_row_layout = QHBoxLayout()
        self.config_widgets["model"] = CustomLineEdit()
        model_browse_btn = SecondaryButton(self._tr("Browse"))
        model_browse_btn.clicked.connect(self.browse_model_file)
        model_row_layout.addWidget(self.config_widgets["model"])
        model_row_layout.addWidget(model_browse_btn)
        model_layout.addRow(self._tr("Model:"), model_row_layout)

        pose_config_layout = QHBoxLayout()
        self.config_widgets["pose_config"] = CustomLineEdit()
        pose_config_browse_btn = SecondaryButton(self._tr("Browse"))
        pose_config_browse_btn.clicked.connect(self.browse_pose_config_file)
        pose_config_layout.addWidget(self.config_widgets["pose_config"])
        pose_config_layout.addWidget(pose_config_browse_btn)

        self.pose_config_label = QLabel(self._tr("Pose Config:"))
        model_layout.addRow(self.pose_config_label, pose_config_layout)
        self.pose_config_layout = pose_config_layout

        self.pose_config_label.setVisible(False)
        self.config_widgets["pose_config"].setVisible(False)
        pose_config_browse_btn.setVisible(False)

        self.model_group = model_group
        parent_layout.addWidget(model_group)

    def _on_project_edited(self, _text):
        """Stop overriding the project path once the operator types in it."""

        self._auto_project = False

    # -- train/advanced settings --------------------------------------
    def apply_efficiency_preset(self):
        """Match the standalone train.py for maximum speed on Windows."""

        for key, value in (
            ("imgsz", 800),
            ("workers", 0),
            ("mosaic", 0.0),
            ("overlap_mask", False),
            ("mask_ratio", 1),
            ("plots", False),
        ):
            widget = self.config_widgets.get(key)
            if widget is None:
                continue
            if isinstance(value, bool):
                widget.setChecked(value)
            else:
                widget.setValue(value)
        self.append_training_log(
            self._tr(
                "Applied efficiency preset: imgsz 800, workers 0, "
                "mosaic/overlap off, mask ratio 1, plots off"
            )
        )

    def toggle_advanced_settings(self):
        """Toggle the visibility of advanced settings"""
        if not self.advanced_content_widget.isHidden():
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
        """Create the Training group and the top-level Advanced section."""

        training_group = QGroupBox(self._tr("Training"))
        layout = QVBoxLayout(training_group)

        # Device selector, moved out of the old "Basic Settings" group.
        device_layout = QHBoxLayout()
        device_layout.addWidget(QLabel(self._tr("Device:")))
        self.config_widgets["device"] = CustomComboBox()
        self.device_checkboxes = QWidget()
        self.device_checkboxes.setVisible(False)
        self.config_widgets["device"].currentTextChanged.connect(
            self.on_device_changed
        )
        device_layout.addWidget(self.config_widgets["device"])
        device_layout.addWidget(self.device_checkboxes)
        device_layout.addStretch()
        layout.addLayout(device_layout)

        # Training hyper-parameters (formerly a "Basic" sub-group; flattened
        # into the Training group, the widgets and keys are unchanged).
        basic_layout = QHBoxLayout()
        basic_layout.addWidget(QLabel(self._tr("Epochs:")))
        self.config_widgets["epochs"] = CustomSpinBox()
        self.config_widgets["epochs"].setRange(1, 10000)
        self.config_widgets["epochs"].setValue(
            DEFAULT_TRAINING_CONFIG["epochs"]
        )
        basic_layout.addWidget(self.config_widgets["epochs"])

        basic_layout.addWidget(QLabel(self._tr("Batch:")))
        self.config_widgets["batch"] = CustomSpinBox()
        self.config_widgets["batch"].setRange(-1, 8192)
        self.config_widgets["batch"].setValue(DEFAULT_TRAINING_CONFIG["batch"])
        basic_layout.addWidget(self.config_widgets["batch"])

        basic_layout.addWidget(QLabel(self._tr("Image Size:")))
        self.config_widgets["imgsz"] = CustomSpinBox()
        self.config_widgets["imgsz"].setRange(32, 8192)
        self.config_widgets["imgsz"].setValue(DEFAULT_TRAINING_CONFIG["imgsz"])
        basic_layout.addWidget(self.config_widgets["imgsz"])

        basic_layout.addWidget(QLabel(self._tr("Workers:")))
        self.config_widgets["workers"] = CustomSpinBox()
        self.config_widgets["workers"].setRange(0, NUM_WORKERS)
        self.config_widgets["workers"].setValue(
            DEFAULT_TRAINING_CONFIG["workers"]
        )
        basic_layout.addWidget(self.config_widgets["workers"])

        self.config_widgets["single_cls"] = CustomCheckBox(
            self._tr("Single Class")
        )
        self.config_widgets["single_cls"].setChecked(
            DEFAULT_TRAINING_CONFIG["single_cls"]
        )
        basic_layout.addWidget(self.config_widgets["single_cls"])

        basic_layout.addStretch()
        layout.addLayout(basic_layout)

        self.training_group = training_group
        parent_layout.addWidget(training_group)
        # The device widget now exists: apply the probe state like before.
        self.apply_environment_result()

        # Advanced settings: a top-level collapsible block (not nested in
        # Training), with the same header/content layout as RF-DETR.
        advanced_container = QWidget()
        advanced_container_layout = QVBoxLayout(advanced_container)
        advanced_container_layout.setContentsMargins(0, 0, 0, 0)

        header_widget = QWidget()
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(5)

        advanced_label = QLabel(self._tr("Advanced"))
        advanced_label.setStyleSheet("font-weight: bold;")
        header_layout.addWidget(advanced_label)

        # Collapse/Expand button
        self.advanced_toggle_btn = QPushButton()
        self.advanced_toggle_btn.setFixedSize(*ICON_SIZE_NORMAL)
        self.advanced_toggle_btn.setStyleSheet(get_advanced_toggle_btn_style())
        self.advanced_toggle_btn.setIcon(QIcon(new_icon("caret-down", "svg")))
        self.advanced_toggle_btn.clicked.connect(self.toggle_advanced_settings)
        header_layout.addWidget(self.advanced_toggle_btn)
        self.efficiency_btn = QPushButton(self._tr("Efficiency preset"))
        self.efficiency_btn.setToolTip(
            self._tr(
                "Match the standalone train.py: imgsz 800, workers 0, "
                "no mosaic/overlap, mask ratio 1, no plots"
            )
        )
        self.efficiency_btn.clicked.connect(self.apply_efficiency_preset)
        header_layout.addWidget(self.efficiency_btn)
        header_layout.addStretch()
        advanced_container_layout.addWidget(header_widget)

        self.advanced_content_widget = QWidget()
        self.advanced_content_widget.setVisible(False)
        advanced_layout = QVBoxLayout(self.advanced_content_widget)

        # 1. Training Strategy
        strategy_group = QGroupBox(self._tr("Training Strategy"))
        strat_layout = QHBoxLayout(strategy_group)
        strat_layout.addWidget(QLabel(self._tr("Time (h):")))
        self.config_widgets["time"] = CustomDoubleSpinBox()
        self.config_widgets["time"].setValue(DEFAULT_TRAINING_CONFIG["time"])
        self.config_widgets["time"].setSpecialValueText(self._tr("None"))
        strat_layout.addWidget(self.config_widgets["time"])

        strat_layout.addWidget(QLabel(self._tr("Patience:")))
        self.config_widgets["patience"] = CustomSpinBox()
        self.config_widgets["patience"].setRange(1, 10000)
        self.config_widgets["patience"].setValue(
            DEFAULT_TRAINING_CONFIG["patience"]
        )
        strat_layout.addWidget(self.config_widgets["patience"])

        strat_layout.addWidget(QLabel(self._tr("Close Mosaic:")))
        self.config_widgets["close_mosaic"] = CustomSpinBox()
        self.config_widgets["close_mosaic"].setRange(0, 1000)
        self.config_widgets["close_mosaic"].setValue(
            DEFAULT_TRAINING_CONFIG["close_mosaic"]
        )
        strat_layout.addWidget(self.config_widgets["close_mosaic"])

        strat_layout.addWidget(QLabel(self._tr("Optimizer:")))
        self.config_widgets["optimizer"] = CustomComboBox()
        self.config_widgets["optimizer"].addItems(OPTIMIZER_OPTIONS)
        strat_layout.addWidget(self.config_widgets["optimizer"])

        self.config_widgets["cos_lr"] = CustomCheckBox(self._tr("Cosine LR"))
        self.config_widgets["cos_lr"].setChecked(
            DEFAULT_TRAINING_CONFIG["cos_lr"]
        )
        strat_layout.addWidget(self.config_widgets["cos_lr"])
        self.config_widgets["amp"] = CustomCheckBox(self._tr("AMP"))
        self.config_widgets["amp"].setChecked(DEFAULT_TRAINING_CONFIG["amp"])
        strat_layout.addWidget(self.config_widgets["amp"])
        self.config_widgets["multi_scale"] = CustomCheckBox(
            self._tr("Multi Scale")
        )
        self.config_widgets["multi_scale"].setChecked(
            DEFAULT_TRAINING_CONFIG["multi_scale"]
        )
        strat_layout.addWidget(self.config_widgets["multi_scale"])
        strat_layout.addStretch()
        advanced_layout.addWidget(strategy_group)

        # 2. Learning Rate
        lr_group = QGroupBox(self._tr("Learning Rate"))
        lr_layout = QHBoxLayout(lr_group)
        lr_layout.addWidget(QLabel(self._tr("LR0:")))
        self.config_widgets["lr0"] = CustomDoubleSpinBox()
        self.config_widgets["lr0"].setDecimals(6)
        self.config_widgets["lr0"].setValue(DEFAULT_TRAINING_CONFIG["lr0"])
        lr_layout.addWidget(self.config_widgets["lr0"])

        lr_layout.addWidget(QLabel(self._tr("LRF:")))
        self.config_widgets["lrf"] = CustomDoubleSpinBox()
        self.config_widgets["lrf"].setDecimals(6)
        self.config_widgets["lrf"].setValue(DEFAULT_TRAINING_CONFIG["lrf"])
        lr_layout.addWidget(self.config_widgets["lrf"])

        lr_layout.addWidget(QLabel(self._tr("Momentum:")))
        self.config_widgets["momentum"] = CustomDoubleSpinBox()
        self.config_widgets["momentum"].setDecimals(3)
        self.config_widgets["momentum"].setValue(
            DEFAULT_TRAINING_CONFIG["momentum"]
        )
        lr_layout.addWidget(self.config_widgets["momentum"])

        lr_layout.addWidget(QLabel(self._tr("Weight Decay:")))
        self.config_widgets["weight_decay"] = CustomDoubleSpinBox()
        self.config_widgets["weight_decay"].setDecimals(6)
        self.config_widgets["weight_decay"].setValue(
            DEFAULT_TRAINING_CONFIG["weight_decay"]
        )
        lr_layout.addWidget(self.config_widgets["weight_decay"])
        lr_layout.addStretch()
        advanced_layout.addWidget(lr_group)

        # 3. Warmup Parameters
        warmup_group = QGroupBox(self._tr("Warmup Parameters"))
        warmup_layout = QHBoxLayout(warmup_group)
        warmup_layout.addWidget(QLabel(self._tr("Warmup Epochs:")))
        self.config_widgets["warmup_epochs"] = CustomDoubleSpinBox()
        self.config_widgets["warmup_epochs"].setDecimals(1)
        self.config_widgets["warmup_epochs"].setValue(
            DEFAULT_TRAINING_CONFIG["warmup_epochs"]
        )
        warmup_layout.addWidget(self.config_widgets["warmup_epochs"])

        warmup_layout.addWidget(QLabel(self._tr("Warmup Momentum:")))
        self.config_widgets["warmup_momentum"] = CustomDoubleSpinBox()
        self.config_widgets["warmup_momentum"].setDecimals(3)
        self.config_widgets["warmup_momentum"].setValue(
            DEFAULT_TRAINING_CONFIG["warmup_momentum"]
        )
        warmup_layout.addWidget(self.config_widgets["warmup_momentum"])

        warmup_layout.addWidget(QLabel(self._tr("Warmup Bias LR:")))
        self.config_widgets["warmup_bias_lr"] = CustomDoubleSpinBox()
        self.config_widgets["warmup_bias_lr"].setDecimals(3)
        self.config_widgets["warmup_bias_lr"].setValue(
            DEFAULT_TRAINING_CONFIG["warmup_bias_lr"]
        )
        warmup_layout.addWidget(self.config_widgets["warmup_bias_lr"])
        warmup_layout.addStretch()
        advanced_layout.addWidget(warmup_group)

        # 4. Augmentation Settings
        augment_group = QGroupBox(self._tr("Augmentation Settings"))
        augment_layout = QVBoxLayout(augment_group)
        augment_params = [
            (
                "hsv_h",
                self._tr("HSV Hue:"),
                DEFAULT_TRAINING_CONFIG["hsv_h"],
                0.0,
                1.0,
                3,
            ),
            (
                "hsv_s",
                self._tr("HSV Saturation:"),
                DEFAULT_TRAINING_CONFIG["hsv_s"],
                0.0,
                1.0,
                3,
            ),
            (
                "hsv_v",
                self._tr("HSV Value:"),
                DEFAULT_TRAINING_CONFIG["hsv_v"],
                0.0,
                1.0,
                3,
            ),
            (
                "degrees",
                self._tr("Rotation Degrees:"),
                DEFAULT_TRAINING_CONFIG["degrees"],
                -180.0,
                180.0,
                1,
            ),
            (
                "translate",
                self._tr("Translate:"),
                DEFAULT_TRAINING_CONFIG["translate"],
                0.0,
                1.0,
                3,
            ),
            (
                "scale",
                self._tr("Scale:"),
                DEFAULT_TRAINING_CONFIG["scale"],
                0.0,
                2.0,
                3,
            ),
            (
                "shear",
                self._tr("Shear:"),
                DEFAULT_TRAINING_CONFIG["shear"],
                -45.0,
                45.0,
                1,
            ),
            (
                "perspective",
                self._tr("Perspective:"),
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

        seg_layout = QHBoxLayout()
        seg_layout.addWidget(QLabel(self._tr("Mosaic:")))
        self.config_widgets["mosaic"] = CustomDoubleSpinBox()
        self.config_widgets["mosaic"].setRange(0.0, 1.0)
        self.config_widgets["mosaic"].setDecimals(2)
        self.config_widgets["mosaic"].setValue(
            DEFAULT_TRAINING_CONFIG["mosaic"]
        )
        seg_layout.addWidget(self.config_widgets["mosaic"])
        self.config_widgets["overlap_mask"] = CustomCheckBox(
            self._tr("Overlap Mask")
        )
        self.config_widgets["overlap_mask"].setChecked(
            DEFAULT_TRAINING_CONFIG["overlap_mask"]
        )
        seg_layout.addWidget(self.config_widgets["overlap_mask"])
        seg_layout.addWidget(QLabel(self._tr("Mask Ratio:")))
        self.config_widgets["mask_ratio"] = CustomSpinBox()
        self.config_widgets["mask_ratio"].setRange(1, 8)
        self.config_widgets["mask_ratio"].setValue(
            DEFAULT_TRAINING_CONFIG["mask_ratio"]
        )
        seg_layout.addWidget(self.config_widgets["mask_ratio"])
        seg_layout.addStretch()
        augment_layout.addLayout(seg_layout)
        advanced_layout.addWidget(augment_group)

        # 5. Regularization
        reg_group = QGroupBox(self._tr("Regularization"))
        reg_layout = QHBoxLayout(reg_group)
        reg_layout.addWidget(QLabel(self._tr("Dropout:")))
        self.config_widgets["dropout"] = CustomDoubleSpinBox()
        self.config_widgets["dropout"].setDecimals(3)
        self.config_widgets["dropout"].setValue(
            DEFAULT_TRAINING_CONFIG["dropout"]
        )
        reg_layout.addWidget(self.config_widgets["dropout"])

        reg_layout.addWidget(QLabel(self._tr("Fraction:")))
        self.config_widgets["fraction"] = CustomDoubleSpinBox()
        self.config_widgets["fraction"].setDecimals(3)
        self.config_widgets["fraction"].setValue(
            DEFAULT_TRAINING_CONFIG["fraction"]
        )
        reg_layout.addWidget(self.config_widgets["fraction"])

        self.config_widgets["rect"] = CustomCheckBox(self._tr("Rectangular"))
        self.config_widgets["rect"].setChecked(DEFAULT_TRAINING_CONFIG["rect"])
        reg_layout.addWidget(self.config_widgets["rect"])
        reg_layout.addStretch()
        advanced_layout.addWidget(reg_group)

        # 6. Loss Weights
        loss_group = QGroupBox(self._tr("Loss Weights"))
        loss_layout = QHBoxLayout(loss_group)
        loss_layout.addWidget(QLabel(self._tr("Box:")))
        self.config_widgets["box"] = CustomDoubleSpinBox()
        self.config_widgets["box"].setDecimals(2)
        self.config_widgets["box"].setValue(DEFAULT_TRAINING_CONFIG["box"])
        loss_layout.addWidget(self.config_widgets["box"])

        loss_layout.addWidget(QLabel(self._tr("Cls:")))
        self.config_widgets["cls"] = CustomDoubleSpinBox()
        self.config_widgets["cls"].setDecimals(2)
        self.config_widgets["cls"].setValue(DEFAULT_TRAINING_CONFIG["cls"])
        loss_layout.addWidget(self.config_widgets["cls"])

        loss_layout.addWidget(QLabel(self._tr("DFL:")))
        self.config_widgets["dfl"] = CustomDoubleSpinBox()
        self.config_widgets["dfl"].setDecimals(2)
        self.config_widgets["dfl"].setValue(DEFAULT_TRAINING_CONFIG["dfl"])
        loss_layout.addWidget(self.config_widgets["dfl"])

        loss_layout.addWidget(QLabel(self._tr("Pose:")))
        self.config_widgets["pose"] = CustomDoubleSpinBox()
        self.config_widgets["pose"].setDecimals(2)
        self.config_widgets["pose"].setValue(DEFAULT_TRAINING_CONFIG["pose"])
        loss_layout.addWidget(self.config_widgets["pose"])

        loss_layout.addWidget(QLabel(self._tr("Kobj:")))
        self.config_widgets["kobj"] = CustomDoubleSpinBox()
        self.config_widgets["kobj"].setDecimals(2)
        self.config_widgets["kobj"].setValue(DEFAULT_TRAINING_CONFIG["kobj"])
        loss_layout.addWidget(self.config_widgets["kobj"])
        loss_layout.addStretch()
        advanced_layout.addWidget(loss_group)

        # 7. Checkpoint and Validation
        ckpt_group = QGroupBox(self._tr("Checkpoint and Validation"))
        ckpt_layout = QHBoxLayout(ckpt_group)
        ckpt_layout.addWidget(QLabel(self._tr("Save Period:")))
        self.config_widgets["save_period"] = CustomSpinBox()
        self.config_widgets["save_period"].setRange(-1, 1000)
        self.config_widgets["save_period"].setValue(
            DEFAULT_TRAINING_CONFIG["save_period"]
        )
        self.config_widgets["save_period"].setSpecialValueText(
            self._tr("Disabled")
        )
        ckpt_layout.addWidget(self.config_widgets["save_period"])

        self.config_widgets["val"] = CustomCheckBox(self._tr("Validation"))
        self.config_widgets["val"].setChecked(DEFAULT_TRAINING_CONFIG["val"])
        ckpt_layout.addWidget(self.config_widgets["val"])
        self.config_widgets["plots"] = CustomCheckBox(self._tr("Plots"))
        self.config_widgets["plots"].setChecked(
            DEFAULT_TRAINING_CONFIG["plots"]
        )
        ckpt_layout.addWidget(self.config_widgets["plots"])
        self.config_widgets["save"] = CustomCheckBox(self._tr("Save"))
        self.config_widgets["save"].setChecked(DEFAULT_TRAINING_CONFIG["save"])
        ckpt_layout.addWidget(self.config_widgets["save"])
        self.config_widgets["resume"] = CustomCheckBox(self._tr("Resume"))
        self.config_widgets["resume"].setChecked(
            DEFAULT_TRAINING_CONFIG["resume"]
        )
        ckpt_layout.addWidget(self.config_widgets["resume"])
        self.config_widgets["cache"] = CustomCheckBox(self._tr("Cache"))
        self.config_widgets["cache"].setChecked(
            DEFAULT_TRAINING_CONFIG["cache"]
        )
        ckpt_layout.addWidget(self.config_widgets["cache"])
        ckpt_layout.addStretch()
        advanced_layout.addWidget(ckpt_group)

        advanced_container_layout.addWidget(self.advanced_content_widget)
        self.advanced_container = advanced_container
        self.advanced_header_label = advanced_label
        parent_layout.addWidget(advanced_container)

    # -- config import/export -----------------------------------------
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
                        if key not in self.config_widgets:
                            continue
                        if 0 <= value <= 1:
                            self.config_widgets[key].setValue(int(value * 100))
                            self._set_dataset_ratio_label(str(value))
                        else:
                            self.config_widgets[key].setValue(int(value))
                            self._set_dataset_ratio_label(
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
        panel = self._data_panel()
        if panel is not None:
            panel.reload_dataset()

    def _set_dataset_ratio_label(self, text):
        panel = self._data_panel()
        label = getattr(panel, "dataset_ratio_label", None)
        if label is not None:
            label.setText(text)

    def import_config(self):
        file_path = choose_open_file(
            self,
            self._tr("Import Config"),
            "",
            "JSON Files (*.json);;All Files (*)",
        )
        if file_path:
            config = load_config_from_file(file_path)
            if config:
                self.load_config_to_ui(config)
                QMessageBox.information(
                    self,
                    self._tr("Success"),
                    self._tr("Config imported successfully"),
                )
            else:
                QMessageBox.warning(
                    self, self._tr("Error"), self._tr("Failed to import config")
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

        panel = self._data_panel()
        data_source = (
            panel.current_data_source() if panel is not None else "yaml"
        )
        env_value = get_widget_value("env")
        model_value = get_widget_value("model")
        data_value = get_widget_value("data")
        config = {
            "basic": {
                "project": get_widget_value("project"),
                "name": get_widget_value("name"),
                "env": (env_value or "").strip(),
                "model": (model_value or "").strip('"'),
                "data": (data_value or "").strip('"'),
                "data_source": data_source,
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
                "mosaic": get_widget_value("mosaic"),
                "overlap_mask": get_widget_value("overlap_mask"),
                "mask_ratio": get_widget_value("mask_ratio"),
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
        path = (
            getattr(self.controller, "settings_path", "") or ""
        ) or get_settings_config_path()
        try:
            if not save_config_to_file(self.get_current_config(), path):
                raise OSError(f"Could not write {path}")
            template = self._tr("Configuration saved successfully to %s")
            msg_test = template % path
            QMessageBox.information(self, self._tr("Success"), msg_test)
        except Exception as e:
            QMessageBox.warning(
                self, self._tr("Error"), f"Failed to save config: {str(e)}"
            )

    # -- validation ----------------------------------------------------
    def validate_training_dataset(self, data_path):
        """Return ``(snapshot, "")`` or ``(None, message)`` for the dataset."""

        if not self.selected_task_type:
            return None, self._tr("Please select a task type first")
        panel = self._data_panel()
        if (
            panel is not None
            and panel.current_data_source() == "database"
        ):
            return self._validate_database_dataset()
        if not data_path:
            return None, self._tr(
                "Select the training dataset first: export the project with "
                "the Export menu, then pick data.yaml here."
            )
        if panel is None:
            return None, self._tr(
                "Select the training dataset first: export the project with "
                "the Export menu, then pick data.yaml here."
            )
        snapshot = inspect_dataset(
            panel._dataset_path_for_inspection(data_path)
        )
        if not snapshot.ok:
            return None, "%s\n%s" % (
                self._tr("The selected dataset is not usable."),
                snapshot.error,
            )
        if not snapshot.names:
            return None, self._tr("The dataset defines no class name.")
        if not snapshot.total_images:
            return None, self._tr("The dataset contains no image.")
        if self.selected_task_type == "Classify" and snapshot.mode != (
            "imagefolder"
        ):
            return None, self._tr(
                "A classification task needs a folder whose sub folders are "
                "the classes."
            )
        if self.selected_task_type != "Classify" and snapshot.mode == (
            "imagefolder"
        ):
            return None, self._tr(
                "This dataset is a classification folder; pick a data.yaml "
                "for detection, segmentation, OBB or pose."
            )
        if not snapshot.prepared and snapshot.total_images < 2:
            return None, self._tr(
                "The dataset has no train/val split and only one image, so it "
                "cannot be partitioned."
            )
        return snapshot, ""

    def _validate_database_dataset(self):
        """Validation of the database source (fork.69)."""

        if self.selected_task_type == "Classify":
            return None, self._tr(
                "The dataset database can be materialized for Detect, Segment "
                "and OBB only; pick a classification folder for Classify."
            )
        panel = self._data_panel()
        repository = getattr(panel, "source_repository", None)
        snapshot = getattr(panel, "dataset_snapshot", None)
        if repository is None or snapshot is None:
            return None, self._tr(
                "Select a dataset database (xanylabeling.db) first."
            )
        if not snapshot.names:
            return None, self._tr("The dataset defines no class name.")
        if not snapshot.total_images:
            return None, self._tr("The dataset contains no image.")
        if not snapshot.prepared and snapshot.total_images < 2:
            return None, self._tr(
                "The dataset has no train/val split and only one image, so it "
                "cannot be partitioned."
            )
        return snapshot, ""

    def load_default_config(self):
        config = self._load_saved_config()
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

    # -- training arguments -------------------------------------------
    def get_training_args(self, config):
        panel = self._data_panel()
        try:
            if config["basic"].get("data_source") == "database":
                view = build_database_training_view(
                    repository=panel.source_repository,
                    dest_root=self.training_data_directory,
                    task_type=self.selected_task_type or "Detect",
                    mapping=panel.get_current_class_mapping(),
                    ratio=config["basic"].get("dataset_ratio", 0.8),
                )
            else:
                snapshot = inspect_dataset(
                    panel._dataset_path_for_inspection(config["basic"]["data"])
                )
                view = build_training_view(
                    snapshot=snapshot,
                    mapping=panel.get_current_class_mapping(),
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


__all__ = ["UltralyticsConfigPage"]
