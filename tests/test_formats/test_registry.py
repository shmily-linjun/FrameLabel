"""Tests for the static format adapter registry and contract."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from anylabeling.services.formats import registry
from anylabeling.services.formats.adapters import yolo as yolo_adapter
from anylabeling.services.formats.contract import (
    FormatAdapter,
    FormatSpec,
    ImportInput,
    ImageRef,
)
from anylabeling.services.formats.errors import (
    FormatConfigError,
    FormatError,
    FormatParseError,
    FormatUnsupportedError,
    FormatValidationError,
    FormatWriteError,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FORMATS_DIR = REPO_ROOT / "anylabeling" / "services" / "formats"


def test_builtin_yolo_adapter_is_registered_and_lazy():
    assert "yolo" in registry.format_ids()

    adapter = registry.get_adapter("yolo")
    assert isinstance(adapter, yolo_adapter.YoloAdapter)
    assert adapter.spec is yolo_adapter.YOLO_SPEC
    assert isinstance(adapter, FormatAdapter)


def test_unknown_format_is_rejected_as_value_error():
    with pytest.raises(FormatUnsupportedError) as context:
        registry.get_adapter("__missing_format__")
    assert "Unknown format" in str(context.value)
    assert isinstance(context.value, ValueError)


def test_get_spec_and_format_specs_use_the_same_object():
    spec = registry.get_spec("yolo")
    assert isinstance(spec, FormatSpec)
    assert registry.get_spec("yolo") is spec
    assert spec in registry.format_specs()


def test_supports_accepts_canonical_tasks_and_aliases():
    assert registry.supports("yolo", "import", "detect")
    assert registry.supports("yolo", "import", "segment")
    assert registry.supports("yolo", "import", "obb")
    assert registry.supports("yolo", "import", "pose")
    assert registry.supports("yolo", "import", "hbb")
    assert registry.supports("yolo", "import", "seg")
    assert registry.supports("yolo", "export", "detect")
    assert not registry.supports("yolo", "import", "ocr_rec")
    assert not registry.supports("yolo", "unknown-direction", "detect")
    assert not registry.supports("yolo", "export", "classify")


def test_yolo_spec_declares_capabilities():
    spec = yolo_adapter.YOLO_SPEC
    assert spec.format_id == "yolo"
    assert spec.display_key == "format.yolo"
    assert set(spec.directions) == {"import", "export"}
    assert spec.granularity == "image"
    assert spec.supports_layout is True
    assert spec.target_kind == "dir"
    assert set(spec.class_sources) == {"import", "export"}
    assert "pose_cfg" in spec.class_sources["import"]
    assert "classes_file" in spec.class_sources["export"]
    assert spec.task_aliases == {"hbb": "detect", "seg": "segment"}
    assert "pose_dataset_layout" in spec.limitations


def test_every_declared_yolo_task_and_alias_resolves_to_a_mode():
    for task in yolo_adapter.YOLO_SPEC.tasks:
        mode = yolo_adapter.resolve_mode(task)
        assert mode in ("hbb", "seg", "obb", "pose")
    for alias in yolo_adapter.YOLO_SPEC.task_aliases:
        assert yolo_adapter.resolve_mode(alias) in ("hbb", "seg", "obb", "pose")
    with pytest.raises(FormatUnsupportedError):
        yolo_adapter.resolve_mode("classify")


def test_adapter_is_stateless_across_calls(tmp_path):
    image = tmp_path / "a.png"
    from PIL import Image

    Image.new("RGB", (10, 10), "white").save(image)
    label = tmp_path / "a.txt"
    label.write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")

    adapter = registry.get_adapter("yolo")
    source = ImportInput(images=(ImageRef(path=str(image)),))
    config = yolo_adapter.CodecConfig(task="detect", classes=("cat",))
    first = adapter.read(source, config)
    second = adapter.read(source, config)
    assert first.records[0].payload == second.records[0].payload
    assert first.records[0].image.width == 10


def test_error_hierarchy_keeps_value_error_compatibility():
    for error_type in (
        FormatConfigError,
        FormatParseError,
        FormatUnsupportedError,
        FormatValidationError,
        FormatWriteError,
    ):
        error = error_type("boom", source="a.txt", line=3, code="test")
        assert isinstance(error, FormatError)
        assert isinstance(error, ValueError)
        assert str(error) == "boom"
        assert error.source == "a.txt"
        assert error.line == 3
        assert error.code == "test"


def _backend_imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append(node.module or "")
    return found


def test_format_adapters_and_registry_do_not_import_qt_views_or_database():
    """Adapters must stay format-only; DB/JSON belongs to sources/sinks."""

    checked = [
        FORMATS_DIR / "contract.py",
        FORMATS_DIR / "errors.py",
        FORMATS_DIR / "registry.py",
        FORMATS_DIR / "adapters" / "yolo.py",
    ]
    for path in checked:
        for module in _backend_imports(path):
            assert not module.startswith("PyQt6"), (path, module)
            assert not module.startswith("anylabeling.views"), (path, module)
            assert not module.startswith(
                "anylabeling.services.dataset"
            ), (path, module)
