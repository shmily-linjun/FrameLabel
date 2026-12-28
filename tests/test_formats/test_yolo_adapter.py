"""Tests for the YoloAdapter read/write paths and dataset layout."""

from __future__ import annotations

import os

import pytest
import yaml
from PIL import Image

from anylabeling.services.formats.adapters.yolo import (
    YoloAdapter,
    load_pose_schema,
)
from anylabeling.services.formats.contract import (
    CodecConfig,
    ExportTarget,
    FormatRecord,
    ImageRef,
    ImportInput,
    PoseSchema,
)
from anylabeling.services.formats.errors import (
    FormatConfigError,
    FormatParseError,
    FormatUnsupportedError,
    FormatWriteError,
)


def write_image(path, size=(64, 48)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, "white").save(str(path))
    return path


def build_yolo_dataset(root, splits=(("train", 2), ("val", 1)), names=("bolt", "nut")):
    for split, count in splits:
        images = root / "images" / split
        labels = root / "labels" / split
        images.mkdir(parents=True, exist_ok=True)
        labels.mkdir(parents=True, exist_ok=True)
        for index in range(count):
            name = f"{split}_{index}.jpg"
            write_image(images / name)
            content = (
                "0 0.5 0.5 0.4 0.4\n1 0.2 0.2 0.1 0.1\n"
                if index % 2 == 0
                else "1 0.3 0.3 0.2 0.2\n"
            )
            (labels / f"{split}_{index}.txt").write_text(
                content, encoding="utf-8"
            )
    data_yaml = root / "data.yaml"
    lines = [f"path: {str(root).replace(os.sep, '/')}"]
    for split, _count in splits:
        lines.append(f"{split}: images/{split}")
    lines.append(f"nc: {len(names)}")
    lines.append("names:")
    lines.extend(f"  {index}: {name}" for index, name in enumerate(names))
    data_yaml.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data_yaml


def test_read_dataset_returns_records_classes_and_splits(tmp_path):
    root = tmp_path / "dataset"
    data_yaml = build_yolo_dataset(root)
    result = YoloAdapter().read(
        ImportInput(dataset=str(data_yaml)),
        CodecConfig(task="detect"),
    )

    assert result.total == 3
    assert result.missing == 0
    assert result.issues == []
    assert result.classes == ("bolt", "nut")
    assert len(result.records) == 3
    assert sorted(record.image.split for record in result.records) == [
        "train",
        "train",
        "val",
    ]
    by_relative = {
        record.image.relative_path: record for record in result.records
    }
    train0 = by_relative["images/train/train_0.jpg"]
    assert train0.image.width == 64
    assert train0.image.height == 48
    assert train0.payload["imageWidth"] == 64
    assert [shape["label"] for shape in train0.payload["shapes"]] == [
        "bolt",
        "nut",
    ]
    assert train0.source.endswith(os.path.join("labels", "train", "train_0.txt"))
    assert by_relative["images/train/train_1.jpg"].payload["shapes"][0][
        "label"
    ] == "nut"


def test_read_dataset_recovers_segment_holes_from_a_slit(tmp_path):
    """T27: opening a YOLO-seg dataset restores outer + holes in the payload."""

    from anylabeling.services.formats.geometry import (
        holes_to_slit,
        ring_area,
    )

    root = tmp_path / "dataset"
    data_yaml = build_yolo_dataset(
        root, splits=(("train", 1),), names=("bolt",)
    )
    outer = [(8, 6), (56, 6), (56, 42), (8, 42)]
    hole = [(24, 16), (24, 28), (40, 28), (40, 16)]
    slit = holes_to_slit(outer, [hole])
    row = "0 " + " ".join(
        f"{x / 64} {y / 48}" for x, y in slit
    )
    (root / "labels" / "train" / "train_0.txt").write_text(
        row + "\n", encoding="utf-8"
    )

    result = YoloAdapter().read(
        ImportInput(dataset=str(data_yaml)),
        CodecConfig(task="segment"),
    )

    assert result.issues == []
    shape = result.records[0].payload["shapes"][0]
    assert shape["shape_type"] == "polygon"
    assert sorted(
        (round(point[0], 6), round(point[1], 6))
        for point in shape["points"]
    ) == [(8.0, 6.0), (8.0, 42.0), (56.0, 6.0), (56.0, 42.0)]
    assert len(shape["holes"]) == 1
    assert sorted(
        (round(point[0], 6), round(point[1], 6))
        for point in shape["holes"][0]
    ) == [(24.0, 16.0), (24.0, 28.0), (40.0, 16.0), (40.0, 28.0)]
    assert ring_area(shape["points"]) - ring_area(shape["holes"][0]) == (
        pytest.approx(48 * 36 - 16 * 12)
    )


def test_read_dataset_reports_missing_and_invalid_labels(tmp_path):
    root = tmp_path / "dataset"
    data_yaml = build_yolo_dataset(root)
    (root / "labels" / "val" / "val_0.txt").unlink()
    (root / "labels" / "train" / "train_0.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n3 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )
    result = YoloAdapter().read(
        ImportInput(dataset=str(data_yaml)),
        CodecConfig(task="hbb"),
    )

    assert result.total == 3
    assert result.missing == 1
    assert len(result.issues) == 1
    assert result.issues[0].code == "yolo_class_range"
    assert "class index 3" in result.issues[0].message
    by_relative = {
        record.image.relative_path: record for record in result.records
    }
    assert by_relative["images/val/val_0.jpg"].payload is None
    assert by_relative["images/train/train_0.jpg"].payload is None
    assert by_relative["images/train/train_1.jpg"].payload is not None


def test_read_dataset_accepts_a_directory_and_rejects_bad_layouts(tmp_path):
    root = tmp_path / "dataset"
    data_yaml = build_yolo_dataset(root)

    from_directory = YoloAdapter().read(
        ImportInput(dataset=str(root)), CodecConfig(task="detect")
    )
    assert from_directory.total == 3

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FormatParseError, match="no data.yaml"):
        YoloAdapter().read(
            ImportInput(dataset=str(empty)), CodecConfig(task="detect")
        )

    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("names: [cat]\n", encoding="utf-8")
    with pytest.raises(FormatParseError, match="no image folder"):
        YoloAdapter().read(
            ImportInput(dataset=str(bad_yaml)), CodecConfig(task="detect")
        )

    no_names = tmp_path / "no_names.yaml"
    no_names.write_text("path: .\n", encoding="utf-8")
    with pytest.raises(FormatConfigError, match="no 'names'"):
        YoloAdapter().read(
            ImportInput(dataset=str(no_names)), CodecConfig(task="detect")
        )


def test_read_dataset_rejects_pose_layout(tmp_path):
    pose_yaml = tmp_path / "data.yaml"
    pose_yaml.write_text(
        "path: .\nnames: [person]\nkpt_shape: [17, 3]\n", encoding="utf-8"
    )
    with pytest.raises(FormatUnsupportedError) as context:
        YoloAdapter().read(
            ImportInput(dataset=str(pose_yaml)),
            CodecConfig(task="pose", pose=PoseSchema({"person": ("nose",)})),
        )
    assert context.value.code == "pose_dataset_layout"
    assert "Pose" in str(context.value)


def test_read_images_from_label_dir_and_report_missing(tmp_path):
    image_dir = tmp_path / "images" / "train"
    label_dir = tmp_path / "labels" / "train"
    label_dir.mkdir(parents=True)
    first = write_image(image_dir / "a.jpg")
    second = write_image(image_dir / "b.jpg")
    (label_dir / "a.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )
    source = ImportInput(
        images=(
            ImageRef(
                path=str(first),
                relative_path="images/train/a.jpg",
                split="train",
            ),
            ImageRef(
                path=str(second),
                relative_path="images/train/b.jpg",
                split="train",
            ),
        ),
        label_dir=str(label_dir),
    )
    result = YoloAdapter().read(
        source, CodecConfig(task="detect", classes=("bolt",))
    )

    assert result.total == 2
    assert result.missing == 1
    assert len(result.records) == 2
    assert result.records[0].payload["shapes"][0]["label"] == "bolt"
    assert result.records[0].image.split == "train"
    assert result.records[1].payload is None
    assert result.classes == ("bolt",)


def test_read_images_with_single_label_file_and_validation(tmp_path):
    image_dir = tmp_path / "images"
    first = write_image(image_dir / "a.jpg")
    second = write_image(image_dir / "b.jpg")
    label = tmp_path / "custom.txt"
    label.write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")

    single = YoloAdapter().read(
        ImportInput(
            images=(ImageRef(path=str(first), relative_path="a.jpg"),),
            label_file=str(label),
        ),
        CodecConfig(task="hbb", classes=("bolt",)),
    )
    assert single.records[0].payload["shapes"][0]["label"] == "bolt"

    with pytest.raises(FormatConfigError, match="one image"):
        YoloAdapter().read(
            ImportInput(
                images=(
                    ImageRef(path=str(first)),
                    ImageRef(path=str(second)),
                ),
                label_file=str(label),
            ),
            CodecConfig(task="hbb", classes=("bolt",)),
        )

    with pytest.raises(FormatConfigError, match="requires images"):
        YoloAdapter().read(ImportInput(), CodecConfig(task="hbb", classes=("bolt",)))

    with pytest.raises(FormatConfigError, match="requires class names"):
        YoloAdapter().read(
            ImportInput(images=(ImageRef(path=str(first)),)),
            CodecConfig(task="hbb"),
        )


def test_read_images_can_scan_an_image_directory(tmp_path):
    image_dir = tmp_path / "images"
    write_image(image_dir / "a.jpg")
    label_dir = tmp_path / "labels"
    label_dir.mkdir()
    (label_dir / "a.txt").write_text(
        "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
    )
    result = YoloAdapter().read(
        ImportInput(image_dir=str(image_dir), label_dir=str(label_dir)),
        CodecConfig(task="detect", classes=("bolt",)),
    )
    assert result.total == 1
    assert result.records[0].payload is not None


def test_read_pose_records(tmp_path):
    image_dir = tmp_path / "images"
    label_dir = tmp_path / "labels"
    label_dir.mkdir(parents=True)
    image = write_image(image_dir / "a.jpg", size=(100, 50))
    (label_dir / "a.txt").write_text(
        "0 0.5 0.5 0.4 0.4 0.1 0.2 2 0.3 0.4 1 0.5 0.6 0\n",
        encoding="utf-8",
    )
    pose = PoseSchema(classes={"person": ("nose", "left_eye")})
    result = YoloAdapter().read(
        ImportInput(
            images=(ImageRef(path=str(image), relative_path="a.jpg"),),
            label_dir=str(label_dir),
        ),
        CodecConfig(task="pose", pose=pose),
    )
    assert result.pose is pose
    assert result.classes == ("person",)
    shapes = result.records[0].payload["shapes"]
    assert [shape["shape_type"] for shape in shapes] == [
        "rectangle",
        "point",
        "point",
    ]
    assert shapes[1]["label"] == "nose"
    assert shapes[2]["difficult"] is True

    with pytest.raises(FormatConfigError, match="pose configuration"):
        YoloAdapter().read(
            ImportInput(
                images=(ImageRef(path=str(image)),), label_dir=str(label_dir)
            ),
            CodecConfig(task="pose"),
        )


def test_read_pose_from_pose_config_file(tmp_path):
    pose_path = tmp_path / "pose.yaml"
    pose_path.write_text(
        "classes:\n  person: [nose, left_eye]\nhas_visible: false\n",
        encoding="utf-8",
    )
    pose = load_pose_schema(str(pose_path))
    assert pose.classes == {"person": ("nose", "left_eye")}
    assert pose.has_visible is False


def test_write_split_layout_copies_images_and_writes_dataset_yaml(tmp_path):
    root = tmp_path / "dataset"
    data_yaml = build_yolo_dataset(root)
    adapter = YoloAdapter()
    read = adapter.read(
        ImportInput(dataset=str(data_yaml)), CodecConfig(task="detect")
    )
    target = tmp_path / "exported"
    result = adapter.write(
        read.records,
        ExportTarget(path=str(target)),
        CodecConfig(
            task="detect",
            classes=("bolt", "nut"),
            options={"save_images": True},
        ),
    )

    assert len(result.written) == 3
    assert result.objects == 5
    assert result.issues == []
    assert (target / "labels" / "train" / "train_0.txt").is_file()
    assert (target / "labels" / "train" / "train_1.txt").is_file()
    assert (target / "labels" / "val" / "val_0.txt").is_file()
    assert (target / "images" / "train" / "train_0.jpg").is_file()
    assert (target / "images" / "val" / "val_0.jpg").is_file()
    for split in ("train", "val", "test", "none"):
        assert (target / "labels" / split).is_dir()
        assert (target / "images" / split).is_dir()

    train0 = (target / "labels" / "train" / "train_0.txt").read_text(
        encoding="utf-8"
    )
    assert train0.splitlines() == [
        "0 0.500000 0.500000 0.400000 0.400000",
        "1 0.200000 0.200000 0.100000 0.100000",
    ]
    data = yaml.safe_load((target / "data.yaml").read_text(encoding="utf-8"))
    assert data["path"] == str(target)
    assert data["train"] == "images/train"
    assert data["val"] == "images/val"
    assert data["test"] == "images/test"
    assert data["nc"] == 2
    assert data["names"] == {0: "bolt", 1: "nut"}

    # Round-trip through the same adapter: the exported tree is a valid YOLO
    # dataset with the same classes, splits and labels.
    roundtrip = adapter.read(
        ImportInput(dataset=str(target)), CodecConfig(task="detect")
    )
    assert roundtrip.classes == ("bolt", "nut")
    assert roundtrip.missing == 0
    assert roundtrip.total == 3
    assert sorted(record.image.split for record in roundtrip.records) == [
        "train",
        "train",
        "val",
    ]


def test_write_pose_flat_layout(tmp_path):
    image = write_image(tmp_path / "a.jpg", size=(100, 50))
    pose = PoseSchema(classes={"person": ("nose", "left_eye")})
    payload = {
        "imageWidth": 100,
        "imageHeight": 50,
        "shapes": [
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
            },
        ],
    }
    target = tmp_path / "pose-out"
    result = YoloAdapter().write(
        [
            FormatRecord(
                image=ImageRef(
                    path=str(image), relative_path="a.jpg", width=100, height=50
                ),
                payload=payload,
            )
        ],
        ExportTarget(path=str(target)),
        CodecConfig(task="pose", pose=pose),
    )
    assert result.written == [str(target / "a.txt")]
    assert result.objects == 1
    assert not (target / "data.yaml").exists()
    assert (target / "a.txt").read_text(encoding="utf-8").splitlines() == [
        "0 0.5 0.5 0.8 0.6 0.2 0.4 2 0 0 0"
    ]


def test_write_skip_empty_and_missing_payloads(tmp_path):
    image = write_image(tmp_path / "a.jpg")
    records = [
        FormatRecord(
            image=ImageRef(path=str(image), relative_path="a.jpg"),
            payload=None,
        ),
        FormatRecord(
            image=ImageRef(path=str(image), relative_path="b.jpg"),
            payload={
                "imageWidth": 64,
                "imageHeight": 48,
                "shapes": [],
            },
        ),
    ]
    target = tmp_path / "skip"
    result = YoloAdapter().write(
        records,
        ExportTarget(path=str(target)),
        CodecConfig(
            task="detect",
            classes=("bolt",),
            options={"skip_empty": True, "split_layout": False},
        ),
    )
    assert result.written == []
    assert not (target / "a.txt").exists()
    assert not (target / "b.txt").exists()

    target2 = tmp_path / "keep"
    result2 = YoloAdapter().write(
        records,
        ExportTarget(path=str(target2)),
        CodecConfig(
            task="detect",
            classes=("bolt",),
            options={"skip_empty": False, "split_layout": False},
        ),
    )
    assert len(result2.written) == 2
    assert (target2 / "a.txt").read_text(encoding="utf-8") == ""
    assert (target2 / "b.txt").read_text(encoding="utf-8") == ""


def test_write_obb_policy_and_config_errors(tmp_path):
    image = write_image(tmp_path / "a.jpg")
    payload = {
        "imageWidth": 100,
        "imageHeight": 50,
        "shapes": [
            {
                "label": "person",
                "shape_type": "rotation",
                "points": [[-5, 0], [10, 0], [10, 10], [0, 10]],
            }
        ],
    }
    record = FormatRecord(
        image=ImageRef(path=str(image), relative_path="a.jpg"), payload=payload
    )
    target = tmp_path / "obb-skip"
    skipped = YoloAdapter().write(
        [record],
        ExportTarget(path=str(target)),
        CodecConfig(
            task="obb",
            classes=("person",),
            options={"split_layout": False, "skip_empty": True},
        ),
    )
    assert skipped.written == []
    assert skipped.skipped == 1

    target2 = tmp_path / "obb-keep"
    kept = YoloAdapter().write(
        [record],
        ExportTarget(path=str(target2)),
        CodecConfig(
            task="obb",
            classes=("person",),
            options={
                "split_layout": False,
                "skip_empty": True,
                "obb_boundary_policy": "keep",
            },
        ),
    )
    assert len(kept.written) == 1
    assert (target2 / "a.txt").read_text(encoding="utf-8").split() == [
        "0",
        "-0.05",
        "0.0",
        "0.1",
        "0.0",
        "0.1",
        "0.2",
        "0.0",
        "0.2",
    ]

    with pytest.raises(FormatConfigError, match="requires class names"):
        YoloAdapter().write(
            [record],
            ExportTarget(path=str(target)),
            CodecConfig(task="detect"),
        )
    with pytest.raises(FormatWriteError, match="target is empty"):
        YoloAdapter().write(
            [record],
            ExportTarget(path=""),
            CodecConfig(task="detect", classes=("bolt",)),
        )


def test_progress_callback_can_stop_read_and_write(tmp_path):
    root = tmp_path / "dataset"
    data_yaml = build_yolo_dataset(root)
    adapter = YoloAdapter()
    calls = []

    def stop_after_first(done, total):
        calls.append((done, total))
        return done >= 2

    result = adapter.read(
        ImportInput(dataset=str(data_yaml)),
        CodecConfig(task="detect", progress=stop_after_first),
    )
    assert calls[:2] == [(1, 3), (2, 3)]
    assert len(result.records) == 1

    read = adapter.read(
        ImportInput(dataset=str(data_yaml)), CodecConfig(task="detect")
    )
    write_calls = []

    def stop_write(done, total):
        write_calls.append((done, total))
        return done >= 2

    write_result = adapter.write(
        read.records,
        ExportTarget(path=str(tmp_path / "partial")),
        CodecConfig(
            task="detect",
            classes=("bolt", "nut"),
            progress=stop_write,
            options={"split_layout": False},
        ),
    )
    assert write_calls and write_calls[0] == (1, 3)
    assert len(write_result.written) == 1
