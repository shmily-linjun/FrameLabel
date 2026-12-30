"""Bridge between the ``TagGroupsPanel`` widget and dataset services.

Keeps Qt glue out of ``services/dataset/tag_groups.py`` while avoiding growing
``LabelingWidget`` with attribute-group orchestration methods.
"""

from __future__ import annotations

import os.path as osp
from datetime import datetime
from pathlib import Path

from PyQt6 import QtWidgets

from anylabeling.services.dataset import tag_groups as tg

from .utils.file_meta import FileMeta, normalize_state

TR_CONTEXT = "LabelingWidget"


class TagGroupsController:
    """Own attribute-group panel state for one ``LabelingWidget``."""

    def __init__(self, host):
        self.host = host
        self._editing_enabled = False
        self._active_filter = None  # {"group_id": int, "name": str, "issue": str}

    # -- lifecycle / gating ------------------------------------------------
    @property
    def panel(self):
        return getattr(self.host, "tag_groups_panel", None)

    def _editing_allowed(self):
        return bool(
            self._editing_enabled
            and not getattr(self.host, "dataset_read_only", False)
            and getattr(self.host, "dataset_repository", None) is not None
            and getattr(self.host, "dataset_root", None)
        )

    def set_editing_enabled(self, enabled):
        self._editing_enabled = bool(enabled)
        if self.panel is not None:
            self.panel.set_editing_enabled(self._editing_allowed())
        # A dataset switch/close invalidates any active file-table filter.
        self._active_filter = None
        self._sync_filter_banner()

    def reset_for_dataset_change(self):
        self._active_filter = None
        self._sync_filter_banner()

    def refresh(self):
        panel = self.panel
        repository = getattr(self.host, "dataset_repository", None)
        if panel is None:
            return
        if repository is None:
            panel.set_groups([], {})
            self.reset_for_dataset_change()
            panel.set_editing_enabled(False)
            return
        try:
            groups = tg.list_tag_groups(repository)
        except Exception:  # noqa: BLE001 - never break the sidebar
            groups = []
        current_tags = list(
            getattr(self.host, "other_data", {}).get("tags") or []
        )
        statuses = {}
        if getattr(self.host, "image_path", None):
            summary = tg.evaluate_image_group_status(current_tags, groups)
            statuses = {int(g.id): summary[g.id] for g in groups}
        panel.set_groups(groups, statuses)
        panel.set_editing_enabled(self._editing_allowed())
        self._sync_filter_banner()

    # -- writing a value ----------------------------------------------------
    def commit_group_value(self, group_id, value):
        """Set one attribute's value on the open image and save immediately."""

        repository = getattr(self.host, "dataset_repository", None)
        image_path = getattr(self.host, "image_path", None)
        if repository is None or not image_path:
            self.refresh()
            return False
        # Prompt login first (same gate as tag library clicks).
        if not self.host.operator_gate.ensure_operator():
            self.refresh()
            return False
        if not self._editing_allowed():
            self.refresh()
            return False
        group = tg.get_tag_group(repository, int(group_id))
        if group is None:
            self.refresh()
            return False
        clean_value = str(value or "").strip()
        if clean_value:
            try:
                group = tg.ensure_tag_group_options(
                    repository, group.id, [clean_value]
                )
            except Exception as exc:  # noqa: BLE001 - surfaced to operator
                QtWidgets.QMessageBox.warning(
                    self.host,
                    self.host.tr("Image Attributes"),
                    str(exc),
                )
                self.refresh()
                return False

        current = list(
            getattr(self.host, "other_data", {}).get("tags") or []
        )
        target = tg.replace_group_value(current, group, clean_value)
        self.host.other_data["tags"] = target
        if getattr(self.host, "image_tags_widget", None) is not None:
            self.host.image_tags_widget.set_tags(target)
        saved = self.host.save_labels(image_path)
        if not saved:
            # Roll back the in-memory tag edit when the write failed.
            self.host.other_data["tags"] = current
            self.host.image_tags_widget.set_tags(current)
            self.refresh()
            return False

        self.host.set_clean()
        if hasattr(self.host, "sync_review_controls"):
            self.host.sync_review_controls()
        self._refresh_file_row(image_path)
        if clean_value:
            self.host.status(
                self.host.tr("Attribute updated: %s = %s")
                % (group.name, clean_value)
            )
        else:
            self.host.status(
                self.host.tr("Attribute cleared: %s") % group.name
            )
        self.refresh()
        return True

    def _refresh_file_row(self, path):
        files = getattr(self.host, "files", None)
        if files is not None and hasattr(files, "row_of"):
            row = files.row_of(path)
            if row is not None and hasattr(files, "refresh_row"):
                files.refresh_row(row)

    # -- manage dialog ------------------------------------------------------
    def open_manage_dialog(self):
        if not self._editing_allowed():
            return
        if not self.host.operator_gate.ensure_operator():
            return
        repository = getattr(self.host, "dataset_repository", None)
        if repository is None:
            return
        from .widgets.tag_group_manager_dialog import (
            TagGroupManagerDialog,
        )

        dialog = TagGroupManagerDialog(repository, parent=self.host)
        try:
            accepted = dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted
        finally:
            dialog.deleteLater()
        if accepted:
            self._refresh_tag_library_cache()
            self.refresh()

    def _refresh_tag_library_cache(self):
        invalidate = getattr(self.host, "_invalidate_tag_library", None)
        if callable(invalidate):
            invalidate()

    # -- missing / conflict file-list filter (Method A) ---------------------
    def apply_issue_filter(self, group_id, issue):
        """Filter the file table to images missing/conflicting on a group."""

        repository = getattr(self.host, "dataset_repository", None)
        root = getattr(self.host, "dataset_root", None)
        if repository is None or not root:
            return
        # Clear any active text search first so filtering always evaluates
        # over the whole dataset (predictable "find all omissions" semantics).
        file_search = getattr(self.host, "file_search", None)
        if file_search is not None and file_search.text():
            file_search.blockSignals(True)
            try:
                file_search.clear()
            finally:
                file_search.blockSignals(False)
            self.host.import_image_folder(self.host.last_open_dir, load=False)

        group = tg.get_tag_group(repository, int(group_id))
        if group is None:
            return
        matched_ids = tg.filter_image_ids_by_group_issue(
            repository, group.id, issue
        )
        id_set = set(matched_ids)
        paths = []
        for row in repository.image_summaries():
            if int(row["id"]) in id_set:
                paths.append(osp.normpath(osp.join(root, row["rel_path"])))

        self._rebuild_file_table_with_paths(paths)
        group_name = group.name
        issue_label = (
            self.host.tr("missing")
            if issue == "missing"
            else self.host.tr("conflicting")
        )
        self._active_filter = {
            "group_id": group.id,
            "name": group_name,
            "issue": issue,
        }
        self.host.status(
            self.host.tr("Filtered %s (%s): %d images. Use Manage/rows menu or Clear Filter to reset.")
            % (group_name, issue_label, len(paths)),
            delay=8000,
        )
        self._sync_filter_banner()

    def clear_issue_filter(self):
        """Restore the full dataset rows in the file table."""

        self._active_filter = None
        file_search = getattr(self.host, "file_search", None)
        search_text = file_search.text().strip() if file_search else ""
        self._rebuild_file_table_with_paths(None)
        if search_text and self.host.last_open_dir:
            self.host.file_search_changed()
        self._sync_filter_banner()
        self.host.status(self.host.tr("File list filter cleared"))

    def _rebuild_file_table_with_paths(self, paths_or_none):
        """Replace file-table rows without re-opening the dataset DB."""

        host = self.host
        repository = host.dataset_repository
        root = Path(str(host.dataset_root))
        table = host.file_list_widget
        host._clear_file_list()
        table.blockSignals(True)
        try:
            wanted = (
                {osp.normcase(p) for p in paths_or_none}
                if paths_or_none is not None
                else None
            )
            for row in repository.image_summaries():
                file_path = str(root / row["rel_path"])
                if wanted is not None and osp.normcase(
                    osp.normpath(file_path)
                ) not in wanted:
                    continue
                meta = FileMeta(
                    True,
                    int(row["object_count"]),
                    row["split"],
                    _import_timestamp(row["imported_at"]),
                    tuple(row["tags"]),
                    str(row.get("editor") or ""),
                    normalize_state(row.get("state")),
                )
                host.files.append_db_row(file_path, meta)
            fill_names = getattr(table, "fill_name_column", None)
            if callable(fill_names):
                fill_names()
            host.toggle_actions(table.count() > 0)
        finally:
            table.blockSignals(False)
        host.files.request_visible_thumbnails()
        host._refresh_statistics_if_visible()
        self._refresh_tag_library_cache()

        if table.count() > 0:
            host._no_selection_slot = True
            try:
                current = osp.normcase(str(host.filename)) if host.filename else None
                target_row = 0
                if current is not None:
                    mapped = host.fn_to_index.get(str(host.filename))
                    if mapped is None:
                        # Match by normalized path (host.filename spelling may vary).
                        for r in range(table.rowCount()):
                            cand = host.files.path_at(r)
                            if cand and osp.normcase(cand) == current:
                                target_row = r
                                break
                    else:
                        target_row = mapped
                table.setCurrentCell(target_row, 0)
            finally:
                host._no_selection_slot = False
            selected = table.item(target_row, 0)
            filename = (
                host.files.path_at(target_row) or (selected.text() if selected else "")
            )
            if filename:
                host.load_file(filename)
        self.refresh()

    def _sync_filter_banner(self):
        panel = self.panel
        if panel is None:
            return
        if self._active_filter is None:
            panel.set_filter_status("", active=False)
            return
        info = self._active_filter
        label = (
            self.host.tr("missing")
            if info["issue"] == "missing"
            else self.host.tr("conflicting")
        )
        text = self.host.tr("Filter: %s (%s) — Clear") % (info["name"], label)
        panel.set_filter_status(text, active=True)


def _import_timestamp(value) -> float:
    if not isinstance(value, str) or not value:
        return 0.0
    try:
        return datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).timestamp()
    except (OSError, OverflowError, TypeError, ValueError):
        return 0.0
