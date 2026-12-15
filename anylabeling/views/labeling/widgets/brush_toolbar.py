"""Top brush-size bar shown while the edit brush is active."""

from PyQt6 import QtCore, QtWidgets

from anylabeling.config import save_config


class BrushToolbar(QtWidgets.QWidget):
    """View-only shell for the edit brush's visible size control.

    The brush radius is stored in image pixels (the same unit as the mask
    geometry), so the same value reproduces the same edit on any monitor or
    zoom level.  The last value is persisted in
    ``canvas.brush.radius`` in the user config and is saved when the user
    releases the slider / finishes editing the spin box and on application
    close.
    """

    MIN_RADIUS = 1
    MAX_RADIUS = 200

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self._syncing = False
        self.setObjectName("BrushToolbar")
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 2)
        layout.setSpacing(8)

        self.size_label = QtWidgets.QLabel(
            self.tr("Brush size (image px)"), self
        )
        self.size_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.size_slider.setRange(self.MIN_RADIUS, self.MAX_RADIUS)
        self.size_slider.setFixedWidth(160)
        self.size_slider.setPageStep(5)
        self.size_spin = QtWidgets.QSpinBox()
        self.size_spin.setRange(self.MIN_RADIUS, self.MAX_RADIUS)
        self.size_spin.setSuffix(" px")
        self.size_spin.setKeyboardTracking(False)
        self.size_spin.setToolTip(
            self.tr("Brush size in image pixels; Alt+Wheel also adjusts it")
        )
        self.size_slider.setToolTip(self.size_spin.toolTip())
        layout.addWidget(self.size_label)
        layout.addWidget(self.size_slider)
        layout.addWidget(self.size_spin)
        layout.addStretch(1)

        self.size_slider.valueChanged.connect(self._on_control_changed)
        self.size_spin.valueChanged.connect(self._on_control_changed)
        self.size_slider.sliderReleased.connect(self._save_config)
        self.size_spin.editingFinished.connect(self._save_config)
        canvas = getattr(host, "canvas", None)
        if canvas is not None:
            canvas.brush_radius_changed.connect(self._on_canvas_radius_changed)
        self.sync_from_canvas()

    def _sync_widgets(self, value: int) -> None:
        radius = int(max(self.MIN_RADIUS, min(self.MAX_RADIUS, int(value))))
        self._syncing = True
        self.size_slider.blockSignals(True)
        self.size_spin.blockSignals(True)
        try:
            self.size_slider.setValue(radius)
            self.size_spin.setValue(radius)
        finally:
            self.size_spin.blockSignals(False)
            self.size_slider.blockSignals(False)
            self._syncing = False

    def sync_from_canvas(self, value=None) -> None:
        """Read the current radius from the canvas into both controls."""
        canvas = getattr(self.host, "canvas", None)
        if value is None:
            value = getattr(canvas, "brush_radius", self.MIN_RADIUS)
        self._sync_widgets(int(value))

    def _on_control_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._sync_widgets(value)
        canvas = getattr(self.host, "canvas", None)
        if canvas is not None:
            canvas.set_brush_radius(int(value))
        self._remember_radius(value)

    def _on_canvas_radius_changed(self, value: int) -> None:
        self._sync_widgets(value)
        self._remember_radius(value)

    def _remember_radius(self, value: int) -> None:
        config = getattr(self.host, "_config", None)
        if not isinstance(config, dict):
            return
        brush = config.setdefault("canvas", {}).setdefault("brush", {})
        brush["radius"] = int(value)

    def _save_config(self) -> None:
        config = getattr(self.host, "_config", None)
        if isinstance(config, dict):
            save_config(config)
