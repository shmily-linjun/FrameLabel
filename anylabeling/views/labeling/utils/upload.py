import json
import os
import os.path as osp
import yaml

from PyQt6 import QtWidgets

from anylabeling.services.dataset import format_import
from anylabeling.services.dataset.annotation_import import (
    OUTCOME_SKIPPED,
    OUTCOME_WRITTEN,
    store_annotation,
)
from anylabeling.views.labeling.label_converter import LabelConverter
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.widgets import Popup
from anylabeling.views.labeling.widgets.upload_dialogs import (
    UploadCategorySection,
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


def _dataset_upload_context(host):
    """Return ``(repository, dataset_root)`` for an import, else warn.

    The non-YOLO uploads target every active image of the open dataset, so
    neither a current image nor an output directory is required.  Without a
    dataset there is nowhere to store the result: warn and write nothing
    (T29 removed the JSON sidecar fallback).
    """

    repository = getattr(host, "dataset_repository", None)
    dataset_root = getattr(host, "dataset_root", None)
    if repository is None or not dataset_root:
        popup = Popup(
            host.tr("Open a dataset before importing images."),
            host,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(host, position="center")
        return None
    return repository, dataset_root


def _initial_annotation_dir(host, dataset_root):
    """Best starting folder for the annotation-folder picker.

    The historical dialogs started at ``dirname(dirname(image))`` (for
    ``<root>/images/<split>/<file>`` that is the dataset root).  Without a
    current image, or when the image sits directly in the dataset root, start
    at the dataset root instead of its parent.
    """

    root = str(dataset_root)
    filename = getattr(host, "filename", None)
    if filename:
        image_dir = osp.dirname(str(filename))
        if osp.abspath(image_dir) != osp.abspath(root):
            parent = osp.dirname(image_dir)
            if parent and osp.isdir(parent):
                return parent
    return root


def _report_dataset_upload_error(host, error):
    """Show a failed import as an error popup and log the full exception."""

    message = f"Error occurred while uploading annotations: {error}"
    logger.error(message)
    popup = Popup(
        message,
        host,
        icon=new_icon_path("error", "svg"),
    )
    popup.show_popup(host, position="center")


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
    refresh = getattr(host, "_refresh_statistics_if_visible", None)
    if refresh is not None:
        refresh()
    filename = getattr(host, "filename", None)
    load_file = getattr(host, "load_file", None)
    if filename and load_file is not None:
        load_file(filename)


def _format_import_summary(host, result, title=None):
    """Show the outcome of a non-YOLO database import and refresh the view.

    ``title`` only names the format in the warning log; the popup reuses the
    YOLO upload wording (Uploaded / Skipped / Failed / First errors).
    """

    lines = [
        host.tr("Uploaded: %d images, %d objects.")
        % (result.written_count, result.object_count),
        host.tr("Skipped (not in the dataset): %d images.")
        % result.unmatched_count,
        host.tr("Skipped (no matching annotation): %d images.")
        % result.no_annotation_count,
        host.tr("Failed: %d images.") % result.failed_count,
    ]
    if result.failed:
        lines.append("")
        lines.append(host.tr("First errors:"))
        lines.extend(
            f"{key}: {reason}" for key, reason in result.failed[:5]
        )
        logger.warning(
            "%s upload finished with errors: %s",
            title or "Annotation",
            result.failed,
        )
    _refresh_after_dataset_upload(host, result.written)
    popup = Popup(
        "\n".join(lines),
        host,
        icon=new_icon_path(
            "copy-green" if result.written else "error", "svg"
        ),
    )
    popup.show_popup(host, position="center")


def _run_dataset_import(host, title, importer):
    """Run one importer, reporting exceptions without aborting the UI."""

    try:
        result = importer()
    except Exception as error:  # noqa: BLE001 - shown to the operator
        _report_dataset_upload_error(host, error)
        return None
    _format_import_summary(host, result, title=title)
    return result


def _folder_from_dialog(host, dialog):
    """Return the chosen annotation folder, or warn when it does not exist."""

    folder = dialog.folder().strip()
    if not osp.isdir(folder):
        popup = Popup(
            host.tr("Label folder does not exist: %s") % folder,
            host,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(host, position="center")
        return None
    return folder


def _confirm_file_import(host):
    """Confirm a file-based import and return ``(accepted, preserve)``.

    The confirmation carries the optional "Preserve existing annotations"
    checkbox; unchecked (the default) replaces the stored annotations.
    """

    dialog = UploadConfirmDialog(host)
    accepted = dialog.ask_annotations(False, preserve_option=True)
    return bool(accepted), bool(dialog.preserve_existing)


def upload_voc_annotation(self, mode):
    """Import Pascal VOC XML annotations into the dataset database."""

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    dialog = UploadFolderDialog(
        self,
        initial_path=_initial_annotation_dir(self, dataset_root),
        placeholder=self.tr(
            "Please select a folder containing annotation files"
        ),
        preserve_option=True,
    )
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return
    label_dir = _folder_from_dialog(self, dialog)
    if label_dir is None:
        return
    preserve_existing = dialog.preserve_existing
    if not UploadConfirmDialog(self).ask_annotations(preserve_existing):
        return

    _run_dataset_import(
        self,
        "VOC",
        lambda: format_import.import_voc(
            repository,
            dataset_root,
            label_dir,
            mode,
            preserve_existing=preserve_existing,
        ),
    )


def upload_dota_annotation(self):
    """Import DOTA oriented-box ``.txt`` annotations into the database."""

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    dialog = UploadFolderDialog(
        self,
        initial_path=_initial_annotation_dir(self, dataset_root),
        placeholder=self.tr(
            "Please select a folder containing annotation files"
        ),
        preserve_option=True,
    )
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return
    label_dir = _folder_from_dialog(self, dialog)
    if label_dir is None:
        return
    preserve_existing = dialog.preserve_existing
    if not UploadConfirmDialog(self).ask_annotations(preserve_existing):
        return

    _run_dataset_import(
        self,
        "DOTA",
        lambda: format_import.import_dota(
            repository,
            dataset_root,
            label_dir,
            preserve_existing=preserve_existing,
        ),
    )


def upload_mask_annotation(self, LABEL_OPACITY):
    """Import mask PNG annotations and their color map into the database."""

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    color_map_file = choose_open_file(
        self,
        self.tr("Select a specific color_map file"),
        "",
        "Attribute Files (*.json);;All Files (*)",
    )
    if not color_map_file:
        return

    dialog = UploadFolderDialog(
        self,
        initial_path=_initial_annotation_dir(self, dataset_root),
        placeholder=self.tr(
            "Please select a folder containing annotation files"
        ),
        preserve_option=True,
    )
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return
    label_dir = _folder_from_dialog(self, dialog)
    if label_dir is None:
        return
    preserve_existing = dialog.preserve_existing
    if not UploadConfirmDialog(self).ask_annotations(preserve_existing):
        return

    _run_dataset_import(
        self,
        "Mask",
        lambda: format_import.import_mask(
            repository,
            dataset_root,
            color_map_file,
            label_dir,
            preserve_existing=preserve_existing,
        ),
    )


def upload_mmgd_annotation(self, LABEL_OPACITY):
    """Import MM-Grounding-DINO JSON annotations into the database.

    The operator still picks the classes file and the per-category score
    thresholds (``UploadCategorySection``); only the destination changed
    from JSON sidecars to the dataset database.
    """

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    classes_file = choose_open_file(
        self,
        self.tr("Select a specific classes file"),
        "",
        "Classes Files (*.txt);;All Files (*)",
    )
    if not classes_file:
        return
    try:
        classes = read_classes_file(classes_file)
    except OSError as error:
        popup = Popup(
            self.tr("Error reading classes file: %s") % str(error),
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")
        return
    if not classes:
        popup = Popup(
            self.tr("No class names found in: %s") % classes_file,
            self,
            icon=new_icon_path("error", "svg"),
        )
        popup.show_popup(self, position="center")
        return

    section = UploadCategorySection(classes)

    def build_categories(dialog):
        dialog.body.addWidget(section)

    dialog = UploadFolderDialog(
        self,
        initial_path=_initial_annotation_dir(self, dataset_root),
        placeholder=self.tr(
            "Please select a folder containing annotation files"
        ),
        preserve_option=True,
        extra_builder=build_categories,
    )
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return
    selected = section.selected()
    if not selected:
        popup = Popup(
            self.tr("Please select at least one category!"),
            self,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(self, position="center")
        return
    label_dir = _folder_from_dialog(self, dialog)
    if label_dir is None:
        return
    labels = [name for name, _threshold in selected]
    thresholds = {name: threshold for name, threshold in selected}
    preserve_existing = dialog.preserve_existing
    if not UploadConfirmDialog(self).ask_annotations(preserve_existing):
        return

    _run_dataset_import(
        self,
        "MM-GD",
        lambda: format_import.import_mmgd(
            repository,
            dataset_root,
            classes_file,
            label_dir,
            labels,
            thresholds,
            preserve_existing=preserve_existing,
        ),
    )


def upload_mot_annotation(self, LABEL_OPACITY):
    """Import MOT ``gt.txt`` trajectories into the database."""

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    classes_file = choose_open_file(
        self,
        self.tr("Select a specific classes file"),
        "",
        "Classes Files (*.txt);;All Files (*)",
    )
    if not classes_file:
        return
    gt_file = choose_open_file(
        self,
        self.tr("Select a specific gt file"),
        "",
        "Gt Files (*.txt);;All Files (*)",
    )
    if not gt_file:
        return

    accepted, preserve_existing = _confirm_file_import(self)
    if not accepted:
        return

    _run_dataset_import(
        self,
        "MOT",
        lambda: format_import.import_mot(
            repository,
            dataset_root,
            classes_file,
            gt_file,
            preserve_existing=preserve_existing,
        ),
    )


def upload_odvg_annotation(self):
    """Import ODVG JSON/JSONL annotations into the database."""

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    input_file = choose_open_file(
        self,
        self.tr("Select a specific OD file"),
        "",
        "OD Files (*.json *.jsonl);;All Files (*)",
    )
    if not input_file:
        return

    accepted, preserve_existing = _confirm_file_import(self)
    if not accepted:
        return

    _run_dataset_import(
        self,
        "ODVG",
        lambda: format_import.import_odvg(
            repository,
            dataset_root,
            input_file,
            preserve_existing=preserve_existing,
        ),
    )


def upload_ppocr_annotation(self, mode):
    """Import PPOCR recognition or KIE annotations into the database."""

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    if mode == "rec":
        file_filter = "Attribute Files (*.txt);;All Files (*)"
        title = self.tr("Select a custom annotation file (Label.txt)")
    elif mode == "kie":
        file_filter = "Attribute Files (*.json);;All Files (*)"
        title = self.tr(
            "Select a custom annotation file (ppocr_kie.json)"
        )
    else:
        _report_dataset_upload_error(
            self, ValueError(f"unsupported PPOCR mode: {mode!r}")
        )
        return

    input_file = choose_open_file(self, title, "", file_filter)
    if not input_file:
        return

    accepted, preserve_existing = _confirm_file_import(self)
    if not accepted:
        return

    _run_dataset_import(
        self,
        "PPOCR",
        lambda: format_import.import_ppocr(
            repository,
            dataset_root,
            input_file,
            mode,
            preserve_existing=preserve_existing,
        ),
    )


def upload_vlm_r1_ovd_annotation(self):
    """Import VLM-R1 OVD JSONL annotations into the database."""

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    input_file = choose_open_file(
        self,
        self.tr("Select a custom vlm_r1_ovd annotation file"),
        "",
        "Attribute Files (*.jsonl);;All Files (*)",
    )
    if not input_file:
        return

    accepted, preserve_existing = _confirm_file_import(self)
    if not accepted:
        return

    _run_dataset_import(
        self,
        "VLM-R1",
        lambda: format_import.import_vlm_r1(
            repository,
            dataset_root,
            input_file,
            preserve_existing=preserve_existing,
        ),
    )


def upload_coco_annotation(self, mode):
    """Import COCO detection, segmentation or pose annotations."""

    context = _dataset_upload_context(self)
    if context is None:
        return
    repository, dataset_root = context

    input_file = choose_open_file(
        self,
        self.tr("Select a custom coco annotation file"),
        "",
        "Attribute Files (*.json);;All Files (*)",
    )
    if not input_file:
        return

    accepted, preserve_existing = _confirm_file_import(self)
    if not accepted:
        return

    _run_dataset_import(
        self,
        "COCO",
        lambda: format_import.import_coco(
            repository,
            dataset_root,
            input_file,
            mode,
            preserve_existing=preserve_existing,
        ),
    )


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
