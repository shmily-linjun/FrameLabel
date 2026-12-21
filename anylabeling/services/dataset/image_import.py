"""Import image files into an existing dataset (fork.100).

This service is Qt-free.  It copies images that live outside the dataset
root into a per-import namespace below ``<root>/imported/`` and registers
every imported image in ``image_file``.  It deliberately imports *images
only*: sidecar annotations, categories, splits and tags are not read,
copied or applied.

Rules implemented here:

* a source folder that contains ``xanylabeling.db`` is a source dataset;
  only its active ``image_file`` rows are candidates (missing files are
  reported), and its database/annotations are never copied;
* a source folder that equals the current dataset root or contains it is
  rejected before scanning;
* images already inside the current dataset root are registered in place
  instead of copied, and already registered rows are skipped;
* copied images keep their source-relative directory structure below
  ``imported/<source-slug>-<session>/``;
* exact duplicates (SHA-256) are reported as groups by the caller; no
  duplicate is removed automatically.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from PIL import Image

from .connection import DATABASE_FILENAME, DatasetDatabase
from .duplicates import (
    ACTION_KEEP_ONE,
    DuplicateEntry,
    group_duplicates,
    sha256_file,
)
from .importer import SKIPPED_DIRECTORIES, SUPPORTED_IMAGE_EXTENSIONS
from .repository import DatasetRepository

IMPORTED_DIRNAME = "imported"
IMAGE_IMPORT_SOURCE_FORMAT = "image-files"


class ImageImportError(Exception):
    """Raised when an image import cannot start."""

    def __init__(self, message="", code=""):
        super().__init__(message)
        self.code = code


class ImageImportCancelled(Exception):
    """Raised when the operator cancels the scan/preflight phase."""


@dataclass
class ImageImportIssue:
    source: str
    path: str
    reason: str


@dataclass
class ImageImportOptions:
    """Caller decisions for one image import."""

    backup: bool = True
    check_duplicates: bool = True
    duplicate_actions: dict = field(default_factory=dict)
    app_version: str = ""
    extensions: set = field(
        default_factory=lambda: set(SUPPORTED_IMAGE_EXTENSIONS)
    )


@dataclass(frozen=True)
class ImageImportNameConflict:
    """A later item whose destination filename is already planned."""

    key: str
    display_source: str
    rel_path: str
    dest_rel_path: str
    renamed_dest_rel_path: str


@dataclass(frozen=True)
class ImageImportItem:
    """One image that will be copied or registered."""

    key: str
    source_path: str
    rel_path: str
    dest_rel_path: str
    copy: bool
    sha256: str
    width: int | None
    height: int | None
    size_bytes: int
    mtime_ns: int
    display_source: str


@dataclass
class ImageImportPlan:
    """The preflight result for one import action."""

    target_db: str
    target_root: str
    source_paths: list = field(default_factory=list)
    target_label: str = ""
    namespace: str = ""
    token: str = ""
    items: list = field(default_factory=list)
    duplicate_groups: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    source_is_dataset: bool = False
    source_dataset_root: str = ""
    missing_images: int = 0
    skipped_existing: int = 0

    @property
    def copy_count(self) -> int:
        return sum(1 for item in self.items if item.copy)

    @property
    def register_count(self) -> int:
        return sum(1 for item in self.items if not item.copy)

    @property
    def image_count(self) -> int:
        return len(self.items)

    @property
    def total_bytes(self) -> int:
        return sum(item.size_bytes for item in self.items)

    def summary(self) -> dict:
        return {
            "images": self.image_count,
            "copied": self.copy_count,
            "registered": self.register_count,
            "missing": self.missing_images,
            "skipped_existing": self.skipped_existing,
            "duplicate_groups": len(self.duplicate_groups),
        }


@dataclass
class ImageImportReport:
    """Per-file outcome of executing an :class:`ImageImportPlan`."""

    target_root: str = ""
    source_is_dataset: bool = False
    copied: int = 0
    registered: int = 0
    skipped_existing: int = 0
    skipped_duplicates: int = 0
    errors: list = field(default_factory=list)
    imported_rel_paths: list = field(default_factory=list)
    backup_path: str = ""
    import_session_id: int | None = None
    cancelled: bool = False
    issues: list = field(default_factory=list)

    @property
    def imported_images(self) -> int:
        return self.copied + self.registered

    @property
    def ok(self) -> bool:
        return not self.errors and not self.cancelled


def _slug(value: str, fallback: str = "images") -> str:
    text = re.sub(r"[^0-9A-Za-z._-]+", "-", (value or "").strip())
    text = text.strip("-.") or fallback
    return text[:40]


def _resolved(path) -> Path:
    return Path(os.path.realpath(os.path.abspath(str(path))))


def _path_key(path) -> str:
    return os.path.normcase(str(_resolved(path)))


def _is_within(child, parent, *, allow_equal: bool = False) -> bool:
    child_key = _path_key(child)
    parent_key = _path_key(parent)
    try:
        common = os.path.commonpath([child_key, parent_key])
    except ValueError:
        return False
    if common != parent_key:
        return False
    return allow_equal or child_key != parent_key


def _relative_posix(path: Path, root: Path) -> str:
    relative = os.path.relpath(str(_resolved(path)), str(_resolved(root)))
    if relative == os.pardir or relative.startswith(os.pardir + os.sep):
        raise ImageImportError(f"{path} is outside {root}")
    return relative.replace(os.sep, "/")


def _image_size(path: Path) -> tuple[int | None, int | None]:
    try:
        with Image.open(path) as image:
            return image.height, image.width
    except Exception:  # noqa: BLE001 - metadata is best effort
        return None, None


def _target_context(target_db_path):
    target_path = Path(target_db_path)
    try:
        database = DatasetDatabase.open_for_reading(target_path)
    except Exception as error:  # noqa: BLE001 - surfaced as ImageImportError
        raise ImageImportError(
            f"cannot open target dataset {target_path}: {error}"
        ) from error
    try:
        repository = DatasetRepository(database)
        dataset = repository.dataset()
        root = _resolved(dataset.get("root_path") or target_path.parent)
        rows = repository.list_images()
        label = dataset.get("name") or root.name
    finally:
        database.close()
    return target_path, root, label, rows


def _dataset_images(source_root: Path):
    """Return ``(rows, error)`` for a source dataset, read-only."""

    database_path = source_root / DATABASE_FILENAME
    try:
        database = DatasetDatabase.open_for_reading(database_path)
        try:
            repository = DatasetRepository(database)
            return repository.list_images(), None
        finally:
            database.close()
    except Exception as error:  # noqa: BLE001 - reported by the planner
        return [], str(error)


def _walk_source(source_root: Path, extensions: set):
    """Return ``(candidates, warnings)`` for a plain image folder."""

    candidates = []
    warnings = []
    for current, directories, files in os.walk(source_root):
        current_path = Path(current)
        kept = []
        for name in sorted(directories):
            if name in SKIPPED_DIRECTORIES:
                continue
            child = current_path / name
            if (child / DATABASE_FILENAME).is_file():
                warnings.append(
                    "nested dataset skipped: "
                    + str(child)
                )
                continue
            kept.append(name)
        directories[:] = kept
        for name in sorted(files):
            path = current_path / name
            if path.suffix.lower() not in extensions:
                continue
            relative = os.path.relpath(
                str(path), str(source_root)
            ).replace(os.sep, "/")
            candidates.append((relative, path))
    return candidates, warnings


def _base_name(source_paths) -> str:
    directories = [path for path in source_paths if path.is_dir()]
    if len(source_paths) == 1 and directories:
        return directories[0].name
    if source_paths and all(path.is_file() for path in source_paths):
        parents = {path.parent for path in source_paths}
        if len(parents) == 1:
            return next(iter(parents)).name
        return "files"
    if directories:
        return directories[0].name
    return "files"


def _allocate_namespace(target_root: Path, base_name: str):
    for _ in range(32):
        token = uuid.uuid4().hex[:8]
        namespace = f"{IMPORTED_DIRNAME}/{_slug(base_name)}-{token}"
        if not (target_root / namespace).exists():
            return namespace, token
    raise ImageImportError("cannot allocate an import namespace")


def _unique_renamed_path(
    dest_rel_path: str,
    target_root: Path,
    known_rel_paths: set,
    planned_dests: set,
) -> str:
    path = Path(dest_rel_path)
    for index in range(1, 10000):
        candidate = (
            path.parent / f"{path.stem} ({index}){path.suffix}"
        ).as_posix()
        key = candidate.casefold()
        if (
            key in known_rel_paths
            or key in planned_dests
            or (target_root / candidate).exists()
        ):
            continue
        return candidate
    raise ImageImportError("cannot allocate a unique image filename")


def plan_image_import(
    target_db_path,
    source_paths,
    *,
    options: ImageImportOptions | None = None,
    progress=None,
    cancel_check=None,
) -> ImageImportPlan:
    """Scan sources and return a plan without modifying files or the DB."""

    options = options or ImageImportOptions()
    extensions = {
        str(ext).lower() for ext in (options.extensions or ())
    } or set(SUPPORTED_IMAGE_EXTENSIONS)
    target_path, target_root, target_label, target_rows = _target_context(
        target_db_path
    )
    plan = ImageImportPlan(
        target_db=str(target_path),
        target_root=str(target_root),
        target_label=target_label,
        source_paths=[str(path) for path in source_paths or ()],
    )
    raw_sources = list(source_paths or ())
    if not raw_sources:
        plan.issues.append(
            ImageImportIssue("", "", "no source files or folders selected")
        )
        return plan

    normalized = []
    for raw in raw_sources:
        path = _resolved(raw)
        if not path.exists():
            plan.issues.append(
                ImageImportIssue(str(raw), str(raw), "source does not exist")
            )
            continue
        if path.is_dir():
            if _is_within(target_root, path, allow_equal=True):
                raise ImageImportError(
                    "the source folder is the current dataset or contains it",
                    code="source_overlap",
                )
        normalized.append(path)
    if not normalized:
        return plan

    # Target entries are inserted first so duplicate groups keep the existing
    # image as their first entry (the dialog's "first image is always kept").
    target_entries = []
    known_rel_paths = set()
    for row in target_rows:
        known_rel_paths.add(str(row["rel_path"]).replace("\\", "/").casefold())
        if not options.check_duplicates:
            continue
        sha = row.get("content_sha256") or ""
        if not sha:
            continue
        target_entries.append(
            DuplicateEntry(
                key=f"target:{row['id']}",
                source=target_label,
                path=str(row["rel_path"]),
                sha256=sha,
                annotation_hash="",
                image_id=int(row["id"]),
            )
        )

    candidates = []
    seen_paths = set()
    for path in normalized:
        if path.is_dir():
            is_dataset = (path / DATABASE_FILENAME).is_file()
            display_source = path.name or str(path)
            if is_dataset:
                plan.source_is_dataset = True
                if not plan.source_dataset_root:
                    plan.source_dataset_root = str(path)
                rows, error = _dataset_images(path)
                if error:
                    raise ImageImportError(
                        f"cannot open source dataset {path}: {error}"
                    )
                for row in rows:
                    source_file = path / str(row["rel_path"])
                    relative = str(row["rel_path"]).replace("\\", "/")
                    key = _path_key(source_file)
                    if key in seen_paths:
                        continue
                    seen_paths.add(key)
                    if not source_file.is_file() or not _is_within(
                        source_file, path
                    ):
                        plan.missing_images += 1
                        plan.issues.append(
                            ImageImportIssue(
                                display_source,
                                relative,
                                "file not found",
                            )
                        )
                        continue
                    candidates.append(
                        (source_file, relative, display_source, path)
                    )
            else:
                found, warnings = _walk_source(path, extensions)
                plan.warnings.extend(warnings)
                for relative, source_file in found:
                    key = _path_key(source_file)
                    if key in seen_paths:
                        continue
                    seen_paths.add(key)
                    candidates.append(
                        (source_file, relative, display_source, path)
                    )
        elif path.is_file():
            if path.suffix.lower() not in extensions:
                plan.issues.append(
                    ImageImportIssue(
                        str(path.parent), path.name, "not an image file"
                    )
                )
                continue
            key = _path_key(path)
            if key in seen_paths:
                continue
            seen_paths.add(key)
            if _is_within(path, target_root):
                relative = _relative_posix(path, target_root)
                display_source = target_label
                source_root = target_root
            else:
                relative = path.name
                display_source = path.parent.name or "files"
                source_root = path.parent
            candidates.append((path, relative, display_source, source_root))

    base_name = _base_name(normalized)
    namespace, token = _allocate_namespace(target_root, base_name)
    plan.namespace = namespace
    plan.token = token

    source_entries = []
    planned_dests = set()
    used_renames = set()
    total = len(candidates)
    for index, candidate in enumerate(candidates):
        source_file, relative, display_source, _source_root = candidate
        if cancel_check is not None and cancel_check():
            raise ImageImportCancelled("image import scan cancelled")
        if progress is not None:
            progress(index, total)
        try:
            stat = source_file.stat()
            content_sha256 = sha256_file(source_file)
        except OSError as error:
            plan.issues.append(
                ImageImportIssue(display_source, relative, str(error))
            )
            continue
        height, width = _image_size(source_file)
        inside_target = _is_within(source_file, target_root)
        if inside_target:
            dest_rel = _relative_posix(source_file, target_root)
            if dest_rel.casefold() in known_rel_paths:
                plan.skipped_existing += 1
                continue
            copy = False
        else:
            dest_rel = f"{namespace}/{relative}"
            item_key = f"source:{_path_key(source_file)}"
            if dest_rel.casefold() in known_rel_paths or (
                target_root / dest_rel
            ).exists():
                plan.issues.append(
                    ImageImportIssue(
                        display_source, relative, "destination already exists"
                    )
                )
                continue
            copy = True
            if dest_rel.casefold() in planned_dests:
                renamed = _unique_renamed_path(
                    dest_rel,
                    target_root,
                    known_rel_paths,
                    planned_dests | used_renames,
                )
                used_renames.add(renamed.casefold())
                plan.conflicts.append(
                    ImageImportNameConflict(
                        key=item_key,
                        display_source=display_source,
                        rel_path=relative,
                        dest_rel_path=dest_rel,
                        renamed_dest_rel_path=renamed,
                    )
                )
            planned_dests.add(dest_rel.casefold())
        item = ImageImportItem(
            key=f"source:{_path_key(source_file)}",
            source_path=str(source_file),
            rel_path=relative,
            dest_rel_path=dest_rel,
            copy=copy,
            sha256=content_sha256,
            width=width,
            height=height,
            size_bytes=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            display_source=display_source,
        )
        plan.items.append(item)
        if options.check_duplicates:
            source_entries.append(
                DuplicateEntry(
                    key=item.key,
                    source=display_source,
                    path=relative,
                    sha256=content_sha256,
                    annotation_hash="",
                )
            )
    if progress is not None:
        progress(total, total)
    if options.check_duplicates:
        plan.duplicate_groups = [
            group
            for group in group_duplicates(target_entries + source_entries)
            if any(
                not entry.key.startswith("target:")
                for entry in group.entries
            )
        ]
    return plan


def apply_image_import_conflicts(plan: ImageImportPlan, actions: dict):
    """Apply ``{item key: 'skip' | 'rename'}`` name-conflict decisions."""

    alternatives = {
        conflict.key: conflict.renamed_dest_rel_path
        for conflict in plan.conflicts
    }
    kept_items = []
    for item in plan.items:
        action = (actions or {}).get(item.key, "")
        if action == "skip":
            continue
        if action == "rename" and item.key in alternatives:
            item = replace(
                item, dest_rel_path=alternatives[item.key]
            )
        kept_items.append(item)
    kept_keys = {item.key for item in kept_items}
    groups = []
    for group in plan.duplicate_groups:
        entries = [
            entry
            for entry in group.entries
            if entry.key.startswith("target:") or entry.key in kept_keys
        ]
        if len(entries) > 1 and any(
            not entry.key.startswith("target:") for entry in entries
        ):
            groups.append(replace(group, entries=entries))
    plan.items = kept_items
    plan.duplicate_groups = groups
    plan.conflicts = []
    return plan


def _backup_target(database, target_root: Path) -> str:
    backup_dir = target_root / ".backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for _ in range(32):
        backup = backup_dir / (
            f"xanylabeling-import-{stamp}-{uuid.uuid4().hex[:6]}.db"
        )
        if not backup.exists():
            return str(database.backup_to(backup))
    raise ImageImportError("cannot allocate a backup file")


def import_image_plan(
    plan: ImageImportPlan,
    *,
    options: ImageImportOptions | None = None,
    progress=None,
    cancel_check=None,
) -> ImageImportReport:
    """Execute a plan; each file is copied/registered independently."""

    options = options or ImageImportOptions()
    target_root = Path(plan.target_root)
    report = ImageImportReport(
        target_root=plan.target_root,
        source_is_dataset=plan.source_is_dataset,
        skipped_existing=plan.skipped_existing,
        issues=list(plan.issues),
    )
    try:
        database = DatasetDatabase.open(plan.target_db)
    except Exception as error:  # noqa: BLE001 - surfaced to the operator
        raise ImageImportError(
            f"cannot open target dataset {plan.target_db}: {error}"
        ) from error
    try:
        repository = DatasetRepository(database)
        if options.backup:
            report.backup_path = _backup_target(database, target_root)
        session_id = repository.create_import_session(
            IMAGE_IMPORT_SOURCE_FORMAT,
            source_path=json.dumps(plan.source_paths, ensure_ascii=False),
            options={
                "namespace": plan.namespace,
                "copied": plan.copy_count,
                "registered": plan.register_count,
                "check_duplicates": options.check_duplicates,
            },
            app_version=options.app_version,
        )
        report.import_session_id = session_id
        total = len(plan.items)
        try:
            for index, item in enumerate(plan.items):
                if cancel_check is not None and cancel_check():
                    report.cancelled = True
                    break
                if progress is not None:
                    progress(index, total)
                if (
                    options.duplicate_actions.get(item.key, "")
                    == ACTION_KEEP_ONE
                ):
                    report.skipped_duplicates += 1
                    continue
                if repository.find_image(item.dest_rel_path) is not None:
                    report.skipped_existing += 1
                    continue
                source = Path(item.source_path)
                if not source.is_file():
                    report.errors.append(
                        f"{item.rel_path}: source file is missing"
                    )
                    continue
                destination = target_root / item.dest_rel_path
                copied = False
                try:
                    if item.copy:
                        if destination.exists():
                            report.skipped_existing += 1
                            continue
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, destination)
                        copied = True
                    repository.add_image(
                        item.dest_rel_path,
                        width=item.width,
                        height=item.height,
                        size_bytes=item.size_bytes,
                        mtime_ns=item.mtime_ns,
                        split="none",
                        description="",
                        flags={},
                        extra={},
                        editor="",
                        modified_at="",
                        import_session_id=session_id,
                        content_sha256=item.sha256,
                    )
                except Exception as error:  # noqa: BLE001 - per-file result
                    if copied:
                        try:
                            destination.unlink()
                        except OSError:
                            pass
                    report.errors.append(
                        f"{item.rel_path}: {error}"
                    )
                    continue
                if item.copy:
                    report.copied += 1
                else:
                    report.registered += 1
                report.imported_rel_paths.append(item.dest_rel_path)
            if progress is not None:
                progress(total, total)
        finally:
            repository.finish_import_session(
                session_id,
                {
                    "copied": report.copied,
                    "registered": report.registered,
                    "skipped_existing": report.skipped_existing,
                    "skipped_duplicates": report.skipped_duplicates,
                    "errors": len(report.errors),
                    "cancelled": report.cancelled,
                },
            )
    finally:
        database.close()
    return report
