"""Tests for the shared YOLO layout facts (T13/P1b).

These cases guard the single implementation that the upload path, the dataset
database importer and the training window now share.  They are intentionally
independent of the three consumers: if one consumer needs a different rule it
has to add a parameter, not a private copy of the logic.
"""

import os

from anylabeling.services.formats.yolo import (
    find_dataset_yaml,
    label_path_for,
    names_from_data,
    read_dataset_names,
    resolve_root,
    split_dirs,
)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def test_names_from_data_orders_numeric_keys_and_lists():
    assert names_from_data({"names": {"10": "j", "2": "b", "0": "a"}}) == [
        "a",
        "b",
        "j",
    ]
    assert names_from_data({"names": ["cat", "dog"]}) == ["cat", "dog"]
    assert names_from_data({"names": "broken"}) == []
    assert names_from_data(None) == []


def test_read_dataset_names_tolerates_missing_and_bad_files(tmp_path):
    assert read_dataset_names(str(tmp_path / "nope.yaml")) == []
    broken = tmp_path / "broken.yaml"
    broken.write_text("names: [a\n", encoding="utf-8")
    assert read_dataset_names(str(broken)) == []
    good = tmp_path / "good.yaml"
    good.write_text("names: [bolt, nut]\n", encoding="utf-8")
    assert read_dataset_names(str(good)) == ["bolt", "nut"]


def test_resolve_root_uses_path_key_relative_to_yaml(tmp_path):
    root = tmp_path / "dataset"
    root.mkdir()
    yaml_path = root / "data.yaml"
    yaml_path.write_text("path: .\n", encoding="utf-8")
    assert resolve_root({"path": "."}, str(yaml_path)) == str(root)

    absolute = tmp_path / "elsewhere"
    assert resolve_root({"path": str(absolute)}, str(yaml_path)) == str(absolute)
    assert resolve_root({}, str(yaml_path)) == str(root)


def test_split_dirs_collects_keys_images_subdirs_and_flat(tmp_path):
    root = tmp_path / "dataset"
    write(str(root / "images" / "train" / "a.jpg"), "x")
    write(str(root / "images" / "val" / "b.jpg"), "x")
    write(str(root / "images" / "extra" / "c.jpg"), "x")

    explicit = split_dirs(
        {"train": "images/train", "val": "images/val"}, str(root)
    )
    assert set(explicit) == {"train", "val", "extra"}
    assert explicit["train"] == str(root / "images" / "train")

    flat_root = tmp_path / "flat"
    write(str(flat_root / "images" / "d.jpg"), "x")
    assert split_dirs({}, str(flat_root), flat_images_split="none") == {
        "none": str(flat_root / "images")
    }
    assert split_dirs({}, str(flat_root)) == {}


def test_label_path_for_maps_images_to_labels(tmp_path):
    image = str(tmp_path / "images" / "train" / "a.jpg")
    assert label_path_for(image) == str(
        tmp_path / "labels" / "train" / "a.txt"
    )
    flat = str(tmp_path / "images" / "b.png")
    assert label_path_for(flat) == str(tmp_path / "labels" / "b.txt")
    sibling = str(tmp_path / "other" / "c.jpg")
    assert label_path_for(sibling) == str(tmp_path / "other" / "c.txt")


def test_find_dataset_yaml_honours_the_depth(tmp_path):
    root = tmp_path / "dataset"
    write(str(root / "task" / "data.yaml"), "names: [a]\n")

    assert find_dataset_yaml(str(root)) is None
    assert find_dataset_yaml(str(root), depth=1) == str(
        root / "task" / "data.yaml"
    )
    assert find_dataset_yaml(str(root / "task" / "data.yaml")) == str(
        root / "task" / "data.yaml"
    )
