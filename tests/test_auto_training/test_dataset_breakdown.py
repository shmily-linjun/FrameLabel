"""Tests for the split × class / split × tag matrix (fork.68)."""

from types import SimpleNamespace

from anylabeling.services.auto_training.ultralytics.dataset_breakdown import (
    SPLITS,
    BreakdownRow,
    build_matrix,
    column_totals,
    rows_from_category_split,
    rows_from_snapshot,
    rows_from_tag_split,
)


def category(name, images, objects):
    return SimpleNamespace(
        name=name, split_images=images, split_objects=objects
    )


def test_rows_from_snapshot_copies_both_counters():
    snapshot = SimpleNamespace(
        categories=(
            category("bolt", {"train": 2, "val": 1}, {"train": 5, "val": 2}),
            category("nut", {"train": 1}, {"train": 3}),
        )
    )

    rows = rows_from_snapshot(snapshot)

    assert [row.name for row in rows] == ["bolt", "nut"]
    assert rows[0].images == {"train": 2, "val": 1}
    assert rows[0].objects == {"train": 5, "val": 2}
    assert rows[0].value("val") == 2
    assert rows[0].total() == 7
    assert rows[1].value("val") == 0


def test_rows_from_category_split_keeps_declared_zero_object_classes():
    rows = rows_from_category_split(
        [
            {"name": "bolt", "split": "train", "image_count": 1,
             "object_count": 2},
            {"name": "bolt", "split": "val", "image_count": 1,
             "object_count": 1},
        ],
        extra_names=["bolt", "new_class"],
    )

    assert [row.name for row in rows] == ["bolt", "new_class"]
    assert rows[0].value("train") == 2
    assert rows[0].value("val") == 1
    assert rows[1].total() == 0


def test_rows_from_tag_split_counts_images_only():
    rows = rows_from_tag_split(
        [
            {"tag": "blur", "split": "train", "image_count": 3},
            {"tag": "blur", "split": "val", "image_count": 1},
            {"tag": "defect", "split": "test", "image_count": 2},
        ]
    )

    assert [row.name for row in rows] == ["blur", "defect"]
    assert rows[0].images == {"train": 3, "val": 1}
    assert rows[0].value("train", "images") == 3
    assert rows[0].value("train", "objects") == 0


def test_column_totals_sum_every_split():
    rows = [
        BreakdownRow("a", {"train": 2, "val": 1}, {"train": 4, "val": 2}),
        BreakdownRow("b", {"train": 1}, {"train": 1}),
    ]

    assert column_totals(rows, "objects") == {
        "train": 5,
        "val": 2,
        "test": 0,
        "none": 0,
    }
    # share uses the image base
    assert column_totals(rows, "share") == {
        "train": 3,
        "val": 1,
        "test": 0,
        "none": 0,
    }


def test_build_matrix_objects_and_images():
    rows = [
        BreakdownRow("bolt", {"train": 2, "val": 1}, {"train": 5, "val": 2}),
        BreakdownRow("nut", {"train": 1}, {"train": 3}),
    ]

    objects = build_matrix(rows, "objects")
    assert objects[0][:3] == ("bolt", ["5", "2", "0", "0"], "7")
    assert objects[1][:3] == ("nut", ["3", "0", "0", "0"], "3")

    images = build_matrix(rows, "images")
    assert images[0][:3] == ("bolt", ["2", "1", "0", "0"], "3")


def test_build_matrix_share_is_inside_each_split():
    rows = [
        BreakdownRow("bolt", {"train": 3, "val": 1}, {}),
        BreakdownRow("nut", {"train": 1}, {}),
    ]

    matrix = build_matrix(rows, "share")

    assert matrix[0][1] == ["75.0%", "100.0%", "-", "-"]
    assert matrix[0][2] == "80.0%"
    assert matrix[1][1] == ["25.0%", "0.0%", "-", "-"]
    assert matrix[1][2] == "20.0%"


def test_build_matrix_share_handles_an_empty_dataset():
    matrix = build_matrix([BreakdownRow("bolt")], "share")

    assert matrix[0][1] == ["-", "-", "-", "-"]
    assert matrix[0][2] == "-"


def test_warnings_flag_missing_splits_and_train_heavy_lists():
    healthy = BreakdownRow(
        "ok",
        {"train": 5, "val": 2, "test": 1},
        {"train": 5, "val": 2, "test": 1},
    )
    assert build_matrix([healthy])[0][3] == ()

    unbalanced = BreakdownRow(
        "unbalanced", {"train": 19, "val": 0}, {"train": 19}
    )
    assert build_matrix([unbalanced])[0][3] == (
        ("missing_split", "val"),
        ("missing_split", "test"),
        ("train_heavy", 1.0),
    )

    empty = BreakdownRow("empty")
    assert build_matrix([empty])[0][3] == ()


def test_build_matrix_accepts_an_unknown_metric():
    rows = [BreakdownRow("bolt", {"train": 2}, {"train": 3})]

    assert build_matrix(rows, "bogus")[0][1] == ["3", "0", "0", "0"]


def test_split_order_is_stable():
    assert SPLITS == ("train", "val", "test", "none")
