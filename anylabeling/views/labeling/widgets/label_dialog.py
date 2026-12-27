import ast
import re
from dataclasses import replace

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtGui import QIntValidator
from PyQt6.QtCore import QCoreApplication, Qt
from PyQt6.QtWidgets import (
    QTableWidgetItem,
    QTableWidget,
    QCheckBox,
    QApplication,
)

from anylabeling.views.labeling import utils
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils.dataset_tools import (
    dataset_image_entries,
)
from anylabeling.views.labeling.widgets.popup import Popup
from anylabeling.views.labeling.widgets.panel import RoundedPanel
from anylabeling.views.labeling.utils.label_status import (
    LABEL_ID_ROLE,
    LABEL_STATUS_ROLE,
)
from anylabeling.views.labeling.utils.qt import new_icon_path
from anylabeling.views.labeling.utils.style import (
    get_cancel_btn_style,
    get_checkbox_indicator_style,
    get_dialog_style,
    get_ok_btn_style,
    get_scrollbar_style,
    get_settings_combo_style,
    get_spinbox_style,
)
from anylabeling.views.labeling.utils.theme import get_theme
from anylabeling.services.dataset.category_status import (
    STATUS_DISABLED,
    STATUS_ENABLED,
    STATUS_RESERVED,
    is_annotatable,
    normalize_status,
)
from .label_status_delegate import LabelStatusDelegate

# TODO(unknown):
# - Calculate optimal position so as not to go out of screen area.


class AnnotatableProxyModel(QtCore.QSortFilterProxyModel):
    """Hide non-enabled categories from the class completion (fork.85).

    The list widget keeps showing them (greyed) so the annotator can see the
    vocabulary, but the completions must never insert a category that cannot
    be assigned to a new object.
    """

    def filterAcceptsRow(self, source_row, source_parent):
        model = self.sourceModel()
        if model is None:
            return True
        index = model.index(source_row, 0, source_parent)
        status = index.data(LABEL_STATUS_ROLE)
        return not status or is_annotatable(status)


def natural_sort_key(s):
    return [
        int(c) if c.isdigit() else c.lower() for c in re.split(r"(\d+)", s)
    ]


class ColoredComboBox(QtWidgets.QComboBox):
    def __init__(self, parent=None):
        super(ColoredComboBox, self).__init__(parent)
        t = get_theme()
        self.setStyleSheet(get_settings_combo_style() + f"""
            QComboBox {{
                background-color: {t["background_secondary"]};
                border: 1px solid {t["border"]};
                border-radius: 6px;
            }}
            QComboBox:hover {{
                background-color: {t["background_secondary"]};
                border-color: {t["border_light"]};
            }}
            """)

    def addModeItem(self, text, userData=None):
        self.addItem(text, userData)

    def wheelEvent(self, event):
        event.ignore()


class DigitShortcutDialog(QtWidgets.QDialog):
    """Dialog for managing digit shortcuts"""

    def __init__(self, parent=None):
        """
        Initialize the digit shortcut dialog.

        Args:
            parent: The parent widget.
        """
        super(DigitShortcutDialog, self).__init__(parent)

        self.parent = parent
        self.digit_shortcuts = {}
        if (
            hasattr(self.parent, "drawing_digit_shortcuts")
            and self.parent.drawing_digit_shortcuts is not None
        ):
            self.digit_shortcuts = self.parent.drawing_digit_shortcuts.copy()

        self.available_modes = Shape.get_supported_shape()

        self.setWindowTitle(self.tr("Digit Shortcut Manager"))
        self.setModal(True)
        self.setMinimumSize(520, 560)
        self.setWindowFlags(
            self.windowFlags()
            & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint
        )

        self.setStyleSheet(get_dialog_style())

        # Create layout with proper spacing
        layout = QtWidgets.QVBoxLayout()
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        # Header label
        header_label = QtWidgets.QLabel(
            self.tr("Configure digit keys (0-9) for quick shape creation:")
        )
        header_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(header_label)

        # Create table for digit shortcuts
        self.table = QtWidgets.QTableWidget()
        self.table.setColumnCount(3)
        self.table.setRowCount(10)  # 0-9 digits
        self.table.setHorizontalHeaderLabels(
            [self.tr("Digit"), self.tr("Drawing Mode"), self.tr("Label")]
        )
        self.table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.NoSelection
        )
        self.table.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(
            1, QtWidgets.QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            2, QtWidgets.QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )

        # Populate table
        for digit in range(10):
            # Digit column
            digit_item = QtWidgets.QTableWidgetItem(str(digit))
            digit_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(digit, 0, digit_item)

            # Mode combobox column
            mode_combo = ColoredComboBox()
            mode_combo.addItem(self.tr("None"), None)
            for mode in self.available_modes:
                mode_combo.addModeItem(mode, mode)

            # Set current mode if exists
            if (
                int(digit) in self.digit_shortcuts
                and "mode" in self.digit_shortcuts[int(digit)]
            ):
                mode = self.digit_shortcuts[int(digit)]["mode"]
                index = mode_combo.findData(mode)
                if index >= 0:
                    mode_combo.setCurrentIndex(index)

            # Connect mode change to enable/disable label field
            mode_combo.currentIndexChanged.connect(
                lambda idx, d=digit: self.on_mode_changed(d, idx)
            )
            mode_combo.setFixedHeight(30)
            combo_container = QtWidgets.QWidget()
            combo_layout = QtWidgets.QHBoxLayout(combo_container)
            combo_layout.setContentsMargins(6, 0, 6, 0)
            combo_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignVCenter)
            combo_layout.addWidget(mode_combo)
            self.table.setCellWidget(digit, 1, combo_container)

            label_edit = QtWidgets.QLineEdit()
            label_edit.setFixedHeight(30)
            if (
                int(digit) in self.digit_shortcuts
                and "label" in self.digit_shortcuts[int(digit)]
            ):
                label_edit.setText(self.digit_shortcuts[int(digit)]["label"])

            if (
                int(digit) not in self.digit_shortcuts
                or "mode" not in self.digit_shortcuts[int(digit)]
                or self.digit_shortcuts[int(digit)]["mode"] is None
            ):
                label_edit.setEnabled(False)

            label_container = QtWidgets.QWidget()
            label_layout = QtWidgets.QHBoxLayout(label_container)
            label_layout.setContentsMargins(6, 0, 6, 0)
            label_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignVCenter)
            label_layout.addWidget(label_edit)
            self.table.setCellWidget(digit, 2, label_container)

        layout.addWidget(self.table)

        # Button layout
        button_layout = QtWidgets.QHBoxLayout()
        button_layout.setSpacing(8)

        self.reset_button = QtWidgets.QPushButton(self.tr("Reset"))
        self.reset_button.clicked.connect(self.reset_settings)
        self.reset_button.setStyleSheet(get_cancel_btn_style())

        ok_button = QtWidgets.QPushButton(self.tr("OK"))
        ok_button.clicked.connect(self.save_settings)
        ok_button.setStyleSheet(get_ok_btn_style())

        cancel_button = QtWidgets.QPushButton(self.tr("Cancel"))
        cancel_button.clicked.connect(self.reject)
        cancel_button.setStyleSheet(get_cancel_btn_style())

        button_layout.addWidget(self.reset_button)
        button_layout.addStretch()
        button_layout.addWidget(cancel_button)
        button_layout.addWidget(ok_button)

        layout.addLayout(button_layout)
        self.setLayout(layout)

        # Center the dialog
        self.move_to_center()

        # Set compact row heights
        self.table.verticalHeader().setDefaultSectionSize(44)

    def _get_combo(self, digit):
        container = self.table.cellWidget(digit, 1)
        return container.findChild(QtWidgets.QComboBox)

    def _get_label_edit(self, digit):
        container = self.table.cellWidget(digit, 2)
        return container.findChild(QtWidgets.QLineEdit)

    def on_mode_changed(self, digit, index):
        """Enable/disable label field based on mode selection"""
        combo = self._get_combo(digit)
        label_edit = self._get_label_edit(digit)

        # Enable label field only if a valid mode is selected
        mode = combo.itemData(index)
        label_edit.setEnabled(mode is not None)

        if mode is None:
            label_edit.clear()
            label_edit.setPlaceholderText("")
            label_edit.setStyleSheet("")
        else:
            label_edit.setStyleSheet("")
            label_edit.setPlaceholderText(self.tr("Required"))

    def reset_settings(self):
        """Reset all settings to None"""
        # Show confirmation dialog
        confirm = QtWidgets.QMessageBox.warning(
            self,
            self.tr("Confirm Reset"),
            self.tr(
                "Are you sure you want to reset all shortcuts? This cannot be undone."
            ),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )

        # Only proceed if user confirmed
        if confirm == QtWidgets.QMessageBox.StandardButton.Yes:
            for digit in range(10):
                mode_combo = self._get_combo(digit)
                mode_combo.setCurrentIndex(0)  # "None" option

                label_edit = self._get_label_edit(digit)
                label_edit.clear()
                label_edit.setEnabled(False)

    def save_settings(self):
        """Save settings to parent and close dialog"""
        result = {}
        has_error = False

        # Reset all error styling
        for digit in range(10):
            label_edit = self._get_label_edit(digit)
            label_edit.setStyleSheet("")

        for digit in range(10):
            mode_combo = self._get_combo(digit)
            label_edit = self._get_label_edit(digit)

            mode = mode_combo.currentData()
            label = label_edit.text().strip()

            # Validate: if mode is set, label must not be empty
            if mode is not None and not label:
                has_error = True
                # Highlight the empty label field
                t = get_theme()
                label_edit.setStyleSheet(f"border: 2px solid {t['error']};")

            if mode is not None and label:
                result[int(digit)] = {"mode": mode, "label": label}

        if has_error:
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Validation Error"),
                self.tr(
                    "Please provide a label for each enabled drawing mode."
                ),
                QtWidgets.QMessageBox.StandardButton.Ok,
            )
            return

        # Update parent's digit shortcuts
        if hasattr(self.parent, "drawing_digit_shortcuts"):
            self.parent.drawing_digit_shortcuts = result

        self.accept()

        popup = Popup(
            self.tr("Digit shortcuts saved successfully"),
            self.parent,
            msec=1000,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self.parent)

    def move_to_center(self):
        """Move dialog to center of the screen"""
        screen = QtWidgets.QApplication.primaryScreen().geometry()
        size = self.geometry()
        self.move(
            (screen.width() - size.width()) // 2,
            (screen.height() - size.height()) // 2,
        )


class GroupIDModifyDialog(QtWidgets.QDialog):
    """A dialog for modifying group IDs across the current dataset.

    T29 Batch 3c moved the batch rewrite from ``<image>.json`` sidecars to
    ``DatasetRepository.load_annotation``/``save_annotation``: the inventory
    and range follow the dataset database, and unrelated objects, shape ids,
    image-level fields and attribution are preserved.  Legacy sidecars are
    neither read nor written.
    """

    def __init__(self, parent=None):
        """Initialize the dialog.

        Args:
            parent: The parent widget.
        """
        super(GroupIDModifyDialog, self).__init__(parent)

        self.parent = parent
        self.repository = getattr(parent, "dataset_repository", None)
        self.image_file_list = self.get_image_file_list()
        self.gid_info = self.get_gid_info()
        self.start_index = 1
        self.end_index = len(self.image_file_list)

        self.init_ui()

    def get_image_file_list(self):
        self.entries = dataset_image_entries(
            self.parent, repository=self.repository
        )
        return [path for path, _row in self.entries]

    def get_gid_info(self):
        """Get the group IDs from the dataset annotations.

        Returns:
            list: A list of group IDs.
        """

        gid_info = set()
        repository = self.repository
        if repository is None:
            return []

        for _image_file, row in dataset_image_entries(
            self.parent, repository=repository
        ):
            try:
                annotation = repository.load_annotation(int(row["id"]))
            except Exception as exc:  # noqa: BLE001 - skip unreadable rows
                logger.error(
                    f"Could not read group IDs for "
                    f"{row.get('rel_path', row.get('id'))}: {exc}"
                )
                continue
            for shape in annotation.shapes:
                group_id = shape.get("group_id", None)
                if group_id is not None:
                    gid_info.add(group_id)

        return sorted(list(gid_info))

    def init_ui(self):
        """Initialize the UI."""

        self.setWindowTitle(self.tr("Group ID Change Manager"))
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
        )

        self.resize(960, 480)
        self.move_to_center()

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        title_list = ["Ori Group-ID", "New Group-ID", "Delete Group by ID"]
        self.table_widget = QTableWidget(self)
        self.table_widget.setColumnCount(len(title_list))
        self.table_widget.setHorizontalHeaderLabels(title_list)

        # Set table to be adaptive
        self.table_widget.horizontalHeader().setStretchLastSection(True)
        self.table_widget.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.Fixed
        )
        for idx in range(len(title_list[:])):
            self.table_widget.setColumnWidth(idx, 260)

        # Table style
        self.table_widget.setStyleSheet(get_dialog_style() + """
            QTableWidget {
                border: none;
                border-radius: 8px;
                outline: none;
                selection-background-color: transparent;
                show-decoration-selected: 0;
            }
            QTableWidget::item {
                padding: 8px;
            }
            QTableWidget::item:selected {
                background-color: transparent;
                border: none;
            }
            QTableWidget::item:focus {
                border: none;
                outline: none;
                background-color: transparent;
            }
            QTableWidget::focus {
                outline: none;
            }
            """)

        from anylabeling.views.labeling.utils.theme import get_theme as _gt

        _t = _gt()
        self.table_widget.verticalHeader().setStyleSheet(
            f"QHeaderView::section {{"
            f" background-color: {_t['surface']};"
            f" color: {_t['text_secondary']};"
            f" font-size: 13px;"
            f" border: none;"
            f" border-right: 1px solid {_t['border']};"
            f" border-bottom: 1px solid {_t['border']};"
            f"}}"
        )
        self.table_widget.setStyleSheet(
            self.table_widget.styleSheet() + f" QTableCornerButton::section {{"
            f" background-color: {_t['surface']};"
            f" border: none;"
            f" border-right: 1px solid {_t['border']};"
            f" border-bottom: 1px solid {_t['border']};"
            f" }}"
        )
        self.table_widget.verticalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignCenter
        )
        self.table_widget.verticalHeader().setFixedWidth(50)

        layout.addWidget(self.table_widget)

        range_layout = QtWidgets.QHBoxLayout()
        range_layout.addStretch(1)

        from_label = QtWidgets.QLabel("From:")
        self.from_input = QtWidgets.QSpinBox()
        self.from_input.setMinimum(1)
        self.from_input.setMaximum(len(self.image_file_list))
        self.from_input.setSingleStep(1)
        self.from_input.setValue(self.start_index)
        self.from_input.setStyleSheet(get_spinbox_style())
        range_layout.addWidget(from_label)
        range_layout.addWidget(self.from_input)

        to_label = QtWidgets.QLabel("To:")
        self.to_input = QtWidgets.QSpinBox()
        self.to_input.setMinimum(1)
        self.to_input.setMaximum(len(self.image_file_list))
        self.to_input.setSingleStep(1)
        self.to_input.setValue(len(self.image_file_list))
        self.to_input.setStyleSheet(get_spinbox_style())
        range_layout.addWidget(to_label)
        range_layout.addWidget(self.to_input)

        self.range_button = QtWidgets.QPushButton("Go")
        self.range_button.setStyleSheet(get_ok_btn_style())
        range_layout.addWidget(self.range_button)
        self.range_button.clicked.connect(self.update_range)

        range_layout.addStretch(1)

        layout.addLayout(range_layout)

        self.populate_table()

    def move_to_center(self):
        """Move the dialog to the center of the screen."""
        qr = self.frameGeometry()
        cp = self.screen().availableGeometry().center()
        qr.moveCenter(cp)

        self.move(qr.topLeft())

    def populate_table(self):
        """Populate the table with the group IDs."""
        for i, group_id in enumerate(self.gid_info):
            self.table_widget.insertRow(i)

            # Ori Group-ID
            old_gid_item = QTableWidgetItem(str(group_id))
            old_gid_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            old_gid_item.setFlags(
                old_gid_item.flags() ^ QtCore.Qt.ItemFlag.ItemIsEditable
            )

            # New Group-ID
            line_edit = QtWidgets.QLineEdit(self.table_widget)
            line_edit.setValidator(QIntValidator(0, 9999, self))
            line_edit.setPlaceholderText("Enter new ID")
            line_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
            line_edit.setFixedHeight(28)
            line_edit.textChanged.connect(
                lambda text, r=i: self._on_gid_value_changed(r, text)
            )

            # Create a widget to hold the line edit and center it vertically
            container = QtWidgets.QWidget()
            layout = QtWidgets.QHBoxLayout(container)
            layout.setContentsMargins(4, 4, 4, 4)
            layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(line_edit)

            # Delete Group by ID
            delete_gid_checkbox = QCheckBox()
            delete_gid_checkbox.stateChanged.connect(
                lambda state, row=i: self.on_delete_checkbox_changed(
                    row, state
                )
            )

            delete_container = QtWidgets.QWidget()
            delete_layout = QtWidgets.QHBoxLayout(delete_container)
            delete_layout.setContentsMargins(4, 4, 4, 4)
            delete_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            delete_layout.addWidget(delete_gid_checkbox)

            self.table_widget.setItem(i, 0, old_gid_item)
            self.table_widget.setCellWidget(i, 1, container)
            self.table_widget.setCellWidget(i, 2, delete_container)

            # Set row height
            self.table_widget.setRowHeight(i, 50)

    def on_delete_checkbox_changed(self, row, state):
        """Deactivate linedit when checkbox is checked."""
        container = self.table_widget.cellWidget(row, 1)
        value_item = container.layout().itemAt(0).widget()

        if state == QtCore.Qt.CheckState.Checked:
            value_item.clear()
            value_item.setPlaceholderText("")
            value_item.setReadOnly(True)
            value_item.setStyleSheet("background-color: lightgray;")
        else:
            value_item.setPlaceholderText(self.tr("Enter new ID"))
            value_item.setReadOnly(False)
            value_item.setStyleSheet("")

    def _on_gid_value_changed(self, row, text):
        """Disable delete checkbox when new group ID is entered."""
        delete_container = self.table_widget.cellWidget(row, 2)
        delete_checkbox = delete_container.layout().itemAt(0).widget()
        delete_checkbox.setEnabled(not bool(text))

    def update_range(self):
        from_value = (
            int(self.from_input.text())
            if self.from_input.text()
            else self.start_index
        )
        to_value = (
            int(self.to_input.text())
            if self.to_input.text()
            else self.end_index
        )
        if (
            (from_value > to_value)
            or (from_value < 1)
            or (to_value > len(self.image_file_list))
        ):
            self.from_input.setValue(1)
            self.to_input.setValue(len(self.image_file_list))
            QtWidgets.QMessageBox.information(
                self,
                self.tr("Invalid Range"),
                self.tr("Please enter a valid range."),
            )
        else:
            self.start_index = from_value
            self.end_index = to_value
            self.confirm_changes(self.start_index, self.end_index)

    def confirm_changes(self, start_index: int = -1, end_index: int = -1):
        """Confirm the changes."""
        total_num = self.table_widget.rowCount()
        if total_num == 0:
            return

        # Temporary dictionary to handle changes
        new_gid_info = []
        updated_gid_info = {}
        deleted_gid_info = []

        # Iterate over each row to get the old and new group IDs
        for i in range(total_num):
            old_gid_item = self.table_widget.item(i, 0)
            container = self.table_widget.cellWidget(i, 1)
            line_edit = container.layout().itemAt(0).widget()
            new_gid = line_edit.text()
            old_gid = old_gid_item.text()

            del_container = self.table_widget.cellWidget(i, 2)
            del_checkbox = del_container.layout().itemAt(0).widget()

            if del_checkbox.isChecked():
                deleted_gid_info.append(int(old_gid))
                continue

            # Only add to updated_gid_info
            # if the new group ID is not empty and different
            if new_gid and old_gid != new_gid:
                new_gid_info.append(new_gid)
                updated_gid_info[int(old_gid)] = {"new_gid": int(new_gid)}
            else:
                new_gid_info.append(old_gid)

        # Try to modify group IDs
        if self.modify_group_id(
            updated_gid_info, deleted_gid_info, start_index, end_index
        ):
            # Update original gid info
            self.gid_info = new_gid_info

            popup = Popup(
                self.tr("Group IDs modified successfully!"),
                self.parent,
                icon=new_icon_path("copy-green", "svg"),
            )
            popup.show_popup(self.parent)
            self.accept()
        else:
            popup = Popup(
                self.tr("An error occurred while updating the Group IDs."),
                self.parent,
                icon=new_icon_path("error", "svg"),
            )
            popup.show_popup(self.parent)

    def modify_group_id(
        self,
        updated_gid_info,
        deleted_gid_info: list,
        start_index: int = -1,
        end_index: int = -1,
    ):
        """Modify the group IDs in the dataset database."""
        try:
            if start_index == -1:
                start_index = self.start_index
            if end_index == -1:
                end_index = self.end_index
            repository = self.repository
            if repository is None:
                logger.error(
                    "Cannot update Group IDs: no dataset is open."
                )
                return False
            for i, (_image_file, row) in enumerate(self.entries):
                if i < start_index - 1 or i > end_index - 1:
                    continue
                annotation = repository.load_annotation(int(row["id"]))
                dst_shapes = []
                changed = False
                for shape in annotation.shapes:
                    group_id = shape.get("group_id")
                    if group_id is not None:
                        group_id = int(group_id)
                        if group_id in deleted_gid_info:
                            changed = True
                            continue
                        if group_id in updated_gid_info:
                            shape["group_id"] = updated_gid_info[group_id][
                                "new_gid"
                            ]
                            changed = True
                    dst_shapes.append(shape)
                if not changed:
                    continue
                updated = replace(annotation, shapes=dst_shapes)
                repository.save_annotation(int(row["id"]), updated)

            return True

        except Exception as e:
            logger.error(f"Error occurred while updating Group IDs: {e}")
            return False


class LabelQLineEdit(QtWidgets.QLineEdit):
    def __init__(self) -> None:
        super().__init__()
        self.list_widget = None
        #: fork.86: numeric category jump.  ``numeric_commit`` is supplied by
        #: the dialog and returns True when it consumed the key.
        self.numeric_commit = None
        self.numeric_active = False
        #: fork.91: Tab/Shift+Tab cycles prefix candidates; supplied by the
        #: dialog so the line edit keeps no knowledge of the category list.
        self.tab_cycle = None

    def set_list_widget(self, list_widget):
        self.list_widget = list_widget

    def event(self, event):
        # QLineEdit handles Tab as focus traversal inside event(), before
        # keyPressEvent(), so the candidate cycle must be intercepted here.
        if event.type() == QtCore.QEvent.Type.KeyPress and event.key() in (
            QtCore.Qt.Key.Key_Tab,
            QtCore.Qt.Key.Key_Backtab,
        ):
            backward = event.key() == QtCore.Qt.Key.Key_Backtab
            if self.numeric_active:
                if self.numeric_commit is not None and self.numeric_commit():
                    event.accept()
                    return True
            elif self.tab_cycle is not None and self.tab_cycle(backward):
                event.accept()
                return True
        return super(LabelQLineEdit, self).event(event)

    # QT Overload
    def keyPressEvent(self, e):
        if e.key() in [QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down]:
            if self.numeric_active:
                # While a category number is being typed, arrow keys must not
                # move the list selection and overwrite the number.
                e.accept()
                return
            self.list_widget.keyPressEvent(e)
        elif (
            e.key()
            in [
                QtCore.Qt.Key.Key_Return,
                QtCore.Qt.Key.Key_Enter,
                QtCore.Qt.Key.Key_Tab,
                QtCore.Qt.Key.Key_Backtab,
            ]
            and self.numeric_active
        ):
            if self.numeric_commit is not None and self.numeric_commit():
                e.accept()
                return
            super(LabelQLineEdit, self).keyPressEvent(e)
        elif e.key() in [
            QtCore.Qt.Key.Key_Tab,
            QtCore.Qt.Key.Key_Backtab,
        ]:
            backward = e.key() == QtCore.Qt.Key.Key_Backtab
            if self.tab_cycle is not None and self.tab_cycle(backward):
                e.accept()
                return
            super(LabelQLineEdit, self).keyPressEvent(e)
        else:
            super(LabelQLineEdit, self).keyPressEvent(e)


class LabelDialog(QtWidgets.QDialog):
    def __init__(
        self,
        text=None,
        parent=None,
        labels=None,
        sort_labels=True,
        show_text_field=True,
        completion="startswith",
        fit_to_content=None,
        flags=None,
        difficult=False,
    ):
        if text is None:
            text = QCoreApplication.translate(
                "LabelDialog", "Enter class"
            )

        if fit_to_content is None:
            fit_to_content = {"row": False, "column": True}
        self._fit_to_content = fit_to_content

        super(LabelDialog, self).__init__(parent)
        self.setObjectName("LabelDialog")
        self.setWindowTitle(self.tr("Object Edit"))
        t = get_theme()
        self._theme = t
        self.setStyleSheet(f"""
            QDialog#LabelDialog QLineEdit,
            QDialog#LabelDialog QTextEdit,
            QDialog#LabelDialog QListWidget {{
                background-color: {t["background_secondary"]};
                color: {t["text"]};
                border: 1px solid {t["border"]};
                border-radius: 8px;
                margin: 0px;
                selection-background-color: {t["selection"]};
                selection-color: {t["selection_text"]};
            }}
            QDialog#LabelDialog QLineEdit {{
                padding: 2px 4px;
            }}
            QDialog#LabelDialog QTextEdit {{
                padding: 4px;
            }}
            QDialog#LabelDialog QListWidget {{
                padding: 0px;
                outline: none;
            }}
            QDialog#LabelDialog QListWidget#labelChoices {{
                border: none;
                border-radius: 0px;
            }}
            QDialog#LabelDialog QListWidget::item {{
                padding: 2px 4px;
                border-radius: 0px;
            }}
            QDialog#LabelDialog QListWidget::item:selected {{
                background-color: {t["selection"]};
                color: {t["selection_text"]};
            }}
            QDialog#LabelDialog QLineEdit:hover,
            QDialog#LabelDialog QTextEdit:hover {{
                border-color: {t["border_light"]};
            }}
            QDialog#LabelDialog QLineEdit:focus,
            QDialog#LabelDialog QTextEdit:focus {{
                border: 1px solid {t["highlight"]};
            }}
            QDialog#LabelDialog QPushButton {{
                background-color: {t["surface"]};
                color: {t["text"]};
                border: 1px solid {t["border"]};
                border-radius: 8px;
                margin: 0px;
                min-width: 72px;
                min-height: 22px;
                max-height: 22px;
                padding: 0 8px;
            }}
            QDialog#LabelDialog QPushButton:hover {{
                background-color: {t["surface_hover"]};
            }}
            QDialog#LabelDialog QPushButton:pressed {{
                background-color: {t["surface_pressed"]};
            }}
            {get_scrollbar_style()}
        """)
        control_height = 24
        self.edit = LabelQLineEdit()
        self.edit.setPlaceholderText(text)
        self.edit.setFixedHeight(control_height)
        self.edit.setValidator(utils.label_validator())
        self.edit.editingFinished.connect(self.postprocess)
        if flags:
            self.edit.textChanged.connect(self.update_flags)
        self.edit_group_id = QtWidgets.QLineEdit()
        self.edit_group_id.setPlaceholderText(self.tr("Group ID"))
        self.edit_group_id.setFixedHeight(control_height)
        self.edit_group_id.setValidator(
            QtGui.QRegularExpressionValidator(
                QtCore.QRegularExpression(r"\d*"), None
            )
        )
        self.edit_group_id.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

        # Add difficult checkbox
        self.edit_difficult = QtWidgets.QCheckBox(self.tr("useDifficult"))
        self.edit_difficult.setStyleSheet(get_checkbox_indicator_style() + f"""
                QCheckBox::indicator:checked {{
                    background-color: {t["primary"]};
                    border-color: {t["primary"]};
                    image: url(:/images/images/checkmark-white.svg);
                }}
            """)
        self.edit_difficult.setChecked(difficult)

        # Add linking input
        self.linking_input = QtWidgets.QLineEdit()
        self.linking_input.setPlaceholderText(
            self.tr("Enter linking, e.g., [0,1]")
        )
        self.linking_input.setFixedHeight(control_height)
        linking_font = (
            self.linking_input.font()
        )  # Adjust placeholder font size
        linking_font.setPointSize(8)
        self.linking_input.setFont(linking_font)
        self.linking_list = QtWidgets.QListWidget()
        self.linking_list.setHidden(True)  # Initially hide the list
        row_height = self.linking_list.fontMetrics().height()
        self.linking_list.setFixedHeight(
            row_height * 4 + 2 * self.linking_list.frameWidth()
        )
        self.add_linking_button = QtWidgets.QPushButton(self.tr("Add"))
        self.add_linking_button.setFixedHeight(control_height)
        self.add_linking_button.clicked.connect(self.add_linking_pair)

        layout = QtWidgets.QVBoxLayout()
        layout.setContentsMargins(10, 10, 10, 10)
        layout_fields = QtWidgets.QGridLayout()
        layout_fields.setHorizontalSpacing(6)
        layout_fields.setColumnStretch(0, 4)
        layout_fields.setColumnStretch(1, 2)
        if show_text_field:
            layout_fields.addWidget(self.edit, 0, 0)
            layout_fields.addWidget(self.edit_group_id, 0, 1)

        # Add linking layout
        layout_fields.addWidget(self.linking_input, 1, 0)
        layout_fields.addWidget(self.add_linking_button, 1, 1)
        layout.addLayout(layout_fields)
        layout.addWidget(self.linking_list)

        # buttons
        ok_button = QtWidgets.QPushButton(self.tr("OK"))
        cancel_button = QtWidgets.QPushButton(self.tr("Cancel"))
        ok_button.setIcon(utils.new_icon("check"))
        cancel_button.setIcon(utils.new_icon("undo"))
        ok_button.setFixedHeight(control_height)
        cancel_button.setFixedHeight(control_height)
        ok_button.setDefault(True)
        ok_button.clicked.connect(self.validate)
        cancel_button.clicked.connect(self.reject)

        # text edit
        self.edit_description = QtWidgets.QTextEdit()
        self.edit_description.setPlaceholderText(
            self.tr("Object description")
        )
        self.edit_description.setFixedHeight(50)
        layout.addWidget(self.edit_description)

        # difficult & confirm button
        layout_button = QtWidgets.QGridLayout()
        layout_button.setHorizontalSpacing(6)
        self.review_group = QtWidgets.QButtonGroup(self)
        self.review_buttons = {}
        for column, (status, title, control) in enumerate(
            (
                ("pending", self.tr("Pending"), self.edit_difficult),
                ("missed", self.tr("Missed"), ok_button),
                ("false_positive", self.tr("False Positive"), cancel_button),
            )
        ):
            radio = QtWidgets.QRadioButton(title)
            radio.setStyleSheet(f"""
                QRadioButton {{ color: {t["text"]}; spacing: 6px; }}
                QRadioButton::indicator {{
                    width: 14px;
                    height: 14px;
                    border: 1px solid {t["border_light"]};
                    border-radius: 8px;
                    background-color: {t["background_secondary"]};
                }}
                QRadioButton::indicator:checked {{
                    border-color: {t["primary"]};
                    background: qradialgradient(
                        cx: 0.5, cy: 0.5, radius: 0.5,
                        fx: 0.5, fy: 0.5,
                        stop: 0 {t["primary"]},
                        stop: 0.5 {t["primary"]},
                        stop: 0.6 {t["background_secondary"]},
                        stop: 1 {t["background_secondary"]});
                }}
                QRadioButton::indicator:hover {{
                    border-color: {t["primary"]};
                }}
                QRadioButton:focus {{ color: {t["primary"]}; }}
            """)
            self.review_group.addButton(radio)
            self.review_buttons[status] = radio
            layout_button.addWidget(radio, 0, column)
            layout_button.addWidget(control, 1, column)
            layout_button.setColumnStretch(column, 1)
        self.review_buttons["pending"].setChecked(True)
        layout.addLayout(layout_button)

        # label_list
        self.label_list = QtWidgets.QListWidget()
        self.label_list.setObjectName("labelChoices")
        # fork.85: the status column is painted by a delegate; the item text
        # stays the class name (completion, findItems and upload rely on it).
        self._status_labels = {
            STATUS_ENABLED: self.tr("Enabled"),
            STATUS_RESERVED: self.tr("Reserved"),
            STATUS_DISABLED: self.tr("Disabled"),
        }
        self.label_delegate = LabelStatusDelegate(
            self._status_labels, self.label_list
        )
        self.label_list.setItemDelegate(self.label_delegate)
        if self._fit_to_content["row"]:
            self.label_list.setHorizontalScrollBarPolicy(
                QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
        if self._fit_to_content["column"]:
            self.label_list.setVerticalScrollBarPolicy(
                QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
        self._sort_labels = sort_labels
        if labels:
            self.label_list.addItems(labels)
        if self._sort_labels:
            self.sort_labels()
        else:
            self.label_list.setDragDropMode(
                QtWidgets.QAbstractItemView.DragDropMode.InternalMove
            )
        self.label_list.currentItemChanged.connect(self.label_selected)
        self.label_list.itemClicked.connect(self.label_clicked)
        self.label_list.itemDoubleClicked.connect(self.label_double_clicked)
        self.edit.set_list_widget(self.label_list)
        label_panel = RoundedPanel(radius=8)
        label_panel_layout = QtWidgets.QVBoxLayout(label_panel)
        label_panel_layout.setContentsMargins(0, 0, 0, 0)
        label_panel_layout.setSpacing(0)
        label_panel_layout.addWidget(self.label_list)
        layout.addWidget(label_panel)
        # fork.86: numeric category jump hint.  The label keeps a fixed height
        # so the dialog does not resize while the user types a number.
        self.numeric_hint = QtWidgets.QLabel()
        self.numeric_hint.setObjectName("labelNumericHint")
        self.numeric_hint.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.numeric_hint.setFixedHeight(self.fontMetrics().height() + 4)
        self.numeric_hint.setStyleSheet(
            f"color: {self._theme['text_secondary']}; font-size: 11px; "
            "padding-left: 4px;"
        )
        layout.addWidget(self.numeric_hint)
        #: Category names in "Classes"-tab order (1-based numbers point here).
        self._category_order = []
        #: True while the list follows the dataset order; the "Sort Labels"
        #: setting must not re-sort it (fork.87).
        self._dataset_order = False
        self._numeric_mode = False
        self._numeric_candidate = None
        self._empty_completion_model = QtCore.QStringListModel([], self)
        self._tab_prefix = ""
        self._tab_candidates = []
        self._tab_index = -1
        # label_flags
        if flags is None:
            flags = {}
        self._flags = flags
        self.flags_layout = QtWidgets.QVBoxLayout()
        self.reset_flags()
        layout.addItem(self.flags_layout)
        self.edit.textChanged.connect(self.update_flags)
        self.setLayout(layout)
        # completion (non-enabled categories are filtered out of the model)
        self._completion_model = AnnotatableProxyModel(self)
        self._completion_model.setSourceModel(self.label_list.model())
        model = self.label_list.model()
        model.rowsInserted.connect(self._refresh_completion_filter)
        model.rowsRemoved.connect(self._refresh_completion_filter)
        model.modelReset.connect(self._refresh_completion_filter)
        model.dataChanged.connect(self._refresh_completion_filter)
        completer = QtWidgets.QCompleter()
        completer.setCaseSensitivity(
            QtCore.Qt.CaseSensitivity.CaseInsensitive
        )
        if completion == "startswith":
            # fork.91: a popup lists every candidate.  InlineCompletion used to
            # replace "黑" with "黑线" immediately, hiding "黑点/黑斑" and making
            # it impossible to pick another class with the keyboard.
            completer.setCompletionMode(
                QtWidgets.QCompleter.CompletionMode.PopupCompletion
            )
            completer.setFilterMode(QtCore.Qt.MatchFlag.MatchStartsWith)
        elif completion == "contains":
            completer.setCompletionMode(
                QtWidgets.QCompleter.CompletionMode.PopupCompletion
            )
            completer.setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
        else:
            raise ValueError(f"Unsupported completion: {completion}")
        completer.setModel(self._completion_model)
        self.edit.setCompleter(completer)
        # Numeric category jump (fork.86): only user edits trigger it; a
        # programmatic setText (pop_up) must never enter numeric mode.
        self.edit.numeric_commit = self._commit_numeric_candidate
        self.edit.tab_cycle = self._cycle_tab_candidate
        self.edit.textEdited.connect(self._on_edit_text_edited)
        # Save last label
        self._last_label = ""
        self._last_gid = None
        #: Category the dialog opened with; a disabled category may be kept
        #: for an existing object, but never assigned to a different one.
        self._initial_label = ""

    def _refresh_completion_filter(self, *_args):
        self._completion_model.invalidateFilter()

    def _completion_row_for(self, text):
        """Row of ``text`` in the filtered completion model (-1 if absent)."""

        model = self._completion_model
        for row in range(model.rowCount()):
            if model.index(row, 0).data() == text:
                return row
        return -1

    # -- numeric category jump (fork.86) --------------------------------
    def set_category_order(self, names):
        """Remember the "Classes"-tab order used by 1-based numbers."""

        self._category_order = [
            str(name).strip()
            for name in names or ()
            if isinstance(name, str) and name.strip()
        ]
        self._dataset_order = bool(self._category_order)
        self._reset_tab_cycle()
        self._apply_category_ids()
        if self._numeric_mode:
            self._on_edit_text_edited(self.edit.text())

    def _apply_category_ids(self):
        """Paint the 1-based "Classes"-tab id on every matching item."""

        order = self._category_order
        for row in range(self.label_list.count()):
            item = self.label_list.item(row)
            try:
                value = order.index(item.text()) + 1
            except ValueError:
                value = None
            item.setData(LABEL_ID_ROLE, value)
        self.label_list.viewport().update()

    def _reset_tab_cycle(self):
        self._tab_prefix = ""
        self._tab_candidates = []
        self._tab_index = -1
        if not self._numeric_mode:
            self._set_numeric_hint(
                "", self._theme["text_secondary"]
            )

    def _cycle_tab_candidate(self, backward=False):
        """Cycle the classes sharing the typed prefix (Tab/Shift+Tab)."""

        text = self.edit.text().strip()
        if not text:
            return False
        if not self._tab_candidates or text not in self._tab_candidates:
            prefix = text.casefold()
            candidates = []
            for row in range(self.label_list.count()):
                item = self.label_list.item(row)
                if not (
                    item.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled
                ):
                    continue
                name = item.text()
                if name.casefold().startswith(prefix):
                    candidates.append(name)
            if not candidates:
                return False
            if len(candidates) == 1 and candidates[0] == text:
                # The text is already the only match; let Tab move focus
                # instead of trapping the keyboard in the class field.
                return False
            self._tab_prefix = text
            self._tab_candidates = candidates
            self._tab_index = (
                candidates.index(text) if text in candidates else -1
            )
        if (
            len(self._tab_candidates) == 1
            and text == self._tab_candidates[0]
        ):
            return False
        step = -1 if backward else 1
        self._tab_index = (
            self._tab_index + step
        ) % len(self._tab_candidates)
        name = self._tab_candidates[self._tab_index]
        item = self._item_for(name)
        if item is not None:
            self.label_list.blockSignals(True)
            try:
                self.label_list.setCurrentItem(item)
            finally:
                self.label_list.blockSignals(False)
        self.edit.setText(name)
        self.edit.setSelection(0, len(name))
        completer = self.edit.completer()
        if completer is not None:
            popup = completer.popup()
            if popup is not None:
                popup.hide()
        self._set_numeric_hint(
            self.tr("%d/%d %s (Tab next, Shift+Tab previous)")
            % (
                self._tab_index + 1,
                len(self._tab_candidates),
                name,
            ),
            self._theme["text_secondary"],
        )
        return True

    def _on_edit_text_edited(self, text):
        self._reset_tab_cycle()
        if text and text.isdigit() and self._category_order:
            self._enter_numeric_mode(text)
        else:
            self._exit_numeric_mode()

    def _enter_numeric_mode(self, text):
        number = int(text)
        names = self._category_order
        candidate = (
            names[number - 1] if 1 <= number <= len(names) else None
        )
        self._numeric_mode = True
        self.edit.numeric_active = True
        completer = self.edit.completer()
        if (
            completer is not None
            and completer.model() is not self._empty_completion_model
        ):
            # An inline completion would rewrite the typed number.
            completer.setModel(self._empty_completion_model)
        if candidate is None:
            self._numeric_candidate = None
            self._set_numeric_hint(
                self.tr("No category with that number"),
                self._theme["text_secondary"],
            )
            return
        item = self._item_for(candidate)
        available = is_annotatable(self._status_of(candidate))
        if item is not None:
            self.label_list.blockSignals(True)
            try:
                self.label_list.setCurrentItem(item)
            finally:
                self.label_list.blockSignals(False)
        if available:
            self._numeric_candidate = candidate
            self._set_numeric_hint(
                self.tr("%d → %s (press Enter to use)")
                % (number, candidate),
                self._theme["success_text"],
            )
        else:
            self._numeric_candidate = None
            self._set_numeric_hint(
                self.tr("%d → %s (not available)") % (number, candidate),
                self._theme["warning_text"],
            )

    def _exit_numeric_mode(self):
        if not self._numeric_mode:
            return
        self._numeric_mode = False
        self._numeric_candidate = None
        self.edit.numeric_active = False
        completer = self.edit.completer()
        if completer is not None:
            completer.setModel(self._completion_model)
        self._set_numeric_hint("", self._theme["text_secondary"])

    def _commit_numeric_candidate(self):
        """Fill the candidate for Enter/Tab; returns True when consumed."""

        if not self._numeric_mode:
            return False
        if self._numeric_candidate is None:
            # Keep the digits so the user can correct the number; do not let
            # Enter accept a numeric class name by accident.
            return True
        name = self._numeric_candidate
        self._exit_numeric_mode()
        self.edit.setText(name)
        self.edit.setSelection(0, len(name))
        item = self._item_for(name)
        if item is not None:
            self.label_list.blockSignals(True)
            try:
                self.label_list.setCurrentItem(item)
            finally:
                self.label_list.blockSignals(False)
        return True

    def _set_numeric_hint(self, text, color):
        self.numeric_hint.setText(text)
        self.numeric_hint.setStyleSheet(
            f"color: {color}; font-size: 11px; padding-left: 4px;"
        )

    def _item_for(self, name):
        items = self.label_list.findItems(
            name, QtCore.Qt.MatchFlag.MatchExactly
        )
        return items[0] if items else None

    def _status_of(self, label):
        """Status stored on the item whose text is exactly ``label``."""

        for row in range(self.label_list.count()):
            item = self.label_list.item(row)
            if item.text() == label:
                return normalize_status(item.data(LABEL_STATUS_ROLE))
        return None

    def add_category_item(self, name, status=None):
        """Append one category item, disabling it when not annotatable."""

        item = QtWidgets.QListWidgetItem(name)
        if status:
            item.setData(LABEL_STATUS_ROLE, str(status))
            if not is_annotatable(status):
                item.setFlags(
                    item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEnabled
                )
                hint = (
                    self.tr(
                        "Reserved category: visible, but not available for "
                        "annotation"
                    )
                    if normalize_status(status) == STATUS_RESERVED
                    else self.tr(
                        "Disabled category: not available for annotation"
                    )
                )
                item.setToolTip(hint)
        self.label_list.addItem(item)
        return item

    def add_linking_pair(self):
        linking_text = self.linking_input.text()
        try:
            linking_pairs = ast.literal_eval(linking_text)
            if (
                isinstance(linking_pairs, list)
                and len(linking_pairs) == 2
                and all(type(item) is int for item in linking_pairs)
            ):
                if linking_pairs in self.get_kie_linking():
                    QtWidgets.QMessageBox.warning(
                        self,
                        self.tr("Duplicate Entry"),
                        self.tr("This linking pair already exists."),
                    )
                    return
                item = QtWidgets.QListWidgetItem(str(linking_pairs))
                item.setData(Qt.ItemDataRole.UserRole, linking_pairs)
                self.linking_list.addItem(item)
                self.linking_input.clear()
                self.linking_list.setHidden(
                    False
                )  # Show the list when an item is added
            else:
                raise ValueError
        except Exception as e:
            logger.error(f"An Error occurred while adding linking pair: {e}")
            QtWidgets.QMessageBox.warning(
                self,
                self.tr("Invalid Input"),
                self.tr(
                    "Please enter a valid list of linking pairs like [1,2]."
                ),
            )

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key.Key_Delete:
            if hasattr(self, "linking_list") and self.linking_list is not None:
                selected_items = self.linking_list.selectedItems()
                if selected_items:
                    for item in selected_items:
                        self.linking_list.takeItem(self.linking_list.row(item))
        else:
            super(LabelDialog, self).keyPressEvent(event)

    def remove_linking_item(self, item_widget):
        list_item = self.linking_list.itemWidget(item_widget)
        self.linking_list.takeItem(self.linking_list.row(list_item))
        item_widget.deleteLater()

    def reset_linking(self, kie_linking=None):
        if kie_linking is None:
            kie_linking = []
        self.linking_list.clear()
        unique_pairs = []
        for linking_pair in kie_linking:
            if linking_pair in unique_pairs:
                continue
            unique_pairs.append(linking_pair)
            item = QtWidgets.QListWidgetItem(str(linking_pair))
            item.setData(Qt.ItemDataRole.UserRole, linking_pair)
            self.linking_list.addItem(item)
        self.linking_list.setHidden(False if unique_pairs else True)

    def get_last_label(self):
        return self._last_label

    def get_last_gid(self):
        return self._last_gid

    def sort_labels(self):
        """Sort the items by name, keeping their status data and flags.

        Rebuilding the list with ``addItems`` used to throw away everything
        stored on the items; the status (fork.85) would disappear on every
        sort, so the items are moved instead of recreated.
        """

        items = [
            self.label_list.item(index)
            for index in range(self.label_list.count())
        ]
        items.sort(key=lambda item: natural_sort_key(item.text()))
        self.label_list.blockSignals(True)
        try:
            for item in items:
                self.label_list.takeItem(self.label_list.row(item))
            for index, item in enumerate(items):
                self.label_list.insertItem(index, item)
        finally:
            self.label_list.blockSignals(False)

    def set_dataset_labels(self, labels, dataset_order=True):
        """Replace the class list with the dataset categories (DB mode).

        ``label_list`` is a session list only: it is seeded from the config
        file and grows as objects are created, so a dataset whose categories
        come from the database would otherwise show a stale, unrelated list
        (fork.67 report: 3 categories in the "Classes" tab, 1 in this dialog).
        ``dataset_order=False`` restores plain config labels for JSON mode:
        no 1-based ids are painted and the list may follow the Sort Labels
        setting (fork.92).
        """

        from ..label_categories import apply_categories

        if not dataset_order:
            labels = [label for label in labels if str(label).strip()]
            self.set_category_order([])
            if not labels:
                self.label_list.clear()
                return True
        return apply_categories(
            self,
            labels,
            sort=not dataset_order,
            track_order=dataset_order,
        )

    def add_label_history(self, label, update_last_label=True):
        if update_last_label:
            self._last_label = label
        if self.label_list.findItems(label, QtCore.Qt.MatchFlag.MatchExactly):
            return
        self.add_category_item(label)
        self._reset_tab_cycle()
        if self._sort_labels and not self._dataset_order:
            self.sort_labels()
        items = self.label_list.findItems(
            label, QtCore.Qt.MatchFlag.MatchExactly
        )
        if items:
            self.label_list.setCurrentItem(items[0])

    def remove_label_history(self, label):
        items = self.label_list.findItems(
            label, QtCore.Qt.MatchFlag.MatchExactly
        )
        if not items:
            logger.warning(f"Skipping empty items.")
            return

        for item in items:
            self.label_list.takeItem(self.label_list.row(item))

        if self._last_label == label:
            self._last_label = ""

        if self.edit.text() == label:
            self.edit.clear()

    def label_selected(self, item):
        if self._numeric_mode:
            return
        self._reset_tab_cycle()
        if item is not None:
            status = item.data(LABEL_STATUS_ROLE)
            if status and not is_annotatable(status):
                # A disabled item must never overwrite the class field; the
                # existing object may still keep its own disabled category.
                return
            self.edit.setText(item.text())
        else:
            # Clear the edit field if no item is selected
            self.edit.clear()

    def label_clicked(self, item):
        """Fill the class field even when the clicked item is already current.

        ``currentItemChanged`` does not fire for a click on the current item,
        which is the normal case when the list contains a single class.  The
        click handler keeps that single-class list usable without retyping.
        """
        self._exit_numeric_mode()
        self._reset_tab_cycle()
        self.label_selected(item)
        self.edit.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)

    def validate(self):
        if self._numeric_mode:
            if self._numeric_candidate is None:
                # Do not accept a number as a class name.
                return
            self._commit_numeric_candidate()
        text = self.edit.text()
        if hasattr(text, "strip"):
            text = text.strip()
        else:
            text = text.trimmed()
        if text and self._status_blocked(text):
            return
        if text:
            self.accept()

    def _status_blocked(self, text):
        """Tell the user when a non-enabled category cannot be assigned.

        Keeping the category the dialog was opened with is allowed: an object
        that already uses a disabled class may still be re-saved (fork.85).
        """

        status = self._status_of(text)
        if status is None or is_annotatable(status) or text == self._initial_label:
            return False
        QtWidgets.QMessageBox.warning(
            self,
            self.tr("Category Not Available"),
            self.tr(
                'The category "%s" is not enabled. '
                "Choose an enabled category."
            )
            % text,
        )
        return True

    def label_double_clicked(self, _):
        self.validate()

    def postprocess(self):
        text = self.edit.text()
        if hasattr(text, "strip"):
            text = text.strip()
        else:
            text = text.trimmed()
        self.edit.setText(text)

    def upload_flags(self, flags):
        self._flags = flags

    def update_flags(self, label_new):
        # keep state of shared flags
        flags_old = self.get_flags()

        flags_new = {}
        for pattern, keys in self._flags.items():
            if re.match(pattern, label_new):
                for key in keys:
                    flags_new[key] = flags_old.get(key, False)
        self.set_flags(flags_new)

    def delete_flags(self):
        for i in reversed(range(self.flags_layout.count())):
            item = self.flags_layout.itemAt(i).widget()
            self.flags_layout.removeWidget(item)
            item.setParent(None)

    def reset_flags(self, label=""):
        flags = {}
        for pattern, keys in self._flags.items():
            if re.match(pattern, label):
                for key in keys:
                    flags[key] = False
        self.set_flags(flags)

    def set_flags(self, flags):
        self.delete_flags()
        for key in flags:
            item = QtWidgets.QCheckBox(key, self)
            item.setChecked(flags[key])
            self.flags_layout.addWidget(item)
            item.show()

    def get_flags(self):
        flags = {}
        for i in range(self.flags_layout.count()):
            item = self.flags_layout.itemAt(i).widget()
            flags[item.text()] = item.isChecked()
        return flags

    def get_group_id(self):
        group_id = self.edit_group_id.text()
        if group_id:
            return int(group_id)
        return None

    def get_description(self):
        return self.edit_description.toPlainText()

    def get_difficult_state(self):
        return self.edit_difficult.isChecked()

    def get_review_status(self):
        return next(
            status
            for status, button in self.review_buttons.items()
            if button.isChecked()
        )

    def get_kie_linking(self):
        kie_linking = []
        for index in range(self.linking_list.count()):
            item = self.linking_list.item(index)
            kie_linking.append(item.data(Qt.ItemDataRole.UserRole))
        return kie_linking

    def pop_up(
        self,
        text=None,
        move=True,
        move_mode="auto",
        flags=None,
        group_id=None,
        description=None,
        difficult=False,
        kie_linking=None,
        review_status="pending",
        allow_disabled=False,
    ):
        self._exit_numeric_mode()
        self._reset_tab_cycle()
        self.review_buttons.get(
            review_status, self.review_buttons["pending"]
        ).setChecked(True)
        if kie_linking is None:
            kie_linking = []
        if self._fit_to_content["row"]:
            self.label_list.setMinimumHeight(
                self.label_list.sizeHintForRow(0) * self.label_list.count() + 2
            )
        if self._fit_to_content["column"]:
            self.label_list.setMinimumWidth(
                self.label_list.sizeHintForColumn(0) + 2
            )
        # if text is None, the previous label in self.edit is kept
        if text is None:
            text = self.edit.text()
        # description is always initialized by empty text c.f., self.edit.text
        if description is None:
            description = ""
        self.edit_description.setPlainText(description)
        # Set initial values for kie_linking
        self.reset_linking(kie_linking)
        if flags:
            self.set_flags(flags)
        else:
            self.reset_flags(text)
        if difficult:
            self.edit_difficult.setChecked(True)
        else:
            self.edit_difficult.setChecked(False)
        self.edit.setText(text)
        self.edit.setSelection(0, len(text))
        # Only an *edit* may keep a category that is no longer enabled; a new
        # object must pick an enabled one (fork.85).
        self._initial_label = text if allow_disabled else ""
        if group_id is None:
            self.edit_group_id.clear()
        else:
            self.edit_group_id.setText(str(group_id))
        items = self.label_list.findItems(
            text, QtCore.Qt.MatchFlag.MatchFixedString
        )

        if items:
            if len(items) != 1:
                logger.warning(f"Label list has duplicate '{text}'")
            self.label_list.setCurrentItem(items[0])
            completer = self.edit.completer()
            row = self._completion_row_for(text)
            if completer is not None and row >= 0:
                completer.setCurrentRow(row)
        self.edit.setFocus(QtCore.Qt.FocusReason.PopupFocusReason)

        if move:
            if move_mode == "auto":
                cursor_pos = QtGui.QCursor.pos()
                screen = QtWidgets.QApplication.screenAt(cursor_pos).geometry()
                dialog_frame_size = self.frameGeometry()
                # Calculate the ideal top-left corner position for the dialog based on the mouse click
                ideal_pos = cursor_pos
                # Adjust to prevent the dialog from exceeding the right screen boundary
                if (
                    ideal_pos.x() + dialog_frame_size.width()
                ) > screen.right():
                    ideal_pos.setX(screen.right() - dialog_frame_size.width())
                # Adjust to prevent the dialog's bottom from going off-screen
                if (
                    ideal_pos.y() + dialog_frame_size.height()
                ) > screen.bottom():
                    ideal_pos.setY(
                        screen.bottom() - dialog_frame_size.height()
                    )
                self.move(ideal_pos)
            elif move_mode == "center":
                # Calculate the center position to move the dialog to
                centerPoint = (
                    QtWidgets.QApplication.screenAt(QtGui.QCursor.pos())
                    .geometry()
                    .center()
                )
                qr = self.frameGeometry()
                qr.moveCenter(centerPoint)
                self.move(qr.topLeft())

        if self.exec():
            return (
                self.edit.text(),
                self.get_flags(),
                self.get_group_id(),
                self.get_description(),
                self.get_difficult_state(),
                self.get_kie_linking(),
            )
        return None, None, None, None, False, []
