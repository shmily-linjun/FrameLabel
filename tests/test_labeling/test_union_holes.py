"""T27: merging selected objects preserves holes or refuses unsafe merges.

The union command runs against the real ``Shape`` class and a minimal host
stub that mirrors the surface ``ShapeCommands.union_selection`` touches
(``canvas.selected_shapes``/``delete_selected``, ``add_label``,
``remove_labels``, ``set_dirty``, ``status``, ``tr``).  No window is created.
"""

import os
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6")

from PyQt6 import QtCore

from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.shape_commands import ShapeCommands

OUTER = [(20, 20), (100, 20), (100, 100), (20, 100)]
HOLE = [(40, 40), (40, 60), (60, 60), (60, 40)]
REJECT_MESSAGE = (
    "Cannot merge objects with holes together with rectangles; "
    "deselect the rectangles and try again."
)


def _polygon(points, holes=(), *, label="ring", shape_id=None):
    shape = Shape(label=label, shape_type="polygon", flags={})
    shape.points = [QtCore.QPointF(float(x), float(y)) for x, y in points]
    shape.holes = [
        [QtCore.QPointF(float(x), float(y)) for x, y in ring]
        for ring in holes
    ]
    if shape_id is not None:
        shape.other_data["shape_id"] = shape_id
    return shape


def _rectangle(xmin, ymin, xmax, ymax, *, label="box"):
    shape = Shape(label=label, shape_type="rectangle", flags={})
    shape.points = [
        QtCore.QPointF(xmin, ymin),
        QtCore.QPointF(xmax, ymin),
        QtCore.QPointF(xmax, ymax),
        QtCore.QPointF(xmin, ymax),
    ]
    return shape


def _ring_area(points):
    total = 0.0
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def _material_area(shape):
    outer = [(point.x(), point.y()) for point in shape.points]
    holes = [
        [(point.x(), point.y()) for point in ring] for ring in shape.holes
    ]
    return _ring_area(outer) - sum(_ring_area(ring) for ring in holes)


def _bbox(ring):
    xs = [point.x() for point in ring]
    ys = [point.y() for point in ring]
    return (min(xs), min(ys), max(xs), max(ys))


def _hole_bboxes(shape):
    return sorted(_bbox(ring) for ring in shape.holes)


class _Host:
    """Minimal LabelingWidget surface used by ``union_selection``."""

    def __init__(self, shapes):
        self.canvas = SimpleNamespace(
            selected_shapes=list(shapes),
            delete_selected=self._delete_selected,
        )
        self.added = []
        self.removed = []
        self.deleted = 0
        self.dirty = 0
        self.statuses = []
        self.actions = SimpleNamespace(on_shapes_present=[])

    def _delete_selected(self):
        self.deleted += 1
        removed = list(self.canvas.selected_shapes)
        self.canvas.selected_shapes = []
        return removed

    def add_label(self, shape):
        self.added.append(shape)

    def remove_labels(self, shapes):
        self.removed.extend(shapes)

    def set_dirty(self):
        self.dirty += 1

    def status(self, message):
        self.statuses.append(message)

    def tr(self, text):
        return text

    def no_shape(self):
        return False


def test_single_holed_polygon_keeps_its_hole():
    source = _polygon(OUTER, [HOLE], shape_id="original-id")
    host = _Host([source])

    ShapeCommands(host).union_selection()

    assert len(host.added) == 1
    merged = host.added[0]
    assert merged is not source
    assert merged.label == "ring"
    assert merged.shape_type == "polygon"
    assert "shape_id" not in merged.other_data
    assert merged._relation_identity != source._relation_identity
    # The hole survives: material area is outer minus hole, not the filled box.
    assert len(merged.holes) == 1
    hole_bboxes = _hole_bboxes(merged)
    assert hole_bboxes[0] == pytest.approx((40, 40, 60, 60), abs=0.01)
    assert _material_area(merged) == pytest.approx(80 * 80 - 20 * 20, abs=1)
    assert _bbox(merged.points) == pytest.approx(
        (20, 20, 100, 100), abs=0.01
    )
    assert host.removed == [source]
    assert host.deleted == 1
    assert host.dirty == 1
    assert host.statuses == []
    # The selected source object itself is not mutated before removal.
    assert _hole_bboxes(source) == [(40.0, 40.0, 60.0, 60.0)]


def test_union_keeps_uncovered_holes_of_two_polygons():
    left = _polygon(
        [(0, 0), (100, 0), (100, 100), (0, 100)],
        [[(20, 20), (40, 20), (40, 40), (20, 40)]],
    )
    right = _polygon(
        [(100, 0), (200, 0), (200, 100), (100, 100)],
        [[(150, 20), (170, 20), (170, 40), (150, 40)]],
    )
    host = _Host([left, right])

    ShapeCommands(host).union_selection()

    assert len(host.added) == 1
    merged = host.added[0]
    assert host.removed == [left, right]
    assert _bbox(merged.points) == pytest.approx((0, 0, 200, 100), abs=0.01)
    hole_bboxes = _hole_bboxes(merged)
    assert len(hole_bboxes) == 2
    assert hole_bboxes[0] == pytest.approx((20, 20, 40, 40), abs=0.01)
    assert hole_bboxes[1] == pytest.approx((150, 20, 170, 40), abs=0.01)
    assert _material_area(merged) == pytest.approx(200 * 100 - 2 * 20 * 20, abs=1)
    assert host.dirty == 1


def test_union_hole_covered_by_another_shape_disappears():
    ring = _polygon(
        [(0, 0), (100, 0), (100, 100), (0, 100)],
        [[(40, 40), (60, 40), (60, 60), (40, 60)]],
    )
    plug = _polygon([(40, 40), (60, 40), (60, 60), (40, 60)])
    host = _Host([ring, plug])

    ShapeCommands(host).union_selection()

    merged = host.added[0]
    # The second object fills the hole, so the union of material has no hole.
    assert merged.holes == []
    assert _material_area(merged) == pytest.approx(100 * 100, abs=1)
    assert _bbox(merged.points) == pytest.approx((0, 0, 100, 100), abs=0.01)


@pytest.mark.parametrize("big_first", [True, False])
def test_union_keeps_only_the_largest_component_and_its_holes(big_first):
    big = _polygon(
        [(0, 0), (100, 0), (100, 100), (0, 100)],
        [[(20, 20), (40, 20), (40, 40), (20, 40)]],
    )
    small = _polygon([(200, 200), (240, 200), (240, 240), (200, 240)])
    selected = [big, small] if big_first else [small, big]
    host = _Host(selected)

    with mock.patch(
        "anylabeling.views.labeling.shape_commands.logger"
    ) as logger:
        ShapeCommands(host).union_selection()

    merged = host.added[0]
    # Legacy rule: only the largest connected component is kept.  The small
    # object is discarded with any holes it might have had; the big object's
    # hole survives.
    assert _bbox(merged.points) == pytest.approx((0, 0, 100, 100), abs=0.01)
    assert len(merged.holes) == 1
    assert _material_area(merged) == pytest.approx(100 * 100 - 20 * 20, abs=1)
    logger.info.assert_called_once()


@pytest.mark.parametrize("rectangle_first", [False, True])
def test_union_rejects_holes_together_with_rectangles(rectangle_first):
    holed = _polygon(OUTER, [HOLE])
    rectangle = _rectangle(10, 10, 150, 150, label="box")
    selected = (
        [rectangle, holed] if rectangle_first else [holed, rectangle]
    )
    before = [shape.to_dict() for shape in selected]
    host = _Host(selected)

    with mock.patch(
        "anylabeling.views.labeling.shape_commands.logger"
    ) as logger:
        ShapeCommands(host).union_selection()

    # Nothing is modified, removed or marked dirty; the selection is intact.
    assert host.added == []
    assert host.removed == []
    assert host.deleted == 0
    assert host.dirty == 0
    assert host.canvas.selected_shapes == selected
    assert [shape.to_dict() for shape in selected] == before
    assert host.statuses == [REJECT_MESSAGE]
    assert "holes" in host.statuses[0]
    assert "rectangles" in host.statuses[0]
    logger.warning.assert_not_called()
    assert logger.info.call_count == 1


def test_union_without_holes_keeps_rectangle_bbox_behaviour():
    first = _rectangle(10, 10, 50, 40)
    second = _rectangle(30, 20, 80, 60)
    host = _Host([first, second])

    ShapeCommands(host).union_selection()

    merged = host.added[0]
    assert merged.shape_type == "rectangle"
    assert [(point.x(), point.y()) for point in merged.points] == [
        (10.0, 10.0),
        (80.0, 10.0),
        (80.0, 60.0),
        (10.0, 60.0),
    ]
    assert merged.holes == []
    assert host.removed == [first, second]
    assert host.dirty == 1


def test_union_without_holes_keeps_polygon_merge_behaviour():
    first = _polygon([(10, 10), (60, 10), (60, 60), (10, 60)])
    second = _polygon([(40, 40), (90, 40), (90, 90), (40, 90)])
    host = _Host([first, second])

    ShapeCommands(host).union_selection()

    merged = host.added[0]
    assert merged.shape_type == "polygon"
    assert merged.holes == []
    assert _bbox(merged.points) == pytest.approx((10, 10, 90, 90), abs=0.01)
    # Two 50x50 squares overlapping in 20x20: 5000 - 400 = 4600.
    assert _material_area(merged) == pytest.approx(4600, abs=1)
    assert len(merged.points) > 4


def test_union_without_holes_keeps_rectangle_bbox_for_mixed_selection():
    rectangle = _rectangle(10, 10, 50, 40)
    polygon = _polygon([(100, 100), (150, 100), (150, 150), (100, 150)])
    host = _Host([rectangle, polygon])

    ShapeCommands(host).union_selection()

    merged = host.added[0]
    # Legacy behaviour: a rectangle in the selection merges by rectangle bbox.
    assert [(point.x(), point.y()) for point in merged.points[:4]] == [
        (10.0, 10.0),
        (50.0, 10.0),
        (50.0, 40.0),
        (10.0, 40.0),
    ]
    assert merged.holes == []


def test_union_returns_early_when_a_selected_shape_is_locked():
    locked = _polygon(OUTER, [HOLE])
    locked.locked = True
    rectangle = _rectangle(10, 10, 50, 40)
    host = _Host([locked, rectangle])

    with mock.patch(
        "anylabeling.views.labeling.shape_commands.logger"
    ) as logger:
        ShapeCommands(host).union_selection()

    assert host.added == []
    assert host.removed == []
    assert host.dirty == 0
    assert host.statuses == []
    assert host.canvas.selected_shapes == [locked, rectangle]
    logger.info.assert_not_called()
    logger.warning.assert_not_called()
