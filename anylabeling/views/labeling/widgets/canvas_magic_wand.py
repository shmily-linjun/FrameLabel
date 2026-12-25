"""Thresholded flood-selection (magic wand) tool for the canvas.

The tool owns the in-progress selection state and reaches the canvas through
its host object for pixmap access, dirty notifications, polygon conversion and
public wrappers.  It must not import :mod:`canvas`.
"""

import math

import cv2
import numpy as np
from PyQt6 import QtCore, QtGui

from ..shape import Shape


class MagicWandTool:
    """State machine for the canvas magic-wand mode."""

    def __init__(self, host):
        self.host = host
        self._magic_wand_active = False
        self._magic_wand_source = None
        self._magic_wand_distance = None
        self._magic_wand_seed = None
        self._magic_wand_anchor = None
        self._magic_wand_threshold = host.magic_wand_default_threshold
        self._magic_wand_mask = None
        self._magic_wand_path = None

    def __getattr__(self, name):
        """Read unchanged canvas state/methods without importing Canvas."""
        return getattr(self.host, name)

    def image(self):
        """Return a cached contiguous RGB view of the current pixmap."""
        if self._magic_wand_source is None:
            image = self.pixmap.toImage().convertToFormat(
                QtGui.QImage.Format.Format_RGB888
            )
            height, width = image.height(), image.width()
            ptr = image.bits()
            ptr.setsize(image.sizeInBytes())
            rows = np.frombuffer(ptr, dtype=np.uint8).reshape(
                height, image.bytesPerLine()
            )
            rgb = rows[:, : width * 3].reshape(height, width, 3)
            self._magic_wand_source = np.array(
                rgb, dtype=np.uint8, copy=True, order="C"
            )
        return self._magic_wand_source

    def update_preview(self, threshold):
        """Recompute and display the selected region at a new threshold."""
        if self._magic_wand_seed is None:
            return
        self._magic_wand_threshold = max(0, min(255, int(threshold)))
        if self._magic_wand_distance is None:
            self._magic_wand_distance = (
                self.host._compute_magic_wand_distance(
                    self.host._magic_wand_image(),
                    self._magic_wand_seed,
                    self.magic_wand_luminance_weight,
                )
            )
        self._magic_wand_mask = self.host._connected_magic_wand_mask(
            self._magic_wand_distance,
            self._magic_wand_seed,
            self._magic_wand_threshold,
        )
        x, y, width, height = cv2.boundingRect(self._magic_wand_mask)
        self._magic_wand_path = self.host._polylines_to_painter_path(
            self.host._mask_to_polylines(
                self._magic_wand_mask[y : y + height, x : x + width],
                include_holes=True,
            )
        )
        self._magic_wand_path.translate(x, y)
        self.update()

    def start(self, pos, anchor):
        """Start a thresholded flood selection at an image position."""
        if self.out_off_pixmap(pos):
            return False
        self.host._clear_magic_wand_preview()
        self._magic_wand_active = True
        self._magic_wand_seed = (
            int(round(pos.x())),
            int(round(pos.y())),
        )
        self._magic_wand_anchor = QtCore.QPointF(anchor)
        self.host._update_magic_wand_preview(
            self.magic_wand_default_threshold
        )
        return True

    def drag(self, anchor):
        """Update tolerance from the distance to the press position."""
        if not self._magic_wand_active or self._magic_wand_anchor is None:
            return
        delta = anchor - self._magic_wand_anchor
        distance = math.hypot(delta.x(), delta.y())
        threshold = self.magic_wand_default_threshold + int(
            distance / self.magic_wand_drag_sensitivity
        )
        threshold = max(0, min(255, threshold))
        if threshold != self._magic_wand_threshold:
            self.host._update_magic_wand_preview(threshold)

    def clear_preview(self):
        """Clear an in-progress magic wand selection."""
        self._magic_wand_active = False
        self._magic_wand_seed = None
        self._magic_wand_anchor = None
        self._magic_wand_distance = None
        self._magic_wand_mask = None
        self._magic_wand_path = None
        self._magic_wand_threshold = self.magic_wand_default_threshold
        self.update()

    def finish(self):
        """Convert the current magic wand mask to a polygon shape."""
        mask = self._magic_wand_mask
        self.host._clear_magic_wand_preview()
        if mask is None:
            return False
        shape = Shape(shape_type="polygon")
        shape.mask = mask
        if not self.host._update_shape_points_from_mask(
            shape, self.magic_wand_simplify_epsilon_px
        ):
            return False
        shape.mask = None
        shape._brush_using_mask = False
        self.host.current = shape
        self.host.finalise()
        return True

    def set_enabled(self, enabled):
        """Enable or disable thresholded flood selection mode."""
        self.host._clear_magic_wand_preview()
        self.host.is_magic_wand_mode = bool(enabled)
        if not enabled:
            self._magic_wand_source = None

    def paint_overlay(self, painter):
        """Draw the live magic wand selection above the image."""
        if self._magic_wand_path is None or self._magic_wand_path.isEmpty():
            return
        painter.save()
        color = QtGui.QColor(
            0, 180, 255, int(round(self.magic_wand_opacity * 255))
        )
        outline = QtGui.QColor(255, 255, 255, 230)
        painter.setPen(
            QtGui.QPen(outline, 2.0 / max(self.scale, 1e-6))
        )
        painter.setBrush(color)
        painter.drawPath(self._magic_wand_path)
        painter.restore()
