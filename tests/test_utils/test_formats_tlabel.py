"""Tests for the external ``.tlabel`` format layer (fork.90).

The contract is measured from 10578 real files, so the cases below pin the
facts the conversion depends on: the centre-form ``ybox``, the tolerated
``{"p": [x, y]}`` variant, the unreliable ``rbox`` (never read), the image tags
derived from the object attributes, and the writer's byte layout.
"""

import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path

import pytest

from anylabeling.services.formats import tlabel


@pytest.fixture
def file_tmp():
    """Disposable directory below ``temporary`` (see test_dataset_db.conftest).

    ``tmp_path`` creates 0o700 directories on Windows, whose DACL the sandboxed
    test process cannot list; a normal-mode directory avoids that.
    """

    root = (
        Path(__file__).resolve().parents[2]
        / "temporary"
        / "tlabel-tests"
        / f"tlabel-test-{uuid.uuid4().hex[:10]}"
    )
    root.mkdir(parents=True)
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def bbox_file(**overrides):
    data = {
        "imageWidth": 200,
        "imageHeight": 100,
        "sourceFileName": "a.jpg",
        "bboxes": [
            {
                "ybox": [0.5, 0.5, 0.2, 0.4],
                "objectId": 0,
                "objectName": "划伤@side@线状@严重",
                "objectCode": "",
                "gradeId": 3,
                "confidence": 0.0,
                "mutilLabel": [
                    {"dimen": "缺陷", "dvalue": "划伤"},
                    {"dimen": "位置", "dvalue": "side"},
                    {"dimen": "形状", "dvalue": "线状"},
                    {"dimen": "程度", "dvalue": "严重"},
                ],
            }
        ],
        "segments": [],
        "tags": {"V": "", "PJC": ""},
        "labels": {"isLabeled": True, "isLabelOK": False},
        "isMutilLabel": True,
        "version": "v4.0",
        "annotatedBy": "tester",
        "annotatedAt": "2026/10/21 23:34:34",
        "imageHash": "0123456789abcdef0123456789abcdef",
    }
    data.update(overrides)
    return data


def segment_entry(name="压伤@RT", points=None):
    points = points or [
        {"x": 0.1, "y": 0.2},
        {"x": 0.3, "y": 0.2},
        {"x": 0.3, "y": 0.4},
        {"x": 0.1, "y": 0.4},
    ]
    return {
        "points": [points],
        "rbox": {"x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0},
        "objectId": 1,
        "objectName": name,
        "objectCode": "",
        "groupId": 0,
        "shapeId": 0,
        "shapeType": "quadbox",
        "gradeId": 0,
        "confidence": 0.0,
        "mask": None,
        "selected": True,
    }


def test_bbox_corners_uses_the_centre_form():
    corners = tlabel.bbox_corners([0.5, 0.5, 0.2, 0.4])
    assert [value for point in corners for value in point] == pytest.approx(
        [0.4, 0.3, 0.6, 0.3, 0.6, 0.7, 0.4, 0.7]
    )
    assert tlabel.bbox_corners([0.5, 0.5, 0.2]) is None
    assert tlabel.bbox_corners(["x", 0.5, 0.2, 0.4]) is None


def test_parse_keeps_objects_and_reports_recoverable_problems():
    data = bbox_file()
    data["bboxes"].append({"ybox": [0, 0, 0], "objectName": "bad"})
    data["segments"] = [{"points": [], "objectName": "empty"}]
    annotation = tlabel.parse_tlabel(data)
    assert len(annotation.bboxes) == 1
    assert annotation.segments == []
    assert len(annotation.warnings) == 2


def test_parse_accepts_the_p_pair_point_variant():
    data = bbox_file(bboxes=[], segments=[segment_entry()])
    data["segments"][0]["points"] = [
        [{"p": [0.1, 0.2]}, {"p": [0.3, 0.2]}, {"p": [0.3, 0.4]}]
    ]
    data["segments"][0]["objectName"] = "崩边"
    annotation = tlabel.parse_tlabel(data)
    assert len(annotation.segments) == 1
    assert annotation.segments[0].points[0] == (0.1, 0.2)


def test_parse_rejects_a_non_object_document():
    with pytest.raises(tlabel.TLabelError):
        tlabel.parse_tlabel(["not", "an", "object"])


def test_dimension_tags_union_grade_and_dimensions():
    data = bbox_file()
    data["bboxes"].append(
        {
            "ybox": [0.5, 0.5, 0.1, 0.1],
            "objectName": "压伤@RT@块状@轻微",
            "gradeId": 4,
            "mutilLabel": [
                {"dimen": "缺陷", "dvalue": "压伤"},
                {"dimen": "位置", "dvalue": "RT"},
                {"dimen": "形状", "dvalue": "块状"},
                {"dimen": "程度", "dvalue": "轻微"},
            ],
        }
    )
    annotation = tlabel.parse_tlabel(data)
    tags = tlabel.dimension_tags(annotation)
    assert tags == [
        "等级-3",
        "等级-4",
        "缺陷-划伤",
        "缺陷-压伤",
        "位置-RT",
        "位置-side",
        "形状-块状",
        "形状-线状",
        "程度-严重",
        "程度-轻微",
    ]


def test_dimension_tags_falls_back_to_segment_grades():
    data = bbox_file(bboxes=[], segments=[segment_entry()])
    annotation = tlabel.parse_tlabel(data)
    assert tlabel.dimension_tags(annotation) == ["等级-0"]


def test_build_payload_hbb_reads_bboxes_and_scales_to_pixels():
    annotation = tlabel.parse_tlabel(bbox_file())
    payload = tlabel.build_payload(
        annotation, mode="hbb", width=200, height=100
    )
    shapes = payload["shapes"]
    assert len(shapes) == 1
    assert shapes[0]["shape_type"] == "rectangle"
    assert shapes[0]["label"] == "划伤@side@线状@严重"
    assert [
        value for point in shapes[0]["points"] for value in point
    ] == pytest.approx([80.0, 30.0, 120.0, 30.0, 120.0, 70.0, 80.0, 70.0])
    assert payload["tags"] == [
        "等级-3",
        "缺陷-划伤",
        "位置-side",
        "形状-线状",
        "程度-严重",
    ]
    assert payload["editor"] == "tester"
    assert payload["modified_at"] == tlabel.annotated_at_to_iso(
        "2026/10/21 23:34:34"
    )
    assert payload["extra"][tlabel.EXTRA_KEY]["version"] == "v4.0"


def test_build_payload_obb_and_seg_read_segments_with_the_paired_label():
    data = bbox_file()
    data["segments"] = [segment_entry(name="崩边（缺口）@RT@严重")]
    annotation = tlabel.parse_tlabel(data)

    obb = tlabel.build_payload(annotation, mode="obb", width=200, height=100)
    assert obb["shapes"][0]["shape_type"] == "rotation"
    assert obb["shapes"][0]["label"] == "划伤@side@线状@严重"

    seg = tlabel.build_payload(annotation, mode="seg", width=200, height=100)
    assert seg["shapes"][0]["shape_type"] == "polygon"
    assert seg["shapes"][0]["label"] == "划伤@side@线状@严重"


def test_build_payload_keeps_the_segment_label_without_a_bbox_partner():
    data = bbox_file()
    data["segments"] = [segment_entry(name="崩边")]
    data["segments"].append(segment_entry(name="毛屑"))
    annotation = tlabel.parse_tlabel(data)
    payload = tlabel.build_payload(
        annotation, mode="seg", width=200, height=100
    )
    assert [shape["label"] for shape in payload["shapes"]] == [
        "划伤@side@线状@严重",
        "毛屑",
    ]


def test_build_payload_rejects_unknown_modes_and_sizes():
    annotation = tlabel.parse_tlabel(bbox_file())
    with pytest.raises(tlabel.TLabelError):
        tlabel.build_payload(annotation, mode="pose", width=200, height=100)
    with pytest.raises(tlabel.TLabelError):
        tlabel.build_payload(annotation, mode="hbb", width=0, height=100)


def test_annotated_at_is_converted_both_ways():
    iso = tlabel.annotated_at_to_iso("2026/10/21 23:34:34")
    assert iso.startswith("2026-10-21T23:34:34")
    assert tlabel.iso_to_annotated_at(iso) == "2026/10/21 23:34:34"
    assert tlabel.annotated_at_to_iso("") == ""
    assert tlabel.annotated_at_to_iso("not a date") == ""


def test_grade_from_tags_requires_a_single_value():
    assert tlabel.grade_from_tags(["等级-3", "缺陷-x"]) == 3
    assert tlabel.grade_from_tags(["等级-3", "等级-4"]) == 0
    assert tlabel.grade_from_tags([]) == 0


def test_dimensions_from_label_follows_the_source_order():
    assert tlabel.dimensions_from_label("划伤@side@线状@严重") == [
        {"dimen": "缺陷", "dvalue": "划伤"},
        {"dimen": "位置", "dvalue": "side"},
        {"dimen": "形状", "dvalue": "线状"},
        {"dimen": "程度", "dvalue": "严重"},
    ]
    assert tlabel.dimensions_from_label("残胶") == [
        {"dimen": "缺陷", "dvalue": "残胶"}
    ]
    assert tlabel.dimensions_from_label("") == []


def test_dimensions_from_label_prefers_the_tag_value_over_the_position():
    """A name may omit a dimension, which shifts every later part.

    ``脏污@块状@轻微`` (缺陷/形状/程度) loses its 位置: read positionally the
    parts would become 缺陷/位置/形状.  The image tags still say which value
    belongs to which dimension, so they are consulted first.
    """

    lookup = tlabel.dimension_lookup(
        ["等级-3", "缺陷-脏污", "位置-side", "形状-块状", "程度-轻微"]
    )
    assert tlabel.dimensions_from_label("脏污@块状@轻微", lookup) == [
        {"dimen": "缺陷", "dvalue": "脏污"},
        {"dimen": "形状", "dvalue": "块状"},
        {"dimen": "程度", "dvalue": "轻微"},
    ]
    assert tlabel.dimensions_from_label("脏污@块状@轻微") == [
        {"dimen": "缺陷", "dvalue": "脏污"},
        {"dimen": "位置", "dvalue": "块状"},
        {"dimen": "形状", "dvalue": "轻微"},
    ]


def test_tlabel_document_uses_the_tags_to_rebuild_mutil_label():
    document = tlabel.tlabel_document(
        [
            {
                "label": "脏污@块状@轻微",
                "shape_type": "rectangle",
                "points": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
            }
        ],
        image_name="a.jpg",
        width=100,
        height=100,
        tags=["缺陷-脏污", "位置-side", "形状-块状", "程度-轻微"],
    )
    assert document["bboxes"][0]["mutilLabel"] == [
        {"dimen": "缺陷", "dvalue": "脏污"},
        {"dimen": "形状", "dvalue": "块状"},
        {"dimen": "程度", "dvalue": "轻微"},
    ]


def test_tlabel_document_recomputes_rbox_and_uses_the_centre_form():
    shapes = [
        {
            "label": "划伤@side",
            "shape_type": "rectangle",
            "points": [[10.0, 20.0], [30.0, 20.0], [30.0, 60.0], [10.0, 60.0]],
        },
        {
            "label": "压伤@RT",
            "shape_type": "polygon",
            "points": [[20.0, 10.0], [40.0, 10.0], [40.0, 30.0], [20.0, 30.0]],
        },
    ]
    document = tlabel.tlabel_document(
        shapes,
        image_name="a.jpg",
        width=200,
        height=100,
        tags=["等级-4"],
        extra={"tag_keys": ["V"], "labels": {"isLabeled": True}},
        editor="tester",
        modified_at="2026-10-21T23:34:34+08:00",
        image_hash="abc",
        class_index={"划伤@side": 7},
    )
    assert list(document) == [
        "imageWidth",
        "imageHeight",
        "sourceFileName",
        "bboxes",
        "segments",
        "tags",
        "labels",
        "isMutilLabel",
        "version",
        "annotatedBy",
        "annotatedAt",
        "imageHash",
    ]
    bbox = document["bboxes"][0]
    assert bbox["ybox"] == pytest.approx([0.1, 0.4, 0.1, 0.4])
    assert bbox["gradeId"] == 4
    assert bbox["objectId"] == 7
    assert bbox["mutilLabel"] == [
        {"dimen": "缺陷", "dvalue": "划伤"},
        {"dimen": "位置", "dvalue": "side"},
    ]
    segment = document["segments"][0]
    assert segment["rbox"] == pytest.approx(
        {"x": 0.1, "y": 0.1, "w": 0.1, "h": 0.2}
    )
    assert segment["shapeType"] == "quadbox"
    assert [
        value
        for point in segment["points"][0]
        for value in (point["x"], point["y"])
    ] == pytest.approx([0.1, 0.1, 0.2, 0.1, 0.2, 0.3, 0.1, 0.3])
    assert document["tags"] == {"V": ""}
    assert document["labels"] == {"isLabeled": True}
    assert document["annotatedAt"] == "2026/10/21 23:34:34"


def test_multi_grade_images_export_grade_zero():
    document = tlabel.tlabel_document(
        [{"label": "a", "shape_type": "rectangle", "points": [[0, 0], [1, 1]]}],
        image_name="a.jpg",
        width=10,
        height=10,
        tags=["等级-1", "等级-2"],
    )
    assert document["bboxes"][0]["gradeId"] == 0


def test_writer_matches_the_source_layout(file_tmp):
    document = bbox_file()
    path = file_tmp / "a.tlabel"
    tlabel.write_tlabel_file(str(path), document)
    raw = path.read_bytes()
    assert b"\r\n" in raw
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert not raw.endswith(b"\n")
    assert raw == tlabel.dump_tlabel(document).encode("utf-8")
    assert json.loads(raw.decode("utf-8")) == document


def test_round_trip_through_the_writer_and_the_parser():
    annotation = tlabel.parse_tlabel(bbox_file())
    payload = tlabel.build_payload(
        annotation, mode="hbb", width=200, height=100
    )
    document = tlabel.tlabel_document(
        payload["shapes"],
        image_name="a.jpg",
        width=200,
        height=100,
        tags=payload["tags"],
        extra=payload["extra"][tlabel.EXTRA_KEY],
        editor=annotation.annotated_by,
        modified_at=payload["modified_at"],
        image_hash=annotation.image_hash,
    )
    reparsed = tlabel.parse_tlabel(json.loads(tlabel.dump_tlabel(document)))
    assert reparsed.width == 200
    assert reparsed.height == 100
    assert reparsed.annotated_by == "tester"
    assert reparsed.bboxes[0].label == "划伤@side@线状@严重"
    assert reparsed.bboxes[0].grade_id == 3
    assert reparsed.bboxes[0].dimensions["位置"] == "side"


def test_find_tlabel_for_image_is_case_insensitive(file_tmp):
    image = file_tmp / "S001_Fliplr.jpg"
    image.write_bytes(b"x")
    assert tlabel.find_tlabel_for_image(str(image)) is None
    label = file_tmp / "S001_Fliplr.TLABEL"
    label.write_text("{}", encoding="utf-8")
    found = tlabel.find_tlabel_for_image(str(image))
    assert found is not None
    assert os.path.samefile(found, label)


def test_file_md5_matches_hashlib(file_tmp):
    image = file_tmp / "a.jpg"
    image.write_bytes(b"payload")
    assert tlabel.file_md5(str(image)) == hashlib.md5(b"payload").hexdigest()
    assert tlabel.file_md5(str(file_tmp / "missing.jpg")) == ""


def test_load_reports_invalid_json(file_tmp):
    broken = file_tmp / "a.tlabel"
    broken.write_text("{", encoding="utf-8")
    with pytest.raises(tlabel.TLabelError):
        tlabel.load_tlabel_file(str(broken))
    with pytest.raises(tlabel.TLabelError):
        tlabel.load_tlabel_file(str(file_tmp / "missing.tlabel"))


def test_unknown_top_level_keys_are_preserved_for_export():
    data = bbox_file()
    data["extraField"] = {"keep": 1}
    annotation = tlabel.parse_tlabel(data)
    assert annotation.extra == {"extraField": {"keep": 1}}
    stored = tlabel.image_extra(annotation)
    assert stored["extra"] == {"extraField": {"keep": 1}}
