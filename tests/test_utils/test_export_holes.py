"""Holes survive the file formats that can express them via zero-width slits."""

import json
import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest

from anylabeling.services.formats.geometry import ring_area
from anylabeling.services.training.dataset.readers.database import (
    render_yolo_lines,
)
from anylabeling.views.labeling.label_converter import LabelConverter

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def workdir():
    directory = REPO_ROOT / "temporary" / "test_export_holes"
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True, exist_ok=True)
    yield directory
    shutil.rmtree(directory, ignore_errors=True)

SHAPE = {
    "label": "ring",
    "shape_type": "polygon",
    "points": [[20, 20], [180, 20], [180, 180], [20, 180]],
    "holes": [[[80, 80], [80, 120], [120, 120], [120, 80]]],
    "group_id": None,
    "flags": {},
}


def _data():
    return {
        "version": "4.2.1",
        "flags": {},
        "imagePath": "image.png",
        "imageData": None,
        "imageHeight": 200,
        "imageWidth": 200,
        "shapes": [dict(SHAPE)],
    }


def _rasterize(coords):
    points = np.array(coords, dtype=np.float32).reshape(-1, 2)
    mask = np.zeros((200, 200), dtype=np.uint8)
    cv2.fillPoly(mask, [points.astype(np.int32)], 1)
    return mask


def test_yolo_seg_writes_a_slit_that_keeps_the_hole(workdir):
    output = workdir / "labels.txt"
    converter = LabelConverter(classes=["ring"])

    converter.custom_to_yolo("", str(output), "seg", data=_data())

    tokens = output.read_text(encoding="utf-8").split()
    coords = [
        (float(tokens[index]), float(tokens[index + 1]))
        for index in range(1, len(tokens), 2)
    ]
    # The zero-width bridge adds two points to the four-point outer ring.
    assert len(coords) >= 6
    mask = _rasterize(
        [(x * 200, y * 200) for x, y in coords]
    )
    assert mask[100, 100] == 0
    assert mask[50, 100] == 1


def test_training_materializer_uses_the_same_slit():
    lines, skipped = render_yolo_lines(
        [dict(SHAPE)], 200, 200, ["ring"], "seg"
    )

    assert skipped == 0
    tokens = lines[0].split()
    coords = [
        (float(tokens[index]), float(tokens[index + 1]))
        for index in range(1, len(tokens), 2)
    ]
    mask = _rasterize([(x * 200, y * 200) for x, y in coords])
    assert mask[100, 100] == 0
    assert mask[50, 100] == 1


def test_coco_polygon_keeps_the_hole(workdir):
    source = workdir / "image.json"
    source.write_text(json.dumps(_data()), encoding="utf-8")
    converter = LabelConverter(classes=["ring"])

    converter.custom_to_coco(
        ["image.png"], str(workdir), str(workdir), "polygon"
    )

    coco = json.loads(
        (workdir / "coco_instance_segmentation.json").read_text(
            encoding="utf-8"
        )
    )
    annotation = coco["annotations"][0]
    assert len(annotation["segmentation"]) == 1
    segmentation = annotation["segmentation"][0]
    coords = [
        (segmentation[index], segmentation[index + 1])
        for index in range(0, len(segmentation), 2)
    ]
    mask = _rasterize(coords)
    assert mask[100, 100] == 0
    assert mask[50, 100] == 1
    assert annotation["area"] > 0


def test_mask_export_clears_holes(workdir):
    source = workdir / "image.json"
    source.write_text(json.dumps(_data()), encoding="utf-8")
    output = workdir / "mask.png"
    converter = LabelConverter(classes=["ring"])

    converter.custom_to_mask(
        str(source), str(output), {"type": "grayscale", "colors": {"ring": 1}}
    )

    mask = cv2.imread(str(output), cv2.IMREAD_GRAYSCALE)
    assert mask[100, 100] == 0
    assert mask[50, 100] == 1


def test_slit_area_matches_the_material_area():
    slit = [
        (20, 20),
        (180, 20),
        (180, 180),
        (20, 180),
        (20, 100),
        (80, 80),
        (80, 120),
        (120, 120),
        (120, 80),
        (80, 80),
        (20, 100),
    ]
    assert ring_area(slit) == 25600 - 1600
