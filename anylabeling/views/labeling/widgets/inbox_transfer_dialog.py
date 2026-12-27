"""Inbox -> project dataset transfer dialog (T31).

The dialog collects one project dataset target and the transfer mode.  Move is
the default (the image leaves the inbox); ``copy`` keeps the inbox image and
adds a copy to the target.  The dialog performs no database or file work: the
caller plans, confirms conflicts and executes the transfer after acceptance.
"""

from __future__ import annotations

import os.path as osp

from PyQt6 import QtCore, QtWidgets

from ..utils.style import (
    FONT_SMALL,
    get_cancel_btn_style,
    get_export_option_style,
    get_ok_btn_style,
    qss_font,
)

MODE_MOVE = "move"
MODE_COPY = "copy"

#: Maximum selected image names listed in the header.
MAX_LISTED_NAMES = 5


class InboxTransferDialog(QtWidgets.QDialog):
    """Choose a project dataset target and move/copy mode for inbox images."""

    def __init__(
        self,
        parent=None,
        *,
        targets=None,
        selected_count=0,
        selected_names=None,
        default_mode=MODE_MOVE,
    ):
        super().__init__(parent)
        self._targets = []
        seen = set()
        for entry in targets or []:
            if not isinstance(entry, dict):
                entry = {
                    "uuid": getattr(entry, "uuid", ""),
                    "db_path": getattr(entry, "db_path", ""),
                    "root_path": getattr(entry, "root_path", ""),
                    "display_name": getattr(entry, "display_name", ""),
                    "last_opened_at": getattr(entry, "last_opened_at", ""),
                }
            target = {
                "uuid": str(entry.get("uuid") or ""),
                "db_path": str(entry.get("db_path") or ""),
                "root_path": str(
                    entry.get("root_path") or entry.get("root") or ""
                ),
                "display_name": str(
                    entry.get("display_name") or entry.get("name") or ""
                ),
                "last_opened_at": str(entry.get("last_opened_at") or ""),
            }
            if not target["root_path"] and target["db_path"]:
                target["root_path"] = osp.dirname(target["db_path"])
            if not target["display_name"]:
                target["display_name"] = (
                    osp.basename(target["root_path"].rstrip("\\/"))
                    or target["root_path"]
                )
            key = target["db_path"] or target["root_path"]
            if not key or key in seen:
                continue
            seen.add(key)
            self._targets.append(target)
        self._selected_count = int(selected_count or 0)
        self._selected_names = [
            str(name) for name in (selected_names or []) if name
        ]

        self.setWindowTitle(self.tr("Transfer to Project Dataset"))
        self.setMinimumWidth(560)
        self.resize(640, 520)
        self.setStyleSheet(get_export_option_style())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        self.selection_label = QtWidgets.QLabel(self)
        self.selection_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.selection_label.setWordWrap(True)
        layout.addWidget(self.selection_label)

        hint = QtWidgets.QLabel(
            self.tr(
                "Annotations, image tags, ownership and categories move with "
                "the image; categories are matched by name. The target dataset "
                "is not opened automatically, and the transfer ledger is not "
                "deleted automatically."
            ),
            self,
        )
        hint.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addWidget(
            QtWidgets.QLabel(self.tr("Target project dataset:"), self)
        )
        self.target_combo = QtWidgets.QComboBox(self)
        self.target_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        for target in self._targets:
            label = target["display_name"]
            if target["root_path"]:
                label = "%s  —  %s" % (label, target["root_path"])
            self.target_combo.addItem(label, dict(target))
            self.target_combo.setItemData(
                self.target_combo.count() - 1,
                target["root_path"],
                QtCore.Qt.ItemDataRole.ToolTipRole,
            )
        layout.addWidget(self.target_combo)

        self.target_path_label = QtWidgets.QLabel(self)
        self.target_path_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.target_path_label.setWordWrap(True)
        self.target_path_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.target_path_label.setStyleSheet(
            f"color: {self._theme_text_secondary()}; "
            + qss_font(FONT_SMALL)
        )
        layout.addWidget(self.target_path_label)

        layout.addWidget(QtWidgets.QLabel(self.tr("Mode:"), self))
        self.move_radio = QtWidgets.QRadioButton(
            self.tr("Move (default) — remove the image from the inbox"), self
        )
        self.copy_radio = QtWidgets.QRadioButton(
            self.tr("Copy — keep the source image in the inbox"), self
        )
        self.move_radio.setChecked(default_mode != MODE_COPY)
        self.copy_radio.setChecked(default_mode == MODE_COPY)
        layout.addWidget(self.move_radio)
        layout.addWidget(self.copy_radio)

        self.mode_hint_label = QtWidgets.QLabel(self)
        self.mode_hint_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.mode_hint_label.setWordWrap(True)
        layout.addWidget(self.mode_hint_label)

        self.conflict_hint = QtWidgets.QLabel(
            self.tr(
                "If the target already has the same image, nothing is "
                "overwritten: you can skip the conflict or add the inbox "
                "image under a new unique name."
            ),
            self,
        )
        self.conflict_hint.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.conflict_hint.setWordWrap(True)
        layout.addWidget(self.conflict_hint)

        layout.addStretch(1)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setContentsMargins(0, 12, 0, 0)
        buttons.setSpacing(8)
        self.cancel_button = QtWidgets.QPushButton(self.tr("Cancel"), self)
        self.cancel_button.setStyleSheet(get_cancel_btn_style())
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button = QtWidgets.QPushButton(self.tr("Transfer"), self)
        self.ok_button.setStyleSheet(get_ok_btn_style())
        self.ok_button.setDefault(True)
        self.ok_button.clicked.connect(self.accept)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        layout.addLayout(buttons)

        self._update_selection_label()
        self._update_mode_hint()
        self._update_target_path()
        self.target_combo.currentIndexChanged.connect(
            self._update_target_path
        )
        self.move_radio.toggled.connect(self._update_mode_hint)
        self.copy_radio.toggled.connect(self._update_mode_hint)
        self.target_combo.setFocus()

    @staticmethod
    def _theme_text_secondary():
        from ..utils.theme import get_theme

        return get_theme()["text_secondary"]

    def _update_selection_label(self):
        count = self._selected_count or len(self._selected_names)
        names = self._selected_names
        if not names:
            self.selection_label.setText(
                self.tr("Selected inbox images: %d") % count
            )
            return
        if len(names) <= MAX_LISTED_NAMES:
            preview = ", ".join(names)
        else:
            preview = "%s … (%d more)" % (
                ", ".join(names[:MAX_LISTED_NAMES]),
                len(names) - MAX_LISTED_NAMES,
            )
        self.selection_label.setText(
            self.tr("Selected inbox images (%d): %s") % (count, preview)
        )
        self.selection_label.setToolTip("\n".join(names))

    def _update_target_path(self, *_args):
        target = self.selected_target()
        if target is None or not target.get("root_path"):
            self.target_path_label.clear()
            return
        self.target_path_label.setText(
            self.tr("Target root: %s") % target["root_path"]
        )

    def _update_mode_hint(self, *_args):
        if self.copy_radio.isChecked():
            self.mode_hint_label.setText(
                self.tr(
                    "Copy keeps the inbox image and adds a copy to the target; "
                    "the ledger records the mode as copy."
                )
            )
        else:
            self.mode_hint_label.setText(
                self.tr(
                    "Move removes the image from the inbox after the target "
                    "write succeeds; the ledger records the mode as move."
                )
            )

    # -- results -----------------------------------------------------------
    def selected_target(self):
        data = self.target_combo.currentData()
        return dict(data) if data else None

    def selected_mode(self):
        return MODE_COPY if self.copy_radio.isChecked() else MODE_MOVE

    def select_target(self, db_path=None, root_path=None):
        """Select the matching target; True when found."""

        want_db = osp.normcase(osp.abspath(str(db_path))) if db_path else ""
        want_root = (
            osp.normcase(osp.abspath(str(root_path))) if root_path else ""
        )
        for index in range(self.target_combo.count()):
            target = self.target_combo.itemData(index) or {}
            target_db = str(target.get("db_path") or "")
            target_root = str(target.get("root_path") or "")
            if want_db and target_db and osp.normcase(
                osp.abspath(target_db)
            ) == want_db:
                self.target_combo.setCurrentIndex(index)
                return True
            if want_root and target_root and osp.normcase(
                osp.abspath(target_root)
            ) == want_root:
                self.target_combo.setCurrentIndex(index)
                return True
        return False

    def set_mode(self, mode):
        self.copy_radio.setChecked(str(mode) == MODE_COPY)
        self.move_radio.setChecked(str(mode) != MODE_COPY)

    def accept(self):  # noqa: N802 - Qt naming
        if self.selected_target() is None:
            return
        super().accept()
