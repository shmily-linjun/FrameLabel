"""T33 training lineage UI: read-only dialog, Train menu and file-list entry.

The dialog is a read-only view over the platform database's training ledger.
Most tests replace the lineage service with a stand-in, then check the
By Image / Recent Runs tabs, the menu and context-menu entries and that
opening the dialog never creates the platform database, writes annotations or
JSON, or asks for a logged-in operator.  A few integration tests at the bottom
drive the real read-only lineage queries against a temporary platform database.
"""

import copy
import inspect
import os
import os.path as osp
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.formats.yaml_io import save_yaml_config
from anylabeling.services.training import lineage
from anylabeling.views.labeling import file_session as file_session_module
from anylabeling.views.labeling.file_list.constants import FILE_COL_NAME
from anylabeling.views.labeling.operator import (
    OPERATOR_MODE_ACTIONS,
    OPERATOR_REQUIRED_ACTIONS,
)
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.widgets import training_lineage_dialog
from anylabeling.views.labeling.widgets.training_lineage_dialog import (
    MAX_RECENT_RUNS,
    MAX_RUN_IMAGES,
    TrainingLineageDialog,
)
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.db_ui_helpers import (
    load_annotation,
    make_dataset,
    open_image,
    sha256_file,
    write_image,
)

RUN_A = "11111111-1111-4111-8111-111111111111"
RUN_B = "22222222-2222-4222-8222-222222222222"
IMAGE_A = "/data/projects/demo/images/a.png"
IMAGE_B = "/data/projects/demo/images/b.png"
SHA_A = "a" * 64
SHA_B = "b" * 64

IMAGE_HEADERS = [
    "Model",
    "Run",
    "Framework",
    "Status",
    "Started",
    "Split",
    "Content",
    "Dataset",
]
RUN_HEADERS = [
    "Run",
    "Model",
    "Framework",
    "Status",
    "Images",
    "Started",
    "Dataset",
]
RUN_IMAGE_HEADERS = ["Image", "Split", "SHA-256", "Source path"]


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------
@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_config, "_work_directory", str(tmp_path))
    config_file = tmp_path / "config.yaml"
    config_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(app_config, "current_config_file", str(config_file))
    settings_class = QtCore.QSettings
    monkeypatch.setattr(
        QtCore,
        "QSettings",
        lambda *args: settings_class(
            str(tmp_path / "settings.ini"), settings_class.Format.IniFormat
        ),
    )
    main_window = MainWindow(
        app, config=copy.deepcopy(load_template_config())
    )
    main_window.resize(1600, 1000)
    main_window.show()
    app.processEvents()
    yield main_window
    view = main_window.labeling_widget.view
    dialog = getattr(view, "training_lineage_dialog", None)
    if dialog is not None:
        dialog.close()
        dialog.deleteLater()
    view.dirty = False
    main_window.close()
    app.removeEventFilter(view)
    main_window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _membership(image_path=IMAGE_A, split="train", **overrides):
    data = {
        "split": split,
        "image_path": image_path,
        "source_path": "/originals/" + osp.basename(image_path),
        "rel_path": osp.basename(image_path),
        "content_sha256": SHA_A,
        "label_sha256": "c" * 64,
        "matched_by": "sha+path",
        "content_matches": True,
    }
    data.update(overrides)
    return data


def _run(run_uuid=RUN_A, **overrides):
    data = {
        "run_uuid": run_uuid,
        "framework": "ultralytics",
        "model_name": "yolo11n",
        "model_path": "/models/yolo11n.pt",
        "exported_model_path": "/models/yolo11n.onnx",
        "model_config_path": "",
        "dataset_mode": "database",
        "dataset_uuid": "ds-0001",
        "dataset_root": "/data/projects/demo",
        "data_yaml": "/data/projects/demo/data.yaml",
        "snapshot_hash": "snapshot",
        "status": "completed",
        "started_at": "2026-12-27T10:00:00Z",
        "finished_at": "2026-12-27T10:30:00Z",
        "image_count": 2,
        "train_count": 1,
        "val_count": 1,
        "test_count": 0,
        "none_count": 0,
        "best_weights": "/runs/best.pt",
        "matched_by": "sha+path",
        "content_matches": True,
        "membership": [_membership()],
    }
    data.update(overrides)
    return data


def _image(image_path=IMAGE_A, **overrides):
    data = {
        "image_path": image_path,
        "source_path": "/originals/" + osp.basename(image_path),
        "rel_path": osp.basename(image_path),
        "split": "train",
        "content_sha256": SHA_A,
        "label_sha256": "c" * 64,
    }
    data.update(overrides)
    return data


class _FakeLineage:
    """Stand-in for ``anylabeling.services.training.lineage``."""

    def __init__(
        self,
        *,
        image_runs=None,
        runs=None,
        run_images=None,
        image_error=None,
        runs_error=None,
        run_images_error=None,
    ):
        self.image_runs = list(image_runs or [])
        self.runs = list(runs or [])
        self.run_images = dict(run_images or {})
        self.image_error = image_error
        self.runs_error = runs_error
        self.run_images_error = run_images_error
        self.calls = []

    def runs_for_image(
        self, image_path=None, sha256=None, platform_db_path=None
    ):
        self.calls.append(
            ("runs_for_image", image_path, sha256, platform_db_path)
        )
        if self.image_error is not None:
            raise self.image_error
        return list(self.image_runs)

    def list_runs(self, limit=50, status=None, platform_db_path=None):
        self.calls.append(("list_runs", limit, status, platform_db_path))
        if self.runs_error is not None:
            raise self.runs_error
        return list(self.runs)

    def images_for_run(self, run_uuid, limit=None, platform_db_path=None):
        self.calls.append(
            ("images_for_run", run_uuid, limit, platform_db_path)
        )
        if self.run_images_error is not None:
            raise self.run_images_error
        items = list(self.run_images.get(run_uuid, []))
        if limit is not None:
            items = items[:limit]
        return items


@pytest.fixture
def make_dialog(app, monkeypatch, tmp_path):
    created = []

    def factory(fake, **kwargs):
        monkeypatch.setattr(
            training_lineage_dialog, "_lineage_service", lambda: fake
        )
        kwargs.setdefault(
            "platform_db_path",
            str(tmp_path / "missing" / "platform.db"),
        )
        dialog = TrainingLineageDialog(**kwargs)
        created.append(dialog)
        dialog.show()
        app.processEvents()
        return dialog

    yield factory
    for dialog in created:
        dialog.close()
        dialog.deleteLater()
    app.processEvents()


def _calls(fake, name):
    return [call for call in fake.calls if call[0] == name]


def _write_dataset(tmp_path):
    root = tmp_path / "dataset"
    first = write_image(root / "first.png", (64, 48))
    second = write_image(root / "second.png", (64, 48), (0, 128, 0))
    third = write_image(root / "third.png", (64, 48), (0, 0, 128))
    annotations = {
        "first.png": {
            "shapes": [
                {
                    "label": "cat",
                    "shape_type": "rectangle",
                    "points": [[2, 2], [20, 2], [20, 18], [2, 18]],
                }
            ]
        }
    }
    make_dataset(
        root,
        [
            ("first.png", 64, 48),
            ("second.png", 64, 48),
            ("third.png", 64, 48),
        ],
        annotations=annotations,
    )
    return root, first, second, third


def _select_rows(view, rows):
    app = QtWidgets.QApplication.instance()
    table = view.file_list_widget
    view._no_selection_slot = True
    try:
        table.clearSelection()
        flags = (
            QtCore.QItemSelectionModel.SelectionFlag.Select
            | QtCore.QItemSelectionModel.SelectionFlag.Rows
        )
        for row in rows:
            table.selectionModel().select(
                table.model().index(row, FILE_COL_NAME), flags
            )
    finally:
        view._no_selection_slot = False
    if app is not None:
        app.processEvents()


def _open_context_menu(view, row, monkeypatch, choose=None):
    captured = {"submenus": {}, "entries": [], "separators": []}

    def fake_exec(menu, *args, **kwargs):
        for action in menu.actions():
            submenu = action.menu()
            if submenu is not None:
                captured["submenus"][action.text()] = submenu
                captured["entries"].append(action.text())
                if choose is not None:
                    for entry in submenu.actions():
                        if entry.text() == choose:
                            return entry
            elif action.isSeparator():
                captured["separators"].append(len(captured["entries"]))
            else:
                captured["entries"].append(action.text())
                if choose is not None and action.text() == choose:
                    return action
        return None

    monkeypatch.setattr(QtWidgets.QMenu, "exec", fake_exec)
    table = view.file_list_widget
    table.itemAt = lambda point: table.item(row, FILE_COL_NAME)
    view.files.pop_context_menu(QtCore.QPoint(0, 0))
    return captured


# ---------------------------------------------------------------------------
# Dialog: By Image
# ---------------------------------------------------------------------------
def test_by_image_auto_queries_path_and_shows_run_fields(app, make_dialog):
    fake = _FakeLineage(image_runs=[_run()], runs=[_run()])
    dialog = make_dialog(fake, image_path=IMAGE_A)

    assert dialog.isVisible()
    assert dialog.isModal() is False
    assert app.activeModalWidget() is None
    assert dialog.windowTitle() == "Training Lineage"
    assert dialog.tabs.currentIndex() == 0
    assert dialog.tabs.tabText(0) == "By Image"
    assert dialog.tabs.tabText(1) == "Recent Runs"

    db = dialog._platform_db_path
    assert ("runs_for_image", IMAGE_A, None, db) in fake.calls
    assert ("list_runs", MAX_RECENT_RUNS, None, db) in fake.calls

    assert dialog.image_row_count() == 1
    assert [
        dialog.image_cell_text(0, column) for column in range(8)
    ] == [
        "yolo11n",
        RUN_A[:12],
        "ultralytics",
        "Completed",
        "2026-12-27 10:00:00",
        "Train",
        "Content matches",
        "demo",
    ]
    assert dialog.image_status_label.text() == (
        "1 training run includes this image."
    )
    assert dialog.image_status_label.isVisible()
    assert dialog.image_table.isVisible()
    assert not dialog.image_error_label.isVisible()
    assert dialog.image_cell_tooltip(0, 1) == RUN_A
    assert dialog.image_cell_tooltip(0, 6) == "Matched by: sha+path"
    assert dialog.image_cell_tooltip(0, 7) == (
        "/data/projects/demo\n/data/projects/demo/data.yaml\nds-0001"
    )
    assert dialog.queried_image_path() == IMAGE_A


def test_content_changed_and_multiple_runs(app, make_dialog):
    fake = _FakeLineage(
        image_runs=[
            _run(content_matches=False),
            _run(
                RUN_B,
                model_name="rfdetr-base",
                framework="rfdetr",
                status="failed",
                content_matches=False,
                membership=[
                    _membership(
                        IMAGE_A,
                        split="val",
                        content_matches=False,
                    )
                ],
            ),
        ],
        runs=[],
    )
    dialog = make_dialog(fake, image_path=IMAGE_A)
    assert dialog.image_row_count() == 2
    assert dialog.image_status_label.text() == (
        "2 training runs include this image."
    )
    contents = [
        dialog.image_cell_text(row, 6) for row in range(2)
    ]
    assert contents == [
        "Content changed since training",
        "Content changed since training",
    ]
    assert dialog.image_cell_text(1, 1) == RUN_B[:12]
    assert dialog.image_cell_text(1, 5) == "Val"
    assert dialog.image_cell_text(1, 3) == "Failed"
    assert "Matched by: sha+path" == dialog.image_cell_tooltip(0, 6)


def test_unknown_status_and_missing_values_use_dash(app, make_dialog):
    run = _run(
        RUN_B,
        status="paused",
        framework="",
        started_at="",
        dataset_root="",
        data_yaml="",
        dataset_uuid="",
        dataset_mode="",
        model_name="",
        model_path="",
        exported_model_path="",
        model_config_path="",
        content_matches=None,
        membership=[],
    )
    fake = _FakeLineage(image_runs=[run], runs=[run])
    dialog = make_dialog(fake, image_path=IMAGE_A)
    assert [
        dialog.image_cell_text(0, column) for column in range(8)
    ] == ["—", RUN_B[:12], "—", "paused", "—", "—", "—", "—"]
    assert dialog.image_status_label.text() == (
        "1 training run includes this image."
    )


def test_no_result_and_empty_path(app, make_dialog):
    fake = _FakeLineage(image_runs=[], runs=[])
    dialog = make_dialog(fake, image_path=IMAGE_A)
    assert dialog.image_row_count() == 0
    assert not dialog.image_table.isVisible()
    assert dialog.image_status_label.text() == (
        "No training run includes this image."
    )
    assert dialog.image_status_label.isVisible()
    assert dialog.run_row_count() == 0
    assert dialog.runs_status_label.text() == (
        "No training runs recorded yet."
    )
    assert not dialog.runs_table.isVisible()

    dialog.image_path_edit.setText("   ")
    dialog.query_button.click()
    app.processEvents()
    assert dialog.image_row_count() == 0
    assert dialog.image_status_label.text() == (
        "Enter an image path to check its training history."
    )
    assert dialog.queried_image_path() == ""
    # An empty path never calls the service.
    assert len(_calls(fake, "runs_for_image")) == 1


def test_empty_path_opens_recent_runs_tab_and_accepts_typed_path(
    app, make_dialog
):
    fake = _FakeLineage(image_runs=[_run()], runs=[_run()])
    dialog = make_dialog(fake, image_path="")
    assert dialog.tabs.currentIndex() == 1
    assert dialog.image_path_edit.text() == ""
    assert dialog.image_status_label.text() == (
        "Enter an image path to check its training history."
    )
    assert _calls(fake, "runs_for_image") == []
    assert dialog.run_row_count() == 1

    # Typing any historical image path and pressing Enter queries it.
    dialog.image_path_edit.setText("/archive/old/photo.png")
    QTest.keyClick(dialog.image_path_edit, QtCore.Qt.Key.Key_Return)
    app.processEvents()
    assert _calls(fake, "runs_for_image")[-1][1] == "/archive/old/photo.png"
    assert dialog.image_row_count() == 1
    assert dialog.queried_image_path() == "/archive/old/photo.png"


def test_browse_uses_native_file_dialog_helper(
    app, make_dialog, monkeypatch, tmp_path
):
    fake = _FakeLineage(image_runs=[_run()], runs=[_run()])
    picked = str(tmp_path / "picked.png")
    seen = {}

    def fake_choose(parent, title, directory, filters, options=0):
        seen.update(
            parent=parent,
            title=title,
            directory=directory,
            filters=filters,
        )
        return picked

    monkeypatch.setattr(
        training_lineage_dialog, "choose_open_file", fake_choose
    )
    dialog = make_dialog(fake, image_path="")
    dialog.image_path_edit.setText(str(tmp_path / "old.png"))
    dialog.browse_button.click()
    app.processEvents()

    assert seen["parent"] is dialog
    assert seen["title"] == "Select Image"
    assert "*.png" in seen["filters"]
    assert dialog.image_path_edit.text() == picked
    assert _calls(fake, "runs_for_image")[-1][1] == picked
    assert dialog.image_row_count() == 1

    # Cancelling keeps the typed path and does not query.
    monkeypatch.setattr(
        training_lineage_dialog,
        "choose_open_file",
        lambda *args, **kwargs: "",
    )
    dialog.image_path_edit.setText("/data/typed.png")
    calls_before = len(_calls(fake, "runs_for_image"))
    dialog.browse_button.click()
    app.processEvents()
    assert dialog.image_path_edit.text() == "/data/typed.png"
    assert len(_calls(fake, "runs_for_image")) == calls_before


def test_dialog_never_calls_qfiledialog_directly():
    source = inspect.getsource(training_lineage_dialog)
    assert "QFileDialog" not in source


# ---------------------------------------------------------------------------
# Dialog: Recent Runs and run images
# ---------------------------------------------------------------------------
def test_recent_runs_tab_select_shows_images_and_200_cap(
    app, make_dialog
):
    images = [
        _image(
            "/data/projects/demo/images/img_%03d.png" % index,
            split="train" if index % 2 == 0 else "val",
            content_sha256=("%012x" % index) + "0" * 52,
        )
        for index in range(250)
    ]
    fake = _FakeLineage(
        runs=[
            _run(image_count=250, train_count=125, val_count=125),
            _run(
                RUN_B,
                image_count=1,
                model_name="rfdetr-base",
                framework="rfdetr",
                status="running",
                started_at="2026-12-28T09:00:00Z",
            ),
        ],
        run_images={
            RUN_A: images,
            RUN_B: [
                _image(
                    "/data/projects/demo/images/only.png", split="test"
                )
            ],
        },
    )
    dialog = make_dialog(fake, image_path="")
    db = dialog._platform_db_path

    assert dialog.run_row_count() == 2
    assert dialog.runs_table.isVisible()
    assert dialog.runs_status_label.text() == (
        "2 training run(s) recorded (newest first)."
    )
    assert [
        dialog.run_cell_text(0, column) for column in range(7)
    ] == [
        RUN_A[:12],
        "yolo11n",
        "ultralytics",
        "Completed",
        "250",
        "2026-12-27 10:00:00",
        "demo",
    ]
    assert dialog.run_cell_text(1, 3) == "Running"
    assert dialog.run_cell_tooltip(0, 0) == RUN_A
    assert dialog.run_images_label.text() == (
        "Select a training run to see the images it used."
    )
    assert dialog.run_image_row_count() == 0
    assert not dialog.run_images_table.isVisible()

    # Selecting a run loads its images (at most 200) and reports the total.
    assert dialog.select_run(RUN_A) is True
    app.processEvents()
    assert ("images_for_run", RUN_A, MAX_RUN_IMAGES, db) in fake.calls
    assert dialog.selected_run_uuid() == RUN_A
    assert dialog.run_images_label.text() == (
        "Images in run %s:" % RUN_A[:12]
    )
    assert dialog.run_image_row_count() == MAX_RUN_IMAGES
    assert dialog.run_images_table.isVisible()
    assert dialog.run_images_showing_label.text() == (
        "Showing the first 200 of 250 images."
    )
    assert dialog.run_images_showing_label.isVisible()
    assert [
        dialog.run_image_cell_text(0, column) for column in range(4)
    ] == [
        "img_000.png",
        "Train",
        "000000000000",
        "/originals/img_000.png",
    ]
    assert dialog.run_image_cell_tooltip(0, 0) == (
        "/data/projects/demo/images/img_000.png"
    )
    assert dialog.run_image_cell_tooltip(0, 2) == (
        ("%012x" % 0) + "0" * 52
    )
    assert dialog.run_image_cell_text(1, 1) == "Val"
    assert dialog.run_image_cell_text(1, 2) == "%012x" % 1

    # Switching runs replaces the detail table; no cap message for a short
    # run.
    assert dialog.select_run(RUN_B) is True
    app.processEvents()
    assert dialog.selected_run_uuid() == RUN_B
    assert dialog.run_image_row_count() == 1
    assert dialog.run_image_cell_text(0, 0) == "only.png"
    assert dialog.run_image_cell_text(0, 1) == "Test"
    assert not dialog.run_images_showing_label.isVisible()
    assert dialog.run_images_showing_label.text() == ""


def test_run_without_images_shows_empty_detail(app, make_dialog):
    fake = _FakeLineage(
        runs=[_run(image_count=0, train_count=0, val_count=0)],
        run_images={},
    )
    dialog = make_dialog(fake, image_path="")
    assert dialog.select_run(RUN_A) is True
    app.processEvents()
    assert dialog.run_image_row_count() == 0
    assert not dialog.run_images_table.isVisible()
    assert dialog.run_images_label.text() == (
        "This training run has no recorded images."
    )
    assert not dialog.run_images_showing_label.isVisible()
    assert not dialog.run_images_error_label.isVisible()


def test_refresh_reloads_and_keeps_selected_run(app, make_dialog):
    fake = _FakeLineage(
        image_runs=[_run()],
        runs=[_run()],
        run_images={RUN_A: [_image()]},
    )
    dialog = make_dialog(fake, image_path=IMAGE_A)
    assert dialog.select_run(RUN_A) is True
    app.processEvents()
    assert dialog.run_image_row_count() == 1

    dialog.refresh_button.click()
    app.processEvents()
    assert len(_calls(fake, "list_runs")) == 2
    assert len(_calls(fake, "runs_for_image")) == 2
    assert len(_calls(fake, "images_for_run")) == 2
    assert dialog.selected_run_uuid() == RUN_A
    assert dialog.run_image_row_count() == 1
    assert dialog.image_row_count() == 1


def test_tables_are_read_only_and_only_dialog_buttons_exist(
    app, make_dialog, tmp_path
):
    fake = _FakeLineage(
        image_runs=[_run()],
        runs=[_run()],
        run_images={RUN_A: [_image()]},
    )
    db_path = tmp_path / "missing" / "platform.db"
    dialog = make_dialog(
        fake,
        image_path=IMAGE_A,
        platform_db_path=str(db_path),
    )
    assert dialog.select_run(RUN_A) is True
    app.processEvents()

    for table in (
        dialog.image_table,
        dialog.runs_table,
        dialog.run_images_table,
    ):
        assert table.editTriggers() == (
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        assert table.rowCount() > 0
        for row in range(table.rowCount()):
            for column in range(table.columnCount()):
                item = table.item(row, column)
                if item is None:
                    continue
                assert not (
                    item.flags() & QtCore.Qt.ItemFlag.ItemIsEditable
                )

    # No delete / cleanup / edit affordance: only refresh and close aside
    # from the By Image query controls.
    labels = {
        button.text()
        for button in dialog.findChildren(QtWidgets.QPushButton)
    }
    assert labels == {"Browse…", "Check", "Refresh", "Close"}
    # The read-only fake never touched the missing database directory.
    assert not db_path.exists()
    assert not db_path.parent.exists()


def test_table_headers(app, make_dialog):
    fake = _FakeLineage(runs=[_run()], image_runs=[_run()])
    dialog = make_dialog(fake, image_path=IMAGE_A)

    def headers(table):
        return [
            table.horizontalHeaderItem(column).text()
            for column in range(table.columnCount())
        ]

    assert headers(dialog.image_table) == IMAGE_HEADERS
    assert headers(dialog.runs_table) == RUN_HEADERS
    assert headers(dialog.run_images_table) == RUN_IMAGE_HEADERS


def test_dialog_is_exported_from_widgets_package(app):
    from anylabeling.views.labeling.widgets import (
        TrainingLineageDialog as Exported,
    )

    assert Exported is TrainingLineageDialog


# ---------------------------------------------------------------------------
# Dialog: service errors
# ---------------------------------------------------------------------------
def test_service_errors_are_shown_in_labels(app, make_dialog):
    fake = _FakeLineage(
        runs=[_run()],
        image_error=RuntimeError("image boom"),
        run_images_error=RuntimeError("images boom"),
    )
    dialog = make_dialog(fake, image_path=IMAGE_A)
    assert dialog.image_row_count() == 0
    assert not dialog.image_table.isVisible()
    assert dialog.image_error_label.isVisible()
    assert dialog.image_error_label.text() == (
        "Could not read training lineage: image boom"
    )
    # Recent Runs still loaded; selecting it surfaces its own error.
    assert dialog.run_row_count() == 1
    dialog.tabs.setCurrentIndex(1)
    app.processEvents()
    dialog.select_run(RUN_A)
    app.processEvents()
    assert dialog.run_image_row_count() == 0
    assert not dialog.run_images_table.isVisible()
    assert dialog.run_images_error_label.isVisible()
    assert dialog.run_images_error_label.text() == (
        "Could not read training lineage: images boom"
    )

    fake_runs = _FakeLineage(runs_error=RuntimeError("runs boom"))
    dialog_runs = make_dialog(fake_runs, image_path="")
    assert dialog_runs.run_row_count() == 0
    assert not dialog_runs.runs_table.isVisible()
    assert dialog_runs.runs_error_label.isVisible()
    assert dialog_runs.runs_error_label.text() == (
        "Could not read training lineage: runs boom"
    )
    assert dialog_runs.run_images_label.text() == (
        "Select a training run to see the images it used."
    )


# ---------------------------------------------------------------------------
# Labeling window: Train menu / FileSession wrapper
# ---------------------------------------------------------------------------
def _patch_window_lineage(monkeypatch, fake, tmp_path):
    db_path = tmp_path / "platform" / "platform.db"
    monkeypatch.setattr(
        file_session_module.FileSession,
        "_platform_db_path",
        lambda self: str(db_path),
    )
    monkeypatch.setattr(
        training_lineage_dialog, "_lineage_service", lambda: fake
    )
    return db_path


def _ensure_logged_out(view):
    """Other tests log in on the process-wide operator session."""

    session = view.operator_service.session
    if getattr(session, "is_logged_in", False):
        session.logout()
    view._apply_operator_gate()


def test_train_menu_has_training_lineage_entry_and_action_is_read_only(
    window,
):
    view = window.labeling_widget.view
    actions = view.actions
    assert actions.training_lineage is not None
    assert actions.training_lineage.text() == "Training Lineage…"
    assert actions.training_lineage.shortcut().isEmpty()
    assert "training_lineage" not in OPERATOR_REQUIRED_ACTIONS
    assert "training_lineage" not in OPERATOR_MODE_ACTIONS

    entries = [
        (action.text(), action.isSeparator())
        for action in view.menus.train.actions()
    ]
    labels = [text for text, separator in entries if not separator]
    assert labels == [
        "Ultralytics",
        "RF-DETR",
        "Show Training Window",
        "Training Result Analysis",
        "SAM",
        "Efficient",
        "Training Lineage…",
    ]
    # A separator introduces the lineage entry after the training tools.
    assert entries[-2] == ("", True)


def test_training_lineage_action_works_without_login_or_image(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    _ensure_logged_out(view)
    fake = _FakeLineage(runs=[_run()], image_runs=[_run()])
    db_path = _patch_window_lineage(monkeypatch, fake, tmp_path)
    ensured = []
    monkeypatch.setattr(
        view.operator_gate,
        "ensure_operator",
        lambda *args, **kwargs: ensured.append(True) or True,
    )
    view._apply_operator_gate()
    assert view.operator_gate.logged_in() is False
    assert view.filename is None and view.image_path is None

    view.actions.training_lineage.trigger()
    app.processEvents()
    dialog = view.training_lineage_dialog
    assert dialog is not None
    assert dialog.isVisible()
    assert dialog.isModal() is False
    assert app.activeModalWidget() is None
    assert ensured == []
    assert dialog.tabs.currentIndex() == 1
    assert dialog.image_path_edit.text() == ""
    assert dialog.image_status_label.text() == (
        "Enter an image path to check its training history."
    )
    assert _calls(fake, "runs_for_image") == []
    assert ("list_runs", MAX_RECENT_RUNS, None, str(db_path)) in fake.calls
    assert dialog.run_row_count() == 1
    assert not db_path.exists()
    assert view.dataset_repository is None
    assert view.dataset_root is None

    dialog.close()
    app.processEvents()
    assert view.training_lineage_dialog is None


def test_training_lineage_action_prefills_current_image_and_writes_nothing(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    _ensure_logged_out(view)
    root, first, second, _third = _write_dataset(tmp_path)
    view.import_image_folder(str(root))
    open_image(view, first)
    fake = _FakeLineage(image_runs=[_run()], runs=[_run()])
    db_path = _patch_window_lineage(monkeypatch, fake, tmp_path)
    app.processEvents()

    assert view.operator_gate.logged_in() is False
    database_file = root / "xanylabeling.db"
    db_before = sha256_file(database_file)
    annotation_before = load_annotation(view, first)
    json_before = sorted(root.rglob("*.json"))
    filename_before = view.filename
    image_path_before = view.image_path
    dirty_before = view.dirty
    dataset_root_before = view.dataset_root
    first_row_before = view.file_list_widget.currentRow()

    view.actions.training_lineage.trigger()
    app.processEvents()
    dialog = view.training_lineage_dialog
    assert dialog is not None and dialog.isVisible()
    assert dialog.isModal() is False
    assert dialog.tabs.currentIndex() == 0
    assert dialog.image_path_edit.text() == str(view.image_path)
    assert _calls(fake, "runs_for_image")[-1][1] == str(view.image_path)
    assert dialog.image_row_count() == 1
    assert dialog.image_cell_text(0, 0) == "yolo11n"
    assert not db_path.exists()

    # Read-only: no annotation/JSON/database/dirty/state change.
    assert view.filename == filename_before
    assert view.image_path == image_path_before
    assert view.dirty == dirty_before
    assert view.dataset_root == dataset_root_before
    assert view.file_list_widget.currentRow() == first_row_before
    assert sha256_file(database_file) == db_before
    assert load_annotation(view, first) == annotation_before
    assert sorted(root.rglob("*.json")) == json_before
    assert not db_path.exists()

    dialog.close()
    app.processEvents()
    assert view.training_lineage_dialog is None


def test_show_training_lineage_wrapper_defaults_to_current_image_and_replaces(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root, first, second, _third = _write_dataset(tmp_path)
    view.import_image_folder(str(root))
    open_image(view, first)
    fake = _FakeLineage(image_runs=[_run()], runs=[_run()])
    _patch_window_lineage(monkeypatch, fake, tmp_path)
    app.processEvents()

    # No explicit path: the currently open image is queried.
    dialog = view.show_training_lineage()
    app.processEvents()
    assert view.training_lineage_dialog is dialog
    assert dialog.isVisible() and dialog.isModal() is False
    assert dialog.image_path_edit.text() == str(first)
    assert dialog.tabs.currentIndex() == 0
    assert _calls(fake, "runs_for_image")[-1][1] == str(first)

    # An explicit historical image path wins and needs no dataset membership.
    second_dialog = view.show_training_lineage("./archive/not-in-dataset.png")
    app.processEvents()
    assert second_dialog is not dialog
    assert view.training_lineage_dialog is second_dialog
    assert (
        second_dialog.image_path_edit.text()
        == "./archive/not-in-dataset.png"
    )
    assert _calls(fake, "runs_for_image")[-1][1] == (
        "./archive/not-in-dataset.png"
    )
    assert view.filename == str(first)

    second_dialog.close()
    app.processEvents()
    assert view.training_lineage_dialog is None


# ---------------------------------------------------------------------------
# File-list context menu: Training History…
# ---------------------------------------------------------------------------
def test_context_menu_has_training_history_and_keeps_existing_entries(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root, _first, _second, _third = _write_dataset(tmp_path)
    view.import_image_folder(str(root))
    _patch_window_lineage(monkeypatch, _FakeLineage(), tmp_path)
    app.processEvents()

    captured = _open_context_menu(view, 0, monkeypatch)
    assert captured["entries"] == [
        "New Empty Dataset",
        "Import Images into Current Dataset",
        "Import Folder into Current Dataset",
        "Open New Folder (Switch Dataset)",
        "Copy File Name",
        "Copy File Path",
        "Hide Thumbnails",
        "Split",
        "Set Tags…",
        "Triage",
        "Training History…",
        "Move to Folder…",
        "Move to Recycle Bin",
        "Open Recycle Bin",
    ]
    # Existing submenus and the Triage semantics stay untouched.
    assert "Split" in captured["submenus"]
    triage_menu = captured["submenus"]["Triage"]
    assert [
        action.text() for action in triage_menu.actions()
    ] == [
        "Submit for Review",
        "Approve and Finalize",
        "Reject",
        "Return to Labeling",
    ]
    # Inbox-only transfer entry is still absent for a project dataset.
    assert "Transfer to Project Dataset…" not in captured["entries"]


def test_context_menu_training_history_targets_clicked_or_selected_image(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    root, first, second, third = _write_dataset(tmp_path)
    view.import_image_folder(str(root))
    open_image(view, first)
    fake = _FakeLineage(image_runs=[_run()], runs=[_run()])
    _patch_window_lineage(monkeypatch, fake, tmp_path)
    app.processEvents()

    # Right-clicking a row that is not the current image targets that row.
    _open_context_menu(
        view, 1, monkeypatch, choose="Training History…"
    )
    app.processEvents()
    dialog = view.training_lineage_dialog
    assert dialog is not None and dialog.isVisible()
    assert dialog.image_path_edit.text() == str(second)
    assert _calls(fake, "runs_for_image")[-1][1] == str(second)
    assert str(view.filename) == str(first)

    # The current image wins over the first selected row when both are in a
    # multi-selection.
    open_image(view, second)
    app.processEvents()
    _select_rows(view, [0, 1])
    _open_context_menu(
        view, 0, monkeypatch, choose="Training History…"
    )
    app.processEvents()
    dialog = view.training_lineage_dialog
    assert dialog.image_path_edit.text() == str(second)
    assert _calls(fake, "runs_for_image")[-1][1] == str(second)
    assert str(view.filename) == str(second)

    # Multi-selection that excludes the current image targets the first
    # selected row.
    open_image(view, first)
    app.processEvents()
    _select_rows(view, [1, 2])
    _open_context_menu(
        view, 2, monkeypatch, choose="Training History…"
    )
    app.processEvents()
    dialog = view.training_lineage_dialog
    assert dialog.image_path_edit.text() == str(second)
    assert _calls(fake, "runs_for_image")[-1][1] == str(second)
    assert str(view.filename) == str(first)

    dialog.close()
    app.processEvents()
    assert view.training_lineage_dialog is None


def test_training_history_entry_needs_no_login(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    _ensure_logged_out(view)
    root, _first, _second, _third = _write_dataset(tmp_path)
    view.import_image_folder(str(root))
    fake = _FakeLineage(image_runs=[_run()], runs=[_run()])
    _patch_window_lineage(monkeypatch, fake, tmp_path)
    app.processEvents()

    assert view.operator_gate.logged_in() is False
    captured = _open_context_menu(
        view, 0, monkeypatch, choose="Training History…"
    )
    app.processEvents()
    assert "Training History…" in captured["entries"]
    dialog = view.training_lineage_dialog
    assert dialog is not None and dialog.isVisible()
    assert dialog.isModal() is False
    assert dialog.image_row_count() == 1
    # No state/annotation change while opening the read-only history.
    assert view.operator_gate.logged_in() is False
    dialog.close()
    app.processEvents()


# ---------------------------------------------------------------------------
# Real read-only lineage service against a temporary platform database
# ---------------------------------------------------------------------------
def _write_yaml_training_dataset(root, splits):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for split, names in splits.items():
        images_dir = root / "images" / split
        labels_dir = root / "labels" / split
        images_dir.mkdir(parents=True, exist_ok=True)
        labels_dir.mkdir(parents=True, exist_ok=True)
        for name in names:
            (images_dir / name).write_bytes(
                ("image:%s/%s" % (split, name)).encode("utf-8")
            )
            (labels_dir / (Path(name).stem + ".txt")).write_text(
                "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
            )
    data = {
        "path": str(root).replace("\\", "/"),
        "nc": 1,
        "names": ["cat"],
        "train": "images/train",
        "val": "images/val",
    }
    data_yaml = root / "data.yaml"
    assert save_yaml_config(data, str(data_yaml))
    return data_yaml


def _record_real_run(data_yaml, platform_db):
    run = lineage.start_training_run(
        {
            "data": str(data_yaml),
            "model": "yolo11n.pt",
            "project": str(Path(data_yaml).parent.parent / "project"),
            "name": "exp1",
            "device": ["0"],
            "epochs": 5,
        },
        framework="ultralytics",
        platform_db_path=str(platform_db),
    )
    assert lineage.finish_training_run(
        run["run_uuid"], "completed", platform_db_path=str(platform_db)
    )
    return run["run_uuid"]


def test_real_lineage_query_shows_recorded_run_and_images(app, tmp_path):
    dataset_root = tmp_path / "yolo-ds"
    data_yaml = _write_yaml_training_dataset(
        dataset_root,
        {"train": ["train_a.png"], "val": ["val_a.png"]},
    )
    platform_db = tmp_path / "platform" / "platform.db"
    run_uuid = _record_real_run(data_yaml, platform_db)
    stored = lineage.get_run(run_uuid, platform_db_path=str(platform_db))
    assert stored["status"] == "completed"
    started_text = stored["started_at"].replace("T", " ").rstrip("Z")[:19]
    train_image = dataset_root / "images" / "train" / "train_a.png"
    val_image = dataset_root / "images" / "val" / "val_a.png"
    train_sha = sha256_file(train_image)
    database_before = platform_db.read_bytes()
    mtime_before = platform_db.stat().st_mtime_ns

    dialog = TrainingLineageDialog(
        None,
        image_path=str(train_image),
        platform_db_path=str(platform_db),
    )
    try:
        dialog.show()
        app.processEvents()
        assert dialog.image_row_count() == 1
        assert [
            dialog.image_cell_text(0, column) for column in range(8)
        ] == [
            "yolo11n.pt",
            run_uuid[:12],
            "ultralytics",
            "Completed",
            started_text,
            "Train",
            "Content matches",
            "yolo-ds",
        ]
        assert dialog.image_status_label.text() == (
            "1 training run includes this image."
        )

        # Recent Runs comes from the same read-only query.
        dialog.tabs.setCurrentIndex(1)
        app.processEvents()
        assert dialog.run_row_count() == 1
        assert dialog.run_cell_text(0, 0) == run_uuid[:12]
        assert dialog.run_cell_text(0, 1) == "yolo11n.pt"
        assert dialog.run_cell_text(0, 3) == "Completed"
        assert dialog.run_cell_text(0, 4) == "2"
        assert dialog.run_cell_text(0, 5) == started_text
        assert dialog.run_cell_text(0, 6) == "yolo-ds"

        assert dialog.select_run(run_uuid) is True
        app.processEvents()
        assert dialog.run_image_row_count() == 2
        assert [
            dialog.run_image_cell_text(0, column) for column in range(4)
        ] == [
            "images/train/train_a.png",
            "Train",
            train_sha[:12],
            str(train_image),
        ]
        assert dialog.run_image_cell_tooltip(0, 2) == train_sha
        assert [
            dialog.run_image_cell_text(1, column) for column in range(4)
        ] == [
            "images/val/val_a.png",
            "Val",
            sha256_file(val_image)[:12],
            str(val_image),
        ]
        assert dialog.run_image_total() == 2
        assert not dialog.run_images_showing_label.isVisible()

        # Editing the image keeps the path match but flags the content change.
        train_image.write_bytes(b"changed-after-training")
        dialog.tabs.setCurrentIndex(0)
        dialog.query_image(str(train_image))
        app.processEvents()
        assert dialog.image_row_count() == 1
        assert dialog.image_cell_text(0, 5) == "Train"
        assert dialog.image_cell_text(0, 6) == (
            "Content changed since training"
        )
        assert dialog.image_cell_tooltip(0, 6) == "Matched by: path"

        # The read-only dialog did not write the platform database or
        # leave SQLite journal files behind.
        assert platform_db.read_bytes() == database_before
        assert platform_db.stat().st_mtime_ns == mtime_before
        assert not (platform_db.parent / "platform.db-wal").exists()
        assert not (platform_db.parent / "platform.db-shm").exists()
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()


def test_real_lineage_never_creates_a_missing_platform_db(app, tmp_path):
    image = write_image(tmp_path / "some.png", (16, 16))
    db_path = tmp_path / "no-such-dir" / "platform.db"
    dialog = TrainingLineageDialog(
        None,
        image_path=str(image),
        platform_db_path=str(db_path),
    )
    try:
        dialog.show()
        app.processEvents()
        assert dialog.image_row_count() == 0
        assert dialog.image_status_label.text() == (
            "No training run includes this image."
        )
        assert dialog.run_row_count() == 0
        assert dialog.runs_status_label.text() == (
            "No training runs recorded yet."
        )
        assert not dialog.image_error_label.isVisible()
        assert not dialog.runs_error_label.isVisible()
        dialog.refresh_button.click()
        app.processEvents()
        assert dialog.image_row_count() == 0
        assert dialog.run_row_count() == 0
        assert not db_path.exists()
        assert not db_path.parent.exists()
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()
