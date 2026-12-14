"""Zero-width bridge adapter used by YOLO/COCO/VOC exporters."""

import cv2
import numpy as np
import pytest
from shapely.geometry import Polygon

from anylabeling.services.formats.geometry import holes_to_slit, ring_area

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
