"""Image-level triage state machine, audit trail and 30-day reminders (T32).

This module is Qt-free.  It owns the five image states
(``unlabeled/labeling/review/finalized/rejected``), the explicit review
actions, the append-only ``image_state_audit`` trail and the "unresolved for
N days" reminder queries.

Design rules (T32):

* The triage state lives on ``image_file.state``.  Object-level
  ``review_status`` is untouched; there is no ``checked`` column and legacy
  JSON ``checked`` flags are ignored.
* Content saves (``repository.save_annotation``) call
  :func:`apply_content_change` inside the same transaction.  Only real content
  changes move the state: edits to ``extra`` / ``split`` / author /
  ``modified_at`` never reset review/finalized.
* Explicit actions are batch-atomic: every image is validated before any row
  is written; an invalid action or transition raises
  :class:`TriageTransitionError` and changes nothing.
* ``image_state_audit`` is append-only and has no foreign key to
  ``image_file``: purging an image keeps its trail.  ``rel_path`` snapshots
  the path at event time.
* 30-day reminders are based on the triage state and timestamps only:
  ``last_activity_at = max(state_since, modified_at)``.  Finalized and
  rejected images are not reminders (rejected is a triage decision).
"""

from __future__ import annotations

import hashlib
import json
import os.path as osp
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .codec import KNOWN_SHAPE_KEYS
from .connection import DatasetDatabase
from .errors import DatasetNotFoundError
from .inbox import inbox_db_path, inbox_root

STATES = ("unlabeled", "labeling", "review", "finalized", "rejected")
UNRESOLVED_STATES = ("unlabeled", "labeling", "review")

#: Legal explicit actions and the transitions they perform.
_ACTION_TRANSITIONS: dict[str, dict[str, str]] = {
    "submit": {"labeling": "review", "rejected": "review"},
    "approve": {"review": "finalized"},
    "reject": {"review": "rejected"},
    "reopen": {
        "review": "labeling",
        "finalized": "labeling",
        "rejected": "labeling",
    },
}
_ALLOWED_ACTIONS: dict[str, tuple[str, ...]] = {
    "unlabeled": (),
    "labeling": ("submit",),
    "review": ("approve", "reject", "reopen"),
    "finalized": ("reopen",),
    "rejected": ("submit", "reopen"),
}

#: Audit columns are validated with the same vocabulary.
_AUDIT_STATES = ("",) + STATES


class TriageError(Exception):
    """Raised when the triage state/audit cannot be read or written."""


class TriageTransitionError(TriageError):
    """Raised when an explicit triage action is invalid or not allowed."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _field(value: Any, name: str, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _annotation_fields(annotation: Any) -> dict[str, Any]:
    return {
        "shapes": _field(annotation, "shapes", []) or [],
        "flags": _field(annotation, "flags", {}) or {},
        "tags": _field(annotation, "tags", []) or [],
        "description": _field(annotation, "description", "") or "",
        "relations": _field(annotation, "relations", []) or [],
    }


def _normalize(value: Any) -> Any:
    """Make arbitrary JSON-ish values stable for canonical hashing."""

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, Mapping):
        return {
            str(key): _normalize(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_normalize(item) for item in value), key=repr)
    item_method = getattr(value, "item", None)
    if callable(item_method):
        try:
            return _normalize(item_method())
        except Exception:  # noqa: BLE001 - fall back to text
            pass
    return str(value)


def _canonical_points(shape_type: str, points: Any) -> Any:
    if not isinstance(points, (list, tuple)) or not points:
        return _normalize(points)
    normalized: list[list[float]] = []
    try:
        for point in points:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                return _normalize(points)
            normalized.append([float(point[0]), float(point[1])])
    except (TypeError, ValueError):
        return _normalize(points)
    if shape_type == "rectangle" and len(normalized) == 2:
        # Mirrors codec's legacy diagonal-rectangle normalization.
        (x1, y1), (x2, y2) = normalized
        xmin, xmax = sorted((x1, x2))
        ymin, ymax = sorted((y1, y2))
        return [[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]]
    return normalized


def _canonical_shape(shape: Any) -> Any:
    """Project a shape onto the form ``repository.load_annotation`` returns.

    ``save_annotation`` normalizes shapes into rows and ``load_annotation``
    rebuilds dictionaries with default keys.  Hashing the raw payload would
    therefore report a change when the same content is saved a second time in
    its short form; comparing the stored representation avoids false resets.
    """

    if not isinstance(shape, Mapping):
        return _normalize(shape)
    shape_type = shape.get("shape_type") or "polygon"
    if not isinstance(shape_type, str):
        shape_type = "polygon"
    score = shape.get("score")
    if score is not None:
        try:
            score = float(score)
        except (TypeError, ValueError):
            score = _normalize(score)
    group_id = shape.get("group_id")
    if group_id is not None and (
        isinstance(group_id, bool) or not isinstance(group_id, int)
    ):
        group_id = _normalize(group_id)
    direction = shape.get("direction")
    if shape_type != "rotation":
        direction = None
    elif direction is not None:
        try:
            direction = float(direction)
        except (TypeError, ValueError):
            direction = _normalize(direction)
    review_status = shape.get("review_status", "pending")
    if review_status not in ("pending", "missed", "false_positive"):
        review_status = "pending"

    canonical: dict[str, Any] = {
        "label": str(shape.get("label") or "").strip(),
        "score": score,
        "points": _canonical_points(shape_type, shape.get("points")),
        "group_id": group_id,
        "difficult": bool(shape.get("difficult")),
        "shape_type": shape_type,
        "flags": _normalize(shape.get("flags") or {}),
        "attributes": _normalize(shape.get("attributes") or {}),
        "kie_linking": _normalize(shape.get("kie_linking") or []),
        "description": str(shape.get("description") or ""),
        "review_status": review_status,
        "shape_id": (
            shape.get("shape_id")
            if isinstance(shape.get("shape_id"), str)
            else None
        ),
    }
    if direction is not None:
        canonical["direction"] = direction
    source = shape.get("source")
    if isinstance(source, str) and source and source != "manual":
        canonical["source"] = source
    source_model = shape.get("source_model")
    if isinstance(source_model, str) and source_model:
        canonical["source_model"] = source_model
    holes = []
    raw_holes = shape.get("holes") or []
    if isinstance(raw_holes, (list, tuple)):
        for ring in raw_holes:
            ring_points = _canonical_points("polygon", ring)
            if isinstance(ring_points, list) and ring_points:
                holes.append(ring_points)
    if holes:
        canonical["holes"] = holes
    # Unknown shape keys are persisted through ``extra_json`` by the codec;
    # known keys without a column (e.g. ``locked``) are dropped on save.
    for key, value in shape.items():
        if isinstance(key, str) and key not in KNOWN_SHAPE_KEYS:
            canonical[key] = _normalize(value)
    return canonical


def _canonical_relations(
    relations: Any, shape_ids: set[str]
) -> list[dict[str, Any]]:
    """Project relations onto the rows ``save_annotation`` actually stores."""

    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for relation in relations or ():
        if not isinstance(relation, Mapping):
            continue
        subject = relation.get("subject_id")
        target = relation.get("object_id")
        label = relation.get("label")
        if not isinstance(subject, str) or not isinstance(target, str):
            continue
        if subject == target or subject not in shape_ids or target not in shape_ids:
            continue
        if not isinstance(label, str) or not label:
            continue
        key = (subject, target, label)
        if key in seen:
            continue
        seen.add(key)
        score = relation.get("score")
        if score is not None:
            try:
                score = float(score)
            except (TypeError, ValueError):
                score = _normalize(score)
        result.append(
            {
                "subject_id": subject,
                "object_id": target,
                "label": label,
                "score": score,
            }
        )
    return result


# ---------------------------------------------------------------------------
# content helpers
# ---------------------------------------------------------------------------
def has_annotation_content(
    shapes=None,
    flags=None,
    tags=None,
    description="",
    relations=None,
) -> bool:
    """Return True when an annotation carries any reviewable content.

    Content means: at least one shape, a non-empty flags object, at least one
    tag, a non-empty description or at least one relation.  ``extra`` and
    ``split`` are deliberately not content.
    """

    return bool(
        shapes or flags or tags or description or relations
    )


def content_signature(
    shapes=None,
    flags=None,
    tags=None,
    description="",
    relations=None,
) -> str:
    """Return a stable SHA-256 over the stored annotation content.

    Includes shapes, flags, tags, description and relations; excludes
    ``extra``, ``split``, author/editor and ``modified_at``.  Shapes/relations
    are canonicalized to their stored form so re-saving the same content in a
    different in-memory representation does not count as a change.
    """

    canonical_shapes = [_canonical_shape(shape) for shape in (shapes or ())]
    shape_ids = {
        shape.get("shape_id")
        for shape in canonical_shapes
        if isinstance(shape, Mapping)
        and isinstance(shape.get("shape_id"), str)
    }
    payload = {
        "shapes": canonical_shapes,
        "flags": _normalize(flags if flags is not None else {}),
        "tags": _normalize(list(tags or ())),
        "description": str(description) if description is not None else "",
        "relations": _canonical_relations(relations, shape_ids),
    }
    raw = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# state machine
# ---------------------------------------------------------------------------
def allowed_actions(state: str) -> tuple[str, ...]:
    """Return the explicit actions allowed in ``state``."""

    if state not in _ALLOWED_ACTIONS:
        raise TriageError(f"invalid image state: {state!r}")
    return _ALLOWED_ACTIONS[state]


def target_state_for_action(state: str, action: str) -> str | None:
    """Return the state reached by ``action`` or ``None`` when not allowed."""

    return _ACTION_TRANSITIONS.get(action, {}).get(state)


def _validate_state(state: Any, *, label: str = "state") -> str:
    if state not in STATES:
        raise TriageError(f"invalid {label}: {state!r}")
    return state


def _normalize_editor(editor: Any) -> str:
    value = str(editor).strip() if editor is not None else ""
    return value or "none"


def _normalize_reason(reason: Any, default: str) -> str:
    value = str(reason).strip() if reason is not None else ""
    return value or default


def _normalize_source(source: Any, default: str = "ui") -> str:
    value = str(source).strip() if source is not None else ""
    return value or default


# ---------------------------------------------------------------------------
# timestamps
# ---------------------------------------------------------------------------
def _utc_datetime(value: datetime | str | None = None) -> datetime:
    """Normalize ``None``/``datetime``/ISO text to an aware UTC datetime."""

    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise TriageError("timestamp must not be empty")
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as error:
            raise TriageError(f"invalid timestamp: {value!r}") from error
    else:
        raise TriageError(f"invalid timestamp: {value!r}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_utc(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
        + "Z"
    )


def _format_now(now: datetime | str | None = None) -> str:
    return _format_utc(_utc_datetime(now))


def _parse_timestamp(value: Any) -> datetime | None:
    """Parse a stored timestamp tolerantly; return None when unusable."""

    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# schema/audit helpers
# ---------------------------------------------------------------------------
def _has_state_column(repository) -> bool:
    supported = getattr(repository, "_has_image_state", None)
    if supported is None:
        supported = repository.db.has_column("image_file", "state")
    return bool(supported)


def _require_state_support(repository) -> None:
    if not _has_state_column(repository):
        raise TriageError(
            "image state is unavailable: this dataset database has no "
            "image_file.state column (schema v4 or older); open it "
            "read-write to migrate to schema v5"
        )


def append_audit(
    connection,
    *,
    image_id: int,
    to_state: str,
    from_state: str = "",
    rel_path: str = "",
    editor: str = "",
    reason: str = "",
    source: str = "",
    created_at: str | None = None,
) -> dict[str, Any]:
    """Insert one append-only audit row and return it as a dictionary.

    This is the low-level writer shared by the repository, merge and inbox
    transfer code; callers pass ``from_state=''`` for the initial state of a
    new image.  There is intentionally no update/delete counterpart.
    """

    _validate_state(to_state, label="to_state")
    if from_state not in _AUDIT_STATES:
        raise TriageError(f"invalid from_state: {from_state!r}")
    at = created_at or _format_now()
    connection.execute(
        "INSERT INTO image_state_audit "
        "(image_id, rel_path, from_state, to_state, editor, reason, source, "
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            int(image_id),
            str(rel_path or ""),
            str(from_state or ""),
            to_state,
            str(editor or ""),
            str(reason or ""),
            str(source or ""),
            at,
        ),
    )
    return {
        "image_id": int(image_id),
        "rel_path": str(rel_path or ""),
        "from_state": str(from_state or ""),
        "to_state": to_state,
        "editor": str(editor or ""),
        "reason": str(reason or ""),
        "source": str(source or ""),
        "created_at": at,
    }


_AUDIT_COLUMNS = (
    "id, image_id, rel_path, from_state, to_state, editor, reason, source, "
    "created_at"
)


def get_state(repository, image_id: int) -> str:
    """Return the stored triage state of one image (including trashed rows)."""

    _require_state_support(repository)
    row = repository.db.query_one(
        "SELECT state FROM image_file WHERE id = ? AND dataset_id = ?",
        (int(image_id), repository.dataset_id),
    )
    if row is None:
        raise TriageError(f"image not found: {image_id}")
    return _validate_state(row["state"])


def audit_history(
    repository, image_id: int, limit: int | None = None
) -> list[dict[str, Any]]:
    """Return the append-only audit trail of one image, oldest first.

    ``limit`` keeps the most recent ``limit`` rows (still oldest first).
    Rows are kept after the image row is purged, so the trail may remain
    readable for an image that no longer exists.
    """

    _require_state_support(repository)
    if limit is not None:
        try:
            count = int(limit)
        except (TypeError, ValueError) as error:
            raise TriageError(f"invalid audit limit: {limit!r}") from error
        if count < 0:
            raise TriageError(f"invalid audit limit: {limit!r}")
        if count == 0:
            return []
        rows = repository.db.query(
            f"SELECT {_AUDIT_COLUMNS} FROM image_state_audit "
            "WHERE image_id = ? ORDER BY id DESC LIMIT ?",
            (int(image_id), count),
        )
        rows = list(reversed(rows))
    else:
        rows = repository.db.query(
            f"SELECT {_AUDIT_COLUMNS} FROM image_state_audit "
            "WHERE image_id = ? ORDER BY id",
            (int(image_id),),
        )
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# automatic state on content save
# ---------------------------------------------------------------------------
def apply_content_change(
    repository,
    image_id: int,
    previous,
    current,
    *,
    editor: str = "",
    now: str | None = None,
) -> dict[str, Any] | None:
    """Move ``image_file.state`` after a content save, if the content changed.

    Must be called inside the caller's write transaction (``save_annotation``
    does this).  Returns the transition dictionary when the state changed,
    otherwise ``None``.  An unchanged content signature never touches state or
    the audit table; a changed signature moves to ``labeling`` when the new
    content is non-empty and to ``unlabeled`` when it was cleared.  A move to
    the current state writes nothing.
    """

    _require_state_support(repository)
    previous_fields = _annotation_fields(previous)
    current_fields = _annotation_fields(current)
    if content_signature(**previous_fields) == content_signature(
        **current_fields
    ):
        return None
    target = (
        "labeling"
        if has_annotation_content(**current_fields)
        else "unlabeled"
    )
    image = repository.get_image(image_id)
    if image is None:
        raise TriageError(f"image not found: {image_id}")
    state = _validate_state(image.get("state"))
    if target == state:
        return None
    created_at = _format_now(now)
    editor_value = _normalize_editor(editor)
    repository.db.execute(
        "UPDATE image_file SET state = ? WHERE id = ? AND dataset_id = ?",
        (target, int(image_id), repository.dataset_id),
    )
    entry = append_audit(
        repository.db.connection,
        image_id=int(image_id),
        from_state=state,
        to_state=target,
        rel_path=str(image.get("rel_path") or ""),
        editor=editor_value,
        reason="content_saved",
        source="save_annotation",
        created_at=created_at,
    )
    return {
        "image_id": int(image_id),
        "from_state": state,
        "to_state": target,
        "state": target,
        "rel_path": str(image.get("rel_path") or ""),
        "changed": True,
        "editor": editor_value,
        "reason": "content_saved",
        "source": "save_annotation",
        "created_at": entry["created_at"],
    }


# ---------------------------------------------------------------------------
# explicit review actions
# ---------------------------------------------------------------------------
def transition_images(
    repository,
    image_ids: Iterable[int],
    action: str,
    *,
    editor: str = "",
    reason: str = "",
    source: str = "ui",
    now: str | None = None,
) -> list[dict[str, Any]]:
    """Apply one explicit action to several images, atomically.

    All ids are validated before any write: an invalid action, a missing
    image, a trashed image or a transition that is not allowed in its current
    state raises :class:`TriageTransitionError` and leaves every row and the
    audit trail untouched.  Duplicate ids are collapsed (first occurrence
    order wins).  Returns one entry per changed image.
    """

    if action not in _ACTION_TRANSITIONS:
        raise TriageTransitionError(f"unsupported triage action: {action!r}")
    _require_state_support(repository)

    raw_ids = image_ids if image_ids is not None else ()
    if isinstance(raw_ids, (int, str)):
        raw_ids = (raw_ids,)
    try:
        iterator = iter(raw_ids)
    except TypeError as error:
        raise TriageTransitionError(
            f"image_ids must be an iterable of ids: {image_ids!r}"
        ) from error

    ids: list[int] = []
    for raw in iterator:
        try:
            image_id = int(raw)
        except (TypeError, ValueError) as error:
            raise TriageTransitionError(
                f"invalid image id: {raw!r}"
            ) from error
        if image_id not in ids:
            ids.append(image_id)
    if not ids:
        return []

    editor_value = _normalize_editor(editor)
    reason_value = _normalize_reason(reason, action)
    source_value = _normalize_source(source)
    created_at = _format_now(now)
    results: list[dict[str, Any]] = []

    with repository.db.transaction():
        planned: list[tuple[dict[str, Any], str, str]] = []
        for image_id in ids:
            image = repository.get_image(image_id)
            if image is None:
                raise TriageTransitionError(f"image not found: {image_id}")
            state = _validate_state(image.get("state"))
            target = target_state_for_action(state, action)
            if target is None:
                raise TriageTransitionError(
                    f"cannot {action} image {image_id} in state {state!r}"
                )
            planned.append((image, state, target))

        for image, state, target in planned:
            repository.db.execute(
                "UPDATE image_file SET state = ? "
                "WHERE id = ? AND dataset_id = ?",
                (target, int(image["id"]), repository.dataset_id),
            )
            append_audit(
                repository.db.connection,
                image_id=int(image["id"]),
                from_state=state,
                to_state=target,
                rel_path=str(image.get("rel_path") or ""),
                editor=editor_value,
                reason=reason_value,
                source=source_value,
                created_at=created_at,
            )
            results.append(
                {
                    "image_id": int(image["id"]),
                    "from_state": state,
                    "to_state": target,
                    "changed": True,
                }
            )
    return results


def set_images_state(
    repository,
    image_ids: Iterable[int],
    target_state: str,
    *,
    action: str = "",
    editor: str = "",
    reason: str = "",
    source: str = "ui",
    now: str | None = None,
) -> list[dict[str, Any]]:
    """Directly set the review state of several images (fork.128 UI).

    The review radios and the Triage menu select a result state directly:
    ``approve``/``reject``/``submit``/``reopen`` map to
    ``finalized``/``rejected``/``review``/``labeling`` and may be chosen from
    **any** current state (including ``unlabeled``).  This helper writes the
    target state and one audit row per changed image; images already in the
    target state are left untouched (no audit row) and omitted from the
    result.  All ids are validated before any write and the batch is atomic.

    ``transition_images`` remains the strict workflow API (submit before
    approve, etc.); only the UI uses this direct selection.
    """

    target_state = _validate_state(target_state, label="target_state")
    if action and action not in _ACTION_TRANSITIONS:
        raise TriageTransitionError(f"unsupported triage action: {action!r}")
    _require_state_support(repository)

    raw_ids = image_ids if image_ids is not None else ()
    if isinstance(raw_ids, (int, str)):
        raw_ids = (raw_ids,)
    try:
        iterator = iter(raw_ids)
    except TypeError as error:
        raise TriageTransitionError(
            f"image_ids must be an iterable of ids: {image_ids!r}"
        ) from error

    ids: list[int] = []
    for raw in iterator:
        try:
            image_id = int(raw)
        except (TypeError, ValueError) as error:
            raise TriageTransitionError(
                f"invalid image id: {raw!r}"
            ) from error
        if image_id not in ids:
            ids.append(image_id)
    if not ids:
        return []

    editor_value = _normalize_editor(editor)
    reason_value = _normalize_reason(reason, action or target_state)
    source_value = _normalize_source(source)
    created_at = _format_now(now)
    results: list[dict[str, Any]] = []

    with repository.db.transaction():
        planned: list[tuple[dict[str, Any], str]] = []
        for image_id in ids:
            image = repository.get_image(image_id)
            if image is None:
                raise TriageTransitionError(f"image not found: {image_id}")
            state = _validate_state(image.get("state"))
            if state == target_state:
                continue
            planned.append((image, state))

        for image, state in planned:
            repository.db.execute(
                "UPDATE image_file SET state = ? "
                "WHERE id = ? AND dataset_id = ?",
                (target_state, int(image["id"]), repository.dataset_id),
            )
            append_audit(
                repository.db.connection,
                image_id=int(image["id"]),
                from_state=state,
                to_state=target_state,
                rel_path=str(image.get("rel_path") or ""),
                editor=editor_value,
                reason=reason_value,
                source=source_value,
                created_at=created_at,
            )
            results.append(
                {
                    "image_id": int(image["id"]),
                    "from_state": state,
                    "to_state": target_state,
                    "changed": True,
                }
            )
    return results


# ---------------------------------------------------------------------------
# 30-day unresolved reminders
# ---------------------------------------------------------------------------
def _normalize_days(days: Any) -> int | float:
    if isinstance(days, bool):
        raise TriageError(f"invalid reminder days: {days!r}")
    try:
        value = float(days)
    except (TypeError, ValueError) as error:
        raise TriageError(f"invalid reminder days: {days!r}") from error
    if value != value or value < 0 or value == float("inf"):
        raise TriageError(f"invalid reminder days: {days!r}")
    return int(value) if isinstance(days, int) else value


def _state_since(
    repository, image_id: int, state: str, imported_at: Any
) -> tuple[str, datetime]:
    """Return ``(state_since_text, aware_datetime)`` for the current state."""

    rows = repository.db.query(
        "SELECT created_at FROM image_state_audit "
        "WHERE image_id = ? AND to_state = ? ORDER BY id DESC",
        (image_id, state),
    )
    for row in rows:
        parsed = _parse_timestamp(row["created_at"])
        if parsed is not None:
            return str(row["created_at"]), parsed
    imported_text = str(imported_at or "")
    imported_dt = _parse_timestamp(imported_text)
    if imported_dt is None:
        # Corrupt/empty imported_at: do not invent a reminder date; treat the
        # row as "since now" so it never raises and never alarms wrongly.
        imported_dt = _utc_datetime(None)
    return imported_text, imported_dt


def _last_activity(
    state_since: str, state_dt: datetime, modified_at: Any
) -> tuple[str, datetime]:
    """Return the later of the state timestamp and ``modified_at``."""

    modified_text = str(modified_at or "")
    modified_dt = _parse_timestamp(modified_text)
    if modified_dt is not None and modified_dt > state_dt:
        return modified_text, modified_dt
    return state_since, state_dt


def unresolved_reminders(
    repository, *, days: int = 30, now: datetime | str | None = None
) -> list[dict[str, Any]]:
    """Return active images unresolved for at least ``days`` days.

    Only ``UNRESOLVED_STATES`` (unlabeled/labeling/review) are considered;
    finalized and rejected images never remind.  ``state_since`` is the
    latest audit row that entered the current state (falling back to
    ``imported_at``); ``modified_at`` can only make the image more recent.
    Results are ordered oldest first (largest ``days`` first).
    """

    days_value = _normalize_days(days)
    now_dt = _utc_datetime(now)
    _require_state_support(repository)
    placeholders = ", ".join("?" for _ in UNRESOLVED_STATES)
    rows = repository.db.query(
        "SELECT id, rel_path, file_name, state, imported_at, modified_at "
        "FROM image_file "
        "WHERE dataset_id = ? AND is_deleted = 0 "
        f"AND state IN ({placeholders}) ORDER BY id",
        (repository.dataset_id, *UNRESOLVED_STATES),
    )
    reminders: list[dict[str, Any]] = []
    for row in rows:
        state = row["state"]
        if state not in UNRESOLVED_STATES:
            continue
        image_id = int(row["id"])
        state_since, state_dt = _state_since(
            repository, image_id, state, row["imported_at"]
        )
        last_text, last_dt = _last_activity(
            state_since, state_dt, row["modified_at"]
        )
        elapsed = (now_dt - last_dt).total_seconds() / 86400.0
        if elapsed < days_value:
            continue
        reminders.append(
            {
                "image_id": image_id,
                "rel_path": str(row["rel_path"] or ""),
                "file_name": str(row["file_name"] or ""),
                "state": state,
                "state_since": state_since,
                "last_activity_at": last_text,
                "days": elapsed,
                "days_unresolved": elapsed,
            }
        )
    reminders.sort(key=lambda item: (-item["days"], item["image_id"]))
    return reminders


def reminder_summary(
    repository, *, days: int = 30, now: datetime | str | None = None
) -> dict[str, Any]:
    """Return the reminder list plus counters for the startup dialog."""

    normalized_days = _normalize_days(days)
    reminders = unresolved_reminders(
        repository, days=normalized_days, now=now
    )
    counts: dict[str, int] = {}
    for item in reminders:
        state = item["state"]
        counts[state] = counts.get(state, 0) + 1
    by_state = {
        state: counts[state]
        for state in UNRESOLVED_STATES
        if counts.get(state)
    }
    return {
        "days": normalized_days,
        "total": len(reminders),
        "by_state": by_state,
        "oldest_days": reminders[0]["days"] if reminders else None,
        "reminders": reminders,
    }


@dataclass(frozen=True)
class _ReminderReadContext:
    """Minimal read-only context for reminder queries.

    Reminder queries only need ``db``, ``dataset_id`` and ``_has_image_state``
    (the same fields ``DatasetRepository.__init__`` sets for them).  Keeping a
    tiny context here avoids importing ``DatasetRepository`` back into triage
    (``repository`` already imports ``triage`` for content-save state sync).
    """

    db: Any
    dataset_id: int
    _has_image_state: bool


def inbox_reminder(
    work_dir, *, days: int = 30, now: datetime | str | None = None
) -> dict[str, Any]:
    """Read the default inbox and return its unresolved reminder summary.

    This is a **read-only** helper: it never creates the inbox folder/database,
    never registers the inbox and never writes to the database.  A missing
    inbox returns ``exists=False`` with empty counters; an unreadable/corrupt
    database returns ``exists=True`` plus ``error`` and empty counters instead
    of raising into the startup dialog.
    """

    try:
        root = inbox_root(work_dir)
        db_path = inbox_db_path(work_dir)
    except Exception as error:  # noqa: BLE001 - never crash the UI
        try:
            echoed: Any = _normalize_days(days)
        except TriageError:
            echoed = days
        return {
            "exists": False,
            "inbox_root": "",
            "db_path": "",
            "days": echoed,
            "total": 0,
            "by_state": {},
            "oldest_days": None,
            "reminders": [],
            "error": str(error),
        }

    try:
        echoed = _normalize_days(days)
    except TriageError:
        echoed = days

    if not db_path or not osp.isfile(db_path):
        return {
            "exists": False,
            "inbox_root": root,
            "db_path": db_path,
            "days": echoed,
            "total": 0,
            "by_state": {},
            "oldest_days": None,
            "reminders": [],
        }

    database = None
    try:
        # ``immutable=True`` keeps the startup check side-effect free: a
        # clean inbox is read without creating/touching -wal/-shm sidecars.
        # ``fallback_writable=False`` ensures a corrupt/empty/old inbox file
        # is reported as an error instead of being initialized or migrated.
        database = DatasetDatabase.open_for_reading(
            db_path, immutable=True, fallback_writable=False
        )
        # Same row lookup and state-column check as DatasetRepository.__init__,
        # without constructing/importing the repository module (T38).
        row = database.query_one("SELECT id FROM dataset ORDER BY id LIMIT 1")
        if row is None:
            raise DatasetNotFoundError("dataset table has no row")
        read_ctx = _ReminderReadContext(
            db=database,
            dataset_id=int(row["id"]),
            _has_image_state=database.has_column("image_file", "state"),
        )
        summary = reminder_summary(read_ctx, days=days, now=now)
    except Exception as error:  # noqa: BLE001 - surfaced to the UI as data
        return {
            "exists": True,
            "inbox_root": root,
            "db_path": db_path,
            "days": echoed,
            "total": 0,
            "by_state": {},
            "oldest_days": None,
            "reminders": [],
            "error": str(error),
        }
    finally:
        if database is not None:
            try:
                database.close()
            except Exception:  # noqa: BLE001 - close must not mask the read
                pass
    return {
        "exists": True,
        "inbox_root": root,
        "db_path": db_path,
        **summary,
    }
