"""Recycle bin dialog for dataset mode.

Images deleted in DB mode are soft-deleted in ``image_file`` and moved to
``<dataset>/.trash/<image_id>/``.  This dialog lists those rows and offers
restore / permanent delete / empty.  It deliberately only touches DB mode;
JSON mode keeps the legacy ``_delete_`` folder behavior.
"""

from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import QCoreApplication

from anylabeling.services.dataset.maintenance import (
    MaintenanceError,
    MaintenanceGuard,
    purge_trash_items,
    restore_trash_items,
)
from anylabeling.services.identity.session import get_operator_service

TRANSLATION_CONTEXT = "TrashDialog"


class TrashDialog(QtWidgets.QDialog):
    def __init__(
        self,
        host=None,
        parent=None,
        *,
        repository=None,
        root=None,
        operator_service=None,
        read_only: bool = False,
    ):
        super().__init__(parent)
        self.host = host
        self.repository = (
            repository
            if repository is not None
            else getattr(host, "dataset_repository", None)
        )
        self.root = Path(root if root is not None else host.dataset_root)
        self.operator_service = operator_service or getattr(
            host, "operator_service", None
        )
        self.read_only = bool(read_only)
        self.changed = False
        self._preview_path = None
        self.setWindowTitle(self._tr("Recycle Bin"))
        self.resize(880, 460)
        self._build_ui()
        self.refresh()

    def _tr(self, text):
        return QtCore.QCoreApplication.translate(TRANSLATION_CONTEXT, text)

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(self)
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels(
            [self._tr("Image"), self._tr("Deleted at")]
        )
        self.table.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
        )

        # A preview is required to judge "restore or purge": the list alone
        # gives no idea what the image looks like (fork.75).
        splitter = QtWidgets.QSplitter(
            QtCore.Qt.Orientation.Horizontal, self
        )
        splitter.addWidget(self.table)
        preview = QtWidgets.QWidget(self)
        preview_layout = QtWidgets.QVBoxLayout(preview)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        self.preview = QtWidgets.QLabel(preview)
        self.preview.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(220, 180)
        self.preview.setStyleSheet(
            "QLabel { border: 1px solid palette(mid); }"
        )
        self.preview.setText(self._tr("Select an image to preview it"))
        preview_layout.addWidget(self.preview, 1)
        self.preview_info = QtWidgets.QLabel(preview)
        self.preview_info.setWordWrap(True)
        self.preview_info.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        preview_layout.addWidget(self.preview_info)
        open_button = QtWidgets.QPushButton(self._tr("Open Folder"), preview)
        open_button.clicked.connect(self._open_folder)
        preview_layout.addWidget(open_button)
        splitter.addWidget(preview)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)

        buttons = QtWidgets.QHBoxLayout()
        self.restore_button = QtWidgets.QPushButton(self._tr("Restore"))
        self.purge_button = QtWidgets.QPushButton(
            self._tr("Delete Permanently")
        )
        self.empty_button = QtWidgets.QPushButton(self._tr("Empty Recycle Bin"))
        close_button = QtWidgets.QPushButton(self._tr("Close"))
        buttons.addWidget(self.restore_button)
        buttons.addWidget(self.purge_button)
        buttons.addWidget(self.empty_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self.restore_button.clicked.connect(self._restore)
        self.purge_button.clicked.connect(self._purge)
        self.empty_button.clicked.connect(self._empty)
        close_button.clicked.connect(self.accept)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.itemSelectionChanged.connect(self._show_preview)
        self.refresh()

    def _rows(self):
        return self.repository.list_trash()

    def refresh(self):
        rows = self._rows()
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(0)
            self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                name = QtWidgets.QTableWidgetItem(row["rel_path"])
                name.setData(QtCore.Qt.ItemDataRole.UserRole, row["id"])
                self.table.setItem(index, 0, name)
                deleted = QtWidgets.QTableWidgetItem(
                    row.get("deleted_at") or ""
                )
                self.table.setItem(index, 1, deleted)
        finally:
            self.table.blockSignals(False)
        self._update_buttons()

    def _selected(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None

    def _show_preview(self):
        """Load the selected image from the trash folder (fork.75)."""

        image_id = self._selected()
        if image_id is None:
            self.preview.clear()
            self.preview.setText(self._tr("Select an image to preview it"))
            self.preview_info.clear()
            self._preview_path = None
            return
        image = self._image(image_id)
        if image is None:
            self.preview.clear()
            self.preview.setText(self._tr("The database row is gone"))
            self.preview_info.clear()
            return
        candidates = [
            self._trash_file(image_id, image),
            self.root / image["rel_path"],
        ]
        path = next(
            (candidate for candidate in candidates if candidate.is_file()),
            None,
        )
        self._preview_path = path
        if path is None:
            self.preview.clear()
            self.preview.setText(
                self._tr("The trashed file is missing")
            )
        else:
            pixmap = QtGui.QPixmap(str(path))
            if pixmap.isNull():
                self.preview.clear()
                self.preview.setText(self._tr("Preview unavailable"))
            else:
                self.preview.setPixmap(
                    pixmap.scaled(
                        self.preview.size(),
                        QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                        QtCore.Qt.TransformationMode.SmoothTransformation,
                    )
                )
        self.preview_info.setText(
            self._tr("Path: %s") % image["rel_path"]
            + "\n"
            + self._tr("Split: %s") % self._split_label(image.get("split"))
            + "\n"
            + self._tr("Deleted at: %s")
            % (image.get("deleted_at") or "-")
        )

    def _split_label(self, split):
        mapping = {
            "train": self._tr("Train"),
            "val": self._tr("Val"),
            "test": self._tr("Test"),
            "none": self._tr("None"),
        }
        return mapping.get(str(split or "none"), str(split or "none"))

    def _open_folder(self):
        if self._preview_path is None:
            return
        QtGui.QDesktopServices.openUrl(
            QtCore.QUrl.fromLocalFile(str(self._preview_path.parent))
        )

    def _update_buttons(self):
        enabled = self._selected() is not None
        self.restore_button.setEnabled(enabled)
        self.purge_button.setEnabled(enabled)
        self.empty_button.setEnabled(self.table.rowCount() > 0)

    def _image(self, image_id):
        return self.repository.get_image(image_id, include_deleted=True)

    def _trash_file(self, image_id, image):
        return self.root / ".trash" / str(image_id) / Path(image["rel_path"]).name

    def _maintenance_guard(self) -> MaintenanceGuard:
        service = self.operator_service or get_operator_service()
        session = getattr(service, "session", None)
        operator = getattr(session, "operator", None) if session else None
        return MaintenanceGuard(
            read_only=bool(
                self.read_only
                or getattr(self.host, "dataset_read_only", False)
            ),
            operator_id=getattr(operator, "id", None),
            operator_name=getattr(operator, "name", "") or "",
            require_login=True,
        )

    def _write_guard_blocked(self, kind_title) -> bool:
        """Run interactive UI guard checks before calling the service."""

        guard = self._maintenance_guard()
        if guard.read_only:
            QtWidgets.QMessageBox.warning(
                self,
                self._tr(kind_title),
                QCoreApplication.translate(
                    "LabelingWidget",
                    "Read-only window: take over editing first.",
                ),
            )
            return True
        if guard.operator_id is None:
            ensure = getattr(self.host, "_ensure_operator", None)
            if ensure is not None:
                if not ensure():
                    return True
                guard = self._maintenance_guard()
            if guard.operator_id is None:
                QtWidgets.QMessageBox.warning(
                    self,
                    QCoreApplication.translate(
                        "DatasetCenterWindow", "Login required"
                    ),
                    QCoreApplication.translate(
                        "DatasetCenterWindow",
                        "Please log in before changing a dataset.",
                    ),
                )
                return True
        return False

    def _restore(self):
        image_id = self._selected()
        if image_id is None:
            return
        if self._write_guard_blocked("Restore failed"):
            return
        image = self._image(image_id)
        if image is None:
            self.refresh()
            return
        try:
            result = restore_trash_items(
                self.repository,
                self.root,
                [image_id],
                guard=self._maintenance_guard(),
            )
        except MaintenanceError as exc:
            QtWidgets.QMessageBox.warning(
                self,
                self._tr("Restore failed"),
                exc.detail or str(exc),
            )
            return
        item = result.items[0]
        if not item.ok:
            if item.code == "trash_file_missing":
                message = self._tr("The trashed file is missing: %s") % (
                    item.source_path
                )
            elif item.code == "target_exists":
                message = self._tr("The original path already exists: %s") % (
                    item.target_path
                )
            else:
                message = item.detail
            QtWidgets.QMessageBox.warning(
                self, self._tr("Restore failed"), message
            )
            return
        self.changed = True
        self.refresh()

    def _purge(self):
        image_id = self._selected()
        if image_id is None:
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            self._tr("Delete Permanently"),
            self._tr("Permanently delete this image? This cannot be undone."),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        if self._write_guard_blocked("Delete Permanently"):
            return
        try:
            result = purge_trash_items(
                self.repository,
                self.root,
                [image_id],
                guard=self._maintenance_guard(),
            )
        except MaintenanceError as exc:
            if exc.code in ("read_only", "login_required"):
                QtWidgets.QMessageBox.warning(
                    self,
                    self._tr("Delete Permanently"),
                    exc.detail or str(exc),
                )
                return
            QtWidgets.QMessageBox.warning(
                self,
                self._tr("Delete Permanently"),
                self._tr("The database row could not be deleted."),
            )
            return
        if result.failed:
            QtWidgets.QMessageBox.warning(
                self,
                self._tr("Delete Permanently"),
                self._tr("The database row could not be deleted."),
            )
            return
        self.changed = True
        self.refresh()

    def _empty(self):
        if self.table.rowCount() == 0:
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            self._tr("Empty Recycle Bin"),
            self._tr("Permanently delete every trashed image?"),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        if self._write_guard_blocked("Empty Recycle Bin"):
            return
        rows = self._rows()
        try:
            result = purge_trash_items(
                self.repository,
                self.root,
                [row["id"] for row in rows],
                guard=self._maintenance_guard(),
            )
            failed = bool(result.failed)
        except MaintenanceError as exc:
            if exc.code in ("read_only", "login_required"):
                QtWidgets.QMessageBox.warning(
                    self,
                    self._tr("Empty Recycle Bin"),
                    exc.detail or str(exc),
                )
                return
            failed = True
        self.changed = True
        self.refresh()
        if failed:
            QtWidgets.QMessageBox.warning(
                self,
                self._tr("Empty Recycle Bin"),
                self._tr("Some database rows could not be deleted."),
            )
