"""Upload-converter contract for the database importer (T10).

The non-YOLO "Upload" converters used to write a JSON sidecar and return
``None``.  Database mode needs the payload in memory instead, so every upload
converter accepts ``write=False`` (no file is created, the payload is
returned) while the default ``write=True`` keeps the historical file output
byte-compatible for CLI/legacy callers.
"""

import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from anylabeling.services.formats.label_converter import LabelConverter

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _image(path, width=100, height=60):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.zeros((height, width, 3), dtype=np.uint8)).save(path)
    return str(path)


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return str(path)


def _write_json(path, data):
    return _write(path, json.dumps(data, ensure_ascii=False))


def _files(directory):
    directory = Path(directory)
    if not directory.exists():
        return []
    return sorted(
        str(path) for path in directory.rglob("*") if path.is_file()
    )


def _voc_xml(*, filename="a.png", width=100, height=60, objects=""):
    return (
        "<annotation>"
        f"<filename>{filename}</filename>"
        f"<size><width>{width}</width><height>{height}</height></size>"
        f"{objects}</annotation>"
    )


VOC_BOX = (
    "<object><name>dog</name><difficult>1</difficult><bndbox>"
    "<xmin>2</xmin><ymin>3</ymin><xmax>30</xmax><ymax>20</ymax>"
    "</bndbox></object>"
)
VOC_POLYGON = (
    "<object><name>cat</name><polygon>"
    "<x1>1</x1><y1>1</y1><x2>15</x2><y2>1</y2>"
    "<x3>15</x3><y3>10</y3><x4>1</x4><y4>10</y4>"
    "</polygon></object>"
)


# ---------------------------------------------------------------------------
# VOC
# ---------------------------------------------------------------------------


def test_voc_write_false_returns_payload_and_keeps_default_write(tmp_path):
    xml = _write(
        tmp_path / "a.xml",
        _voc_xml(objects=VOC_BOX + VOC_POLYGON),
    )
    output = tmp_path / "out" / "a.json"
    converter = LabelConverter()

    payload = converter.voc_to_custom(
        xml, str(output), "a.png", "polygon", write=False
    )

    assert not output.exists()
    assert payload["imagePath"] == "a.png"
    assert (payload["imageWidth"], payload["imageHeight"]) == (100, 60)
    assert [shape["label"] for shape in payload["shapes"]] == ["dog", "cat"]
    assert [shape["shape_type"] for shape in payload["shapes"]] == [
        "rectangle",
        "polygon",
    ]
    assert payload["shapes"][0]["difficult"] is True
    assert payload["shapes"][0]["points"] == [
        [2.0, 3.0],
        [30.0, 3.0],
        [30.0, 20.0],
        [2.0, 20.0],
    ]

    # The historical default (no ``write=``) still writes the same payload.
    output.parent.mkdir(parents=True, exist_ok=True)
    default_converter = LabelConverter()
    result = default_converter.voc_to_custom(
        xml, str(output), "a.png", "polygon"
    )
    assert result == payload
    assert json.loads(output.read_text(encoding="utf-8")) == payload


def test_voc_write_false_accepts_none_output_file(tmp_path):
    xml = _write(tmp_path / "a.xml", _voc_xml(objects=VOC_BOX))
    payload = LabelConverter().voc_to_custom(
        xml, None, "a.png", "rectangle", write=False
    )
    assert len(payload["shapes"]) == 1
    assert [str(p) for p in tmp_path.rglob("*.json")] == []


# ---------------------------------------------------------------------------
# COCO
# ---------------------------------------------------------------------------


def _coco_source(image_names, annotations):
    return {
        "images": [
            {
                "id": position + 1,
                "file_name": name,
                "width": 100,
                "height": 60,
            }
            for position, name in enumerate(image_names)
        ],
        "categories": [{"id": 1, "name": "dog"}],
        "annotations": annotations,
    }


def _coco_rect(image_id, bbox=(10, 5, 40, 20)):
    return {
        "id": image_id,
        "image_id": image_id,
        "category_id": 1,
        "bbox": list(bbox),
        "segmentation": [],
        "area": 800,
        "iscrowd": 0,
    }


def test_coco_write_false_returns_payloads_and_keeps_default_write(tmp_path):
    source = _write_json(
        tmp_path / "coco.json",
        _coco_source(
            ["frames/a.png", "frames/b.png"],
            [
                _coco_rect(1),
                {
                    "id": 2,
                    "image_id": 1,
                    "category_id": 1,
                    "bbox": [1, 2, 3, 4],
                    "segmentation": [],
                    "area": 12,
                    "iscrowd": 0,
                },
            ],
        ),
    )
    out_dir = tmp_path / "out"
    converter = LabelConverter()

    payloads = converter.coco_to_custom(
        source, str(out_dir), "rectangle", write=False
    )

    assert not out_dir.exists()
    assert [payload["imagePath"] for payload in payloads] == [
        "a.png",
        "b.png",
    ]
    assert [len(payload["shapes"]) for payload in payloads] == [2, 0]
    assert payloads[0]["imageWidth"] == 100
    assert payloads[0]["shapes"][1]["points"] == [
        [1, 2],
        [4, 2],
        [4, 6],
        [1, 6],
    ]

    out_dir.mkdir()
    legacy = LabelConverter().coco_to_custom(
        source, str(out_dir), "rectangle"
    )
    assert legacy == payloads
    assert json.loads(
        (out_dir / "a.json").read_text(encoding="utf-8")
    ) == payloads[0]
    assert json.loads(
        (out_dir / "b.json").read_text(encoding="utf-8")
    ) == payloads[1]


def test_coco_write_false_polygon_and_pose(tmp_path):
    polygon_source = _write_json(
        tmp_path / "coco_seg.json",
        {
            "images": [
                {"id": 1, "file_name": "a.png", "width": 100, "height": 60}
            ],
            "categories": [{"id": 1, "name": "dog"}],
            "annotations": [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "bbox": [10, 5, 40, 20],
                    "segmentation": [[10, 5, 50, 5, 50, 25, 10, 25]],
                    "area": 800,
                    "iscrowd": 0,
                }
            ],
        },
    )
    payloads = LabelConverter().coco_to_custom(
        polygon_source, None, "polygon", write=False
    )
    assert payloads[0]["shapes"][0]["shape_type"] == "polygon"
    assert payloads[0]["shapes"][0]["label"] == "dog"

    pose_source = _write_json(
        tmp_path / "coco_pose.json",
        {
            "images": [
                {"id": 1, "file_name": "p.png", "width": 100, "height": 60}
            ],
            "categories": [
                {"id": 1, "name": "person", "keypoints": ["nose", "eye"]}
            ],
            "annotations": [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "bbox": [10, 5, 40, 30],
                    "segmentation": [],
                    "area": 1200,
                    "iscrowd": 0,
                    "keypoints": [20, 15, 2, 28, 12, 2],
                    "num_keypoints": 2,
                }
            ],
        },
    )
    payloads = LabelConverter().coco_to_custom(
        pose_source, None, "pose", write=False
    )
    shapes = payloads[0]["shapes"]
    assert [shape["shape_type"] for shape in shapes] == [
        "rectangle",
        "point",
        "point",
    ]
    assert [shape["label"] for shape in shapes] == ["person", "nose", "eye"]
    assert all(shape["group_id"] == 0 for shape in shapes)


# ---------------------------------------------------------------------------
# DOTA
# ---------------------------------------------------------------------------


def test_dota_write_false_returns_payload_and_keeps_default_write(tmp_path):
    image = _image(tmp_path / "images" / "a.png", 100, 60)
    label = _write(
        tmp_path / "a.txt", "10 10 40 12 38 30 8 28 plane 1\n"
    )
    output = tmp_path / "out" / "a.json"

    payload = LabelConverter().dota_to_custom(
        label, str(output), image, write=False
    )

    assert not output.exists()
    shape = payload["shapes"][0]
    assert shape["shape_type"] == "rotation"
    assert shape["label"] == "plane"
    assert shape["difficult"] is True
    assert shape["direction"] == pytest.approx(
        LabelConverter.calculate_rotation_theta(
            [[10, 10], [40, 12], [38, 30], [8, 28]]
        )
    )
    assert payload["imagePath"] == "a.png"
    assert (payload["imageWidth"], payload["imageHeight"]) == (100, 60)

    output.parent.mkdir(parents=True, exist_ok=True)
    default = LabelConverter().dota_to_custom(label, str(output), image)
    assert default == payload
    assert json.loads(output.read_text(encoding="utf-8")) == payload


# ---------------------------------------------------------------------------
# Mask
# ---------------------------------------------------------------------------


def test_mask_write_false_returns_payload_and_keeps_default_write(tmp_path):
    image = _image(tmp_path / "images" / "a.png", 8, 6)
    mask = np.zeros((6, 8), dtype=np.uint8)
    mask[1:5, 1:6] = 1
    mask_path = tmp_path / "labels" / "a.png"
    mask_path.parent.mkdir(parents=True)
    Image.fromarray(mask, mode="L").save(mask_path)
    mapping_table = {"type": "grayscale", "colors": {"cat": 1}}
    output = tmp_path / "out" / "a.json"

    payload = LabelConverter().mask_to_custom(
        str(mask_path), str(output), image, mapping_table, write=False
    )

    assert not output.exists()
    assert [shape["label"] for shape in payload["shapes"]] == ["cat"]
    assert payload["shapes"][0]["shape_type"] == "polygon"
    assert len(payload["shapes"][0]["points"]) >= 3
    assert (payload["imageWidth"], payload["imageHeight"]) == (8, 6)

    output.parent.mkdir(parents=True, exist_ok=True)
    default = LabelConverter().mask_to_custom(
        str(mask_path), str(output), image, mapping_table
    )
    assert default == payload
    assert json.loads(output.read_text(encoding="utf-8")) == payload


@pytest.mark.parametrize("mask_type", ["grayscale", "rgb"])
def test_mask_import_keeps_holes_for_grayscale_and_rgb(
    tmp_path, mask_type
):
    image = _image(tmp_path / "images" / "a.png", 12, 10)
    mask_path = tmp_path / "labels" / "a.png"
    mask_path.parent.mkdir(parents=True)
    if mask_type == "grayscale":
        mask = np.zeros((10, 12), dtype=np.uint8)
        mask[1:9, 1:11] = 1
        mask[3:5, 4:6] = 0
        Image.fromarray(mask, mode="L").save(mask_path)
        mapping_table = {"type": "grayscale", "colors": {"cat": 1}}
    else:
        mask = np.zeros((10, 12, 3), dtype=np.uint8)
        mask[1:9, 1:11] = (10, 20, 30)
        mask[3:5, 4:6] = (0, 0, 0)
        Image.fromarray(mask).save(mask_path)
        mapping_table = {"type": "rgb", "colors": {"cat": [10, 20, 30]}}
    output = tmp_path / "out" / "a.json"

    payload = LabelConverter().mask_to_custom(
        str(mask_path), str(output), image, mapping_table, write=False
    )

    assert not output.exists()
    assert [shape["label"] for shape in payload["shapes"]] == ["cat"]
    shape = payload["shapes"][0]
    assert shape["shape_type"] == "polygon"
    assert len(shape["holes"]) == 1
    hole_xs = [point[0] for point in shape["holes"][0]]
    hole_ys = [point[1] for point in shape["holes"][0]]
    assert (min(hole_xs), max(hole_xs)) == (4, 5)
    assert (min(hole_ys), max(hole_ys)) == (3, 4)
    outer_xs = [point[0] for point in shape["points"]]
    outer_ys = [point[1] for point in shape["points"]]
    assert (min(outer_xs), max(outer_xs)) == (1, 10)
    assert (min(outer_ys), max(outer_ys)) == (1, 8)

    output.parent.mkdir(parents=True, exist_ok=True)
    default = LabelConverter().mask_to_custom(
        str(mask_path), str(output), image, mapping_table
    )
    assert default == payload
    assert json.loads(output.read_text(encoding="utf-8")) == payload


# ---------------------------------------------------------------------------
# MMGD
# ---------------------------------------------------------------------------


def test_mmgd_write_false_filters_labels_and_thresholds(tmp_path):
    classes_file = _write(tmp_path / "classes.txt", "cat\ndog\n")
    image = _image(tmp_path / "images" / "a.png", 100, 60)
    label = _write_json(
        tmp_path / "labels" / "a.json",
        {
            "labels": [0, 1, 0],
            "scores": [0.9, 0.4, 0.95],
            "bboxes": [[10, 10, 30, 30], [5, 5, 20, 20], [40, 40, 60, 50]],
        },
    )
    output = tmp_path / "out" / "a.json"
    converter = LabelConverter(classes_file=classes_file)

    payload = converter.mmgd_to_custom(
        label,
        str(output),
        image,
        ["cat", "dog"],
        {"cat": 0.5, "dog": 0.5},
        write=False,
    )

    assert not output.exists()
    assert [shape["label"] for shape in payload["shapes"]] == ["cat", "cat"]
    assert [shape["score"] for shape in payload["shapes"]] == [0.9, 0.95]
    assert payload["shapes"][0]["shape_type"] == "rectangle"
    assert payload["shapes"][0]["points"] == [
        [10, 10],
        [30, 10],
        [30, 30],
        [10, 30],
    ]
    assert payload["imagePath"] == "a.png"

    output.parent.mkdir(parents=True, exist_ok=True)
    default = LabelConverter(classes_file=classes_file).mmgd_to_custom(
        label,
        str(output),
        image,
        ["cat", "dog"],
        {"cat": 0.5, "dog": 0.5},
    )
    assert default == payload
    assert json.loads(output.read_text(encoding="utf-8")) == payload


def test_mmgd_missing_keys_still_raise_without_writing(tmp_path):
    image = _image(tmp_path / "images" / "a.png", 100, 60)
    label = _write_json(tmp_path / "labels" / "a.json", {"labels": [0]})
    output = tmp_path / "out" / "a.json"
    converter = LabelConverter(classes=["cat"])

    with pytest.raises(ValueError, match="Missing required keys"):
        converter.mmgd_to_custom(
            label,
            str(output),
            image,
            ["cat"],
            {"cat": 0.5},
            write=False,
        )
    assert not output.exists()


# ---------------------------------------------------------------------------
# MOT
# ---------------------------------------------------------------------------


def _mot_gt(tmp_path):
    return _write(
        tmp_path / "gt.txt",
        "1,1,10,10,20,30,1,0,1\n"
        "1,2,20,20,10,10,1,1,1\n"
        "2,1,5,5,15,15,1,0,1\n",
    )


def _mot_classes(tmp_path):
    return _write(tmp_path / "classes.txt", "person\ncar\n")


def test_mot_image_files_write_false_uses_target_paths(tmp_path):
    classes_file = _mot_classes(tmp_path)
    gt_file = _mot_gt(tmp_path)
    image_a = _image(tmp_path / "images" / "img_0001.png", 80, 60)
    image_b = _image(tmp_path / "images" / "img_0002.png", 80, 60)
    out_dir = tmp_path / "out"
    converter = LabelConverter(classes_file=classes_file)

    payloads = converter.mot_to_custom(
        gt_file,
        str(out_dir),
        None,
        image_files=[image_a, image_b],
        write=False,
    )

    assert not out_dir.exists()
    assert [payload["imagePath"] for payload in payloads] == [
        image_a,
        image_b,
    ]
    first = payloads[0]
    assert (first["imageWidth"], first["imageHeight"]) == (80, 60)
    assert [shape["label"] for shape in first["shapes"]] == ["person", "car"]
    assert [shape["group_id"] for shape in first["shapes"]] == [1, 2]
    assert first["shapes"][0]["points"] == [
        [10, 10],
        [30, 10],
        [30, 40],
        [10, 40],
    ]
    assert [shape["group_id"] for shape in payloads[1]["shapes"]] == [1]


def test_mot_legacy_directory_scan_still_writes(tmp_path):
    classes_file = _mot_classes(tmp_path)
    gt_file = _mot_gt(tmp_path)
    image_dir = tmp_path / "images"
    _image(image_dir / "img_0001.png", 80, 60)
    _image(image_dir / "img_0002.png", 80, 60)
    _image(image_dir / "img_0003.png", 80, 60)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    converter = LabelConverter(classes_file=classes_file)

    # Without ``image_files`` the historical scan/sidecar behaviour is kept;
    # frame 3 has no annotations and is skipped.
    converter.mot_to_custom(gt_file, str(out_dir), str(image_dir))

    written = sorted(path.name for path in out_dir.iterdir())
    assert written == ["img_0001.json", "img_0002.json"]
    payload = json.loads(
        (out_dir / "img_0001.json").read_text(encoding="utf-8")
    )
    assert payload["imagePath"] == os.path.join(str(out_dir), "img_0001.png")

    # And ``write=False`` with image_files over the same images writes nothing.
    before = _files(tmp_path)
    payloads = converter.mot_to_custom(
        gt_file,
        None,
        None,
        image_files=[
            str(image_dir / "img_0001.png"),
            str(image_dir / "img_0002.png"),
        ],
        write=False,
    )
    assert [payload["imagePath"] for payload in payloads] == [
        str(image_dir / "img_0001.png"),
        str(image_dir / "img_0002.png"),
    ]
    assert _files(tmp_path) == before


# ---------------------------------------------------------------------------
# ODVG
# ---------------------------------------------------------------------------


def _odvg_record(filename, boxes):
    return {
        "filename": filename,
        "height": 60,
        "width": 100,
        "detection": {
            "instances": [
                {"bbox": list(box), "category": category, "score": 0.9}
                for category, box in boxes
            ]
        },
    }


def _odvg_lines(*records):
    return "".join(
        json.dumps(record, ensure_ascii=False) + "\n"
        for record in records
    )


def test_odvg_write_false_jsonl_and_json_forms(tmp_path):
    records = [
        _odvg_record("a.png", [("dog", [1, 2, 10, 20])]),
        _odvg_record("b.png", [("cat", [3, 4, 8, 9]), ("dog", [5, 6, 7, 8])]),
    ]
    jsonl = _write(tmp_path / "od.jsonl", _odvg_lines(*records))
    single = _write_json(tmp_path / "od_single.json", records[0])
    array = _write_json(tmp_path / "od_array.json", records)
    out_dir = tmp_path / "out"
    converter = LabelConverter()

    for source, expected in (
        (jsonl, 2),
        (single, 1),
        (array, 2),
    ):
        payloads = converter.odvg_to_custom(
            source, str(out_dir), write=False
        )
        assert len(payloads) == expected
        assert payloads[0]["imagePath"] == "a.png"
        assert payloads[0]["shapes"][0]["label"] == "dog"
        assert payloads[0]["shapes"][0]["shape_type"] == "rectangle"
        assert payloads[0]["shapes"][0]["points"] == [
            [1, 2],
            [10, 2],
            [10, 20],
            [1, 20],
        ]
        assert not out_dir.exists()

    out_dir.mkdir()
    legacy = converter.odvg_to_custom(jsonl, str(out_dir))
    assert [payload["imagePath"] for payload in legacy] == ["a.png", "b.png"]
    assert (out_dir / "a.json").is_file()
    assert (out_dir / "b.json").is_file()
    assert json.loads(
        (out_dir / "a.json").read_text(encoding="utf-8")
    ) == legacy[0]


# ---------------------------------------------------------------------------
# PPOCR
# ---------------------------------------------------------------------------


def _ppocr_line(image_name, annotations):
    return f"{image_name}\t{json.dumps(annotations, ensure_ascii=False)}\n"


PPOCR_ANNOTATION = {
    "transcription": "hello",
    "points": [[20, 20], [200, 20], [200, 60], [20, 60]],
    "label": "text",
    "id": 7,
    "linking": [[7, 8]],
    "difficult": False,
}


@pytest.mark.parametrize("mode", ["rec", "kie"])
def test_ppocr_image_files_write_false_matches_targets(tmp_path, mode):
    image_a = _image(tmp_path / "images" / "a.png", 240, 80)
    image_b = _image(tmp_path / "images" / "b.png", 240, 80)
    label = _write(
        tmp_path / "Label.txt",
        _ppocr_line("a.png", [PPOCR_ANNOTATION])
        + _ppocr_line("ghost.png", [PPOCR_ANNOTATION]),
    )
    out_dir = tmp_path / "out"
    converter = LabelConverter()

    payloads = converter.ppocr_to_custom(
        label,
        str(out_dir),
        None,
        mode,
        image_files=[image_a, image_b],
        write=False,
    )

    assert not out_dir.exists()
    assert [payload["imagePath"] for payload in payloads] == [image_a]
    payload = payloads[0]
    assert (payload["imageWidth"], payload["imageHeight"]) == (240, 80)
    shape = payload["shapes"][0]
    assert shape["label"] == "text"
    assert shape["description"] == "hello"
    assert shape["group_id"] == 7
    assert shape["kie_linking"] == [[7, 8]]
    assert shape["shape_type"] == "rectangle"


def test_ppocr_image_files_case_insensitive_and_skips_bad_entry(tmp_path):
    image = _image(tmp_path / "images" / "Img.PNG", 240, 80)
    label = _write(
        tmp_path / "Label.txt",
        _ppocr_line("img.png", [PPOCR_ANNOTATION])
        + _ppocr_line("bad.png", "not-json")
        + "\n"
        + "malformed line without tab\n",
    )
    payloads = LabelConverter().ppocr_to_custom(
        label,
        None,
        None,
        "rec",
        image_files=[image],
        write=False,
    )
    assert [payload["imagePath"] for payload in payloads] == [image]
    assert len(payloads[0]["shapes"]) == 1


def test_ppocr_legacy_sidecar_write_is_kept(tmp_path):
    image_dir = tmp_path / "images"
    _image(image_dir / "a.png", 240, 80)
    label = _write(
        tmp_path / "Label.txt", _ppocr_line("a.png", [PPOCR_ANNOTATION])
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    converter = LabelConverter()

    payloads = converter.ppocr_to_custom(
        label, str(out_dir), str(image_dir), "rec"
    )

    assert payloads[0]["imagePath"] == "a.png"
    written = json.loads(
        (out_dir / "a.json").read_text(encoding="utf-8")
    )
    assert written == payloads[0]
    assert [shape["description"] for shape in written["shapes"]] == ["hello"]


def test_ppocr_rejects_unknown_mode(tmp_path):
    label = _write(tmp_path / "Label.txt", "")
    with pytest.raises(ValueError, match="unsupported PPOCR mode"):
        LabelConverter().ppocr_to_custom(
            label, None, None, "det", image_files=[], write=False
        )


# ---------------------------------------------------------------------------
# VLM-R1 OVD
# ---------------------------------------------------------------------------


def test_vlm_r1_write_false_returns_payload_and_keeps_default_write(tmp_path):
    image = _image(tmp_path / "images" / "a.png", 100, 60)
    answer = (
        "<answer>"
        '[{"bbox_2d": [10, 5, 40, 20], "label": "dog"},'
        ' {"bbox_2d": [1, 2, 8, 9], "label": "cat"}]'
        "</answer>"
    )
    output = tmp_path / "out" / "a.json"

    payload = LabelConverter().vlm_r1_ovd_to_custom(
        answer, str(output), image, write=False
    )

    assert not output.exists()
    assert payload["imagePath"] == "a.png"
    assert (payload["imageWidth"], payload["imageHeight"]) == (100, 60)
    assert [shape["label"] for shape in payload["shapes"]] == ["dog", "cat"]
    assert [shape["shape_type"] for shape in payload["shapes"]] == [
        "rectangle",
        "rectangle",
    ]
    assert payload["shapes"][0]["points"] == [
        [10, 5],
        [40, 5],
        [40, 20],
        [10, 20],
    ]

    output.parent.mkdir(parents=True, exist_ok=True)
    default = LabelConverter().vlm_r1_ovd_to_custom(
        answer, str(output), image
    )
    assert default == payload
    assert json.loads(output.read_text(encoding="utf-8")) == payload


def test_vlm_r1_unparsable_answer_returns_empty_payload(tmp_path):
    image = _image(tmp_path / "images" / "a.png", 100, 60)
    payload = LabelConverter().vlm_r1_ovd_to_custom(
        "no boxes here", None, image, write=False
    )
    assert payload["shapes"] == []
    assert payload["imagePath"] == "a.png"
