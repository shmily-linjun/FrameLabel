"""Offscreen tests for the title-bar dataset chip (fork.56)."""

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets  # noqa: E402

from anylabeling.views.labeling.widgets.dataset_chip import (  # noqa: E402
    DatasetChip,
)


@pytest.fixture()
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _registry(entries):
    return SimpleNamespace(list=lambda: entries)


def _entry(name, root, state="active", opened=""):
    return SimpleNamespace(
        display_name=name,
        root_path=root,
        db_path=os.path.join(root, "xanylabeling.db"),
        state=state,
        uuid="uuid-" + name,
        last_opened_at=opened,
    )


def _actions(menu):
    return [action for action in menu.actions() if not action.isSeparator()]


def test_chip_without_dataset_offers_the_center(app):
    chip = DatasetChip(registry_provider=lambda: _registry([]))
    try:
        assert chip.text() == "No dataset"
        chip._rebuild_menu()
        texts = [action.text() for action in _actions(chip.menu())]
        assert "Dataset Center…" in texts
        close = next(
            action for action in _actions(chip.menu()) if action.text() == "Close dataset"
        )
        assert not close.isEnabled()
        switch = next(
            action
            for action in _actions(chip.menu())
            if action.text() == "Recent datasets"
        )
        assert not switch.isEnabled() or switch.menu() is not None
        empty = [
            action
            for action in switch.menu().actions()
            if action.text() == "No other datasets"
        ]
        assert empty and not empty[0].isEnabled()
    finally:
        chip.deleteLater()


def test_chip_shows_name_and_switches(app):
    entries = [
        _entry("Same", "C:/data/first"),
        _entry("Same", "C:/data/second"),
    ]
    chip = DatasetChip(registry_provider=lambda: _registry(entries))
    emitted = []
    chip.open_dataset_requested.connect(emitted.append)
    try:
        chip.set_dataset("Same", "C:/data/first")
        assert chip.text() == "Dataset: Same"
        assert "first" in chip.toolTip()
        chip._rebuild_menu()
        switch = next(
            action
            for action in _actions(chip.menu())
            if action.text() == "Recent datasets"
        )
        labels = [action.text() for action in switch.menu().actions()]
        assert labels == ["Same"]
        switch.menu().actions()[0].trigger()
        assert emitted == ["C:/data/second"]
        close = next(
            action for action in _actions(chip.menu()) if action.text() == "Close dataset"
        )
        assert close.isEnabled()
    finally:
        chip.deleteLater()


def test_chip_close_signal(app):
    chip = DatasetChip(registry_provider=lambda: _registry([]))
    closed = []
    chip.close_dataset_requested.connect(lambda: closed.append(True))
    try:
        chip.set_dataset("Demo", "C:/data/demo")
        chip._rebuild_menu()
        close = next(
            action for action in _actions(chip.menu()) if action.text() == "Close dataset"
        )
        close.trigger()
        assert closed == [True]
    finally:
        chip.deleteLater()


def test_chip_offers_new_empty_dataset(app):
    chip = DatasetChip(registry_provider=lambda: _registry([]))
    requested = []
    chip.new_dataset_requested.connect(lambda: requested.append(True))
    try:
        chip._rebuild_menu()
        action = next(
            action
            for action in _actions(chip.menu())
            if action.text() == "New Empty Dataset"
        )
        action.trigger()
        assert requested == [True]
    finally:
        chip.deleteLater()


def test_switch_menu_lists_the_most_recently_opened_datasets_first(app):
    """fork.93: the menu used to follow the registry order (alphabetical)."""

    entries = [
        _entry("Alpha", "C:/data/alpha", opened="2026-12-01T09:00:00+08:00"),
        _entry("Bravo", "C:/data/bravo", opened="2026-12-11T18:00:00+08:00"),
        _entry("Charlie", "C:/data/charlie", opened="2026-12-05T12:00:00+08:00"),
        _entry("Delta", "C:/data/delta", opened=""),
    ]
    chip = DatasetChip(registry_provider=lambda: _registry(entries))
    try:
        chip._rebuild_menu()
        switch = next(
            action
            for action in _actions(chip.menu())
            if action.text() == "Recent datasets"
        )
        assert [action.text() for action in switch.menu().actions()] == [
            "Bravo",
            "Charlie",
            "Alpha",
            "Delta",
        ]
    finally:
        chip.deleteLater()


def test_switch_menu_caps_the_list_and_points_at_the_center(app):
    from anylabeling.views.labeling.widgets.dataset_chip import (
        MAX_RECENT_DATASETS,
    )

    entries = [
        _entry(f"ds{index:02d}", f"C:/data/ds{index:02d}", opened="")
        for index in range(MAX_RECENT_DATASETS + 3)
    ]
    chip = DatasetChip(registry_provider=lambda: _registry(entries))
    opened = []
    chip.open_center_requested.connect(lambda: opened.append(True))
    try:
        chip._rebuild_menu()
        switch = next(
            action
            for action in _actions(chip.menu())
            if action.text() == "Recent datasets"
        )
        labels = [action.text() for action in switch.menu().actions()]
        assert len(labels) == MAX_RECENT_DATASETS + 1
        assert labels[0] == "ds00"
        assert labels[-1] == "3 more in Dataset Center…"
        switch.menu().actions()[-1].trigger()
        assert opened == [True]
    finally:
        chip.deleteLater()


def test_long_dataset_name_is_elided_by_width_not_by_a_fixed_count(app):
    """fork.72: a 30-character name must not be cut after 27 characters."""

    chip = DatasetChip(registry_provider=lambda: _registry([]))
    name = "产线A_缺陷检测_版本3_2026年12月"
    try:
        chip.set_dataset(name, "C:/data/very/long/root")
        label = chip.text()
        assert label.startswith("Dataset: ")
        # the whole name fits: the title bar has room for 460 px
        assert name in label
        assert "…" not in label
    finally:
        chip.deleteLater()


def test_very_long_dataset_name_still_fits_the_chip_width(app):
    chip = DatasetChip(registry_provider=lambda: _registry([]))
    name = "产线A_" + "缺陷检测" * 40
    try:
        chip.set_dataset(name, "C:/data/very/long/root")

        assert "…" in chip.text()
        width = chip.fontMetrics().horizontalAdvance(chip.text())
        assert width <= 460
        # the tooltip keeps the full path for the operator
        assert "C:/data/very/long/root" in chip.toolTip()
    finally:
        chip.deleteLater()


def test_chip_grows_after_set_dataset_without_a_host_relayout(app):
    """fork.76: the host sizes the chip for "No dataset"; the long name must
    still widen it instead of being middle-elided by QToolButton."""

    chip = DatasetChip(registry_provider=lambda: _registry([]))
    name = "螺丝表面缺陷检测(local)"
    try:
        chip.show()
        chip.adjustSize()
        app.processEvents()
        narrow = chip.width()

        chip.set_dataset(name, "E:/data/local")
        app.processEvents()

        assert chip.width() > narrow
        assert chip.text() == "Dataset: " + name
        assert "…" not in chip.text()
    finally:
        chip.close()


def test_chip_reelides_when_the_title_bar_gives_it_less_room(app):
    """fork.74: elision follows the real width and keeps the beginning."""

    chip = DatasetChip(registry_provider=lambda: _registry([]))
    name = "产线A_缺陷检测数据集_版本3_客户B_2026"
    try:
        chip.set_dataset(name, "C:/data/root")
        chip.show()
        chip.resize(460, chip.sizeHint().height())
        app.processEvents()
        wide = chip.text()
        assert name in wide

        chip.resize(150, chip.sizeHint().height())
        app.processEvents()
        narrow = chip.text()

        assert "…" in narrow
        # the visible part is the beginning of the name, the tail is cut
        assert narrow.startswith("Dataset: ")
        assert narrow.endswith("…")
        visible = narrow[len("Dataset: ") : -1]
        assert visible and name.startswith(visible)
        assert len(narrow) < len(wide)
        # the full name is still reachable through the tooltip
        assert "C:/data/root" in chip.toolTip()
    finally:
        chip.deleteLater()
