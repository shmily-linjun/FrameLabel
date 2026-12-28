"""Tests for the shared YOLO row/payload codec.

The parity cases compare the new primitives against the historical
``LabelConverter`` implementation and the training golden values from
``tests/test_auto_training/test_db_dataset.py``; they pin the two profiles
that currently differ (see the task report for the decision points).
"""

from __future__ import annotations

import pytest
import yaml
from PIL import Image

from anylabeling.services.formats.adapters.yolo import (
    count_label_rows,
    encode_lines,
    encode_pose_lines,
    load_pose_schema,
    parse_pose_schema,
    parse_yolo_rows,
    read_label_payload,
    remap_yolo_lines,
    resolve_mode,
)
from anylabeling.services.formats.errors import (
    FormatConfigError,
    FormatParseError,
    FormatUnsupportedError,
    FormatValidationError,
)
from anylabeling.services.formats.contract import PoseSchema


def write_image(path, size=(200, 100)):
    Image.new("RGB", size, "white").save(str(path))
    return str(path)


def write_label(path, text):
    path.write_text(text, encoding="utf-8")
    return str(path)


def legacy_classes_file(tmp_path, names=("person",)):
    path = tmp_path / "classes.txt"
    path.write_text("".join(name + "\n" for name in names), encoding="utf-8")
    return str(path)


def legacy_pose_file(tmp_path, classes=None, has_visible=True):
    path = tmp_path / "pose.yaml"
    data = {
        "classes": classes or {"person": ["nose", "left_eye"]},
        "has_visible": has_visible,
    }
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return str(path)


# ---------------------------------------------------------------------------
# Import: parity with LabelConverter
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "text"),
    [
        ("hbb", "0 0.5 0.5 0.2 0.4\n"),
        ("seg", "0 0.1 0.1 0.5 0.1 0.5 0.4\n"),
        ("obb", "0 0.1 0.1 0.5 0.1 0.5 0.4 0.1 0.4\n"),
    ],
)
def test_read_label_payload_matches_legacy_for_detection_modes(
    tmp_path, mode, text
):
    from anylabeling.views.labeling.label_converter import LabelConverter

    image = write_image(tmp_path / "a.png")
    label = write_label(tmp_path / "a.txt", text)
    classes = legacy_classes_file(tmp_path)
    converter = LabelConverter(classes_file=classes)
    if mode == "obb":
        legacy = converter.yolo_obb_to_custom(
            label, None, image, write=False
        )
    else:
        legacy = converter.yolo_to_custom(
            label, None, image, mode, write=False
        )
    new = read_label_payload(
        label,
        image,
        task=mode,
        classes=("person",),
        classes_source=classes,
    )
    assert new == legacy


def test_read_label_payload_matches_legacy_for_pose(tmp_path):
    from anylabeling.views.labeling.label_converter import LabelConverter

    image = write_image(tmp_path / "a.png")
    label = write_label(
        tmp_path / "a.txt",
        "0 0.5 0.5 0.4 0.4 0.1 0.2 2 0.3 0.4 1 0.5 0.6 0\n",
    )
    pose_path = legacy_pose_file(tmp_path)
    converter = LabelConverter(pose_cfg_file=pose_path)
    legacy = converter.yolo_pose_to_custom(label, None, image, write=False)
    pose = load_pose_schema(pose_path)
    new = read_label_payload(
        label,
        image,
        task="pose",
        pose=pose,
        classes_source=pose_path,
    )
    assert new == legacy


def test_read_label_payload_tolerates_whitespace_and_float_class_index(
    tmp_path,
):
    image = write_image(tmp_path / "a.png")
    label = write_label(
        tmp_path / "a.txt",
        "0\t0.1 0.1\t0.5 0.1  0.5 0.4\n\n0.0 0.5 0.5 0.6 0.5 0.6 0.6\n",
    )
    payload = read_label_payload(
        label, image, task="seg", classes=("face", "person")
    )
    assert [shape["label"] for shape in payload["shapes"]] == [
        "face",
        "face",
    ]
    assert payload["shapes"][0]["points"][0] == [20.0, 10.0]
    assert payload["imageWidth"] == 200
    assert payload["imageHeight"] == 100


def test_read_label_payload_requires_classes(tmp_path):
    image = write_image(tmp_path / "a.png")
    label = write_label(tmp_path / "a.txt", "0 0.5 0.5 0.2 0.2\n")
    with pytest.raises(FormatConfigError, match="requires class names"):
        read_label_payload(label, image, task="hbb")


def test_read_label_payload_reports_bad_rows_with_file_and_line(tmp_path):
    image = write_image(tmp_path / "a.png")
    label = write_label(
        tmp_path / "a.txt",
        "0 0.1 0.1 0.2 0.1 0.2 0.2\n3 0.1 0.1 0.2 0.1 0.2 0.2\n",
    )
    with pytest.raises(FormatParseError) as context:
        read_label_payload(
            label,
            image,
            task="seg",
            classes=("face", "person"),
            classes_source="classes.txt",
        )
    message = str(context.value)
    assert "a.txt:2" in message
    assert "class index 3" in message
    assert "classes.txt" in message
    assert context.value.source == label
    assert context.value.line == 2


def test_read_label_payload_rejects_odd_segment_and_bad_hbb_columns(
    tmp_path,
):
    image = write_image(tmp_path / "a.png")
    odd = write_label(
        tmp_path / "odd.txt", "0 0.1 0.1 0.2 0.1 0.2 0.2 0.1\n"
    )
    with pytest.raises(FormatParseError, match="even number"):
        read_label_payload(odd, image, task="seg", classes=("person",))

    extra = write_label(
        tmp_path / "extra.txt", "0 0.5 0.5 0.2 0.2 0.9\n"
    )
    with pytest.raises(FormatParseError, match="expected 4 values"):
        read_label_payload(extra, image, task="hbb", classes=("person",))

    with pytest.raises(FormatParseError, match="at least 8 values"):
        read_label_payload(
            write_label(tmp_path / "short.txt", "0 0.1 0.1 0.2 0.1\n"),
            image,
            task="obb",
            classes=("person",),
        )


def test_read_label_payload_rejects_missing_pose_schema(tmp_path):
    image = write_image(tmp_path / "a.png")
    label = write_label(tmp_path / "a.txt", "0 0.5 0.5 0.2 0.2\n")
    with pytest.raises(FormatConfigError, match="pose configuration"):
        read_label_payload(label, image, task="pose")


# ---------------------------------------------------------------------------
# Export encoding: parity with custom_to_yolo / training goldens
# ---------------------------------------------------------------------------


def _legacy_export(tmp_path, shapes, mode, width=100, height=50, **kwargs):
    from anylabeling.views.labeling.label_converter import LabelConverter

    converter = LabelConverter(classes=["person"])
    output = tmp_path / f"legacy_{mode}.txt"
    data = {
        "imageWidth": width,
        "imageHeight": height,
        "imagePath": "a.jpg",
        "shapes": shapes,
    }
    converter.custom_to_yolo("", str(output), mode, data=data, **kwargs)
    return output.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("mode", "shapes"),
    [
        (
            "hbb",
            [
                {
                    "label": "person",
                    "shape_type": "rectangle",
                    "points": [[10, 10], [90, 10], [90, 40], [10, 40]],
                },
                {
                    "label": "person",
                    "shape_type": "rectangle",
                    "points": [[10, 10], [90, 40]],
                },
            ],
        ),
        (
            "seg",
            [
                {
                    "label": "person",
                    "shape_type": "polygon",
                    "points": [[0, 0], [100, 0], [100, 50]],
                },
                {
                    "label": "person",
                    "shape_type": "rectangle",
                    "points": [[10, 10], [30, 10], [30, 30], [10, 30]],
                },
                {
                    "label": "person",
                    "shape_type": "rectangle",
                    "points": [[10, 10], [30, 30]],
                },
            ],
        ),
        (
            "obb",
            [
                {
                    "label": "person",
                    "shape_type": "rotation",
                    "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
                },
            ],
        ),
    ],
)
def test_export_profile_matches_legacy_golden(tmp_path, mode, shapes):
    legacy_text = _legacy_export(tmp_path, shapes, mode, 100, 50)
    lines, skipped = encode_lines(
        shapes, 100, 50, ["person"], mode, profile="export"
    )
    assert skipped == 0
    assert "\n".join(lines) + ("\n" if lines else "") == legacy_text


def test_export_profile_keeps_holes_as_zero_width_slit(tmp_path):
    shapes = [
        {
            "label": "person",
            "shape_type": "polygon",
            "points": [[20, 20], [180, 20], [180, 180], [20, 180]],
            "holes": [[[80, 80], [80, 120], [120, 120], [120, 80]]],
        }
    ]
    legacy_text = _legacy_export(tmp_path, shapes, "seg", 200, 200)
    lines, skipped = encode_lines(
        shapes, 200, 200, ["person"], "seg", profile="export"
    )
    assert skipped == 0
    assert lines[0] == legacy_text.strip()
    assert len(lines[0].split()) - 1 >= 12


def test_seg_import_recovers_holes_from_the_zero_width_slit(tmp_path):
    """T27: a segment row written by the exporter imports as outer + holes."""

    shapes = [
        {
            "label": "person",
            "shape_type": "polygon",
            "points": [[20, 20], [180, 20], [180, 180], [20, 180]],
            "holes": [
                [[80, 80], [80, 120], [120, 120], [120, 80]],
                [[40, 140], [40, 160], [60, 160], [60, 140]],
            ],
        }
    ]
    lines, skipped = encode_lines(
        shapes, 200, 200, ["person"], "seg", profile="export"
    )
    assert skipped == 0
    image = write_image(tmp_path / "a.png", size=(200, 200))
    label = write_label(tmp_path / "a.txt", "\n".join(lines) + "\n")

    payload = read_label_payload(
        label, image, task="seg", classes=("person",)
    )

    shape = payload["shapes"][0]
    assert shape["label"] == "person"
    assert shape["shape_type"] == "polygon"
    assert sorted(map(tuple, shape["points"])) == sorted(
        [(20.0, 20.0), (180.0, 20.0), (180.0, 180.0), (20.0, 180.0)]
    )
    assert len(shape["holes"]) == 2
    assert sorted(
        sorted(map(tuple, ring)) for ring in shape["holes"]
    ) == sorted(
        [
            sorted([(80.0, 80.0), (80.0, 120.0), (120.0, 120.0), (120.0, 80.0)]),
            sorted([(40.0, 140.0), (40.0, 160.0), (60.0, 160.0), (60.0, 140.0)]),
        ]
    )


def test_seg_import_handles_hole_near_the_boundary(tmp_path):
    shapes = [
        {
            "label": "person",
            "shape_type": "polygon",
            "points": [[20, 20], [180, 20], [180, 180], [20, 180]],
            "holes": [[[25, 25], [25, 40], [40, 40], [40, 25]]],
        }
    ]
    lines, _ = encode_lines(
        shapes, 200, 200, ["person"], "seg", profile="export"
    )
    image = write_image(tmp_path / "a.png", size=(200, 200))
    label = write_label(tmp_path / "a.txt", "\n".join(lines) + "\n")

    payload = read_label_payload(
        label, image, task="seg", classes=("person",)
    )

    shape = payload["shapes"][0]
    assert len(shape["holes"]) == 1
    assert sorted(map(tuple, shape["holes"][0])) == sorted(
        [(25.0, 25.0), (25.0, 40.0), (40.0, 40.0), (40.0, 25.0)]
    )


def test_seg_import_keeps_plain_rings_without_a_holes_key(tmp_path):
    image = write_image(tmp_path / "a.png", size=(100, 100))
    label = write_label(
        tmp_path / "a.txt",
        "0 0.1 0.1 0.5 0.1 0.5 0.4\n",
    )

    payload = read_label_payload(
        label, image, task="seg", classes=("person",)
    )

    shape = payload["shapes"][0]
    assert "holes" not in shape
    assert shape["points"] == [
        [10.0, 10.0],
        [50.0, 10.0],
        [50.0, 40.0],
    ]


def test_seg_import_keeps_a_self_intersecting_ring_as_a_plain_polygon(
    tmp_path,
):
    """A figure-eight is not an outer + holes ring; T27 must leave it alone."""

    image = write_image(tmp_path / "a.png", size=(100, 100))
    label = write_label(
        tmp_path / "a.txt",
        "0 0.1 0.1 0.5 0.1 0.5 0.5 0.5 0.9 0.9 0.9 0.9 0.5 0.5 0.5 0.1 0.5\n",
    )

    payload = read_label_payload(
        label, image, task="seg", classes=("person",)
    )

    shape = payload["shapes"][0]
    assert "holes" not in shape
    assert len(shape["points"]) == 8
    assert shape["points"][6] == [50.0, 50.0]


def test_training_profile_matches_existing_goldens():
    classes = ["bolt", "nut"]
    hbb, skipped = encode_lines(
        [
            {
                "label": "bolt",
                "shape_type": "rectangle",
                "points": [[2.0, 2.0], [18.0, 2.0], [18.0, 12.0], [2.0, 12.0]],
            }
        ],
        20,
        15,
        classes,
        "hbb",
        profile="training",
    )
    assert skipped == 0
    assert hbb == ["0 0.500000 0.466667 0.800000 0.666667"]

    seg, skipped = encode_lines(
        [
            {
                "label": "nut",
                "shape_type": "polygon",
                "points": [[1.0, 1.0], [10.0, 1.0], [10.0, 9.0]],
            }
        ],
        20,
        15,
        classes,
        "seg",
        profile="training",
    )
    assert skipped == 0
    assert seg == [
        "1 0.050000 0.066667 0.500000 0.066667 0.500000 0.600000"
    ]

    obb, skipped = encode_lines(
        [
            {
                "label": "bolt",
                "shape_type": "rotation",
                "points": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
            }
        ],
        20,
        15,
        classes,
        "obb",
        profile="training",
    )
    assert skipped == 0
    assert obb == [
        "0 0.0 0.0 0.5 0.0 0.5 0.6666666666666666 0.0 "
        "0.6666666666666666"
    ]


def test_training_profile_skips_unsupported_shapes_and_needs_size():
    classes = ["bolt"]
    lines, skipped = encode_lines(
        [
            {"label": "unknown", "shape_type": "rectangle", "points": [[0, 0], [1, 1]]},
            {
                "label": "bolt",
                "shape_type": "polygon",
                "points": [[0, 0], [1, 0], [1, 1]],
            },
            {"label": "bolt", "shape_type": "rotation", "points": [[0, 0], [1, 0]]},
            {
                "label": "bolt",
                "shape_type": "rotation",
                "points": [[0, 0], [100, 0], [100, 10], [0, 10]],
            },
        ],
        20,
        15,
        classes,
        "hbb",
        profile="training",
    )
    assert lines == []
    assert skipped == 4

    lines, skipped = encode_lines(
        [{"label": "bolt", "shape_type": "polygon", "points": [[0, 0], [1, 1]]}],
        20,
        15,
        classes,
        "seg",
        profile="training",
    )
    assert lines == [] and skipped == 1

    lines, skipped = encode_lines(
        [
            {
                "label": "bolt",
                "shape_type": "rectangle",
                "points": [[2.0, 2.0], [18.0, 2.0], [18.0, 2.0], [2.0, 2.0]],
            }
        ],
        20,
        15,
        classes,
        "hbb",
        profile="training",
    )
    assert lines == [] and skipped == 1

    lines, skipped = encode_lines(
        [{"label": "bolt", "shape_type": "rectangle", "points": [[0, 0], [1, 1]]}],
        0,
        0,
        classes,
        "hbb",
        profile="training",
    )
    assert lines == [] and skipped == 1


def test_profiles_document_the_existing_yolo_semantic_split(tmp_path):
    """These differences are pinned until the lead decides on one policy."""

    rect = {
        "label": "person",
        "shape_type": "rectangle",
        "points": [[10, 10], [90, 10], [90, 40], [10, 40]],
    }
    polygon = {
        "label": "person",
        "shape_type": "polygon",
        "points": [[0, 0], [100, 0], [100, 50]],
    }
    degenerate = {
        "label": "person",
        "shape_type": "rectangle",
        "points": [[5, 5], [5, 5], [5, 5], [5, 5]],
    }

    export_seg, _ = encode_lines(
        [polygon], 100, 50, ["person"], "seg", profile="export"
    )
    training_seg, _ = encode_lines(
        [polygon], 100, 50, ["person"], "seg", profile="training"
    )
    assert export_seg == ["0 0.0 0.0 0.99 0.0 0.99 0.98"]
    assert training_seg == [
        "0 0.000000 0.000000 0.990000 0.000000 0.990000 0.980000"
    ]

    export_rect_seg, skipped = encode_lines(
        [rect], 100, 50, ["person"], "seg", profile="export"
    )
    assert export_rect_seg and skipped == 0
    training_rect_seg, skipped = encode_lines(
        [rect], 100, 50, ["person"], "seg", profile="training"
    )
    assert training_rect_seg == [] and skipped == 1

    export_zero, skipped = encode_lines(
        [degenerate], 100, 50, ["person"], "hbb", profile="export"
    )
    assert len(export_zero) == 1 and skipped == 0
    training_zero, skipped = encode_lines(
        [degenerate], 100, 50, ["person"], "hbb", profile="training"
    )
    assert training_zero == [] and skipped == 1


def test_obb_boundary_policy_is_honoured(tmp_path):
    out_of_bounds = {
        "label": "person",
        "shape_type": "rotation",
        "points": [[-5, 0], [10, 0], [10, 10], [0, 10]],
    }
    skipped_lines, skipped = encode_lines(
        [out_of_bounds],
        100,
        50,
        ["person"],
        "obb",
        profile="export",
        obb_boundary_policy="skip",
    )
    assert skipped_lines == [] and skipped == 1
    kept_lines, skipped = encode_lines(
        [out_of_bounds],
        100,
        50,
        ["person"],
        "obb",
        profile="export",
        obb_boundary_policy="keep",
    )
    assert len(kept_lines) == 1 and skipped == 0


def test_pose_export_matches_legacy(tmp_path):
    from anylabeling.views.labeling.label_converter import LabelConverter

    config_path = legacy_pose_file(tmp_path)
    shapes = [
        {
            "label": "person",
            "shape_type": "rectangle",
            "points": [[10, 10], [90, 10], [90, 40], [10, 40]],
            "group_id": 0,
        },
        {
            "label": "nose",
            "shape_type": "point",
            "points": [[20, 20]],
            "group_id": 0,
            "difficult": False,
        },
        {
            "label": "left_eye",
            "shape_type": "point",
            "points": [[30, 25]],
            "group_id": 0,
            "difficult": True,
        },
    ]
    converter = LabelConverter(pose_cfg_file=config_path)
    output = tmp_path / "legacy_pose.txt"
    data = {
        "imageWidth": 100,
        "imageHeight": 50,
        "imagePath": "a.jpg",
        "shapes": shapes,
    }
    converter.custom_to_yolo("", str(output), "pose", data=data)
    legacy_text = output.read_text(encoding="utf-8")

    pose = load_pose_schema(config_path)
    lines, skipped = encode_pose_lines(shapes, 100, 50, pose)
    assert skipped == 0
    assert "\n".join(lines) + "\n" == legacy_text


def test_pose_export_reports_missing_groups_and_unknown_classes(tmp_path):
    pose = PoseSchema(classes={"person": ("nose", "left_eye")})
    with pytest.raises(FormatValidationError, match="group_id is None"):
        encode_pose_lines(
            [
                {
                    "label": "person",
                    "shape_type": "rectangle",
                    "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
                }
            ],
            100,
            50,
            pose,
        )
    with pytest.raises(FormatValidationError, match="Unknown box_label"):
        encode_pose_lines(
            [
                {
                    "label": "dog",
                    "shape_type": "rectangle",
                    "points": [[0, 0], [10, 0], [10, 10], [0, 10]],
                    "group_id": 0,
                }
            ],
            100,
            50,
            pose,
        )
    with pytest.raises(FormatValidationError, match="Missing rectangle"):
        encode_pose_lines(
            [
                {
                    "label": "nose",
                    "shape_type": "point",
                    "points": [[5, 5]],
                    "group_id": 0,
                }
            ],
            100,
            50,
            pose,
        )


# ---------------------------------------------------------------------------
# Shared helpers: lenient count, remap, pose schema, row parser
# ---------------------------------------------------------------------------


def test_count_label_rows_is_lenient_and_handles_missing_file(tmp_path):
    label = write_label(
        tmp_path / "a.txt",
        "0 0.5 0.5 0.2 0.2\nbad row\n2\n",
    )
    count, class_ids = count_label_rows(label)
    assert count == 2
    assert class_ids == [0, 2]
    assert count_label_rows(str(tmp_path / "missing.txt")) == (-1, [])


def test_remap_yolo_lines_preserves_tokens_and_counts_outcomes():
    lines = [
        "0 0.5 0.5 0.2 0.2",
        "",
        "1 0.4 0.4 0.1 0.1",
        "bad 0.1 0.1",
        "2 0.3 0.3 0.1 0.1",
    ]
    output, remapped, skipped = remap_yolo_lines(
        lines, {0: 0, 1: 0}
    )
    assert output == [
        "0 0.5 0.5 0.2 0.2",
        "0 0.4 0.4 0.1 0.1",
    ]
    assert remapped == 1
    assert skipped == 2


def test_parse_yolo_rows_rejects_non_numeric_class_index(tmp_path):
    label = write_label(tmp_path / "a.txt", "x 0.5 0.5 0.2 0.2\n")
    with pytest.raises(FormatParseError, match="class index"):
        parse_yolo_rows(label, minimum_values=4, maximum_values=4)


def test_pose_schema_parsing_and_validation(tmp_path):
    schema = parse_pose_schema(
        {"classes": {"person": ["nose", "eye"]}, "has_visible": False}
    )
    assert schema.classes == {"person": ("nose", "eye")}
    assert schema.has_visible is False

    with pytest.raises(FormatConfigError, match="root node"):
        parse_pose_schema([])
    with pytest.raises(FormatConfigError, match="'classes'"):
        parse_pose_schema({"classes": {}})
    with pytest.raises(FormatConfigError, match="keypoint"):
        parse_pose_schema({"classes": {"person": []}})

    path = tmp_path / "bad.yaml"
    path.write_text("classes: [\n", encoding="utf-8")
    with pytest.raises(FormatConfigError, match="Invalid pose config"):
        load_pose_schema(str(path))


def test_resolve_mode_rejects_unknown_task():
    assert resolve_mode("hbb") == "hbb"
    assert resolve_mode("detect") == "hbb"
    with pytest.raises(FormatUnsupportedError):
        resolve_mode("classify")


def test_encode_lines_requires_pose_primitive_for_pose():
    with pytest.raises(FormatUnsupportedError):
        encode_lines([], 10, 10, ["person"], "pose")
