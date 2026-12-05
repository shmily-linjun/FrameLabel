"""Tests for the Qt-free helpers of the shared chart widgets (fork.73).

The widgets themselves are covered through the dialog / dataset-center tests:
creating bare ``QWidget`` instances in a dedicated pytest module crashes this
environment at teardown (see ``CODE_STRUCTURE_REPORT.md`` §13.1).
"""

from anylabeling.views.common.charts import (
    HEAT_COLORS,
    SPLIT_COLORS,
    _epoch_label,
    bar_segments,
    donut_angles,
    heat_color,
    row_height,
)


def test_bar_segments_splits_a_stacked_bar():
    segments = bar_segments([5, 2, 1], maximum=8, width=80)

    assert len(segments) == 3
    assert segments[0] == (0, 50.0)
    assert segments[1] == (50.0, 20.0)
    assert segments[2] == (70.0, 10.0)


def test_bar_segments_drops_zero_and_handles_edge_cases():
    assert bar_segments([0, 0], 5, 100) == []
    assert bar_segments([1], 0, 100) == []
    assert bar_segments([1], 1, 0) == []
    segments = bar_segments([3, 0, 1], maximum=4, width=40)
    assert len(segments) == 2
    assert segments[0] == (0, 30.0)
    assert segments[1] == (30.0, 10.0)


def test_row_height_grows_with_the_row_count():
    assert row_height(0) == 0
    assert row_height(1) == 22
    assert row_height(3) > row_height(2)


def test_heat_color_maps_values_to_the_palette():
    assert heat_color(0, 10).name() == HEAT_COLORS[0].lower()
    assert heat_color(10, 10).name() == HEAT_COLORS[-1].lower()
    assert heat_color(5, 10).name() in [
        color.lower() for color in HEAT_COLORS
    ]


def test_split_palette_covers_the_four_splits():
    assert len(SPLIT_COLORS) >= 4
    assert len(set(SPLIT_COLORS)) == len(SPLIT_COLORS)

def test_donut_angles_cover_the_ring_clockwise_from_the_top():
    angles = donut_angles([2, 1, 1])

    assert len(angles) == 3
    assert angles[0] == (90.0, 180.0)
    assert angles[1] == (270.0, 90.0)
    assert angles[2] == (180.0, 90.0)
    assert abs(sum(span for _start, span in angles) - 360.0) < 1e-6


def test_donut_angles_handle_empty_and_zero_totals():
    assert donut_angles([0, 0]) == [(90.0, 0.0), (90.0, 0.0)]
    angles = donut_angles([3, 0, 1])
    assert angles[1] == (180.0, 0.0)
    assert angles[0][1] + angles[2][1] == 360.0


def test_epoch_labels_are_integers_for_whole_epochs():
    assert _epoch_label(10.0) == "10"
    assert _epoch_label(10.5) == "10.5"
    assert _epoch_label(0.0) == "0"
