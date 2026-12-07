"""Import external ``.tlabel`` annotations into the open dataset (fork.90).

Scope (user decision, 2026-12-07): for every image **already registered** in
the current dataset, look for ``<stem>.tlabel`` in that image's own folder.
There is no recursive ``.tlabel`` scan of the tree, so annotations of another
dataset can never leak into this one, while images living in sub-folders of the
same dataset are still covered.

The importer only reads the source files.  Writing goes through
:func:`~anylabeling.services.dataset.annotation_import.store_annotation`, which
uses the dataset tables as the single source of truth; no JSON sidecar is
produced in database mode.
"""

from __future__ import annotations

import os.path as osp

from PyQt6 import QtWidgets

from anylabeling.services.dataset.annotation_import import (
    OUTCOME_SKIPPED,
    OUTCOME_WRITTEN,
    store_annotation,
)
from anylabeling.services.formats import tlabel as tlabel_format
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.widgets import Popup
from anylabeling.views.labeling.widgets.upload_dialogs import (
    TLabelUploadDialog,
    UploadConfirmDialog,
    UploadProgressDialog,
)
from anylabeling.views.labeling.utils.qt import new_icon_path

# pylupdate6 only records `tr()` calls inside class bodies.  These modules also
# translate text through `host.tr`/`self.tr` in free functions, where the
# receiver is the LabelingWidget; the constant tells
# `scripts/translation_scan.py` which context to use
# (see docs/dev/CODE_STRUCTURE_REPORT.md).
TR_CONTEXT = "LabelingWidget"

#: Task modes offered in the Upload menu.  The names match the YOLO upload so
#: both menus read alike; ``hbb`` reads ``bboxes``, the other two ``segments``.
MODE_LABELS = {
    "hbb": "tlabel HBB",
    "obb": "tlabel OBB",
    "seg": "tlabel SEG",
}


def _dataset_images(host):
    """Images of the open dataset, in file-table order."""

    image_list = getattr(host, "image_list", None)
    if image_list:
        return list(image_list)
    filename = getattr(host, "filename", None)
    return [filename] if filename else []


def _image_row(repository, dataset_root, image_path):
    try:
        relative = osp.relpath(image_path, dataset_root).replace("\\", "/")
        return repository.find_image(relative)
    except (OSError, ValueError):
        return None


def _image_size(image_path, row, annotation):
    """Prefer the size stored in the dataset, then the image, then the file.

    Coordinates are normalized in ``.tlabel``, so they must be scaled by the
    frame the canvas really displays.  The declared size is only a fallback
    (3 of 10578 specimen files disagree with their own image).
    """

    width = int((row or {}).get("width") or 0)
    height = int((row or {}).get("height") or 0)
    if width > 0 and height > 0:
        return width, height
    try:
        from PIL import Image

        with Image.open(image_path) as image:
            width, height = image.size
    except Exception:  # noqa: BLE001 - fall back to the declared size
        width = height = 0
    if width > 0 and height > 0:
        return width, height
    return (annotation.width or 0), (annotation.height or 0)


def _relative_label_path(dataset_root, label_path):
    """Source path relative to the dataset root when it lives inside it."""

    try:
        relative = osp.relpath(label_path, dataset_root)
    except ValueError:
        return osp.abspath(label_path)
    if relative == osp.pardir or relative.startswith(osp.pardir + osp.sep):
        return osp.abspath(label_path)
    return relative.replace("\\", "/")


def upload_tlabel_annotation(self, mode):
    """Read ``.tlabel`` files next to the dataset images and store them."""

    if mode not in tlabel_format.SHAPE_TYPES:
        raise ValueError(f"unsupported tlabel mode: {mode!r}")

    repository = getattr(self, "dataset_repository", None)
    dataset_root = getattr(self, "dataset_root", None)
    if repository is None or not dataset_root:
        popup = Popup(
            self.tr(
                "tlabel annotations can only be imported into a dataset "
                "database. Please open a dataset folder first."
            ),
            self,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(self, position="center")
        return

    images = _dataset_images(self)
    if not images:
        popup = Popup(
            self.tr("Please load an image folder before proceeding!"),
            self,
            icon=new_icon_path("warning", "svg"),
        )
        popup.show_popup(self, position="center")
        return

    dialog = TLabelUploadDialog(self, image_count=len(images))
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return
    preserve_existing = dialog.preserve_existing
    verify_hash = dialog.verify_hash

    if not UploadConfirmDialog(self).ask_annotations(preserve_existing):
        return

    progress = UploadProgressDialog(self, maximum=len(images))
    written = []
    objects = 0
    missing_annotation = 0
    not_registered = 0
    hash_mismatch = []
    warnings = []
    errors = []

    try:
        for index, image_path in enumerate(images):
            if progress.wasCanceled():
                break
            progress.setValue(index + 1)
            name = osp.basename(image_path)
            label_path = tlabel_format.find_tlabel_for_image(image_path)
            if label_path is None:
                missing_annotation += 1
                continue
            try:
                annotation = tlabel_format.load_tlabel_file(label_path)
            except tlabel_format.TLabelError as error:
                errors.append(f"{name}: {error}")
                continue
            if verify_hash and annotation.image_hash:
                digest = tlabel_format.file_md5(image_path)
                if digest and digest.lower() != annotation.image_hash.lower():
                    hash_mismatch.append(name)

            row = _image_row(repository, dataset_root, image_path)
            width, height = _image_size(image_path, row, annotation)
            if width <= 0 or height <= 0:
                errors.append(
                    f"{name}: {self.tr('cannot determine the image size')}"
                )
                continue
            try:
                payload = tlabel_format.build_payload(
                    annotation, mode=mode, width=width, height=height
                )
            except tlabel_format.TLabelError as error:
                errors.append(f"{name}: {error}")
                continue
            if annotation.warnings:
                warnings.append(f"{name}: {annotation.warnings[0]}")

            outcome, count, reason = store_annotation(
                repository,
                dataset_root,
                image_path,
                payload,
                preserve_existing=preserve_existing,
                source_label_path=_relative_label_path(
                    dataset_root, label_path
                ),
                source_label_format=tlabel_format.SOURCE_FORMAT,
            )
            if outcome == OUTCOME_WRITTEN:
                written.append((image_path, count))
                objects += count
            elif outcome == OUTCOME_SKIPPED:
                not_registered += 1
            else:
                errors.append(f"{name}: {reason}")
    finally:
        progress.close()

    _refresh_after_tlabel_upload(self, written)
    _report_upload_result(
        self,
        written=written,
        objects=objects,
        missing_annotation=missing_annotation,
        not_registered=not_registered,
        hash_mismatch=hash_mismatch,
        warnings=warnings,
        errors=errors,
    )


def _refresh_after_tlabel_upload(host, written):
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


def _report_upload_result(
    host,
    *,
    written,
    objects,
    missing_annotation,
    not_registered,
    hash_mismatch,
    warnings,
    errors,
):
    lines = [
        host.tr("Imported: %d images, %d objects.") % (len(written), objects),
        host.tr("Skipped (no .tlabel next to the image): %d images.")
        % missing_annotation,
        host.tr("Skipped (not in the dataset): %d images.") % not_registered,
        host.tr("Failed: %d images.") % len(errors),
    ]
    if hash_mismatch:
        lines.append(
            host.tr("imageHash does not match the image: %d images.")
            % len(hash_mismatch)
        )
        lines.extend(hash_mismatch[:3])
    if warnings:
        lines.append(host.tr("Parsed with warnings: %d images.") % len(warnings))
    if errors:
        lines.append("")
        lines.append(host.tr("First errors:"))
        lines.extend(errors[:5])
    if errors:
        logger.warning("tlabel import finished with errors: %s", errors[:20])
    if hash_mismatch:
        logger.warning("tlabel imageHash mismatches: %s", hash_mismatch[:20])
    if warnings:
        logger.warning("tlabel parse warnings: %s", warnings[:20])

    icon = "copy-green" if written else "error"
    popup = Popup(
        "\n".join(lines),
        host,
        icon=new_icon_path(icon, "svg"),
    )
    popup.show_popup(host, position="center")
