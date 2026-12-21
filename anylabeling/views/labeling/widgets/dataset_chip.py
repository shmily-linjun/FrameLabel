"""Title-bar chip that shows the current dataset and offers quick actions.

The chip lives in the frameless title bar (or the toolbar in native mode) and
is the contextual counterpart of the dataset center: it answers "which dataset
am I in?" and lets the operator jump to the center, switch datasets or close
the current one.  See the design doc §4.7 (fork.56).
"""

from __future__ import annotations

import datetime

from PyQt6 import QtCore, QtWidgets

from ..utils.theme import get_theme


#: Pixel budget for the chip label.  The chip lives in the title bar, so the
#: name is elided by available width instead of by a fixed character count: a
#: 30-character dataset name used to be cut after 27 characters even when the
#: title bar had plenty of room (fork.72).
MAX_TEXT_WIDTH = 460
#: Characters kept in the menu entry (the menu may be as wide as needed).
MENU_ELIDE_LIMIT = 60
#: How many datasets the switch submenu lists.  The submenu is the "recent
#: datasets" shortcut; the dataset center remains the full list (fork.93).
MAX_RECENT_DATASETS = 12


def _elide(text: str, limit: int = MENU_ELIDE_LIMIT) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _opened_at(entry) -> float:
    """Return the entry's open time as a timestamp (0.0 when never opened)."""

    raw = (getattr(entry, "last_opened_at", "") or "").strip()
    if not raw:
        return 0.0
    try:
        return datetime.datetime.fromisoformat(
            raw.replace("Z", "+00:00")
        ).timestamp()
    except ValueError:
        return 0.0


def recent_entries(entries) -> list:
    """Order registry entries by most recently opened.

    The registry lists entries alphabetically, which made the title-bar menu
    look arbitrary once several datasets existed; the operator expects the
    list they just worked in first (fork.93).  Entries that were never opened
    keep the registry's alphabetical order at the end.
    """

    def key(entry):
        moment = _opened_at(entry)
        return (
            moment <= 0.0,
            -moment,
            (getattr(entry, "display_name", "") or "").casefold(),
        )

    return sorted(entries, key=key)


class DatasetChip(QtWidgets.QToolButton):
    """Small pill showing the open dataset; its menu is built lazily."""

    open_center_requested = QtCore.pyqtSignal()
    new_dataset_requested = QtCore.pyqtSignal()
    open_dataset_requested = QtCore.pyqtSignal(str)
    close_dataset_requested = QtCore.pyqtSignal()

    def __init__(self, registry_provider=None, parent=None):
        super().__init__(parent)
        self._registry_provider = registry_provider
        self._root = None
        self._name = ""
        self._full_text = ""
        self.setObjectName("DatasetChip")
        self.setPopupMode(
            QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self.setToolButtonStyle(
            QtCore.Qt.ToolButtonStyle.ToolButtonTextOnly
        )
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.setMenu(QtWidgets.QMenu(self))
        self.menu().aboutToShow.connect(self._rebuild_menu)
        self.set_dataset(None, None)
        self._apply_style()

    # -- state -------------------------------------------------------------
    @property
    def dataset_root(self):
        return self._root

    def set_dataset(self, name: str | None, root: str | None) -> None:
        """Show ``name``/``root``; ``None`` means no dataset is open."""

        self._root = root or None
        self._name = name or ""
        if not self._root:
            self._full_text = ""
            self.setText(self.tr("No dataset"))
            self.setToolTip(self.tr("No dataset is open"))
        else:
            self._full_text = (self._name or self._root).strip()
            self._apply_elided_text(self._preferred_width())
            self.setToolTip(
                self.tr("Current dataset: %s") % self._root
            )
        self._apply_style()
        # The host sized the chip while it still said "No dataset"; without
        # this the long name is painted into the old narrow rect and Qt elides
        # it in the middle ("…cal)") — fork.76.
        self.updateGeometry()
        self.adjustSize()

    def sizeHint(self):  # noqa: N802 - Qt naming
        """Preferred width from the *full* name, not the elided text.

        The elided text must never feed back into the size hint: the title bar
        calls ``adjustSize()`` on every layout pass, so a hint derived from the
        shortened text would shrink the chip again and again (ending in
        ``…cal)``).  The hint is therefore stable and only capped by
        :data:`MAX_TEXT_WIDTH`; ``resizeEvent`` elides to the width the layout
        actually grants.
        """

        hint = super().sizeHint()
        if not self._full_text:
            return hint
        metrics = self.fontMetrics()
        text = self.tr("Dataset: %s") % self._full_text
        width = metrics.horizontalAdvance(text) + 24
        return QtCore.QSize(min(width, MAX_TEXT_WIDTH), hint.height())

    def minimumSizeHint(self):  # noqa: N802 - Qt naming
        hint = super().minimumSizeHint()
        return QtCore.QSize(60, hint.height())

    def resizeEvent(self, event):  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        # The title bar (or toolbar) decides the real width: re-elide against
        # it instead of a fixed character or pixel budget (fork.74).
        if self._full_text:
            self._apply_elided_text(self.width())

    def paintEvent(self, event):  # noqa: N802 - Qt naming
        """Guarantee the painted text fits, whatever width the host gave us.

        ``QToolButton`` has no public elide mode: when the text does not fit it
        is elided **in the middle** by the style (the ``…cal)`` report).  When
        the host never resized the chip after ``set_dataset`` (fork.76), the
        paint-time sync below is what keeps the label readable.
        """

        if self._full_text:
            self._sync_text_to_width(self.width())
        super().paintEvent(event)

    def _preferred_width(self) -> int:
        """Width the chip would like to have, capped by ``MAX_TEXT_WIDTH``."""

        return MAX_TEXT_WIDTH

    def _apply_elided_text(self, available: int) -> None:
        self._sync_text_to_width(available)
        self.setToolTip(
            self.tr("Current dataset: %s") % (self._root or "")
        )

    def _sync_text_to_width(self, available: int) -> None:
        template = self.tr("Dataset: %s")
        metrics = self.fontMetrics()
        prefix_width = metrics.horizontalAdvance(template % "")
        budget = max(24, int(available) - prefix_width - 22)
        shown = metrics.elidedText(
            self._full_text,
            QtCore.Qt.TextElideMode.ElideRight,
            budget,
        )
        text = template % shown
        if text != self.text():
            self.setText(text)

    def _apply_style(self) -> None:
        theme = get_theme()
        self.setStyleSheet(
            "QToolButton#DatasetChip {"
            f" color: {theme['text']};"
            f" background: {theme['surface']};"
            f" border: 1px solid {theme['border']};"
            " border-radius: 9px;"
            " padding: 2px 8px;"
            " font-size: 11px;"
            "}"
            "QToolButton#DatasetChip::menu-indicator {"
            " width: 0px;"
            "}"
        )

    # -- menu --------------------------------------------------------------
    def _entries(self):
        if self._registry_provider is None:
            return []
        try:
            registry = self._registry_provider()
            return [
                entry
                for entry in registry.list()
                if entry.state == "active"
            ]
        except Exception:  # noqa: BLE001 - the menu must still open
            return []

    def _rebuild_menu(self) -> None:
        menu = self.menu()
        menu.clear()
        if self._root:
            info = menu.addAction(
                self.tr("Current: %s") % _elide(self._name or self._root)
            )
            info.setEnabled(False)
            menu.addSeparator()
        new_action = menu.addAction(self.tr("New Empty Dataset"))
        new_action.triggered.connect(
            lambda: self.new_dataset_requested.emit()
        )
        center_action = menu.addAction(self.tr("Dataset Center…"))
        center_action.triggered.connect(
            lambda: self.open_center_requested.emit()
        )
        entries = [
            entry
            for entry in recent_entries(self._entries())
            if not self._root
            or entry.root_path.casefold() != self._root.casefold()
        ]
        switch_menu = menu.addMenu(self.tr("Recent datasets"))
        if entries:
            for entry in entries[:MAX_RECENT_DATASETS]:
                label = entry.display_name or entry.uuid[:8]
                action = switch_menu.addAction(label)
                action.setToolTip(entry.db_path)
                action.triggered.connect(
                    lambda _checked=False, root=entry.root_path: (
                        self.open_dataset_requested.emit(root)
                    )
                )
            if len(entries) > MAX_RECENT_DATASETS:
                more = switch_menu.addAction(
                    self.tr("%d more in Dataset Center…")
                    % (len(entries) - MAX_RECENT_DATASETS)
                )
                more.triggered.connect(
                    lambda: self.open_center_requested.emit()
                )
        else:
            empty = switch_menu.addAction(self.tr("No other datasets"))
            empty.setEnabled(False)
        menu.addSeparator()
        close_action = menu.addAction(self.tr("Close dataset"))
        close_action.setEnabled(bool(self._root))
        close_action.triggered.connect(
            lambda: self.close_dataset_requested.emit()
        )
