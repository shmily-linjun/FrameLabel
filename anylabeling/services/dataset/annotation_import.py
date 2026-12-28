"""Store converted annotation payloads in a dataset database (fork.49).

The "Upload" menu converts an external annotation format into the XLABEL
payload.  In database mode the dataset tables are authoritative, so the
payload has to be written through :class:`DatasetRepository`; writing a JSON
sidecar there leaves the file table and the canvas unchanged.

This adapter is Qt-free so the merge/write rules can be tested without a
window.
"""

from __future__ import annotations

import os
import os.path as osp
from dataclasses import dataclass, field

from .codec import ImageAnnotation

OUTCOME_WRITTEN = "written"
OUTCOME_SKIPPED = "skipped"
OUTCOME_FAILED = "failed"


@dataclass
class AnnotationImportResult:
    """Per-image outcome of a batch upload."""

    #: ``(image_path, object_count)`` for every image that was written.
    written: list = field(default_factory=list)
    #: Image paths that are not registered in the dataset.
    skipped: list = field(default_factory=list)
    #: ``(image_path, reason)`` for images that could not be written.
    failed: list = field(default_factory=list)

    @property
    def written_count(self) -> int:
        return len(self.written)

    @property
    def object_count(self) -> int:
        return sum(count for _path, count in self.written)


def relative_to_root(image_path, dataset_root) -> str:
    """Return ``image_path`` as a forward-slash path relative to the root.

    Raises ``ValueError`` when the image is outside the dataset root; the
    caller reports it per file instead of writing to a foreign path.
    """

    root = os.path.abspath(str(dataset_root))
    path = os.path.abspath(str(image_path))
    relative = osp.relpath(path, root)
    if relative == os.pardir or relative.startswith(os.pardir + os.sep):
        raise ValueError("file is outside the dataset root")
    return relative.replace(os.sep, "/")


def _plain_point(point):
    """Return ``[float, float]`` for a coordinate pair, other values as-is.

    Accepts lists, tuples and array-like rows (for example a numpy array of
    ``[x, y]``) so payloads built from array data never leak numpy scalars.
    """

    if isinstance(point, (str, bytes, dict)) or not hasattr(
        point, "__getitem__"
    ):
        return point
    try:
        if len(point) < 2:
            return point
        return [float(point[0]), float(point[1])]
    except (TypeError, ValueError, IndexError, KeyError):
        return point


def _plain_ring(ring):
    """Normalize one point ring; non-sequence values are copied as-is."""

    if isinstance(ring, (str, bytes, dict)) or not hasattr(ring, "__iter__"):
        return ring
    return [_plain_point(point) for point in ring]


def _plain_points(shapes):
    """Copy shapes so the payload never leaks numpy scalars into SQLite.

    Both ``points`` and the ``holes`` rings (T27) are normalized to plain
    Python ``[[float, float], ...]`` lists; other fields are copied as-is.
    """

    result = []
    for shape in shapes or ():
        item = dict(shape)
        points = item.get("points")
        if not isinstance(points, (str, bytes, dict)) and hasattr(
            points, "__iter__"
        ):
            item["points"] = [_plain_point(point) for point in points]
        holes = item.get("holes")
        if not isinstance(holes, (str, bytes, dict)) and hasattr(
            holes, "__iter__"
        ):
            item["holes"] = [_plain_ring(ring) for ring in holes]
        result.append(item)
    return result


def build_annotation(payload, existing=None):
    """Merge a converted payload with the stored annotation.

    ``preserve_existing`` is expressed by passing the stored
    :class:`ImageAnnotation`; its objects/flags/tags/relations are kept and
    the payload shapes are appended.  Without it the payload replaces the
    annotation.

    ``tags``, ``extra``, ``editor`` and ``modified_at`` are carried over from
    the payload too (fork.90): the ``.tlabel`` importer needs them for image
    tags and attribution.  Format converters that never set them (YOLO upload)
    keep the previous behaviour because the payload has no such keys.
    """

    payload = payload or {}
    shapes = list(existing.shapes) if existing is not None else []
    shapes.extend(_plain_points(payload.get("shapes")))
    if existing is not None:
        tags = list(existing.tags)
        extra = dict(existing.extra)
        editor = existing.editor
        modified_at = existing.modified_at
    else:
        tags = _normalize_tags(payload.get("tags"))
        extra = dict(payload.get("extra") or {})
        editor = str(payload.get("editor") or "")
        modified_at = str(payload.get("modified_at") or "")
    return ImageAnnotation(
        shapes=shapes,
        flags=dict(existing.flags) if existing is not None else dict(
            payload.get("flags") or {}
        ),
        tags=tags,
        description=(
            existing.description
            if existing is not None
            else str(payload.get("description") or "")
        ),
        split=(
            existing.split
            if existing is not None
            else payload.get("split")
        ),
        relations=list(existing.relations) if existing is not None else [],
        extra=extra,
        editor=editor,
        modified_at=modified_at,
    )


def _normalize_tags(tags) -> list:
    """Keep ``image_tag`` rows unique and ordered, dropping empty values."""

    result = []
    seen = set()
    for tag in tags or ():
        if not isinstance(tag, str):
            continue
        value = tag.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def store_annotation(
    repository,
    dataset_root,
    image_path,
    payload,
    *,
    preserve_existing=False,
    source_label_path=None,
    source_label_format="",
    sync_state=True,
):
    """Write one converted payload into the dataset.

    Returns ``(outcome, object_count, reason)`` where ``outcome`` is one of
    :data:`OUTCOME_WRITTEN`, :data:`OUTCOME_SKIPPED` or
    :data:`OUTCOME_FAILED`.

    ``source_label_path``/``source_label_format`` record provenance (fork.90)
    for importers that read one annotation file per image; the source file is
    only read, never moved or rewritten.

    ``sync_state=False`` is for callers that preserve an explicit triage state
    they already wrote (for example an inbox transfer); ordinary uploads keep
    the default so the content change moves ``unlabeled`` to ``labeling``.
    """

    try:
        relative = relative_to_root(image_path, dataset_root)
    except ValueError as exc:
        return OUTCOME_FAILED, 0, str(exc)
    image = repository.find_image(relative)
    if image is None:
        return OUTCOME_SKIPPED, 0, "image is not registered in the dataset"
    try:
        existing = (
            repository.load_annotation(image["id"])
            if preserve_existing
            else None
        )
        annotation = build_annotation(payload, existing)
        repository.save_annotation(
            image["id"],
            annotation,
            editor=annotation.editor or None,
            modified_at=annotation.modified_at or None,
            sync_state=sync_state,
        )
        if source_label_path is not None:
            repository.set_source_label(
                image["id"], source_label_path, source_label_format
            )
    except Exception as exc:  # noqa: BLE001 - reported per file by the caller
        return OUTCOME_FAILED, 0, str(exc)
    return OUTCOME_WRITTEN, len(annotation.shapes), ""


def store_annotations(
    repository,
    dataset_root,
    items,
    *,
    preserve_existing=False,
    sync_state=True,
):
    """Store an iterable of ``(image_path, payload)`` pairs.

    Failures never abort the batch: each image reports its own outcome so the
    operator sees exactly which files were accepted.
    """

    result = AnnotationImportResult()
    for image_path, payload in items or ():
        outcome, count, reason = store_annotation(
            repository,
            dataset_root,
            image_path,
            payload,
            preserve_existing=preserve_existing,
            sync_state=sync_state,
        )
        if outcome == OUTCOME_WRITTEN:
            result.written.append((str(image_path), count))
        elif outcome == OUTCOME_SKIPPED:
            result.skipped.append(str(image_path))
        else:
            result.failed.append((str(image_path), reason))
    return result
