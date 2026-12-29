import json
import os.path as osp
import time

from PyQt6 import QtWidgets
from PyQt6.QtCore import QCoreApplication, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QVBoxLayout,
    QProgressDialog,
)

from anylabeling.services.export.destination import (
    default_dataset_name,
)
from anylabeling.services.export import controller as export_controller
from anylabeling.services.export.source import (
    collect_dataset_annotations as _collect_dataset_annotations,
    dataset_annotation_data as _dataset_annotation_data,
    dataset_category_names as _dataset_category_names,
    empty_annotation_data as _empty_annotation_data,
    get_yolo_export_files as _get_yolo_export_files,
    get_yolo_source_root as _get_yolo_source_root,
    ordered_unique_images as _ordered_unique_images,
    tlabel_grade_tag_count as _tlabel_grade_tag_count,
    tlabel_image_size as _tlabel_image_size,
    tlabel_source as _tlabel_source,
    validate_yolo_export_path as _validate_yolo_export_path,
    yolo_split_for_image as _yolo_split_for_image,
)
from anylabeling.views.labeling.label_converter import (
    LabelConverter,
    PoseClassError,
    PoseGroupError,
)
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.widgets import Popup
from anylabeling.views.labeling.widgets.export_destination_dialog import (
    choose_export_destination,
    create_export_directory,
)
from anylabeling.views.labeling.utils.qt import new_icon_path
from anylabeling.views.labeling.utils.style import *
from anylabeling.views.file_dialogs import (
    choose_open_file,
    choose_save_file,  # kept as a patch point for legacy export tests
)

# pylupdate6 only records `tr()` calls inside class bodies.  These
# modules also translate text through `host.tr`/`self.tr` in free
# functions and helpers, where the receiver is the LabelingWidget; the
# constant tells `scripts/translation_scan.py` which context to use
# (see docs/dev/CODE_STRUCTURE_REPORT.md).
TR_CONTEXT = "LabelingWidget"


class ExportThread(QThread):
    finished = pyqtSignal(bool, str)

    def __init__(
        self,
        converter,
        image_list,
        save_path,
        mode,
        prefix=None,
        annotations=None,
    ):
        super().__init__()
        self.converter = converter
        self.image_list = image_list
        self.save_path = save_path
        self.mode = mode
        self.prefix = prefix
        # Snapshot of ``{abspath(image_file): XLABEL data}`` built on the GUI
        # thread.  The worker thread only hands it to the converter; it never
        # touches the dataset repository, Qt widgets or JSON files.
        self.annotations = annotations if annotations is not None else {}

    def run(self):
        try:
            time.sleep(1)
            export_controller.run_converter_export(
                self.converter,
                self.image_list,
                self.save_path,
                self.mode,
                prefix=self.prefix,
                annotations=self.annotations,
            )
            self.finished.emit(True, "")
        except Exception as e:
            self.finished.emit(False, str(e))


def _warn_non_enabled_categories(self):
    """Non-blocking hint about disabled categories that still own objects.

    The class order is never filtered by status (fork.85), so the exported
    class ids stay stable; the user only needs to know that those categories
    still participate.
    """

    repository = getattr(self, "dataset_repository", None)
    if repository is None:
        return
    try:
        rows = repository.non_enabled_category_counts()
    except Exception as error:  # noqa: BLE001 - must not block the export
        logger.warning(f"Failed to read non-enabled categories: {error}")
        return
    if not isinstance(rows, (list, tuple)) or not rows:
        return
    message = self.tr(
        "%d non-enabled categories still have objects; the export keeps "
        "their class order."
    ) % len(rows)
    logger.warning(message)
    popup = Popup(
        message,
        self,
        msec=8000,
        icon=new_icon_path("warning", "svg"),
    )
    popup.show_popup(self, position="center")


def _check_filename_exist(self):
    if not self.may_continue():
        return False

    if not self.filename:
        popup = Popup(
            self.tr("Please load an image folder before proceeding!"),
            self,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(self, position="center")
        return False

    # GUI export reads annotations from the dataset database only.  Without an
    # open dataset there is nothing authoritative to export, and a JSON
    # sidecar must not be used as a silent fallback (T29 Batch 4).
    if (
        getattr(self, "dataset_repository", None) is None
        or not getattr(self, "dataset_root", None)
    ):
        popup = Popup(
            self.tr("Open a dataset before opening images."),
            self,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(self, position="center")
        return False

    _warn_non_enabled_categories(self)
    return True


def _show_yolo_export_error(parent, image_file, error):
    image_path = osp.abspath(image_file) if image_file else None
    message = (
        QCoreApplication.translate("LabelingWidget", "Failed on image: %s")
        % image_path
        if image_path
        else QCoreApplication.translate("LabelingWidget", "Export failed.")
    )
    if isinstance(error, PoseGroupError):
        message += "\n\n" + QCoreApplication.translate(
            "LabelingWidget",
            "Reason: Pose instance grouping is incomplete or mismatched.\n"
            "Please ensure that each instance has one bounding box and that "
            "its bounding box and keypoints use the same numeric group ID.",
        )
    elif isinstance(error, PoseClassError):
        message += "\n\n" + QCoreApplication.translate(
            "LabelingWidget",
            "Reason: The bounding box label is not defined in the pose "
            "configuration.\nPlease ensure that the bounding box label is "
            "listed under classes in the pose YAML file.",
        )
    elif str(error):
        message += "\n\n" + QCoreApplication.translate(
            "LabelingWidget", "Reason: %s"
        ) % str(error)

    msg_box = QtWidgets.QMessageBox(parent)
    msg_box.setIcon(QtWidgets.QMessageBox.Icon.Critical)
    msg_box.setWindowTitle(
        QCoreApplication.translate("LabelingWidget", "Export Failed")
    )
    msg_box.setText(message)
    msg_box.addButton(QtWidgets.QMessageBox.StandardButton.Ok)
    msg_box.setStyleSheet(get_msg_box_style())
    msg_box.exec()

    loaded_image_path = (
        osp.abspath(parent.filename) if parent.filename else None
    )
    if image_path and image_path != loaded_image_path:
        parent.load_file(image_file)


def _add_export_options(layout):
    layout.addWidget(
        QtWidgets.QLabel(
            QCoreApplication.translate("LabelingWidget", "Export Options")
        )
    )
    options = [
        QtWidgets.QCheckBox(
            QCoreApplication.translate(
                "LabelingWidget", "Save with images?"
            )
        ),
        QtWidgets.QCheckBox(
            QCoreApplication.translate(
                "LabelingWidget", "Skip empty labels?"
            )
        ),
    ]
    grid = QtWidgets.QGridLayout()
    grid.addWidget(options[0], 0, 0)
    grid.addWidget(options[1], 0, 1)
    layout.addLayout(grid)
    return options


def export_yolo_annotation(self, mode):
    if not _check_filename_exist(self):
        return

    # Handle config/classes file selection based on mode
    if mode == "pose":
        filter = QCoreApplication.translate(
            "LabelingWidget", "Classes Files (*.yaml);;All Files (*)"
        )
        self.yaml_file = choose_open_file(
            self,
            QCoreApplication.translate(
                "LabelingWidget",
                "Select a specific yolo-pose config file",
            ),
            "",
            filter,
        )
        if not self.yaml_file:
            return
        try:
            converter = LabelConverter(pose_cfg_file=self.yaml_file)
        except Exception as e:
            logger.error(f"Failed to load pose config: {self.yaml_file}: {e}")
            popup = Popup(
                QCoreApplication.translate(
                    "LabelingWidget", "Invalid pose config file:\n%s"
                )
                % str(e),
                self,
                icon=new_icon_path("error", "svg"),
            )
            popup.show_popup(self, popup_height=65, position="center")
            return

    elif mode in ["hbb", "obb", "seg"]:
        dataset_classes = _dataset_category_names(self)
        if dataset_classes:
            converter = LabelConverter(classes=dataset_classes)
        else:
            filter = QCoreApplication.translate(
                "LabelingWidget", "Classes Files (*.txt);;All Files (*)"
            )
            self.classes_file = choose_open_file(
                self,
                QCoreApplication.translate(
                    "LabelingWidget", "Select a specific classes file"
                ),
                "",
                filter,
            )
            if not self.classes_file:
                return
            converter = LabelConverter(classes_file=self.classes_file)

    source_root = _get_yolo_source_root(
        self.filename, getattr(self, "last_open_dir", None)
    )

    split_layout = mode in ("hbb", "obb", "seg")

    def configure(dialog):
        if split_layout:
            dialog.set_note(
                QCoreApplication.translate(
                    "LabelingWidget",
                    "Images and labels are written to train/val/test/none "
                    "subdirectories; data.yaml is generated.",
                )
            )
        dialog.export_options = _add_export_options(dialog.content_layout)

    chosen = choose_export_destination(
        self,
        source_root=source_root,
        default_parent=osp.realpath(osp.join(source_root, "..")),
        default_name=default_dataset_name(),
        configure=configure,
    )
    if chosen is None:
        return
    save_path, destination_dialog = chosen
    save_images, skip_empty_files = (
        option.isChecked() for option in destination_dialog.export_options
    )
    image_list = _ordered_unique_images(self)
    annotations = _collect_dataset_annotations(self, image_list)

    split_by_image = None
    if split_layout:
        split_by_image = {
            image_file: _yolo_split_for_image(self, image_file)
            for image_file in image_list
        }

    try:
        export_files = _get_yolo_export_files(
            image_list, source_root, save_path, split_by_image
        )
    except ValueError as error:
        _show_yolo_export_error(self, None, error)
        return

    if not create_export_directory(self, save_path):
        return

    obb_boundary_policy = "keep"
    if mode == "obb":
        out_of_bounds_count = 0
        for image_file in image_list:
            data = annotations.get(osp.abspath(image_file))
            if data is None:
                continue
            image_width = data["imageWidth"]
            image_height = data["imageHeight"]
            for shape in data["shapes"]:
                points = shape["points"]
                if shape["shape_type"] != "rotation" or len(points) != 4:
                    continue
                if any(
                    point[0] < 0
                    or point[0] > image_width
                    or point[1] < 0
                    or point[1] > image_height
                    for point in points
                ):
                    out_of_bounds_count += 1

        if out_of_bounds_count:
            msg_box = QtWidgets.QMessageBox(self)
            msg_box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            msg_box.setWindowTitle(
                QCoreApplication.translate(
                    "LabelingWidget", "Out-of-bounds OBBs"
                )
            )
            msg_box.setText(
                QCoreApplication.translate(
                    "LabelingWidget",
                    "Detected %d oriented bounding boxes with points outside "
                    "the image boundaries. Keep them?",
                )
                % out_of_bounds_count
            )
            msg_box.setStandardButtons(
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No
                | QtWidgets.QMessageBox.StandardButton.Cancel
            )
            msg_box.setDefaultButton(QtWidgets.QMessageBox.StandardButton.Yes)
            msg_box.setStyleSheet(get_msg_box_style())
            response = QtWidgets.QMessageBox.StandardButton(msg_box.exec())
            if response == QtWidgets.QMessageBox.StandardButton.Cancel:
                return
            if response == QtWidgets.QMessageBox.StandardButton.No:
                obb_boundary_policy = "skip"

    progress_dialog = QProgressDialog(
        QCoreApplication.translate("LabelingWidget", "Exporting..."),
        QCoreApplication.translate("LabelingWidget", "Cancel"),
        0,
        len(image_list),
        self,
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(
        QCoreApplication.translate("LabelingWidget", "Progress")
    )
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setStyleSheet(
        get_progress_dialog_style(color="#1d1d1f", height=20)
    )

    current_image_file = None

    def track_image(image_file):
        nonlocal current_image_file
        current_image_file = image_file

    try:
        export_controller.run_yolo_export(
            converter,
            export_files,
            annotations,
            mode=mode,
            save_path=save_path,
            save_images=save_images,
            skip_empty_files=skip_empty_files,
            obb_boundary_policy=obb_boundary_policy,
            split_layout=split_layout,
            classes=getattr(converter, "classes", ()),
            progress=progress_dialog.setValue,
            is_cancelled=progress_dialog.wasCanceled,
            on_image=track_image,
        )
        progress_dialog.close()
        template = QCoreApplication.translate(
            "LabelingWidget",
            "Exporting annotations successfully!\n"
            "Results have been saved to:\n"
            "%s",
        )
        message_text = template % save_path
        popup = Popup(
            message_text,
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        progress_dialog.close()
        failed_image_path = (
            osp.abspath(current_image_file) if current_image_file else None
        )
        if failed_image_path:
            logger.error(
                "Error occurred while exporting annotations for image:\n"
                f"{failed_image_path}\n{e}"
            )
        else:
            logger.error(f"Error occurred while exporting annotations: {e}")

        _show_yolo_export_error(self, current_image_file, e)


def export_voc_annotation(self, mode):
    if not _check_filename_exist(self):
        return

    def configure(dialog):
        dialog.export_options = _add_export_options(dialog.content_layout)

    chosen = choose_export_destination(
        self,
        source_root=osp.dirname(self.filename),
        default_parent=osp.realpath(
            osp.join(osp.dirname(self.filename), "..")
        ),
        default_name=default_dataset_name(),
        configure=configure,
    )
    if chosen is None:
        return
    save_path, destination_dialog = chosen
    if not create_export_directory(self, save_path):
        return
    save_images, skip_empty_files = (
        option.isChecked() for option in destination_dialog.export_options
    )

    converter = LabelConverter()

    image_list = _ordered_unique_images(self)
    annotations = _collect_dataset_annotations(self, image_list)

    progress_dialog = QProgressDialog(
        self.tr("Exporting..."), self.tr("Cancel"), 0, len(image_list), self
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setStyleSheet(
        get_progress_dialog_style(color="#1d1d1f", height=20)
    )

    try:
        export_controller.run_voc_export(
            converter,
            image_list,
            annotations,
            save_path,
            mode,
            save_images=save_images,
            skip_empty_files=skip_empty_files,
            progress=progress_dialog.setValue,
            is_cancelled=progress_dialog.wasCanceled,
        )
        progress_dialog.close()
        template = self.tr(
            "Exporting annotations successfully!\n"
            "Results have been saved to:\n"
            "%s"
        )
        message_text = template % save_path
        popup = Popup(
            message_text,
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        message = f"Error occurred while exporting annotations: {str(e)}"
        progress_dialog.close()
        logger.error(message)
        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")


def export_coco_annotation(self, mode):
    if not _check_filename_exist(self):
        return

    if mode == "pose":
        filter = "Classes Files (*.yaml);;All Files (*)"
        self.yaml_file = choose_open_file(
            self,
            self.tr("Select a specific coco-pose config file"),
            "",
            filter,
        )
        if not self.yaml_file:
            return
        try:
            converter = LabelConverter(pose_cfg_file=self.yaml_file)
        except Exception as e:
            logger.error(f"Failed to load pose config: {self.yaml_file}: {e}")
            popup = Popup(
                self.tr("Invalid pose config file:\n%s") % str(e),
                self,
                icon=new_icon_path("error", "svg"),
            )
            popup.show_popup(self, popup_height=65, position="center")
            return
    elif mode in ["rectangle", "polygon"]:
        dataset_classes = _dataset_category_names(self)
        if dataset_classes:
            converter = LabelConverter(classes=dataset_classes)
        else:
            filter = "Classes Files (*.txt);;All Files (*)"
            self.classes_file = choose_open_file(
                self,
                self.tr("Select a specific classes file"),
                "",
                filter,
            )
            if not self.classes_file:
                return
            converter = LabelConverter(classes_file=self.classes_file)

    chosen = choose_export_destination(
        self,
        source_root=osp.dirname(self.filename),
        default_parent=osp.realpath(
            osp.join(osp.dirname(self.filename), "..")
        ),
        default_name=default_dataset_name(),
    )
    if chosen is None:
        return
    save_path, _destination_dialog = chosen
    if not create_export_directory(self, save_path):
        return
    image_list = _ordered_unique_images(self)
    annotations = _collect_dataset_annotations(self, image_list)
    progress_dialog = QProgressDialog(
        self.tr("Exporting..."), self.tr("Cancel"), 0, 0, self
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setRange(0, 0)
    progress_dialog.setStyleSheet(get_progress_dialog_style())

    self.export_thread = ExportThread(
        converter,
        image_list,
        save_path,
        mode,
        annotations=annotations,
    )

    def on_export_finished(success, error_msg):
        progress_dialog.close()
        if success:
            template = self.tr(
                "Exporting annotations successfully!\n"
                "Results have been saved to:\n"
                "%s"
            )
            message_text = template % save_path
            popup = Popup(
                message_text,
                self,
                icon=new_icon_path("copy-green", "svg"),
            )
            popup.show_popup(self, popup_height=65, position="center")
        else:
            message = (
                f"Error occurred while exporting annotations: {str(error_msg)}"
            )
            logger.error(message)
            popup = Popup(
                message,
                self,
                icon=new_icon_path("error", "svg"),
            )
            popup.show_popup(self, position="center")

    self.export_thread.finished.connect(on_export_finished)

    progress_dialog.show()
    self.export_thread.start()

    progress_dialog.canceled.connect(self.export_thread.terminate)


def export_dota_annotation(self):
    if not _check_filename_exist(self):
        return

    dataset_classes = _dataset_category_names(self)
    if not dataset_classes:
        filter = "Classes Files (*.txt);;All Files (*)"
        self.classes_file = choose_open_file(
            self,
            self.tr("Select a specific classes file"),
            "",
            filter,
        )
        if not self.classes_file:
            return

    chosen = choose_export_destination(
        self,
        source_root=osp.dirname(self.filename),
        default_parent=osp.realpath(
            osp.join(osp.dirname(self.filename), "..")
        ),
        default_name=default_dataset_name(),
    )
    if chosen is None:
        return
    save_path, _destination_dialog = chosen
    if not create_export_directory(self, save_path):
        return
    image_list = _ordered_unique_images(self)
    annotations = _collect_dataset_annotations(self, image_list)
    converter = LabelConverter()

    progress_dialog = QProgressDialog(
        self.tr("Exporting..."), self.tr("Cancel"), 0, len(image_list), self
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setStyleSheet(
        get_progress_dialog_style(color="#1d1d1f", height=20)
    )

    try:
        export_controller.run_dota_export(
            converter,
            image_list,
            annotations,
            save_path,
            progress=progress_dialog.setValue,
            is_cancelled=progress_dialog.wasCanceled,
        )
        progress_dialog.close()
        template = self.tr(
            "Exporting annotations successfully!\n"
            "Results have been saved to:\n"
            "%s"
        )
        message_text = template % save_path
        popup = Popup(
            message_text,
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        message = f"Error occurred while exporting annotations: {str(e)}"
        progress_dialog.close()
        logger.error(message)
        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")


def _export_mask_files(
    converter,
    image_list,
    save_path,
    mapping_table,
    include_null_images,
    annotations,
    progress_dialog,
):
    """Backward-compatible wrapper around the mask export controller."""

    return export_controller.run_mask_export(
        converter,
        image_list,
        save_path,
        mapping_table,
        include_null_images,
        annotations,
        progress=progress_dialog.setValue,
        is_cancelled=progress_dialog.wasCanceled,
    )


def export_mask_annotation(self):
    if not _check_filename_exist(self):
        return

    filter = "JSON Files (*.json);;All Files (*)"
    color_map_file = choose_open_file(
        self,
        self.tr("Select a specific color_map file"),
        "",
        filter,
    )
    if not color_map_file:
        return

    with open(color_map_file, "r", encoding="utf-8") as f:
        mapping_table = json.load(f)

    base_dir = getattr(self, "dataset_root", None) or osp.dirname(
        self.filename
    )
    source_root = getattr(self, "dataset_root", None) or osp.dirname(
        self.filename
    )

    def configure(dialog):
        dialog.export_include_null = QtWidgets.QCheckBox(
            self.tr("Include images without labels?")
        )
        dialog.export_include_null.setChecked(False)
        dialog.content_layout.addWidget(dialog.export_include_null)

    chosen = choose_export_destination(
        self,
        source_root=source_root,
        default_parent=osp.realpath(osp.join(base_dir, "..")),
        default_name="masks",
        configure=configure,
    )
    if chosen is None:
        return
    save_path, destination_dialog = chosen
    if not create_export_directory(self, save_path):
        return
    include_null_images = destination_dialog.export_include_null.isChecked()

    converter = LabelConverter()
    image_list = _ordered_unique_images(self)
    annotations = _collect_dataset_annotations(self, image_list)

    progress_dialog = QProgressDialog(
        self.tr("Exporting..."), self.tr("Cancel"), 0, len(image_list), self
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setRange(0, 0)
    progress_dialog.setStyleSheet(
        get_progress_dialog_style(color="#1d1d1f", height=20)
    )

    try:
        _export_mask_files(
            converter,
            image_list,
            save_path,
            mapping_table,
            include_null_images,
            annotations,
            progress_dialog,
        )

        progress_dialog.close()
        template = self.tr(
            "Exporting annotations successfully!\n"
            "Results have been saved to:\n"
            "%s"
        )
        message_text = template % save_path
        popup = Popup(
            message_text,
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        message = f"Error occurred while exporting annotations: {str(e)}"
        progress_dialog.close()
        logger.error(message)
        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")


def export_mot_annotation(self, mode):
    if not _check_filename_exist(self):
        return

    dataset_classes = _dataset_category_names(self)
    converter = LabelConverter(classes=dataset_classes)
    if mode in ["mot", "mots", "odvg"] and not dataset_classes:
        filter = "Classes Files (*.txt);;All Files (*)"
        self.classes_file = choose_open_file(
            self,
            self.tr("Select a specific classes file"),
            "",
            filter,
        )
        if not self.classes_file:
            return
        converter = LabelConverter(classes_file=self.classes_file)

    chosen = choose_export_destination(
        self,
        source_root=osp.dirname(self.filename),
        default_parent=osp.realpath(
            osp.join(osp.dirname(self.filename), "..")
        ),
        default_name=default_dataset_name(),
    )
    if chosen is None:
        return
    save_path, _destination_dialog = chosen
    if not create_export_directory(self, save_path):
        return
    image_list = _ordered_unique_images(self)
    annotations = _collect_dataset_annotations(self, image_list)
    progress_dialog = QProgressDialog(
        self.tr("Exporting..."), self.tr("Cancel"), 0, 0, self
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setRange(0, 0)
    progress_dialog.setStyleSheet(get_progress_dialog_style())

    self.export_thread = ExportThread(
        converter,
        image_list,
        save_path,
        mode,
        annotations=annotations,
    )

    def on_export_finished(success, error_msg):
        progress_dialog.close()
        if success:
            template = self.tr(
                "Exporting annotations successfully!\n"
                "Results have been saved to:\n"
                "%s"
            )
            message_text = template % save_path
            popup = Popup(
                message_text,
                self,
                icon=new_icon_path("copy-green", "svg"),
            )
            popup.show_popup(self, popup_height=65, position="center")
        else:
            message = (
                f"Error occurred while exporting annotations: {str(error_msg)}"
            )
            logger.error(message)
            popup = Popup(
                message,
                self,
                icon=new_icon_path("error", "svg"),
            )
            popup.show_popup(self, position="center")

    self.export_thread.finished.connect(on_export_finished)

    progress_dialog.show()
    self.export_thread.start()

    progress_dialog.canceled.connect(self.export_thread.terminate)


def export_odvg_annotation(self):
    export_mot_annotation(self, "odvg")


def export_pporc_annotation(self, mode):
    if not _check_filename_exist(self):
        return

    base_dir = getattr(self, "dataset_root", None) or osp.dirname(
        self.filename
    )
    source_root = getattr(self, "dataset_root", None) or osp.dirname(
        self.filename
    )

    chosen = choose_export_destination(
        self,
        source_root=source_root,
        default_parent=osp.realpath(osp.join(base_dir, "..")),
        default_name=f"ppocr_{mode}",
    )
    if chosen is None:
        return
    save_path, _destination_dialog = chosen
    if not create_export_directory(self, save_path):
        return

    converter = LabelConverter()

    image_list = _ordered_unique_images(self)
    annotations = _collect_dataset_annotations(self, image_list)
    progress_dialog = QProgressDialog(
        self.tr("Exporting..."), self.tr("Cancel"), 0, len(image_list), self
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setStyleSheet(
        get_progress_dialog_style(color="#1d1d1f", height=20)
    )

    try:
        export_controller.run_ppocr_export(
            converter,
            image_list,
            annotations,
            save_path,
            mode,
            progress=progress_dialog.setValue,
            is_cancelled=progress_dialog.wasCanceled,
        )
        progress_dialog.close()

        template = self.tr(
            "Exporting annotations successfully!\n"
            "Results have been saved to:\n"
            "%s"
        )
        message_text = template % save_path
        popup = Popup(
            message_text,
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        message = f"Error occurred while exporting annotations: {str(e)}"
        progress_dialog.close()
        logger.error(message)
        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")


def export_vlm_r1_ovd_annotation(self):
    if not _check_filename_exist(self):
        return

    base_dir = getattr(self, "dataset_root", None) or osp.dirname(
        self.filename
    )
    source_root = getattr(self, "dataset_root", None) or osp.dirname(
        self.filename
    )
    self.classes_file = None

    def configure(dialog):
        prefix_layout = QVBoxLayout()
        prefix_layout.setSpacing(8)
        prefix_label = QHBoxLayout()
        prefix_label.setSpacing(2)
        prefix_title_label = QtWidgets.QLabel(self.tr("Prefix:"))
        prefix_preview_label = QtWidgets.QLabel("")
        prefix_preview_label.setStyleSheet(
            "color: gray; font-style: italic; padding-left: 5px;"
        )
        prefix_label.addWidget(prefix_title_label)
        prefix_label.addWidget(prefix_preview_label)
        prefix_label.addStretch()
        prefix_edit = QtWidgets.QLineEdit()
        prefix_edit.setPlaceholderText(
            self.tr(
                "Optional prefix for image filenames (e.g., 'path/to/images/')"
            )
        )
        prefix_layout.addLayout(prefix_label)
        prefix_layout.addWidget(prefix_edit)
        dialog.content_layout.addLayout(prefix_layout)

        def _update_preview():
            prefix = prefix_edit.text()
            prefix = prefix + "demo.jpg" if prefix else "demo.jpg"
            prefix_preview_label.setText(prefix)

        prefix_edit.textChanged.connect(_update_preview)
        _update_preview()
        dialog.vlm_prefix_edit = prefix_edit

        dialog.content_layout.addWidget(
            QtWidgets.QLabel(self.tr("Use specific classes? (Optional)"))
        )
        class_path_layout = QHBoxLayout()
        class_path_layout.setSpacing(8)
        class_path_edit = QtWidgets.QLineEdit()
        class_path_edit.setPlaceholderText(
            self.tr("Select a specific classes file")
        )

        def _handle_class_file_upload():
            filter = "Classes Files (*.txt);;All Files (*)"
            classes_file = choose_open_file(
                self,
                self.tr("Select a specific classes file"),
                "",
                filter,
            )
            class_path_edit.setText(classes_file)

        class_path_button = QtWidgets.QPushButton(self.tr("Upload"))
        class_path_edit.textChanged.connect(
            lambda text: setattr(self, "classes_file", text)
        )
        class_path_button.clicked.connect(_handle_class_file_upload)
        class_path_button.setStyleSheet(get_cancel_btn_style())
        class_path_layout.addWidget(class_path_edit)
        class_path_layout.addWidget(class_path_button)
        dialog.content_layout.addLayout(class_path_layout)

        class_hint_label = QtWidgets.QLabel(
            self.tr(
                "Hint: If you don't upload a specific classes file, all "
                "unique labels found in one of the annotations will be used "
                "for the export."
            )
        )
        class_hint_label.setStyleSheet(
            "color: gray; font-style: italic; padding-left: 5px;"
        )
        class_hint_label.setWordWrap(True)
        dialog.content_layout.addWidget(class_hint_label)

    chosen = choose_export_destination(
        self,
        source_root=source_root,
        default_parent=osp.realpath(osp.join(base_dir, "..")),
        default_name="vlm_r1_ovd.jsonl",
        configure=configure,
        file_mode=True,
    )
    if chosen is None:
        return
    save_path, destination_dialog = chosen
    prefix = destination_dialog.vlm_prefix_edit.text().strip()

    image_list = _ordered_unique_images(self)
    annotations = _collect_dataset_annotations(self, image_list)

    # --- Attempt to create LabelConverter first ---
    try:
        converter = LabelConverter(classes_file=self.classes_file)
    except Exception as e:
        logger.error(f"Failed to initialize LabelConverter: {e}")
        template = self.tr("Error initializing export: %s")
        popup = Popup(
            template % e,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")
        return

    # --- Progress Dialog ---
    progress_dialog = QProgressDialog(
        self.tr("Exporting..."), self.tr("Cancel"), 0, 0, self
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setRange(0, 0)
    progress_dialog.setStyleSheet(get_progress_dialog_style())

    try:
        self.export_thread = ExportThread(
            converter,
            image_list,
            save_path,
            "vlm_r1_ovd",
            prefix=prefix,
            annotations=annotations,
        )

        def on_export_finished(success, error_msg):
            progress_dialog.close()
            if success:
                template = self.tr(
                    "Exporting annotations successfully!\n"
                    "Results have been saved to:\n"
                    "%s"
                )
                message_text = template % save_path
                popup = Popup(
                    message_text,
                    self,
                    icon=new_icon_path("copy-green", "svg"),
                )
                popup.show_popup(self, popup_height=65, position="center")
            else:
                message = f"Error occurred while exporting annotations: {str(error_msg)}"
                logger.error(message)
                popup = Popup(
                    message,
                    self,
                    icon=new_icon_path("error", "svg"),
                )
                popup.show_popup(self, position="center")

        self.export_thread.finished.connect(on_export_finished)

        progress_dialog.show()
        self.export_thread.start()

        progress_dialog.canceled.connect(self.export_thread.terminate)

    except Exception as e:
        message = f"Error occurred while exporting annotations: {str(e)}"
        progress_dialog.close()
        logger.error(message)
        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")


def export_tlabel_annotation(self, mode):
    """Write one ``.tlabel`` file per image, mirroring the folder layout."""

    from anylabeling.services.formats import tlabel as tlabel_format

    if mode not in tlabel_format.SHAPE_TYPES:
        raise ValueError(f"unsupported tlabel mode: {mode!r}")
    if not _check_filename_exist(self):
        return

    def configure(dialog):
        dialog.export_options = _add_export_options(dialog.content_layout)
        dialog.tlabel_hash_checkbox = QtWidgets.QCheckBox(
            QCoreApplication.translate(
                "LabelingWidget", "Compute imageHash (reads every image)"
            )
        )
        dialog.tlabel_hash_checkbox.setChecked(True)
        dialog.content_layout.addWidget(dialog.tlabel_hash_checkbox)

    source_root = osp.dirname(osp.abspath(self.filename))
    chosen = choose_export_destination(
        self,
        source_root=source_root,
        default_parent=osp.realpath(osp.join(source_root, "..")),
        default_name=default_dataset_name(),
        configure=configure,
    )
    if chosen is None:
        return
    save_path, destination_dialog = chosen
    if not create_export_directory(self, save_path):
        return
    save_images, skip_empty_files = (
        option.isChecked() for option in destination_dialog.export_options
    )
    compute_hash = bool(
        destination_dialog.tlabel_hash_checkbox.isChecked()
    )

    class_index = {
        name: index
        for index, name in enumerate(_dataset_category_names(self))
    }
    dataset_root = getattr(self, "dataset_root", None)
    if dataset_root:
        source_root = osp.abspath(dataset_root)

    image_list = _ordered_unique_images(self)

    progress_dialog = QProgressDialog(
        self.tr("Exporting..."), self.tr("Cancel"), 0, len(image_list), self
    )
    progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
    progress_dialog.setWindowTitle(self.tr("Progress"))
    progress_dialog.setMinimumWidth(500)
    progress_dialog.setMinimumHeight(150)
    progress_dialog.setStyleSheet(
        get_progress_dialog_style(color="#1d1d1f", height=20)
    )

    try:
        result = export_controller.run_tlabel_export(
            self,
            image_list,
            save_path,
            source_root=source_root,
            class_index=class_index,
            compute_hash=compute_hash,
            save_images=save_images,
            skip_empty_files=skip_empty_files,
            progress=progress_dialog.setValue,
            is_cancelled=progress_dialog.wasCanceled,
        )
    finally:
        progress_dialog.close()

    written = result.written
    objects = result.objects
    skipped_empty = result.skipped_empty
    skipped_missing = result.skipped_missing
    ambiguous_grade = result.ambiguous_grade
    errors = result.errors
    current_image = result.current_image

    if errors:
        logger.error("tlabel export finished with errors: %s", errors[:20])
        message = self.tr("Failed on image: %s") % current_image
        message += "\n\n" + self.tr("Reason: %s") % errors[0]
        message += "\n\n" + self.tr("Failed: %d images.") % len(errors)
        QtWidgets.QMessageBox.critical(
            self, self.tr("Export Failed"), message
        )
        return

    lines = [
        self.tr("Exported: %d files, %d objects.") % (written, objects),
        self.tr("Skipped (no annotation): %d images.") % skipped_missing,
        self.tr("Skipped (empty annotation): %d images.") % skipped_empty,
        self.tr("Results have been saved to:\n%s") % save_path,
    ]
    if ambiguous_grade:
        lines.insert(
            0,
            self.tr(
                "gradeId written as 0 for %d images with several grade tags."
            )
            % ambiguous_grade,
        )
    popup = Popup(
        "\n".join(lines),
        self,
        icon=new_icon_path("copy-green" if written else "error", "svg"),
    )
    popup.show_popup(self, position="center")
