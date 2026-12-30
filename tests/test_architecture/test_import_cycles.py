"""Module-level import cycle guards (T38 ratchet).

The AST graph mirrors the repository's historical ``graph3`` convention so
numbers are comparable across reviews:
* nodes are tracked non-generated ``anylabeling`` ``.py`` modules (excluding
  ``anylabeling/resources/resources.py`` and ignored/untracked files);
* both top-level and function-level lazy ``import`` statements are counted
  (production rings often hide behind lazy imports inside functions);
* for ``from X import Y`` an edge is added to ``X`` (if it is a module/package
  in the project) and to ``X.Y`` (if ``Y`` is a submodule).
"""

from __future__ import annotations

import ast
import subprocess
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG_ROOT = ROOT / "anylabeling"
EXCLUDED_REL = "anylabeling/resources/resources.py"

# Post-T38 measured ratchet baseline (2026-12-30, graph3-equivalent graph):
# before T38: 6 SCCs, sizes [4, 3, 3, 2, 2, 2], 16 files (T32 triage ring of 4);
# after T38: 6 SCCs, sizes [3, 3, 3, 2, 2, 2], 15 files, max SCC size 3.
MAX_ALLOWED_SCC_COUNT = 6
MAX_ALLOWED_SCC_SIZE = 3
MAX_ALLOWED_SCC_FILES = 15

REPOSITORY_MOD = "anylabeling.services.dataset.repository"
TRIAGE_MOD = "anylabeling.services.dataset.triage"


def _tracked_modules() -> dict[str, Path]:
    out = subprocess.check_output(
        ["git", "ls-files", "--", "anylabeling"],
        cwd=str(ROOT),
        text=True,
        encoding="utf-8",
    )
    mods: dict[str, Path] = {}
    for rel in out.splitlines():
        if not rel.endswith(".py") or rel == EXCLUDED_REL:
            continue
        parts = list(Path(rel).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        name = ".".join(parts)
        mods[name] = ROOT / rel
    return mods


def _package_of(path: Path) -> list[str]:
    rel = path.relative_to(ROOT).with_suffix("").parts[:-1]
    return list(rel)


def _build_edges(mods: dict[str, Path]) -> dict[str, set[str]]:
    edges: dict[str, set[str]] = defaultdict(set)
    for mod_name, path in mods.items():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        targets: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in mods:
                        targets.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                level = node.level or 0
                base = node.module or ""
                if level:
                    pkg = _package_of(path)
                    keep = pkg[: len(pkg) - level + 1]
                    full = ".".join(
                        [p for p in keep if p] + ([base] if base else [])
                    )
                else:
                    full = base
                if full in mods:
                    targets.add(full)
                for alias in node.names:
                    cand = f"{full}.{alias.name}" if full else alias.name
                    if cand in mods:
                        targets.add(cand)
        edges[mod_name].update(targets)
    return edges


def _strongly_connected_components(
    nodes: list[str], edges: dict[str, set[str]]
) -> list[list[str]]:
    index_counter = [0]
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        indices[v] = lowlink[v] = index_counter[0]
        index_counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in edges[v]:
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                sccs.append(sorted(comp))

    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)
    return sorted(sccs, key=lambda c: (-len(c), c))


def test_triage_module_never_imports_repository_module():
    path = PKG_ROOT / "services" / "dataset" / "triage.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert "repository" not in mod.split("."), (
                f"triage.py L{node.lineno} imports from {mod}"
            )
            for alias in node.names:
                assert alias.name != "repository", (
                    f"triage.py L{node.lineno} imports repository symbol"
                )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.endswith("dataset.repository"), (
                    f"triage.py L{node.lineno} imports {alias.name}"
                )


@lru_cache(maxsize=1)
def _graph_snapshot():
    mods = _tracked_modules()
    edges = _build_edges(mods)
    sccs = _strongly_connected_components(list(mods), edges)
    return mods, edges, sccs


def test_repository_and_triage_are_in_separate_sccs():
    _mods, _edges, sccs = _graph_snapshot()
    for comp in sccs:
        assert not ({REPOSITORY_MOD, TRIAGE_MOD} <= set(comp)), (
            f"repository and triage share an import cycle: {comp}"
        )


def test_module_import_cycles_ratchet_does_not_grow():
    _mods, _edges, sccs = _graph_snapshot()
    max_size = max((len(c) for c in sccs), default=0)
    total_files = sum(len(c) for c in sccs)
    summary = f"count={len(sccs)} max={max_size} files={total_files} sccs={sccs}"
    assert len(sccs) <= MAX_ALLOWED_SCC_COUNT, summary
    assert max_size <= MAX_ALLOWED_SCC_SIZE, summary
    assert total_files <= MAX_ALLOWED_SCC_FILES, summary

    label_widget = "anylabeling.views.labeling.label_widget"
    for comp in sccs:
        assert label_widget not in comp
