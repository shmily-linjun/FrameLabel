"""Unified import destination dialog (T31).

Every single-image entry (``Open File``, drag & drop, ``Import Files``,
``Open Recent`` and ``--filename``) asks where a new image should go.  The
dialog only picks one destination: the current dataset (when one is open), the
default inbox, or a recent project dataset.  It never writes to a database,
never materializes the inbox and never switches the dataset - the caller
performs the import after the operator confirms.

The inbox row and the project list are passed in by the caller so this widget
stays independent of the registry/database state, except for the read-only
default inbox paths (``inbox_root``/``inbox_db_path`` never create folders).
"""

from __future__ import annotations

import os.path as osp

from PyQt6 import QtCore, QtWidgets

from anylabeling.services.dataset.inbox import (
    INBOX_DISPLAY_NAME,
    inbox_db_path,
    inbox_root,
)

from ..utils.style import (
    FONT_SMALL,
    get_cancel_btn_style,
    get_export_option_style,
    get_ok_btn_style,
    qss_font,
)

#: Maximum image names listed in the header before summarizing the rest.
MAX_LISTED_FILES = 5


def _path_key(path):
    if not path:
        return ""
    return osp.normcase(osp.abspath(str(path)))


class ImportDestinationDialog(QtWidgets.QDialog):
    """Pick one import destination for a batch of new image files."""

    def __init__(
        self,
        parent=None,
        *,
        files=None,
        project_datasets=None,
        current_dataset=None,
        inbox_target=None,
    ):
        super().__init__(parent)
        self._files = [str(path) for path in (files or []) if path]
        self._current = self._normalize_target(current_dataset, "current")
        self._inbox = self._normalize_target(inbox_target, "inbox")
        if self._inbox is None:
            self._inbox = self._default_inbox_target()
        self._projects = [
            self._normalize_target(entry, "project")
            for entry in (project_datasets or [])
        ]
        self._projects = [entry for entry in self._projects if entry is not None]

        self.setWindowTitle(self.tr("Import Destination"))
        self.setMinimumWidth(560)
        self.resize(640, 520)
        self.setStyleSheet(get_export_option_style())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        self.files_label = QtWidgets.QLabel(self)
        self.files_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.files_label.setWordWrap(True)
        layout.addWidget(self.files_label)

        hint = QtWidgets.QLabel(
            self.tr(
                "New images default to split \"none\", so training ignores "
                "them until you assign a split. Importing does not open the "
                "inbox automatically, and cancelling changes nothing."
            ),
            self,
        )
        hint.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addWidget(
            QtWidgets.QLabel(self.tr("Choose a destination:"), self)
        )
        self.list_widget = QtWidgets.QListWidget(self)
        self.list_widget.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )
        self.list_widget.setAlternatingRowColors(False)
        self.list_widget.setWordWrap(True)
        self.list_widget.setSpacing(2)
        layout.addWidget(self.list_widget, 1)

        self.path_label = QtWidgets.QLabel(self)
        self.path_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.path_label.setStyleSheet(
            f"color: {self._theme_text_secondary()}; "
            + qss_font(FONT_SMALL)
        )
        layout.addWidget(self.path_label)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setContentsMargins(0, 12, 0, 0)
        buttons.setSpacing(8)
        self.cancel_button = QtWidgets.QPushButton(self.tr("Cancel"), self)
        self.cancel_button.setStyleSheet(get_cancel_btn_style())
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button = QtWidgets.QPushButton(self.tr("Import Here"), self)
        self.ok_button.setStyleSheet(get_ok_btn_style())
        self.ok_button.setDefault(True)
        self.ok_button.clicked.connect(self.accept)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        layout.addLayout(buttons)

        self._populate()
        self.list_widget.currentItemChanged.connect(self._update_path_label)
        self._update_files_label()
        self._update_path_label()

    # -- construction helpers ---------------------------------------------
    @staticmethod
    def _normalize_target(entry, kind):
        if entry is None:
            return None
        if isinstance(entry, str):
            raw = {"kind": kind, "name": "", "root": entry, "db_path": ""}
        else:
            raw = dict(entry)
        root = str(raw.get("root") or raw.get("root_path") or "")
        target = {
            "kind": str(raw.get("kind") or kind),
            "name": str(raw.get("name") or raw.get("display_name") or ""),
            "root": root,
            "db_path": str(raw.get("db_path") or ""),
        }
        if not target["root"]:
            return None
        if not target["name"]:
            target["name"] = osp.basename(
                target["root"].rstrip("\\/")
            ) or target["root"]
        return target

    def _default_inbox_target(self):
        """Read-only inbox description; never creates folders or databases."""

        try:
            root = str(inbox_root())
            db_path = str(inbox_db_path())
        except Exception:  # noqa: BLE001 - the row is still listed
            root = db_path = ""
        return {
            "kind": "inbox",
            "name": INBOX_DISPLAY_NAME,
            "root": root,
            "db_path": db_path,
        }

    @staticmethod
    def _theme_text_secondary():
        from ..utils.theme import get_theme

        return get_theme()["text_secondary"]

    def _targets(self):
        """Ordered, de-duplicated destination rows.

        Current dataset first, then the default inbox, then recent project
        datasets.  The inbox is not listed twice when it is already open.
        """

        rows = []
        seen = set()

        def add(target):
            if target is None:
                return
            keys = {
                _path_key(target.get("root")),
                _path_key(target.get("db_path")),
            }
            keys.discard("")
            if keys & seen:
                return
            seen.update(keys)
            rows.append(target)

        add(self._current)
        add(self._inbox)
        for entry in self._projects:
            add(entry)
        return rows

    def _row_title(self, target):
        name = target.get("name") or ""
        kind = target.get("kind")
        if kind == "current":
            return self.tr("Current dataset: %s") % name
        if kind == "inbox":
            return self.tr("Default Inbox")
        return self.tr("Project dataset: %s") % name

    def _populate(self):
        self.list_widget.blockSignals(True)
        try:
            self.list_widget.clear()
            for target in self._targets():
                item = QtWidgets.QListWidgetItem(
                    "%s\n%s" % (self._row_title(target), target["root"])
                )
                item.setData(
                    QtCore.Qt.ItemDataRole.UserRole, dict(target)
                )
                item.setToolTip(target["root"])
                self.list_widget.addItem(item)
        finally:
            self.list_widget.blockSignals(False)

        default = self._default_index()
        if default is not None:
            self.list_widget.setCurrentRow(default)
        self.list_widget.setFocus()

    def _default_index(self):
        # The operator's current dataset wins; with no dataset open the
        # inbox is the safe default even when project datasets exist.
        desired = "current" if self._current is not None else "inbox"
        for row in range(self.list_widget.count()):
            data = self.list_widget.item(row).data(
                QtCore.Qt.ItemDataRole.UserRole
            )
            if data and data.get("kind") == desired:
                return row
        return 0 if self.list_widget.count() else None

    def _update_files_label(self):
        count = len(self._files)
        names = [osp.basename(path) for path in self._files]
        if not names:
            text = self.tr("No images selected.")
        elif count <= MAX_LISTED_FILES:
            text = self.tr("Images to import (%d): %s") % (
                count,
                ", ".join(names),
            )
        else:
            text = self.tr("Images to import (%d): %s … (%d more)") % (
                count,
                ", ".join(names[:MAX_LISTED_FILES]),
                count - MAX_LISTED_FILES,
            )
        self.files_label.setText(text)
        self.files_label.setToolTip("\n".join(self._files))

    def _update_path_label(self, *_args):
        target = self.selected_target()
        if target is None:
            self.path_label.clear()
            return
        if target.get("db_path"):
            self.path_label.setText(
                self.tr("Dataset database: %s") % target["db_path"]
            )
        else:
            self.path_label.setText(target["root"])

    # -- selection ---------------------------------------------------------
    def select_target(self, kind, root=None):
        """Select the row matching ``kind`` (and optional root); True if found."""

        want_kind = str(kind or "")
        want_root = _path_key(root) if root else ""
        for row in range(self.list_widget.count()):
            data = self.list_widget.item(row).data(
                QtCore.Qt.ItemDataRole.UserRole
            )
            if not data or data.get("kind") != want_kind:
                continue
            if want_root and _path_key(data.get("root")) != want_root:
                continue
            self.list_widget.setCurrentRow(row)
            return True
        return False

    def selected_target(self):
        item = self.list_widget.currentItem()
        if item is None:
            return None
        data = item.data(QtCore.Qt.ItemDataRole.UserRole)
        return dict(data) if data else None

    def accept(self):  # noqa: N802 - Qt naming
        if self.selected_target() is None:
            return
        super().accept()
