"""Unit tests for Qt-free dataset maintenance service (T36)."""

from __future__ import annotations

from pathlib import Path

import pytest

from anylabeling.services.dataset import maintenance
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.errors import DatasetConflictError
from anylabeling.services.dataset.maintenance import (
    MaintenanceError,
    MaintenanceGuard,
    backup_dataset_db,
    delete_dataset,
    move_dataset_images,
    move_images_to_trash_fs,
    move_one_image_to_trash_fs,
    purge_trash_items,
    restore_trash_items,
)
from anylabeling.services.dataset.registry import (
    STATE_ACTIVE,
    STATE_DELETED,
    RegistryStore,
)
from anylabeling.services.dataset.repository import DatasetRepository


@pytest.fixture()
def dataset(tmp_path):
    root = tmp_path / "ds"
    (root / "images").mkdir(parents=True)
    db = DatasetDatabase.create(str(root / "xanylabeling.db"), name="Maint")
    repo = DatasetRepository(db)
    ids = {}
    for rel in ("images/a.png", "images/sub/b.png", "c.png"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"PNG-BYTES:" + rel.encode("ascii"))
        ids[rel] = repo.add_image(rel, split="train")
    yield db, repo, root, ids
    db.close()


def _auth_guard(**overrides) -> MaintenanceGuard:
    params = {
        "operator_id": 1,
        "operator_name": "tester",
        "require_login": True,
        "reauthenticated": True,
        "require_reauth": True,
    }
    params.update(overrides)
    return MaintenanceGuard(**params)


def _trash_pair(repo, root, ids):
    batch = move_images_to_trash_fs(
        repo,
        root,
        [str(root / "images/a.png"), str(root / "c.png")],
        guard=MaintenanceGuard(),
    )
    assert batch.moved_count == 2, [i.detail for i in batch.failed]
    return ids["images/a.png"], ids["c.png"]


def test_maintenance_module_has_no_qt_or_views_imports():
    import ast
    import pathlib

    path = pathlib.Path(maintenance.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert not name.startswith(("PyQt6", "PySide6", "anylabeling.views")), name


# -- 1. move to trash ---------------------------------------------------------


def test_move_images_to_trash_keeps_sidecar_json_and_dedups(dataset):
    _db, repo, root, ids = dataset
    sidecar = root / "images" / "a.json"
    sidecar.write_text('{"legacy": true}', encoding="utf-8")
    target_img = root / "images" / "a.png"

    batch = move_images_to_trash_fs(
        repo,
        root,
        [str(target_img), str(target_img)],
        guard=MaintenanceGuard(),
    )

    assert batch.moved_count == 1 and not batch.failed
    assert batch.moved_paths == [str(root / "images/a.png")]
    trashed = root / ".trash" / str(ids["images/a.png"]) / "a.png"
    assert trashed.is_file()
    assert not target_img.exists()
    assert sidecar.is_file()  # fork.118: source sidecar JSON untouched
    assert repo.find_image("images/a.png") is None
    assert repo.get_image(ids["images/a.png"], include_deleted=True) is not None


def test_move_images_to_trash_outside_paths_never_crash_batch(dataset, tmp_path):
    _db, repo, root, _ids = dataset
    outside = tmp_path / "elsewhere" / "outside.png"
    outside.parent.mkdir(parents=True)
    outside.write_bytes(b"outside")
    dotdot = str(root / ".." / "outside-dotdot.png")

    batch = move_images_to_trash_fs(
        repo,
        root,
        [
            dotdot,
            str(outside),
            str(root / "unregistered.png"),
            str(root / "images" / "missing.png"),
            str(root / "images" / "a.png"),
        ],
        guard=MaintenanceGuard(),
    )

    # dotdot resolves outside root -> outside_dataset; explicit outside -> outside_dataset
    assert batch.items[0].code == "outside_dataset"
    assert batch.items[1].code == "outside_dataset"
    # unregistered.png does not exist on disk but also not in DB -> not_in_dataset
    assert batch.items[2].code in ("not_in_dataset", "file_missing")
    # missing.png does not exist on disk -> not_in_dataset (not in DB)
    assert batch.items[3].code == "not_in_dataset"
    assert batch.items[4].ok is True
    assert batch.moved_count == 1
    assert outside.read_bytes() == b"outside"  # outside file untouched


def test_move_images_to_trash_db_failure_rolls_back_file_and_continues(
    dataset, monkeypatch
):
    _db, repo, root, _ids = dataset
    a_img = root / "images" / "a.png"
    original_bytes = a_img.read_bytes()
    real_delete = repo.delete_image
    calls = []

    def flaky_delete(image_id):
        calls.append(image_id)
        if len(calls) == 1:
            raise RuntimeError("simulated DB write failure")
        return real_delete(image_id)

    monkeypatch.setattr(repo, "delete_image", flaky_delete)
    batch = move_images_to_trash_fs(
        repo,
        root,
        [str(a_img), str(root / "c.png")],
        guard=MaintenanceGuard(),
    )

    assert batch.moved_count == 1 and len(batch.failed) == 1
    assert batch.failed[0].code == "move_failed"
    assert "simulated DB write failure" in batch.failed[0].detail
    # First image was moved then rolled back; DB row was not soft-deleted.
    assert a_img.read_bytes() == original_bytes
    assert repo.find_image("images/a.png") is not None
    # Second image still succeeded; trash only lists c.png and no orphan a.png copy.
    trash_rows = repo.list_trash()
    assert [r["rel_path"] for r in trash_rows] == ["c.png"]
    assert (root / ".trash" / str(trash_rows[0]["id"]) / "c.png").is_file()
    assert not list((root / ".trash").glob("*/a.png"))


def test_move_images_to_trash_mkdir_permission_failure_is_per_item(
    dataset, monkeypatch
):
    _db, repo, root, _ids = dataset
    real_mkdirs = maintenance._mkdirs_tracked
    state = {"failed_once": False}

    def failing_mkdir_once(directory):
        if not state["failed_once"]:
            state["failed_once"] = True
            raise PermissionError("simulated permission denied")
        return real_mkdirs(directory)

    monkeypatch.setattr(maintenance, "_mkdirs_tracked", failing_mkdir_once)
    batch = move_images_to_trash_fs(
        repo,
        root,
        [str(root / "images" / "a.png"), str(root / "c.png")],
        guard=MaintenanceGuard(),
    )

    assert batch.moved_count == 1 and len(batch.failed) == 1
    assert batch.failed[0].code == "move_failed"
    assert "simulated permission denied" in batch.failed[0].detail
    assert (root / "images" / "a.png").is_file()


def test_move_images_to_trash_read_only_guard_blocks_all_writes(dataset):
    _db, repo, root, _ids = dataset
    with pytest.raises(MaintenanceError) as excinfo:
        move_images_to_trash_fs(
            repo,
            root,
            [str(root / "images" / "a.png")],
            guard=MaintenanceGuard(read_only=True),
        )
    assert excinfo.value.code == "read_only"
    assert (root / "images" / "a.png").is_file()
    assert not (root / ".trash").exists()


def test_move_one_image_to_trash_fs_codes_and_guard(dataset):
    _db, repo, root, ids = dataset
    with pytest.raises(MaintenanceError) as excinfo:
        move_one_image_to_trash_fs(
            repo, root, ids["images/a.png"], guard=MaintenanceGuard(read_only=True)
        )
    assert excinfo.value.code == "read_only"

    item = move_one_image_to_trash_fs(
        repo, root, ids["images/a.png"], guard=MaintenanceGuard()
    )
    assert item.ok and item.code == "moved"
    missing = move_one_image_to_trash_fs(
        repo, root, ids["images/a.png"], guard=MaintenanceGuard()
    )
    assert not missing.ok and missing.code == "not_found"


# -- 2. restore / purge -------------------------------------------------------


def test_restore_trash_items_happy_path_and_conflict_codes(dataset):
    _db, repo, root, ids = dataset
    a_id, _c_id = _trash_pair(repo, root, ids)

    result = restore_trash_items(
        repo, root, [a_id, 999999], guard=_auth_guard()
    )
    assert len(result.succeeded) == 1 and len(result.failed) == 1
    assert result.failed[0].code == "row_missing"
    assert (root / "images" / "a.png").is_file()
    assert repo.find_image("images/a.png") is not None
    assert not (root / ".trash" / str(a_id)).exists()  # empty id dir removed

    # Trashing then restoring when target exists -> target_exists
    assert move_images_to_trash_fs(
        repo, root, [str(root / "images" / "a.png")], guard=MaintenanceGuard()
    ).moved_count == 1
    (root / "images" / "a.png").write_bytes(b"occupied")
    blocked = restore_trash_items(repo, root, [a_id], guard=_auth_guard())
    assert blocked.failed[0].code == "target_exists"

    # Delete trash file -> trash_file_missing code (use b.png, not yet touched)
    b_id = ids["images/sub/b.png"]
    assert move_images_to_trash_fs(
        repo, root, [str(root / "images/sub/b.png")], guard=MaintenanceGuard()
    ).moved_count == 1
    b_trash = root / ".trash" / str(b_id) / "b.png"
    b_trash.unlink()
    missing_trash = restore_trash_items(
        repo, root, [b_id], guard=_auth_guard()
    )
    assert missing_trash.failed[0].code == "trash_file_missing"


def test_restore_trash_items_db_failure_rolls_back_file_move(dataset, monkeypatch):
    _db, repo, root, ids = dataset
    a_id, _c_id = _trash_pair(repo, root, ids)

    def fail_restore(_image_id):
        raise DatasetConflictError("simulated restore conflict")

    monkeypatch.setattr(repo, "restore_image", fail_restore)
    result = restore_trash_items(repo, root, [a_id], guard=_auth_guard())

    assert len(result.failed) == 1
    assert result.failed[0].code == "restore_failed"
    # File moved back into trash, DB row still soft-deleted.
    assert (root / ".trash" / str(a_id) / "a.png").is_file()
    assert not (root / "images" / "a.png").exists()
    assert repo.get_image(a_id, include_deleted=True)["is_deleted"] == 1


def test_restore_and_purge_require_login_in_service_even_if_guard_default(
    dataset,
):
    _db, repo, root, ids = dataset
    a_id = ids["images/a.png"]
    # Unauthenticated guard (operator_id=None, require_login default False)
    anon_guard = MaintenanceGuard()
    with pytest.raises(MaintenanceError) as e1:
        restore_trash_items(repo, root, [a_id], guard=anon_guard)
    assert e1.value.code == "login_required"

    # Put row in trash then verify purge also requires login in service.
    assert move_images_to_trash_fs(
        repo, root, [str(root / "images" / "a.png")], guard=MaintenanceGuard()
    ).moved_count == 1
    with pytest.raises(MaintenanceError) as e2:
        purge_trash_items(repo, root, [a_id], guard=anon_guard)
    assert e2.value.code == "login_required"
    assert (root / ".trash" / str(a_id) / "a.png").is_file()


def test_purge_trash_items_db_failure_moves_staged_dir_back_and_continues(
    dataset, monkeypatch
):
    _db, repo, root, ids = dataset
    a_id, c_id = _trash_pair(repo, root, ids)
    a_trash_file = root / ".trash" / str(a_id) / "a.png"
    a_bytes = a_trash_file.read_bytes()

    real_purge = repo.purge_image

    def fail_first_purge(image_id):
        if image_id == a_id:
            return False  # DB reports rejection
        return real_purge(image_id)

    monkeypatch.setattr(repo, "purge_image", fail_first_purge)
    result = purge_trash_items(
        repo, root, [a_id, c_id], guard=_auth_guard()
    )

    assert len(result.failed) == 1 and result.failed[0].code == "purge_failed"
    assert len(result.succeeded) == 1 and result.succeeded[0].code == "purged"
    # a_id DB purge failed -> transaction/staging rolled back: file & row survive.
    assert a_trash_file.read_bytes() == a_bytes
    assert repo.get_image(a_id, include_deleted=True) is not None
    # c_id purged cleanly; no staging directories remain.
    assert repo.get_image(c_id, include_deleted=True) is None
    assert not (root / ".trash" / str(c_id)).exists()
    assert not list((root / ".trash").glob(".purge-staging-*"))


def test_purge_trash_items_read_only_and_backup_failure_leave_zero_writes(
    dataset, monkeypatch
):
    _db, repo, root, ids = dataset
    a_id, _c_id = _trash_pair(repo, root, ids)

    with pytest.raises(MaintenanceError) as ro:
        purge_trash_items(
            repo, root, [a_id], guard=_auth_guard(read_only=True)
        )
    assert ro.value.code == "read_only"

    def failing_backup(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(maintenance, "backup_dataset_db", failing_backup)
    with pytest.raises(MaintenanceError) as bf:
        purge_trash_items(
            repo, root, [a_id], guard=_auth_guard(), backup=True
        )
    assert bf.value.code == "backup_failed"
    # Both trash file and soft-deleted DB row intact after guard/backup failures.
    assert (root / ".trash" / str(a_id) / "a.png").is_file()
    assert repo.get_image(a_id, include_deleted=True) is not None


def test_purge_trash_items_with_backup_writes_restorable_sqlite_copy(
    dataset,
):
    _db, repo, root, ids = dataset
    a_id, _c_id = _trash_pair(repo, root, ids)
    result = purge_trash_items(
        repo, root, [a_id], guard=_auth_guard(), backup=True
    )
    assert result.failed == [] and result.backup_path
    backup_file = Path(result.backup_path)
    assert backup_file.is_file() and backup_file.stat().st_size > 0
    backup_db = DatasetDatabase.open(str(backup_file))
    try:
        rows = backup_db.query("SELECT id FROM image_file")
        assert any(int(r["id"]) == a_id for r in rows)
    finally:
        backup_db.close()


# -- 3. move between folders --------------------------------------------------


def test_move_dataset_images_updates_db_moves_sidecar_and_rolls_back(
    dataset, monkeypatch
):
    _db, repo, root, _ids = dataset
    a_img = root / "images" / "a.png"
    sidecar = root / "images" / "a.json"
    sidecar.write_text('{"legacy": 1}', encoding="utf-8")
    dest = root / "images" / "moved"
    dest.mkdir()

    ok_batch = move_dataset_images(
        repo,
        root,
        [(str(a_img), True)],
        destination=str(dest),
        guard=MaintenanceGuard(),
    )
    assert ok_batch.moved_count == 1
    new_img = dest / "a.png"
    assert new_img.is_file() and (dest / "a.json").is_file()
    assert not sidecar.exists()
    assert repo.find_image("images/moved/a.png") is not None
    assert repo.find_image("images/a.png") is None

    # Target already exists -> no overwrite, failure code target_exists.
    occupied_dir = root / "images" / "occupied"
    occupied_dir.mkdir()
    (occupied_dir / "b.png").write_bytes(b"KEEP")
    occupied_batch = move_dataset_images(
        repo,
        root,
        [(str(root / "images" / "sub" / "b.png"), True)],
        destination=str(occupied_dir),
        guard=MaintenanceGuard(),
    )
    assert occupied_batch.failed[0].code == "target_exists"
    assert (occupied_dir / "b.png").read_bytes() == b"KEEP"

    # Move inside dataset but DB update raises -> both image and sidecar roll back.
    def boom_move(*_args, **_kwargs):
        raise RuntimeError("db move conflict")

    monkeypatch.setattr(repo, "move_image", boom_move)
    dest2 = root / "images" / "dest2"
    dest2.mkdir()
    rb_batch = move_dataset_images(
        repo,
        root,
        [(str(new_img), True)],
        destination=str(dest2),
        guard=MaintenanceGuard(),
    )
    assert rb_batch.failed[0].code == "move_failed"
    assert new_img.is_file() and (dest / "a.json").is_file()
    assert not (dest2 / "a.png").exists() and not (dest2 / "a.json").exists()
    assert repo.find_image("images/moved/a.png") is not None


# -- 4. dataset deletion ------------------------------------------------------


class _FakeRegistry:
    def __init__(self, raise_error=None):
        self.raise_error = raise_error
        self.calls = []

    def mark_deleted(self, uuid_value, **kwargs):
        self.calls.append((uuid_value, kwargs))
        if self.raise_error is not None:
            raise self.raise_error


def _closed_dataset_dir(tmp_path, name="ds-del"):
    root = tmp_path / name
    (root / "sub").mkdir(parents=True)
    db = DatasetDatabase.create(str(root / "xanylabeling.db"), name=name)
    repo = DatasetRepository(db)
    image_id = repo.add_image("sub/x.png", split="train")
    (root / "sub" / "x.png").write_bytes(b"image-content")
    assert image_id is not None
    db.close()
    return root, root / "xanylabeling.db"


def test_delete_dataset_database_only_survives_and_audits_registry(tmp_path):
    root, db_file = _closed_dataset_dir(tmp_path)
    store = RegistryStore(str(tmp_path / "platform.db"))
    entry = store.add_from_folder(str(root))

    backup_path = delete_dataset(
        db_file,
        root,
        store,
        entry.uuid,
        "database",
        operator_id=7,
        operator_name="tester",
        guard=_auth_guard(),
    )

    assert not db_file.exists()  # DB removed
    assert root.exists() and (root / "sub" / "x.png").is_file()  # images kept
    assert (Path(backup_path)).is_file()  # backup inside surviving .backup
    updated = store.get(entry.uuid)
    assert updated.state == STATE_DELETED
    assert updated.backup_path == backup_path
    assert updated.delete_mode == "database"
    events = store.events(entry.uuid)
    assert any(e["action"] == "delete" for e in events)
    assert not list(root.glob(".db-deleting-*"))


def test_delete_dataset_with_images_keeps_backup_outside_deleted_root(tmp_path):
    root, db_file = _closed_dataset_dir(tmp_path)
    registry = _FakeRegistry()
    guard_arg = _auth_guard()

    backup_path = delete_dataset(
        db_file,
        root,
        registry,
        "uuid-test",
        "database_and_images",
        operator_id=1,
        operator_name="tester",
        guard=guard_arg,
    )

    assert not root.exists()  # root and images deleted
    backup_file = Path(backup_path)
    assert backup_file.is_file()
    assert backup_file.parent.parent == tmp_path  # sibling dir, not inside root
    # Backup is a valid SQLite copy of the pre-delete database.
    from pathlib import Path as _Path

    bdb = DatasetDatabase.open(str(_Path(backup_path)))
    try:
        assert bdb.query_one("SELECT name FROM dataset")["name"] == "ds-del"
    finally:
        bdb.close()
    assert registry.calls == [
        (
            "uuid-test",
            {
                "operator_id": 1,
                "delete_mode": "database_and_images",
                "backup_path": backup_path,
            },
        )
    ]
    assert not list(tmp_path.glob(".ds-del.deleting-*"))


def test_delete_dataset_backup_failure_aborts_all_deletion(tmp_path, monkeypatch):
    root, db_file = _closed_dataset_dir(tmp_path)
    registry = _FakeRegistry()

    def bad_backup(*_args, **_kwargs):
        raise OSError("backup disk full")

    monkeypatch.setattr(maintenance, "backup_dataset_db", bad_backup)
    with pytest.raises(MaintenanceError) as exc:
        delete_dataset(
            db_file,
            root,
            registry,
            "u",
            "database_and_images",
            operator_id=1,
            guard=_auth_guard(),
        )
    assert exc.value.code == "backup_failed"
    assert db_file.is_file() and (root / "sub" / "x.png").is_file()
    assert registry.calls == []


@pytest.mark.parametrize("mode", ["database", "database_and_images"])
def test_delete_dataset_registry_failure_rolls_back_staging(tmp_path, mode):
    root, db_file = _closed_dataset_dir(tmp_path)
    registry = _FakeRegistry(raise_error=RuntimeError("platform.db locked"))

    with pytest.raises(MaintenanceError) as exc:
        delete_dataset(
            db_file,
            root,
            registry,
            "u",
            mode,
            operator_id=1,
            guard=_auth_guard(),
        )
    assert exc.value.code == "delete_failed"
    assert exc.value.backup_path and Path(exc.value.backup_path).is_file()
    # Everything restored: DB and images exist, and DB still opens cleanly.
    assert root.is_dir() and db_file.is_file()
    assert (root / "sub" / "x.png").read_bytes() == b"image-content"
    check_db = DatasetDatabase.open(str(db_file), read_only=True)
    try:
        assert check_db.query_one("SELECT COUNT(*) AS n FROM image_file")["n"] == 1
    finally:
        check_db.close()
    assert not list(tmp_path.glob("*deleting-*"))


@pytest.mark.parametrize(
    ("override", "expected_code"),
    [
        ({"read_only": True}, "read_only"),
        ({"operator_id": None}, "login_required"),
        ({"reauthenticated": False}, "reauth_required"),
        ({"open_dataset_roots": None}, "dataset_open"),
    ],
)
def test_delete_dataset_guards_cannot_be_bypassed(
    tmp_path, override, expected_code
):
    root, db_file = _closed_dataset_dir(tmp_path)
    registry = _FakeRegistry()
    overrides = dict(override)
    if "open_dataset_roots" in overrides and overrides["open_dataset_roots"] is None:
        overrides["open_dataset_roots"] = (str(root),)
    g = _auth_guard(**overrides)
    with pytest.raises(MaintenanceError) as exc:
        delete_dataset(
            db_file,
            root,
            registry,
            "u",
            "database_and_images",
            operator_id=g.operator_id,
            guard=g,
        )
    assert exc.value.code == expected_code
    assert db_file.is_file() and (root / "sub" / "x.png").is_file()
    assert registry.calls == []
