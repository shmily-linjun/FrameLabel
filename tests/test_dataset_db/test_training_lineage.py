"""Training run / image lineage service tests (T33, fork.121).

The lineage service records which dataset snapshot and images a training run
actually consumed and which model it produced, in the machine-scoped
``platform.db`` (app schema version 4).  These tests cover the schema, the
capture of YAML / classification / dataset-database-view inputs, the single
transaction write, the finish/export updates, the read-only queries and the
safety boundaries (no DB creation on failed capture or read, no dataset-database
or T31/T32 side effects, append-only audit).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sqlite3
import uuid
from pathlib import Path

import pytest

from anylabeling.services.app_state import (
    APP_SCHEMA_STATEMENTS,
    APP_SCHEMA_VERSION,
    ensure_app_schema,
)
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import (
    DATABASE_FILENAME,
    DatasetDatabase,
)
from anylabeling.services.dataset.inbox_transfer import list_transfers
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.formats.yaml_io import save_yaml_config
from anylabeling.services.training import lineage
from anylabeling.services.training.dataset.contract import DatasetEntry
from anylabeling.services.training.dataset.view import (
    build_database_training_view,
)

UTC_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")

TRAINING_RUN_COLUMNS = {
    "id",
    "run_uuid",
    "framework",
    "model_name",
    "model_path",
    "exported_model_path",
    "model_config_path",
    "operator_name",
    "dataset_mode",
    "dataset_uuid",
    "dataset_path",
    "dataset_root",
    "data_yaml",
    "snapshot_hash",
    "source_fingerprint",
    "image_count",
    "train_count",
    "val_count",
    "test_count",
    "none_count",
    "class_count",
    "classes_json",
    "args_json",
    "status",
    "error",
    "project_path",
    "best_weights",
    "started_at",
    "finished_at",
    "app_version",
    "details_json",
}

TRAINING_RUN_IMAGE_COLUMNS = {
    "id",
    "run_uuid",
    "ordinal",
    "image_path",
    "source_path",
    "image_path_key",
    "source_path_key",
    "rel_path",
    "split",
    "content_sha256",
    "label_sha256",
    "source_image_id",
    "source_rel_path",
    "source_dataset_uuid",
}

TRAINING_RUN_INDEXES = {
    "ix_training_run_status",
    "ix_training_run_started",
    "ix_training_run_dataset_uuid",
    "ix_training_run_dataset_path",
    "ix_training_run_model_path",
    "ix_training_run_exported_model",
    "ix_training_run_snapshot_hash",
}

TRAINING_RUN_IMAGE_INDEXES = {
    "ix_training_run_image_run",
    "ix_training_run_image_content",
    "ix_training_run_image_path",
    "ix_training_run_image_source_path",
}


# --- helpers ---------------------------------------------------------------
def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _image_bytes(split: str, name: str) -> bytes:
    return f"image:{split}/{name}".encode("utf-8")


def _abs(path) -> str:
    return os.path.abspath(str(path))


def _path_key(path) -> str:
    return os.path.normcase(_abs(path)).replace("\\", "/")


def _make_yaml_dataset(
    root: Path, splits: dict, names=("cat", "dog")
) -> Path:
    """Create a YOLO dataset; ``splits`` maps split -> [(name, label)].

    ``label`` is the label file text; ``None`` means "no label file" and ""
    means an explicit empty label file.
    """

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for split, images in splits.items():
        images_dir = root / "images" / split
        labels_dir = root / "labels" / split
        images_dir.mkdir(parents=True, exist_ok=True)
        labels_dir.mkdir(parents=True, exist_ok=True)
        for name, label in images:
            (images_dir / name).write_bytes(_image_bytes(split, name))
            if label is not None:
                stem = os.path.splitext(name)[0]
                (labels_dir / (stem + ".txt")).write_text(
                    label, encoding="utf-8"
                )
    data = {
        "path": str(root).replace("\\", "/"),
        "nc": len(names),
        "names": list(names),
    }
    for split in ("train", "val", "test"):
        if split in splits:
            data[split] = f"images/{split}"
    data_yaml = root / "data.yaml"
    assert save_yaml_config(data, str(data_yaml))
    return data_yaml


def _yaml_args(data_yaml, **extra):
    args = {
        "data": str(data_yaml),
        "model": "yolo11n.pt",
        "project": str(Path(data_yaml).parent.parent / "project"),
        "name": "exp1",
        "device": ["0"],
        "epochs": 5,
    }
    args.update(extra)
    return args


def _expected_hash(rows) -> str:
    tuples = sorted(
        (row["content_sha256"], row["split"], row["label_sha256"])
        for row in rows
    )
    material = "\n".join("{}|{}|{}".format(*item) for item in tuples)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _tables(platform) -> set:
    connection = sqlite3.connect(str(platform))
    try:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        connection.close()


def _indexes(platform, table: str) -> set:
    connection = sqlite3.connect(str(platform))
    try:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'index' AND tbl_name = ?",
                (table,),
            )
        }
    finally:
        connection.close()


def _columns(platform, table: str) -> set:
    connection = sqlite3.connect(str(platform))
    try:
        return {
            row[1]
            for row in connection.execute(f"PRAGMA table_info({table})")
        }
    finally:
        connection.close()


def _meta_version(platform):
    connection = sqlite3.connect(str(platform))
    try:
        row = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        return row[0] if row is not None else None
    finally:
        connection.close()


def _legacy_statements(*excluded: str) -> list:
    return [
        statement
        for statement in APP_SCHEMA_STATEMENTS
        if not any(tag in statement for tag in excluded)
    ]


def _build_legacy_platform(path: Path, version: str) -> None:
    """Build a v2/v3 platform DB (v3 keeps the T31 inbox ledger, no lineage)."""

    path.parent.mkdir(parents=True, exist_ok=True)
    excluded = ["training_run"]
    if version == "2":
        excluded.append("inbox_transfer")
    connection = sqlite3.connect(str(path))
    try:
        for statement in _legacy_statements(*excluded):
            connection.execute(statement)
        connection.execute(
            "INSERT INTO operator (name, name_key, password_hash, "
            "password_salt, password_iterations, is_admin, created_at) "
            "VALUES ('王五', '王五', 'h', 's', 1, 1, '2026-01-01')"
        )
        connection.execute(
            "INSERT INTO dataset_registry (uuid, db_path, display_name, "
            "root_path, created_at) VALUES ('old-uuid', "
            "'C:/ds/xanylabeling.db', 'Old', 'C:/ds', '2026-01-01')"
        )
        if version == "3":
            connection.execute(
                "INSERT INTO inbox_transfer (transfer_uuid, created_at, "
                "operator_name, source_dataset_uuid, source_db_path, "
                "target_dataset_uuid, target_db_path, mode, result, "
                "content_sha256) VALUES ('old-transfer', '2026-01-01', "
                "'王五', 'src-uuid', 'C:/inbox/xanylabeling.db', "
                "'tgt-uuid', 'C:/target/xanylabeling.db', 'move', "
                "'moved', 'old-sha')"
            )
        connection.execute(
            "INSERT OR REPLACE INTO meta (key, value) "
            "VALUES ('schema_version', ?)",
            (version,),
        )
        connection.commit()
    finally:
        connection.close()


def _shape(label: str, shape_id: str) -> dict:
    return {
        "label": label,
        "score": None,
        "points": [[2.0, 2.0], [18.0, 2.0], [18.0, 12.0], [2.0, 12.0]],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def _build_database_dataset(root: Path, images: list) -> dict:
    """Create a real dataset database with images/annotations."""

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(
        str(root / DATABASE_FILENAME), name="db-demo"
    )
    repository = DatasetRepository(database)
    ids = {}
    for spec in images:
        rel = spec["rel_path"]
        payload = spec.get("payload", ("db:" + rel).encode("utf-8"))
        image_path = root / rel
        image_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(payload)
        sha = spec.get("content_sha256", _sha(payload))
        image_id = repository.add_image(
            rel,
            width=20,
            height=15,
            split=spec.get("split", "train"),
            content_sha256=sha,
        )
        repository.save_annotation(
            image_id,
            ImageAnnotation(
                shapes=[
                    _shape(
                        spec.get("label", "bolt"),
                        "shape-" + rel.replace("/", "-"),
                    )
                ],
                tags=[],
            ),
        )
        ids[rel] = image_id
    return {
        "database": database,
        "repository": repository,
        "ids": ids,
        "db_path": root / DATABASE_FILENAME,
        "uuid": repository.dataset()["uuid"],
        "root": root,
    }


def _database_source(built: dict) -> dict:
    return {
        "mode": "database",
        "database_path": str(built["db_path"]),
        "dataset_uuid": built["uuid"],
        "dataset_root": str(built["root"]),
    }


def _database_view(built: dict, work_root: Path):
    try:
        return build_database_training_view(
            built["repository"], str(work_root), task_type="Detect"
        )
    finally:
        built["database"].close()


# --- platform schema -------------------------------------------------------
def test_platform_schema_v4_has_training_tables_indexes_and_constraints(
    dataset_tmp,
):
    assert APP_SCHEMA_VERSION == "4"
    platform = dataset_tmp / "platform.db"
    connection = sqlite3.connect(str(platform))
    try:
        ensure_app_schema(connection)
        ensure_app_schema(connection)  # idempotent
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        run_indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'index' AND tbl_name = 'training_run'"
            )
        }
        image_indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'index' AND tbl_name = 'training_run_image'"
            )
        }
        run_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(training_run)")
        }
        image_columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(training_run_image)"
            )
        }
        foreign_key_columns = (
            "id",
            "seq",
            "table",
            "from",
            "to",
            "on_update",
            "on_delete",
            "match",
        )
        foreign_keys = [
            dict(zip(foreign_key_columns, row))
            for row in connection.execute(
                "PRAGMA foreign_key_list(training_run_image)"
            )
        ]
    finally:
        connection.close()

    assert version == "4"
    assert {
        "operator",
        "meta",
        "dataset_registry",
        "dataset_registry_event",
        "inbox_transfer",
        "training_run",
        "training_run_image",
    }.issubset(tables)
    assert "checked" not in tables
    assert TRAINING_RUN_INDEXES.issubset(run_indexes)
    assert TRAINING_RUN_IMAGE_INDEXES.issubset(image_indexes)
    assert run_columns == TRAINING_RUN_COLUMNS
    assert image_columns == TRAINING_RUN_IMAGE_COLUMNS
    assert "state" not in run_columns and "checked" not in run_columns
    assert "state" not in image_columns and "checked" not in image_columns
    assert len(foreign_keys) == 1
    fk = foreign_keys[0]
    assert fk["table"] == "training_run"
    assert fk["from"] == "run_uuid" and fk["to"] == "run_uuid"
    assert fk["on_delete"].upper() == "CASCADE"

    # CHECK(status) and UNIQUE(run_uuid, ordinal) are enforced by the schema.
    connection = sqlite3.connect(str(platform))
    try:
        connection.execute(
            "INSERT INTO training_run (run_uuid, started_at, status) "
            "VALUES ('run-1', '2026-01-01T00:00:00.000Z', 'running')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO training_run (run_uuid, started_at, status) "
                "VALUES ('run-2', '2026-01-01T00:00:00.000Z', 'bogus')"
            )
        connection.execute(
            "INSERT INTO training_run_image (run_uuid, ordinal, image_path) "
            "VALUES ('run-1', 0, 'C:/ds/a.jpg')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO training_run_image (run_uuid, ordinal, image_path) "
                "VALUES ('run-1', 0, 'C:/ds/b.jpg')"
            )
        connection.rollback()
    finally:
        connection.close()


def test_platform_v2_database_upgrades_in_place_via_training_run(dataset_tmp):
    platform = dataset_tmp / "platform.db"
    _build_legacy_platform(platform, "2")
    assert _meta_version(platform) == "2"
    assert "training_run" not in _tables(platform)
    legacy_mtime = platform.stat().st_mtime_ns

    data_yaml = _make_yaml_dataset(
        dataset_tmp / "ds", {"train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")]}
    )

    # Read queries and stale updates never upgrade or create the schema.
    assert lineage.list_runs(platform_db_path=str(platform)) == []
    assert lineage.get_run("nope", platform_db_path=str(platform)) is None
    assert (
        lineage.finish_training_run(
            "nope", "completed", platform_db_path=str(platform)
        )
        is False
    )
    assert (
        lineage.record_exported_model(
            "nope", "C:/out/model.onnx", platform_db_path=str(platform)
        )
        is False
    )
    assert _meta_version(platform) == "2"
    assert "training_run" not in _tables(platform)
    # Neither read-only queries nor stale updates modified the legacy file.
    assert platform.stat().st_mtime_ns == legacy_mtime

    run = lineage.start_training_run(
        _yaml_args(data_yaml),
        framework="ultralytics",
        platform_db_path=str(platform),
    )
    assert _meta_version(platform) == "4"
    assert {"training_run", "training_run_image", "inbox_transfer"}.issubset(
        _tables(platform)
    )
    connection = sqlite3.connect(str(platform))
    try:
        operators = connection.execute(
            "SELECT name FROM operator"
        ).fetchall()
        registry = connection.execute(
            "SELECT uuid, display_name FROM dataset_registry"
        ).fetchall()
        run_count = connection.execute(
            "SELECT COUNT(*) FROM training_run"
        ).fetchone()[0]
    finally:
        connection.close()
    assert operators == [("王五",)]
    assert registry == [("old-uuid", "Old")]
    assert run_count == 1
    assert lineage.get_run(run["run_uuid"], platform_db_path=str(platform))
    # T31's ledger stays usable on the upgraded database.
    assert list_transfers(platform_db_path=str(platform)) == []
    assert _meta_version(platform) == "4"


def test_platform_v3_database_upgrades_in_place_and_keeps_inbox_ledger(
    dataset_tmp,
):
    platform = dataset_tmp / "platform.db"
    _build_legacy_platform(platform, "3")
    assert _meta_version(platform) == "3"
    assert "inbox_transfer" in _tables(platform)
    assert "training_run" not in _tables(platform)
    legacy_mtime = platform.stat().st_mtime_ns

    data_yaml = _make_yaml_dataset(
        dataset_tmp / "ds", {"train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")]}
    )

    assert lineage.list_runs(platform_db_path=str(platform)) == []
    assert _meta_version(platform) == "3"
    assert "training_run" not in _tables(platform)
    assert platform.stat().st_mtime_ns == legacy_mtime

    run = lineage.start_training_run(
        _yaml_args(data_yaml),
        framework="ultralytics",
        platform_db_path=str(platform),
    )
    assert _meta_version(platform) == "4"
    assert {"training_run", "training_run_image", "inbox_transfer"}.issubset(
        _tables(platform)
    )
    rows = list_transfers(platform_db_path=str(platform))
    assert [row["transfer_uuid"] for row in rows] == ["old-transfer"]
    assert rows[0]["operator_name"] == "王五"
    assert _meta_version(platform) == "4"
    connection = sqlite3.connect(str(platform))
    try:
        operators = connection.execute("SELECT name FROM operator").fetchall()
        registry = connection.execute(
            "SELECT uuid FROM dataset_registry"
        ).fetchall()
    finally:
        connection.close()
    assert operators == [("王五",)]
    assert registry == [("old-uuid",)]
    assert (
        lineage.finish_training_run(
            run["run_uuid"], "completed", platform_db_path=str(platform)
        )
        is True
    )
    assert lineage.get_run(
        run["run_uuid"], platform_db_path=str(platform)
    )["status"] == "completed"


# --- basic helpers ---------------------------------------------------------
def test_file_sha256_and_default_platform_path(dataset_tmp, monkeypatch):
    payload = b"lineage-sha-payload"
    image = dataset_tmp / "a.bin"
    image.write_bytes(payload)
    assert lineage.file_sha256(str(image)) == _sha(payload)
    assert lineage.file_sha256("") == ""
    with pytest.raises(OSError):
        lineage.file_sha256(str(dataset_tmp / "missing.bin"))

    platform = dataset_tmp / "patched" / "platform.db"
    monkeypatch.setattr(
        "anylabeling.services.identity.session.default_database_path",
        lambda: str(platform),
    )
    assert lineage.default_platform_db_path() == str(platform)
    data_yaml = _make_yaml_dataset(
        dataset_tmp / "ds", {"train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")]}
    )
    run = lineage.start_training_run(
        _yaml_args(data_yaml), framework="ultralytics"
    )
    assert platform.is_file()
    assert [
        row["run_uuid"] for row in lineage.list_runs()
    ] == [run["run_uuid"]]
    assert lineage.get_run(run["run_uuid"])["image_count"] == 1


# --- capture: YAML ---------------------------------------------------------
def test_capture_yaml_dataset_records_snapshot_fields(dataset_tmp):
    root = dataset_tmp / "yaml-ds"
    data_yaml = _make_yaml_dataset(
        root,
        {
            "train": [
                ("a.jpg", "0 0.5 0.5 0.2 0.2\n"),
                ("b.jpg", "0 0.4 0.4 0.1 0.1\n1 0.6 0.6 0.2 0.2\n"),
            ],
            "val": [("c.jpg", None)],
            "test": [("d.jpg", "")],
        },
    )
    source = {
        "mode": "yaml",
        "dataset_root": str(root),
        "source_data_yaml": str(data_yaml),
    }
    args = _yaml_args(
        data_yaml,
        model="yolo11n.pt",
        device=["0", "1"],
        epochs=7,
        password="do-not-store",
        api_key="also-secret",
        extra_object=object(),
        path_object=Path("relative/path"),
        tags={"a", "b"},
    )
    snapshot = lineage.capture_training_snapshot(
        args, framework="ultralytics", source=source
    )

    assert snapshot["framework"] == "ultralytics"
    assert snapshot["model_name"] == "yolo11n.pt"
    assert snapshot["model_path"] == "yolo11n.pt"
    assert snapshot["project_path"] == _abs(
        root.parent / "project" / "exp1"
    )
    assert snapshot["dataset_mode"] == "yaml"
    assert snapshot["dataset_uuid"] == ""
    assert snapshot["dataset_path"] == _abs(data_yaml)
    assert snapshot["dataset_root"] == _abs(root)
    assert snapshot["data_yaml"] == _abs(data_yaml)
    assert snapshot["source_fingerprint"] == ""
    assert snapshot["image_count"] == 4
    assert snapshot["train_count"] == 2
    assert snapshot["val_count"] == 1
    assert snapshot["test_count"] == 1
    assert snapshot["none_count"] == 0
    assert snapshot["class_count"] == 2
    assert snapshot["classes"] == ["cat", "dog"]
    assert json.loads(snapshot["classes_json"]) == ["cat", "dog"]

    rows = snapshot["images"]
    assert [row["ordinal"] for row in rows] == [0, 1, 2, 3]
    assert [row["rel_path"] for row in rows] == [
        "images/train/a.jpg",
        "images/train/b.jpg",
        "images/val/c.jpg",
        "images/test/d.jpg",
    ]
    assert [row["split"] for row in rows] == [
        "train",
        "train",
        "val",
        "test",
    ]
    for row in rows:
        assert row["image_path"] == _abs(root / row["rel_path"])
        assert row["source_path"] == row["image_path"]
        assert row["image_path_key"] == _path_key(row["image_path"])
        assert row["source_path_key"] == _path_key(row["image_path"])
        assert row["content_sha256"] == _sha(
            Path(row["image_path"]).read_bytes()
        )
        assert row["source_image_id"] is None
        assert row["source_rel_path"] == ""
        assert row["source_dataset_uuid"] == ""

    label_shas = [row["label_sha256"] for row in rows]
    labels = root / "labels"
    assert label_shas[0] == _sha(
        (labels / "train" / "a.txt").read_bytes()
    )
    assert label_shas[1] == _sha(
        (labels / "train" / "b.txt").read_bytes()
    )
    assert label_shas[2] == ""  # missing label file: background image
    assert (labels / "test" / "d.txt").is_file()
    assert label_shas[3] == _sha(b"")  # explicit empty label file
    assert snapshot["snapshot_hash"] == _expected_hash(rows)

    stored = json.loads(snapshot["args_json"])
    assert stored["data"] == str(data_yaml)
    assert stored["model"] == "yolo11n.pt"
    assert stored["device"] == ["0", "1"]
    assert stored["epochs"] == 7
    assert stored["path_object"] == os.fspath(Path("relative/path"))
    assert "do-not-store" not in snapshot["args_json"]
    assert "also-secret" not in snapshot["args_json"]
    assert "password" not in stored and "api_key" not in stored
    assert isinstance(stored["extra_object"], str)
    assert sorted(stored["tags"]) == ["a", "b"]


def test_capture_snapshot_hash_is_stable_and_tracks_membership_and_labels(
    dataset_tmp,
):
    splits = {
        "train": [
            ("a.jpg", "0 0.5 0.5 0.2 0.2\n"),
            ("b.jpg", "1 0.4 0.4 0.1 0.1\n"),
        ],
        "val": [("c.jpg", "0 0.3 0.3 0.1 0.1\n")],
    }
    first_root = dataset_tmp / "first"
    second_root = dataset_tmp / "second"
    first_yaml = _make_yaml_dataset(first_root, splits)
    second_yaml = _make_yaml_dataset(second_root, splits)

    first = lineage.capture_training_snapshot(
        {"data": str(first_yaml)}, source={"mode": "yaml"}
    )
    second = lineage.capture_training_snapshot(
        {"data": str(second_yaml)}, source={"mode": "yaml"}
    )
    again = lineage.capture_training_snapshot(
        {"data": str(first_yaml)}, source={"mode": "yaml"}
    )

    assert first["snapshot_hash"] == second["snapshot_hash"]
    assert first["snapshot_hash"] == again["snapshot_hash"]
    # Paths are not part of the hash, but they are recorded.
    assert first["dataset_path"] != second["dataset_path"]
    assert first["images"][0]["image_path"] != second["images"][0]["image_path"]

    # A label edit changes the snapshot identity.
    (first_root / "labels" / "train" / "a.txt").write_text(
        "0 0.5 0.5 0.3 0.3\n", encoding="utf-8"
    )
    edited = lineage.capture_training_snapshot(
        {"data": str(first_yaml)}, source={"mode": "yaml"}
    )
    assert edited["snapshot_hash"] != first["snapshot_hash"]
    assert edited["images"][0]["label_sha256"] != first["images"][0]["label_sha256"]

    # Moving an image to another split changes the snapshot identity.
    (first_root / "images" / "train" / "a.jpg").rename(
        first_root / "images" / "val" / "a.jpg"
    )
    (first_root / "labels" / "train" / "a.txt").rename(
        first_root / "labels" / "val" / "a.txt"
    )
    moved = lineage.capture_training_snapshot(
        {"data": str(first_yaml)}, source={"mode": "yaml"}
    )
    assert moved["snapshot_hash"] != edited["snapshot_hash"]
    assert moved["train_count"] == 1
    assert moved["val_count"] == 2

    # Different image bytes change the snapshot identity.
    (second_root / "images" / "train" / "b.jpg").write_bytes(b"other-bytes")
    changed_content = lineage.capture_training_snapshot(
        {"data": str(second_yaml)}, source={"mode": "yaml"}
    )
    assert changed_content["snapshot_hash"] != second["snapshot_hash"]


def test_capture_imagefolder_classification(dataset_tmp):
    root = dataset_tmp / "cls-ds"
    for split, class_name, name in (
        ("train", "cat", "a.png"),
        ("train", "dog", "b.png"),
        ("val", "cat", "c.png"),
        ("val", "dog", "d.png"),
    ):
        directory = root / split / class_name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_bytes(_image_bytes(split, name))

    snapshot = lineage.capture_training_snapshot({"data": str(root)})

    assert snapshot["dataset_mode"] == "imagefolder"
    assert snapshot["dataset_uuid"] == ""
    assert snapshot["dataset_path"] == _abs(root)
    assert snapshot["dataset_root"] == _abs(root)
    assert snapshot["data_yaml"] == ""
    assert snapshot["image_count"] == 4
    assert snapshot["train_count"] == 2
    assert snapshot["val_count"] == 2
    assert snapshot["none_count"] == 0
    assert snapshot["classes"] == ["cat", "dog"]
    assert snapshot["class_count"] == 2
    rows = snapshot["images"]
    assert [row["rel_path"] for row in rows] == [
        "train/cat/a.png",
        "train/dog/b.png",
        "val/cat/c.png",
        "val/dog/d.png",
    ]
    assert [row["split"] for row in rows] == ["train", "train", "val", "val"]
    assert all(row["label_sha256"] == "" for row in rows)
    assert all(row["source_path"] == row["image_path"] for row in rows)
    assert snapshot["snapshot_hash"] == _expected_hash(rows)

    # Flat image folder (<root>/<class>/*.png) has no train/val split yet; the
    # images are still recorded and counted under none_count.
    flat = dataset_tmp / "flat-cls"
    for class_name, name in (("cat", "x.png"), ("dog", "y.png")):
        directory = flat / class_name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_bytes(_image_bytes("all", name))
    flat_snapshot = lineage.capture_training_snapshot({"data": str(flat)})
    assert flat_snapshot["dataset_mode"] == "imagefolder"
    assert flat_snapshot["image_count"] == 2
    assert flat_snapshot["train_count"] == 0
    assert flat_snapshot["val_count"] == 0
    assert flat_snapshot["none_count"] == 2
    assert [row["split"] for row in flat_snapshot["images"]] == [
        "all",
        "all",
    ]


def test_capture_accepts_dataset_dir_argument_for_rfdetr(dataset_tmp):
    root = dataset_tmp / "rf-ds"
    _make_yaml_dataset(
        root,
        {
            "train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")],
            "val": [("b.jpg", None)],
        },
    )
    out_dir = dataset_tmp / "rf-out"
    snapshot = lineage.capture_training_snapshot(
        {"dataset_dir": str(root), "output_dir": str(out_dir)},
        framework="rfdetr",
    )
    assert snapshot["framework"] == "rfdetr"
    assert snapshot["dataset_mode"] == "yaml"
    assert snapshot["dataset_path"] == _abs(root / "data.yaml")
    assert snapshot["data_yaml"] == _abs(root / "data.yaml")
    assert snapshot["dataset_root"] == _abs(root)
    assert snapshot["model_name"] == ""
    assert snapshot["model_path"] == ""
    # RF-DETR has no project/name pair; the output folder is recorded instead.
    assert snapshot["project_path"] == _abs(out_dir)
    assert snapshot["image_count"] == 2
    assert snapshot["train_count"] == 1
    assert snapshot["val_count"] == 1


# --- capture: dataset-database materialized view ---------------------------
def _database_images():
    return [
        {
            "rel_path": "images/train/a.png",
            "payload": b"db-a",
            "split": "train",
        },
        {
            "rel_path": "images/train/b.png",
            "payload": b"db-b",
            "split": "train",
            "content_sha256": "",  # empty SHA: mapping hashes the source file
        },
        {
            "rel_path": "images/val/c.png",
            "payload": b"db-c",
            "split": "val",
        },
        {
            "rel_path": "dup/one.png",
            "payload": b"db-dup",
            "split": "train",
        },
        {
            "rel_path": "dup/two.png",
            "payload": b"db-dup",
            "split": "train",
        },
        {
            "rel_path": "amb/same.png",
            "payload": b"db-amb",
            "split": "train",
        },
        {
            "rel_path": "amb2/same.png",
            "payload": b"db-amb",
            "split": "train",
        },
    ]


def test_capture_database_view_maps_source_images(dataset_tmp):
    root = dataset_tmp / "db-ds"
    built = _build_database_dataset(root, _database_images())
    view = _database_view(built, dataset_tmp / "work")
    manifest = json.loads(
        Path(view.manifest_path).read_text(encoding="utf-8")
    )
    source = _database_source(built)
    args = {
        "data": view.data_yaml,
        "model": "yolo11n.pt",
        "epochs": 3,
    }

    before_mtime = built["db_path"].stat().st_mtime_ns
    before_db_files = sorted(p.name for p in root.iterdir())
    snapshot = lineage.capture_training_snapshot(
        args, framework="ultralytics", source=source
    )
    after_mtime = built["db_path"].stat().st_mtime_ns
    after_db_files = sorted(p.name for p in root.iterdir())

    # Mapping only reads the dataset database.
    assert after_mtime == before_mtime
    assert after_db_files == before_db_files

    assert snapshot["dataset_mode"] == "database"
    assert snapshot["dataset_uuid"] == built["uuid"]
    assert snapshot["dataset_path"] == _abs(built["db_path"])
    assert snapshot["dataset_root"] == _abs(root)
    assert snapshot["data_yaml"] == _abs(view.data_yaml)
    assert snapshot["source_fingerprint"] == manifest["fingerprint"]
    assert manifest["fingerprint"]
    assert snapshot["classes"] == ["bolt"]
    assert snapshot["class_count"] == 1
    assert snapshot["image_count"] == 7
    assert snapshot["train_count"] == 6
    assert snapshot["val_count"] == 1
    assert snapshot["test_count"] == 0
    assert snapshot["none_count"] == 0
    assert snapshot["snapshot_hash"] == _expected_hash(snapshot["images"])

    rows = snapshot["images"]
    by_name = {Path(row["image_path"]).name: row for row in rows}
    assert set(by_name) == {
        "a.png",
        "b.png",
        "c.png",
        "one.png",
        "two.png",
        "same.png",
        "same_1.png",
    }
    for name, expected_rel in (
        ("a.png", "images/train/a.png"),
        ("b.png", "images/train/b.png"),
        ("c.png", "images/val/c.png"),
        ("one.png", "dup/one.png"),
        ("two.png", "dup/two.png"),
    ):
        row = by_name[name]
        assert row["source_image_id"] == built["ids"][expected_rel]
        assert row["source_rel_path"] == expected_rel
        assert row["rel_path"] == expected_rel
        assert row["source_path"] == _abs(root / expected_rel)
        assert row["source_dataset_uuid"] == built["uuid"]
        assert row["split"] in ("train", "val")
        assert row["image_path"] == _abs(
            Path(view.view_dir) / "images" / row["split"] / name
        )
        assert row["source_path_key"] == _path_key(row["source_path"])
        assert row["image_path_key"] == _path_key(row["image_path"])
        assert row["image_path_key"] != row["source_path_key"]

    # Ambiguous duplicates stay empty instead of guessing.
    for name in ("same.png", "same_1.png"):
        row = by_name[name]
        assert row["source_image_id"] is None
        assert row["source_rel_path"] == ""
        assert row["source_dataset_uuid"] == ""
        assert row["source_path"] == row["image_path"]
        assert row["rel_path"] == (
            "images/train/" + name
        )
        assert row["content_sha256"] == _sha(b"db-amb")

    # Label hashes come from the labels of the actual (view) training input.
    for row in rows:
        label_path = (
            Path(view.view_dir)
            / "labels"
            / row["split"]
            / (os.path.splitext(Path(row["image_path"]).name)[0] + ".txt")
        )
        assert label_path.is_file(), label_path
        assert row["label_sha256"] == _sha(label_path.read_bytes())
        assert row["label_sha256"] != ""

    # Recording a run keeps the mapped provenance; later dataset edits do not
    # rewrite the captured record.
    platform = dataset_tmp / "platform.db"
    run = lineage.start_training_run(
        args,
        framework="ultralytics",
        source=source,
        platform_db_path=str(platform),
    )
    stored_images = lineage.images_for_run(
        run["run_uuid"], platform_db_path=str(platform)
    )
    assert [
        (row["rel_path"], row["source_image_id"], row["split"])
        for row in stored_images
    ] == [
        (row["rel_path"], row["source_image_id"], row["split"])
        for row in rows
    ]
    assert run["source_fingerprint"] == manifest["fingerprint"]
    assert run["dataset_mode"] == "database"
    assert run["dataset_uuid"] == built["uuid"]

    # Querying by source path maps the view membership back to the run.
    source_hit = lineage.runs_for_image(
        image_path=str(root / "images/train/a.png"),
        platform_db_path=str(platform),
    )
    assert len(source_hit) == 1
    assert source_hit[0]["run_uuid"] == run["run_uuid"]
    assert source_hit[0]["matched_by"] == "sha+path"
    assert source_hit[0]["content_matches"] is True
    assert [
        row["source_rel_path"] for row in source_hit[0]["membership"]
    ] == ["images/train/a.png"]

    # Querying by the actual training (view) path works too.
    view_hit = lineage.runs_for_image(
        image_path=str(Path(view.view_dir) / "images" / "train" / "a.png"),
        platform_db_path=str(platform),
    )
    assert len(view_hit) == 1
    assert view_hit[0]["matched_by"] == "sha+path"
    assert view_hit[0]["content_matches"] is True
    # ... even for an unmapped ambiguous image: content SHA still identifies it.
    amb_hit = lineage.runs_for_image(
        image_path=str(root / "amb/same.png"),
        platform_db_path=str(platform),
    )
    assert len(amb_hit) == 1
    assert amb_hit[0]["matched_by"] == "sha"
    assert {row["rel_path"] for row in amb_hit[0]["membership"]} == {
        "images/train/same.png",
        "images/train/same_1.png",
    }


def test_capture_database_mapping_tolerates_unreadable_source_database(
    dataset_tmp,
):
    root = dataset_tmp / "db-ds"
    built = _build_database_dataset(
        root,
        [{"rel_path": "images/train/a.png", "payload": b"db-a"}],
    )
    view = _database_view(built, dataset_tmp / "work")
    broken = dataset_tmp / "broken.db"
    broken.write_bytes(b"this is not a dataset database")
    source = {
        "mode": "database",
        "database_path": str(broken),
        "dataset_uuid": "uuid-from-source",
        "dataset_root": str(root),
    }
    snapshot = lineage.capture_training_snapshot(
        {"data": view.data_yaml}, source=source
    )
    assert snapshot["dataset_mode"] == "database"
    assert snapshot["dataset_uuid"] == "uuid-from-source"
    assert snapshot["dataset_path"] == _abs(broken)
    assert snapshot["dataset_root"] == _abs(root)
    assert snapshot["image_count"] == 1
    assert snapshot["images"][0]["source_image_id"] is None
    assert snapshot["images"][0]["source_rel_path"] == ""
    assert snapshot["images"][0]["source_path"] == snapshot["images"][0][
        "image_path"
    ]
    # The mapping failure must not modify the unreadable file.
    assert broken.read_bytes() == b"this is not a dataset database"


def test_capture_database_source_accepts_the_dataset_folder(dataset_tmp):
    root = dataset_tmp / "db-ds"
    built = _build_database_dataset(
        root,
        [{"rel_path": "images/train/a.png", "payload": b"db-a"}],
    )
    view = _database_view(built, dataset_tmp / "work")
    source = {
        "mode": "database",
        "database_path": str(root),  # folder instead of the .db file
        "dataset_uuid": built["uuid"],
        "dataset_root": str(root),
    }
    snapshot = lineage.capture_training_snapshot(
        {"data": view.data_yaml}, source=source
    )
    assert snapshot["dataset_mode"] == "database"
    assert snapshot["dataset_path"] == _abs(built["db_path"])
    assert snapshot["dataset_uuid"] == built["uuid"]
    row = snapshot["images"][0]
    assert row["source_image_id"] == built["ids"]["images/train/a.png"]
    assert row["source_rel_path"] == "images/train/a.png"


# --- start / finish / export ----------------------------------------------
def test_start_training_run_writes_run_and_images_atomically(dataset_tmp):
    root = dataset_tmp / "yaml-ds"
    data_yaml = _make_yaml_dataset(
        root,
        {
            "train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")],
            "val": [("b.jpg", None)],
        },
    )
    platform = dataset_tmp / "nested" / "platform" / "platform.db"
    assert not platform.parent.exists()
    args = _yaml_args(
        data_yaml,
        device=["0"],
        password="secret",
        epochs=9,
        extra=object(),
    )
    run = lineage.start_training_run(
        args,
        framework="ultralytics",
        source={
            "mode": "yaml",
            "dataset_root": str(root),
            "source_data_yaml": str(data_yaml),
        },
        operator_name="张三",
        platform_db_path=str(platform),
        app_version="4.3.2+fork.121",
    )

    assert platform.is_file()
    uuid.UUID(run["run_uuid"])
    assert isinstance(run["id"], int) and run["id"] > 0
    assert run["status"] == "running"
    assert UTC_ISO_RE.match(run["started_at"])
    assert run["finished_at"] == ""
    assert run["framework"] == "ultralytics"
    assert run["model_name"] == "yolo11n.pt"
    assert run["model_path"] == "yolo11n.pt"
    assert run["exported_model_path"] == ""
    assert run["model_config_path"] == ""
    assert run["operator_name"] == "张三"
    assert run["app_version"] == "4.3.2+fork.121"
    assert run["project_path"] == _abs(root.parent / "project" / "exp1")
    assert run["dataset_mode"] == "yaml"
    assert run["dataset_uuid"] == ""
    assert run["dataset_path"] == _abs(data_yaml)
    assert run["dataset_root"] == _abs(root)
    assert run["data_yaml"] == _abs(data_yaml)
    assert run["image_count"] == 2
    assert run["train_count"] == 1
    assert run["val_count"] == 1
    assert run["test_count"] == 0
    assert run["none_count"] == 0
    assert run["class_count"] == 2
    assert run["classes"] == ["cat", "dog"]
    assert run["error"] == ""
    assert run["best_weights"] == ""
    assert run["details"] == {}
    assert run["details_json"] == "{}"
    stored_args = run["args"]
    assert stored_args["epochs"] == 9
    assert stored_args["device"] == ["0"]
    assert "password" not in stored_args
    assert "secret" not in run["args_json"]
    assert isinstance(stored_args["extra"], str)

    connection = sqlite3.connect(str(platform))
    try:
        run_rows = connection.execute(
            "SELECT run_uuid, status, image_count FROM training_run"
        ).fetchall()
        image_rows = connection.execute(
            "SELECT ordinal, rel_path, split, image_path, content_sha256, "
            "source_path, source_image_id FROM training_run_image "
            "ORDER BY ordinal"
        ).fetchall()
    finally:
        connection.close()
    assert run_rows == [(run["run_uuid"], "running", 2)]
    assert len(image_rows) == 2
    assert [row[0] for row in image_rows] == [0, 1]
    assert [row[1] for row in image_rows] == [
        "images/train/a.jpg",
        "images/val/b.jpg",
    ]
    assert [row[2] for row in image_rows] == ["train", "val"]
    assert all(row[4] for row in image_rows)
    assert all(row[5] == row[3] for row in image_rows)
    assert all(row[6] is None for row in image_rows)
    assert run["snapshot_hash"] == _expected_hash(
        lineage.images_for_run(run["run_uuid"], platform_db_path=str(platform))
    )

    again = lineage.get_run(run["run_uuid"], platform_db_path=str(platform))
    assert again["run_uuid"] == run["run_uuid"]
    assert again["snapshot_hash"] == run["snapshot_hash"]
    assert again["image_count"] == 2
    assert "membership" not in again and "images" not in again


def test_capture_failures_do_not_create_platform_db(dataset_tmp, monkeypatch):
    platform = dataset_tmp / "never" / "platform.db"
    empty_root = dataset_tmp / "empty-ds"
    empty_yaml = _make_yaml_dataset(empty_root, {"train": []})
    # A structurally valid dataset with zero images is rejected.
    with pytest.raises(lineage.LineageError):
        lineage.start_training_run(
            {"data": str(empty_yaml)}, platform_db_path=str(platform)
        )
    assert not platform.exists() and not platform.parent.exists()

    for bad_args in (
        {},
        {"model": "yolo11n.pt"},
        {"data": ""},
        {"data": str(dataset_tmp / "does-not-exist")},
        {"data": str(empty_root)},  # folder without yaml / class dirs
    ):
        with pytest.raises(lineage.LineageError):
            lineage.start_training_run(
                bad_args, platform_db_path=str(platform)
            )
        assert not platform.exists() and not platform.parent.exists()

    # Image missing between enumeration and hashing -> LineageError, no write.
    yaml_root = dataset_tmp / "ghost-ds"
    data_yaml = _make_yaml_dataset(
        yaml_root, {"train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")]}
    )
    original_entries = lineage.dataset_entries
    monkeypatch.setattr(
        lineage,
        "dataset_entries",
        lambda _snapshot: [
            DatasetEntry(
                image_path=str(yaml_root / "images" / "train" / "ghost.jpg"),
                split="train",
            )
        ],
    )
    with pytest.raises(lineage.LineageError) as error_info:
        lineage.start_training_run(
            {"data": str(data_yaml)}, platform_db_path=str(platform)
        )
    assert "missing" in str(error_info.value)
    assert not platform.exists() and not platform.parent.exists()

    # A failed capture against an existing platform DB leaves it untouched.
    monkeypatch.setattr(lineage, "dataset_entries", original_entries)
    valid = lineage.start_training_run(
        {"data": str(data_yaml)}, platform_db_path=str(platform)
    )
    mtime = platform.stat().st_mtime_ns
    with pytest.raises(lineage.LineageError):
        lineage.start_training_run(
            {"data": str(dataset_tmp / "missing")},
            platform_db_path=str(platform),
        )
    assert platform.stat().st_mtime_ns == mtime
    assert [
        row["run_uuid"] for row in lineage.list_runs(platform_db_path=str(platform))
    ] == [valid["run_uuid"]]


def test_start_training_run_failure_leaves_no_partial_rows(
    dataset_tmp, monkeypatch
):
    root = dataset_tmp / "ds"
    data_yaml = _make_yaml_dataset(
        root, {"train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")]}
    )
    args = {"data": str(data_yaml)}

    # 1) The platform path is a directory: cannot open, nothing written.
    directory_platform = dataset_tmp / "dir-platform"
    directory_platform.mkdir()
    with pytest.raises(lineage.LineageError):
        lineage.start_training_run(
            args, platform_db_path=str(directory_platform)
        )
    assert list(directory_platform.iterdir()) == []

    # 2) The platform DB is corrupt: no partial rows, file bytes unchanged.
    corrupt = dataset_tmp / "corrupt-platform.db"
    corrupt.write_bytes(b"definitely not sqlite")
    with pytest.raises(lineage.LineageError):
        lineage.start_training_run(args, platform_db_path=str(corrupt))
    assert corrupt.read_bytes() == b"definitely not sqlite"

    # 3) The parent "directory" is a file.
    blocker = dataset_tmp / "blocker"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(lineage.LineageError):
        lineage.start_training_run(
            args, platform_db_path=str(blocker / "platform.db")
        )

    # 4) Failure after the run row was inserted rolls the whole transaction
    #    back (no run row, no image row).
    platform = dataset_tmp / "atomic" / "platform.db"
    original = lineage._insert_training_run

    def flaky_insert(connection, run, images):
        original(connection, run, images)
        raise RuntimeError("injected failure after insert")

    monkeypatch.setattr(lineage, "_insert_training_run", flaky_insert)
    with pytest.raises(lineage.LineageError):
        lineage.start_training_run(args, platform_db_path=str(platform))
    monkeypatch.setattr(lineage, "_insert_training_run", original)
    assert platform.is_file()
    connection = sqlite3.connect(str(platform))
    try:
        assert connection.execute(
            "SELECT COUNT(*) FROM training_run"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM training_run_image"
        ).fetchone()[0] == 0
    finally:
        connection.close()
    assert lineage.list_runs(platform_db_path=str(platform)) == []


def test_finish_training_run_states_and_fields(dataset_tmp):
    root = dataset_tmp / "ds"
    data_yaml = _make_yaml_dataset(
        root,
        {
            "train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n"), ("b.jpg", None)],
            "val": [("c.jpg", "0 0.3 0.3 0.1 0.1\n")],
        },
    )
    platform = dataset_tmp / "platform.db"
    args = _yaml_args(data_yaml)

    run = lineage.start_training_run(
        args, framework="ultralytics", platform_db_path=str(platform)
    )
    before = lineage.get_run(run["run_uuid"], platform_db_path=str(platform))
    before_images = lineage.images_for_run(
        run["run_uuid"], platform_db_path=str(platform)
    )

    assert (
        lineage.finish_training_run(
            run["run_uuid"],
            "completed",
            best_weights=str(dataset_tmp / "project" / "weights" / "best.pt"),
            platform_db_path=str(platform),
        )
        is True
    )
    completed = lineage.get_run(
        run["run_uuid"], platform_db_path=str(platform)
    )
    assert completed["status"] == "completed"
    assert UTC_ISO_RE.match(completed["finished_at"])
    assert completed["best_weights"] == str(
        dataset_tmp / "project" / "weights" / "best.pt"
    )
    assert completed["error"] == ""
    for key in (
        "snapshot_hash",
        "image_count",
        "train_count",
        "val_count",
        "test_count",
        "dataset_path",
        "dataset_root",
        "data_yaml",
        "model_name",
        "model_path",
        "exported_model_path",
        "model_config_path",
        "operator_name",
        "started_at",
        "args_json",
        "classes_json",
        "status",
    ):
        if key == "status":
            continue
        assert completed[key] == before[key], key
    assert lineage.images_for_run(
        run["run_uuid"], platform_db_path=str(platform)
    ) == before_images

    # Failed / stopped runs and an explicit timestamp.
    failed = lineage.start_training_run(
        args, framework="ultralytics", platform_db_path=str(platform)
    )
    assert (
        lineage.finish_training_run(
            failed["run_uuid"],
            "failed",
            error="CUDA out of memory",
            platform_db_path=str(platform),
            finished_at="2026-01-02T03:04:05.000Z",
        )
        is True
    )
    failed_row = lineage.get_run(
        failed["run_uuid"], platform_db_path=str(platform)
    )
    assert failed_row["status"] == "failed"
    assert failed_row["error"] == "CUDA out of memory"
    assert failed_row["finished_at"] == "2026-01-02T03:04:05.000Z"

    stopped = lineage.start_training_run(
        args, framework="ultralytics", platform_db_path=str(platform)
    )
    assert (
        lineage.finish_training_run(
            stopped["run_uuid"],
            "stopped",
            platform_db_path=str(platform),
            finished_at=datetime.datetime(
                2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc
            ),
        )
        is True
    )
    stopped_row = lineage.get_run(
        stopped["run_uuid"], platform_db_path=str(platform)
    )
    assert stopped_row["status"] == "stopped"
    assert stopped_row["finished_at"] == "2026-01-02T03:04:05.000Z"
    assert stopped_row["best_weights"] == ""
    assert stopped_row["error"] == ""

    # Unknown runs / invalid statuses.
    assert (
        lineage.finish_training_run(
            "no-such-run", "completed", platform_db_path=str(platform)
        )
        is False
    )
    assert (
        lineage.finish_training_run(
            "", "completed", platform_db_path=str(platform)
        )
        is False
    )
    with pytest.raises(ValueError):
        lineage.finish_training_run(
            run["run_uuid"], "running", platform_db_path=str(platform)
        )
    with pytest.raises(ValueError):
        lineage.finish_training_run(
            run["run_uuid"], "bogus", platform_db_path=str(platform)
        )

    # A missing platform DB is never created by finish.
    missing = dataset_tmp / "missing" / "platform.db"
    assert (
        lineage.finish_training_run(
            run["run_uuid"], "completed", platform_db_path=str(missing)
        )
        is False
    )
    assert not missing.exists() and not missing.parent.exists()


def test_record_exported_model_updates_and_keeps_membership(dataset_tmp):
    root = dataset_tmp / "ds"
    data_yaml = _make_yaml_dataset(
        root,
        {
            "train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")],
            "val": [("b.jpg", None)],
        },
    )
    platform = dataset_tmp / "platform.db"
    run = lineage.start_training_run(
        {"data": str(data_yaml), "model": "yolo11n.pt"},
        framework="ultralytics",
        platform_db_path=str(platform),
    )
    before = lineage.get_run(run["run_uuid"], platform_db_path=str(platform))
    before_images = lineage.images_for_run(
        run["run_uuid"], platform_db_path=str(platform)
    )

    model_a = dataset_tmp / "exports" / "a" / "model.onnx"
    config_a = dataset_tmp / "exports" / "a" / "model.yaml"
    assert (
        lineage.record_exported_model(
            run["run_uuid"],
            str(model_a),
            model_config_path=str(config_a),
            platform_db_path=str(platform),
        )
        is True
    )
    exported = lineage.get_run(
        run["run_uuid"], platform_db_path=str(platform)
    )
    assert exported["exported_model_path"] == _abs(model_a)
    assert exported["model_config_path"] == _abs(config_a)
    for key in (
        "snapshot_hash",
        "image_count",
        "dataset_path",
        "data_yaml",
        "model_path",
        "status",
        "started_at",
    ):
        assert exported[key] == before[key], key
    assert lineage.images_for_run(
        run["run_uuid"], platform_db_path=str(platform)
    ) == before_images

    # Finishing after the export keeps the exported model columns.
    assert (
        lineage.finish_training_run(
            run["run_uuid"],
            "completed",
            best_weights=str(dataset_tmp / "project" / "weights" / "best.pt"),
            platform_db_path=str(platform),
        )
        is True
    )
    completed = lineage.get_run(
        run["run_uuid"], platform_db_path=str(platform)
    )
    assert completed["exported_model_path"] == _abs(model_a)
    assert completed["model_config_path"] == _abs(config_a)

    # Re-exporting updates to the latest model and registration config.
    model_b = dataset_tmp / "exports" / "b" / "model.onnx"
    config_b = dataset_tmp / "exports" / "b" / "model.yaml"
    assert (
        lineage.record_exported_model(
            run["run_uuid"],
            str(model_b),
            model_config_path=str(config_b),
            platform_db_path=str(platform),
        )
        is True
    )
    updated = lineage.get_run(
        run["run_uuid"], platform_db_path=str(platform)
    )
    assert updated["exported_model_path"] == _abs(model_b)
    assert updated["model_config_path"] == _abs(config_b)
    assert updated["status"] == "completed"
    assert updated["snapshot_hash"] == before["snapshot_hash"]

    # A record without a config keeps the existing config (no silent data loss).
    model_c = dataset_tmp / "exports" / "c" / "model.onnx"
    assert (
        lineage.record_exported_model(
            run["run_uuid"], str(model_c), platform_db_path=str(platform)
        )
        is True
    )
    third = lineage.get_run(run["run_uuid"], platform_db_path=str(platform))
    assert third["exported_model_path"] == _abs(model_c)
    assert third["model_config_path"] == _abs(config_b)

    assert (
        lineage.record_exported_model(
            "no-such-run", str(model_a), platform_db_path=str(platform)
        )
        is False
    )
    assert (
        lineage.record_exported_model(
            run["run_uuid"], "", platform_db_path=str(platform)
        )
        is False
    )
    missing = dataset_tmp / "missing" / "platform.db"
    assert (
        lineage.record_exported_model(
            run["run_uuid"], str(model_a), platform_db_path=str(missing)
        )
        is False
    )
    assert not missing.exists() and not missing.parent.exists()


# --- queries ---------------------------------------------------------------
def _three_image_dataset(dataset_tmp):
    root = dataset_tmp / "ds"
    data_yaml = _make_yaml_dataset(
        root,
        {
            "train": [
                ("a.jpg", "0 0.5 0.5 0.2 0.2\n"),
                ("b.jpg", "1 0.4 0.4 0.1 0.1\n"),
            ],
            "val": [("c.jpg", "0 0.3 0.3 0.1 0.1\n")],
        },
    )
    return root, data_yaml


def test_list_runs_get_run_and_images_for_run(dataset_tmp):
    root, data_yaml = _three_image_dataset(dataset_tmp)
    platform = dataset_tmp / "platform.db"
    args = _yaml_args(data_yaml)
    first = lineage.start_training_run(
        args, framework="ultralytics", platform_db_path=str(platform)
    )
    second = lineage.start_training_run(
        args, framework="ultralytics", platform_db_path=str(platform)
    )
    third = lineage.start_training_run(
        args, framework="ultralytics", platform_db_path=str(platform)
    )
    assert lineage.finish_training_run(
        first["run_uuid"], "completed", platform_db_path=str(platform)
    )
    assert lineage.finish_training_run(
        second["run_uuid"], "failed", error="boom", platform_db_path=str(platform)
    )

    all_runs = lineage.list_runs(platform_db_path=str(platform))
    assert [row["run_uuid"] for row in all_runs] == [
        third["run_uuid"],
        second["run_uuid"],
        first["run_uuid"],
    ]
    for row in all_runs:
        assert "membership" not in row and "images" not in row
        assert row["image_count"] == 3
        assert row["classes"] == ["cat", "dog"]
        assert isinstance(row["args"], dict)
        assert row["args"]["data"] == str(data_yaml)

    assert [
        row["run_uuid"]
        for row in lineage.list_runs(limit=2, platform_db_path=str(platform))
    ] == [third["run_uuid"], second["run_uuid"]]
    assert [
        row["run_uuid"]
        for row in lineage.list_runs(limit=1, platform_db_path=str(platform))
    ] == [third["run_uuid"]]
    for limit in (None, 0, -1):
        assert len(
            lineage.list_runs(limit=limit, platform_db_path=str(platform))
        ) == 3
    assert len(
        lineage.list_runs(limit=100, platform_db_path=str(platform))
    ) == 3

    assert [
        row["run_uuid"]
        for row in lineage.list_runs(
            status="running", platform_db_path=str(platform)
        )
    ] == [third["run_uuid"]]
    assert [
        row["run_uuid"]
        for row in lineage.list_runs(
            status="completed", platform_db_path=str(platform)
        )
    ] == [first["run_uuid"]]
    assert [
        row["run_uuid"]
        for row in lineage.list_runs(
            status="failed", platform_db_path=str(platform)
        )
    ] == [second["run_uuid"]]
    assert (
        lineage.list_runs(status="stopped", platform_db_path=str(platform))
        == []
    )
    assert len(
        lineage.list_runs(status="all", platform_db_path=str(platform))
    ) == 3
    assert len(
        lineage.list_runs(status="", platform_db_path=str(platform))
    ) == 3
    assert (
        lineage.list_runs(status="bogus", platform_db_path=str(platform))
        == []
    )

    run = lineage.get_run(first["run_uuid"], platform_db_path=str(platform))
    assert run["run_uuid"] == first["run_uuid"]
    assert run["status"] == "completed"
    assert run["snapshot_hash"] == first["snapshot_hash"]
    assert run["image_count"] == 3
    assert lineage.get_run("nope", platform_db_path=str(platform)) is None
    assert lineage.get_run("", platform_db_path=str(platform)) is None

    images = lineage.images_for_run(
        first["run_uuid"], platform_db_path=str(platform)
    )
    assert [row["ordinal"] for row in images] == [0, 1, 2]
    assert [row["rel_path"] for row in images] == [
        "images/train/a.jpg",
        "images/train/b.jpg",
        "images/val/c.jpg",
    ]
    assert [row["split"] for row in images] == ["train", "train", "val"]
    for row in images:
        assert row["image_path"] == _abs(root / row["rel_path"])
        assert row["content_sha256"] == _sha(
            Path(row["image_path"]).read_bytes()
        )
        assert row["source_image_id"] is None
    assert lineage.images_for_run(
        first["run_uuid"], limit=1, platform_db_path=str(platform)
    ) == images[:1]
    assert lineage.images_for_run(
        first["run_uuid"], limit=0, platform_db_path=str(platform)
    ) == images
    assert lineage.images_for_run(
        first["run_uuid"], limit=None, platform_db_path=str(platform)
    ) == images
    assert lineage.images_for_run("nope", platform_db_path=str(platform)) == []


def test_runs_for_image_by_path_sha_and_changed_content(dataset_tmp):
    root, data_yaml = _three_image_dataset(dataset_tmp)
    platform = dataset_tmp / "platform.db"
    args = _yaml_args(data_yaml)
    first = lineage.start_training_run(
        args, framework="ultralytics", platform_db_path=str(platform)
    )
    second = lineage.start_training_run(
        args, framework="ultralytics", platform_db_path=str(platform)
    )
    image_a = root / "images" / "train" / "a.jpg"
    image_b = root / "images" / "train" / "b.jpg"
    original_a_sha = lineage.file_sha256(str(image_a))

    # Both runs consumed the image; newest first; both by sha and path.
    hits = lineage.runs_for_image(
        image_path=str(image_a), platform_db_path=str(platform)
    )
    assert [row["run_uuid"] for row in hits] == [
        second["run_uuid"],
        first["run_uuid"],
    ]
    for hit in hits:
        assert hit["matched_by"] == "sha+path"
        assert hit["content_matches"] is True
        assert len(hit["membership"]) == 1
        membership = hit["membership"][0]
        assert membership["rel_path"] == "images/train/a.jpg"
        assert membership["split"] == "train"
        assert membership["content_sha256"] == original_a_sha
        assert membership["matched_by"] == "sha+path"
        assert membership["content_matches"] is True

    # Content lookup alone: the queried content is the recorded content.
    by_sha = lineage.runs_for_image(
        sha256=original_a_sha, platform_db_path=str(platform)
    )
    assert [row["run_uuid"] for row in by_sha] == [
        second["run_uuid"],
        first["run_uuid"],
    ]
    for hit in by_sha:
        assert hit["matched_by"] == "sha"
        assert hit["content_matches"] is True
    assert (
        lineage.runs_for_image(
            sha256="0" * 64, platform_db_path=str(platform)
        )
        == []
    )
    assert lineage.runs_for_image(platform_db_path=str(platform)) == []

    # An edited image is still found by path, but the content no longer matches.
    image_a.write_bytes(b"edited-after-training")
    edited_sha = lineage.file_sha256(str(image_a))
    edited = lineage.runs_for_image(
        image_path=str(image_a), platform_db_path=str(platform)
    )
    assert [row["run_uuid"] for row in edited] == [
        second["run_uuid"],
        first["run_uuid"],
    ]
    for hit in edited:
        assert hit["matched_by"] == "path"
        assert hit["content_matches"] is False
        assert hit["membership"][0]["matched_by"] == "path"
        assert hit["membership"][0]["content_matches"] is False
        assert hit["membership"][0]["content_sha256"] == original_a_sha

    # Passing the recorded SHA together with the (edited) path still finds the
    # run by content identity, but content_matches reports the edit.
    mixed = lineage.runs_for_image(
        image_path=str(image_a),
        sha256=original_a_sha,
        platform_db_path=str(platform),
    )
    assert [row["run_uuid"] for row in mixed] == [
        second["run_uuid"],
        first["run_uuid"],
    ]
    for hit in mixed:
        assert hit["matched_by"] == "sha+path"
        assert hit["content_matches"] is False
    # Only the edited content matches no run.
    assert (
        lineage.runs_for_image(
            sha256=edited_sha, platform_db_path=str(platform)
        )
        == []
    )

    # A deleted image is still found by path, with content_matches False.
    image_b.unlink()
    deleted = lineage.runs_for_image(
        image_path=str(image_b), platform_db_path=str(platform)
    )
    assert [row["run_uuid"] for row in deleted] == [
        second["run_uuid"],
        first["run_uuid"],
    ]
    for hit in deleted:
        assert hit["matched_by"] == "path"
        assert hit["content_matches"] is False
        assert hit["membership"][0]["rel_path"] == "images/train/b.jpg"
        assert hit["membership"][0]["content_matches"] is False
    # The missing path with no sha and no path match yields nothing for a
    # different (unrecorded) baseline.
    missing = root / "images" / "train" / "never-trained.jpg"
    assert (
        lineage.runs_for_image(
            image_path=str(missing), platform_db_path=str(platform)
        )
        == []
    )


def test_runs_for_model_matches_initial_and_exported(dataset_tmp):
    root, data_yaml = _three_image_dataset(dataset_tmp)
    platform = dataset_tmp / "platform.db"
    model_file = dataset_tmp / "models" / "yolo11n.pt"
    model_file.parent.mkdir(parents=True)
    model_file.write_bytes(b"weights")
    first = lineage.start_training_run(
        {"data": str(data_yaml), "model": "yolo11n.pt"},
        framework="ultralytics",
        platform_db_path=str(platform),
    )
    second = lineage.start_training_run(
        {"data": str(data_yaml), "model": str(model_file)},
        framework="ultralytics",
        platform_db_path=str(platform),
    )

    # Bare model name vs existing model path.
    assert [
        row["run_uuid"]
        for row in lineage.runs_for_model(
            model_path="yolo11n.pt", platform_db_path=str(platform)
        )
    ] == [first["run_uuid"]]
    assert [
        row["run_uuid"]
        for row in lineage.runs_for_model(
            model_path=str(model_file), platform_db_path=str(platform)
        )
    ] == [second["run_uuid"]]
    assert [
        row["run_uuid"]
        for row in lineage.runs_for_model(
            model_path=str(model_file).replace("\\", "/"),
            platform_db_path=str(platform),
        )
    ] == [second["run_uuid"]]
    assert (
        lineage.runs_for_model(
            model_path=str(dataset_tmp / "models" / "other.pt"),
            platform_db_path=str(platform),
        )
        == []
    )

    model_a = dataset_tmp / "out" / "a.onnx"
    config_a = dataset_tmp / "out" / "a.yaml"
    model_b = dataset_tmp / "out" / "b.onnx"
    config_b = dataset_tmp / "out" / "b.yaml"
    assert lineage.record_exported_model(
        first["run_uuid"],
        str(model_a),
        model_config_path=str(config_a),
        platform_db_path=str(platform),
    )
    assert lineage.record_exported_model(
        second["run_uuid"],
        str(model_b),
        model_config_path=str(config_b),
        platform_db_path=str(platform),
    )

    assert [
        row["run_uuid"]
        for row in lineage.runs_for_model(
            model_path=str(model_a), platform_db_path=str(platform)
        )
    ] == [first["run_uuid"]]
    assert [
        row["run_uuid"]
        for row in lineage.runs_for_model(
            model_config_path=str(config_b), platform_db_path=str(platform)
        )
    ] == [second["run_uuid"]]
    # Initial model lookup still works after the export.
    assert [
        row["run_uuid"]
        for row in lineage.runs_for_model(
            model_path="yolo11n.pt", platform_db_path=str(platform)
        )
    ] == [first["run_uuid"]]
    # Both criteria are ANDed.
    assert [
        row["run_uuid"]
        for row in lineage.runs_for_model(
            model_path=str(model_a),
            model_config_path=str(config_a),
            platform_db_path=str(platform),
        )
    ] == [first["run_uuid"]]
    assert (
        lineage.runs_for_model(
            model_path=str(model_a),
            model_config_path=str(config_b),
            platform_db_path=str(platform),
        )
        == []
    )
    assert lineage.runs_for_model(platform_db_path=str(platform)) == []
    assert (
        lineage.runs_for_model(
            model_path=str(dataset_tmp / "out" / "unknown.onnx"),
            platform_db_path=str(platform),
        )
        == []
    )

    # Re-exporting replaces the recorded model: the old path no longer matches.
    model_c = dataset_tmp / "out" / "c.onnx"
    config_c = dataset_tmp / "out" / "c.yaml"
    assert lineage.record_exported_model(
        first["run_uuid"],
        str(model_c),
        model_config_path=str(config_c),
        platform_db_path=str(platform),
    )
    assert (
        lineage.runs_for_model(
            model_path=str(model_a), platform_db_path=str(platform)
        )
        == []
    )
    assert [
        row["run_uuid"]
        for row in lineage.runs_for_model(
            model_path=str(model_c), platform_db_path=str(platform)
        )
    ] == [first["run_uuid"]]


def test_runs_for_dataset_by_uuid_and_path(dataset_tmp):
    platform = dataset_tmp / "platform.db"
    yaml_root = dataset_tmp / "yaml-ds"
    yaml_path = _make_yaml_dataset(
        yaml_root,
        {
            "train": [("a.jpg", "0 0.5 0.5 0.2 0.2\n")],
            "val": [("b.jpg", None)],
        },
    )
    yaml_run = lineage.start_training_run(
        {
            "data": str(yaml_path),
            "model": "yolo11n.pt",
        },
        framework="ultralytics",
        source={
            "mode": "yaml",
            "dataset_root": str(yaml_root),
            "source_data_yaml": str(yaml_path),
        },
        platform_db_path=str(platform),
    )

    db_root = dataset_tmp / "db-ds"
    built = _build_database_dataset(
        db_root,
        [
            {
                "rel_path": "images/train/a.png",
                "payload": b"db-a",
                "split": "train",
            },
            {
                "rel_path": "images/val/b.png",
                "payload": b"db-b",
                "split": "val",
            },
        ],
    )
    view = _database_view(built, dataset_tmp / "work")
    db_run = lineage.start_training_run(
        {"data": view.data_yaml, "model": "yolo11n.pt"},
        framework="ultralytics",
        source=_database_source(built),
        platform_db_path=str(platform),
    )
    assert yaml_run["dataset_uuid"] == ""
    assert db_run["dataset_uuid"] == built["uuid"]

    def uuids(rows):
        return [row["run_uuid"] for row in rows]

    # YAML mode: the recorded data.yaml, its dataset root and the folder.
    assert uuids(
        lineage.runs_for_dataset(
            dataset_path=str(yaml_path), platform_db_path=str(platform)
        )
    ) == [yaml_run["run_uuid"]]
    assert uuids(
        lineage.runs_for_dataset(
            dataset_path=str(yaml_root), platform_db_path=str(platform)
        )
    ) == [yaml_run["run_uuid"]]

    # Database mode: uuid, database file, dataset folder and materialized view.
    assert uuids(
        lineage.runs_for_dataset(
            dataset_uuid=built["uuid"], platform_db_path=str(platform)
        )
    ) == [db_run["run_uuid"]]
    assert uuids(
        lineage.runs_for_dataset(
            dataset_path=str(built["db_path"]), platform_db_path=str(platform)
        )
    ) == [db_run["run_uuid"]]
    assert uuids(
        lineage.runs_for_dataset(
            dataset_path=str(db_root), platform_db_path=str(platform)
        )
    ) == [db_run["run_uuid"]]
    assert uuids(
        lineage.runs_for_dataset(
            dataset_path=str(view.data_yaml), platform_db_path=str(platform)
        )
    ) == [db_run["run_uuid"]]

    # Both criteria are ORed: runs recorded by uuid or by path are returned.
    assert uuids(
        lineage.runs_for_dataset(
            dataset_uuid=built["uuid"],
            dataset_path=str(yaml_path),
            platform_db_path=str(platform),
        )
    ) == [db_run["run_uuid"], yaml_run["run_uuid"]]
    assert uuids(
        lineage.runs_for_dataset(
            dataset_uuid="unknown-uuid",
            dataset_path=str(yaml_path),
            platform_db_path=str(platform),
        )
    ) == [yaml_run["run_uuid"]]

    assert (
        lineage.runs_for_dataset(
            dataset_uuid="unknown-uuid", platform_db_path=str(platform)
        )
        == []
    )
    assert (
        lineage.runs_for_dataset(
            dataset_path=str(dataset_tmp / "elsewhere"),
            platform_db_path=str(platform),
        )
        == []
    )
    assert lineage.runs_for_dataset(platform_db_path=str(platform)) == []
    assert (
        lineage.runs_for_dataset(
            dataset_path="", platform_db_path=str(platform)
        )
        == []
    )


def test_read_queries_never_create_upgrade_or_modify_platform_db(dataset_tmp):
    root, data_yaml = _three_image_dataset(dataset_tmp)
    platform = dataset_tmp / "platform.db"
    run = lineage.start_training_run(
        _yaml_args(data_yaml),
        framework="ultralytics",
        platform_db_path=str(platform),
    )
    lineage.record_exported_model(
        run["run_uuid"],
        str(dataset_tmp / "out" / "model.onnx"),
        model_config_path=str(dataset_tmp / "out" / "model.yaml"),
        platform_db_path=str(platform),
    )
    image = root / "images" / "train" / "a.jpg"

    def exercise():
        assert lineage.get_run(run["run_uuid"], platform_db_path=str(platform))
        assert lineage.list_runs(platform_db_path=str(platform))
        assert lineage.images_for_run(
            run["run_uuid"], platform_db_path=str(platform)
        )
        assert lineage.runs_for_image(
            image_path=str(image), platform_db_path=str(platform)
        )
        assert lineage.runs_for_image(
            sha256=lineage.file_sha256(str(image)),
            platform_db_path=str(platform),
        )
        assert lineage.runs_for_model(
            model_path=str(dataset_tmp / "out" / "model.onnx"),
            platform_db_path=str(platform),
        )
        assert lineage.runs_for_dataset(
            dataset_path=str(data_yaml), platform_db_path=str(platform)
        )

    before_mtime = platform.stat().st_mtime_ns
    before_files = sorted(
        (p.name, p.stat().st_size) for p in platform.parent.iterdir()
    )
    exercise()
    assert platform.stat().st_mtime_ns == before_mtime
    assert sorted(
        (p.name, p.stat().st_size) for p in platform.parent.iterdir()
    ) == before_files
    assert not (platform.parent / "platform.db-wal").exists()
    assert not (platform.parent / "platform.db-shm").exists()
    assert not (platform.parent / "platform.db-journal").exists()

    # A missing platform DB stays missing (no file, no parent directory).
    missing = dataset_tmp / "no-platform" / "nested" / "platform.db"
    assert (
        lineage.get_run("x", platform_db_path=str(missing)) is None
    )
    assert lineage.list_runs(platform_db_path=str(missing)) == []
    assert lineage.images_for_run("x", platform_db_path=str(missing)) == []
    assert (
        lineage.runs_for_image(
            image_path=str(image), platform_db_path=str(missing)
        )
        == []
    )
    assert (
        lineage.runs_for_model(
            model_path="x.onnx", platform_db_path=str(missing)
        )
        == []
    )
    assert (
        lineage.runs_for_dataset(
            dataset_path=str(data_yaml), platform_db_path=str(missing)
        )
        == []
    )
    assert not missing.exists() and not missing.parent.exists()

    # A corrupt platform DB yields empty results, is not modified and raises
    # nothing to the caller.
    corrupt = dataset_tmp / "corrupt.db"
    corrupt.write_bytes(b"not a sqlite database at all")
    corrupt_mtime = corrupt.stat().st_mtime_ns
    assert lineage.get_run("x", platform_db_path=str(corrupt)) is None
    assert lineage.list_runs(platform_db_path=str(corrupt)) == []
    assert lineage.images_for_run("x", platform_db_path=str(corrupt)) == []
    assert (
        lineage.runs_for_image(
            image_path=str(image), platform_db_path=str(corrupt)
        )
        == []
    )
    assert (
        lineage.runs_for_model(
            model_path="x.onnx", platform_db_path=str(corrupt)
        )
        == []
    )
    assert (
        lineage.runs_for_dataset(
            dataset_path=str(data_yaml), platform_db_path=str(corrupt)
        )
        == []
    )
    assert corrupt.read_bytes() == b"not a sqlite database at all"
    assert corrupt.stat().st_mtime_ns == corrupt_mtime

    # A database without the training schema (e.g. an unrelated/old file) is
    # not upgraded by reads.
    unrelated = dataset_tmp / "unrelated.db"
    connection = sqlite3.connect(str(unrelated))
    try:
        connection.execute("CREATE TABLE something (id INTEGER)")
        connection.commit()
    finally:
        connection.close()
    unrelated_mtime = unrelated.stat().st_mtime_ns
    assert lineage.list_runs(platform_db_path=str(unrelated)) == []
    assert lineage.get_run("x", platform_db_path=str(unrelated)) is None
    assert (
        lineage.runs_for_image(
            image_path=str(image), platform_db_path=str(unrelated)
        )
        == []
    )
    assert _tables(unrelated) == {"something"}
    assert unrelated.stat().st_mtime_ns == unrelated_mtime

    # The default path failing to resolve is safe for queries as well.
    missing_default = dataset_tmp / "default-missing" / "platform.db"
    assert lineage.list_runs(platform_db_path=str(missing_default)) == []
    assert not missing_default.exists()


def test_lineage_does_not_touch_dataset_database_or_t31_t32_state(dataset_tmp):
    platform = dataset_tmp / "platform.db"
    db_root = dataset_tmp / "db-ds"
    built = _build_database_dataset(
        db_root,
        [
            {
                "rel_path": "images/train/a.png",
                "payload": b"db-a",
                "split": "train",
            },
            {
                "rel_path": "images/val/b.png",
                "payload": b"db-b",
                "split": "val",
            },
        ],
    )
    view = _database_view(built, dataset_tmp / "work")

    # Snapshot the dataset DB state (and close it) before lineage runs.
    connection = sqlite3.connect(str(built["db_path"]))
    try:
        dataset_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        user_version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]
        image_states = connection.execute(
            "SELECT id, rel_path, state FROM image_file ORDER BY id"
        ).fetchall()
        review_statuses = connection.execute(
            "SELECT id, review_status FROM annotation_object ORDER BY id"
        ).fetchall()
    finally:
        connection.close()
    before_mtime = built["db_path"].stat().st_mtime_ns
    before_files = sorted(
        (p.name, p.stat().st_mtime) for p in db_root.iterdir()
    )

    run = lineage.start_training_run(
        {"data": view.data_yaml, "model": "yolo11n.pt"},
        framework="ultralytics",
        source=_database_source(built),
        platform_db_path=str(platform),
    )
    lineage.finish_training_run(
        run["run_uuid"], "completed", platform_db_path=str(platform)
    )
    lineage.record_exported_model(
        run["run_uuid"],
        str(dataset_tmp / "out" / "model.onnx"),
        model_config_path=str(dataset_tmp / "out" / "model.yaml"),
        platform_db_path=str(platform),
    )
    assert lineage.runs_for_dataset(
        dataset_uuid=built["uuid"], platform_db_path=str(platform)
    )
    assert lineage.runs_for_image(
        image_path=str(
            Path(view.view_dir) / "images" / "train" / "a.png"
        ),
        platform_db_path=str(platform),
    )

    connection = sqlite3.connect(str(built["db_path"]))
    try:
        after_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        after_version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]
        after_states = connection.execute(
            "SELECT id, rel_path, state FROM image_file ORDER BY id"
        ).fetchall()
        after_review = connection.execute(
            "SELECT id, review_status FROM annotation_object ORDER BY id"
        ).fetchall()
    finally:
        connection.close()
    from anylabeling.services.dataset.schema import SCHEMA_VERSION

    assert after_tables == dataset_tables
    assert "checked" not in after_tables
    assert after_version == user_version == SCHEMA_VERSION
    assert after_states == image_states
    assert after_review == review_statuses
    assert built["db_path"].stat().st_mtime_ns == before_mtime
    assert sorted(
        (p.name, p.stat().st_mtime) for p in db_root.iterdir()
    ) == before_files

    # The platform DB only gained the lineage tables; no T32 checked/state
    # columns or tables are created there either.
    platform_tables = _tables(platform)
    assert "checked" not in platform_tables
    assert "training_run" in platform_tables
    assert "training_run_image" in platform_tables
    assert "state" not in _columns(platform, "training_run")
    assert "checked" not in _columns(platform, "training_run")
    assert "state" not in _columns(platform, "training_run_image")
    assert "checked" not in _columns(platform, "training_run_image")


def test_no_delete_api_and_runs_are_kept(dataset_tmp):
    root, data_yaml = _three_image_dataset(dataset_tmp)
    platform = dataset_tmp / "platform.db"
    run = lineage.start_training_run(
        _yaml_args(data_yaml),
        framework="ultralytics",
        platform_db_path=str(platform),
    )
    lineage.finish_training_run(
        run["run_uuid"], "completed", platform_db_path=str(platform)
    )
    lineage.record_exported_model(
        run["run_uuid"],
        str(dataset_tmp / "out" / "model.onnx"),
        platform_db_path=str(platform),
    )
    # No cleanup/delete API exists; the audit rows are append-only.
    for name in lineage.__all__:
        assert not name.lower().startswith("delete")
        assert not name.lower().startswith("cleanup")
        assert not name.lower().startswith("prune")
    for name in ("delete_run", "delete_run_image", "cleanup_runs", "prune"):
        assert not hasattr(lineage, name)
    assert len(lineage.list_runs(platform_db_path=str(platform))) == 1
    assert len(
        lineage.images_for_run(run["run_uuid"], platform_db_path=str(platform))
    ) == 3
    # Re-running the same dataset creates a second independent record.
    second = lineage.start_training_run(
        _yaml_args(data_yaml),
        framework="ultralytics",
        platform_db_path=str(platform),
    )
    assert second["snapshot_hash"] == run["snapshot_hash"]
    assert second["run_uuid"] != run["run_uuid"]
    assert len(lineage.list_runs(platform_db_path=str(platform))) == 2
