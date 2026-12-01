"""Chart / table switch shared by the dataset center and the training window.

``ViewModeSwitch`` is a small "Show: [Table ▾ / Chart ▾]" combo.  A combo (not a
segmented control) keeps the two views discoverable *and* lets the operator flip
with the mouse wheel; Qt ignores wheel events on a combo without focus, so this
widget forwards them on purpose (fork.75).
"""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from ..labeling.utils.theme import get_theme


class ViewModeSwitch(QtWidgets.QWidget):
    """``Show`` label + combo box exposing ``table`` / ``chart``."""

    mode_changed = QtCore.pyqtSignal(str)  # "table" | "chart"

    def __init__(self, parent=None, labels=None):
        super().__init__(parent)
        labels = labels or {}
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._label = QtWidgets.QLabel(self.tr("Show"), self)
        layout.addWidget(self._label)
        self._combo = QtWidgets.QComboBox(self)
        for mode in ("table", "chart"):
            self._combo.addItem(labels.get(mode) or mode.title(), mode)
        self._combo.setMinimumWidth(96)
        self._combo.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self._combo.currentIndexChanged.connect(self._on_index_changed)
        # Qt only changes a combo on wheel when it has focus; make the wheel
        # work while hovering, which is what the operator expects.
        self._combo.installEventFilter(self)
        layout.addWidget(self._combo)
        self._apply_style()

    # -- API ---------------------------------------------------------------
    def mode(self) -> str:
        return self._combo.currentData() or "table"

    def set_mode(self, mode: str) -> None:
        index = self._combo.findData(mode)
        if index < 0 or index == self._combo.currentIndex():
            if index == self._combo.currentIndex():
                self.mode_changed.emit(mode)
            return
        self._combo.setCurrentIndex(index)

    def combo(self) -> QtWidgets.QComboBox:
        return self._combo

    # -- internals ---------------------------------------------------------
    def _on_index_changed(self, _index):
        self.mode_changed.emit(self.mode())

    def eventFilter(self, watched, event):  # noqa: N802 - Qt naming
        if watched is self._combo and event.type() == QtCore.QEvent.Type.Wheel:
            delta = event.angleDelta().y()
            if delta:
                step = 1 if delta < 0 else -1
                count = self._combo.count()
                self._combo.setCurrentIndex(
                    (self._combo.currentIndex() + step) % count
                )
            return True
        return super().eventFilter(watched, event)

    def _apply_style(self) -> None:
        theme = get_theme()
        self._label.setStyleSheet(
            f"color: {theme['text_secondary']}; font-size: 11px;"
        )
