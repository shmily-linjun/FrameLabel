import json
import os
import os.path as osp
import yaml

from PyQt6 import QtWidgets

from anylabeling.services.dataset.annotation_import import (
    OUTCOME_SKIPPED,
    OUTCOME_WRITTEN,
    store_annotation,
)
from anylabeling.views.labeling.label_converter import LabelConverter
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.widgets import Popup
from anylabeling.views.labeling.widgets.upload_dialogs import (
    UploadConfirmDialog,
    UploadFolderDialog,
    UploadProgressDialog,
)
from anylabeling.views.labeling.utils.qt import new_icon_path
from anylabeling.views.labeling.utils.style import *
from anylabeling.views.labeling.utils.export import _check_filename_exist
from anylabeling.views.labeling.utils.yolo_import import (
    ClassSource,
    SOURCE_DATASET,
    SOURCE_PICKED,
    dataset_category_names,
    detect_class_source,
    guess_label_dir,
    read_classes_file,
    resolve_label_dir,
)
from anylabeling.views.file_dialogs import choose_open_file

# pylupdate6 only records `tr()` calls inside class bodies.  These
# modules also translate text through `host.tr`/`self.tr` in free
# functions and helpers, where the receiver is the LabelingWidget; the
# constant tells `scripts/translation_scan.py` which context to use
# (see docs/dev/CODE_STRUCTURE_REPORT.md).
TR_CONTEXT = "LabelingWidget"


def _reject_dataset_mode_upload(host):
    """Refuse an upload that cannot be stored in the dataset database.

    T29 Batch 3a removed every JSON sidecar write from this module.  Uploads
    without a dataset database are rejected explicitly, and the formats that
    do not have a database importer yet keep the documented "not supported"
    popup instead of silently writing ``<image>.json``.
    """

    if getattr(host, "dataset_repository", None) is None:
        popup = Popup(
            host.tr("Open a dataset before importing images."),
            host,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(host, position="center")
        return True
    popup = Popup(
        host.tr(
            "This annotation format cannot be imported into a dataset yet.\n"
            "Dataset import currently supports YOLO detection, segmentation, "
            "OBB and pose uploads only."
        ),
        host,
        icon=new_icon_path("warning", "svg"),
    )
    popup.show_popup(host, position="center")
    return True


def upload_vlm_r1_ovd_annotation(self):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def upload_ppocr_annotation(self, mode):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def upload_odvg_annotation(self):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def upload_mmgd_annotation(self, LABEL_OPACITY):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def upload_mot_annotation(self, LABEL_OPACITY):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def upload_mask_annotation(self, LABEL_OPACITY):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def upload_dota_annotation(self):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def upload_coco_annotation(self, mode):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def upload_voc_annotation(self, mode):
    """Refuse the former JSON upload (T29); no database importer yet."""

    _reject_dataset_mode_upload(self)


def _dataset_class_source(host):
    """Class names stored in the open dataset ("Classes" tab order)."""

    names = dataset_category_names(getattr(host, "dataset_repository", None))
    if not names:
        return None
    return ClassSource(tuple(names), SOURCE_DATASET)


def _pick_classes_file(host):
    """Fallback picker used when no class source can be detected."""

    file_filter = "Classes Files (*.txt);;All Files (*)"
    path = choose_open_file(
        host,
        host.tr("Select a specific classes file"),
        "",
        file_filter,
    )
    if not path:
        return None
    try:
        names = read_classes_file(path)
    except OSError as exc:
        popup = Popup(
            host.tr("Error reading classes file: %s") % str(exc),
            host,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(host, position="center")
        return None
    if not names:
        popup = Popup(
            host.tr("No class names found in: %s") % path,
            host,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(host, position="center")
        return None
    host.classes_file = path
    return ClassSource(tuple(names), SOURCE_PICKED, path)


def _resolve_yolo_class_source(host, image_dir):
    """Dataset categories first, then a detected file, then the picker."""

    source = _dataset_class_source(host)
    if source is not None:
        return source
    source = detect_class_source(image_dir)
    if source is not None:
        return source
    return _pick_classes_file(host)


def _class_source_text(host, source):
    """Operator-facing description of where the class names came from."""

    count = len(source.names)
    if source.kind == SOURCE_DATASET:
        return host.tr("Classes: %d from the dataset categories") % count
    return host.tr("Classes: %d from %s") % (count, source.path)


def _refresh_after_dataset_upload(host, written):
    """Refresh the table, statistics and canvas after a database upload."""

    files = getattr(host, "files", None)
    for image_path, shape_count in written:
        if files is None:
            break
        row = files.row_of(image_path)
        if row is not None:
            files.apply_row_state(row, shape_count)
    if files is not None:
        files.invalidate_label_manager()
    host._refresh_statistics_if_visible()
    if host.filename:
        host.load_file(host.filename)


def upload_yolo_annotation(self, mode, LABEL_OPACITY):
    """Upload YOLO labels into the dataset database (JSON writes removed)."""

    repository = getattr(self, "dataset_repository", None)
    dataset_root = getattr(self, "dataset_root", None)
    if repository is None or not dataset_root:
        popup = Popup(
            self.tr("Open a dataset before importing images."),
            self,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(self, position="center")
        return
    if not _check_filename_exist(self):
        return

    image_dir = osp.dirname(self.filename) if self.filename else ""

    if mode == "pose":
        filter = "Classes Files (*.yaml);;All Files (*)"
        self.yaml_file = choose_open_file(
            self,
            self.tr("Select a specific yolo-pose config file"),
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

        labels = []
        for class_name, keypoint_name in converter.pose_classes.items():
            labels.append(class_name)
            labels.extend(keypoint_name)
        class_text = self.tr("Classes: %d from %s") % (
            len(converter.classes),
            osp.basename(self.yaml_file),
        )
    else:
        source = _resolve_yolo_class_source(self, image_dir)
        if source is None:
            return
        converter = LabelConverter(
            classes=list(source.names),
            classes_source=source.path or "dataset categories",
        )
        labels = list(source.names)
        class_text = _class_source_text(self, source)

    label_dir = guess_label_dir(image_dir, dataset_root)

    dialog = UploadFolderDialog(
        self,
        initial_path=label_dir,
        hint_text=class_text,
        placeholder=self.tr(
            "Please select a folder containing annotation files"
        ),
        preserve_option=True,
    )
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return

    label_dir = resolve_label_dir(dialog.folder(), image_dir)
    if not osp.isdir(label_dir):
        popup = Popup(
            self.tr("Label folder does not exist: %s") % label_dir,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")
        return

    preserve_existing = dialog.preserve_existing
    if not UploadConfirmDialog(self).ask_annotations(preserve_existing):
        return

    image_names = sorted(
        name
        for name in os.listdir(image_dir)
        if osp.splitext(name)[1].lower() != ".json"
    )
    progress = UploadProgressDialog(self, maximum=len(image_names))
    written = []
    errors = []
    skipped = 0
    not_registered = 0
    objects = 0

    try:
        for index, image_name in enumerate(image_names):
            if progress.wasCanceled():
                break
            progress.setValue(index + 1)
            stem = osp.splitext(image_name)[0]
            label_file = osp.join(label_dir, stem + ".txt")
            if not osp.isfile(label_file):
                skipped += 1
                continue
            image_file = osp.join(image_dir, image_name)
            try:
                if mode in ("hbb", "seg"):
                    payload = converter.yolo_to_custom(
                        input_file=label_file,
                        output_file=None,
                        image_file=image_file,
                        mode=mode,
                        write=False,
                    )
                elif mode == "obb":
                    payload = converter.yolo_obb_to_custom(
                        input_file=label_file,
                        output_file=None,
                        image_file=image_file,
                        write=False,
                    )
                else:
                    payload = converter.yolo_pose_to_custom(
                        input_file=label_file,
                        output_file=None,
                        image_file=image_file,
                        write=False,
                    )
                outcome, shape_count, reason = store_annotation(
                    repository,
                    dataset_root,
                    image_file,
                    payload,
                    preserve_existing=preserve_existing,
                )
                if outcome == OUTCOME_WRITTEN:
                    written.append((image_file, shape_count))
                    objects += shape_count
                elif outcome == OUTCOME_SKIPPED:
                    not_registered += 1
                else:
                    errors.append(f"{image_name}: {reason}")
            except Exception as e:  # noqa: BLE001 - reported per file
                errors.append(str(e))
    finally:
        progress.close()

    _refresh_after_dataset_upload(self, written)

    for label in labels:
        if not self.unique_label_list.find_items_by_label(label):
            item = self.unique_label_list.create_item_from_label(label)
            self.unique_label_list.addItem(item)
            rgb = self._get_rgb_by_label(label)
            self.unique_label_list.set_item_label(
                item, label, rgb, LABEL_OPACITY
            )

    lines = [
        self.tr("Uploaded: %d images, %d objects.") % (len(written), objects),
        self.tr("Skipped (no matching .txt): %d images.") % skipped,
        self.tr("Skipped (not in the dataset): %d images.") % not_registered,
        self.tr("Failed: %d images.") % len(errors),
    ]
    if errors:
        lines.append("")
        lines.append(self.tr("First errors:"))
        lines.extend(errors[:5])
        logger.warning("YOLO upload finished with errors: %s", errors)
    popup = Popup(
        "\n".join(lines),
        self,
        icon=new_icon_path("copy-green" if written else "error", "svg"),
    )
    popup.show_popup(self, position="center")


def upload_label_classes_file(self):
    filter = "Label Files (*.txt);;All Files (*)"
    file_path = choose_open_file(
        self,
        self.tr("Select a specific label classes file"),
        "",
        filter,
    )
    if not file_path:
        return

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            labels = [line.strip() for line in f.readlines()]

        if not labels:
            popup = Popup(
                self.tr("No labels found in the file!"),
                self,
                icon=new_icon_path("error", "svg"),
            )
            popup.show_popup(self, position="center")
            return

        if not UploadConfirmDialog(self).ask_labels():
            return

        # Update unique_label_list
        self.unique_label_list.clear()
        self.load_labels(labels)

        # Update label_dialog.label_list
        self.label_dialog.label_list.clear()
        self.label_dialog.label_list.addItems(labels)
        if self.label_dialog._sort_labels:
            self.label_dialog.sort_labels()

        panel = getattr(self, "label_manager_widget", None)
        if panel is not None:
            panel.invalidate()

        popup = Popup(
            self.tr("Successfully loaded %d labels!") % len(set(labels)),
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, position="center")

    except Exception as e:
        message = (
            f"Error occurred while uploading label classes file: {str(e)}"
        )
        logger.error(message)

        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")


def validate_shape_attributes_config(attributes_data):
    """
    Validates and separates a shape attributes configuration.

    Args:
        attributes_data (dict): Parsed shape attributes configuration.

    Returns:
        tuple: Attribute definitions and widget type mappings.

    Raises:
        ValueError: If the configuration structure is invalid.
    """

    def invalid(label, property_name, widget_type, value, expected):
        raise ValueError(
            "Invalid shape attribute configuration: "
            f"label={label!r}, property={property_name!r}, "
            f"widget_type={widget_type!r}, "
            f"actual_type={type(value).__name__!r}, "
            f"expected={expected!r}"
        )

    if not isinstance(attributes_data, dict):
        invalid(
            "<root>",
            "<root>",
            "<none>",
            attributes_data,
            "a dictionary",
        )

    attributes = {
        label: properties
        for label, properties in attributes_data.items()
        if not label.startswith("__")
    }
    for label, properties in attributes.items():
        if not isinstance(properties, dict):
            invalid(
                label,
                "<all>",
                "<unknown>",
                properties,
                "a dictionary of attribute definitions",
            )

    widget_types = attributes_data.get("__widget_types__", {})
    if not isinstance(widget_types, dict):
        invalid(
            "__widget_types__",
            "<all>",
            "<mapping>",
            widget_types,
            "a dictionary of label widget mappings",
        )

    supported_widget_types = {
        "combobox",
        "radiobutton",
        "group_id",
        "lineedit",
    }
    for label, property_types in widget_types.items():
        if label not in attributes:
            invalid(
                label,
                "<all>",
                "<mapping>",
                None,
                "an existing attribute label",
            )
        if not isinstance(property_types, dict):
            invalid(
                label,
                "<all>",
                "<mapping>",
                property_types,
                "a dictionary of property widget types",
            )
        for property_name, widget_type in property_types.items():
            if property_name not in attributes[label]:
                invalid(
                    label,
                    property_name,
                    widget_type,
                    None,
                    "an existing attribute property",
                )
            if (
                not isinstance(widget_type, str)
                or widget_type not in supported_widget_types
            ):
                invalid(
                    label,
                    property_name,
                    widget_type,
                    widget_type,
                    "one of combobox, radiobutton, group_id, or lineedit",
                )

    for label, properties in attributes.items():
        property_types = widget_types.get(label, {})
        for property_name, value in properties.items():
            widget_type = property_types.get(property_name, "combobox")
            if widget_type in {"combobox", "radiobutton"}:
                if (
                    not isinstance(value, list)
                    or not value
                    or not all(isinstance(option, str) for option in value)
                ):
                    invalid(
                        label,
                        property_name,
                        widget_type,
                        value,
                        "a non-empty list of strings",
                    )
            elif widget_type == "lineedit" and not isinstance(value, str):
                invalid(
                    label,
                    property_name,
                    widget_type,
                    value,
                    "a string",
                )
            elif widget_type == "group_id" and value != []:
                invalid(
                    label,
                    property_name,
                    widget_type,
                    value,
                    "an empty list",
                )

    return attributes, widget_types


def upload_shape_attrs_file(self, LABEL_OPACITY):
    filter = "Shape Attributes Files (*.json);;All Files (*)"
    file_path = choose_open_file(
        self,
        self.tr("Select a specific shape attributes file"),
        "",
        filter,
    )
    if not file_path:
        return

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            attributes_data = json.load(f)

        attributes, widget_types = validate_shape_attributes_config(
            attributes_data
        )
        self.attributes = attributes
        self.attribute_widget_types = widget_types
        for label in self.attributes:
            if not self.unique_label_list.find_items_by_label(label):
                item = self.unique_label_list.create_item_from_label(label)
                self.unique_label_list.addItem(item)
                rgb = self._get_rgb_by_label(label)
                self.unique_label_list.set_item_label(
                    item, label, rgb, LABEL_OPACITY
                )

        self.canvas.h_shape_is_hovered = False

        popup = Popup(
            self.tr("Uploading shape attributes file successfully!"),
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        message = (
            f"Error occurred while uploading shape attributes file: {str(e)}"
        )
        logger.error(message)

        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")


def upload_label_flags_file(self, LABEL_OPACITY):
    filter = "Label Flags Files (*.yaml);;All Files (*)"
    file_path = choose_open_file(
        self,
        self.tr("Select a specific flags file"),
        "",
        filter,
    )
    if not file_path:
        return

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            # Each line in the file is an flag-level flag
            self.label_flags = yaml.safe_load(f)
            for label in list(self.label_flags.keys()):
                if not self.unique_label_list.find_items_by_label(label):
                    item = self.unique_label_list.create_item_from_label(label)
                    self.unique_label_list.addItem(item)
                    rgb = self._get_rgb_by_label(label)
                    self.unique_label_list.set_item_label(
                        item, label, rgb, LABEL_OPACITY
                    )

        # update the label dialog
        self.label_dialog.upload_flags(self.label_flags)

        popup = Popup(
            self.tr("Uploading flags file successfully!"),
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        message = f"Error occurred while uploading flags file: {str(e)}"
        logger.error(message)

        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")


def upload_image_flags_file(self):
    filter = "Image Flags Files (*.txt);;All Files (*)"
    file_path = choose_open_file(
        self,
        self.tr("Select a specific flags file"),
        "",
        filter,
    )
    if not file_path:
        return

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            # Each line in the file is an image-level flag
            self.image_flags = f.read().splitlines()
            self.load_flags({k: False for k in self.image_flags})
        if hasattr(self, "show_flags_page"):
            self.show_flags_page()

        self.load_file(self.filename)

        popup = Popup(
            self.tr("Uploading flags file successfully!"),
            self,
            icon=new_icon_path("copy-green", "svg"),
        )
        popup.show_popup(self, popup_height=65, position="center")

    except Exception as e:
        message = f"Error occurred while uploading flags file: {str(e)}"
        logger.error(message)
        popup = Popup(
            message,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")
