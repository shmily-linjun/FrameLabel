"""Unit tests for DB-backed per-dataset evaluation model list (schema v6)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.errors import DatasetError
from anylabeling.services.dataset.project_file import (
    ensure_project_file,
    read_project_file,
)
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.evaluation.model_library import (
    EVAL_MODELS_KEY,
    list_dataset_model_entries,
    migrate_legacy_xalp_to_db,
    resolve_model_configs,
    save_dataset_model,
    table_exists,
)

SUPPORTED = {"yolo11", "yolo11_seg", "rfdetr"}


@pytest.fixture()
def dataset_db(tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    ensure_project_file(root)
    db = DatasetDatabase.create(str(root / "xanylabeling.db"), name="demo")
    DatasetRepository(db)
    yield db, root
    try:
        db.close()
    except Exception:
        pass


def _config_for(stem: str, folder: Path, classes=None, *, raw_name=None):
    folder.mkdir(parents=True, exist_ok=True)
    onnx = folder / f"{stem}.onnx"
    if not onnx.exists():
        onnx.write_bytes(b"fake-onnx-bytes")
    cfg = {
        "type": "yolo11",
        "name": raw_name or f"_custom_onnx_{stem}",
        "provider": "Imported ONNX",
        "display_name": stem,
        "model_path": str(onnx),
        "classes": classes if classes is not None else ["bolt"],
        "input_width": 640,
        "input_height": 640,
        "conf_threshold": 0.25,
    }
    yaml_path = folder / f"{stem}.yaml"
    yaml_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return cfg, str(yaml_path), onnx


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
            assert not n.startswith(("PyQt6", "PySide6", "anylabeling.views")), n


def test_save_and_list_roundtrip_with_dataset_key_normalization(dataset_db):
    db, _root = dataset_db
    assert table_exists(db)
    cfg, y, _ = _config_for("a", _root / "models")

    saved = save_dataset_model(db, {**cfg, "config_file": y, "is_custom_model": True})
    assert saved["model_key"] == "_custom_onnx_a"
    # Verbatim names (e.g. test fixture keys) are not forcibly renamed either.
    save_dataset_model(
        db, {**cfg, "config_file": y, "display_name": "Renamed", "is_custom_model": True}
    )
    entries = list_dataset_model_entries(db)
    assert len(entries) == 1  # same model_key upserts, no duplicate (before plain_key)
    assert entries[0]["display_name"] == "Renamed"
    assert entries[0]["config"]["name"] == "_custom_onnx_a"
    save_dataset_model(db, {**cfg, "name": "plain_key", "config_file": str(y) + ".plain"})
    keys = {e["model_key"] for e in list_dataset_model_entries(db)}
    assert "plain_key" in keys


def test_persistence_across_close_and_per_dataset_isolation(tmp_path):
    cfg_a, y_a, _ = _config_for("da", tmp_path / "ma")
    cfg_b, y_b, _ = _config_for("db", tmp_path / "mb")

    root_a = tmp_path / "dsA"
    root_b = tmp_path / "dsB"
    root_a.mkdir()
    root_b.mkdir()
    db_a = DatasetDatabase.create(str(root_a / "xanylabeling.db"), name="A")
    db_b = DatasetDatabase.create(str(root_b / "xanylabeling.db"), name="B")
    try:
        save_dataset_model(db_a, {**cfg_a, "config_file": y_a})
        save_dataset_model(db_b, {**cfg_b, "config_file": y_b})
        assert len(list_dataset_model_entries(db_a)) == 1
        assert list_dataset_model_entries(db_b)[0]["display_name"] == "db"
        path_a = db_a.path
        db_a.close()
    finally:
        try:
            db_b.close()
        except Exception:
            pass

    # Reopen after close (simulates software restart) -> list restored from DB.
    db_a2 = DatasetDatabase.open(path_a)
    try:
        entries = list_dataset_model_entries(db_a2)
        assert len(entries) == 1 and entries[0]["model_key"] == "_custom_onnx_da"
    finally:
        db_a2.close()


def test_config_snapshot_preserves_int_key_classes(dataset_db):
    db, root = dataset_db
    cfg, y, _ = _config_for("cls", root / "m", classes={0: "cat", 1: "dog"})
    cfg["type"] = "rfdetr"
    save_dataset_model(db, {**cfg, "config_file": y})

    entries = list_dataset_model_entries(db)
    loaded_classes = entries[0]["config"]["classes"]
    assert loaded_classes == {0: "cat", 1: "dog"}
    assert all(isinstance(k, int) for k in loaded_classes)

    # ModelManager clears its list AND YAML deleted -> snapshot still resolves.
    os_unlink(Path(y))
    resolved = resolve_model_configs(entries, [], SUPPORTED)
    got = resolved["_custom_onnx_cls"]
    assert got["classes"] == {0: "cat", 1: "dog"}
    assert all(isinstance(k, int) for k in got["classes"])


def os_unlink(p: Path):
    p.unlink()


def test_resolution_prefers_available_config_for_fp32(dataset_db):
    db, root = dataset_db
    cfg, y, _ = _config_for("pref", root / "m")
    save_dataset_model(db, {**cfg, "config_file": y, "conf_threshold": 0.25})
    available = {
        **cfg,
        "config_file": y,
        "name": "_custom_onnx_pref",
        "conf_threshold": 0.99,
        "is_custom_model": True,
    }
    resolved = resolve_model_configs(
        list_dataset_model_entries(db), [available], SUPPORTED
    )
    # Live ModelManager config wins for normal fp32 entry.
    assert resolved["_custom_onnx_pref"]["conf_threshold"] == 0.99


def test_precision_variants_have_independent_model_keys(dataset_db):
    """Schema already supports FP32/FP16 variant rows side by side (T40 prep)."""
    db, root = dataset_db
    cfg, y, _ = _config_for("v", root / "m")
    cfg_file = y
    save_dataset_model(db, {**cfg, "config_file": cfg_file}, model_key="_custom_onnx_v", precision="fp32")
    save_dataset_model(
        db,
        {**cfg, "config_file": cfg_file, "name": "_custom_onnx_v__fp16"},
        model_key="_custom_onnx_v__fp16",
        precision="fp16",
    )
    entries = list_dataset_model_entries(db)
    assert {e["precision"] for e in entries} == {"fp32", "fp16"}
    resolved = resolve_model_configs(entries, [], SUPPORTED)
    assert set(resolved) == {"_custom_onnx_v", "_custom_onnx_v__fp16"}
    assert resolved["_custom_onnx_v"]["precision"] == "fp32"
    assert resolved["_custom_onnx_v__fp16"]["precision"] == "fp16"
    assert resolved["_custom_onnx_v__fp16"]["name"] == "_custom_onnx_v__fp16"


def test_read_only_connection_rejects_writes_at_db_layer(tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    cfg, y, _ = _config_for("ro", tmp_path / "m")
    path = root / "xanylabeling.db"
    w = DatasetDatabase.create(str(path), name="ro-test")
    save_dataset_model(w, {**cfg, "config_file": y})
    w.close()

    ro = DatasetDatabase.open(str(path), read_only=True)
    try:
        # Reads persisted rows fine...
        assert len(list_dataset_model_entries(ro)) == 1
        # ...but write is refused by database transaction layer.
        with pytest.raises(DatasetError):
            save_dataset_model(ro, {**cfg, "config_file": y})
    finally:
        ro.close()


def test_unmigrated_v5_read_only_without_table_is_safe(tmp_path):
    path = tmp_path / "old5.db"
    db = DatasetDatabase.create(str(path), name="v5")
    db.close()
    import sqlite3

    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("DROP TABLE evaluation_model")
    conn.execute("PRAGMA user_version = 5")
    conn.close()

    ro = DatasetDatabase.open(str(path), read_only=True)
    try:
        assert not table_exists(ro)
        assert list_dataset_model_entries(ro) == []
        cfg, y, _ = _config_for("x", tmp_path / "m")
        with pytest.raises(DatasetError):
            save_dataset_model(ro, {**cfg, "config_file": y})
    finally:
        ro.close()


def test_cross_connection_data_version_notices_model_commit(tmp_path):
    """SQLite data_version changes on reader when writer saves a model.

    This is what the T12 2A read-only window's 1s polling uses — JSON .xalp
    writes could never trigger it.
    """
    root = tmp_path / "ds"
    root.mkdir()
    cfg, y, _ = _config_for("mv", tmp_path / "m")
    db_path = root / "xanylabeling.db"
    writer = DatasetDatabase.create(str(db_path), name="shared")
    reader = DatasetDatabase.open(str(db_path), read_only=True)
    try:
        before_version = reader.data_version()
        save_dataset_model(writer, {**cfg, "config_file": y})
        after_version = reader.data_version()
        assert after_version != before_version
        assert len(list_dataset_model_entries(reader)) == 1
    finally:
        reader.close()
        writer.close()


def test_legacy_xalp_migration_runs_once_and_never_resurrects(dataset_db):
    db, root = dataset_db
    cfg, y, _ = _config_for("leg", root / "models")
    legacy_entry = {
        "config_file": y,
        "name": "_custom_onnx_leg",
        "display_name": "leg",
    }
    project_file = next(root.glob("*.xalp"))
    manifest = read_project_file(project_file)
    manifest[EVAL_MODELS_KEY] = [legacy_entry]
    project_file.write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )

    migrated = migrate_legacy_xalp_to_db(db, root)
    assert migrated == 1
    entries = list_dataset_model_entries(db)
    assert len(entries) == 1 and entries[0]["model_key"] == "_custom_onnx_leg"
    after_manifest = read_project_file(project_file)
    assert EVAL_MODELS_KEY not in after_manifest

    # Second call is a no-op; deleting DB row later is never resurrected.
    assert migrate_legacy_xalp_to_db(db, root) == 0
    db.execute("DELETE FROM evaluation_model")
    assert migrate_legacy_xalp_to_db(db, root) == 0
    assert list_dataset_model_entries(db) == []


def test_legacy_migration_skips_entries_with_missing_yaml_without_partial_loss(
    dataset_db,
):
    db, root = dataset_db
    cfg, y, _ = _config_for("good", root / "models")
    project_file = next(root.glob("*.xalp"))
    manifest = read_project_file(project_file)
    manifest[EVAL_MODELS_KEY] = [
        {"config_file": str(root / "missing.yaml"), "name": "_custom_missing"},
        {"config_file": y, "name": "_custom_onnx_good", "display_name": "good"},
    ]
    project_file.write_text(json.dumps(manifest), encoding="utf-8")

    assert migrate_legacy_xalp_to_db(db, root) == 1
    entries = list_dataset_model_entries(db)
    assert len(entries) == 1 and entries[0]["model_key"] == "_custom_onnx_good"
    assert EVAL_MODELS_KEY not in read_project_file(project_file)
