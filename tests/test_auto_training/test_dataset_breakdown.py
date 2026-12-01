"""Tests for the split × class / tag matrix engine (fork.68, fork.70)."""

from types import SimpleNamespace

from anylabeling.services.auto_training.ultralytics.dataset_breakdown import (
    ROW_OBJECTLESS,
    SPLITS,
    BreakdownRow,
    class_split_grid,
    class_tag_grid,
    column_totals,
    objectless_row,
    rows_from_category_split,
    rows_from_snapshot,
    rows_from_tag_split,
    tag_split_grid,
)


def category(name, images, objects):
    return SimpleNamespace(
        name=name, split_images=images, split_objects=objects
    )


def split_row(name, images, labeled, objects):
    return SimpleNamespace(
        split=name, images=images, labeled_images=labeled, objects=objects
    )


TOTALS = {
    "train": {"images": 10, "objects": 20},
    "val": {"images": 4, "objects": 5},
    "test": {"images": 2, "objects": 2},
    "none": {"images": 0, "objects": 0},
}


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


def test_objectless_row_is_the_background_per_split():
    snapshot = SimpleNamespace(
        splits=(
            split_row("train", 10, 8, 20),
            split_row("val", 4, 4, 5),
            split_row("test", 2, 1, 2),
        )
    )

    row = objectless_row(snapshot, "(No objects)")

    assert row is not None
    assert row.name == "(No objects)"
    assert row.kind == ROW_OBJECTLESS
    assert row.images == {"train": 2, "test": 1}
    assert row.total("images") == 3


def test_objectless_row_is_none_without_background():
    snapshot = SimpleNamespace(
        splits=(split_row("train", 3, 3, 5),)
    )
    assert objectless_row(snapshot, "(No objects)") is None


def test_rows_from_category_split_keeps_zero_object_classes():
    rows = rows_from_category_split(
        [
            {"name": "bolt", "split": "train", "image_count": 1,
             "object_count": 2},
        ],
        extra_names=["bolt", "new_class"],
    )

    assert [row.name for row in rows] == ["bolt", "new_class"]
    assert rows[0].value("train") == 2
    assert rows[1].total() == 0


def test_rows_from_tag_split_counts_images_only():
    rows = rows_from_tag_split(
        [
            {"tag": "blur", "split": "train", "image_count": 3},
            {"tag": "blur", "split": "val", "image_count": 1},
        ]
    )

    assert rows[0].images == {"train": 3, "val": 1}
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
    assert column_totals(rows, "share_row") == {
        "train": 3,
        "val": 1,
        "test": 0,
        "none": 0,
    }


def test_class_split_grid_objects_and_images_use_real_totals():
    rows = [
        BreakdownRow("bolt", {"train": 2, "val": 1}, {"train": 5, "val": 2}),
    ]

    objects = class_split_grid(rows, TOTALS, "objects", total_label="Total")
    assert objects.headers == SPLITS
    assert objects.rows[0][:2] == ("bolt", ("5", "2", "0", "0"))
    assert objects.rows[0][2] == "7"
    # the totals row is the real total of each split, not the row sum
    assert objects.footer == ("Total", ("20", "5", "2", "0", "27", ""))

    images = class_split_grid(rows, TOTALS, "images", total_label="Total")
    assert images.rows[0][:2] == ("bolt", ("2", "1", "0", "0"))
    assert images.footer == ("Total", ("10", "4", "2", "0", "16", ""))


def test_class_split_grid_background_row_and_note():
    rows = [
        BreakdownRow("bolt", {"train": 2, "val": 1}, {"train": 5, "val": 2}),
        BreakdownRow(
            "(No objects)", {"train": 2}, kind=ROW_OBJECTLESS
        ),
    ]

    objects = class_split_grid(rows, TOTALS, "objects", total_label="Total")
    assert objects.rows[1][:2] == ("(No objects)", ("-", "-", "-", "-"))
    assert objects.rows[1][3] == ()

    images = class_split_grid(rows, TOTALS, "images", total_label="Total")
    assert images.rows[1][:2] == ("(No objects)", ("2", "0", "0", "0"))


def test_class_split_share_modes():
    rows = [
        BreakdownRow("bolt", {"train": 2, "val": 1}, {"train": 5, "val": 2}),
        BreakdownRow("nut", {"train": 8}, {"train": 15}),
    ]

    # share of the split: 2/10 and 1/4; "test" has images but no bolt
    share_col = class_split_grid(rows, TOTALS, "share_col")
    assert share_col.rows[0][1] == ("20.0%", "25.0%", "0.0%", "-")
    # the totals row shows absolute image counts in share mode
    assert share_col.footer == ("Total", ("10", "4", "2", "0", "16", ""))

    # share of the class: 2/3 and 1/3
    share_row = class_split_grid(rows, TOTALS, "share_row")
    assert share_row.rows[0][1] == ("66.7%", "33.3%", "0.0%", "0.0%")
    assert share_row.rows[0][2] == "3"


def test_class_split_warnings_skip_the_background_row():
    rows = [
        BreakdownRow("bolt", {"train": 9}, {"train": 9}),
        BreakdownRow("(No objects)", {"val": 1}, kind=ROW_OBJECTLESS),
    ]

    grid = class_split_grid(rows, TOTALS, "objects")
    assert ("missing_split", "val") in grid.rows[0][3]
    assert ("train_heavy", 1.0) in grid.rows[0][3]
    assert grid.rows[1][3] == ()


def test_tag_split_grid_has_no_totals_row():
    rows = rows_from_tag_split(
        [
            {"tag": "blur", "split": "train", "image_count": 3},
            {"tag": "blur", "split": "val", "image_count": 1},
            {"tag": "defect", "split": "train", "image_count": 2},
        ]
    )

    grid = tag_split_grid(rows, TOTALS, "images")

    assert grid.footer is None
    assert grid.rows[0][:2] == ("blur", ("3", "1", "0", "0"))
    assert grid.rows[0][2] == "4"
    # shares use the real split totals as denominator
    share_col = tag_split_grid(rows, TOTALS, "share_col")
    assert share_col.rows[0][1] == ("30.0%", "25.0%", "0.0%", "-")
    share_row = tag_split_grid(rows, TOTALS, "share_row")
    assert share_row.rows[0][1] == ("75.0%", "25.0%", "0.0%", "0.0%")


def test_class_tag_grid_counts_and_footers():
    rows = [
        {"name": "bolt", "tag": "blur", "image_count": 2},
        {"name": "bolt", "tag": "defect", "image_count": 1},
        {"name": "nut", "tag": "blur", "image_count": 1},
        {"name": "wing", "tag": "defect", "image_count": 2},
    ]
    class_images = {"bolt": 4, "nut": 2, "wing": 3}
    tag_images = {"blur": 5, "defect": 4}

    grid = class_tag_grid(
        rows, class_images, tag_images, "count", total_label="All tags"
    )

    assert grid.headers == ("blur", "defect")
    assert [row[0] for row in grid.rows] == ["bolt", "nut", "wing"]
    assert grid.rows[0][:2] == ("bolt", ("2", "1"))
    # the row total is the class image count, not the co-occurrence sum
    assert grid.rows[0][2] == "4"
    assert grid.footer == ("All tags", ("5", "4", ""))


def test_class_tag_grid_share_modes():
    rows = [
        {"name": "bolt", "tag": "blur", "image_count": 2},
        {"name": "bolt", "tag": "defect", "image_count": 1},
        {"name": "nut", "tag": "blur", "image_count": 1},
    ]
    class_images = {"bolt": 4, "nut": 2}
    tag_images = {"blur": 5, "defect": 4}

    by_class = class_tag_grid(
        rows, class_images, tag_images, "share_row"
    )
    assert by_class.rows[0][1] == ("50.0%", "25.0%")
    assert by_class.rows[1][1] == ("50.0%", "0.0%")

    by_tag = class_tag_grid(rows, class_images, tag_images, "share_col")
    assert by_tag.rows[0][1] == ("40.0%", "25.0%")


def test_class_tag_grid_background_row_and_tag_only_columns():
    rows = [{"name": "bolt", "tag": "亮场图", "image_count": 5}]
    class_images = {"bolt": 5}
    tag_images = {"亮场图": 22, "全背景": 3}
    background = {"亮场图": 15, "全背景": 3}

    grid = class_tag_grid(
        rows,
        class_images,
        tag_images,
        "count",
        total_label="All tags",
        background=background,
        background_label="(No objects)",
        tag_order=["亮场图", "全背景"],
    )

    assert grid.headers == ("亮场图", "全背景")
    assert [row[0] for row in grid.rows] == ["bolt", "(No objects)"]
    assert grid.rows[0][1] == ("5", "0")
    assert grid.rows[1][1] == ("15", "3")
    assert grid.footer == ("All tags", ("22", "3", ""))


def test_class_tag_grid_transposed():
    rows = [
        {"name": "bolt", "tag": "blur", "image_count": 2},
        {"name": "nut", "tag": "blur", "image_count": 1},
    ]
    class_images = {"bolt": 4, "nut": 2}
    tag_images = {"blur": 5}

    grid = class_tag_grid(
        rows,
        class_images,
        tag_images,
        "count",
        transpose=True,
        total_label="All classes",
    )

    assert grid.headers == ("bolt", "nut")
    assert [row[0] for row in grid.rows] == ["blur"]
    assert grid.rows[0][:2] == ("blur", ("2", "1"))
    assert grid.rows[0][2] == "5"
    assert grid.footer == ("All classes", ("4", "2", ""))
