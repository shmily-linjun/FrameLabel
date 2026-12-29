"""Qt-free export write loops (T25/fork.132).

The export dialogs and Qt progress widgets stay in the view layer; these
functions own the per-format write loops, progress/cancellation callbacks and
final artifact creation.  They can be exercised directly in tests without a
QApplication or QProgressDialog.

Conventions:

* ``progress(value)`` is called with the same 0-based values the old
  QProgressDialog received; ``is_cancelled()`` is polled right after, matching
  the old loop semantics (including "first image already written" for MASK).
* ``on_image(image_file)`` (YOLO only) lets the view remember which image
  failed so its error dialog can blame the right file.
* Annotation data comes from the snapshot built by
  :mod:`anylabeling.services.export.source`; no sidecar is read here.
"""

from __future__ import annotations

import os
import os.path as osp
import shutil
from dataclasses import dataclass, field

from anylabeling.services.formats import tlabel as tlabel_format

from .source import (
    YOLO_SPLITS,
    empty_annotation_data,
    tlabel_grade_tag_count,
    tlabel_image_size,
    tlabel_source,
    write_yolo_data_yaml,
)


def _report(progress, value):
    if progress is not None:
        progress(value)


def _cancelled(is_cancelled):
    return bool(is_cancelled is not None and is_cancelled())


def run_converter_export(
    converter,
    image_list,
    save_path,
    mode,
    *,
    prefix=None,
    annotations=None,
):
    """Run a converter-owned batch (COCO/MOT/MOTS/ODVG/VLM-R1 OVD)."""

    if mode == "vlm_r1_ovd":
        converter.custom_to_vlm_r1_ovd(
            image_list,
            "",
            save_path,
            prefix,
            annotations=annotations,
        )
    elif mode == "mot":
        converter.custom_to_mot(
            "",
            save_path,
            annotations=annotations,
        )
    elif mode == "mots":
        converter.custom_to_mots(
            "",
            save_path,
            annotations=annotations,
        )
    elif mode == "odvg":
        converter.custom_to_odvg(
            image_list,
            "",
            save_path,
            annotations=annotations,
        )
    else:
        converter.custom_to_coco(
            image_list,
            "",
            save_path,
            mode,
            annotations=annotations,
        )


def run_yolo_export(
    converter,
    export_files,
    annotations,
    *,
    mode,
    save_path,
    save_images,
    skip_empty_files,
    obb_boundary_policy="keep",
    split_layout=False,
    classes=(),
    progress=None,
    is_cancelled=None,
    on_image=None,
):
    """Write YOLO labels/images for ``export_files`` and optional data.yaml."""

    if split_layout:
        for split in YOLO_SPLITS:
            os.makedirs(
                osp.join(save_path, "images", split), exist_ok=True
            )
            os.makedirs(
                osp.join(save_path, "labels", split), exist_ok=True
            )

    for i, (image_file, dst_file, image_dst) in enumerate(export_files):
        if on_image is not None:
            on_image(image_file)
        db_data = annotations.get(osp.abspath(image_file))
        if db_data is None:
            # Old "missing sidecar" behavior: emit an empty label file
            # (removed below when Skip empty labels is on).
            db_data = empty_annotation_data(image_file)
        os.makedirs(osp.dirname(dst_file), exist_ok=True)

        is_empty_file = converter.custom_to_yolo(
            "",
            dst_file,
            mode,
            data=db_data,
            skip_empty_files=skip_empty_files,
            obb_boundary_policy=obb_boundary_policy,
        )

        if save_images and not (skip_empty_files and is_empty_file):
            os.makedirs(osp.dirname(image_dst), exist_ok=True)
            shutil.copy(image_file, image_dst)

        if skip_empty_files and is_empty_file and osp.exists(dst_file):
            os.remove(dst_file)

        _report(progress, i)
        if _cancelled(is_cancelled):
            break

    if on_image is not None:
        on_image(None)
    if split_layout:
        write_yolo_data_yaml(save_path, getattr(converter, "classes", classes))


def run_voc_export(
    converter,
    image_list,
    annotations,
    save_path,
    mode,
    *,
    save_images,
    skip_empty_files,
    progress=None,
    is_cancelled=None,
    on_image=None,
):
    """Write one VOC XML per image (plus optional image copies)."""

    for i, image_file in enumerate(image_list):
        if on_image is not None:
            on_image(image_file)
        image_file_name = osp.basename(image_file)
        dst_file_name = osp.splitext(image_file_name)[0] + ".xml"
        dst_file = osp.join(save_path, dst_file_name)
        db_data = annotations.get(osp.abspath(image_file))
        if db_data is None and skip_empty_files:
            _report(progress, i)
            if _cancelled(is_cancelled):
                break
            continue
        if db_data is None:
            # Old "missing sidecar" behavior: write an empty VOC file.
            db_data = empty_annotation_data(image_file)

        is_empty_file = converter.custom_to_voc(
            image_file,
            "",
            dst_file,
            mode,
            skip_empty_files,
            data=db_data,
        )

        if save_images and not (skip_empty_files and is_empty_file):
            image_dst = osp.join(save_path, image_file_name)
            shutil.copy(image_file, image_dst)

        if skip_empty_files and is_empty_file and osp.exists(dst_file):
            os.remove(dst_file)

        _report(progress, i)
        if _cancelled(is_cancelled):
            break


def run_dota_export(
    converter,
    image_list,
    annotations,
    save_path,
    *,
    progress=None,
    is_cancelled=None,
    on_image=None,
):
    """Write one DOTA ``.txt`` per image (empty file when unregistered)."""

    for i, image_file in enumerate(image_list):
        if on_image is not None:
            on_image(image_file)
        image_file_name = osp.basename(image_file)
        dst_file_name = osp.splitext(image_file_name)[0] + ".txt"
        dst_file = osp.join(save_path, dst_file_name)
        db_data = annotations.get(osp.abspath(image_file))

        if db_data is None:
            with open(dst_file, "a", encoding="utf-8"):
                pass
        else:
            converter.custom_to_dota("", dst_file, data=db_data)

        _report(progress, i)
        if _cancelled(is_cancelled):
            break


def run_mask_export(
    converter,
    image_list,
    save_path,
    mapping_table,
    include_null_images,
    annotations,
    *,
    progress=None,
    is_cancelled=None,
    on_image=None,
):
    """Write one mask PNG per image (DB annotations / empty masks)."""

    for i, image_file in enumerate(image_list):
        if on_image is not None:
            on_image(image_file)
        image_file_name = osp.basename(image_file)
        dst_file_name = osp.splitext(image_file_name)[0] + ".png"
        dst_file = osp.join(save_path, dst_file_name)
        data = annotations.get(osp.abspath(image_file))

        if data is not None:
            converter.custom_to_mask("", dst_file, mapping_table, data=data)
        elif include_null_images:
            converter.custom_image_to_empty_mask(
                image_file, dst_file, mapping_table
            )

        _report(progress, i + 1)
        if _cancelled(is_cancelled):
            break


def _reset_ppocr_output(save_path, mode):
    """Clear PPOCR-owned output files before appending in an existing dir.

    The shared destination dialog merges into a non-empty directory; PPOCR's
    ``rec`` mode appends to ``Label.txt``/``rec_gt.txt``, so the controller
    must truncate/remove its own files first to stay idempotent.  This is the
    only PPOCR cleanup; it never removes a directory.
    """

    if mode == "rec":
        save_crop_img_path = osp.join(save_path, "crop_img")
        os.makedirs(save_crop_img_path, exist_ok=True)
        for fname in ("Label.txt", "rec_gt.txt"):
            fpath = osp.join(save_path, fname)
            if osp.exists(fpath):
                os.remove(fpath)
    elif mode == "kie":
        ppocr_kie_file = osp.join(save_path, "ppocr_kie.json")
        if osp.exists(ppocr_kie_file):
            os.remove(ppocr_kie_file)


def run_ppocr_export(
    converter,
    image_list,
    annotations,
    save_path,
    mode,
    *,
    progress=None,
    is_cancelled=None,
    on_image=None,
):
    """Write PPOCR rec crops/transcriptions or KIE JSON + class list."""

    _reset_ppocr_output(save_path, mode)
    total_class_set = set()
    class_list_file = osp.join(save_path, "class_list.txt")

    for i, image_file in enumerate(image_list):
        if on_image is not None:
            on_image(image_file)
        db_data = annotations.get(osp.abspath(image_file))
        if db_data is None:
            _report(progress, i)
            if _cancelled(is_cancelled):
                break
            continue
        if mode == "rec":
            converter.custom_to_ppocr(
                image_file, "", save_path, mode, data=db_data
            )
        elif mode == "kie":
            class_set = converter.custom_to_ppocr(
                image_file, "", save_path, mode, data=db_data
            )
            total_class_set = total_class_set.union(class_set or ())

        _report(progress, i)
        if _cancelled(is_cancelled):
            break

    if mode == "kie":
        with open(class_list_file, "w", encoding="utf-8") as stream:
            for name in total_class_set:
                stream.writelines(f"{name.upper()}\n")


@dataclass
class TlabelExportResult:
    """Summary returned by :func:`run_tlabel_export`."""

    written: int = 0
    objects: int = 0
    skipped_empty: int = 0
    skipped_missing: int = 0
    ambiguous_grade: int = 0
    errors: list[str] = field(default_factory=list)
    current_image: str | None = None


def run_tlabel_export(
    host,
    image_list,
    save_path,
    *,
    source_root,
    class_index,
    compute_hash,
    save_images,
    skip_empty_files,
    progress=None,
    is_cancelled=None,
):
    """Write ``.tlabel`` files mirroring the source layout."""

    result = TlabelExportResult()
    for index, image_file in enumerate(image_list):
        result.current_image = image_file
        if _cancelled(is_cancelled):
            break
        _report(progress, index)
        source = tlabel_source(host, image_file)
        if source is None:
            result.skipped_missing += 1
            continue
        shapes = source["shapes"]
        if not shapes and skip_empty_files:
            result.skipped_empty += 1
            continue

        width, height = tlabel_image_size(image_file, source)
        if width <= 0 or height <= 0:
            result.errors.append(
                f"{osp.basename(image_file)}: cannot determine the image size"
            )
            continue
        try:
            relative = osp.relpath(image_file, source_root)
        except ValueError:
            relative = osp.basename(image_file)
        if relative == osp.pardir or relative.startswith(
            osp.pardir + osp.sep
        ):
            relative = osp.basename(image_file)
        destination = osp.join(
            save_path,
            osp.splitext(relative)[0] + tlabel_format.FILE_SUFFIX,
        )
        try:
            stored = source["extra"].get(tlabel_format.EXTRA_KEY) or {}
            document = tlabel_format.tlabel_document(
                shapes,
                image_name=osp.basename(image_file),
                width=width,
                height=height,
                tags=source["tags"],
                extra=stored,
                editor=source["editor"],
                modified_at=source["modified_at"],
                image_hash=(
                    tlabel_format.file_md5(image_file) if compute_hash else ""
                ),
                class_index=class_index,
            )
            os.makedirs(osp.dirname(destination), exist_ok=True)
            tlabel_format.write_tlabel_file(destination, document)
        except Exception as error:  # noqa: BLE001 - per file
            result.errors.append(f"{osp.basename(image_file)}: {error}")
            continue

        result.written += 1
        result.objects += len(document["bboxes"]) + len(document["segments"])
        if tlabel_grade_tag_count(source["tags"]) > 1:
            result.ambiguous_grade += 1
        if save_images:
            image_destination = osp.join(save_path, relative)
            os.makedirs(osp.dirname(image_destination), exist_ok=True)
            shutil.copy(image_file, image_destination)
    return result
