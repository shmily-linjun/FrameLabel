"""Project file (``.xalp``) support for dataset folders (T5, fork.129).

A dataset folder may carry a small JSON project manifest next to its
``xanylabeling.db``::

    {
      "format_version": 1,
      "project_uuid": "<dataset uuid>",
      "name": "<dataset name>",
      "database": "xanylabeling.db",
      "app_version": "4.3.2+fork.129",
      "created_at": "2026-12-28T09:00:00Z",
      "updated_at": "2026-12-28T09:00:00Z"
    }

The file is created when a dataset folder is opened (or when an empty dataset
is loaded) and is repaired in place when it is missing required fields or
points at a different database/name.  Double-clicking a ``.xalp`` file (or
passing it as the first CLI argument / ``--filename``) opens the containing
folder as a dataset.

This module is Qt-free: the UI only resolves project paths and creates the
manifest; all validation/repair lives here so it can be unit-tested without
Qt.
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_FILE_EXTENSION = ".xalp"
PROJECT_FORMAT_VERSION = 1
DEFAULT_DATABASE_RELATIVE_PATH = "xanylabeling.db"
#: Keys owned by the project manifest.  Unknown extra keys are preserved when
#: an existing project file is repaired.
PROJECT_FILE_KEYS = (
    "format_version",
    "project_uuid",
    "name",
    "database",
    "app_version",
    "created_at",
    "updated_at",
)
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WINDOWS_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *{f"COM{index}" for index in range(1, 10)},
    *{f"LPT{index}" for index in range(1, 10)},
}


class ProjectFileError(ValueError):
    """Raised when a ``.xalp`` manifest cannot be read or written."""


def is_project_file(path: Any) -> bool:
    """Return whether ``path`` names a ``.xalp`` project file."""

    if path is None:
        return False
    try:
        return Path(str(path)).suffix.lower() == PROJECT_FILE_EXTENSION
    except (OSError, TypeError, ValueError):
        return False


def project_file_name(folder_name: str) -> str:
    """Build the deterministic project filename for a dataset folder.

    The manifest is named after the folder (``images`` ->
    ``images.xalp``), mirroring how a Visual Studio solution is named after
    its project.  Invalid Windows filename characters are replaced.
    """

    raw = str(folder_name or "").strip()
    cleaned = _INVALID_FILENAME_CHARS.sub("_", raw).strip(" .")
    if not cleaned:
        cleaned = "project"
    if cleaned.upper() in _RESERVED_WINDOWS_NAMES:
        cleaned = f"{cleaned}_project"
    return f"{cleaned}{PROJECT_FILE_EXTENSION}"


def find_project_file(root: Any) -> Path | None:
    """Return the existing ``.xalp`` for ``root`` (preferred name first)."""

    root_path = Path(str(root))
    try:
        candidates = sorted(
            (
                path
                for path in root_path.iterdir()
                if path.is_file()
                and path.suffix.lower() == PROJECT_FILE_EXTENSION
            ),
            key=lambda path: path.name.lower(),
        )
    except OSError:
        return None
    if not candidates:
        return None
    preferred = root_path / project_file_name(root_path.name)
    preferred_key = os.path.normcase(str(preferred))
    for candidate in candidates:
        if os.path.normcase(str(candidate)) == preferred_key:
            return candidate
    return candidates[0]


def read_project_file(path: Any) -> dict[str, Any]:
    """Read and minimally validate a project manifest."""

    project_path = Path(str(path))
    try:
        text = project_path.read_text(encoding="utf-8")
    except OSError as error:
        raise ProjectFileError(
            f"could not read project file {project_path}: {error}"
        ) from error
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        raise ProjectFileError(
            f"project file is not valid JSON: {project_path}"
        ) from error
    if not isinstance(data, dict) or not data:
        raise ProjectFileError(
            f"project file must be a non-empty JSON object: {project_path}"
        )
    return data


def _utc_timestamp(now: Any = None) -> str:
    if now is not None:
        value = str(now).strip()
        if not value:
            raise ProjectFileError("timestamp must not be empty")
        return value
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _relative_database(root: Path, db_path: Any) -> str:
    if db_path is None or str(db_path).strip() == "":
        return DEFAULT_DATABASE_RELATIVE_PATH
    database = Path(str(db_path))
    if not database.is_absolute():
        database = root / database
    try:
        relative = database.resolve().relative_to(root.resolve())
    except (OSError, ValueError) as error:
        raise ProjectFileError(
            f"database path is outside the dataset folder: {database}"
        ) from error
    value = relative.as_posix()
    if not value or value in (".", "./"):
        raise ProjectFileError(
            f"database path must name a file inside the dataset: {database}"
        )
    return value


def _valid_uuid(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _valid_timestamp(value: Any) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else ""


def _manifest_matches(
    existing: dict[str, Any], desired: dict[str, Any]
) -> bool:
    for key in PROJECT_FILE_KEYS:
        if key == "updated_at":
            continue
        if existing.get(key) != desired.get(key):
            return False
    return True


def ensure_project_file(
    root: Any,
    *,
    db_path: Any = None,
    name: str | None = None,
    uuid_value: str | None = None,
    app_version: str = "",
    now: Any = None,
) -> tuple[Path, dict[str, Any]]:
    """Create or repair the project file for the dataset folder ``root``.

    Returns ``(path, manifest)``.  Existing valid files are left untouched
    (timestamp/mtime are not churned) unless a known field is stale; a
    corrupt or incomplete file is rewritten atomically.  Unknown extra keys
    in an existing manifest are preserved.
    """

    root_path = Path(str(root)).resolve()
    if not root_path.is_dir():
        raise ProjectFileError(f"dataset folder does not exist: {root_path}")
    timestamp = _utc_timestamp(now)

    existing: dict[str, Any] | None = None
    project_path = find_project_file(root_path)
    if project_path is not None:
        try:
            existing = read_project_file(project_path)
        except ProjectFileError:
            existing = None
    if project_path is None:
        project_path = root_path / project_file_name(root_path.name)

    existing_uuid = _valid_uuid(
        (existing or {}).get("project_uuid")
    ) or _valid_uuid((existing or {}).get("uuid"))
    existing_name = str(
        (existing or {}).get("name") or ""
    ).strip() or root_path.name
    existing_created = _valid_timestamp(
        (existing or {}).get("created_at")
    ) or timestamp

    database_relative = _relative_database(root_path, db_path)
    manifest: dict[str, Any] = {
        "format_version": PROJECT_FORMAT_VERSION,
        "project_uuid": str(uuid_value or existing_uuid or uuid.uuid4()),
        "name": str(name or existing_name),
        "database": database_relative,
        "app_version": str(app_version or ""),
        "created_at": existing_created,
        "updated_at": timestamp,
    }
    extras = {
        key: value
        for key, value in (existing or {}).items()
        if key not in PROJECT_FILE_KEYS
    }
    if extras:
        manifest.update(extras)

    if existing is not None and _manifest_matches(existing, manifest):
        return project_path, existing

    _write_project_file(project_path, manifest)
    return project_path, manifest


def _write_project_file(path: Path, manifest: dict[str, Any]) -> None:
    """Atomically write the manifest as UTF-8 JSON with a trailing newline."""

    payload = (
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=False)
        + "\n"
    )
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        temporary.write_text(payload, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    except OSError as error:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise ProjectFileError(
            f"could not write project file {path}: {error}"
        ) from error


def write_project_file(path: Any, manifest: dict[str, Any]) -> None:
    """Public atomic manifest write for per-dataset extension modules."""

    _write_project_file(Path(str(path)), manifest)


def resolve_project_directory(path: Any) -> Path:
    """Return the dataset folder for a project file/directory argument.

    ``.xalp`` resolves to its parent folder (even if the manifest is corrupt
    or missing, so opening can repair it).  Directories resolve to
    themselves; other files resolve to their parent so the caller can report
    the usual input-only error.
    """

    candidate = Path(str(path)).expanduser()
    try:
        candidate = candidate.resolve()
    except OSError:
        pass
    if is_project_file(candidate):
        return candidate.parent
    if candidate.is_dir():
        return candidate
    return candidate.parent


def normalize_cli_argv(argv: list[str]) -> list[str]:
    """Map a double-clicked ``.xalp`` first argument to ``--filename``.

    Windows file associations pass the project path as the first positional
    argument.  Existing ``--filename project.xalp`` and subcommands are left
    untouched.
    """

    args = list(argv or [])
    if len(args) < 2:
        return args
    first = str(args[1])
    if first.startswith("-") or not is_project_file(first):
        return args
    return [args[0], "--filename", first, *args[2:]]


def packaged_app_path() -> Path:
    """Return the application entry script used for file associations."""

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    return Path(__file__).resolve().parents[3] / "anylabeling" / "app.py"
