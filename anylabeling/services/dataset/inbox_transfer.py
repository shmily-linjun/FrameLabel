"""Inbox -> project dataset transfer service (T31, design doc §4.2.4).

The operator explicitly selects inbox images and a target project dataset.
By default the images are **moved** (target files/rows/annotations written,
source rows and files removed, not sent to the recycle bin) and a lightweight
transfer ledger row is kept in the machine-scoped platform database.  When the
operator asks to "keep the original copy", the source stays untouched and the
target receives a copy (``copy`` mode).

Design decisions frozen for T31:

* Both dataset databases stay the only annotation storage; the transfer copies
  image metadata, annotation objects (shape uuids preserved), tags, relations,
  flags, description, editor/modified_at, source-label provenance and image
  ``extra``; ``split`` is forced to ``none`` on the target.
* Categories are aligned by name (case-insensitive, existing target spelling
  wins, the source colour is only used when the target category has none) and
  ``ensure_category`` never overwrites an existing colour.
* The target ``image_file.extra`` gains an ``inbox_transfer`` object with the
  provenance (transfer uuid, source dataset/db/image/rel path, mode, time).
* The ledger lives in ``platform.db`` (``inbox_transfer`` table, app schema
  version 3); it records the operator, both datasets, both paths, the content
  SHA-256, the mode, the result and a JSON detail blob.  The source inbox keeps
  no image copy; the ledger is never cleaned automatically.
* Conflicts (same target path, same content SHA-256, or both) are never
  resolved silently.  ``skip`` leaves the conflicting source image untouched;
  ``keep_source`` allocates a unique target path (``<stem>__inbox[_N].ext``,
  sub-folders preserved) for path conflicts, or keeps the source rel path for
  content-only conflicts.
* Every image is an independent unit: target file is copied to a temp file and
  SHA-verified before it is published without overwriting; the target DB write
  is one transaction; the ledger insert is one commit; ``move`` then hard
  deletes the source row and unlinks the source file.  Any failure rolls the
  target side back, removes the ledger row and restores the source (from the
  in-memory snapshot / the verified target copy), never losing the image or
  leaving a half-written target.

This module is Qt-free; the UI calls :func:`plan_inbox_transfer` for the
conflict preview and :func:`execute_inbox_transfer` for the execution.
"""

from __future__ import annotations

import contextlib
import json
import os
import os.path as osp
import re
import shutil
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from ..app_state import APP_SCHEMA_VERSION, ensure_app_schema
from .codec import ImageAnnotation
from .connection import DatasetDatabase
from .duplicates import sha256_file
from .repository import DatasetRepository
from . import triage

#: Allowed transfer modes.
MODE_MOVE = "move"
MODE_COPY = "copy"
MODES = (MODE_MOVE, MODE_COPY)

#: Allowed conflict policies.
CONFLICT_SKIP = "skip"
CONFLICT_KEEP_SOURCE = "keep_source"
CONFLICT_POLICIES = (CONFLICT_SKIP, CONFLICT_KEEP_SOURCE)

#: Result strings written to the ledger and returned in ``TransferResult``.
STATUS_MOVED = "moved"
STATUS_COPIED = "copied"
STATUS_SKIPPED = "skipped"
STATUS_ERROR = "error"

#: Key added to the target image's ``extra_json``.
INBOX_TRANSFER_EXTRA_KEY = "inbox_transfer"
#: Suffix inserted into the file stem when a conflicting target path is kept.
INBOX_PATH_SUFFIX = "__inbox"
#: Prefix of the temporary copy written next to the target file.
TEMP_PREFIX = ".inbox-transfer-"
TEMP_SUFFIX = ".part"

_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class InboxTransferError(Exception):
    """Raised when a transfer cannot be planned or executed."""

    def __init__(self, message="", code=""):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class TransferItem:
    """One inbox image and its planned (or resolved) target location."""

    source_id: int
    source_rel_path: str
    target_rel_path: str
    file_name: str
    content_sha256: str
    conflict: str = ""  # "", "path", "content", "path_and_content"
    conflict_detail: str = ""
    object_count: int = 0


@dataclass
class TransferPlan:
    """Read-only preflight result of :func:`plan_inbox_transfer`."""

    source_root: str
    source_db_path: str
    source_dataset_uuid: str
    target_root: str
    target_db_path: str
    target_dataset_uuid: str
    target_name: str
    mode: str
    conflict_policy: str
    items: tuple[TransferItem, ...] = ()
    conflicts: tuple[TransferItem, ...] = ()
    skipped: tuple[TransferItem, ...] = ()
    #: Requested image-id order (kept private so reports follow the request).
    _requested_order: tuple[int, ...] = field(
        default_factory=tuple, repr=False, compare=False
    )


@dataclass(frozen=True)
class TransferResult:
    """Per-image outcome of :func:`execute_inbox_transfer`."""

    source_id: int
    source_rel_path: str
    target_rel_path: str
    transfer_uuid: str
    status: str  # "moved" | "copied" | "skipped" | "error"
    error: str = ""


@dataclass
class TransferReport:
    """Aggregate outcome of one execution."""

    mode: str
    target_name: str
    target_root: str
    results: list[TransferResult] = field(default_factory=list)
    moved: int = 0
    copied: int = 0
    skipped: int = 0
    failed: int = 0
    #: Ledger rows created by this run and still present afterwards
    #: (normally ``moved + copied``).
    ledger_count: int = 0


@dataclass(frozen=True)
class _SourceImage:
    image_id: int
    rel_path: str
    file_name: str
    content_sha256: str
    object_count: int


@dataclass
class _ExecutionContext:
    mode: str
    conflict_policy: str
    source_root: Path
    target_root: Path
    source_db: DatasetDatabase
    target_db: DatasetDatabase
    source_repo: DatasetRepository
    target_repo: DatasetRepository
    source_dataset_uuid: str
    target_dataset_uuid: str
    source_db_path: str
    target_db_path: str
    operator_id: int | None
    operator_name: str
    ledger: sqlite3.Connection | None
    ledger_error: str = ""
    ledger_kept: int = 0


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _now() -> str:
    """UTC timestamp with millisecond precision (matches the dataset rows)."""

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _dump_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _abs_path(path, base: str | None = None) -> str:
    if path is None or not isinstance(path, (str, os.PathLike)):
        raise InboxTransferError("path must be a string")
    value = str(path).strip()
    if not value:
        raise InboxTransferError("path must not be empty")
    if not osp.isabs(value) and base:
        value = osp.join(base, value)
    return osp.abspath(osp.expanduser(value))


def _normalize_path(path) -> str:
    return osp.normcase(osp.abspath(osp.expanduser(str(path))))


def _same_path(first, second) -> bool:
    return _normalize_path(first) == _normalize_path(second)


def _is_within(child, parent) -> bool:
    child_key = _normalize_path(child)
    parent_key = _normalize_path(parent)
    try:
        common = osp.commonpath([child_key, parent_key])
    except ValueError:
        return False
    return common == parent_key


def _safe_rel_path(value) -> str:
    """Return a normalized POSIX relative path or raise ``InboxTransferError``.

    Absolute paths (POSIX or Windows drive/UNC), ``..`` segments, empty paths
    and colon characters (drive/alternate-stream syntax) are rejected; a path
    that tries to escape the dataset root is therefore refused before any file
    operation.
    """

    if not isinstance(value, str) or not value.strip():
        raise InboxTransferError("image rel_path must be a non-empty string")
    text = value.strip().replace("\\", "/")
    if text.startswith("/") or _DRIVE_RE.match(text) or ":" in text:
        raise InboxTransferError(f"absolute image path is not allowed: {value!r}")
    parts = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise InboxTransferError(
                f"image path escapes the dataset root: {value!r}"
            )
        parts.append(part)
    if not parts:
        raise InboxTransferError(f"invalid image rel_path: {value!r}")
    return "/".join(parts)


def _locate_source_file(root: Path, rel_path: str) -> Path:
    """Return the verified source file path (inside ``root``)."""

    path = Path(root) / rel_path
    if not path.is_file():
        raise InboxTransferError(f"source image file is missing: {rel_path}")
    try:
        real_root = os.path.realpath(str(root))
        real_file = os.path.realpath(str(path))
    except OSError as error:
        raise InboxTransferError(
            f"cannot resolve source image path {rel_path}: {error}"
        ) from error
    if not _is_within(real_file, real_root):
        raise InboxTransferError(
            f"source image file is outside the dataset root: {rel_path}"
        )
    return path


def _disk_has(root: Path, rel_path: str) -> bool:
    """Case-insensitive check whether ``root / rel_path`` exists on disk."""

    path = Path(root) / rel_path
    try:
        if path.exists() or path.is_symlink():
            return True
    except OSError:
        return True
    try:
        names = {name.casefold() for name in os.listdir(path.parent)}
    except OSError:
        return False
    return path.name.casefold() in names


def _error_message(error: Exception) -> str:
    if isinstance(error, InboxTransferError):
        return str(error) or "transfer failed"
    text = str(error).strip()
    if text:
        return f"{error.__class__.__name__}: {text}"
    return error.__class__.__name__


# ---------------------------------------------------------------------------
# platform ledger (app_state ``inbox_transfer``)
# ---------------------------------------------------------------------------
def _default_platform_db_path() -> str:
    # Imported lazily so tests can monkeypatch
    # ``anylabeling.services.identity.session.default_database_path`` and so
    # importing the transfer service never touches the user's platform DB.
    from ..identity.session import default_database_path

    return default_database_path()


def _ensure_ledger_schema(connection: sqlite3.Connection) -> None:
    """Create/upgrade the app schema; skip the write when already current."""

    current = False
    try:
        row = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        has_table = (
            connection.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type = 'table' AND name = 'inbox_transfer'"
            ).fetchone()
            is not None
        )
        current = (
            row is not None
            and str(row[0]) == APP_SCHEMA_VERSION
            and has_table
        )
    except sqlite3.Error:
        current = False
    if current:
        return
    ensure_app_schema(connection)
    connection.commit()


def _open_platform_ledger(platform_db_path=None):
    """Open/upgrade the platform DB; return ``(connection, error_message)``.

    A failure here never raises: the caller turns it into per-image errors with
    no side effects, so an unavailable ledger cannot cause an unlogged move.
    """

    try:
        target = (
            _default_platform_db_path()
            if platform_db_path is None
            else platform_db_path
        )
        target = _abs_path(target)
        directory = osp.dirname(target)
        if directory:
            os.makedirs(directory, exist_ok=True)
        connection = sqlite3.connect(target, timeout=5.0)
    except Exception as error:  # noqa: BLE001 - reported to the caller
        return None, f"cannot open the transfer ledger database: {error}"
    try:
        connection.row_factory = sqlite3.Row
        with contextlib.suppress(sqlite3.Error):
            connection.execute("PRAGMA busy_timeout = 5000")
        _ensure_ledger_schema(connection)
        return connection, ""
    except Exception as error:  # noqa: BLE001 - reported to the caller
        with contextlib.suppress(Exception):
            connection.close()
        return None, f"cannot prepare the transfer ledger database: {error}"


def _insert_ledger_row(connection: sqlite3.Connection, entry: dict) -> int:
    """Insert one ledger row and commit it (own transaction)."""

    columns = (
        "transfer_uuid",
        "created_at",
        "operator_id",
        "operator_name",
        "source_dataset_uuid",
        "source_db_path",
        "source_image_id",
        "source_rel_path",
        "source_file_name",
        "content_sha256",
        "target_dataset_uuid",
        "target_db_path",
        "target_image_id",
        "target_rel_path",
        "mode",
        "result",
        "note",
        "details_json",
    )
    placeholders = ", ".join("?" for _ in columns)
    try:
        cursor = connection.execute(
            f"INSERT INTO inbox_transfer ({', '.join(columns)}) "
            f"VALUES ({placeholders})",
            tuple(entry.get(column) for column in columns),
        )
        connection.commit()
        return int(cursor.lastrowid)
    except Exception:
        with contextlib.suppress(sqlite3.Error):
            connection.rollback()
        raise


def _delete_ledger_row(connection: sqlite3.Connection, transfer_uuid: str) -> None:
    """Delete one ledger row (rollback of a failed image) and commit."""

    try:
        connection.execute(
            "DELETE FROM inbox_transfer WHERE transfer_uuid = ?",
            (transfer_uuid,),
        )
        connection.commit()
    except Exception:
        with contextlib.suppress(sqlite3.Error):
            connection.rollback()
        raise


# ---------------------------------------------------------------------------
# planning
# ---------------------------------------------------------------------------
def _read_ordered_ids(image_ids) -> list[int]:
    if image_ids is None:
        raise InboxTransferError("image_ids is required")
    if isinstance(image_ids, (str, bytes)):
        raise InboxTransferError("image_ids must be a sequence of integers")
    try:
        raw_ids = list(image_ids)
    except TypeError as error:
        raise InboxTransferError(
            "image_ids must be a sequence of integers"
        ) from error
    ordered: list[int] = []
    seen: set[int] = set()
    for value in raw_ids:
        if isinstance(value, bool) or not isinstance(value, int):
            raise InboxTransferError(f"invalid image id: {value!r}")
        if value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def _source_category_colors(ctx) -> dict[str, str]:
    """Return ``{casefolded category name: colour}`` from the source DB."""

    colors: dict[str, str] = {}
    try:
        rows = ctx.source_db.query(
            "SELECT name, color, is_deleted FROM category "
            "WHERE dataset_id = ? ORDER BY is_deleted, id",
            (ctx.source_repo.dataset_id,),
        )
    except sqlite3.Error:
        rows = ctx.source_db.query(
            "SELECT name, color FROM category "
            "WHERE dataset_id = ? ORDER BY id",
            (ctx.source_repo.dataset_id,),
        )
    for row in rows:
        key = str(row["name"] or "").strip().casefold()
        if key and key not in colors:
            colors[key] = row["color"] or ""
    return colors


def _allocate_unique_target_rel(
    target_root: Path, source_rel: str, occupied: set[str]
) -> str:
    """Allocate ``<stem>__inbox[_N].ext`` below the same sub-folder."""

    path = PurePosixPath(source_rel)
    parent = str(path.parent)
    stem = path.stem
    suffix = path.suffix
    for attempt in range(1, 10000):
        if attempt == 1:
            name = f"{stem}{INBOX_PATH_SUFFIX}{suffix}"
        else:
            name = f"{stem}{INBOX_PATH_SUFFIX}_{attempt}{suffix}"
        candidate = name if parent in ("", ".") else f"{parent}/{name}"
        if candidate.casefold() in occupied:
            continue
        if _disk_has(target_root, candidate):
            continue
        return candidate
    raise InboxTransferError(
        f"cannot allocate a unique target path for {source_rel}"
    )


def plan_inbox_transfer(
    *,
    source_db_path,
    target_db_path,
    image_ids,
    mode: str = MODE_MOVE,
    conflict_policy: str = CONFLICT_SKIP,
    work_dir: str | None = None,
) -> TransferPlan:
    """Inspect source/target datasets and build a read-only transfer plan.

    ``image_ids`` are de-duplicated while keeping the requested order; every
    id must be an active image of the source dataset whose file exists.  The
    plan never writes to either dataset (or to the platform DB).

    Relative dataset database paths are resolved against ``work_dir`` when
    given, otherwise against the current working directory.
    """

    if mode not in MODES:
        raise InboxTransferError(f"unsupported transfer mode: {mode!r}")
    if conflict_policy not in CONFLICT_POLICIES:
        raise InboxTransferError(
            f"unsupported conflict policy: {conflict_policy!r}"
        )
    base = str(work_dir) if work_dir is not None else None
    source_path = _abs_path(source_db_path, base)
    target_path = _abs_path(target_db_path, base)
    if not osp.isfile(source_path):
        raise InboxTransferError(
            f"source dataset database does not exist: {source_path}"
        )
    if not osp.isfile(target_path):
        raise InboxTransferError(
            f"target dataset database does not exist: {target_path}"
        )
    if _same_path(source_path, target_path):
        raise InboxTransferError(
            "source and target datasets must be different databases"
        )
    ordered_ids = _read_ordered_ids(image_ids)
    source_root = Path(source_path).parent
    target_root = Path(target_path).parent

    try:
        source_db = DatasetDatabase.open_for_reading(source_path)
    except Exception as error:  # noqa: BLE001 - surfaced as InboxTransferError
        raise InboxTransferError(
            f"cannot open source dataset {source_path}: {error}"
        ) from error
    try:
        target_db = DatasetDatabase.open_for_reading(target_path)
    except Exception as error:  # noqa: BLE001 - surfaced as InboxTransferError
        source_db.close()
        raise InboxTransferError(
            f"cannot open target dataset {target_path}: {error}"
        ) from error
    try:
        source_repo = DatasetRepository(source_db)
        target_repo = DatasetRepository(target_db)
        source_dataset = source_repo.dataset()
        target_dataset = target_repo.dataset()
        target_name = str(
            target_dataset.get("name") or target_root.name or "dataset"
        )

        # -- target state (active rows + disk SHAs filled read-only) --------
        target_rel_map: dict[str, tuple[int, str]] = {}
        target_sha_map: dict[str, tuple[int, str]] = {}
        has_target_sha = target_db.has_column(
            "image_file", "content_sha256"
        )
        target_columns = (
            "id, rel_path, content_sha256"
            if has_target_sha
            else "id, rel_path"
        )
        for row in target_db.query(
            f"SELECT {target_columns} FROM image_file "
            "WHERE dataset_id = ? AND is_deleted = 0",
            (target_repo.dataset_id,),
        ):
            try:
                rel = _safe_rel_path(row["rel_path"])
            except InboxTransferError:
                continue
            target_rel_map.setdefault(
                rel.casefold(), (int(row["id"]), rel)
            )
            sha = (
                str(row["content_sha256"] or "").strip().lower()
                if has_target_sha
                else ""
            )
            if not sha:
                try:
                    candidate = Path(target_root) / rel
                    if candidate.is_file():
                        sha = sha256_file(candidate)
                except OSError:
                    sha = ""
            if sha:
                target_sha_map.setdefault(sha, (int(row["id"]), rel))

        # -- source images ---------------------------------------------------
        sources: list[_SourceImage] = []
        for image_id in ordered_ids:
            image = source_repo.get_image(image_id)
            if image is None:
                raise InboxTransferError(
                    f"source image is not an active image: {image_id}"
                )
            rel = _safe_rel_path(image["rel_path"])
            file_path = _locate_source_file(source_root, rel)
            sha = str(image.get("content_sha256") or "").strip().lower()
            if not sha:
                try:
                    sha = sha256_file(file_path)
                except OSError as error:
                    raise InboxTransferError(
                        f"cannot read source image {rel}: {error}"
                    ) from error
            count_row = source_db.query_one(
                "SELECT COUNT(*) AS count FROM annotation_object "
                "WHERE image_id = ? AND is_deleted = 0",
                (image_id,),
            )
            object_count = int(count_row["count"]) if count_row else 0
            file_name = str(
                image.get("file_name") or PurePosixPath(rel).name
            )
            sources.append(
                _SourceImage(
                    image_id=int(image_id),
                    rel_path=rel,
                    file_name=file_name,
                    content_sha256=sha,
                    object_count=object_count,
                )
            )

        # -- conflict detection (against the existing target state) ---------
        detections = []
        for source in sources:
            path_conflict = (
                source.rel_path.casefold() in target_rel_map
                or _disk_has(target_root, source.rel_path)
            )
            content_hit = (
                target_sha_map.get(source.content_sha256)
                if source.content_sha256
                else None
            )
            details = []
            if path_conflict:
                hit = target_rel_map.get(source.rel_path.casefold())
                if hit is not None:
                    details.append(
                        f"目标已存在同路径图片：{hit[1]} (id={hit[0]})"
                    )
                else:
                    details.append(
                        f"目标目录已存在同名文件：{source.rel_path}"
                    )
            if content_hit is not None:
                details.append(
                    "目标已存在相同内容图片："
                    f"{content_hit[1]} (id={content_hit[0]})"
                )
            if path_conflict and content_hit is not None:
                conflict = "path_and_content"
            elif path_conflict:
                conflict = "path"
            elif content_hit is not None:
                conflict = "content"
            else:
                conflict = ""
            detections.append(
                {
                    "source": source,
                    "path_conflict": path_conflict,
                    "conflict": conflict,
                    "detail": "；".join(details),
                }
            )

        # -- target paths: free paths keep their source rel_path first ------
        occupied = set(target_rel_map.keys())
        allocated: dict[int, str] = {}
        for index, detection in enumerate(detections):
            if not detection["path_conflict"]:
                rel = detection["source"].rel_path
                allocated[index] = rel
                occupied.add(rel.casefold())
        if conflict_policy == CONFLICT_KEEP_SOURCE:
            for index, detection in enumerate(detections):
                if not detection["path_conflict"]:
                    continue
                source = detection["source"]
                resolved = _allocate_unique_target_rel(
                    target_root, source.rel_path, occupied
                )
                allocated[index] = resolved
                occupied.add(resolved.casefold())

        items: list[TransferItem] = []
        conflicts: list[TransferItem] = []
        skipped: list[TransferItem] = []
        for index, detection in enumerate(detections):
            source = detection["source"]
            conflict = detection["conflict"]
            if conflict:
                if conflict_policy == CONFLICT_KEEP_SOURCE:
                    target_rel = allocated[index]
                else:
                    # Suggested path for a skipped conflict: the source path.
                    target_rel = source.rel_path
            else:
                target_rel = source.rel_path
            item = TransferItem(
                source_id=source.image_id,
                source_rel_path=source.rel_path,
                target_rel_path=target_rel,
                file_name=source.file_name,
                content_sha256=source.content_sha256,
                conflict=conflict,
                conflict_detail=detection["detail"],
                object_count=source.object_count,
            )
            if conflict:
                conflicts.append(item)
                if conflict_policy == CONFLICT_SKIP:
                    skipped.append(item)
                else:
                    items.append(item)
            else:
                items.append(item)

        return TransferPlan(
            source_root=str(source_root),
            source_db_path=source_path,
            source_dataset_uuid=str(source_dataset.get("uuid") or ""),
            target_root=str(target_root),
            target_db_path=target_path,
            target_dataset_uuid=str(target_dataset.get("uuid") or ""),
            target_name=target_name,
            mode=mode,
            conflict_policy=conflict_policy,
            items=tuple(items),
            conflicts=tuple(conflicts),
            skipped=tuple(skipped),
            _requested_order=tuple(ordered_ids),
        )
    finally:
        source_db.close()
        target_db.close()


# ---------------------------------------------------------------------------
# target file writing helpers
# ---------------------------------------------------------------------------
def _create_parent_dirs(root: Path, directory: Path) -> list[Path]:
    """Create missing target folders; return the ones created (for rollback)."""

    root = Path(root)
    created: list[Path] = []
    try:
        try:
            relative_parts = directory.relative_to(root).parts
        except ValueError:
            relative_parts = ()
        current = root
        for part in relative_parts:
            current = current / part
            if current.exists():
                continue
            try:
                current.mkdir()
            except FileExistsError:
                continue
            except OSError as error:
                raise InboxTransferError(
                    f"cannot create target folder {current}: {error}"
                ) from error
            created.append(current)
        if not directory.exists():
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise InboxTransferError(
                    f"cannot create target folder {directory}: {error}"
                ) from error
    except Exception:
        for folder in reversed(created):
            with contextlib.suppress(OSError):
                folder.rmdir()
        raise
    return created


def _publish_no_overwrite(temp_path: Path, final_path: Path) -> None:
    """Publish ``temp_path`` as ``final_path`` without ever overwriting."""

    try:
        os.link(temp_path, final_path)
    except FileExistsError as error:
        raise InboxTransferError(
            f"target file already exists: {final_path}"
        ) from error
    except OSError:
        # Hard links are not supported on every volume/filesystem; fall back
        # to a create-exclusive copy that still refuses to overwrite.
        try:
            with open(temp_path, "rb") as source, open(
                final_path, "xb"
            ) as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
            try:
                stat = temp_path.stat()
                os.utime(
                    final_path,
                    ns=(stat.st_atime_ns, stat.st_mtime_ns),
                )
            except OSError:
                pass
        except FileExistsError as error:
            with contextlib.suppress(OSError):
                final_path.unlink()
            raise InboxTransferError(
                f"target file already exists: {final_path}"
            ) from error
        except Exception:
            with contextlib.suppress(OSError):
                final_path.unlink()
            raise
        with contextlib.suppress(OSError):
            temp_path.unlink()
        return
    with contextlib.suppress(OSError):
        temp_path.unlink()


def _copy_source_to_target(
    source_file: Path, target_file: Path, expected_sha: str
) -> None:
    """Copy to a temp file, verify SHA-256, then publish without overwrite."""

    parent = target_file.parent
    temp_path = parent / f"{TEMP_PREFIX}{uuid.uuid4().hex}{TEMP_SUFFIX}"
    try:
        shutil.copy2(source_file, temp_path)
        actual = sha256_file(temp_path)
        if actual != expected_sha:
            raise InboxTransferError(
                f"copied file SHA-256 mismatch for {source_file}"
            )
        if _disk_has(parent, target_file.name):
            raise InboxTransferError(
                f"target file already exists: {target_file}"
            )
        _publish_no_overwrite(temp_path, target_file)
    except Exception:
        with contextlib.suppress(OSError):
            if temp_path.exists():
                temp_path.unlink()
        raise


# ---------------------------------------------------------------------------
# target DB writing
# ---------------------------------------------------------------------------
def _unique_source_labels(shapes) -> list[str]:
    seen: set[str] = set()
    labels: list[str] = []
    for shape in shapes:
        label = shape.get("label")
        if not isinstance(label, str) or not label.strip():
            continue
        if label not in seen:
            seen.add(label)
            labels.append(label)
    return labels


def _prepare_target_categories(shapes, ctx):
    """Align categories by name; return ``(label map, rollback changes)``."""

    exact_active: dict = {}
    folded_active: dict = {}
    for row in ctx.target_repo.list_categories():
        name = str(row["name"])
        entry = dict(row)
        exact_active[name] = entry
        folded_active.setdefault(name.casefold(), entry)
    existing_all: dict = {}
    for row in ctx.target_db.query(
        "SELECT id, name, color, is_deleted FROM category "
        "WHERE dataset_id = ?",
        (ctx.target_repo.dataset_id,),
    ):
        existing_all[str(row["name"])] = {
            "id": int(row["id"]),
            "name": str(row["name"]),
            "color": row["color"],
            "is_deleted": bool(row["is_deleted"]),
        }
    source_colors = _source_category_colors(ctx)
    mapping: dict[str, str] = {}
    changes: list[dict] = []
    for label in _unique_source_labels(shapes):
        source_name = label
        source_key = source_name.strip().casefold()
        source_color = source_colors.get(source_key) or None
        target_row = exact_active.get(source_name) or folded_active.get(
            source_key
        )
        if target_row is not None:
            target_name = str(target_row["name"])
        else:
            target_name = source_name.strip()
            if not target_name:
                raise InboxTransferError(
                    "shape label must be a non-empty string"
                )
        before = existing_all.get(target_name)
        if before is None:
            new_id = int(
                ctx.target_repo.ensure_category(target_name, source_color)
            )
            changes.append({"id": new_id, "created": True})
            existing_all[target_name] = {
                "id": new_id,
                "name": target_name,
                "color": source_color,
                "is_deleted": False,
            }
        elif before["is_deleted"]:
            new_id = int(
                ctx.target_repo.ensure_category(target_name, source_color)
            )
            changes.append(
                {
                    "id": new_id,
                    "restore_deleted": True,
                    "previous_color": before["color"],
                }
            )
            before["is_deleted"] = False
        elif not before["color"] and source_color:
            new_id = int(
                ctx.target_repo.ensure_category(target_name, source_color)
            )
            changes.append(
                {"id": new_id, "previous_color": before["color"]}
            )
            before["color"] = source_color
        else:
            # Existing active category keeps its own colour; the call is kept
            # for the "align by name" contract and is a no-op for colours.
            ctx.target_repo.ensure_category(target_name, source_color)
        mapping[source_name] = target_name
    return mapping, changes


def _rollback_target_categories(ctx, changes) -> None:
    """Undo category creations/colour fills/resurrections of one image."""

    if not changes:
        return
    with ctx.target_db.transaction() as connection:
        for change in reversed(list(changes)):
            category_id = change.get("id")
            if category_id is None:
                continue
            count_row = connection.execute(
                "SELECT COUNT(*) FROM annotation_object WHERE category_id = ?",
                (int(category_id),),
            ).fetchone()
            if count_row is not None and int(count_row[0]) > 0:
                continue
            if change.get("created"):
                connection.execute(
                    "DELETE FROM category WHERE id = ? AND dataset_id = ?",
                    (int(category_id), ctx.target_repo.dataset_id),
                )
            elif change.get("restore_deleted"):
                connection.execute(
                    "UPDATE category SET is_deleted = 1, color = ?, "
                    "updated_at = ? WHERE id = ? AND dataset_id = ?",
                    (
                        change.get("previous_color"),
                        _now(),
                        int(category_id),
                        ctx.target_repo.dataset_id,
                    ),
                )
            elif "previous_color" in change:
                connection.execute(
                    "UPDATE category SET color = ?, updated_at = ? "
                    "WHERE id = ? AND dataset_id = ?",
                    (
                        change.get("previous_color"),
                        _now(),
                        int(category_id),
                        ctx.target_repo.dataset_id,
                    ),
                )


def _write_target_image(
    ctx: _ExecutionContext,
    *,
    target_rel: str,
    source_rel: str,
    image: dict,
    annotation: ImageAnnotation,
    source_sha: str,
    source_size: int,
    source_mtime_ns: int,
    transfer_uuid: str,
    at: str,
) -> tuple[int, list[dict]]:
    """Write one image + annotation into the target in a single transaction."""

    target_path = PurePosixPath(target_rel)
    file_name = target_path.name
    ext = target_path.suffix.lower()
    source_label_path = image.get("source_label_path") or ""
    source_label_format = image.get("source_label_format") or ""
    provenance = {
        "transfer_uuid": transfer_uuid,
        "source_dataset_uuid": ctx.source_dataset_uuid,
        "source_db_path": ctx.source_db_path,
        "source_image_id": int(image["id"]),
        "source_rel_path": source_rel,
        "mode": ctx.mode,
        "at": at,
    }
    if source_label_path:
        provenance["source_label_path"] = source_label_path
        provenance["source_label_format"] = source_label_format
    extra = dict(annotation.extra or {})
    extra[INBOX_TRANSFER_EXTRA_KEY] = provenance
    flags = dict(annotation.flags or {})
    description = annotation.description or ""
    editor = annotation.editor or image.get("editor") or ""
    modified_at = annotation.modified_at or image.get("modified_at") or ""
    shapes = [dict(shape) for shape in annotation.shapes]
    relations = [dict(relation) for relation in annotation.relations]
    source_state = image.get("state")
    if source_state is None:
        # A schema v4 source opened read-only has no state column; derive the
        # closest triage state from its content (same rule as the v5 backfill).
        source_state = (
            "labeling"
            if triage.has_annotation_content(
                shapes=annotation.shapes,
                flags=annotation.flags,
                tags=annotation.tags,
                description=annotation.description,
                relations=annotation.relations,
            )
            else "unlabeled"
        )

    with ctx.target_db.transaction() as connection:
        # Preserve shape uuids.  Only a uuid that already exists in the target
        # (for example the same inbox image was copied there before) gets a
        # fresh uuid; relations are remapped through ``uuid_map``.
        uuid_map: dict[str, str] = {}
        for shape in shapes:
            shape_id = shape.get("shape_id")
            if not isinstance(shape_id, str) or not shape_id:
                continue
            taken = (
                connection.execute(
                    "SELECT 1 FROM annotation_object WHERE uuid = ?",
                    (shape_id,),
                ).fetchone()
                is not None
            )
            if taken:
                fresh = uuid.uuid4().hex
                uuid_map[shape_id] = fresh
                shape["shape_id"] = fresh
        if uuid_map:
            for relation in relations:
                subject = relation.get("subject_id")
                target = relation.get("object_id")
                if subject in uuid_map:
                    relation["subject_id"] = uuid_map[subject]
                if target in uuid_map:
                    relation["object_id"] = uuid_map[target]

        mapping, category_changes = _prepare_target_categories(shapes, ctx)
        for shape in shapes:
            label = shape.get("label")
            if label in mapping:
                shape["label"] = mapping[label]

        cursor = connection.execute(
            "INSERT INTO image_file "
            "(dataset_id, rel_path, file_name, ext, width, height, "
            " size_bytes, mtime_ns, content_sha256, split, state, description, "
            " flags_json, extra_json, editor, modified_at, "
            " source_label_path, source_label_format) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ctx.target_repo.dataset_id,
                target_rel,
                file_name,
                ext,
                image.get("width"),
                image.get("height"),
                source_size,
                source_mtime_ns,
                source_sha,
                "none",
                source_state,
                description,
                _dump_json(flags),
                _dump_json(extra),
                editor,
                modified_at,
                image.get("source_label_path"),
                image.get("source_label_format"),
            ),
        )
        target_image_id = int(cursor.lastrowid)
        if source_state != "unlabeled":
            # Preserve the source triage state as the initial target state;
            # the annotation save below runs with sync_state=False, so this is
            # the only audit row written for the transferred image.
            triage.append_audit(
                connection,
                image_id=target_image_id,
                from_state="",
                to_state=source_state,
                rel_path=target_rel,
                editor="",
                reason="inbox_transfer",
                source="import",
                created_at=at,
            )
        new_annotation = ImageAnnotation(
            shapes=shapes,
            flags=flags,
            tags=list(annotation.tags),
            description=description,
            split="none",
            relations=relations,
            extra=extra,
            editor=editor,
            modified_at=modified_at,
        )
        ctx.target_repo.save_annotation(
            target_image_id, new_annotation, sync_state=False
        )
    return target_image_id, category_changes


# ---------------------------------------------------------------------------
# source snapshot / restore / delete helpers
# ---------------------------------------------------------------------------
def _snapshot_source(ctx, source_id: int, image_row: dict) -> dict:
    """Capture every row a hard delete would cascade away (for rollback)."""

    objects = [
        dict(row)
        for row in ctx.source_db.query(
            "SELECT * FROM annotation_object WHERE image_id = ? ORDER BY id",
            (source_id,),
        )
    ]
    tags = [
        dict(row)
        for row in ctx.source_db.query(
            "SELECT * FROM image_tag WHERE image_id = ? "
            "ORDER BY sort_index, tag",
            (source_id,),
        )
    ]
    relations = [
        dict(row)
        for row in ctx.source_db.query(
            "SELECT * FROM object_relation WHERE image_id = ? ORDER BY id",
            (source_id,),
        )
    ]
    evaluation_images = [
        dict(row)
        for row in ctx.source_db.query(
            "SELECT * FROM evaluation_image WHERE image_id = ? ORDER BY run_id",
            (source_id,),
        )
    ]
    evaluation_predictions = [
        dict(row)
        for row in ctx.source_db.query(
            "SELECT * FROM evaluation_prediction WHERE image_id = ? "
            "ORDER BY run_id, sort_index",
            (source_id,),
        )
    ]
    audit = []
    if ctx.source_db.has_column("image_file", "state"):
        audit = [
            dict(row)
            for row in ctx.source_db.query(
                "SELECT * FROM image_state_audit WHERE image_id = ? "
                "ORDER BY id",
                (source_id,),
            )
        ]
    return {
        "image": dict(image_row),
        "objects": objects,
        "tags": tags,
        "relations": relations,
        "audit": audit,
        "evaluation_images": evaluation_images,
        "evaluation_predictions": evaluation_predictions,
    }


def _restore_source_row(ctx, snapshot: dict) -> None:
    """Re-insert the snapshot's image/annotation/evaluation rows (one tx)."""

    image = dict(snapshot["image"])
    columns = (
        "dataset_id",
        "rel_path",
        "file_name",
        "ext",
        "width",
        "height",
        "size_bytes",
        "mtime_ns",
        "content_sha256",
        "split",
        "description",
        "flags_json",
        "extra_json",
        "editor",
        "modified_at",
        "import_session_id",
        "imported_at",
        "updated_at",
        "is_deleted",
        "deleted_at",
        "source_label_path",
        "source_label_format",
    )
    if "state" in image:
        columns = columns + ("state",)
    placeholders = ", ".join("?" for _ in columns)
    with ctx.source_db.transaction() as connection:
        try:
            cursor = connection.execute(
                f"INSERT INTO image_file ({', '.join(columns)}) "
                f"VALUES ({placeholders})",
                tuple(image.get(column) for column in columns),
            )
        except sqlite3.IntegrityError:
            # The snapshot's import session may no longer exist; the image
            # itself must still be restored.
            values = [
                None if column == "import_session_id" else image.get(column)
                for column in columns
            ]
            cursor = connection.execute(
                f"INSERT INTO image_file ({', '.join(columns)}) "
                f"VALUES ({placeholders})",
                tuple(values),
            )
        new_image_id = int(cursor.lastrowid)
        audit_rows = snapshot.get("audit") or []
        if audit_rows and new_image_id != int(image["id"]):
            # The restored row got a fresh id (SQLite reused no deleted slot):
            # append copies of the image's triage trail so the recovered image
            # keeps its state_since/history.  The originals stay untouched
            # under the old id because the audit table is append-only.
            for audit_row in audit_rows:
                triage.append_audit(
                    connection,
                    image_id=new_image_id,
                    from_state=audit_row["from_state"],
                    to_state=audit_row["to_state"],
                    rel_path=(
                        audit_row.get("rel_path")
                        or image.get("rel_path")
                        or ""
                    ),
                    editor=audit_row["editor"],
                    reason=audit_row["reason"],
                    source=audit_row["source"],
                    created_at=audit_row["created_at"],
                )
        object_map: dict[int, int] = {}
        for obj in snapshot.get("objects", []):
            object_cursor = connection.execute(
                "INSERT INTO annotation_object "
                "(uuid, image_id, category_id, shape_type, sort_index, "
                " points_json, score, group_id, difficult, direction, "
                " description, review_status, source, source_model, "
                " attributes_json, flags_json, kie_linking_json, "
                " extra_json, created_at, updated_at, is_deleted) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "        ?, ?, ?, ?, ?)",
                (
                    obj["uuid"],
                    new_image_id,
                    obj["category_id"],
                    obj["shape_type"],
                    obj["sort_index"],
                    obj["points_json"],
                    obj["score"],
                    obj["group_id"],
                    obj["difficult"],
                    obj["direction"],
                    obj["description"],
                    obj["review_status"],
                    obj["source"],
                    obj["source_model"],
                    obj["attributes_json"],
                    obj["flags_json"],
                    obj["kie_linking_json"],
                    obj["extra_json"],
                    obj["created_at"],
                    obj["updated_at"],
                    obj["is_deleted"],
                ),
            )
            object_map[int(obj["id"])] = int(object_cursor.lastrowid)
        for tag in snapshot.get("tags", []):
            connection.execute(
                "INSERT OR IGNORE INTO image_tag (image_id, tag, sort_index) "
                "VALUES (?, ?, ?)",
                (new_image_id, tag["tag"], tag["sort_index"]),
            )
        for relation in snapshot.get("relations", []):
            subject = object_map.get(int(relation["subject_object_id"]))
            target = object_map.get(int(relation["object_object_id"]))
            if subject is None or target is None:
                continue
            connection.execute(
                "INSERT OR IGNORE INTO object_relation "
                "(image_id, subject_object_id, object_object_id, label, "
                " score, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    new_image_id,
                    subject,
                    target,
                    relation["label"],
                    relation["score"],
                    relation["created_at"],
                ),
            )
        for row in snapshot.get("evaluation_images", []):
            try:
                connection.execute(
                    "INSERT OR IGNORE INTO evaluation_image "
                    "(run_id, image_id, status, error, object_count, "
                    " duration_ms, result_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        row["run_id"],
                        new_image_id,
                        row["status"],
                        row["error"],
                        row["object_count"],
                        row["duration_ms"],
                        row["result_json"],
                    ),
                )
            except sqlite3.IntegrityError:
                continue
        for row in snapshot.get("evaluation_predictions", []):
            try:
                connection.execute(
                    "INSERT OR IGNORE INTO evaluation_prediction "
                    "(run_id, image_id, sort_index, label, score, "
                    " shape_type, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        row["run_id"],
                        new_image_id,
                        row["sort_index"],
                        row["label"],
                        row["score"],
                        row["shape_type"],
                        row["payload_json"],
                    ),
                )
            except sqlite3.IntegrityError:
                continue


def _restore_source_file(
    source_file: Path | None, target_file: Path | None, expected_sha: str
) -> None:
    """Restore a deleted source file from the verified target copy."""

    if source_file is None:
        raise InboxTransferError("source file path is unknown")
    if source_file.exists():
        return
    if target_file is None or not target_file.is_file():
        raise InboxTransferError(
            f"target copy is missing, cannot restore {source_file}"
        )
    try:
        source_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target_file, source_file)
    except OSError as error:
        raise InboxTransferError(
            f"cannot restore source file {source_file}: {error}"
        ) from error
    if expected_sha and sha256_file(source_file) != expected_sha:
        with contextlib.suppress(OSError):
            source_file.unlink()
        raise InboxTransferError(
            f"restored source file SHA-256 mismatch: {source_file}"
        )


def _purge_source_row(ctx, source_id: int) -> None:
    with ctx.source_db.transaction():
        if not ctx.source_repo.purge_image(source_id):
            raise InboxTransferError(
                f"source image row disappeared before it could be removed: "
                f"{source_id}"
            )


def _delete_source_file(source_file: Path) -> None:
    try:
        os.unlink(source_file)
    except FileNotFoundError as error:
        raise InboxTransferError(
            f"source image file is missing: {source_file}"
        ) from error
    except OSError as error:
        raise InboxTransferError(
            f"cannot remove source image file {source_file}: {error}"
        ) from error


def _delete_target_file(target_file: Path) -> None:
    try:
        os.unlink(target_file)
    except FileNotFoundError:
        return


def _purge_target_row(ctx, target_image_id: int) -> bool:
    with ctx.target_db.transaction() as connection:
        cursor = connection.execute(
            "DELETE FROM image_file WHERE id = ? AND dataset_id = ?",
            (target_image_id, ctx.target_repo.dataset_id),
        )
        return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# per-image execution
# ---------------------------------------------------------------------------
def _ledger_entry(
    ctx: _ExecutionContext,
    item: TransferItem,
    *,
    image: dict,
    target_image_id: int,
    target_rel: str,
    source_rel: str,
    source_sha: str,
    transfer_uuid: str,
    created_at: str,
    object_count: int,
) -> dict:
    source_file_name = str(
        image.get("file_name") or PurePosixPath(source_rel).name
    )
    note = ""
    if item.conflict:
        note = f"conflict={item.conflict}; policy={ctx.conflict_policy}"
    details = {
        "conflict_policy": ctx.conflict_policy,
        "conflict": item.conflict,
        "conflict_detail": item.conflict_detail,
        "object_count": int(object_count),
        "source_file_name": source_file_name,
        "target_file_name": PurePosixPath(target_rel).name,
        "source_root": str(ctx.source_root),
        "target_root": str(ctx.target_root),
        "source_retained": ctx.mode == MODE_COPY,
        "source_label_path": image.get("source_label_path") or "",
        "source_label_format": image.get("source_label_format") or "",
    }
    return {
        "transfer_uuid": transfer_uuid,
        "created_at": created_at,
        "operator_id": ctx.operator_id,
        "operator_name": ctx.operator_name or "",
        "source_dataset_uuid": ctx.source_dataset_uuid,
        "source_db_path": ctx.source_db_path,
        "source_image_id": int(item.source_id),
        "source_rel_path": source_rel,
        "source_file_name": source_file_name,
        "content_sha256": source_sha,
        "target_dataset_uuid": ctx.target_dataset_uuid,
        "target_db_path": ctx.target_db_path,
        "target_image_id": int(target_image_id),
        "target_rel_path": target_rel,
        "mode": ctx.mode,
        "result": STATUS_MOVED if ctx.mode == MODE_MOVE else STATUS_COPIED,
        "note": note,
        "details_json": _dump_json(details),
    }


def _rollback_one(ctx: _ExecutionContext, state: dict) -> list[str]:
    """Undo one failed image; return human-readable rollback problems."""

    notes: list[str] = []
    transfer_uuid = state["transfer_uuid"]
    source_restored = True
    if state.get("source_row_deleted") or state.get("source_file_deleted"):
        if state.get("source_file_deleted"):
            try:
                _restore_source_file(
                    state.get("source_file"),
                    state.get("target_file"),
                    state.get("source_sha", ""),
                )
            except Exception as error:  # noqa: BLE001 - collected in note
                notes.append(f"恢复源文件失败：{_error_message(error)}")
                source_restored = False
        if state.get("source_row_deleted"):
            snapshot = state.get("source_snapshot")
            if snapshot is None:
                notes.append("缺少源记录快照，无法恢复源记录")
                source_restored = False
            else:
                try:
                    _restore_source_row(ctx, snapshot)
                    state["source_row_deleted"] = False
                except Exception as error:  # noqa: BLE001
                    notes.append(f"恢复源记录失败：{_error_message(error)}")
                    source_restored = False
    if not source_restored:
        # The target copy + ledger are now the only complete record; keep
        # them so the image is never lost, and tell the operator.
        state["kept_target"] = True
        return notes

    if state.get("ledger_inserted") and ctx.ledger is not None:
        try:
            _delete_ledger_row(ctx.ledger, transfer_uuid)
            state["ledger_inserted"] = False
            ctx.ledger_kept = max(0, ctx.ledger_kept - 1)
        except Exception as error:  # noqa: BLE001
            notes.append(f"删除台账失败：{_error_message(error)}")
            state["ledger_retained"] = True

    row_removed = not state.get("target_row_written")
    if state.get("target_row_written") and state.get("target_image_id"):
        try:
            _purge_target_row(ctx, int(state["target_image_id"]))
            state["target_row_written"] = False
            row_removed = True
        except Exception as error:  # noqa: BLE001
            notes.append(f"回滚目标记录失败：{_error_message(error)}")
            row_removed = False

    if row_removed:
        target_file = state.get("target_file")
        if state.get("target_file_published") and target_file is not None:
            try:
                _delete_target_file(target_file)
                state["target_file_published"] = False
            except Exception as error:  # noqa: BLE001
                notes.append(f"回滚目标文件失败：{_error_message(error)}")
        try:
            _rollback_target_categories(
                ctx, state.get("category_changes") or []
            )
        except Exception as error:  # noqa: BLE001
            notes.append(f"回滚目标类别失败：{_error_message(error)}")
        for folder in reversed(state.get("created_dirs") or []):
            with contextlib.suppress(OSError):
                folder.rmdir()
    else:
        notes.append("目标记录回滚失败，已保留目标文件以保持一致")
    return notes


def _execute_one(item: TransferItem, ctx: _ExecutionContext) -> TransferResult:
    transfer_uuid = uuid.uuid4().hex
    created_at = _now()
    state = {
        "transfer_uuid": transfer_uuid,
        "source_file": None,
        "target_file": None,
        "source_sha": "",
        "source_snapshot": None,
        "target_image_id": None,
        "target_row_written": False,
        "target_file_published": False,
        "ledger_inserted": False,
        "source_row_deleted": False,
        "source_file_deleted": False,
        "category_changes": [],
        "created_dirs": [],
        "kept_target": False,
        "ledger_retained": False,
    }
    try:
        if ctx.ledger is None:
            raise InboxTransferError(
                ctx.ledger_error or "transfer ledger is unavailable"
            )
        image = ctx.source_repo.get_image(item.source_id)
        if image is None:
            raise InboxTransferError(
                f"source image is not an active image: {item.source_id}"
            )
        source_rel = _safe_rel_path(image["rel_path"])
        if item.source_rel_path:
            planned_rel = _safe_rel_path(item.source_rel_path)
            if planned_rel != source_rel:
                raise InboxTransferError(
                    "source image path changed since planning: "
                    f"{item.source_rel_path!r} -> {source_rel!r}"
                )
        source_file = _locate_source_file(ctx.source_root, source_rel)
        state["source_file"] = source_file
        source_sha = sha256_file(source_file)
        state["source_sha"] = source_sha
        expected_sha = str(
            item.content_sha256 or image.get("content_sha256") or ""
        ).strip().lower()
        if expected_sha and expected_sha != source_sha:
            raise InboxTransferError(
                "source file content does not match the planned SHA-256: "
                f"{source_rel}"
            )
        stat = source_file.stat()
        source_size = image.get("size_bytes")
        if source_size is None:
            source_size = stat.st_size
        source_mtime_ns = image.get("mtime_ns")
        if source_mtime_ns is None:
            source_mtime_ns = stat.st_mtime_ns
        annotation = ctx.source_repo.load_annotation(item.source_id)
        if ctx.mode == MODE_MOVE:
            state["source_snapshot"] = _snapshot_source(
                ctx, item.source_id, image
            )

        target_rel = _safe_rel_path(item.target_rel_path or source_rel)
        if ctx.target_repo.find_image(target_rel) is not None:
            raise InboxTransferError(
                "target dataset already has an active image at "
                f"{target_rel}"
            )
        if _disk_has(ctx.target_root, target_rel):
            raise InboxTransferError(
                f"target folder already has a file at {target_rel}"
            )
        target_file = ctx.target_root / target_rel
        state["target_file"] = target_file

        # 1) verified temp copy, published without overwriting
        state["created_dirs"] = _create_parent_dirs(
            ctx.target_root, target_file.parent
        )
        _copy_source_to_target(source_file, target_file, source_sha)
        state["target_file_published"] = True

        # 2) target DB: image + annotation/tags/relations/categories (one tx)
        target_image_id, category_changes = _write_target_image(
            ctx,
            target_rel=target_rel,
            source_rel=source_rel,
            image=image,
            annotation=annotation,
            source_sha=source_sha,
            source_size=int(source_size),
            source_mtime_ns=int(source_mtime_ns),
            transfer_uuid=transfer_uuid,
            at=created_at,
        )
        state["target_image_id"] = target_image_id
        state["target_row_written"] = True
        state["category_changes"] = category_changes

        # 3) ledger row (own commit)
        entry = _ledger_entry(
            ctx,
            item,
            image=image,
            target_image_id=target_image_id,
            target_rel=target_rel,
            source_rel=source_rel,
            source_sha=source_sha,
            transfer_uuid=transfer_uuid,
            created_at=created_at,
            object_count=len(annotation.shapes),
        )
        _insert_ledger_row(ctx.ledger, entry)
        state["ledger_inserted"] = True
        ctx.ledger_kept += 1

        # 4) move: hard-delete the source row, then unlink the source file
        if ctx.mode == MODE_MOVE:
            _purge_source_row(ctx, item.source_id)
            state["source_row_deleted"] = True
            _delete_source_file(source_file)
            state["source_file_deleted"] = True

        status = STATUS_MOVED if ctx.mode == MODE_MOVE else STATUS_COPIED
        return TransferResult(
            source_id=int(item.source_id),
            source_rel_path=source_rel,
            target_rel_path=target_rel,
            transfer_uuid=transfer_uuid,
            status=status,
        )
    except Exception as error:  # noqa: BLE001 - per-image result
        notes = _rollback_one(ctx, state)
        message = _error_message(error)
        if notes:
            message += "；回滚未完全成功：" + "；".join(notes)
        retained_uuid = ""
        if (
            state.get("kept_target") or state.get("ledger_retained")
        ) and state.get("ledger_inserted"):
            retained_uuid = transfer_uuid
        return TransferResult(
            source_id=int(item.source_id),
            source_rel_path=item.source_rel_path or "",
            target_rel_path=item.target_rel_path or "",
            transfer_uuid=retained_uuid,
            status=STATUS_ERROR,
            error=message,
        )


# ---------------------------------------------------------------------------
# public execution / ledger reads
# ---------------------------------------------------------------------------
def execute_inbox_transfer(
    plan,
    *,
    operator_id=None,
    operator_name: str = "",
    platform_db_path=None,
    progress=None,
) -> TransferReport:
    """Execute a :class:`TransferPlan`, one image at a time.

    ``results`` contains executed items and skipped conflict items in the
    requested order; a skipped item has ``status='skipped'`` and an empty
    ``transfer_uuid``.  ``progress(done, total)`` is called 0-based before each
    executed item and once with ``(total, total)``; ``total`` is
    ``len(plan.items)`` (skipped conflicts are not executed).

    If the platform ledger cannot even be opened/upgraded, every planned item
    is reported as an error with no side effects.  Otherwise each image is
    rolled back independently when any step fails.
    """

    if not isinstance(plan, TransferPlan):
        raise InboxTransferError("plan must be a TransferPlan")
    mode = plan.mode
    policy = plan.conflict_policy
    if mode not in MODES:
        raise InboxTransferError(f"unsupported transfer mode: {mode!r}")
    if policy not in CONFLICT_POLICIES:
        raise InboxTransferError(
            f"unsupported conflict policy: {policy!r}"
        )
    source_db_path = _abs_path(plan.source_db_path)
    target_db_path = _abs_path(plan.target_db_path)
    if not osp.isfile(source_db_path):
        raise InboxTransferError(
            f"source dataset database does not exist: {source_db_path}"
        )
    if not osp.isfile(target_db_path):
        raise InboxTransferError(
            f"target dataset database does not exist: {target_db_path}"
        )
    if _same_path(source_db_path, target_db_path):
        raise InboxTransferError(
            "source and target datasets must be different databases"
        )
    source_root = Path(source_db_path).parent
    target_root = Path(target_db_path).parent
    items = list(plan.items or ())
    skipped_items = list(plan.skipped or ())
    order = tuple(getattr(plan, "_requested_order", ()) or ())

    skipped_results = [
        TransferResult(
            source_id=int(item.source_id),
            source_rel_path=item.source_rel_path,
            target_rel_path=item.target_rel_path,
            transfer_uuid="",
            status=STATUS_SKIPPED,
            error=item.conflict_detail or "conflict",
        )
        for item in skipped_items
    ]

    def _order_results(executed):
        executed_by_id = {}
        for result in executed:
            executed_by_id.setdefault(result.source_id, result)
        skipped_by_id = {}
        for result in skipped_results:
            skipped_by_id.setdefault(result.source_id, result)
        ordered = []
        for source_id in order:
            result = executed_by_id.pop(source_id, None)
            if result is None:
                result = skipped_by_id.pop(source_id, None)
            if result is not None:
                ordered.append(result)
        ordered.extend(executed_by_id.values())
        ordered.extend(skipped_by_id.values())
        return ordered

    def _report(results, target_name, ledger_count):
        return TransferReport(
            mode=mode,
            target_name=target_name,
            target_root=str(target_root),
            results=results,
            moved=sum(1 for r in results if r.status == STATUS_MOVED),
            copied=sum(1 for r in results if r.status == STATUS_COPIED),
            skipped=sum(1 for r in results if r.status == STATUS_SKIPPED),
            failed=sum(1 for r in results if r.status == STATUS_ERROR),
            ledger_count=ledger_count,
        )

    target_name = str(plan.target_name or target_root.name or "dataset")
    if not items:
        if progress is not None:
            progress(0, 0)
        return _report(_order_results([]), target_name, 0)

    ledger, ledger_error = _open_platform_ledger(platform_db_path)
    if ledger is None:
        # No ledger, no transfer: never move/copy an image without provenance.
        failed_results = [
            TransferResult(
                source_id=int(item.source_id),
                source_rel_path=item.source_rel_path,
                target_rel_path=item.target_rel_path,
                transfer_uuid="",
                status=STATUS_ERROR,
                error=ledger_error or "transfer ledger is unavailable",
            )
            for item in items
        ]
        if progress is not None:
            for index in range(len(items)):
                progress(index, len(items))
            progress(len(items), len(items))
        return _report(_order_results(failed_results), target_name, 0)

    source_db = None
    target_db = None
    try:
        try:
            if mode == MODE_MOVE:
                source_db = DatasetDatabase.open(source_db_path)
            else:
                source_db = DatasetDatabase.open_for_reading(source_db_path)
        except Exception as error:  # noqa: BLE001
            raise InboxTransferError(
                f"cannot open source dataset {source_db_path}: {error}"
            ) from error
        try:
            source_repo = DatasetRepository(source_db)
        except Exception as error:  # noqa: BLE001
            raise InboxTransferError(
                f"source is not a usable dataset: {error}"
            ) from error
        try:
            target_db = DatasetDatabase.open(target_db_path)
        except Exception as error:  # noqa: BLE001
            raise InboxTransferError(
                f"cannot open target dataset {target_db_path}: {error}"
            ) from error
        try:
            target_repo = DatasetRepository(target_db)
        except Exception as error:  # noqa: BLE001
            raise InboxTransferError(
                f"target is not a usable dataset: {error}"
            ) from error
        source_dataset = source_repo.dataset()
        target_dataset = target_repo.dataset()
        target_name = str(
            target_dataset.get("name")
            or plan.target_name
            or target_root.name
            or "dataset"
        )
        ctx = _ExecutionContext(
            mode=mode,
            conflict_policy=policy,
            source_root=source_root,
            target_root=target_root,
            source_db=source_db,
            target_db=target_db,
            source_repo=source_repo,
            target_repo=target_repo,
            source_dataset_uuid=str(source_dataset.get("uuid") or ""),
            target_dataset_uuid=str(target_dataset.get("uuid") or ""),
            source_db_path=source_db_path,
            target_db_path=target_db_path,
            operator_id=operator_id,
            operator_name=operator_name or "",
            ledger=ledger,
            ledger_error=ledger_error,
        )
        executed: list[TransferResult] = []
        total = len(items)
        for index, item in enumerate(items):
            if progress is not None:
                progress(index, total)
            executed.append(_execute_one(item, ctx))
        if progress is not None:
            progress(total, total)
        return _report(
            _order_results(executed), target_name, ctx.ledger_kept
        )
    finally:
        for database in (source_db, target_db):
            if database is not None:
                with contextlib.suppress(Exception):
                    database.close()
        with contextlib.suppress(Exception):
            ledger.close()


def list_transfers(
    *,
    platform_db_path=None,
    source_db_path=None,
    target_db_path=None,
    limit: int | None = 200,
) -> list[dict]:
    """Return ledger rows, newest first.

    ``source_db_path``/``target_db_path`` filter case-insensitively (paths are
    normalized first; empty values mean "no filter").  A missing platform
    database yields ``[]`` without creating a file.  Every returned dict has
    all table columns plus a parsed ``details`` object.
    """

    count = None
    if limit is not None:
        try:
            count = int(limit)
        except (TypeError, ValueError):
            return []
        if count <= 0:
            return []
    target = (
        _default_platform_db_path()
        if platform_db_path is None
        else platform_db_path
    )
    target = _abs_path(target)
    if not osp.isfile(target):
        return []
    clauses: list[str] = []
    parameters: list = []
    if source_db_path is not None and str(source_db_path).strip():
        clauses.append("source_db_path = ? COLLATE NOCASE")
        parameters.append(_abs_path(source_db_path))
    if target_db_path is not None and str(target_db_path).strip():
        clauses.append("target_db_path = ? COLLATE NOCASE")
        parameters.append(_abs_path(target_db_path))
    sql = "SELECT * FROM inbox_transfer"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC"
    if count is not None:
        sql += " LIMIT ?"
        parameters.append(count)
    try:
        connection = sqlite3.connect(target, timeout=5.0)
    except sqlite3.Error as error:
        raise InboxTransferError(
            f"cannot open the transfer ledger database {target}: {error}"
        ) from error
    try:
        connection.row_factory = sqlite3.Row
        with contextlib.suppress(sqlite3.Error):
            connection.execute("PRAGMA busy_timeout = 5000")
        _ensure_ledger_schema(connection)
        rows = connection.execute(sql, tuple(parameters)).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            raw = item.get("details_json") or "{}"
            try:
                details = json.loads(raw)
            except (TypeError, ValueError):
                details = {}
            item["details"] = details if isinstance(details, dict) else {}
            results.append(item)
        return results
    except InboxTransferError:
        raise
    except Exception as error:  # noqa: BLE001 - surfaced with context
        raise InboxTransferError(
            f"cannot read the transfer ledger {target}: {error}"
        ) from error
    finally:
        connection.close()
