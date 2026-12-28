"""Tests for storing converted uploads in a dataset database (fork.49)."""

import os.path as osp

import numpy as np
from PIL import Image

from anylabeling.services.dataset import DatasetDatabase, DatasetRepository
from anylabeling.services.dataset.annotation_import import (
    OUTCOME_FAILED,
    OUTCOME_SKIPPED,
    OUTCOME_WRITTEN,
    AnnotationImportResult,
    build_annotation,
    relative_to_root,
    store_annotation,
    store_annotations,
)
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.importer import import_xlabel_folder
from anylabeling.services.formats.geometry import holes_to_slit
from anylabeling.views.labeling.label_converter import LabelConverter


def make_dataset(root, names=("a", "b")):
    image_dir = root / "images" / "train"
    image_dir.mkdir(parents=True)
    for name in names:
        Image.fromarray(np.zeros((100, 200, 3), np.uint8)).save(
            image_dir / f"{name}.png"
        )
    import_xlabel_folder(str(root))
    database = DatasetDatabase.open(root / "xanylabeling.db")
    repository = DatasetRepository(database)
    return repository, database, image_dir


def payload_for(image_dir, name, shapes=1):
    label = image_dir.parent.parent / "labels" / "train" / f"{name}.txt"
    label.parent.mkdir(parents=True, exist_ok=True)
    label.write_text(
        "0 0.1 0.1 0.2 0.1 0.2 0.2\n" if shapes else "",
        encoding="utf-8",
    )
    converter = LabelConverter(classes=["face"], classes_source="dataset")
    return converter.yolo_to_custom(
        input_file=str(label),
        output_file="",
        image_file=str(image_dir / f"{name}.png"),
        mode="seg",
        write=False,
    )


def test_relative_to_root_rejects_outside_paths(dataset_tmp):
    inside = dataset_tmp / "images" / "a.png"
    inside.parent.mkdir(parents=True)
    inside.touch()
    assert relative_to_root(str(inside), str(dataset_tmp)) == "images/a.png"
    try:
        relative_to_root(str(dataset_tmp.parent / "other.png"), str(dataset_tmp))
    except ValueError as error:
        assert "outside" in str(error)
    else:  # pragma: no cover - the assertion is the point
        raise AssertionError("outside path was accepted")


def test_store_annotation_writes_shapes_and_categories(dataset_tmp):
    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        payload = payload_for(image_dir, "a")
        outcome, count, reason = store_annotation(
            repository, dataset_tmp, str(image_dir / "a.png"), payload
        )
        assert (outcome, count, reason) == (OUTCOME_WRITTEN, 1, "")
        image = repository.find_image("images/train/a.png")
        annotation = repository.load_annotation(image["id"])
        assert [shape["label"] for shape in annotation.shapes] == ["face"]
        assert annotation.shapes[0]["shape_type"] == "polygon"
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["face"]
    finally:
        database.close()


def test_store_annotation_keeps_yolo_seg_holes(dataset_tmp):
    """T27: a YOLO-seg slit payload stores outer + holes and reads back."""

    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        outer = [(20, 10), (180, 10), (180, 90), (20, 90)]
        hole = [(80, 40), (80, 60), (120, 60), (120, 40)]
        slit = holes_to_slit(outer, [hole])
        row = "0 " + " ".join(
            f"{x / 200} {y / 100}" for x, y in slit
        )
        label = image_dir.parent.parent / "labels" / "train" / "a.txt"
        label.parent.mkdir(parents=True, exist_ok=True)
        label.write_text(row + "\n", encoding="utf-8")
        payload = LabelConverter(
            classes=["face"], classes_source="dataset"
        ).yolo_to_custom(
            input_file=str(label),
            output_file="",
            image_file=str(image_dir / "a.png"),
            mode="seg",
            write=False,
        )
        assert len(payload["shapes"][0]["holes"]) == 1

        outcome, count, reason = store_annotation(
            repository,
            dataset_tmp,
            str(image_dir / "a.png"),
            payload,
        )

        assert (outcome, count, reason) == (OUTCOME_WRITTEN, 1, "")
        image = repository.find_image("images/train/a.png")
        shape = repository.load_annotation(image["id"]).shapes[0]
        assert shape["shape_type"] == "polygon"
        assert sorted(
            (round(point[0], 6), round(point[1], 6))
            for point in shape["points"]
        ) == [(20.0, 10.0), (20.0, 90.0), (180.0, 10.0), (180.0, 90.0)]
        assert len(shape["holes"]) == 1
        assert sorted(
            (round(point[0], 6), round(point[1], 6))
            for point in shape["holes"][0]
        ) == [(80.0, 40.0), (80.0, 60.0), (120.0, 40.0), (120.0, 60.0)]
    finally:
        database.close()


def test_plain_points_normalizes_holes_without_numpy_scalars():
    from anylabeling.services.dataset.annotation_import import _plain_points

    payload = [
        {
            "label": "ring",
            "shape_type": "polygon",
            "points": [
                [np.float32(1.5), np.float32(2.5)],
                (3, 4),
                np.array([5, 6], dtype=np.int32),
                [5, 6],
            ],
            "holes": [
                [
                    [np.float32(1.0), np.float32(2.0)],
                    (np.int64(3), np.int64(4)),
                    [np.float32(5.5), 6],
                ],
                np.array([[7, 8], [9, 10], [11, 12]], dtype=np.int32),
                "bad",
            ],
            "description": "kept",
        }
    ]

    result = _plain_points(payload)

    shape = result[0]
    assert shape["points"] == [
        [1.5, 2.5],
        [3.0, 4.0],
        [5.0, 6.0],
        [5.0, 6.0],
    ]
    assert shape["holes"][0] == [[1.0, 2.0], [3.0, 4.0], [5.5, 6.0]]
    assert shape["holes"][1] == [[7.0, 8.0], [9.0, 10.0], [11.0, 12.0]]
    assert shape["holes"][2] == "bad"
    assert shape["description"] == "kept"
    for point in shape["points"]:
        assert all(type(value) is float for value in point)
    for point in shape["holes"][0]:
        assert all(type(value) is float for value in point)
    assert isinstance(payload[0]["holes"][0][0][0], np.floating)


def test_store_annotation_preserve_existing_appends(dataset_tmp):
    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        image_path = str(image_dir / "a.png")
        payload = payload_for(image_dir, "a")
        store_annotation(repository, dataset_tmp, image_path, payload)
        store_annotation(
            repository,
            dataset_tmp,
            image_path,
            payload,
            preserve_existing=True,
        )
        image = repository.find_image("images/train/a.png")
        assert len(repository.load_annotation(image["id"]).shapes) == 2
    finally:
        database.close()


def test_store_annotation_without_preserve_replaces(dataset_tmp):
    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        image_path = str(image_dir / "a.png")
        payload = payload_for(image_dir, "a", shapes=0)
        store_annotation(repository, dataset_tmp, image_path, payload)
        payload = payload_for(image_dir, "a")
        store_annotation(repository, dataset_tmp, image_path, payload)
        image = repository.find_image("images/train/a.png")
        assert len(repository.load_annotation(image["id"]).shapes) == 1

        store_annotation(repository, dataset_tmp, image_path, {"shapes": []})
        image = repository.find_image("images/train/a.png")
        assert repository.load_annotation(image["id"]).shapes == []
    finally:
        database.close()


def test_store_annotation_skips_unregistered_image(dataset_tmp):
    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        outside = dataset_tmp / "images" / "train" / "late.png"
        Image.fromarray(np.zeros((10, 10, 3), np.uint8)).save(outside)
        payload = payload_for(image_dir, "a")
        outcome, count, reason = store_annotation(
            repository, dataset_tmp, str(outside), payload
        )
        assert (outcome, count) == (OUTCOME_SKIPPED, 0)
        assert "not registered" in reason
    finally:
        database.close()


def test_store_annotations_aggregates_outcomes(dataset_tmp):
    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        items = [
            (str(image_dir / "a.png"), payload_for(image_dir, "a")),
            (str(image_dir / "b.png"), payload_for(image_dir, "b")),
            (str(dataset_tmp / "missing.png"), {"shapes": []}),
        ]
        result = store_annotations(repository, dataset_tmp, items)
        assert isinstance(result, AnnotationImportResult)
        assert result.written_count == 2
        assert result.object_count == 2
        assert len(result.skipped) == 1
    finally:
        database.close()


def test_build_annotation_keeps_existing_metadata():
    existing = ImageAnnotation(
        shapes=[{"label": "old", "shape_type": "rectangle", "points": []}],
        flags={"reviewed": True},
        tags=["night"],
        description="kept",
        split="train",
        relations=[],
        extra={"source": "import"},
    )
    annotation = build_annotation(
        {
            "shapes": [
                {"label": "new", "shape_type": "polygon", "points": []}
            ],
            "flags": {"reviewed": False},
        },
        existing,
    )
    assert [shape["label"] for shape in annotation.shapes] == ["old", "new"]
    assert annotation.flags == {"reviewed": True}
    assert annotation.tags == ["night"]
    assert annotation.description == "kept"
    assert annotation.split == "train"
    assert annotation.extra == {"source": "import"}


def test_build_annotation_carries_payload_tags_extra_and_attribution():
    annotation = build_annotation(
        {
            "shapes": [],
            "tags": ["等级-3", "等级-3", " ", "缺陷-划伤"],
            "extra": {"tlabel": {"version": "v4.0"}},
            "editor": "tester",
            "modified_at": "2026-10-21T23:34:34+08:00",
        }
    )
    assert annotation.tags == ["等级-3", "缺陷-划伤"]
    assert annotation.extra == {"tlabel": {"version": "v4.0"}}
    assert annotation.editor == "tester"
    assert annotation.modified_at == "2026-10-21T23:34:34+08:00"


def test_store_annotation_persists_tags_attribution_and_source_label(
    dataset_tmp,
):
    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        payload = payload_for(image_dir, "a")
        payload["tags"] = ["等级-4", "缺陷-划伤"]
        payload["extra"] = {"tlabel": {"version": "v4.0"}}
        payload["editor"] = "tester"
        payload["modified_at"] = "2026-10-21T23:34:34+08:00"
        outcome, count, _reason = store_annotation(
            repository,
            dataset_tmp,
            str(image_dir / "a.png"),
            payload,
            source_label_path="images/train/a.tlabel",
            source_label_format="tlabel",
        )
        assert (outcome, count) == (OUTCOME_WRITTEN, 1)

        image = repository.find_image("images/train/a.png")
        annotation = repository.load_annotation(image["id"])
        assert annotation.tags == ["等级-4", "缺陷-划伤"]
        assert annotation.extra == {"tlabel": {"version": "v4.0"}}
        assert annotation.editor == "tester"
        assert annotation.modified_at == "2026-10-21T23:34:34+08:00"
        assert image["source_label_path"] == "images/train/a.tlabel"
        assert image["source_label_format"] == "tlabel"
    finally:
        database.close()


def test_store_annotation_without_attribution_leaves_it_untouched(dataset_tmp):
    """A YOLO upload must not clear an existing editor (fork.90)."""

    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        image_path = str(image_dir / "a.png")
        payload = payload_for(image_dir, "a")
        payload["editor"] = "tester"
        payload["modified_at"] = "2026-10-21T23:34:34+08:00"
        store_annotation(repository, dataset_tmp, image_path, payload)

        store_annotation(
            repository, dataset_tmp, image_path, payload_for(image_dir, "a")
        )
        image = repository.find_image("images/train/a.png")
        assert image["editor"] == "tester"
        assert image["modified_at"] == "2026-10-21T23:34:34+08:00"
        assert image["source_label_path"] is None
    finally:
        database.close()


def test_set_source_label_is_scoped_to_the_dataset(dataset_tmp):
    repository, database, image_dir = make_dataset(dataset_tmp)
    try:
        image = repository.find_image("images/train/a.png")
        assert repository.set_source_label(image["id"], "a.tlabel", "tlabel")
        stored = repository.find_image("images/train/a.png")
        assert stored["source_label_path"] == "a.tlabel"
        assert stored["source_label_format"] == "tlabel"
        assert repository.set_source_label(image["id"], None, "")
        cleared = repository.find_image("images/train/a.png")
        assert cleared["source_label_path"] is None
        assert cleared["source_label_format"] == ""
        assert not repository.set_source_label(999999, "a.tlabel", "tlabel")
    finally:
        database.close()
