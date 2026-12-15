import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    import numpy as np
    from PyQt6 import QtCore, QtGui, QtWidgets

    from anylabeling.views.labeling.shape import Shape
    from anylabeling.views.labeling.widgets.canvas import Canvas

    PYQT_AVAILABLE = True
except Exception:
    PYQT_AVAILABLE = False


@unittest.skipUnless(
    PYQT_AVAILABLE, "PyQt6 is required for canvas brush edit tests"
)
class TestCanvasBrushEdit(unittest.TestCase):

    def setUp(self):
        self.app = QtWidgets.QApplication.instance()
        if self.app is None:
            self.app = QtWidgets.QApplication([])
        self.canvas = Canvas(parent=None)
        self.canvas.pixmap = QtGui.QPixmap(100, 100)
        self.canvas.pixmap.fill(QtGui.QColor("black"))

    def tearDown(self):
        self.canvas.close()
        self.app.processEvents()

    def make_shape(self, shape_type, points):
        shape = Shape(label="object", shape_type=shape_type)
        shape.points = [QtCore.QPointF(x, y) for x, y in points]
        shape.close()
        shape.selected = True
        self.canvas.shapes = [shape]
        self.canvas.selected_shapes = [shape]
        self.canvas.store_shapes()
        return shape

    def test_no_op_brush_edit_preserves_original_shape_type(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        original_points = [QtCore.QPointF(point) for point in shape.points]

        self.canvas.set_brush_mode(True)
        self.canvas.set_brush_mode(False)

        self.assertEqual(shape.shape_type, "polygon")
        self.assertEqual(shape.points, original_points)
        self.assertIsNone(shape.mask)

    def test_brush_edit_rejects_unsupported_shape_type(self):
        self.make_shape(
            "line",
            [(10.0, 10.0), (50.0, 50.0)],
        )

        self.canvas.set_brush_mode(True)

        self.assertFalse(self.canvas.is_brush_mode)
        self.assertIsNone(self.canvas._brush_target_shape)

    def test_brush_edit_accepts_rectangle_circle_and_rotation(self):
        cases = (
            (
                "rectangle",
                [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
            ),
            ("circle", [(30.0, 30.0), (50.0, 30.0)]),
            (
                "rotation",
                [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
            ),
        )
        for shape_type, points in cases:
            with self.subTest(shape_type=shape_type):
                shape = self.make_shape(shape_type, points)
                self.canvas.set_brush_mode(True)
                self.assertTrue(self.canvas.is_brush_mode)
                self.assertIsNotNone(shape.mask)
                self.assertGreater(int(shape.mask.sum()), 0)
                self.canvas.set_brush_mode(False)
                self.assertEqual(shape.shape_type, shape_type)

    def test_modified_rectangle_becomes_polygon_on_exit(self):
        shape = self.make_shape(
            "rectangle",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        self.canvas.set_brush_mode(True)
        self.canvas._apply_brush_to_mask(
            shape.mask, 30, 30, radius=3, add=False
        )
        self.canvas._brush_modified = True

        self.canvas.set_brush_mode(False)

        self.assertEqual(shape.shape_type, "polygon")

    def test_alt_wheel_resizes_brush_on_both_axes(self) -> None:
        """Check Alt-wheel resizing, including Windows horizontal deltas."""
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        self.canvas.set_brush_mode(True)
        original_mask = shape.mask.copy()
        zoom_requests = []
        self.canvas.zoom_request.connect(
            lambda *args: zoom_requests.append(args)
        )
        cases = (
            ((0, 120), (0, 0), 12, 13),
            ((0, -120), (0, 0), 12, 11),
            ((120, 0), (0, 0), 12, 13),
            ((-120, 0), (0, 0), 12, 11),
            ((0, 0), (3, 0), 12, 13),
            ((0, 0), (-3, 0), 12, 11),
            ((0, 0), (0, 3), 12, 13),
            ((0, 0), (0, -3), 12, 11),
            ((0, 0), (0, 0), 12, 12),
            ((-120, 0), (0, 0), 1, 1),
            ((120, 0), (0, 0), 200, 200),
        )
        for angle, pixel, radius, expected in cases:
            with self.subTest(angle=angle, pixel=pixel, radius=radius):
                self.canvas.brush_radius = radius
                event = QtGui.QWheelEvent(
                    QtCore.QPointF(30, 30),
                    QtCore.QPointF(30, 30),
                    QtCore.QPoint(*pixel),
                    QtCore.QPoint(*angle),
                    QtCore.Qt.MouseButton.NoButton,
                    QtCore.Qt.KeyboardModifier.AltModifier,
                    QtCore.Qt.ScrollPhase.NoScrollPhase,
                    False,
                )
                self.canvas.wheelEvent(event)
                self.assertEqual(self.canvas.brush_radius, expected)
                self.assertTrue(event.isAccepted())
        self.assertEqual(zoom_requests, [])
        np.testing.assert_array_equal(shape.mask, original_mask)
        self.canvas.cancel_brush_mode()

    def test_mask_conversion_keeps_only_largest_component(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        shape.mask = np.zeros((100, 100), dtype=np.uint8)
        shape.mask[10:51, 10:51] = 255
        shape.mask[80:85, 80:85] = 255

        converted = self.canvas._update_shape_points_from_mask(shape)

        self.assertTrue(converted)
        self.assertEqual(shape.mask[82, 82], 0)
        self.assertEqual(shape.mask[30, 30], 255)
        self.assertEqual(shape.shape_type, "polygon")

    def test_zero_simplification_tolerance_preserves_contour_points(self):
        contour = np.array(
            [
                [[0, 0]],
                [[5, 0]],
                [[10, 0]],
                [[10, 10]],
                [[0, 10]],
            ],
            dtype=np.int32,
        )

        preserved = self.canvas._simplify_contour(contour, 0.0)
        simplified = self.canvas._simplify_contour(contour, 2.0)

        self.assertEqual(len(preserved), len(contour))
        self.assertLess(len(simplified), len(preserved))

    def test_empty_mask_deletes_shape_when_brush_mode_exits(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        deleted_shapes = []
        self.canvas.shapes_deleted.connect(deleted_shapes.extend)
        self.canvas.set_brush_mode(True)
        shape.mask.fill(0)
        self.canvas._brush_modified = True

        self.canvas.set_brush_mode(False)

        self.assertNotIn(shape, self.canvas.shapes)
        self.assertEqual(self.canvas.selected_shapes, [])
        self.assertEqual(deleted_shapes, [shape])

    def test_undo_to_baseline_restores_original_geometry_on_exit(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        original_points = [QtCore.QPointF(point) for point in shape.points]
        self.canvas.set_brush_mode(True)
        self.canvas._apply_brush_to_mask(
            shape.mask, 52.0, 30.0, radius=5, add=True
        )
        self.canvas._brush_modified = True
        self.canvas._update_shape_points_from_mask(shape)
        self.canvas._push_brush_undo_state()

        self.canvas.brush_undo()
        self.canvas.set_brush_mode(False)

        self.assertEqual(shape.shape_type, "polygon")
        self.assertEqual(shape.points, original_points)

    def test_redo_reapplies_brush_stroke(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        self.canvas.set_brush_mode(True)
        baseline = shape.mask.copy()
        self.canvas._apply_brush_to_mask(
            shape.mask, 52.0, 30.0, radius=5, add=True
        )
        self.canvas._brush_modified = True
        self.canvas._update_shape_points_from_mask(shape)
        self.canvas._push_brush_undo_state()
        edited = shape.mask.copy()

        self.canvas.brush_undo()
        self.assertTrue(np.array_equal(shape.mask, baseline))
        self.canvas.brush_redo()

        self.assertTrue(np.array_equal(shape.mask, edited))
        self.assertTrue(self.canvas._brush_modified)

    def test_cancel_restores_geometry_without_storing_history(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        original_points = [QtCore.QPointF(point) for point in shape.points]
        backup_count = len(self.canvas.shapes_backups)
        moved = []
        deleted = []
        self.canvas.shape_moved.connect(lambda: moved.append(True))
        self.canvas.shapes_deleted.connect(deleted.extend)
        self.canvas.set_brush_mode(True)
        self.canvas._apply_brush_to_mask(
            shape.mask, 52.0, 30.0, radius=5, add=True
        )
        self.canvas._brush_modified = True
        self.canvas._update_shape_points_from_mask(shape)

        self.canvas.cancel_brush_mode()

        self.assertFalse(self.canvas.is_brush_mode)
        self.assertEqual(shape.points, original_points)
        self.assertIsNone(shape.mask)
        self.assertEqual(len(self.canvas.shapes_backups), backup_count)
        self.assertEqual(moved, [])
        self.assertEqual(deleted, [])

    def test_escape_cancels_brush_edit(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        original_points = [QtCore.QPointF(point) for point in shape.points]
        self.canvas.set_brush_mode(True)
        self.canvas._apply_brush_to_mask(
            shape.mask, 52.0, 30.0, radius=5, add=True
        )
        self.canvas._brush_modified = True
        self.canvas._update_shape_points_from_mask(shape)
        event = QtGui.QKeyEvent(
            QtCore.QEvent.Type.KeyPress,
            QtCore.Qt.Key.Key_Escape,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )

        self.canvas.keyPressEvent(event)

        self.assertTrue(event.isAccepted())
        self.assertFalse(self.canvas.is_brush_mode)
        self.assertEqual(shape.points, original_points)

    def test_loading_pixmap_cancels_brush_edit(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        original_points = [QtCore.QPointF(point) for point in shape.points]
        self.canvas.set_brush_mode(True)
        self.canvas._apply_brush_to_mask(
            shape.mask, 52.0, 30.0, radius=5, add=True
        )
        self.canvas._brush_modified = True
        self.canvas._update_shape_points_from_mask(shape)

        self.canvas.load_pixmap(QtGui.QPixmap(120, 120), clear_shapes=False)

        self.assertFalse(self.canvas.is_brush_mode)
        self.assertEqual(shape.points, original_points)
        self.assertIsNone(shape.mask)

    def test_right_click_exits_on_release(self):
        self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        self.canvas.set_brush_mode(True)
        press = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseButtonPress,
            QtCore.QPointF(20.0, 20.0),
            QtCore.QPointF(20.0, 20.0),
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )
        release = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseButtonRelease,
            QtCore.QPointF(20.0, 20.0),
            QtCore.QPointF(20.0, 20.0),
            QtCore.Qt.MouseButton.RightButton,
            QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )

        self.assertTrue(
            self.canvas._brush_mouse_press(press, QtCore.QPointF(20.0, 20.0))
        )
        self.assertTrue(self.canvas.is_brush_mode)
        self.assertTrue(self.canvas._brush_mouse_release(release))
        self.assertFalse(self.canvas.is_brush_mode)

    def test_undo_snapshots_respect_memory_limit(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)],
        )
        self.canvas.set_brush_mode(True)
        self.canvas._brush_max_undo_bytes = shape.mask.nbytes * 2

        for index in range(5):
            shape.mask[70, 70 + index] = 255
            self.canvas._push_brush_undo_state()

        self.assertEqual(len(self.canvas._brush_undo_stack), 2)

    # -- holes / click-to-punch / split ---------------------------------

    def _paint_hole_pixmap(self):
        pixmap = QtGui.QPixmap(100, 100)
        pixmap.fill(QtGui.QColor("white"))
        painter = QtGui.QPainter(pixmap)
        painter.fillRect(
            QtCore.QRectF(30, 30, 40, 40), QtGui.QColor("black")
        )
        painter.end()
        self.canvas.pixmap = pixmap

    def _click(self, x, y, ctrl=False):
        modifiers = (
            QtCore.Qt.KeyboardModifier.ControlModifier
            if ctrl
            else QtCore.Qt.KeyboardModifier.NoModifier
        )
        press = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseButtonPress,
            QtCore.QPointF(x, y),
            QtCore.QPointF(x, y),
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.LeftButton,
            modifiers,
        )
        self.canvas._brush_mouse_press(press, QtCore.QPointF(x, y))
        release = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseButtonRelease,
            QtCore.QPointF(x, y),
            QtCore.QPointF(x, y),
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.NoButton,
            modifiers,
        )
        self.canvas._brush_mouse_release(release)

    def test_click_punch_creates_a_hole(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)

        self._click(50, 50)

        self.assertTrue(shape.holes)
        self.assertEqual(shape.mask[50, 50], 0)
        self.assertEqual(shape.mask[20, 50], 255)
        self.canvas.set_brush_mode(False)
        self.assertTrue(shape.holes)

    def test_control_click_is_a_dab_not_a_punch(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)

        modifiers = QtCore.Qt.KeyboardModifier.ControlModifier
        press = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseButtonPress,
            QtCore.QPointF(50, 50),
            QtCore.QPointF(50, 50),
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.LeftButton,
            modifiers,
        )
        self.canvas._brush_mouse_press(press, QtCore.QPointF(50, 50))

        self.assertFalse(self.canvas._brush_punch_active)
        self.assertEqual(shape.mask[50, 50], 0)
        self.assertEqual(shape.mask[35, 50], 255)
        self.canvas.cancel_brush_mode()

    def test_severing_stroke_splits_into_grouped_parts(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)
        self._click(50, 50)
        # Cut the left side of the ring from top to bottom.
        for y in range(9, 92, 4):
            self.canvas._apply_brush_to_mask(
                shape.mask, 20, y, radius=6, add=False
            )
        self.canvas._brush_modified = True
        parts = []
        self.canvas.shapes_split.connect(parts.extend)

        self.canvas.set_brush_mode(False)

        self.assertEqual(len(self.canvas.shapes), 2)
        self.assertEqual(len(parts), 2)
        self.assertEqual({part.group_id for part in parts}, {1})

    def test_brush_reentry_after_split_picks_one_part(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)
        self._click(50, 50)
        for y in range(9, 92, 4):
            self.canvas._apply_brush_to_mask(
                shape.mask, 20, y, radius=6, add=False
            )
        self.canvas._brush_modified = True
        self.canvas.set_brush_mode(False)

        self.assertEqual(len(self.canvas.selected_shapes), 2)
        self.canvas.set_brush_mode(True, allow_pending=True)
        self.assertTrue(self.canvas.is_brush_mode)
        self.assertIsNone(self.canvas._brush_target_shape)

        self._click(12, 50, ctrl=True)

        self.assertIsNotNone(self.canvas._brush_target_shape)
        self.assertEqual(len(self.canvas.selected_shapes), 1)
        self.canvas.set_brush_mode(False)

    def test_brush_exit_keeps_existing_holes_when_unchanged(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        shape.holes = [
            [
                QtCore.QPointF(30, 30),
                QtCore.QPointF(30, 70),
                QtCore.QPointF(70, 70),
                QtCore.QPointF(70, 30),
            ]
        ]
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)
        self.canvas.set_brush_mode(False)

        self.assertEqual(len(shape.holes), 1)

    # -- standalone entry: pick the clicked polygon ---------------------

    def _clear_selection(self):
        for shape in self.canvas.selected_shapes:
            shape.selected = False
        self.canvas.selected_shapes = []

    def test_pending_brush_picks_clicked_polygon(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        self._clear_selection()
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True, allow_pending=True)

        self.assertTrue(self.canvas.is_brush_mode)
        self.assertIsNone(self.canvas._brush_target_shape)

        self._click(50, 50)

        self.assertIs(self.canvas._brush_target_shape, shape)
        self.assertEqual(self.canvas.selected_shapes, [shape])
        self.assertTrue(shape.holes)
        self.canvas.set_brush_mode(False)

    def test_pending_brush_miss_keeps_brush_armed(self):
        self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        self._clear_selection()
        self._paint_hole_pixmap()
        statuses = []
        self.canvas.brush_status.connect(statuses.append)
        self.canvas.set_brush_mode(True, allow_pending=True)

        press = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseButtonPress,
            QtCore.QPointF(95, 95),
            QtCore.QPointF(95, 95),
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )
        consumed = self.canvas._brush_mouse_press(
            press, QtCore.QPointF(95, 95)
        )

        self.assertTrue(consumed)
        self.assertTrue(self.canvas.is_brush_mode)
        self.assertIsNone(self.canvas._brush_target_shape)
        self.assertEqual(len(statuses), 1)

    def test_pending_brush_skips_locked_polygon(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        shape.locked = True
        self._clear_selection()
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True, allow_pending=True)

        self._click(50, 50)

        self.assertIsNone(self.canvas._brush_target_shape)
        self.assertTrue(self.canvas.is_brush_mode)
        self.canvas.cancel_brush_mode()

    # -- switching targets / creating from a hole ----------------------

    def _add_shape(self, label, points):
        shape = Shape(label=label, shape_type="polygon")
        shape.points = [QtCore.QPointF(x, y) for x, y in points]
        shape.close()
        self.canvas.shapes.append(shape)
        self.canvas.store_shapes()
        return shape

    def test_clicking_another_object_switches_target_without_editing(self):
        first = self.make_shape(
            "polygon",
            [(10.0, 10.0), (45.0, 10.0), (45.0, 90.0), (10.0, 90.0)],
        )
        second = self._add_shape(
            "other", [(55.0, 10.0), (90.0, 10.0), (90.0, 90.0), (55.0, 90.0)]
        )
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)

        self._click(72, 50)

        self.assertIs(self.canvas._brush_target_shape, second)
        self.assertEqual(self.canvas.selected_shapes, [second])
        self.assertIsNone(first.mask)
        self.assertEqual(first.points[0], QtCore.QPointF(10, 10))
        self.assertTrue(self.canvas.is_brush_mode)

    def test_clicking_a_hole_requests_a_new_object(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        shape.holes = [[
            QtCore.QPointF(30, 30),
            QtCore.QPointF(70, 30),
            QtCore.QPointF(70, 70),
            QtCore.QPointF(30, 70),
        ]]
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)
        requested = []
        self.canvas.brush_new_object_requested.connect(
            lambda points, label: requested.append((points, label))
        )

        self._click(50, 50)

        self.assertEqual(len(requested), 1)
        points, label = requested[0]
        self.assertEqual(label, "object")
        self.assertEqual(len(points), 4)
        self.assertEqual(len(shape.holes), 1)
        self.assertIs(self.canvas._brush_target_shape, shape)
        self.assertTrue(self.canvas.is_brush_mode)

    def test_hole_click_does_not_punch_material(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        shape.holes = [[
            QtCore.QPointF(30, 30),
            QtCore.QPointF(70, 30),
            QtCore.QPointF(70, 70),
            QtCore.QPointF(30, 70),
        ]]
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)
        before = shape.mask.copy()
        press = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseButtonPress,
            QtCore.QPointF(50, 50),
            QtCore.QPointF(50, 50),
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )
        self.canvas._brush_mouse_press(press, QtCore.QPointF(50, 50))

        self.assertFalse(self.canvas._brush_punch_active)
        self.assertIsNotNone(self.canvas._brush_hole_ring)
        np.testing.assert_array_equal(shape.mask, before)
        self.canvas.cancel_brush_mode()

    def test_switching_target_commits_previous_edits(self):
        first = self.make_shape(
            "polygon",
            [(10.0, 10.0), (45.0, 10.0), (45.0, 90.0), (10.0, 90.0)],
        )
        second = self._add_shape(
            "other", [(55.0, 10.0), (90.0, 10.0), (90.0, 90.0), (55.0, 90.0)]
        )
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)
        self.canvas._apply_brush_to_mask(
            first.mask, 27, 50, radius=5, add=False
        )
        self.canvas._brush_modified = True

        self._click(72, 50)

        self.assertIs(self.canvas._brush_target_shape, second)
        self.assertIsNone(first.mask)
        self.assertEqual(len(first.holes), 1)

    def test_pending_brush_hole_click_requests_new_object(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        shape.holes = [[
            QtCore.QPointF(30, 30),
            QtCore.QPointF(70, 30),
            QtCore.QPointF(70, 70),
            QtCore.QPointF(30, 70),
        ]]
        self._clear_selection()
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True, allow_pending=True)
        requested = []
        self.canvas.brush_new_object_requested.connect(
            lambda points, label: requested.append((points, label))
        )

        self._click(50, 50)

        self.assertEqual(len(requested), 1)
        self.assertEqual(requested[0][1], "object")
        self.assertIsNone(self.canvas._brush_target_shape)
        self.assertIsNone(shape.mask)

    def test_clicking_rectangle_switches_target(self):
        self.make_shape(
            "polygon",
            [(10.0, 10.0), (45.0, 10.0), (45.0, 90.0), (10.0, 90.0)],
        )
        box = Shape(label="box", shape_type="rectangle")
        box.points = [
            QtCore.QPointF(55, 10),
            QtCore.QPointF(90, 10),
            QtCore.QPointF(90, 90),
            QtCore.QPointF(55, 90),
        ]
        box.close()
        self.canvas.shapes.append(box)
        self.canvas.store_shapes()
        self._paint_hole_pixmap()
        self.canvas.set_brush_mode(True)

        self._click(72, 50)

        self.assertIs(self.canvas._brush_target_shape, box)
        self.assertIsNotNone(box.mask)
        self.canvas.set_brush_mode(False)
        self.assertEqual(box.shape_type, "rectangle")

    def test_hole_click_ignores_leaking_image_colors(self):
        shape = self.make_shape(
            "polygon",
            [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)],
        )
        shape.holes = [[
            QtCore.QPointF(60, 60),
            QtCore.QPointF(80, 60),
            QtCore.QPointF(80, 80),
            QtCore.QPointF(60, 80),
        ]]
        self.canvas.pixmap = QtGui.QPixmap(100, 100)
        self.canvas.pixmap.fill(QtGui.QColor("white"))
        painter = QtGui.QPainter(self.canvas.pixmap)
        painter.fillRect(
            QtCore.QRectF(60, 0, 10, 100), QtGui.QColor("black")
        )
        painter.end()
        self.canvas.set_brush_mode(True)
        before = shape.mask.copy()
        requested = []
        self.canvas.brush_new_object_requested.connect(
            lambda points, label: requested.append((points, label))
        )

        # Click inside the hole; the same image colour crosses ring material
        # elsewhere in the column.  The old colour-based punch erased it.
        self._click(65, 70)

        self.assertEqual(len(requested), 1)
        self.assertEqual(len(shape.holes), 1)
        # The parent hole (and the ring outside it) is unchanged after the
        # target is flushed and rebuilt.
        self.assertTrue(np.array_equal(before, shape.mask))
