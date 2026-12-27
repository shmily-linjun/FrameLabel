"""Default inbox dataset and project-dataset picker helpers (T31).

The default inbox implements the "always available, never auto-opened"
dataset of the design doc §4.2.4: it lives at
``<work_dir>/xanylabeling_data/inbox/xanylabeling.db`` and temporarily holds
images that have not been assigned to a project dataset yet.  The database is
materialized lazily (first use / first open) and registered in the
machine-scoped dataset registry; neither ``ensure_default_inbox`` nor any
helper here ever opens a window, switches the current dataset or updates
``last_opened_at``.

Nothing in this module imports Qt or the views layer: the window calls these
functions and tests use them directly.
"""

from __future__ import annotations

import os
import os.path as osp
from collections.abc import Mapping
from dataclasses import dataclass

from .connection import DATABASE_FILENAME, DatasetDatabase
from .creation import DatasetCreationError, create_empty_dataset
from .errors import DatasetError

#: Path components below the work directory.
INBOX_DIR_PARTS = ("xanylabeling_data", "inbox")
#: User-facing name; the inbox database stores this as ``dataset.name``.
INBOX_DISPLAY_NAME = "收件箱"


class InboxError(Exception):
    """Raised when the default inbox cannot be located, created or opened."""


@dataclass(frozen=True)
class InboxInfo:
    """Resolved state of the default inbox dataset."""

    root: str
    db_path: str
    display_name: str
    uuid: str = ""
    is_new: bool = False


def _work_directory(work_dir: str | None) -> str:
    """Return the normalized work directory (lazy, so tests can patch it)."""

    if work_dir is not None:
        value = str(work_dir).strip()
        if not value:
            raise InboxError("work_dir must not be empty")
        return osp.abspath(osp.expanduser(value))
    # Imported lazily: the configuration module is process-wide state and
    # tests isolate the default inbox by patching ``get_work_directory`` or
    # ``_work_directory``.
    from anylabeling.config import get_work_directory

    return osp.abspath(osp.expanduser(get_work_directory()))


def _normalize_path(path: object) -> str:
    return osp.normcase(osp.abspath(osp.expanduser(str(path))))


def _is_within(child: str, parent: str) -> bool:
    child_key = _normalize_path(child)
    parent_key = _normalize_path(parent)
    try:
        common = osp.commonpath([child_key, parent_key])
    except ValueError:
        return False
    return common == parent_key


def inbox_root(work_dir: str | None = None) -> str:
    """Return ``<work_dir>/xanylabeling_data/inbox`` (absolute)."""

    return osp.abspath(osp.join(_work_directory(work_dir), *INBOX_DIR_PARTS))


def inbox_db_path(work_dir: str | None = None) -> str:
    """Return the inbox dataset database path (``<root>/xanylabeling.db``)."""

    return osp.join(inbox_root(work_dir), DATABASE_FILENAME)


def is_inbox_path(path, work_dir: str | None = None) -> bool:
    """Return True when ``path`` points at the inbox root, database or a file.

    The check normalizes case, ``..`` segments and trailing separators, so the
    registry (case-insensitive paths) and a stored absolute database path are
    both recognized.  A relative path is resolved against the current working
    directory - not against ``work_dir`` - so an unrelated relative path such
    as ``xanylabeling_data/inbox`` never matches by accident.
    """

    if path is None or not isinstance(path, (str, os.PathLike)):
        return False
    raw = str(path)
    if not raw.strip():
        return False
    try:
        root = inbox_root(work_dir)
        candidate = osp.abspath(osp.expanduser(raw))
    except (InboxError, OSError, TypeError, ValueError):
        return False
    if _normalize_path(candidate) == _normalize_path(root):
        return True
    db_path = inbox_db_path(work_dir)
    if _normalize_path(candidate) == _normalize_path(db_path):
        return True
    return _is_within(candidate, root)


def _read_dataset_uuid(db_path: str) -> str:
    """Open and validate an existing inbox database; never overwrite it."""

    if osp.isdir(db_path):
        raise InboxError(f"inbox database path is a directory: {db_path}")
    if not osp.isfile(db_path):
        raise InboxError(f"inbox database file is missing: {db_path}")
    try:
        size = osp.getsize(db_path)
    except OSError as error:
        raise InboxError(
            f"cannot inspect the inbox database {db_path}: {error}"
        ) from error
    if size <= 0:
        # Opening an empty file read-write could initialize a SQLite header;
        # refuse instead of "repairing" or overwriting it.
        raise InboxError(f"inbox database file is empty: {db_path}")
    try:
        database = DatasetDatabase.open(db_path, read_only=True)
    except DatasetError as error:
        # A valid SQLite file that is not a dataset database (or is newer
        # than this application) is refused without opening it read-write.
        raise InboxError(
            f"not a usable inbox dataset database {db_path}: {error}"
        ) from error
    except Exception as error:  # noqa: BLE001 - try the tolerant opener
        # A WAL database can refuse ``mode=ro`` while the labeling window is
        # writing; the shared opener validates it again before migrating.
        try:
            database = DatasetDatabase.open(db_path)
        except Exception as fallback_error:  # noqa: BLE001
            raise InboxError(
                f"cannot open the inbox dataset database {db_path}: "
                f"{fallback_error}"
            ) from fallback_error
    try:
        row = database.query_one("SELECT uuid FROM dataset ORDER BY id LIMIT 1")
        if row is None:
            raise InboxError(
                f"inbox dataset database has no dataset row: {db_path}"
            )
        return str(row["uuid"] or "")
    except InboxError:
        raise
    except Exception as error:  # noqa: BLE001 - surfaced as InboxError
        raise InboxError(
            f"cannot read the inbox dataset metadata {db_path}: {error}"
        ) from error
    finally:
        database.close()


# -- registry compatibility helpers ----------------------------------------
def _entry_value(entry, key: str, default=""):
    if entry is None:
        return default
    if isinstance(entry, Mapping):
        value = entry.get(key, default)
    else:
        value = getattr(entry, key, default)
    return default if value is None else value


def _entry_text(entry, key: str) -> str:
    value = _entry_value(entry, key, "")
    return str(value).strip() if value is not None else ""


def _find_registry_entry(registry, db_path: str):
    """Find a registry entry by database path using only supported methods."""

    target_key = _normalize_path(db_path)
    getter = getattr(registry, "get_by_path", None)
    if callable(getter):
        try:
            entry = getter(db_path)
        except Exception:  # noqa: BLE001 - fall back to list()
            entry = None
        if entry is not None:
            return entry
    lister = getattr(registry, "list", None)
    if callable(lister):
        try:
            entries = lister()
        except Exception:  # noqa: BLE001 - treated as "not registered"
            entries = None
        if entries:
            try:
                iterator = list(entries)
            except TypeError:
                iterator = []
            for entry in iterator:
                candidate = _entry_text(entry, "db_path")
                if not candidate:
                    continue
                try:
                    if _normalize_path(candidate) == target_key:
                        return entry
                except (OSError, TypeError, ValueError):
                    continue
    return None


def _reactivate_registry_entry(
    registry, uuid: str, root: str, db_path: str
) -> None:
    """Best-effort reactivation of a stale (missing/deleted) inbox entry."""

    adder = getattr(registry, "add", None)
    if callable(adder):
        try:
            adder(
                uuid=uuid,
                db_path=db_path,
                display_name=INBOX_DISPLAY_NAME,
                root_path=root,
            )
            return
        except TypeError:
            pass
        except Exception:  # noqa: BLE001 - try set_state next
            pass
    set_state = getattr(registry, "set_state", None)
    if callable(set_state):
        try:
            set_state(uuid, "active")
        except Exception:  # noqa: BLE001 - best effort only
            pass


def _add_registry_entry(registry, root: str) -> str:
    adder = getattr(registry, "add_from_folder", None)
    if not callable(adder):
        return ""
    try:
        try:
            added = adder(root, display_name=INBOX_DISPLAY_NAME)
        except TypeError:
            added = adder(root)
    except Exception as error:  # noqa: BLE001 - surfaced as InboxError
        raise InboxError(
            f"cannot register the inbox in the dataset registry: {error}"
        ) from error
    return _entry_text(added, "uuid")


def _ensure_registered(
    registry, *, root: str, db_path: str, dataset_uuid: str
) -> str:
    """Ensure the inbox is registered; return the uuid it is known by.

    Existing entries are reused (``get_by_path`` first, then ``list()``); a
    missing entry is added through ``add_from_folder(root,
    display_name=INBOX_DISPLAY_NAME)``.  ``touch`` is never called, so the
    inbox is not marked as recently opened.
    """

    entry = _find_registry_entry(registry, db_path)
    if entry is not None:
        entry_uuid = _entry_text(entry, "uuid")
        state = (_entry_text(entry, "state") or "active").lower()
        if entry_uuid and dataset_uuid and entry_uuid != dataset_uuid:
            # The database at the inbox path was recreated, so the stale row
            # no longer identifies it.  Replace the row when supported.
            remover = getattr(registry, "remove_record", None)
            if callable(remover):
                try:
                    remover(entry_uuid)
                except Exception as error:  # noqa: BLE001
                    raise InboxError(
                        "cannot replace the stale inbox registry entry: "
                        f"{error}"
                    ) from error
                entry = None
            else:
                entry = None
        else:
            if state != "active" and entry_uuid:
                _reactivate_registry_entry(
                    registry, entry_uuid, root, db_path
                )
            return entry_uuid or dataset_uuid
    registered_uuid = _add_registry_entry(registry, root)
    return registered_uuid or dataset_uuid


def ensure_default_inbox(
    *,
    work_dir: str | None = None,
    registry=None,
    app_version: str = "",
) -> InboxInfo:
    """Materialize (if needed), validate and register the default inbox.

    * A missing inbox folder/database is created with
      :func:`create_empty_dataset`; the inbox folder may contain unrelated
      files, so ``require_empty=False`` is used.
    * An existing database is opened read-only for validation only; a corrupt,
      empty or foreign database raises :class:`InboxError` and is never
      overwritten.
    * When ``registry`` is given the inbox is registered (or its existing
      entry is reused).  The registry is never touched otherwise and no
      ``touch``/open action is performed: the inbox stays closed until the
      operator explicitly opens it.
    """

    root = inbox_root(work_dir)
    db_path = inbox_db_path(work_dir)
    created = False
    if not osp.exists(db_path):
        if osp.exists(root) and not osp.isdir(root):
            raise InboxError(f"inbox root is not a directory: {root}")
        try:
            os.makedirs(root, exist_ok=True)
        except OSError as error:
            raise InboxError(
                f"cannot create the inbox folder {root}: {error}"
            ) from error
        try:
            create_empty_dataset(
                root,
                name=INBOX_DISPLAY_NAME,
                require_empty=False,
                app_version=app_version,
            )
            created = True
        except DatasetCreationError as error:
            if error.code != "dataset_exists":
                raise InboxError(
                    f"cannot create the inbox dataset: {error}"
                ) from error
            # Another caller created it between the check and the call; fall
            # through to validating the existing database.
        except Exception as error:  # noqa: BLE001 - surfaced as InboxError
            raise InboxError(
                f"cannot create the inbox dataset: {error}"
            ) from error
    dataset_uuid = _read_dataset_uuid(db_path)
    if registry is not None:
        _ensure_registered(
            registry,
            root=root,
            db_path=db_path,
            dataset_uuid=dataset_uuid,
        )
    return InboxInfo(
        root=root,
        db_path=db_path,
        display_name=INBOX_DISPLAY_NAME,
        uuid=dataset_uuid,
        is_new=created,
    )


def list_project_datasets(
    registry, *, work_dir: str | None = None, limit: int | None = None
) -> list[dict[str, str]]:
    """Return project datasets that can be chosen as an import destination.

    Only ``registry.list()`` is consulted: a missing registry, a registry
    without a supported ``list()`` method or a registry error yields ``[]``.
    No fallback to the real platform database is attempted, so tests and
    previews can never touch the user's registry by accident.

    Entries are filtered to active datasets whose database file exists and
    which are not the default inbox, then ordered by ``last_opened_at``
    (newest first, empty values last) and by display name.
    """

    if registry is None:
        return []
    lister = getattr(registry, "list", None)
    if not callable(lister):
        return []
    try:
        raw_entries = lister()
    except Exception:  # noqa: BLE001 - optional picker: degrade to empty
        return []
    if raw_entries is None:
        return []
    try:
        entries = list(raw_entries)
    except TypeError:
        return []
    if limit is not None:
        try:
            count = int(limit)
        except (TypeError, ValueError):
            return []
        if count <= 0:
            return []
        limit_count = count
    else:
        limit_count = None

    rows: list[dict[str, str]] = []
    for entry in entries:
        state = (_entry_text(entry, "state") or "active").lower()
        if state != "active":
            continue
        raw_db = _entry_text(entry, "db_path")
        if not raw_db:
            continue
        try:
            db_path = osp.abspath(osp.expanduser(raw_db))
        except (OSError, TypeError, ValueError):
            continue
        if not osp.isfile(db_path):
            continue
        if is_inbox_path(db_path, work_dir):
            continue
        raw_root = _entry_text(entry, "root_path")
        root_path = ""
        if raw_root:
            try:
                root_path = osp.abspath(osp.expanduser(raw_root))
            except (OSError, TypeError, ValueError):
                root_path = ""
        if not root_path:
            root_path = osp.dirname(db_path)
        display_name = _entry_text(entry, "display_name")
        if not display_name:
            display_name = osp.basename(osp.dirname(db_path)) or "dataset"
        rows.append(
            {
                "uuid": _entry_text(entry, "uuid"),
                "db_path": db_path,
                "root_path": root_path,
                "display_name": display_name,
                "last_opened_at": _entry_text(entry, "last_opened_at"),
            }
        )

    rows.sort(
        key=lambda row: (
            row["display_name"].casefold(),
            row["uuid"],
            _normalize_path(row["db_path"]),
        )
    )
    rows.sort(key=lambda row: row["last_opened_at"], reverse=True)
    if limit_count is not None:
        rows = rows[:limit_count]
    return rows
