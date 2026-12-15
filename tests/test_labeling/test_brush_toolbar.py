"""Tests for the top brush-size bar."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6 import QtCore, QtWidgets

    from anylabeling.views.labeling.widgets import brush_toolbar as module
    from anylabeling.views.labeling.widgets.brush_toolbar import BrushToolbar

    PYQT_AVAILABLE = True
except Exception:
    PYQT_AVAILABLE = False


@unittest.skipUnless(PYQT_AVAILABLE, "PyQt6 is required")
class FakeCanvas(QtCore.QObject):
    brush_radius_changed = QtCore.pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.brush_radius = 12

    def set_brush_radius(self, value):
        value = int(max(1, min(200, int(value))))
        if value == self.brush_radius:
            return
        self.brush_radius = value
        self.brush_radius_changed.emit(value)


class TestBrushToolbar(unittest.TestCase):

    def setUp(self):
        self.app = QtWidgets.QApplication.instance()
        if self.app is None:
            self.app = QtWidgets.QApplication([])
        self.host = SimpleNamespace(
            canvas=FakeCanvas(),
            _config={"canvas": {"brush": {"radius": 12}}},
        )
        self.toolbar = BrushToolbar(self.host)

    def tearDown(self):
        self.toolbar.close()

    def test_controls_start_from_canvas_radius(self):
        self.assertEqual(self.toolbar.size_slider.value(), 12)
        self.assertEqual(self.toolbar.size_spin.value(), 12)

    def test_spin_updates_canvas_and_config(self):
        self.toolbar.size_spin.setValue(30)

        self.assertEqual(self.host.canvas.brush_radius, 30)
        self.assertEqual(self.toolbar.size_slider.value(), 30)
        self.assertEqual(
            self.host._config["canvas"]["brush"]["radius"], 30
        )

    def test_canvas_radius_updates_controls_and_config(self):
        self.host.canvas.set_brush_radius(50)

        self.assertEqual(self.toolbar.size_slider.value(), 50)
        self.assertEqual(self.toolbar.size_spin.value(), 50)
        self.assertEqual(
            self.host._config["canvas"]["brush"]["radius"], 50
        )

    def test_release_and_editing_finished_persist_config(self):
        original = module.save_config
        module.save_config = Mock()
        try:
            self.toolbar._save_config()
            module.save_config.assert_called_once_with(self.host._config)
        finally:
            module.save_config = original
