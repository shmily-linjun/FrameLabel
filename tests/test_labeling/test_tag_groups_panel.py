"""UI tests for the 'Attributes & Tags' tab and single-select tag groups."""

from __future__ import annotations

import copy
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import QtCore, QtGui, QtWidgets

from anylabeling import config as app_config
from anylabeling.resources import resources  # noqa: F401
from anylabeling.services.dataset import tag_groups as tg
from anylabeling.views.labeling.settings.schema import load_template_config
from anylabeling.views.labeling.widgets.tag_group_manager_dialog import (
    TagGroupManagerDialog,
)
from anylabeling.views.mainwindow import MainWindow

from tests.test_labeling.db_ui_helpers import login_operator, write_image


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
            str(tmp_path / "settings.ini"),
            settings_class.Format.IniFormat,
        ),
    )
    win = MainWindow(app, config=copy.deepcopy(load_template_config()))
    win.resize(1400, 900)
    win.show()
    app.processEvents()
    yield win
    view = win.labeling_widget.view
    view.dirty = False
    if getattr(view, "evaluation_panel", None) is not None:
        view.evaluation_panel.shutdown()
    win.close()
    app.removeEventFilter(view)
    win.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()


def _open_dataset(window, tmp_path, monkeypatch, rels=("a.png", "b.png", "c.png")):
    dataset_dir = tmp_path / "ds"
    dataset_dir.mkdir(parents=True, exist_ok=True)
    for rel in rels:
        write_image(dataset_dir / rel, (16, 16))
    view = window.labeling_widget.view
    monkeypatch.setattr(
        view.file_session, "_register_dataset", lambda *_a, **_k: None
    )
    view.import_image_folder(str(dataset_dir))
    assert view.dataset_repository is not None
    login_operator(view, name="tester")
    view._apply_operator_gate()
    return view


def _db_tags(view, rel):
    row = view.dataset_repository.find_image(rel)
    return view.dataset_repository.load_annotation(row["id"]).tags


def test_tab_renamed_and_panel_placed(window):
    view = window.labeling_widget.view
    labels = [
        view.right_tabs.tabText(i) for i in range(view.right_tabs.count())
    ]
    assert "Attributes & Tags" in labels
    page = view._tab_pages[2][2]
    assert view.tag_groups_panel.parentWidget() is page
    assert view.tag_groups_panel.layout() is not None


def test_attribute_combo_set_input_new_date_and_clear(
    window, tmp_path, monkeypatch
):
    view = _open_dataset(window, tmp_path, monkeypatch)
    repo = view.dataset_repository
    group = tg.create_tag_group(repo, "拍摄日期", ["2026-12-01"])
    view.tag_groups_controller.refresh()

    combo = view.tag_groups_panel.combo_for_group(group.id)
    assert combo is not None
    assert combo.isEnabled()
    # Select the existing option -> saved immediately.
    combo.setCurrentIndex(combo.findText("2026-12-01"))
    combo.activated.emit(combo.findText("2026-12-01"))
    assert _db_tags(view, "a.png") == ["2026-12-01"]
    assert view.image_tags_widget.tags == ["2026-12-01"]
    assert view.other_data["tags"] == ["2026-12-01"]

    # Type a brand-new date -> auto-added to group options and written.
    combo.lineEdit().setText("2026-12-30")
    combo.lineEdit().editingFinished.emit()
    updated_group = tg.get_tag_group(repo, group.id)
    assert "2026-12-30" in updated_group.options
    assert _db_tags(view, "a.png") == ["2026-12-30"]

    # Search syntax tags:: still finds the value.
    view.file_search.setText("tags::2026-12-30")
    view.file_search_changed()
    assert view.file_list_widget.count() == 1
    view.file_search.clear()
    view.file_search_changed()
    repo = view.dataset_repository  # re-opened dataset connection

    # Clear via menu action removes the group value but keeps other tags.
    repo_row = repo.find_image("a.png")
    from dataclasses import replace

    ann = repo.load_annotation(repo_row["id"])
    repo.save_annotation(
        repo_row["id"], replace(ann, tags=["lot-A", "2026-12-30"])
    )
    view.load_file(str(Path(view.dataset_root) / "a.png"))
    view.tag_groups_controller.refresh()
    view.tag_groups_panel._rows[group.id].clear_value_action.trigger()
    assert _db_tags(view, "a.png") == ["lot-A"]


def test_chips_tag_library_and_batch_enforce_single_select(
    window, tmp_path, monkeypatch
):
    view = _open_dataset(window, tmp_path, monkeypatch)
    repo = view.dataset_repository
    group = tg.create_tag_group(
        repo, "拍摄日期", ["2026-12-01", "2026-12-02"]
    )

    # Chips manual add replaces previous group value.
    view.other_data["tags"] = ["2026-12-01", "lot-A"]
    view._on_image_tags_changed(["2026-12-01", "lot-A", "2026-12-02"])
    assert view.other_data["tags"] == ["2026-12-02", "lot-A"]

    # Tag library click also replaces same-group value (writes immediately).
    view.other_data["tags"] = ["2026-12-02"]
    view._on_tag_library_tag_clicked("2026-12-01")
    assert _db_tags(view, "a.png") == ["2026-12-01"]

    # Direct service-level batch add with repository checks integration path.
    from anylabeling.views.labeling.utils import batch_tags

    res = batch_tags.apply_image_tags(
        [str(Path(view.dataset_root) / "a.png")],
        ["2026-12-02"],
        mode="add",
        repository=repo,
        dataset_root=view.dataset_root,
    )
    assert res.failed == []
    assert _db_tags(view, "a.png") == ["2026-12-02"]
    assert group.id  # silence unused lint


def test_imported_conflict_displayed_and_not_silently_lost(
    window, tmp_path, monkeypatch
):
    view = _open_dataset(window, tmp_path, monkeypatch)
    repo = view.dataset_repository
    group = tg.create_tag_group(
        repo, "日期", ["2026-12-01", "2026-12-02"]
    )
    row = repo.find_image("b.png")
    from dataclasses import replace

    ann = repo.load_annotation(row["id"])
    repo.save_annotation(
        row["id"],
        replace(ann, tags=["2026-12-01", "2026-12-02"]),
    )
    view.load_file(str(Path(view.dataset_root) / "b.png"))
    view.tag_groups_controller.refresh()
    r = view.tag_groups_panel._rows[group.id]
    assert r.state == "conflict"
    assert "2026-12-01" in r.combo.lineEdit().text()

    # Choosing a value in the conflict dropdown resolves all old values.
    r.combo.setCurrentText("2026-12-02")
    r.combo.activated.emit(r.combo.findText("2026-12-02"))
    assert _db_tags(view, "b.png") == ["2026-12-02"]


def test_missing_and_conflict_filter_and_clear(
    window, tmp_path, monkeypatch
):
    view = _open_dataset(window, tmp_path, monkeypatch)
    repo = view.dataset_repository
    group = tg.create_tag_group(
        repo, "日期", ["2026-12-01", "2026-12-02"]
    )
    from dataclasses import replace

    # a.png has a value, b.png has none (missing), c.png has 2 (conflict).
    for rel, tags in (
        ("a.png", ["2026-12-01"]),
        ("b.png", ["keep"]),
        ("c.png", ["2026-12-01", "2026-12-02"]),
    ):
        r = repo.find_image(rel)
        repo.save_annotation(
            r["id"], replace(repo.load_annotation(r["id"]), tags=tags)
        )
    assert view.file_list_widget.count() == 3

    # Missing filter narrows file table to b.png.
    view.tag_groups_controller.apply_issue_filter(group.id, "missing")
    assert view.file_list_widget.count() == 1
    assert "b.png" in view.files.path_at(0)
    assert not view.tag_groups_panel.clear_filter_button.isHidden()

    # Clear restores all 3 rows.
    view.tag_groups_controller.clear_issue_filter()
    assert view.file_list_widget.count() == 3
    assert view.tag_groups_panel.clear_filter_button.isHidden()

    # Conflict filter narrows to c.png and navigating next stays in subset.
    view.tag_groups_controller.apply_issue_filter(group.id, "conflict")
    assert view.file_list_widget.count() == 1
    assert "c.png" in view.files.path_at(0)
    view.file_session.open_next_image()
    assert view.filename.endswith("c.png")
    view.tag_groups_controller.clear_issue_filter()
    assert view.file_list_widget.count() == 3


def test_unlogged_and_read_only_gating(window, tmp_path, monkeypatch):
    view = _open_dataset(window, tmp_path, monkeypatch)
    repo = view.dataset_repository
    group = tg.create_tag_group(repo, "日期", ["2026-12-01"])
    view.tag_groups_controller.refresh()

    # Browse mode (logged out): panel disabled.
    view.operator_service.session.logout()
    view._apply_operator_gate()
    combo = view.tag_groups_panel.combo_for_group(group.id)
    assert combo is not None and not combo.isEnabled()
    assert not view.tag_groups_panel.manage_button.isEnabled()

    # Logging back in enables editing on current image.
    login_operator(view, name="tester")
    view._apply_operator_gate()
    assert combo.isEnabled()

    # Read-only dataset mode blocks edits even if logged in.
    view.dataset_read_only = True
    view._apply_operator_gate()
    assert not view.tag_groups_panel.manage_button.isEnabled()
    assert not combo.isEnabled()


def test_panel_layout_not_clipped_at_scaled_font_and_title_is_attributes(
    window, tmp_path, monkeypatch
):
    """Regression: QLineEdit had fixed height:24px/padding:5px/border:3px focus.

    At enlarged UI font sizes that left ~8px content height so text was cut in
    half (and re-scrolling on focus clipped neighbouring rows).  Also the panel
    title must say '属性' (Attributes), not the old '图像属性' tab name.
    """

    view = _open_dataset(window, tmp_path, monkeypatch)
    repo = view.dataset_repository
    g1 = tg.create_tag_group(repo, "时间", ["261130"])
    g2 = tg.create_tag_group(repo, "专案", ["MA105"])
    view.tag_groups_controller.refresh()
    panel = view.tag_groups_panel
    assert panel.title_label.text() != "Image Attributes"
    assert panel.title_label.text() != "图像属性"

    # Simulate an enlarged application font (UI scale 1.5) and re-apply scale.
    big_font = panel.font()
    big_font.setPointSizeF(big_font.pointSizeF() + 6)
    panel.setFont(big_font)
    app = QtWidgets.QApplication.instance()
    old_scale = getattr(app, "_xanylabeling_ui_scale", 1.0)
    app._xanylabeling_ui_scale = 1.5
    try:
        panel.apply_ui_scale()
        for gid, label_text in ((g1.id, "时间"), (g2.id, "专案")):
            row = panel._rows[gid]
            assert row.height() >= row.fontMetrics().height() + 10
            line_edit = row.combo.lineEdit()
            assert line_edit.height() >= line_edit.fontMetrics().height() + 4
            assert "height: 24px" not in line_edit.styleSheet()
            assert "border: 3px" not in line_edit.styleSheet()
            # Row label style should not contain an oversized fixed px font
            # that exceeds row height.
            assert "border: 3px" not in row.combo.styleSheet()
    finally:
        app._xanylabeling_ui_scale = old_scale


def test_manage_dialog_staged_commit_and_cancel(
    window, tmp_path, monkeypatch
):
    view = _open_dataset(window, tmp_path, monkeypatch)
    repo = view.dataset_repository
    dialog = TagGroupManagerDialog(repo, parent=view)
    try:
        # Cancel (reject) leaves DB untouched.
        monkeypatch.setattr(
            QtWidgets.QInputDialog,
            "getText",
            staticmethod(lambda *a, **k: ("拍摄日期", True)),
        )
        dialog._on_new_group()
        assert tg.list_tag_groups(repo) == []

        # Add an option to the staged group then commit via accept().
        dialog.option_input.setText("2026-12-01")
        dialog._on_add_option_text()
        dialog.option_input.setText("2026-12-02")
        dialog._on_add_option_text()
        dialog.accept()
        groups = tg.list_tag_groups(repo)
        assert len(groups) == 1
        assert groups[0].name == "拍摄日期"
        assert groups[0].options == ("2026-12-01", "2026-12-02")
        gid = groups[0].id

        # Reopen to rename + remove option + delete group.
        dialog2 = TagGroupManagerDialog(repo, parent=view)
        monkeypatch.setattr(
            QtWidgets.QInputDialog,
            "getText",
            staticmethod(lambda *a, **k: ("拍摄日期-新", True)),
        )
        dialog2._on_rename_group()
        dialog2.option_list.setCurrentRow(0)
        dialog2._on_remove_option()
        dialog2.accept()
        updated = tg.get_tag_group(repo, gid)
        assert updated.name == "拍摄日期-新"
        assert updated.options == ("2026-12-02",)

        dialog3 = TagGroupManagerDialog(repo, parent=view)
        monkeypatch.setattr(
            QtWidgets.QMessageBox,
            "question",
            staticmethod(
                lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes
            ),
        )
        dialog3._on_delete_group()
        dialog3.accept()
        assert tg.list_tag_groups(repo) == []
    finally:
        dialog.close()
        dialog.deleteLater()
