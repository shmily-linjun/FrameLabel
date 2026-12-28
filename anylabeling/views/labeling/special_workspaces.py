"""Entry points for the specialized workspaces and auxiliary windows.

Point cloud, PPOCR, VQA, chatbot, image/video classification,
training, overview and the manager dialogs are separate windows
owned by the labeling widget.  Creating them (and cleaning up their
references) used to be a block of methods on ``LabelingWidget``.
"""

import html

from PyQt6 import QtWidgets
from PyQt6.QtCore import Qt

from ...config import save_config
from ...services.training.runtime.session import TrainingSessionRegistry
from ...views.training import RFDETRDialog, UltralyticsDialog
from . import utils
from .logger import logger
from .widgets import (
    AboutDialog,
    ChatbotDialog,
    ClassifierDialog,
    DigitShortcutDialog,
    GroupIDModifyDialog,
    OverviewDialog,
    PPOCRDialog,
    Popup,
    ShapeModifyDialog,
    VQADialog,
    VideoClassifierDialog,
)

# pylupdate6 only records `tr()` calls inside class bodies.  These
# modules also translate text through `host.tr`/`self.tr` in free
# functions and helpers, where the receiver is the LabelingWidget; the
# constant tells `scripts/translation_scan.py` which context to use
# (see docs/dev/CODE_STRUCTURE_REPORT.md).
TR_CONTEXT = "LabelingWidget"


class SpecialWorkspaces:
    """Window factories for the specialized workspaces."""

    def __init__(self, host):
        self.host = host

    def start_training(self, mode):
        if mode == "rfdetr":
            self._open_rfdetr_training()
            return
        if mode != "ultralytics":
            return
        self._open_training_window(
            framework="ultralytics",
            attr="training_dialog",
            dialog_factory=UltralyticsDialog,
        )

    def _open_rfdetr_training(self):
        self._open_training_window(
            framework="rfdetr",
            attr="rfdetr_dialog",
            dialog_factory=RFDETRDialog,
        )

    # -- training sessions (T23, fork.126) -----------------------------
    def _session_registry(self):
        """The host's session registry, created on first training window."""

        registry = getattr(self.host, "_training_session_registry", None)
        if registry is None:
            registry = TrainingSessionRegistry()
            self.host._training_session_registry = registry
        return registry

    def _open_training_window(self, framework, attr, dialog_factory):
        """Allocate a session, build and show a fresh window for it.

        Every call creates a new window: T22 allowed background training, T23
        makes the settings/materialization/run roots independent per window.
        A failure before the window is tracked releases the session so no
        active slot leaks.
        """

        session = None
        window = None
        try:
            session = self._session_registry().allocate(framework)
            window = dialog_factory(self.host, session=session)
            window.training_session = session
            setattr(self.host, attr, window)
            self._connect_training_destroyed(window, session, framework)
            self.host.attach_training_window(window)
            self.host._last_training_window = window
            window.showNormal()
            window.raise_()
            window.activateWindow()
        except Exception as e:
            self._rollback_training_window(
                framework, attr, window=window, session=session
            )
            if framework == "rfdetr":
                logger.error(f"Failed to start RF-DETR training dialog: {e}")
                self.host.error_message(
                    "Start Error",
                    f"Failed to start RF-DETR dialog: {str(e)}",
                )
            else:
                self.host.error_message(
                    "Start Error",
                    f"Failed to start training dialog: {str(e)}",
                )

    def _connect_training_destroyed(self, window, session, framework):
        """Release the captured session when the window is really destroyed.

        The lambda captures the window and its session *before* Qt tears the
        object down; reading ``window.training_session`` inside the destroyed
        handler would touch an already-deleted QObject.
        """

        handler_name = (
            "on_training_dialog_destroyed"
            if framework == "ultralytics"
            else "on_rfdetr_dialog_destroyed"
        )
        host = self.host

        def _on_destroyed(_object=None, _window=window, _session=session):
            try:
                handler = getattr(host, handler_name, None)
                if callable(handler):
                    try:
                        handler(_window, _session)
                    except TypeError:
                        # Compatibility with hosts that still take one arg.
                        handler(_window)
                else:
                    getattr(
                        SpecialWorkspaces(host), handler_name
                    )(_window, _session)
            except Exception as error:  # noqa: BLE001 - Qt teardown safety
                logger.warning(
                    f"Failed to release the {framework} training window: "
                    f"{error}"
                )

        window.destroyed.connect(_on_destroyed)

    def _rollback_training_window(
        self, framework, attr, window=None, session=None
    ):
        """Undo a partially created window/session after an exception."""

        registry = getattr(self.host, "_training_session_registry", None)
        if session is not None and registry is not None:
            try:
                registry.release(session)
            except Exception as error:  # noqa: BLE001 - best effort
                logger.warning(
                    f"Failed to release the {framework} training session: "
                    f"{error}"
                )
        if window is None:
            return
        self._remove_training_window(window)
        try:
            if getattr(self.host, attr, None) is window:
                setattr(
                    self.host,
                    attr,
                    self._last_training_window_for(framework),
                )
        except Exception:  # noqa: BLE001 - host may be partially built
            pass
        try:
            window.close()
        except Exception as error:  # noqa: BLE001 - best effort
            logger.warning(
                f"Failed to close the failed training window: {error}"
            )
        try:
            window.deleteLater()
        except Exception:  # noqa: BLE001 - already gone
            pass

    # -- window bookkeeping --------------------------------------------
    @staticmethod
    def _window_framework(window):
        """Framework key of a tracked window; never touches a dead QObject."""

        try:
            session = getattr(window, "training_session", None)
            framework = (
                getattr(session, "framework", "")
                if session is not None
                else ""
            )
            if framework:
                return str(framework)
            controller = getattr(window, "controller", None)
            return str(getattr(controller, "key", "") or "")
        except RuntimeError:
            return ""

    def _last_training_window_for(self, framework):
        windows = getattr(self.host, "_training_windows", None)
        if not isinstance(windows, (list, tuple)):
            return None
        for window in reversed(windows):
            if self._window_framework(window) == framework:
                return window
        return None

    def _remove_training_window(self, window):
        if window is None:
            return
        windows = getattr(self.host, "_training_windows", None)
        if isinstance(windows, list):
            try:
                windows[:] = [item for item in windows if item is not window]
            except Exception:  # noqa: BLE001 - best effort
                pass
        if getattr(self.host, "_last_training_window", None) is window:
            remaining = windows if isinstance(windows, list) else []
            try:
                self.host._last_training_window = (
                    remaining[-1] if remaining else None
                )
            except Exception:  # noqa: BLE001 - best effort
                pass

    def _on_training_window_destroyed(
        self, framework, window=None, session=None
    ):
        """Release one session and keep the host's references in sync.

        Handles the Qt signal path (window + captured session), direct calls
        with one window, and legacy no-argument calls (fall back to the last
        window/session of the framework).  Other windows and other frameworks
        are never touched.
        """

        attr = (
            "training_dialog"
            if framework == "ultralytics"
            else "rfdetr_dialog"
        )
        host = self.host
        windows = getattr(host, "_training_windows", None)
        tracked = list(windows) if isinstance(windows, (list, tuple)) else []
        if window is None:
            window = getattr(host, attr, None)
            if window is None:
                window = self._last_training_window_for(framework)
        if session is None and window is not None:
            try:
                session = getattr(window, "training_session", None)
            except RuntimeError:
                session = None
        registry = getattr(host, "_training_session_registry", None)
        if session is None and registry is not None:
            active = registry.active(framework)
            if active:
                session = active[-1]
                if window is None:
                    for candidate in tracked:
                        try:
                            if (
                                getattr(candidate, "training_session", None)
                                is session
                            ):
                                window = candidate
                                break
                        except RuntimeError:
                            continue
        if session is not None and registry is not None:
            try:
                registry.release(session)
            except Exception as error:  # noqa: BLE001 - destroy must not fail
                logger.warning(
                    f"Failed to release the {framework} training session: "
                    f"{error}"
                )
        self._remove_training_window(window)
        setattr(host, attr, self._last_training_window_for(framework))

    def on_rfdetr_dialog_destroyed(self, _dialog=None, _session=None):
        self._on_training_window_destroyed(
            "rfdetr", window=_dialog, session=_session
        )

    def on_training_dialog_destroyed(self, _dialog=None, _session=None):
        self._on_training_window_destroyed(
            "ultralytics", window=_dialog, session=_session
        )

    def overview(self):
        if getattr(self.host, "dataset_repository", None) is None:
            self.host.error_message(
                self.host.tr("Overview"),
                self.host.tr("Open a dataset before opening images."),
            )
            return
        if not self.host.filename:
            self.host.error_message(
                self.host.tr("Overview"),
                self.host.tr("No dataset image is open."),
            )
            return
        OverviewDialog(parent=self.host)

    def digit_shortcut_manager(self):
        digit_shortcut_dialog = DigitShortcutDialog(parent=self.host)
        result = digit_shortcut_dialog.exec()
        if result == QtWidgets.QDialog.DialogCode.Accepted:
            self.host._config["digit_shortcuts"] = self.host.drawing_digit_shortcuts
            save_config(self.host._config)

    def label_manager(self):
        """Open the label manager, which lives in the "Classes" tab."""
        self.host.show_right_tab("labels")
        panel = getattr(self.host, "label_manager_widget", None)
        if panel is not None:
            panel.ensure_built()
            panel.setFocus()

    def gid_manager(self):
        if getattr(self.host, "dataset_repository", None) is None:
            self.host.error_message(
                self.host.tr("Group ID Manager"),
                self.host.tr("Open a dataset before opening images."),
            )
            return
        modify_gid_dialog = GroupIDModifyDialog(parent=self.host)
        result = modify_gid_dialog.exec()
        if result == QtWidgets.QDialog.DialogCode.Accepted:
            if self.host.filename:
                self.host.load_file(self.host.filename)

    def shape_manager(self):
        if getattr(self.host, "dataset_repository", None) is None:
            self.host.error_message(
                self.host.tr("Shape Manager"),
                self.host.tr("Open a dataset before opening images."),
            )
            return
        modify_shape_dialog = ShapeModifyDialog(parent=self.host)
        result = modify_shape_dialog.exec()
        if result == QtWidgets.QDialog.DialogCode.Accepted:
            if modify_shape_dialog.need_reload and self.host.filename:
                self.host.load_file(self.host.filename)
            panel = getattr(self.host, "label_manager_widget", None)
            if panel is not None:
                panel.invalidate()

    def open_chatbot(self):
        dialog = ChatbotDialog(self.host)
        _ = dialog.exec()

    def open_vqa(self):
        if not self.host.image_list:
            self.host.error_message(
                self.host.tr("No images loaded"),
                self.host.tr(
                    "Please load an image folder before opening the VQA dialog."
                ),
            )
            return

        if not hasattr(self.host, "vqa_window") or self.host.vqa_window is None:
            self.host.vqa_window = VQADialog(self.host)
            self.host.vqa_window.setAttribute(
                Qt.WidgetAttribute.WA_DeleteOnClose, False
            )
        if self.host.vqa_window.isVisible():
            self.host.vqa_window.raise_()
            self.host.vqa_window.activateWindow()
        else:
            self.host.vqa_window.show()

    def open_pointcloud(self):
        if self.host.pointcloud_window is None:
            try:
                from .widgets.pointcloud_dialog import PointCloudDialog

                window = PointCloudDialog(self.host)
            except (ImportError, OSError, RuntimeError) as error:
                logger.error(f"Failed to open point cloud workspace: {error}")
                self.host.error_message(
                    self.host.tr("Point cloud unavailable"),
                    self.host.tr("Unable to open the point cloud workspace: %s")
                    % html.escape(str(error)),
                )
                return
            window.destroyed.connect(self.host.on_pointcloud_window_destroyed)
            self.host.pointcloud_window = window
        if self.host.pointcloud_window.isMinimized():
            self.host.pointcloud_window.showNormal()
        else:
            self.host.pointcloud_window.show()
        self.host.pointcloud_window.raise_()
        self.host.pointcloud_window.activateWindow()

    def on_pointcloud_window_destroyed(self, _window=None):
        self.host.pointcloud_window = None

    def open_paddleocr(self):
        if not hasattr(self.host, "ppocr_window") or self.host.ppocr_window is None:
            self.host.ppocr_window = PPOCRDialog(self.host)
            self.host.ppocr_window.setAttribute(
                Qt.WidgetAttribute.WA_DeleteOnClose, False
            )
        if self.host.ppocr_window.isVisible():
            self.host.ppocr_window.raise_()
            self.host.ppocr_window.activateWindow()
        else:
            self.host.ppocr_window.show()

    def open_video_classifier(self):
        if VideoClassifierDialog is None:
            popup = Popup(
                text=self.host.tr(
                    "Video Classifier requires QtMultimedia, which this "
                    "Qt build does not provide."
                ),
                parent=self.host,
            )
            popup.show_popup(self.host, position="center")
            return
        if (
            not hasattr(self.host, "video_classifier_window")
            or self.host.video_classifier_window is None
        ):
            self.host.video_classifier_window = VideoClassifierDialog(self.host)
            self.host.video_classifier_window.setAttribute(
                Qt.WidgetAttribute.WA_DeleteOnClose, True
            )
            self.host.video_classifier_window.destroyed.connect(
                lambda _obj=None: setattr(
                    self.host, "video_classifier_window", None
                )
            )
        if self.host.video_classifier_window.isVisible():
            self.host.video_classifier_window.raise_()
            self.host.video_classifier_window.activateWindow()
        else:
            self.host.video_classifier_window.showMaximized()

    def open_image_classifier(self):
        if not self.host.image_list:
            self.host.error_message(
                self.host.tr("No images loaded"),
                self.host.tr(
                    "Please load an image folder before opening the Classification dialog."
                ),
            )
            return

        if (
            not hasattr(self.host, "image_classifier_window")
            or self.host.image_classifier_window is None
        ):
            self.host.image_classifier_window = ClassifierDialog(self.host)
            self.host.image_classifier_window.setAttribute(
                Qt.WidgetAttribute.WA_DeleteOnClose, False
            )
        if self.host.image_classifier_window.isVisible():
            self.host.image_classifier_window.raise_()
            self.host.image_classifier_window.activateWindow()
        else:
            self.host.image_classifier_window.show()

    def open_classifier(self):
        return self.host.open_image_classifier()

    def documentation(self):
        locale = "/zh-Hans" if self.host._config["language"] == "zh_CN" else ""
        url = (
            f"https://xanylabeling.com{locale}/docs/"
            "x-anylabeling/get_started"
        )
        utils.general.open_url(url)

    def sponsor(self):
        utils.general.open_url("https://xanylabeling.com/sponsor")

    def about(self):
        about_dialog = AboutDialog(self.host)
        _ = about_dialog.exec()
