import hashlib
import json
import os
import re
import shutil
from collections import deque
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTemporaryFile
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QMessageBox, QProgressDialog

from anylabeling.services.identity.attribution import (
    AUTHOR_NONE,
    format_timestamp,
)
from anylabeling.views.labeling.logger import logger
from anylabeling.views.labeling.shape import Shape
from anylabeling.views.labeling.utils.general import (
    resolve_export_directory,
    resolve_path_within_directory,
)
from anylabeling.views.labeling.vqa.utils import AIWorkerThread

# pylupdate6 only records ``tr()`` calls inside class bodies.  The helpers
# below translate through the labeling host, so pin their context here.
TR_CONTEXT = "LabelingWidget"


# -- dataset database helpers ---------------------------------------------
# The dataset database is the only annotation store for image classification
# (T29 Batch 3b).  Flags live in ``image_file.flags_json`` and object
# attributes in ``annotation_object.attributes_json``; no ``<image>.json``
# sidecar is read or written by the classifier.


def _operator_name(host):
    """Return the active operator name, or ``""`` when none is logged in."""

    service = getattr(host, "operator_service", None)
    if service is None:
        gate = getattr(host, "operator_gate", None)
        service = getattr(gate, "service", None)
    session = getattr(service, "session", None)
    name = (
        getattr(session, "operator_name", "")
        if session is not None
        else ""
    )
    return name if isinstance(name, str) else ""


def _attribution(host):
    """Return ``(editor, modified_at)`` for a database write."""

    name = _operator_name(host)
    if name:
        return name, format_timestamp()
    # Machine-generated batch results still count as a change; without an
    # operator record the honest sentinel instead of a stale name (same
    # contract as the auto-labeling database path).
    return AUTHOR_NONE, ""


def auto_save_enabled(host):
    """Return whether the host auto-saves edits (real hosts default on)."""

    config = getattr(host, "_config", None)
    if isinstance(config, dict):
        return bool(config.get("auto_save", False))
    return False


def warn_missing_dataset(host, *, warning=False):
    """Report the explicit no-dataset hint; never fall back to JSON."""

    message = host.tr("Open a dataset before saving annotations.")
    if hasattr(host, "error_message") and not warning:
        host.error_message(host.tr("Error saving label data"), message)
        return
    QMessageBox.warning(host, host.tr("Warning"), message)


def find_dataset_image(repository, dataset_root, image_path):
    """Return the database row for ``image_path`` inside the dataset."""

    if repository is None or not dataset_root or not image_path:
        return None
    try:
        relative = (
            Path(str(image_path))
            .resolve()
            .relative_to(Path(str(dataset_root)).resolve())
            .as_posix()
        )
    except (OSError, ValueError):
        return None
    try:
        return repository.find_image(relative)
    except Exception:  # noqa: BLE001 - callers report unregistered images
        logger.exception(
            "failed to look up image %s in the dataset", image_path
        )
        return None


def read_flags_for_image(repository, dataset_root, image_path):
    """Read DB flags for one image; ``{}`` when absent or no dataset."""

    image = find_dataset_image(repository, dataset_root, image_path)
    if image is None:
        return {}
    try:
        annotation = repository.load_annotation(int(image["id"]))
    except Exception:  # noqa: BLE001 - unreadable rows behave as no flags
        logger.exception("failed to load flags for %s", image_path)
        return {}
    flags = annotation.flags
    return dict(flags) if isinstance(flags, dict) else {}


def read_flags_for_current_image(widget):
    """Read DB flags for the image currently open in ``widget``."""

    repository = getattr(widget, "dataset_repository", None)
    if repository is None:
        return {}
    image_id = getattr(widget, "dataset_image_id", None)
    if image_id is not None:
        try:
            annotation = repository.load_annotation(int(image_id))
        except Exception:  # noqa: BLE001 - stale id behaves as no flags
            logger.exception("failed to load flags for the current image")
            return {}
        flags = annotation.flags
        return dict(flags) if isinstance(flags, dict) else {}
    return read_flags_for_image(
        repository,
        getattr(widget, "dataset_root", None),
        getattr(widget, "filename", None),
    )


def annotation_fingerprint(annotation):
    """Return a stable fingerprint of one stored annotation."""

    payload = {
        "shapes": annotation.shapes,
        "flags": annotation.flags,
        "tags": annotation.tags,
        "description": annotation.description,
        "split": annotation.split,
        "relations": annotation.relations,
        "extra": annotation.extra,
        "editor": annotation.editor,
        "modified_at": annotation.modified_at,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def write_annotation(host, image_id, annotation):
    """Persist one mutated annotation with attribution and return it."""

    repository = getattr(host, "dataset_repository", None)
    if repository is None:
        raise RuntimeError("dataset database repository is not available")
    editor, modified_at = _attribution(host)
    annotation.editor = editor
    annotation.modified_at = modified_at
    repository.save_annotation(
        int(image_id),
        annotation,
        editor=editor,
        modified_at=modified_at,
    )
    return annotation


def save_flags_to_image(host, image_path, flags, *, image_id=None, merge=True):
    """Write classifier flags for one image; preserve every other field."""

    repository = getattr(host, "dataset_repository", None)
    if repository is None:
        raise RuntimeError("dataset database repository is not available")
    if image_id is None:
        image = find_dataset_image(
            repository, getattr(host, "dataset_root", None), image_path
        )
        if image is None:
            raise ValueError(
                f"image is not registered in the dataset: {image_path}"
            )
        image_id = int(image["id"])
    annotation = repository.load_annotation(int(image_id))
    current = dict(annotation.flags or {})
    if merge:
        current.update(flags)
        annotation.flags = current
    else:
        annotation.flags = dict(flags)
    return write_annotation(host, image_id, annotation)


def has_annotation_content(annotation):
    """Return whether an image has any stored annotation worth updating."""

    return bool(
        annotation.shapes
        or annotation.flags
        or annotation.tags
        or annotation.description
        or annotation.relations
        or annotation.extra
    )


# -- pure helpers ----------------------------------------------------------
def get_first_true_flag(flags: dict) -> str:
    for key, value in flags.items():
        if value:
            return key
    return None


def export_image_to_category(image_path: str, category: str, output_dir: str):
    category_dir = resolve_export_directory(output_dir, category)
    os.makedirs(category_dir, exist_ok=True)

    image_name = os.path.basename(image_path)
    dest_path = resolve_path_within_directory(
        category_dir / image_name, output_dir
    )

    if not os.path.exists(dest_path):
        shutil.copy2(image_path, dest_path)


def get_display_text_for_flags(
    flags: dict, labels: list
) -> str:
    if not flags:
        return ""

    active_labels = []
    for label in labels:
        if flags.get(label, False):
            active_labels.append(label)

    return ", ".join(active_labels) if active_labels else ""


def create_ai_prompt_template(labels: list, is_multiclass: bool) -> str:
    task_type = "multi-class" if is_multiclass else "multi-label"
    labels_str = ", ".join([f'"{label}"' for label in labels])

    if is_multiclass:
        instruction = "Set exactly ONE category to 'true' that best matches the image, keep all others as 'false'."
    else:
        instruction = "Set ALL applicable categories to 'true', keep non-applicable ones as 'false'."

    return f"""@image
You are an expert image classifier. Your task is to perform {task_type} classification.

Task Definition: Analyze the given image and classify it based on the provided categories.

Available Categories: [{labels_str}]

Instructions:
1. Carefully examine the image and identify the main subject and their activity
2. Be precise - only select categories that clearly match what you observe

Return your result in strict JSON format:
{{{", ".join([f'"{label}": false' for label in labels])}}}

{instruction}"""


class MultiTaskBatch(QObject):
    def __init__(self, owner, paths, prompt, concurrency):
        super().__init__(owner)
        self.owner = owner
        self.prompt = prompt
        self.concurrency = concurrency
        self.queue = deque()
        self.running = {}
        self.files = {}
        self.skipped = 0
        self.failed = 0
        self.succeeded = 0
        self.cancelled = False
        self.finished = False
        self.prepare(paths)
        self.total = len(self.queue)
        self.progress = QProgressDialog(
            self.tr("Processing objects..."),
            self.tr("Cancel"),
            0,
            self.total,
            owner,
        )
        self.progress.setWindowTitle(self.tr("Progress"))
        self.progress.setWindowModality(Qt.WindowModality.WindowModal)
        self.progress.setMinimumDuration(0)
        self.progress.setAutoClose(False)
        self.progress.setAutoReset(False)
        self.progress.setMinimumWidth(440)
        self.progress.canceled.connect(self.cancel)

    def _dataset_repository(self):
        widget = self.owner.label_widget
        return (
            getattr(widget, "dataset_repository", None),
            getattr(widget, "dataset_root", None),
        )

    def _record_error(self, path, exc):
        errors = getattr(self.owner, "_multitask_batch_errors", None)
        if errors is None:
            errors = []
            self.owner._multitask_batch_errors = errors
        errors.append(f"{os.path.basename(path)}: {exc}")

    def schema(self, shape):
        owner = self.owner.label_widget
        kinds = owner.attribute_widget_types.get(shape.label, {})
        return {
            name: "text" if kinds.get(name) == "lineedit" else list(options)
            for name, options in owner.attributes.get(shape.label, {}).items()
            if kinds.get(name) != "group_id"
        }

    def prepare(self, paths):
        owner = self.owner.label_widget
        repository, dataset_root = self._dataset_repository()
        for path in paths:
            if path == owner.filename:
                for shape in owner.canvas.shapes:
                    schema = self.schema(shape)
                    if schema:
                        self.queue.append((path, shape, schema, None))
                    else:
                        self.skipped += 1
                continue
            if repository is None or not dataset_root:
                # No dataset: never read a legacy sidecar.  ``start`` aborts
                # with an explicit hint before any inference runs.
                continue
            try:
                image = find_dataset_image(repository, dataset_root, path)
                if image is None:
                    raise ValueError(
                        f"image is not registered in the dataset: {path}"
                    )
                image_id = int(image["id"])
                annotation = repository.load_annotation(image_id)
                self.files[path] = annotation_fingerprint(annotation)
                for index, item in enumerate(annotation.shapes):
                    shape = Shape().load_from_dict(item)
                    schema = self.schema(shape)
                    if schema:
                        self.queue.append(
                            (
                                path,
                                shape,
                                schema,
                                (image_id, index, dict(item)),
                            )
                        )
                    else:
                        self.skipped += 1
            except Exception as exc:  # noqa: BLE001 - per-file failure
                self.failed += 1
                self._record_error(path, exc)

    def start(self):
        widget = self.owner.label_widget
        repository, dataset_root = self._dataset_repository()
        if repository is None or not dataset_root:
            warn_missing_dataset(widget)
            self.deleteLater()
            return
        if not self.total:
            QMessageBox.information(
                self.owner,
                self.tr("AI Assistant"),
                self.tr("No supported objects to process."),
            )
            self.deleteLater()
            return
        self.progress.show()
        self.advance()

    def advance(self):
        while (
            not self.cancelled
            and self.queue
            and len(self.running) < self.concurrency
        ):
            job = self.queue.popleft()
            path, shape, schema, target = job
            image = (
                self.owner.label_widget.image
                if target is None
                else QImage(path)
            )
            bounds = self.owner.image_label.object_path(shape).boundingRect()
            margin = max(bounds.width(), bounds.height(), 20) * 0.1
            rect = (
                bounds.adjusted(-margin, -margin, margin, margin)
                .toAlignedRect()
                .intersected(image.rect())
            )
            crop = QTemporaryFile()
            if image.isNull() or rect.isEmpty() or not crop.open():
                self.failed += 1
                continue
            crop_path = crop.fileName()
            crop.close()
            if not image.copy(rect).save(crop_path, "JPEG"):
                self.failed += 1
                continue
            prompt = self.prompt
            if "@image" not in prompt:
                prompt = "@image\n" + prompt
            if "@object" not in prompt:
                prompt += "\nObject category: @object"
            if "@attributes" not in prompt:
                prompt += "\nAttributes: @attributes"
            prompt = prompt.replace("@object", shape.label).replace(
                "@attributes", json.dumps(schema, ensure_ascii=False)
            )
            worker = AIWorkerThread(prompt, "", {}, crop_path, [], None)
            worker.crop_file = crop
            self.running[worker] = job
            self.owner._ai_workers.add(worker)
            worker.finished.connect(
                lambda result, success, error, w=worker: self.result(
                    w, result, success, error
                )
            )
            worker.completed.connect(lambda w=worker: self.completed(w))
            worker.start()
        self.update_progress()
        if not self.running and (not self.queue or self.cancelled):
            self.finish()

    def result(self, worker, result, success, error):
        if self.cancelled:
            return
        path, shape, schema, target = self.running[worker]
        try:
            if not success:
                raise ValueError(error)
            match = re.search(r"```json\s*(.*?)\s*```", result, re.DOTALL)
            values = json.loads(match.group(1) if match else result)
            if not isinstance(values, dict):
                raise ValueError("Invalid response")
            values = {
                name: value
                for name, value in values.items()
                if name in schema
                and isinstance(value, str)
                and value.strip()
                and (schema[name] == "text" or value in schema[name])
            }
            if not values:
                raise ValueError("No valid attributes")
            if target is None:
                owner = self.owner.label_widget
                if owner.filename != path or not any(
                    item is shape for item in owner.canvas.shapes
                ):
                    raise ValueError("Object no longer available")
                for name, value in values.items():
                    self.owner.multitask_form.set_value(shape, name, value)
                self.owner.select_object(
                    self.owner.object_combo.currentIndex() - 1
                )
            else:
                image_id, index, original_shape = target
                widget = self.owner.label_widget
                repository = getattr(widget, "dataset_repository", None)
                if repository is None:
                    raise ValueError(
                        "dataset database repository is not available"
                    )
                annotation = repository.load_annotation(int(image_id))
                if annotation_fingerprint(annotation) != self.files.get(path):
                    raise ValueError("Annotation changed during processing")
                if not 0 <= index < len(annotation.shapes):
                    raise ValueError("Object no longer available")
                item = annotation.shapes[index]
                if item.get("label") != original_shape.get(
                    "label"
                ) or item.get("points") != original_shape.get("points"):
                    raise ValueError("Object changed during processing")
                attributes = dict(item.get("attributes") or {})
                attributes.update(values)
                item["attributes"] = attributes
                write_annotation(widget, image_id, annotation)
                self.files[path] = annotation_fingerprint(
                    repository.load_annotation(int(image_id))
                )
            self.succeeded += 1
        except Exception as exc:  # noqa: BLE001 - recorded per object
            self.failed += 1
            self._record_error(path, exc)

    def completed(self, worker):
        if hasattr(worker, "crop_file"):
            worker.crop_file.remove()
        self.owner._ai_workers.discard(worker)
        self.running.pop(worker, None)
        self.advance()

    def update_progress(self):
        completed = self.total - len(self.queue) - len(self.running)
        self.progress.setLabelText(
            self.tr("Processed %d / %d objects") % (completed, self.total)
        )
        self.progress.setValue(completed)

    def cancel(self):
        self.cancelled = True
        self.queue.clear()
        for worker in self.running:
            worker.cancel()
        if not self.running:
            self.finish()

    def finish(self):
        if self.finished:
            return
        self.finished = True
        self.progress.canceled.disconnect(self.cancel)
        self.progress.close()
        if (
            not self.cancelled
            and self.succeeded
            and not getattr(self, "classification", False)
            and self.owner.label_widget.canvas.shapes
        ):
            self.owner.select_object(0)
            self.owner.image_label.focus_selected_object()
        message = self.tr("Completed: %d\nSkipped: %d\nFailed: %d") % (
            self.succeeded,
            self.skipped,
            self.failed,
        )
        if self.cancelled:
            message = self.tr("Processing cancelled.") + "\n\n" + message
        if self.owner._multitask_batch_errors:
            message += "\n\n" + "\n".join(
                self.owner._multitask_batch_errors[:5]
            )
        QMessageBox.information(self.owner, self.tr("AI Assistant"), message)
        self.owner._multitask_batch = None
        self.deleteLater()


class ClassificationBatch(MultiTaskBatch):
    def __init__(self, owner, paths, prompt, concurrency):
        self.classification = True
        self.labels = list(owner.labels)
        self.is_multiclass = owner.is_multiclass
        super().__init__(owner, paths, prompt, concurrency)
        self.progress.setLabelText(self.tr("Processing images..."))

    def prepare(self, paths):
        owner = self.owner.label_widget
        repository, dataset_root = self._dataset_repository()
        for path in paths:
            if path == owner.filename:
                self.queue.append((path, None))
                continue
            if repository is None or not dataset_root:
                # No dataset: never read a legacy sidecar.  ``start`` aborts
                # with an explicit hint before any inference runs.
                continue
            try:
                image = find_dataset_image(repository, dataset_root, path)
                if image is None:
                    raise ValueError(
                        f"image is not registered in the dataset: {path}"
                    )
                image_id = int(image["id"])
                annotation = repository.load_annotation(image_id)
                self.files[path] = annotation_fingerprint(annotation)
                self.queue.append((path, (path, image_id)))
            except Exception as exc:  # noqa: BLE001 - per-file failure
                self.failed += 1
                self._record_error(path, exc)

    def advance(self):
        while (
            not self.cancelled
            and self.queue
            and len(self.running) < self.concurrency
        ):
            job = self.queue.popleft()
            path, _ = job
            prompt = (
                self.prompt
                if "@image" in self.prompt
                else "@image\n" + self.prompt
            )
            worker = AIWorkerThread(prompt, "", {}, path, [], None)
            self.running[worker] = job
            self.owner._ai_workers.add(worker)
            worker.finished.connect(
                lambda result, success, error, w=worker: self.result(
                    w, result, success, error
                )
            )
            worker.completed.connect(lambda w=worker: self.completed(w))
            worker.start()
        self.update_progress()
        if not self.running and (not self.queue or self.cancelled):
            self.finish()

    def result(self, worker, result, success, error):
        if self.cancelled:
            return
        path, target = self.running[worker]
        try:
            if not success:
                raise ValueError(error)
            match = re.search(r"```json\s*(.*?)\s*```", result, re.DOTALL)
            flags = json.loads(match.group(1) if match else result)
            if (
                not isinstance(flags, dict)
                or set(flags) != set(self.labels)
                or any(type(value) is not bool for value in flags.values())
            ):
                raise ValueError("Invalid classification result")
            if self.is_multiclass and sum(flags.values()) != 1:
                raise ValueError("Expected exactly one category")
            if target is None:
                if self.owner.label_widget.filename != path:
                    raise ValueError("Image no longer available")
                self.owner.checkbox_group.set_flags(flags)
                self.owner.save_current_flags()
            else:
                _, image_id = target
                widget = self.owner.label_widget
                repository = getattr(widget, "dataset_repository", None)
                if repository is None:
                    raise ValueError(
                        "dataset database repository is not available"
                    )
                annotation = repository.load_annotation(int(image_id))
                if annotation_fingerprint(annotation) != self.files.get(path):
                    raise ValueError("Annotation changed during processing")
                merged = dict(annotation.flags or {})
                merged.update(flags)
                annotation.flags = merged
                write_annotation(widget, image_id, annotation)
                self.files[path] = annotation_fingerprint(
                    repository.load_annotation(int(image_id))
                )
            self.succeeded += 1
        except Exception as exc:  # noqa: BLE001 - recorded per image
            self.failed += 1
            self._record_error(path, exc)

    def update_progress(self):
        completed = self.total - len(self.queue) - len(self.running)
        self.progress.setLabelText(
            self.tr("Processed %d / %d images") % (completed, self.total)
        )
        self.progress.setValue(completed)
