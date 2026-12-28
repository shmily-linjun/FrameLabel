"""Inbox -> project dataset transfer and ledger tests (T31, §4.2.4)."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path

import pytest

from anylabeling.services.app_state import APP_SCHEMA_STATEMENTS
from anylabeling.services.dataset import inbox_transfer
from anylabeling.services.dataset import triage
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import (
    DATABASE_FILENAME,
    DatasetDatabase,
)
from anylabeling.services.dataset.inbox_transfer import (
    InboxTransferError,
    TransferPlan,
    execute_inbox_transfer,
    list_transfers,
    plan_inbox_transfer,
)
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.training.dataset.view import KEPT_SPLITS

# --- helpers ---------------------------------------------------------------


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _build_dataset(
    root: Path,
    name: str,
    images=(),
    category_colors=None,
) -> Path:
    """Create a dataset at ``root`` and populate the given image specs."""

    root.mkdir(parents=True, exist_ok=True)
    db_path = root / DATABASE_FILENAME
    database = DatasetDatabase.create(db_path, name=name)
    try:
        repository = DatasetRepository(database)
        for category_name, color in dict(category_colors or {}).items():
            repository.ensure_category(category_name, color)
        for spec in images:
            rel = spec["rel_path"]
            payload = spec.get("payload", ("payload:" + rel).encode("utf-8"))
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
            shapes = [dict(shape) for shape in spec.get("shapes", [])]
            for shape in shapes:
                shape.setdefault("shape_type", "rectangle")
                shape.setdefault("points", [[1.0, 2.0], [10.0, 20.0]])
            content_sha = spec.get("content_sha256")
            if content_sha is None:
                content_sha = _sha(payload)
            image_id = repository.add_image(
                rel,
                width=spec.get("width", 640),
                height=spec.get("height", 480),
                size_bytes=path.stat().st_size,
                mtime_ns=path.stat().st_mtime_ns,
                split=spec.get("split", "none"),
                description=spec.get("description", ""),
                flags=spec.get("flags", {}),
                extra=spec.get("extra", {}),
                editor=spec.get("editor", ""),
                modified_at=spec.get("modified_at", ""),
                content_sha256=content_sha,
            )
            annotation = ImageAnnotation(
                shapes=shapes,
                flags=dict(spec.get("flags", {})),
                tags=list(spec.get("tags", [])),
                description=spec.get("description", ""),
                split=spec.get("split", "none"),
                relations=[dict(r) for r in spec.get("relations", [])],
                extra=dict(spec.get("extra", {})),
                editor=spec.get("editor", ""),
                modified_at=spec.get("modified_at", ""),
            )
            repository.save_annotation(
                image_id,
                annotation,
                editor=spec.get("editor", ""),
                modified_at=spec.get("modified_at", ""),
            )
            if spec.get("source_label_path"):
                repository.set_source_label(
                    image_id,
                    spec["source_label_path"],
                    spec.get("source_label_format", ""),
                )
    finally:
        database.close()
    return db_path


def _image_ids(db_path: Path) -> dict[str, int]:
    connection = sqlite3.connect(str(db_path))
    try:
        return {
            row[1]: int(row[0])
            for row in connection.execute(
                "SELECT id, rel_path FROM image_file WHERE is_deleted = 0"
            )
        }
    finally:
        connection.close()


def _dataset_uuid(db_path: Path) -> str:
    connection = sqlite3.connect(str(db_path))
    try:
        return connection.execute(
            "SELECT uuid FROM dataset ORDER BY id LIMIT 1"
        ).fetchone()[0]
    finally:
        connection.close()


def _image_row(db_path: Path, rel_path: str) -> dict | None:
    database = DatasetDatabase.open(db_path, read_only=True)
    try:
        return DatasetRepository(database).find_image(rel_path)
    finally:
        database.close()


def _load_annotation(db_path: Path, rel_path: str) -> ImageAnnotation:
    database = DatasetDatabase.open(db_path, read_only=True)
    try:
        repository = DatasetRepository(database)
        image = repository.find_image(rel_path)
        assert image is not None, rel_path
        return repository.load_annotation(int(image["id"]))
    finally:
        database.close()


def _logical_state(db_path: Path) -> dict:
    """Logical DB content used to compare before/after (id-independent)."""

    connection = sqlite3.connect(str(db_path))
    connection.row_factory = sqlite3.Row
    try:
        def rows(sql):
            return [dict(row) for row in connection.execute(sql)]

        return {
            "dataset": rows(
                "SELECT uuid, name, app_version FROM dataset ORDER BY id"
            ),
            "images": rows(
                "SELECT rel_path, file_name, ext, width, height, size_bytes, "
                "mtime_ns, content_sha256, split, description, flags_json, "
                "extra_json, editor, modified_at, import_session_id, "
                "imported_at, updated_at, is_deleted, deleted_at, "
                "source_label_path, source_label_format "
                "FROM image_file ORDER BY rel_path, id"
            ),
            "objects": rows(
                "SELECT f.rel_path, o.uuid, c.name AS category_name, "
                "o.shape_type, o.sort_index, o.points_json, o.score, "
                "o.group_id, o.difficult, o.direction, o.description, "
                "o.review_status, o.source, o.source_model, "
                "o.attributes_json, o.flags_json, o.kie_linking_json, "
                "o.extra_json, o.is_deleted, o.created_at, o.updated_at "
                "FROM annotation_object o "
                "JOIN image_file f ON f.id = o.image_id "
                "JOIN category c ON c.id = o.category_id "
                "ORDER BY f.rel_path, o.uuid"
            ),
            "tags": rows(
                "SELECT f.rel_path, t.tag, t.sort_index FROM image_tag t "
                "JOIN image_file f ON f.id = t.image_id "
                "ORDER BY f.rel_path, t.sort_index, t.tag"
            ),
            "relations": rows(
                "SELECT f.rel_path, r.label, r.score, r.created_at, "
                "su.uuid AS subject_uuid, ou.uuid AS object_uuid "
                "FROM object_relation r "
                "JOIN image_file f ON f.id = r.image_id "
                "JOIN annotation_object su ON su.id = r.subject_object_id "
                "JOIN annotation_object ou ON ou.id = r.object_object_id "
                "ORDER BY f.rel_path, r.label, r.id"
            ),
            "categories": rows(
                "SELECT name, color, status, sort_index, is_deleted "
                "FROM category ORDER BY name"
            ),
            "evaluation_images": rows(
                "SELECT f.rel_path, e.run_id, e.status, e.error, "
                "e.object_count, e.duration_ms, e.result_json "
                "FROM evaluation_image e "
                "JOIN image_file f ON f.id = e.image_id "
                "ORDER BY f.rel_path, e.run_id"
            ),
            "evaluation_predictions": rows(
                "SELECT f.rel_path, p.run_id, p.sort_index, p.label, "
                "p.score, p.shape_type, p.payload_json "
                "FROM evaluation_prediction p "
                "JOIN image_file f ON f.id = p.image_id "
                "ORDER BY f.rel_path, p.run_id, p.sort_index"
            ),
        }
    finally:
        connection.close()


def _state_for(state: dict, rel_path: str) -> dict:
    return {
        key: [row for row in rows if row.get("rel_path") == rel_path]
        for key, rows in state.items()
        if key not in ("dataset", "categories")
    }


def _asset_files(root: Path) -> list[str]:
    """Files under ``root`` excluding the dataset DB and its sidecars."""

    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
        and path.name != DATABASE_FILENAME
        and not path.name.endswith(("-wal", "-shm"))
    )


def _add_evaluation(db_path: Path, image_id: int, model_key: str) -> int:
    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        cursor = connection.execute(
            "INSERT INTO evaluation_run "
            "(uuid, model_key, model_name, classes_json, image_count, status) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                "run-" + model_key,
                model_key,
                "Demo",
                '["cat","dog"]',
                1,
                "completed",
            ),
        )
        run_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO evaluation_image "
            "(run_id, image_id, status, error, object_count, duration_ms, "
            " result_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                image_id,
                "completed",
                "",
                1,
                12.5,
                '{"mAP":0.9}',
            ),
        )
        connection.execute(
            "INSERT INTO evaluation_prediction "
            "(run_id, image_id, sort_index, label, score, shape_type, "
            " payload_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                image_id,
                0,
                "cat",
                0.9,
                "rectangle",
                '{"bbox":[1,2,3,4]}',
            ),
        )
        connection.commit()
        return run_id
    finally:
        connection.close()


def _chain_categories(db_path: Path) -> dict[str, dict]:
    return {row["name"]: row for row in _logical_state(db_path)["categories"]}


def _ledger_row_by_uuid(rows, transfer_uuid):
    return next(row for row in rows if row["transfer_uuid"] == transfer_uuid)


def _old_app_state_statements() -> list[str]:
    """The app-state statements before the T31 inbox ledger / T33 lineage."""

    return [
        statement
        for statement in APP_SCHEMA_STATEMENTS
        if "inbox_transfer" not in statement
        and "training_run" not in statement
    ]


# --- plan: conflict detection & read-only ---------------------------------


def test_plan_move_conflict_detection_and_read_only(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "images/free.jpg",
                "payload": b"free-bytes",
                "split": "train",
                "shapes": [
                    {
                        "shape_id": "free-shape",
                        "label": "cat",
                        "points": [[1, 1], [5, 5]],
                    }
                ],
                "tags": ["t1"],
                "content_sha256": "",  # missing SHA must be computed by plan
            },
            {"rel_path": "same_path.jpg", "payload": b"src-sp"},
            {"rel_path": "same_content.jpg", "payload": b"dup-bytes"},
            {"rel_path": "both.jpg", "payload": b"both-bytes"},
            {"rel_path": "disk_only.jpg", "payload": b"disk-bytes"},
            {"rel_path": "legacy_src.jpg", "payload": b"legacy-bytes"},
            {"rel_path": "nested/inside.jpg", "payload": b"nested-bytes"},
        ],
        category_colors={"cat": "#ff0000"},
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[
            {"rel_path": "same_path.jpg", "payload": b"target-sp"},
            {"rel_path": "imported/copy.jpg", "payload": b"dup-bytes"},
            {"rel_path": "both.jpg", "payload": b"both-bytes"},
            {
                "rel_path": "imported/legacy.jpg",
                "payload": b"legacy-bytes",
                "content_sha256": "",  # legacy row without SHA
            },
        ],
        category_colors={"cat": "#00ff00"},
    )
    (target / "disk_only.jpg").write_bytes(b"unregistered-disk-bytes")

    ids = _image_ids(source_db)
    requested = [
        ids["images/free.jpg"],
        ids["same_path.jpg"],
        ids["same_content.jpg"],
        ids["both.jpg"],
        ids["disk_only.jpg"],
        ids["legacy_src.jpg"],
        ids["nested/inside.jpg"],
        ids["images/free.jpg"],  # duplicate: de-duplicated, order kept
    ]
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)
    source_db_bytes = Path(source_db).read_bytes()
    target_db_bytes = Path(target_db).read_bytes()
    source_files = _asset_files(inbox)
    target_files = _asset_files(target)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=requested,
    )

    assert plan.mode == "move"
    assert plan.conflict_policy == "skip"
    assert plan.source_root == str(inbox)
    assert plan.source_db_path == str(source_db)
    assert plan.source_dataset_uuid == _dataset_uuid(source_db)
    assert plan.target_root == str(target)
    assert plan.target_db_path == str(target_db)
    assert plan.target_dataset_uuid == _dataset_uuid(target_db)
    assert plan.target_name == "Target"
    assert plan._requested_order == tuple(
        dict.fromkeys(requested)
    )

    assert [item.source_rel_path for item in plan.items] == [
        "images/free.jpg",
        "nested/inside.jpg",
    ]
    assert [item.target_rel_path for item in plan.items] == [
        "images/free.jpg",
        "nested/inside.jpg",
    ]
    free = plan.items[0]
    assert free.source_id == ids["images/free.jpg"]
    assert free.file_name == "free.jpg"
    assert free.content_sha256 == _sha(b"free-bytes")
    assert free.object_count == 1
    assert free.conflict == ""
    assert free.conflict_detail == ""
    assert plan.items[1].object_count == 0

    conflicts = {
        item.source_rel_path: item for item in plan.conflicts
    }
    assert [item.source_rel_path for item in plan.conflicts] == [
        "same_path.jpg",
        "same_content.jpg",
        "both.jpg",
        "disk_only.jpg",
        "legacy_src.jpg",
    ]
    assert [item.source_rel_path for item in plan.skipped] == [
        "same_path.jpg",
        "same_content.jpg",
        "both.jpg",
        "disk_only.jpg",
        "legacy_src.jpg",
    ]
    assert conflicts["same_path.jpg"].conflict == "path"
    assert "same_path.jpg" in conflicts["same_path.jpg"].conflict_detail
    assert conflicts["same_content.jpg"].conflict == "content"
    assert (
        "imported/copy.jpg"
        in conflicts["same_content.jpg"].conflict_detail
    )
    assert conflicts["both.jpg"].conflict == "path_and_content"
    assert "both.jpg" in conflicts["both.jpg"].conflict_detail
    assert conflicts["disk_only.jpg"].conflict == "path"
    assert "同名文件" in conflicts["disk_only.jpg"].conflict_detail
    assert conflicts["legacy_src.jpg"].conflict == "content"
    assert (
        "imported/legacy.jpg"
        in conflicts["legacy_src.jpg"].conflict_detail
    )
    # Skip policy: conflicts keep the suggested source path.
    assert all(
        item.target_rel_path == item.source_rel_path
        for item in plan.skipped
    )

    # Planning is read-only: no DB/file/row/SHA side effects anywhere.
    assert _logical_state(source_db) == before_source
    assert _logical_state(target_db) == before_target
    assert Path(source_db).read_bytes() == source_db_bytes
    assert Path(target_db).read_bytes() == target_db_bytes
    assert _asset_files(inbox) == source_files
    assert _asset_files(target) == target_files
    # Missing target SHA was computed for detection only, never written back.
    legacy_row = _image_row(target_db, "imported/legacy.jpg")
    assert legacy_row["content_sha256"] == ""


def test_plan_keep_source_allocates_unique_target_paths(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {"rel_path": "a.jpg", "payload": b"src-a"},
            {"rel_path": "a__inbox.jpg", "payload": b"src-a-inbox"},
            {"rel_path": "sub/b.jpg", "payload": b"src-b"},
            {"rel_path": "c.jpg", "payload": b"src-c"},
            {"rel_path": "d.jpg", "payload": b"shared-d"},
            {"rel_path": "e.jpg", "payload": b"src-e"},
            {"rel_path": "f.jpg", "payload": b"src-f"},
        ],
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[
            {"rel_path": "a.jpg", "payload": b"target-a"},
            {"rel_path": "sub/b.jpg", "payload": b"target-b"},
            {"rel_path": "sub/b__inbox.jpg", "payload": b"target-b-inbox"},
            {"rel_path": "c.jpg", "payload": b"target-c"},
            {"rel_path": "imported/d.jpg", "payload": b"shared-d"},
            {"rel_path": "F.JPG", "payload": b"target-f"},
        ],
    )
    # An unregistered file at c__inbox.jpg blocks the first candidate for c.
    (target / "c__inbox.jpg").write_bytes(b"external-c-inbox")

    ids = _image_ids(source_db)
    requested = [
        ids["a.jpg"],
        ids["a__inbox.jpg"],
        ids["sub/b.jpg"],
        ids["c.jpg"],
        ids["d.jpg"],
        ids["e.jpg"],
        ids["f.jpg"],
    ]
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=requested,
        conflict_policy="keep_source",
    )

    # a__inbox.jpg is a free selected image, so it is reserved before the
    # conflicting a.jpg candidate is allocated.
    expected = {
        "a.jpg": "a__inbox_2.jpg",
        "a__inbox.jpg": "a__inbox.jpg",
        "sub/b.jpg": "sub/b__inbox_2.jpg",
        "c.jpg": "c__inbox_2.jpg",
        "d.jpg": "d.jpg",  # content-only conflict keeps the source rel path
        "e.jpg": "e.jpg",
        "f.jpg": "f__inbox.jpg",
    }
    assert [item.source_rel_path for item in plan.items] == [
        "a.jpg",
        "a__inbox.jpg",
        "sub/b.jpg",
        "c.jpg",
        "d.jpg",
        "e.jpg",
        "f.jpg",
    ]
    assert {
        item.source_rel_path: item.target_rel_path for item in plan.items
    } == expected
    target_rels = [item.target_rel_path for item in plan.items]
    assert len(target_rels) == len(set(rel.casefold() for rel in target_rels))

    conflicts = {
        item.source_rel_path: item for item in plan.conflicts
    }
    assert list(conflicts) == ["a.jpg", "sub/b.jpg", "c.jpg", "d.jpg", "f.jpg"]
    assert plan.skipped == ()
    assert conflicts["a.jpg"].conflict == "path"
    assert conflicts["a.jpg"].target_rel_path == "a__inbox_2.jpg"
    assert "a.jpg" in conflicts["a.jpg"].conflict_detail
    assert conflicts["sub/b.jpg"].conflict == "path"
    assert conflicts["sub/b.jpg"].target_rel_path == "sub/b__inbox_2.jpg"
    assert conflicts["c.jpg"].conflict == "path"
    assert conflicts["c.jpg"].target_rel_path == "c__inbox_2.jpg"
    assert conflicts["d.jpg"].conflict == "content"
    assert conflicts["d.jpg"].target_rel_path == "d.jpg"
    assert "imported/d.jpg" in conflicts["d.jpg"].conflict_detail
    assert conflicts["f.jpg"].conflict == "path"
    assert conflicts["f.jpg"].target_rel_path == "f__inbox.jpg"
    assert "F.JPG" in conflicts["f.jpg"].conflict_detail

    # items carry the final resolved path for conflicts as well.
    item_by_source = {
        item.source_rel_path: item for item in plan.items
    }
    for source_rel, conflict in conflicts.items():
        assert item_by_source[source_rel].target_rel_path == (
            conflict.target_rel_path
        )
        assert item_by_source[source_rel].conflict == conflict.conflict

    # Still read-only.
    assert _logical_state(source_db) == before_source
    assert _logical_state(target_db) == before_target
    assert not (target / "a__inbox_2.jpg").exists()
    assert not (target / "a__inbox.jpg").exists()


def test_plan_validation_errors_and_empty_selection(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {"rel_path": "ok.jpg", "payload": b"ok"},
            {"rel_path": "gone.jpg", "payload": b"gone"},
            {"rel_path": "trashed.jpg", "payload": b"trashed"},
        ],
    )
    target_db = _build_dataset(target, "Target")
    ids = _image_ids(source_db)

    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(target_db),
            image_ids=[ids["ok.jpg"]],
            mode="teleport",
        )
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(target_db),
            image_ids=[ids["ok.jpg"]],
            conflict_policy="merge",
        )
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(dataset_tmp / "missing.db"),
            target_db_path=str(target_db),
            image_ids=[ids["ok.jpg"]],
        )
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(dataset_tmp / "missing.db"),
            image_ids=[ids["ok.jpg"]],
        )
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(source_db),
            image_ids=[ids["ok.jpg"]],
        )
    # Same database through a non-normalized path spelling.
    spelled = str(inbox / ".." / "inbox" / DATABASE_FILENAME)
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=spelled,
            image_ids=[ids["ok.jpg"]],
        )
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(target_db),
            image_ids=[999999],
        )
    for bad_ids in ("1", None, [True], [1.5], [{"id": 1}]):
        with pytest.raises(InboxTransferError):
            plan_inbox_transfer(
                source_db_path=str(source_db),
                target_db_path=str(target_db),
                image_ids=bad_ids,
            )

    # A trashed (soft-deleted) image is not a valid source.
    database = DatasetDatabase.open(source_db)
    try:
        repository = DatasetRepository(database)
        repository.delete_image(ids["trashed.jpg"])
    finally:
        database.close()
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(target_db),
            image_ids=[ids["trashed.jpg"]],
        )

    # Missing source file and illegal rel_path both fail the plan.
    (inbox / "gone.jpg").unlink()
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(target_db),
            image_ids=[ids["gone.jpg"]],
        )
    connection = sqlite3.connect(str(source_db))
    try:
        connection.execute(
            "UPDATE image_file SET rel_path = ? WHERE id = ?",
            ("../escape.jpg", ids["ok.jpg"]),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(target_db),
            image_ids=[ids["ok.jpg"]],
        )
    connection = sqlite3.connect(str(source_db))
    try:
        connection.execute(
            "UPDATE image_file SET rel_path = ? WHERE id = ?",
            ("C:/abs/escape.jpg", ids["ok.jpg"]),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(InboxTransferError):
        plan_inbox_transfer(
            source_db_path=str(source_db),
            target_db_path=str(target_db),
            image_ids=[ids["ok.jpg"]],
        )

    # An empty selection is a valid (empty) plan.
    empty = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[],
    )
    assert empty.items == ()
    assert empty.conflicts == ()
    assert empty.skipped == ()
    assert empty.mode == "move"
    assert empty.conflict_policy == "skip"

    # Relative DB paths are resolved against work_dir when given.
    relative = plan_inbox_transfer(
        source_db_path=f"inbox/{DATABASE_FILENAME}",
        target_db_path=f"target/{DATABASE_FILENAME}",
        image_ids=[],
        work_dir=str(dataset_tmp),
    )
    assert relative.source_db_path == str(source_db)
    assert relative.target_db_path == str(target_db)


# --- execute: move / copy --------------------------------------------------


def test_execute_move_preserves_annotation_and_removes_source(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    payload = b"sample-image-bytes"
    rel = "images/train/sample.jpg"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": rel,
                "payload": payload,
                "split": "train",
                "width": 640,
                "height": 480,
                "shapes": [
                    {
                        "shape_id": "shape-a",
                        "label": "cat",
                        "shape_type": "rectangle",
                        "points": [[1, 2], [10, 20]],
                        "attributes": {"occluded": True},
                        "flags": {"hard": True},
                        "difficult": True,
                        "description": "first",
                        "review_status": "missed",
                        "source": "model-x",
                        "source_model": "yolo",
                        "score": 0.75,
                        "group_id": 3,
                    },
                    {
                        "shape_id": "shape-b",
                        "label": "dog",
                        "shape_type": "polygon",
                        "points": [[0, 0], [5, 0], [5, 5]],
                        "attributes": {"a": 1},
                    },
                    {
                        "shape_id": "shape-c",
                        "label": "cat",
                        "shape_type": "rotation",
                        "points": [[10, 10], [20, 10], [20, 20], [10, 20]],
                        "direction": 0.5,
                    },
                ],
                "tags": ["tag-b", "tag-a"],
                "relations": [
                    {
                        "subject_id": "shape-a",
                        "object_id": "shape-b",
                        "label": "near",
                        "score": 0.9,
                    }
                ],
                "description": "image note",
                "flags": {"reviewed": False, "blur": 0.1},
                "extra": {
                    "custom": {"k": 1},
                    "inbox_transfer": {"old": True},
                },
                "editor": "张三",
                "modified_at": "2026-12-01T00:00:00.000Z",
                "source_label_path": "D:/labels/sample.json",
                "source_label_format": "xlabel",
                "content_sha256": "",  # computed by plan/execute
            },
            {
                "rel_path": "other.jpg",
                "payload": b"other-bytes",
                "split": "val",
                "shapes": [
                    {
                        "shape_id": "other-shape",
                        "label": "cat",
                        "points": [[0, 0], [2, 2]],
                    }
                ],
                "tags": ["keep"],
                "description": "stay",
            },
        ],
        category_colors={
            "cat": "#ff0000",
            "dog": "#0000ff",
            "unused": "#123456",
        },
    )
    target_db = _build_dataset(
        target,
        "Project",
        images=[
            {
                "rel_path": "existing.jpg",
                "payload": b"target-existing",
                "shapes": [
                    {
                        "shape_id": "target-shape",
                        "label": "cat",
                        "points": [[3, 3], [4, 4]],
                    }
                ],
                "tags": ["existing-tag"],
                "description": "existing",
            }
        ],
        category_colors={"cat": "#00ff00"},
    )
    ids = _image_ids(source_db)
    sample_id = ids[rel]
    source_row_before = _image_row(source_db, rel)
    source_uuid = _dataset_uuid(source_db)
    target_uuid = _dataset_uuid(target_db)
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)
    other_files_before = {
        name: (inbox / name).read_bytes()
        for name in _asset_files(inbox)
        if name != rel
    }

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[sample_id],
    )
    assert plan.items[0].content_sha256 == _sha(payload)
    assert plan.conflicts == ()
    assert plan.skipped == ()

    progress: list[tuple[int, int]] = []
    report = execute_inbox_transfer(
        plan,
        operator_id=7,
        operator_name="张三",
        platform_db_path=str(platform),
        progress=lambda done, total: progress.append((done, total)),
    )

    assert progress == [(0, 1), (1, 1)]
    assert report.mode == "move"
    assert report.target_name == "Project"
    assert report.target_root == str(target)
    assert report.moved == 1
    assert report.copied == 0
    assert report.skipped == 0
    assert report.failed == 0
    assert report.ledger_count == 1
    assert len(report.results) == 1
    result = report.results[0]
    assert result.source_id == sample_id
    assert result.source_rel_path == rel
    assert result.target_rel_path == rel
    assert result.status == "moved"
    assert result.error == ""
    assert result.transfer_uuid

    # --- source: active row, annotations and file are gone (hard delete) ---
    assert _image_row(source_db, rel) is None
    connection = sqlite3.connect(str(source_db))
    connection.row_factory = sqlite3.Row
    try:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM image_file WHERE rel_path = ?", (rel,)
            ).fetchone()[0]
            == 0
        )
        for table in (
            "annotation_object",
            "image_tag",
            "object_relation",
            "evaluation_image",
            "evaluation_prediction",
        ):
            assert (
                connection.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE image_id = ?",
                    (sample_id,),
                ).fetchone()[0]
                == 0
            )
    finally:
        connection.close()
    assert not (inbox / rel).exists()
    assert not (inbox / ".trash").exists()
    # Other source image, files and categories stay untouched.
    after_source = _logical_state(source_db)
    assert [
        row["rel_path"] for row in after_source["images"]
    ] == ["other.jpg"]
    assert _state_for(after_source, "other.jpg") == _state_for(
        before_source, "other.jpg"
    )
    assert after_source["categories"] == before_source["categories"]
    assert after_source["dataset"] == before_source["dataset"]
    for name, content in other_files_before.items():
        assert (inbox / name).read_bytes() == content
    assert (inbox / "other.jpg").is_file()

    # --- target: row, file, annotations, tags, relations, provenance -------
    target_rel = rel
    target_file = target / target_rel
    assert target_file.read_bytes() == payload
    row = _image_row(target_db, target_rel)
    assert row is not None
    assert row["split"] == "none"
    assert row["content_sha256"] == _sha(payload)
    assert row["width"] == 640
    assert row["height"] == 480
    assert row["size_bytes"] == source_row_before["size_bytes"]
    assert row["mtime_ns"] == source_row_before["mtime_ns"]
    assert row["description"] == "image note"
    assert row["editor"] == "张三"
    assert row["modified_at"] == "2026-12-01T00:00:00.000Z"
    assert row["source_label_path"] == "D:/labels/sample.json"
    assert row["source_label_format"] == "xlabel"
    assert row["file_name"] == "sample.jpg"
    assert row["ext"] == ".jpg"
    assert row["import_session_id"] is None
    assert json.loads(row["flags_json"]) == {"reviewed": False, "blur": 0.1}
    extra = json.loads(row["extra_json"])
    assert extra["custom"] == {"k": 1}
    provenance = extra["inbox_transfer"]
    assert provenance["transfer_uuid"] == result.transfer_uuid
    assert provenance["source_dataset_uuid"] == source_uuid
    assert provenance["source_db_path"] == str(source_db)
    assert provenance["source_image_id"] == sample_id
    assert provenance["source_rel_path"] == rel
    assert provenance["mode"] == "move"
    assert provenance["source_label_path"] == "D:/labels/sample.json"
    assert provenance["source_label_format"] == "xlabel"
    assert "old" not in provenance
    assert provenance["at"].endswith("Z")

    annotation = _load_annotation(target_db, target_rel)
    assert [shape["shape_id"] for shape in annotation.shapes] == [
        "shape-a",
        "shape-b",
        "shape-c",
    ]
    shape_a, shape_b, shape_c = annotation.shapes
    assert shape_a["label"] == "cat"
    assert shape_a["points"] == [
        [1.0, 2.0],
        [10.0, 2.0],
        [10.0, 20.0],
        [1.0, 20.0],
    ]
    assert shape_a["attributes"] == {"occluded": True}
    assert shape_a["flags"] == {"hard": True}
    assert shape_a["difficult"] is True
    assert shape_a["description"] == "first"
    assert shape_a["review_status"] == "missed"
    assert shape_a["source"] == "model-x"
    assert shape_a["source_model"] == "yolo"
    assert shape_a["score"] == 0.75
    assert shape_a["group_id"] == 3
    assert shape_b["label"] == "dog"
    assert shape_b["shape_type"] == "polygon"
    assert shape_b["points"] == [[0.0, 0.0], [5.0, 0.0], [5.0, 5.0]]
    assert shape_c["label"] == "cat"
    assert shape_c["direction"] == 0.5
    assert annotation.tags == ["tag-b", "tag-a"]
    assert annotation.description == "image note"
    assert annotation.flags == {"reviewed": False, "blur": 0.1}
    assert annotation.extra["custom"] == {"k": 1}
    assert annotation.relations == [
        {
            "subject_id": "shape-a",
            "object_id": "shape-b",
            "label": "near",
            "score": 0.9,
        }
    ]
    assert annotation.editor == "张三"
    assert annotation.modified_at == "2026-12-01T00:00:00.000Z"
    assert annotation.split == "none"

    # Categories align by name; existing target colour is kept, new source
    # colour is used, and unused source categories are not imported.
    categories = _chain_categories(target_db)
    assert set(categories) == {"cat", "dog"}
    assert categories["cat"]["color"] == "#00ff00"
    assert categories["cat"]["is_deleted"] == 0
    assert categories["dog"]["color"] == "#0000ff"

    # Existing target image stays untouched; no import_session is created.
    after_target = _logical_state(target_db)
    assert _state_for(after_target, "existing.jpg") == _state_for(
        before_target, "existing.jpg"
    )
    assert (target / "existing.jpg").read_bytes() == b"target-existing"
    connection = sqlite3.connect(str(target_db))
    try:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM import_session"
            ).fetchone()[0]
            == 0
        )
    finally:
        connection.close()

    # --- ledger -------------------------------------------------------------
    transfers = list_transfers(platform_db_path=str(platform))
    assert len(transfers) == 1
    entry = transfers[0]
    assert entry["transfer_uuid"] == result.transfer_uuid
    assert entry["operator_id"] == 7
    assert entry["operator_name"] == "张三"
    assert entry["source_dataset_uuid"] == source_uuid
    assert entry["source_db_path"] == str(source_db)
    assert entry["source_image_id"] == sample_id
    assert entry["source_rel_path"] == rel
    assert entry["source_file_name"] == "sample.jpg"
    assert entry["content_sha256"] == _sha(payload)
    assert entry["target_dataset_uuid"] == target_uuid
    assert entry["target_db_path"] == str(target_db)
    assert entry["target_image_id"] == row["id"]
    assert entry["target_rel_path"] == target_rel
    assert entry["mode"] == "move"
    assert entry["result"] == "moved"
    assert entry["note"] == ""
    assert entry["created_at"] == provenance["at"]
    details = entry["details"]
    assert details["conflict_policy"] == "skip"
    assert details["conflict"] == ""
    assert details["conflict_detail"] == ""
    assert details["object_count"] == 3
    assert details["source_file_name"] == "sample.jpg"
    assert details["target_file_name"] == "sample.jpg"
    assert details["source_root"] == str(inbox)
    assert details["target_root"] == str(target)
    assert details["source_retained"] is False
    assert details["source_label_path"] == "D:/labels/sample.json"
    assert details["source_label_format"] == "xlabel"
    assert json.loads(entry["details_json"]) == details

    # --- training exclusion -------------------------------------------------
    assert "none" not in KEPT_SPLITS
    assert row["split"] == "none"
    assert all(
        image["split"] == "none" for image in after_target["images"]
    )
    assert _asset_files(target) == ["existing.jpg", "images/train/sample.jpg"]


def test_execute_copy_keeps_source_and_repeat_keep_source(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    payload = b"copy-bytes"
    rel = "copy/a.jpg"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": rel,
                "payload": payload,
                "split": "train",
                "shapes": [
                    {
                        "shape_id": "copy-shape-1",
                        "label": "cat",
                        "points": [[1, 1], [4, 4]],
                    },
                    {
                        "shape_id": "copy-shape-2",
                        "label": "dog",
                        "shape_type": "polygon",
                        "points": [[0, 0], [3, 0], [3, 3]],
                    },
                ],
                "tags": ["copy-tag"],
                "relations": [
                    {
                        "subject_id": "copy-shape-1",
                        "object_id": "copy-shape-2",
                        "label": "pair",
                        "score": 0.5,
                    }
                ],
                "description": "copy note",
                "flags": {"f": 1},
                "extra": {"orig": True},
                "editor": "李四",
                "modified_at": "2026-12-02T00:00:00.000Z",
            }
        ],
        category_colors={"cat": "#111111", "dog": "#222222"},
    )
    target_db = _build_dataset(target, "CopyTarget")
    ids = _image_ids(source_db)
    image_id = ids[rel]
    before_source = _logical_state(source_db)

    # --- copy: source stays, target gains a copy ---------------------------
    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[image_id],
        mode="copy",
    )
    assert plan.mode == "copy"
    first = execute_inbox_transfer(
        plan,
        operator_name="李四",
        platform_db_path=str(platform),
    )
    assert first.mode == "copy"
    assert first.copied == 1
    assert first.moved == 0
    assert first.failed == 0
    assert first.skipped == 0
    assert first.ledger_count == 1
    assert first.results[0].status == "copied"
    first_uuid = first.results[0].transfer_uuid

    assert _logical_state(source_db) == before_source
    assert (inbox / rel).read_bytes() == payload
    copied_annotation = _load_annotation(target_db, rel)
    assert [shape["shape_id"] for shape in copied_annotation.shapes] == [
        "copy-shape-1",
        "copy-shape-2",
    ]
    assert copied_annotation.relations == [
        {
            "subject_id": "copy-shape-1",
            "object_id": "copy-shape-2",
            "label": "pair",
            "score": 0.5,
        }
    ]
    assert copied_annotation.tags == ["copy-tag"]
    assert copied_annotation.description == "copy note"
    assert copied_annotation.flags == {"f": 1}
    assert copied_annotation.extra["orig"] is True
    assert copied_annotation.extra["inbox_transfer"]["mode"] == "copy"
    assert copied_annotation.editor == "李四"
    assert copied_annotation.modified_at == "2026-12-02T00:00:00.000Z"
    assert copied_annotation.split == "none"
    copied_row = _image_row(target_db, rel)
    assert copied_row["split"] == "none"
    assert copied_row["content_sha256"] == _sha(payload)
    entry = list_transfers(platform_db_path=str(platform))[0]
    assert entry["mode"] == "copy"
    assert entry["result"] == "copied"
    assert entry["transfer_uuid"] == first_uuid
    assert entry["details"]["source_retained"] is True
    assert entry["note"] == ""

    # --- second copy with keep_source: same path + same content, fresh uuids -
    second_plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[image_id],
        mode="copy",
        conflict_policy="keep_source",
    )
    assert len(second_plan.items) == 1
    second_item = second_plan.items[0]
    assert second_item.conflict == "path_and_content"
    assert second_item.target_rel_path == "copy/a__inbox.jpg"
    assert [item.target_rel_path for item in second_plan.conflicts] == [
        "copy/a__inbox.jpg"
    ]
    assert second_plan.skipped == ()
    second = execute_inbox_transfer(
        second_plan,
        operator_name="李四",
        platform_db_path=str(platform),
    )
    assert second.copied == 1
    assert second.failed == 0
    assert second.ledger_count == 1
    assert second.results[0].target_rel_path == "copy/a__inbox.jpg"
    second_uuid = second.results[0].transfer_uuid
    assert second_uuid != first_uuid

    assert _logical_state(source_db) == before_source
    assert (inbox / rel).read_bytes() == payload
    assert (target / rel).read_bytes() == payload
    assert (target / "copy/a__inbox.jpg").read_bytes() == payload

    # The first target image keeps the source shape uuids and relation.
    first_annotation = _load_annotation(target_db, rel)
    assert [shape["shape_id"] for shape in first_annotation.shapes] == [
        "copy-shape-1",
        "copy-shape-2",
    ]
    assert first_annotation.relations[0]["subject_id"] == "copy-shape-1"

    # The repeated copy gets fresh shape uuids (the old ones already exist in
    # this target) and its relation endpoints are remapped to them.
    second_annotation = _load_annotation(target_db, "copy/a__inbox.jpg")
    fresh_ids = [shape["shape_id"] for shape in second_annotation.shapes]
    assert len(fresh_ids) == 2
    assert len(set(fresh_ids)) == 2
    assert "copy-shape-1" not in fresh_ids
    assert "copy-shape-2" not in fresh_ids
    assert [shape["label"] for shape in second_annotation.shapes] == [
        "cat",
        "dog",
    ]
    assert second_annotation.tags == ["copy-tag"]
    assert second_annotation.description == "copy note"
    assert second_annotation.extra["inbox_transfer"]["mode"] == "copy"
    assert second_annotation.relations == [
        {
            "subject_id": fresh_ids[0],
            "object_id": fresh_ids[1],
            "label": "pair",
            "score": 0.5,
        }
    ]
    assert list(_chain_categories(target_db)) == ["cat", "dog"]

    rows = list_transfers(platform_db_path=str(platform))
    assert len(rows) == 2
    assert [row["target_rel_path"] for row in rows] == [
        "copy/a__inbox.jpg",
        "copy/a.jpg",
    ]
    newest = rows[0]
    assert newest["transfer_uuid"] == second_uuid
    assert newest["mode"] == "copy"
    assert newest["result"] == "copied"
    assert newest["note"] == "conflict=path_and_content; policy=keep_source"
    assert newest["details"]["conflict"] == "path_and_content"
    assert newest["details"]["conflict_policy"] == "keep_source"
    assert newest["details"]["source_retained"] is True
    assert newest["details"]["target_file_name"] == "a__inbox.jpg"
    assert newest["target_image_id"] == _image_row(
        target_db, "copy/a__inbox.jpg"
    )["id"]
    assert rows[1]["transfer_uuid"] == first_uuid
    assert rows[1]["target_image_id"] == _image_row(target_db, rel)["id"]


def test_execute_skip_conflict_leaves_source_and_target_untouched(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "conflict.jpg",
                "payload": b"src-conflict",
                "shapes": [
                    {
                        "shape_id": "src-conflict-shape",
                        "label": "cat",
                        "points": [[0, 0], [1, 1]],
                    }
                ],
                "tags": ["src-tag"],
                "description": "source side",
            },
            {
                "rel_path": "free.jpg",
                "payload": b"free-bytes",
                "shapes": [
                    {
                        "shape_id": "free-shape",
                        "label": "cat",
                        "points": [[1, 1], [2, 2]],
                    }
                ],
            },
        ],
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[
            {
                "rel_path": "conflict.jpg",
                "payload": b"target-original",
                "shapes": [
                    {
                        "shape_id": "target-conflict-shape",
                        "label": "cat",
                        "points": [[5, 5], [6, 6]],
                    }
                ],
                "tags": ["target-tag"],
                "description": "target side",
            }
        ],
    )
    ids = _image_ids(source_db)
    conflict_id = ids["conflict.jpg"]
    free_id = ids["free.jpg"]
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)

    # Requested order conflict-first; results must keep that order.
    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[conflict_id, free_id],
    )
    assert [item.source_rel_path for item in plan.items] == ["free.jpg"]
    assert [item.source_rel_path for item in plan.skipped] == [
        "conflict.jpg"
    ]
    assert [item.source_rel_path for item in plan.conflicts] == [
        "conflict.jpg"
    ]

    progress: list[tuple[int, int]] = []
    report = execute_inbox_transfer(
        plan,
        platform_db_path=str(platform),
        progress=lambda done, total: progress.append((done, total)),
    )
    assert progress == [(0, 1), (1, 1)]  # skipped items are not executed
    assert report.moved == 1
    assert report.skipped == 1
    assert report.failed == 0
    assert report.copied == 0
    assert report.ledger_count == 1
    assert [result.source_id for result in report.results] == [
        conflict_id,
        free_id,
    ]
    skipped_result = report.results[0]
    assert skipped_result.status == "skipped"
    assert skipped_result.transfer_uuid == ""
    assert skipped_result.target_rel_path == "conflict.jpg"
    assert "conflict.jpg" in skipped_result.error
    moved_result = report.results[1]
    assert moved_result.status == "moved"
    assert moved_result.source_id == free_id

    # Target conflict image is byte-for-byte untouched; only free.jpg arrived.
    after_target = _logical_state(target_db)
    assert _state_for(after_target, "conflict.jpg") == _state_for(
        before_target, "conflict.jpg"
    )
    assert (target / "conflict.jpg").read_bytes() == b"target-original"
    free_state = _state_for(after_target, "free.jpg")
    assert [row["split"] for row in free_state["images"]] == ["none"]
    assert [row["uuid"] for row in free_state["objects"]] == ["free-shape"]
    free_annotation = _load_annotation(target_db, "free.jpg")
    assert [shape["shape_id"] for shape in free_annotation.shapes] == [
        "free-shape"
    ]
    assert [row["rel_path"] for row in after_target["images"]] == [
        "conflict.jpg",
        "free.jpg",
    ]
    assert _asset_files(target) == ["conflict.jpg", "free.jpg"]

    # Skipped source image (row, annotations, file) is completely untouched;
    # the moved one is gone.
    after_source = _logical_state(source_db)
    assert _state_for(after_source, "conflict.jpg") == _state_for(
        before_source, "conflict.jpg"
    )
    assert _state_for(after_source, "free.jpg") == {
        key: [] for key in _state_for(before_source, "free.jpg")
    }
    assert (inbox / "conflict.jpg").read_bytes() == b"src-conflict"
    assert not (inbox / "free.jpg").exists()
    assert [row["rel_path"] for row in after_source["images"]] == [
        "conflict.jpg"
    ]

    transfers = list_transfers(platform_db_path=str(platform))
    assert len(transfers) == 1
    assert transfers[0]["source_image_id"] == free_id
    assert transfers[0]["result"] == "moved"


def test_execute_keep_source_for_path_and_content_conflicts(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "a.jpg",
                "payload": b"a-src",
                "shapes": [
                    {
                        "shape_id": "uuid-a",
                        "label": "cat",
                        "points": [[0, 0], [1, 1]],
                    },
                    {
                        "shape_id": "uuid-a2",
                        "label": "cat",
                        "points": [[2, 2], [3, 3]],
                    },
                ],
                "relations": [
                    {
                        "subject_id": "uuid-a",
                        "object_id": "uuid-a2",
                        "label": "link",
                    }
                ],
                "tags": ["a-tag"],
            },
            {
                "rel_path": "b.jpg",
                "payload": b"b-src",
                "shapes": [
                    {
                        "shape_id": "uuid-b",
                        "label": "dog",
                        "points": [[0, 0], [1, 1]],
                    }
                ],
            },
            {
                "rel_path": "c.jpg",
                "payload": b"c-src",
                "shapes": [
                    {
                        "shape_id": "uuid-c",
                        "label": "cat",
                        "points": [[0, 0], [1, 1]],
                    }
                ],
            },
        ],
        category_colors={"cat": "#ff0000", "dog": "#0000ff"},
    )
    # The target already holds:
    #  * a.jpg with identical content and shape uuids (previous copy),
    #  * imported/b.jpg with identical content and the same shape uuid,
    #  * c.jpg with different content and its own shape uuid.
    target_db = _build_dataset(
        target,
        "Target",
        images=[
            {
                "rel_path": "a.jpg",
                "payload": b"a-src",
                "shapes": [
                    {
                        "shape_id": "uuid-a",
                        "label": "cat",
                        "points": [[0, 0], [1, 1]],
                    },
                    {
                        "shape_id": "uuid-a2",
                        "label": "cat",
                        "points": [[2, 2], [3, 3]],
                    },
                ],
                "relations": [
                    {
                        "subject_id": "uuid-a",
                        "object_id": "uuid-a2",
                        "label": "link",
                    }
                ],
                "tags": ["a-target-tag"],
            },
            {
                "rel_path": "imported/b.jpg",
                "payload": b"b-src",
                "shapes": [
                    {
                        "shape_id": "uuid-b",
                        "label": "dog",
                        "points": [[0, 0], [1, 1]],
                    }
                ],
            },
            {
                "rel_path": "c.jpg",
                "payload": b"target-c",
                "shapes": [
                    {
                        "shape_id": "uuid-c-target",
                        "label": "cat",
                        "points": [[4, 4], [5, 5]],
                    }
                ],
            },
        ],
        category_colors={"cat": "#00ff00", "dog": "#0000ff"},
    )
    ids = _image_ids(source_db)
    requested = [ids["a.jpg"], ids["b.jpg"], ids["c.jpg"]]
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=requested,
        conflict_policy="keep_source",
    )
    assert [
        (item.source_rel_path, item.target_rel_path, item.conflict)
        for item in plan.items
    ] == [
        ("a.jpg", "a__inbox.jpg", "path_and_content"),
        ("b.jpg", "b.jpg", "content"),
        ("c.jpg", "c__inbox.jpg", "path"),
    ]
    assert len(plan.conflicts) == 3
    assert plan.skipped == ()

    report = execute_inbox_transfer(
        plan,
        operator_name="王五",
        platform_db_path=str(platform),
    )
    assert report.moved == 3
    assert report.failed == 0
    assert report.skipped == 0
    assert report.ledger_count == 3
    assert [result.target_rel_path for result in report.results] == [
        "a__inbox.jpg",
        "b.jpg",
        "c__inbox.jpg",
    ]
    assert all(result.status == "moved" for result in report.results)

    # Existing target images are untouched.
    after_target = _logical_state(target_db)
    for rel in ("a.jpg", "imported/b.jpg", "c.jpg"):
        assert _state_for(after_target, rel) == _state_for(
            before_target, rel
        )
    assert (target / "a.jpg").read_bytes() == b"a-src"
    assert (target / "imported/b.jpg").read_bytes() == b"b-src"
    assert (target / "c.jpg").read_bytes() == b"target-c"

    # New copies exist alongside the kept originals.
    assert (target / "a__inbox.jpg").read_bytes() == b"a-src"
    assert (target / "b.jpg").read_bytes() == b"b-src"
    assert (target / "c__inbox.jpg").read_bytes() == b"c-src"
    assert [row["rel_path"] for row in after_target["images"]] == sorted(
        [
            "a.jpg",
            "a__inbox.jpg",
            "b.jpg",
            "imported/b.jpg",
            "c.jpg",
            "c__inbox.jpg",
        ]
    )
    assert all(row["split"] == "none" for row in after_target["images"])

    # a__inbox: existing target already owns uuid-a/uuid-a2 -> fresh uuids,
    # relation endpoints remapped to the fresh uuids.
    a_annotation = _load_annotation(target_db, "a__inbox.jpg")
    a_ids = [shape["shape_id"] for shape in a_annotation.shapes]
    assert len(a_ids) == 2 and len(set(a_ids)) == 2
    assert not ({"uuid-a", "uuid-a2"} & set(a_ids))
    assert a_annotation.relations == [
        {
            "subject_id": a_ids[0],
            "object_id": a_ids[1],
            "label": "link",
            "score": None,
        }
    ]
    assert a_annotation.tags == ["a-tag"]

    # b.jpg: content conflict only, path was free -> uuid-b already exists in
    # the target (imported/b.jpg), so the copy gets a fresh uuid.
    b_annotation = _load_annotation(target_db, "b.jpg")
    assert len(b_annotation.shapes) == 1
    assert b_annotation.shapes[0]["shape_id"] != "uuid-b"
    assert b_annotation.shapes[0]["label"] == "dog"

    # c__inbox.jpg: no uuid collision -> the source shape uuid is preserved.
    c_annotation = _load_annotation(target_db, "c__inbox.jpg")
    assert [shape["shape_id"] for shape in c_annotation.shapes] == [
        "uuid-c"
    ]

    # Source images were moved out entirely.
    after_source = _logical_state(source_db)
    assert after_source["images"] == []
    assert after_source["objects"] == []
    assert after_source["tags"] == []
    assert after_source["relations"] == []
    assert after_source["categories"] == before_source["categories"]
    assert after_source["dataset"] == before_source["dataset"]
    assert _asset_files(inbox) == []

    # Categories: target colour preserved, no duplicate categories.
    categories = _chain_categories(target_db)
    assert set(categories) == {"cat", "dog"}
    assert categories["cat"]["color"] == "#00ff00"
    assert categories["dog"]["color"] == "#0000ff"

    transfers = list_transfers(platform_db_path=str(platform))
    assert len(transfers) == 3
    by_target = {row["target_rel_path"]: row for row in transfers}
    assert set(by_target) == {
        "a__inbox.jpg",
        "b.jpg",
        "c__inbox.jpg",
    }
    assert by_target["a__inbox.jpg"]["details"]["conflict"] == (
        "path_and_content"
    )
    assert by_target["b.jpg"]["details"]["conflict"] == "content"
    assert by_target["c__inbox.jpg"]["details"]["conflict"] == "path"
    for row in transfers:
        assert row["note"].startswith("conflict=")
        assert row["note"].endswith("policy=keep_source")
        assert row["mode"] == "move"
        assert row["result"] == "moved"
        assert row["details"]["source_retained"] is False


# --- failures & rollback ---------------------------------------------------


def test_multi_image_partial_failure_rolls_back_only_failed_item(
    dataset_tmp, monkeypatch
):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "one.jpg",
                "payload": b"one-bytes",
                "split": "train",
                "shapes": [
                    {
                        "shape_id": "one-shape",
                        "label": "cat-one",
                        "points": [[1, 1], [2, 2]],
                    }
                ],
                "tags": ["one-tag"],
                "description": "one",
            },
            {
                "rel_path": "two.jpg",
                "payload": b"two-bytes",
                "split": "train",
                "shapes": [
                    {
                        "shape_id": "two-shape",
                        "label": "cat-two",
                        "points": [[3, 3], [4, 4]],
                    }
                ],
                "tags": ["two-tag"],
                "description": "two",
            },
            {
                "rel_path": "three.jpg",
                "payload": b"three-bytes",
                "split": "val",
                "shapes": [
                    {
                        "shape_id": "three-shape",
                        "label": "cat-three",
                        "points": [[5, 5], [6, 6]],
                    }
                ],
                "tags": ["three-tag"],
                "description": "three",
            },
        ],
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[
            {
                "rel_path": "existing.jpg",
                "payload": b"existing",
                "shapes": [
                    {
                        "shape_id": "existing-shape",
                        "label": "cat-existing",
                        "points": [[0, 0], [1, 1]],
                    }
                ],
            }
        ],
    )
    ids = _image_ids(source_db)
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)
    requested = [ids["one.jpg"], ids["two.jpg"], ids["three.jpg"]]

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=requested,
    )
    two_id = ids["two.jpg"]
    original_insert = inbox_transfer._insert_ledger_row

    def flaky_insert(connection, entry):
        if entry["source_image_id"] == two_id:
            raise RuntimeError("ledger insert failed for two")
        return original_insert(connection, entry)

    monkeypatch.setattr(
        inbox_transfer, "_insert_ledger_row", flaky_insert
    )
    progress: list[tuple[int, int]] = []
    report = execute_inbox_transfer(
        plan,
        platform_db_path=str(platform),
        progress=lambda done, total: progress.append((done, total)),
    )
    assert progress == [(0, 3), (1, 3), (2, 3), (3, 3)]
    assert report.moved == 2
    assert report.failed == 1
    assert report.skipped == 0
    assert report.ledger_count == 2
    assert [result.source_id for result in report.results] == requested
    assert [result.status for result in report.results] == [
        "moved",
        "error",
        "moved",
    ]
    failed = report.results[1]
    assert failed.error != ""
    assert "ledger insert failed for two" in failed.error
    assert failed.transfer_uuid == ""
    assert report.results[0].transfer_uuid
    assert report.results[2].transfer_uuid

    # Target: one.jpg + three.jpg arrived; two.jpg left nothing behind (row,
    # file, temp file, category).
    after_target = _logical_state(target_db)
    assert [row["rel_path"] for row in after_target["images"]] == [
        "existing.jpg",
        "one.jpg",
        "three.jpg",
    ]
    assert _chain_categories(target_db).keys() == {
        "cat-existing",
        "cat-one",
        "cat-three",
    }
    assert "cat-two" not in _chain_categories(target_db)
    assert _asset_files(target) == [
        "existing.jpg",
        "one.jpg",
        "three.jpg",
    ]
    assert not any(
        name.endswith(".part") for name in _asset_files(target)
    )
    assert _load_annotation(target_db, "one.jpg").tags == ["one-tag"]
    assert _load_annotation(target_db, "three.jpg").tags == ["three-tag"]
    assert _image_row(target_db, "two.jpg") is None
    for rel, shape_id in (
        ("one.jpg", "one-shape"),
        ("three.jpg", "three-shape"),
    ):
        assert [
            shape["shape_id"]
            for shape in _load_annotation(target_db, rel).shapes
        ] == [shape_id]

    # Source: two.jpg is fully intact (row, annotations, tags, file); one and
    # three are gone; nothing was soft-deleted into a trash.
    after_source = _logical_state(source_db)
    assert [row["rel_path"] for row in after_source["images"]] == ["two.jpg"]
    assert _state_for(after_source, "two.jpg") == _state_for(
        before_source, "two.jpg"
    )
    assert _state_for(after_source, "one.jpg") == {
        key: [] for key in _state_for(before_source, "one.jpg")
    }
    assert (inbox / "two.jpg").read_bytes() == b"two-bytes"
    assert not (inbox / "one.jpg").exists()
    assert not (inbox / "three.jpg").exists()
    assert not (inbox / ".trash").exists()

    transfers = list_transfers(platform_db_path=str(platform))
    assert len(transfers) == 2
    assert {row["source_rel_path"] for row in transfers} == {
        "one.jpg",
        "three.jpg",
    }
    assert [row["target_rel_path"] for row in transfers] == [
        "three.jpg",
        "one.jpg",
    ]
    assert {row["result"] for row in transfers} == {"moved"}
    assert _state_for(before_target, "existing.jpg") == _state_for(
        after_target, "existing.jpg"
    )


def test_target_write_failure_rolls_back_target_file_categories_and_source(
    dataset_tmp, monkeypatch
):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "fail.jpg",
                "payload": b"fail-bytes",
                "shapes": [
                    {
                        "shape_id": "fail-shape",
                        "label": "fresh-cat",
                        "points": [[0, 0], [2, 2]],
                    }
                ],
                "tags": ["fail-tag"],
            }
        ],
        category_colors={"fresh-cat": "#abcdef"},
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[
            {
                "rel_path": "existing.jpg",
                "payload": b"existing",
                "shapes": [
                    {
                        "shape_id": "existing-shape",
                        "label": "existing-cat",
                        "points": [[0, 0], [1, 1]],
                    }
                ],
            }
        ],
        category_colors={"existing-cat": "#111111"},
    )
    ids = _image_ids(source_db)
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)
    target_files_before = _asset_files(target)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["fail.jpg"]],
    )

    def boom(ctx, **kwargs):
        raise RuntimeError("target write boom")

    monkeypatch.setattr(inbox_transfer, "_write_target_image", boom)
    report = execute_inbox_transfer(
        plan, platform_db_path=str(platform)
    )
    assert report.moved == 0
    assert report.failed == 1
    assert report.ledger_count == 0
    assert "target write boom" in report.results[0].error

    # Target: file, row, category all rolled back; existing data untouched.
    assert _logical_state(target_db) == before_target
    assert _asset_files(target) == target_files_before
    assert not (target / "fail.jpg").exists()
    assert not any(
        name.endswith(".part") for name in _asset_files(target)
    )
    assert set(_chain_categories(target_db)) == {"existing-cat"}

    # Source is untouched; the image is not lost.
    assert _logical_state(source_db) == before_source
    assert (inbox / "fail.jpg").read_bytes() == b"fail-bytes"
    assert list_transfers(platform_db_path=str(platform)) == []


def test_ledger_insert_failure_rolls_back_target_and_categories(
    dataset_tmp, monkeypatch
):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "ledger-fail.jpg",
                "payload": b"ledger-fail-bytes",
                "shapes": [
                    {
                        "shape_id": "ledger-shape",
                        "label": "ledger-cat",
                        "points": [[0, 0], [2, 2]],
                    }
                ],
                "tags": ["ledger-tag"],
            }
        ],
        category_colors={"ledger-cat": "#445566"},
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[
            {
                "rel_path": "existing.jpg",
                "payload": b"existing",
                "shapes": [
                    {
                        "shape_id": "existing-shape",
                        "label": "existing-cat",
                        "points": [[0, 0], [1, 1]],
                    }
                ],
            }
        ],
        category_colors={"existing-cat": "#111111"},
    )
    ids = _image_ids(source_db)
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)
    target_files_before = _asset_files(target)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["ledger-fail.jpg"]],
    )

    def boom(connection, entry):
        raise sqlite3.OperationalError("ledger insert boom")

    monkeypatch.setattr(inbox_transfer, "_insert_ledger_row", boom)
    report = execute_inbox_transfer(
        plan, platform_db_path=str(platform)
    )
    assert report.moved == 0
    assert report.failed == 1
    assert report.ledger_count == 0
    assert "ledger insert boom" in report.results[0].error

    # Target: new row, file and category are gone; existing data untouched.
    assert _logical_state(target_db) == before_target
    assert _asset_files(target) == target_files_before
    assert not (target / "ledger-fail.jpg").exists()
    assert set(_chain_categories(target_db)) == {"existing-cat"}

    # Source untouched, no ledger row.
    assert _logical_state(source_db) == before_source
    assert (inbox / "ledger-fail.jpg").read_bytes() == b"ledger-fail-bytes"
    assert list_transfers(platform_db_path=str(platform)) == []


def test_unavailable_platform_ledger_fails_all_without_side_effects(
    dataset_tmp,
):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {"rel_path": "one.jpg", "payload": b"one-bytes"},
            {"rel_path": "two.jpg", "payload": b"two-bytes"},
        ],
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[{"rel_path": "existing.jpg", "payload": b"existing"}],
    )
    ids = _image_ids(source_db)
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)
    source_files = _asset_files(inbox)
    target_files = _asset_files(target)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["one.jpg"], ids["two.jpg"]],
    )
    # A directory cannot be opened as the ledger database.
    broken_platform = dataset_tmp / "not-a-platform-db"
    broken_platform.mkdir()
    progress: list[tuple[int, int]] = []
    report = execute_inbox_transfer(
        plan,
        platform_db_path=str(broken_platform),
        progress=lambda done, total: progress.append((done, total)),
    )
    assert progress == [(0, 2), (1, 2), (2, 2)]
    assert report.moved == 0
    assert report.copied == 0
    assert report.failed == 2
    assert report.ledger_count == 0
    assert len(report.results) == 2
    for result in report.results:
        assert result.status == "error"
        assert result.transfer_uuid == ""
        assert "ledger" in result.error
    assert _logical_state(source_db) == before_source
    assert _logical_state(target_db) == before_target
    assert _asset_files(inbox) == source_files
    assert _asset_files(target) == target_files
    assert not any(
        name.endswith(".part") for name in _asset_files(target)
    )
    assert list_transfers(platform_db_path=str(broken_platform)) == []


def test_source_delete_failure_restores_source_row_and_rolls_back(
    dataset_tmp, monkeypatch
):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    rel = "restore/stay.jpg"
    payload = b"restore-bytes"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": rel,
                "payload": payload,
                "split": "train",
                "shapes": [
                    {
                        "shape_id": "restore-shape-1",
                        "label": "restore-cat",
                        "points": [[1, 1], [3, 3]],
                        "attributes": {"keep": True},
                    },
                    {
                        "shape_id": "restore-shape-2",
                        "label": "restore-cat",
                        "points": [[4, 4], [6, 6]],
                    },
                ],
                "tags": ["restore-tag"],
                "relations": [
                    {
                        "subject_id": "restore-shape-1",
                        "object_id": "restore-shape-2",
                        "label": "rel",
                        "score": 0.25,
                    }
                ],
                "description": "restore note",
                "flags": {"f": True},
                "extra": {"x": 1},
                "editor": "赵六",
                "modified_at": "2026-12-03T00:00:00.000Z",
                "source_label_path": "D:/labels/restore.json",
                "source_label_format": "xlabel",
            }
        ],
        category_colors={"restore-cat": "#778899"},
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[{"rel_path": "existing.jpg", "payload": b"existing"}],
        category_colors={"existing-cat": "#111111"},
    )
    ids = _image_ids(source_db)
    _add_evaluation(source_db, ids[rel], "restore-model")
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)
    target_files_before = _asset_files(target)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids[rel]],
    )

    def locked(path):
        raise OSError("source file is locked")

    monkeypatch.setattr(
        inbox_transfer, "_delete_source_file", locked
    )
    report = execute_inbox_transfer(
        plan, platform_db_path=str(platform)
    )
    assert report.moved == 0
    assert report.failed == 1
    assert report.ledger_count == 0
    assert "source file is locked" in report.results[0].error

    # Source row, annotations, tags, relations, evaluations and file restored.
    after_source = _logical_state(source_db)
    assert after_source == before_source
    assert (inbox / rel).read_bytes() == payload
    restored_row = _image_row(source_db, rel)
    assert restored_row is not None
    assert restored_row["content_sha256"] == _sha(payload)
    assert list(_chain_categories(source_db)) == ["restore-cat"]
    # No stale target copy / row / ledger row remains.
    assert _logical_state(target_db) == before_target
    assert _asset_files(target) == target_files_before
    assert not (target / rel).exists()
    assert set(_chain_categories(target_db)) == {"existing-cat"}
    assert list_transfers(platform_db_path=str(platform)) == []


def test_source_purge_failure_rolls_back_target_and_ledger(
    dataset_tmp, monkeypatch
):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "purge.jpg",
                "payload": b"purge-bytes",
                "shapes": [
                    {
                        "shape_id": "purge-shape",
                        "label": "purge-cat",
                        "points": [[0, 0], [2, 2]],
                    }
                ],
                "tags": ["purge-tag"],
            }
        ],
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[{"rel_path": "existing.jpg", "payload": b"existing"}],
        category_colors={"existing-cat": "#111111"},
    )
    ids = _image_ids(source_db)
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)
    target_files_before = _asset_files(target)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["purge.jpg"]],
    )

    def boom(ctx, source_id):
        raise RuntimeError("purge boom")

    monkeypatch.setattr(inbox_transfer, "_purge_source_row", boom)
    report = execute_inbox_transfer(
        plan, platform_db_path=str(platform)
    )
    assert report.moved == 0
    assert report.failed == 1
    assert report.ledger_count == 0
    assert "purge boom" in report.results[0].error
    assert _logical_state(source_db) == before_source
    assert (inbox / "purge.jpg").read_bytes() == b"purge-bytes"
    assert _logical_state(target_db) == before_target
    assert _asset_files(target) == target_files_before
    assert not (target / "purge.jpg").exists()
    assert set(_chain_categories(target_db)) == {"existing-cat"}
    assert list_transfers(platform_db_path=str(platform)) == []


def test_execute_detects_target_path_race_without_overwriting(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {"rel_path": "race_disk.jpg", "payload": b"race-disk-src"},
            {"rel_path": "race_db.jpg", "payload": b"race-db-src"},
        ],
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[{"rel_path": "existing.jpg", "payload": b"existing"}],
    )
    ids = _image_ids(source_db)
    before_source = _logical_state(source_db)
    source_files = _asset_files(inbox)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["race_disk.jpg"], ids["race_db.jpg"]],
    )
    assert [item.target_rel_path for item in plan.items] == [
        "race_disk.jpg",
        "race_db.jpg",
    ]

    # Both target paths become occupied between planning and execution.
    (target / "race_disk.jpg").write_bytes(b"external-disk-bytes")
    (target / "race_db.jpg").write_bytes(b"external-db-bytes")
    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        repository.add_image(
            "race_db.jpg",
            content_sha256=_sha(b"external-db-bytes"),
        )
    finally:
        database.close()
    before_target = _logical_state(target_db)
    target_files_before = _asset_files(target)

    report = execute_inbox_transfer(
        plan, platform_db_path=str(platform)
    )
    assert report.moved == 0
    assert report.failed == 2
    assert report.ledger_count == 0
    errors = [result.error for result in report.results]
    assert "already has a file" in errors[0]
    assert "already has an active image" in errors[1]

    # External target files and rows are untouched; nothing overwritten.
    assert _logical_state(target_db) == before_target
    assert _asset_files(target) == target_files_before
    assert (target / "race_disk.jpg").read_bytes() == b"external-disk-bytes"
    assert (target / "race_db.jpg").read_bytes() == b"external-db-bytes"
    assert not any(
        name.endswith(".part") for name in _asset_files(target)
    )
    # Source stays intact; no ledger row.
    assert _logical_state(source_db) == before_source
    assert _asset_files(inbox) == source_files
    assert list_transfers(platform_db_path=str(platform)) == []


def test_execute_rechecks_source_state_after_plan(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {"rel_path": "changed.jpg", "payload": b"version-one"},
            {"rel_path": "gone.jpg", "payload": b"gone-bytes"},
        ],
    )
    target_db = _build_dataset(
        target,
        "Target",
        images=[{"rel_path": "existing.jpg", "payload": b"existing"}],
    )
    ids = _image_ids(source_db)
    before_source = _logical_state(source_db)
    before_target = _logical_state(target_db)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["changed.jpg"], ids["gone.jpg"]],
    )
    # The source changes after the plan was approved.
    (inbox / "changed.jpg").write_bytes(b"version-two")
    (inbox / "gone.jpg").unlink()

    report = execute_inbox_transfer(
        plan, platform_db_path=str(platform)
    )
    assert report.moved == 0
    assert report.failed == 2
    assert report.ledger_count == 0
    assert "SHA-256" in report.results[0].error
    assert "missing" in report.results[1].error

    # Nothing was written to the target; source rows are still there.
    assert _logical_state(target_db) == before_target
    assert _asset_files(target) == ["existing.jpg"]
    assert _logical_state(source_db) == before_source
    assert (inbox / "changed.jpg").read_bytes() == b"version-two"
    assert not (inbox / "gone.jpg").exists()
    assert list_transfers(platform_db_path=str(platform)) == []


# --- ledger reads, filters, default path & v2 -> v3 upgrade ----------------


def test_platform_schema_v2_upgrade_and_list_filters(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target_a = dataset_tmp / "target-a"
    target_b = dataset_tmp / "target-b"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {"rel_path": "a.jpg", "payload": b"a-bytes"},
            {"rel_path": "b.jpg", "payload": b"b-bytes"},
            {"rel_path": "c.jpg", "payload": b"c-bytes"},
            {"rel_path": "copy-to-b.jpg", "payload": b"copy-b-bytes"},
        ],
    )
    target_a_db = _build_dataset(target_a, "TargetA")
    target_b_db = _build_dataset(target_b, "TargetB")
    ids = _image_ids(source_db)

    # Build a legacy v2 platform DB (operators + registry, no ledger table).
    connection = sqlite3.connect(str(platform))
    try:
        for statement in _old_app_state_statements():
            connection.execute(statement)
        connection.execute(
            "INSERT INTO operator (name, name_key, password_hash, "
            "password_salt, password_iterations, is_admin, created_at) "
            "VALUES ('王五', '王五', 'h', 's', 1, 1, '2026-01-01')"
        )
        connection.execute(
            "INSERT INTO dataset_registry (uuid, db_path, display_name, "
            "root_path, created_at) VALUES ('old-uuid', ?, 'Old', ?, "
            "'2026-01-01')",
            (str(target_a_db), str(target_a)),
        )
        connection.execute(
            "INSERT OR REPLACE INTO meta (key, value) "
            "VALUES ('schema_version', '2')"
        )
        connection.commit()
    finally:
        connection.close()

    # Reading the ledger upgrades the schema in place, preserving v2 data.
    assert list_transfers(platform_db_path=str(platform)) == []
    connection = sqlite3.connect(str(platform))
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'index' AND tbl_name = 'inbox_transfer'"
            )
        }
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        operator_rows = connection.execute(
            "SELECT id, name FROM operator"
        ).fetchall()
        registry_rows = connection.execute(
            "SELECT uuid, display_name FROM dataset_registry"
        ).fetchall()
    finally:
        connection.close()
    assert {"inbox_transfer", "training_run", "training_run_image"}.issubset(
        tables
    )
    assert {
        "ix_inbox_transfer_source",
        "ix_inbox_transfer_target",
        "ix_inbox_transfer_source_image",
        "ix_inbox_transfer_target_image",
    }.issubset(indexes)
    assert version == "4"
    assert operator_rows == [(1, "王五")]
    assert registry_rows == [("old-uuid", "Old")]
    # The v2 database gains the T33 lineage tables empty (no run happened).
    connection = sqlite3.connect(str(platform))
    try:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM training_run"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM training_run_image"
            ).fetchone()[0]
            == 0
        )
    finally:
        connection.close()

    # Three moves to target A, then one copy to target B.
    plan_a = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_a_db),
        image_ids=[ids["a.jpg"], ids["b.jpg"], ids["c.jpg"]],
    )
    report_a = execute_inbox_transfer(
        plan_a,
        operator_id=1,
        operator_name="王五",
        platform_db_path=str(platform),
    )
    assert report_a.moved == 3 and report_a.failed == 0
    plan_b = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_b_db),
        image_ids=[ids["copy-to-b.jpg"]],
        mode="copy",
    )
    report_b = execute_inbox_transfer(
        plan_b,
        operator_id=1,
        operator_name="王五",
        platform_db_path=str(platform),
    )
    assert report_b.copied == 1 and report_b.failed == 0

    rows = list_transfers(platform_db_path=str(platform))
    assert [row["source_rel_path"] for row in rows] == [
        "copy-to-b.jpg",
        "c.jpg",
        "b.jpg",
        "a.jpg",
    ]
    assert [row["target_rel_path"] for row in rows] == [
        "copy-to-b.jpg",
        "c.jpg",
        "b.jpg",
        "a.jpg",
    ]
    assert all(row["operator_id"] == 1 for row in rows)
    assert all(row["operator_name"] == "王五" for row in rows)
    assert all(isinstance(row["details"], dict) for row in rows)
    assert rows[0]["mode"] == "copy" and rows[0]["result"] == "copied"
    assert rows[0]["target_db_path"] == str(target_b_db)
    assert {row["target_db_path"] for row in rows[1:]} == {str(target_a_db)}

    # Filters: normalized path, case-insensitive compare, combined filters.
    assert len(
        list_transfers(
            platform_db_path=str(platform), source_db_path=str(source_db)
        )
    ) == 4
    assert len(
        list_transfers(
            platform_db_path=str(platform), target_db_path=str(target_a_db)
        )
    ) == 3
    assert len(
        list_transfers(
            platform_db_path=str(platform), target_db_path=str(target_b_db)
        )
    ) == 1
    assert len(
        list_transfers(
            platform_db_path=str(platform),
            source_db_path=str(source_db),
            target_db_path=str(target_a_db),
        )
    ) == 3
    assert len(
        list_transfers(
            platform_db_path=str(platform), target_db_path=str(target_a_db).upper()
        )
    ) == 3
    unnormalized = str(
        Path(str(target_a_db).replace("xanylabeling.db", ""))
        / ".."
        / "target-a"
        / DATABASE_FILENAME
    )
    assert len(
        list_transfers(
            platform_db_path=str(platform), target_db_path=unnormalized
        )
    ) == 3
    assert (
        list_transfers(
            platform_db_path=str(platform),
            target_db_path=str(dataset_tmp / "no-such-target" / DATABASE_FILENAME),
        )
        == []
    )
    # Empty filter values mean "no filter".
    assert len(
        list_transfers(
            platform_db_path=str(platform),
            source_db_path="",
            target_db_path="   ",
        )
    ) == 4

    # Ordering is newest first; limit slices after ordering.
    assert [
        row["transfer_uuid"]
        for row in list_transfers(
            platform_db_path=str(platform), limit=2
        )
    ] == [rows[0]["transfer_uuid"], rows[1]["transfer_uuid"]]
    assert [
        row["transfer_uuid"]
        for row in list_transfers(
            platform_db_path=str(platform), limit=1
        )
    ] == [rows[0]["transfer_uuid"]]
    assert (
        list_transfers(platform_db_path=str(platform), limit=0) == []
    )
    assert len(
        list_transfers(platform_db_path=str(platform), limit=None)
    ) == 4

    # v2 data survived the whole flow, and the schema stays at version 4
    # (T31 ledger rows are still readable; the T33 lineage tables stay empty).
    connection = sqlite3.connect(str(platform))
    try:
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        operators = connection.execute(
            "SELECT name FROM operator"
        ).fetchall()
        registry = connection.execute(
            "SELECT uuid, display_name FROM dataset_registry"
        ).fetchall()
    finally:
        connection.close()
    assert version == "4"
    assert operators == [("王五",)]
    assert registry == [("old-uuid", "Old")]


def test_default_platform_path_is_used_by_execute_and_list(
    dataset_tmp, monkeypatch
):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "default-platform" / "platform.db"
    source_db = _build_dataset(
        inbox, "收件箱", images=[{"rel_path": "a.jpg", "payload": b"a"}]
    )
    target_db = _build_dataset(target, "Target")
    ids = _image_ids(source_db)

    monkeypatch.setattr(
        "anylabeling.services.identity.session.default_database_path",
        lambda: str(platform),
    )
    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["a.jpg"]],
    )
    report = execute_inbox_transfer(plan, operator_name="默认路径")
    assert report.moved == 1
    assert platform.is_file()
    rows = list_transfers()
    assert len(rows) == 1
    assert rows[0]["operator_name"] == "默认路径"
    assert rows[0]["target_db_path"] == str(target_db)
    assert rows[0]["source_db_path"] == str(source_db)


def test_list_transfers_missing_and_corrupt_platform_db(dataset_tmp):
    missing = dataset_tmp / "missing-platform.db"
    assert list_transfers(platform_db_path=str(missing)) == []
    assert not missing.exists()

    corrupt = dataset_tmp / "corrupt-platform.db"
    corrupt.write_bytes(b"definitely not sqlite")
    with pytest.raises(InboxTransferError):
        list_transfers(platform_db_path=str(corrupt))


def test_execute_validation_errors(dataset_tmp):
    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    source_db = _build_dataset(
        inbox, "收件箱", images=[{"rel_path": "a.jpg", "payload": b"a"}]
    )
    target_db = _build_dataset(target, "Target")
    ids = _image_ids(source_db)
    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["a.jpg"]],
    )

    with pytest.raises(InboxTransferError):
        execute_inbox_transfer("not a plan")

    bad_mode = TransferPlan(**{**plan.__dict__, "mode": "teleport"})
    with pytest.raises(InboxTransferError):
        execute_inbox_transfer(bad_mode)

    bad_policy = TransferPlan(
        **{**plan.__dict__, "conflict_policy": "overwrite"}
    )
    with pytest.raises(InboxTransferError):
        execute_inbox_transfer(bad_policy)

    no_target = TransferPlan(
        **{**plan.__dict__, "target_db_path": str(target / "missing.db")}
    )
    with pytest.raises(InboxTransferError):
        execute_inbox_transfer(no_target)

    same = TransferPlan(**{**plan.__dict__, "target_db_path": str(source_db)})
    with pytest.raises(InboxTransferError):
        execute_inbox_transfer(same)


def test_execute_transfer_preserves_triage_state_and_audit(dataset_tmp):
    """Move/copy carry the source triage state; only an import audit is added."""

    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "review.jpg",
                "payload": b"review-bytes",
                "shapes": [
                    {
                        "shape_id": "triage-review-shape",
                        "label": "cat",
                        "points": [[1, 1], [4, 4]],
                    }
                ],
            },
            {
                "rel_path": "finalized.jpg",
                "payload": b"finalized-bytes",
                "shapes": [
                    {
                        "shape_id": "triage-finalized-shape",
                        "label": "cat",
                        "points": [[2, 2], [5, 5]],
                    }
                ],
            },
            {"rel_path": "plain.jpg", "payload": b"plain-bytes"},
        ],
    )
    target_db = _build_dataset(target, "Project")

    ids = _image_ids(source_db)
    database = DatasetDatabase.open(source_db)
    try:
        repository = DatasetRepository(database)
        triage.transition_images(
            repository, [ids["review.jpg"]], "submit", editor="alice"
        )
        triage.transition_images(
            repository, [ids["finalized.jpg"]], "submit", editor="alice"
        )
        triage.transition_images(
            repository, [ids["finalized.jpg"]], "approve", editor="alice"
        )
        source_audit = {
            rel_path: triage.audit_history(repository, image_id)
            for rel_path, image_id in ids.items()
        }
    finally:
        database.close()

    assert [row["to_state"] for row in source_audit["review.jpg"]] == [
        "labeling",
        "review",
    ]
    assert [
        row["to_state"] for row in source_audit["finalized.jpg"]
    ] == ["labeling", "review", "finalized"]
    assert source_audit["plain.jpg"] == []

    # Move review.jpg + plain.jpg; copy finalized.jpg.
    move_plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["review.jpg"], ids["plain.jpg"]],
    )
    move_report = execute_inbox_transfer(
        move_plan,
        operator_name="alice",
        platform_db_path=str(platform),
    )
    assert move_report.moved == 2
    assert move_report.failed == 0
    copy_plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["finalized.jpg"]],
        mode="copy",
    )
    copy_report = execute_inbox_transfer(
        copy_plan,
        operator_name="alice",
        platform_db_path=str(platform),
    )
    assert copy_report.copied == 1
    assert copy_report.failed == 0

    # --- target: states are preserved; one import audit row each -----------
    database = DatasetDatabase.open(target_db, read_only=True)
    try:
        repository = DatasetRepository(database)
        rows = {
            row["rel_path"]: row for row in repository.list_images()
        }
        assert {
            rel_path: row["state"] for rel_path, row in rows.items()
        } == {
            "review.jpg": "review",
            "plain.jpg": "unlabeled",
            "finalized.jpg": "finalized",
        }
        review_row = rows["review.jpg"]
        assert triage.get_state(repository, review_row["id"]) == "review"
        review_history = triage.audit_history(
            repository, review_row["id"]
        )
        assert len(review_history) == 1
        entry = review_history[0]
        assert entry["from_state"] == ""
        assert entry["to_state"] == "review"
        assert entry["editor"] == ""
        assert entry["reason"] == "inbox_transfer"
        assert entry["source"] == "import"
        assert entry["rel_path"] == "review.jpg"
        assert entry["created_at"].endswith("Z")

        finalized_row = rows["finalized.jpg"]
        finalized_history = triage.audit_history(
            repository, finalized_row["id"]
        )
        assert len(finalized_history) == 1
        assert finalized_history[0]["to_state"] == "finalized"
        assert finalized_history[0]["reason"] == "inbox_transfer"
        assert finalized_history[0]["source"] == "import"
        assert finalized_history[0]["from_state"] == ""
        assert finalized_history[0]["rel_path"] == "finalized.jpg"

        assert triage.audit_history(
            repository, rows["plain.jpg"]["id"]
        ) == []
        # The transferred content save must not emit a content_saved row: the
        # review/finalized state is preserved rather than reset to labeling.
        assert all(
            item["reason"] != "content_saved"
            for row in rows.values()
            for item in triage.audit_history(repository, row["id"])
        )
    finally:
        database.close()

    # --- source: moved rows are gone but their audit trail is preserved; the
    # copied image's state and audit are untouched ---------------------------
    database = DatasetDatabase.open(source_db, read_only=True)
    try:
        repository = DatasetRepository(database)
        assert {
            row["rel_path"] for row in repository.list_images()
        } == {"finalized.jpg"}
        # Moved image row is purged, yet the append-only trail remains.
        assert triage.audit_history(
            repository, ids["review.jpg"]
        ) == source_audit["review.jpg"]
        with pytest.raises(triage.TriageError):
            triage.get_state(repository, ids["review.jpg"])
        # Copied image keeps its state and audit unchanged.
        assert triage.get_state(
            repository, ids["finalized.jpg"]
        ) == "finalized"
        assert triage.audit_history(
            repository, ids["finalized.jpg"]
        ) == source_audit["finalized.jpg"]
    finally:
        database.close()


def test_failed_move_rollback_restores_triage_state_and_history(
    dataset_tmp, monkeypatch
):
    """A rolled-back move re-attaches the triage trail to the restored row."""

    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "a.jpg",
                "payload": b"a-bytes",
                "shapes": [
                    {
                        "shape_id": "rollback-a-shape",
                        "label": "cat",
                        "points": [[1, 1], [2, 2]],
                    }
                ],
            },
            {
                "rel_path": "b.jpg",
                "payload": b"b-bytes",
                "shapes": [
                    {
                        "shape_id": "rollback-b-shape",
                        "label": "cat",
                        "points": [[3, 3], [4, 4]],
                    }
                ],
            },
            {"rel_path": "c.jpg", "payload": b"c-bytes"},
        ],
    )
    target_db = _build_dataset(target, "Target")
    ids = _image_ids(source_db)
    database = DatasetDatabase.open(source_db)
    try:
        repository = DatasetRepository(database)
        triage.transition_images(
            repository, [ids["a.jpg"]], "submit", editor="alice"
        )
        assert triage.get_state(repository, ids["a.jpg"]) == "review"
        before_audit = triage.audit_history(repository, ids["a.jpg"])
    finally:
        database.close()
    assert [row["to_state"] for row in before_audit] == [
        "labeling",
        "review",
    ]

    original_delete = inbox_transfer._delete_source_file

    def flaky_delete(path):
        if Path(path).name == "a.jpg":
            raise OSError("a.jpg is locked")
        return original_delete(path)

    monkeypatch.setattr(
        inbox_transfer, "_delete_source_file", flaky_delete
    )
    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["a.jpg"], ids["b.jpg"]],
    )
    report = execute_inbox_transfer(
        plan, platform_db_path=str(platform)
    )
    assert [result.status for result in report.results] == [
        "error",
        "moved",
    ]
    assert report.failed == 1
    assert report.moved == 1
    assert report.ledger_count == 1

    database = DatasetDatabase.open(source_db, read_only=True)
    try:
        repository = DatasetRepository(database)
        rows = {
            row["rel_path"]: row for row in repository.list_images()
        }
        assert set(rows) == {"a.jpg", "c.jpg"}
        restored = rows["a.jpg"]
        # The restored row got a fresh image id; its state and history follow.
        assert restored["id"] != ids["a.jpg"]
        assert restored["state"] == "review"
        assert triage.get_state(repository, restored["id"]) == "review"
        restored_history = triage.audit_history(
            repository, restored["id"]
        )
        assert [row["to_state"] for row in restored_history] == [
            "labeling",
            "review",
        ]
        assert [row["editor"] for row in restored_history] == [
            "none",
            "alice",
        ]
        assert [row["reason"] for row in restored_history] == [
            "content_saved",
            "submit",
        ]
        # The originals stay untouched under the old image id (append-only).
        assert (
            triage.audit_history(repository, ids["a.jpg"])
            == before_audit
        )
        assert (
            repository.load_annotation(restored["id"]).shapes[0]["shape_id"]
            == "rollback-a-shape"
        )
    finally:
        database.close()


def test_copy_from_a_schema_v4_source_derives_content_state(dataset_tmp):
    """A read-only v4 inbox source stays v4; the copy derives labeling."""

    inbox = dataset_tmp / "inbox"
    target = dataset_tmp / "target"
    platform = dataset_tmp / "platform.db"
    source_db = _build_dataset(
        inbox,
        "收件箱",
        images=[
            {
                "rel_path": "legacy.jpg",
                "payload": b"legacy-bytes",
                "shapes": [
                    {
                        "shape_id": "legacy-shape",
                        "label": "cat",
                        "points": [[1, 1], [3, 3]],
                    }
                ],
            }
        ],
    )
    target_db = _build_dataset(target, "Target")
    database = DatasetDatabase.open(source_db)
    try:
        # Turn the source into a schema v4 shape (no state / audit table).
        database.execute("DROP TABLE image_state_audit")
        database.execute("ALTER TABLE image_file DROP COLUMN state")
        database.execute(
            "DELETE FROM schema_migration WHERE version = 5"
        )
        database.execute("PRAGMA user_version = 4")
    finally:
        database.close()
    ids = _image_ids(source_db)

    plan = plan_inbox_transfer(
        source_db_path=str(source_db),
        target_db_path=str(target_db),
        image_ids=[ids["legacy.jpg"]],
        mode="copy",
    )
    report = execute_inbox_transfer(
        plan, platform_db_path=str(platform)
    )
    assert report.copied == 1
    assert report.failed == 0

    database = DatasetDatabase.open(target_db, read_only=True)
    try:
        repository = DatasetRepository(database)
        row = repository.find_image("legacy.jpg")
        assert row["state"] == "labeling"
        history = triage.audit_history(repository, row["id"])
        assert len(history) == 1
        assert history[0]["to_state"] == "labeling"
        assert history[0]["reason"] == "inbox_transfer"
        assert history[0]["source"] == "import"
        assert history[0]["from_state"] == ""
    finally:
        database.close()

    # Copy mode opens the source read-only: it must stay v4 and unmodified.
    check = DatasetDatabase.open(source_db, read_only=True)
    try:
        assert check.query_one("PRAGMA user_version")["user_version"] == 4
        assert not check.has_column("image_file", "state")
    finally:
        check.close()
