"""Image-only import into an existing dataset (fork.100)."""

from __future__ import annotations

from PIL import Image

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.duplicates import (
    ACTION_KEEP_ONE,
    actions_from_choices,
    sha256_file,
)
from anylabeling.services.dataset.image_import import (
    IMAGE_IMPORT_SOURCE_FORMAT,
    ImageImportError,
    ImageImportOptions,
    apply_image_import_conflicts,
    import_image_plan,
    plan_image_import,
)
from anylabeling.services.dataset.repository import DatasetRepository


def _write_image(path, color=(200, 30, 30), size=(6, 4)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def _target(root, existing=()):
    root.mkdir(parents=True, exist_ok=True)
    db_path = root / "xanylabeling.db"
    database = DatasetDatabase.create(db_path, name="Target")
    repository = DatasetRepository(database)
    for rel_path in existing:
        path = _write_image(root / rel_path)
        stat = path.stat()
        repository.add_image(
            rel_path,
            width=6,
            height=4,
            size_bytes=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            content_sha256=sha256_file(path),
        )
    database.close()
    return db_path


def test_copy_folder_preserves_structure_in_namespace(dataset_tmp):
    target_root = dataset_tmp / "target"
    target_db = _target(target_root, ["existing/old.png"])
    source = dataset_tmp / "source"
    first = _write_image(source / "sub" / "first.png")
    second = _write_image(source / "second.png")
    sidecar = source / "second.json"
    sidecar.write_text("{}", encoding="utf-8")

    plan = plan_image_import(
        target_db,
        [source],
        options=ImageImportOptions(),
    )
    assert plan.source_is_dataset is False
    assert plan.image_count == 2
    assert plan.copy_count == 2
    assert plan.register_count == 0
    assert plan.namespace.startswith("imported/source-")
    assert {item.rel_path for item in plan.items} == {
        "sub/first.png",
        "second.png",
    }

    report = import_image_plan(plan)
    assert report.errors == []
    assert report.copied == 2
    assert report.registered == 0
    assert report.import_session_id is not None
    assert report.backup_path
    assert (target_root / ".backup").is_dir()
    assert {
        (target_root / rel_path).read_bytes()
        for rel_path in report.imported_rel_paths
    } == {first.read_bytes(), second.read_bytes()}
    assert (target_root / plan.namespace / "sub" / "first.png").is_file()
    assert (target_root / plan.namespace / "second.png").is_file()
    assert first.is_file() and second.is_file()
    assert sidecar.read_text(encoding="utf-8") == "{}"
    assert not (target_root / plan.namespace / "second.json").exists()
    assert not (
        target_root / plan.namespace / "xanylabeling.db"
    ).exists()

    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        rows = repository.list_images()
        imported = [
            row
            for row in rows
            if row["rel_path"].startswith(plan.namespace + "/")
        ]
        assert len(imported) == 2
        for row in imported:
            assert row["split"] == "none"
            assert row["editor"] == ""
            assert row["modified_at"] == ""
            assert row["content_sha256"]
            assert row["import_session_id"] == report.import_session_id
            annotation = repository.load_annotation(row["id"])
            assert annotation.shapes == []
            assert annotation.tags == []
        session = database.query_one(
            "SELECT source_format, options_json FROM import_session "
            "WHERE id = ?",
            (report.import_session_id,),
        )
        assert session["source_format"] == IMAGE_IMPORT_SOURCE_FORMAT
        assert plan.namespace in session["options_json"]
    finally:
        database.close()


def test_source_dataset_imports_only_active_images(dataset_tmp):
    source_root = dataset_tmp / "source-dataset"
    source_root.mkdir()
    source_db = source_root / "xanylabeling.db"
    database = DatasetDatabase.create(source_db, name="Source")
    repository = DatasetRepository(database)
    active = _write_image(source_root / "images" / "active.png")
    deleted = _write_image(source_root / "images" / "deleted.png")
    extra = _write_image(source_root / "images" / "unregistered.png")
    active_id = repository.add_image(
        "images/active.png",
        content_sha256=sha256_file(active),
    )
    deleted_id = repository.add_image(
        "images/deleted.png",
        content_sha256=sha256_file(deleted),
    )
    repository.save_annotation(
        active_id,
        ImageAnnotation(
            shapes=[{"label": "bolt", "points": [[0, 0], [2, 2]]}],
            tags=["defect"],
            split="train",
            editor="source-user",
            modified_at="2026-01-01T00:00:00+08:00",
        ),
    )
    database.execute(
        "UPDATE image_file SET is_deleted = 1, deleted_at = "
        "'2026-01-01T00:00:00.000Z' WHERE id = ?",
        (deleted_id,),
    )
    database.close()

    target_root = dataset_tmp / "target"
    target_db = _target(target_root)
    plan = plan_image_import(
        target_db,
        [source_root],
        options=ImageImportOptions(),
    )
    assert plan.source_is_dataset is True
    assert plan.source_dataset_root == str(source_root.resolve())
    assert plan.image_count == 1
    assert plan.items[0].rel_path == "images/active.png"
    assert plan.copy_count == 1
    assert "images/unregistered.png" not in {
        item.rel_path for item in plan.items
    }

    report = import_image_plan(plan)
    assert report.errors == []
    assert report.copied == 1
    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        rows = repository.list_images()
        imported = [
            row
            for row in rows
            if row["rel_path"].startswith(plan.namespace + "/")
        ]
        assert len(imported) == 1
        row = imported[0]
        assert row["rel_path"] == (
            plan.namespace + "/images/active.png"
        )
        annotation = repository.load_annotation(row["id"])
        assert annotation.shapes == []
        assert annotation.tags == []
        assert annotation.split == "none"
        assert annotation.editor == ""
        assert annotation.modified_at == ""
        assert row["source_label_path"] is None
    finally:
        database.close()
    source_files = {
        path.relative_to(source_root).as_posix()
        for path in source_root.rglob("*")
        if path.is_file() and path.suffix.lower() == ".png"
    }
    assert source_files == {
        "images/active.png",
        "images/deleted.png",
        "images/unregistered.png",
    }
    assert extra.is_file()
    assert not (
        target_root / plan.namespace / "images" / "unregistered.png"
    ).exists()


def test_source_inside_dataset_root_registers_without_copy(dataset_tmp):
    target_root = dataset_tmp / "target"
    target_db = _target(target_root, ["incoming/old.png"])
    source = target_root / "incoming"
    old = _write_image(source / "old.png")
    new = _write_image(source / "sub" / "new.png")

    plan = plan_image_import(
        target_db,
        [source],
        options=ImageImportOptions(),
    )
    assert plan.image_count == 1
    assert plan.copy_count == 0
    assert plan.register_count == 1
    assert plan.skipped_existing == 1
    item = plan.items[0]
    assert item.copy is False
    assert item.dest_rel_path == "incoming/sub/new.png"

    report = import_image_plan(plan)
    assert report.errors == []
    assert report.copied == 0
    assert report.registered == 1
    assert not (target_root / "imported").exists()
    assert old.is_file() and new.is_file()
    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        rows = repository.list_images()
        new_rows = [
            row
            for row in rows
            if row["rel_path"] == "incoming/sub/new.png"
        ]
        assert len(new_rows) == 1
        assert new_rows[0]["split"] == "none"
        assert len(rows) == 2
    finally:
        database.close()


def test_source_root_equal_or_containing_target_is_rejected(dataset_tmp):
    target_root = dataset_tmp / "nested" / "target"
    target_db = _target(target_root)
    for source in (target_root, dataset_tmp / "nested", dataset_tmp):
        try:
            plan_image_import(
                target_db,
                [source],
                options=ImageImportOptions(),
            )
        except ImageImportError:
            pass
        else:  # pragma: no cover - failure message below
            raise AssertionError(f"source should be rejected: {source}")


def test_duplicate_groups_and_keep_one_actions(dataset_tmp):
    target_root = dataset_tmp / "target"
    target_db = _target(target_root, ["existing.png"])
    source = dataset_tmp / "source"
    source.mkdir()
    existing_content = (target_root / "existing.png").read_bytes()
    (source / "dup-existing.png").write_bytes(existing_content)
    (source / "batch-a.png").write_bytes(b"same-new-bytes")
    (source / "batch-b.png").write_bytes(b"same-new-bytes")

    plan = plan_image_import(
        target_db,
        [source],
        options=ImageImportOptions(),
    )
    assert len(plan.duplicate_groups) == 2
    choices = {
        group.sha256: ACTION_KEEP_ONE for group in plan.duplicate_groups
    }
    options = ImageImportOptions(
        duplicate_actions=actions_from_choices(
            plan.duplicate_groups, choices
        )
    )
    report = import_image_plan(plan, options=options)
    assert report.errors == []
    assert report.copied == 1
    assert report.skipped_duplicates == 2
    assert len(report.imported_rel_paths) == 1
    database = DatasetDatabase.open(target_db)
    try:
        rows = DatasetRepository(database).list_images()
        assert len(rows) == 2
        assert any(
            row["rel_path"].endswith("/batch-a.png") for row in rows
        )
    finally:
        database.close()


def test_same_name_files_from_different_folders_ask_and_rename(
    dataset_tmp,
):
    target_root = dataset_tmp / "target"
    target_db = _target(target_root)
    source_a = _write_image(dataset_tmp / "a" / "same.png", (1, 2, 3))
    source_b = _write_image(dataset_tmp / "b" / "same.png", (4, 5, 6))

    plan = plan_image_import(
        target_db,
        [source_a, source_b],
        options=ImageImportOptions(),
    )
    assert plan.image_count == 2
    assert len(plan.conflicts) == 1
    conflict = plan.conflicts[0]
    assert conflict.rel_path == "same.png"
    assert conflict.renamed_dest_rel_path.endswith("/same (1).png")

    plan = apply_image_import_conflicts(
        plan, {conflict.key: "rename"}
    )
    assert len(plan.items) == 2
    assert len({item.dest_rel_path for item in plan.items}) == 2
    report = import_image_plan(plan)
    assert report.errors == []
    assert report.copied == 2
    assert len(report.imported_rel_paths) == 2

    database = DatasetDatabase.open(target_db)
    try:
        rows = DatasetRepository(database).list_images()
        assert len(rows) == 2
    finally:
        database.close()

    plan = plan_image_import(
        target_db,
        [source_a, source_b],
        options=ImageImportOptions(),
    )
    assert len(plan.conflicts) == 1
    plan = apply_image_import_conflicts(
        plan, {plan.conflicts[0].key: "skip"}
    )
    report = import_image_plan(plan)
    assert report.copied == 1
