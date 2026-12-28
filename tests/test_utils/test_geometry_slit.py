"""Zero-width bridge adapter used by YOLO/COCO/VOC exporters (T27 import)."""

import math

import cv2
import numpy as np
import pytest
from shapely.geometry import Polygon

from anylabeling.services.formats.geometry import (
    holes_to_slit,
    ring_area,
    slit_to_holes,
    split_slit_ring,
)

OUTER = [(10, 10), (90, 10), (90, 90), (10, 90)]
HOLE = [(40, 40), (40, 60), (60, 60), (60, 40)]


def test_single_hole_slit_has_the_material_area():
    slit = holes_to_slit(OUTER, [HOLE])

    assert ring_area(slit) == pytest.approx(6400 - 400)
    filled = Polygon(slit).buffer(0)
    assert filled.is_valid
    assert filled.area == pytest.approx(6000)
    assert len(filled.interiors) == 1


def test_multiple_holes_are_all_kept():
    holes = [
        [(20, 20), (20, 30), (30, 30), (30, 20)],
        [(70, 70), (70, 80), (80, 80), (80, 70)],
    ]
    slit = holes_to_slit(OUTER, holes)

    assert ring_area(slit) == pytest.approx(6400 - 100 - 100)
    filled = Polygon(slit).buffer(0)
    assert len(filled.interiors) == 2
    assert sum(
        Polygon(interior).area for interior in filled.interiors
    ) == pytest.approx(200)


def test_no_holes_returns_the_outer_ring():
    assert holes_to_slit(OUTER, []) == [
        (float(x), float(y)) for x, y in OUTER
    ]
    assert holes_to_slit(OUTER, None) == [
        (float(x), float(y)) for x, y in OUTER
    ]


def test_hole_winding_is_normalized_so_area_subtracts():
    same_winding = list(reversed(HOLE))
    clockwise = holes_to_slit(OUTER, [HOLE])
    reversed_winding = holes_to_slit(OUTER, [same_winding])

    assert ring_area(clockwise) == pytest.approx(6000)
    assert ring_area(reversed_winding) == pytest.approx(6000)


def test_invalid_holes_are_ignored():
    slit = holes_to_slit(OUTER, [[(5, 5), (6, 6)], "bad"])

    assert ring_area(slit) == pytest.approx(6400)


def test_slit_rasterizes_with_a_real_hole():
    slit = holes_to_slit(OUTER, [HOLE])
    points = np.array(slit, dtype=np.int32)
    mask = np.zeros((100, 100), dtype=np.uint8)
    cv2.fillPoly(mask, [points], 1)

    assert mask[50, 50] == 0
    assert mask[50, 25] == 1


# ---------------------------------------------------------------------------
# T27: inverse of holes_to_slit (YOLO-seg / COCO-polygon export round trip)
# ---------------------------------------------------------------------------


def _raster(ring):
    """Rasterize a ring with OpenCV's even-odd fill after shifting it positive."""

    xs = [point[0] for point in ring]
    ys = [point[1] for point in ring]
    min_x, min_y = min(xs), min(ys)
    width = int(math.ceil(max(xs) - min_x)) + 4
    height = int(math.ceil(max(ys) - min_y)) + 4
    mask = np.zeros((height, width), dtype=np.uint8)
    shifted = [
        (point[0] - min_x + 1, point[1] - min_y + 1) for point in ring
    ]
    cv2.fillPoly(mask, [np.array(shifted, dtype=np.int32)], 1)
    return mask


def _assert_roundtrip(outer, holes):
    """Re-export ``outer``/``holes`` and compare area, interiors and raster."""

    slit = holes_to_slit(outer, holes)
    recovered_outer, recovered_holes = split_slit_ring(slit)
    assert len(recovered_holes) == len(holes)
    assert len(recovered_outer) >= 3

    reslit = holes_to_slit(recovered_outer, recovered_holes)
    assert ring_area(reslit) == pytest.approx(ring_area(slit), abs=1e-6)
    original = Polygon(slit).buffer(0)
    recovered = Polygon(reslit).buffer(0)
    assert recovered.is_valid
    assert recovered.area == pytest.approx(original.area, abs=1e-6)
    assert len(recovered.interiors) == len(original.interiors) == len(holes)

    original_mask = _raster(slit)
    recovered_mask = _raster(reslit)
    assert original_mask.shape == recovered_mask.shape
    np.testing.assert_array_equal(original_mask, recovered_mask)
    return recovered_outer, recovered_holes


def test_split_ring_recovers_a_single_hole():
    outer, holes = _assert_roundtrip(OUTER, [HOLE])

    assert outer == [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)]
    assert len(holes) == 1
    assert sorted(holes[0]) == sorted(
        (float(x), float(y)) for x, y in HOLE
    )
    # The bridge entry vertex stays part of the hole ring.
    assert len(holes[0]) == len(HOLE)


@pytest.mark.parametrize("start", range(len(HOLE)))
@pytest.mark.parametrize("reverse", [False, True])
def test_split_ring_accepts_any_hole_start_and_winding(start, reverse):
    hole = HOLE[start:] + HOLE[:start]
    if reverse:
        hole = list(reversed(hole))

    _assert_roundtrip(OUTER, [hole])


def test_split_ring_recovers_holes_near_the_outer_boundary():
    near = [(12, 12), (12, 22), (22, 22), (22, 12)]
    outer, holes = _assert_roundtrip(OUTER, [near])

    assert outer == [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)]
    assert len(holes) == 1
    assert sorted(holes[0]) == sorted((float(x), float(y)) for x, y in near)


def test_split_ring_recovers_multiple_holes():
    holes = [
        [(20, 20), (20, 30), (30, 30), (30, 20)],
        [(70, 70), (70, 80), (80, 80), (80, 70)],
        [(70, 20), (70, 28), (78, 28), (78, 20)],
    ]
    outer, recovered = _assert_roundtrip(OUTER, holes)

    assert outer == [(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)]
    assert len(recovered) == 3
    assert sorted(
        tuple(sorted(ring)) for ring in recovered
    ) == sorted(
        tuple(sorted((float(x), float(y)) for x, y in ring)) for ring in holes
    )


def test_split_ring_roundtrips_a_concave_outer_and_concave_hole():
    concave_outer = [
        (0, 0),
        (100, 0),
        (100, 40),
        (40, 40),
        (40, 100),
        (0, 100),
    ]
    _assert_roundtrip(concave_outer, [[(10, 10), (30, 10), (30, 30), (10, 30)]])
    _assert_roundtrip(
        OUTER,
        [[(20, 20), (80, 20), (80, 80), (50, 40), (20, 80)]],
    )


def test_split_ring_accepts_holes_touching_each_other_at_a_vertex():
    holes = [
        [(20, 20), (40, 20), (40, 40), (20, 40)],
        [(40, 40), (60, 40), (60, 60), (40, 60)],
    ]
    outer, recovered = _assert_roundtrip(OUTER, holes)

    assert len(recovered) == 2
    assert len(outer) == 4


def test_split_ring_roundtrips_a_hole_touching_the_outer_ring_at_a_vertex():
    # The hole shares the (90, 90) outer corner; a triangle touching the
    # shell at one point is valid.  The recovered hole must start at an
    # interior vertex so holes_to_slit does not drop it on re-export.
    hole = [(50, 50), (90, 90), (50, 70)]
    _assert_roundtrip(OUTER, [hole])


def test_split_ring_falls_back_when_a_hole_vertex_reuses_an_outer_vertex():
    # The hole loop visits (10, 10) before the bridge closes, so the stack
    # cannot tell the loop apart from an outer self-touch.  No bogus split is
    # returned; the historical weak ring is kept instead.
    hole = [(50, 50), (10, 10), (50, 70)]
    slit = holes_to_slit(OUTER, [hole])
    outer, holes = split_slit_ring(slit)

    assert holes == []
    assert outer == [(float(x), float(y)) for x, y in slit]


def test_split_ring_restores_a_hand_written_slit_with_any_winding():
    # Same-winding hole loop: odd-even fill still treats it as a hole.
    same_winding = [
        (0, 0),
        (30, 30),
        (70, 30),
        (70, 70),
        (30, 70),
        (30, 30),
        (0, 0),
        (100, 0),
        (100, 100),
        (0, 100),
    ]
    outer, holes = split_slit_ring(same_winding)

    assert outer == [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    assert len(holes) == 1
    assert sorted(holes[0]) == sorted(
        [(30.0, 30.0), (70.0, 30.0), (70.0, 70.0), (30.0, 70.0)]
    )
    assert _raster(holes_to_slit(outer, holes)).shape == _raster(
        same_winding
    ).shape
    np.testing.assert_array_equal(
        _raster(holes_to_slit(outer, holes)), _raster(same_winding)
    )


def test_split_ring_returns_plain_rings_unchanged():
    outer = [(10, 10), (90, 10), (90, 90), (10, 90)]
    closed = list(outer) + [outer[0]]
    consecutive = [
        outer[0],
        outer[0],
        outer[1],
        outer[1],
        outer[2],
        outer[3],
    ]

    for ring in (outer, closed, consecutive):
        result_outer, holes = split_slit_ring(ring)
        assert holes == []
        assert result_outer == [(float(x), float(y)) for x, y in outer]


def test_split_ring_handles_short_and_non_finite_input():
    assert split_slit_ring([(0, 0), (1, 1)]) == (
        [(0.0, 0.0), (1.0, 1.0)],
        [],
    )
    ring = [(0, 0), (float("nan"), 1), (10, 0), (10, 10), (0, 10)]
    outer, holes = split_slit_ring(ring)
    assert holes == []
    assert outer == [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]


def test_split_ring_falls_back_for_a_figure_eight():
    figure_eight = [
        (0, 0),
        (50, 0),
        (50, 50),
        (50, 100),
        (100, 100),
        (100, 50),
        (50, 50),
        (0, 50),
    ]
    outer, holes = split_slit_ring(figure_eight)

    # Two touching material lobes are not an outer ring with a hole.
    assert holes == []
    assert outer == [
        (float(x), float(y)) for x, y in figure_eight
    ]


def test_split_ring_falls_back_when_holes_overlap():
    # Two holes sharing an edge merge into one region; the ring is not a
    # valid outer+holes description, so old plain-ring behaviour is kept.
    ring = [
        (10, 10),
        (20, 20),
        (40, 20),
        (40, 40),
        (20, 40),
        (20, 20),
        (10, 10),
        (60, 20),
        (60, 40),
        (40, 40),
        (40, 20),
        (60, 20),
        (10, 10),
        (90, 10),
        (90, 90),
        (10, 90),
    ]
    outer, holes = split_slit_ring(ring)

    assert holes == []
    assert outer == [(float(x), float(y)) for x, y in ring]


def test_split_ring_falls_back_for_self_touching_loops():
    # A loop drawn inside the outer ring, closed before the outer ring ends,
    # is not a bridge from holes_to_slit; keep the historical plain ring.
    nested = [
        (0, 0),
        (100, 0),
        (100, 100),
        (0, 100),
        (0, 0),
        (20, 20),
        (20, 80),
        (80, 80),
        (80, 20),
        (20, 20),
        (40, 40),
        (40, 60),
        (60, 60),
        (60, 40),
        (40, 40),
        (20, 20),
    ]
    outer, holes = split_slit_ring(nested)

    assert holes == []
    assert outer == [(float(x), float(y)) for x, y in nested]


def test_split_ring_falls_back_for_zero_width_spikes():
    spiked = [
        (0, 0),
        (10, 0),
        (10, 10),
        (10, 5),
        (10, 10),
        (0, 10),
    ]
    outer, holes = split_slit_ring(spiked)

    assert holes == []
    assert outer == [(float(x), float(y)) for x, y in spiked]


def test_slit_to_holes_is_an_alias_of_split_slit_ring():
    slit = holes_to_slit(OUTER, [HOLE])
    assert slit_to_holes(slit) == split_slit_ring(slit)
