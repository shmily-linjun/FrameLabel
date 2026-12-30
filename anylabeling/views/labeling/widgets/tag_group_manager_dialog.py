"""Manage dataset single-select tag groups (image attributes).

All edits are staged inside the dialog and committed to ``tag_group`` on OK;
Cancel leaves the database untouched.  Removing an option from the candidate
list or deleting a group never deletes tags from images.
"""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from anylabeling.services.dataset import tag_groups as tg

from ..utils.style import (
    get_cancel_btn_style,
    get_compact_button_style,
    get_dialog_style,
)
from .base_dialog import BaseDialog


class TagGroupManagerDialog(BaseDialog):
    """Create, rename, reorder groups and edit their candidate tag lists."""

    def __init__(self, repository, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Manage Image Attributes"))
        self.resize(680, 500)
        self.setStyleSheet(get_dialog_style())
        self._repo = repository
        # Each staged group: {"key": int|"new:N", "id": int|None, "name": str, "options": list[str]}
        self._groups: list[dict] = []
        self._original_ids: set[int] = set()
        self._new_counter = 0
        self._current_key = None
        self._updating = False
        self._library_tags: list[str] = []

        self._load_from_repo()

        layout = QtWidgets.QHBoxLayout()
        layout.setSpacing(12)

        # -- left: groups ---------------------------------------------------
        left = QtWidgets.QVBoxLayout()
        left.addWidget(QtWidgets.QLabel(self.tr("Attribute groups")))
        self.group_list = QtWidgets.QListWidget(self)
        self.group_list.currentRowChanged.connect(self._on_group_selected)
        left.addWidget(self.group_list, 1)

        left_buttons_1 = QtWidgets.QHBoxLayout()
        self.new_button = QtWidgets.QPushButton(self.tr("New"))
        self.new_button.clicked.connect(self._on_new_group)
        self.rename_button = QtWidgets.QPushButton(self.tr("Rename"))
        self.rename_button.clicked.connect(self._on_rename_group)
        left_buttons_1.addWidget(self.new_button)
        left_buttons_1.addWidget(self.rename_button)
        left.addLayout(left_buttons_1)

        left_buttons_2 = QtWidgets.QHBoxLayout()
        self.up_button = QtWidgets.QPushButton(self.tr("Move Up"))
        self.up_button.clicked.connect(lambda: self._move_group(-1))
        self.down_button = QtWidgets.QPushButton(self.tr("Move Down"))
        self.down_button.clicked.connect(lambda: self._move_group(1))
        self.delete_group_button = QtWidgets.QPushButton(self.tr("Delete Group"))
        self.delete_group_button.clicked.connect(self._on_delete_group)
        for btn in (self.delete_group_button, self.up_button, self.down_button):
            btn.setStyleSheet(get_cancel_btn_style())
        left_buttons_2.addWidget(self.delete_group_button)
        left_buttons_2.addWidget(self.up_button)
        left_buttons_2.addWidget(self.down_button)
        left.addLayout(left_buttons_2)
        layout.addLayout(left, 2)

        # -- right: options --------------------------------------------------
        right = QtWidgets.QVBoxLayout()
        right.addWidget(
            QtWidgets.QLabel(
                self.tr(
                    "Candidate tags (options are single-select per image):"
                )
            )
        )
        self.option_list = QtWidgets.QListWidget(self)
        self.option_list.currentRowChanged.connect(self._sync_option_buttons)
        right.addWidget(self.option_list, 1)

        add_row = QtWidgets.QHBoxLayout()
        self.option_input = QtWidgets.QLineEdit(self)
        self.option_input.setPlaceholderText(self.tr("New tag value…"))
        self.option_input.returnPressed.connect(self._on_add_option_text)
        add_option_btn = QtWidgets.QPushButton(self.tr("Add"))
        add_option_btn.setStyleSheet(get_compact_button_style())
        add_option_btn.clicked.connect(self._on_add_option_text)
        add_row.addWidget(self.option_input, 1)
        add_row.addWidget(add_option_btn)
        right.addLayout(add_row)

        lib_row = QtWidgets.QHBoxLayout()
        self.library_combo = QtWidgets.QComboBox(self)
        self.library_combo.setEditable(True)
        completer = self.library_combo.completer()
        if completer is not None:
            completer.setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
            completer.setCaseSensitivity(
                QtCore.Qt.CaseSensitivity.CaseInsensitive
            )
        self._reload_library_tags()
        add_from_library_btn = QtWidgets.QPushButton(
            self.tr("Add from Tag Library")
        )
        add_from_library_btn.setStyleSheet(get_compact_button_style())
        add_from_library_btn.clicked.connect(self._on_add_from_library)
        lib_row.addWidget(self.library_combo, 1)
        lib_row.addWidget(add_from_library_btn)
        right.addLayout(lib_row)

        opt_buttons = QtWidgets.QHBoxLayout()
        self.remove_option_button = QtWidgets.QPushButton(
            self.tr("Remove Selected")
        )
        self.remove_option_button.clicked.connect(self._on_remove_option)
        opt_up = QtWidgets.QPushButton(self.tr("Up"))
        opt_up.clicked.connect(lambda: self._move_option(-1))
        opt_down = QtWidgets.QPushButton(self.tr("Down"))
        opt_down.clicked.connect(lambda: self._move_option(1))
        for btn in (
            self.remove_option_button,
            opt_up,
            opt_down,
        ):
            btn.setStyleSheet(get_cancel_btn_style())
        opt_buttons.addWidget(self.remove_option_button)
        opt_buttons.addStretch(1)
        opt_buttons.addWidget(opt_up)
        opt_buttons.addWidget(opt_down)
        right.addLayout(opt_buttons)
        layout.addLayout(right, 3)

        self.body.addLayout(layout)
        self.add_label(
            self.tr(
                "Note: deleting a group or removing a candidate option only "
                "changes this grouping; existing tags on images are kept."
            )
        )
        self.add_buttons()

        self._reload_group_list(select_first=True)

    def _load_from_repo(self):
        for group in tg.list_tag_groups(self._repo):
            self._groups.append(
                {
                    "key": group.id,
                    "id": group.id,
                    "name": group.name,
                    "options": list(group.options),
                }
            )
            self._original_ids.add(group.id)

    def _reload_library_tags(self):
        try:
            self._library_tags = [
                row["tag"] for row in self._repo.tag_counts()
            ]
        except Exception:  # noqa: BLE001 - repository double
            self._library_tags = []
        self.library_combo.clear()
        self.library_combo.addItems(self._library_tags)
        self.library_combo.setCurrentIndex(-1)
        if self.library_combo.lineEdit() is not None:
            self.library_combo.lineEdit().setText("")

    # -- group list helpers -----------------------------------------------
    def _current_group(self) -> dict | None:
        for item in self._groups:
            if item["key"] == self._current_key:
                return item
        return None

    def _reload_group_list(self, select_first=False, keep_key=None):
        target_key = keep_key if keep_key is not None else self._current_key
        self._updating = True
        try:
            self.group_list.clear()
            for item in self._groups:
                self.group_list.addItem(item["name"])
            row = -1
            if target_key is not None:
                for index, item in enumerate(self._groups):
                    if item["key"] == target_key:
                        row = index
                        break
            if row < 0 and (select_first or self._groups):
                row = 0 if self._groups else -1
            self.group_list.setCurrentRow(row)
        finally:
            self._updating = False
        self._current_key = (
            self._groups[row]["key"] if 0 <= row < len(self._groups) else None
        )
        self._render_options()

    def _on_group_selected(self, row):
        if self._updating:
            return
        if 0 <= row < len(self._groups):
            self._current_key = self._groups[row]["key"]
        else:
            self._current_key = None
        self._render_options()

    def _render_options(self):
        group = self._current_group()
        enabled = group is not None
        self.option_list.blockSignals(True)
        try:
            self.option_list.clear()
            if group is not None:
                self.option_list.addItems(group["options"])
        finally:
            self.option_list.blockSignals(False)
        for widget in (
            self.option_input,
            self.remove_option_button,
            self.rename_button,
            self.delete_group_button,
        ):
            widget.setEnabled(enabled)
        self._sync_option_buttons()

    def _sync_option_buttons(self, *_args):
        has_item = self.option_list.currentRow() >= 0
        self.remove_option_button.setEnabled(has_item)

    def _on_new_group(self):
        number = 1
        existing_names = {item["name"] for item in self._groups}
        base = self.tr("New Attribute")
        while f"{base} {number}" in existing_names:
            number += 1
        name, ok = QtWidgets.QInputDialog.getText(
            self,
            self.tr("New Image Attribute"),
            self.tr("Attribute name:"),
            text=f"{base} {number}" if number > 1 else base,
        )
        if not ok:
            return
        try:
            clean = tg.normalize_tag_group_name(name)
        except tg.TagGroupError as exc:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        if clean in existing_names:
            QtWidgets.QMessageBox.warning(
                self,
                self.windowTitle(),
                self.tr("An attribute named '%s' already exists.") % clean,
            )
            return
        self._new_counter += 1
        key = f"new:{self._new_counter}"
        self._groups.append(
            {"key": key, "id": None, "name": clean, "options": []}
        )
        self._current_key = key
        self._reload_group_list(keep_key=key)

    def _on_rename_group(self):
        group = self._current_group()
        if group is None:
            return
        name, ok = QtWidgets.QInputDialog.getText(
            self,
            self.tr("Rename Image Attribute"),
            self.tr("Attribute name:"),
            text=group["name"],
        )
        if not ok:
            return
        try:
            clean = tg.normalize_tag_group_name(name)
        except tg.TagGroupError as exc:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        for other in self._groups:
            if other["key"] != group["key"] and other["name"] == clean:
                QtWidgets.QMessageBox.warning(
                    self,
                    self.windowTitle(),
                    self.tr("An attribute named '%s' already exists.") % clean,
                )
                return
        group["name"] = clean
        self._reload_group_list(keep_key=group["key"])

    def _on_delete_group(self):
        group = self._current_group()
        if group is None:
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            self.tr("Delete Image Attribute"),
            self.tr(
                "Delete the attribute group '%s'? Tags on images will be kept."
            )
            % group["name"],
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self._groups = [g for g in self._groups if g["key"] != group["key"]]
        self._current_key = None
        self._reload_group_list(select_first=True)

    def _move_group(self, delta):
        group = self._current_group()
        if group is None:
            return
        index = self._groups.index(group)
        target = index + delta
        if not (0 <= target < len(self._groups)):
            return
        self._groups[index], self._groups[target] = (
            self._groups[target],
            self._groups[index],
        )
        self._reload_group_list(keep_key=group["key"])

    # -- option helpers ----------------------------------------------------
    def _append_option(self, text):
        group = self._current_group()
        if group is None:
            return
        options = tg.normalize_tag_group_options([text])
        if not options:
            return
        clean = options[0]
        if clean in group["options"]:
            QtWidgets.QMessageBox.information(
                self,
                self.windowTitle(),
                self.tr("Tag '%s' is already in the list.") % clean,
            )
            return
        group["options"].append(clean)
        self._render_options()
        items = self.option_list.findItems(
            clean, QtCore.Qt.MatchFlag.MatchExactly
        )
        if items:
            self.option_list.setCurrentItem(items[0])

    def _on_add_option_text(self):
        text = self.option_input.text().strip()
        if not text:
            return
        self._append_option(text)
        self.option_input.clear()

    def _on_add_from_library(self):
        text = self.library_combo.currentText().strip()
        if not text:
            return
        self._append_option(text)

    def _on_remove_option(self):
        group = self._current_group()
        row = self.option_list.currentRow()
        if group is None or not (0 <= row < len(group["options"])):
            return
        group["options"].pop(row)
        self._render_options()

    def _move_option(self, delta):
        group = self._current_group()
        row = self.option_list.currentRow()
        if group is None:
            return
        options = group["options"]
        target = row + delta
        if not (0 <= row < len(options)) or not (0 <= target < len(options)):
            return
        options[row], options[target] = options[target], options[row]
        self._render_options()
        self.option_list.setCurrentRow(target)

    # -- commit ------------------------------------------------------------
    def validate(self):
        names = [item["name"] for item in self._groups]
        if len(names) != len(set(names)):
            return self.tr("Attribute names must be unique.")
        return ""

    def accept(self):  # noqa: N802 - Qt naming
        error = self.validate()
        if error:
            QtWidgets.QMessageBox.warning(
                self, self.windowTitle(), error
            )
            return
        try:
            self._commit()
        except Exception as exc:  # noqa: BLE001 - keep dialog open
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        QtWidgets.QDialog.accept(self)

    def _commit(self):
        kept_ids = {g["id"] for g in self._groups if g["id"] is not None}
        for original_id in self._original_ids - kept_ids:
            tg.delete_tag_group(self._repo, original_id)

        for order, item in enumerate(self._groups):
            if item["id"] is None:
                created = tg.create_tag_group(
                    self._repo,
                    item["name"],
                    item["options"],
                    sort_index=order,
                )
                item["id"] = created.id
            else:
                existing = tg.get_tag_group(self._repo, item["id"])
                if existing is None:
                    continue
                if existing.name != item["name"]:
                    tg.rename_tag_group(
                        self._repo, item["id"], item["name"]
                    )
                if tuple(existing.options) != tuple(item["options"]):
                    tg.update_tag_group_options(
                        self._repo, item["id"], item["options"]
                    )
        tg.reorder_tag_groups(
            self._repo, [item["id"] for item in self._groups]
        )
