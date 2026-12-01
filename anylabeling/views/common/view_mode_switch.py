"""Chart / table switch shared by the dataset center and the training window.

``ViewModeSwitch`` is a two-button segmented control: the owning view puts its
table and its chart into a ``QStackedWidget`` and flips the index (fork.73).
"""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from ..labeling.utils.theme import get_theme


class ViewModeSwitch(QtWidgets.QWidget):
    """Small ``Table | Chart`` segmented control."""

    mode_changed = QtCore.pyqtSignal(str)  # "table" | "chart"

    def __init__(self, parent=None, labels=None):
        super().__init__(parent)
        labels = labels or {}
        self._buttons = {}
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        group = QtWidgets.QButtonGroup(self)
        group.setExclusive(True)
        for mode in ("table", "chart"):
            button = QtWidgets.QToolButton(self)
            button.setText(labels.get(mode) or mode.title())
            button.setCheckable(True)
            button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            group.addButton(button)
            layout.addWidget(button)
            self._buttons[mode] = button
            button.clicked.connect(
                lambda _checked=False, mode=mode: self.set_mode(mode)
            )
        self._buttons["table"].setChecked(True)
        self._mode = "table"
        self._apply_style()

    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        if mode not in self._buttons:
            return
        self._mode = mode
        self._buttons[mode].setChecked(True)
        self._apply_style()
        self.mode_changed.emit(mode)

    def _apply_style(self) -> None:
        theme = get_theme()
        for mode, button in self._buttons.items():
            checked = mode == self._mode
            text = theme["text"] if checked else theme["text_secondary"]
            background = (
                theme["surface_hover"] if checked else "transparent"
            )
            button.setStyleSheet(
                "QToolButton {"
                f" color: {text};"
                f" background: {background};"
                f" border: 1px solid {theme['border']};"
                " border-radius: 6px;"
                " padding: 3px 10px;"
                " font-size: 11px;"
                "}"
            )
