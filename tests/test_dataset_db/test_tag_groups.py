"""Unit tests for single-select tag groups (schema v7, ``tag_groups.py``)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from anylabeling.services.dataset import tag_groups as tg
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.views.labeling.utils.batch_tags import (
    MODE_ADD,
    MODE_REPLACE,
    apply_image_tags,
    merge_image_tags,
)


@pytest.fixture
def repo(dataset_tmp):
    db = DatasetDatabase.create(dataset_tmp / "xanylabeling.db", name="tags")
    repository = DatasetRepository(db)
    for name in ("a.png", "b.png", "c.png"):
        image_id = repository.add_image(name, width=16, height=16)
        ann = repository.load_annotation(image_id)
        repository.save_annotation(image_id, replace(ann, tags=["keep"]))
    try:
        yield repository
    finally:
        db.close()


def _tags(repo, rel_path):
    row = repo.find_image(rel_path)
    return repo.load_annotation(row["id"]).tags


def test_crud_uniqueness_and_reorder(repo):
    assert tg.list_tag_groups(repo) == []
    g1 = tg.create_tag_group(repo, " 拍摄日期 ", ["2026-12-01", "2026-12-02", "2026-12-01"])
    g2 = tg.create_tag_group(repo, "班次", ["白班", "夜班"])
    assert g1.name == "拍摄日期"
    assert g1.options == ("2026-12-01", "2026-12-02")
    assert g2.sort_index > g1.sort_index

    with pytest.raises(tg.TagGroupError):
        tg.create_tag_group(repo, "拍摄日期")
    with pytest.raises(tg.TagGroupError):
        tg.create_tag_group(repo, "   ")
    with pytest.raises(tg.TagGroupError):
        tg.rename_tag_group(repo, g2.id, "拍摄日期")

    renamed = tg.rename_tag_group(repo, g2.id, "工作班次")
    assert renamed.name == "工作班次"
    assert tg.move_tag_group(repo, g2.id, -1) is True
    assert [g.name for g in tg.list_tag_groups(repo)] == ["工作班次", "拍摄日期"]
    assert tg.move_tag_group(repo, g2.id, -1) is False
    tg.reorder_tag_groups(repo, [g1.id, g2.id])
    assert [g.name for g in tg.list_tag_groups(repo)] == ["拍摄日期", "工作班次"]
    with pytest.raises(tg.TagGroupError):
        tg.reorder_tag_groups(repo, [g1.id])

    tg.delete_tag_group(repo, g1.id)
    assert [g.name for g in tg.list_tag_groups(repo)] == ["工作班次"]


def test_option_updates_never_touch_image_tags(repo):
    image = repo.find_image("a.png")
    ann = repo.load_annotation(image["id"])
    repo.save_annotation(image["id"], replace(ann, tags=["keep", "2026-12-01"]))
    group = tg.create_tag_group(repo, "拍摄日期", ["2026-12-01"])
    tg.update_tag_group_options(repo, group.id, [])
    assert "2026-12-01" in _tags(repo, "a.png")
    tg.delete_tag_group(repo, group.id)
    assert "2026-12-01" in _tags(repo, "a.png")


def test_ensure_options_and_replace_group_value():
    tags = ["scratch", "2026-12-01", "night", "lot-A"]
    group = tg.TagGroup(1, "拍摄日期", ("2026-12-01", "2026-12-02"))
    # Replacing keeps position of old value and preserves non-group tags.
    assert tg.replace_group_value(tags, group, "2026-12-02") == [
        "scratch",
        "2026-12-02",
        "night",
        "lot-A",
    ]
    # Clearing removes only group values.
    assert tg.replace_group_value(tags, group, "") == [
        "scratch",
        "night",
        "lot-A",
    ]
    # When nothing of the group exists, value is appended.
    assert tg.replace_group_value(["night"], group, "2026-12-01") == [
        "night",
        "2026-12-01",
    ]


def test_enforce_group_replacements_only_touches_incoming_groups():
    date_g = tg.TagGroup(1, "日期", ("2026-12-01", "2026-12-02"))
    shift_g = tg.TagGroup(2, "班次", ("白班", "夜班"))
    groups = [date_g, shift_g]
    tags = ["2026-12-01", "2026-12-02", "白班"]  # imported conflict in date
    # Adding unrelated tag "lot-7" must not silently fix the date conflict.
    result = tg.enforce_group_replacements(tags + ["lot-7"], ["lot-7"], groups)
    assert result == ["2026-12-01", "2026-12-02", "白班", "lot-7"]
    # Adding a non-option tag (not in options) leaves even conflicting tags alone.
    result = tg.enforce_group_replacements(
        tags + ["2026-12-03"], ["2026-12-03"], groups
    )
    assert result == tags + ["2026-12-03"]
    # Adding a tag that IS in options replaces all old values of that group.
    result = tg.enforce_group_replacements(
        tags + ["2026-12-01"], ["2026-12-01"], groups
    )
    assert result == ["2026-12-01", "白班"]


def test_status_and_missing_conflict_sql_queries(repo):
    group = tg.create_tag_group(
        repo, "日期", ["2026-12-01", "2026-12-02"]
    )
    # a.png: 1 date tag -> single; b.png: 0 -> missing; c.png: 2 -> conflict
    for rel, tags in (
        ("a.png", ["keep", "2026-12-01"]),
        ("b.png", ["keep"]),
        ("c.png", ["2026-12-01", "2026-12-02"]),
    ):
        image = repo.find_image(rel)
        ann = repo.load_annotation(image["id"])
        repo.save_annotation(image["id"], replace(ann, tags=tags))

    missing = tg.filter_image_ids_by_group_issue(repo, group.id, "missing")
    conflict = tg.filter_image_ids_by_group_issue(repo, group.id, "conflict")
    assert [repo.get_image(i)["rel_path"] for i in missing] == ["b.png"]
    assert [repo.get_image(i)["rel_path"] for i in conflict] == ["c.png"]

    statuses = tg.evaluate_image_group_status(
        ["2026-12-01", "2026-12-02"], [group]
    )
    assert statuses[group.id]["state"] == "conflict"
    statuses = tg.evaluate_image_group_status(["2026-12-02"], [group])
    assert statuses[group.id]["state"] == "single"
    assert statuses[group.id]["value"] == "2026-12-02"

    # Soft-deleted images never appear in missing/conflict results.
    repo.db.execute(
        "UPDATE image_file SET is_deleted = 1, deleted_at = 'now' WHERE rel_path = 'b.png'"
    )
    missing_after = tg.filter_image_ids_by_group_issue(repo, group.id, "missing")
    assert missing_after == []


def test_empty_option_group_missing_matches_all_unset(repo):
    group = tg.create_tag_group(repo, "空组", [])
    missing = tg.filter_image_ids_by_group_issue(repo, group.id, "missing")
    assert len(missing) == 3
    assert tg.filter_image_ids_by_group_issue(repo, group.id, "conflict") == []


def test_batch_apply_image_tags_honours_single_select(repo, dataset_tmp):
    group = tg.create_tag_group(repo, "日期", ["2026-12-01", "2026-12-02"])
    a_path = str(dataset_tmp / "a.png")
    b_path = str(dataset_tmp / "b.png")
    # Give a.png an initial date tag and an unrelated tag.
    a_row = repo.find_image("a.png")
    ann = repo.load_annotation(a_row["id"])
    repo.save_annotation(a_row["id"], replace(ann, tags=["keep", "2026-12-01"]))

    # Batch add a group tag replaces old group tag on all selected images.
    result = apply_image_tags(
        [a_path, b_path],
        ["2026-12-02"],
        mode=MODE_ADD,
        repository=repo,
        dataset_root=str(dataset_tmp),
    )
    assert result.failed == []
    assert set(_tags(repo, "a.png")) == {"keep", "2026-12-02"}
    assert set(_tags(repo, "b.png")) == {"keep", "2026-12-02"}

    # Batch add a non-group tag leaves images untouched by group replacement.
    result = apply_image_tags(
        [a_path],
        ["extra"],
        mode=MODE_ADD,
        repository=repo,
        dataset_root=str(dataset_tmp),
    )
    assert result.failed == []
    assert _tags(repo, "a.png") == ["keep", "2026-12-02", "extra"]

    # MODE_REPLACE also collapses group values.
    result = apply_image_tags(
        [a_path],
        ["2026-12-01"],
        mode=MODE_REPLACE,
        old_tags=["2026-12-02"],
        repository=repo,
        dataset_root=str(dataset_tmp),
    )
    assert "2026-12-02" not in _tags(repo, "a.png")
    assert "2026-12-01" in _tags(repo, "a.png")
    assert set(_tags(repo, "a.png")) == {"keep", "2026-12-01", "extra"}


def test_store_annotation_import_keeps_conflicting_tags(repo, dataset_tmp):
    """External imports (store_annotation) must NOT silently drop conflicts."""

    from anylabeling.services.dataset.annotation_import import store_annotation

    group = tg.create_tag_group(repo, "日期", ["2026-12-01", "2026-12-02"])
    image_path = dataset_tmp / "imported.png"
    image_path.write_bytes(b"png")
    repo.add_image("imported.png", width=16, height=16)
    payload = {
        "shapes": [],
        "flags": {},
        "tags": ["keep", "2026-12-01", "2026-12-02"],
    }
    outcome, _, _reason = store_annotation(
        repo, str(dataset_tmp), str(image_path), payload
    )
    assert outcome == "written"
    assert _tags(repo, "imported.png") == [
        "keep",
        "2026-12-01",
        "2026-12-02",
    ]
    status = tg.evaluate_image_group_status(
        _tags(repo, "imported.png"), [group]
    )
    assert status[group.id]["state"] == "conflict"
