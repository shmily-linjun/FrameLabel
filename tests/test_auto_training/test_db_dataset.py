"""Tests for the dataset-database training source (fork.69)."""

import json
import os

from anylabeling.services.training.dataset.readers.database import (
    database_entries,
    locate_dataset_database,
    render_yolo_lines,
    snapshot_from_repository,
    write_manifest,
)
from anylabeling.services.training.dataset.view import (
    build_database_training_view,
)
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository


def shape(label, shape_id, shape_type="rectangle", points=None):
    if points is None:
        points = [[2.0, 2.0], [18.0, 2.0], [18.0, 12.0], [2.0, 12.0]]
    return {
        "label": label,
        "score": None,
        "points": points,
        "group_id": None,
        "difficult": False,
        "shape_type": shape_type,
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def create_dataset(root, payload=None):
    """``payload``: list of ``(name, split, labels, tags)``."""

    (root / "images").mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(
        str(root / "xanylabeling.db"), name="db-demo"
    )
    repository = DatasetRepository(database)
    payload = payload or [
        ("a.png", "train", ["bolt", "nut"], ["blur"]),
        ("b.png", "train", ["bolt"], ["defect", "blur"]),
        ("c.png", "val", ["nut"], []),
    ]
    for name, split, labels, tags in payload:
        (root / "images" / name).write_bytes(b"\xff\xd8\xff")
        image_id = repository.add_image(
            "images/%s" % name, width=20, height=15, split=split
        )
        repository.save_annotation(
            image_id,
            ImageAnnotation(
                shapes=[
                    shape(label, "%s_%d" % (name, index))
                    for index, label in enumerate(labels)
                ],
                tags=tags,
            ),
        )
    return database, repository


def test_render_yolo_lines_for_each_mode():
    classes = ["bolt", "nut"]
    hbb, skipped = render_yolo_lines(
        [shape("bolt", "s1")], 20, 15, classes, "hbb"
    )
    assert skipped == 0
    assert hbb == ["0 0.500000 0.466667 0.800000 0.666667"]

    seg, skipped = render_yolo_lines(
        [
            shape(
                "nut",
                "s2",
                "polygon",
                [[1.0, 1.0], [10.0, 1.0], [10.0, 9.0]],
            )
        ],
        20,
        15,
        classes,
        "seg",
    )
    assert skipped == 0
    assert seg == ["1 0.050000 0.066667 0.500000 0.066667 0.500000 0.600000"]

    obb, skipped = render_yolo_lines(
        [
            shape(
                "bolt",
                "s3",
                "rotation",
                [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
            )
        ],
        20,
        15,
        classes,
        "obb",
    )
    assert skipped == 0
    assert obb == [
        "0 0.0 0.0 0.5 0.0 0.5 0.6666666666666666 0.0 0.6666666666666666"
    ]


def test_render_yolo_lines_skips_unsupported_shapes():
    classes = ["bolt"]
    lines, skipped = render_yolo_lines(
        [
            shape("unknown", "s1"),
            shape("bolt", "s2", "polygon"),
            shape("bolt", "s3", "rotation", [[0.0, 0.0], [1.0, 0.0]]),
            shape(
                "bolt",
                "s4",
                "rotation",
                [[0.0, 0.0], [100.0, 0.0], [100.0, 10.0], [0.0, 10.0]],
            ),
        ],
        20,
        15,
        classes,
        "hbb",
    )
    assert lines == []
    assert skipped == 4
    # a seg line for a polygon of 2 points is dropped too
    lines, skipped = render_yolo_lines(
        [shape("bolt", "s5", "polygon", [[0.0, 0.0], [1.0, 1.0]])],
        20,
        15,
        classes,
        "seg",
    )
    assert lines == [] and skipped == 1


def test_render_yolo_lines_needs_an_image_size():
    lines, skipped = render_yolo_lines(
        [shape("bolt", "s1")], 0, 0, ["bolt"], "hbb"
    )
    assert lines == [] and skipped == 1


def test_snapshot_from_repository_counts_splits_and_categories(tmp_path):
    database, repository = create_dataset(tmp_path / "ds")
    try:
        snapshot = snapshot_from_repository(repository)

        assert snapshot.mode == "database"
        assert snapshot.names == ("bolt", "nut")
        assert snapshot.root == str(tmp_path / "ds")
        assert snapshot.total_images == 3
        assert snapshot.total_objects == 4
        assert snapshot.labeled_images == 3
        assert snapshot.empty_label_images == 0
        assert [
            (row.split, row.images, row.objects) for row in snapshot.splits
        ] == [
            ("train", 2, 3),
            ("val", 1, 1),
            ("test", 0, 0),
            ("none", 0, 0),
        ]
        assert snapshot.prepared is True
        assert {
            category.name: category.split_objects
            for category in snapshot.categories
        } == {"bolt": {"train": 2}, "nut": {"train": 1, "val": 1}}
    finally:
        database.close()


def test_snapshot_carries_the_category_status(tmp_path):
    database, repository = create_dataset(tmp_path / "ds")
    try:
        repository.set_category_status(["nut"], "disabled")
        snapshot = snapshot_from_repository(repository)
        assert {
            category.name: category.status
            for category in snapshot.categories
        } == {"bolt": "enabled", "nut": "disabled"}
    finally:
        database.close()


def test_snapshot_without_split_is_not_prepared(tmp_path):
    database, repository = create_dataset(
        tmp_path / "ds",
        payload=[
            ("a.png", "none", ["bolt"], []),
            ("b.png", "none", ["bolt"], []),
        ],
    )
    try:
        snapshot = snapshot_from_repository(repository)
        assert snapshot.prepared is False
        assert snapshot.split_images("none") == 2
    finally:
        database.close()


def test_locate_dataset_database(tmp_path):
    root = tmp_path / "ds"
    database, _repository = create_dataset(root)
    database.close()
    try:
        assert locate_dataset_database(str(root)) == str(
            root / "xanylabeling.db"
        )
        assert locate_dataset_database(
            str(root / "xanylabeling.db")
        ) == str(root / "xanylabeling.db")
        assert locate_dataset_database(str(tmp_path / "missing")) is None
        plain = tmp_path / "data.yaml"
        plain.write_text("names: []\n", encoding="utf-8")
        assert locate_dataset_database(str(plain)) is None
    finally:
        pass


def test_database_entries_reports_missing_images(tmp_path):
    database, repository = create_dataset(tmp_path / "ds")
    try:
        os.remove(str(tmp_path / "ds" / "images" / "b.png"))

        entries, stats = database_entries(repository)

        assert stats["missing_images"] == ["images/b.png"]
        assert len(entries) == 2
        assert entries[0].label_lines == (
            "0 0.500000 0.466667 0.800000 0.666667",
            "1 0.500000 0.466667 0.800000 0.666667",
        )
        assert entries[0].split == "train"
    finally:
        database.close()


def test_build_database_training_view_writes_a_yolo_dataset(tmp_path):
    database, repository = create_dataset(tmp_path / "ds")
    try:
        view = build_database_training_view(
            repository, str(tmp_path / "work"), task_type="Detect"
        )

        assert os.path.isfile(view.data_yaml)
        assert os.path.basename(view.view_dir).startswith("db_")
        assert os.path.isfile(view.manifest_path)
        with open(view.manifest_path, encoding="utf-8") as handle:
            manifest = json.load(handle)
        assert manifest["source"] == "database"
        assert manifest["counts"]["images"] == 3
        assert manifest["counts"]["rendered_objects"] == 4
        with open(view.data_yaml, encoding="utf-8") as handle:
            data = handle.read()
        assert "nc: 2" in data and "train: images/train" in data
        labels = os.path.join(view.view_dir, "labels", "train")
        assert sorted(os.listdir(labels)) == ["a.txt", "b.txt"]
        val_labels = os.path.join(view.view_dir, "labels", "val")
        assert open(
            os.path.join(val_labels, "c.txt"), encoding="utf-8"
        ).read() == "1 0.500000 0.466667 0.800000 0.666667\n"

        # the second run reuses the materialized folder
        again = build_database_training_view(
            repository, str(tmp_path / "work"), task_type="Detect"
        )
        assert again.view_dir == view.view_dir
        assert "Reused the materialized dataset" in again.notes[0]
    finally:
        database.close()


def test_build_database_training_view_rebuilds_after_a_change(tmp_path):
    database, repository = create_dataset(tmp_path / "ds")
    try:
        first = build_database_training_view(
            repository, str(tmp_path / "work"), task_type="Detect"
        )
        image = repository.find_image("images/a.png")
        repository.save_annotation(
            image["id"],
            ImageAnnotation(
                shapes=[shape("bolt", "new_shape")],
                tags=[],
            ),
        )

        second = build_database_training_view(
            repository, str(tmp_path / "work"), task_type="Detect"
        )

        assert second.view_dir == first.view_dir
        assert "Reused" not in second.notes[0]
        assert os.path.isfile(
            os.path.join(second.view_dir, "labels", "train", "a.txt")
        )
    finally:
        database.close()


def test_build_database_training_view_applies_the_class_mapping(tmp_path):
    database, repository = create_dataset(tmp_path / "ds")
    try:
        view = build_database_training_view(
            repository,
            str(tmp_path / "work"),
            task_type="Detect",
            mapping={
                "bolt": {"target": "fastener", "enabled": True},
                "nut": {"target": "fastener", "enabled": True},
            },
        )

        with open(view.data_yaml, encoding="utf-8") as handle:
            assert "nc: 1" in handle.read()
        label = open(
            os.path.join(view.view_dir, "labels", "train", "a.txt"),
            encoding="utf-8",
        ).read().strip().splitlines()
        assert [line.split()[0] for line in label] == ["0", "0"]
        class_map = open(view.class_map_path, encoding="utf-8").read()
        assert "fastener" in class_map
    finally:
        database.close()


def test_build_database_training_view_rejects_missing_images(tmp_path):
    database, repository = create_dataset(tmp_path / "ds")
    try:
        os.remove(str(tmp_path / "ds" / "images" / "a.png"))

        try:
            build_database_training_view(
                repository, str(tmp_path / "work"), task_type="Detect"
            )
        except ValueError as error:
            assert "missing on disk" in str(error)
            assert "images/a.png" in str(error)
        else:  # pragma: no cover - the call must raise
            raise AssertionError("missing images must abort")
    finally:
        database.close()


def test_write_manifest_contains_provenance(tmp_path):
    database, repository = create_dataset(tmp_path / "ds")
    try:
        snapshot = snapshot_from_repository(repository)
        view_dir = tmp_path / "view"
        view_dir.mkdir()
        path = write_manifest(
            str(view_dir), repository, snapshot, {"rendered_objects": 4},
            "Detect",
        )
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        assert payload["counts"]["rendered_objects"] == 4
        assert payload["dataset_uuid"] == repository.dataset()["uuid"]
        assert payload["dataset_uuid"] != ""
        assert payload["task_type"] == "Detect"
        assert payload["materialized_at"]
    finally:
        database.close()
