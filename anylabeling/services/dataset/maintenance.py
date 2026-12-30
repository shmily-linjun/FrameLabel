"""Qt-free dataset maintenance use cases (T36).

Centralizes multi-step filesystem + dataset DB + registry maintenance for:

* moving images to the recycle bin (batch and current-image core);
* restoring trashed images and permanently purging/emptying the recycle bin;
* moving images between folders inside/outside the dataset (with legacy sidecar
  move support kept compatible);
* dataset deletion (backup -> staging -> registry delete -> commit cleanup).

Why compensating transactions are needed
----------------------------------------
Python's stdlib ``sqlite3`` provides atomic transactions for one SQLite file and
``shutil.move``/``shutil.rmtree`` provide filesystem operations, but no stdlib
mechanism provides one ACID transaction spanning NTFS, ``xanylabeling.db`` and
machine-level ``platform.db`` (the latter commits via its own connections in
``RegistryStore``).  This module therefore keeps invariants by pairing:

* ``repository.db.transaction()`` for atomic multi-row DB writes;
* reversible same-volume staging (``shutil.move`` into a sibling staging path)
  before irreversible unlink/rmtree, and ``registry.mark_deleted`` before
  cleaning up staged files;
* per-file compensating rollback when the DB step fails after files moved.

Permissions / read-only guards
------------------------------
Callers pass a pure :class:`MaintenanceGuard` (no QWidget or view import).
Guards are checked at the start of every public service entry point, so bypassing
the dialog/button checks and calling the service directly cannot write to a
read-only dataset, skip required login / password re-authentication, or delete a
dataset that is open in another reported root.

i18n boundary
-------------
The service returns machine-readable ``code`` values plus raw ``detail`` strings
and never imports Qt or calls ``tr``.  View layers map ``code`` back to their
existing translated literals so no new ``.ts`` context entries are needed.

Audit boundary
--------------
Dataset deletion audit goes through ``RegistryStore.mark_deleted`` (which writes
both ``dataset_registry`` state and a ``dataset_registry_event`` row in
``platform.db``) plus the application log.  Image-level maintenance deliberately
does NOT write synthetic rows into ``image_state_audit``: that table's
``from_state``/``to_state`` CHECK constraints restrict it to triage workflow
states, and existing repository soft-delete/purge contracts are unchanged.
"""

from __future__ import annotations

import logging
import os
import os.path as osp
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .connection import DatasetDatabase
from .errors import DatasetError

logger = logging.getLogger(__name__)


class MaintenanceError(DatasetError):
    """Failure raised by a dataset maintenance use case.

    Attributes:
        code: Machine-readable reason (e.g. ``"read_only"``, ``"backup_failed"``,
            ``"delete_failed"``).  Views map this to existing ``tr`` literals.
        detail: Raw underlying error text (untranslated diagnostic).
        backup_path: Backup file path to surface to the operator, if created.
        rollback_errors: Messages from failed compensating rollbacks.
    """

    def __init__(
        self,
        message: str = "",
        code: str = "",
        *,
        detail: str = "",
        backup_path: str = "",
        rollback_errors: Iterable[str] = (),
    ) -> None:
        self.code = code
        self.detail = detail
        self.backup_path = backup_path
        self.rollback_errors = tuple(rollback_errors)
        super().__init__(message or detail or code or "dataset maintenance failed")


@dataclass(frozen=True)
class MaintenanceGuard:
    """Pure pre-confirmed permission / read-only context for maintenance calls.

    Views still run their own UI prompts (login dialogs, status hints,
    QMessageBox confirmations) before calling; the service re-checks this guard
    so direct service calls cannot bypass it.
    """

    read_only: bool = False
    operator_id: int | None = None
    operator_name: str = ""
    require_login: bool = False
    reauthenticated: bool = False
    require_reauth: bool = False
    open_dataset_roots: tuple[str, ...] = ()

    def check(
        self,
        *,
        require_login: bool | None = None,
        require_reauth: bool | None = None,
        target_roots: Iterable[str | Path] = (),
    ) -> None:
        if self.read_only:
            raise MaintenanceError("dataset is read-only", code="read_only")
        need_login = self.require_login if require_login is None else require_login
        if need_login and self.operator_id is None:
            raise MaintenanceError("operator login required", code="login_required")
        need_reauth = (
            self.require_reauth if require_reauth is None else require_reauth
        )
        if need_reauth and not self.reauthenticated:
            raise MaintenanceError(
                "password re-authentication required", code="reauth_required"
            )
        normalized_targets = {
            _norm_path(str(p)) for p in target_roots if str(p or "")
        }
        if normalized_targets and self.open_dataset_roots:
            open_roots = {
                _norm_path(p) for p in self.open_dataset_roots if str(p or "")
            }
            if normalized_targets & open_roots:
                raise MaintenanceError(
                    "dataset is open in a window", code="dataset_open"
                )


@dataclass
class MaintenanceItemResult:
    """Outcome of one image/item inside a maintenance batch."""

    key: Any
    ok: bool = False
    code: str = ""
    detail: str = ""
    image_id: int | None = None
    source_path: str = ""
    target_path: str = ""
    keep_in_dataset: bool = True
    rollback_errors: tuple[str, ...] = ()


@dataclass
class MaintenanceBatchResult:
    """Ordered per-item outcomes (1:1 with requested items after deduplication)."""

    items: list[MaintenanceItemResult] = field(default_factory=list)
    backup_path: str = ""

    @property
    def succeeded(self) -> list[MaintenanceItemResult]:
        return [item for item in self.items if item.ok]

    @property
    def failed(self) -> list[MaintenanceItemResult]:
        return [item for item in self.items if not item.ok]

    @property
    def moved_count(self) -> int:
        return len(self.succeeded)

    @property
    def changed(self) -> bool:
        return any(item.ok and item.code != "same_path" for item in self.items)

    @property
    def moved_paths(self) -> list[str]:
        return [
            item.source_path
            for item in self.items
            if item.ok and item.code != "same_path"
        ]


def _norm_path(path: str) -> str:
    return osp.normcase(osp.abspath(str(path)))


def _is_within(child: str | Path, parent: str | Path) -> bool:
    child_n = _norm_path(str(child))
    parent_n = _norm_path(str(parent))
    try:
        return osp.commonpath([child_n, parent_n]) == parent_n
    except ValueError:
        return False


def _default_sidecar_path(file_path: str) -> str:
    return osp.splitext(file_path)[0] + ".json"


def _mkdirs_tracked(directory: Path) -> list[Path]:
    """Create ``directory`` parents and return newly created dirs (top-down)."""

    missing: list[Path] = []
    probe = directory
    while True:
        try:
            exists = probe.exists()
        except OSError:
            exists = False
        if exists:
            break
        missing.append(probe)
        if probe.parent == probe:
            break
        probe = probe.parent
    directory.mkdir(parents=True, exist_ok=True)
    missing.reverse()
    return missing


def _rmdir_quiet(directories: Iterable[Path]) -> None:
    for directory in reversed(list(directories)):
        try:
            directory.rmdir()
        except OSError:
            pass


def _move_back(target: Path, source: Path, errors: list[str]) -> bool:
    """Compensate a moved file/directory ``source -> target`` back to ``source``."""

    try:
        if target.exists() and not source.exists():
            source.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(source))
        return True
    except Exception as exc:  # noqa: BLE001 - report rollback failure explicitly
        errors.append(f"{target} -> {source}: {exc}")
        return False


# ---------------------------------------------------------------------------
# 1. Move images to the recycle bin (FS move to .trash + soft-delete + rollback)
# ---------------------------------------------------------------------------


def move_images_to_trash_fs(
    repository,
    root: str | Path,
    paths: Iterable[str | Path],
    *,
    guard: MaintenanceGuard,
) -> MaintenanceBatchResult:
    """Move active dataset images into ``<root>/.trash/<image_id>/`` and soft-delete.

    Source sidecar JSON files are intentionally left untouched (fork.118
    DB-only semantics).  Duplicate input paths are ignored.  Per-image failures
    do not abort the batch; moved file + DB failure rolls the file back.
    """

    guard.check()

    root_path = Path(root)
    batch = MaintenanceBatchResult()
    seen: set[str] = set()

    for raw_path in paths:
        image_path = Path(str(raw_path))
        key = _norm_path(str(image_path))
        if key in seen:
            continue
        seen.add(key)

        if not _is_within(image_path, root_path):
            batch.items.append(
                MaintenanceItemResult(
                    key=str(raw_path),
                    ok=False,
                    code="outside_dataset",
                    source_path=str(image_path),
                )
            )
            continue
        relative = osp.relpath(str(image_path), str(root_path)).replace(os.sep, "/")
        try:
            image = repository.find_image(relative)
        except Exception as exc:  # noqa: BLE001 - reject bad rel paths per item
            batch.items.append(
                MaintenanceItemResult(
                    key=str(raw_path),
                    ok=False,
                    code="not_in_dataset",
                    detail=str(exc),
                    source_path=str(image_path),
                )
            )
            continue
        if image is None:
            batch.items.append(
                MaintenanceItemResult(
                    key=str(raw_path),
                    ok=False,
                    code="not_in_dataset",
                    source_path=str(image_path),
                )
            )
            continue

        source = root_path / image["rel_path"]
        target = (
            root_path / ".trash" / str(image["id"]) / source.name
        )
        base_item = {
            "key": str(raw_path),
            "image_id": int(image["id"]),
            "source_path": str(source),
            "target_path": str(target),
        }
        if not source.is_file():
            batch.items.append(
                MaintenanceItemResult(
                    **base_item, ok=False, code="file_missing"
                )
            )
            continue
        if target.exists():
            batch.items.append(
                MaintenanceItemResult(
                    **base_item, ok=False, code="already_in_trash"
                )
            )
            continue

        created: list[Path] = []
        try:
            created = _mkdirs_tracked(target.parent)
            shutil.move(str(source), str(target))
            with repository.db.transaction():
                deleted = repository.delete_image(int(image["id"]))
                if not deleted:
                    raise MaintenanceError("soft delete rejected")
        except Exception as exc:  # noqa: BLE001 - roll back this image
            rb_errors: list[str] = []
            _move_back(target, source, rb_errors)
            _rmdir_quiet(created)
            detail = str(exc)
            if rb_errors:
                detail += "; rollback failed: " + "; ".join(rb_errors)
            batch.items.append(
                MaintenanceItemResult(
                    **base_item,
                    ok=False,
                    code="move_failed",
                    detail=detail,
                    rollback_errors=tuple(rb_errors),
                )
            )
            continue

        batch.items.append(MaintenanceItemResult(**base_item, ok=True, code="moved"))

    return batch


def move_one_image_to_trash_fs(
    repository,
    root: str | Path,
    image_id: int,
    *,
    guard: MaintenanceGuard,
) -> MaintenanceItemResult:
    """Core single-image move-to-trash used by the open image delete action."""

    guard.check()  # raises MaintenanceError on read_only / login guard failure
    root_path = Path(root)
    image = repository.get_image(image_id, include_deleted=False)
    if image is None:
        return MaintenanceItemResult(key=image_id, ok=False, code="not_found")
    source = root_path / image["rel_path"]
    target = root_path / ".trash" / str(image["id"]) / source.name
    base = {
        "key": image_id,
        "image_id": int(image["id"]),
        "source_path": str(source),
        "target_path": str(target),
    }
    if not source.is_file():
        return MaintenanceItemResult(**base, ok=False, code="file_missing")
    if target.exists():
        return MaintenanceItemResult(**base, ok=False, code="already_in_trash")

    created: list[Path] = []
    try:
        created = _mkdirs_tracked(target.parent)
        shutil.move(str(source), str(target))
        with repository.db.transaction():
            deleted = repository.delete_image(int(image["id"]))
            if not deleted:
                raise MaintenanceError("soft delete rejected")
    except Exception as exc:  # noqa: BLE001 - restore file on failure
        rb_errors: list[str] = []
        _move_back(target, source, rb_errors)
        _rmdir_quiet(created)
        detail = str(exc)
        if rb_errors:
            detail += "; rollback failed: " + "; ".join(rb_errors)
        return MaintenanceItemResult(
            **base,
            ok=False,
            code="move_failed",
            detail=detail,
            rollback_errors=tuple(rb_errors),
        )
    return MaintenanceItemResult(**base, ok=True, code="moved")


# ---------------------------------------------------------------------------
# 2. Recycle bin restore / purge / empty
# ---------------------------------------------------------------------------


def restore_trash_items(
    repository,
    root: str | Path,
    image_ids: Iterable[int],
    *,
    guard: MaintenanceGuard,
) -> MaintenanceBatchResult:
    """Restore soft-deleted images from ``.trash`` back to their original paths."""

    guard.check(require_login=True)  # hard login + read_only guard

    root_path = Path(root)
    batch = MaintenanceBatchResult()
    seen: set[int] = set()
    for raw_id in image_ids:
        image_id = int(raw_id)
        if image_id in seen:
            continue
        seen.add(image_id)
        image = repository.get_image(image_id, include_deleted=True)
        if image is None:
            batch.items.append(
                MaintenanceItemResult(
                    key=image_id,
                    image_id=image_id,
                    ok=False,
                    code="row_missing",
                )
            )
            continue
        source = (
            root_path
            / ".trash"
            / str(image_id)
            / Path(image["rel_path"]).name
        )
        target = root_path / image["rel_path"]
        base = {
            "key": image_id,
            "image_id": image_id,
            "source_path": str(source),
            "target_path": str(target),
        }
        if not source.is_file():
            batch.items.append(
                MaintenanceItemResult(
                    **base, ok=False, code="trash_file_missing"
                )
            )
            continue
        if target.exists():
            batch.items.append(
                MaintenanceItemResult(**base, ok=False, code="target_exists")
            )
            continue

        created: list[Path] = []
        try:
            created = _mkdirs_tracked(target.parent)
            shutil.move(str(source), str(target))
            with repository.db.transaction():
                restored = repository.restore_image(image_id)
                if not restored:
                    raise MaintenanceError("restore rejected")
        except Exception as exc:  # noqa: BLE001 - rollback file move
            rb_errors: list[str] = []
            _move_back(target, source, rb_errors)
            _rmdir_quiet(created)
            detail = str(exc)
            if rb_errors:
                detail += "; rollback failed: " + "; ".join(rb_errors)
            batch.items.append(
                MaintenanceItemResult(
                    **base,
                    ok=False,
                    code="restore_failed",
                    detail=detail,
                    rollback_errors=tuple(rb_errors),
                )
            )
            continue

        _rmdir_quiet([source.parent])
        batch.items.append(
            MaintenanceItemResult(**base, ok=True, code="restored")
        )

    return batch


def purge_trash_items(
    repository,
    root: str | Path,
    image_ids: Iterable[int],
    *,
    guard: MaintenanceGuard,
    backup: bool = False,
) -> MaintenanceBatchResult:
    """Permanently purge trashed rows and remove their ``.trash/<id>`` folders.

    Unlike the legacy DB-first + ``rmtree(ignore_errors=True)`` sequence, each
    item's ``.trash/<id>`` directory is first staged to a sibling directory
    inside ``.trash/.purge-staging-*`` (reversible same-volume move), the DB row
    is purged inside an atomic transaction, and only then is the staged
    directory removed.  If the DB purge fails/returns False, the transaction
    rolls back and the staged directory is moved back to ``.trash/<id>``.

    ``backup=True`` additionally runs a DB backup first and aborts all writes
    if the backup fails (off by default because routine recycle-bin purge UI
    never promises a backup file and repeated backups would grow unbounded).
    """

    guard.check(require_login=True)

    root_path = Path(root)
    batch = MaintenanceBatchResult()

    unique_ids: list[int] = []
    seen: set[int] = set()
    for raw_id in image_ids:
        image_id = int(raw_id)
        if image_id not in seen:
            seen.add(image_id)
            unique_ids.append(image_id)
    if not unique_ids:
        return batch

    if backup:
        try:
            batch.backup_path = str(
                backup_dataset_db(
                    repository.db, root_path, tag="trash-purge"
                )
            )
        except Exception as exc:  # noqa: BLE001 - backup failure aborts purge
            raise MaintenanceError(
                code="backup_failed",
                detail=str(exc),
                message=str(exc),
            ) from exc

    staging_root = (
        root_path / ".trash" / f".purge-staging-{uuid.uuid4().hex[:8]}"
    )
    try:
        for image_id in unique_ids:
            trash_dir = root_path / ".trash" / str(image_id)
            staged_dir = staging_root / str(image_id)
            staged = False
            try:
                row = repository.get_image(image_id, include_deleted=True)
                if row is None:
                    raise MaintenanceError("database row missing")
                if trash_dir.exists():
                    _mkdirs_tracked(staging_root)
                    shutil.move(str(trash_dir), str(staged_dir))
                    staged = True
                with repository.db.transaction():
                    purged = repository.purge_image(image_id)
                    if not purged:
                        raise MaintenanceError("database row purge rejected")
            except Exception as exc:  # noqa: BLE001 - rollback staged folder
                rb_errors: list[str] = []
                if staged:
                    _move_back(staged_dir, trash_dir, rb_errors)
                detail = str(exc)
                if rb_errors:
                    detail += "; rollback failed: " + "; ".join(rb_errors)
                batch.items.append(
                    MaintenanceItemResult(
                        key=image_id,
                        image_id=image_id,
                        ok=False,
                        code="purge_failed",
                        detail=detail,
                        source_path=str(trash_dir),
                        rollback_errors=tuple(rb_errors),
                    )
                )
                continue

            # Row is purged; remove staged files.  Any unremovable staging
            # leftovers are unreferenced by the DB and never listed in trash.
            shutil.rmtree(str(staged_dir), ignore_errors=True)
            batch.items.append(
                MaintenanceItemResult(
                    key=image_id,
                    image_id=image_id,
                    ok=True,
                    code="purged",
                    source_path=str(trash_dir),
                )
            )
    finally:
        try:
            staging_root.rmdir()
        except OSError:
            pass

    return batch


# ---------------------------------------------------------------------------
# 3. Move images between folders (legacy sidecar move + DB update + rollback)
# ---------------------------------------------------------------------------


def move_dataset_images(
    repository,
    root: str | Path | None,
    entries: Iterable[tuple[str, bool]],
    *,
    destination: str,
    guard: MaintenanceGuard,
    label_path_for: Callable[[str], str] | None = None,
) -> MaintenanceBatchResult:
    """Move image files (and legacy sidecar JSON) to ``destination``.

    ``entries`` is an iterable of ``(path, keep_in_dataset)``.  For
    ``keep_in_dataset=False`` (moved out of dataset root) the legacy soft-delete
    DB behavior is intentionally preserved per T36 criterion 2.  When
    ``repository`` is None or ``root`` is falsy, only the filesystem move runs
    (matching the legacy non-DB branch).

    ``label_path_for`` lets the caller supply its exact legacy label path rule
    (including ``host.output_dir`` handling); default is ``<stem>.json`` next
    to the image.
    """

    guard.check()
    label_fn = label_path_for or _default_sidecar_path
    batch = MaintenanceBatchResult()

    for raw_path, keep_flag in entries:
        path = str(raw_path)
        keep_in_dataset = bool(keep_flag)
        new_path = osp.join(str(destination), osp.basename(path))
        base = {
            "key": path,
            "source_path": path,
            "target_path": new_path,
            "keep_in_dataset": keep_in_dataset,
        }
        if osp.normcase(osp.abspath(path)) == osp.normcase(osp.abspath(new_path)):
            batch.items.append(
                MaintenanceItemResult(**base, ok=True, code="same_path")
            )
            continue

        old_label = str(label_fn(path))
        new_label = str(label_fn(new_path))
        label_needed = old_label != new_label and osp.exists(old_label)
        if osp.exists(new_path) or (
            label_needed and osp.exists(new_label)
        ):
            batch.items.append(
                MaintenanceItemResult(
                    **base, ok=False, code="target_exists", detail=new_path
                )
            )
            continue

        try:
            shutil.move(path, new_path)
            label_moved = False
            try:
                if label_needed:
                    shutil.move(old_label, new_label)
                    label_moved = True
                if repository is not None and root:
                    root_path = Path(root)
                    old_rel = osp.relpath(path, str(root_path)).replace(
                        os.sep, "/"
                    )
                    new_rel = osp.relpath(
                        new_path, str(root_path)
                    ).replace(os.sep, "/")
                    with repository.db.transaction():
                        image = repository.find_image(old_rel)
                        if image is None:
                            raise FileNotFoundError(old_rel)
                        if keep_in_dataset:
                            db_ok = repository.move_image(
                                int(image["id"]), new_rel
                            )
                        else:
                            db_ok = repository.delete_image(int(image["id"]))
                        if not db_ok:
                            raise MaintenanceError("database update rejected")
            except Exception as inner_exc:
                rb_errors: list[str] = []
                if label_moved:
                    _move_back(
                        Path(new_label), Path(old_label), rb_errors
                    )
                _move_back(Path(new_path), Path(path), rb_errors)
                detail = str(inner_exc)
                if rb_errors:
                    detail += "; rollback failed: " + "; ".join(rb_errors)
                batch.items.append(
                    MaintenanceItemResult(
                        **base,
                        ok=False,
                        code="move_failed",
                        detail=detail,
                        rollback_errors=tuple(rb_errors),
                    )
                )
                continue
        except Exception as outer_exc:  # noqa: BLE001 - e.g. shutil.move(image) failed
            # If image move failed before inner try began, image was not moved
            # (or shutil.move cleaned its temp); attempt compensating return.
            rb_errors = []
            _move_back(Path(new_path), Path(path), rb_errors)
            batch.items.append(
                MaintenanceItemResult(
                    **base,
                    ok=False,
                    code="move_failed",
                    detail=str(outer_exc),
                    rollback_errors=tuple(rb_errors),
                )
            )
            continue

        batch.items.append(
            MaintenanceItemResult(**base, ok=True, code="moved")
        )

    return batch


# ---------------------------------------------------------------------------
# 4. Dataset backup and deletion (backup -> staging -> registry -> cleanup)
# ---------------------------------------------------------------------------


def backup_dataset_db(
    db_or_path: DatasetDatabase | str | Path,
    root_path: str | Path,
    *,
    backup_dir: str | Path | None = None,
    tag: str = "delete",
) -> Path:
    """Create an online SQLite backup in ``<backup_dir>`` and return its path.

    Default ``backup_dir`` is ``<root_path>/.backup``.  Target filenames carry a
    short uuid suffix so two backups in the same second never collide.
    """

    target_dir = (
        Path(backup_dir)
        if backup_dir is not None
        else Path(root_path) / ".backup"
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = (
        target_dir
        / f"xanylabeling-{tag}-{stamp}-{uuid.uuid4().hex[:6]}.db"
    )
    if isinstance(db_or_path, DatasetDatabase):
        return db_or_path.backup_to(target)
    database = DatasetDatabase.open(str(db_or_path))
    try:
        return database.backup_to(target)
    finally:
        database.close()


def remove_dataset_db_files(db_path: str | Path) -> None:
    """Unlink the SQLite database and its ``-wal``/``-shm`` files if present."""

    db = Path(str(db_path))
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db) + suffix)
        if candidate.exists():
            candidate.unlink()


def delete_dataset_files_now(
    db_path: str | Path, root_path: str | Path, mode: str
) -> None:
    """Direct file/DB removal for ``mode`` (no registry update; used by legacy shim)."""

    if mode not in ("database", "database_and_images"):
        raise MaintenanceError(f"invalid mode: {mode}", code="invalid_mode")
    db_file = Path(str(db_path))
    remove_dataset_db_files(db_file)
    if mode == "database_and_images":
        root = Path(str(root_path or db_file.parent))
        if root.exists():
            shutil.rmtree(str(root))


def _stage_and_delete_db_files(
    db_path: Path,
    on_after_stage: Callable[[], None],
) -> None:
    """Move DB (+wal/shm) into staging, run ``on_after_stage``, rollback on error."""

    staging_dir = db_path.parent / f".db-deleting-{uuid.uuid4().hex[:8]}"
    moved: list[tuple[Path, Path]] = []
    try:
        staging_dir.mkdir(parents=False, exist_ok=False)
        for suffix in ("", "-wal", "-shm"):
            src = Path(str(db_path) + suffix)
            if src.exists():
                dst = staging_dir / src.name
                shutil.move(str(src), str(dst))
                moved.append((dst, src))
    except Exception as exc:
        rb_errors: list[str] = []
        for dst, src in reversed(moved):
            _move_back(dst, src, rb_errors)
        try:
            staging_dir.rmdir()
        except OSError:
            pass
        raise MaintenanceError(
            code="delete_failed",
            detail=str(exc),
            rollback_errors=rb_errors,
        ) from exc

    try:
        on_after_stage()
    except Exception as exc:
        rb_errors = []
        for dst, src in reversed(moved):
            _move_back(dst, src, rb_errors)
        try:
            staging_dir.rmdir()
        except OSError:
            pass
        detail = f"{exc}"
        if rb_errors:
            detail += "; rollback failed: " + "; ".join(rb_errors)
        raise MaintenanceError(
            code="delete_failed",
            detail=detail,
            rollback_errors=rb_errors,
        ) from exc

    shutil.rmtree(str(staging_dir), ignore_errors=True)


def delete_dataset(
    db_path: str | Path,
    root_path: str | Path,
    registry,
    entry_uuid: str,
    mode: str,
    *,
    operator_id: int | None,
    operator_name: str = "",
    guard: MaintenanceGuard,
) -> str:
    """Delete a dataset (database only, or database + images) and mark registry.

    Order and invariants:

    1. Guard check (login + reauthentication + non-read-only + not open roots).
    2. Online DB backup (must succeed before any deletion).  For
       ``database_and_images`` mode the default backup directory is placed
       NEXT TO the dataset root (``<parent>/<root>-backup``) instead of inside
       ``<root>/.backup`` so deleting the root cannot delete its own backup.
    3. Reversible staging (DB files moved to ``.db-deleting-*``, or whole root
       moved to sibling ``.<root>.deleting-*``) followed by
       ``registry.mark_deleted`` (which writes ``dataset_registry`` state and
       ``dataset_registry_event`` audit).
    4. If ``mark_deleted`` fails, staged DB files or whole root are moved back
       so data is not lost while the registry still says active.  Once
       registry commit succeeds, staged files are removed.

    Returns the surviving ``backup_path`` string.  Raises ``MaintenanceError``
    with ``code`` in ``{"invalid_mode", "read_only", "login_required",
    "reauth_required", "dataset_open", "backup_failed", "delete_failed"}``.
    """

    if mode not in ("database", "database_and_images"):
        raise MaintenanceError(f"invalid mode: {mode}", code="invalid_mode")

    root = Path(str(root_path))
    db_file = Path(str(db_path))
    guard.check(
        require_login=True,
        require_reauth=True,
        target_roots=(str(root), str(db_file.parent)),
    )

    if mode == "database_and_images":
        effective_backup_dir = root.parent / f"{root.name}-backup"
    else:
        effective_backup_dir = root / ".backup"

    try:
        backup_path = str(
            backup_dataset_db(
                db_file,
                root,
                backup_dir=effective_backup_dir,
                tag="delete",
            )
        )
    except Exception as exc:  # noqa: BLE001 - abort before deleting anything
        raise MaintenanceError(
            code="backup_failed", detail=str(exc), message=str(exc)
        ) from exc

    def mark_deleted() -> None:
        registry.mark_deleted(
            entry_uuid,
            operator_id=operator_id,
            delete_mode=mode,
            backup_path=backup_path,
        )

    try:
        if mode == "database":
            _stage_and_delete_db_files(db_file, mark_deleted)
        else:
            staging_root = (
                root.parent / f".{root.name}.deleting-{uuid.uuid4().hex[:8]}"
            )
            if root.exists():
                try:
                    shutil.move(str(root), str(staging_root))
                except Exception as exc:
                    raise MaintenanceError(
                        code="delete_failed",
                        detail=str(exc),
                        backup_path=backup_path,
                    ) from exc
            try:
                mark_deleted()
            except Exception as exc:  # noqa: BLE001 - restore whole root
                rb_errors: list[str] = []
                if staging_root.exists():
                    _move_back(staging_root, root, rb_errors)
                detail = str(exc)
                if rb_errors:
                    detail += "; rollback failed: " + "; ".join(rb_errors)
                raise MaintenanceError(
                    code="delete_failed",
                    detail=detail,
                    backup_path=backup_path,
                    rollback_errors=rb_errors,
                ) from exc
            shutil.rmtree(str(staging_root), ignore_errors=True)
            if staging_root.exists():
                logger.warning(
                    "Deleted dataset %s root staged at %s could not be fully "
                    "removed after registry update; clean it up manually.",
                    entry_uuid,
                    staging_root,
                )
    except MaintenanceError as exc:
        if not exc.backup_path:
            exc.backup_path = backup_path
        raise

    logger.info(
        "Deleted dataset %s (%s) by operator %s (%s); backup=%s",
        entry_uuid,
        mode,
        operator_name,
        operator_id,
        backup_path,
    )
    return backup_path
