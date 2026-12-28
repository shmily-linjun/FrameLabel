"""Windows ``.xalp`` file association helpers (T5, fork.129).

The application itself is portable (``pythonw app.py project.xalp`` or the
packaged ``X-AnyLabeling.exe project.xalp``); this module only builds the
command line and the per-user (``HKCU``) registry entries for an *installable*
association.  Registration never needs administrator rights and is opt-in via
``scripts/register_xalp_association.py``.

The command/entry builders are pure functions so they can be tested without
touching the registry; ``winreg`` is imported only when ``--register`` /
``--unregister`` actually runs on Windows.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from .project_file import packaged_app_path

PROGRAM_ID = "XAnyLabeling.Project"
PROGRAM_NAME = "X-AnyLabeling Project"
PROJECT_CONTENT_TYPE = "application/x-anylabeling-project"
PROJECT_ARG_PLACEHOLDER = "%1"


class FileAssociationError(RuntimeError):
    """Raised when the Windows file association cannot be installed."""


def build_open_command(
    *,
    python_executable: Any = None,
    app_path: Any = None,
    executable: Any = None,
    project_arg: str = PROJECT_ARG_PLACEHOLDER,
) -> str:
    """Return the quoted ``shell\\open\\command`` value.

    ``executable`` selects the packaged application (``X-AnyLabeling.exe``);
    otherwise the source tree runs through ``pythonw.exe`` (falling back to
    ``python.exe``).  Paths are quoted so spaces in the repo/conda path work.
    """

    argument = f'"{project_arg}"'
    if executable:
        return f'"{Path(str(executable)).resolve()}" {argument}'
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" {argument}'

    python = (
        Path(str(python_executable)).resolve()
        if python_executable
        else Path(sys.executable).resolve()
    )
    windowless = python.with_name("pythonw.exe")
    if windowless.is_file():
        python = windowless
    script = (
        Path(str(app_path)).resolve()
        if app_path
        else packaged_app_path().resolve()
    )
    return f'"{python}" "{script}" {argument}'


def association_registry_entries(command: str) -> dict[str, dict[str, str]]:
    """Return ``{relative key: {value name: data}}`` below ``HKCU\\Software\\Classes``."""

    return association_registry_entries_with_icon(command)


def build_default_icon(
    *,
    python_executable: Any = None,
    app_path: Any = None,
    executable: Any = None,
) -> str:
    """Return the ``DefaultIcon`` value for the association.

    Packaged builds use the executable's embedded icon; source builds point
    at ``anylabeling/resources/images/icon.ico``.
    """

    if executable:
        return f'"{Path(str(executable)).resolve()}",0'
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}",0'
    script = (
        Path(str(app_path)).resolve()
        if app_path
        else packaged_app_path().resolve()
    )
    icon = script.parent / "resources" / "images" / "icon.ico"
    return f'"{icon.resolve()}",0'


def association_registry_entries_with_icon(
    command: str, icon: str | None = None
) -> dict[str, dict[str, str]]:
    """Like :func:`association_registry_entries` with an optional icon."""

    entries = {
        ".xalp": {"": PROGRAM_ID, "Content Type": PROJECT_CONTENT_TYPE},
        PROGRAM_ID: {"": PROGRAM_NAME},
        f"{PROGRAM_ID}\\shell\\open\\command": {"": command},
    }
    if icon:
        entries[f"{PROGRAM_ID}\\DefaultIcon"] = {"": icon}
    return entries


def _winreg_module():
    if os.name != "nt":
        raise FileAssociationError(
            "Automatic .xalp file association is only implemented for "
            "Windows; launch the app with the project path instead."
        )
    try:
        import winreg  # noqa: PLC0415 - Windows-only, imported on demand
    except ImportError as error:  # pragma: no cover - non-Windows guard
        raise FileAssociationError(
            "The Windows registry module is unavailable."
        ) from error
    return winreg


def association_status() -> dict[str, Any]:
    """Read the current per-user ``.xalp`` association (best effort)."""

    if os.name != "nt":
        return {"supported": False, "registered": False, "command": ""}
    winreg = _winreg_module()
    command = ""
    registered = False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            "Software\\Classes\\" + PROGRAM_ID + "\\shell\\open\\command",
        ) as key:
            command, _kind = winreg.QueryValueEx(key, "")
            registered = True
    except OSError:
        command = ""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, "Software\\Classes\\.xalp"
        ) as key:
            prog_id, _kind = winreg.QueryValueEx(key, "")
            registered = registered and prog_id == PROGRAM_ID
    except OSError:
        registered = False
    return {
        "supported": True,
        "registered": registered,
        "command": str(command or ""),
    }


def register_file_association(
    *,
    python_executable: Any = None,
    app_path: Any = None,
    executable: Any = None,
) -> str:
    """Install the per-user ``.xalp`` association; returns the command."""

    winreg = _winreg_module()
    command = build_open_command(
        python_executable=python_executable,
        app_path=app_path,
        executable=executable,
    )
    icon = build_default_icon(
        python_executable=python_executable,
        app_path=app_path,
        executable=executable,
    )
    entries = association_registry_entries_with_icon(command, icon)
    base = "Software\\Classes\\"
    for relative, values in entries.items():
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            base + relative,
            0,
            winreg.KEY_WRITE,
        ) as key:
            for name, value in values.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    return command


def unregister_file_association() -> bool:
    """Remove the per-user association if it points at this application.

    Returns ``True`` when registry entries were removed.  A ``.xalp`` key that
    belongs to another program is left untouched.
    """

    winreg = _winreg_module()
    removed = False
    base = "Software\\Classes\\"
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, base + ".xalp", 0, winreg.KEY_ALL_ACCESS
        ) as key:
            try:
                current, _kind = winreg.QueryValueEx(key, "")
            except OSError:
                current = ""
            if current == PROGRAM_ID:
                winreg.DeleteKeyEx(
                    winreg.HKEY_CURRENT_USER, base + ".xalp"
                )
                removed = True
    except OSError:
        pass
    # Delete leaf-first and tolerate partially missing keys so a stale/corrupt
    # association can still be cleaned up.
    for relative in (
        PROGRAM_ID + "\\shell\\open\\command",
        PROGRAM_ID + "\\shell\\open",
        PROGRAM_ID + "\\shell",
        PROGRAM_ID + "\\DefaultIcon",
        PROGRAM_ID,
    ):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, base + relative)
            removed = True
        except OSError:
            continue
    return removed
