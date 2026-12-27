import multiprocessing
import os
import os.path as osp
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QHBoxLayout,
    QProgressDialog,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QMessageBox,
)

from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.widgets import Popup
from anylabeling.views.labeling.utils.general import (
    resolve_export_directory,
    resolve_path_within_directory,
)
from anylabeling.views.labeling.utils.qt import new_icon_path
from anylabeling.views.labeling.utils.style import (
    get_cancel_btn_style,
    get_export_option_style,
    get_ok_btn_style,
    get_msg_box_style,
    get_progress_dialog_style,
    get_spinbox_style,
)
from anylabeling.views.file_dialogs import choose_directory

# pylupdate6 only records `tr()` calls inside class bodies.  These
# modules also translate text through `host.tr`/`self.tr` in free
# functions and helpers, where the receiver is the LabelingWidget; the
# constant tells `scripts/translation_scan.py` which context to use
# (see docs/dev/CODE_STRUCTURE_REPORT.md).
TR_CONTEXT = "LabelingWidget"

__all__ = ["save_crop"]


def crop_and_save(
    image_file,
    label,
    points,
    save_path,
    label_to_count,
    shape_type,
    min_width,
    min_height,
):
    """Crops and saves a region from an image.

    Args:
        image_file (str): Path to the source image file
        label (str): Label for the cropped region
        points (np.ndarray): Points defining the region to crop
        save_path (str): Base directory to save cropped images
        label_to_count (dict): Counter for each label type
        shape_type (str): Type of shape used for cropping
        min_width (int): Minimum width of the cropped region
        min_height (int): Minimum height of the cropped region

    The cropped image is saved using the original filename as a prefix.
    """
    image_path = Path(image_file)
    orig_filename = image_path.stem
    dst_path = resolve_export_directory(save_path, label)

    # Calculate crop coordinates
    x, y, w, h = cv2.boundingRect(points)
    if w < min_width or h < min_height:
        return
    xmin, ymin, xmax, ymax = x, y, x + w, y + h

    # Read image safely handling non-ASCII paths
    try:
        image = cv2.imdecode(
            np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR
        )
        if image is None:
            raise ValueError(f"Failed to read image: {image_file}")
    except Exception as e:
        logger.error(f"Error reading image: {str(e)}")
        return

    # Crop image with bounds checking
    height, width = image.shape[:2]
    xmin, ymin = max(0, xmin), max(0, ymin)
    xmax, ymax = min(width, xmax), min(height, ymax)

    if xmin >= xmax or ymin >= ymax:
        logger.warning(
            f"Invalid crop region: xmin={xmin}, xmax={xmax}, ymin={ymin}, ymax={ymax}"
        )
        return

    cropped_image = image[ymin:ymax, xmin:xmax]
    if cropped_image.size == 0:
        logger.warning(f"Empty cropped image, skipping save")
        return

    # Create output directory
    dst_path.mkdir(parents=True, exist_ok=True)

    # Update counter and create output filename
    label_to_count[label] = label_to_count.get(label, 0) + 1
    dst_file = resolve_path_within_directory(
        dst_path / f"{orig_filename}_{label_to_count[label]}-{shape_type}.jpg",
        save_path,
    )

    # Save image safely handling non-ASCII paths
    try:
        is_success, buf = cv2.imencode(".jpg", cropped_image)
        if is_success and buf is not None:
            with open(str(dst_file), "wb") as f:
                f.write(buf.tobytes())
        else:
            raise ValueError(f"Failed to save image: {dst_file}")
    except Exception as e:
        logger.error(f"Error saving image: {str(e)}")


def _shapes_for_image(image_file, repository, dataset_root):
    """Return the shape dictionaries stored for one dataset image.

    The dataset database is the only annotation store (T29 Batch 3b): no
    ``<image>.json`` sidecar is read.  Images that are not part of the open
    dataset simply contribute no shapes, which matches the old behaviour of
    skipping images without a label file.
    """

    try:
        relative = (
            Path(image_file).resolve().relative_to(dataset_root).as_posix()
        )
    except (OSError, TypeError, ValueError):
        logger.warning(
            "Image is outside the dataset root; skipping crop: %s", image_file
        )
        return []
    image = repository.find_image(relative)
    if image is None:
        logger.warning(
            "Image is not registered in the dataset; skipping crop: %s",
            image_file,
        )
        return []
    return list(repository.load_annotation(int(image["id"])).shapes)


def _crop_work_items(
    image_files,
    repository,
    dataset_root,
    save_path,
    min_width,
    min_height,
):
    """Build worker arguments from the shapes stored in the database.

    Shapes are serialized into each worker's arguments so the multiprocessing
    pool never receives a Qt widget, repository or SQLite connection.  Every
    image starts its per-label sequence at 1, as before.
    """

    root = Path(dataset_root).resolve()
    start_indices = {}
    image_shapes = []
    for image_file in image_files:
        shapes = _shapes_for_image(image_file, repository, root)
        image_shapes.append((image_file, shapes))
        for shape in shapes:
            label = shape.get("label", "")
            if label:
                start_indices.setdefault(label, 1)
    return [
        (
            image_file,
            shapes,
            save_path,
            min_width,
            min_height,
            start_indices.copy(),
        )
        for image_file, shapes in image_shapes
    ]


def process_single_image(args):
    """Crop the stored shapes of one image.

    Args:
        args: Tuple containing
        (image_file, shapes, save_path, min_width, min_height, label_start_indices)

    ``shapes`` is the list of stored shape dictionaries for the image, read
    from the dataset database by :func:`save_crop` before workers start.  The
    worker therefore receives plain data only and never opens a database
    connection, Qt object or JSON sidecar.
    """
    (
        image_file,
        shapes,
        save_path,
        min_width,
        min_height,
        label_start_indices,
    ) = args
    try:
        shapes = shapes or []
        image_path = Path(image_file)
        orig_filename = image_path.stem

        try:
            image = cv2.imdecode(
                np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR
            )
            if image is None:
                raise ValueError(f"Failed to read image: {image_file}")
        except Exception as e:
            logger.error(f"Error reading image: {str(e)}")
            return False

        for shape in shapes:
            label = shape.get("label", "")
            points = np.array(shape.get("points", [])).astype(np.int32)
            shape_type = shape.get("shape_type", "")

            if (
                shape_type not in ["rectangle", "polygon", "rotation"]
                or len(points) < 3
            ):
                continue

            dst_path = resolve_export_directory(save_path, label)
            current_index = label_start_indices.get(label, 1)
            label_start_indices[label] = current_index + 1

            x, y, w, h = cv2.boundingRect(points)
            if w < min_width or h < min_height:
                continue

            height, width = image.shape[:2]
            xmin, ymin = max(0, x), max(0, y)
            xmax, ymax = min(width, x + w), min(height, y + h)

            if xmin >= xmax or ymin >= ymax:
                logger.warning(
                    f"Invalid crop region: xmin={xmin}, xmax={xmax}, ymin={ymin}, ymax={ymax}"
                )
                continue

            cropped_image = image[ymin:ymax, xmin:xmax]
            if cropped_image.size == 0:
                logger.warning(f"Empty cropped image for {image_file}")
                continue

            dst_path.mkdir(parents=True, exist_ok=True)

            dst_file = resolve_path_within_directory(
                dst_path / f"{orig_filename}_{current_index}-{shape_type}.jpg",
                save_path,
            )

            try:
                is_success, buf = cv2.imencode(".jpg", cropped_image)
                if is_success and buf is not None:
                    with open(str(dst_file), "wb") as f:
                        f.write(buf.tobytes())
                else:
                    raise ValueError(f"Failed to save image: {dst_file}")
            except Exception as e:
                logger.error(f"Error saving image: {str(e)}")

        return True
    except Exception as e:
        logger.error(f"Error processing {image_file}: {str(e)}")
        return False


def save_crop(self):
    """Save cropped images from the active dataset's stored shapes.

    Shapes come from the dataset database (T29 Batch 3b); the legacy
    ``<image>.json`` sidecar is never read.  Cropped images are export
    artifacts and may be written to the folder chosen in the dialog.
    """

    if not self.filename:
        popup = Popup(
            self.tr("Please load an image folder before proceeding!"),
            self,
            msec=1000,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(self, position="center")
        return

    repository = getattr(self, "dataset_repository", None)
    dataset_root = getattr(self, "dataset_root", None)
    if repository is None or not dataset_root:
        logger.warning(
            "Cannot save cropped images: no dataset repository is available."
        )
        popup = Popup(
            self.tr("Open a dataset before saving cropped images."),
            self,
            msec=1000,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(self, position="center")
        return

    dialog = QDialog(self)
    dialog.setWindowTitle(self.tr("Cropped Image Options"))
    dialog.setMinimumWidth(500)
    dialog.setStyleSheet(get_export_option_style())

    layout = QVBoxLayout()
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(16)

    path_label = QLabel(self.tr("Save Path"))
    layout.addWidget(path_label)

    path_input_layout = QHBoxLayout()
    path_input_layout.setSpacing(8)

    path_edit = QLineEdit()
    path_edit.setText(
        osp.realpath(osp.join(osp.dirname(self.filename), "..", "crops"))
    )
    path_edit.setPlaceholderText(self.tr("Select Save Directory"))

    def browse_export_path():
        path = choose_directory(
            self,
            self.tr("Select Save Directory"),
            path_edit.text(),
        )
        if path:
            path_edit.setText(path)

    path_button = QPushButton(self.tr("Browse"))
    path_button.clicked.connect(browse_export_path)
    path_button.setStyleSheet(get_cancel_btn_style())

    path_input_layout.addWidget(path_edit)
    path_input_layout.addWidget(path_button)
    layout.addLayout(path_input_layout)

    # Grid keeps spinboxes and buttons in the same right-side column
    grid = QGridLayout()
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(12)
    grid.setColumnStretch(0, 1)

    min_width_label = QLabel(self.tr("Minimum width:"))
    min_width_spin = QSpinBox()
    min_width_spin.setRange(0, 10000)
    min_width_spin.setValue(0)
    min_width_spin.setStyleSheet(get_spinbox_style())
    grid.addWidget(min_width_label, 0, 0)
    grid.addWidget(min_width_spin, 0, 1)

    min_height_label = QLabel(self.tr("Minimum height:"))
    min_height_spin = QSpinBox()
    min_height_spin.setRange(0, 10000)
    min_height_spin.setValue(0)
    min_height_spin.setStyleSheet(get_spinbox_style())
    grid.addWidget(min_height_label, 1, 0)
    grid.addWidget(min_height_spin, 1, 1)

    cancel_button = QPushButton(self.tr("Cancel"))
    cancel_button.clicked.connect(dialog.reject)
    cancel_button.setStyleSheet(get_cancel_btn_style())

    ok_button = QPushButton(self.tr("OK"))
    ok_button.clicked.connect(dialog.accept)
    ok_button.setStyleSheet(get_ok_btn_style())

    button_layout = QHBoxLayout()
    button_layout.setContentsMargins(0, 4, 0, 0)
    button_layout.setSpacing(8)
    button_layout.addWidget(cancel_button)
    button_layout.addWidget(ok_button)
    grid.addLayout(button_layout, 2, 1)

    layout.addLayout(grid)

    dialog.setLayout(layout)
    result = dialog.exec()

    if not result:
        return

    save_path = path_edit.text()

    if osp.exists(save_path):
        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Icon.Warning)
        msg_box.setWindowTitle(self.tr("Output Directory Exists!"))
        msg_box.setText(self.tr("Directory already exists. Choose an action:"))
        msg_box.setInformativeText(
            self.tr(
                "• Overwrite - Overwrite existing directory\n"
                "• Cancel - Abort export"
            )
        )

        msg_box.addButton(self.tr("Overwrite"), QMessageBox.ButtonRole.YesRole)
        cancel_button = msg_box.addButton(
            self.tr("Cancel"), QMessageBox.ButtonRole.RejectRole
        )
        msg_box.setStyleSheet(get_msg_box_style())
        msg_box.exec()

        clicked_button = msg_box.clickedButton()
        if clicked_button == cancel_button:
            return
        else:
            shutil.rmtree(save_path)
            os.makedirs(save_path)
    else:
        os.makedirs(save_path)

    image_file_list = (
        [self.filename] if not self.image_list else self.image_list
    )

    progress_dialog = QProgressDialog(
        self.tr("Processing..."),
        self.tr("Cancel"),
        0,
        len(image_file_list),
        self,
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(400)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setStyleSheet(
        get_progress_dialog_style(color="#1d1d1f", height=20)
    )
    progress_dialog.show()

    QApplication.processEvents()

    try:
        process_args = _crop_work_items(
            image_file_list,
            repository,
            dataset_root,
            save_path,
            min_width_spin.value(),
            min_height_spin.value(),
        )

        is_frozen = getattr(sys, "frozen", False)

        if is_frozen:
            logger.info(
                "Running in PyInstaller environment, using single-thread processing"
            )
            for i, args in enumerate(process_args):
                process_single_image(args)
                progress_dialog.setValue(i + 1)
                QApplication.processEvents()

                if progress_dialog.wasCanceled():
                    return
        else:
            # Use multiprocessing to process images in parallel in the dev environment only.
            num_cores = max(1, int(multiprocessing.cpu_count() * 0.9))
            with multiprocessing.Pool(processes=num_cores) as pool:
                for i, _ in enumerate(
                    pool.imap(process_single_image, process_args)
                ):
                    progress_dialog.setValue(i + 1)
                    QApplication.processEvents()

                    if progress_dialog.wasCanceled():
                        pool.terminate()
                        pool.join()
                        return

        progress_dialog.close()
        popup = Popup(
            self.tr(
                f"Cropped images successfully!\nResults have been saved to:\n{save_path}"
            ),
            self,
            msec=3000,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        progress_dialog.close()
        logger.error(f"Error occurred while exporting cropped images: {e}")
        popup = Popup(
            self.tr("Error occurred while exporting cropped images!"),
            self,
            msec=3000,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")
