from dataclasses import replace

from PyQt6 import QtWidgets
from PyQt6.QtCore import QCoreApplication, Qt
from PyQt6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QCheckBox,
    QPushButton,
    QMessageBox,
    QProgressDialog,
)
from PyQt6.QtGui import QImage

from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils.dataset_tools import (
    apply_row_shape_count,
    dataset_image_entries,
)
from anylabeling.views.labeling.utils.qt import new_icon_path
from anylabeling.views.labeling.utils.style import (
    get_dialog_style,
    get_ok_btn_style,
    get_spinbox_style,
)
from anylabeling.views.labeling.widgets.popup import Popup


class ShapeModifyDialog(QDialog):
    """Batch operations on dataset annotations (T29 Batch 3c).

    The operations used to read, rewrite and delete ``<image>.json`` sidecars.
    In database mode they load/save annotations through the dataset
    repository, and "Delete All Images" routes through the host's recycle-bin
    entry point instead of moving files into ``_delete_``.  Legacy sidecars
    are never read or written.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.setWindowTitle(self.tr("Shape Manager"))
        self.setModal(True)
        self.setFixedSize(480, 240)

        self.repository = getattr(parent, "dataset_repository", None)
        self.entries = dataset_image_entries(
            parent, repository=self.repository
        )
        self.image_file_list = [path for path, _row in self.entries]
        self.need_reload = True

        current_index = 1
        if (
            self.parent.filename
            and str(self.parent.filename) in self.parent.fn_to_index
        ):
            current_index = (
                self.parent.fn_to_index[str(self.parent.filename)] + 1
            )

        self.start_index = current_index
        self.end_index = 0

        self.setStyleSheet(get_dialog_style())

        self.init_ui()

    def get_image_file_list(self):
        """
        Retrieves the image files of the current list (dataset order).

        Returns:
            list: List of image file paths.
        """
        return list(self.image_file_list)

    def init_ui(self):
        """
        Initializes the user interface components.
        """
        layout = QVBoxLayout()
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        self.delete_annotations_cb = QCheckBox(
            self.tr("Delete All Annotations")
        )
        self.delete_annotations_cb.setToolTip(
            self.tr("Delete annotation files in the selected frame range")
        )
        self.delete_annotations_cb.toggled.connect(self.on_checkbox_toggled)

        self.delete_images_cb = QCheckBox(
            self.tr("Delete All Images with Annotations")
        )
        self.delete_images_cb.setToolTip(
            self.tr(
                "Delete both image and annotation files in the selected frame range"
            )
        )
        self.delete_images_cb.toggled.connect(self.on_checkbox_toggled)

        self.remove_selected_cb = QCheckBox(self.tr("Remove Selected Shapes"))
        self.remove_selected_cb.setToolTip(
            self.tr(
                "Remove shapes matching selected objects from frames in the range"
            )
        )
        self.remove_selected_cb.toggled.connect(self.on_checkbox_toggled)

        self.add_selected_cb = QCheckBox(self.tr("Add Selected Shapes"))
        self.add_selected_cb.setToolTip(
            self.tr("Add selected shapes to frames in the selected range")
        )
        self.add_selected_cb.toggled.connect(self.on_checkbox_toggled)

        layout.addWidget(self.delete_annotations_cb)
        layout.addWidget(self.delete_images_cb)
        layout.addWidget(self.remove_selected_cb)
        layout.addWidget(self.add_selected_cb)

        self.update_checkbox_state()

        layout.addStretch()

        bottom_layout = QHBoxLayout()
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(8)
        from_label = QLabel("From:")
        self.from_input = QtWidgets.QSpinBox()
        self.from_input.setMinimum(1)
        self.from_input.setMaximum(len(self.image_file_list))
        self.from_input.setValue(self.start_index)
        self.from_input.setFixedWidth(104)
        self.from_input.setStyleSheet(get_spinbox_style())

        to_label = QLabel("To:")
        self.to_input = QtWidgets.QSpinBox()
        self.to_input.setMinimum(0)
        self.to_input.setMaximum(len(self.image_file_list))
        self.to_input.setSpecialValueText(" ")
        self.to_input.setValue(self.end_index)
        self.to_input.setFixedWidth(104)
        self.to_input.setStyleSheet(get_spinbox_style())

        self.ok_button = QPushButton("Go")
        self.ok_button.setFixedSize(124, 36)
        self.ok_button.setStyleSheet(get_ok_btn_style())
        self.ok_button.clicked.connect(self.accept)

        bottom_layout.addWidget(from_label)
        bottom_layout.addWidget(self.from_input)
        bottom_layout.addWidget(to_label)
        bottom_layout.addWidget(self.to_input)
        bottom_layout.addStretch()
        bottom_layout.addWidget(self.ok_button)

        layout.addLayout(bottom_layout)
        self.setLayout(layout)

    def update_checkbox_state(self):
        """
        Updates the enabled state of operation checkboxes based on selection.
        """
        selected_shapes = self.parent.canvas.selected_shapes
        has_selection = len(selected_shapes) > 0

        if not has_selection:
            self.remove_selected_cb.setEnabled(False)
            self.add_selected_cb.setEnabled(False)
        else:
            self.remove_selected_cb.setEnabled(True)
            self.add_selected_cb.setEnabled(True)

    def on_checkbox_toggled(self):
        """
        Handles checkbox toggle events to ensure mutual exclusivity.
        """
        sender = self.sender()
        if sender.isChecked():
            checkboxes = [
                self.delete_annotations_cb,
                self.delete_images_cb,
                self.remove_selected_cb,
                self.add_selected_cb,
            ]
            for cb in checkboxes:
                if cb != sender:
                    cb.setChecked(False)

    def accept(self):
        """
        Validates inputs and executes the selected operation.
        """
        start_idx = self.from_input.value()
        end_idx = self.to_input.value()

        if end_idx == 0:
            QMessageBox.warning(
                self,
                self.tr("Invalid Range"),
                self.tr("Please specify the end frame index"),
            )
            return

        if start_idx > end_idx:
            QMessageBox.warning(
                self,
                self.tr("Invalid Range"),
                self.tr("Start index cannot be greater than end index"),
            )
            return

        operation_name = ""
        if self.delete_annotations_cb.isChecked():
            operation_name = self.tr("Delete All Annotations")
        elif self.delete_images_cb.isChecked():
            operation_name = self.tr("Delete All Images with Annotations")
        elif self.remove_selected_cb.isChecked():
            operation_name = self.tr("Remove Selected Shapes")
        elif self.add_selected_cb.isChecked():
            operation_name = self.tr("Add Selected Shapes")
        else:
            QMessageBox.information(
                self,
                self.tr("No Operation"),
                self.tr("Please select an operation to perform"),
            )
            return

        template = self.tr(
            "Are you sure you want to perform '%s' on frames %s to %s?"
        )
        confirm_msg = template % (operation_name, start_idx, end_idx)

        reply = QMessageBox.question(
            self,
            self.tr("Confirm Operation"),
            confirm_msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        if self.delete_annotations_cb.isChecked():
            self.delete_annotations_in_range(start_idx, end_idx)
        elif self.delete_images_cb.isChecked():
            self.delete_images_in_range(start_idx, end_idx)
            self.need_reload = False
        elif self.remove_selected_cb.isChecked():
            self.remove_selected_shapes_in_range(start_idx, end_idx)
        elif self.add_selected_cb.isChecked():
            self.add_selected_shapes_to_range(start_idx, end_idx)

        super().accept()

    def delete_annotations_in_range(self, start_idx, end_idx):
        """
        Clears the annotations of the images in the selected frame range.

        Only annotation objects and their relations are removed; image-level
        metadata (tags, flags, description, split, attribution) is kept so the
        image rows stay intact in the dataset database.

        Args:
            start_idx (int): Starting frame index (inclusive).
            end_idx (int): Ending frame index (inclusive).
        """
        repository = self.repository
        if repository is None:
            logger.error(
                "Cannot clear annotations: no dataset is open."
            )
            return
        cleared_count = 0
        removed_shapes = 0

        for image_file, row in self.entries[start_idx - 1 : end_idx]:
            try:
                annotation = repository.load_annotation(int(row["id"]))
                if not annotation.shapes:
                    continue
                removed_shapes += len(annotation.shapes)
                updated = replace(
                    annotation, shapes=[], relations=[]
                )
                repository.save_annotation(int(row["id"]), updated)
                cleared_count += 1
                apply_row_shape_count(self.parent, image_file, 0)
            except Exception as e:
                logger.error(
                    f"Error clearing annotations for {image_file}: {e}"
                )

        logger.info(
            f"Cleared annotations in {cleared_count} images "
            f"({removed_shapes} shapes) in range {start_idx}-{end_idx}"
        )

        template = self.tr("Removed %s shapes")
        popup = Popup(
            template % removed_shapes,
            self.parent,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self.parent, position="center")

    def delete_images_in_range(self, start_idx, end_idx):
        """
        Moves the images in the selected frame range to the recycle bin.

        Database-mode deletion goes through the host recycle-bin entry point
        (the image file is moved under ``.trash`` and the row is soft-deleted),
        so the operation stays recoverable and no ``<image>.json`` sidecar is
        removed.

        Args:
            start_idx (int): Starting frame index (inclusive).
            end_idx (int): Ending frame index (inclusive).
        """
        if self.repository is None:
            logger.error("Cannot delete images: no dataset is open.")
            return
        paths = [
            image_file
            for image_file, _row in self.entries[start_idx - 1 : end_idx]
        ]
        if not paths:
            return
        move_to_trash = getattr(
            self.parent, "move_images_to_trash", None
        )
        if not callable(move_to_trash):
            logger.error(
                "Cannot delete images: the host has no recycle-bin entry."
            )
            return
        try:
            moved_count, errors = move_to_trash(paths)
        except Exception as e:
            logger.error(f"Error deleting images: {e}")
            return
        for error in errors or ():
            logger.error(f"Error moving image to the recycle bin: {error}")

        logger.info(
            f"Moved {moved_count} image files to the recycle bin "
            f"in range {start_idx}-{end_idx}"
        )

        template = QCoreApplication.translate(
            "LabelingWidget", "Moved %d image(s) to the recycle bin."
        )
        popup = Popup(
            template % moved_count,
            self.parent,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self.parent, position="center")

    def shapes_are_identical(self, shape1, shape2, tolerance=1.0):
        """
        Checks if two shapes are identical.

        Args:
            shape1: The first shape to compare.
            shape2: The second shape to compare.
            tolerance (float): Tolerance for coordinate comparison, defaults to 1.0.

        Returns:
            bool: True if shapes are identical, False otherwise.
        """
        if shape1.label != shape2.label:
            return False
        if shape1.shape_type != shape2.shape_type:
            return False
        if len(shape1.points) != len(shape2.points):
            return False
        for p1, p2 in zip(shape1.points, shape2.points):
            if (
                abs(p1.x() - p2.x()) > tolerance
                or abs(p1.y() - p2.y()) > tolerance
            ):
                return False
        if len(shape1.holes) != len(shape2.holes):
            return False
        for ring1, ring2 in zip(shape1.holes, shape2.holes):
            if len(ring1) != len(ring2):
                return False
            for p1, p2 in zip(ring1, ring2):
                if (
                    abs(p1.x() - p2.x()) > tolerance
                    or abs(p1.y() - p2.y()) > tolerance
                ):
                    return False
        return True

    def is_shape_within_bounds(self, shape, image_width, image_height):
        """
        Checks if a shape is within image boundaries.

        Args:
            shape: The shape to check.
            image_width (int): Width of the image.
            image_height (int): Height of the image.

        Returns:
            bool: True if shape is within bounds, False otherwise.
        """
        for point in shape.points:
            if point.x() < 0 or point.x() > image_width:
                return False
            if point.y() < 0 or point.y() > image_height:
                return False
        return True

    def remove_selected_shapes_in_range(self, start_idx, end_idx):
        """
        Removes shapes matching the canvas selection from the database.

        Args:
            start_idx (int): Starting frame index (inclusive).
            end_idx (int): Ending frame index (inclusive).
        """
        selected_shapes = self.parent.canvas.selected_shapes
        repository = self.repository
        if not selected_shapes or repository is None:
            return

        progress_dialog = QProgressDialog(
            self.tr("Processing..."),
            self.tr("Cancel"),
            0,
            end_idx - start_idx + 1,
            self,
        )
        progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        progress_dialog.setWindowTitle(self.tr("Removing Shapes"))
        progress_dialog.setMinimumWidth(400)

        removed_count = 0
        processed = 0

        for image_file, row in self.entries[start_idx - 1 : end_idx]:
            if progress_dialog.wasCanceled():
                break

            try:
                annotation = repository.load_annotation(int(row["id"]))
                all_shapes = annotation.shapes
                if not all_shapes:
                    processed += 1
                    progress_dialog.setValue(processed)
                    continue

                remove_indices = set()
                for index, shape_data in enumerate(all_shapes):
                    shape = Shape().load_from_dict(shape_data, close=False)
                    if shape.locked:
                        continue
                    for selected_shape in selected_shapes:
                        if self.shapes_are_identical(
                            shape, selected_shape
                        ):
                            remove_indices.add(index)
                            break

                if remove_indices:
                    remaining = [
                        shape
                        for index, shape in enumerate(all_shapes)
                        if index not in remove_indices
                    ]
                    updated = replace(annotation, shapes=remaining)
                    repository.save_annotation(int(row["id"]), updated)
                    removed_count += len(remove_indices)
                    apply_row_shape_count(
                        self.parent, image_file, len(remaining)
                    )
            except Exception as e:
                logger.error(f"Error processing {image_file}: {e}")

            processed += 1
            progress_dialog.setValue(processed)

        progress_dialog.close()

        logger.info(
            f"Removed {removed_count} shapes in range {start_idx}-{end_idx}"
        )

        template = self.tr("Removed %s shapes")
        message = template % removed_count

        popup = Popup(
            message,
            self.parent,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self.parent, position="center")

    def add_selected_shapes_to_range(self, start_idx, end_idx):
        """
        Adds the canvas selection to the database annotations in the range.

        Database-loaded shapes carry a ``shape_id``; copied shapes drop it so
        the repository assigns a fresh uuid per target image instead of
        reusing another image's object id.  Existing objects and image-level
        metadata are preserved.

        Args:
            start_idx (int): Starting frame index (inclusive).
            end_idx (int): Ending frame index (inclusive).
        """
        selected_shapes = self.parent.canvas.selected_shapes
        repository = self.repository
        if not selected_shapes or repository is None:
            return

        progress_dialog = QProgressDialog(
            self.tr("Processing..."),
            self.tr("Cancel"),
            0,
            end_idx - start_idx + 1,
            self,
        )
        progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        progress_dialog.setWindowTitle(self.tr("Adding Shapes"))
        progress_dialog.setMinimumWidth(400)

        added_count = 0
        skipped_count = 0
        processed = 0

        for image_file, row in self.entries[start_idx - 1 : end_idx]:
            if progress_dialog.wasCanceled():
                break

            image_width = int(row.get("width") or 0)
            image_height = int(row.get("height") or 0)
            if image_width <= 0 or image_height <= 0:
                image = QImage(image_file)
                if image.isNull():
                    processed += 1
                    progress_dialog.setValue(processed)
                    continue
                image_width = image.width()
                image_height = image.height()

            try:
                annotation = repository.load_annotation(int(row["id"]))
                existing_shapes = list(annotation.shapes)
                known_shapes = [
                    Shape().load_from_dict(shape_data, close=False)
                    for shape_data in existing_shapes
                ]
                additions = []

                for selected_shape in selected_shapes:
                    if not self.is_shape_within_bounds(
                        selected_shape, image_width, image_height
                    ):
                        skipped_count += 1
                        continue

                    already_exists = False
                    for shape in known_shapes:
                        if self.shapes_are_identical(shape, selected_shape):
                            already_exists = True
                            break

                    if not already_exists:
                        payload = selected_shape.to_dict()
                        payload.pop("shape_id", None)
                        additions.append(payload)
                        known_shapes.append(selected_shape)
                        added_count += 1

                if additions:
                    updated = replace(
                        annotation,
                        shapes=existing_shapes + additions,
                    )
                    repository.save_annotation(int(row["id"]), updated)
                    apply_row_shape_count(
                        self.parent,
                        image_file,
                        len(existing_shapes) + len(additions),
                    )

            except Exception as e:
                logger.error(f"Error processing {image_file}: {e}")

            processed += 1
            progress_dialog.setValue(processed)

        progress_dialog.close()

        logger.info(
            f"Added {added_count} shapes in range {start_idx}-{end_idx} and skipped {skipped_count} out-of-bounds shapes"
        )

        template = self.tr("Added %s shapes")
        message = template % added_count
        if skipped_count > 0:
            template_skipped = self.tr(" and skipped %s out-of-bounds shapes")
            message += template_skipped % skipped_count

        popup = Popup(
            message,
            self.parent,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self.parent, position="center")
