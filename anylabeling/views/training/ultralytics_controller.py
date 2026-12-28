"""Ultralytics training controller (T18 2b).

The shared shell (:class:`views.training.training_window.TrainingWindow`) owns
the window, the data tab, the train log and the action bar.  This module owns
everything framework-specific that is *not* the config form:

* one ``TrainingManager`` / ``ExportManager`` pair per training window and
  its redirectors (T23: windows no longer share the process-wide singletons);
* the QObject adapter that exposes the shell's six signals;
* the environment manager instance shared with the config page;
* settings persistence helpers and the run state (project path, best weights);
* the auto-labeling registration of an exported ONNX model.

It also defines :class:`UltralyticsTrainingWindow`, the thin shell subclass that
keeps the old window-close contract used by ``LabelingWidget`` (application
close confirmation, log saving, dataset handle cleanup) without touching the
framework-neutral shell.
"""

import datetime
import glob
import os
import re
import shutil

from PyQt6.QtCore import QCoreApplication, QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QMessageBox

from anylabeling.views.labeling.logger import logger
from anylabeling.views.training.widgets.ultralytics_widgets.style import (
    get_ultralytics_dialog_style,
)

from ...services.auto_training.ultralytics._io import (
    load_config,
    load_config_from_file,
)
from ...services.auto_training.ultralytics.config import (
    DEFAULT_WINDOW_TITLE,
    configure_trainer_root_dir,
    get_settings_config_path,
)
from ...services.auto_training.ultralytics.environment import (
    EnvironmentManager,
    get_default_training_python,
    prepare_training_data_directory,
    resolve_training_data_directory,
    resolve_training_python,
)
from ...services.auto_training.ultralytics.export_auto_labeling import (
    create_auto_labeling_config,
)
from ...services.auto_training.ultralytics.exporter import (
    ExportManager,
)
from ...services.auto_training.ultralytics.general import (
    resolve_prepared_dataset,
)
from ...services.auto_training.ultralytics.trainer import (
    TrainingManager,
)
from ...services.auto_training.ultralytics.validators import (
    validate_basic_config,
)
from ...services.training.runtime.session import TrainingSessionRegistry
from .redirectors import (
    ExportEventRedirector,
    ExportLogRedirector,
    TrainingEventRedirector,
    TrainingLogRedirector,
)
from .framework import (
    DEFAULT_EXPORT_FORMAT,
    EXPORT_FORMAT_KEYS,
    TrainingFrameworkController,
)
from .training_window import TrainingWindow
from .ultralytics_page import UltralyticsConfigPage

_TR_CONTEXT = "UltralyticsDialog"
TRANSLATION_CONTEXT = "UltralyticsDialog"


class UltralyticsEnvironmentManager(EnvironmentManager):
    """Probe manager whose callbacks always include the config page.

    The shell assigns ``manager.callbacks = [self._on_probe_event]`` when its
    "Check environment" button is used; the page still has to receive the same
    events.  Keeping a second list that the assignment cannot replace makes
    both consumers see one shared probe process.
    """

    def __init__(self):
        super().__init__()
        self.persistent_callbacks = []

    def notify_callbacks(self, event_type, data):
        callbacks = list(self.callbacks) + list(self.persistent_callbacks)
        for callback in callbacks:
            try:
                callback(event_type, data)
            except Exception:  # noqa: BLE001 - a probe callback must not kill
                pass


class UltralyticsSignals(QObject):
    """The manager object the shell talks to.

    ``TrainingManager``/``ExportManager`` are plain classes; the shell needs a
    QObject with signals.  This adapter maps both managers' redirectors onto the
    shell contract and proxies the process controls the shell calls.
    """

    training_log = pyqtSignal(str)
    training_started = pyqtSignal(dict)
    training_completed = pyqtSignal(dict)
    training_error = pyqtSignal(str)
    training_stopped = pyqtSignal()
    export_completed = pyqtSignal(dict)
    training_metrics = pyqtSignal(dict)

    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.training_manager = controller.training_manager
        self.export_manager = controller.export_manager

    @property
    def is_training(self):
        return self.training_manager.is_training

    @property
    def is_exporting(self):
        return self.export_manager.is_exporting

    def stop_training(self, wait=False):
        return self.training_manager.stop_training(wait=wait)

    def stop_export(self, wait=False):
        return self.export_manager.stop_export(wait=wait)


class UltralyticsController(TrainingFrameworkController):
    """Binds the YOLO page to its managers, environment and registration."""

    key = "ultralytics"
    window_title = DEFAULT_WINDOW_TITLE
    export_label = QCoreApplication.translate(_TR_CONTEXT, "Export")
    # T21: every format Ultralytics' ``model.export(format=...)`` can target
    # (the same list the old ExportFormatDialog offered); the shell renders
    # the selector from this declaration.
    export_formats = EXPORT_FORMAT_KEYS
    default_export_format = DEFAULT_EXPORT_FORMAT
    supports_preview = True

    def __init__(self, session=None):
        super().__init__()
        self.window = None
        self.page = None
        self._application_closing = False
        self.current_project_path = None
        self._loaded_existing_model = False
        self.training_status = "idle"
        self.total_epochs = 0
        self.current_epochs = 0
        self.exported_onnx_path = None
        self._current_config = {}
        self._current_args = {}
        self._args_error = ""

        # T23 (fork.126): one session per window.  The primary window of a
        # framework (the first one, or a new one opened after the previous
        # primary was released) keeps the historical base paths; additional
        # windows get <base>/sessions/session-NN-<id>.  Direct construction
        # without a session (tests, legacy callers) stays on primary paths.
        self.session = session or TrainingSessionRegistry().standalone(
            "ultralytics"
        )
        self.training_data_directory = self.session.training_data_directory
        self.default_project_dir = self.session.default_project_dir
        self.settings_path = self.session.settings_path
        # The global root stays on the shared base: only the base-weight cache
        # (<base>/weights) is shared across windows (T23 boundary).
        configure_trainer_root_dir(resolve_training_data_directory(None))

        saved_config = self.load_session_config()
        self.saved_config = saved_config
        self.saved_basic_config = saved_config.get("basic", {}) or {}
        if "env" in self.saved_basic_config:
            configured_python = self.saved_basic_config.get("env") or None
        else:
            configured_python = get_default_training_python()
        self.training_python_setting = configured_python
        self.external_environment = bool(configured_python)
        self.training_python = resolve_training_python(configured_python)
        self.auto_install_packages = True

        # T23: one manager pair per window, bound to this session's root.
        self.training_manager = TrainingManager(
            data_directory=self.training_data_directory,
            settings_path=self.settings_path,
        )
        self.export_manager = ExportManager(
            data_directory=self.training_data_directory
        )
        self.training_manager.configure_environment(
            configured_python,
            self.auto_install_packages,
        )
        self.export_manager.configure_environment(
            configured_python,
            self.auto_install_packages,
        )

        self.log_redirector = TrainingLogRedirector()
        self.event_redirector = TrainingEventRedirector()
        self.training_manager.callbacks = [
            self.event_redirector.emit_training_event
        ]
        self.export_log_redirector = ExportLogRedirector()
        self.export_event_redirector = ExportEventRedirector()
        self.export_manager.callbacks = [
            self.export_event_redirector.emit_export_event
        ]

        self.signals = UltralyticsSignals(self)
        self.log_redirector.log_signal.connect(
            self._on_log_signal, Qt.ConnectionType.QueuedConnection
        )
        self.export_log_redirector.log_signal.connect(
            self._on_log_signal, Qt.ConnectionType.QueuedConnection
        )
        self.event_redirector.training_event_signal.connect(
            self._on_training_event, Qt.ConnectionType.QueuedConnection
        )
        self.export_event_redirector.export_event_signal.connect(
            self._on_export_event, Qt.ConnectionType.QueuedConnection
        )

        self.environment_manager = UltralyticsEnvironmentManager()
        self.environment_manager.persistent_callbacks = [
            self.event_redirector.emit_training_event
        ]

    # -- session settings ----------------------------------------------
    def load_session_config(self):
        """Read the saved config belonging to this window's session.

        The primary window uses the historical base ``settings.json`` through
        :func:`load_config` (keeping the existing tests/monkeypatches valid);
        an additional window reads only its own ``settings.json`` and never
        inherits what the primary window saved (T23).
        """

        session = getattr(self, "session", None)
        settings_path = getattr(self, "settings_path", "") or ""
        if session is not None and not getattr(session, "primary", True):
            if not settings_path:
                return {}
            return load_config_from_file(settings_path) or {}
        if settings_path:
            try:
                own_path = os.path.abspath(settings_path)
                base_path = os.path.abspath(get_settings_config_path())
            except OSError:
                own_path = base_path = ""
            if own_path and os.path.normcase(own_path) != os.path.normcase(
                base_path
            ):
                return load_config_from_file(own_path) or {}
        return load_config() or {}

    # -- translation / log --------------------------------------------
    def _tr(self, text):
        """Keep the old ``UltralyticsDialog`` translation context."""

        return QCoreApplication.translate(_TR_CONTEXT, text)

    def append_log(self, text):
        if not text:
            return
        ansi_escape = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
        cleaned = ansi_escape.sub("", str(text)).strip()
        if cleaned:
            self.signals.training_log.emit(cleaned)

    def _on_log_signal(self, text):
        self.append_log(text)

    # -- shell contract: page -----------------------------------------
    def prepare_window(self, window):
        """Expose the labeling window's dataset root before the panel exists."""

        parent = getattr(window, "host", None)
        window.dataset_root = getattr(parent, "dataset_root", None)

    def build_config_page(self, parent):
        self.window = parent
        panel = getattr(parent, "data_panel", None)
        if panel is not None:
            panel.path_resolver = resolve_prepared_dataset
            try:
                panel.log_message.connect(self.signals.training_log)
            except (TypeError, RuntimeError):  # pragma: no cover - Qt guard
                pass
        if not hasattr(parent, "dataset_root"):
            parent_widget = (
                parent.parent() if hasattr(parent, "parent") else None
            )
            parent.dataset_root = getattr(
                parent_widget, "dataset_root", None
            )
        try:
            parent.setStyleSheet(get_ultralytics_dialog_style())
        except (AttributeError, RuntimeError):  # pragma: no cover - Qt guard
            pass
        self.page = UltralyticsConfigPage(self, parent)
        python_edit = getattr(parent, "env_edit", None)
        if python_edit is not None:
            value = python_edit.text().strip() or None
            self.page.training_python_setting = value
            self.page.external_environment = bool(value)
            self.page.training_python = resolve_training_python(value)
            self._apply_training_environment(value, bool(value))
        saved = self.load_session_config()
        basic = saved.get("basic", {})
        try:
            panel = getattr(parent, "data_panel", None)
            if panel is not None:
                panel.restore_data_source(basic)
                panel.reload_dataset()
        except Exception as error:  # noqa: BLE001 - empty registry is normal
            logger.warning(f"Could not restore the training dataset: {error}")
        try:
            self.page.detect_environment()
        except Exception as error:  # noqa: BLE001 - probe is best effort
            logger.warning(f"Could not start the environment probe: {error}")
        return self.page

    def _log_training_start(self, snapshot):
        """Log the dataset/preparation lines before the training command."""

        self.page.append_training_log(
            "Dataset: %s (%d images, %d classes)"
            % (
                snapshot.data_yaml or snapshot.root,
                snapshot.total_images,
                len(snapshot.names),
            )
        )
        self.page.append_training_log(self._tr("Preparing training..."))

    def collect_args(self):
        config = self.page.get_current_config() if self.page else {}
        self._current_config = config
        self._args_error = ""
        basic = config.get("basic", {})
        project = (basic.get("project") or "").strip()
        name = (basic.get("name") or "").strip()
        self.current_project_path = (
            os.path.join(project, name) if project and name else None
        )
        if self.page is None:
            self._current_args = {}
            return {}
        snapshot, _error = self.page.validate_training_dataset(
            basic.get("data", "").strip()
        )
        if snapshot is None:
            # ``validate_args`` reports the dataset problem; do not try to
            # materialize a training view for an unusable dataset.
            self._current_args = {}
            return {}
        self._log_training_start(snapshot)
        try:
            args = self.page.get_training_args(config)
        except Exception as error:  # noqa: BLE001 - reported by validate_args
            self._args_error = f"Failed to start training: {str(error)}"
            self._current_args = {}
            return {}
        self._current_args = args
        return args

    def validate_args(self, args):
        if self.page is None:
            return []
        if getattr(self, "_args_error", ""):
            return [self._args_error]
        config = self._current_config or self.page.get_current_config()
        basic = config.get("basic", {})
        snapshot, error = self.page.validate_training_dataset(
            basic.get("data", "").strip()
        )
        if snapshot is None:
            return [error]

        problems = []
        # A bare ``*.pt`` name is a valid Ultralytics model reference (the
        # trainer downloads it), exactly as the old button flow allowed; only
        # a path with a directory component must exist.
        is_valid, message = validate_basic_config(
            config, allow_model_name=True
        )
        if is_valid != "directory_exists" and not is_valid:
            problems.append(message)
        if (self.page.selected_task_type or "").lower() == "pose":
            pose_config = basic.get("pose_config", "")
            if not pose_config or not os.path.exists(pose_config):
                problems.append(
                    self._tr(
                        "Please select a valid pose configuration file for "
                        "pose detection tasks"
                    )
                )
        return problems

    # -- shell contract: settings/presets ------------------------------
    def collect_settings(self):
        return self.page.get_current_config() if self.page else {}

    def apply_settings(self, settings):
        if self.page is not None:
            self.page.load_config_to_ui(settings)

    def collect_preset(self):
        return self.collect_settings()

    def apply_preset(self, settings):
        self.apply_settings(settings)

    # -- shell contract: environment / manager -------------------------
    def default_python(self):
        return self.training_python_setting

    def create_environment_manager(self):
        return self.environment_manager

    def create_manager(self):
        return self.signals

    # -- shell contract: start -----------------------------------------
    def _apply_training_environment(self, python, external):
        configured_python = python if external else None
        if self.page is not None:
            self.page.training_python_setting = configured_python
            self.page.external_environment = bool(external)
            self.page.training_python = resolve_training_python(
                configured_python
            )
        self.training_manager.configure_environment(
            configured_python, self.auto_install_packages
        )
        self.export_manager.configure_environment(
            configured_python, self.auto_install_packages
        )

    def start(self, manager, args, python, external):
        page = self.page
        if page is None:
            return False, self._tr(
                "Training environment detection is still in progress"
            )
        training_manager = getattr(
            manager, "training_manager", self.training_manager
        )
        self._apply_training_environment(python, external)

        if not page.environment_ready:
            return (
                False,
                page.environment_error
                or self._tr(
                    "Training environment detection is still in progress"
                ),
            )

        config = self._current_config or page.get_current_config()
        self._current_config = config
        basic = config.get("basic", {})

        snapshot, error_message = page.validate_training_dataset(
            basic.get("data", "").strip()
        )
        if snapshot is None:
            page.append_training_log(f"Validation Error: {error_message}")
            return False, error_message
        page.names = list(snapshot.names)

        try:
            prepare_training_data_directory(page.training_data_directory)
        except OSError as exc:
            return False, self._tr(
                "Training data directory is not writable: {path}\n{error}"
            ).format(path=page.training_data_directory, error=exc)

        is_valid, error_message = validate_basic_config(
            config, allow_model_name=True
        )
        if is_valid == "directory_exists":
            project_dir = error_message
            potential_model_path = os.path.join(
                project_dir, "weights", "best.pt"
            )

            if os.path.exists(potential_model_path):
                reply = QMessageBox.question(
                    self.window,
                    self._tr("Existing Model Detected"),
                    self._tr(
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
                    if not self.load_latest_training_log():
                        page.append_training_log(
                            f"Loaded existing model from: "
                            f"{potential_model_path}"
                        )
                    self.signals.training_completed.emit(
                        {"best_weights": potential_model_path}
                    )
                    return True, ""

            reply = QMessageBox.question(
                self.window,
                self._tr("Directory Exists"),
                self._tr(
                    "Project directory already exists! Do you want to overwrite it?\nIf not, please manually modify the `Name` field value."
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )

            if reply == QMessageBox.StandardButton.Yes:
                try:
                    shutil.rmtree(error_message)
                    page.append_training_log(
                        f"Removed existing directory: {error_message}"
                    )
                except Exception as e:
                    logger.error(f"Failed to remove directory: {str(e)}")
                    return False, f"Failed to remove directory: {str(e)}"
            else:
                # The operator chose not to overwrite: no run starts, and the
                # shell must not show an error for a deliberate cancel.
                return True, ""
        elif not is_valid:
            page.append_training_log(f"Validation Error: {error_message}")
            return False, error_message

        if (page.selected_task_type or "").lower() == "pose":
            pose_config = basic.get("pose_config", "")
            if not pose_config or not os.path.exists(pose_config):
                return False, self._tr(
                    "Please select a valid pose configuration file for pose "
                    "detection tasks"
                )

        project = (basic.get("project") or "").strip()
        name = (basic.get("name") or "").strip()
        if project and name:
            self.current_project_path = os.path.join(project, name)

        if not args:
            self._log_training_start(snapshot)
        if args:
            train_args = dict(args)
        else:
            try:
                train_args = page.get_training_args(config)
            except Exception as error:  # noqa: BLE001 - reported to the shell
                message = f"Failed to start training: {str(error)}"
                page.append_training_log(f"ERROR: {message}")
                return False, message
        self.total_epochs = train_args.get("epochs", 100)

        try:
            starter = getattr(training_manager, "start_training", None)
            if starter is None:
                starter = training_manager.start_training_mp
            success, message = starter(train_args)
        except Exception as e:  # noqa: BLE001 - reported to the shell
            message = f"Failed to start training: {str(e)}"
            page.append_training_log(f"ERROR: {message}")
            return False, message

        if not success:
            page.append_training_log(f"Failed to start training: {message}")
            return False, message
        return True, ""

    # -- shell contract: export ----------------------------------------
    def _export_project_path(self, args):
        if self.current_project_path:
            return self.current_project_path
        args = args or {}
        project = (args.get("project") or "").strip()
        name = (args.get("name") or "").strip()
        if project and name:
            return os.path.join(project, name)
        return None

    def start_export(self, manager, args, python, external):
        export_manager = getattr(
            manager, "export_manager", self.export_manager
        )
        if getattr(export_manager, "is_exporting", False):
            return self.stop_export(export_manager)

        args = dict(args or {})
        project_path = self._export_project_path(args)
        if not project_path:
            return False, self._tr(
                "No training project available for export"
            )

        weights_path = args.get("weights") or os.path.join(
            project_path, "weights", "best.pt"
        )
        if not external and not os.path.exists(weights_path):
            return False, self._tr("Model weights not found at: %s") % (
                weights_path
            )

        configured_python = python if external else None
        export_manager.configure_environment(
            configured_python, self.auto_install_packages
        )
        self.exported_onnx_path = None
        export_format = (
            str(args.get("export_format") or "").strip().lower()
            or self.default_export_format
        )
        ok, message = export_manager.start_export(
            project_path, export_format
        )
        if not ok:
            self.append_log(f"Failed to start export: {message}")
        return ok, message

    def start_selected_export(
        self, manager, export_format, args, python, external
    ):
        """Start an export of the format chosen in the shell selector (T21)."""

        args = dict(args or {})
        args["export_format"] = (
            str(export_format or "").strip().lower()
            or self.default_export_format
        )
        return self.start_export(manager, args, python, external)

    def on_export_button_clicked(self):
        if self.export_manager.is_exporting:
            return self.stop_export(self.export_manager)
        page = self.page
        python = page.training_python if page is not None else None
        external = page.external_environment if page is not None else False
        return self.start_export(
            self.signals, self._current_args, python, external
        )

    def stop_export(self, manager=None):
        export_manager = manager or self.export_manager
        reply = QMessageBox.question(
            self.window,
            self._tr("Confirm Stop"),
            self._tr("Are you sure you want to stop the export?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False, ""
        if not export_manager.stop_export():
            self.append_log(self._tr("No export is in progress"))
            return False, self._tr("No export is in progress")
        return True, ""

    def register_export(self, export_data, args):
        args = args or {}
        project_path = self._export_project_path(args)
        if not project_path:
            raise ValueError(
                self._tr("No training project available for export")
            )
        config = self._current_config or (
            self.page.get_current_config() if self.page else {}
        )
        pose_config = config.get("basic", {}).get("pose_config")
        model_path = export_data.get("model_path") or export_data.get(
            "exported_path", ""
        )
        return create_auto_labeling_config(
            project_path, model_path, pose_config
        )

    # -- shell contract: preview --------------------------------------
    def preview_images(self, limit=6):
        project_path = self.current_project_path
        if not project_path or not os.path.isdir(project_path):
            return []

        def find_images_by_pattern(patterns, max_count=3):
            found_files = []
            for pattern in patterns:
                matches = glob.glob(
                    os.path.join(project_path, pattern)
                )
                matches.sort()
                found_files.extend(matches)
                if len(found_files) >= max_count:
                    break
            return found_files[:max_count]

        if (
            self.page is not None
            and self.page.selected_task_type == "Classify"
        ):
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
        for file_path in sorted(glob.glob(os.path.join(project_path, "*"))):
            if (
                os.path.isfile(file_path)
                and os.path.splitext(file_path)[1].lower()
                in image_extensions
                and file_path not in selected_images
            ):
                all_images.append(file_path)

        return all_images[: max(0, int(limit))]

    # -- logs / close hooks --------------------------------------------
    def save_training_logs_to_file(self):
        """Save training logs to a local file with timestamp"""
        log_view = getattr(self.window, "log_view", None)
        if log_view is None or not log_view.toPlainText().strip():
            return
        if not self.current_project_path or not os.path.exists(
            self.current_project_path
        ):
            return
        log_dir_path = os.path.join(self.current_project_path, "logs")
        os.makedirs(log_dir_path, exist_ok=True)

        try:
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"training_log_{self.training_status}_{timestamp}.txt"
            log_file_path = os.path.join(log_dir_path, filename)

            with open(log_file_path, "w", encoding="utf-8") as f:
                f.write(log_view.toPlainText())

            logger.info(f"Training logs saved to: {log_file_path}")

        except Exception as e:
            logger.error(f"Failed to save training logs: {str(e)}")

    def load_latest_training_log(self):
        log_view = getattr(self.window, "log_view", None)
        if log_view is None or not self.current_project_path:
            return False
        log_pattern = os.path.join(
            self.current_project_path, "logs", "training_log_*.txt"
        )
        log_files = glob.glob(log_pattern)
        if not log_files:
            return False

        try:
            latest_log_file = max(log_files, key=os.path.getmtime)
            with open(latest_log_file, "r", encoding="utf-8") as f:
                log_view.setPlainText(f.read())
            return True
        except OSError as e:
            logger.warning(f"Failed to load training logs: {str(e)}")
            return False

    def prepare_close(self):
        """Old dialog cleanup: save logs, release caches/DB, cancel probe."""

        if self.training_status in [
            "completed",
            "error",
            "stop",
        ] and not getattr(self, "_loaded_existing_model", False):
            self.save_training_logs_to_file()

        panel = getattr(self.window, "data_panel", None)
        if panel is not None:
            try:
                panel.clear_cache()
            except Exception as error:  # noqa: BLE001 - closing must not fail
                logger.warning(f"Failed to clear the dataset cache: {error}")
            try:
                panel.close_source()
            except Exception as error:  # noqa: BLE001 - closing must not fail
                logger.warning(f"Failed to close the dataset source: {error}")
        try:
            self.environment_manager.cancel()
        except Exception as error:  # noqa: BLE001 - closing must not fail
            logger.warning(f"Failed to cancel the environment probe: {error}")

    def prepare_for_application_close(self):
        training_active = self.training_manager.is_training
        export_active = self.export_manager.is_exporting
        if training_active or export_active:
            parent = getattr(self.window, "host", None)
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
            if training_active:
                self.training_manager.stop_training(wait=True)
                self.training_status = "stop"
            if export_active:
                self.export_manager.stop_export(wait=True)
        self._application_closing = True
        return True

    # -- manager event mapping -----------------------------------------
    def _on_training_event(self, event_type, data):
        data = data or {}
        if event_type == "training_metrics":
            self.signals.training_metrics.emit(dict(data))
            return
        if event_type in ("environment_detected", "environment_error"):
            if self.page is not None:
                try:
                    self.page.on_environment_event(event_type, data)
                except (AttributeError, RuntimeError):  # pragma: no cover
                    pass
            return

        if event_type == "training_started":
            self._loaded_existing_model = False
            self.training_status = "training"
            self.total_epochs = data.get("total_epochs", self.total_epochs)
            self.current_epochs = 0
            self.append_log(self._tr("Training is about to start..."))
            self.signals.training_started.emit(dict(data))
        elif event_type == "training_completed":
            self.training_status = "completed"
            best_weights = (
                os.path.join(
                    self.current_project_path, "weights", "best.pt"
                )
                if self.current_project_path
                else ""
            )
            completed = dict(data)
            completed["best_weights"] = best_weights
            self.signals.training_completed.emit(completed)
            self.append_log(self._tr("Training completed successfully!"))
        elif event_type == "training_error":
            self.training_status = "error"
            error_msg = data.get("error", "Unknown error occurred")
            self.append_log(f"ERROR: {error_msg}")
            self.signals.training_error.emit(str(error_msg))
        elif event_type == "training_stopped":
            self.training_status = "stop"
            self.append_log(self._tr("Training stopped by user"))
            self.signals.training_stopped.emit()
        elif event_type == "training_log":
            log_message = data.get("message", "")
            if log_message:
                self.append_log(log_message)

    def _on_export_event(self, event_type, data):
        data = data or {}
        if event_type == "export_started":
            self.append_log(self._tr("Export started..."))
        elif event_type == "export_completed":
            exported_path = data.get("exported_path", "")
            export_format = data.get("format", "onnx")
            self.append_log(
                self._tr("Export completed successfully! File saved to: %s")
                % exported_path
            )
            if export_format == "onnx":
                self.exported_onnx_path = exported_path
            completed = dict(data)
            completed["model_path"] = exported_path
            self.signals.export_completed.emit(completed)
        elif event_type == "export_error":
            error_msg = data.get("error", "Unknown error occurred")
            self.append_log(f"ERROR: {error_msg}")
            parent = self.window if self.window is not None else None
            try:
                QMessageBox.warning(
                    parent, self._tr("Export Error"), error_msg
                )
            except RuntimeError:  # pragma: no cover - window already gone
                pass
        elif event_type == "export_stopped":
            self.append_log(self._tr("Export stopped by user"))
        elif event_type == "export_log":
            log_message = data.get("message", "")
            if log_message:
                self.append_log(log_message)


class UltralyticsTrainingWindow(TrainingWindow):
    """The shared shell plus the Ultralytics window lifecycle hooks.

    ``LabelingWidget.closeEvent`` calls ``prepare_for_application_close()`` on
    the training window and relies on ``WA_DeleteOnClose`` to drop its
    reference; both are preserved here without touching the neutral shell.
    """

    def __init__(self, controller, settings_path="", parent=None):
        super().__init__(
            controller, settings_path=settings_path, parent=parent
        )
        # T22: closing hides the window so training keeps running; the host
        # keeps the instance and reopens it from the menu/status bar.
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

    def prepare_for_application_close(self):
        return super().prepare_for_application_close()

    def closeEvent(self, event):
        try:
            self.controller.prepare_close()
        except Exception as error:  # noqa: BLE001 - closing must not fail
            logger.warning(f"Failed to clean up the training window: {error}")
        super().closeEvent(event)


__all__ = [
    "UltralyticsController",
    "UltralyticsEnvironmentManager",
    "UltralyticsSignals",
    "UltralyticsTrainingWindow",
]
