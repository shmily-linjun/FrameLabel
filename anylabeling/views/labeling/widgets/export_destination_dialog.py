"""Shared export destination widgets.

The export destination is independent of the dataset format: it is a parent
folder plus one dataset name.  Format controllers inject their own options into
``content_layout`` and keep the format-specific writing logic; the dialog knows
nothing about YOLO/COCO/VOC/DOTA/MOT.
"""

from __future__ import annotations

import os.path as osp

from PyQt6 import QtWidgets
from PyQt6.QtCore import QCoreApplication, Qt

from anylabeling.services.export.destination import (
    DESTINATION_CONTAINS_SOURCE,
    DESTINATION_IS_DIRECTORY,
    DESTINATION_INSIDE_SOURCE,
    DESTINATION_IS_FILE,
    EMPTY_DESTINATION,
    EMPTY_NAME,
    EMPTY_PARENT,
    INVALID_NAME,
    NAME_RESERVED,
    NAME_TOO_LONG,
    NAME_TRAILING_DOT_OR_SPACE,
    PARENT_NOT_DIRECTORY,
    DestinationError,
    destination_path,
    directory_state,
    file_destination_path,
    file_state,
    prepare_destination,
    prepare_file_destination,
    validate_dataset_name,
    validate_destination_path,
    validate_file_destination_path,
    validate_file_name,
    validate_parent,
)
from anylabeling.views.file_dialogs import choose_directory
from anylabeling.views.labeling.utils.style import (
    get_cancel_btn_style,
    get_export_option_style,
    get_msg_box_style,
    get_ok_btn_style,
)


class ExportDestinationDialog(QtWidgets.QDialog):
    """Collects parent + dataset name and previews the final directory."""

    def __init__(
        self,
        parent,
        *,
        source_root,
        parent_dir,
        dataset_name,
        file_mode=False,
    ):
        super().__init__(parent)
        self._source_root = source_root
        self._file_mode = bool(file_mode)
        self.setWindowTitle(self.tr("Export options"))
        self.setMinimumWidth(500)
        self.setStyleSheet(get_export_option_style())

        self._layout = QtWidgets.QVBoxLayout(self)
        self._layout.setContentsMargins(24, 24, 24, 24)
        self._layout.setSpacing(16)

        self._layout.addWidget(
            QtWidgets.QLabel(self.tr("Export location (parent folder)"))
        )
        parent_row = QtWidgets.QHBoxLayout()
        parent_row.setSpacing(8)
        self.parent_edit = QtWidgets.QLineEdit(parent_dir or "")
        self.parent_edit.setPlaceholderText(
            self.tr("Select Export Directory")
        )
        self.browse_button = QtWidgets.QPushButton(self.tr("Browse"))
        self.browse_button.setStyleSheet(get_cancel_btn_style())
        self.browse_button.clicked.connect(self._browse)
        parent_row.addWidget(self.parent_edit)
        parent_row.addWidget(self.browse_button)
        self._layout.addLayout(parent_row)

        self._layout.addWidget(
            QtWidgets.QLabel(
                self.tr("File name") if self._file_mode else self.tr("Dataset name")
            )
        )
        self.name_edit = QtWidgets.QLineEdit(dataset_name or "")
        self._layout.addWidget(self.name_edit)

        self.preview_label = QtWidgets.QLabel()
        self.preview_label.setTextFormat(Qt.TextFormat.PlainText)
        self.preview_label.setWordWrap(True)
        self.preview_label.setStyleSheet(
            f"color: {self._theme_text_secondary()}; font-size: 12px;"
        )
        self._layout.addWidget(self.preview_label)

        self.error_label = QtWidgets.QLabel()
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(
            f"color: {self._theme_error()}; font-size: 12px;"
        )
        self._layout.addWidget(self.error_label)

        self.content_layout = QtWidgets.QVBoxLayout()
        self._layout.addLayout(self.content_layout)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setContentsMargins(0, 16, 0, 0)
        buttons.setSpacing(8)
        cancel_button = QtWidgets.QPushButton(self.tr("Cancel"))
        cancel_button.setStyleSheet(get_cancel_btn_style())
        cancel_button.clicked.connect(self.reject)
        ok_button = QtWidgets.QPushButton(self.tr("OK"))
        ok_button.setStyleSheet(get_ok_btn_style())
        ok_button.clicked.connect(self.accept)
        buttons.addStretch()
        buttons.addWidget(cancel_button)
        buttons.addWidget(ok_button)
        self._layout.addLayout(buttons)

        self.parent_edit.textChanged.connect(self._refresh_preview)
        self.name_edit.textChanged.connect(self._refresh_preview)
        self._refresh_preview()

    @staticmethod
    def _theme_text_secondary():
        from anylabeling.views.labeling.utils.theme import get_theme

        return get_theme()["text_secondary"]

    @staticmethod
    def _theme_error():
        from anylabeling.views.labeling.utils.theme import get_theme

        return get_theme().get("error_text", "#C62828")

    def set_note(self, text):
        if not text:
            return
        label = QtWidgets.QLabel(text)
        label.setWordWrap(True)
        self.content_layout.addWidget(label)

    def _browse(self):
        path = choose_directory(
            self,
            self.tr("Select Export Directory"),
            self.parent_edit.text(),
        )
        if path:
            self.parent_edit.setText(path)

    def _refresh_preview(self):
        self.error_label.clear()
        parent = self.parent_edit.text().strip()
        name = self.name_edit.text().strip()
        if not parent or not name:
            self.preview_label.setText(
                self.tr("Final file: —")
                if self._file_mode
                else self.tr("Final directory: —")
            )
            return
        try:
            path = (
                file_destination_path(parent, name)
                if self._file_mode
                else destination_path(parent, name)
            )
        except DestinationError:
            self.preview_label.setText(
                self.tr("Final file: —")
                if self._file_mode
                else self.tr("Final directory: —")
            )
            return
        self.preview_label.setText(
            (
                self.tr("Final file: %s")
                if self._file_mode
                else self.tr("Final directory: %s")
            )
            % path
        )

    def _error_text(self, error):
        code = getattr(error, "code", "")
        messages = {
            EMPTY_PARENT: self.tr("Please select an export location."),
            PARENT_NOT_DIRECTORY: self.tr(
                "The export location must be a folder."
            ),
            EMPTY_NAME: self.tr("Please enter a dataset name."),
            INVALID_NAME: self.tr(
                "The dataset name cannot contain path separators or any of "
                "\\ / : * ? \" < > |."
            ),
            NAME_TRAILING_DOT_OR_SPACE: self.tr(
                "The dataset name cannot end with a space or a dot."
            ),
            NAME_RESERVED: self.tr(
                "The dataset name is reserved by Windows."
            ),
            NAME_TOO_LONG: self.tr(
                "The dataset name is too long (max 100 characters)."
            ),
            EMPTY_DESTINATION: self.tr(
                "Please select an export location."
            ),
            DESTINATION_IS_FILE: self.tr(
                "The final directory is a file, not a folder."
            ),
            DESTINATION_INSIDE_SOURCE: self.tr(
                "The final directory cannot be the loaded image directory "
                "or one of its subdirectories."
            ),
            DESTINATION_CONTAINS_SOURCE: self.tr(
                "The final directory cannot contain the loaded image "
                "directory."
            ),
            DESTINATION_IS_DIRECTORY: self.tr(
                "The final path is a folder, not a file."
            ),
        }
        if self._file_mode:
            messages.update(
                {
                    EMPTY_NAME: self.tr("Please enter a file name."),
                    INVALID_NAME: self.tr(
                        "The file name cannot contain path separators or any "
                        "of \\ / : * ? \" < > |."
                    ),
                    NAME_TRAILING_DOT_OR_SPACE: self.tr(
                        "The file name cannot end with a space or a dot."
                    ),
                    NAME_RESERVED: self.tr(
                        "The file name is reserved by Windows."
                    ),
                    NAME_TOO_LONG: self.tr(
                        "The file name is too long (max 100 characters)."
                    ),
                    DESTINATION_IS_FILE: self.tr(
                        "The final path is a folder, not a file."
                    ),
                }
            )
        return messages.get(code, self.tr("The export destination is invalid."))

    def accept(self):
        try:
            parent = validate_parent(self.parent_edit.text())
            if self._file_mode:
                name = validate_file_name(self.name_edit.text())
                path = file_destination_path(parent, name)
                validate_file_destination_path(self._source_root, path)
            else:
                name = validate_dataset_name(self.name_edit.text())
                path = destination_path(parent, name)
                validate_destination_path(self._source_root, path)
        except DestinationError as error:
            self.error_label.setText(self._error_text(error))
            return
        super().accept()

    def final_path(self):
        if self._file_mode:
            return file_destination_path(
                self.parent_edit.text(), self.name_edit.text()
            )
        return destination_path(
            self.parent_edit.text(), self.name_edit.text()
        )


def _ask_existing_directory(host, path):
    """Ask whether to merge into a non-empty directory.

    Returns ``merge``, ``rename`` or ``cancel``.  Deleting the directory is
    intentionally not offered (fork.88): the old destructive option made a
    single mis-click wipe a previous export.
    """

    msg_box = QtWidgets.QMessageBox(host)
    msg_box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
    msg_box.setWindowTitle(
        QCoreApplication.translate(
            "ExportDestinationDialog", "Output Directory Not Empty"
        )
    )
    msg_box.setText(
        QCoreApplication.translate(
            "ExportDestinationDialog",
            "The directory already exists and is not empty:\n%s\n\n"
            "Merge with existing files? Files with the same names will be "
            "overwritten.",
        )
        % path
    )
    merge_button = msg_box.addButton(
        QCoreApplication.translate(
            "ExportDestinationDialog", "Merge"
        ),
        QtWidgets.QMessageBox.ButtonRole.AcceptRole,
    )
    rename_button = msg_box.addButton(
        QCoreApplication.translate(
            "ExportDestinationDialog", "Rename"
        ),
        QtWidgets.QMessageBox.ButtonRole.ActionRole,
    )
    cancel_button = msg_box.addButton(
        QCoreApplication.translate(
            "ExportDestinationDialog", "Cancel"
        ),
        QtWidgets.QMessageBox.ButtonRole.RejectRole,
    )
    msg_box.setDefaultButton(merge_button)
    msg_box.setStyleSheet(get_msg_box_style())
    msg_box.exec()
    clicked = msg_box.clickedButton()
    if clicked is rename_button:
        return "rename"
    if clicked is cancel_button:
        return "cancel"
    return "merge"


def _ask_existing_file(host, path):
    """Ask whether to replace an existing single-file export destination.

    Returns ``overwrite``, ``rename`` or ``cancel``.  Replacing a file (unlike
    deleting a directory) is a normal file-export confirmation and reuses the
    old VLM-R1 OVD wording; the caller lets
    ``services/export/destination.py::prepare_file_destination`` do the one
    permitted removal.
    """

    msg_box = QtWidgets.QMessageBox(host)
    msg_box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
    msg_box.setWindowTitle(QCoreApplication.translate("LabelingWidget", "File Exists!"))
    msg_box.setText(
        QCoreApplication.translate(
            "LabelingWidget", "File already exists. Choose an action:"
        )
    )
    msg_box.setInformativeText(
        QCoreApplication.translate(
            "LabelingWidget",
            "• Overwrite - Replace existing file\n"
            "• Cancel - Abort export",
        )
    )
    overwrite_button = msg_box.addButton(
        QCoreApplication.translate("LabelingWidget", "Overwrite"),
        QtWidgets.QMessageBox.ButtonRole.YesRole,
    )
    rename_button = msg_box.addButton(
        QCoreApplication.translate("ExportDestinationDialog", "Rename"),
        QtWidgets.QMessageBox.ButtonRole.ActionRole,
    )
    cancel_button = msg_box.addButton(
        QCoreApplication.translate("LabelingWidget", "Cancel"),
        QtWidgets.QMessageBox.ButtonRole.RejectRole,
    )
    msg_box.setDefaultButton(cancel_button)
    msg_box.setStyleSheet(get_msg_box_style())
    msg_box.exec()
    clicked = msg_box.clickedButton()
    if clicked is overwrite_button:
        return "overwrite"
    if clicked is rename_button:
        return "rename"
    return "cancel"


def choose_export_destination(
    host,
    *,
    source_root,
    default_parent,
    default_name,
    configure=None,
    file_mode=False,
):
    """Show the destination dialog until a usable directory is chosen.

    Returns ``(path, dialog)`` or ``None``.  ``configure(dialog)`` lets a format
    controller add its own option widgets to ``dialog.content_layout`` and keep
    references to them; the dialog itself stays format-agnostic.
    """

    parent_dir = default_parent
    dataset_name = default_name
    while True:
        dialog = ExportDestinationDialog(
            host,
            source_root=source_root,
            parent_dir=parent_dir,
            dataset_name=dataset_name,
            file_mode=file_mode,
        )
        if configure is not None:
            configure(dialog)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        path = dialog.final_path()
        if file_mode:
            state = file_state(path)
            if state == "directory":
                # Validation rejects this; treat a stale/scripted choice as
                # "rename" rather than silently overwriting a folder.
                parent_dir, dataset_name = osp.dirname(path), osp.basename(path)
                continue
            if state == "file":
                action = _ask_existing_file(host, path)
                if action == "cancel":
                    return None
                if action == "rename":
                    parent_dir, dataset_name = (
                        osp.dirname(path),
                        osp.basename(path),
                    )
                    continue
            prepare_file_destination(path)
            return path, dialog
        state = directory_state(path)
        if state == "non_empty":
            action = _ask_existing_directory(host, path)
            if action == "cancel":
                return None
            if action == "rename":
                parent_dir, dataset_name = osp.dirname(path), osp.basename(path)
                continue
        return path, dialog


def create_export_directory(host, path):
    """Create the chosen directory after the format validated the export."""

    try:
        prepare_destination(path)
    except OSError as error:
        QtWidgets.QMessageBox.critical(
            host,
            QCoreApplication.translate(
                "ExportDestinationDialog", "Export Failed"
            ),
            QCoreApplication.translate(
                "ExportDestinationDialog",
                "Failed to create the export directory:\n%s",
            )
            % error,
        )
        return False
    return True
