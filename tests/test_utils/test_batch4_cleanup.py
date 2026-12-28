"""T29 Batch 4 cleanup boundaries.

The database is the only annotation store and XLABEL JSON is input-only:

* visualization reads the canvas for the current image and the dataset
  database for the others, never a ``<image>.json`` sidecar;
* ``file_meta`` keeps only its value object/constants plus pure helpers and
  production never imports ``read_file_meta`` again;
* ``LabelFile`` has no writer; production only uses ``load_image_file`` and
  no annotation module writes JSON;
* the database training materializer ignores legacy sidecars next to images.
"""

import ast
import json
from functools import lru_cache
from pathlib import Path

from PIL import Image

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.training.dataset.view import (
    build_database_training_view,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PRODUCTION = REPO_ROOT / "anylabeling"
LABELING = PRODUCTION / "views" / "labeling"
LABEL_FILE = LABELING / "label_file.py"
VISUALIZATION = LABELING / "utils" / "visualization.py"
FILE_META = LABELING / "utils" / "file_meta.py"


def _parse(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imports(tree):
    modules = set()
    symbols = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add(node.module or "")
            symbols.update(alias.name for alias in node.names)
    return modules, symbols


def _referenced_names(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
    return names


def _production_files():
    return sorted(PRODUCTION.rglob("*.py"))


@lru_cache(maxsize=1)
def _production_trees():
    return tuple(
        (
            path.relative_to(PRODUCTION).as_posix(),
            _parse(path),
        )
        for path in _production_files()
    )


def _json_write_lines(tree):
    lines = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "json"
            and node.func.attr in ("dump", "dumps")
        ):
            lines.append(node.lineno)
    return lines


def _open_write_lines(tree):
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = (
            func.id
            if isinstance(func, ast.Name)
            else func.attr
            if isinstance(func, ast.Attribute)
            else None
        )
        if name != "open" or len(node.args) < 2:
            continue
        mode = node.args[1]
        if (
            isinstance(mode, ast.Constant)
            and isinstance(mode.value, str)
            and any(flag in mode.value for flag in "wax+")
        ):
            lines.append(node.lineno)
    return lines


def _db_rect(label, x1, y1, x2, y2):
    return {
        "label": label,
        "shape_type": "rectangle",
        "points": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
    }


# -- visualization --------------------------------------------------------
def test_visualization_has_no_sidecar_readers():
    tree = _parse(VISUALIZATION)
    modules, symbols = _imports(tree)
    names = _referenced_names(tree)

    assert "json" not in modules
    assert "anylabeling.views.labeling.utils._io" not in modules
    assert "io_open" not in symbols
    assert "read_file_meta" not in symbols
    assert "read_file_meta" not in names
    assert "label_file_for_image" not in names
    assert "io_open" not in names
    assert "json" not in names

    functions = {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }
    assert "_shapes_from_database" in functions
    assert "_is_current_image" in functions
    assert "_label_file_for_image" not in functions

    # The only LabelFile use is the image-byte reader, imported lazily.
    label_file_imports = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").endswith("label_file")
    ]
    assert label_file_imports
    assert {
        alias.name
        for node in label_file_imports
        for alias in node.names
    } == {"LabelFile"}
    attributes = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "LabelFile"
    }
    assert attributes == {"load_image_file"}

    assert _json_write_lines(tree) == []
    assert _open_write_lines(tree) == []


# -- file_meta ------------------------------------------------------------
def test_file_meta_is_sidecar_free_and_removed_api_stays_gone():
    from anylabeling.views.labeling.utils import file_meta

    assert not hasattr(file_meta, "read_file_meta")
    tree = _parse(FILE_META)
    modules, symbols = _imports(tree)
    assert modules == {"dataclasses", "datetime"}
    assert "read_file_meta" not in symbols
    assert _json_write_lines(tree) == []
    assert _open_write_lines(tree) == []

    imported_from_meta = set()
    for _relative, tree in _production_trees():
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and (node.module or "").endswith("file_meta")
            ):
                imported_from_meta.update(
                    alias.name for alias in node.names
                )
    assert "read_file_meta" not in imported_from_meta
    # controller/file_session/dataset_statistics still import the shared
    # value object and split constants.
    assert imported_from_meta == {
        "FileMeta",
        "SPLIT_KEYS",
        "SPLIT_NONE",
        "SPLIT_TEST",
        "SPLIT_TRAIN",
        "SPLIT_VAL",
        # T32: the triage state order and normalizer shared with the file
        # table and the 30-day reminder dialog.
        "STATE_KEYS",
        "STATE_UNLABELED",
        "format_import_time",
        "normalize_state",
    }


# -- LabelFile / annotation JSON writers ---------------------------------
def test_label_file_is_read_only_and_production_only_reads_images():
    from anylabeling.views.labeling.label_file import LabelFile

    assert not hasattr(LabelFile, "save")
    assert not hasattr(LabelFile, "_check_image_height_and_width")

    importing_modules = []
    production_label_file_attrs = set()
    for relative, tree in _production_trees():
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and (node.module or "").endswith("label_file")
                and any(alias.name == "LabelFile" for alias in node.names)
            ):
                importing_modules.append(relative)
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "LabelFile"
                and relative != "views/labeling/label_file.py"
            ):
                production_label_file_attrs.add(node.attr)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "LabelFile"
            ):
                raise AssertionError(
                    f"production constructs LabelFile directly in {relative}"
                )

    assert sorted(importing_modules) == [
        "views/labeling/file_session.py",
        "views/labeling/utils/visualization.py",
    ]
    assert production_label_file_attrs == {"load_image_file"}


def test_annotation_modules_do_not_write_json():
    for path in (LABEL_FILE, VISUALIZATION, FILE_META):
        tree = _parse(path)
        assert _json_write_lines(tree) == [], path
        assert _open_write_lines(tree) == [], path

    label_source = LABEL_FILE.read_text(encoding="utf-8")
    for token in ("mkstemp", "fdopen", "os.replace", "os.fsync", ".tmp"):
        assert token not in label_source, token


# -- training materialization --------------------------------------------
def test_training_materialization_reads_database_not_sidecar(tmp_path):
    root = tmp_path / "dataset"
    (root / "images").mkdir(parents=True)
    Image.new("RGB", (20, 15), "black").save(root / "images" / "a.png")

    database = DatasetDatabase.create(
        str(root / "xanylabeling.db"), name="training-source"
    )
    repository = DatasetRepository(database)
    try:
        image_id = repository.add_image(
            "images/a.png", width=20, height=15, split="train"
        )
        repository.save_annotation(
            image_id,
            ImageAnnotation(shapes=[_db_rect("db_class", 2, 2, 18, 12)]),
        )

        # A conflicting legacy sidecar next to the image must be ignored; the
        # materializer renders YOLO labels from the database only.
        sidecar = root / "images" / "a.json"
        sidecar.write_text(
            json.dumps(
                {
                    "shapes": [
                        _db_rect("sidecar_class", 0, 0, 20, 15),
                    ]
                }
            ),
            encoding="utf-8",
        )
        sidecar_before = sidecar.read_bytes()

        view = build_database_training_view(
            repository, str(tmp_path / "work"), task_type="Detect"
        )

        assert view.names == ("db_class",)
        label_path = (
            Path(view.view_dir) / "labels" / "train" / "a.txt"
        )
        assert (
            label_path.read_text(encoding="utf-8").strip()
            == "0 0.500000 0.466667 0.800000 0.666667"
        )
        data_yaml = Path(view.data_yaml).read_text(encoding="utf-8")
        assert "db_class" in data_yaml
        assert "sidecar_class" not in data_yaml
        class_map = Path(view.class_map_path).read_text(encoding="utf-8")
        assert "db_class" in class_map
        assert "sidecar_class" not in class_map
        assert sidecar.read_bytes() == sidecar_before
        # The source folder only ever contains the legacy sidecar: the view
        # is materialized under work/, never written next to the images.
        assert sorted(root.rglob("*.json")) == [sidecar]
    finally:
        database.close()
