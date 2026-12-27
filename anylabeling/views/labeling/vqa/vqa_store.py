"""Dataset-database persistence for the VQA shared workspace.

VQA values live in ``image_file.extra_json["vqaData"]`` (T29 Batch 3b).  The
legacy ``<image>.json`` sidecar is input-only and is never read or written
here: every helper goes through the dataset repository.

The module is Qt-free so the pure option helpers and the database operations
can be tested without a window.  Callers on the GUI thread pass the host's
repository; a worker thread must use :func:`label_payload_for_path` with
``fresh=True`` (independent connection) instead of reusing the GUI
connection.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from pathlib import Path

from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.logger import logger

VQA_FIELD = "vqaData"


@dataclass
class VQABatchResult:
    """Per-image outcome of a database VQA rewrite."""

    #: Image relative paths whose ``vqaData`` changed and was written.
    updated: list = field(default_factory=list)
    #: Image relative paths that already matched the requested state.
    unchanged: list = field(default_factory=list)
    #: Image relative paths that could not be read, mutated or written.
    failed: list = field(default_factory=list)

    @property
    def changed(self) -> int:
        return len(self.updated)


# -- pure option helpers (re-exported by ``vqa.utils``) --------------------
def apply_option_mapping(value, mapping):
    """Map options to their corresponding values."""
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, list):
        return [mapping.get(v, v) for v in value]
    return value


def value_contains_deleted_options(value, deleted_options):
    """Check if the value includes any deleted options."""
    if isinstance(value, str):
        return value in deleted_options
    if isinstance(value, list):
        return any(v in deleted_options for v in value)
    return False


def get_default_value(comp_type, options):
    """Return the default value based on component type."""
    if comp_type == "QRadioButton" and options:
        return options[0]
    if comp_type == "QCheckBox":
        return []
    if comp_type == "QComboBox":
        return None
    return ""


# -- pure vqaData mutations ------------------------------------------------
def rename_component(vqa_data, old_title, new_title):
    """Rename one component key in a ``vqaData`` mapping."""

    if not isinstance(vqa_data, dict):
        return False
    if old_title == new_title or old_title not in vqa_data:
        return False
    vqa_data[new_title] = vqa_data.pop(old_title)
    return True


def remove_component(vqa_data, title):
    """Remove one component key from a ``vqaData`` mapping."""

    if not isinstance(vqa_data, dict) or title not in vqa_data:
        return False
    del vqa_data[title]
    return True


def add_component(vqa_data, title, default_value):
    """Add a missing component key with its default value."""

    if not isinstance(vqa_data, dict) or title in vqa_data:
        return False
    vqa_data[title] = copy.deepcopy(default_value)
    return True


def map_option_values(vqa_data, title, modified_mapping):
    """Rewrite stored answers after option values were edited."""

    if not isinstance(vqa_data, dict) or title not in vqa_data:
        return False
    current_value = vqa_data[title]
    updated_value = apply_option_mapping(current_value, modified_mapping)
    if updated_value == current_value:
        return False
    vqa_data[title] = updated_value
    return True


def reset_deleted_options(vqa_data, title, deleted_options, default_value):
    """Reset an answer that still references removed options."""

    if not isinstance(vqa_data, dict) or title not in vqa_data:
        return False
    current_value = vqa_data[title]
    if not value_contains_deleted_options(
        current_value, deleted_options
    ):
        return False
    vqa_data[title] = copy.deepcopy(default_value)
    return True


# -- database operations ---------------------------------------------------
def _vqa_dict_from_extra(extra, rel_path):
    """Return ``(vqaData, error)`` for one annotation's extra mapping."""

    raw = extra.get(VQA_FIELD)
    if raw is None:
        return {}, None
    if isinstance(raw, dict):
        return copy.deepcopy(raw), None
    return None, f"malformed {VQA_FIELD} for {rel_path}"


def apply_vqa_mutation(repository, mutate):
    """Apply ``mutate(vqa_data) -> bool`` to every active dataset image.

    ``mutate`` receives a deep copy of the image's ``vqaData`` mapping and
    returns ``True`` when it changed the mapping.  Each changed image is
    written with :meth:`DatasetRepository.save_annotation` (its own
    transaction), preserving shapes, flags, tags, description, split,
    relations and every other extra key.  Attribution columns are left
    untouched: VQA answers are not part of the annotation content signature,
    so the existing editor/modified_at of each image is kept.

    A malformed stored ``vqaData`` or a per-image write failure is reported in
    ``failed`` and never overwrites the stored value; other images still get
    their update.
    """

    if repository is None:
        raise ValueError("a dataset repository is required for VQA updates")
    result = VQABatchResult()
    for row in repository.image_summaries():
        rel_path = str(row.get("rel_path") or row.get("id"))
        try:
            annotation = repository.load_annotation(row["id"])
            extra = dict(annotation.extra or {})
        except Exception as exc:  # noqa: BLE001 - reported per image
            logger.warning(
                "Failed to load VQA annotation for %s: %s", rel_path, exc
            )
            result.failed.append(rel_path)
            continue
        vqa_data, error = _vqa_dict_from_extra(extra, rel_path)
        if error is not None:
            logger.warning("VQA update skipped: %s", error)
            result.failed.append(rel_path)
            continue
        try:
            changed = bool(mutate(vqa_data))
        except Exception as exc:  # noqa: BLE001 - reported per image
            logger.warning(
                "VQA update failed for %s: %s", rel_path, exc
            )
            result.failed.append(rel_path)
            continue
        if not changed:
            result.unchanged.append(rel_path)
            continue
        extra[VQA_FIELD] = vqa_data
        annotation.extra = extra
        try:
            repository.save_annotation(row["id"], annotation)
        except Exception as exc:  # noqa: BLE001 - reported per image
            logger.warning(
                "Failed to save VQA data for %s: %s", rel_path, exc
            )
            result.failed.append(rel_path)
            continue
        result.updated.append(rel_path)
    return result


def write_vqa_data(repository, image_id, vqa_data):
    """Write one image's ``vqaData`` into its database ``extra``.

    Returns ``True`` when the stored value changed, ``False`` when it was
    already equal.  Shapes, flags, tags and other extra keys are preserved;
    editor/modified_at are not touched.
    """

    if repository is None:
        raise ValueError("a dataset repository is required for VQA updates")
    if image_id is None:
        raise ValueError("an image id is required")
    if not isinstance(vqa_data, dict):
        raise ValueError("vqaData must be a mapping")
    annotation = repository.load_annotation(int(image_id))
    if annotation.extra is not None and not isinstance(
        annotation.extra, dict
    ):
        raise ValueError("image extra is not a mapping")
    extra = dict(annotation.extra or {})
    if extra.get(VQA_FIELD) == vqa_data:
        return False
    extra[VQA_FIELD] = copy.deepcopy(vqa_data)
    annotation.extra = extra
    repository.save_annotation(int(image_id), annotation)
    return True


def label_payload_for_path(
    repository, dataset_root, image_path, *, fresh=False
):
    """Return the VQA ``@label.*`` payload for one dataset image.

    Built from the database annotation (shapes, flags and ``extra.vqaData``),
    never from the legacy sidecar.  ``fresh=True`` opens an independent
    read-only connection and closes it before returning, so worker threads do
    not reuse the GUI thread's SQLite connection.
    """

    if repository is None or not dataset_root or not image_path:
        return None
    try:
        relative = (
            Path(image_path)
            .resolve()
            .relative_to(Path(dataset_root).resolve())
            .as_posix()
        )
    except (TypeError, ValueError):
        return None

    owned_database = None
    try:
        if fresh:
            database_path = getattr(
                getattr(repository, "db", None), "path", None
            )
            if not database_path:
                return None
            owned_database = DatasetDatabase.open_for_reading(database_path)
            repository = DatasetRepository(owned_database)
        image = repository.find_image(relative)
        if image is None:
            return None
        annotation = repository.load_annotation(image["id"])
    except Exception as exc:  # noqa: BLE001 - optional prompt context
        logger.warning(
            "Failed to load VQA label data for %s: %s", image_path, exc
        )
        return None
    finally:
        if owned_database is not None:
            owned_database.close()

    vqa_data = (annotation.extra or {}).get(VQA_FIELD)
    height = image.get("height")
    width = image.get("width")
    return {
        "shapes": annotation.shapes,
        "imagePath": os.path.basename(str(image_path)),
        "imageHeight": height if height is not None else "",
        "imageWidth": width if width is not None else "",
        "flags": annotation.flags,
        "vqaData": vqa_data if isinstance(vqa_data, dict) else {},
    }
