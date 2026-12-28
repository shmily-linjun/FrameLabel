"""T32 image-level triage UI: state column, Triage menu/actions, audit.

The tests drive the real ``MainWindow``/``LabelingWidget`` against temporary
datasets, so the state shown in the file table, the ``Triage`` menu and the
file-list context menu are checked together with the database state and the
append-only audit trail.  Triage actions never touch annotation content, JSON
sidecars or the dirty flag.
"""

import copy
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset import triage
from anylabeling.services.dataset.inbox import inbox_root
from anylabeling.views.labeling.file_list.constants import (
    FILE_COL_NAME,
    FILE_COL_SPLIT,
    FILE_COL_STATE,
    FILE_SORT_ROLE,
)
from anylabeling.views.labeling.operator import OPERATOR_REQUIRED_ACTIONS
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.utils.file_meta import STATE_KEYS
from anylabeling.views.labeling.utils.theme import get_theme
from anylabeling.views.mainwindow import MainWindow
from tests.test_labeling.db_ui_helpers import login_operator, open_image

ACTION_NAMES = (
    "triage_submit",
    "triage_approve",
    "triage_reject",
    "triage_reopen",
)
MENU_LABELS = (
    "Submit for Review",
    "Approve and Finalize",
    "Reject",
    "Return to Labeling",
)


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
    window = MainWindow(app, config=copy.deepcopy(load_template_config()))
    window.resize(1600, 1000)
    window.show()
    app.processEvents()
    yield window
    window.labeling_widget.view.dirty = False
    window.close()
    app.removeEventFilter(window.labeling_widget.view)
    window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _write_image(path, size=8):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QtGui.QImage(
        QtCore.QSize(size, size), QtGui.QImage.Format.Format_RGB32
    )
    image.fill(QtCore.Qt.GlobalColor.white)
    assert image.save(str(path))


def _write_label(path, shape_count, split=None, checked=False):
    data = {
        "version": "4.3.2",
        "flags": {},
        "shapes": [
            {
                "label": f"object_{index}",
                "points": [[1, 1], [2, 1], [1, 2]],
                "shape_type": "polygon",
                "flags": {},
            }
            for index in range(shape_count)
        ],
        "imagePath": path.name,
        "imageData": None,
        "imageHeight": 8,
        "imageWidth": 8,
        "checked": checked,
    }
    if split is not None:
        data["split"] = split
    path.write_text(json.dumps(data), encoding="utf-8")


def _make_dataset(tmp_path):
    """Three images: first/third import as ``labeling``, second as ``unlabeled``."""

    images = tmp_path / "images"
    images.mkdir()
    first = images / "first.png"
    second = images / "second.png"
    third = images / "third.png"
    for image in (first, second, third):
        _write_image(image)
    _write_label(first.with_suffix(".json"), 3, split="train")
    _write_label(third.with_suffix(".json"), 1, split="val", checked="failed")
    return images, first, second, third


def _record_status(view, monkeypatch):
    messages = []
    monkeypatch.setattr(
        view,
        "status",
        lambda message, delay=5000: messages.append(message),
    )
    return messages


def _select_rows(view, rows):
    """Select file-table rows without opening the clicked image."""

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
    """Open the row context menu; return its submenus and entries.

    ``choose`` selects a submenu entry (by text) as if the user clicked it,
    causing ``pop_context_menu`` to run the command after ``exec`` returns.
    """

    captured = {"submenus": {}, "entries": [], "chosen": None}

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
            elif not action.isSeparator():
                captured["entries"].append(action.text())
        return None

    monkeypatch.setattr(QtWidgets.QMenu, "exec", fake_exec)
    table = view.file_list_widget
    table.itemAt = lambda point: table.item(row, FILE_COL_NAME)
    view.files.pop_context_menu(QtCore.QPoint(0, 0))
    return captured


def _state(view, rel_path):
    return view.dataset_repository.find_image(rel_path)["state"]


# ---------------------------------------------------------------------------
# Registration / state labels
# ---------------------------------------------------------------------------
def test_triage_menu_and_actions_are_registered(window):
    view = window.labeling_widget.view
    actions = view.actions
    for name in ACTION_NAMES + ("triage_reminder",):
        assert getattr(actions, name) is not None, name

    menu = view.menus.triage
    assert menu.title() == "Triage"
    labels = [
        action.text()
        for action in menu.actions()
        if not action.isSeparator()
    ]
    assert labels == [
        "Submit for Review",
        "Approve and Finalize",
        "Reject",
        "Return to Labeling",
        "Review Reminder (30 days)…",
    ]

    # The four transitions need a logged-in operator; the reminder is
    # read-only and stays available in browse mode.
    for name in ACTION_NAMES:
        assert name in OPERATOR_REQUIRED_ACTIONS
    assert "triage_reminder" not in OPERATOR_REQUIRED_ACTIONS

    # No new shortcuts: T32 does not touch settings/config.
    for name in ACTION_NAMES + ("triage_reminder",):
        assert getattr(actions, name).shortcut().isEmpty(), name

    # Triage is its own top-level menu between Edit and View.
    menu_titles = [
        action.text()
        for action in window.menuBar().actions()
        if action.menu() is not None
    ]
    assert menu_titles.index("Triage") == menu_titles.index("Edit") + 1
    assert menu_titles.index("View") == menu_titles.index("Triage") + 1

    # The file table keeps its historical columns in place, state appended.
    headers = [
        view.file_list_widget.horizontalHeaderItem(column).text()
        for column in range(view.file_list_widget.columnCount())
    ]
    assert headers == [
        "Files",
        "Objects",
        "Import Time",
        "Inference",
        "Split",
        "Review",
    ]


def test_state_text_covers_every_triage_state(window):
    files = window.labeling_widget.view.files
    assert [files.state_text(state) for state in STATE_KEYS] == [
        "Unlabeled",
        "Labeling",
        "Pending Review",
        "Finalized",
        "Rejected",
    ]
    assert files.state_text("") == "Unlabeled"
    assert files.state_text(None) == "Unlabeled"
    assert files.state_text("bogus") == "Unlabeled"


def test_state_colors_match_the_review_decision(window):
    files = window.labeling_widget.view.files
    theme = get_theme()
    assert files.state_color("finalized").name() == QtGui.QColor(
        theme["success_text"]
    ).name()
    assert files.state_color("rejected").name() == QtGui.QColor(
        theme["error_text"]
    ).name()
    assert files.state_color("review").name() == QtGui.QColor(
        theme["warning_text"]
    ).name()
    # Labeling and unlabeled keep the default black/white table text.
    assert files.state_color("labeling") is None
    assert files.state_color("unlabeled") is None


# ---------------------------------------------------------------------------
# Operator gate
# ---------------------------------------------------------------------------
def test_triage_actions_require_login(window, tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    open_image(view, first)
    login_operator(view)
    app.processEvents()
    for name in ACTION_NAMES:
        assert getattr(view.actions, name).isEnabled(), name

    view.operator_service.session.logout()
    app.processEvents()
    for name in ACTION_NAMES:
        assert not getattr(view.actions, name).isEnabled(), name
    assert view.actions.triage_reminder.isEnabled()
    assert view.file_list_widget.item(
        0, FILE_COL_STATE
    ).text() == "Labeling"

    # Even a direct call cannot write without an operator: the slot asks
    # ``_ensure_operator`` (the login prompt) before touching the database.
    monkeypatch.setattr(view, "_ensure_operator", lambda: False)
    repo = view.dataset_repository
    assert view.triage_submit() is None
    assert repo.find_image("first.png")["state"] == "labeling"
    audit = triage.audit_history(repo, repo.find_image("first.png")["id"])
    assert [entry["reason"] for entry in audit] == ["content_saved"]


# ---------------------------------------------------------------------------
# Current image: all four actions, status column refresh, no side effects
# ---------------------------------------------------------------------------
def test_triage_actions_apply_to_current_image_without_touching_content(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    open_image(view, first)
    login_operator(view)
    app.processEvents()
    repo = view.dataset_repository
    table = view.file_list_widget
    row = view.fn_to_index[str(first)]
    image_id = int(repo.find_image("first.png")["id"])
    assert table.item(row, FILE_COL_STATE).text() == "Labeling"

    source_json = first.with_suffix(".json")
    json_before = source_json.read_bytes()
    other_before = copy.deepcopy(view.other_data)
    annotation_before = repo.load_annotation(image_id)
    shape_labels_before = [shape["label"] for shape in annotation_before.shapes]
    name_item_before = table.item(row, FILE_COL_NAME)
    save_enabled_before = view.actions.save.isEnabled()
    statuses = _record_status(view, monkeypatch)

    steps = (
        ("triage_submit", "review", "Pending Review", "submit"),
        ("triage_approve", "finalized", "Finalized", "approve"),
        ("triage_reopen", "labeling", "Labeling", "reopen"),
        ("triage_submit", "review", "Pending Review", "submit"),
        ("triage_reject", "rejected", "Rejected", "reject"),
        ("triage_reopen", "labeling", "Labeling", "reopen"),
        ("triage_submit", "review", "Pending Review", "submit"),
        ("triage_approve", "finalized", "Finalized", "approve"),
    )
    for action_name, state, label, reason in steps:
        action = getattr(view.actions, action_name)
        assert action.isEnabled(), action_name
        action.trigger()
        app.processEvents()
        assert repo.find_image("first.png")["state"] == state
        assert table.item(row, FILE_COL_STATE).text() == label
        assert table.item(row, FILE_COL_STATE).data(FILE_SORT_ROLE) == (
            STATE_KEYS.index(state)
        )
        assert f"Review: {label}" in table.item(
            row, FILE_COL_NAME
        ).toolTip()
        assert f"Review: {label}" in table.item(
            row, FILE_COL_STATE
        ).toolTip()
        assert statuses[-1] == (
            "Review state of first.png set to %s" % label
        )
        last = triage.audit_history(repo, image_id)[-1]
        assert (
            last["to_state"],
            last["editor"],
            last["source"],
            last["reason"],
        ) == (state, "tester", "ui", reason)

    # The row was refreshed in place (no table rebuild, no re-open).
    assert table.item(row, FILE_COL_NAME) is name_item_before
    assert table.rowCount() == 3
    assert table.currentRow() == row
    assert view.filename == str(first)
    assert view.fn_to_index[str(first)] == row

    # Triage only writes asset.state + audit: content, attribution payload,
    # dirty flag, save action and the read-only JSON input are untouched.
    annotation_after = repo.load_annotation(image_id)
    assert [
        shape["label"] for shape in annotation_after.shapes
    ] == shape_labels_before
    assert annotation_after.editor == annotation_before.editor
    assert annotation_after.modified_at == annotation_before.modified_at
    assert view.other_data == other_before
    assert view.dirty is False
    assert view.actions.save.isEnabled() == save_enabled_before
    assert source_json.read_bytes() == json_before
    assert sorted(
        path.name
        for path in images.iterdir()
        if path.suffix in (".png", ".json")
    ) == [
        "first.json",
        "first.png",
        "second.png",
        "third.json",
        "third.png",
    ]

    # Two content saves (import) + eight explicit transitions are audited.
    history = triage.audit_history(repo, image_id)
    assert len(history) == 9
    assert [(entry["from_state"], entry["to_state"]) for entry in history] == [
        ("unlabeled", "labeling"),
        ("labeling", "review"),
        ("review", "finalized"),
        ("finalized", "labeling"),
        ("labeling", "review"),
        ("review", "rejected"),
        ("rejected", "labeling"),
        ("labeling", "review"),
        ("review", "finalized"),
    ]
    # Triage never materializes or opens the inbox.
    assert not Path(inbox_root()).exists()


def test_triage_action_does_not_save_or_clear_dirty(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    open_image(view, first)
    login_operator(view)
    app.processEvents()
    calls = []
    monkeypatch.setattr(
        view, "save_labels", lambda *args, **kwargs: calls.append(True)
    )
    view.dirty = True

    view.triage_submit()
    app.processEvents()

    assert calls == []
    assert view.dirty is True
    assert _state(view, "first.png") == "review"


def test_batch_tag_write_refreshes_state_column(window, tmp_path, monkeypatch):
    """A batch content write moves finalized images to labeling in the table."""

    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    open_image(view, first)
    login_operator(view)
    app.processEvents()
    repo = view.dataset_repository
    table = view.file_list_widget
    row = view.fn_to_index[str(first)]
    image_id = int(repo.find_image("first.png")["id"])
    triage.transition_images(repo, [image_id], "submit")
    triage.transition_images(repo, [image_id], "approve")
    view.files.refresh_row(row)
    assert table.item(row, FILE_COL_STATE).text() == "Finalized"
    # The bottom-left radios follow a state change that did not come from a
    # radio click (the row refresh syncs them for the open image).
    assert view.canvas_adjustment.review_radios["approve"].isChecked()

    class FakeDialog:
        def __init__(self, _count, _library=None, _parent=None, **_kwargs):
            pass

        def exec(self):
            return QtWidgets.QDialog.DialogCode.Accepted

        def mode(self):
            return "add"

        def tags(self):
            return ["defect"]

        def old_tags(self):
            return []

    import anylabeling.views.labeling.file_list.controller as controller_module

    monkeypatch.setattr(controller_module, "BatchTagsDialog", FakeDialog)
    view.files.set_tags_rows([row])
    app.processEvents()

    assert _state(view, "first.png") == "labeling"
    assert table.item(row, FILE_COL_STATE).text() == "Labeling"
    assert "defect" in view.image_tags_widget.tags
    assert view.canvas_adjustment.review_radios["reopen"].isChecked()


# ---------------------------------------------------------------------------
# Multi-select: selected rows win over the open image; invalid rows skipped
# ---------------------------------------------------------------------------
def test_triage_actions_target_selected_rows_and_skip_invalid(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    open_image(view, first)
    login_operator(view)
    app.processEvents()
    table = view.file_list_widget
    statuses = _record_status(view, monkeypatch)

    # Select first and third (both labeling); the open image is first, so the
    # batch comes from the selected rows.
    _select_rows(view, [0, 2])
    assert sorted(table.selected_rows()) == [0, 2]
    assert view.filename == str(first)
    view.triage_submit()
    app.processEvents()
    assert _state(view, "first.png") == "review"
    assert _state(view, "third.png") == "review"
    assert _state(view, "second.png") == "unlabeled"
    assert statuses[-1] == (
        "Review states of 2 images set to Pending Review"
    )
    assert table.item(0, FILE_COL_STATE).text() == "Pending Review"
    assert table.item(2, FILE_COL_STATE).text() == "Pending Review"
    assert table.item(1, FILE_COL_STATE).text() == "Unlabeled"

    # Direct selection (fork.128): Approve works even for the unlabeled
    # second image, no prior Submit/Review step is required.
    _select_rows(view, [0, 1])
    view.triage_approve()
    app.processEvents()
    assert _state(view, "first.png") == "finalized"
    assert _state(view, "second.png") == "finalized"
    assert statuses[-1] == (
        "Review states of 2 images set to Finalized"
    )
    assert table.item(0, FILE_COL_STATE).text() == "Finalized"
    assert table.item(1, FILE_COL_STATE).text() == "Finalized"

    # Choosing the same state again skips those rows (no state/audit change).
    second_id = int(view.dataset_repository.find_image("second.png")["id"])
    audit_before = triage.audit_history(view.dataset_repository, second_id)
    _select_rows(view, [0, 1])
    view.triage_approve()
    app.processEvents()
    assert _state(view, "first.png") == "finalized"
    assert _state(view, "second.png") == "finalized"
    assert (
        triage.audit_history(view.dataset_repository, second_id)
        == audit_before
    )
    assert statuses[-1] == "Review state is already Finalized."

    # Context-menu paths are explicit targets too: pass row ids for the third
    # row while the open image stays first.
    third_row = view.fn_to_index[str(_third)]
    view.files.refresh_row(third_row)
    _select_rows(view, [third_row])
    view.triage_reopen()
    app.processEvents()
    assert _state(view, "third.png") == "labeling"
    assert _state(view, "first.png") == "finalized"

    # Explicit paths outside the dataset are skipped without blocking the
    # valid row; the status reports the skip.
    outside = tmp_path / "outside.png"
    view.apply_triage_action("reopen", [str(first), str(outside)])
    app.processEvents()
    assert _state(view, "first.png") == "labeling"
    assert _state(view, "third.png") == "labeling"
    assert statuses[-1] == (
        "Review state of first.png set to Labeling "
        "1 selected image(s) were skipped."
    )


# ---------------------------------------------------------------------------
# File-list context menu
# ---------------------------------------------------------------------------
def test_context_menu_has_triage_submenu_and_keeps_existing_entries(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    login_operator(view)
    app.processEvents()

    # fork.128: the Triage submenu is a direct status selector, so all four
    # entries are available for every row/state.
    captured = _open_context_menu(view, 0, monkeypatch)
    triage_menu = captured["submenus"].get("Triage")
    assert triage_menu is not None
    assert {
        action.text(): action.isEnabled()
        for action in triage_menu.actions()
    } == {
        "Submit for Review": True,
        "Approve and Finalize": True,
        "Reject": True,
        "Return to Labeling": True,
    }
    # T31/T29 entries are unchanged next to the new submenu.
    assert "Split" in captured["submenus"]
    for label in (
        "Copy File Name",
        "Hide Thumbnails",
        "Set Tags…",
        "Move to Folder…",
        "Move to Recycle Bin",
    ):
        assert label in captured["entries"], label
    assert "Transfer to Project Dataset…" not in captured["entries"]

    # second.png is unlabeled: it can still be reviewed directly.
    captured = _open_context_menu(view, 1, monkeypatch)
    triage_menu = captured["submenus"].get("Triage")
    assert triage_menu is not None
    assert all(action.isEnabled() for action in triage_menu.actions())

    # Choosing Approve on the labeling image sets Finalized directly and
    # refreshes the row (no separate Submit step).
    statuses = _record_status(view, monkeypatch)
    _open_context_menu(
        view, 0, monkeypatch, choose="Approve and Finalize"
    )
    app.processEvents()
    assert _state(view, "first.png") == "finalized"
    assert view.file_list_widget.item(
        0, FILE_COL_STATE
    ).text() == "Finalized"
    assert statuses[-1] == (
        "Review state of first.png set to Finalized"
    )
    # All four choices stay available for the same row.
    captured = _open_context_menu(view, 0, monkeypatch)
    assert {
        action.text(): action.isEnabled()
        for action in captured["submenus"]["Triage"].actions()
    } == {
        "Submit for Review": True,
        "Approve and Finalize": True,
        "Reject": True,
        "Return to Labeling": True,
    }
    assert _state(view, "second.png") == "unlabeled"


# ---------------------------------------------------------------------------
# Direct state selection from the Triage menu (fork.128)
# ---------------------------------------------------------------------------
def test_triage_menu_actions_set_state_directly_from_any_state(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    open_image(view, second)
    login_operator(view)
    app.processEvents()
    repo = view.dataset_repository
    table = view.file_list_widget
    statuses = _record_status(view, monkeypatch)

    # Unlabeled -> Submit directly: the menu action changes the state, writes
    # the audit row and refreshes the row and the radio.
    second_id = int(repo.find_image("second.png")["id"])
    assert view.actions.triage_submit.isEnabled()
    view.actions.triage_submit.trigger()
    app.processEvents()
    assert _state(view, "second.png") == "review"
    assert table.item(
        view.fn_to_index[str(second)], FILE_COL_STATE
    ).text() == "Pending Review"
    assert statuses[-1] == (
        "Review state of second.png set to Pending Review"
    )
    assert (
        triage.audit_history(repo, second_id)[-1]["from_state"]
        == "unlabeled"
    )
    assert triage.audit_history(repo, second_id)[-1]["to_state"] == "review"
    assert view.canvas_adjustment.review_radios["submit"].isChecked()

    # Labeling -> Approve directly (no prior Submit): this is the menu-bar
    # path reported by the user; the file list row must change immediately.
    open_image(view, first)
    app.processEvents()
    first_id = int(repo.find_image("first.png")["id"])
    first_row = view.fn_to_index[str(first)]
    view.actions.triage_approve.trigger()
    app.processEvents()
    assert _state(view, "first.png") == "finalized"
    assert table.item(first_row, FILE_COL_STATE).text() == "Finalized"
    assert table.item(
        first_row, FILE_COL_STATE
    ).data(QtCore.Qt.ItemDataRole.ForegroundRole) is not None
    assert statuses[-1] == (
        "Review state of first.png set to Finalized"
    )
    assert (
        triage.audit_history(repo, first_id)[-1]["from_state"]
        == "labeling"
    )
    assert triage.audit_history(repo, first_id)[-1]["to_state"] == (
        "finalized"
    )
    assert triage.audit_history(repo, first_id)[-1]["reason"] == "approve"
    assert view.canvas_adjustment.review_radios["approve"].isChecked()

    # Selecting the same state is a no-op (no new audit row, clear status).
    audit_before = triage.audit_history(repo, first_id)
    view.actions.triage_approve.trigger()
    app.processEvents()
    assert _state(view, "first.png") == "finalized"
    assert triage.audit_history(repo, first_id) == audit_before
    assert statuses[-1] == "Review state is already Finalized."

    # Any other direct choice works from any state: finalized -> rejected.
    view.actions.triage_reject.trigger()
    app.processEvents()
    assert _state(view, "first.png") == "rejected"
    assert table.item(first_row, FILE_COL_STATE).text() == "Rejected"
    assert statuses[-1] == "Review state of first.png set to Rejected"
    assert (
        triage.audit_history(repo, first_id)[-1]["from_state"]
        == "finalized"
    )
    assert view.canvas_adjustment.review_radios["reject"].isChecked()

    view.actions.triage_submit.trigger()
    app.processEvents()
    assert _state(view, "first.png") == "review"
    assert table.item(first_row, FILE_COL_STATE).text() == "Pending Review"
    assert view.canvas_adjustment.review_radios["submit"].isChecked()


# ---------------------------------------------------------------------------
# No dataset
# ---------------------------------------------------------------------------
def test_triage_action_without_dataset_reports_and_writes_nothing(
    window, tmp_path, monkeypatch
):
    view = window.labeling_widget.view
    statuses = _record_status(view, monkeypatch)
    login_operator(view)
    view._apply_operator_gate()

    # No open image -> the gated actions are disabled even when logged in.
    assert view.dataset_repository is None
    for name in ACTION_NAMES:
        assert not getattr(view.actions, name).isEnabled(), name

    # A direct call still explains itself and writes nothing.
    monkeypatch.setattr(view, "_ensure_operator", lambda: True)
    assert view.triage_submit() is None
    assert statuses[-1] == (
        "Open a dataset before changing review states."
    )
    assert not list(tmp_path.glob("**/xanylabeling.db"))
    assert not list(tmp_path.glob("**/*.json"))
    assert not Path(inbox_root()).exists()

    # Without a dataset the row context menu has no triage submenu.
    captured = _open_context_menu(view, 0, monkeypatch)
    assert "Triage" not in captured["submenus"]
    assert "New Empty Dataset" in captured["entries"]
    assert not Path(inbox_root()).exists()


def test_review_changes_refresh_rows_for_an_equivalent_current_path(
    window, tmp_path, monkeypatch
):
    """A current path in another spelling must still refresh its row."""

    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, _second, _third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    open_image(view, first)
    login_operator(view)
    app.processEvents()
    table = view.file_list_widget
    row = view.fn_to_index[str(first)]
    # Same file, non-canonical spelling (as an Open File/dataset shortcut may
    # provide): the row lookup must normalize it.
    dotted = str(first.parent / "." / first.name)
    view.image_path = dotted
    assert view.current_triage_state() == "labeling"

    # Menu action: state, row text and radio all update.
    view.actions.triage_approve.trigger()
    app.processEvents()
    assert _state(view, "first.png") == "finalized"
    assert table.item(row, FILE_COL_STATE).text() == "Finalized"
    assert view.canvas_adjustment.review_radios["approve"].isChecked()

    # Radio action: same guarantee for the direct state choice.
    view.canvas_adjustment.review_radios["reject"].click()
    app.processEvents()
    assert _state(view, "first.png") == "rejected"
    assert table.item(row, FILE_COL_STATE).text() == "Rejected"
    assert view.canvas_adjustment.review_radios["reject"].isChecked()


# ---------------------------------------------------------------------------
# Bottom-left review radios (fork.127; direct choices fork.128)
# ---------------------------------------------------------------------------
def test_review_radios_drive_review_state_and_row_colors(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, second, third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    open_image(view, first)
    login_operator(view)
    app.processEvents()
    panel = view.canvas_adjustment
    table = view.file_list_widget
    row = view.fn_to_index[str(first)]
    theme = get_theme()
    statuses = _record_status(view, monkeypatch)

    radios = panel.review_radios
    assert [radios[key].text() for key in ("approve", "reject", "submit", "reopen")] == [
        "Approve",
        "Reject",
        "Submit",
        "Labeling",
    ]
    # first.png is labeling: 标注中 checked; all four choices are enabled
    # because the radios are a direct status selector.
    assert radios["reopen"].isChecked()
    assert all(radio.isEnabled() for radio in radios.values())
    assert table.item(row, FILE_COL_STATE).data(
        QtCore.Qt.ItemDataRole.ForegroundRole
    ) is None
    assert table.item(
        view.fn_to_index[str(second)], FILE_COL_STATE
    ).data(QtCore.Qt.ItemDataRole.ForegroundRole) is None

    # Approve directly from labeling -> finalized (green); the row, radio and
    # audit all follow.  No separate Submit/Review step is required.
    radios["approve"].click()
    app.processEvents()
    assert _state(view, "first.png") == "finalized"
    assert table.item(row, FILE_COL_STATE).text() == "Finalized"
    assert radios["approve"].isChecked()
    assert all(radio.isEnabled() for radio in radios.values())
    color = table.item(row, FILE_COL_STATE).data(
        QtCore.Qt.ItemDataRole.ForegroundRole
    )
    assert color is not None
    assert color.color().name() == QtGui.QColor(
        theme["success_text"]
    ).name()
    assert statuses[-1] == (
        "Review state of first.png set to Finalized"
    )

    # Reject directly from finalized -> rejected (red).
    radios["reject"].click()
    app.processEvents()
    assert _state(view, "first.png") == "rejected"
    assert table.item(row, FILE_COL_STATE).text() == "Rejected"
    assert radios["reject"].isChecked()
    color = table.item(row, FILE_COL_STATE).data(
        QtCore.Qt.ItemDataRole.ForegroundRole
    )
    assert color is not None
    assert color.color().name() == QtGui.QColor(
        theme["error_text"]
    ).name()
    assert statuses[-1] == "Review state of first.png set to Rejected"

    # Return to labeling -> default black/white text, 标注中 checked.
    radios["reopen"].click()
    app.processEvents()
    assert _state(view, "first.png") == "labeling"
    assert table.item(row, FILE_COL_STATE).text() == "Labeling"
    assert radios["reopen"].isChecked()
    assert table.item(row, FILE_COL_STATE).data(
        QtCore.Qt.ItemDataRole.ForegroundRole
    ) is None
    assert statuses[-1] == "Review state of first.png set to Labeling"

    # Submit directly -> pending review (yellow) ...
    radios["submit"].click()
    app.processEvents()
    assert _state(view, "first.png") == "review"
    assert table.item(row, FILE_COL_STATE).text() == "Pending Review"
    assert radios["submit"].isChecked()
    color = table.item(row, FILE_COL_STATE).data(
        QtCore.Qt.ItemDataRole.ForegroundRole
    )
    assert color is not None
    assert color.color().name() == QtGui.QColor(
        theme["warning_text"]
    ).name()
    assert statuses[-1] == (
        "Review state of first.png set to Pending Review"
    )

    # ... then Approve -> finalized (green) again.
    radios["approve"].click()
    app.processEvents()
    assert _state(view, "first.png") == "finalized"
    assert table.item(row, FILE_COL_STATE).text() == "Finalized"
    assert radios["approve"].isChecked()
    assert all(radio.isEnabled() for radio in radios.values())

    # The third image is still labeling (default text colour): the radio
    # changed only the current image.
    third_row = view.fn_to_index[str(third)]
    assert _state(view, "third.png") == "labeling"
    assert table.item(third_row, FILE_COL_STATE).text() == "Labeling"
    assert table.item(third_row, FILE_COL_STATE).data(
        QtCore.Qt.ItemDataRole.ForegroundRole
    ) is None
    audit = triage.audit_history(
        view.dataset_repository,
        view.dataset_repository.find_image("first.png")["id"],
    )
    assert [entry["to_state"] for entry in audit][-5:] == [
        "finalized",
        "rejected",
        "labeling",
        "review",
        "finalized",
    ]
    assert [entry["from_state"] for entry in audit][-5:] == [
        "labeling",
        "finalized",
        "rejected",
        "labeling",
        "review",
    ]
    assert all(entry["source"] == "ui" for entry in audit[-5:])


def test_review_radios_unlabeled_multi_select_and_login_gate(
    window, tmp_path, monkeypatch
):
    app = QtWidgets.QApplication.instance()
    view = window.labeling_widget.view
    images, first, second, third = _make_dataset(tmp_path)
    view.import_image_folder(str(images))
    login_operator(view)
    app.processEvents()
    panel = view.canvas_adjustment
    radios = panel.review_radios
    table = view.file_list_widget

    # Unlabeled image: no review radio checked, but every choice is enabled
    # so it can be reviewed directly.
    open_image(view, second)
    app.processEvents()
    assert view.current_triage_state() == "unlabeled"
    assert not any(radio.isChecked() for radio in radios.values())
    assert all(radio.isEnabled() for radio in radios.values())
    radios["approve"].click()
    app.processEvents()
    assert _state(view, "second.png") == "finalized"
    assert radios["approve"].isChecked()
    assert table.item(
        view.fn_to_index[str(second)], FILE_COL_STATE
    ).text() == "Finalized"

    # Multi-selected rows: the radio targets the open image only.  Reject is
    # a direct choice from labeling.
    open_image(view, first)
    app.processEvents()
    _select_rows(view, [0, 2])
    assert radios["reopen"].isChecked()
    radios["reject"].click()
    app.processEvents()
    assert _state(view, "first.png") == "rejected"
    assert _state(view, "third.png") == "labeling"
    assert table.item(0, FILE_COL_STATE).text() == "Rejected"
    assert table.item(2, FILE_COL_STATE).text() == "Labeling"

    # Login gate: a cancelled prompt must not change the state and must leave
    # the radio checked on the image's actual state.
    view.operator_service.session.logout()
    app.processEvents()
    monkeypatch.setattr(view, "_ensure_operator", lambda: False)
    radios["approve"].click()
    app.processEvents()
    assert _state(view, "first.png") == "rejected"
    assert radios["reject"].isChecked()
    assert not radios["approve"].isChecked()
    assert table.item(0, FILE_COL_STATE).text() == "Rejected"
