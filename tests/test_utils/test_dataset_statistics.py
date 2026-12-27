"""Tests for the dataset statistics aggregation helpers.

T29 Batch 3a removed the JSON sidecar aggregation (``collect_entries`` /
``image_label_file``): the statistics rows come from
``DatasetRepository.statistics_rows()`` and are wrapped in
:class:`FileStatisticsEntry` by the right sidebar before they reach
:func:`build_class_split_table`.  The aggregation module never opens an
annotation file; these tests build entries by hand or from a real temporary
dataset database.
"""

from pathlib import Path

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.utils import dataset_statistics
from anylabeling.views.labeling.utils.dataset_statistics import (
    COLUMN_COUNT,
    COLUMN_HEADERS,
    COLUMN_SPLITS,
    COLUMN_TOTAL,
    OBJECTLESS_ROW_LABEL,
    ROW_KIND_CLASS,
    ROW_KIND_OBJECTLESS,
    ROW_KIND_TOTAL,
    SPLIT_INDEX_TOTAL,
    SPLIT_NONE,
    SPLIT_ORDER,
    SPLIT_TEST,
    SPLIT_TRAIN,
    SPLIT_VAL,
    STATISTICS_TAB_TITLE,
    TOTAL_COLUMN_HEADER,
    TOTAL_ROW_LABEL,
    ClassSplitTable,
    FileStatisticsEntry,
    StatisticsFilter,
    build_class_split_table,
    filter_for_cell,
    normalize_split,
)


def _make_entries():
    """Small hand-built dataset: two classes, objectless and invalid split."""
    return [
        FileStatisticsEntry("a.jpg", SPLIT_TRAIN, ("person", "car"), True),
        FileStatisticsEntry("b.jpg", SPLIT_VAL, ("person",), True),
        FileStatisticsEntry("c.jpg", SPLIT_TEST, (), True),
        FileStatisticsEntry("d.jpg", SPLIT_NONE, (), False),
        FileStatisticsEntry("e.jpg", "bogus", ("car", "car"), True),
    ]


def _rectangle(label, shape_id):
    return {
        "label": label,
        "score": None,
        "points": [[1.0, 2.0], [9.0, 2.0], [9.0, 8.0], [1.0, 8.0]],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def _entries_from_repository(repository):
    """Mirror ``right_sidebar._refresh_statistics`` (DB rows -> entries)."""
    return [
        FileStatisticsEntry(
            path=row["path"],
            split=row["split"],
            labels=tuple(row["labels"]),
        )
        for row in repository.statistics_rows()
    ]


# -- module constants -----------------------------------------------------
def test_display_constants_match_the_specification():
    assert SPLIT_ORDER == (SPLIT_TRAIN, SPLIT_VAL, SPLIT_TEST, SPLIT_NONE)
    # tr() sources are English; zh/ja/ko are provided by the .ts files.
    assert COLUMN_HEADERS == (
        "Class",
        "Train",
        "Val",
        "Test",
        "Unassigned",
        "Total",
    )
    assert COLUMN_COUNT == 6
    assert COLUMN_SPLITS == (1, 2, 3, 4)
    assert COLUMN_TOTAL == 5
    assert SPLIT_INDEX_TOTAL == 4
    assert TOTAL_COLUMN_HEADER == "Total"
    assert OBJECTLESS_ROW_LABEL == "(No objects)"
    assert TOTAL_ROW_LABEL == "Total"
    assert STATISTICS_TAB_TITLE == "Statistics"


def test_normalize_split():
    assert normalize_split("train") == SPLIT_TRAIN
    assert normalize_split(SPLIT_VAL) == SPLIT_VAL
    assert normalize_split("bogus") == SPLIT_NONE
    assert normalize_split(None) == SPLIT_NONE
    assert normalize_split(3) == SPLIT_NONE


# -- database source ------------------------------------------------------
def test_build_class_split_table_from_database_statistics_rows(tmp_path):
    """The statistics page is fed by ``repository.statistics_rows()``."""
    database = DatasetDatabase.create(
        tmp_path / "xanylabeling.db", name="statistics"
    )
    try:
        repository = DatasetRepository(database)
        train_id = repository.add_image("images/a.png", split=SPLIT_TRAIN)
        repository.save_annotation(
            train_id,
            ImageAnnotation(shapes=[_rectangle("person", "s1")]),
        )
        test_id = repository.add_image("images/b.png", split=SPLIT_TEST)
        repository.save_annotation(
            test_id,
            ImageAnnotation(shapes=[_rectangle("car", "s2")]),
        )
        # No annotation at all: the row is still emitted with no labels.
        repository.add_image("images/c.png")
        val_id = repository.add_image("images/d.png", split=SPLIT_VAL)
        repository.save_annotation(
            val_id,
            ImageAnnotation(
                shapes=[
                    _rectangle("person", "s3"),
                    _rectangle("car", "s4"),
                ]
            ),
        )

        rows = repository.statistics_rows()
        entries = _entries_from_repository(repository)
    finally:
        database.close()

    assert rows == [
        {"path": "images/a.png", "split": SPLIT_TRAIN, "labels": ["person"]},
        {"path": "images/b.png", "split": SPLIT_TEST, "labels": ["car"]},
        {"path": "images/c.png", "split": SPLIT_NONE, "labels": []},
        {
            "path": "images/d.png",
            "split": SPLIT_VAL,
            "labels": ["person", "car"],
        },
    ]
    assert [entry.path for entry in entries] == [
        "images/a.png",
        "images/b.png",
        "images/c.png",
        "images/d.png",
    ]

    table = build_class_split_table(entries)

    assert table.classes == ("car", "person")
    assert table.count_for("car", SPLIT_VAL) == 1
    assert table.count_for("car", SPLIT_TEST) == 1
    assert table.count_for("person", SPLIT_TRAIN) == 1
    assert table.count_for("person", SPLIT_VAL) == 1
    assert table.objectless_for(SPLIT_NONE) == 1
    assert table.objectless_total == 1
    assert table.split_totals == {
        SPLIT_TRAIN: 1,
        SPLIT_VAL: 1,
        SPLIT_TEST: 1,
        SPLIT_NONE: 1,
    }
    assert table.total == 4
    assert table.entry_count == 4
    assert table.is_empty is False


# -- build_class_split_table ---------------------------------------------
def test_build_class_split_table_counts_and_totals():
    table = build_class_split_table(_make_entries())

    assert isinstance(table, ClassSplitTable)
    assert table.classes == ("car", "person")
    assert table.splits == SPLIT_ORDER

    # A multi-label image contributes to every class row it contains.
    assert table.counts["car"] == {
        SPLIT_TRAIN: 1,
        SPLIT_VAL: 0,
        SPLIT_TEST: 0,
        SPLIT_NONE: 1,
    }
    assert table.counts["person"] == {
        SPLIT_TRAIN: 1,
        SPLIT_VAL: 1,
        SPLIT_TEST: 0,
        SPLIT_NONE: 0,
    }
    # Duplicate labels inside a hand-built entry count once.
    assert table.count_for("car", SPLIT_TRAIN) == 1
    assert table.count_for("person", SPLIT_VAL) == 1
    assert table.count_for("missing", SPLIT_TRAIN) == 0

    assert table.objectless_counts == {
        SPLIT_TRAIN: 0,
        SPLIT_VAL: 0,
        SPLIT_TEST: 1,
        SPLIT_NONE: 1,
    }
    assert table.objectless_for(SPLIT_TEST) == 1
    assert table.objectless_total == 2

    assert table.class_totals == {"car": 2, "person": 2}
    assert table.total_for_class("person") == 2

    # The totals row counts *files* per split (one image with two classes is
    # counted once), so it is NOT the sum of the class cells above it.
    assert table.split_totals == {
        SPLIT_TRAIN: 1,
        SPLIT_VAL: 1,
        SPLIT_TEST: 1,
        SPLIT_NONE: 2,
    }
    assert table.total_for_split(SPLIT_TRAIN) == 1
    assert table.total == 5
    assert table.total == table.entry_count
    assert table.entry_count == 5
    assert table.is_empty is False


def test_split_totals_count_files_not_class_cells():
    """A multi-label image must be counted once in the totals row."""
    entries = [
        FileStatisticsEntry(
            "overlap.jpg", SPLIT_NONE, ("1234", "all_defect"), True
        ),
        FileStatisticsEntry("defect.jpg", SPLIT_NONE, ("all_defect",), True),
        FileStatisticsEntry("train.jpg", SPLIT_TRAIN, ("1234",), True),
    ]

    table = build_class_split_table(entries)

    # Class cells duplicate the multi-label image: 1 + 2 = 3 cells ...
    assert table.count_for("1234", SPLIT_NONE) == 1
    assert table.count_for("all_defect", SPLIT_NONE) == 2
    # ... but the totals row counts files (2), not the 3 class cells.
    assert table.split_totals[SPLIT_NONE] == 2
    assert table.split_totals[SPLIT_TRAIN] == 1
    assert table.total == 3
    # Class-row totals stay per-class image counts.
    assert table.class_totals == {"1234": 2, "all_defect": 2}
    assert table.objectless_total == 0


def test_reference_screenshot_numbers():
    """Reproduce the reference screenshot: bottom row = file counts."""
    entries = [
        FileStatisticsEntry(
            "overlap.jpg", SPLIT_NONE, ("1234", "all_defect"), True
        )
    ]
    entries += [
        FileStatisticsEntry(
            "defect-%d.jpg" % index, SPLIT_NONE, ("all_defect",), True
        )
        for index in range(1810)
    ]
    entries += [
        FileStatisticsEntry("empty-%d.jpg" % index, SPLIT_NONE, (), True)
        for index in range(5888)
    ]
    entries += [
        FileStatisticsEntry("train-%d.jpg" % index, SPLIT_TRAIN, (), True)
        for index in range(2)
    ]

    table = build_class_split_table(entries)

    # Class rows: 1234: none=1, total=1; all_defect: none=1811, total=1811.
    assert table.count_for("1234", SPLIT_NONE) == 1
    assert table.class_totals["1234"] == 1
    assert table.count_for("all_defect", SPLIT_NONE) == 1811
    assert table.class_totals["all_defect"] == 1811

    # Objectless row: train=2, none=5888, total=5890.
    assert table.objectless_for(SPLIT_TRAIN) == 2
    assert table.objectless_for(SPLIT_NONE) == 5888
    assert table.objectless_total == 5890

    # Totals row: train=2, none=7699 (files, not 1+1811+5888=7700),
    # bottom-right = 7701 total images.
    assert table.split_totals == {
        SPLIT_TRAIN: 2,
        SPLIT_VAL: 0,
        SPLIT_TEST: 0,
        SPLIT_NONE: 7699,
    }
    assert table.total == 7701
    assert table.total == table.entry_count


def test_build_class_split_table_empty_dataset():
    for empty in ([], None):
        table = build_class_split_table(empty)
        assert table.classes == ()
        assert table.counts == {}
        assert table.objectless_counts == {
            split: 0 for split in SPLIT_ORDER
        }
        assert table.class_totals == {}
        assert table.split_totals == {split: 0 for split in SPLIT_ORDER}
        assert table.objectless_total == 0
        assert table.total == 0
        assert table.entry_count == 0
        assert table.is_empty is True


# -- filter_for_cell ------------------------------------------------------
def test_filter_for_class_split_cell():
    table = build_class_split_table(_make_entries())
    person_index = table.classes.index("person")

    result = filter_for_cell(
        table,
        ROW_KIND_CLASS,
        class_index=person_index,
        split_index=1,
    )

    assert result == StatisticsFilter(label="person", split=SPLIT_VAL)


def test_filter_for_class_name_cell_ignores_split():
    table = build_class_split_table(_make_entries())
    car_index = table.classes.index("car")

    result = filter_for_cell(
        table, ROW_KIND_CLASS, class_index=car_index, split_index=None
    )

    assert result == StatisticsFilter(label="car", split=None)


def test_filter_for_objectless_cells():
    table = build_class_split_table(_make_entries())

    assert filter_for_cell(
        table, ROW_KIND_OBJECTLESS, split_index=0
    ) == StatisticsFilter(label=None, split=SPLIT_TRAIN, objectless=True)
    assert filter_for_cell(
        table, ROW_KIND_OBJECTLESS, split_index=None
    ) == StatisticsFilter(label=None, split=None, objectless=True)


def test_totals_row_and_column_are_clickable():
    table = build_class_split_table(_make_entries())

    # Totals row: per-split filter; the row label and the bottom-right cell
    # clear every filter.
    assert filter_for_cell(
        table, ROW_KIND_TOTAL, class_index=0, split_index=1
    ) == StatisticsFilter(split=SPLIT_VAL)
    assert filter_for_cell(
        table, ROW_KIND_TOTAL, class_index=0, split_index=SPLIT_INDEX_TOTAL
    ) == StatisticsFilter(all_images=True)
    assert filter_for_cell(
        table, ROW_KIND_TOTAL, class_index=0, split_index=None
    ) == StatisticsFilter(all_images=True)

    # Totals column: a class row filters by class only, the objectless row by
    # objectless only.
    assert filter_for_cell(
        table,
        ROW_KIND_CLASS,
        class_index=0,
        split_index=SPLIT_INDEX_TOTAL,
    ) == StatisticsFilter(label="car", split=None)
    assert filter_for_cell(
        table,
        ROW_KIND_OBJECTLESS,
        split_index=SPLIT_INDEX_TOTAL,
    ) == StatisticsFilter(label=None, split=None, objectless=True)


def test_filter_for_invalid_arguments_returns_none():
    table = build_class_split_table(_make_entries())

    assert filter_for_cell(None, ROW_KIND_CLASS) is None
    assert (
        filter_for_cell(table, ROW_KIND_CLASS, class_index=99, split_index=0)
        is None
    )
    assert (
        filter_for_cell(table, ROW_KIND_CLASS, class_index=0, split_index=99)
        is None
    )
    assert filter_for_cell(table, "unknown", class_index=0) is None


# -- T29 Batch 3a boundaries ---------------------------------------------
def test_module_has_no_qt_dependency():
    """The aggregation module must stay importable without Qt."""
    source = Path(dataset_statistics.__file__).read_text(encoding="utf-8")

    assert "PyQt" not in source


def test_json_sidecar_collection_helpers_are_removed():
    """T29 Batch 3a removed the JSON scan; only DB/entry aggregation remains."""
    for name in (
        "collect_entries",
        "image_label_file",
        "labels_from_annotation",
        "_load_annotation",
        "_to_text",
    ):
        assert not hasattr(dataset_statistics, name), name
    source = Path(dataset_statistics.__file__).read_text(encoding="utf-8")
    assert "import json" not in source
    assert "open(" not in source
