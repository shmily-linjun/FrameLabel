"""Dataset-database persistence for the Chatbot shared workspace.

Chat histories live in ``image_file.extra_json["chat_history"]`` (T29 Batch
3b).  The legacy ``<image>.json`` sidecar is input-only and is never read or
written here.

* :func:`save_chat_history` / :func:`save_batch_chat_results` persist chat
  data through :class:`DatasetRepository`, preserving annotation fields and
  every other ``extra`` key.
* :func:`export_chat_records` builds ShareGPT records from the database for
  the user-chosen ZIP export (the export itself is a deliverable, not an
  annotation store).
* :func:`import_chat_records` maps external ShareGPT records onto images that
  are already registered in the current dataset; unregistered images are
  skipped, never copied or written as sidecars.

The module is Qt-free so it can be tested without a window.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from pathlib import Path

from anylabeling.views.labeling.logger import logger

CHAT_HISTORY_FIELD = "chat_history"


@dataclass
class ChatBatchResult:
    """Per-image outcome of a batch chat save."""

    updated: list = field(default_factory=list)
    failed: list = field(default_factory=list)


@dataclass
class ChatImportResult:
    """Outcome of importing external ShareGPT chat records."""

    imported: int = 0
    failed: list = field(default_factory=list)
    skipped: int = 0


def _relative_to_root(path, dataset_root):
    if not dataset_root:
        return None
    try:
        return (
            Path(path)
            .resolve()
            .relative_to(Path(dataset_root).resolve())
            .as_posix()
        )
    except (TypeError, ValueError):
        return None


def save_chat_history(repository, image_id, history):
    """Write one image's ``chat_history`` into its database ``extra``.

    Returns ``True`` when the stored value changed, ``False`` when it was
    already equal.  Shapes, flags, tags, relations and other extra keys are
    preserved; editor/modified_at are not touched.
    """

    if repository is None:
        raise ValueError("a dataset repository is required for chat history")
    if image_id is None:
        raise ValueError("an image id is required")
    value = copy.deepcopy(history)
    if not isinstance(value, list):
        raise ValueError("chat_history must be a list")
    annotation = repository.load_annotation(int(image_id))
    if annotation.extra is not None and not isinstance(
        annotation.extra, dict
    ):
        raise ValueError("image extra is not a mapping")
    extra = dict(annotation.extra or {})
    if extra.get(CHAT_HISTORY_FIELD) == value:
        return False
    extra[CHAT_HISTORY_FIELD] = value
    annotation.extra = extra
    repository.save_annotation(int(image_id), annotation)
    return True


def save_batch_chat_results(repository, dataset_root, batch_results, prompt):
    """Save batch chat answers into each image's database ``extra``.

    ``batch_results`` maps image paths to ``{"content", "error"}`` dicts (the
    existing batch worker payload).  Only results with non-empty content are
    written, replacing ``chat_history`` with the same two-message shape the
    old sidecar write used.  Each image is written in its own transaction and
    reported in ``failed`` when it is outside the dataset, unregistered or
    cannot be saved; other images still succeed.
    """

    if repository is None:
        raise ValueError("a dataset repository is required for chat history")
    result = ChatBatchResult()
    for filename, outcome in (batch_results or {}).items():
        if not isinstance(outcome, dict) or not outcome.get("content"):
            continue
        relative = _relative_to_root(filename, dataset_root)
        if relative is None:
            logger.warning(
                "Chatbot batch result is outside the dataset: %s", filename
            )
            result.failed.append(str(filename))
            continue
        try:
            image = repository.find_image(relative)
            if image is None:
                logger.warning(
                    "Chatbot batch image is not registered: %s", relative
                )
                result.failed.append(str(filename))
                continue
            history = [
                {
                    "role": "user",
                    "content": prompt,
                    "image": str(filename),
                },
                {
                    "role": "assistant",
                    "content": outcome["content"],
                    "image": None,
                },
            ]
            save_chat_history(repository, image["id"], history)
        except Exception as exc:  # noqa: BLE001 - reported per image
            logger.warning(
                "Failed to save chat history for %s: %s", filename, exc
            )
            result.failed.append(str(filename))
            continue
        result.updated.append(str(filename))
    return result


def export_chat_records(repository):
    """Return ShareGPT-ready records built from database chat histories.

    Each record carries the public ``messages``/``images`` fields plus
    ``_image_rel_path`` so the dialog can copy the matching dataset image
    into the export archive without consulting a sidecar.  Images without
    chat history (or with a malformed one) are skipped.
    """

    if repository is None:
        raise ValueError("a dataset repository is required for chat history")
    records = []
    for row in repository.image_summaries():
        rel_path = str(row.get("rel_path") or row.get("id"))
        try:
            annotation = repository.load_annotation(row["id"])
            extra = (
                annotation.extra
                if isinstance(annotation.extra, dict)
                else {}
            )
        except Exception as exc:  # noqa: BLE001 - reported and skipped
            logger.warning(
                "Failed to load chat history for %s: %s", rel_path, exc
            )
            continue
        history = extra.get(CHAT_HISTORY_FIELD)
        if not isinstance(history, list) or not history:
            continue
        messages = []
        includes_image = False
        for message in history:
            if not isinstance(message, dict):
                continue
            messages.append(
                {
                    "role": message.get("role"),
                    "content": message.get("content"),
                }
            )
            if message.get("image"):
                includes_image = True
        if not messages:
            continue
        records.append(
            {
                "messages": messages,
                "images": (
                    [f"images/{rel_path}"] if includes_image else []
                ),
                "_image_rel_path": rel_path,
            }
        )
    return records


def _normalize_ref(value):
    value = value.replace("\\", "/").strip()
    while value.startswith("./"):
        value = value[2:]
    return value.lstrip("/")


def _resolve_import_target(
    image_ref, by_rel, by_name, current_root, dataset_root
):
    """Find the registered dataset row an import record refers to."""

    if not isinstance(image_ref, str):
        return None
    raw = image_ref.replace("\\", "/").strip()
    if not raw:
        return None
    candidates = []
    if raw.startswith("images/"):
        candidates.append(raw[len("images/") :])
    candidates.append(raw)
    for candidate in candidates:
        normalized = _normalize_ref(candidate)
        if not normalized or ".." in Path(normalized).parts:
            continue
        row = by_rel.get(normalized.casefold())
        if row is not None:
            return row

    basename = os.path.basename(raw.rstrip("/"))
    if not basename:
        return None
    if current_root is not None and dataset_root is not None:
        try:
            local_rel = (
                (current_root / basename)
                .resolve()
                .relative_to(dataset_root)
                .as_posix()
            )
        except (OSError, ValueError):
            local_rel = ""
        if local_rel:
            row = by_rel.get(local_rel.casefold())
            if row is not None:
                return row
    matches = by_name.get(basename.casefold(), [])
    if len(matches) == 1:
        return matches[0]
    return None


def import_chat_records(repository, dataset_root, records, *, current_dir=""):
    """Import external ShareGPT records into existing dataset images.

    ``records`` is the parsed JSON list (``messages``/``images`` per item).
    The image must already be registered in the current dataset: the import
    never copies image files and never creates a sidecar.  Imported chat
    history replaces the target image's stored ``chat_history`` (matching the
    previous sidecar overwrite semantics) while preserving other fields and
    extra keys.  The first resolvable image of each record is used, like the
    previous import flow.
    """

    if repository is None:
        raise ValueError("a dataset repository is required for chat history")
    if not isinstance(records, list):
        raise ValueError(
            "invalid dataset format: expected a list of records"
        )
    result = ChatImportResult()
    rows = repository.image_summaries()
    by_rel = {}
    by_name = {}
    for row in rows:
        rel_path = str(row.get("rel_path") or "")
        file_name = str(row.get("file_name") or os.path.basename(rel_path))
        by_rel.setdefault(rel_path.casefold(), row)
        by_name.setdefault(file_name.casefold(), []).append(row)
    dataset_root_path = (
        Path(dataset_root).resolve() if dataset_root else None
    )
    current_root = (
        Path(current_dir).resolve()
        if current_dir and dataset_root_path is not None
        else None
    )

    for record in records:
        if not isinstance(record, dict):
            result.skipped += 1
            continue
        messages = record.get("messages", [])
        images = record.get("images", [])
        if (
            not isinstance(messages, list)
            or not isinstance(images, list)
            or not messages
            or not images
        ):
            result.skipped += 1
            continue

        matched = False
        for image_ref in images:
            target = _resolve_import_target(
                image_ref,
                by_rel,
                by_name,
                current_root,
                dataset_root_path,
            )
            if target is None:
                continue
            history = []
            for message in messages:
                if not isinstance(message, dict):
                    continue
                entry = {
                    "role": message.get("role", ""),
                    "content": message.get("content", ""),
                    "image": None,
                }
                if (
                    entry["role"] == "user"
                    and "<image>" in str(entry["content"])
                    and dataset_root_path is not None
                ):
                    entry["image"] = str(
                        dataset_root_path / target["rel_path"]
                    )
                history.append(entry)
            try:
                save_chat_history(repository, target["id"], history)
            except Exception as exc:  # noqa: BLE001 - reported per record
                logger.warning(
                    "Failed to import chat history for %s: %s",
                    target.get("rel_path"),
                    exc,
                )
                result.failed.append(str(target.get("rel_path") or ""))
            else:
                result.imported += 1
            matched = True
            break
        if not matched:
            result.skipped += 1
    return result
