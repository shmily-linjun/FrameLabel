"""Apply a batch tag operation to several images (fork.32/fork.37).

The file-list context menu lets the user tag a batch of images.  This module
owns the merge rules and the single write path:

* tags go through :class:`DatasetRepository`, so they land in ``image_tag``
  and the image row is stamped with the operator.

T29 Batch 3a removed the JSON sidecar write path: without a dataset
repository every image is reported as failed and nothing is written.

It is Qt-free on purpose so the merge and write rules can be tested without a
window.
"""

from dataclasses import dataclass, field
import os
import os.path as osp

from anylabeling.services.dataset.tag_groups import (
    enforce_group_replacements,
    list_tag_groups,
)

from .image_tags import normalize_image_tags

MODE_ADD = "add"
MODE_REPLACE = "replace"
MODE_DELETE_ALL = "delete_all"


@dataclass
class BatchTagsResult:
    """Per-image outcome of :func:`apply_image_tags`."""

    #: Paths whose tags changed and were written.
    updated: list = field(default_factory=list)
    #: Paths that already had exactly the target tags.
    unchanged: list = field(default_factory=list)
    #: Paths that could not be read or written.
    failed: list = field(default_factory=list)
    #: Final tags per written/unchanged path, used to refresh the open image.
    tags_by_path: dict = field(default_factory=dict)

    @property
    def changed(self) -> int:
        return len(self.updated)


def merge_image_tags(existing, tags, mode=MODE_ADD, old_tags=(), tag_groups=()):
    """Return the tag list an image should end up with.

    ``mode`` is one of:

    * ``add`` -- append ``tags`` without duplicates;
    * ``replace`` -- remove every tag in ``old_tags`` and append ``tags``;
      images that do not carry any of ``old_tags`` stay unchanged;
    * ``delete_all`` -- return an empty list.

    Input order is preserved.  The ``replace`` mode deliberately does not add
    ``tags`` to images that never had the old tag: a batch replace must not
    turn into a batch add.  When ``tag_groups`` is supplied, adding/replacing
    with tags that belong to a single-select group replaces that group's
    previous value on images the operation applies to.
    """

    current = normalize_image_tags(
        list(existing) if isinstance(existing, (list, tuple)) else []
    )
    incoming = normalize_image_tags(
        list(tags) if isinstance(tags, (list, tuple)) else []
    )
    if mode == MODE_DELETE_ALL:
        return []
    if mode == MODE_REPLACE:
        replacements = normalize_image_tags(
            list(old_tags) if isinstance(old_tags, (list, tuple)) else []
        )
        if not replacements or not any(
            tag in current for tag in replacements
        ):
            return current
        if set(incoming) == set(replacements):
            target = list(current)
        else:
            keep = set(incoming)
            target = [
                tag
                for tag in current
                if tag not in replacements or tag in keep
            ]
    else:
        target = list(current)
    for tag in incoming:
        if tag not in target:
            target.append(tag)
    if tag_groups:
        target = enforce_group_replacements(target, incoming, tag_groups)
    return target


def apply_image_tags(
    paths,
    tags,
    *,
    mode=MODE_ADD,
    old_tags=(),
    repository=None,
    dataset_root=None,
    author=None,
    modified_at=None,
):
    """Apply a batch tag operation to every image in ``paths``.

    Tags are stored in the dataset database only (T29 Batch 3a): ``repository``
    and ``dataset_root`` are required.  Without a repository every path is
    reported as failed and no JSON sidecar is written.  Unchanged images are
    not rewritten and therefore not re-stamped.
    """
    result = BatchTagsResult()
    image_paths = [str(path) for path in (paths or ())]
    if repository is None:
        result.failed.extend(image_paths)
        return result
    try:
        tag_groups = list_tag_groups(repository)
    except Exception:  # noqa: BLE001 - minimal test doubles / old schemas
        tag_groups = []
    for image_path in image_paths:
        outcome, target = _write_database(
            repository,
            image_path,
            tags,
            mode,
            old_tags,
            dataset_root=dataset_root,
            author=author,
            modified_at=modified_at,
            tag_groups=tag_groups,
        )
        if outcome == "updated":
            result.updated.append(image_path)
        elif outcome == "unchanged":
            result.unchanged.append(image_path)
        else:
            result.failed.append(image_path)
            continue
        result.tags_by_path[image_path] = target
    return result


def _write_database(
    repository,
    path,
    tags,
    mode,
    old_tags,
    *,
    dataset_root,
    author,
    modified_at,
    tag_groups=(),
):
    image = _find_image(repository, path, dataset_root)
    if image is None:
        return "failed", []
    try:
        annotation = repository.load_annotation(image["id"])
        current = normalize_image_tags(list(annotation.tags or []))
        target = merge_image_tags(current, tags, mode, old_tags, tag_groups)
        if target == current:
            return "unchanged", target
        annotation.tags = target
        repository.save_annotation(
            image["id"],
            annotation,
            editor=author or None,
            modified_at=modified_at or None,
        )
    except Exception:  # noqa: BLE001 - reported per file by the caller
        return "failed", []
    return "updated", target


def _find_image(repository, path, dataset_root):
    if not dataset_root:
        return None
    relative = osp.relpath(path, dataset_root).replace(os.sep, "/")
    return repository.find_image(relative)
