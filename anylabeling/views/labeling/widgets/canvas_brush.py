"""Paint/erase brush-edit tool for the labeling canvas.

The tool owns mask history, target lifecycle, gesture handlers and live brush
overlays.  It reaches the canvas through its host object for shared document
state, signals, history and compatibility wrappers.  It must not import
:mod:`canvas`.
"""

import copy
from uuid import uuid4

import numpy as np
from PyQt6 import QtCore, QtGui
from PyQt6.QtCore import Qt

from ..shape import Shape


class BrushEditTool:
    """State machine for editing one shape through a rasterized mask."""

    def __init__(self, host):
        self.host = host
        self._brush_target_shape = None
        self._brush_original_shape = None
        self._prev_brush_pos = None
        # shape -> (mask_version, outline_path)
        self._brush_overlay_cache = {}
        self._brush_modified = False
        self._brush_undo_stack = []
        self._brush_redo_stack = []
        self._brush_baseline_mask = None
        self._brush_stroke_dirty = False
        self._brush_press_pos = None
        self._brush_press_view = None
        self._brush_dragging = False
        self._brush_punch_mask = None
        self._brush_punch_path = None
        self._brush_punch_active = False
        # A few view pixels of movement turn a click into a brush stroke.
        self._brush_punch_tolerance = 3.0
        self._brush_hole_ring = None
        self._brush_hole_label = ""
        self._brush_hole_point = None
        self._brush_swallow_press = False
        self._brush_max_undo_steps = max(
            1, int(host.brush_config.get("max_undo_steps", 30))
        )
        self._brush_max_undo_bytes = (
            max(
                1,
                int(host.brush_config.get("max_undo_memory_mb", 128)),
            )
            * 1024
            * 1024
        )

    def __getattr__(self, name):
        """Read unchanged canvas state/methods without importing Canvas."""
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.host, name)


    def _ensure_brush_mask(self, shape: Shape) -> None:
        """Ensure ``shape`` owns an editable mask buffer.

        If the shape has no mask yet, one is rasterized from its current
        polygon points at the image resolution. The ``_brush_using_mask``
        flag is always set so the canvas renders the mask in place of the
        vector polygon.

        Args:
            shape: The shape being brush-edited.
        """
        if shape is None or self.pixmap is None:
            return
        if getattr(shape, "mask", None) is None:
            h, w = int(self.pixmap.height()), int(self.pixmap.width())
            shape.mask = self._shape_to_brush_mask(shape, h, w)
            shape._brush_mask_version = 0
        shape._brush_using_mask = True

    def _commit_brush_geometry(self, shape: Shape) -> tuple[bool, list]:
        """Convert the brush mask into one or more shapes.

        A stroke that severs the object into disconnected components splits
        it into several shapes: the original keeps the largest component and
        every other component becomes a copy with a fresh ``shape_id``.  All
        parts share a group id so the UI (and COCO export) still treats them
        as one physical object.

        Returns:
            ``(has_geometry, parts)`` where ``parts`` starts with ``shape``.
        """
        if shape is None or getattr(shape, "mask", None) is None:
            return False, []
        components = self._mask_components(shape.mask)
        if not components:
            shape.points = []
            shape.holes = []
            return False, []
        epsilon = self.brush_simplify_epsilon_px
        self._apply_component_to_shape(shape, components[0], epsilon)
        extras = []
        for component in components[1:]:
            extra = shape.copy()
            extra.other_data.pop("shape_id", None)
            extra._relation_identity = uuid4().hex
            extra.mask = None
            extra._brush_using_mask = False
            extra.selected = False
            extra.locked = False
            self._apply_component_to_shape(extra, component, epsilon)
            extras.append(extra)
        parts = [shape] + extras
        if extras:
            group_id = shape.group_id
            if group_id is None:
                group_id = self.gen_new_group_id()
            for part in parts:
                part.group_id = group_id
            self.shapes.extend(extras)
        self.host._bump_brush_version(shape)
        return True, parts

    def _invalidate_brush_cache(self, shape: Shape) -> None:
        """Drop the cached overlay image for ``shape``.

        Args:
            shape: The shape whose render cache is invalidated so the next
                paint regenerates it.
        """
        if shape is None:
            return
        self._brush_overlay_cache.pop(shape, None)

    def _bump_brush_version(self, shape: Shape) -> None:
        """Advance a shape's mask version and invalidate its cache.

        Args:
            shape: The shape whose rendered overlay must be refreshed.
        """
        shape._brush_mask_version = (
            int(getattr(shape, "_brush_mask_version", 0)) + 1
        )
        self.host._invalidate_brush_cache(shape)

    def _get_brush_render_data(
        self, shape: Shape
    ) -> QtGui.QPainterPath | None:
        """Build and cache the outline path for a mask.

        Args:
            shape: A shape currently rendered from its brush mask.

        Returns:
            A ``QPainterPath``, or ``None`` when the shape has no mask.
            Results are cached by mask version so repeated repaints between
            mask updates stay cheap.
        """
        if shape is None or getattr(shape, "mask", None) is None:
            return None
        version = int(getattr(shape, "_brush_mask_version", 0))
        cached = self._brush_overlay_cache.get(shape)
        if cached and cached[0] == version:
            return cached[1]

        mask = shape.mask
        if mask.dtype != np.uint8:
            mask = (mask > 0).astype(np.uint8) * 255
        if mask.ndim != 2:
            mask = mask.squeeze()

        outline_path = self._polylines_to_painter_path(
            self._mask_to_polylines(mask, include_holes=True)
        )

        self._brush_overlay_cache[shape] = (version, outline_path)
        return outline_path

    def _restore_brush_original_geometry(self, shape: Shape) -> None:
        """Restore geometry captured when brush editing started."""
        original = self._brush_original_shape
        if shape is None or original is None:
            return
        shape.shape_type = original.shape_type
        shape.points = [QtCore.QPointF(point) for point in original.points]
        shape.holes = [
            [QtCore.QPointF(point) for point in ring]
            for ring in original.holes
        ]
        shape.direction = original.direction
        shape.center = original.center
        shape.other_data = copy.deepcopy(original.other_data)

    def _brush_shape_allowed(self, shape) -> bool:
        """Whether ``shape`` can become an editable brush target."""
        return (
            shape is not None
            and shape.shape_type in self.BRUSH_SHAPE_TYPES
            and not shape.locked
            and getattr(shape, "visible", True)
            and self.is_visible(shape)
        )

    def _begin_brush_target(self, shape: Shape) -> None:
        """Capture a shape as the brush target and initialize its mask."""
        self._brush_target_shape = shape
        self._brush_original_shape = shape.copy()
        self._prev_brush_pos = None
        self._brush_modified = False
        self._brush_stroke_dirty = False
        self._brush_press_pos = None
        self._brush_press_view = None
        self._brush_dragging = False
        self._brush_swallow_press = False
        self._brush_hole_ring = None
        self._brush_hole_label = ""
        self._brush_hole_point = None
        self.host._clear_brush_punch()
        self.host._ensure_brush_mask(shape)
        self.host._invalidate_brush_cache(shape)
        mask = getattr(shape, "mask", None)
        if mask is not None:
            self._brush_baseline_mask = mask.copy()
            self._brush_undo_stack = [self._brush_baseline_mask.copy()]
            self._brush_redo_stack = []
        else:
            self._brush_baseline_mask = None
            self._brush_undo_stack = []
            self._brush_redo_stack = []

    def _select_brush_target(self, shape: Shape) -> None:
        """Make ``shape`` the only selected object and brush target."""
        for selected in self.selected_shapes:
            selected.selected = False
        shape.selected = True
        self.host.selected_shapes = [shape]
        self.host._begin_brush_target(shape)
        self.selection_changed.emit([shape])

    def _finalize_brush_target(self, target, cancel=False):
        """Commit or discard one target's mask.

        Returns ``(has_geometry, parts, modified)``.  ``parts[0]`` is the
        original shape; extra parts are the newly split shapes.  The method
        emits the same split/move/delete signals as the old exit path, but
        does not change brush mode, so it can be used when switching targets
        or creating a hole object without leaving the brush.
        """
        if target is None or getattr(target, "mask", None) is None:
            return True, ([target] if target is not None else []), False
        if self._brush_baseline_mask is not None and np.array_equal(
            target.mask, self._brush_baseline_mask
        ):
            self._brush_modified = False
        modified = self._brush_modified
        has_geometry = True
        parts = [target]
        if cancel or not modified:
            self.host._restore_brush_original_geometry(target)
        else:
            has_geometry, parts = self.host._commit_brush_geometry(target)
        target._brush_using_mask = False
        target.mask = None
        self.host._invalidate_brush_cache(target)
        for part in parts[1:]:
            part.mask = None
            part._brush_using_mask = False
            self.host._invalidate_brush_cache(part)
        if modified and not cancel:
            if not has_geometry and target in self.shapes:
                self.shapes.remove(target)
                self.host.selected_shapes = [
                    shape
                    for shape in self.selected_shapes
                    if shape is not target
                ]
                target.selected = False
            self.store_shapes(
                label=QtCore.QCoreApplication.translate(
                    "Canvas", "Edit brush"
                )
            )
            if has_geometry:
                if len(parts) > 1:
                    self.shapes_split.emit(parts)
                self.shape_moved.emit()
            else:
                self.shapes_deleted.emit([target])
        self._brush_modified = False
        return has_geometry, parts, modified

    def _flush_brush_target(self, keep_target=True) -> None:
        """Commit the current target while staying in brush mode.

        Used before switching to another object and before creating a new
        object from a hole, so auto-save never captures an uncommitted mask.
        """
        target = self._brush_target_shape
        if target is None:
            return
        has_geometry, _, _ = self.host._finalize_brush_target(target, cancel=False)
        self.host._clear_brush_punch()
        self._prev_brush_pos = None
        self._brush_press_pos = None
        self._brush_press_view = None
        self._brush_dragging = False
        self._brush_swallow_press = False
        self._brush_hole_ring = None
        self._brush_hole_label = ""
        self._brush_hole_point = None
        if (
            keep_target
            and has_geometry
            and target in self.shapes
            and self.host._brush_shape_allowed(target)
        ):
            self.host._select_brush_target(target)
        else:
            self._brush_target_shape = None
            self._brush_original_shape = None
            self._brush_baseline_mask = None
            self._brush_undo_stack = []
            self._brush_redo_stack = []
        self.brush_history_changed.emit(False)
        self.update()

    def _leave_brush_mode(self, cancel: bool) -> None:
        """Leave brush mode by committing or discarding mask changes."""
        target = self._brush_target_shape
        self.host.is_brush_mode = False
        self.host._clear_brush_punch()
        self.override_cursor(QtCore.Qt.CursorShape.ArrowCursor)
        self._prev_brush_pos = None
        self._brush_press_pos = None
        self._brush_press_view = None
        self._brush_dragging = False
        self._brush_swallow_press = False
        self._brush_hole_ring = None
        self._brush_hole_label = ""
        self._brush_hole_point = None
        self._brush_target_shape = None
        self.host.eraser_mode = False

        if target is not None:
            has_geometry, parts, modified = self.host._finalize_brush_target(
                target, cancel=cancel
            )
            if modified and not cancel and has_geometry and len(parts) > 1:
                # The label list needs one new row per extra part.
                self.host.selected_shapes = list(parts)
                for part in parts:
                    part.selected = True
                self.selection_changed.emit(list(parts))

        self._brush_modified = False
        self._brush_undo_stack = []
        self._brush_redo_stack = []
        self._brush_baseline_mask = None
        self._brush_original_shape = None
        self._brush_stroke_dirty = False
        self.brush_mode_changed.emit(False)
        self.brush_history_changed.emit(self.is_shape_restorable)
        self.update()

    def cancel_brush_mode(self) -> None:
        """Discard brush changes and restore the original geometry."""
        if self.is_brush_mode:
            self.host._leave_brush_mode(cancel=True)
        else:
            self.brush_mode_changed.emit(False)

    def set_brush_mode(self, enabled: bool, allow_pending: bool = False) -> None:
        """Enter or leave brush-edit mode.

        On enter the single selected supported shape (if any) is converted to
        a mask, a blank cursor is shown so the preview circle reads as the
        brush, and an undo baseline is captured.  With ``allow_pending=True``
        the brush may be armed without a selection; the first press on an
        unlocked supported shape then picks it as the target.  On exit the
        mask is converted back into simplified geometry, the shape is
        stored/saved when modified, and brush state is cleared.

        Args:
            enabled: ``True`` to enter brush mode, ``False`` to leave it.
            allow_pending: Allow entering without a selected shape.
        """
        if enabled:
            selected = self.selected_shapes
            valid_target = (
                len(selected) == 1
                and selected[0].shape_type in self.BRUSH_SHAPE_TYPES
                and not selected[0].locked
            )
            if not valid_target and not allow_pending:
                self.brush_mode_changed.emit(False)
                return
            self.set_editing(True)
            self.host.is_brush_mode = True
            self._brush_modified = False
            self.host._clear_brush_punch()
            self._brush_press_pos = None
            self._brush_press_view = None
            self._brush_dragging = False
            self._brush_swallow_press = False
            self._brush_hole_ring = None
            self._brush_hole_label = ""
            self._brush_hole_point = None
            self.override_cursor(QtCore.Qt.CursorShape.BlankCursor)
            self._brush_target_shape = None
            self._brush_original_shape = None
            self._prev_brush_pos = None
            self._brush_baseline_mask = None
            self._brush_undo_stack = []
            self._brush_redo_stack = []
            if valid_target:
                self.host._begin_brush_target(selected[0])
            self.brush_mode_changed.emit(True)
            self.brush_history_changed.emit(False)
            self.update()
            return

        self.host._leave_brush_mode(cancel=False)

    @staticmethod
    def _point_in_ring(point: QtCore.QPointF, ring) -> bool:
        """Whether ``point`` is inside a closed ring of QPointF vertices."""
        if len(ring) < 3:
            return False
        path = QtGui.QPainterPath()
        path.addPolygon(QtGui.QPolygonF(ring))
        path.closeSubpath()
        return path.contains(point)

    def _mask_hole_ring(self, mask: np.ndarray, pos: QtCore.QPointF):
        """Return the current mask hole ring containing ``pos`` (pixel coords)."""
        if mask is None:
            return None
        x = int(round(pos.x()))
        y = int(round(pos.y()))
        height, width = mask.shape[:2]
        if not (0 <= x < width and 0 <= y < height) or mask[y, x] != 0:
            return None
        for outer, holes in self._mask_components(mask):
            outer_ring = [
                QtCore.QPointF(float(px), float(py))
                for px, py in outer.reshape(-1, 2)
            ]
            if not self.host._point_in_ring(pos, outer_ring):
                continue
            for hole in holes:
                ring = [
                    QtCore.QPointF(float(px), float(py))
                    for px, py in hole.reshape(-1, 2)
                ]
                if self.host._point_in_ring(pos, ring):
                    return ring
        return None

    def _brush_material_at(self, pos: QtCore.QPointF):
        """Topmost editable shape whose current material contains ``pos``."""
        target = self._brush_target_shape
        for shape in reversed(self.shapes):
            if shape is target:
                if getattr(target, "mask", None) is not None:
                    x = int(round(pos.x()))
                    y = int(round(pos.y()))
                    height, width = target.mask.shape[:2]
                    if (
                        0 <= x < width
                        and 0 <= y < height
                        and target.mask[y, x] > 0
                    ):
                        return target
                    continue
                if self.host._brush_shape_allowed(shape) and shape.contains_point(
                    pos
                ):
                    return target
                continue
            if not self.host._brush_shape_allowed(shape):
                continue
            if shape.contains_point(pos):
                return shape
        return None

    def _brush_hole_at(self, pos: QtCore.QPointF):
        """Return ``(owner, ring)`` for an annotation hole containing ``pos``."""
        target = self._brush_target_shape
        for shape in reversed(self.shapes):
            if shape is target:
                if getattr(target, "mask", None) is not None:
                    ring = self.host._mask_hole_ring(target.mask, pos)
                    if ring is not None:
                        return target, ring
                continue
            if not self.host._brush_shape_allowed(shape):
                continue
            if shape.shape_type != "polygon":
                continue
            for ring in shape.holes:
                if self.host._point_in_ring(pos, ring):
                    return shape, [QtCore.QPointF(point) for point in ring]
        return None

    def _find_hole_ring(self, shape, point: QtCore.QPointF):
        """Find the shape hole containing ``point`` after a commit."""
        if shape is None or shape.shape_type != "polygon":
            return None
        for ring in shape.holes:
            if self.host._point_in_ring(point, ring):
                return [QtCore.QPointF(p) for p in ring]
        return None

    def _push_brush_undo_state(self) -> None:
        """Snapshot the current mask onto the brush undo stack.

        Called once per completed stroke. Consecutive duplicate states are
        skipped, the redo stack is cleared, and the stack is trimmed to
        ``_brush_max_undo_steps`` while preserving the baseline at index 0.
        """
        shape = self._brush_target_shape
        if shape is None or getattr(shape, "mask", None) is None:
            return
        mask = shape.mask
        if not self._brush_undo_stack:
            self._brush_undo_stack = [mask.copy()]
            self._brush_redo_stack = []
            return
        last = self._brush_undo_stack[-1]
        if last.shape == mask.shape and np.array_equal(last, mask):
            return
        self._brush_undo_stack.append(mask.copy())
        self._brush_redo_stack.clear()
        while len(self._brush_undo_stack) > self._brush_max_undo_steps + 1:
            del self._brush_undo_stack[1]
        while (
            len(self._brush_undo_stack) > 2
            and sum(state.nbytes for state in self._brush_undo_stack)
            > self._brush_max_undo_bytes
        ):
            del self._brush_undo_stack[1]
        self.brush_history_changed.emit(self.host.brush_can_undo())

    def brush_can_undo(self) -> bool:
        """Return whether a brush stroke is available to undo."""
        return self.is_brush_mode and len(self._brush_undo_stack) > 1

    def brush_can_redo(self) -> bool:
        """Return whether a brush stroke is available to redo."""
        return self.is_brush_mode and len(self._brush_redo_stack) > 0

    def _restore_brush_mask(self, mask: np.ndarray) -> None:
        """Apply a mask snapshot to the target shape and refresh it.

        Args:
            mask: The mask snapshot to restore onto the target shape.
        """
        shape = self._brush_target_shape
        shape.mask = mask.copy()
        self.host._bump_brush_version(shape)
        self._update_shape_points_from_mask(shape)
        if self._brush_baseline_mask is not None:
            self._brush_modified = not np.array_equal(
                shape.mask, self._brush_baseline_mask
            )
        self.update()

    def brush_undo(self) -> None:
        """Revert the target shape's mask to the previous stroke."""
        if not self.host.brush_can_undo():
            return
        shape = self._brush_target_shape
        if shape is None or getattr(shape, "mask", None) is None:
            return
        current = self._brush_undo_stack.pop()
        self._brush_redo_stack.append(current)
        self.host._restore_brush_mask(self._brush_undo_stack[-1])
        self.brush_history_changed.emit(self.host.brush_can_undo())
        self.brush_status.emit(
            QtCore.QCoreApplication.translate(
                "Canvas", "Undid: brush stroke"
            )
        )

    def brush_redo(self) -> None:
        """Re-apply the next stroke on the brush redo stack."""
        if not self.host.brush_can_redo():
            return
        shape = self._brush_target_shape
        if shape is None or getattr(shape, "mask", None) is None:
            return
        nxt = self._brush_redo_stack.pop()
        self._brush_undo_stack.append(nxt.copy())
        self.host._restore_brush_mask(nxt)
        self.brush_history_changed.emit(self.host.brush_can_undo())
        self.brush_status.emit(
            QtCore.QCoreApplication.translate(
                "Canvas", "Redid: brush stroke"
            )
        )

    def _clear_brush_punch(self) -> None:
        """Drop the pending click-to-punch preview."""
        self._brush_punch_mask = None
        self._brush_punch_path = None
        self._brush_punch_active = False

    def _start_brush_punch(self, pos: QtCore.QPointF) -> bool:
        """Preview the region a click at ``pos`` would subtract.

        The flood-selected color region is intersected with the current brush
        mask.  The click itself must land on the target's material: a click
        inside an existing hole is NOT a punch, because the hole's image color
        may connect to material elsewhere in the picture and would otherwise
        erase an unrelated part of the ring.
        """
        target = self._brush_target_shape
        if (
            target is None
            or getattr(target, "mask", None) is None
            or self.pixmap is None
        ):
            return False
        height, width = target.mask.shape
        x = int(round(pos.x()))
        y = int(round(pos.y()))
        if not (0 <= x < width and 0 <= y < height):
            return False
        if target.mask[y, x] == 0:
            return False
        try:
            region = self._compute_magic_wand_mask(
                self._magic_wand_image(),
                (x, y),
                self.magic_wand_default_threshold,
                self.magic_wand_luminance_weight,
            )
        except Exception:  # noqa: BLE001 - colour conversion can fail on odd pixmaps
            return False
        punch = np.where(
            (region > 0) & (target.mask > 0), 255, 0
        ).astype(np.uint8)
        if not punch.any():
            return False
        self._brush_punch_mask = punch
        self._brush_punch_path = self._polylines_to_painter_path(
            self._mask_to_polylines(punch, include_holes=True)
        )
        self._brush_punch_active = True
        return True

    def _commit_brush_punch(self) -> bool:
        """Subtract the previewed region from the mask and the geometry."""
        target = self._brush_target_shape
        punch = self._brush_punch_mask
        if target is None or punch is None or target.mask is None:
            self.host._clear_brush_punch()
            return False
        target.mask[punch > 0] = 0
        self.host._clear_brush_punch()
        self._brush_modified = True
        self._brush_stroke_dirty = True
        self._update_shape_points_from_mask(target, prune_mask=False)
        self.host._bump_brush_version(target)
        self.host._push_brush_undo_state()
        self.update()
        return True

    def _begin_hole_click(self, owner, ring, pos, ev) -> None:
        """Remember a click inside an annotation hole for release handling."""
        self._brush_hole_ring = [QtCore.QPointF(p) for p in ring]
        self._brush_hole_label = owner.label or ""
        self._brush_hole_point = QtCore.QPointF(pos)
        self._brush_press_pos = QtCore.QPointF(pos)
        self._brush_press_view = QtCore.QPointF(ev.position())
        self._brush_dragging = False
        self._brush_swallow_press = False
        self.host.eraser_mode = False
        self.host._clear_brush_punch()
        self.update()

    def _clear_brush_hole_click(self) -> None:
        """Forget a pending hole-click creation."""
        self._brush_hole_ring = None
        self._brush_hole_label = ""
        self._brush_hole_point = None

    def _brush_mouse_press(self, ev, pos: QtCore.QPointF) -> bool:
        """Handle a mouse press while brush mode is active.

        The press first resolves what is under the cursor on the annotation
        layer: another object switches the target (the switching click itself
        does not edit); a click in the target's hole arms "create a new object
        from this hole"; a click on material starts a punch preview or a
        Ctrl dab.  A click on empty space does nothing but still allows a
        drag to add material to the current target.

        Args:
            ev: The Qt mouse event.
            pos: Cursor position in image coordinates.

        Returns:
            ``True`` if the event was consumed by brush mode.
        """
        if ev.button() == QtCore.Qt.MouseButton.RightButton:
            return True
        if not (
            ev.button() == QtCore.Qt.MouseButton.LeftButton
            and self.editing()
        ):
            return False
        self._brush_swallow_press = False
        ctrl = bool(
            ev.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier
        )
        target = self._brush_target_shape
        material = self.host._brush_material_at(pos)
        if material is not None and material is not target:
            if target is not None:
                self.host._flush_brush_target(keep_target=False)
                self.host._select_brush_target(material)
                self._brush_swallow_press = True
                return True
            self.host._select_brush_target(material)
            target = material
        elif material is None:
            hole = self.host._brush_hole_at(pos)
            if hole is not None:
                owner, ring = hole
                if target is not None and owner is not target:
                    self.host._flush_brush_target(keep_target=False)
                    self.host._select_brush_target(owner)
                    self._brush_swallow_press = True
                    return True
                if not ctrl:
                    self.host._begin_hole_click(owner, ring, pos, ev)
                    return True
                if target is None:
                    self.brush_status.emit(
                        QtCore.QCoreApplication.translate(
                            "Canvas",
                            "Ctrl+click or Ctrl+drag erases an object; "
                            "click a hole to create a new object",
                        )
                    )
                    return True
            elif target is None:
                if not ctrl:
                    self.brush_status.emit(
                        QtCore.QCoreApplication.translate(
                            "Canvas",
                            "Click an unlocked object to edit with the brush",
                        )
                    )
                return True
        if target is None:
            target = self._brush_target_shape
        if target is None:
            return True
        self.host._ensure_brush_mask(target)
        self.host.eraser_mode = ctrl
        self._brush_press_pos = QtCore.QPointF(pos)
        self._brush_press_view = QtCore.QPointF(ev.position())
        self._brush_dragging = False
        self.host._clear_brush_punch()
        self.host._clear_brush_hole_click()
        if ctrl:
            # Ctrl+click keeps the historic single-dab erase.
            self._apply_brush_to_mask(
                target.mask,
                pos.x(),
                pos.y(),
                radius=max(1, int(round(self.brush_radius))),
                add=False,
            )
            self._prev_brush_pos = QtCore.QPointF(pos)
            self._brush_dragging = True
            self._brush_stroke_dirty = True
            self._brush_modified = True
            self.host._bump_brush_version(target)
        elif material is target:
            self.host._start_brush_punch(pos)
        self.update()
        return True

    def _brush_mouse_move(self, ev, pos: QtCore.QPointF) -> bool:
        """Handle mouse movement while brush mode is active.

        With the left button held, brush stamps are interpolated between
        the previous and current positions so fast drags leave no gaps.
        A press that stays within a few view pixels remains a click; moving
        turns a hole click into a normal add/erase stroke.

        Args:
            ev: The Qt mouse event.
            pos: Cursor position in image coordinates.

        Returns:
            ``True`` (brush mode always consumes movement events).
        """
        self.host.prev_move_point = pos
        self.host.eraser_mode = bool(
            ev.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier
        )
        target = self._brush_target_shape
        if self._brush_swallow_press:
            self.update()
            return True
        if (
            QtCore.Qt.MouseButton.LeftButton & ev.buttons()
        ) and (target is not None or self._brush_hole_ring is not None):
            if not self._brush_dragging:
                moved = (
                    QtCore.QPointF(ev.position())
                    - (self._brush_press_view or QtCore.QPointF(ev.position()))
                ).manhattanLength()
                if moved <= self._brush_punch_tolerance:
                    self.update()
                    return True
                self.host._clear_brush_punch()
                had_hole_click = self._brush_hole_ring is not None
                self.host._clear_brush_hole_click()
                self._brush_dragging = True
                if target is None:
                    self.update()
                    return True
                self._prev_brush_pos = (
                    QtCore.QPointF(self._brush_press_pos)
                    if self._brush_press_pos is not None
                    else QtCore.QPointF(pos)
                )
                self._apply_brush_to_mask(
                    target.mask,
                    self._prev_brush_pos.x(),
                    self._prev_brush_pos.y(),
                    radius=max(1, int(round(self.brush_radius))),
                    add=not self.eraser_mode,
                )
                if had_hole_click:
                    self.host.eraser_mode = False
            if target is None:
                self.update()
                return True
            self.host._ensure_brush_mask(target)
            add = not self.eraser_mode
            radius = max(1, int(round(self.brush_radius)))
            prev = self._prev_brush_pos
            if prev is None:
                self._apply_brush_to_mask(
                    target.mask, pos.x(), pos.y(), radius=radius, add=add
                )
            else:
                dx = pos.x() - prev.x()
                dy = pos.y() - prev.y()
                dist = float((dx * dx + dy * dy) ** 0.5)
                step = max(1.0, radius * 0.5)
                steps = int(dist // step) if dist > 0 else 0
                for i in range(steps + 1):
                    t = (i / steps) if steps > 0 else 1.0
                    x = prev.x() * (1 - t) + pos.x() * t
                    y = prev.y() * (1 - t) + pos.y() * t
                    self._apply_brush_to_mask(
                        target.mask, x, y, radius=radius, add=add
                    )
            self._prev_brush_pos = QtCore.QPointF(pos)
            self._brush_stroke_dirty = True
            self._brush_modified = True
            self.host._bump_brush_version(target)
        self.update()
        return True

    def _brush_mouse_release(self, ev) -> bool:
        """Finish a brush stroke, commit a punch, or exit the brush.

        A right release leaves brush mode.  A left release creates a new
        object from a clicked annotation hole, or commits a pending punch, or
        converts the mask to polygon points and snapshots an undo step for a
        drag stroke.

        Args:
            ev: The Qt mouse event.

        Returns:
            ``True`` if the event was consumed by brush mode.
        """
        if ev.button() == QtCore.Qt.MouseButton.RightButton:
            self.host.set_brush_mode(False)
            return True
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return False
        if self._brush_swallow_press:
            self._brush_swallow_press = False
            self._brush_press_pos = None
            self._brush_press_view = None
            self._brush_dragging = False
            return True
        if self._brush_hole_ring is not None:
            ring = [QtCore.QPointF(p) for p in self._brush_hole_ring]
            label = self._brush_hole_label
            point = self._brush_hole_point
            was_dragging = self._brush_dragging
            target = self._brush_target_shape
            self.host._clear_brush_hole_click()
            self._brush_press_pos = None
            self._brush_press_view = None
            self._brush_dragging = False
            self._prev_brush_pos = None
            if not was_dragging:
                if target is not None:
                    self.host._flush_brush_target(keep_target=True)
                    target = self._brush_target_shape
                    if target is not None and point is not None:
                        committed = self.host._find_hole_ring(target, point)
                        if committed is not None:
                            ring = committed
                self.brush_new_object_requested.emit(ring, label)
                self.update()
                return True
        target = self._brush_target_shape
        if target is None:
            return True
        if self._brush_punch_active:
            self.host._commit_brush_punch()
            self._brush_press_pos = None
            self._brush_press_view = None
            self._brush_dragging = False
            self._prev_brush_pos = None
            return True
        if getattr(target, "mask", None) is not None:
            self._update_shape_points_from_mask(target, prune_mask=False)
            if self._brush_stroke_dirty:
                self.host._push_brush_undo_state()
            self._brush_stroke_dirty = False
            self._prev_brush_pos = None
            self._brush_press_pos = None
            self._brush_press_view = None
            self._brush_dragging = False
            self.update()
            return True
        return False

    def _brush_key_press(self, ev) -> bool:
        """Handle brush-specific undo/redo shortcuts.

        ``Ctrl+Z`` undoes a stroke; ``Ctrl+Shift+Z`` and ``Ctrl+Y`` redo.

        Args:
            ev: The Qt key event.

        Returns:
            ``True`` if the shortcut was consumed by brush mode.
        """
        modifiers = ev.modifiers()
        key = ev.key()
        if key == QtCore.Qt.Key.Key_Escape:
            self.host.cancel_brush_mode()
            ev.accept()
            return True
        ctrl = bool(modifiers & QtCore.Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & QtCore.Qt.KeyboardModifier.ShiftModifier)
        if ctrl and key == QtCore.Qt.Key.Key_Z:
            if shift:
                self.host.brush_redo()
            else:
                self.host.brush_undo()
            ev.accept()
            return True
        if ctrl and key == QtCore.Qt.Key.Key_Y:
            self.host.brush_redo()
            ev.accept()
            return True
        return False

    def _paint_brush_overlays(self, p: QtGui.QPainter) -> None:
        """Paint live mask overlays for shapes being brush-edited.

        Args:
            p: The active painter, already translated/scaled to image space.
        """
        for shape in self.shapes:
            if not getattr(shape, "_brush_using_mask", False):
                continue
            if getattr(shape, "mask", None) is None or not shape.visible:
                continue
            outline_path = self.host._get_brush_render_data(shape)
            if outline_path is not None:
                outline_color = (
                    shape.select_line_color
                    if shape.selected
                    else shape.line_color
                )
                pen = QtGui.QPen(outline_color)
                pen.setWidthF(float(shape.line_width))
                pen.setCosmetic(True)
                if getattr(shape, "difficult", False):
                    pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                fill_color = QtGui.QColor(outline_color)
                fill_color.setAlpha(
                    round(self.mask_opacity * self.shape_opacity)
                )
                p.setBrush(fill_color)
                p.drawPath(outline_path)
        if self._brush_punch_active and self._brush_punch_path is not None:
            pen = QtGui.QPen(QtGui.QColor(255, 84, 84, 230))
            pen.setWidthF(float(self._brush_target_shape.line_width))
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(QtGui.QColor(255, 84, 84, 90))
            p.drawPath(self._brush_punch_path)

    def _paint_brush_cursor(self, p: QtGui.QPainter) -> None:
        """Draw the circular brush-size preview at the cursor.

        The circle is white while adding and red while erasing so the
        active modifier is obvious at a glance.

        Args:
            p: The active painter, already translated/scaled to image space.
        """
        if not self.is_brush_mode:
            return
        r = max(1.0, float(self.brush_radius))
        p.setOpacity(1.0)
        if self.eraser_mode:
            pen_color = QtGui.QColor(255, 100, 100, 255)
            fill_color = QtGui.QColor(255, 100, 100, 50)
        else:
            pen_color = QtGui.QColor(255, 255, 255, 255)
            fill_color = QtGui.QColor(255, 255, 255, 50)
        p.setPen(QtGui.QPen(pen_color, 2))
        p.setBrush(fill_color)
        p.drawEllipse(QtCore.QPointF(self.prev_move_point), r, r)
