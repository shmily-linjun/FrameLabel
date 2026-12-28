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


def _stack_split_ring(
    ring: Sequence[tuple[float, float]],
) -> tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]:
    """Split a weakly-simple ring into its material path and closed sub-loops.

    A ring written by :func:`holes_to_slit` looks like
    ``... A, X, hole..., X, A, next ...``.  Walking the ring with a stack of
    open vertices, a repeated vertex closes the loop between the two
    occurrences: a loop with at least three distinct points and a non-zero
    area is treated as a hole, while a two-point back-and-forth (``A, X, A``)
    is the zero-width bridge and is dropped.  The remaining stack is the
    outer ring.  This also covers holes attached to a previously inserted
    hole or bridge and multiple holes attached at the same point.

    The result is *not* validated here; :func:`split_slit_ring` checks it
    before accepting it.
    """

    stack: list[tuple[float, float]] = []
    positions: dict[tuple[float, float], int] = {}
    holes: list[list[tuple[float, float]]] = []
    for point in ring:
        index = positions.get(point)
        if index is None:
            positions[point] = len(stack)
            stack.append(point)
            continue
        loop = stack[index:]
        for dropped in stack[index + 1 :]:
            del positions[dropped]
        del stack[index + 1 :]
        if len(loop) >= 3 and ring_area(loop) > 0:
            holes.append(loop)
    return stack, holes


def _split_is_valid(
    outer: Sequence[tuple[float, float]],
    holes: Sequence[Sequence[tuple[float, float]]],
) -> bool:
    """Return whether ``outer`` + ``holes`` is a sound material description.

    The outer ring must be simple, every hole must lie inside it, the holes
    must not overlap each other and the material area must stay positive.
    Shapely (a core dependency; imported lazily so plain rings never pay for
    it) validates all of that in one pass.  A self-intersecting or otherwise
    degenerate input makes the polygon invalid, which makes the caller fall
    back to the untouched ring instead of inventing holes.
    """

    if len(outer) < 3:
        return False
    outer_area = ring_area(outer)
    if outer_area <= 0:
        return False
    hole_area = 0.0
    for hole in holes:
        if len(hole) < 3:
            return False
        area = ring_area(hole)
        if area <= 0:
            return False
        hole_area += area
    if outer_area <= hole_area:
        return False
    # Re-export must keep every hole.  ``holes_to_slit`` only inserts a hole
    # whose first point is strictly inside the material; the caller rotates
    # hole rings so that holds.  Each inserted hole subtracts its shoelace
    # area, so a silently dropped hole shows up as a larger material area.
    reslit = holes_to_slit(outer, holes)
    expected_material = outer_area - hole_area
    if abs(ring_area(reslit) - expected_material) > max(
        1e-6, expected_material * 1e-9
    ):
        return False
    try:
        from shapely.geometry import Polygon
    except ImportError:  # pragma: no cover - shapely is a core dependency
        return False
    try:
        polygon = Polygon(outer, holes)
        if not polygon.is_valid:
            return False
        return polygon.area > 0
    except Exception:  # noqa: BLE001 - degenerate rings fall back to plain
        return False


def _rotate_hole_inside(
    hole: Sequence[tuple[float, float]],
    outer: Sequence[tuple[float, float]],
) -> list[tuple[float, float]] | None:
    """Rotate ``hole`` so its first point is strictly inside ``outer``.

    Exporters use the first hole point as the bridge anchor candidate;
    ``holes_to_slit`` ignores a hole whose first point tests outside the
    material.  A hole touching the outer ring at a vertex is valid geometry
    but its bridge entry may be that boundary vertex, so start the ring at
    another (strictly interior) vertex instead.  Returns ``None`` when no
    vertex is strictly inside.
    """

    for index, point in enumerate(hole):
        if _point_in_ring(point, outer):
            if index == 0:
                return list(hole)
            return list(hole[index:]) + list(hole[:index])
    return None


def split_slit_ring(points: Iterable[Point]) -> tuple[list, list[list]]:
    """Recover ``(outer, holes)`` from a ring written by :func:`holes_to_slit`.

    This is the inverse of the zero-width bridge adapter used by the YOLO,
    COCO-polygon and VOC exporters: ``... A, X, hole..., X, A, next ...``
    becomes the outer ring (without the bridge vertices) plus one ring per
    hole (starting at the bridge entry ``X``).  Hole winding and start
    vertex are preserved as written; :func:`holes_to_slit` normalizes them
    again on export.

    A ring without repeated vertices is returned unchanged as
    ``(normalized_ring, [])``.  When a repeated vertex exists but the
    resulting decomposition is not a valid outer + holes description (a
    figure-eight, a self-overlapping ring, a zero-width spike, ...), the
    normalized input ring is returned with an empty hole list so ordinary
    self-intersecting / repeated-vertex polygons keep their previous
    meaning.  Only a validated split is returned with holes.

    Args:
        points: Ring coordinates as ``[(x, y), ...]`` (a closed or open
            sequence; the closing duplicate is ignored).

    Returns:
        ``(outer, holes)`` where ``outer`` is a list of ``(x, y)`` tuples and
        ``holes`` is a list of rings (each a list of ``(x, y)`` tuples).

    """

    ring = _normalize(points)
    if len(ring) < 3:
        return ring, []
    if len(set(ring)) == len(ring):
        # No repeated vertex: a plain ring can never contain a bridge.
        return ring, []
    outer, holes = _stack_split_ring(ring)
    if not holes:
        return ring, []
    # Keep hole starts inside the outer ring so a later export through
    # ``holes_to_slit`` accepts every hole again (holes touching the outer
    # ring at a vertex would otherwise lose their first point to the boundary
    # test and be dropped on re-export).
    rotated_holes = []
    for hole in holes:
        rotated = _rotate_hole_inside(hole, outer)
        if rotated is None:
            return ring, []
        rotated_holes.append(rotated)
    if not _split_is_valid(outer, rotated_holes):
        return ring, []
    return outer, rotated_holes


def slit_to_holes(points: Iterable[Point]) -> tuple[list, list[list]]:
    """Alias for :func:`split_slit_ring` (the inverse of ``holes_to_slit``)."""

    return split_slit_ring(points)
