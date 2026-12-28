"""Dataset merge tests (fork.53, T11/P1)."""

from __future__ import annotations

import hashlib
import os

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset import triage
from anylabeling.services.dataset.merge import (
    MergeOptions,
    create_target_dataset,
    merge_datasets,
    plan_merge,
)
from anylabeling.services.dataset.repository import DatasetRepository


def _write_image(root, rel_path, payload=None):
    if payload is None:
        payload = ("fake-image-bytes:" + rel_path).encode("utf-8")
    path = root / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _make_source(root, name, images):
    """Create a dataset and return ``(db_path, dataset_root)``."""

    db_path = os.path.join(str(root), "xanylabeling.db")
    database = DatasetDatabase.create(db_path, name=name)
    repository = DatasetRepository(database)
    for spec in images:
        _write_image(root, spec["rel_path"], spec.get("payload"))
        stat = os.stat(os.path.join(str(root), spec["rel_path"]))
        image_id = repository.add_image(
            spec["rel_path"],
            split=spec.get("split", "none"),
            size_bytes=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
        )
        if spec.get("shapes") or spec.get("tags"):
            repository.save_annotation(
                image_id,
                ImageAnnotation(
                    shapes=spec.get("shapes", []),
                    tags=spec.get("tags", []),
                ),
            )
    database.close()
    return db_path, str(root)


def _make_target(root, name, existing=()):
    db_path = os.path.join(str(root), "xanylabeling.db")
    database = DatasetDatabase.create(db_path, name=name)
    repository = DatasetRepository(database)
    for rel_path in existing:
        _write_image(root, rel_path)
        repository.add_image(
            rel_path,
            size_bytes=os.path.getsize(os.path.join(str(root), rel_path)),
        )
    database.close()
    return db_path, str(root)


def test_plan_and_merge_union_with_namespace_copy(tmp_path):
    source_root = tmp_path / "source"
    source_root.mkdir()
    source_db, source_path = _make_source(
        source_root,
        "Source",
        [
            {
                "rel_path": "images/train/a.jpg",
                "split": "train",
                "shapes": [
                    {"label": "cat", "points": [[0, 0], [4, 4]]}
                ],
                "tags": ["aaa"],
            },
            {"rel_path": "images/none/b.jpg", "split": "none"},
        ],
    )
    target_root = tmp_path / "target"
    target_root.mkdir()
    target_db, _target_path = _make_target(
        target_root, "Target", existing=("images/existing.jpg",)
    )

    plan = plan_merge([source_db], target_db)
    assert plan.new_images == 2
    assert plan.new_objects == 1
    assert plan.duplicate_images == 0
    assert plan.missing_images == 0
    assert [row.action for row in plan.categories] == ["created"]

    report = merge_datasets([source_db], target_db)
    assert report.imported_images == 2
    assert report.imported_objects == 1
    assert report.errors == []
    assert report.import_session_id is not None
    assert report.backup_path and os.path.isfile(report.backup_path)

    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        rows = repository.list_images()
        imported = [
            row
            for row in rows
            if row["rel_path"].startswith("imported/")
        ]
        assert len(imported) == 2
        assert {row["split"] for row in imported} == {"train", "none"}
        annotations = [
            repository.load_annotation(row["id"]) for row in imported
        ]
        labels = {
            shape["label"]
            for annotation in annotations
            for shape in annotation.shapes
        }
        assert labels == {"cat"}
        tags = {
            tag for annotation in annotations for tag in annotation.tags
        }
        assert tags == {"aaa"}
        session = database.query_one(
            "SELECT source_format, stats_json FROM import_session"
        )
        assert session["source_format"] == "dataset-merge"
        assert '"imported_images": 2' in session["stats_json"]
    finally:
        database.close()

    # The source dataset is untouched.
    source = DatasetDatabase.open(source_db, read_only=True)
    try:
        assert len(DatasetRepository(source).list_images()) == 2
    finally:
        source.close()


def test_merge_category_mapping_and_split_policy(tmp_path):
    source_root = tmp_path / "source"
    source_root.mkdir()
    source_db, _source_path = _make_source(
        source_root,
        "Source",
        [
            {
                "rel_path": "a.jpg",
                "split": "val",
                "shapes": [
                    {"label": "dog", "points": [[0, 0], [4, 4]]}
                ],
            }
        ],
    )
    target_root = tmp_path / "target"
    target_root.mkdir()
    target_db, _target_path = _make_target(target_root, "Target")

    options = MergeOptions(
        category_map={"dog": "animal"}, uniform_split="train"
    )
    report = merge_datasets([source_db], target_db, options)
    assert report.imported_images == 1
    assert report.imported_objects == 1

    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        names = [row["name"] for row in repository.list_categories()]
        assert names == ["animal"]
        [image] = repository.list_images()
        assert image["split"] == "train"
        [annotation] = [repository.load_annotation(image["id"])]
        assert [shape["label"] for shape in annotation.shapes] == ["animal"]
    finally:
        database.close()


def test_merge_skips_missing_source_files_and_reports_duplicates(tmp_path):
    source_root = tmp_path / "source"
    source_root.mkdir()
    source_db, _source_path = _make_source(
        source_root,
        "Source",
        [{"rel_path": "a.jpg"}, {"rel_path": "b.jpg"}],
    )
    os.unlink(source_root / "b.jpg")

    target_root = tmp_path / "target"
    target_root.mkdir()
    target_db, _target_path = _make_target(target_root, "Target")
    # Seed an image whose name/size/mtime matches the source one.
    source_stat = os.stat(source_root / "a.jpg")
    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        target_image = target_root / "a.jpg"
        target_image.write_bytes(b"fake-image-bytes:a.jpg")
        repository.add_image(
            "a.jpg",
            size_bytes=source_stat.st_size,
            mtime_ns=source_stat.st_mtime_ns,
        )
    finally:
        database.close()

    plan = plan_merge([source_db], target_db)
    assert plan.duplicate_images == 1
    assert plan.missing_images == 1
    assert any(issue.reason == "file not found" for issue in plan.issues)

    report = merge_datasets([source_db], target_db)
    assert report.imported_images == 1
    assert report.skipped_images == 1
    assert any("missing file" in error for error in report.errors)


def test_create_target_dataset_and_merge_into_it(tmp_path):
    source_root = tmp_path / "source"
    source_root.mkdir()
    source_db, _source_path = _make_source(
        source_root,
        "Source",
        [
            {
                "rel_path": "a.jpg",
                "shapes": [{"label": "cat", "points": [[0, 0], [4, 4]]}],
            }
        ],
    )
    parent = tmp_path / "new"
    parent.mkdir()
    new_db = create_target_dataset(str(parent), "Merged", task="detect")
    assert os.path.isfile(new_db)

    report = merge_datasets([source_db], new_db)
    assert report.imported_images == 1
    assert report.imported_objects == 1
    assert report.target_root == os.path.dirname(new_db)

    database = DatasetDatabase.open(new_db)
    try:
        repository = DatasetRepository(database)
        assert repository.dataset()["name"] == "Merged"
        assert repository.dataset()["task"] == "detect"
        assert len(repository.list_images()) == 1
    finally:
        database.close()


def test_merge_keeps_the_source_category_status(tmp_path):
    source_root = tmp_path / "source"
    source_root.mkdir()
    source_db, _source_path = _make_source(
        source_root,
        "Source",
        [
            {
                "rel_path": "a.jpg",
                "shapes": [
                    {"label": "cat", "points": [[0, 0], [4, 4]]},
                    {"label": "reserved_class", "points": [[1, 1], [5, 5]]},
                ],
            }
        ],
    )
    source = DatasetDatabase.open(source_db)
    try:
        repository = DatasetRepository(source)
        repository.set_category_status(["cat"], "disabled")
        repository.set_category_status(["reserved_class"], "reserved")
    finally:
        source.close()

    target_root = tmp_path / "target"
    target_root.mkdir()
    target_db, _target_path = _make_target(target_root, "Target")
    target = DatasetDatabase.open(target_db)
    try:
        # A category that already exists in the target keeps the target status.
        DatasetRepository(target).ensure_category("cat")
        DatasetRepository(target).set_category_status(["cat"], "enabled")
    finally:
        target.close()

    merge_datasets([source_db], target_db)

    database = DatasetDatabase.open(target_db)
    try:
        statuses = {
            row["name"]: row["status"]
            for row in DatasetRepository(database).list_categories()
        }
        assert statuses == {"cat": "enabled", "reserved_class": "reserved"}
    finally:
        database.close()


def test_merge_preserves_source_image_attribution(dataset_tmp):
    source_root = dataset_tmp / "source"
    source_root.mkdir()
    db_path = str(source_root / "xanylabeling.db")
    database = DatasetDatabase.create(db_path, name="SourceAttribution")
    repository = DatasetRepository(database)
    image_path = _write_image(source_root, "images/a.jpg")
    repository.add_image(
        "images/a.jpg",
        editor="source-operator",
        modified_at="2026-01-01T08:00:00+08:00",
        content_sha256=hashlib.sha256(
            image_path.read_bytes()
        ).hexdigest(),
    )
    database.close()

    target_root = dataset_tmp / "target"
    target_db, _target_path = _make_target(target_root, "Target")
    report = merge_datasets([db_path], target_db)
    assert report.errors == []
    database = DatasetDatabase.open(target_db)
    try:
        rows = DatasetRepository(database).list_images()
        assert len(rows) == 1
        assert rows[0]["rel_path"].startswith("imported/")
        assert rows[0]["editor"] == "source-operator"
        assert rows[0]["modified_at"] == "2026-01-01T08:00:00+08:00"
    finally:
        database.close()


def test_merge_preserves_source_triage_state_and_audit(tmp_path):
    source_root = tmp_path / "source"
    source_root.mkdir()
    source_db = str(source_root / "xanylabeling.db")
    database = DatasetDatabase.create(source_db, name="TriageSource")
    try:
        repository = DatasetRepository(database)

        def add(rel_path, label=None, shape_id=None):
            path = _write_image(source_root, rel_path)
            stat = os.stat(path)
            image_id = repository.add_image(
                rel_path,
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                content_sha256=hashlib.sha256(
                    path.read_bytes()
                ).hexdigest(),
            )
            if label:
                repository.save_annotation(
                    image_id,
                    ImageAnnotation(
                        shapes=[
                            {
                                "label": label,
                                "shape_type": "rectangle",
                                "points": [[0, 0], [4, 4]],
                                "shape_id": shape_id,
                            }
                        ]
                    ),
                )
            return image_id

        finalized = add("images/finalized.jpg", "cat", "s-finalized")
        triage.transition_images(repository, [finalized], "submit")
        triage.transition_images(repository, [finalized], "approve")
        review = add("images/review.jpg", "dog", "s-review")
        triage.transition_images(repository, [review], "submit")
        add("images/plain.jpg")
        rejected = add("images/rejected.jpg", "cat", "s-rejected")
        triage.transition_images(repository, [rejected], "submit")
        triage.transition_images(repository, [rejected], "reject")
        assert {
            row["rel_path"]: row["state"]
            for row in repository.list_images()
        } == {
            "images/finalized.jpg": "finalized",
            "images/review.jpg": "review",
            "images/plain.jpg": "unlabeled",
            "images/rejected.jpg": "rejected",
        }
    finally:
        database.close()

    target_root = tmp_path / "target"
    target_root.mkdir()
    target_db, _target_path = _make_target(target_root, "Target")
    report = merge_datasets([source_db], target_db)
    assert report.errors == []
    assert report.imported_images == 4
    assert report.imported_objects == 3

    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        rows = repository.list_images()
        by_name = {
            row["file_name"]: row
            for row in rows
            if row["rel_path"].startswith("imported/")
        }
        assert {
            name: row["state"] for name, row in by_name.items()
        } == {
            "finalized.jpg": "finalized",
            "review.jpg": "review",
            "plain.jpg": "unlabeled",
            "rejected.jpg": "rejected",
        }
        assert triage.get_state(
            repository, by_name["review.jpg"]["id"]
        ) == "review"

        # The new target image keeps exactly one initial audit row (reason
        # ``merge``); the raw merge insert does not emit content_saved rows.
        for name, expected in (
            ("finalized.jpg", "finalized"),
            ("review.jpg", "review"),
            ("rejected.jpg", "rejected"),
        ):
            row = by_name[name]
            history = triage.audit_history(repository, row["id"])
            assert len(history) == 1, name
            entry = history[0]
            assert entry["image_id"] == row["id"]
            assert entry["rel_path"] == row["rel_path"]
            assert entry["from_state"] == ""
            assert entry["to_state"] == expected
            assert entry["editor"] == ""
            assert entry["reason"] == "merge"
            assert entry["source"] == "import"
            assert entry["created_at"].endswith("Z")
        assert triage.audit_history(
            repository, by_name["plain.jpg"]["id"]
        ) == []
    finally:
        database.close()

    # The source dataset is untouched: states and audit rows are still there.
    source = DatasetDatabase.open(source_db, read_only=True)
    try:
        source_repo = DatasetRepository(source)
        assert {
            row["rel_path"]: row["state"]
            for row in source_repo.list_images()
        } == {
            "images/finalized.jpg": "finalized",
            "images/review.jpg": "review",
            "images/plain.jpg": "unlabeled",
            "images/rejected.jpg": "rejected",
        }
        source_review = source_repo.find_image("images/review.jpg")
        assert [
            entry["to_state"]
            for entry in triage.audit_history(
                source_repo, source_review["id"]
            )
        ] == ["labeling", "review"]
    finally:
        source.close()


def test_merge_from_a_schema_v4_source_derives_content_state(tmp_path):
    """Old read-only sources derive labeling/unlabeled from content."""

    source_root = tmp_path / "source"
    source_root.mkdir()
    source_db = str(source_root / "xanylabeling.db")
    database = DatasetDatabase.create(source_db, name="LegacySource")
    try:
        repository = DatasetRepository(database)
        image_path = _write_image(source_root, "images/a.jpg")
        image_id = repository.add_image(
            "images/a.jpg",
            size_bytes=os.path.getsize(image_path),
            content_sha256=hashlib.sha256(
                image_path.read_bytes()
            ).hexdigest(),
        )
        repository.save_annotation(
            image_id,
            ImageAnnotation(
                shapes=[
                    {
                        "label": "cat",
                        "shape_type": "rectangle",
                        "points": [[0, 0], [4, 4]],
                        "shape_id": "legacy-shape",
                    }
                ]
            ),
        )
        # Turn the source into a schema v4 shape (no state / audit table).
        database.execute("DROP TABLE image_state_audit")
        database.execute("ALTER TABLE image_file DROP COLUMN state")
        database.execute(
            "DELETE FROM schema_migration WHERE version = 5"
        )
        database.execute("PRAGMA user_version = 4")
    finally:
        database.close()

    target_root = tmp_path / "target"
    target_root.mkdir()
    target_db, _target_path = _make_target(target_root, "Target")
    report = merge_datasets([source_db], target_db)
    assert report.errors == []
    assert report.imported_images == 1

    database = DatasetDatabase.open(target_db)
    try:
        repository = DatasetRepository(database)
        [row] = repository.list_images()
        assert row["state"] == "labeling"
        history = triage.audit_history(repository, row["id"])
        assert len(history) == 1
        assert history[0]["to_state"] == "labeling"
        assert history[0]["reason"] == "merge"
        assert history[0]["source"] == "import"
    finally:
        database.close()
