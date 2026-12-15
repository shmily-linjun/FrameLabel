"""Tests for creating a new object from an annotation hole in brush mode."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6 import QtCore, QtWidgets

    from anylabeling.views.labeling.annotation_editor import AnnotationEditor

    PYQT_AVAILABLE = True
except Exception:
    PYQT_AVAILABLE = False


@unittest.skipUnless(PYQT_AVAILABLE, "PyQt6 is required")
class TestBrushNewObject(unittest.TestCase):

    def setUp(self):
        self.app = QtWidgets.QApplication.instance()
        if self.app is None:
            self.app = QtWidgets.QApplication([])

    def make_host(self, popup_result):
        dialog = SimpleNamespace(
            edit=SimpleNamespace(
                text=Mock(return_value="old"),
                setText=Mock(),
            ),
            pop_up=Mock(return_value=popup_result),
            get_review_status=Mock(return_value="reviewed"),
        )
        host = SimpleNamespace(
            label_dialog=dialog,
            _config={"move_mode": "auto", "validate_label": "any"},
            validate_label=Mock(return_value=True),
            error_message=Mock(),
            attributes={},
            reset_attribute=Mock(side_effect=lambda text, shape: text),
            canvas=SimpleNamespace(
                shapes=[],
                store_shapes=Mock(),
                update=Mock(),
            ),
            add_label=Mock(),
            set_dirty=Mock(),
            status=Mock(),
            tr=lambda text: text,
        )
        return host

    def test_creates_object_from_hole_ring(self):
        host = self.make_host(
            ("hole_class", {"x": 1}, None, "desc", True, [])
        )
        points = [
            QtCore.QPointF(10, 10),
            QtCore.QPointF(20, 10),
            QtCore.QPointF(20, 20),
        ]

        AnnotationEditor(host).on_brush_new_object(points, "parent")

        self.assertEqual(len(host.canvas.shapes), 1)
        shape = host.canvas.shapes[0]
        self.assertEqual(shape.label, "hole_class")
        self.assertEqual(shape.shape_type, "polygon")
        self.assertEqual(shape.flags, {"x": 1})
        self.assertEqual(shape.description, "desc")
        self.assertTrue(shape.difficult)
        self.assertEqual(shape.other_data["review_status"], "reviewed")
        self.assertEqual([(p.x(), p.y()) for p in shape.points], [
            (10, 10), (20, 10), (20, 20)
        ])
        self.assertEqual(shape.holes, [])
        host.canvas.store_shapes.assert_called_once()
        host.add_label.assert_called_once_with(shape)
        host.set_dirty.assert_called_once()
        host.label_dialog.pop_up.assert_called_once()
        self.assertEqual(
            host.label_dialog.pop_up.call_args.args[0], "parent"
        )

    def test_cancel_leaves_annotations_unchanged(self):
        host = self.make_host(("", {}, None, "", False, []))

        AnnotationEditor(host).on_brush_new_object(
            [QtCore.QPointF(1, 1), QtCore.QPointF(2, 1), QtCore.QPointF(2, 2)],
            "parent",
        )

        self.assertEqual(host.canvas.shapes, [])
        host.add_label.assert_not_called()
        host.label_dialog.edit.setText.assert_called_once_with("old")

    def test_invalid_label_reports_error(self):
        host = self.make_host(
            ("bad", {}, None, "", False, [])
        )
        host.validate_label.return_value = False

        AnnotationEditor(host).on_brush_new_object(
            [QtCore.QPointF(1, 1), QtCore.QPointF(2, 1), QtCore.QPointF(2, 2)],
            "parent",
        )

        self.assertEqual(host.canvas.shapes, [])
        host.error_message.assert_called_once()
        host.label_dialog.edit.setText.assert_called_once_with("old")