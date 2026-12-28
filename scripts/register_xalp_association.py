#!/usr/bin/env python3
"""Install/remove the per-user Windows ``.xalp`` file association (T5).

Usage (from the repository root, using the target environment's Python):

    python scripts/register_xalp_association.py --print
    python scripts/register_xalp_association.py --register
    python scripts/register_xalp_association.py --unregister

    # packaged build:
    python scripts/register_xalp_association.py --print --exe "D:/Apps/X-AnyLabeling/X-AnyLabeling.exe"
    python scripts/register_xalp_association.py --register --exe "D:/Apps/X-AnyLabeling/X-AnyLabeling.exe"

The association is per-user (HKCU), needs no administrator rights, and only
handles ``.xalp`` project files; it never changes other file types.  Without
registration, a project file can always be opened portably with
``pythonw anylabeling/app.py <project>.xalp`` or
``X-AnyLabeling.exe <project>.xalp`` (or via File -> Open File).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anylabeling.services.dataset import xalp_association as xa  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Manage the per-user .xalp file association on Windows."
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--print",
        dest="print_command",
        action="store_true",
        help="print the open command and registry entries (default)",
    )
    action.add_argument(
        "--register",
        action="store_true",
        help="install the association under HKCU\\Software\\Classes",
    )
    action.add_argument(
        "--unregister",
        action="store_true",
        help="remove this application's association",
    )
    parser.add_argument(
        "--exe",
        help="packaged X-AnyLabeling executable to associate (instead of python)",
    )
    parser.add_argument(
        "--python",
        help="python/pythonw executable for source-tree associations",
    )
    parser.add_argument(
        "--app",
        help="app.py path for source-tree associations (default: repo app.py)",
    )
    args = parser.parse_args(argv)

    command = xa.build_open_command(
        python_executable=args.python,
        app_path=args.app,
        executable=args.exe,
    )
    if args.register:
        xa.register_file_association(
            python_executable=args.python,
            app_path=args.app,
            executable=args.exe,
        )
        print("Registered .xalp -> " + xa.PROGRAM_ID)
        print("Command: " + command)
        print(
            "Open a new Explorer window and double-click a .xalp file "
            "(or run: start \"\" \"<project>.xalp\")."
        )
        return 0
    if args.unregister:
        removed = xa.unregister_file_association()
        print(
            "Removed .xalp association."
            if removed
            else "No .xalp association owned by X-AnyLabeling was found."
        )
        return 0

    print("Open command:")
    print("  " + command)
    print("")
    print("Registry entries (HKCU\\Software\\Classes):")
    icon = xa.build_default_icon(
        python_executable=args.python,
        app_path=args.app,
        executable=args.exe,
    )
    for relative, values in xa.association_registry_entries_with_icon(
        command, icon
    ).items():
        for name, value in values.items():
            label = relative if not name else f"{relative} [{name}]"
            print(f"  {label} = {value}")
    status = xa.association_status()
    print("")
    print(
        "Current status: "
        + (
            "registered"
            if status.get("registered")
            else ("not registered" if status.get("supported") else "non-Windows")
        )
    )
    print("Run with --register to install (HKCU, no admin required).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
