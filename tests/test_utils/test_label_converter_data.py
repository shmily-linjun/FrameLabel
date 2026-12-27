"""Data input for the export converters (T29 Batch 4).

Database-only exports cannot read ``<image>.json`` sidecars from the export
thread.  The GUI thread builds
``{osp.abspath(image_file): XLABEL-shaped data}`` and passes it to
:class:`LabelConverter` via ``data=`` / ``annotations=``.  These tests pin the
contract:

* ``None`` keeps the historical sidecar/directory behaviour (CLI and legacy
  callers keep working);
* a provided mapping/single data never stats or reads a sidecar path, never
  reads image sizes for formats whose sizes come from the data, and never
  scans a label directory;
* JSON input and data input produce byte-identical output for every format;
* missing mappings are skipped like a missing sidecar, and empty mappings keep
  the old "nothing to export" output shape.
"""

import json
import os
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
import pytest
import yaml
from PIL import Image

from anylabeling.services.formats import label_converter as converter_module
from anylabeling.services.formats.label_converter import LabelConverter


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _abspath(path):
    return os.path.abspath(str(path))


def _mapping(*pairs):
    """Build the export mapping ``{osp.abspath(image_path): data}``."""
    return {_abspath(image): data for image, data in pairs}


def _xlabel(image_path, width, height, shapes, **extra):
    """Build one XLABEL-shaped annotation payload."""
    data = {
        "version": "4.2.1",
        "flags": {},
        "imagePath": image_path,
        "imageData": None,
        "imageHeight": height,
        "imageWidth": width,
        "shapes": shapes,
    }
    data.update(extra)
    return data


def _write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def _make_image(path, width, height):
    """Write a deterministic PNG whose pixels are not a flat colour."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pixels = np.zeros((height, width, 3), dtype=np.uint8)
    for y in range(height):
        for x in range(width):
            pixels[y, x] = (
                (x * 7 + y * 3) % 256,
                (x * 5 + y * 11) % 256,
                (x * 13 + y * 2) % 256,
            )
    Image.fromarray(pixels).save(path)
    return str(path)


@contextmanager
def _no_sidecar_reads():
    """Patch every path the data input must not touch."""
    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ), mock.patch.object(
        converter_module.LabelConverter,
        "get_image_size",
        side_effect=AssertionError("data input must not read image size"),
    ):
        yield


def _assert_bytes_equal(old_path, new_path):
    old_bytes = Path(old_path).read_bytes()
    new_bytes = Path(new_path).read_bytes()
    assert old_bytes == new_bytes


# ---------------------------------------------------------------------------
# VOC
# ---------------------------------------------------------------------------

VOC_SHAPES = [
    {
        "label": "dog",
        "shape_type": "rectangle",
        "points": [[2, 3], [30, 3], [30, 20], [2, 20]],
        "difficult": True,
        "group_id": 1,
        "description": "",
    },
    {
        "label": "cat",
        "shape_type": "rectangle",
        "points": [[5, 5], [20, 18]],
        "group_id": None,
    },
    {
        "label": "dog",
        "shape_type": "polygon",
        "points": [[1, 1], [15, 1], [15, 10], [1, 10]],
        "holes": [[[4, 3], [4, 7], [8, 7], [8, 3]]],
        "group_id": 2,
        "difficult": False,
    },
    {
        "label": "cat",
        "shape_type": "point",
        "points": [[7, 7]],
        "group_id": 3,
    },
]


def _run_voc_pair(tmp_path, mode, data, image_path, skip_empty_files=False):
    sidecar = _write_json(
        tmp_path / "old_labels" / (Path(image_path).stem + ".json"), data
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    old_file = out_dir / "old.xml"
    new_file = out_dir / "new.xml"

    old_result = LabelConverter().custom_to_voc(
        image_path, sidecar, str(old_file), mode, skip_empty_files
    )
    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ):
        new_result = LabelConverter().custom_to_voc(
            image_path,
            sidecar,
            str(new_file),
            mode,
            skip_empty_files,
            data=data,
        )
    return old_file, new_file, old_result, new_result


@pytest.mark.parametrize("mode", ["rectangle", "polygon"])
def test_voc_data_matches_json_output(tmp_path, mode):
    image = _make_image(tmp_path / "images" / "dog_0001.png", 32, 24)
    data = _xlabel("dog_0001.png", 32, 24, [dict(s) for s in VOC_SHAPES])

    old_file, new_file, old_result, new_result = _run_voc_pair(
        tmp_path, mode, data, image
    )

    _assert_bytes_equal(old_file, new_file)
    assert old_result == new_result is False
    text = new_file.read_text(encoding="utf-8")
    assert "dog_0001.png" in text
    # The two-point rectangle keeps the legacy diagonal compatibility warning
    # path and is expanded into a four-point bndbox.
    assert "<xmin>5</xmin>" in text and "<ymin>5</ymin>" in text
    if mode == "polygon":
        assert "<polygon>" in text


@pytest.mark.parametrize("skip_empty_files", [False, True])
def test_voc_empty_data_matches_empty_json(tmp_path, skip_empty_files):
    image = _make_image(tmp_path / "images" / "empty.png", 32, 24)
    data = _xlabel("empty.png", 32, 24, [])

    old_file, new_file, old_result, new_result = _run_voc_pair(
        tmp_path, "rectangle", data, image, skip_empty_files=skip_empty_files
    )

    assert old_result == new_result is True
    assert old_file.exists() and new_file.exists()
    _assert_bytes_equal(old_file, new_file)


def test_voc_data_uses_data_image_size_without_reading_sidecar(tmp_path):
    image = _make_image(tmp_path / "images" / "shape.png", 32, 24)
    poison = tmp_path / "poison.json"
    poison.write_text("not json", encoding="utf-8")
    output = tmp_path / "out" / "shape.xml"
    output.parent.mkdir(parents=True, exist_ok=True)
    data = _xlabel(
        "shape.png",
        64,
        48,
        [
            {
                "label": "dog",
                "shape_type": "rectangle",
                "points": [[40, 30], [60, 30], [60, 44], [40, 44]],
            }
        ],
    )

    with _no_sidecar_reads():
        result = LabelConverter().custom_to_voc(
            image, str(poison), str(output), "rectangle", data=data
        )

    assert result is False
    text = output.read_text(encoding="utf-8")
    # Size comes from the data, not from the 32x24 image only because the
    # points beyond x=31/y=23 were not clamped to the image bounds.
    assert "<width>64</width>" in text
    assert "<height>48</height>" in text
    assert "<xmax>60</xmax>" in text
    assert "<ymax>44</ymax>" in text


def test_voc_missing_sidecar_keeps_legacy_skip_empty_semantics(tmp_path):
    image = _make_image(tmp_path / "images" / "missing.png", 32, 24)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    missing = tmp_path / "missing.json"
    skipped = out_dir / "skipped.xml"
    written = out_dir / "written.xml"

    converter = LabelConverter()
    assert (
        converter.custom_to_voc(
            image, str(missing), str(skipped), "rectangle", True
        )
        is True
    )
    assert not skipped.exists()

    assert (
        converter.custom_to_voc(
            image, str(missing), str(written), "rectangle", False
        )
        is True
    )
    assert written.exists()
    assert "missing.png" in written.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# COCO
# ---------------------------------------------------------------------------

COCO_FILES = {
    "rectangle": "coco_detection.json",
    "polygon": "coco_instance_segmentation.json",
    "pose": "coco_keypoints.json",
}


def _run_coco_pair(
    tmp_path, mode, classes, pairs, image_list=None, pose_cfg=None
):
    old_labels = tmp_path / "old_labels"
    old_labels.mkdir()
    old_out = tmp_path / "json_out"
    new_out = tmp_path / "data_out"
    old_out.mkdir()
    new_out.mkdir()
    annotations = {}
    for image_path, data in pairs:
        _write_json(old_labels / (Path(image_path).stem + ".json"), data)
        annotations[_abspath(image_path)] = data
    images = (
        list(image_list) if image_list is not None else [p for p, _ in pairs]
    )

    def make_converter():
        if pose_cfg is not None:
            return LabelConverter(pose_cfg_file=str(pose_cfg))
        return LabelConverter(classes=list(classes))

    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ):
        make_converter().custom_to_coco(
            images, str(old_labels), str(new_out), mode, annotations=annotations
        )
    make_converter().custom_to_coco(
        images, str(old_labels), str(old_out), mode
    )
    return old_out / COCO_FILES[mode], new_out / COCO_FILES[mode]


def _coco_rect_shapes():
    return [
        {
            "label": "dog",
            "shape_type": "rectangle",
            "points": [[10, 5], [40, 5], [40, 20], [10, 20]],
            "group_id": 1,
            "difficult": False,
        },
        {
            "label": "cat",
            "shape_type": "rectangle",
            "points": [[5, 5], [25, 18]],
            "group_id": 2,
            "difficult": True,
        },
        {
            "label": "bird",  # not a registered category: skipped
            "shape_type": "rectangle",
            "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
            "group_id": 3,
        },
        {
            "label": "dog",
            "shape_type": "polygon",  # not a rectangle: skipped
            "points": [[0, 0], [4, 0], [4, 4]],
            "group_id": 4,
        },
        {
            # Missing optional group_id/difficult keys must stay tolerated.
            "label": "cat",
            "shape_type": "rectangle",
            "points": [[15, 8], [20, 8], [20, 12], [15, 12]],
        },
    ]


def test_coco_rectangle_data_matches_json_and_skips_unmapped_image(tmp_path):
    image_a = tmp_path / "frames" / "a.png"
    image_b = tmp_path / "frames" / "b.png"
    image_c = tmp_path / "frames" / "c.png"
    data_a = _xlabel("a.png", 50, 30, _coco_rect_shapes())
    data_b = _xlabel(
        "b.png",
        40,
        20,
        [
            {
                "label": "cat",
                "shape_type": "rectangle",
                "points": [[1, 1], [10, 1], [10, 8], [1, 8]],
                "group_id": 9,
            }
        ],
    )

    old_file, new_file = _run_coco_pair(
        tmp_path,
        "rectangle",
        ["dog", "cat"],
        [(str(image_a), data_a), (str(image_b), data_b)],
        image_list=[str(image_a), str(image_b), str(image_c)],
    )

    _assert_bytes_equal(old_file, new_file)
    coco = json.loads(new_file.read_text(encoding="utf-8"))
    assert [category["name"] for category in coco["categories"]] == [
        "dog",
        "cat",
    ]
    assert [category["id"] for category in coco["categories"]] == [1, 2]
    assert [image["file_name"] for image in coco["images"]] == [
        "a.png",
        "b.png",
    ]
    assert [image["id"] for image in coco["images"]] == [0, 1]
    assert [annotation["image_id"] for annotation in coco["annotations"]] == [
        0,
        0,
        0,
        1,
    ]
    category_ids = [
        annotation["category_id"] for annotation in coco["annotations"]
    ]
    assert category_ids == [1, 2, 2, 2]
    assert [annotation["ignore"] for annotation in coco["annotations"]] == [
        0,
        1,
        0,
        0,
    ]


def _coco_poly_shapes():
    return [
        {
            "label": "dog",
            "shape_type": "polygon",
            "points": [[4, 4], [36, 4], [36, 26], [4, 26]],
            "holes": [[[12, 10], [12, 20], [22, 20], [22, 10]]],
            "group_id": 10,
            "difficult": False,
        },
        {
            "label": "dog",
            "shape_type": "polygon",
            "points": [[2, 2], [6, 2], [6, 6], [2, 6]],
            "group_id": 10,
            "difficult": False,
        },
        {
            "label": "cat",
            "shape_type": "polygon",
            "points": [[30, 2], [44, 2], [44, 14]],
            "group_id": 11,
            "difficult": True,
        },
        {
            "label": "__ignore__",
            "shape_type": "polygon",
            "points": [[0, 0], [3, 0], [3, 3]],
            "group_id": 12,
        },
        {
            "label": "bird",
            "shape_type": "polygon",
            "points": [[0, 0], [3, 0], [3, 3]],
            "group_id": 13,
        },
        {
            "label": "dog",
            "shape_type": "rectangle",
            "points": [[0, 0], [3, 0], [3, 3], [0, 3]],
            "group_id": 14,
        },
        {
            # Single polygon without group_id: the random grouping key is not
            # serialized, so the output stays deterministic.
            "label": "cat",
            "shape_type": "polygon",
            "points": [[10, 20], [14, 20], [14, 24], [10, 24]],
        },
    ]


def test_coco_polygon_data_matches_json_with_holes_and_class_order(tmp_path):
    image = tmp_path / "frames" / "ring.png"
    data = _xlabel("ring.png", 48, 30, _coco_poly_shapes())

    old_file, new_file = _run_coco_pair(
        tmp_path,
        "polygon",
        ["__ignore__", "cat", "dog"],
        [(str(image), data)],
    )

    _assert_bytes_equal(old_file, new_file)
    coco = json.loads(new_file.read_text(encoding="utf-8"))
    assert [category["name"] for category in coco["categories"]] == [
        "_background_",
        "cat",
        "dog",
    ]
    assert [category["id"] for category in coco["categories"]] == [0, 1, 2]
    assert len(coco["annotations"]) == 3
    # __ignore__ and unregistered "bird" are filtered, the two dog polygons
    # sharing group_id=10 are merged into one instance, and the hole slit
    # survives in its segmentation.
    dog = coco["annotations"][0]
    assert dog["category_id"] == 2
    assert len(dog["segmentation"]) == 2
    assert len(dog["segmentation"][0]) > 8
    assert dog["bbox"] and dog["area"] > 0
    assert coco["annotations"][1]["category_id"] == 1
    assert coco["annotations"][1]["ignore"] == 1
    assert coco["annotations"][2]["category_id"] == 1


def _coco_pose_shapes():
    return [
        {
            "label": "person",
            "shape_type": "rectangle",
            "points": [[5, 5], [45, 5], [45, 40], [5, 40]],
            "group_id": 1,
            "difficult": False,
        },
        {
            "label": "nose",
            "shape_type": "point",
            "points": [[20, 15]],
            "group_id": 1,
            "difficult": False,
        },
        {
            "label": "left_eye",
            "shape_type": "point",
            "points": [[28, 12]],
            "group_id": 1,
            "difficult": True,
        },
        {
            # Second person uses the deprecated two-point diagonal rectangle.
            "label": "person",
            "shape_type": "rectangle",
            "points": [[10, 10], [30, 35]],
            "group_id": 2,
        },
        {
            "label": "nose",
            "shape_type": "point",
            "points": [[15, 20]],
            "group_id": 2,
        },
        {
            "label": "animal",  # unknown box label: skipped in pose mode
            "shape_type": "rectangle",
            "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
            "group_id": 3,
        },
    ]


def test_coco_pose_data_matches_json(tmp_path):
    pose_cfg = tmp_path / "pose.yaml"
    pose_cfg.write_text(
        yaml.safe_dump(
            {"classes": {"person": ["nose", "left_eye"]}},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    image = tmp_path / "frames" / "pose.png"
    data = _xlabel("pose.png", 50, 45, _coco_pose_shapes())

    old_file, new_file = _run_coco_pair(
        tmp_path, "pose", None, [(str(image), data)], pose_cfg=pose_cfg
    )

    _assert_bytes_equal(old_file, new_file)
    coco = json.loads(new_file.read_text(encoding="utf-8"))
    assert [category["name"] for category in coco["categories"]] == [
        "person"
    ]
    assert len(coco["annotations"]) == 2
    first, second = coco["annotations"]
    assert first["num_keypoints"] == 2
    assert first["keypoints"] == [20, 15, 2, 28, 12, 1]
    assert first["category_id"] == 1
    assert second["num_keypoints"] == 1
    assert second["keypoints"] == [15, 20, 2, 0, 0, 0]


def test_coco_empty_annotations_matches_missing_sidecars(tmp_path):
    image = tmp_path / "frames" / "a.png"
    old_file, new_file = _run_coco_pair(
        tmp_path,
        "rectangle",
        ["cat"],
        [],
        image_list=[str(image)],
    )

    _assert_bytes_equal(old_file, new_file)
    coco = json.loads(new_file.read_text(encoding="utf-8"))
    assert [category["name"] for category in coco["categories"]] == ["cat"]
    assert coco["images"] == []
    assert coco["annotations"] == []


def test_coco_missing_mapping_skips_even_with_stale_sidecar(tmp_path):
    frames = tmp_path / "frames"
    image_a = frames / "a.png"
    image_b = frames / "b.png"
    # Stale sidecar next to the image that the legacy search order would find.
    _write_json(
        frames / "a.json",
        _xlabel(
            "a.png",
            10,
            10,
            [
                {
                    "label": "cat",
                    "shape_type": "rectangle",
                    "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
                    "group_id": 1,
                }
            ],
        ),
    )
    data_b = _xlabel(
        "b.png",
        20,
        10,
        [
            {
                "label": "cat",
                "shape_type": "rectangle",
                "points": [[1, 1], [8, 1], [8, 6], [1, 6]],
                "group_id": 2,
            }
        ],
    )
    out_dir = tmp_path / "data_out"
    out_dir.mkdir()

    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ):
        LabelConverter(classes=["cat"]).custom_to_coco(
            [str(image_a), str(image_b)],
            "",
            str(out_dir),
            "rectangle",
            annotations={_abspath(image_b): data_b},
        )

    coco = json.loads(
        (out_dir / COCO_FILES["rectangle"]).read_text(encoding="utf-8")
    )
    assert [image["file_name"] for image in coco["images"]] == ["b.png"]
    assert len(coco["annotations"]) == 1
    assert coco["annotations"][0]["image_id"] == 0


# ---------------------------------------------------------------------------
# DOTA
# ---------------------------------------------------------------------------


def test_dota_data_matches_json_and_keeps_filtering_and_warnings(tmp_path):
    data = _xlabel(
        "frames/shape.png",
        100,
        60,
        [
            {
                "label": "plane",
                "shape_type": "rotation",
                "points": [[10, 10], [40, 12], [38, 30], [8, 28]],
                "difficult": True,
            },
            {
                "label": "ship",
                "shape_type": "rotation",
                "points": [[50, 20], [80, 20], [80, 40], [50, 40]],
            },
            {
                "label": "plane",
                "shape_type": "rotation",
                "points": [[-1, 5], [10, 5], [10, 10], [5, 10]],
            },
            {
                "label": "plane",
                "shape_type": "rotation",
                "points": [[10, 50], [30, 50], [30, 70], [10, 70]],
            },
            {
                "label": "plane",
                "shape_type": "rectangle",
                "points": [[1, 1], [5, 1], [5, 5], [1, 5]],
            },
            {
                "label": "plane",
                "shape_type": "rotation",
                "points": [[1, 1], [5, 1], [5, 5]],
            },
        ],
    )
    sidecar = _write_json(tmp_path / "old_labels" / "shape.json", data)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    old_file = out_dir / "old.txt"
    new_file = out_dir / "new.txt"

    with mock.patch.object(converter_module.logger, "warning") as old_warning:
        LabelConverter().custom_to_dota(str(sidecar), str(old_file))
    with mock.patch.object(converter_module.logger, "warning") as new_warning:
        with mock.patch.object(
            converter_module.LabelConverter,
            "read_json",
            side_effect=AssertionError(
                "data input must not read label JSON"
            ),
        ):
            LabelConverter().custom_to_dota(
                str(sidecar), str(new_file), data=data
            )

    _assert_bytes_equal(old_file, new_file)
    assert new_file.read_text(encoding="utf-8") == (
        "10 10 40 12 38 30 8 28 plane 1\n"
        "50 20 80 20 80 40 50 40 ship 0\n"
    )
    assert [call.args for call in new_warning.call_args_list] == [
        call.args for call in old_warning.call_args_list
    ]
    assert new_warning.call_count == 2
    assert "frames/shape.png" in new_warning.call_args_list[0].args[0]


# ---------------------------------------------------------------------------
# MASK
# ---------------------------------------------------------------------------


def _mask_shapes():
    return [
        {
            "label": "road",
            "shape_type": "polygon",
            "points": [[0, 0], [7, 0], [7, 5], [0, 5]],
            "group_id": 1,
        },
        {
            "label": "car",
            "shape_type": "polygon",
            "points": [[1, 1], [5, 1], [5, 4], [1, 4]],
            "holes": [[[2, 2], [2, 3], [3, 3], [3, 2]]],
            "group_id": 2,
        },
        {
            "label": "tree",  # not in the colour map
            "shape_type": "polygon",
            "points": [[0, 0], [2, 0], [2, 2]],
            "group_id": 3,
        },
        {
            "label": "road",
            "shape_type": "point",
            "points": [[4, 4]],
            "group_id": 4,
        },
        {
            "label": "road",
            "shape_type": "polygon",
            "points": [[6, 0], [7, 0], [7, 5], [6, 5]],
        },
    ]


@pytest.mark.parametrize(
    "mapping_table",
    [
        {
            "type": "grayscale",
            "colors": {"road": 1, "car": 2},
            "label_priority": {"road": 0, "car": 10},
        },
        {
            "type": "rgb",
            "colors": {"road": [10, 20, 30], "car": [40, 50, 60]},
            "label_priority": {"car": 10},
        },
    ],
)
def test_mask_data_matches_json_output(tmp_path, mapping_table):
    data = _xlabel("mask.png", 8, 6, _mask_shapes())
    sidecar = _write_json(tmp_path / "old_labels" / "mask.json", data)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    old_file = out_dir / "old.png"
    new_file = out_dir / "new.png"

    converter = LabelConverter()
    converter.custom_to_mask(str(sidecar), str(old_file), mapping_table)
    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ):
        converter.custom_to_mask(
            str(sidecar),
            str(new_file),
            mapping_table,
            data=data,
        )

    old_mask = cv2.imread(str(old_file), cv2.IMREAD_UNCHANGED)
    new_mask = cv2.imread(str(new_file), cv2.IMREAD_UNCHANGED)
    np.testing.assert_array_equal(old_mask, new_mask)
    if mapping_table["type"] == "grayscale":
        assert old_mask.shape == (6, 8)
        assert old_mask[0, 0] == 1
        assert old_mask[1, 1] == 2
        assert old_mask[2, 2] == 0  # hole cleared through the slit/bridge
    else:
        rgb_mask = np.asarray(Image.open(new_file))
        assert rgb_mask.shape == (6, 8, 3)
        np.testing.assert_array_equal(rgb_mask[0, 0], [10, 20, 30])
        np.testing.assert_array_equal(rgb_mask[1, 1], [40, 50, 60])
        np.testing.assert_array_equal(rgb_mask[2, 2], [0, 0, 0])


# ---------------------------------------------------------------------------
# MOT / MOTS
# ---------------------------------------------------------------------------


def _mot_rect_shapes():
    return [
        {
            "label": "dog",
            "shape_type": "rectangle",
            "points": [[10, 10], [50, 10], [50, 40], [10, 40]],
            "group_id": 1,
            "difficult": False,
        },
        {
            "label": "cat",
            "shape_type": "rectangle",
            "points": [[20, 20], [60, 45]],
            "group_id": 2,
            "difficult": True,
        },
        {
            "label": "dog",
            "shape_type": "rectangle",
            "points": [[5, 5], [15, 5], [15, 15], [5, 15]],
            "group_id": None,
        },
        {
            "label": "bird",
            "shape_type": "rectangle",
            "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
            "group_id": 4,
        },
        {
            "label": "dog",
            "shape_type": "polygon",
            "points": [[0, 0], [5, 0], [5, 5]],
            "group_id": 5,
        },
    ]


def _run_mot_pair(tmp_path, mode, classes, frames):
    """Run the legacy label-directory export and the mapping export.

    ``frames`` is ``[(label_stem, data)]`` in a deliberately unsorted order.
    Output directories share the basename ``seq`` so ``imDir`` matches.
    """
    old_labels = tmp_path / "old_labels"
    old_labels.mkdir()
    for label_stem, data in frames:
        _write_json(old_labels / (label_stem + ".json"), data)
    old_out = tmp_path / "json_run" / "seq"
    new_out = tmp_path / "data_run" / "seq"
    old_out.mkdir(parents=True)
    new_out.mkdir(parents=True)

    annotations = _mapping(
        *[
            (tmp_path / "images" / (label_stem + ".jpg"), data)
            for label_stem, data in frames
        ]
    )
    method = "custom_to_mot" if mode == "mot" else "custom_to_mots"

    converter = LabelConverter(classes=list(classes))
    with mock.patch.object(converter_module.logger, "warning") as old_warning:
        getattr(converter, method)(str(old_labels), str(old_out))
    with mock.patch.object(converter_module.logger, "warning") as new_warning:
        with mock.patch.object(
            converter_module.LabelConverter,
            "read_json",
            side_effect=AssertionError(
                "data input must not read label JSON"
            ),
        ), mock.patch.object(
            converter_module.os,
            "listdir",
            side_effect=AssertionError(
                "data input must not scan the label directory"
            ),
        ):
            getattr(converter, method)(
                str(old_labels), str(new_out), annotations=annotations
            )

    filenames = (
        ["seqinfo.ini", "det.txt", "gt.txt"]
        if mode == "mot"
        else ["seqinfo.ini", "custom_gt.txt"]
    )
    old_files = {name: old_out / name for name in filenames}
    new_files = {name: new_out / name for name in filenames}
    return old_files, new_files, old_warning, new_warning


def test_mot_data_matches_json_and_orders_frames_by_label_key(tmp_path):
    frames = [
        (
            "clip-0003",
            _xlabel(
                "frames/clip-0003.jpg",
                80,
                60,
                [
                    {
                        "label": "dog",
                        "shape_type": "rectangle",
                        "points": [[1, 1], [10, 1], [10, 10], [1, 10]],
                        "group_id": 1,
                    }
                ],
            ),
        ),
        (
            "clip-0001",
            _xlabel("frames/clip-0001.jpg", 80, 60, _mot_rect_shapes()),
        ),
        (
            "clip-0002",
            _xlabel(
                "frames/clip-0002.jpg",
                80,
                60,
                [
                    {
                        "label": "cat",
                        "shape_type": "rectangle",
                        "points": [[2, 2], [20, 2], [20, 18], [2, 18]],
                        "group_id": 3,
                    }
                ],
            ),
        ),
    ]

    old_files, new_files, old_warning, new_warning = _run_mot_pair(
        tmp_path, "mot", ["dog", "cat"], frames
    )

    for name in old_files:
        _assert_bytes_equal(old_files[name], new_files[name])

    det_lines = new_files["det.txt"].read_text(encoding="utf-8").splitlines()
    assert [line.split(",")[0] for line in det_lines] == [
        "1",
        "1",
        "1",
        "2",
        "3",
    ]
    gt_lines = new_files["gt.txt"].read_text(encoding="utf-8").splitlines()
    assert [line.split(",")[0] for line in gt_lines] == [
        "1",
        "1",
        "1",
        "2",
        "3",
    ]
    assert [line.split(",")[1] for line in gt_lines] == [
        "1",
        "2",
        "-1",
        "3",
        "1",
    ]
    # Diagonal rectangle is still accepted and warned about once.
    assert new_warning.call_count == old_warning.call_count == 1
    seqinfo = new_files["seqinfo.ini"].read_text(encoding="utf-8")
    # configparser lower-cases option names, as in the legacy output.
    assert "imdir = seq" in seqinfo
    assert "seqlength = 3" in seqinfo
    assert "imwidth = 80" in seqinfo
    assert "imheight = 60" in seqinfo
    assert "imext = .jpg" in seqinfo


def _mots_shapes(label):
    return [
        {
            "label": label,
            "shape_type": "polygon",
            "points": [[2, 2], [20, 2], [20, 15], [2, 15]],
            "group_id": 1,
        },
        {
            "label": label,
            "shape_type": "rectangle",
            "points": [[1, 1], [5, 1], [5, 5], [1, 5]],
            "group_id": 2,
        },
    ]


def test_mots_data_matches_json(tmp_path):
    frames = [
        (
            "clip-0003",
            _xlabel("frames/clip-0003.jpg", 80, 60, _mots_shapes("dog")),
        ),
        (
            "clip-0001",
            _xlabel("frames/clip-0001.jpg", 80, 60, _mots_shapes("dog")),
        ),
        (
            "clip-0002",
            _xlabel("frames/clip-0002.jpg", 80, 60, _mots_shapes("cat")),
        ),
    ]

    old_files, new_files, _, _ = _run_mot_pair(
        tmp_path, "mots", ["dog", "cat"], frames
    )

    for name in old_files:
        _assert_bytes_equal(old_files[name], new_files[name])

    rows = new_files["custom_gt.txt"].read_text(
        encoding="utf-8"
    ).splitlines()
    assert [row.split(" ")[0] for row in rows] == ["1", "2", "3"]
    seqinfo = new_files["seqinfo.ini"].read_text(encoding="utf-8")
    assert "imdir = seq" in seqinfo
    assert "seqlength = 3" in seqinfo
    assert "imext = .jpg" in seqinfo


@pytest.mark.parametrize("mode", ["mot", "mots"])
@pytest.mark.parametrize("annotations_kind", ["empty", "none_value"])
def test_mot_empty_mapping_matches_empty_directory(
    tmp_path, mode, annotations_kind
):
    old_labels = tmp_path / "old_labels"
    old_labels.mkdir()
    old_out = tmp_path / "json_run" / "seq"
    new_out = tmp_path / "data_run" / "seq"
    old_out.mkdir(parents=True)
    new_out.mkdir(parents=True)
    annotations = (
        {}
        if annotations_kind == "empty"
        else {_abspath(tmp_path / "images" / "x.png"): None}
    )

    method = "custom_to_mot" if mode == "mot" else "custom_to_mots"
    converter = LabelConverter(classes=["dog"])
    getattr(converter, method)(str(old_labels), str(old_out))
    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("empty mapping must not read label JSON"),
    ), mock.patch.object(
        converter_module.os,
        "listdir",
        side_effect=AssertionError(
            "mapping input must not scan the label directory"
        ),
    ):
        getattr(converter, method)(
            "", str(new_out), annotations=annotations
        )

    filenames = (
        ["seqinfo.ini", "det.txt", "gt.txt"]
        if mode == "mot"
        else ["seqinfo.ini", "custom_gt.txt"]
    )
    for name in filenames:
        _assert_bytes_equal(old_out / name, new_out / name)
    seqinfo = (new_out / "seqinfo.ini").read_text(encoding="utf-8")
    assert "seqlength = 0" in seqinfo
    assert "imwidth = None" in seqinfo
    assert "imheight = None" in seqinfo
    assert "imext = None" in seqinfo
    if mode == "mot":
        assert (new_out / "det.txt").read_text(encoding="utf-8") == ""
        assert (new_out / "gt.txt").read_text(encoding="utf-8") == ""
    else:
        assert (new_out / "custom_gt.txt").read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("mode", ["mot", "mots"])
def test_mot_mapping_order_is_deterministic_for_underscore_names(
    tmp_path, mode
):
    """Export names like ``img_0001.png`` have no numeric ``-`` suffix.

    The legacy sort key is 0 for all of them, so the label name is the
    deterministic tie-break: frames come out in ascending name order no matter
    how the mapping was built.
    """
    dims = (80, 60)
    frame_data = {
        stem: _xlabel(f"frames/{stem}.png", *dims, _mots_shapes("dog"))
        for stem in ("img_0001", "img_0002", "img_0003", "misc")
    }
    annotations = _mapping(
        *[
            (tmp_path / "images" / f"{stem}.png", frame_data[stem])
            for stem in ("img_0003", "misc", "img_0001", "img_0002")
        ]
    )
    out_dir = tmp_path / "data_run" / "seq"
    out_dir.mkdir(parents=True)
    method = "custom_to_mot" if mode == "mot" else "custom_to_mots"

    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ), mock.patch.object(
        converter_module.os,
        "listdir",
        side_effect=AssertionError(
            "mapping input must not scan the label directory"
        ),
    ):
        getattr(LabelConverter(classes=["dog"]), method)(
            "", str(out_dir), annotations=annotations
        )

    if mode == "mot":
        rows = (out_dir / "gt.txt").read_text(encoding="utf-8").splitlines()
        frames = [row.split(",")[0] for row in rows]
    else:
        rows = (out_dir / "custom_gt.txt").read_text(
            encoding="utf-8"
        ).splitlines()
        frames = [row.split(" ")[0] for row in rows]
    # img_0001 -> 1, img_0002 -> 2, img_0003 -> 3, misc -> 0 (no digits).
    assert frames == ["1", "2", "3", "0"]
    seqinfo = (out_dir / "seqinfo.ini").read_text(encoding="utf-8")
    assert "seqlength = 4" in seqinfo
    assert "imext = .png" in seqinfo


# ---------------------------------------------------------------------------
# ODVG
# ---------------------------------------------------------------------------


def _run_odvg_pair(tmp_path, images, pairs, classes):
    old_labels = tmp_path / "old_labels"
    old_labels.mkdir()
    old_out = tmp_path / "json_out"
    new_out = tmp_path / "data_out"
    old_out.mkdir()
    new_out.mkdir()
    annotations = {}
    for image_path, data in pairs:
        _write_json(old_labels / (Path(image_path).stem + ".json"), data)
        annotations[_abspath(image_path)] = data

    with _no_sidecar_reads():
        LabelConverter(classes=list(classes)).custom_to_odvg(
            list(images),
            str(old_labels),
            str(new_out),
            annotations=annotations,
        )
    LabelConverter(classes=list(classes)).custom_to_odvg(
        list(images), str(old_labels), str(old_out)
    )
    return old_out, new_out


def test_odvg_data_matches_json_and_preserves_class_order(tmp_path):
    image_a = _make_image(tmp_path / "frames" / "a.png", 40, 30)
    image_b = _make_image(tmp_path / "frames" / "b.png", 20, 10)
    image_c = _make_image(tmp_path / "frames" / "c.png", 60, 40)
    data_a = _xlabel(
        "a.png",
        40,
        30,
        [
            {
                "label": "cat",
                "shape_type": "rectangle",
                "points": [[2, 2], [20, 2], [20, 15], [2, 15]],
                "group_id": 1,
            },
            {
                "label": "dog",
                "shape_type": "rectangle",
                "points": [[5, 5], [10, 5], [10, 8], [5, 8]],
                "group_id": 2,
            },
            {
                "label": "bird",  # unregistered label: skipped
                "shape_type": "rectangle",
                "points": [[0, 0], [3, 0], [3, 3], [0, 3]],
            },
            {
                "label": "cat",
                "shape_type": "polygon",  # only rectangles are exported
                "points": [[0, 0], [5, 0], [5, 5]],
            },
            {
                # Points outside the data size are clamped with the data size.
                "label": "dog",
                "shape_type": "rectangle",
                "points": [[30, 20], [50, 20], [50, 40], [30, 40]],
            },
        ],
    )
    data_b = _xlabel("b.png", 20, 10, [])
    data_c = _xlabel(
        "c.png",
        60,
        40,
        [
            {
                "label": "cat",
                "shape_type": "rectangle",
                "points": [[0, 0], [59, 0], [59, 39], [0, 39]],
                "group_id": 3,
            },
            {
                "label": "dog",
                "shape_type": "rectangle",
                "points": [[1, 1], [10, 1], [10, 10], [1, 10]],
                "group_id": 4,
            },
        ],
    )
    images = [image_a, image_b, image_c]

    old_out, new_out = _run_odvg_pair(
        tmp_path,
        images,
        [(image_a, data_a), (image_b, data_b), (image_c, data_c)],
        ["dog", "cat"],
    )

    for name in ("label_map.json", "od.json"):
        _assert_bytes_equal(old_out / name, new_out / name)

    label_map = json.loads(
        (new_out / "label_map.json").read_text(encoding="utf-8")
    )
    assert label_map == {"0": "dog", "1": "cat"}
    records = [
        json.loads(line)
        for line in (new_out / "od.json")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert [record["filename"] for record in records] == [
        "a.png",
        "b.png",
        "c.png",
    ]
    assert [record["width"] for record in records] == [40, 20, 60]
    assert [record["height"] for record in records] == [30, 10, 40]
    # Empty images still produce a record with an empty instance list.
    assert records[1]["detection"]["instances"] == []
    first = records[0]["detection"]["instances"]
    assert [instance["label"] for instance in first] == [1, 0, 0]
    assert [instance["category"] for instance in first] == [
        "cat",
        "dog",
        "dog",
    ]
    assert first[-1]["bbox"] == [30.0, 20.0, 39.0, 29.0]
    last_labels = [
        instance["label"]
        for instance in records[2]["detection"]["instances"]
    ]
    assert last_labels == [1, 0]


def test_odvg_missing_mapping_is_skipped_without_reading_sidecar(tmp_path):
    image_a = _make_image(tmp_path / "frames" / "a.png", 40, 30)
    image_b = _make_image(tmp_path / "frames" / "b.png", 20, 10)
    image_c = _make_image(tmp_path / "frames" / "c.png", 60, 40)
    # Stale sidecar next to b that the legacy path would read.
    _write_json(
        image_b.replace(".png", ".json"),
        _xlabel(
            "b.png",
            20,
            10,
            [
                {
                    "label": "cat",
                    "shape_type": "rectangle",
                    "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
                }
            ],
        ),
    )
    data_a = _xlabel(
        "a.png",
        40,
        30,
        [
            {
                "label": "cat",
                "shape_type": "rectangle",
                "points": [[1, 1], [10, 1], [10, 10], [1, 10]],
            }
        ],
    )
    data_c = _xlabel(
        "c.png",
        60,
        40,
        [
            {
                "label": "dog",
                "shape_type": "rectangle",
                "points": [[2, 2], [12, 2], [12, 12], [2, 12]],
            }
        ],
    )
    out_dir = tmp_path / "data_out"
    out_dir.mkdir()

    with _no_sidecar_reads():
        LabelConverter(classes=["dog", "cat"]).custom_to_odvg(
            [image_a, image_b, image_c],
            "",
            str(out_dir),
            annotations={_abspath(image_a): data_a, _abspath(image_c): data_c},
        )

    records = [
        json.loads(line)
        for line in (out_dir / "od.json")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert [record["filename"] for record in records] == ["a.png", "c.png"]


def test_odvg_empty_mapping_writes_empty_od_but_keeps_label_map(tmp_path):
    image = _make_image(tmp_path / "frames" / "a.png", 40, 30)
    out_dir = tmp_path / "data_out"
    out_dir.mkdir()

    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("empty mapping must not read label JSON"),
    ), mock.patch.object(
        converter_module.LabelConverter,
        "get_image_size",
        side_effect=AssertionError("empty mapping must not read image size"),
    ):
        LabelConverter(classes=["dog"]).custom_to_odvg(
            [image], "", str(out_dir), annotations={}
        )

    assert json.loads(
        (out_dir / "label_map.json").read_text(encoding="utf-8")
    ) == {"0": "dog"}
    assert (out_dir / "od.json").read_text(encoding="utf-8") == ""


# ---------------------------------------------------------------------------
# VLM-R1 OVD
# ---------------------------------------------------------------------------


def _run_vlm_pair(tmp_path, images, pairs, classes, prefix="dataset/"):
    old_labels = tmp_path / "old_labels"
    old_labels.mkdir()
    old_file = tmp_path / "old.jsonl"
    new_file = tmp_path / "new.jsonl"
    annotations = {}
    for image_path, data in pairs:
        _write_json(old_labels / (Path(image_path).stem + ".json"), data)
        annotations[_abspath(image_path)] = data

    def make_converter():
        if classes is None:
            return LabelConverter()
        return LabelConverter(classes=list(classes))

    with _no_sidecar_reads():
        make_converter().custom_to_vlm_r1_ovd(
            list(images),
            str(old_labels),
            str(new_file),
            prefix,
            annotations=annotations,
        )
    make_converter().custom_to_vlm_r1_ovd(
        list(images), str(old_labels), str(old_file), prefix
    )
    return old_file, new_file


def _read_jsonl(path):
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_vlm_r1_data_matches_json(tmp_path):
    image_a = _make_image(tmp_path / "frames" / "a.png", 40, 30)
    image_b = _make_image(tmp_path / "frames" / "b.png", 20, 10)
    image_c = _make_image(tmp_path / "frames" / "c.png", 60, 40)
    data_a = _xlabel(
        "a.png",
        40,
        30,
        [
            {
                "label": "dog",
                "shape_type": "rectangle",
                "points": [[2, 2], [20, 2], [20, 15], [2, 15]],
                "group_id": 1,
            },
            {
                "label": "cat",
                "shape_type": "rectangle",
                "points": [[5, 5], [10, 5], [10, 8], [5, 8]],
                "group_id": 2,
            },
            {
                "label": "bird",  # not in the dataset classes: skipped
                "shape_type": "rectangle",
                "points": [[0, 0], [3, 0], [3, 3], [0, 3]],
            },
            {
                "label": "dog",
                "shape_type": "polygon",  # only rectangles are exported
                "points": [[0, 0], [5, 0], [5, 5]],
            },
        ],
    )
    data_b = _xlabel("b.png", 20, 10, [])
    data_c = _xlabel(
        "c.png",
        60,
        40,
        [
            {
                # Points are clamped with the data size (39, 29), not the
                # legacy image bounds.
                "label": "cat",
                "shape_type": "rectangle",
                "points": [[0, 0], [50, 0], [50, 39], [0, 39]],
                "group_id": 3,
            }
        ],
    )
    images = [image_a, image_b, image_c]

    old_file, new_file = _run_vlm_pair(
        tmp_path,
        images,
        [(image_a, data_a), (image_b, data_b), (image_c, data_c)],
        ["dog", "cat"],
    )

    _assert_bytes_equal(old_file, new_file)
    items = _read_jsonl(new_file)
    assert [item["id"] for item in items] == [1, 2, 3]
    assert [item["image"] for item in items] == [
        "dataset/a.png",
        "dataset/b.png",
        "dataset/c.png",
    ]
    assert "'dog', 'cat'" in items[0]["conversations"][0]["value"]
    assert '{"bbox_2d": [2, 2, 20, 15], "label": "dog"}' in (
        items[0]["conversations"][1]["value"]
    )
    assert items[1]["conversations"][1]["value"] == "None"
    assert '"bbox_2d": [0, 0, 50, 39], "label": "cat"' in (
        items[2]["conversations"][1]["value"]
    )


def test_vlm_r1_empty_classes_data_matches_json(tmp_path):
    image_a = _make_image(tmp_path / "frames" / "a.png", 40, 30)
    image_b = _make_image(tmp_path / "frames" / "b.png", 20, 10)
    data_a = _xlabel(
        "a.png",
        40,
        30,
        [
            {
                "label": "zebra",
                "shape_type": "rectangle",
                "points": [[1, 1], [20, 1], [20, 15], [1, 15]],
            }
        ],
    )
    data_b = _xlabel("b.png", 20, 10, [])

    old_file, new_file = _run_vlm_pair(
        tmp_path,
        [image_a, image_b],
        [(image_a, data_a), (image_b, data_b)],
        None,
    )

    _assert_bytes_equal(old_file, new_file)
    items = _read_jsonl(new_file)
    # With no classes, an image without boxes is skipped entirely (legacy
    # behaviour), and the remaining item keeps its position-based id.
    assert [item["id"] for item in items] == [1]
    assert "'zebra'" in items[0]["conversations"][0]["value"]


def test_vlm_r1_missing_mapping_is_skipped_and_keeps_positions(tmp_path):
    image_a = _make_image(tmp_path / "frames" / "a.png", 40, 30)
    image_b = _make_image(tmp_path / "frames" / "b.png", 20, 10)
    image_c = _make_image(tmp_path / "frames" / "c.png", 60, 40)
    # Stale sidecars that must not be read for the unmapped image.
    _write_json(
        tmp_path / "frames" / "b.json",
        _xlabel(
            "b.png",
            20,
            10,
            [
                {
                    "label": "dog",
                    "shape_type": "rectangle",
                    "points": [[0, 0], [5, 0], [5, 5], [0, 5]],
                }
            ],
        ),
    )
    data_a = _xlabel(
        "a.png",
        40,
        30,
        [
            {
                "label": "dog",
                "shape_type": "rectangle",
                "points": [[1, 1], [20, 1], [20, 15], [1, 15]],
            }
        ],
    )
    data_c = _xlabel(
        "c.png",
        60,
        40,
        [
            {
                "label": "dog",
                "shape_type": "rectangle",
                "points": [[2, 2], [20, 2], [20, 15], [2, 15]],
            }
        ],
    )
    out_file = tmp_path / "vlm.jsonl"

    with _no_sidecar_reads():
        LabelConverter(classes=["dog"]).custom_to_vlm_r1_ovd(
            [image_a, image_b, image_c],
            "",
            str(out_file),
            annotations={_abspath(image_a): data_a, _abspath(image_c): data_c},
        )

    items = _read_jsonl(out_file)
    # The missing b entry is skipped; ids stay tied to the image_list position.
    assert [item["id"] for item in items] == [1, 3]
    assert [item["image"] for item in items] == ["a.png", "c.png"]


# ---------------------------------------------------------------------------
# PPOCR
# ---------------------------------------------------------------------------

def _make_ocr_image(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pixels = np.zeros((80, 240, 3), dtype=np.uint8)
    for y in range(80):
        for x in range(240):
            pixels[y, x] = (
                (x * 7 + y * 3) % 256,
                (x * 5 + y * 11) % 256,
                (x * 13 + y * 2) % 256,
            )
    pixels[10:70, 20:200] = (230, 230, 230)
    pixels[20:40, 30:90] = (20, 20, 20)
    pixels[45:65, 100:180] = (60, 120, 200)
    Image.fromarray(pixels).save(path)
    return str(path)


PPOCR_REC_SHAPES = [
    {
        "label": "text",
        "shape_type": "rectangle",
        "points": [[20, 20], [200, 20], [200, 60], [20, 60]],
        "description": "hello",
        "group_id": 1,
        "difficult": False,
    },
    {
        "label": "text",
        "shape_type": "polygon",
        "points": [[10, 10], [60, 10], [60, 35], [10, 35]],
        "description": "world",
        "group_id": 2,
    },
    {
        # Five points exercise the min-area-quad path; missing difficult key
        # must keep the legacy default.
        "label": "text",
        "shape_type": "polygon",
        "points": [[120, 10], [180, 10], [190, 45], [150, 70], [120, 50]],
        "description": "multi",
        "group_id": 3,
    },
    {
        # Not an OCR shape type: skipped before description is accessed.
        "label": "text",
        "shape_type": "point",
        "points": [[100, 40]],
        "group_id": 4,
    },
]

PPOCR_KIE_SHAPES = [
    {
        "label": "title",
        "shape_type": "rectangle",
        "points": [[20, 20], [200, 20], [200, 60], [20, 60]],
        "description": "Invoice",
        "group_id": 0,
        "kie_linking": [[0, 1]],
        "difficult": False,
        # Extra fields carried by database rows (row_to_shape) must be
        # tolerated exactly like the old JSON shapes that could contain them.
        "score": None,
        "flags": {},
        "attributes": {},
        "review_status": "pending",
        "source": "model",
        "shape_id": "0b6f4b6e-2f5c-4c2e-9d5a-1c1c1c1c1c1c",
    },
    {
        "label": "total",
        "shape_type": "polygon",
        "points": [[10, 10], [60, 10], [60, 35], [10, 35]],
        "description": "100",
        "group_id": 1,
        "kie_linking": [[0, 1]],
        "difficult": True,
    },
    {
        # Missing optional group_id/kie_linking/difficult keys.
        "label": "note",
        "shape_type": "quadrilateral",
        "points": [[120, 10], [170, 10], [170, 40], [120, 40]],
        "description": "memo",
    },
    {
        "label": "ignored",
        "shape_type": "point",
        "points": [[100, 40]],
        "description": "not exported",
    },
]


def test_ppocr_rec_data_matches_json_and_ignores_label_file(tmp_path):
    image = _make_ocr_image(tmp_path / "imgs" / "ocr_0001.png")
    data = _xlabel("imgs/ocr_0001.png", 240, 80, PPOCR_REC_SHAPES)
    sidecar = _write_json(tmp_path / "old_labels" / "ocr_0001.json", data)
    poison = tmp_path / "poison" / "ocr_0001.json"
    poison.parent.mkdir()
    poison.write_text("not json", encoding="utf-8")

    old_out = tmp_path / "json_out"
    new_out = tmp_path / "data_out"
    for directory in (old_out, new_out):
        (directory / "crop_img").mkdir(parents=True)

    old_result = LabelConverter().custom_to_ppocr(
        image, sidecar, str(old_out), "rec"
    )
    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ):
        new_result = LabelConverter().custom_to_ppocr(
            image, str(poison), str(new_out), "rec", data=data
        )

    assert old_result is None and new_result is None
    for name in ("Label.txt", "rec_gt.txt"):
        _assert_bytes_equal(old_out / name, new_out / name)

    old_crops = sorted(path.name for path in (old_out / "crop_img").iterdir())
    new_crops = sorted(path.name for path in (new_out / "crop_img").iterdir())
    assert new_crops == old_crops
    assert new_crops == [
        "ocr_0001_crop_0.jpg",
        "ocr_0001_crop_1.jpg",
        "ocr_0001_crop_2.jpg",
    ]
    for name in old_crops:
        _assert_bytes_equal(
            old_out / "crop_img" / name, new_out / "crop_img" / name
        )

    rec_gt = (new_out / "rec_gt.txt").read_text(encoding="utf-8")
    assert rec_gt.splitlines() == [
        "crop_img/ocr_0001_crop_0.jpg\thello",
        "crop_img/ocr_0001_crop_1.jpg\tworld",
        "crop_img/ocr_0001_crop_2.jpg\tmulti",
    ]
    label_txt = (new_out / "Label.txt").read_text(encoding="utf-8")
    assert "imgs/ocr_0001.png" in label_txt
    # The poisoned label_file path was never read.
    assert "hello" in label_txt and "world" in label_txt


def test_ppocr_kie_data_matches_json_and_returns_class_set(tmp_path):
    image = _make_ocr_image(tmp_path / "imgs" / "ocr_0002.png")
    data = _xlabel("imgs/ocr_0002.png", 240, 80, PPOCR_KIE_SHAPES)
    sidecar = _write_json(tmp_path / "old_labels" / "ocr_0002.json", data)
    old_out = tmp_path / "json_out"
    new_out = tmp_path / "data_out"
    old_out.mkdir()
    new_out.mkdir()

    old_result = LabelConverter().custom_to_ppocr(
        image, sidecar, str(old_out), "kie"
    )
    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ):
        new_result = LabelConverter().custom_to_ppocr(
            image, None, str(new_out), "kie", data=data
        )

    assert isinstance(old_result, set)
    assert isinstance(new_result, set)
    assert old_result == new_result == {"title", "total", "note"}
    _assert_bytes_equal(
        old_out / "ppocr_kie.json", new_out / "ppocr_kie.json"
    )
    records = json.loads(
        (new_out / "ppocr_kie.json")
        .read_text(encoding="utf-8")
        .splitlines()[0]
        .split("\t", 1)[1]
    )
    assert [record["label"] for record in records] == [
        "title",
        "total",
        "note",
    ]
    assert [record["transcription"] for record in records] == [
        "Invoice",
        "100",
        "memo",
    ]
    assert records[1]["difficult"] is True
    assert records[1]["linking"] == [[0, 1]]
    # Missing optional keys fall back to the legacy defaults.
    assert records[2]["id"] == 0
    assert records[2]["linking"] == []
    assert records[2]["difficult"] is False


@pytest.mark.parametrize("mode", ["kie", "rec"])
@pytest.mark.parametrize("label_file", [None, ""])
def test_ppocr_missing_data_and_label_keeps_return_types(
    tmp_path, mode, label_file
):
    image = _make_ocr_image(tmp_path / "imgs" / "missing.png")
    out_dir = tmp_path / f"out_{mode}"
    out_dir.mkdir()
    if mode == "rec":
        (out_dir / "crop_img").mkdir()

    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("missing label must not be read"),
    ):
        result = LabelConverter().custom_to_ppocr(
            image, label_file, str(out_dir), mode
        )

    if mode == "kie":
        assert isinstance(result, set)
        assert result == set()
    else:
        assert result is None
    assert list(out_dir.iterdir()) == (
        [out_dir / "crop_img"] if mode == "rec" else []
    )


def test_ppocr_missing_nonexistent_label_keeps_return_types(tmp_path):
    image = _make_ocr_image(tmp_path / "imgs" / "missing.png")
    missing = tmp_path / "missing.json"
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    assert (
        LabelConverter().custom_to_ppocr(
            image, str(missing), str(out_dir), "kie"
        )
        == set()
    )
    assert (
        LabelConverter().custom_to_ppocr(
            image, str(missing), str(out_dir), "rec"
        )
        is None
    )
    assert list(out_dir.iterdir()) == []


@pytest.mark.parametrize("mode", ["kie", "rec"])
def test_ppocr_empty_data_returns_empty_without_writing(tmp_path, mode):
    image = _make_ocr_image(tmp_path / "imgs" / "empty.png")
    out_dir = tmp_path / f"out_{mode}"
    out_dir.mkdir()
    if mode == "rec":
        (out_dir / "crop_img").mkdir()
    data = _xlabel("imgs/empty.png", 240, 80, [])

    with mock.patch.object(
        converter_module.LabelConverter,
        "read_json",
        side_effect=AssertionError("data input must not read label JSON"),
    ):
        result = LabelConverter().custom_to_ppocr(
            image, "", str(out_dir), mode, data=data
        )

    if mode == "kie":
        assert result == set()
        assert list(out_dir.iterdir()) == []
    else:
        assert result is None
        assert (out_dir / "crop_img").exists()
        assert not (out_dir / "Label.txt").exists()
        assert not (out_dir / "rec_gt.txt").exists()
