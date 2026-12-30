"""Dataset-level single-select tag groups ("image attributes") (schema v7).

A tag group (attribute) is an ordered list of candidate tag names stored in the
``tag_group`` table of ``xanylabeling.db``.  The *value* of a group on an image is
an ordinary tag in ``image_tag``: nothing is stored in a separate column or JSON
field, so ``tags::`` search, the tag library and exports work unchanged.

Rules (confirmed with the user):
* Single-select for all groups in this release: an image has at most one tag
  from ``options`` after an *active* tag operation (attribute panel, tag chips,
  batch tag dialog).  Setting a value replaces any previous value of the group.
* External imports and dataset merges do NOT silently drop tags: conflicting
  tags are stored as-is and surfaced by the UI as a conflict
  (:func:`group_tag_matches` returns >1 tags).
* Membership is strictly ``tag in group.options``.  Removing an option from a
  group never deletes tags from images; deleting a group never deletes tags
  from images.  Typing a new value in the attribute combo first adds it to
  ``options`` (see :func:`ensure_tag_group_options`) and then selects it.

Qt-free; imports no Qt and no ``views.*`` modules.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Iterable, Sequence

from .errors import DatasetError

GROUPS_TABLE = "tag_group"


class TagGroupError(DatasetError):
    """Raised for invalid or conflicting tag-group definitions."""


@dataclass(frozen=True)
class TagGroup:
    """One single-select tag group definition."""

    id: int
    name: str
    options: tuple[str, ...] = ()
    sort_index: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "options": list(self.options),
            "sort_index": self.sort_index,
        }


def normalize_tag_group_name(value: Any) -> str:
    if not isinstance(value, str):
        raise TagGroupError("tag group name must be a string")
    name = value.strip()
    if not name or "\r" in name or "\n" in name:
        raise TagGroupError("tag group name must be non-empty and single-line")
    return name


def normalize_tag_group_options(values: Iterable[Any] | None) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for item in values or ():
        if not isinstance(item, str):
            continue
        text = item.strip()
        if not text or "\r" in text or "\n" in text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return tuple(result)


def _load_options(raw: Any) -> tuple[str, ...]:
    try:
        data = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return ()
    if not isinstance(data, list):
        return ()
    return normalize_tag_group_options(data)


def has_tag_group_table(repository: Any) -> bool:
    """True when the repository's DB already has the ``tag_group`` table.

    Read-only connections opened on an unmigrated pre-v7 database (or minimal
    test doubles without ``db``) safely report ``False`` and behave as "no
    groups configured" instead of raising.
    """

    db = getattr(repository, "db", None)
    query_one = getattr(db, "query_one", None)
    if not callable(query_one):
        return False
    try:
        row = query_one(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = ?",
            (GROUPS_TABLE,),
        )
    except Exception:  # noqa: BLE001 - never break callers on old DBs
        return False
    return row is not None


def _require_table(repository: Any) -> None:
    if not has_tag_group_table(repository):
        raise TagGroupError(
            "dataset schema does not include tag_group (open the dataset "
            "in a writable window to migrate to schema v7)"
        )


def _dataset_id(repository: Any) -> int:
    return int(getattr(repository, "dataset_id", 1))


def _row_to_group(row: Any) -> TagGroup:
    return TagGroup(
        id=int(row["id"]),
        name=str(row["name"]),
        options=_load_options(row["options_json"]),
        sort_index=int(row["sort_index"] or 0),
    )


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def list_tag_groups(repository: Any) -> list[TagGroup]:
    """Return all groups of the dataset ordered by ``sort_index, id``."""

    if not has_tag_group_table(repository):
        return []
    rows = repository.db.query(
        "SELECT id, name, options_json, sort_index FROM tag_group "
        "WHERE dataset_id = ? ORDER BY sort_index, id",
        (_dataset_id(repository),),
    )
    return [_row_to_group(row) for row in rows]


def get_tag_group(repository: Any, group_id: int) -> TagGroup | None:
    if not has_tag_group_table(repository):
        return None
    row = repository.db.query_one(
        "SELECT id, name, options_json, sort_index FROM tag_group "
        "WHERE id = ? AND dataset_id = ?",
        (int(group_id), _dataset_id(repository)),
    )
    return _row_to_group(row) if row is not None else None


def create_tag_group(
    repository: Any,
    name: str,
    options: Iterable[str] = (),
    *,
    sort_index: int | None = None,
) -> TagGroup:
    """Create a group; raises :class:`TagGroupError` on empty/duplicate name."""

    _require_table(repository)
    clean_name = normalize_tag_group_name(name)
    clean_options = normalize_tag_group_options(options)
    db = repository.db
    dataset_id = _dataset_id(repository)
    if sort_index is None:
        row = db.query_one(
            "SELECT COALESCE(MAX(sort_index), -1) + 1 AS next_index "
            "FROM tag_group WHERE dataset_id = ?",
            (dataset_id,),
        )
        sort_index = int(row["next_index"] if row else 0)
    with db.transaction():
        if db.query_one(
            "SELECT id FROM tag_group WHERE dataset_id = ? AND name = ?",
            (dataset_id, clean_name),
        ) is not None:
            raise TagGroupError(f"tag group already exists: {clean_name}")
        cursor = db.execute(
            "INSERT INTO tag_group "
            "(dataset_id, name, options_json, sort_index) VALUES (?, ?, ?, ?)",
            (
                dataset_id,
                clean_name,
                json.dumps(list(clean_options), ensure_ascii=False),
                int(sort_index),
            ),
        )
        group_id = int(cursor.lastrowid)
    group = get_tag_group(repository, group_id)
    assert group is not None
    return group


def rename_tag_group(repository: Any, group_id: int, new_name: str) -> TagGroup:
    _require_table(repository)
    clean_name = normalize_tag_group_name(new_name)
    db = repository.db
    dataset_id = _dataset_id(repository)
    with db.transaction():
        existing = get_tag_group(repository, group_id)
        if existing is None:
            raise TagGroupError(f"tag group not found: {group_id}")
        clash = db.query_one(
            "SELECT id FROM tag_group "
            "WHERE dataset_id = ? AND name = ? AND id <> ?",
            (dataset_id, clean_name, int(group_id)),
        )
        if clash is not None:
            raise TagGroupError(f"tag group already exists: {clean_name}")
        db.execute(
            "UPDATE tag_group SET name = ?, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE id = ? AND dataset_id = ?",
            (clean_name, int(group_id), dataset_id),
        )
    group = get_tag_group(repository, group_id)
    assert group is not None
    return group


def update_tag_group_options(
    repository: Any, group_id: int, options: Iterable[str]
) -> TagGroup:
    """Replace the group's candidate list (image tags are NOT modified)."""

    _require_table(repository)
    clean_options = normalize_tag_group_options(options)
    db = repository.db
    with db.transaction():
        if get_tag_group(repository, group_id) is None:
            raise TagGroupError(f"tag group not found: {group_id}")
        db.execute(
            "UPDATE tag_group SET options_json = ?, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE id = ? AND dataset_id = ?",
            (
                json.dumps(list(clean_options), ensure_ascii=False),
                int(group_id),
                _dataset_id(repository),
            ),
        )
    group = get_tag_group(repository, group_id)
    assert group is not None
    return group


def ensure_tag_group_options(
    repository: Any, group_id: int, values: Iterable[str]
) -> TagGroup:
    """Append new candidate options to a group, preserving existing order.

    Returns the (possibly unchanged) updated :class:`TagGroup`.  Used when the
    user types a brand-new date in the attribute combo box.
    """

    group = get_tag_group(repository, group_id)
    if group is None:
        raise TagGroupError(f"tag group not found: {group_id}")
    merged = list(group.options)
    existing = set(merged)
    for value in normalize_tag_group_options(values):
        if value not in existing:
            existing.add(value)
            merged.append(value)
    if tuple(merged) == group.options:
        return group
    return update_tag_group_options(repository, group_id, merged)


def delete_tag_group(repository: Any, group_id: int) -> None:
    """Delete a group definition; image tags in ``image_tag`` are kept."""

    _require_table(repository)
    db = repository.db
    with db.transaction():
        db.execute(
            "DELETE FROM tag_group WHERE id = ? AND dataset_id = ?",
            (int(group_id), _dataset_id(repository)),
        )


def move_tag_group(repository: Any, group_id: int, delta: int) -> bool:
    """Move a group up (``delta < 0``) or down (``delta > 0``) by one slot."""

    groups = list_tag_groups(repository)
    ids = [g.id for g in groups]
    if int(group_id) not in ids:
        return False
    index = ids.index(int(group_id))
    target = index + int(delta)
    if not (0 <= target < len(groups)):
        return False
    reordered = list(groups)
    reordered[index], reordered[target] = reordered[target], reordered[index]
    db = repository.db
    with db.transaction():
        for order, group in enumerate(reordered):
            db.execute(
                "UPDATE tag_group SET sort_index = ? WHERE id = ?",
                (order, group.id),
            )
    return True


def reorder_tag_groups(repository: Any, ordered_ids: Sequence[int]) -> None:
    """Persist the complete group ordering given its group-id sequence."""

    groups = list_tag_groups(repository)
    existing_ids = [g.id for g in groups]
    clean_ids = [int(i) for i in ordered_ids]
    if sorted(clean_ids) != sorted(existing_ids):
        raise TagGroupError("ordered_ids must contain every group id exactly once")
    db = repository.db
    with db.transaction():
        for order, gid in enumerate(clean_ids):
            db.execute(
                "UPDATE tag_group SET sort_index = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
                "WHERE id = ? AND dataset_id = ?",
                (order, gid, _dataset_id(repository)),
            )


# ---------------------------------------------------------------------------
# Pure tag-list rules
# ---------------------------------------------------------------------------

def group_tag_matches(tags: Iterable[str], group: TagGroup) -> list[str]:
    """Return tags from ``tags`` that belong to ``group.options`` (in order)."""

    allowed = set(group.options)
    return [str(t) for t in (tags or []) if str(t) in allowed]


def replace_group_value(
    tags: Iterable[str], group: TagGroup, new_value: str | None
) -> list[str]:
    """Set a single group's value in ``tags``, preserving unrelated tags.

    ``new_value=None`` or empty clears the group's value.  All tags belonging
    to ``group.options`` are removed; ``new_value`` is inserted at the position
    of the first removed group tag (or appended when none was present).
    """

    current = list(tags or [])
    allowed = set(group.options)
    value = str(new_value or "").strip()
    insert_at: int | None = None
    kept: list[str] = []
    for tag in current:
        if tag in allowed:
            if insert_at is None:
                insert_at = len(kept)
            continue
        kept.append(tag)
    if not value:
        return kept
    if value not in group.options:
        # Caller should normally call ``ensure_tag_group_options`` first; still
        # honour the requested value without corrupting unrelated tags.
        pass
    if insert_at is None or insert_at >= len(kept):
        kept.append(value)
    else:
        kept.insert(insert_at, value)
    return kept


def enforce_single_select(
    tags: Iterable[str], groups: Sequence[TagGroup] | Iterable[TagGroup]
) -> list[str]:
    """Collapse multiple tags of the same group by keeping the last one.

    Because active batch/chip additions append incoming tags at the end of the
    list, "keep last" keeps the user's newly chosen value and drops the older
    tag(s) of the same group.  Unrelated tags keep their relative order.
    """

    current = list(tags or [])
    result = current
    for group in groups or ():
        matches = group_tag_matches(result, group)
        if len(matches) > 1:
            keep = matches[-1]
            result = replace_group_value(result, group, keep)
    return result


def enforce_group_replacements(
    target_tags: Iterable[str],
    incoming_tags: Iterable[str],
    groups: Sequence[TagGroup] | Iterable[TagGroup],
) -> list[str]:
    """Enforce single-select only for groups touched by ``incoming_tags``.

    For every group that has at least one candidate tag in ``incoming_tags``,
    remove all previous tags of that group and set the value to the last such
    incoming tag.  Groups not mentioned by ``incoming_tags`` are left completely
    untouched (so pre-existing import conflicts never get silently destroyed
    when the user edits an unrelated tag).

    ``enforce_single_select`` is retained for callers that explicitly want a
    full-list normalisation of all groups.
    """

    result = list(target_tags or [])
    for group in groups or ():
        hits = [str(t) for t in (incoming_tags or ()) if str(t) in group.options]
        if not hits:
            continue
        result = replace_group_value(result, group, hits[-1])
    return result


def enforce_single_select_for_repo(
    repository: Any, tags: Iterable[str]
) -> list[str]:
    """Repository-aware wrapper for active tag writes."""

    groups = list_tag_groups(repository)
    if not groups:
        return list(tags or [])
    return enforce_single_select(tags, groups)


# ---------------------------------------------------------------------------
# Read helpers for attribute panel and missing/conflict filtering
# ---------------------------------------------------------------------------

def evaluate_image_group_status(
    tags: Iterable[str], groups: Sequence[TagGroup] | Iterable[TagGroup]
) -> dict[int, dict[str, Any]]:
    """Summarise group states for one image's tag list.

    Returns a mapping ``group_id -> {"state": "empty"|"single"|"conflict",
    "tags": [...], "value": str|None}`` (``value`` is the tag when ``single``,
    ``None`` otherwise).  ``empty`` also covers the case where the image has no
    tag from ``options`` even if it carries unrelated tags.
    """

    current = list(tags or [])
    summary: dict[int, dict[str, Any]] = {}
    for group in groups or ():
        matches = group_tag_matches(current, group)
        if not matches:
            summary[group.id] = {
                "state": "empty",
                "tags": [],
                "value": None,
            }
        elif len(matches) == 1:
            summary[group.id] = {
                "state": "single",
                "tags": matches,
                "value": matches[0],
            }
        else:
            summary[group.id] = {
                "state": "conflict",
                "tags": matches,
                "value": None,
            }
    return summary


def filter_image_ids_by_group_issue(
    repository: Any,
    group_id: int,
    issue: str,
    *,
    summaries: Sequence[dict[str, Any]] | None = None,
) -> list[int]:
    """Return active image ids that have a missing or conflicting group value.

    ``issue`` is ``"missing"`` (zero group tags) or ``"conflict"`` (>1 group
    tags).  Uses SQL ``LIKE``-free exact membership checks against the group's
    ``options_json`` so names with wildcards or special characters match
    literally.  ``summaries`` may pass preloaded rows carrying ``id`` and
    ``tags`` (``str`` char(31)-joined or list) to avoid per-image queries.
    """

    group = get_tag_group(repository, group_id)
    if group is None:
        return []
    if issue not in ("missing", "conflict"):
        raise ValueError(f"unsupported group issue: {issue!r}")

    def _matches(tags_list: list[str]) -> bool:
        count = len(group_tag_matches(tags_list, group))
        if issue == "missing":
            return count == 0
        return count > 1

    def _as_list(value: Any) -> list[str]:
        if isinstance(value, (list, tuple)):
            return [str(v) for v in value]
        if isinstance(value, str):
            return [v for v in value.split("\x1f") if v]
        return []

    if summaries is not None:
        return [
            int(row["id"])
            for row in summaries
            if _matches(_as_list(row.get("tags")))
        ]

    options = list(group.options)
    if not options:
        if issue == "conflict":
            return []
        rows = repository.db.query(
            "SELECT id FROM image_file WHERE dataset_id = ? AND is_deleted = 0 "
            "ORDER BY rel_path COLLATE NOCASE",
            (_dataset_id(repository),),
        )
        return [int(row["id"]) for row in rows]

    placeholders = ", ".join("?" for _ in options)
    agg = (
        f"(SELECT image_id, COUNT(*) AS group_tag_count "
        f"FROM image_tag WHERE tag IN ({placeholders}) GROUP BY image_id) t"
    )
    cmp_op = "= 0" if issue == "missing" else "> 1"
    if issue == "missing":
        sql = (
            f"SELECT f.id FROM image_file f LEFT JOIN {agg} "
            f"ON t.image_id = f.id "
            f"WHERE f.dataset_id = ? AND f.is_deleted = 0 "
            f"AND COALESCE(t.group_tag_count, 0) = 0 "
            f"ORDER BY f.rel_path COLLATE NOCASE"
        )
        params: tuple[Any, ...] = (*options, _dataset_id(repository))
    else:
        sql = (
            f"SELECT f.id FROM image_file f INNER JOIN {agg} "
            f"ON t.image_id = f.id "
            f"WHERE f.dataset_id = ? AND f.is_deleted = 0 "
            f"AND t.group_tag_count > 1 "
            f"ORDER BY f.rel_path COLLATE NOCASE"
        )
        params = (*options, _dataset_id(repository))
    return [int(row["id"]) for row in repository.db.query(sql, params)]


def set_group_value_for_images(
    repository: Any,
    group_id: int,
    new_value: str | None,
    image_ids: Iterable[int],
    *,
    editor: str | None = None,
    modified_at: str | None = None,
) -> dict[str, list[int]]:
    """Batch-set one group's value on ``image_ids`` (DB-only, no Qt).

    Non-conflicting group options are replaced per image via
    :func:`replace_group_value`; all other tags on each image are preserved.
    Returns ``{"updated": [...], "unchanged": [...], "failed": [...]}`` of
    image ids.
    """

    group = get_tag_group(repository, group_id)
    if group is None:
        raise TagGroupError(f"tag group not found: {group_id}")
    value = str(new_value or "").strip()
    if value:
        group = ensure_tag_group_options(repository, group.id, [value])

    outcome: dict[str, list[int]] = {
        "updated": [],
        "unchanged": [],
        "failed": [],
    }
    from .codec import ImageAnnotation  # noqa: F401 (type reference only)
    from dataclasses import replace

    for image_id in image_ids:
        try:
            iid = int(image_id)
            image = repository.get_image(iid)
            if image is None or int(image.get("is_deleted") or 0):
                outcome["failed"].append(image_id)
                continue
            current = repository.load_annotation(iid)
            target_tags = replace_group_value(current.tags, group, value)
            if list(current.tags) == target_tags:
                outcome["unchanged"].append(image_id)
                continue
            updated = replace(current, tags=target_tags)
            repository.save_annotation(
                iid,
                updated,
                editor=editor or None,
                modified_at=modified_at or None,
            )
            outcome["updated"].append(image_id)
        except Exception:  # noqa: BLE001 - reported per image
            outcome["failed"].append(image_id)
    return outcome
