"""Pure mask, contour and magic-wand algorithms used by the canvas.

The functions are stateless: mask caches, shape version counters and canvas
history stay in the Canvas.  No function in this module imports ``canvas``.
"""

import math

import cv2
import numpy as np
from PyQt6 import QtCore, QtGui


def compute_magic_wand_distance(image, seed, luminance_weight):
    """Return weighted perceptual color distances from a seed pixel."""
    height, width = image.shape[:2]
    x, y = seed
    if not (0 <= x < width and 0 <= y < height):
        return np.full((height, width), np.inf, dtype=np.float32)
    lab = cv2.cvtColor(image, cv2.COLOR_RGB2LAB).astype(np.float32)
    seed_color = lab[y, x].copy()
    lab -= seed_color
    weight = max(0.0, min(1.0, float(luminance_weight)))
    lab[..., 0] *= (100.0 / 255.0) * weight
    np.square(lab, out=lab)
    distance = lab[..., 0] + lab[..., 1]
    distance += lab[..., 2]
    return np.sqrt(distance, out=distance)


def connected_magic_wand_mask(distance, seed, threshold):
    """Return the seed-connected component within a color distance."""
    height, width = distance.shape
    x, y = seed
    if not (0 <= x < width and 0 <= y < height):
        return np.zeros((height, width), dtype=np.uint8)
    tolerance = max(0, min(255, int(threshold)))
    flood_mask = np.zeros((height + 2, width + 2), dtype=np.uint8)
    flags = (
        4
        | cv2.FLOODFILL_FIXED_RANGE
        | cv2.FLOODFILL_MASK_ONLY
        | (255 << 8)
    )
    cv2.floodFill(
        distance,
        flood_mask,
        (x, y),
        0,
        0,
        tolerance,
        flags,
    )
    return flood_mask[1:-1, 1:-1]


def compute_magic_wand_mask(image, seed, threshold, luminance_weight=0.5):
    """Return a perceptually similar connected region around a seed."""
    distance = compute_magic_wand_distance(image, seed, luminance_weight)
    return connected_magic_wand_mask(distance, seed, threshold)


def polylines_to_painter_path(polylines):
    """Convert mask contour polylines to a closed painter path."""
    path = QtGui.QPainterPath()
    for poly in polylines:
        if len(poly) < 3:
            continue
        path.moveTo(float(poly[0][0]), float(poly[0][1]))
        for x, y in poly[1:]:
            path.lineTo(float(x), float(y))
        path.closeSubpath()
    return path


def polygon_to_mask(points_xy, shape_hw, holes_xy=None):
    """Rasterize an outer ring and its interior rings into a mask."""
    h, w = shape_hw
    mask = np.zeros((h, w), dtype=np.uint8)
    if not points_xy:
        return mask
    pts = np.array(points_xy, dtype=np.int32).reshape((-1, 1, 2))
    cv2.fillPoly(mask, [pts], 255)
    for ring in holes_xy or []:
        hole = np.array(ring, dtype=np.int32).reshape((-1, 1, 2))
        if len(hole) >= 3:
            cv2.fillPoly(mask, [hole], 0)
    return mask


def mask_components(mask):
    """Return foreground components with their hole contours."""
    if mask is None:
        return []
    if mask.dtype != np.uint8:
        mask = (mask > 0).astype(np.uint8) * 255
    if mask.ndim != 2:
        mask = mask.squeeze()
    contours, hierarchy = cv2.findContours(
        mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    if hierarchy is None or not len(contours):
        return []
    hierarchy = hierarchy[0]
    components = []
    for index, contour in enumerate(contours):
        if contour is None or len(contour) < 3:
            continue
        if hierarchy[index][3] != -1:
            # Interior ring: attached to its exterior below.
            continue
        holes = []
        child = hierarchy[index][2]
        while child != -1:
            hole = contours[child]
            if hole is not None and len(hole) >= 3:
                holes.append(hole)
            child = hierarchy[child][0]
        components.append((contour, holes))
    components.sort(
        key=lambda item: float(cv2.contourArea(item[0])), reverse=True
    )
    return components


def mask_to_polylines(mask, include_holes=False):
    """Extract a mask's contours as polylines."""
    if mask is None:
        return []
    components = mask_components(mask)
    polylines = []
    for outer, holes in components:
        pts = outer.reshape(-1, 2)
        polylines.append([(int(x), int(y)) for x, y in pts])
        if include_holes:
            for hole in holes:
                hole_pts = hole.reshape(-1, 2)
                polylines.append(
                    [(int(x), int(y)) for x, y in hole_pts]
                )
    return polylines


def apply_brush_to_mask(mask, x, y, radius, add=True):
    """Stamp a filled circle onto a mask in place."""
    if mask is None:
        return mask
    cv2.circle(
        mask,
        (int(round(x)), int(round(y))),
        max(1, int(round(radius))),
        255 if add else 0,
        thickness=-1,
        lineType=cv2.LINE_8,
    )
    return mask


def simplify_contour(cnt, epsilon_px):
    """Simplify a contour with the Ramer-Douglas-Peucker algorithm."""
    if cnt is None or len(cnt) < 3:
        return []
    eps = max(0.0, float(epsilon_px))
    if eps == 0:
        pts = cnt.reshape(-1, 2)
        return [(int(x), int(y)) for x, y in pts]
    approx = cv2.approxPolyDP(cnt, eps, True)
    if approx is None or len(approx) < 3:
        return []
    pts = approx.reshape(-1, 2)
    return [(int(x), int(y)) for x, y in pts]


def shape_to_brush_mask(shape, height, width):
    """Rasterize a supported shape's current geometry into a mask."""
    if shape.shape_type == "circle" and len(shape.points) >= 2:
        mask = np.zeros((height, width), np.uint8)
        center = shape.points[0]
        dx = shape.points[1].x() - center.x()
        dy = shape.points[1].y() - center.y()
        radius = max(1, int(round(math.hypot(dx, dy))))
        cv2.ellipse(
            mask,
            (int(round(center.x())), int(round(center.y()))),
            (radius, radius),
            0,
            0,
            360,
            255,
            -1,
        )
        return mask
    points = [
        (int(round(point.x())), int(round(point.y())))
        for point in shape.points
    ]
    holes = [
        [
            (int(round(point.x())), int(round(point.y())))
            for point in ring
        ]
        for ring in shape.holes
    ]
    return polygon_to_mask(points, (height, width), holes)


def apply_component_to_shape(shape, component, epsilon):
    """Write one mask component (outer + holes) into ``shape``."""
    outer_contour, hole_contours = component
    outer = simplify_contour(outer_contour, epsilon)
    if len(outer) < 3:
        outer = [
            (int(x), int(y))
            for x, y in outer_contour.reshape(-1, 2)
        ]
    holes = []
    for hole_contour in hole_contours:
        ring = simplify_contour(hole_contour, epsilon)
        if len(ring) < 3:
            ring = [
                (int(x), int(y))
                for x, y in hole_contour.reshape(-1, 2)
            ]
        if len(ring) >= 3:
            holes.append(
                [
                    QtCore.QPointF(float(x), float(y))
                    for x, y in ring
                ]
            )
    shape.shape_type = "polygon"
    shape.points = [
        QtCore.QPointF(float(x), float(y)) for x, y in outer
    ]
    shape.holes = holes
    shape.close()


def update_shape_points_from_mask(shape, epsilon, prune_mask=True):
    """Rewrite ``shape.points``/``shape.holes`` from its mask.

    This function performs the pure conversion only.  The caller remains
    responsible for bumping the shape's mask version / clearing its render
    cache when the conversion succeeds.
    """
    if shape is None or getattr(shape, "mask", None) is None:
        return False
    components = mask_components(shape.mask)
    if not components:
        shape.points = []
        shape.holes = []
        return False
    apply_component_to_shape(shape, components[0], epsilon)
    if prune_mask:
        outer_contour, hole_contours = components[0]
        shape.mask.fill(0)
        cv2.fillPoly(shape.mask, [outer_contour], 255)
        for hole_contour in hole_contours:
            cv2.fillPoly(shape.mask, [hole_contour], 0)
    return True
