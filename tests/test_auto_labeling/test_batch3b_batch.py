"""T29 Batch 3b batch/crop boundaries: database only, no JSON storage paths.

Behavioral coverage lives in ``test_batch_range.py``,
``test_batch_db_auto_labeling.py`` and ``test_utils/test_general.py``.  These
tests pin the module-level boundary so a later batch cannot quietly
reintroduce sidecar reads/writes or review (``checked``) status handling.
"""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BATCH = REPO_ROOT / "anylabeling" / "views" / "labeling" / "utils" / "batch.py"
CROP = REPO_ROOT / "anylabeling" / "views" / "labeling" / "utils" / "crop.py"


def parse_module(path):
    source = path.read_text(encoding="utf-8")
    return source, ast.parse(source, filename=str(path))


def imported_modules_and_symbols(tree):
    modules = set()
    symbols = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                modules.add(node.module)
            symbols.update(alias.name for alias in node.names)
    return modules, symbols


def referenced_names(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def test_batch_module_has_no_json_or_review_status_paths():
    source, tree = parse_module(BATCH)
    modules, symbols = imported_modules_and_symbols(tree)

    assert "json" not in modules
    assert "base64" not in modules
    assert not (
        {
            "read_file_meta",
            "io_open",
            "LabelFile",
            "json",
            "base64",
            "IMAGE_TAGS_FIELD",
            "AUTHOR_FIELD",
            "stamp_attribution",
        }
        & symbols
    )
    assert (
        "anylabeling.views.labeling.utils.file_meta" not in modules
    )
    assert "anylabeling.views.labeling.utils._io" not in modules
    assert "anylabeling.views.labeling.label_file" not in modules

    names = referenced_names(tree)
    assert "checked" not in names
    assert "read_file_meta" not in names
    assert "io_open" not in names
    assert "output_dir" not in names
    # No code literal builds an annotation sidecar path.
    assert '".json"' not in source


def test_crop_module_has_no_json_sidecar_or_annotation_dir_paths():
    source, tree = parse_module(CROP)
    modules, symbols = imported_modules_and_symbols(tree)

    assert "json" not in modules
    assert "json" not in symbols
    assert "read_file_meta" not in symbols
    assert "LabelFile" not in symbols
    assert (
        "anylabeling.views.labeling.utils.file_meta" not in modules
    )
    assert "anylabeling.views.labeling.label_file" not in modules

    names = referenced_names(tree)
    assert "json" not in names
    assert "read_file_meta" not in names
    assert "label_file" not in names
    assert "label_dir_path" not in names
    assert "output_dir" not in names
    assert "checked" not in names
    # ``.json`` only survives in docstrings that explain the removed input.
    assert '".json"' not in source
