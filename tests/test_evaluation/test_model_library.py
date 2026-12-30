"""Unit tests for per-dataset evaluation model list service (fork.140)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from anylabeling.services.dataset.project_file import (
    ensure_project_file,
    read_project_file,
)
from anylabeling.services.evaluation.model_library import (
    EVAL_MODELS_KEY,
    entry_from_config,
    load_dataset_model_entries,
    resolve_model_configs,
    sanitize_entries,
    upsert_dataset_model_entry,
    upsert_entry_list,
)

SUPPORTED = {"yolo11", "yolo11_seg"}


def _make_yaml_config(
    folder: Path, stem: str, *, model_type="yolo11", raw_name=None
) -> tuple[dict, Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    onnx = folder / f"{stem}.onnx"
    onnx.write_bytes(b"fake-onnx-for-config-test")
    raw_name = raw_name or f"onnx_{stem}"
    cfg = {
        "type": model_type,
        "name": raw_name,
        "provider": "Imported ONNX",
        "display_name": stem,
        "model_path": str(onnx),
        "classes": ["bolt", "123"],
        "conf_threshold": 0.25,
        "input_width": 640,
        "input_height": 640,
    }
    yaml_path = folder / f"{stem}.yaml"
    yaml_path.write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return cfg, yaml_path, onnx


def _manager_view_of(cfg, yaml_path: Path):
    """Shape the dict the way ModelManager.load_model_configs exposes it."""

    shown = dict(cfg)
    name = shown["name"]
    if not name.startswith("_custom_"):
        name = f"_custom_{name}"
    shown["name"] = name
    shown["config_file"] = str(yaml_path.resolve())
    shown["is_custom_model"] = True
    return shown


def test_service_module_has_no_qt_or_views_imports():
    import ast

    import anylabeling.services.evaluation.model_library as ml

    tree = ast.parse(Path(ml.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for n in names:
            assert not n.startswith(
                ("PyQt6", "PySide6", "anylabeling.views")
            ), n


def test_roundtrip_and_per_dataset_isolation(tmp_path):
    root_a = tmp_path / "dsA"
    root_b = tmp_path / "dsB"
    root_a.mkdir()
    root_b.mkdir()
    ensure_project_file(root_a)
    ensure_project_file(root_b)

    cfg_a1, y_a1, _ = _make_yaml_config(tmp_path / "models", "a1")
    cfg_a2, y_a2, _ = _make_yaml_config(tmp_path / "models", "a2")
    cfg_b1, y_b1, _ = _make_yaml_config(tmp_path / "models", "b1")

    upsert_dataset_model_entry(
        root_a, _manager_view_of(cfg_a1, y_a1)
    )
    upsert_dataset_model_entry(
        root_a, _manager_view_of(cfg_a2, y_a2)
    )
    upsert_dataset_model_entry(
        root_b, _manager_view_of(cfg_b1, y_b1)
    )

    a_entries = load_dataset_model_entries(root_a)
    b_entries = load_dataset_model_entries(root_b)
    assert [Path(e["config_file"]).name for e in a_entries] == [
        "a1.yaml",
        "a2.yaml",
    ]
    assert [Path(e["config_file"]).name for e in b_entries] == ["b1.yaml"]

    # Raw JSON on disk contains the persisted list.
    manifest = read_project_file(root_a / f"{root_a.name}.xalp")
    assert len(manifest[EVAL_MODELS_KEY]) == 2


def test_upsert_dedups_and_preserves_unknown_and_core_fields(tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    path, original = ensure_project_file(root)
    # Add custom extension key manually first.
    raw = read_project_file(path)
    raw["custom_note"] = "keep-me"
    path.write_text(json.dumps(raw), encoding="utf-8")

    cfg, y, _ = _make_yaml_config(tmp_path / "models", "m1")
    shown = _manager_view_of(cfg, y)
    upsert_dataset_model_entry(root, shown)
    # Re-upsert with forward slashes (path variation) -> same single entry.
    alt = dict(shown)
    alt["config_file"] = shown["config_file"].replace("\\", "/")
    entries = upsert_dataset_model_entry(root, alt)

    assert len(entries) == 1
    on_disk = read_project_file(path)
    assert on_disk["custom_note"] == "keep-me"
    assert on_disk["project_uuid"] == original["project_uuid"]
    assert on_disk["database"] == original["database"]
    assert on_disk[EVAL_MODELS_KEY][0]["config_file"] == shown["config_file"]


def test_ensure_project_file_repair_preserves_evaluation_models(tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    cfg, y, _ = _make_yaml_config(tmp_path / "models", "keep")
    upsert_dataset_model_entry(root, _manager_view_of(cfg, y))

    # Simulate stale core field -> ensure_project_file rewrites core fields.
    p, _ = ensure_project_file(root)
    raw = read_project_file(p)
    raw["name"] = "stale-old-name"
    p.write_text(json.dumps(raw), encoding="utf-8")
    _, repaired = ensure_project_file(root, name="repaired")
    assert repaired[EVAL_MODELS_KEY] == load_dataset_model_entries(root)
    assert len(repaired[EVAL_MODELS_KEY]) == 1


def test_corrupt_manifest_or_missing_root_returns_empty_and_recovers(tmp_path):
    missing_dir = tmp_path / "does_not_exist"
    assert load_dataset_model_entries(missing_dir) == []
    empty_dir = tmp_path / "empty_ds"
    empty_dir.mkdir()
    assert load_dataset_model_entries(empty_dir) == []

    # Corrupt JSON manifest -> load returns [] without raising.
    bad = tmp_path / "bad_json"
    bad.mkdir()
    (bad / "bad_json.xalp").write_text("{broken", encoding="utf-8")
    assert load_dataset_model_entries(bad) == []

    # Non-list value for key -> sanitized to [].
    sanitize_ok = bad / "bad_json.xalp"
    sanitize_ok.write_text(
        json.dumps({"format_version": 1, EVAL_MODELS_KEY: "not-a-list"}),
        encoding="utf-8",
    )
    assert load_dataset_model_entries(bad) == []
    assert sanitize_entries([None, {}, {"config_file": ""}, 123]) == []


def test_resolve_prefers_available_and_does_not_mutate_original(tmp_path):
    cfg, y, _ = _make_yaml_config(tmp_path / "m", "pref")
    shown = _manager_view_of(cfg, y)
    shown["extra_marker"] = 1
    entries = [entry_from_config(shown)]
    resolved = resolve_model_configs(entries, [shown], SUPPORTED)
    assert list(resolved) == [shown["name"]]
    resolved[shown["name"]]["extra_marker"] = 2
    assert shown["extra_marker"] == 1


def test_resolve_falls_back_to_yaml_and_keeps_string_class_names(tmp_path):
    cfg, y, onnx = _make_yaml_config(
        tmp_path / "m", "evict", raw_name="custom_evict_model"
    )
    entry = entry_from_config({"config_file": str(y), "name": "custom_evict_model"})
    # Simulate eviction from global ModelManager (available_configs empty).
    resolved = resolve_model_configs([entry], [], SUPPORTED)
    expected_name = "_custom_custom_evict_model"
    assert list(resolved) == [expected_name]
    got = resolved[expected_name]
    assert got["is_custom_model"] is True
    assert Path(got["config_file"]) == Path(str(y)).resolve()
    assert Path(got["model_path"]) == onnx
    assert got["input_width"] == 640 and got["input_height"] == 640
    # load_model_config preserves numeric-looking class strings.
    assert got["classes"] == ["bolt", "123"]
    assert all(isinstance(c, str) for c in got["classes"])


def test_resolve_skips_missing_bad_yaml_and_unsupported_type(tmp_path):
    cfg_ok, y_ok, _ = _make_yaml_config(tmp_path / "m", "ok")
    cfg_bad_type, y_bad_type, _ = _make_yaml_config(
        tmp_path / "m", "sam_like", model_type="segment_anything"
    )
    y_broken = tmp_path / "m" / "broken.yaml"
    y_broken.write_text("type: [unclosed", encoding="utf-8")
    y_missing = tmp_path / "m" / "missing.yaml"

    entries = [
        entry_from_config({"config_file": str(y_missing)}),
        entry_from_config({"config_file": str(y_broken)}),
        entry_from_config({"config_file": str(y_bad_type)}),
        entry_from_config({"config_file": str(y_ok)}),
    ]
    resolved = resolve_model_configs(entries, [], SUPPORTED)
    assert list(resolved) == ["_custom_onnx_ok"]
    assert resolved["_custom_onnx_ok"]["display_name"] == "ok"


def test_entry_from_config_requires_config_file():
    with pytest.raises(ValueError):
        entry_from_config({"display_name": "no path"})


def test_upsert_entry_list_is_pure(tmp_path):
    cfg, y, _ = _make_yaml_config(tmp_path / "m", "pure")
    base = [{"config_file": str(y), "name": "old", "display_name": "Old"}]
    merged = upsert_entry_list(base, _manager_view_of(cfg, y))
    assert len(merged) == 1
    assert base[0]["name"] == "old"  # input list untouched
    assert merged[0]["display_name"] == "pure"
