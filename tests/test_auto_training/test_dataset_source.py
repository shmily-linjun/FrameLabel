"""Tests for the training-kernel dataset source facade (P1a).

The facade is the only place the training window touches a dataset source, so
these cases guard three things that used to live in the dialog:

* a ``data.yaml``/image folder is still read through the disk reader;
* a folder without ``xanylabeling.db`` reports ``missing_database`` instead of
  opening a storage API (the dialog maps it to a translated message);
* creating the dataset database invalidates the disk snapshot cache, which is
  what allowed removing the ``clear_cache()`` call from
  ``services/dataset/yolo_dataset.py``.
"""

import os

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.training.dataset.readers.yolo import (
    clear_cache,
    inspect_dataset,
)
from anylabeling.services.training.dataset.source import (
    ERROR_MISSING_DATABASE,
    open_dataset_source,
)


def build_yaml_dataset(root, names=("bolt", "nut")):
    """Write a minimal ``images/train`` + ``labels/train`` + ``data.yaml``."""

    images_dir = os.path.join(root, "images", "train")
    labels_dir = os.path.join(root, "labels", "train")
    os.makedirs(images_dir, exist_ok=True)
    os.makedirs(labels_dir, exist_ok=True)
    for name in ("a.jpg", "b.jpg"):
        with open(os.path.join(images_dir, name), "wb") as handle:
            handle.write(b"\xff\xd8\xff")
        label_path = os.path.join(
            labels_dir, os.path.splitext(name)[0] + ".txt"
        )
        with open(label_path, "w", encoding="utf-8") as handle:
            handle.write("0 0.5 0.5 0.2 0.2\n")
    data_yaml = os.path.join(root, "data.yaml")
    with open(data_yaml, "w", encoding="utf-8") as handle:
        handle.write(
            "path: %s\ntrain: images/train\nnc: %d\nnames:\n%s\n"
            % (
                root.replace(os.sep, "/"),
                len(names),
                "\n".join(
                    "  %d: %s" % (index, name)
                    for index, name in enumerate(names)
                ),
            )
        )
    return data_yaml


def build_database_dataset(root):
    """Create ``xanylabeling.db`` with one image and one object."""

    os.makedirs(os.path.join(root, "images"), exist_ok=True)
    with open(os.path.join(root, "images", "a.png"), "wb") as handle:
        handle.write(b"\xff\xd8\xff")
    database = DatasetDatabase.create(
        os.path.join(root, "xanylabeling.db"), name="source-demo"
    )
    repository = DatasetRepository(database)
    image_id = repository.add_image(
        "images/a.png", width=20, height=15, split="train"
    )
    repository.save_annotation(
        image_id,
        ImageAnnotation(
            shapes=[
                {
                    "label": "bolt",
                    "points": [[2.0, 2.0], [18.0, 2.0], [18.0, 12.0], [2.0, 12.0]],
                    "shape_type": "rectangle",
                    "shape_id": "s1",
                }
            ]
        ),
    )
    database.close()


def test_yaml_source_is_read_through_the_disk_reader(tmp_path):
    root = str(tmp_path / "dataset")
    build_yaml_dataset(root)

    source = open_dataset_source(root)

    assert source.ok
    assert source.mode == "yaml"
    assert source.snapshot.mode == "yaml"
    assert source.snapshot.names == ("bolt", "nut")
    assert source.snapshot.total_images == 2
    assert source.repository is None


def test_missing_database_is_reported_as_a_kind(tmp_path):
    root = str(tmp_path / "plain")
    os.makedirs(root)

    source = open_dataset_source(root, "database")

    assert not source.ok
    assert source.error_kind == ERROR_MISSING_DATABASE
    assert source.repository is None
    assert source.database is None


def test_database_source_returns_a_snapshot_and_closes(tmp_path):
    root = tmp_path / "db"
    root.mkdir()
    build_database_dataset(root)

    source = open_dataset_source(str(root), "database")

    assert source.ok
    assert source.mode == "database"
    assert source.snapshot.mode == "database"
    assert source.snapshot.names == ("bolt",)
    assert source.snapshot.total_images == 1
    assert source.repository is not None
    source.close()
    assert source.database is None
    assert source.repository is None


def test_database_creation_invalidates_the_snapshot_cache(tmp_path):
    clear_cache()
    root = str(tmp_path / "cache")
    build_yaml_dataset(root)
    first = inspect_dataset(root)
    assert inspect_dataset(root) is first  # served from the cache

    # The YOLO importer creates this file in place; the snapshot signature has
    # to notice it, otherwise the training window would keep showing the
    # yaml-only view of the folder.
    with open(os.path.join(root, "xanylabeling.db"), "wb") as handle:
        handle.write(b"SQLite format 3\x00")
    os.utime(os.path.join(root, "xanylabeling.db"), (1, 1))

    assert inspect_dataset(root) is not first
    clear_cache()
