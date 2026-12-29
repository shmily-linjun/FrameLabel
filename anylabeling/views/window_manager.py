"""Application-level main-window registry for T12 (fork.134, plan B).

T12 plan B delivers **multiple main windows, each owning a different
dataset**: every window keeps its own database connection, current image,
file table, selection and undo state, while application-level state
(shortcut/theme settings, the process-wide operator session) is shared and
kept in sync.

The same dataset is intentionally **exclusive to one window** in this phase:
a second window that tries to open it is sent to the owning window instead
of opening a second SQLite connection.  Same-dataset concurrency and write
conflict resolution are the next T12 phase.

The manager is stored on the ``QApplication`` instance rather than in a
module global so tests can create/destroy application instances cleanly.
Qt widgets are created lazily by :meth:`MainWindow.open_new_window`.
"""

from __future__ import annotations

import copy
import os.path as osp

from PyQt6 import QtCore

from .labeling.logger import logger


def _config_get(config, key):
    value = config
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _config_set(config, key, value):
    parts = key.split(".")
    target = config
    for part in parts[:-1]:
        child = target.get(part)
        if not isinstance(child, dict):
            child = {}
            target[part] = child
        target = child
    target[parts[-1]] = value


def _dataset_key(root):
    return osp.normcase(osp.abspath(str(root)))


class WindowManager(QtCore.QObject):
    """Tracks open main windows and dataset ownership (T12 plan B)."""

    windows_changed = QtCore.pyqtSignal()

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self._windows = []
        self._dataset_owners = {}
        self._window_datasets = {}

    # -- window lifecycle --------------------------------------------------
    def register_window(self, window):
        if window in self._windows:
            return
        self._windows.append(window)
        try:
            window.destroyed.connect(
                lambda *_args, target=window: self.unregister_window(target)
            )
        except Exception:  # noqa: BLE001 - destroyed may not be connectable
            pass
        self.windows_changed.emit()

    def unregister_window(self, window):
        if window not in self._windows:
            return
        self._windows.remove(window)
        self.release_dataset(window)
        self.windows_changed.emit()

    def is_registered(self, window):
        return window is not None and window in self._windows

    def windows(self):
        return [window for window in self._windows if window is not None]

    def other_windows(self, window):
        return [item for item in self._windows if item is not window]

    def other_visible_windows(self, window):
        return [
            item
            for item in self._windows
            if item is not window and item.isVisible()
        ]

    def focus_window(self, window):
        if window is None or window not in self._windows:
            return False
        try:
            if window.isMinimized():
                window.showNormal()
            window.raise_()
            window.activateWindow()
        except Exception:  # noqa: BLE001 - focus is best effort
            logger.exception("failed to focus the existing window")
            return False
        return True

    # -- dataset ownership -------------------------------------------------
    def dataset_owner(self, root):
        if not root:
            return None
        return self._dataset_owners.get(_dataset_key(root))

    def claim_dataset(self, window, root):
        """Give ``window`` ownership of ``root``.

        Returns the existing owner (another window) when the dataset is
        already claimed; ``None`` when the claim succeeds.
        """

        if window is None or not root:
            return None
        key = _dataset_key(root)
        owner = self._dataset_owners.get(key)
        if owner is not None and owner is not window:
            return owner
        previous = self._window_datasets.get(window)
        if previous is not None and previous != key:
            if self._dataset_owners.get(previous) is window:
                self._dataset_owners.pop(previous, None)
        self._dataset_owners[key] = window
        self._window_datasets[window] = key
        return None

    def release_dataset(self, window, root=None):
        if window is None:
            return
        key = _dataset_key(root) if root else self._window_datasets.get(window)
        if key is not None and self._dataset_owners.get(key) is window:
            self._dataset_owners.pop(key, None)
        if key is not None and self._window_datasets.get(window) == key:
            self._window_datasets.pop(window, None)

    # -- application-level state sync --------------------------------------
    def broadcast_settings(self, source_view, *_args):
        """Apply saved settings changes to every other open window."""

        if source_view is None:
            return
        controller = getattr(source_view, "_settings_controller", None)
        keys = list(getattr(controller, "last_saved_keys", []) or [])
        if not keys:
            return
        source_window = source_view.window()
        source_config = source_view._config
        for other in self.other_windows(source_window):
            other_view = getattr(
                getattr(other, "labeling_widget", None), "view", None
            )
            if other_view is None:
                continue
            for key in keys:
                value = _config_get(source_config, key)
                if other_view._config is not source_config:
                    _config_set(other_view._config, key, copy.deepcopy(value))
                applier = getattr(
                    other_view, "_settings_runtime_applier", None
                )
                if applier is None:
                    continue
                try:
                    applier.apply_change(key, copy.deepcopy(value))
                except Exception:  # noqa: BLE001 - never break the source save
                    logger.exception(
                        "failed to apply setting %s to another window", key
                    )

    def broadcast_theme(self, source_view, mode):
        """Mirror the saved theme selection and checkmarks in all windows."""

        if source_view is None:
            return
        source_window = source_view.window()
        source_config = source_view._config
        for other in self.other_windows(source_window):
            other_view = getattr(
                getattr(other, "labeling_widget", None), "view", None
            )
            if other_view is None:
                continue
            if other_view._config is not source_config:
                other_view._config["theme"] = mode
            actions = getattr(other_view, "_theme_actions", {}) or {}
            for name, action in actions.items():
                try:
                    action.setChecked(name == mode)
                except Exception:  # noqa: BLE001 - action may be deleted
                    pass


def get_window_manager(app=None):
    """Return the per-application :class:`WindowManager` (creating it on demand)."""

    if app is None:
        from PyQt6 import QtWidgets

        app = QtWidgets.QApplication.instance()
    if app is None:
        return None
    manager = getattr(app, "_xanylabeling_window_manager", None)
    if manager is None:
        manager = WindowManager(app)
        app._xanylabeling_window_manager = manager
    return manager
