"""Tests for batch image-tag writes (file-list context menu, fork.32).

T29 Batch 3a removed the JSON sidecar write path from
``utils.batch_tags``: tags are stored in ``image_tag`` through the dataset
repository and the image row is stamped with the operator.  The six former
"JSON mode" cases now run against a real temporary dataset database and
assert that no ``<image>.json`` sidecar is created or rewritten.
"""

import json

from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.utils.batch_tags import (
    MODE_ADD,
    MODE_DELETE_ALL,
    MODE_REPLACE,
    apply_image_tags,
    merge_image_tags,
)

AUTHOR = "alice"
STAMP = "2026-11-23T10:00:00+08:00"
SEED_EDITOR = "seed-operator"
SEED_STAMP = "2026-01-02T03:04:05+08:00"


def _image(directory, name="a.png"):
    path = directory / name
    path.write_bytes(b"not-a-real-image")
    return path


def _shape(label, shape_id):
    return {
        "label": label,
        "score": None,
        "points": [[0.0, 0.0], [4.0, 0.0], [4.0, 4.0], [0.0, 4.0]],
        "group_id": None,
        "difficult": False,
        "shape_type": "rectangle",
        "flags": {},
        "attributes": {},
        "kie_linking": [],
        "shape_id": shape_id,
        "review_status": "pending",
    }


def _make_repository(root):
    database = DatasetDatabase.create(root / "xanylabeling.db", name="tags")
    return database, DatasetRepository(database)


def _register(
    repository,
    image,
    *,
    tags=(),
    shapes=(),
    editor=None,
    modified_at=None,
):
    """Register ``image`` in the dataset and store its initial annotation."""
    image_id = repository.add_image(image.name)
    repository.save_annotation(
        image_id,
        ImageAnnotation(shapes=list(shapes), tags=list(tags)),
        editor=editor,
        modified_at=modified_at,
    )
    return image_id


def _image_row(database, image_id):
    return database.query_one(
        "SELECT editor, modified_at FROM image_file WHERE id = ?",
        (image_id,),
    )


def _sidecar(image):
    return image.with_suffix(".json")


# -- merge rule ----------------------------------------------------------
def test_merge_adds_only_missing_tags_and_keeps_order():
    assert merge_image_tags(["a", "b"], ["b", "c"]) == [
        "a",
        "b",
        "c",
    ]
    assert merge_image_tags(["a"], ["a"]) == ["a"]


def test_merge_replaces_specific_tags_only_when_present():
    assert merge_image_tags(
        ["a", "b"], ["c"], MODE_REPLACE, ["b"]
    ) == ["a", "c"]
    assert merge_image_tags(
        ["a", "b"], [], MODE_REPLACE, ["a"]
    ) == ["b"]
    # Images without the old tag are not turned into "add" targets.
    assert merge_image_tags(
        ["a"], ["c"], MODE_REPLACE, ["b"]
    ) == ["a"]
    assert merge_image_tags(
        ["a", "c"], ["c"], MODE_REPLACE, ["a"]
    ) == ["c"]
    # Replacing a tag with itself must not reorder or rewrite the image.
    assert merge_image_tags(
        ["a", "b"], ["a"], MODE_REPLACE, ["a"]
    ) == ["a", "b"]


def test_merge_delete_all():
    assert merge_image_tags(["a", "b"], [], MODE_DELETE_ALL) == []
    assert merge_image_tags([], [], MODE_DELETE_ALL) == []


# -- database write path (migrated from JSON mode) -----------------------
def test_add_mode_merges_and_stamps_attribution(dataset_tmp):
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        image_id = _register(
            repository,
            image,
            tags=["old"],
            shapes=[_shape("car", "s1")],
        )

        result = apply_image_tags(
            [image],
            ["new", "old"],
            mode=MODE_ADD,
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == [str(image)]
        assert result.unchanged == []
        assert result.failed == []
        assert result.tags_by_path[str(image)] == ["old", "new"]

        annotation = repository.load_annotation(image_id)
        assert annotation.tags == ["old", "new"]
        # Shapes are untouched by a tag-only batch operation.
        assert [shape["label"] for shape in annotation.shapes] == ["car"]
        row = _image_row(database, image_id)
        assert row["editor"] == AUTHOR
        assert row["modified_at"] == STAMP
        assert not _sidecar(image).exists()
    finally:
        database.close()


def test_replace_mode_swaps_one_tag_and_keeps_others(dataset_tmp):
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        image_id = _register(repository, image, tags=["keep", "old"])

        result = apply_image_tags(
            [image],
            ["new"],
            mode=MODE_REPLACE,
            old_tags=["old"],
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == [str(image)]
        assert result.tags_by_path[str(image)] == ["keep", "new"]
        assert repository.load_annotation(image_id).tags == ["keep", "new"]
        row = _image_row(database, image_id)
        assert row["editor"] == AUTHOR
        assert row["modified_at"] == STAMP
        assert not _sidecar(image).exists()
    finally:
        database.close()


def test_replace_mode_skips_images_without_the_old_tag(dataset_tmp):
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        image_id = _register(
            repository,
            image,
            tags=["keep"],
            editor=SEED_EDITOR,
            modified_at=SEED_STAMP,
        )
        sidecar = _sidecar(image)
        sidecar.write_text('{"shapes": [], "tags": ["keep"]}', encoding="utf-8")
        sidecar_before = sidecar.read_bytes()

        result = apply_image_tags(
            [image],
            ["new"],
            mode=MODE_REPLACE,
            old_tags=["missing"],
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == []
        assert result.unchanged == [str(image)]
        assert result.tags_by_path[str(image)] == ["keep"]
        assert repository.load_annotation(image_id).tags == ["keep"]
        # A skipped image is not re-stamped either.
        row = _image_row(database, image_id)
        assert row["editor"] == SEED_EDITOR
        assert row["modified_at"] == SEED_STAMP
        assert sidecar.read_bytes() == sidecar_before
    finally:
        database.close()


def test_delete_all_mode_clears_tags(dataset_tmp):
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        image_id = _register(repository, image, tags=["a", "b"])

        result = apply_image_tags(
            [image],
            [],
            mode=MODE_DELETE_ALL,
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == [str(image)]
        assert result.tags_by_path[str(image)] == []
        assert repository.load_annotation(image_id).tags == []
        row = _image_row(database, image_id)
        assert row["editor"] == AUTHOR
        assert row["modified_at"] == STAMP
        assert not _sidecar(image).exists()
    finally:
        database.close()


def test_unchanged_image_is_not_rewritten(dataset_tmp):
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        image_id = _register(
            repository,
            image,
            tags=["a"],
            editor=SEED_EDITOR,
            modified_at=SEED_STAMP,
        )
        before = repository.load_annotation(image_id)

        result = apply_image_tags(
            [image],
            ["a"],
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == []
        assert result.unchanged == [str(image)]
        assert result.tags_by_path[str(image)] == ["a"]
        annotation = repository.load_annotation(image_id)
        assert annotation.tags == ["a"]
        # The row keeps its previous attribution: no write happened.
        row = _image_row(database, image_id)
        assert row["editor"] == SEED_EDITOR
        assert row["modified_at"] == SEED_STAMP
        assert annotation.modified_at == before.modified_at
        assert not _sidecar(image).exists()
    finally:
        database.close()


def test_missing_label_sidecar_is_not_created(dataset_tmp):
    """A registered image without any annotation can be tagged in the DB."""
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        image_id = repository.add_image(image.name)

        result = apply_image_tags(
            [image],
            ["defect"],
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == [str(image)]
        annotation = repository.load_annotation(image_id)
        assert annotation.tags == ["defect"]
        assert annotation.shapes == []
        row = _image_row(database, image_id)
        assert row["editor"] == AUTHOR
        assert row["modified_at"] == STAMP
        # The old JSON mode created a minimal label file; the DB mode must not.
        assert not _sidecar(image).exists()
    finally:
        database.close()


def test_malformed_legacy_sidecar_is_ignored_and_not_overwritten(dataset_tmp):
    """A stale malformed sidecar is neither read nor rewritten in DB mode."""
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        image_id = _register(repository, image, tags=["old"])
        sidecar = _sidecar(image)
        sidecar.write_text("{not json", encoding="utf-8")
        before = sidecar.read_bytes()

        result = apply_image_tags(
            [image],
            ["defect"],
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == [str(image)]
        assert result.failed == []
        assert repository.load_annotation(image_id).tags == ["old", "defect"]
        row = _image_row(database, image_id)
        assert row["editor"] == AUTHOR
        assert row["modified_at"] == STAMP
        assert sidecar.read_bytes() == before
    finally:
        database.close()


def test_without_repository_reports_failed_and_never_writes_json(dataset_tmp):
    """T29 Batch 3a: without a dataset database every path fails, no JSON."""
    image = _image(dataset_tmp)
    sidecar = _sidecar(image)
    sidecar.write_text(
        json.dumps({"shapes": [{"label": "car"}], "tags": ["old"]}),
        encoding="utf-8",
    )
    before = sidecar.read_bytes()

    result = apply_image_tags(
        [image],
        ["defect"],
        author=AUTHOR,
        modified_at=STAMP,
    )

    assert result.updated == []
    assert result.unchanged == []
    assert result.failed == [str(image)]
    assert result.tags_by_path == {}
    assert sidecar.read_bytes() == before
    assert sorted(dataset_tmp.rglob("*.json")) == [sidecar]


# -- database mode (existing coverage) -----------------------------------
def test_database_mode_merges_and_stamps(dataset_tmp):
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        image_id = repository.add_image(image.name)
        repository.save_annotation(
            image_id,
            ImageAnnotation(
                shapes=[
                    {
                        "label": "car",
                        "shape_id": "s1",
                        "shape_type": "rectangle",
                        "points": [[0, 0], [4, 0], [4, 4], [0, 4]],
                    }
                ],
                tags=["old"],
            ),
        )

        result = apply_image_tags(
            [image],
            ["new"],
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )

        assert result.updated == [str(image)]
        assert repository.load_annotation(image_id).tags == ["old", "new"]
        row = database.query_one(
            "SELECT editor, modified_at FROM image_file WHERE id = ?",
            (image_id,),
        )
        assert row["editor"] == AUTHOR
        assert row["modified_at"] == STAMP
        assert not image.with_suffix(".json").exists()

        # Re-applying the same tags is a no-op.
        again = apply_image_tags(
            [image],
            ["new"],
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )
        assert again.updated == []
        assert again.unchanged == [str(image)]
    finally:
        database.close()


def test_database_mode_unknown_image_is_reported(dataset_tmp):
    database, repository = _make_repository(dataset_tmp)
    try:
        image = _image(dataset_tmp)
        result = apply_image_tags(
            [image],
            ["defect"],
            repository=repository,
            dataset_root=str(dataset_tmp),
            author=AUTHOR,
            modified_at=STAMP,
        )
        assert result.failed == [str(image)]
        assert result.updated == []
        assert not image.with_suffix(".json").exists()
    finally:
        database.close()
