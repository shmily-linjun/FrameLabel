"""Polygon ring geometry shared by exporters and the training materializer.

The annotation store keeps a real ``outer`` ring plus ``holes`` rings.  YOLO
TXT and COCO polygon segmentation cannot express holes, so exporters write a
single weakly-simple ring where every hole is connected to the outer ring by a
**zero-width bridge**.  Rasterizing that ring (``cv2.fillPoly``, pycocotools,
Qt's odd-even fill) reproduces the hole exactly: the bridge has no width, so it
contributes no pixels and no area.

Everything here is Qt-free, translation-free and side-effect free.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

Point = Sequence[float]
Ring = Sequence[Point]


def ring_area(points: Ring) -> float:
    """Return the absolute shoelace area of a closed ring."""

    if not points or len(points) < 3:
        return 0.0
    total = 0.0
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def _signed_area(points: Ring) -> float:
    if not points or len(points) < 3:
        return 0.0
    total = 0.0
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        total += x1 * y2 - x2 * y1
    return total / 2.0


def _normalize(ring: Iterable[Point]) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for point in ring:
        try:
            xy = (float(point[0]), float(point[1]))
        except (TypeError, ValueError, IndexError):
            continue
        if not all(math.isfinite(value) for value in xy):
            continue
        if not points or points[-1] != xy:
            points.append(xy)
    while len(points) > 1 and points[0] == points[-1]:
        points.pop()
    return points


def _point_in_ring(point: tuple[float, float], ring: Ring) -> bool:
    x, y = point
    inside = False
    count = len(ring)
    if count < 3:
        return False
    for index in range(count):
        x1, y1 = ring[index]
        x2, y2 = ring[(index + 1) % count]
        if (y1 > y) != (y2 > y):
            crossing = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing:
                inside = not inside
    return inside


def _orientation(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_cross(a, b, c, d) -> bool:
    """Return whether two open segments properly cross.

    Segments sharing an endpoint or touching only at an endpoint are not
    crossings: bridges start and end on ring vertices by construction.
    """

    if a in (c, d) or b in (c, d):
        return False
    o1 = _orientation(a, b, c)
    o2 = _orientation(a, b, d)
    o3 = _orientation(c, d, a)
    o4 = _orientation(c, d, b)
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)


def _distance_sq(a, b) -> float:
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    return dx * dx + dy * dy


def _material_rings(outer: Ring, holes: Sequence[Ring]) -> list[Ring]:
    return [outer, *holes]


def _bridge_is_clear(
    start: Point,
    end: Point,
    outer: Ring,
    holes: Sequence[Ring],
    result_ring: Ring,
) -> bool:
    """Check a candidate bridge stays in the material.

    A bridge is usable when it does not cross an unrelated ring edge and a
    few sample points along it are inside the outer ring and outside every
    hole.  The zero-width bridge itself never becomes material or background.
    """

    if start == end:
        return False
    rings = _material_rings(outer, holes)
    for ring in rings:
        count = len(ring)
        for index in range(count):
            edge_start = ring[index]
            edge_end = ring[(index + 1) % count]
            if start in (edge_start, edge_end) or end in (
                edge_start,
                edge_end,
            ):
                continue
            if _segments_cross(start, end, edge_start, edge_end):
                return False
    for index in range(len(result_ring)):
        edge_start = result_ring[index]
        edge_end = result_ring[(index + 1) % len(result_ring)]
        if start in (edge_start, edge_end) or end in (
            edge_start,
            edge_end,
        ):
            continue
        if _segments_cross(start, end, edge_start, edge_end):
            return False
    for step in (0.15, 0.35, 0.5, 0.65, 0.85):
        sample = (
            start[0] + (end[0] - start[0]) * step,
            start[1] + (end[1] - start[1]) * step,
        )
        if not _point_in_ring(sample, outer):
            return False
        if any(_point_in_ring(sample, hole) for hole in holes):
            return False
    return True


def _attach(result: list, hole: list, result_index: int, hole_index: int) -> list:
    """Insert ``hole`` into ``result`` with a zero-width bridge.

    The path goes ``result[i] -> hole[j] -> (around the hole) -> hole[j] ->
    result[i]``, so both the bridge and the hole entry point appear twice.
    """

    bridge_in = [hole[hole_index]] + hole[hole_index + 1 :] + hole[: hole_index + 1]
    return (
        result[: result_index + 1]
        + bridge_in
        + result[result_index:]
    )


def holes_to_slit(outer: Ring, holes: Sequence[Ring] | None = None) -> list:
    """Return a single ring equivalent to ``outer`` minus ``holes``.

    The result is a weakly-simple polygon: zero-width bridges connect every
    hole to the material ring.  Its shoelace area equals
    ``ring_area(outer) - sum(ring_area(hole))`` and rasterizing it with the
    odd-even rule reproduces the hole.

    Holes are inserted nearest-first; a candidate bridge must not cross
    another edge and must stay inside the material.  If no candidate passes
    (degenerate or self-intersecting input), the nearest candidate is used so
    the hole is not silently dropped.
    """

    result = _normalize(outer)
    if len(result) < 3:
        return result
    outer_signed = _signed_area(result)
    pending: list[list] = []
    for raw_hole in holes or []:
        hole = _normalize(raw_hole)
        if len(hole) < 3:
            continue
        # Opposite winding to the outer ring keeps the shoelace area a
        # subtraction; the odd-even fill does not depend on winding.
        if _signed_area(hole) * outer_signed > 0:
            hole.reverse()
        if not _point_in_ring(hole[0], result):
            continue
        pending.append(hole)
    if not pending:
        return result

    outer_ring = list(result)
    while pending:
        candidates = []
        for hole_index, hole in enumerate(pending):
            for result_index, start in enumerate(result):
                for hole_point_index, end in enumerate(hole):
                    candidates.append(
                        (
                            _distance_sq(start, end),
                            hole_index,
                            result_index,
                            hole_point_index,
                        )
                    )
        candidates.sort(key=lambda item: item[0])
        chosen = None
        for _, hole_index, result_index, hole_point_index in candidates:
            hole = pending[hole_index]
            others = [
                item for index, item in enumerate(pending) if index != hole_index
            ]
            if _bridge_is_clear(
                result[result_index],
                hole[hole_point_index],
                outer_ring,
                others,
                result,
            ):
                chosen = (hole_index, result_index, hole_point_index)
                break
        if chosen is None:
            _, hole_index, result_index, hole_point_index = candidates[0]
            chosen = (hole_index, result_index, hole_point_index)
        hole_index, result_index, hole_point_index = chosen
        hole = pending.pop(hole_index)
        result = _attach(result, hole, result_index, hole_point_index)
    return result
