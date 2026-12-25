"""This module defines Canvas widget - the core component for drawing image labels"""

import copy
import math
from uuid import uuid4
import weakref
import zlib

import cv2
import numpy as np
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QWheelEvent

from anylabeling.services.auto_labeling.types import AutoLabelingMode
from anylabeling.views.labeling.utils.colormap import label_colormap
from anylabeling.views.labeling.utils.theme import get_theme

from .. import utils
from ..shape import Shape
from . import (
    canvas_cuboid,
    canvas_geometry,
    canvas_mask,
    canvas_relations,
)
from .canvas_evaluation import EvaluationOverlay
from .canvas_magic_wand import MagicWandTool
from .canvas_brush import BrushEditTool
from .canvas_renderer import CanvasRenderer
from .canvas_cuboid import (
    CUBOID_BACK_EDGE_CENTER_INDICES,
    CUBOID_FACE_BACK,
    CUBOID_FACE_BOTTOM,
    CUBOID_FACE_FRONT,
    CUBOID_FACE_LEFT,
    CUBOID_FACE_RIGHT,
    CUBOID_FACE_TOP,
    CUBOID_FRONT_EDGE_CENTER_INDICES,
)

CURSOR_DEFAULT = QtCore.Qt.CursorShape.ArrowCursor
CURSOR_POINT = QtCore.Qt.CursorShape.PointingHandCursor
CURSOR_DRAW = QtCore.Qt.CursorShape.CrossCursor
CURSOR_MOVE = QtCore.Qt.CursorShape.ClosedHandCursor
CURSOR_GRAB = QtCore.Qt.CursorShape.OpenHandCursor

AUTO_DECODE_DELAY_MS = 100
MAX_AUTO_DECODE_MARKS = 42
AUTO_DECODE_MOVE_THRESHOLD = 5.0
MOVE_SPEED = 1.0
LARGE_ROTATION_INCREMENT = math.radians(1.0)
SMALL_ROTATION_INCREMENT = math.radians(0.1)
ROTATION_HANDLE_DISTANCE = 32.0
ROTATION_HANDLE_HIT_RADIUS = 10.0
ROTATION_HANDLE_SNAP_DEGREES = 15.0
LABEL_COLORMAP = label_colormap()


def _tool_property(tool_attr, field):
    """Create a compatibility property backed by a composed tool's state."""
    return property(
        lambda self: getattr(getattr(self, tool_attr), field),
        lambda self, value: setattr(
            getattr(self, tool_attr), field, value
        ),
    )


class Canvas(
    QtWidgets.QWidget
):  # pylint: disable=too-many-public-methods, too-many-instance-attributes
    """Canvas widget to handle label drawing"""

    zoom_request = QtCore.pyqtSignal(int, QtCore.QPointF)
    pan_request = QtCore.pyqtSignal(QtCore.QPointF)
    interaction_started = QtCore.pyqtSignal()
    scroll_request = QtCore.pyqtSignal(float, object, int)
    # [Feature] support for automatically switching to editing mode
    # when the cursor moves over an object
    mode_changed = QtCore.pyqtSignal()
    new_shape = QtCore.pyqtSignal()
    show_shape = QtCore.pyqtSignal(int, int, QtCore.QPointF)
    show_line_length = QtCore.pyqtSignal(float, QtCore.QPointF)
    show_circle_radius = QtCore.pyqtSignal(float, QtCore.QPointF)
    mouse_position_changed = QtCore.pyqtSignal(float, float)
    selection_changed = QtCore.pyqtSignal(list)
    shape_moved = QtCore.pyqtSignal()
    shape_rotated = QtCore.pyqtSignal()
    shapes_deleted = QtCore.pyqtSignal(list)
    drawing_polygon = QtCore.pyqtSignal(bool)
    vertex_selected = QtCore.pyqtSignal(bool)
    auto_labeling_marks_updated = QtCore.pyqtSignal(list)
    auto_decode_requested = QtCore.pyqtSignal(list)
    auto_decode_finish_requested = QtCore.pyqtSignal()
    shape_hover_changed = QtCore.pyqtSignal()
    split_position_changed = QtCore.pyqtSignal(float)
    edit_label_requested = QtCore.pyqtSignal()
    relation_edit_requested = QtCore.pyqtSignal(int)
    relation_delete_requested = QtCore.pyqtSignal()
    # Emitted when brush-edit mode is toggled on/off (keeps the UI in sync).
    brush_mode_changed = QtCore.pyqtSignal(bool)
    brush_history_changed = QtCore.pyqtSignal(bool)
    # Emitted after a brush edit split one object into several disconnected
    # parts.  The list always starts with the original shape and continues
    # with the newly created parts.
    shapes_split = QtCore.pyqtSignal(list)
    # Short status-bar hints while the brush is waiting for its target object.
    brush_status = QtCore.pyqtSignal(str)
    # Brush radius changed (Alt+Wheel or the top brush bar).
    brush_radius_changed = QtCore.pyqtSignal(int)
    # A click inside an annotation hole asks the host to create a new object
    # from that hole; the parent object keeps the hole.
    brush_new_object_requested = QtCore.pyqtSignal(list, str)

    CREATE, EDIT = 0, 1
    # Shape types that can be sampled into an editable brush mask.  Rectangles,
    # circles and rotated boxes are converted to polygons only when the brush
    # actually changes them; an untouched shape keeps its original type.
    BRUSH_SHAPE_TYPES = ("polygon", "rectangle", "circle", "rotation")

    # polygon, rectangle, rotation, line, or point
    _create_mode = "polygon"

    _fill_drawing = False

    # Class-level default keeps ``Canvas.__new__(Canvas)`` test fixtures (and
    # other late-initialised instances) safe before ``__init__`` has run.
    _read_only = False

    def __init__(self, *args, **kwargs):
        self.label_font_size = kwargs.pop("label_font_size", 8)
        self.epsilon = kwargs.pop("epsilon", 10.0)
        self.double_click = kwargs.pop("double_click", "close")
        if self.double_click not in [None, "close"]:
            raise ValueError(
                f"Unexpected value for double_click event: {self.double_click}"
            )
        self.double_click_edit_label = kwargs.pop(
            "double_click_edit_label", True
        )
        self.wheel_navigation_mode = kwargs.pop(
            "wheel_navigation_mode", "direct"
        )
        self.num_backups = kwargs.pop("num_backups", 10)
        self.wheel_rectangle_editing = kwargs.pop(
            "wheel_rectangle_editing", {}
        )
        self.enable_wheel_rectangle_editing = self.wheel_rectangle_editing.get(
            "enable", False
        )
        self.rect_adjust_step = self.wheel_rectangle_editing.get(
            "adjust_step", 2.0
        )
        self.rect_scale_step = self.wheel_rectangle_editing.get(
            "scale_step", 0.05
        )
        self.auto_highlight_shape = kwargs.pop("auto_highlight_shape", False)
        self.attributes_config = kwargs.pop("attributes", {})
        self.rotation_config = kwargs.pop("rotation", {})
        self.mask_config = kwargs.pop("mask", {})
        self.brush_config = kwargs.pop("brush", {})
        self.magic_wand_config = kwargs.pop("magic_wand", {})
        self.cuboid_config = kwargs.pop("cuboid", {})
        self.parent = kwargs.pop("parent")
        super().__init__(*args, **kwargs)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(
            QtGui.QPalette.ColorRole.Window,
            QtGui.QColor(get_theme()["background"]),
        )
        self.setPalette(palette)
        # Initialise local state.
        self.mode = self.EDIT
        self.is_auto_labeling = False
        self.is_move_editing = False
        self.auto_labeling_mode: AutoLabelingMode = None
        self.shapes = []
        # Read-only model predictions shown as a dashed overlay.  These are
        # deliberately kept outside ``shapes`` so they never enter the object
        # list, undo history, saves, stats or exports.
        self._evaluation_overlay = EvaluationOverlay()
        self.relations = []
        self.selected_relation = None
        self.preview_relation = None
        self._relation_press_active = False
        self.shapes_backups = []
        # Snapshots kept in lockstep with ``shapes_backups`` so Undo can also
        # restore relations and describe the edit that is being undone.
        self.relations_backups = []
        self.undo_labels = []
        self._pending_undo_label = None
        self.current = None
        self.selected_shapes = []  # save the selected shapes here
        self.selected_shapes_copy = []
        # self.line represents:
        #   - create_mode == 'polygon': edge from last point to current
        #   - create_mode == 'rectangle': diagonal line of the rectangle
        #   - create_mode == 'line': the line
        #   - create_mode == 'point': the point
        self.line = Shape()
        self.prev_point = QtCore.QPointF()
        self.prev_pan_point = QtCore.QPointF()
        self.prev_move_point = QtCore.QPointF()
        self.pan_offset = QtCore.QPointF()
        self._right_pan_start = None
        self._right_pan_prev_point = None
        self._right_panning = False
        self._space_pressed = False
        self._space_panning = False
        self._space_pan_prev_point = None
        self._space_pan_suppress_until_release = False
        self._pan_button = QtCore.Qt.MouseButton.LeftButton
        self._vertex_erasing = False
        self._vertex_eraser_cursor_cache = None
        self.offsets = QtCore.QPointF(), QtCore.QPointF()
        self.scale = 1.0
        self.pixmap = QtGui.QPixmap()
        self.visible = {}
        self._hide_backround = False
        self.hide_backround = False
        self.h_shape = None
        self.prev_h_shape = None
        self.h_vertex = None
        self.prev_h_vertex = None
        self.h_edge = None
        self.prev_h_edge = None
        self.h_cuboid_face = None
        self.prev_h_cuboid_face = None
        self.h_rotation_shape = None
        self.prev_h_rotation_shape = None
        self.moving_shape = False
        self._pending_edge_point = None
        self.rotating_shape = False
        self._rotation_drag_shape = None
        self._rotation_drag_prev_angle = None
        self._rotation_release_pending = False
        self.snapping = True
        self.h_shape_is_selected = False
        self.h_shape_is_hovered = None
        # Browse mode (no logged-in operator): selection and navigation stay
        # available, but every gesture that would change annotation content is
        # ignored here as well, so the canvas cannot be edited behind the
        # disabled toolbar actions.
        self._read_only = False
        self._selected_group_id = None
        self._hovered_group_id = None
        self.allowed_oop_shape_types = ["rotation", "quadrilateral", "cuboid"]
        default_cuboid_depth_vector = self.cuboid_config.get(
            "default_depth_vector", [24.0, -24.0]
        )
        if (
            not isinstance(default_cuboid_depth_vector, (list, tuple))
            or len(default_cuboid_depth_vector) != 2
        ):
            default_cuboid_depth_vector = [24.0, -24.0]
        self.cuboid_default_depth_vector = [
            float(default_cuboid_depth_vector[0]),
            float(default_cuboid_depth_vector[1]),
        ]
        self.cuboid_min_depth = float(self.cuboid_config.get("min_depth", 5.0))
        self._painter = QtGui.QPainter()
        self._renderer = CanvasRenderer(self)
        self._cursor = CURSOR_DEFAULT
        # Menus:
        # 0: right-click without selection and dragging of shapes
        # 1: right-click with selection and dragging of shapes
        self.menus = (QtWidgets.QMenu(), QtWidgets.QMenu())
        # Set widget options.
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.WheelFocus)
        self.display_mode = "label"
        self._instance_color_ids = weakref.WeakKeyDictionary()
        self._next_instance_color_id = 0
        self.show_groups = False
        self.show_evaluation_predictions = True
        self.show_masks = True
        self.show_texts = True
        self.show_labels = True
        self.show_scores = True
        self.show_degrees = False
        self.show_attributes = True
        self.show_linking = True
        self.grid_enabled = False
        self.grid_size = 100
        self.grid_color = "white"
        self.grid_opacity = 100
        self.grid_labels = False

        # Set cross line options.
        self.cross_line_show = True
        self.cross_line_width = 2.0
        self.cross_line_color = "#00FF00"
        self.cross_line_opacity = 0.5

        # Set attributes color options.
        self.attr_font_size = self.attributes_config.get("font_size", 8)
        self.attr_background_color = self.attributes_config.get(
            "background_color", [38, 40, 44, 245]
        )
        self.attr_border_color = self.attributes_config.get(
            "border_color", [110, 114, 120, 255]
        )
        self.attr_text_color = self.attributes_config.get(
            "text_color", [240, 242, 245, 255]
        )

        # Set rotation increment options.
        self.large_rotation_increment = math.radians(
            self.rotation_config.get("large_increment", 1.0)
        )
        self.small_rotation_increment = math.radians(
            self.rotation_config.get("small_increment", 0.1)
        )

        # Set mask opacity options.
        self.mask_opacity = self.mask_config.get("opacity", 80)

        # Global opacity multiplier for annotation fills.
        # Controlled by the canvas adjustment panel's opacity slider.
        self.shape_opacity = 1.0

        self.is_loading = False
        self.loading_text = self.tr("Loading...")
        self.loading_angle = 0

        # Auto mask decode mode
        self.auto_decode_mode = False
        self.auto_decode_timer = QTimer()
        self.auto_decode_timer.timeout.connect(self.on_auto_decode_timeout)
        self.auto_decode_timer.setSingleShot(True)
        self.auto_decode_tracklet = []
        self.last_mouse_pos = None

        # Brush drawing mode for polygon
        self._brush_drawing = False
        self.brush_point_distance = self.brush_config.get(
            "point_distance", 25.0
        )

        # Brush edit mode (refine a selected shape by painting/erasing).
        self.is_brush_mode = False
        self.brush_radius = int(
            max(1, min(200, int(self.brush_config.get("radius", 12))))
        )
        self.eraser_mode = False  # True while Ctrl is held
        # Mask -> polygon simplification tolerance, in image pixels.
        self.brush_simplify_epsilon_px = float(
            self.brush_config.get("simplify_epsilon", 2.0)
        )
        # The brush-edit tool owns target/mask/history/gesture state.  The
        # properties below expose the historical fields for compatibility.
        self._brush_tool = BrushEditTool(self)

        self.is_magic_wand_mode = False
        self.magic_wand_default_threshold = max(
            0,
            min(
                255,
                int(self.magic_wand_config.get("default_threshold", 15)),
            ),
        )
        self.magic_wand_drag_sensitivity = max(
            0.1,
            float(self.magic_wand_config.get("drag_sensitivity", 3.0)),
        )
        self.magic_wand_luminance_weight = max(
            0.0,
            min(
                1.0,
                float(self.magic_wand_config.get("luminance_weight", 0.5)),
            ),
        )
        self.magic_wand_simplify_epsilon_px = max(
            0.0,
            float(self.magic_wand_config.get("simplify_epsilon", 0.5)),
        )
        self.magic_wand_opacity = max(
            0.0,
            min(1.0, float(self.magic_wand_config.get("opacity", 0.6))),
        )
        self._magic_wand_tool = MagicWandTool(self)

        # Compare view support
        self.compare_pixmap = None
        self.split_position = 0.5

    def set_loading(self, is_loading: bool, loading_text: str = None):
        """Set loading state"""
        self.is_loading = is_loading
        if loading_text:
            self.loading_text = loading_text
        self.update()

    def set_auto_labeling_mode(self, mode: AutoLabelingMode):
        """Set auto labeling mode"""
        if mode == AutoLabelingMode.NONE:
            self.is_auto_labeling = False
            self.auto_labeling_mode = mode
        else:
            self.is_auto_labeling = True
            self.auto_labeling_mode = mode
            self.create_mode = mode.shape_type
            self.parent.toggle_draw_mode(
                False, mode.shape_type, disable_auto_labeling=False
            )

    def set_auto_decode_mode(self, enabled: bool):
        """Set auto decode mode"""
        if self.auto_decode_mode and not enabled:
            self.reset_auto_decode_state()
        self.auto_decode_mode = enabled

    def reset_auto_decode_state(self):
        """Reset auto decode state"""
        if self.auto_decode_timer.isActive():
            self.auto_decode_timer.stop()
        self.auto_decode_tracklet.clear()
        self.last_mouse_pos = None

    def fill_drawing(self):
        """Get option to fill shapes by color"""
        return self._fill_drawing

    def set_fill_drawing(self, value):
        """Set shape filling option"""
        self._fill_drawing = value
        self.update()

    @property
    def create_mode(self):
        """Create mode for canvas - Modes: polygon, rectangle, rotation, circle,..."""
        return self._create_mode

    @create_mode.setter
    def create_mode(self, value):
        """Set create mode for canvas"""
        if value not in Shape.get_supported_shape():
            raise ValueError(f"Unsupported create_mode: {value}")
        changed = self._create_mode != value
        self._create_mode = value
        if changed:
            self.cancel_drawing()

    def cancel_drawing(self):
        """Discard the unfinished shape and its drawing preview."""
        if self.current is None:
            return
        self.current = None
        self.line.points = []
        self._brush_drawing = False
        self.set_hiding(False)
        self.drawing_polygon.emit(False)
        self.update()

    def store_shapes(self, label=None):
        """Store shapes and relations for restoring later (Undo feature).

        Args:
            label: Optional human-readable description of the edit that
                produced this state (shown in the status bar when undone).
        """
        if label is None:
            label = self._pending_undo_label
        self._pending_undo_label = None
        shapes_backup = []
        for shape in self.shapes:
            shapes_backup.append(shape.copy())
        relations_backup = copy.deepcopy(self.relations)
        if len(self.shapes_backups) > self.num_backups:
            self.shapes_backups = self.shapes_backups[-self.num_backups - 1 :]
            self.relations_backups = self.relations_backups[
                -self.num_backups - 1 :
            ]
            self.undo_labels = self.undo_labels[-self.num_backups - 1 :]
        self.shapes_backups.append(shapes_backup)
        self.relations_backups.append(relations_backup)
        self.undo_labels.append(label)

    def pop_undo_snapshot(self) -> None:
        """Drop the top undo snapshot across shapes, relations and labels."""
        if self.shapes_backups:
            self.shapes_backups.pop()
        if self.relations_backups:
            self.relations_backups.pop()
        if self.undo_labels:
            self.undo_labels.pop()

    def peek_undo_label(self):
        """Return the operation label of the state an Undo would remove."""
        return self.undo_labels[-1] if self.undo_labels else None

    def refresh_last_undo_relations(self) -> None:
        """Refresh relations in the newest snapshot after an in-place change.

        Used when one operation both loads shapes and then assigns relations
        (auto-labeling): they must remain a single undo step while the
        relations of that step are up to date.
        """
        if self.relations_backups:
            self.relations_backups[-1] = copy.deepcopy(self.relations)

    def store_moving_shape(self):
        """Store a moving shape"""
        if self.moving_shape:
            moving_shapes = (
                [self.h_shape] + self.selected_shapes
                if self.h_shape and self.h_shape not in self.selected_shapes
                else self.selected_shapes.copy()
            )
            for shape in moving_shapes:
                if shape in self.shapes:
                    index = self.shapes.index(shape)
                    if (
                        len(self.shapes_backups) > 0
                        and index < len(self.shapes_backups[-1])
                        and self.shapes_backups[-1][index].points
                        != self.shapes[index].points
                    ):
                        self.store_shapes(label=self.tr("Move object"))
                        self.shape_moved.emit()
                        break

            self.moving_shape = False
            self.update()

    def clip_rectangle_to_pixmap(self, shape):
        """Clip rectangle shape to pixmap boundaries"""
        if self.pixmap is None:
            return True
        return canvas_geometry.clip_rectangle_to_pixmap(
            shape, self.pixmap.width(), self.pixmap.height()
        )

    def clip_rotation_to_pixmap(self, shape):
        """Clip an axis-aligned rotation shape's bounding box."""
        if self.pixmap is None:
            return True
        return canvas_geometry.clip_rotation_to_pixmap(
            shape, self.pixmap.width(), self.pixmap.height()
        )

    def clip_quadrilateral_to_pixmap(self, shape):
        """Clamp quadrilateral vertices to image boundaries."""
        if self.pixmap is None:
            return True
        return canvas_geometry.clip_quadrilateral_to_pixmap(
            shape, self.pixmap.width(), self.pixmap.height()
        )

    def clip_polyshape_to_pixmap(self, shape):
        """Clip a polygon / open polyline to image boundaries."""
        if self.pixmap is None:
            return True
        return canvas_geometry.clip_polyshape_to_pixmap(
            shape, self.pixmap.width(), self.pixmap.height()
        )

    @property
    def is_shape_restorable(self):
        """Check if shape can be restored from backup"""
        # We save the state AFTER each edit (not before) so for an
        # edit to be undoable, we expect the CURRENT and the PREVIOUS state
        # to be in the undo stack.
        if len(self.shapes_backups) < 2:
            return False
        return True

    def restore_shape(self):
        """Restore/Undo a shape"""
        # This does _part_ of the job of restoring shapes.
        # The complete process is also done in app.py::undoShapeEdit
        # and app.py::load_shapes and our own Canvas::load_shapes function.
        if not self.is_shape_restorable:
            return
        if self.undo_labels:
            self.undo_labels.pop()  # label of the operation being undone
        self.shapes_backups.pop()  # latest
        if self.relations_backups:
            self.relations_backups.pop()

        # The application will eventually call Canvas.load_shapes which will
        # push this right back onto the stack.
        shapes_backup = self.shapes_backups.pop()
        relations_backup = (
            self.relations_backups.pop()
            if self.relations_backups
            else copy.deepcopy(self.relations)
        )
        restored_label = self.undo_labels.pop() if self.undo_labels else None
        self._pending_undo_label = restored_label
        self.shapes = shapes_backup
        self.relations = relations_backup
        self.selected_relation = None
        self.selected_shapes = []
        self._selected_group_id = None
        self._hovered_group_id = None
        for shape in self.shapes:
            shape.selected = False
        self.update()

    def enterEvent(self, _):
        """Mouse enter event"""
        self.override_cursor(self._cursor)

    def leaveEvent(self, _):
        """Mouse leave event"""
        self._clear_space_pan_state()
        self.store_moving_shape()
        self.un_highlight()
        self._hovered_group_id = None
        self.restore_cursor()
        self.mouse_position_changed.emit(-1.0, -1.0)
        self.shape_hover_changed.emit()

    def focusOutEvent(self, _):
        """Window out of focus event"""
        self._relation_press_active = False
        if self._rotation_drag_shape is not None:
            self._finish_rotation_handle_drag()
        self._clear_space_pan_state()
        self._right_pan_start = None
        self._right_pan_prev_point = None
        self._right_panning = False
        self.restore_cursor()

    def is_visible(self, shape):
        """Check if a shape is visible"""
        return self.visible.get(shape, True)

    def _shape_hit_candidates(self, point):
        """Return shapes under a point in interaction priority order."""
        return canvas_geometry.shape_hit_candidates(
            self.shapes,
            point,
            epsilon=self.epsilon,
            scale=self.scale,
            is_visible=self.is_visible,
        )

    def drawing(self):
        """Check if user is drawing (mode==CREATE)"""
        return self.mode == self.CREATE

    def editing(self):
        """Check if user is editing (mode==EDIT)"""
        return self.mode == self.EDIT

    @staticmethod
    def _compute_magic_wand_distance(
        image: np.ndarray, seed: tuple, luminance_weight: float
    ) -> np.ndarray:
        """Return weighted perceptual color distances from a seed pixel."""
        return canvas_mask.compute_magic_wand_distance(
            image, seed, luminance_weight
        )

    @staticmethod
    def _connected_magic_wand_mask(
        distance: np.ndarray, seed: tuple, threshold: int
    ) -> np.ndarray:
        """Return the seed-connected component within a color distance."""
        return canvas_mask.connected_magic_wand_mask(
            distance, seed, threshold
        )

    @classmethod
    def _compute_magic_wand_mask(
        cls,
        image: np.ndarray,
        seed: tuple,
        threshold: int,
        luminance_weight: float = 0.5,
    ) -> np.ndarray:
        """Return a perceptually similar connected region around a seed."""
        return canvas_mask.compute_magic_wand_mask(
            image, seed, threshold, luminance_weight
        )

    @staticmethod
    def _polylines_to_painter_path(polylines: list) -> QtGui.QPainterPath:
        """Convert mask contour polylines to a closed painter path."""
        return canvas_mask.polylines_to_painter_path(polylines)

    def _magic_wand_image(self) -> np.ndarray:
        """Return a cached contiguous RGB view of the current pixmap."""
        return self._magic_wand_tool.image()

    def _update_magic_wand_preview(self, threshold: int) -> None:
        """Recompute and display the selected region at a new threshold."""
        self._magic_wand_tool.update_preview(threshold)

    def _start_magic_wand(
        self, pos: QtCore.QPointF, anchor: QtCore.QPointF
    ) -> bool:
        """Start a thresholded flood selection at an image position."""
        return self._magic_wand_tool.start(pos, anchor)

    def _drag_magic_wand(self, anchor: QtCore.QPointF) -> None:
        """Update tolerance from the distance to the press position."""
        self._magic_wand_tool.drag(anchor)

    def _clear_magic_wand_preview(self) -> None:
        """Clear an in-progress magic wand selection."""
        self._magic_wand_tool.clear_preview()

    def _finish_magic_wand(self) -> bool:
        """Convert the current magic wand mask to a polygon shape."""
        return self._magic_wand_tool.finish()

    def set_magic_wand_mode(self, enabled: bool) -> None:
        """Enable or disable thresholded flood selection mode."""
        self._magic_wand_tool.set_enabled(enabled)

    _magic_wand_active = _tool_property(
        "_magic_wand_tool", "_magic_wand_active"
    )
    _magic_wand_source = _tool_property(
        "_magic_wand_tool", "_magic_wand_source"
    )
    _magic_wand_distance = _tool_property(
        "_magic_wand_tool", "_magic_wand_distance"
    )
    _magic_wand_seed = _tool_property(
        "_magic_wand_tool", "_magic_wand_seed"
    )
    _magic_wand_anchor = _tool_property(
        "_magic_wand_tool", "_magic_wand_anchor"
    )
    _magic_wand_threshold = _tool_property(
        "_magic_wand_tool", "_magic_wand_threshold"
    )
    _magic_wand_mask = _tool_property(
        "_magic_wand_tool", "_magic_wand_mask"
    )
    _magic_wand_path = _tool_property(
        "_magic_wand_tool", "_magic_wand_path"
    )

    _brush_target_shape = _tool_property(
        "_brush_tool", "_brush_target_shape"
    )
    _brush_original_shape = _tool_property(
        "_brush_tool", "_brush_original_shape"
    )
    _prev_brush_pos = _tool_property(
        "_brush_tool", "_prev_brush_pos"
    )
    _brush_overlay_cache = _tool_property(
        "_brush_tool", "_brush_overlay_cache"
    )
    _brush_modified = _tool_property("_brush_tool", "_brush_modified")
    _brush_undo_stack = _tool_property(
        "_brush_tool", "_brush_undo_stack"
    )
    _brush_redo_stack = _tool_property(
        "_brush_tool", "_brush_redo_stack"
    )
    _brush_baseline_mask = _tool_property(
        "_brush_tool", "_brush_baseline_mask"
    )
    _brush_stroke_dirty = _tool_property(
        "_brush_tool", "_brush_stroke_dirty"
    )
    _brush_press_pos = _tool_property(
        "_brush_tool", "_brush_press_pos"
    )
    _brush_press_view = _tool_property(
        "_brush_tool", "_brush_press_view"
    )
    _brush_dragging = _tool_property(
        "_brush_tool", "_brush_dragging"
    )
    _brush_punch_mask = _tool_property(
        "_brush_tool", "_brush_punch_mask"
    )
    _brush_punch_path = _tool_property(
        "_brush_tool", "_brush_punch_path"
    )
    _brush_punch_active = _tool_property(
        "_brush_tool", "_brush_punch_active"
    )
    _brush_punch_tolerance = _tool_property(
        "_brush_tool", "_brush_punch_tolerance"
    )
    _brush_hole_ring = _tool_property(
        "_brush_tool", "_brush_hole_ring"
    )
    _brush_hole_label = _tool_property(
        "_brush_tool", "_brush_hole_label"
    )
    _brush_hole_point = _tool_property(
        "_brush_tool", "_brush_hole_point"
    )
    _brush_swallow_press = _tool_property(
        "_brush_tool", "_brush_swallow_press"
    )
    _brush_max_undo_steps = _tool_property(
        "_brush_tool", "_brush_max_undo_steps"
    )
    _brush_max_undo_bytes = _tool_property(
        "_brush_tool", "_brush_max_undo_bytes"
    )

    # ------------------------------------------------------------------ #
    # Brush edit mode
    #
    # Refine a single selected shape by painting (add) or Ctrl+painting
    # (erase) onto a rasterized mask, resize the brush with the mouse
    # wheel, then convert the mask back into a simplified polygon on exit.
    # ------------------------------------------------------------------ #

    @staticmethod
    def _polygon_to_mask(
        points_xy: list, shape_hw: tuple, holes_xy: list | None = None
    ) -> np.ndarray:
        """Rasterize an outer ring and its interior rings into a mask."""
        return canvas_mask.polygon_to_mask(points_xy, shape_hw, holes_xy)

    @staticmethod
    def _mask_components(mask: np.ndarray) -> list:
        """Return foreground components with their hole contours."""
        return canvas_mask.mask_components(mask)

    @staticmethod
    def _mask_to_polylines(
        mask: np.ndarray, include_holes: bool = False
    ) -> list:
        """Extract a mask's contours as polylines."""
        return canvas_mask.mask_to_polylines(mask, include_holes)

    @staticmethod
    def _apply_brush_to_mask(
        mask: np.ndarray,
        x: float,
        y: float,
        radius: int,
        add: bool = True,
    ) -> np.ndarray:
        """Stamp a filled circle onto a mask in place."""
        return canvas_mask.apply_brush_to_mask(mask, x, y, radius, add)

    @staticmethod
    def _simplify_contour(cnt: np.ndarray, epsilon_px: float) -> list:
        """Simplify a contour with the Ramer-Douglas-Peucker algorithm."""
        return canvas_mask.simplify_contour(cnt, epsilon_px)

    @staticmethod
    def _shape_to_brush_mask(shape: Shape, height: int, width: int):
        """Rasterize a supported shape's current geometry into a mask."""
        return canvas_mask.shape_to_brush_mask(shape, height, width)

    def _apply_component_to_shape(self, shape, component, epsilon) -> None:
        """Write one mask component (outer + holes) into ``shape``."""
        return canvas_mask.apply_component_to_shape(
            shape, component, epsilon
        )

    def _update_shape_points_from_mask(
        self,
        shape: Shape,
        simplify_epsilon_px: float | None = None,
        prune_mask: bool = True,
    ) -> bool:
        """Rewrite ``shape.points``/``shape.holes`` from its mask."""
        epsilon = (
            self.brush_simplify_epsilon_px
            if simplify_epsilon_px is None
            else max(0.0, float(simplify_epsilon_px))
        )
        if not canvas_mask.update_shape_points_from_mask(
            shape, epsilon, prune_mask=prune_mask
        ):
            return False
        self._bump_brush_version(shape)
        return True

    def _ensure_brush_mask(self, shape: Shape) -> None:
        return self._brush_tool._ensure_brush_mask(shape)

    def _commit_brush_geometry(self, shape: Shape) -> tuple[bool, list]:
        return self._brush_tool._commit_brush_geometry(shape)

    def _invalidate_brush_cache(self, shape: Shape) -> None:
        return self._brush_tool._invalidate_brush_cache(shape)

    def _bump_brush_version(self, shape: Shape) -> None:
        return self._brush_tool._bump_brush_version(shape)

    def _get_brush_render_data(self, shape: Shape) -> QtGui.QPainterPath | None:
        return self._brush_tool._get_brush_render_data(shape)

    def _restore_brush_original_geometry(self, shape: Shape) -> None:
        return self._brush_tool._restore_brush_original_geometry(shape)

    def _brush_shape_allowed(self, shape) -> bool:
        return self._brush_tool._brush_shape_allowed(shape)

    def _begin_brush_target(self, shape: Shape) -> None:
        return self._brush_tool._begin_brush_target(shape)

    def _select_brush_target(self, shape: Shape) -> None:
        return self._brush_tool._select_brush_target(shape)

    def _finalize_brush_target(self, target, cancel=False):
        return self._brush_tool._finalize_brush_target(target, cancel)

    def _flush_brush_target(self, keep_target=True) -> None:
        return self._brush_tool._flush_brush_target(keep_target)

    def _leave_brush_mode(self, cancel: bool) -> None:
        return self._brush_tool._leave_brush_mode(cancel)

    def cancel_brush_mode(self) -> None:
        return self._brush_tool.cancel_brush_mode()

    def set_brush_radius(self, value: int) -> None:
        """Set the brush radius in image pixels and notify the top bar."""
        radius = int(max(1, min(200, int(value))))
        if radius == self.brush_radius:
            return
        self.brush_radius = radius
        self.brush_radius_changed.emit(radius)
        self.update()

    def set_brush_mode(self, enabled: bool, allow_pending: bool=False) -> None:
        return self._brush_tool.set_brush_mode(enabled, allow_pending)

    @staticmethod
    def _point_in_ring(point: QtCore.QPointF, ring) -> bool:
        return BrushEditTool._point_in_ring(point, ring)

    def _mask_hole_ring(self, mask: np.ndarray, pos: QtCore.QPointF):
        return self._brush_tool._mask_hole_ring(mask, pos)

    def _brush_material_at(self, pos: QtCore.QPointF):
        return self._brush_tool._brush_material_at(pos)

    def _brush_hole_at(self, pos: QtCore.QPointF):
        return self._brush_tool._brush_hole_at(pos)

    def _find_hole_ring(self, shape, point: QtCore.QPointF):
        return self._brush_tool._find_hole_ring(shape, point)

    def _push_brush_undo_state(self) -> None:
        return self._brush_tool._push_brush_undo_state()

    def brush_can_undo(self) -> bool:
        return self._brush_tool.brush_can_undo()

    def brush_can_redo(self) -> bool:
        return self._brush_tool.brush_can_redo()

    def _restore_brush_mask(self, mask: np.ndarray) -> None:
        return self._brush_tool._restore_brush_mask(mask)

    def brush_undo(self) -> None:
        return self._brush_tool.brush_undo()

    def brush_redo(self) -> None:
        return self._brush_tool.brush_redo()

    def _clear_brush_punch(self) -> None:
        return self._brush_tool._clear_brush_punch()

    def _start_brush_punch(self, pos: QtCore.QPointF) -> bool:
        return self._brush_tool._start_brush_punch(pos)

    def _commit_brush_punch(self) -> bool:
        return self._brush_tool._commit_brush_punch()

    def _begin_hole_click(self, owner, ring, pos, ev) -> None:
        return self._brush_tool._begin_hole_click(owner, ring, pos, ev)

    def _clear_brush_hole_click(self) -> None:
        return self._brush_tool._clear_brush_hole_click()

    def _brush_mouse_press(self, ev, pos: QtCore.QPointF) -> bool:
        return self._brush_tool._brush_mouse_press(ev, pos)

    def _brush_mouse_move(self, ev, pos: QtCore.QPointF) -> bool:
        return self._brush_tool._brush_mouse_move(ev, pos)

    def _brush_mouse_release(self, ev) -> bool:
        return self._brush_tool._brush_mouse_release(ev)

    def _brush_key_press(self, ev) -> bool:
        return self._brush_tool._brush_key_press(ev)

    def _brush_drawing_can_close(self, pos: QtCore.QPointF) -> bool:
        """Return whether a freehand polygon stroke reaches its start."""
        if self.current is None or len(self.current) < 3:
            return False
        start = self.current[0]
        threshold = self.epsilon / self.scale
        return self.close_enough(pos, start) or (
            utils.distance_to_line(start, [self.current[-1], pos]) < threshold
        )

    def _paint_brush_overlays(self, p: QtGui.QPainter) -> None:
        return self._brush_tool._paint_brush_overlays(p)

    def _paint_brush_cursor(self, p: QtGui.QPainter) -> None:
        return self._brush_tool._paint_brush_cursor(p)

    def _paint_magic_wand_overlay(self, p: QtGui.QPainter) -> None:
        """Draw the live magic wand selection above the image."""
        self._magic_wand_tool.paint_overlay(p)

    def _paint_rotation_handles(self, p):
        for shape in self._rotation_handle_shapes():
            self._paint_rotation_handle(p, shape)

    def _paint_rotation_handle(self, p, shape):
        geometry = self._rotation_handle_geometry(shape)
        if geometry is None:
            return
        _, handle, _ = geometry
        scale = max(self.scale, 1e-6)
        vertex_radius = Shape.point_size / (2.0 * scale)
        vertex_pen_width = float(shape.line_width) / scale
        radius = vertex_radius + vertex_pen_width / 2.0
        hovered = shape in (self.h_rotation_shape, self._rotation_drag_shape)
        ring_width = (vertex_pen_width / 2.0) * (2.2 if hovered else 1.0)
        inner_radius = max(0.5 / scale, radius - ring_width)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 255))
        p.drawEllipse(handle, radius, radius)
        p.setBrush(QtGui.QColor(255, 255, 255, 255))
        p.drawEllipse(handle, inner_radius, inner_radius)

    def set_auto_labeling(self, value=True):
        """Set auto labeling mode"""
        self.is_auto_labeling = value
        if self.auto_labeling_mode is None:
            self.auto_labeling_mode = AutoLabelingMode.NONE
            self.parent.toggle_draw_mode(
                True, "rectangle", disable_auto_labeling=True
            )

    def get_mode(self):
        """Get current mode"""
        if (
            self.is_auto_labeling
            and self.auto_labeling_mode != AutoLabelingMode.NONE
        ):
            return self.tr("Auto Labeling")
        if self.mode == self.CREATE:
            if self.is_magic_wand_mode:
                return self.tr("Magic Wand")
            return self.tr("Drawing")
        elif self.mode == self.EDIT:
            if self.is_brush_mode:
                return self.tr("Edit Brush")
            return self.tr("Editing")
        else:
            return self.tr("Unknown")

    def set_read_only(self, enabled):
        """Enable or disable annotation editing on the canvas.

        Read-only keeps panning, zooming and selection (so objects can still be
        inspected) while every gesture and helper that would modify a shape
        returns early.  It is the canvas-level half of browse mode; the login
        gate lives in :class:`LabelingWidget`.
        """
        self._read_only = bool(enabled)
        if self._read_only:
            self.is_move_editing = False
            self.rotating_shape = False
            self._rotation_drag_shape = None
            self._vertex_erasing = False
            self.cancel_drawing()
            self.set_editing(True)
        self.update()

    def is_read_only(self):
        return self._read_only

    def set_editing(self, value=True):
        """Set editing mode. Editing is set to False, user is drawing"""
        self.mode = self.EDIT if value else self.CREATE
        if value:
            self.cancel_drawing()
        if not value:  # Create
            if self._rotation_drag_shape is not None:
                self._finish_rotation_handle_drag()
            self.un_highlight()
            self.deselect_shape()
            self.is_move_editing = False
            self.shape_hover_changed.emit()

    def un_highlight(self):
        """Unhighlight shape/vertex/edge"""
        if self.h_shape:
            self.h_shape.highlight_clear()
            self.update()
        self.prev_h_shape = self.h_shape
        self.prev_h_vertex = self.h_vertex
        self.prev_h_edge = self.h_edge
        self.prev_h_cuboid_face = self.h_cuboid_face
        self.prev_h_rotation_shape = self.h_rotation_shape
        self.h_shape = self.h_vertex = self.h_edge = self.h_cuboid_face = None
        self.h_rotation_shape = None

    def selected_vertex(self):
        """Check if selected a vertex"""
        return self.h_vertex is not None

    def selected_edge(self):
        """Check if selected an edge"""
        return self.h_edge is not None

    def selected_cuboid_face(self):
        return self.h_cuboid_face is not None

    def can_erase_selected_vertices(self):
        if not self.editing() or len(self.selected_shapes) != 1:
            return False
        shape = self.selected_shapes[0]
        return not shape.locked and shape.shape_type in [
            "polygon",
            "linestrip",
        ]

    def _vertex_eraser_cursor(self):
        if self._vertex_eraser_cursor_cache is None:
            pixmap = QtGui.QPixmap(":/images/images/eraser.svg")
            if pixmap.isNull():
                return CURSOR_POINT
            self._vertex_eraser_cursor_cache = QtGui.QCursor(
                pixmap.scaled(
                    24,
                    24,
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                    QtCore.Qt.TransformationMode.SmoothTransformation,
                ),
                3,
                20,
            )
        return self._vertex_eraser_cursor_cache

    def _set_vertex_eraser_tooltip(self):
        if not self.can_erase_selected_vertices():
            return
        tooltip = self.tr("Click & drag to erase points of shape '%s'") % (
            self.selected_shapes[0].label
        )
        self.setToolTip(tooltip)
        self.setStatusTip(tooltip)

    @staticmethod
    def _minimum_points_for_shape(shape):
        if shape.shape_type == "polygon":
            return 3
        if shape.shape_type == "linestrip":
            return 2
        return 0

    def erase_selected_vertex_at(self, pos):
        if not self.can_erase_selected_vertices():
            return False
        shape = self.selected_shapes[0]
        index = shape.nearest_vertex(pos, self.epsilon / self.scale)
        if index is None:
            return False

        shape.remove_point(index)
        shape.highlight_clear()
        self.h_shape = shape
        self.h_vertex = None
        self.prev_h_vertex = None
        if len(shape.points) < self._minimum_points_for_shape(shape):
            if shape in self.shapes:
                self.shapes.remove(shape)
            self.selected_shapes = []
            self.h_shape = None
            self.h_edge = None
            self.moving_shape = False
            self.store_shapes(label=self.tr("Delete object"))
            self.shapes_deleted.emit([shape])
        else:
            self.moving_shape = True
        self.update()
        return True

    @staticmethod
    def _snap_line_pos(anchor, pos):
        """Snap line endpoint to horizontal or vertical direction."""
        return canvas_geometry.snap_line_pos(anchor, pos)

    def _should_trigger_auto_decode(self, pos):
        """Check if mouse movement exceeds threshold to trigger auto decode"""
        if not self.auto_decode_tracklet:
            return True

        last_point = self.auto_decode_tracklet[-1]["data"]
        distance = (
            (pos.x() - last_point[0]) ** 2 + (pos.y() - last_point[1]) ** 2
        ) ** 0.5
        return distance >= AUTO_DECODE_MOVE_THRESHOLD

    def _has_valid_pixmap(self):
        return (
            self.pixmap
            and not self.pixmap.isNull()
            and self.pixmap.width()
            and self.pixmap.height()
        )

    def _clear_space_pan_state(self):
        self._space_pressed = False
        self._space_panning = False
        self._space_pan_prev_point = None
        self._space_pan_suppress_until_release = False
        self._pan_button = QtCore.Qt.MouseButton.LeftButton

    def _restore_space_pan_cursor(self):
        if self._space_pressed:
            self.override_cursor(CURSOR_GRAB)
        elif self.drawing():
            self.override_cursor(CURSOR_DRAW)
        else:
            self.override_cursor(CURSOR_DEFAULT)

    def _is_pan_gesture(self, ev):
        return ev.button() == QtCore.Qt.MouseButton.MiddleButton or (
            self.drawing()
            and ev.button() == QtCore.Qt.MouseButton.LeftButton
            and bool(ev.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier)
        )

    def _start_space_pan(self, point, button=QtCore.Qt.MouseButton.LeftButton):
        if not self._has_valid_pixmap():
            return False
        self._pan_button = button
        self._space_panning = True
        self._space_pan_suppress_until_release = True
        self._space_pan_prev_point = point
        self._clear_space_pan_hover_state()
        self.override_cursor(CURSOR_MOVE)
        return True

    def _left_button_pressed(self, ev):
        return bool(QtCore.Qt.MouseButton.LeftButton & ev.buttons())

    def _clear_space_pan_hover_state(self):
        had_hover = any(
            item is not None
            for item in (
                self.h_shape,
                self.h_vertex,
                self.h_edge,
                self.h_cuboid_face,
                self.h_rotation_shape,
            )
        )
        self.un_highlight()
        self.h_shape_is_selected = False
        self.vertex_selected.emit(False)
        if had_hover:
            self.shape_hover_changed.emit()

    @staticmethod
    def _rotation_shape_center(shape):
        return QtCore.QPointF(
            (shape.points[0].x() + shape.points[2].x()) / 2.0,
            (shape.points[0].y() + shape.points[2].y()) / 2.0,
        )

    def _rotation_handle_geometry(self, shape):
        if (
            shape is None
            or shape.shape_type != "rotation"
            or len(shape.points) != 4
        ):
            return None
        p0, p1 = shape.points[0], shape.points[1]
        dx = p1.x() - p0.x()
        dy = p1.y() - p0.y()
        edge_length = math.hypot(dx, dy)
        if edge_length < 1e-6:
            return None
        edge_mid = QtCore.QPointF(
            (p0.x() + p1.x()) / 2.0,
            (p0.y() + p1.y()) / 2.0,
        )
        normal_x = dy / edge_length
        normal_y = -dx / edge_length
        distance = ROTATION_HANDLE_DISTANCE / max(self.scale, 1e-6)
        handle = QtCore.QPointF(
            edge_mid.x() + normal_x * distance,
            edge_mid.y() + normal_y * distance,
        )
        return edge_mid, handle, self._rotation_shape_center(shape)

    def _rotation_handle_shapes(self):
        candidates = []
        for shape in self.selected_shapes:
            if shape not in candidates:
                candidates.append(shape)
        for shape in (self.h_shape, self.h_rotation_shape):
            if shape is not None and shape not in candidates:
                candidates.append(shape)
        return sorted(
            [
                shape
                for shape in candidates
                if shape in self.shapes
                and not shape.locked
                and shape.visible
                and self.is_visible(shape)
                and shape.shape_type == "rotation"
                and len(shape.points) == 4
            ],
            key=lambda shape: self.shapes.index(shape),
            reverse=True,
        )

    def _rotation_handle_shape_at(self, pos):
        hit_radius = ROTATION_HANDLE_HIT_RADIUS / max(self.scale, 1e-6)
        for shape in self._rotation_handle_shapes():
            geometry = self._rotation_handle_geometry(shape)
            if geometry is None:
                continue
            edge_mid, handle, _ = geometry
            if utils.distance(handle - pos) <= hit_radius:
                return shape
            if utils.distance_to_line(pos, [edge_mid, handle]) <= hit_radius:
                return shape
        return None

    def _set_rotation_handle_hover(self, shape):
        if self.h_shape is not None:
            self.h_shape.highlight_clear()
        self.prev_h_vertex = self.h_vertex
        self.h_vertex = None
        self.prev_h_shape = self.h_shape = shape
        self.prev_h_edge = self.h_edge
        self.h_edge = None
        self.prev_h_cuboid_face = self.h_cuboid_face
        self.h_cuboid_face = None
        self.prev_h_rotation_shape = self.h_rotation_shape
        self.h_rotation_shape = shape
        self.override_cursor(CURSOR_POINT)
        self.setToolTip(
            self.tr("Click or drag to rotate shape '%s'") % shape.label
        )
        self.setStatusTip(self.toolTip())
        self.update()

    def _rotation_mouse_angle(self, shape, pos):
        if shape is None or len(shape.points) != 4:
            return None
        center = self._rotation_shape_center(shape)
        return math.atan2(pos.y() - center.y(), pos.x() - center.x())

    @staticmethod
    def _snap_rotation_angle(angle):
        step = math.radians(ROTATION_HANDLE_SNAP_DEGREES)
        return round(angle / step) * step

    def _start_rotation_handle_drag(
        self, shape, pos, multiple_selection_mode, modifiers
    ):
        self.set_hiding()
        if shape not in self.selected_shapes:
            if multiple_selection_mode:
                self.selection_changed.emit(self.selected_shapes + [shape])
            else:
                self.selection_changed.emit([shape])
            self.h_shape_is_selected = False
        else:
            self.h_shape_is_selected = True
        self.h_shape = shape
        self.h_rotation_shape = shape
        self.h_vertex = None
        self.h_edge = None
        self.h_cuboid_face = None
        angle = self._rotation_mouse_angle(shape, pos)
        if angle is None:
            return
        if modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier:
            angle = self._snap_rotation_angle(angle)
        self._rotation_drag_shape = shape
        self._rotation_drag_prev_angle = angle
        self.prev_point = pos
        self.calculate_offsets(pos)
        self.override_cursor(CURSOR_MOVE)
        self.grabMouse()

    def _update_rotation_handle_drag(self, pos, modifiers):
        if self._read_only:
            return
        shape = self._rotation_drag_shape
        if shape is None or shape.locked:
            return
        angle = self._rotation_mouse_angle(shape, pos)
        if angle is None or self._rotation_drag_prev_angle is None:
            return
        if modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier:
            angle = self._snap_rotation_angle(angle)
        theta = self._rotation_drag_prev_angle - angle
        if abs(theta) < 1e-9:
            self.update()
            return
        if self.bounded_rotate_shapes(0, shape, theta):
            self._rotation_drag_prev_angle = angle
            self.rotating_shape = True
            self.h_shape = shape
            self.h_rotation_shape = shape
            self.repaint()

    def _store_rotated_shape(self, shape):
        if shape is None or shape not in self.shapes:
            return
        index = self.shapes.index(shape)
        if (
            self.shapes_backups
            and index < len(self.shapes_backups[-1])
            and self.shapes_backups[-1][index].points
            != self.shapes[index].points
        ):
            self.store_shapes(label=self.tr("Rotate object"))
            self.shape_rotated.emit()

    def _finish_rotation_handle_drag(self):
        shape = self._rotation_drag_shape
        self._rotation_drag_shape = None
        self._rotation_drag_prev_angle = None
        if QtWidgets.QWidget.mouseGrabber() is self:
            self.releaseMouse()
        if self.rotating_shape:
            self._store_rotated_shape(shape)
            self.rotating_shape = False
        self.override_cursor(CURSOR_POINT)
        self.update()

    def _constrain_rectangle_pos(self, pos, modifiers):
        if not modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier:
            return pos
        anchor = self.current[0]
        dx, dy = pos.x() - anchor.x(), pos.y() - anchor.y()
        side = max(abs(dx), abs(dy))
        if not self.out_off_pixmap(anchor):
            side = min(
                side,
                self.pixmap.width() - anchor.x() if dx >= 0 else anchor.x(),
                self.pixmap.height() - anchor.y() if dy >= 0 else anchor.y(),
            )
        return anchor + QtCore.QPointF(
            math.copysign(side, dx), math.copysign(side, dy)
        )

    def _sync_drawing_line(self, pos, modifiers):
        if not self.drawing() or not self.current:
            return
        if self.out_off_pixmap(pos) and self.create_mode not in [
            "polygon",
            "line",
            "linestrip",
            "rectangle",
            "rotation",
            "quadrilateral",
            "cuboid",
        ]:
            pos = self.intersection_point(self.current[-1], pos)
        elif (
            self.snapping
            and len(self.current) > 1
            and self.create_mode == "polygon"
            and self.close_enough(pos, self.current[0])
        ):
            pos = self.current[0]
        elif (
            self.create_mode == "rotation"
            and len(self.current) > 0
            and self.close_enough(pos, self.current[0])
        ):
            pos = self.current[0]
        elif (
            self.create_mode == "quadrilateral"
            and len(self.current) >= 3
            and self.close_enough(pos, self.current[0])
        ):
            pos = self.current[0]
        if (
            self.create_mode in ["line", "linestrip"]
            and modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier
        ):
            pos = self._snap_line_pos(self.current[-1], pos)
        if self.create_mode in ["polygon", "linestrip", "quadrilateral"]:
            self.line[0] = self.current[-1]
            self.line[1] = pos
        elif self.create_mode == "rectangle":
            pos = self._constrain_rectangle_pos(pos, modifiers)
            self.line.points = [self.current[0], pos]
            self.line.close()
        elif self.create_mode == "rotation":
            self.line[1] = self._constrain_rectangle_pos(pos, modifiers)
        elif self.create_mode == "circle":
            self.line.points = [self.current[0], pos]
            self.line.shape_type = "circle"
        elif self.create_mode == "line":
            self.line.points = [self.current[0], pos]
            self.line.close()
        elif self.create_mode == "cuboid":
            self.line.points = [self.current[0], pos]
            self.line.close()

    def _update_space_pan(self, point):
        if not self._space_panning:
            return False
        if not self._has_valid_pixmap():
            self._space_panning = False
            self._space_pan_prev_point = None
            self._space_pan_suppress_until_release = False
            return False
        if self._space_pan_prev_point is None:
            self._space_pan_prev_point = point
            return True

        delta = point - self._space_pan_prev_point
        self._space_pan_prev_point = point
        self.override_cursor(CURSOR_MOVE)
        self.pan_request.emit(delta)
        return True

    # QT Overload
    def mouseMoveEvent(self, ev):  # noqa: C901
        """Update line with last point and current coordinates"""
        if self.is_loading:
            return
        if self._relation_press_active:
            ev.accept()
            return
        if self._right_pan_start is not None:
            if ev.buttons() & QtCore.Qt.MouseButton.RightButton:
                point = ev.globalPosition()
                if not self._right_panning:
                    distance = (
                        point - self._right_pan_start
                    ).manhattanLength()
                    if distance < QtWidgets.QApplication.startDragDistance():
                        ev.accept()
                        return
                    self._right_panning = True
                    self._clear_space_pan_hover_state()
                self.override_cursor(CURSOR_MOVE)
                self.pan_request.emit(point - self._right_pan_prev_point)
                self._right_pan_prev_point = point
                ev.accept()
                return
            self._right_pan_start = None
            self._right_pan_prev_point = None
            self._right_panning = False
        try:
            pos = self.transform_pos(ev.position())
        except AttributeError:
            return
        self.mouse_position_changed.emit(pos.x(), pos.y())

        if self._space_panning:
            if ev.buttons() & self._pan_button:
                self._update_space_pan(ev.globalPosition())
                ev.accept()
                return
            self._space_panning = False
            self._space_pan_prev_point = None
            self._space_pan_suppress_until_release = False
        if self._space_pan_suppress_until_release:
            if ev.buttons() & self._pan_button:
                ev.accept()
                return
            self._space_pan_suppress_until_release = False
        if self._space_pressed:
            self.override_cursor(CURSOR_GRAB)
            ev.accept()
            return

        if self.is_brush_mode and self.editing():
            self._brush_mouse_move(ev, pos)
            return

        if self.is_magic_wand_mode and self.drawing():
            self.prev_move_point = pos
            self.override_cursor(CURSOR_DRAW)
            if self._magic_wand_active and self._left_button_pressed(ev):
                self._drag_magic_wand(ev.position())
            self.repaint()
            return

        if (
            self.editing()
            and ev.modifiers() == QtCore.Qt.KeyboardModifier.AltModifier
            and self.can_erase_selected_vertices()
        ):
            self.override_cursor(self._vertex_eraser_cursor())
            self._set_vertex_eraser_tooltip()
            if QtCore.Qt.MouseButton.LeftButton & ev.buttons():
                self._vertex_erasing = True
                self.erase_selected_vertex_at(pos)
                self.repaint()
            ev.accept()
            return

        prev_hover_shape = self.h_shape
        self.prev_move_point = pos
        self.repaint()

        # Handle auto decode mode
        if (
            self.auto_decode_mode
            and self.is_auto_labeling
            and self.auto_decode_tracklet
        ):
            if self._should_trigger_auto_decode(pos):
                self.last_mouse_pos = pos
                if not self.auto_decode_timer.isActive():
                    self.auto_decode_timer.start(AUTO_DECODE_DELAY_MS)

        # Polygon drawing.
        if self.drawing():
            line_color = utils.hex_to_rgb(self.cross_line_color)
            self.line.line_color = QtGui.QColor(*line_color)
            self.line.shape_type = self.create_mode
            if self.create_mode == "cuboid":
                self.line.shape_type = "rectangle"

            if not self.current:
                self.override_cursor(CURSOR_DRAW)
                return

            if self.create_mode in ["rectangle", "rotation"]:
                pos = self._constrain_rectangle_pos(pos, ev.modifiers())
            if self.create_mode in ["rectangle", "rotation", "cuboid"]:
                shape_width = int(abs(self.current[0].x() - pos.x()))
                shape_height = int(abs(self.current[0].y() - pos.y()))
                self.show_shape.emit(shape_height, shape_width, pos)

            color = QtGui.QColor(0, 0, 255)
            if self.out_off_pixmap(pos) and self.create_mode not in [
                "polygon",
                "line",
                "linestrip",
                "rectangle",
                "rotation",
                "quadrilateral",
                "cuboid",
            ]:
                pos = self.intersection_point(self.current[-1], pos)
            elif (
                self.snapping
                and len(self.current) > 1
                and self.create_mode == "polygon"
                and self.close_enough(pos, self.current[0])
            ):
                # Attract line to starting point and
                # colorise to alert the user.
                pos = self.current[0]
                self.override_cursor(CURSOR_POINT)
                self.current.highlight_vertex(0, Shape.NEAR_VERTEX)
            elif (
                self.create_mode == "rotation"
                and len(self.current) > 0
                and self.close_enough(pos, self.current[0])
            ):
                pos = self.current[0]
                color = self.current.line_color
                self.override_cursor(CURSOR_POINT)
                self.current.highlight_vertex(0, Shape.NEAR_VERTEX)
            elif (
                self.create_mode == "quadrilateral"
                and len(self.current) >= 3
                and self.close_enough(pos, self.current[0])
            ):
                pos = self.current[0]
                self.override_cursor(CURSOR_POINT)
                self.current.highlight_vertex(0, Shape.NEAR_VERTEX)
            else:
                self.override_cursor(CURSOR_DRAW)
            if (
                self.create_mode in ["line", "linestrip"]
                and ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier
            ):
                pos = self._snap_line_pos(self.current[-1], pos)
            if self.create_mode in ["line", "linestrip"]:
                self.show_line_length.emit(
                    utils.distance(pos - self.current[-1]), pos
                )
            if self.create_mode in ["polygon", "linestrip", "quadrilateral"]:
                self.line[0] = self.current[-1]
                self.line[1] = pos
            elif self.create_mode == "rectangle":
                self.line.points = [self.current[0], pos]
                self.line.close()
            elif self.create_mode == "rotation":
                self.line[1] = pos
                self.line.line_color = color
            elif self.create_mode == "circle":
                self.line.points = [self.current[0], pos]
                self.line.shape_type = "circle"
                self.show_circle_radius.emit(
                    utils.distance(pos - self.current[0]), pos
                )
            elif self.create_mode == "line":
                self.line.points = [self.current[0], pos]
                self.line.close()
            elif self.create_mode == "point":
                self.line.points = [self.current[0]]
                self.line.close()
            elif self.create_mode == "cuboid":
                self.line.points = [self.current[0], pos]
                self.line.close()
            if self._brush_drawing and self.create_mode == "polygon":
                if self.snapping and self._brush_drawing_can_close(pos):
                    self.current.highlight_clear()
                    self.finalise()
                    return
                point_dist = utils.distance(pos - self.current[-1])
                if point_dist * self.scale >= self.brush_point_distance:
                    self.current.add_point(pos)
                    self.line[0] = self.current[-1]
            self.repaint()
            self.current.highlight_clear()
            return

        # Polygon copy moving.
        if QtCore.Qt.MouseButton.RightButton & ev.buttons():
            if self.selected_shapes_copy and self.prev_point:
                self.override_cursor(CURSOR_MOVE)
                self.bounded_move_shapes(self.selected_shapes_copy, pos)
                self.repaint()
            elif self.selected_shapes:
                self.selected_shapes_copy = [
                    s.copy() for s in self.selected_shapes
                ]
                self.repaint()
            return

        if self._rotation_drag_shape is not None:
            self.is_move_editing = False
            self._update_rotation_handle_drag(pos, ev.modifiers())
            return

        # Polygon/Vertex moving.
        if QtCore.Qt.MouseButton.LeftButton & ev.buttons():
            if self.selected_vertex():
                self.h_cuboid_face = None
                self.is_move_editing = False
                try:
                    self.bounded_move_vertex(pos)
                    self.repaint()
                    self.moving_shape = True
                except IndexError:
                    return
                if self.h_shape.shape_type == "rectangle":
                    p1 = self.h_shape[0]
                    p2 = self.h_shape[2]
                    shape_width = int(abs(p2.x() - p1.x()))
                    shape_height = int(abs(p2.y() - p1.y()))
                    self.show_shape.emit(shape_height, shape_width, pos)
                elif (
                    self.h_shape.shape_type == "cuboid"
                    and len(self.h_shape) >= 4
                ):
                    p1 = self.h_shape[0]
                    p2 = self.h_shape[2]
                    shape_width = int(abs(p2.x() - p1.x()))
                    shape_height = int(abs(p2.y() - p1.y()))
                    self.show_shape.emit(shape_height, shape_width, pos)
            elif (
                self.selected_cuboid_face()
                and self.h_shape is not None
                and self.h_shape.shape_type == "cuboid"
                and self.prev_point is not None
            ):
                self.is_move_editing = False
                offset = pos - self.prev_point
                self.move_cuboid_face_by(
                    self.h_shape, self.h_cuboid_face, offset
                )
                self.prev_point = pos
                self.repaint()
                self.moving_shape = True
                p1 = self.h_shape[0]
                p2 = self.h_shape[2]
                shape_width = int(abs(p2.x() - p1.x()))
                shape_height = int(abs(p2.y() - p1.y()))
                self.show_shape.emit(shape_height, shape_width, pos)
            elif self.selected_shapes and self.prev_point:
                self.h_cuboid_face = None
                group_shapes = self._active_group_shapes()
                if group_shapes and any(
                    shape.locked for shape in group_shapes
                ):
                    return
                self.override_cursor(CURSOR_MOVE)
                self.bounded_move_shapes(self.selected_shapes, pos)
                self.repaint()
                self.moving_shape = True
                if self.selected_shapes[-1].shape_type == "rectangle":
                    p1 = self.selected_shapes[-1][0]
                    p2 = self.selected_shapes[-1][2]
                    shape_width = int(abs(p2.x() - p1.x()))
                    shape_height = int(abs(p2.y() - p1.y()))
                    self.show_shape.emit(shape_height, shape_width, pos)
                elif (
                    self.selected_shapes[-1].shape_type == "cuboid"
                    and len(self.selected_shapes[-1]) >= 4
                ):
                    p1 = self.selected_shapes[-1][0]
                    p2 = self.selected_shapes[-1][2]
                    shape_width = int(abs(p2.x() - p1.x()))
                    shape_height = int(abs(p2.y() - p1.y()))
                    self.show_shape.emit(shape_height, shape_width, pos)
            else:
                if (
                    self.pixmap
                    and self.pixmap.width()
                    and self.pixmap.height()
                ):
                    self.override_cursor(CURSOR_MOVE)
                    delta = ev.globalPosition() - self.prev_pan_point
                    self.prev_pan_point = ev.globalPosition()
                    self.pan_request.emit(delta)
            return

        if self.editing() and self.is_move_editing:
            self.override_cursor(CURSOR_MOVE)
            if self.selected_vertex():
                self.h_cuboid_face = None
                try:
                    self.bounded_move_vertex(pos)
                    self.repaint()
                    self.moving_shape = True
                except IndexError:
                    return
                if self.h_shape.shape_type == "rectangle":
                    p1 = self.h_shape[0]
                    p2 = self.h_shape[2]
                    shape_width = int(abs(p2.x() - p1.x()))
                    shape_height = int(abs(p2.y() - p1.y()))
                    self.show_shape.emit(shape_height, shape_width, pos)
                elif (
                    self.h_shape.shape_type == "cuboid"
                    and len(self.h_shape) >= 4
                ):
                    p1 = self.h_shape[0]
                    p2 = self.h_shape[2]
                    shape_width = int(abs(p2.x() - p1.x()))
                    shape_height = int(abs(p2.y() - p1.y()))
                    self.show_shape.emit(shape_height, shape_width, pos)
            elif (
                self.selected_cuboid_face()
                and self.h_shape is not None
                and self.h_shape.shape_type == "cuboid"
                and self.prev_point is not None
            ):
                offset = pos - self.prev_point
                self.move_cuboid_face_by(
                    self.h_shape, self.h_cuboid_face, offset
                )
                self.prev_point = pos
                self.repaint()
                self.moving_shape = True
                p1 = self.h_shape[0]
                p2 = self.h_shape[2]
                shape_width = int(abs(p2.x() - p1.x()))
                shape_height = int(abs(p2.y() - p1.y()))
                self.show_shape.emit(shape_height, shape_width, pos)
            else:
                self.is_move_editing = False

            return

        self.show_shape.emit(-1, -1, pos)

        self._hovered_group_id = None

        rotation_handle_shape = self._rotation_handle_shape_at(pos)
        if rotation_handle_shape is not None:
            self._set_rotation_handle_hover(rotation_handle_shape)
            self.vertex_selected.emit(False)
            if prev_hover_shape != self.h_shape:
                self.shape_hover_changed.emit()
            return
        if self.h_rotation_shape is not None:
            self.prev_h_rotation_shape = self.h_rotation_shape
            self.h_rotation_shape = None

        # Just hovering over the canvas, 2 possibilities:
        # - Highlight shapes
        # - Highlight vertex
        # Update shape/vertex fill and tooltip value accordingly.
        # self.setToolTip(self.tr("Image"))
        for shape in self._shape_hit_candidates(pos):
            if (
                not shape.locked
                and shape.selected
                and shape.shape_type == "cuboid"
                and len(shape.points) == 8
            ):
                index = self.nearest_cuboid_control(
                    shape, pos, self.epsilon / self.scale
                )
                if index is not None:
                    if self.selected_vertex():
                        self.h_shape.highlight_clear()
                    self.prev_h_vertex = self.h_vertex
                    self.h_vertex = index
                    self.prev_h_shape = self.h_shape = shape
                    self.prev_h_edge = self.h_edge
                    self.h_edge = None
                    self.prev_h_cuboid_face = self.h_cuboid_face
                    self.h_cuboid_face = None
                    shape.highlight_vertex(index, shape.MOVE_VERTEX)
                    self.override_cursor(CURSOR_POINT)
                    if index in CUBOID_BACK_EDGE_CENTER_INDICES:
                        self.setToolTip(
                            self.tr(
                                "Click & drag to adjust cuboid depth of shape '%s'"
                            )
                            % shape.label
                        )
                    elif index in [4, 5, 6, 7]:
                        self.setToolTip(
                            self.tr(
                                "Click & drag to adjust rear edge of cuboid shape '%s'"
                            )
                            % shape.label
                        )
                    else:
                        self.setToolTip(
                            self.tr("Click & drag to move point of shape '%s'")
                            % shape.label
                        )
                    self.setStatusTip(self.toolTip())
                    self.update()
                    break
                front_path = self.cuboid_face_path(shape, CUBOID_FACE_FRONT)
                if front_path is not None and front_path.contains(pos):
                    if self.selected_vertex():
                        self.h_shape.highlight_clear()
                    self.prev_h_vertex = self.h_vertex
                    self.h_vertex = None
                    self.prev_h_shape = self.h_shape = shape
                    self.prev_h_edge = self.h_edge
                    self.h_edge = None
                    self.prev_h_cuboid_face = self.h_cuboid_face
                    self.h_cuboid_face = None
                    self.setToolTip(
                        self.tr("Click & drag to move shape '%s'")
                        % shape.label
                    )
                    self.setStatusTip(self.toolTip())
                    self.override_cursor(CURSOR_GRAB)
                    self.update()
                    break
                face_name = self.cuboid_face_hit_test(shape, pos)
                if face_name and face_name != CUBOID_FACE_FRONT:
                    if self.selected_vertex():
                        self.h_shape.highlight_clear()
                    self.prev_h_vertex = self.h_vertex
                    self.h_vertex = None
                    self.prev_h_shape = self.h_shape = shape
                    self.prev_h_edge = self.h_edge
                    self.h_edge = None
                    self.prev_h_cuboid_face = self.h_cuboid_face
                    self.h_cuboid_face = face_name
                    self.override_cursor(CURSOR_POINT)
                    self.setToolTip(
                        self.tr(
                            "Click & drag to adjust cuboid %s face of shape '%s'"
                        )
                        % (face_name, shape.label)
                    )
                    self.setStatusTip(self.toolTip())
                    self.update()
                    break
            # Look for a nearby vertex to highlight. If that fails,
            # check if we happen to be inside a shape.
            index = (
                None
                if shape.locked or not shape.selected
                else shape.nearest_vertex(pos, self.epsilon / self.scale)
            )
            index_edge = (
                None
                if shape.locked
                else shape.nearest_edge(pos, self.epsilon / self.scale)
            )
            if index is not None:
                if self.selected_vertex():
                    self.h_shape.highlight_clear()
                self.prev_h_vertex = self.h_vertex = index
                self.prev_h_shape = self.h_shape = shape
                self.prev_h_edge = self.h_edge
                self.h_edge = None
                self.prev_h_cuboid_face = self.h_cuboid_face
                self.h_cuboid_face = None
                shape.highlight_vertex(index, shape.MOVE_VERTEX)
                self.override_cursor(CURSOR_POINT)
                self.setToolTip(
                    self.tr("Click & drag to move point of shape '%s'")
                    % shape.label
                )
                self.setStatusTip(self.toolTip())
                self.update()
                break
            if (
                index_edge is not None
                and shape.selected
                and shape.can_add_point()
                and shape.shape_type != "quadrilateral"
            ):
                if self.selected_vertex():
                    self.h_shape.highlight_clear()
                self.prev_h_vertex = self.h_vertex
                self.h_vertex = None
                self.prev_h_shape = self.h_shape = shape
                self.prev_h_edge = self.h_edge = index_edge
                self.prev_h_cuboid_face = self.h_cuboid_face
                self.h_cuboid_face = None
                self.override_cursor(CURSOR_POINT)
                self.setToolTip(
                    self.tr("Click to create point of shape '%s'")
                    % shape.label
                )
                self.setStatusTip(self.toolTip())
                self.update()
                break
            shape_hit = index_edge is not None
            if shape.shape_type in ["point", "line", "linestrip"]:
                nearest_index = shape.nearest_vertex(
                    pos, self.epsilon * 3 / self.scale
                )
                if nearest_index is not None:
                    shape_hit = True
            elif shape.shape_type == "cuboid" and len(shape.points) == 8:
                front_path = self.cuboid_face_path(shape, CUBOID_FACE_FRONT)
                shape_hit = front_path is not None and front_path.contains(pos)
            elif len(shape.points) > 1 and shape.contains_point(pos):
                shape_hit = True

            if shape_hit:
                if self.selected_vertex():
                    self.h_shape.highlight_clear()
                self.prev_h_vertex = self.h_vertex
                self.h_vertex = None
                self.prev_h_shape = self.h_shape = shape
                self.prev_h_edge = self.h_edge
                self.h_edge = None
                self.prev_h_cuboid_face = self.h_cuboid_face
                self.h_cuboid_face = None
                if shape.locked:
                    self.setToolTip(self.tr("Locked shape '%s'") % shape.label)
                elif shape.group_id and shape.shape_type == "rectangle":
                    self.setToolTip(
                        self.tr("Click & drag to move shape '%s %s'")
                        % (shape.label, shape.group_id)
                    )
                else:
                    self.setToolTip(
                        self.tr("Click & drag to move shape '%s'")
                        % shape.label
                    )
                self.setStatusTip(self.toolTip())
                self.override_cursor(
                    CURSOR_DEFAULT if shape.locked else CURSOR_GRAB
                )
                # [Feature] Automatically highlight shape when the mouse is moved inside it
                self.update()

                if shape.shape_type == "rectangle":
                    p1 = self.h_shape[0]
                    p2 = self.h_shape[2]
                    shape_width = int(abs(p2.x() - p1.x()))
                    shape_height = int(abs(p2.y() - p1.y()))
                    self.show_shape.emit(shape_height, shape_width, pos)
                elif shape.shape_type == "cuboid" and len(self.h_shape) >= 4:
                    p1 = self.h_shape[0]
                    p2 = self.h_shape[2]
                    shape_width = int(abs(p2.x() - p1.x()))
                    shape_height = int(abs(p2.y() - p1.y()))
                    self.show_shape.emit(shape_height, shape_width, pos)
                break
        else:  # Nothing found, clear highlights, reset state.
            group_id = self._group_at_point(pos)
            if group_id is not None:
                self.un_highlight()
                self._hover_group(group_id)
                return
            self.un_highlight()
            self.override_cursor(CURSOR_DEFAULT)
            self.setToolTip("")
            self.setStatusTip("")
        self.vertex_selected.emit(self.h_vertex is not None)

        if prev_hover_shape != self.h_shape:
            self.shape_hover_changed.emit()

    def add_point_to_edge(self):
        """Add a point to current shape"""
        if self._read_only:
            return
        shape = self.prev_h_shape
        index = self.prev_h_edge
        point = self.prev_move_point
        if shape is None or shape.locked or index is None or point is None:
            return
        shape.insert_point(index, point)
        shape.highlight_vertex(index, shape.MOVE_VERTEX)
        self.h_shape = shape
        self.h_vertex = index
        self.h_edge = None
        self.moving_shape = True
        self._pending_edge_point = (shape, index)

    def _undo_pending_edge_point(self):
        """Undo the edge point inserted by the preceding mousePressEvent"""
        if self._pending_edge_point is None:
            return
        shape, index = self._pending_edge_point
        self._pending_edge_point = None
        shape.remove_point(index)
        shape.highlight_clear()
        if len(self.shapes_backups) >= 2 and shape in self.shapes:
            self.pop_undo_snapshot()

    def remove_selected_point(self):
        """Remove a point from current shape"""
        shape = self.prev_h_shape
        index = self.prev_h_vertex
        if shape is None or shape.locked or index is None:
            return
        shape.remove_point(index)
        shape.highlight_clear()
        self.h_shape = shape
        self.prev_h_vertex = None
        self.moving_shape = True  # Save changes

    def on_auto_decode_timeout(self):
        """Handle auto decode timeout"""
        if (
            not self.auto_decode_mode
            or self.auto_labeling_mode.shape_type != AutoLabelingMode.POINT
        ):
            return

        flag = -1
        if self.auto_labeling_mode.edit_mode == AutoLabelingMode.ADD:
            flag = 1
        elif self.auto_labeling_mode.edit_mode == AutoLabelingMode.REMOVE:
            flag = 0
        if flag == -1:
            return

        if self.auto_decode_mode and self.last_mouse_pos:
            if len(self.auto_decode_tracklet) >= MAX_AUTO_DECODE_MARKS:
                self.auto_decode_tracklet.pop(0)

            marks = {
                "type": "point",
                "data": [
                    int(self.last_mouse_pos.x()),
                    int(self.last_mouse_pos.y()),
                ],
                "label": flag,
            }
            self.auto_decode_tracklet.append(marks)
            self.auto_decode_requested.emit(self.auto_decode_tracklet)

    def _prepare_right_click(self, pos, multiple_selection_mode=False):
        if not self.selected_shapes or (
            self.h_shape is not None
            and self.h_shape not in self.selected_shapes
        ):
            self.select_shape_point(pos, multiple_selection_mode)
            self.update()
        self.prev_point = pos

    # QT Overload
    def mousePressEvent(self, ev):  # noqa: C901
        """Mouse press event"""
        if self.is_loading:
            return
        self.interaction_started.emit()
        if (
            ev.button() == QtCore.Qt.MouseButton.LeftButton
            and self._rotation_drag_shape is not None
        ):
            self._update_rotation_handle_drag(
                self.transform_pos(ev.position()), ev.modifiers()
            )
            self._finish_rotation_handle_drag()
            self._rotation_release_pending = True
            ev.accept()
            return
        self._pending_edge_point = None
        if self._is_pan_gesture(ev) and self._start_space_pan(
            ev.globalPosition(), ev.button()
        ):
            ev.accept()
            return
        if (
            ev.button() == QtCore.Qt.MouseButton.RightButton
            and (
                self.editing()
                or (
                    self.drawing()
                    and not self.is_brush_mode
                    and not self.is_magic_wand_mode
                )
            )
            and not ev.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier
            and self._has_valid_pixmap()
        ):
            self._right_pan_start = ev.globalPosition()
            self._right_pan_prev_point = ev.globalPosition()
            self._right_panning = False
            ev.accept()
            return
        pos = self.transform_pos(ev.position())

        if (
            self.editing()
            and self.show_linking
            and not self.is_brush_mode
            and not self.is_magic_wand_mode
            and ev.button() == QtCore.Qt.MouseButton.LeftButton
            and ev.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier
            and not self._space_pressed
        ):
            index = self._relation_label_at(pos)
            if index is not None:
                self.deselect_shape()
                self.selected_relation = self.relations[index]
                self._relation_press_active = True
                self.update()
                ev.accept()
                return
            if self.selected_relation is not None:
                self.selected_relation = None
                self.update()

        if self.is_brush_mode and self._brush_mouse_press(ev, pos):
            return

        if ev.button() == QtCore.Qt.MouseButton.LeftButton:
            if (
                self._space_pan_suppress_until_release
                and not self._space_pressed
            ):
                self._space_pan_suppress_until_release = False
            if self._space_pressed and self._start_space_pan(
                ev.globalPosition()
            ):
                ev.accept()
                return
            if self.is_magic_wand_mode and self.drawing():
                if self._start_magic_wand(pos, ev.position()):
                    ev.accept()
                return
            if self.drawing():
                if self.current:
                    self._sync_drawing_line(pos, ev.modifiers())
                    # Add point to existing shape.
                    if self.create_mode == "polygon":
                        self.current.add_point(self.line[1])
                        self.line[0] = self.current[-1]
                        if self.current.is_closed():
                            self.finalise()
                    elif self.create_mode in ["circle", "line"]:
                        assert len(self.current.points) == 1
                        self.current.points = self.line.points
                        self.finalise()
                    elif self.create_mode == "rectangle":
                        if self.current.reach_max_points() is False:
                            init_pos = self.current[0]
                            min_x = init_pos.x()
                            min_y = init_pos.y()
                            target_pos = self.line[1]
                            max_x = target_pos.x()
                            max_y = target_pos.y()
                            self.current.add_point(
                                QtCore.QPointF(max_x, min_y)
                            )
                            self.current.add_point(target_pos)
                            self.current.add_point(
                                QtCore.QPointF(min_x, max_y)
                            )
                            self.finalise()
                    elif self.create_mode == "cuboid":
                        if len(self.current.points) == 1:
                            init_pos = self.current[0]
                            target_pos = self.line[1]
                            front_points = self.make_rectangle_points(
                                init_pos, target_pos
                            )
                            if (
                                abs(front_points[2].x() - front_points[0].x())
                                < 1
                                or abs(
                                    front_points[2].y() - front_points[0].y()
                                )
                                < 1
                            ):
                                return
                            depth_vector = QtCore.QPointF(
                                self.cuboid_default_depth_vector[0],
                                self.cuboid_default_depth_vector[1],
                            )
                            self.set_cuboid_points(
                                self.current, front_points, depth_vector
                            )
                            self.finalise()
                    elif self.create_mode == "rotation":
                        initPos = self.current[0]
                        minX = initPos.x()
                        minY = initPos.y()
                        targetPos = self.line[1]
                        maxX = targetPos.x()
                        maxY = targetPos.y()
                        self.current.add_point(QtCore.QPointF(maxX, minY))
                        self.current.add_point(targetPos)
                        self.current.add_point(QtCore.QPointF(minX, maxY))
                        self.current.add_point(initPos)
                        self.line[0] = self.current[-1]
                        if self.current.is_closed():
                            self.finalise()
                    elif self.create_mode == "quadrilateral":
                        self.current.add_point(self.line[1])
                        self.line[0] = self.current[-1]
                        if self.current.is_closed():
                            self.finalise()
                    elif self.create_mode == "linestrip":
                        self.current.add_point(self.line[1])
                        self.line[0] = self.current[-1]
                        if (
                            ev.modifiers()
                            == QtCore.Qt.KeyboardModifier.ControlModifier
                        ):
                            self.finalise()
                    # [Feature] support for automatically switching to editing mode
                    # when the cursor moves over an object
                    if (
                        self.create_mode
                        in [
                            "rectangle",
                            "rotation",
                            "quadrilateral",
                            "cuboid",
                            "circle",
                            "line",
                            "point",
                        ]
                        and not self.is_auto_labeling
                        and not self.current
                    ):
                        self.prev_pan_point = ev.globalPosition()
                        self.mode_changed.emit()
                elif not self.out_off_pixmap(pos):
                    # Handle auto decode mode first click
                    if self.auto_decode_mode and self.is_auto_labeling:
                        if (
                            self.auto_labeling_mode.shape_type
                            == AutoLabelingMode.POINT
                        ):
                            self.last_mouse_pos = pos
                            self.on_auto_decode_timeout()
                            return

                    # Create new shape.
                    self.current = Shape(shape_type=self.create_mode)
                    self.current.add_point(pos)
                    if self.create_mode == "point":
                        self.finalise()
                    else:
                        if self.create_mode == "circle":
                            self.current.shape_type = "circle"
                        self.line.points = [pos, pos]
                        self.set_hiding()
                        self.drawing_polygon.emit(True)
                        self.update()
                elif self._has_valid_pixmap() and self.create_mode in [
                    "polygon",
                    "line",
                    "linestrip",
                    "rectangle",
                    "rotation",
                    "quadrilateral",
                    "cuboid",
                ]:
                    # Create new shape.
                    self.current = Shape(shape_type=self.create_mode)
                    self.current.add_point(pos)
                    self.line.points = [pos, pos]
                    self.set_hiding()
                    self.drawing_polygon.emit(True)
                    self.update()
            elif self.editing():
                if (
                    ev.modifiers() == QtCore.Qt.KeyboardModifier.AltModifier
                    and self.can_erase_selected_vertices()
                ):
                    self._vertex_erasing = True
                    self.override_cursor(self._vertex_eraser_cursor())
                    self._set_vertex_eraser_tooltip()
                    self.erase_selected_vertex_at(pos)
                    self.prev_point = pos
                    self.prev_pan_point = ev.globalPosition()
                    self.repaint()
                    ev.accept()
                    return
                rotation_handle_shape = self._rotation_handle_shape_at(pos)
                if rotation_handle_shape is not None:
                    group_mode = (
                        ev.modifiers()
                        == QtCore.Qt.KeyboardModifier.ControlModifier
                    )
                    self._start_rotation_handle_drag(
                        rotation_handle_shape,
                        pos,
                        group_mode,
                        ev.modifiers(),
                    )
                    self.prev_point = pos
                    self.prev_pan_point = ev.globalPosition()
                    self.repaint()
                    ev.accept()
                    return
                if self.selected_edge():
                    self.add_point_to_edge()
                elif (
                    self.selected_vertex()
                    and ev.modifiers()
                    == QtCore.Qt.KeyboardModifier.ShiftModifier
                    and self.h_shape.shape_type
                    not in [
                        "rectangle",
                        "rotation",
                        "quadrilateral",
                        "line",
                        "cuboid",
                    ]
                ):
                    # Delete point if: left-click + SHIFT on a point
                    # (quadrilateral must keep exactly 4 points)
                    self.remove_selected_point()

                if (
                    self.selected_vertex()
                    and ev.modifiers()
                    != QtCore.Qt.KeyboardModifier.ShiftModifier
                ):
                    self.is_move_editing = not self.is_move_editing
                    if self.is_move_editing:
                        self.override_cursor(CURSOR_MOVE)
                    else:
                        self.override_cursor(CURSOR_POINT)

                group_mode = (
                    ev.modifiers()
                    == QtCore.Qt.KeyboardModifier.ControlModifier
                )
                self.select_shape_point(
                    pos, multiple_selection_mode=group_mode
                )
                self.prev_point = pos
                self.prev_pan_point = ev.globalPosition()
                self.repaint()
        elif (
            ev.button() == QtCore.Qt.MouseButton.RightButton and self.editing()
        ):
            group_mode = (
                ev.modifiers() == QtCore.Qt.KeyboardModifier.ControlModifier
            )
            self._prepare_right_click(pos, group_mode)

    # QT Overload
    def mouseReleaseEvent(self, ev):
        """Mouse release event"""
        if self.is_loading:
            return
        if (
            self._relation_press_active
            and ev.button() == QtCore.Qt.MouseButton.LeftButton
        ):
            self._relation_press_active = False
            ev.accept()
            return
        right_click = False
        if (
            ev.button() == QtCore.Qt.MouseButton.RightButton
            and self._right_pan_start is not None
        ):
            right_click = not self._right_panning
            self._right_pan_start = None
            self._right_pan_prev_point = None
            self._right_panning = False
            if not right_click:
                self._restore_space_pan_cursor()
                ev.accept()
                return

        if ev.button() == self._pan_button and (
            self._space_panning or self._space_pan_suppress_until_release
        ):
            self._space_panning = False
            self._space_pan_prev_point = None
            self._space_pan_suppress_until_release = False
            self._restore_space_pan_cursor()
            ev.accept()
            return

        if self.is_brush_mode and self._brush_mouse_release(ev):
            return

        if self._magic_wand_active:
            if ev.button() == QtCore.Qt.MouseButton.LeftButton:
                ev.accept()
                return
            if ev.button() == QtCore.Qt.MouseButton.RightButton:
                self._finish_magic_wand()
                ev.accept()
                return

        if ev.button() == QtCore.Qt.MouseButton.RightButton:
            if right_click and self.editing():
                self._prepare_right_click(self.transform_pos(ev.position()))
            menu = self.menus[len(self.selected_shapes_copy) > 0]
            self.restore_cursor()
            if (
                not menu.exec(self.mapToGlobal(ev.position().toPoint()))
                and self.selected_shapes_copy
            ):
                # Cancel the move by deleting the shadow copy.
                self.selected_shapes_copy = []
                self.repaint()
        elif ev.button() == QtCore.Qt.MouseButton.LeftButton:
            if self._rotation_release_pending:
                self._rotation_release_pending = False
                ev.accept()
                return
            if self._rotation_drag_shape is not None:
                if self.rotating_shape:
                    self._finish_rotation_handle_drag()
                ev.accept()
                return
            if self._vertex_erasing:
                self._vertex_erasing = False
                self.store_moving_shape()
                ev.accept()
                return
            if self.editing():
                if (
                    self.h_shape is not None
                    and self.h_shape_is_selected
                    and not self.moving_shape
                    and not self.h_shape_is_hovered
                ):
                    self.selection_changed.emit(
                        [x for x in self.selected_shapes if x != self.h_shape]
                    )

        self.store_moving_shape()

    def end_move(self, copy):
        """End of move"""
        assert self.selected_shapes and self.selected_shapes_copy
        assert len(self.selected_shapes_copy) == len(self.selected_shapes)
        if copy:
            for i, shape in enumerate(self.selected_shapes_copy):
                shape.other_data.pop("shape_id", None)
                shape._relation_identity = uuid4().hex
                self.shapes.append(shape)
                self.selected_shapes[i].selected = False
                self.selected_shapes[i] = shape
        else:
            for i, shape in enumerate(self.selected_shapes_copy):
                self.selected_shapes[i].points = shape.points
                self.selected_shapes[i].holes = [
                    [QtCore.QPointF(point) for point in ring]
                    for ring in shape.holes
                ]
        self.selected_shapes_copy = []
        self.repaint()
        self.store_shapes(label=self.tr("Move object"))
        return True

    def hide_background_shapes(self, value):
        """Set hide background - hide other shapes when some shapes are selected"""
        self.hide_backround = value
        if self.selected_shapes:
            # Only hide other shapes if there is a current selection.
            # Otherwise the user will not be able to select a shape.
            self.set_hiding(True)
            self.update()

    def set_hiding(self, enable=True):
        """Set background hiding"""
        self._hide_backround = self.hide_backround if enable else False

    def can_close_shape(self):
        """Check if a shape can be closed (number of points > 2)"""
        return self.drawing() and self.current and len(self.current) > 2

    def _relation_segments(self):
        return canvas_relations.relation_segments(
            self.shapes, self.relations
        )

    def _paint_relations(self, painter):
        return canvas_relations.paint_relations(
            painter,
            self.shapes,
            self.relations,
            preview_relation=self.preview_relation,
            selected_relation=self.selected_relation,
            show_linking=self.show_linking,
            show_labels=self.show_labels,
            show_scores=self.show_scores,
            scale=self.scale,
            label_font_size=self.label_font_size,
            is_visible=self.is_visible,
        )

    def _focused_relation(self):
        return canvas_relations.focused_relation(
            self.relations, self.preview_relation, self.selected_relation
        )

    def _paint_relation_endpoints(self, painter, relation):
        return canvas_relations.paint_relation_endpoints(
            painter,
            relation,
            self.shapes,
            scale=self.scale,
            is_visible=self.is_visible,
        )

    def _relation_layout(self):
        return canvas_relations.relation_layout(
            self.shapes,
            self.relations,
            scale=self.scale,
            label_font_size=self.label_font_size,
            show_labels=self.show_labels,
            show_scores=self.show_scores,
        )

    def _relation_label_at(self, pos):
        return canvas_relations.relation_label_at(
            self.shapes,
            self.relations,
            pos,
            scale=self.scale,
            label_font_size=self.label_font_size,
            show_labels=self.show_labels,
            show_scores=self.show_scores,
            preview_relation=self.preview_relation,
            selected_relation=self.selected_relation,
        )

    # QT Overload
    def mouseDoubleClickEvent(self, ev):  # noqa: C901
        """Mouse double click event"""
        if self.is_loading:
            return
        if self._read_only and ev.button() == QtCore.Qt.MouseButton.LeftButton:
            # Double click is used for inserting/removing vertices and for
            # editing labels and relations; all of them change content.
            ev.accept()
            return
        if (
            self.editing()
            and self.show_linking
            and ev.button() == QtCore.Qt.MouseButton.LeftButton
            and ev.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier
        ):
            pos = self.transform_pos(ev.position())
            for index, _, _, _, bounds in reversed(self._relation_layout()):
                if self.relations[
                    index
                ] is self.selected_relation and bounds.contains(pos):
                    self.relation_edit_requested.emit(index)
                    ev.accept()
                    return
        if (
            ev.button() == QtCore.Qt.MouseButton.RightButton
            or self._is_pan_gesture(ev)
        ):
            self.mousePressEvent(ev)
            return
        if (
            self._space_pressed
            or self._space_panning
            or self._space_pan_suppress_until_release
        ):
            ev.accept()
            return

        # Handle auto decode mode double click to finish
        if (
            self.auto_decode_mode
            and self.is_auto_labeling
            and self.auto_decode_tracklet
        ):
            self.auto_decode_finish_requested.emit()
            return

        if self.editing():
            pos = self.transform_pos(ev.position())
            for shape in self._shape_hit_candidates(pos):
                if (
                    ev.button() == QtCore.Qt.MouseButton.LeftButton
                    and ev.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier
                    and not self.is_brush_mode
                    and self._pending_edge_point is None
                    and shape.shape_type == "polygon"
                    and not shape.locked
                ):
                    index = shape.nearest_vertex(
                        pos, self.epsilon / self.scale
                    )
                    if index is not None:
                        if len(shape.points) > 3:
                            self.prev_h_shape = shape
                            self.prev_h_vertex = index
                            self.remove_selected_point()
                            self.store_moving_shape()
                            self.un_highlight()
                            self.prev_h_vertex = None
                            self.is_move_editing = False
                            self.vertex_selected.emit(False)
                        self.h_shape_is_selected = False
                        ev.accept()
                        return
                if not self.double_click_edit_label:
                    return
                self._undo_pending_edge_point()
                if shape not in self.selected_shapes:
                    self.selection_changed.emit([shape])
                self.h_shape_is_selected = False
                self.edit_label_requested.emit()
                return

        # For polygon/quadrilateral the mousePress handler adds a spurious
        # duplicate point before this handler fires, so we pop it first.
        # For linestrip the press-added point IS the intended final point,
        # so we keep it and finalize directly.
        if self.double_click == "close" and self.can_close_shape():
            if self.create_mode == "linestrip":
                self.finalise()
            elif len(self.current) > 3:
                self.current.pop_point()
                self.finalise()

    def select_shapes(self, shapes):
        """Select some shapes"""
        self._selected_group_id = None
        self.set_hiding()
        self.selection_changed.emit(shapes)
        self.update()

    def select_shape_point(self, point, multiple_selection_mode):  # noqa: C901
        """Select the first shape created which contains this point."""
        self._selected_group_id = None
        if self.selected_vertex():  # A vertex is marked for selection.
            index, shape = self.h_vertex, self.h_shape
            if shape.shape_type == "cuboid":
                self.set_hiding()
                if shape not in self.selected_shapes:
                    if multiple_selection_mode:
                        self.selection_changed.emit(
                            self.selected_shapes + [shape]
                        )
                    else:
                        self.selection_changed.emit([shape])
                    self.h_shape_is_selected = False
                else:
                    self.h_shape_is_selected = True
                self.calculate_offsets(point)
                return
            shape.highlight_vertex(index, shape.MOVE_VERTEX)
            if shape.shape_type == "rotation":
                self.set_hiding()
                if shape not in self.selected_shapes:
                    if multiple_selection_mode:
                        self.selection_changed.emit(
                            self.selected_shapes + [shape]
                        )
                    else:
                        self.selection_changed.emit([shape])
                    self.h_shape_is_selected = False
                else:
                    self.h_shape_is_selected = True
                self.calculate_offsets(point)
                return
            self.set_hiding()
            if shape not in self.selected_shapes:
                if multiple_selection_mode:
                    self.selection_changed.emit(self.selected_shapes + [shape])
                else:
                    self.selection_changed.emit([shape])
            self.h_shape_is_selected = False
            self.calculate_offsets(point)
            return
        elif (
            self.selected_cuboid_face()
            and self.h_shape is not None
            and self.h_shape.shape_type == "cuboid"
        ):
            shape = self.h_shape
            self.set_hiding()
            if shape not in self.selected_shapes:
                if multiple_selection_mode:
                    self.selection_changed.emit(self.selected_shapes + [shape])
                else:
                    self.selection_changed.emit([shape])
                self.h_shape_is_selected = False
            else:
                self.h_shape_is_selected = True
            self.calculate_offsets(point)
            return

        else:
            for shape in self._shape_hit_candidates(point):
                self._selected_group_id = None
                self.set_hiding()
                if shape not in self.selected_shapes:
                    if multiple_selection_mode:
                        self.selection_changed.emit(
                            self.selected_shapes + [shape]
                        )
                    else:
                        self.selection_changed.emit([shape])
                    self.h_shape_is_selected = False
                else:
                    self.h_shape_is_selected = True
                self.calculate_offsets(point)
                return
            self._select_group_at_point_or_deselect(point)

    def _select_group_at_point_or_deselect(self, point):
        group_id = self._group_at_point(point)
        if group_id is None:
            self.deselect_shape()
            return
        self._select_group(group_id, point)

    def _grouped_shapes(self):
        grouped_shapes = {}
        if not self.show_groups:
            return grouped_shapes
        for shape in self.shapes:
            if shape.group_id is None:
                continue
            grouped_shapes.setdefault(shape.group_id, []).append(shape)
        return grouped_shapes

    def _group_rect(self, shapes):
        min_x = float("inf")
        min_y = float("inf")
        max_x = float("-inf")
        max_y = float("-inf")
        for shape in shapes:
            rect = shape.bounding_rect()
            if shape.shape_type == "point":
                point = shape.points[0]
                min_x = min(min_x, point.x())
                min_y = min(min_y, point.y())
                max_x = max(max_x, point.x())
                max_y = max(max_y, point.y())
            else:
                min_x = min(min_x, rect.left())
                min_y = min(min_y, rect.top())
                max_x = max(max_x, rect.right())
                max_y = max(max_y, rect.bottom())
        return QtCore.QRectF(min_x, min_y, max_x - min_x, max_y - min_y)

    def _group_label(self, group_id, shape_count):
        return f"G{group_id} · S{shape_count}"

    def _group_label_font(self):
        font = QtGui.QFont("Arial")
        font.setPointSizeF(self.label_font_size / self.scale)
        return font

    def _group_label_rect(self, group_id, shape_count, group_rect):
        font = QtGui.QFont("Arial", self.label_font_size)
        metrics = QtGui.QFontMetrics(font)
        text = self._group_label(group_id, shape_count)
        width = (metrics.tightBoundingRect(text).width() + 8) / self.scale
        height = (metrics.height() + 4) / self.scale
        left = group_rect.center().x() - width / 2
        top = group_rect.top() - 2 * height
        return QtCore.QRectF(left, top, width, height)

    @staticmethod
    def _group_label_text_color(background):
        channels = [background.redF(), background.greenF(), background.blueF()]
        linear = [
            (
                value / 12.92
                if value <= 0.04045
                else ((value + 0.055) / 1.055) ** 2.4
            )
            for value in channels
        ]
        luminance = (
            0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
        )
        return QtGui.QColor("black" if luminance > 0.179 else "white")

    def _group_at_point(self, point):
        candidates = []
        tolerance = max(0.5, 6.0 / self.scale)
        for group_id, group_shapes in self._grouped_shapes().items():
            if len(group_shapes) < 2:
                continue
            visible_shapes = [shape for shape in group_shapes if shape.visible]
            if not visible_shapes:
                continue
            rect = self._group_rect(visible_shapes)
            shape_count = len(group_shapes)
            label_rect = self._group_label_rect(
                group_id, shape_count, rect
            ).adjusted(-tolerance, -tolerance, tolerance, tolerance)
            outer = rect.adjusted(-tolerance, -tolerance, tolerance, tolerance)
            inner = rect.adjusted(tolerance, tolerance, -tolerance, -tolerance)
            on_boundary = outer.contains(point) and not inner.contains(point)
            if label_rect.contains(point) or on_boundary:
                candidates.append((rect.width() * rect.height(), group_id))
            elif rect.contains(point):
                candidates.append((rect.width() * rect.height(), group_id))
        if not candidates:
            return None
        return min(candidates, key=lambda item: item[0])[1]

    def _group_shapes(self, group_id):
        return [shape for shape in self.shapes if shape.group_id == group_id]

    def _active_group_shapes(self):
        if not self.show_groups or self._selected_group_id is None:
            return []
        shapes = self._group_shapes(self._selected_group_id)
        if len(shapes) != len(self.selected_shapes):
            return []
        if any(shape not in self.selected_shapes for shape in shapes):
            return []
        return shapes

    def _select_group(self, group_id, point):
        shapes = self._group_shapes(group_id)
        if not shapes:
            return
        self._selected_group_id = group_id
        self._hovered_group_id = group_id
        self.h_shape = None
        self.h_vertex = None
        self.h_edge = None
        self.h_cuboid_face = None
        self.h_shape_is_selected = False
        self.set_hiding()
        self.selection_changed.emit(shapes)
        self.calculate_offsets(point)
        self.prev_point = point
        self.override_cursor(
            CURSOR_DEFAULT
            if any(shape.locked for shape in shapes)
            else CURSOR_GRAB
        )
        self.update()

    def _hover_group(self, group_id):
        shapes = self._group_shapes(group_id)
        self._hovered_group_id = group_id
        locked = any(shape.locked for shape in shapes)
        tooltip = self.tr("Group %s · %d shapes") % (group_id, len(shapes))
        if locked:
            tooltip = self.tr("Locked %s") % tooltip
        else:
            tooltip = self.tr("Click & drag to move %s") % tooltip
        self.setToolTip(tooltip)
        self.setStatusTip(tooltip)
        self.override_cursor(CURSOR_DEFAULT if locked else CURSOR_GRAB)
        self.update()

    def calculate_offsets(self, point):
        """Calculate offsets of a point to pixmap borders"""
        left = self.pixmap.width() - 1
        right = 0
        top = self.pixmap.height() - 1
        bottom = 0
        for s in self.selected_shapes:
            rect = s.bounding_rect()
            if rect.left() < left:
                left = rect.left()
            if rect.right() > right:
                right = rect.right()
            if rect.top() < top:
                top = rect.top()
            if rect.bottom() > bottom:
                bottom = rect.bottom()

        x1 = left - point.x()
        y1 = top - point.y()
        x2 = right - point.x()
        y2 = bottom - point.y()
        self.offsets = QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2)

    def get_adjoint_points(self, theta, p3, p1, index):
        return canvas_geometry.get_adjoint_points(theta, p3, p1, index)

    @staticmethod
    def get_cross_point(a1, b1, a2, b2):
        return canvas_geometry.get_cross_point(a1, b1, a2, b2)

    @staticmethod
    def make_rectangle_points(pt1, pt2):
        return canvas_geometry.make_rectangle_points(pt1, pt2)

    def get_cuboid_depth_vector(self, shape):
        return canvas_cuboid.get_cuboid_depth_vector(shape)

    def cuboid_constraint_margin(self):
        return canvas_cuboid.cuboid_constraint_margin(self.cuboid_min_depth)

    def normalize_cuboid_depth(self, depth_vector):
        return canvas_cuboid.normalize_cuboid_depth(
            depth_vector,
            self.cuboid_default_depth_vector,
            self.cuboid_min_depth,
        )

    def make_cuboid_points(self, front_points, depth_vector):
        return canvas_cuboid.make_cuboid_points(
            front_points,
            depth_vector,
            self.cuboid_default_depth_vector,
            self.cuboid_min_depth,
        )

    def set_cuboid_points(
        self, shape, front_points, depth_vector, source="manual"
    ):
        return canvas_cuboid.set_cuboid_points(
            shape,
            front_points,
            depth_vector,
            self.cuboid_default_depth_vector,
            self.cuboid_min_depth,
            source=source,
        )

    def set_cuboid_raw_points(self, shape, points):
        return canvas_cuboid.set_cuboid_raw_points(shape, points)

    @staticmethod
    def get_cuboid_back_offsets(shape):
        return canvas_cuboid.get_cuboid_back_offsets(shape)

    def set_cuboid_front_with_offsets(self, shape, front_points, offsets):
        return canvas_cuboid.set_cuboid_front_with_offsets(
            shape, front_points, offsets
        )

    @staticmethod
    def _vector_dot(v1, v2):
        return canvas_cuboid.vector_dot(v1, v2)

    @staticmethod
    def _vector_length(v):
        return canvas_cuboid.vector_length(v)

    @staticmethod
    def _vector_scale(v, s):
        return canvas_cuboid.vector_scale(v, s)

    @staticmethod
    def _solve_vector_basis(target, basis_u, basis_v):
        return canvas_cuboid.solve_vector_basis(target, basis_u, basis_v)

    @staticmethod
    def get_mid_point(p1, p2):
        return canvas_cuboid.get_mid_point(p1, p2)

    def cuboid_control_point(self, shape, index):
        return canvas_cuboid.cuboid_control_point(shape, index)

    def cuboid_visible_control_indices(self, shape):
        return canvas_cuboid.cuboid_visible_control_indices(shape)

    def nearest_cuboid_control(self, shape, pos, epsilon):
        return canvas_cuboid.nearest_cuboid_control(shape, pos, epsilon)

    @staticmethod
    def cuboid_face_vertex_indices(face_name):
        return canvas_cuboid.cuboid_face_vertex_indices(face_name)

    def cuboid_face_path(self, shape, face_name):
        return canvas_cuboid.cuboid_face_path(shape, face_name)

    def cuboid_face_hit_test(self, shape, pos):
        return canvas_cuboid.cuboid_face_hit_test(shape, pos)

    def adjust_cuboid_visible_back_vertex(self, shape, index, pos):
        return canvas_cuboid.adjust_cuboid_visible_back_vertex(
            shape, index, pos, min_depth=self.cuboid_min_depth
        )

    def adjust_cuboid_front_vertex(self, shape, index, pos):
        return canvas_cuboid.adjust_cuboid_front_vertex(
            shape,
            index,
            pos,
            default_depth_vector=self.cuboid_default_depth_vector,
            min_depth=self.cuboid_min_depth,
        )

    def adjust_cuboid_front_edge(self, shape, index, pos):
        return canvas_cuboid.adjust_cuboid_front_edge(
            shape,
            index,
            pos,
            default_depth_vector=self.cuboid_default_depth_vector,
            min_depth=self.cuboid_min_depth,
        )

    def adjust_cuboid_back_edge_center(self, shape, index, pos):
        return canvas_cuboid.adjust_cuboid_back_edge_center(
            shape, index, pos, min_depth=self.cuboid_min_depth
        )

    def move_cuboid_control(self, shape, index, pos):
        return canvas_cuboid.move_cuboid_control(
            shape,
            index,
            pos,
            default_depth_vector=self.cuboid_default_depth_vector,
            min_depth=self.cuboid_min_depth,
        )

    def move_cuboid_face_by(self, shape, face_name, offset):
        if self._read_only:
            return
        return canvas_cuboid.move_cuboid_face_by(
            shape, face_name, offset, min_depth=self.cuboid_min_depth
        )

    def bounded_move_vertex(self, pos):
        """Move a vertex. Adjust position to be bounded by pixmap border"""
        if self._read_only:
            return
        index, shape = self.h_vertex, self.h_shape
        if shape.locked:
            return
        if shape.shape_type == "cuboid":
            self.move_cuboid_control(shape, index, pos)
            return
        point = shape[index]
        if (
            self.out_off_pixmap(pos)
            and shape.shape_type not in self.allowed_oop_shape_types
        ):
            pos = self.intersection_point(point, pos)

        if shape.shape_type == "rotation":
            sindex = (index + 2) % 4
            # Get the other 3 points after transformed
            p2, p3, p4 = self.get_adjoint_points(
                shape.direction, shape[sindex], pos, index
            )
            # if (
            #     self.out_off_pixmap(p2)
            #     or self.out_off_pixmap(p3)
            #     or self.out_off_pixmap(p4)
            # ):
            #     # No need to move if one pixal out of map
            #     return
            # Move 4 pixal one by one
            shape.move_vertex_by(index, pos - point)
            lindex = (index + 1) % 4
            rindex = (index + 3) % 4
            shape[lindex] = p2
            shape[rindex] = p4
            shape.close()
        elif shape.shape_type == "rectangle":
            shift_pos = pos - point
            shape.move_vertex_by(index, shift_pos)
            left_index = (index + 1) % 4
            right_index = (index + 3) % 4
            left_shift = None
            right_shift = None
            if index % 2 == 0:
                right_shift = QtCore.QPointF(shift_pos.x(), 0)
                left_shift = QtCore.QPointF(0, shift_pos.y())
            else:
                left_shift = QtCore.QPointF(shift_pos.x(), 0)
                right_shift = QtCore.QPointF(0, shift_pos.y())
            shape.move_vertex_by(right_index, right_shift)
            shape.move_vertex_by(left_index, left_shift)
        else:
            shape.move_vertex_by(index, pos - point)

    def bounded_move_shapes(self, shapes, pos):
        """Move shapes. Adjust position to be bounded by pixmap border"""
        if self._read_only:
            return False
        shapes = [shape for shape in shapes if not shape.locked]
        if not shapes:
            return False
        shape_types = []
        for shape in shapes:
            if shape.shape_type in self.allowed_oop_shape_types:
                shape_types.append(shape.shape_type)

        if self.out_off_pixmap(pos) and len(shape_types) == 0:
            return False  # No need to move
        if len(shape_types) > 0 and len(shapes) != len(shape_types):
            return False

        if len(shape_types) == 0:
            o1 = pos + self.offsets[0]
            if self.out_off_pixmap(o1):
                pos -= QtCore.QPointF(min(0, int(o1.x())), min(0, int(o1.y())))
            o2 = pos + self.offsets[1]
            if self.out_off_pixmap(o2):
                pos += QtCore.QPointF(
                    min(0, int(self.pixmap.width() - o2.x())),
                    min(0, int(self.pixmap.height() - o2.y())),
                )
        # XXX: The next line tracks the new position of the cursor
        # relative to the shape, but also results in making it
        # a bit "shaky" when nearing the border and allows it to
        # go outside of the shape's area for some reason.
        # self.calculateOffsets(self.selectedShapes, pos)
        dp = pos - self.prev_point
        if dp:
            for shape in shapes:
                shape.move_by(dp)
            self.prev_point = pos
            return True
        return False

    def rotate_point(self, p, center, theta):
        return canvas_geometry.rotate_point(p, center, theta)

    def bounded_rotate_shapes(self, i, shape, theta):
        """Rotate shapes. Adjust position to be bounded by pixmap border"""
        if shape.locked:
            return False
        if len(shape.points) == 2:
            p0 = shape.points[0]
            p1 = shape.points[1]
            shape.points = [
                p0,
                QtCore.QPointF(
                    (p0.x() + p1.x()) / 2,
                    p0.y(),
                ),
                p1,
                QtCore.QPointF(p1.x(), (p0.y() + p1.y()) / 2),
            ]
        center = QtCore.QPointF(
            (shape.points[0].x() + shape.points[2].x()) / 2,
            (shape.points[0].y() + shape.points[2].y()) / 2,
        )
        for j, p in enumerate(shape.points):
            pos = self.rotate_point(p, center, theta)
            # TODO: Reserved for now
            # if self.out_off_pixmap(pos):
            #     return False  # No need to rotate
            shape.points[j] = pos
        for ring in shape.holes:
            for j, p in enumerate(ring):
                ring[j] = self.rotate_point(p, center, theta)
        shape.direction = (shape.direction - theta) % (2 * math.pi)
        return True

    def deselect_shape(self):
        """Deselect all shapes"""
        self._selected_group_id = None
        if self.selected_shapes:
            self.set_hiding(False)
            self.selection_changed.emit([])
            self.h_shape_is_selected = False
            self.h_cuboid_face = None
            self.update()

    def delete_selected(self):
        """Remove selected shapes"""
        deleted_shapes = []
        if self.selected_shapes:
            for shape in self.selected_shapes:
                if not shape.locked and shape in self.shapes:
                    self.shapes.remove(shape)
                    deleted_shapes.append(shape)
            if deleted_shapes:
                self.store_shapes(label=self.tr("Delete object"))
            self.selected_shapes = [
                shape for shape in self.selected_shapes if shape.locked
            ]
            self.update()
        return deleted_shapes

    def delete_shape(self, shape):
        """Remove a specific shape"""
        if shape.locked:
            return
        if shape in self.selected_shapes:
            self.selected_shapes.remove(shape)
        if shape in self.shapes:
            self.shapes.remove(shape)
        self.store_shapes(label=self.tr("Delete object"))
        self.update()

    def duplicate_selected_shapes(self):
        """Duplicate selected shapes"""
        if self.selected_shapes:
            self.selected_shapes_copy = [
                s.copy() for s in self.selected_shapes
            ]
            for shape in self.selected_shapes_copy:
                shape.locked = False
            self.bounded_shift_shapes(self.selected_shapes_copy)
            self.end_move(copy=True)
        return self.selected_shapes

    def bounded_shift_shapes(self, shapes):
        """
        Shift shapes by an offset. Adjust positions to be bounded
        by pixmap borders
        """
        # Try to move in one direction, and if it fails in another.
        # Give up if both fail.
        point = shapes[0][0]
        offset = QtCore.QPointF(2.0, 2.0)
        self.offsets = QtCore.QPointF(), QtCore.QPointF()
        self.prev_point = point
        if not self.bounded_move_shapes(shapes, point - offset):
            self.bounded_move_shapes(shapes, point + offset)

    def prepare_pasted_shapes(self, shapes, copied_group_id=None):
        pasted_shapes = [shape.copy() for shape in shapes]
        if not pasted_shapes:
            return pasted_shapes
        for shape in pasted_shapes:
            shape.locked = False
            shape.other_data.pop("shape_id", None)
            shape._relation_identity = uuid4().hex
        if copied_group_id is not None and all(
            shape.group_id == copied_group_id for shape in pasted_shapes
        ):
            group_id = self.gen_new_group_id()
            for shape in pasted_shapes:
                shape.group_id = group_id
        return pasted_shapes

    def _paint_evaluation_shapes(self, painter):
        """Paint read-only model predictions as a dashed overlay."""
        self._evaluation_overlay.paint(
            painter,
            scale=self.scale,
            shape_opacity=self.shape_opacity,
        )

    def _paint_groups(self, painter):
        if not self.show_groups:
            return

        painter.save()
        for group_id, group_shapes in self._grouped_shapes().items():
            if len(group_shapes) < 2:
                continue
            visible_shapes = [shape for shape in group_shapes if shape.visible]
            if not visible_shapes:
                continue
            group_rect = self._group_rect(visible_shapes)
            group_color = (
                self._display_color(group_shapes[0])
                if self.display_mode == "group"
                else QtGui.QColor(
                    *LABEL_COLORMAP[int(group_id) % len(LABEL_COLORMAP)]
                )
            )
            for shape in visible_shapes:
                rect = shape.bounding_rect()
                center = rect.center()
                radius = max(1.0, 3.0 / self.scale)
                triangle = [
                    QtCore.QPointF(center.x(), center.y() - radius),
                    QtCore.QPointF(center.x() - radius, center.y() + radius),
                    QtCore.QPointF(center.x() + radius, center.y() + radius),
                ]
                painter.setPen(
                    QtGui.QPen(
                        group_color,
                        max(1.0, 4.0 / self.scale),
                        Qt.PenStyle.SolidLine,
                    )
                )
                painter.drawPolygon(triangle)

            painter.setPen(
                QtGui.QPen(
                    QtGui.QColor("#EEEEEE"),
                    1.0 / self.scale,
                    Qt.PenStyle.DashLine,
                )
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(group_rect)

            label_rect = self._group_label_rect(
                group_id, len(group_shapes), group_rect
            )
            label_color = group_color
            anchor = QtCore.QPointF(group_rect.center().x(), group_rect.top())
            end = QtCore.QPointF(label_rect.center().x(), label_rect.bottom())
            painter.setPen(
                QtGui.QPen(label_color, 1.0 / self.scale, Qt.PenStyle.DashLine)
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(anchor, end)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(label_color)
            painter.drawEllipse(anchor, 2.0 / self.scale, 2.0 / self.scale)
            painter.save()
            screen_rect = painter.transform().mapRect(label_rect)
            painter.resetTransform()
            painter.setFont(QtGui.QFont("Arial", self.label_font_size))
            metrics = QtGui.QFontMetrics(painter.font())
            label_text = self._group_label(group_id, len(group_shapes))
            rect = QtCore.QRect(
                int(screen_rect.left()),
                int(screen_rect.top()),
                metrics.tightBoundingRect(label_text).width() + 8,
                metrics.height() + 4,
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(label_color)
            painter.drawRoundedRect(QtCore.QRectF(rect), 4.0, 4.0)
            painter.fillRect(
                QtCore.QRect(rect.left(), rect.bottom() - 3, rect.width(), 4),
                label_color,
            )
            painter.setPen(self._group_label_text_color(label_color))
            painter.drawText(
                QtCore.QPoint(
                    rect.left() + 4,
                    rect.bottom() + 1 - 2 - metrics.descent(),
                ),
                label_text,
            )
            painter.restore()
        painter.restore()

    def set_display_mode(self, mode):
        if mode not in ("label", "instance", "group", "bitmap"):
            raise ValueError(f"Unknown display mode: {mode}")
        self.display_mode = mode
        self.update()

    def _display_color(self, shape):
        if self.display_mode == "group" and shape.group_id is not None:
            color_id = zlib.crc32(str(shape.group_id).encode("utf-8"))
        else:
            if shape not in self._instance_color_ids:
                self._instance_color_ids[shape] = self._next_instance_color_id
                self._next_instance_color_id += 1
            color_id = self._instance_color_ids[shape]
        return QtGui.QColor.fromHsvF((color_id * 0.61803398875) % 1, 0.7, 1.0)

    def _paint_bitmap(self, painter):
        return self._renderer._paint_bitmap(painter)

    def paintEvent(self, event):
        if self.display_mode not in ("instance", "group"):
            self._paint_canvas(event)
            return
        original_colors = []
        try:
            for shape in self.shapes + self.selected_shapes_copy:
                color = self._display_color(shape)
                for name in (
                    "line_color",
                    "fill_color",
                    "select_line_color",
                    "select_fill_color",
                    "vertex_fill_color",
                ):
                    original = getattr(shape, name)
                    original_colors.append((shape, name, original))
                    replacement = QtGui.QColor(color)
                    replacement.setAlpha(original.alpha())
                    setattr(shape, name, replacement)
            self._paint_canvas(event)
        finally:
            for shape, name, color in reversed(original_colors):
                setattr(shape, name, color)

    # QT Overload
    def _paint_canvas(self, event):  # noqa: C901
        """Paint event for canvas"""
        if (
            self.pixmap is None
            or self.pixmap.width() == 0
            or self.pixmap.height() == 0
        ):
            super().paintEvent(event)
            return
        self._renderer.paint_canvas(event)

    def render_visualization(
        self,
        pixmap,
        shapes,
        show_labels=True,
        show_scores=True,
        show_groups=False,
        show_texts=True,
        show_masks=True,
    ):
        old_shape_scale = Shape.scale
        scratch = type(self)(
            parent=self.parent, label_font_size=self.label_font_size
        )
        scratch.resize(pixmap.size())
        scratch.pixmap = pixmap
        scratch.shapes = list(shapes)
        scratch.scale = 1.0
        scratch.current = None
        scratch.selected_shapes = []
        scratch.selected_shapes_copy = []
        scratch.h_shape = None
        scratch.h_vertex = None
        scratch.h_edge = None
        scratch.h_cuboid_face = None
        scratch.compare_pixmap = None
        scratch.cross_line_show = False
        scratch.show_labels = show_labels
        scratch.show_scores = show_scores
        scratch.show_groups = show_groups
        scratch.show_texts = show_texts
        scratch.show_masks = show_masks
        scratch.show_degrees = self.show_degrees
        scratch.show_attributes = self.show_attributes
        scratch.show_linking = self.show_linking
        scratch.mask_opacity = self.mask_opacity
        scratch.attr_background_color = self.attr_background_color
        scratch.attr_border_color = self.attr_border_color
        scratch.attr_text_color = self.attr_text_color
        scratch.visible = {shape: shape.visible for shape in scratch.shapes}

        image = QtGui.QImage(pixmap.size(), QtGui.QImage.Format.Format_ARGB32)
        image.fill(QtCore.Qt.GlobalColor.transparent)

        painter = QtGui.QPainter(image)
        try:
            scratch.render(painter)
        finally:
            painter.end()
            Shape.scale = old_shape_scale
            scratch.deleteLater()

        return image

    def transform_pos(self, point):
        """Convert from widget-logical coordinates to painter-logical ones."""
        return point / self.scale - self.offset_to_center()

    def offset_to_center(self):
        """Calculate offset to the center"""
        if self.pixmap is None:
            return QtCore.QPointF()
        s = self.scale
        area = super().size()
        w, h = self.pixmap.width() * s, self.pixmap.height() * s
        area_width, area_height = area.width(), area.height()
        x = (area_width - w) / (2 * s) if area_width > w else 0
        y = (area_height - h) / (2 * s) if area_height > h else 0
        return QtCore.QPointF(x, y) + self.pan_offset / s

    def out_off_pixmap(self, p):
        """Check if a position is out of pixmap"""
        if self.pixmap is None:
            return True
        w, h = self.pixmap.width(), self.pixmap.height()
        return not (0 <= p.x() <= w - 1 and 0 <= p.y() <= h - 1)

    def finalise(self):
        """Finish drawing for a shape"""
        assert self.current
        self._brush_drawing = False
        if (
            self.is_auto_labeling
            and self.auto_labeling_mode != AutoLabelingMode.NONE
        ):
            self.current.label = self.auto_labeling_mode.edit_mode
        if self.current.label is None:
            self.current.label = ""
        self.current.close()
        if self.current.shape_type == "rectangle":
            if not self.clip_rectangle_to_pixmap(self.current):
                self.current = None
                self.set_hiding(False)
                self.drawing_polygon.emit(False)
                self.update()
                return
        elif self.current.shape_type == "rotation":
            if not self.clip_rotation_to_pixmap(self.current):
                self.current = None
                self.set_hiding(False)
                self.drawing_polygon.emit(False)
                self.update()
                return
        elif self.current.shape_type in [
            "polygon",
            "quadrilateral",
            "line",
            "linestrip",
        ]:
            if not self.clip_polyshape_to_pixmap(self.current):
                self.current = None
                self.set_hiding(False)
                self.drawing_polygon.emit(False)
                self.update()
                return
        elif self.current.shape_type == "cuboid":
            self.current.sync_cuboid_depth_vector()

        self.shapes.append(self.current)
        self.store_shapes(label=self.tr("Add object"))
        self.current = None
        self.set_hiding(False)
        self.new_shape.emit()
        self.update()
        if self.is_auto_labeling:
            self.update_auto_labeling_marks()

    def update_auto_labeling_marks(self):
        """Update the auto labeling marks"""
        marks = []
        for shape in self.shapes:
            if shape.label == AutoLabelingMode.ADD:
                if shape.shape_type == AutoLabelingMode.POINT:
                    marks.append(
                        {
                            "type": "point",
                            "data": [
                                int(shape.points[0].x()),
                                int(shape.points[0].y()),
                            ],
                            "label": 1,
                        }
                    )
                elif shape.shape_type == AutoLabelingMode.RECTANGLE:
                    marks.append(
                        {
                            "type": "rectangle",
                            "data": [
                                int(shape.points[0].x()),
                                int(shape.points[0].y()),
                                int(shape.points[2].x()),
                                int(shape.points[2].y()),
                            ],
                            "label": 1,
                        }
                    )
            elif shape.label == AutoLabelingMode.REMOVE:
                if shape.shape_type == AutoLabelingMode.POINT:
                    marks.append(
                        {
                            "type": "point",
                            "data": [
                                int(shape.points[0].x()),
                                int(shape.points[0].y()),
                            ],
                            "label": 0,
                        }
                    )
                elif shape.shape_type == AutoLabelingMode.RECTANGLE:
                    marks.append(
                        {
                            "type": "rectangle",
                            "data": [
                                int(shape.points[0].x()),
                                int(shape.points[0].y()),
                                int(shape.points[2].x()),
                                int(shape.points[2].y()),
                            ],
                            "label": 0,
                        }
                    )

        self.auto_labeling_marks_updated.emit(marks)

    def close_enough(self, p1, p2):
        """Check if 2 points are close enough (by an threshold epsilon)"""
        return canvas_geometry.close_enough(
            p1, p2, self.epsilon, self.scale
        )

    def intersection_point(self, p1, p2):
        """Find where a segment from inside the image exits its border."""
        return canvas_geometry.intersection_point(
            p1, p2, self.pixmap.width(), self.pixmap.height()
        )

    def intersecting_edges(self, point1, point2, points):
        """Find intersecting edges for a line segment and a rectangle."""
        return canvas_geometry.intersecting_edges(
            point1, point2, points
        )

    # These two, along with a call to adjustSize are required for the
    # scroll area.
    # QT Overload
    def sizeHint(self):
        """Get size hint"""
        return self.minimumSizeHint()

    # QT Overload
    def minimumSizeHint(self):
        """Get minimum size hint"""
        if self.pixmap:
            return self.scale * self.pixmap.size()
        return super().minimumSizeHint()

    # QT Overload
    def wheelEvent(self, ev: QWheelEvent):
        """Mouse wheel event"""
        mods = ev.modifiers()
        delta = ev.angleDelta()
        if delta.isNull():
            delta = ev.pixelDelta()
        if delta.isNull():
            ev.accept()
            return

        if (
            self.is_brush_mode
            and mods == QtCore.Qt.KeyboardModifier.AltModifier
        ):
            # Resize the brush instead of zooming/scrolling.
            # Qt on Windows maps Alt+vertical wheel to the horizontal axis.
            brush_delta = delta.y() or delta.x()
            self.interaction_started.emit()
            step = 1 if brush_delta > 0 else -1
            self.set_brush_radius(self.brush_radius + step)
            ev.accept()
            return

        if (
            self.editing()
            and self.enable_wheel_rectangle_editing
            and not self.auto_highlight_shape
            and len(self.selected_shapes) == 1
            and self.selected_shapes[0].shape_type == "rectangle"
            and not self.selected_shapes[0].locked
            and mods == QtCore.Qt.KeyboardModifier.AltModifier
        ):
            if delta.y() == 0:
                ev.accept()
                return
            self.interaction_started.emit()
            try:
                pos = self.transform_pos(ev.position())
            except AttributeError:
                pos = self.transform_pos(ev.position())

            shape = self.selected_shapes[0]
            wheel_up = delta.y() > 0

            if shape.contains_point(pos):
                self._scale_rectangle(shape, wheel_up)
            else:
                self._adjust_rectangle_edge(shape, pos, wheel_up)

            self.store_shapes(label=self.tr("Edit geometry"))
            self.shape_moved.emit()
            self.update()
            ev.accept()
            return

        # Shift+wheel: adjust compare view split position
        if (
            mods
            == (
                QtCore.Qt.KeyboardModifier.AltModifier
                | QtCore.Qt.KeyboardModifier.ShiftModifier
            )
            and self.compare_pixmap is not None
            and not self.compare_pixmap.isNull()
        ):
            if delta.y() == 0:
                ev.accept()
                return
            step = 0.02 if delta.y() > 0 else -0.02
            self.split_position = max(
                0.0, min(1.0, self.split_position + step)
            )
            self.split_position_changed.emit(self.split_position)
            self.update()
            ev.accept()
            return

        if mods == QtCore.Qt.KeyboardModifier.ControlModifier or (
            mods == QtCore.Qt.KeyboardModifier.NoModifier
            and self.wheel_navigation_mode == "direct"
        ):
            # with Ctrl/Command key
            # zoom
            self.zoom_request.emit(delta.y(), ev.position())
        elif mods == QtCore.Qt.KeyboardModifier.ShiftModifier or (
            mods == QtCore.Qt.KeyboardModifier.NoModifier
            and self.wheel_navigation_mode == "traditional"
        ):
            # scroll
            self.interaction_started.emit()
            self.scroll_request.emit(
                delta.x(), QtCore.Qt.Orientation.Horizontal, 0
            )
            self.scroll_request.emit(
                delta.y(), QtCore.Qt.Orientation.Vertical, 0
            )
        ev.accept()

    def _scale_rectangle(self, shape, scale_up):
        """Scale rectangle from center while keeping within image boundaries"""
        if len(shape.points) < 4:
            return

        if self.pixmap is None:
            return
        img_width = self.pixmap.width()
        img_height = self.pixmap.height()

        x_coords = [p.x() for p in shape.points]
        y_coords = [p.y() for p in shape.points]
        center_x = sum(x_coords) / 4
        center_y = sum(y_coords) / 4
        center = QtCore.QPointF(center_x, center_y)

        scale_factor = (
            1.0 + self.rect_scale_step
            if scale_up
            else 1.0 - self.rect_scale_step
        )
        scale_factor = max(0.1, scale_factor)

        new_points = []
        for i in range(len(shape.points)):
            point = shape.points[i]
            offset = point - center
            scaled_offset = offset * scale_factor
            new_point = center + scaled_offset

            if (
                new_point.x() < 0
                or new_point.x() >= img_width
                or new_point.y() < 0
                or new_point.y() >= img_height
            ):
                return

            new_points.append(new_point)

        for i, new_point in enumerate(new_points):
            shape.points[i] = new_point

    def _adjust_rectangle_edge(self, shape, cursor_pos, move_outward):
        """Adjust the rectangle edge closest to cursor position within image boundaries"""
        if len(shape.points) < 4:
            return

        rect = shape.bounding_rect()
        min_x, max_x = rect.left(), rect.right()
        min_y, max_y = rect.top(), rect.bottom()

        distances = {}

        if cursor_pos.x() < min_x:
            distances["left"] = min_x - cursor_pos.x()
        elif cursor_pos.x() > max_x:
            distances["right"] = cursor_pos.x() - max_x
        else:
            distances["left"] = abs(cursor_pos.x() - min_x)
            distances["right"] = abs(cursor_pos.x() - max_x)

        if cursor_pos.y() < min_y:
            distances["top"] = min_y - cursor_pos.y()
        elif cursor_pos.y() > max_y:
            distances["bottom"] = cursor_pos.y() - max_y
        else:
            distances["top"] = abs(cursor_pos.y() - min_y)
            distances["bottom"] = abs(cursor_pos.y() - max_y)

        if (
            cursor_pos.x() < min_x
            and cursor_pos.y() >= min_y
            and cursor_pos.y() <= max_y
        ):
            closest_edge = "left"
        elif (
            cursor_pos.x() > max_x
            and cursor_pos.y() >= min_y
            and cursor_pos.y() <= max_y
        ):
            closest_edge = "right"
        elif (
            cursor_pos.y() < min_y
            and cursor_pos.x() >= min_x
            and cursor_pos.x() <= max_x
        ):
            closest_edge = "top"
        elif (
            cursor_pos.y() > max_y
            and cursor_pos.x() >= min_x
            and cursor_pos.x() <= max_x
        ):
            closest_edge = "bottom"
        else:
            closest_edge = min(distances, key=distances.get)

        step = (
            self.rect_adjust_step if move_outward else -self.rect_adjust_step
        )

        if self.pixmap is None:
            return
        img_width = self.pixmap.width()
        img_height = self.pixmap.height()

        for i, point in enumerate(shape.points):
            new_point = None

            if closest_edge == "left" and abs(point.x() - min_x) < 1e-6:
                new_x = max(0, point.x() - step)
                new_point = QtCore.QPointF(new_x, point.y())
            elif closest_edge == "right" and abs(point.x() - max_x) < 1e-6:
                new_x = min(img_width - 1, point.x() + step)
                new_point = QtCore.QPointF(new_x, point.y())
            elif closest_edge == "top" and abs(point.y() - min_y) < 1e-6:
                new_y = max(0, point.y() - step)
                new_point = QtCore.QPointF(point.x(), new_y)
            elif closest_edge == "bottom" and abs(point.y() - max_y) < 1e-6:
                new_y = min(img_height - 1, point.y() + step)
                new_point = QtCore.QPointF(point.x(), new_y)

            if new_point is not None:
                shape.points[i] = new_point

    def move_by_keyboard(self, offset):
        """Move selected shapes by an offset (using keyboard)"""
        if self.selected_shapes:
            group_shapes = self._active_group_shapes()
            if group_shapes and any(shape.locked for shape in group_shapes):
                return
            self.bounded_move_shapes(
                self.selected_shapes, self.prev_point + offset
            )
            self.repaint()
            self.moving_shape = True

    def rotate_by_keyboard(self, theta):
        """Rotate selected shapes by an theta (using keyboard)"""
        if self.selected_shapes:
            rotating_shape = False
            for i, shape in enumerate(self.selected_shapes):
                if shape._shape_type == "rotation":
                    self.bounded_rotate_shapes(i, shape, theta)
                    rotating_shape = True
            if rotating_shape:
                self.rotating_shape = True
                self.repaint()

    def event(self, ev):
        if (
            ev.type() == QtCore.QEvent.Type.ShortcutOverride
            and self.editing()
            and self.show_labels
            and self.show_linking
            and self.selected_relation is not None
            and ev.key() == QtCore.Qt.Key.Key_Delete
            and ev.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier
        ):
            ev.accept()
            return True
        return super().event(ev)

    # QT Overload
    def keyPressEvent(self, ev):  # noqa: C901
        """Key press event"""
        modifiers = ev.modifiers()
        key = ev.key()
        if (
            self.editing()
            and self.show_labels
            and self.show_linking
            and self.selected_relation is not None
            and key == QtCore.Qt.Key.Key_Delete
            and modifiers == QtCore.Qt.KeyboardModifier.NoModifier
            and not ev.isAutoRepeat()
        ):
            self.relation_delete_requested.emit()
            ev.accept()
            return
        if key == QtCore.Qt.Key.Key_Escape and self._rotation_drag_shape:
            self._finish_rotation_handle_drag()
            ev.accept()
            return
        if key == QtCore.Qt.Key.Key_Space and not ev.isAutoRepeat():
            self._space_pressed = True
            self._clear_space_pan_hover_state()
            if self._space_panning:
                self.override_cursor(CURSOR_MOVE)
            else:
                self.override_cursor(CURSOR_GRAB)
            ev.accept()
            return
        if self.is_brush_mode and self.editing():
            if self._brush_key_press(ev):
                return
        if key == QtCore.Qt.Key.Key_Escape and self._magic_wand_active:
            self._clear_magic_wand_preview()
            ev.accept()
            return
        if self.drawing():
            if (
                key == QtCore.Qt.Key.Key_Shift
                and self.create_mode in ["rectangle", "rotation"]
                and self.current
            ):
                self._sync_drawing_line(
                    self.prev_move_point,
                    modifiers | QtCore.Qt.KeyboardModifier.ShiftModifier,
                )
                self.update()
            if key == QtCore.Qt.Key.Key_Escape and self.current:
                self.cancel_drawing()
            elif key == QtCore.Qt.Key.Key_Backspace and self.current:
                if self.create_mode in ["polygon", "linestrip"]:
                    if len(self.current.points) > 1:
                        self.current.points.pop()
                        self.line[0] = self.current[-1]
                        self.update()
                    elif len(self.current.points) == 1:
                        self.current = None
                        self._brush_drawing = False
                        self.drawing_polygon.emit(False)
                        self.update()
            elif key == QtCore.Qt.Key.Key_Return and self.can_close_shape():
                self.finalise()
            elif modifiers == QtCore.Qt.KeyboardModifier.AltModifier:
                self.snapping = False
        elif self.editing():
            if key == QtCore.Qt.Key.Key_Escape:
                self.deselect_shape()
                return
            if (
                key == QtCore.Qt.Key.Key_Alt
                and self.can_erase_selected_vertices()
            ):
                self.override_cursor(self._vertex_eraser_cursor())
                self._set_vertex_eraser_tooltip()
                ev.accept()
                return
            move_speed = MOVE_SPEED
            if self._active_group_shapes():
                move_speed = (
                    10.0
                    if modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier
                    else 1.0
                )
            if key == QtCore.Qt.Key.Key_Up:
                self.move_by_keyboard(QtCore.QPointF(0.0, -move_speed))
            elif key == QtCore.Qt.Key.Key_Down:
                self.move_by_keyboard(QtCore.QPointF(0.0, move_speed))
            elif key == QtCore.Qt.Key.Key_Left:
                self.move_by_keyboard(QtCore.QPointF(-move_speed, 0.0))
            elif key == QtCore.Qt.Key.Key_Right:
                self.move_by_keyboard(QtCore.QPointF(move_speed, 0.0))
            elif key == QtCore.Qt.Key.Key_Z:
                self.rotate_by_keyboard(self.large_rotation_increment)
            elif key == QtCore.Qt.Key.Key_X:
                self.rotate_by_keyboard(self.small_rotation_increment)
            elif key == QtCore.Qt.Key.Key_C:
                self.rotate_by_keyboard(-self.small_rotation_increment)
            elif key == QtCore.Qt.Key.Key_V:
                self.rotate_by_keyboard(-self.large_rotation_increment)

    # QT Overload
    def keyReleaseEvent(self, ev):
        """Key release event"""
        modifiers = ev.modifiers()
        key = ev.key()
        if key == QtCore.Qt.Key.Key_Space and not ev.isAutoRepeat():
            self._space_pressed = False
            self._space_panning = False
            self._space_pan_prev_point = None
            self._restore_space_pan_cursor()
            ev.accept()
            return
        if (
            key == QtCore.Qt.Key.Key_Alt
            and self.editing()
            and not ev.isAutoRepeat()
        ):
            self._vertex_erasing = False
            self.override_cursor(CURSOR_DEFAULT)
            ev.accept()
            return
        if self.drawing():
            if (
                key == QtCore.Qt.Key.Key_Shift
                and self.create_mode in ["rectangle", "rotation"]
                and self.current
            ):
                self._sync_drawing_line(
                    self.prev_move_point,
                    modifiers & ~QtCore.Qt.KeyboardModifier.ShiftModifier,
                )
                self.update()
            if modifiers == QtCore.Qt.KeyboardModifier.NoModifier:
                self.snapping = True
        elif self.editing():
            # NOTE: Temporary fix to avoid ValueError
            # when the selected shape is not in the shapes list
            if (
                (self.moving_shape or self.rotating_shape)
                and self.selected_shapes
                and self.selected_shapes[0] in self.shapes
            ):
                index = self.shapes.index(self.selected_shapes[0])
                if (
                    self.shapes_backups
                    and index < len(self.shapes_backups[-1])
                    and self.shapes_backups[-1][index].points
                    != self.shapes[index].points
                ):
                    self.store_shapes(label=self.tr("Edit geometry"))
                    if self.moving_shape:
                        self.shape_moved.emit()
                    if self.rotating_shape:
                        self.shape_rotated.emit()

                if self.moving_shape:
                    self.moving_shape = False
                    self.update()
                if self.rotating_shape:
                    self.rotating_shape = False
                    self.update()

    def set_last_label(self, text, flags, group_id):
        """Set label and flags for last shape"""
        assert text
        if self.is_auto_labeling:
            self.shapes[-1].label = self.auto_labeling_mode.edit_mode
        else:
            self.shapes[-1].label = text
        self.shapes[-1].flags = flags
        self.shapes[-1].group_id = group_id
        self.pop_undo_snapshot()
        self.store_shapes(label=self.tr("Add object"))
        return self.shapes[-1]

    def undo_last_line(self):
        """Undo last line"""
        assert self.shapes
        self.current = self.shapes.pop()
        self.current.set_open()
        if self.create_mode in ["polygon", "linestrip", "quadrilateral"]:
            self.line.points = [self.current[-1], self.current[0]]
        elif self.create_mode in [
            "rectangle",
            "line",
            "circle",
            "rotation",
            "cuboid",
        ]:
            self.current.points = self.current.points[0:1]
        elif self.create_mode == "point":
            self.current = None
        self.drawing_polygon.emit(True)

    def undo_last_point(self):
        """Undo last point"""
        if not self.current or self.current.is_closed():
            return
        self.current.pop_point()
        if len(self.current) > 0:
            self.line[0] = self.current[-1]
        else:
            self.current = None
            self._brush_drawing = False
            self.drawing_polygon.emit(False)
        self.update()

    def load_pixmap(self, pixmap, clear_shapes=True):
        """Load pixmap"""
        self.cancel_brush_mode()
        self._clear_magic_wand_preview()
        self._magic_wand_source = None
        self.pixmap = pixmap
        if clear_shapes:
            self.shapes = []
            self.evaluation_shapes = []
            self.visible.clear()
        self.update()

    def load_shapes(self, shapes, replace=True):
        """Load shapes"""
        self.cancel_brush_mode()
        self._clear_magic_wand_preview()
        if replace:
            self.shapes = list(shapes)
        else:
            self.shapes.extend(shapes)
        self.store_shapes()
        self.current = None
        self._brush_drawing = False
        self.h_shape = None
        self.h_vertex = None
        self.h_edge = None
        self.h_cuboid_face = None
        self._selected_group_id = None
        self._hovered_group_id = None
        self.update()

    def set_shape_visible(self, shape, value):
        """Set visibility for a shape"""
        self.visible[shape] = value
        self.update()

    def set_evaluation_shapes(self, shapes):
        """Show read-only model predictions on the canvas."""
        self._evaluation_overlay.set_shapes(shapes)
        self.update()

    def clear_evaluation_shapes(self):
        """Remove the evaluation overlay."""
        if self.evaluation_shapes:
            self._evaluation_overlay.clear()
            self.update()

    @property
    def evaluation_shapes(self):
        """Read-only model predictions (never part of ``shapes``)."""
        return self._evaluation_overlay.shapes

    @evaluation_shapes.setter
    def evaluation_shapes(self, shapes):
        self._evaluation_overlay.shapes = list(shapes or [])

    @property
    def show_evaluation_predictions(self):
        """Whether the read-only evaluation overlay is painted."""
        return self._evaluation_overlay.visible

    @show_evaluation_predictions.setter
    def show_evaluation_predictions(self, value):
        self._evaluation_overlay.visible = bool(value)

    def current_cursor(self):
        """Current cursor"""
        cursor = QtWidgets.QApplication.overrideCursor()
        cursor = cursor.shape() if cursor else None

        return cursor

    def override_cursor(self, cursor):
        """Override cursor"""
        current_cursor = self.current_cursor()
        cursor_shape = (
            cursor.shape() if isinstance(cursor, QtGui.QCursor) else cursor
        )
        if current_cursor != cursor_shape:
            self._cursor = cursor
            if current_cursor is None:
                QtWidgets.QApplication.setOverrideCursor(cursor)
            else:
                QtWidgets.QApplication.changeOverrideCursor(cursor)

    def restore_cursor(self):
        """Restore override cursor"""
        QtWidgets.QApplication.restoreOverrideCursor()

    def reset_state(self):
        """Clear shapes and pixmap"""
        if QtWidgets.QWidget.mouseGrabber() is self:
            self.releaseMouse()
        self._rotation_drag_shape = None
        self._rotation_drag_prev_angle = None
        self._rotation_release_pending = False
        self.rotating_shape = False
        self._clear_space_pan_state()
        self.pan_offset = QtCore.QPointF()
        self._right_pan_start = None
        self._right_pan_prev_point = None
        self._right_panning = False
        self.restore_cursor()
        self.pixmap = None
        self.selected_relation = None
        self.preview_relation = None
        self._relation_press_active = False
        self.shapes_backups = []
        self.relations_backups = []
        self.undo_labels = []
        self._pending_undo_label = None
        self.is_move_editing = False
        self.compare_pixmap = None
        self.evaluation_shapes = []
        self._selected_group_id = None
        self._hovered_group_id = None
        self.update()

    def set_cross_line(self, show, width, color, opacity):
        """Set cross line options"""
        self.cross_line_show = show
        self.cross_line_width = width
        self.cross_line_color = color
        self.cross_line_opacity = opacity
        self.update()

    def _cross_line_pen(self) -> QtGui.QPen:
        pen = QtGui.QPen(QtGui.QColor(self.cross_line_color))
        pen.setWidthF(float(self.cross_line_width))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        return pen

    def _cross_line_rect(self) -> QtCore.QRectF:
        return QtCore.QRectF(
            self.transform_pos(QtCore.QPointF()),
            self.transform_pos(QtCore.QPointF(self.width(), self.height())),
        )

    def gen_new_group_id(self):
        """Generate new shape's group_id based on current shapes"""
        max_group_id = 0
        for shape in self.shapes:
            if shape.group_id is not None:
                max_group_id = max(max_group_id, shape.group_id)
        return max_group_id + 1

    def merge_group_ids(self, group_ids, new_group_id):
        """Merge multiple shapes' group_id into a new one"""
        for shape in self.shapes:
            if shape.group_id in group_ids:
                shape.group_id = new_group_id

    def group_selected_shapes(self):
        """Group selected shapes"""
        if len(self.selected_shapes) == 0:
            return

        # List all group ids for selected shapes
        group_ids = set()
        has_non_group_shape = False
        for shape in self.selected_shapes:
            if shape.group_id is not None:
                group_ids.add(shape.group_id)
            else:
                has_non_group_shape = True

        # If there is at least 1 shape having a group id,
        # use that id as the new group id. Otherwise, generate a new group_id
        new_group_id = None
        if len(group_ids) > 0:
            new_group_id = min(group_ids)
        else:
            new_group_id = self.gen_new_group_id()

        # Merge group ids
        if len(group_ids) > 1:
            self.merge_group_ids(
                group_ids=group_ids, new_group_id=new_group_id
            )
        # Assign new_group_id to non-group shapes
        if has_non_group_shape:
            for shape in self.selected_shapes:
                if shape.group_id is None:
                    shape.group_id = new_group_id

        self.update()

    def ungroup_selected_shapes(self):
        """Ungroup selected shapes"""
        if len(self.selected_shapes) == 0:
            return

        # List all group ids for selected shapes
        group_ids = set()
        for shape in self.selected_shapes:
            if shape.group_id is not None:
                group_ids.add(shape.group_id)

        for group_id in group_ids:
            for shape in self.shapes:
                if shape.group_id == group_id:
                    shape.group_id = None

        self.update()
