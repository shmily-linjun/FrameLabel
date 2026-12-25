"""Architecture guard: backend layers stay independent of Qt and views."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2] / "anylabeling"
BACKEND_DIRS = (ROOT / "core", ROOT / "services")


def _module_name(path: Path, node: ast.ImportFrom) -> str:
    module = node.module or ""
    if node.level:
        package = path.relative_to(ROOT).with_suffix("").parts[:-1]
        keep = len(package) - (node.level - 1)
        prefix = ".".join(package[: max(0, keep)])
        module = ".".join(part for part in (prefix, module) if part)
    return module


def _violations():
    found = []
    for directory in BACKEND_DIRS:
        for path in sorted(directory.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [_module_name(path, node)]
                else:
                    continue
                for name in names:
                    if not name:
                        continue
                    if name.split(".")[0] in ("PyQt6", "PySide6"):
                        found.append((path, node.lineno, name))
                    if name == "anylabeling.views" or name.startswith(
                        "anylabeling.views."
                    ):
                        found.append((path, node.lineno, name))
    return found


def test_backend_does_not_import_qt_or_views():
    violations = _violations()
    assert not violations, "\n".join(
        f"{path.relative_to(ROOT)}:{line}: {module}"
        for path, line, module in violations
    )


def test_bootstrap_modules_do_not_import_views():
    for relative in ("config.py", "app_info.py"):
        path = ROOT / relative
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = _module_name(path, node)
            elif isinstance(node, ast.Import):
                module = ",".join(alias.name for alias in node.names)
            else:
                continue
            assert not module.startswith("anylabeling.views"), (
                f"{relative}:{node.lineno} imports {module}"
            )


def test_importing_backend_does_not_transitively_load_views():
    code = (
        "import sys\n"
        "import anylabeling.config\n"
        "import anylabeling.core.device_manager\n"
        "import anylabeling.services.auto_labeling.model\n"
        "import anylabeling.services.dataset.yolo_dataset\n"
        "import anylabeling.services.evaluation.runner\n"
        "import anylabeling.services.formats.label_converter\n"
        "loaded = [m for m in sys.modules "
        "if m.startswith('anylabeling.views')]\n"
        "raise SystemExit(1 if loaded else 0)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT.parent),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
