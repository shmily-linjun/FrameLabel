"""Database import of the non-YOLO upload formats (T10).

These tests use a real temporary dataset database and real image/label files.
They pin the service contract used by the Upload UI:

* the scope is every **active** image of the dataset (not the current image or
  the current file list), trashed images are never touched;
* converted payloads are written through ``store_annotation``; no JSON sidecar
  is created, the source labels and images stay byte-identical, and only the
  dataset tables (plus the intrinsic T32 content-state audit) are written;
* ``preserve_existing`` appends to the stored annotation and keeps its
  flags/tags/extra/relations, the default replaces it;
* bad files/frames land in ``failed`` or ``unmatched`` without aborting the
  batch, and ``written``/``unmatched``/``no_annotation``/``failed`` are stable.
"""

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from anylabeling.services.dataset import DatasetDatabase, DatasetRepository
from anylabeling.services.dataset import format_import
from anylabeling.services.dataset.annotation_import import store_annotation
from anylabeling.services.dataset.format_import import (
    FormatImportResult,
    import_coco,
    import_dota,
    import_mask,
    import_mmgd,
    import_mot,
    import_odvg,
    import_ppocr,
    import_vlm_r1,
    import_voc,
)
from anylabeling.services.formats.label_converter import LabelConverter
from anylabeling.services.formats.geometry import ring_area

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_image(path, width=100, height=60):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.zeros((height, width, 3), dtype=np.uint8)).save(path)


def _write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_json(path, data):
    return _write_text(path, json.dumps(data, ensure_ascii=False))


def _uncompressed_rle(mask):
    """COCO uncompressed RLE (column-major run lengths) for a uint8 mask."""

    pixels = mask.flatten(order="F")
    counts = []
    run = 0
    last = 0
    for pixel in pixels:
        if pixel == last:
            run += 1
        else:
            counts.append(run)
            run = 1
            last = pixel
    counts.append(run)
    return {"counts": counts, "size": list(mask.shape)}


def _prepare(dataset_tmp, *specs):
    """Create a temp dataset with the given images.

    A spec is a relative path string or ``(rel_path, width, height, create)``;
    ``create=False`` registers the image row without writing the file on disk.
    """

    root = dataset_tmp / "dataset"
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(root / "xanylabeling.db", name="demo")
    repository = DatasetRepository(database)
    for spec in specs:
        if isinstance(spec, str):
            rel_path, width, height, create = spec, 100, 60, True
        else:
            rel_path = spec[0]
            width = spec[1] if len(spec) > 1 else 100
            height = spec[2] if len(spec) > 2 else 60
            create = spec[3] if len(spec) > 3 else True
        if create:
            _make_image(root / rel_path, width, height)
        repository.add_image(rel_path, width=width, height=height)
    return repository, database, root


def _sources(dataset_tmp):
    path = dataset_tmp / "sources"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _annotation(repository, rel_path):
    image = repository.find_image(rel_path)
    assert image is not None, rel_path
    return repository.load_annotation(image["id"])


def _file_bytes(root):
    """Bytes of every file below ``root`` except the dataset database files."""

    root = Path(root)
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and not path.name.startswith("xanylabeling.db")
    }


def _assert_clean(
    dataset_root,
    source_root,
    dataset_before,
    source_before,
    *,
    allowed_new_json=(),
):
    """No source/destination file content changed and no JSON was created."""

    after = _file_bytes(dataset_root)
    assert after == dataset_before
    assert _file_bytes(source_root) == source_before
    new_json = [
        name
        for name in after
        if name.lower().endswith(".json") and name not in allowed_new_json
    ]
    assert new_json == []
    # T31/T33 use the machine-level platform DB; an upload must not create it.
    assert not (Path(dataset_root).parent / "platform.db").exists()


def _assert_no_control_tables(database):
    """An upload writes no T31 inbox or T33 training-lineage tables."""

    names = {
        row["name"]
        for row in database.query(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert not ({"inbox_transfer", "training_run", "training_run_image"} & names)


def _voc_xml(*, filename, objects, width=100, height=60):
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


def test_import_voc_full_flow(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        ("images/train/a.png", 100, 60),
        "images/train/b.png",
        "images/val/c.png",
        "images/train/trashed.png",
    )
    try:
        trashed_id = repository.find_image("images/train/trashed.png")["id"]
        repository.delete_image(trashed_id)
        sources = _sources(dataset_tmp)
        labels = sources / "labels"
        _write_text(
            labels / "A.XML",
            _voc_xml(filename="a.png", objects=VOC_BOX + VOC_POLYGON),
        )
        _write_text(
            labels / "b.xml", _voc_xml(filename="b.png", objects=VOC_BOX)
        )
        _write_text(labels / "c.xml", "<annotation><size>")
        _write_text(
            labels / "ghost.xml",
            _voc_xml(filename="ghost.png", objects=VOC_BOX),
        )
        _write_text(
            labels / "trashed.xml",
            _voc_xml(filename="trashed.png", objects=VOC_BOX),
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_voc(repository, root, str(labels), "polygon")

        a_path = str(root / "images/train/a.png")
        b_path = str(root / "images/train/b.png")
        c_path = str(root / "images/val/c.png")
        assert isinstance(result, FormatImportResult)
        assert result.written == [(a_path, 2), (b_path, 1)]
        assert result.written_count == 2
        assert result.object_count == 3
        # c.xml is malformed: the target is reported, the batch continues.
        assert [key for key, _reason in result.failed] == [c_path]
        assert "c.xml" in result.failed[0][1]
        assert result.failed_count == 1
        assert result.unmatched == ["ghost.xml", "trashed.xml"]
        assert result.unmatched_count == 2
        assert result.no_annotation == []
        assert result.no_annotation_count == 0

        annotation = _annotation(repository, "images/train/a.png")
        assert [shape["label"] for shape in annotation.shapes] == [
            "dog",
            "cat",
        ]
        dog, cat = annotation.shapes
        assert dog["shape_type"] == "rectangle"
        assert dog["difficult"] is True
        assert dog["points"] == [
            [2.0, 3.0],
            [30.0, 3.0],
            [30.0, 20.0],
            [2.0, 20.0],
        ]
        assert cat["shape_type"] == "polygon"
        assert cat["points"] == [
            [1.0, 1.0],
            [15.0, 1.0],
            [15.0, 10.0],
            [1.0, 10.0],
        ]
        assert [
            shape["label"]
            for shape in _annotation(repository, "images/train/b.png").shapes
        ] == ["dog"]
        assert _annotation(repository, "images/val/c.png").shapes == []
        # Trashed images are outside the active scope: no annotation, gone label
        # is reported as unmatched.
        assert "images/train/trashed.png" not in {
            row["rel_path"] for row in repository.image_summaries()
        }
        assert (
            database.query_one(
                "SELECT COUNT(*) AS n FROM annotation_object "
                "WHERE image_id = ? AND is_deleted = 0",
                (trashed_id,),
            )["n"]
            == 0
        )
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["dog", "cat"]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_voc_preserve_existing_merges_and_default_replaces(
    dataset_tmp,
):
    repository, database, root = _prepare(dataset_tmp, "images/a.png")
    try:
        a_path = str(root / "images/a.png")
        labels = _sources(dataset_tmp) / "labels"
        _write_text(
            labels / "a.xml",
            _voc_xml(filename="a.png", objects=VOC_BOX + VOC_POLYGON),
        )
        store_annotation(
            repository,
            root,
            a_path,
            {
                "shapes": [
                    {
                        "label": "keep",
                        "shape_type": "point",
                        "points": [[1, 2]],
                    }
                ],
                "tags": ["night"],
                "flags": {"reviewed": True},
                "extra": {"origin": "manual"},
            },
        )

        result = import_voc(
            repository, root, str(labels), "polygon", preserve_existing=True
        )

        # The count is the merged total on the image (like the YOLO upload).
        assert result.written == [(a_path, 3)]
        assert result.object_count == 3
        annotation = _annotation(repository, "images/a.png")
        assert [shape["label"] for shape in annotation.shapes] == [
            "keep",
            "dog",
            "cat",
        ]
        assert annotation.tags == ["night"]
        assert annotation.flags == {"reviewed": True}
        assert annotation.extra == {"origin": "manual"}

        result = import_voc(
            repository, root, str(labels), "polygon", preserve_existing=False
        )
        assert result.written == [(a_path, 2)]
        annotation = _annotation(repository, "images/a.png")
        assert [shape["label"] for shape in annotation.shapes] == [
            "dog",
            "cat",
        ]
        # The payload carries no tags/flags/extra, so replacing clears them.
        assert annotation.tags == []
        assert annotation.flags == {}
        assert annotation.extra == {}
        _assert_no_control_tables(database)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# DOTA
# ---------------------------------------------------------------------------


def test_import_dota_rotation_and_direction(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        "images/a.png",
        "images/b.png",
        "images/c.png",
    )
    try:
        sources = _sources(dataset_tmp)
        labels = sources / "labels"
        _write_text(
            labels / "a.txt",
            "10 10 40 12 38 30 8 28 plane 1\n"
            "50 20 80 20 80 40 50 40 ship 0\n",
        )
        _write_text(labels / "b.txt", "")
        _write_text(
            labels / "ghost.txt", "1 1 2 2 3 3 4 4 plane 0\n"
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_dota(repository, root, str(labels))

        a_path = str(root / "images/a.png")
        b_path = str(root / "images/b.png")
        c_path = str(root / "images/c.png")
        assert result.written == [(a_path, 2), (b_path, 0)]
        assert result.object_count == 2
        assert result.unmatched == ["ghost.txt"]
        assert result.no_annotation == [c_path]
        assert result.failed == []

        annotation = _annotation(repository, "images/a.png")
        plane, ship = annotation.shapes
        assert plane["shape_type"] == "rotation"
        assert plane["label"] == "plane"
        assert plane["difficult"] is True
        assert plane["direction"] == pytest.approx(
            LabelConverter.calculate_rotation_theta(
                [[10, 10], [40, 12], [38, 30], [8, 28]]
            )
        )
        assert ship["label"] == "ship"
        assert ship["direction"] == pytest.approx(0.0)

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# Mask
# ---------------------------------------------------------------------------


def test_import_mask_polygons_and_holes_boundary(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        ("images/a.png", 20, 12),
        "images/b.png",
    )
    try:
        sources = _sources(dataset_tmp)
        labels = sources / "masks"
        color_map = _write_json(
            sources / "color_map.json",
            {
                "type": "rgb",
                "colors": {"road": [10, 20, 30], "car": [40, 50, 60]},
            },
        )
        labels.mkdir(parents=True)
        mask = np.zeros((12, 20, 3), dtype=np.uint8)
        mask[0:8, 0:10] = (10, 20, 30)
        mask[2:4, 2:4] = (0, 0, 0)  # enclosed hole, preserved (T27)
        mask[8:12, 10:18] = (40, 50, 60)
        Image.fromarray(mask).save(labels / "a.png")
        ghost = np.zeros((12, 20, 3), dtype=np.uint8)
        ghost[0:2, 0:2] = (10, 20, 30)
        Image.fromarray(ghost).save(labels / "ghost.png")
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_mask(repository, root, str(color_map), str(labels))

        a_path = str(root / "images/a.png")
        assert result.written == [(a_path, 2)]
        assert result.object_count == 2
        assert result.unmatched == ["ghost.png"]
        assert result.no_annotation == [str(root / "images/b.png")]
        assert result.failed == []

        annotation = _annotation(repository, "images/a.png")
        assert [shape["label"] for shape in annotation.shapes] == [
            "road",
            "car",
        ]
        for shape in annotation.shapes:
            assert shape["shape_type"] == "polygon"
            assert len(shape["points"]) >= 3
        road, car = annotation.shapes
        # T27: the enclosed background block becomes a hole of the road ring.
        assert "holes" not in car
        assert len(road["holes"]) == 1
        hole = road["holes"][0]
        assert len(hole) >= 3
        hole_xs = [point[0] for point in hole]
        hole_ys = [point[1] for point in hole]
        assert min(hole_xs) == pytest.approx(2, abs=0.6)
        assert max(hole_xs) == pytest.approx(3, abs=0.6)
        assert min(hole_ys) == pytest.approx(2, abs=0.6)
        assert max(hole_ys) == pytest.approx(3, abs=0.6)
        outer_xs = [point[0] for point in road["points"]]
        outer_ys = [point[1] for point in road["points"]]
        assert min(outer_xs) == pytest.approx(0, abs=0.6)
        assert max(outer_xs) == pytest.approx(9, abs=0.6)
        assert min(outer_ys) == pytest.approx(0, abs=0.6)
        assert max(outer_ys) == pytest.approx(7, abs=0.6)
        assert 50 < ring_area(road["points"]) <= 70
        assert 0 < ring_area(hole) < 4
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["road", "car"]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_mask_invalid_color_map_reports_failed_without_writes(
    dataset_tmp,
):
    repository, database, root = _prepare(dataset_tmp, "images/a.png")
    try:
        sources = _sources(dataset_tmp)
        labels = sources / "masks"
        labels.mkdir()
        bad = _write_json(sources / "color_map.json", {"type": "rgb"})
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_mask(repository, root, str(bad), str(labels))

        assert result.written == []
        assert result.unmatched == []
        assert result.no_annotation == []
        assert [key for key, _reason in result.failed] == [str(bad)]
        assert "colors" in result.failed[0][1]
        assert _annotation(repository, "images/a.png").shapes == []
        _assert_clean(root, sources, dataset_before, source_before)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# MMGD
# ---------------------------------------------------------------------------


def test_import_mmgd_thresholds_scores_and_bad_file(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        "images/a.png",
        "images/b.png",
        "images/c.png",
    )
    try:
        sources = _sources(dataset_tmp)
        classes_file = _write_text(sources / "classes.txt", "cat\ndog\n")
        labels = sources / "labels"
        _write_json(
            labels / "a.json",
            {
                "labels": [0, 1, 0],
                "scores": [0.9, 0.4, 0.95],
                "bboxes": [
                    [10, 10, 30, 30],
                    [5, 5, 20, 20],
                    [40, 40, 60, 50],
                ],
            },
        )
        _write_json(labels / "b.json", {"labels": [0]})
        _write_json(
            labels / "ghost.json",
            {
                "labels": [0],
                "scores": [0.9],
                "bboxes": [[1, 1, 2, 2]],
            },
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_mmgd(
            repository,
            root,
            str(classes_file),
            str(labels),
            ["cat", "dog"],
            {"cat": 0.5, "dog": 0.5},
        )

        a_path = str(root / "images/a.png")
        b_path = str(root / "images/b.png")
        assert result.written == [(a_path, 2)]
        assert result.object_count == 2
        assert [key for key, _reason in result.failed] == [b_path]
        assert "b.json" in result.failed[0][1]
        assert "Missing required keys" in result.failed[0][1]
        assert result.unmatched == ["ghost.json"]
        assert result.no_annotation == [str(root / "images/c.png")]

        annotation = _annotation(repository, "images/a.png")
        assert [shape["label"] for shape in annotation.shapes] == [
            "cat",
            "cat",
        ]
        assert [shape["score"] for shape in annotation.shapes] == [0.9, 0.95]
        assert all(
            shape["shape_type"] == "rectangle"
            for shape in annotation.shapes
        )
        assert annotation.shapes[0]["points"] == [
            [10.0, 10.0],
            [30.0, 10.0],
            [30.0, 30.0],
            [10.0, 30.0],
        ]
        # "dog" had no object above its threshold, so only "cat" is created.
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["cat"]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_mmgd_selection_accepts_dict_pairs_and_parallel_lists():
    normalize = format_import._normalize_mmgd_selection
    expected = (["cat", "dog"], {"cat": 0.5, "dog": 0.6})
    assert normalize(["cat", "dog"], {"cat": 0.5, "dog": 0.6}) == expected
    assert normalize(["cat", "dog"], [0.5, 0.6]) == expected
    assert normalize([("cat", 0.5), ("dog", 0.6)], None) == expected
    assert normalize({"cat": 0.5, "dog": 0.6}, None) == expected
    assert normalize(["cat"], {"cat": 0.5}) == (["cat"], {"cat": 0.5})
    with pytest.raises(ValueError, match="missing threshold"):
        normalize(["cat", "dog"], {"cat": 0.5})
    with pytest.raises(ValueError, match="must match"):
        normalize(["cat", "dog"], [0.5])


def test_import_mmgd_reports_empty_or_missing_classes(dataset_tmp):
    repository, database, root = _prepare(dataset_tmp, "images/a.png")
    try:
        sources = _sources(dataset_tmp)
        labels = sources / "labels"
        labels.mkdir()
        empty = _write_text(sources / "empty.txt", "")
        result = import_mmgd(
            repository,
            root,
            str(empty),
            str(labels),
            ["cat"],
            {"cat": 0.5},
        )
        assert [key for key, _reason in result.failed] == [str(empty)]
        assert "empty" in result.failed[0][1]
        assert result.written == []

        missing = sources / "missing.txt"
        result = import_mmgd(
            repository,
            root,
            str(missing),
            str(labels),
            ["cat"],
            {"cat": 0.5},
        )
        assert [key for key, _reason in result.failed] == [str(missing)]
        assert "classes file" in result.failed[0][1]
        _assert_no_control_tables(database)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# MOT
# ---------------------------------------------------------------------------


def test_import_mot_tracks_frames_and_unmatched(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        "images/img_0001.png",
        "images/img_0002.png",
        "images/img_0003.png",
        ("images/img_0004.png", 100, 60, False),
    )
    try:
        sources = _sources(dataset_tmp)
        classes_file = _write_text(sources / "classes.txt", "person\ncar\n")
        gt_file = _write_text(
            sources / "gt.txt",
            "1,1,10,10,20,30,1,0,1\n"
            "1,2,20,20,10,10,1,1,1\n"
            "2,1,5,5,15,15,1,0,1\n"
            "4,1,7,7,8,9,1,0,1\n"
            "5,1,1,1,2,2,1,0,1\n",
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_mot(repository, root, str(classes_file), str(gt_file))

        image_1 = str(root / "images/img_0001.png")
        image_2 = str(root / "images/img_0002.png")
        image_3 = str(root / "images/img_0003.png")
        image_4 = str(root / "images/img_0004.png")
        assert result.written == [(image_1, 2), (image_2, 1)]
        assert result.object_count == 3
        assert result.unmatched == ["frame 5"]
        assert result.no_annotation == [image_3]
        assert [key for key, _reason in result.failed] == [image_4]

        annotation = _annotation(repository, "images/img_0001.png")
        first, second = annotation.shapes
        assert first["shape_type"] == "rectangle"
        assert [shape["label"] for shape in annotation.shapes] == [
            "person",
            "car",
        ]
        assert [shape["group_id"] for shape in annotation.shapes] == [1, 2]
        assert first["points"] == [
            [10.0, 10.0],
            [30.0, 10.0],
            [30.0, 40.0],
            [10.0, 40.0],
        ]
        assert [
            shape["group_id"]
            for shape in _annotation(repository, "images/img_0002.png").shapes
        ] == [1]
        assert _annotation(repository, "images/img_0003.png").shapes == []
        assert _annotation(repository, "images/img_0004.png").shapes == []
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["person", "car"]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_mot_reports_empty_classes_or_missing_gt(dataset_tmp):
    repository, database, root = _prepare(dataset_tmp, "images/img_0001.png")
    try:
        sources = _sources(dataset_tmp)
        empty = _write_text(sources / "empty.txt", "")
        gt = _write_text(sources / "gt.txt", "1,1,1,1,2,2,1,0,1\n")

        result = import_mot(repository, root, str(empty), str(gt))
        assert result.failed == [(str(empty), "classes file is empty")]
        assert result.written == []

        missing_gt = sources / "missing_gt.txt"
        result = import_mot(repository, root, str(gt), str(missing_gt))
        assert [key for key, _reason in result.failed] == [str(missing_gt)]
        assert result.written == []
        _assert_no_control_tables(database)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# ODVG
# ---------------------------------------------------------------------------


def test_import_odvg_jsonl_records(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        "images/a.png",
        "images/b.png",
        "images/c.png",
    )
    try:
        sources = _sources(dataset_tmp)
        input_file = _write_text(
            sources / "od.jsonl",
            "\n".join(
                json.dumps(record)
                for record in (
                    {
                        "filename": "a.png",
                        "height": 60,
                        "width": 100,
                        "detection": {
                            "instances": [
                                {
                                    "bbox": [1, 2, 10, 20],
                                    "category": "dog",
                                    "score": 0.9,
                                },
                                {
                                    "bbox": [3, 4, 8, 9],
                                    "category": "cat",
                                    "score": 0.8,
                                },
                            ]
                        },
                    },
                    {
                        "filename": "b.png",
                        "height": 60,
                        "width": 100,
                        "detection": {"instances": []},
                    },
                    {
                        "filename": "ghost.png",
                        "height": 60,
                        "width": 100,
                        "detection": {
                            "instances": [
                                {
                                    "bbox": [1, 1, 2, 2],
                                    "category": "dog",
                                    "score": 0.5,
                                }
                            ]
                        },
                    },
                )
            )
            + "\n",
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_odvg(repository, root, str(input_file))

        a_path = str(root / "images/a.png")
        b_path = str(root / "images/b.png")
        assert result.written == [(a_path, 2), (b_path, 0)]
        assert result.object_count == 2
        assert result.unmatched == ["ghost.png"]
        assert result.no_annotation == [str(root / "images/c.png")]
        assert result.failed == []

        annotation = _annotation(repository, "images/a.png")
        assert [shape["label"] for shape in annotation.shapes] == [
            "dog",
            "cat",
        ]
        assert all(
            shape["shape_type"] == "rectangle"
            for shape in annotation.shapes
        )
        assert annotation.shapes[0]["points"] == [
            [1.0, 2.0],
            [10.0, 2.0],
            [10.0, 20.0],
            [1.0, 20.0],
        ]
        assert [shape["group_id"] for shape in annotation.shapes] == [
            None,
            None,
        ]
        assert _annotation(repository, "images/b.png").shapes == []
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["dog", "cat"]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_odvg_matches_paths_and_single_json(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        "images/train/a.png",
        "images/val/a.png",
        "images/train/b.png",
    )
    try:
        sources = _sources(dataset_tmp)

        def record(filename, category):
            return {
                "filename": filename,
                "height": 60,
                "width": 100,
                "detection": {
                    "instances": [
                        {"bbox": [1, 2, 10, 20], "category": category}
                    ]
                },
            }

        array_file = _write_json(
            sources / "od_array.json",
            [
                record("train/a.png", "dog"),
                record("val/a.png", "cat"),
                record("missing.png", "dog"),
            ],
        )
        result = import_odvg(repository, root, str(array_file))

        train_a = str(root / "images/train/a.png")
        val_a = str(root / "images/val/a.png")
        train_b = str(root / "images/train/b.png")
        # Target order is rel_path order; the same basename in two folders is
        # disambiguated by the source path suffix.
        assert result.written == [(train_a, 1), (val_a, 1)]
        assert result.unmatched == ["missing.png"]
        assert result.no_annotation == [train_b]
        assert [
            shape["label"]
            for shape in _annotation(
                repository, "images/train/a.png"
            ).shapes
        ] == ["dog"]
        assert [
            shape["label"]
            for shape in _annotation(repository, "images/val/a.png").shapes
        ] == ["cat"]

        single_file = _write_json(
            sources / "od_single.json",
            record("images/train/b.png", "dog"),
        )
        result = import_odvg(repository, root, str(single_file))
        assert result.written == [(train_b, 1)]
        assert isinstance(result, FormatImportResult)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_odvg_bad_file_is_reported_without_writes(dataset_tmp):
    repository, database, root = _prepare(dataset_tmp, "images/a.png")
    try:
        sources = _sources(dataset_tmp)
        broken = _write_text(sources / "broken.jsonl", "{not-json\n")
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_odvg(repository, root, str(broken))

        assert [key for key, _reason in result.failed] == [str(broken)]
        assert "cannot read ODVG file" in result.failed[0][1]
        assert result.written == []
        assert result.unmatched == []
        assert result.no_annotation == []
        assert _annotation(repository, "images/a.png").shapes == []
        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# PPOCR
# ---------------------------------------------------------------------------


def _ppocr_line(image_name, annotations):
    return f"{image_name}\t{json.dumps(annotations, ensure_ascii=False)}\n"


@pytest.mark.parametrize("mode", ["rec", "kie"])
def test_import_ppocr_rec_and_kie(dataset_tmp, mode):
    repository, database, root = _prepare(
        dataset_tmp,
        "images/a.png",
        "images/b.png",
        "images/c.png",
    )
    try:
        sources = _sources(dataset_tmp)
        label_file = _write_text(
            sources / "Label.txt",
            _ppocr_line(
                "a.png",
                [
                    {
                        "transcription": "hello",
                        "points": [
                            [20, 20],
                            [200, 20],
                            [200, 60],
                            [20, 60],
                        ],
                        "label": "text",
                        "id": 7,
                        "linking": [[7, 8]],
                        "difficult": False,
                    },
                    {
                        "transcription": "world",
                        "points": [
                            [10, 10],
                            [60, 10],
                            [70, 35],
                            [20, 40],
                            [10, 30],
                        ],
                        "label": "text",
                        "id": 8,
                        "linking": [],
                        "difficult": True,
                    },
                ],
            )
            + _ppocr_line(
                "b.png",
                [
                    {
                        "transcription": "only",
                        "points": [[1, 1], [50, 1], [50, 20], [1, 20]],
                        "id": 1,
                    }
                ],
            )
            + _ppocr_line(
                "ghost.png",
                [
                    {
                        "transcription": "ghost",
                        "points": [[0, 0], [1, 0], [1, 1]],
                        "id": 0,
                    }
                ],
            )
            + "malformed line without tab\n",
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_ppocr(repository, root, str(label_file), mode)

        a_path = str(root / "images/a.png")
        b_path = str(root / "images/b.png")
        assert result.written == [(a_path, 2), (b_path, 1)]
        assert result.object_count == 3
        assert result.unmatched == ["ghost.png"]
        assert result.no_annotation == [str(root / "images/c.png")]
        assert [key for key, _reason in result.failed] == ["Label.txt:4"]
        assert "expected" in result.failed[0][1]

        annotation = _annotation(repository, "images/a.png")
        hello, world = annotation.shapes
        assert hello["shape_type"] == "rectangle"
        assert hello["label"] == "text"
        assert hello["description"] == "hello"
        assert hello["group_id"] == 7
        assert hello["kie_linking"] == [[7, 8]]
        assert world["shape_type"] == "polygon"
        assert world["description"] == "world"
        assert world["group_id"] == 8
        assert world["kie_linking"] == []
        assert world["difficult"] is True

        b_annotation = _annotation(repository, "images/b.png")
        assert [shape["label"] for shape in b_annotation.shapes] == ["text"]
        assert b_annotation.shapes[0]["description"] == "only"
        assert b_annotation.shapes[0]["group_id"] == 1
        assert b_annotation.shapes[0]["kie_linking"] == []
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["text"]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_ppocr_bad_entry_marks_target_failed(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp, "images/a.png", "images/b.png"
    )
    try:
        sources = _sources(dataset_tmp)
        label_file = _write_text(
            sources / "Label.txt",
            _ppocr_line(
                "a.png",
                [
                    {
                        "transcription": "ok",
                        "points": [[0, 0], [10, 0], [10, 5], [0, 5]],
                        "id": 0,
                    }
                ],
            )
            + "b.png\t{not-json\n",
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_ppocr(repository, root, str(label_file), "rec")

        a_path = str(root / "images/a.png")
        b_path = str(root / "images/b.png")
        assert result.written == [(a_path, 1)]
        assert result.object_count == 1
        assert result.no_annotation == []
        assert [key for key, _reason in result.failed] == [b_path]
        assert "could not be converted" in result.failed[0][1]
        assert _annotation(repository, "images/b.png").shapes == []

        _assert_clean(root, sources, dataset_before, source_before)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# VLM-R1 OVD
# ---------------------------------------------------------------------------


def test_import_vlm_r1_maps_jsonl_and_reports(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        "images/a.png",
        "images/b.png",
        "images/c.png",
    )
    try:
        sources = _sources(dataset_tmp)

        def row(image, value):
            return (
                json.dumps(
                    {
                        "image": image,
                        "conversations": [
                            {"from": "human", "value": "detect"},
                            {"from": "gpt", "value": value},
                        ],
                    }
                )
                + "\n"
            )

        input_file = _write_text(
            sources / "vlm.jsonl",
            row(
                "dataset/a.png",
                '<answer>[{"bbox_2d": [10, 5, 40, 20], "label": "dog"}]'
                "</answer>",
            )
            + row("dataset/b.png", "None")
            + row("dataset/ghost.png", "<answer>[]</answer>")
            + "{not-json\n"
            + json.dumps({"image": "dataset/c.png"})
            + "\n",
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_vlm_r1(repository, root, str(input_file))

        a_path = str(root / "images/a.png")
        b_path = str(root / "images/b.png")
        assert result.written == [(a_path, 1), (b_path, 0)]
        assert result.object_count == 1
        assert result.unmatched == ["dataset/ghost.png"]
        assert result.no_annotation == [str(root / "images/c.png")]
        assert [key for key, _reason in result.failed] == [
            "vlm.jsonl:4",
            "vlm.jsonl:5",
        ]

        annotation = _annotation(repository, "images/a.png")
        shape = annotation.shapes[0]
        assert shape["label"] == "dog"
        assert shape["shape_type"] == "rectangle"
        assert shape["points"] == [
            [10.0, 5.0],
            [40.0, 5.0],
            [40.0, 20.0],
            [10.0, 20.0],
        ]
        assert _annotation(repository, "images/b.png").shapes == []
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["dog"]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# COCO
# ---------------------------------------------------------------------------


def test_import_coco_rectangle_maps_sources_and_reports(dataset_tmp):
    repository, database, root = _prepare(
        dataset_tmp,
        "images/a.png",
        "images/b.png",
        "images/c.png",
    )
    try:
        sources = _sources(dataset_tmp)
        input_file = _write_json(
            sources / "coco.json",
            {
                "images": [
                    {
                        "id": 1,
                        "file_name": "images/a.png",
                        "width": 100,
                        "height": 60,
                    },
                    {
                        "id": 2,
                        "file_name": "b.png",
                        "width": 100,
                        "height": 60,
                    },
                    {
                        "id": 3,
                        "file_name": "ghost.png",
                        "width": 100,
                        "height": 60,
                    },
                ],
                "categories": [
                    {"id": 1, "name": "dog"},
                    {"id": 2, "name": "cat"},
                ],
                "annotations": [
                    {
                        "id": 1,
                        "image_id": 1,
                        "category_id": 1,
                        "bbox": [10, 5, 40, 20],
                        "segmentation": [],
                        "area": 800,
                        "iscrowd": 0,
                    },
                    {
                        "id": 2,
                        "image_id": 1,
                        "category_id": 2,
                        "bbox": [1, 2, 3, 4],
                        "segmentation": [],
                        "area": 12,
                        "iscrowd": 0,
                        "ignore": 1,
                    },
                ],
            },
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_coco(repository, root, str(input_file), "rectangle")

        a_path = str(root / "images/a.png")
        b_path = str(root / "images/b.png")
        assert result.written == [(a_path, 2), (b_path, 0)]
        assert result.object_count == 2
        assert result.unmatched == ["ghost.png"]
        assert result.no_annotation == [str(root / "images/c.png")]
        assert result.failed == []

        annotation = _annotation(repository, "images/a.png")
        dog, cat = annotation.shapes
        assert [shape["label"] for shape in annotation.shapes] == [
            "dog",
            "cat",
        ]
        assert dog["shape_type"] == "rectangle"
        assert dog["points"] == [
            [10.0, 5.0],
            [50.0, 5.0],
            [50.0, 25.0],
            [10.0, 25.0],
        ]
        # COCO "ignore" maps to difficult; the target path comes from the
        # source ``images[].file_name``.
        assert cat["difficult"] is True
        assert _annotation(repository, "images/b.png").shapes == []
        assert [
            category["name"] for category in repository.list_categories()
        ] == ["dog", "cat"]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_coco_polygon_groups(dataset_tmp):
    repository, database, root = _prepare(dataset_tmp, "images/a.png")
    try:
        sources = _sources(dataset_tmp)
        input_file = _write_json(
            sources / "coco_poly.json",
            {
                "images": [
                    {
                        "id": 1,
                        "file_name": "a.png",
                        "width": 100,
                        "height": 60,
                    }
                ],
                "categories": [{"id": 1, "name": "dog"}],
                "annotations": [
                    {
                        "id": 1,
                        "image_id": 1,
                        "category_id": 1,
                        "bbox": [10, 5, 40, 20],
                        "segmentation": [
                            [10, 5, 50, 5, 50, 25, 10, 25],
                            [1, 1, 5, 1, 5, 5, 1, 5],
                        ],
                        "area": 800,
                        "iscrowd": 0,
                    }
                ],
            },
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_coco(repository, root, str(input_file), "polygon")

        assert result.written == [(str(root / "images/a.png"), 2)]
        assert result.object_count == 2
        annotation = _annotation(repository, "images/a.png")
        assert [shape["shape_type"] for shape in annotation.shapes] == [
            "polygon",
            "polygon",
        ]
        assert [shape["group_id"] for shape in annotation.shapes] == [1, 1]
        assert all(shape["label"] == "dog" for shape in annotation.shapes)
        assert annotation.shapes[0]["points"] == [
            [10.0, 5.0],
            [50.0, 5.0],
            [50.0, 25.0],
            [10.0, 25.0],
        ]

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_coco_rle_keeps_holes_and_groups_components(dataset_tmp):
    pytest.importorskip("pycocotools")
    repository, database, root = _prepare(
        dataset_tmp, ("images/a.png", 20, 20)
    )
    try:
        sources = _sources(dataset_tmp)
        mask = np.zeros((20, 20), dtype=np.uint8)
        mask[1:9, 1:9] = 1
        mask[3:6, 3:6] = 0
        mask[11:19, 11:19] = 1
        mask[13:16, 13:16] = 0
        input_file = _write_json(
            sources / "coco_rle.json",
            {
                "images": [
                    {
                        "id": 1,
                        "file_name": "a.png",
                        "width": 20,
                        "height": 20,
                    }
                ],
                "categories": [{"id": 1, "name": "road"}],
                "annotations": [
                    {
                        "id": 1,
                        "image_id": 1,
                        "category_id": 1,
                        "segmentation": _uncompressed_rle(mask),
                        "bbox": [1, 1, 18, 18],
                        "area": 110,
                        "iscrowd": 1,
                    }
                ],
            },
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_coco(repository, root, str(input_file), "polygon")

        assert result.written == [(str(root / "images/a.png"), 2)]
        assert result.object_count == 2
        assert result.failed == []
        annotation = _annotation(repository, "images/a.png")
        shapes = annotation.shapes
        assert len(shapes) == 2
        assert [shape["group_id"] for shape in shapes] == [1, 1]
        assert all(shape["label"] == "road" for shape in shapes)
        assert all(len(shape["holes"]) == 1 for shape in shapes)

        restored = np.zeros_like(mask)
        for shape in shapes:
            cv2.fillPoly(
                restored, [np.array(shape["points"], dtype=np.int32)], 1
            )
            for hole in shape["holes"]:
                cv2.fillPoly(
                    restored, [np.array(hole, dtype=np.int32)], 0
                )
        np.testing.assert_array_equal(mask, restored)

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_import_coco_pose_shapes(dataset_tmp):
    repository, database, root = _prepare(dataset_tmp, "images/p.png")
    try:
        sources = _sources(dataset_tmp)
        input_file = _write_json(
            sources / "coco_pose.json",
            {
                "images": [
                    {
                        "id": 1,
                        "file_name": "p.png",
                        "width": 100,
                        "height": 60,
                    }
                ],
                "categories": [
                    {
                        "id": 1,
                        "name": "person",
                        "keypoints": ["nose", "left_eye"],
                    }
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
                        "keypoints": [20, 15, 2, 28, 12, 1],
                        "num_keypoints": 2,
                    }
                ],
            },
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_coco(repository, root, str(input_file), "pose")

        assert result.written == [(str(root / "images/p.png"), 3)]
        assert result.object_count == 3
        annotation = _annotation(repository, "images/p.png")
        assert [shape["shape_type"] for shape in annotation.shapes] == [
            "rectangle",
            "point",
            "point",
        ]
        assert [shape["label"] for shape in annotation.shapes] == [
            "person",
            "nose",
            "left_eye",
        ]
        assert [shape["group_id"] for shape in annotation.shapes] == [0, 0, 0]
        assert annotation.shapes[1]["points"] == [[20.0, 15.0]]
        assert annotation.shapes[2]["points"] == [[28.0, 12.0]]
        # keypoint visibility flag 1 (occluded) maps to difficult.
        assert annotation.shapes[1]["difficult"] is False
        assert annotation.shapes[2]["difficult"] is True

        _assert_clean(root, sources, dataset_before, source_before)
    finally:
        database.close()


def test_import_coco_bad_files_are_reported_not_raised(dataset_tmp):
    repository, database, root = _prepare(dataset_tmp, "images/a.png")
    try:
        sources = _sources(dataset_tmp)
        broken = _write_text(sources / "broken.json", "{not-json")
        # Valid JSON but an annotation points at an unknown category: the
        # converter raises, the service reports one file-level failure and
        # writes nothing.
        unknown = _write_json(
            sources / "unknown.json",
            {
                "images": [
                    {
                        "id": 1,
                        "file_name": "a.png",
                        "width": 100,
                        "height": 60,
                    }
                ],
                "categories": [{"id": 1, "name": "dog"}],
                "annotations": [
                    {
                        "id": 1,
                        "image_id": 1,
                        "category_id": 99,
                        "bbox": [0, 0, 1, 1],
                        "segmentation": [],
                        "area": 1,
                        "iscrowd": 0,
                    }
                ],
            },
        )
        dataset_before = _file_bytes(root)
        source_before = _file_bytes(sources)

        result = import_coco(repository, root, str(broken), "rectangle")

        assert [key for key, _reason in result.failed] == [str(broken)]
        assert "cannot read COCO file" in result.failed[0][1]
        assert result.written == []
        assert result.unmatched == []
        assert result.no_annotation == []

        result = import_coco(repository, root, str(unknown), "rectangle")
        assert [key for key, _reason in result.failed] == [str(unknown)]
        assert result.written == []
        assert result.no_annotation == []
        assert _annotation(repository, "images/a.png").shapes == []

        _assert_clean(root, sources, dataset_before, source_before)
        _assert_no_control_tables(database)
    finally:
        database.close()


# ---------------------------------------------------------------------------
# Cross-cutting contract
# ---------------------------------------------------------------------------


def test_importers_reject_unknown_modes(dataset_tmp):
    repository, database, root = _prepare(dataset_tmp, "images/a.png")
    try:
        with pytest.raises(ValueError):
            import_voc(repository, root, str(dataset_tmp), "hbb")
        with pytest.raises(ValueError):
            import_coco(
                repository, root, str(dataset_tmp / "x.json"), "det"
            )
        with pytest.raises(ValueError):
            import_ppocr(
                repository, root, str(dataset_tmp / "x.txt"), "det"
            )
        _assert_no_control_tables(database)
    finally:
        database.close()


def test_format_import_module_is_qt_free():
    source = Path(format_import.__file__).read_text(encoding="utf-8")
    assert "PyQt6" not in source
    assert "PySide6" not in source
    assert "anylabeling.views" not in source
