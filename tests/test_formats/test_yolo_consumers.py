"""Tests for the existing YOLO consumers migrated to the shared codec.

The goldens themselves stay in their original test modules
(``test_auto_training/test_db_dataset.py``, ``test_dataset_db/test_yolo_dataset.py``);
these cases assert the consumers now call the adapter/shared primitives and
that the root-aware label-path rule is unchanged for the importer.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

from PIL import Image

from anylabeling.services.formats.adapters.yolo import (
    YoloAdapter,
    encode_lines,
    label_path_for,
)
from anylabeling.services.training.dataset.readers import database as db_reader
from anylabeling.services.training.dataset.readers import yolo as yolo_reader


def write_image(path, size=(64, 48)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, "white").save(str(path))
    return path


def build_yolo_dataset(root):
    for split, count in (("train", 2), ("val", 1)):
        images = root / "images" / split
        labels = root / "labels" / split
        images.mkdir(parents=True, exist_ok=True)
        labels.mkdir(parents=True, exist_ok=True)
        for index in range(count):
            name = f"{split}_{index}.jpg"
            write_image(images / name)
            (labels / f"{split}_{index}.txt").write_text(
                "0 0.5 0.5 0.4 0.4\n", encoding="utf-8"
            )
    data_yaml = root / "data.yaml"
    data_yaml.write_text(
        f"path: {str(root).replace(os.sep, '/')}\n"
        "train: images/train\n"
        "val: images/val\n"
        "nc: 2\n"
        "names:\n  0: bolt\n  1: nut\n",
        encoding="utf-8",
    )
    return data_yaml


def test_label_path_for_root_rule_matches_the_importer(tmp_path):
    root = tmp_path / "dataset"
    assert label_path_for(
        str(root / "images" / "train" / "a.jpg"), root=str(root)
    ) == str(root / "labels" / "train" / "a.txt")
    # Non-images layouts are placed under labels/ at the same relative path.
    assert label_path_for(
        str(root / "train" / "a.jpg"), root=str(root)
    ) == str(root / "labels" / "train" / "a.txt")
    assert label_path_for(str(root / "a.jpg"), root=str(root)) == str(
        root / "labels" / "a.txt"
    )
    # An image outside the root falls back to the historical rule.
    outside = tmp_path / "elsewhere" / "other" / "a.jpg"
    assert label_path_for(
        str(outside), root=str(root)
    ) == str(tmp_path / "elsewhere" / "other" / "a.txt")


def test_label_path_for_without_root_keeps_the_training_rule(tmp_path):
    assert label_path_for(
        str(tmp_path / "dataset" / "images" / "train" / "a.jpg")
    ) == str(tmp_path / "dataset" / "labels" / "train" / "a.txt")
    assert label_path_for(
        str(tmp_path / "dataset" / "other" / "a.jpg")
    ) == str(tmp_path / "dataset" / "other" / "a.txt")


def test_dataset_import_now_goes_through_the_yolo_adapter(
    monkeypatch, tmp_path
):
    from anylabeling.services.dataset.yolo_dataset import import_yolo_dataset

    data_yaml = build_yolo_dataset(tmp_path)
    calls = []
    original = YoloAdapter.read_label

    def spy(self, *args, **kwargs):
        calls.append((args, kwargs))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(YoloAdapter, "read_label", spy)
    report = import_yolo_dataset(str(data_yaml), task="Detect")

    assert report.images == 3
    assert report.objects == 3
    assert len(calls) == 3
    assert all(kwargs["task"] == "hbb" for _args, kwargs in calls)
    assert all(
        kwargs["classes"] == ("bolt", "nut") for _args, kwargs in calls
    )


def test_yolo_dataset_module_does_not_import_the_legacy_converter():
    path = (
        Path(__file__).resolve().parents[2]
        / "anylabeling"
        / "services"
        / "dataset"
        / "yolo_dataset.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            modules.append(node.module or "")
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
    assert not any("label_converter" in name for name in modules)
    assert any("formats.registry" in name for name in modules)


def test_training_materializer_calls_the_shared_training_profile(monkeypatch):
    calls = []
    original = encode_lines

    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(db_reader, "encode_lines", spy)
    lines, skipped = db_reader.render_yolo_lines(
        [
            {
                "label": "bolt",
                "shape_type": "rectangle",
                "points": [[2.0, 2.0], [18.0, 2.0], [18.0, 12.0], [2.0, 12.0]],
            }
        ],
        20,
        15,
        ["bolt"],
        "hbb",
    )
    assert lines == ["0 0.500000 0.466667 0.800000 0.666667"]
    assert skipped == 0
    assert len(calls) == 1
    assert calls[0][1]["profile"] == "training"


def test_training_statistics_use_the_shared_lenient_counter(monkeypatch, tmp_path):
    calls = []
    original = yolo_reader.count_label_rows

    def spy(path):
        calls.append(path)
        return original(path)

    monkeypatch.setattr(yolo_reader, "count_label_rows", spy)
    label = tmp_path / "missing-label.txt"
    count, class_ids = yolo_reader._count_label_file(str(label))
    # The file does not exist under the hypothetical path: (-1, []).
    assert count == -1
    assert class_ids == []
    assert calls == [str(label)]


def test_training_view_remapping_uses_the_shared_row_helper(monkeypatch):
    from anylabeling.services.training.dataset import view

    calls = []
    original = view.remap_yolo_lines

    def spy(lines, mapping):
        calls.append((list(lines), dict(mapping)))
        return original(lines, mapping)

    monkeypatch.setattr(view, "remap_yolo_lines", spy)
    plan = view.plan_class_mapping(
        type("Snapshot", (), {"names": ("a", "b")})(),
        {
            "a": {"target": "merged", "enabled": True},
            "b": {"target": "merged", "enabled": True},
        },
    )
    stats = {"remapped_objects": 0, "skipped_objects": 0}
    output = view._map_lines(["0 0.5 0.5 0.2 0.2", "1 0.4 0.4 0.1 0.1"], plan, stats)
    assert output == [
        "0 0.5 0.5 0.2 0.2",
        "0 0.4 0.4 0.1 0.1",
    ]
    assert stats == {"remapped_objects": 1, "skipped_objects": 0}
    assert len(calls) == 1


def test_legacy_facade_delegates_yolo_codec_to_the_adapter(
    monkeypatch, tmp_path
):
    """Upload/export/CLI still enter through LabelConverter; its YOLO methods
    now call the shared adapter primitives instead of keeping a second codec.
    """

    from anylabeling.services.formats import label_converter as legacy

    image = write_image(tmp_path / "a.jpg")
    label = tmp_path / "a.txt"
    label.write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    converter = legacy.LabelConverter(classes=["bolt"])

    read_calls = []
    original_read = legacy.read_label_payload

    def read_spy(*args, **kwargs):
        read_calls.append((args, kwargs))
        return original_read(*args, **kwargs)

    monkeypatch.setattr(legacy, "read_label_payload", read_spy)
    payload = converter.yolo_to_custom(
        str(label), None, str(image), "hbb", write=False
    )
    assert len(read_calls) == 1
    assert payload["shapes"][0]["label"] == "bolt"

    encode_calls = []
    original_encode = legacy.encode_lines

    def encode_spy(*args, **kwargs):
        encode_calls.append((args, kwargs))
        return original_encode(*args, **kwargs)

    monkeypatch.setattr(legacy, "encode_lines", encode_spy)
    output = tmp_path / "out.txt"
    converter.custom_to_yolo(
        "",
        str(output),
        "hbb",
        data={
            "imageWidth": 100,
            "imageHeight": 50,
            "shapes": [
                {
                    "label": "bolt",
                    "shape_type": "rectangle",
                    "points": [[10, 10], [90, 10], [90, 40], [10, 40]],
                }
            ],
        },
    )
    assert len(encode_calls) == 1
    assert encode_calls[0][1]["profile"] == "export"
    assert output.read_text(encoding="utf-8").strip() == (
        "0 0.500000 0.500000 0.800000 0.600000"
    )
