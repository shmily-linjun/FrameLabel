"""Application-level main-window registry for T12 (fork.134 + fork.137).

T12 plan B (fork.134) delivers **multiple main windows, each owning a
different dataset**.  T12 phase 2A (fork.137) extends this to the same
dataset with a **single writer** model: the first window to open a dataset
is its writer; additional windows open the same dataset read-only, and
write permission can be handed over explicitly with "Take Over Editing".
Every window keeps its own database connection, current image, file table,
selection and undo state, while application-level state (shortcut/theme
settings, the process-wide operator session) is shared and kept in sync.

Write conflict handling for two simultaneous writers is the next T12 phase
(2B) and is intentionally not implemented here.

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
        #: dataset key -> writer window (only one per dataset in phase 2A).
        self._dataset_owners = {}
        #: dataset key -> list of read-only windows viewing the dataset.
        self._dataset_readers = {}
        #: window -> dataset key it currently has open (writer or reader).
        self._window_datasets = {}
        #: window -> "writer" | "reader" for its current dataset.
        self._window_modes = {}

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
            self._release_key(window, previous)
        self._dataset_owners[key] = window
        self._dataset_readers[key] = [
            item
            for item in self._dataset_readers.get(key, [])
            if item is not window
        ]
        self._window_datasets[window] = key
        self._window_modes[window] = "writer"
        return None

    def add_reader(self, window, root):
        """Register ``window`` as a read-only viewer of ``root``.

        Returns the current writer (possibly another window).  A window has
        at most one role; switching to reader removes any writer/reader claim
        it had on another dataset.
        """

        if window is None or not root:
            return None
        key = _dataset_key(root)
        previous = self._window_datasets.get(window)
        if previous is not None and previous != key:
            self._release_key(window, previous)
        elif previous == key and self._dataset_owners.get(key) is window:
            # A writer reopening as reader is a demotion; the caller normally
            # transfers the writer role first, so avoid leaving a duplicate.
            self._dataset_owners.pop(key, None)
        readers = self._dataset_readers.setdefault(key, [])
        if window not in readers:
            readers.append(window)
        self._window_datasets[window] = key
        self._window_modes[window] = "reader"
        return self._dataset_owners.get(key)

    def dataset_readers(self, root):
        if not root:
            return []
        key = _dataset_key(root)
        return [
            window
            for window in self._dataset_readers.get(key, [])
            if window is not None
        ]

    def dataset_mode(self, window, root=None):
        """Return ``"writer"``/``"reader"`` for ``window``'s current dataset."""

        if window is None:
            return None
        key = _dataset_key(root) if root else self._window_datasets.get(window)
        if key is None or self._window_datasets.get(window) != key:
            return None
        return self._window_modes.get(window)

    def set_writer(self, root, window):
        """Transfer the writer role of ``root`` to ``window``.

        The previous writer, when different, becomes a read-only viewer.
        Returns the previous writer.
        """

        if window is None or not root:
            return None
        key = _dataset_key(root)
        previous = self._dataset_owners.get(key)
        readers = self._dataset_readers.setdefault(key, [])
        if previous is not None and previous is not window:
            if previous not in readers:
                readers.append(previous)
            self._window_datasets[previous] = key
            self._window_modes[previous] = "reader"
        self._dataset_readers[key] = [
            item for item in readers if item is not window
        ]
        self._dataset_owners[key] = window
        self._window_datasets[window] = key
        self._window_modes[window] = "writer"
        return previous

    def _release_key(self, window, key):
        if self._dataset_owners.get(key) is window:
            self._dataset_owners.pop(key, None)
        readers = self._dataset_readers.get(key)
        if readers is not None:
            self._dataset_readers[key] = [
                item for item in readers if item is not window
            ]
            if not self._dataset_readers[key]:
                self._dataset_readers.pop(key, None)

    def release_dataset(self, window, root=None):
        if window is None:
            return
        key = _dataset_key(root) if root else self._window_datasets.get(window)
        if key is not None:
            self._release_key(window, key)
        if key is not None and self._window_datasets.get(window) == key:
            self._window_datasets.pop(window, None)
            self._window_modes.pop(window, None)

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
