"""Offscreen smoke test for the dataset center window (fork.53)."""

import os
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets  # noqa: E402

from anylabeling.services.dataset.codec import ImageAnnotation  # noqa: E402
from anylabeling.services.dataset.connection import DatasetDatabase  # noqa: E402
from anylabeling.services.dataset.registry import RegistryStore  # noqa: E402
from anylabeling.services.dataset.repository import DatasetRepository  # noqa: E402
from anylabeling.services.identity.session import OperatorService  # noqa: E402
from anylabeling.views.dataset_center import DatasetCenterWindow  # noqa: E402


@pytest.fixture()
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture()
def window(app, tmp_path):
    dataset_root = tmp_path / "ds"
    dataset_root.mkdir()
    database = DatasetDatabase.create(
        dataset_root / "xanylabeling.db", name="Demo"
    )
    repository = DatasetRepository(database)
    image_id = repository.add_image("images/a.jpg", split="train")
    repository.save_annotation(
        image_id,
        ImageAnnotation(
            shapes=[
                {
                    "label": "bolt",
                    "score": None,
                    "points": [[1.0, 1.0], [5.0, 1.0], [5.0, 5.0]],
                    "group_id": None,
                    "difficult": False,
                    "shape_type": "polygon",
                    "flags": {},
                    "attributes": {},
                    "kie_linking": [],
                    "shape_id": "s1",
                    "review_status": "pending",
                }
            ]
        ),
    )
    database.close()

    app_db = str(tmp_path / "platform.db")
    registry = RegistryStore(app_db)
    registry.add_from_folder(str(dataset_root))
    operator_service = OperatorService(db_path=app_db)
    operator_service.register("tester", "abcd")
    center = DatasetCenterWindow(
        registry=registry,
        operator_service=operator_service,
    )
    yield center, registry, dataset_root, operator_service
    center.deleteLater()
    app.processEvents()


def test_lists_dataset_and_shows_overview(window):
    center, _registry, _dataset_root, _service = window
    assert center.table.rowCount() == 1
    assert center.table.item(0, 1).text() == "Demo"
    assert center.table.item(0, 2).text() == "1"
    assert center.detail_tabs.count() == 4
    assert center.detail_tabs.tabText(0) == "Summary"
    assert center.detail_tabs.tabText(1) == "Distribution"
    assert center.detail_tabs.tabText(2) == "Classes"
    assert center.detail_tabs.tabText(3) == "Tags"
    assert center.summary_table.rowCount() == 9
    assert center.summary_table.item(0, 0).text() == "Images"
    assert center.summary_table.item(0, 1).text() == "1"
    assert center.classes_table.columnCount() == 5
    assert center.tags_table.columnCount() == 3
    # fork.74: the path column elides in the middle and keeps its tooltip
    from anylabeling.views.common.elide_delegate import ElideMiddleDelegate

    assert isinstance(
        center.table.itemDelegateForColumn(6), ElideMiddleDelegate
    )
    assert center.table.item(0, 6).toolTip().endswith("xanylabeling.db")
    # fork.73: the distribution tab shows the class × split matrix and a chart
    assert center.detail_tabs.count() == 4
    assert center.distribution_table.rowCount() == 2
    assert center.distribution_stack.currentIndex() == 0
    assert center.distribution_chart._rows
    center.distribution_switch.set_mode("chart")
    assert center.distribution_stack.currentIndex() == 1
    # fork.75: the summary tab is chartable too and the switch is a combo
    assert center.summary_chart._rows
    assert center.summary_chart._total == 1
    assert center.summary_chart._center_label == "Images"
    assert center.summary_stack.currentIndex() == 0
    center.summary_switch.set_mode("chart")
    assert center.summary_stack.currentIndex() == 1
    assert center.summary_switch.combo().currentText() == "Chart"
    # fork.75: the recycle bin is reachable from the center
    assert center.trash_button.isEnabled()
    center.table.clearSelection()
    center._open_trash()
    assert "exactly one" in center.overview_hint.text()


def test_view_mode_switch_changes_with_the_mouse_wheel(app):
    """fork.75: the switch is a combo, and the wheel flips it while hovering."""

    from PyQt6 import QtCore, QtGui

    from anylabeling.views.common.view_mode_switch import ViewModeSwitch

    switch = ViewModeSwitch(labels={"table": "Table", "chart": "Chart"})
    modes = []
    switch.mode_changed.connect(modes.append)
    try:
        assert switch.mode() == "table"
        wheel_down = QtGui.QWheelEvent(
            QtCore.QPointF(1.0, 1.0),
            QtCore.QPointF(1.0, 1.0),
            QtCore.QPoint(0, 0),
            QtCore.QPoint(0, -120),
            QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
            QtCore.Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        assert switch.eventFilter(switch.combo(), wheel_down) is True
        assert switch.mode() == "chart"
        switch.eventFilter(switch.combo(), wheel_down)
        assert switch.mode() == "table"
        assert modes[-2:] == ["chart", "table"]
    finally:
        switch.deleteLater()


def test_missing_dataset_is_marked(window):
    center, registry, dataset_root, _service = window
    os.unlink(dataset_root / "xanylabeling.db")
    center.refresh()
    assert center.table.item(0, 0).text() == "缺失"
    assert "missing" in center.overview_hint.text().lower()
    [entry] = registry.list()
    assert entry.state == "missing"


def test_requires_login_for_changes(window, monkeypatch):
    center, _registry, _dataset_root, operator_service = window
    operator_service.logout()
    warnings = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args, **kwargs: warnings.append(args),
    )
    assert center._require_login() is None
    assert warnings


def test_dataset_counters_are_read_lazily(app, tmp_path):
    """fork.93: opening the center must not aggregate every dataset.

    The window used to run ``overview()`` (several correlated sub-queries) for
    every registry entry while filling the table, which took seconds once
    several datasets were known.  Only the selected row is read up front; the
    rest are filled one per event-loop turn.
    """

    app_db = str(tmp_path / "platform.db")
    registry = RegistryStore(app_db)
    for name in ("Alpha", "Bravo"):
        root = tmp_path / name
        root.mkdir()
        database = DatasetDatabase.create(
            root / "xanylabeling.db", name=name
        )
        repository = DatasetRepository(database)
        repository.add_image("images/a.jpg", split="train")
        database.close()
        registry.add_from_folder(str(root))
    operator_service = OperatorService(db_path=app_db)
    operator_service.register("tester", "abcd")

    center = DatasetCenterWindow(
        registry=registry, operator_service=operator_service
    )
    try:
        assert center.table.rowCount() == 2
        # The selected row is read immediately...
        assert center.table.item(0, 2).text() == "1"
        # ...the other one only once the event loop runs again.
        assert center.table.item(1, 2).text() == ""
        assert center._count_fill_queue
        for _ in range(50):
            app.processEvents()
            if center.table.item(1, 2).text():
                break
        assert center.table.item(1, 2).text() == "1"
        assert center._count_fill_queue == []
    finally:
        center.deleteLater()
        app.processEvents()


def test_registers_the_dataset_open_in_the_window(app, tmp_path):
    """Opening a folder must make the center list that dataset (fork.54)."""

    dataset_root = tmp_path / "current"
    dataset_root.mkdir()
    database = DatasetDatabase.create(
        dataset_root / "xanylabeling.db", name="Current"
    )
    database.close()
    app_db = str(tmp_path / "platform.db")
    registry = RegistryStore(app_db)
    operator_service = OperatorService(db_path=app_db)
    operator_service.register("tester", "abcd")
    center = DatasetCenterWindow(
        registry=registry,
        operator_service=operator_service,
        current_dataset_provider=lambda: str(dataset_root),
    )
    try:
        [entry] = registry.list()
        assert entry.display_name == "Current"
        assert center.table.rowCount() == 1
    finally:
        center.deleteLater()
        app.processEvents()


def test_merge_target_combo_shows_the_path(app, tmp_path):
    """Equal display names must be distinguishable by their database path."""

    from anylabeling.views.dataset_center_merge import MergeDialog

    roots = []
    for name in ("first", "second"):
        root = tmp_path / name
        root.mkdir()
        database = DatasetDatabase.create(
            root / "xanylabeling.db", name="Same"
        )
        database.close()
        roots.append(root)

    app_db = str(tmp_path / "platform.db")
    registry = RegistryStore(app_db)
    entries = [registry.add_from_folder(str(root)) for root in roots]
    operator_service = OperatorService(db_path=app_db)
    operator_service.register("tester", "abcd")

    dialog = MergeDialog(
        sources=[entries[0]],
        registry=registry,
        operator_service=operator_service,
    )
    try:
        label = dialog.existing_combo.itemText(0)
        assert "Same" in label
        assert (
            str(roots[0] / "xanylabeling.db") in label
            or str(roots[1] / "xanylabeling.db") in label
        )
    finally:
        dialog.deleteLater()
        app.processEvents()


def test_center_can_create_and_open_an_empty_dataset(
    window, tmp_path, monkeypatch
):
    center, registry, _dataset_root, _service = window
    folder = tmp_path / "new-empty"
    folder.mkdir()
    monkeypatch.setattr(
        "anylabeling.views.dataset_center.choose_directory",
        lambda *args, **kwargs: str(folder),
    )
    opened = []
    center.open_requested.connect(opened.append)
    center._new_empty_dataset()
    assert (folder / "xanylabeling.db").is_file()
    assert opened == [str(folder.resolve())]
    db_path = str((folder / "xanylabeling.db").resolve())
    assert any(
        os.path.normcase(entry.db_path) == os.path.normcase(db_path)
        for entry in registry.list()
    )


def test_timed_out_remote_dataset_does_not_hang_the_center(
    app, tmp_path, monkeypatch
):
    """fork.102: a dead UNC entry must not be read on the UI thread."""

    roots = []
    for name in ("aaa-remote", "zzz-local"):
        root = tmp_path / name
        root.mkdir()
        database = DatasetDatabase.create(
            root / "xanylabeling.db", name=name
        )
        database.close()
        roots.append(root)

    app_db = str(tmp_path / "platform.db")
    registry = RegistryStore(app_db)
    remote_entry = registry.add_from_folder(str(roots[0]))
    local_entry = registry.add_from_folder(str(roots[1]))
    assert remote_entry.display_name < local_entry.display_name

    reads = []
    original_read = DatasetCenterWindow._read_overview

    def fake_read(self, entry):
        reads.append(entry.uuid)
        if "aaa-remote" in entry.db_path:
            raise AssertionError("timed-out remote overview must not be read")
        return original_read(self, entry)

    original_check = DatasetCenterWindow._check_registry_entry

    def fake_check(self, entry, timeout=None):
        if "aaa-remote" in entry.db_path:
            return None
        return original_check(self, entry, timeout)

    monkeypatch.setattr(
        DatasetCenterWindow,
        "_is_remote_path",
        staticmethod(lambda path: "aaa-remote" in str(path)),
    )
    monkeypatch.setattr(DatasetCenterWindow, "_read_overview", fake_read)
    monkeypatch.setattr(
        DatasetCenterWindow, "_check_registry_entry", fake_check
    )

    center = DatasetCenterWindow(
        registry=registry,
        operator_service=OperatorService(db_path=app_db),
    )
    try:
        assert remote_entry.uuid in center._timed_out_uuids
        selected = center._selected_entries()
        assert [entry.uuid for entry in selected] == [local_entry.uuid]
        assert remote_entry.uuid not in reads

        remote_row = center._row_for_uuid(remote_entry.uuid)
        assert remote_row is not None
        center.table.selectRow(remote_row)
        center._on_selection_changed()
        assert remote_entry.uuid not in reads
        assert "timed out" in center.overview_hint.text()

        warnings = []
        opened = []
        center.open_requested.connect(opened.append)
        monkeypatch.setattr(
            QtWidgets.QMessageBox,
            "warning",
            lambda *args, **kwargs: warnings.append(args),
        )
        center._open_selected()
        assert warnings and "timed out" in warnings[0][2]
        assert opened == []
    finally:
        center._count_fill_timer.stop()
        center.deleteLater()
        app.processEvents()


def test_remote_overview_read_is_bounded(window, monkeypatch):
    """fork.102: remote overview reads get a timeout and are then memoized."""

    center, _registry, _dataset_root, _service = window
    center.REMOTE_TIMEOUT = 0.05
    entry = SimpleNamespace(
        uuid="remote-timeout",
        db_path="\\\\172.18.20.161\\share\\xanylabeling.db",
    )
    monkeypatch.setattr(center, "_is_remote_path", lambda path: True)

    def slow_read(entry):
        time.sleep(0.25)
        return {"totals": {}}

    monkeypatch.setattr(center, "_read_overview", slow_read)
    started = time.monotonic()
    assert center._load_overview(entry) is None
    assert time.monotonic() - started < 0.2
    assert entry.uuid in center._timed_out_uuids
    # A second selection of the same entry returns immediately, without a
    # second worker/UNC read.
    assert center._load_overview(entry) is None
