"""T32 30-day unresolved-reminder queries and read-only inbox reminder tests."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

from anylabeling.services.dataset import triage
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.inbox import (
    ensure_default_inbox,
    inbox_db_path,
    inbox_root,
)
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.dataset.triage import TriageError

NOW = datetime(2026, 12, 27, 0, 0, 0, tzinfo=timezone.utc)
NOW_TEXT = "2026-12-27T00:00:00Z"


def at(*, days=0, hours=0, minutes=0, seconds=0):
    """ISO UTC timestamp relative to ``NOW``."""

    moment = NOW - timedelta(
        days=days, hours=hours, minutes=minutes, seconds=seconds
    )
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def make_repository(dataset_tmp):
    database = DatasetDatabase.create(
        dataset_tmp / "xanylabeling.db", name="reminders"
    )
    return database, DatasetRepository(database)


def shape(shape_id="s1"):
    return {
        "label": "cat",
        "shape_type": "rectangle",
        "points": [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]],
        "shape_id": shape_id,
    }


def add_image(
    repository,
    rel_path,
    *,
    imported_at=None,
    modified_at=None,
):
    image_id = repository.add_image(rel_path, modified_at=modified_at)
    if imported_at is not None:
        repository.db.execute(
            "UPDATE image_file SET imported_at = ? WHERE id = ?",
            (imported_at, image_id),
        )
    return image_id


def put_in_state(repository, image_id, state, *, state_days=None):
    """Move an image into ``state``, optionally backdating the final audit."""

    if state == "unlabeled":
        return
    repository.save_annotation(
        image_id,
        ImageAnnotation(shapes=[shape(shape_id=f"s-{image_id}")]),
    )
    if state == "labeling" and state_days is None:
        return
    # ``labeling`` is reached by submit -> reopen, so its submit is one day
    # earlier and the reopen defines state_since.  Other states are entered by
    # the final action at ``state_days`` (submit/approve/reject).
    submit_days = (
        state_days + 1
        if state == "labeling" and state_days is not None
        else state_days
    )
    earlier = at(days=submit_days) if submit_days is not None else None
    final = at(days=state_days) if state_days is not None else None
    triage.transition_images(
        repository, [image_id], "submit", now=earlier
    )
    if state == "review":
        return
    if state == "labeling":
        triage.transition_images(
            repository, [image_id], "reopen", now=final
        )
        return
    triage.transition_images(
        repository,
        [image_id],
        "approve" if state == "finalized" else "reject",
        now=final,
    )


def summarise(reminders):
    return [(item["rel_path"], item["state"]) for item in reminders]


# --- boundaries and ordering ----------------------------------------------
def test_reminder_29_30_31_day_boundaries(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        add_image(repository, "old-31.png", imported_at=at(days=31))
        add_image(repository, "old-30.png", imported_at=at(days=30))
        add_image(repository, "old-29.png", imported_at=at(days=29))
        add_image(
            repository,
            "old-29d23h59m59s.png",
            imported_at=at(days=29, hours=23, minutes=59, seconds=59),
        )
        add_image(repository, "recent.png", imported_at=at(days=5))

        reminders = triage.unresolved_reminders(
            repository, days=30, now=NOW_TEXT
        )
        # Exactly 30 days counts; 29.99 days does not; oldest first.
        assert summarise(reminders) == [
            ("old-31.png", "unlabeled"),
            ("old-30.png", "unlabeled"),
        ]
        assert reminders[0]["days"] == pytest.approx(31.0)
        assert reminders[1]["days"] == pytest.approx(30.0)
        assert reminders[0]["days_unresolved"] == reminders[0]["days"]
        assert reminders[0]["state_since"] == at(days=31)
        assert reminders[0]["last_activity_at"] == at(days=31)
        assert reminders[0]["image_id"] > 0
        assert reminders[0]["file_name"] == "old-31.png"
        assert set(reminders[0]) == {
            "image_id",
            "rel_path",
            "file_name",
            "state",
            "state_since",
            "last_activity_at",
            "days",
            "days_unresolved",
        }

        # datetime input gives the same answer as an ISO string.
        assert triage.unresolved_reminders(
            repository, days=30, now=NOW
        ) == reminders

        summary = triage.reminder_summary(repository, days=30, now=NOW_TEXT)
        assert summary["days"] == 30
        assert summary["total"] == 2
        assert summary["by_state"] == {"unlabeled": 2}
        assert summary["oldest_days"] == pytest.approx(31.0)
        assert summary["reminders"] == reminders
    finally:
        database.close()


def test_reminder_days_threshold_and_empty_summary(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        add_image(repository, "eight-days.png", imported_at=at(days=8))
        add_image(repository, "four-days.png", imported_at=at(days=4))
        assert summarise(
            triage.unresolved_reminders(repository, days=7, now=NOW)
        ) == [("eight-days.png", "unlabeled")]
        assert triage.unresolved_reminders(
            repository, days=30, now=NOW
        ) == []
        assert triage.reminder_summary(repository, days=30, now=NOW) == {
            "days": 30,
            "total": 0,
            "by_state": {},
            "oldest_days": None,
            "reminders": [],
        }
        assert triage.reminder_summary(
            repository, days=7, now=NOW
        )["days"] == 7
        # The list is computed from the current timestamps, not cached state.
        assert triage.reminder_summary(repository, days=3, now=NOW)[
            "total"
        ] == 2

        with pytest.raises(TriageError):
            triage.unresolved_reminders(repository, days=-1, now=NOW)
        with pytest.raises(TriageError):
            triage.unresolved_reminders(repository, days="many", now=NOW)
        with pytest.raises(TriageError):
            triage.unresolved_reminders(repository, days=30, now="not-a-date")
    finally:
        database.close()


# --- state filter / state_since / modified_at ------------------------------
def test_reminder_only_unresolved_states(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        specs = [
            ("unlabeled.png", "unlabeled"),
            ("labeling.png", "labeling"),
            ("review.png", "review"),
            ("finalized.png", "finalized"),
            ("rejected.png", "rejected"),
        ]
        for rel_path, state in specs:
            image_id = add_image(
                repository, rel_path, imported_at=at(days=60)
            )
            put_in_state(
                repository, image_id, state, state_days=40
            )

        reminders = triage.unresolved_reminders(
            repository, days=30, now=NOW_TEXT
        )
        assert summarise(reminders) == [
            ("unlabeled.png", "unlabeled"),
            ("labeling.png", "labeling"),
            ("review.png", "review"),
        ]
        # unlabeled has no audit row: state_since falls back to imported_at.
        # labeling/review use the backdated entry event, not imported_at.
        unlabeled, labeling, review = reminders
        assert unlabeled["state_since"] == at(days=60)
        assert unlabeled["days"] == pytest.approx(60.0)
        for item in (labeling, review):
            assert item["state_since"] == at(days=40)
            assert item["days"] == pytest.approx(40.0)
        summary = triage.reminder_summary(repository, days=30, now=NOW_TEXT)
        assert summary["total"] == 3
        assert summary["by_state"] == {
            "unlabeled": 1,
            "labeling": 1,
            "review": 1,
        }
        assert summary["oldest_days"] == pytest.approx(60.0)
    finally:
        database.close()


def test_state_since_and_modified_at_choose_latest_activity(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        # A: imported 60d ago, entered review 10d ago -> not overdue.
        a = add_image(repository, "a-review-10d.png", imported_at=at(days=60))
        put_in_state(repository, a, "review", state_days=10)

        # B: imported 60d ago, entered review 40d ago -> overdue 40d.
        b = add_image(repository, "b-review-40d.png", imported_at=at(days=60))
        put_in_state(repository, b, "review", state_days=40)

        # C: entered labeling 40d ago, modified 20d ago -> overdue 20d, and
        # last_activity_at is the later modified_at (kept verbatim).
        c = add_image(
            repository,
            "c-modified-20d.png",
            imported_at=at(days=60),
            modified_at=at(days=20),
        )
        put_in_state(repository, c, "labeling", state_days=40)

        # D: entered labeling 40d ago, modified 50d ago -> state_since wins.
        d = add_image(
            repository,
            "d-modified-50d.png",
            imported_at=at(days=60),
            modified_at=at(days=50),
        )
        put_in_state(repository, d, "labeling", state_days=40)

        # E: entered labeling 40d ago but edited 1d ago (+08:00 text) -> due.
        e = add_image(
            repository,
            "e-modified-plus08.png",
            imported_at=at(days=60),
            modified_at="2026-12-26T08:00:00+08:00",  # 2026-12-26T00:00Z
        )
        put_in_state(repository, e, "labeling", state_days=40)

        # F: modified_at text is lexicographically later but chronologically
        # earlier than state_since ("2026-11-17T03:00+08:00" == 2026-11-16T19:00Z
        # < state_since 2026-11-16T22:00Z), so state_since must win.
        f = add_image(
            repository,
            "f-modified-tz.png",
            imported_at=at(days=60),
            modified_at="2026-11-17T03:00:00+08:00",
        )
        put_in_state(repository, f, "labeling", state_days=40)
        repository.db.execute(
            "UPDATE image_state_audit SET created_at = ? "
            "WHERE image_id = ? AND to_state = 'labeling' "
            "AND reason = 'reopen'",
            ("2026-11-16T22:00:00.000Z", f),
        )

        reminders = triage.unresolved_reminders(
            repository, days=30, now=NOW_TEXT
        )
        by_rel = {item["rel_path"]: item for item in reminders}
        assert sorted(by_rel) == [
            "b-review-40d.png",
            "d-modified-50d.png",
            "f-modified-tz.png",
        ]
        # C was edited 20 days ago, so the 30-day window no longer includes it;
        # a 15-day window does, with last_activity_at = modified_at.
        assert "c-modified-20d.png" not in by_rel
        assert by_rel["b-review-40d.png"]["state"] == "review"
        assert by_rel["b-review-40d.png"]["state_since"] == at(days=40)
        assert by_rel["b-review-40d.png"]["last_activity_at"] == at(days=40)
        assert by_rel["b-review-40d.png"]["days"] == pytest.approx(40.0)

        wider = {
            item["rel_path"]: item
            for item in triage.unresolved_reminders(
                repository, days=15, now=NOW_TEXT
            )
        }
        c_item = wider["c-modified-20d.png"]
        assert c_item["state"] == "labeling"
        assert c_item["state_since"] == at(days=40)
        assert c_item["last_activity_at"] == at(days=20)
        assert c_item["days"] == pytest.approx(20.0)

        d_item = by_rel["d-modified-50d.png"]
        assert d_item["state_since"] == at(days=40)
        assert d_item["last_activity_at"] == at(days=40)
        assert d_item["days"] == pytest.approx(40.0)

        f_item = by_rel["f-modified-tz.png"]
        assert f_item["state_since"] == "2026-11-16T22:00:00.000Z"
        assert f_item["last_activity_at"] == "2026-11-16T22:00:00.000Z"
        assert f_item["days"] == pytest.approx(40.0 + 2.0 / 24.0, abs=0.001)

        # Sorted oldest first: F (40d2h), B (40d), D (40d).
        assert [item["rel_path"] for item in reminders] == [
            "f-modified-tz.png",
            "b-review-40d.png",
            "d-modified-50d.png",
        ]
        # With a 15-day window C (20d) joins at the end; A (10d) still does not.
        assert [item["rel_path"] for item in wider.values()] == [
            "f-modified-tz.png",
            "b-review-40d.png",
            "d-modified-50d.png",
            "c-modified-20d.png",
        ]

        # A date-only window check: now with +08:00 is the same instant.
        plus08_now = "2026-12-27T08:00:00+08:00"
        assert triage.unresolved_reminders(
            repository, days=30, now=plus08_now
        ) == reminders
    finally:
        database.close()


def test_reminder_accepts_aware_datetime_with_timezone(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        add_image(repository, "old.png", imported_at=at(days=30))
        plus08 = timezone(timedelta(hours=8))
        moment = datetime(2026, 12, 27, 8, 0, 0, tzinfo=plus08)
        assert triage.reminder_summary(
            repository, days=30, now=moment
        )["total"] == 1
        # Naive datetimes are treated as UTC.
        assert triage.reminder_summary(
            repository, days=30, now=datetime(2026, 12, 27, 0, 0, 0)
        )["total"] == 1
    finally:
        database.close()


def test_soft_deleted_images_are_not_reminded(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = add_image(
            repository, "trashed.png", imported_at=at(days=40)
        )
        add_image(repository, "kept.png", imported_at=at(days=40))
        assert triage.unresolved_reminders(
            repository, days=30, now=NOW_TEXT
        )[0]["rel_path"] in {"kept.png", "trashed.png"}
        repository.delete_image(image_id)
        assert summarise(
            triage.unresolved_reminders(repository, days=30, now=NOW_TEXT)
        ) == [("kept.png", "unlabeled")]
        repository.restore_image(image_id)
        assert summarise(
            triage.unresolved_reminders(repository, days=30, now=NOW_TEXT)
        ) == [("trashed.png", "unlabeled"), ("kept.png", "unlabeled")]
    finally:
        database.close()


def test_reminder_queries_never_modify_state_or_audit(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        old = add_image(repository, "old.png", imported_at=at(days=40))
        put_in_state(repository, old, "review", state_days=40)
        add_image(repository, "recent.png", imported_at=at(days=2))

        def snapshot():
            return {
                "images": [
                    dict(row)
                    for row in database.query(
                        "SELECT id, rel_path, state, is_deleted, deleted_at, "
                        "imported_at, modified_at, updated_at "
                        "FROM image_file ORDER BY id"
                    )
                ],
                "audit": [
                    dict(row)
                    for row in database.query(
                        "SELECT * FROM image_state_audit ORDER BY id"
                    )
                ],
            }

        before = snapshot()
        for _ in range(3):
            triage.unresolved_reminders(repository, days=30, now=NOW_TEXT)
            triage.reminder_summary(repository, days=30, now=NOW_TEXT)
        assert snapshot() == before
    finally:
        database.close()


# --- inbox reminder: never materialize, never modify ----------------------
def test_inbox_reminder_missing_inbox_is_not_materialized(dataset_tmp):
    work = dataset_tmp / "work"
    work.mkdir()
    result = triage.inbox_reminder(str(work), days=30, now=NOW_TEXT)
    assert result == {
        "exists": False,
        "inbox_root": inbox_root(str(work)),
        "db_path": inbox_db_path(str(work)),
        "days": 30,
        "total": 0,
        "by_state": {},
        "oldest_days": None,
        "reminders": [],
    }
    # Nothing was created: no inbox folder, no database, no registry.
    assert list(work.rglob("*")) == []
    assert not os.path.exists(inbox_root(str(work)))
    assert not os.path.exists(inbox_db_path(str(work)))


def _tree_snapshot(root):
    snapshot = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            snapshot[relative + "/"] = None
        else:
            stat = path.stat()
            snapshot[relative] = (stat.st_size, stat.st_mtime_ns)
    return snapshot


def _inbox_content(db_path):
    database = DatasetDatabase.open_for_reading(db_path, immutable=True)
    try:
        repository = DatasetRepository(database)
        rows = [
            (row["id"], row["rel_path"], row["state"], row["updated_at"])
            for row in database.query(
                "SELECT id, rel_path, state, updated_at FROM image_file "
                "ORDER BY id"
            )
        ]
        audit = [
            dict(row)
            for row in database.query(
                "SELECT * FROM image_state_audit ORDER BY id"
            )
        ]
        return repository.dataset()["uuid"], rows, audit
    finally:
        database.close()


def test_inbox_reminder_reads_existing_inbox_without_modifying_it(
    dataset_tmp,
):
    work = dataset_tmp / "work"
    work.mkdir()
    info = ensure_default_inbox(work_dir=str(work))
    db_path = info.db_path

    database = DatasetDatabase.open(db_path)
    try:
        repository = DatasetRepository(database)

        old_unlabeled = add_image(
            repository, "images/old-unlabeled.png", imported_at=at(days=40)
        )
        old_review = add_image(
            repository, "images/old-review.png", imported_at=at(days=60)
        )
        put_in_state(repository, old_review, "review", state_days=40)
        old_finalized = add_image(
            repository, "images/old-finalized.png", imported_at=at(days=60)
        )
        put_in_state(repository, old_finalized, "finalized", state_days=40)
        add_image(
            repository, "images/recent.png", imported_at=at(days=5)
        )
        # A recent modification keeps an old image out of the reminder list.
        old_modified = add_image(
            repository,
            "images/old-modified.png",
            imported_at=at(days=60),
            modified_at=at(days=2),
        )
    finally:
        database.close()

    before_tree = _tree_snapshot(work)
    before_content = _inbox_content(db_path)
    result = triage.inbox_reminder(str(work), days=30, now=NOW_TEXT)

    assert result["exists"] is True
    assert result["inbox_root"] == inbox_root(str(work))
    assert result["db_path"] == db_path
    assert result["days"] == 30
    assert result["total"] == 2
    assert result["by_state"] == {"unlabeled": 1, "review": 1}
    assert result["oldest_days"] == pytest.approx(40.0)
    assert [
        (item["rel_path"], item["state"], item["file_name"])
        for item in result["reminders"]
    ] == [
        ("images/old-unlabeled.png", "unlabeled", "old-unlabeled.png"),
        ("images/old-review.png", "review", "old-review.png"),
    ]
    assert "error" not in result

    # Read-only: files, mtimes, image states and the audit trail are unchanged.
    assert _tree_snapshot(work) == before_tree
    assert _inbox_content(db_path) == before_content

    # A second call returns the same result and still changes nothing.
    assert triage.inbox_reminder(str(work), days=30, now=NOW_TEXT) == result
    assert _tree_snapshot(work) == before_tree
    assert _inbox_content(db_path) == before_content

    # Custom days only change the window; the inbox stays read-only.
    narrow = triage.inbox_reminder(str(work), days=45, now=NOW_TEXT)
    assert narrow["total"] == 0
    assert narrow["days"] == 45
    assert _tree_snapshot(work) == before_tree


def test_inbox_reminder_corrupt_or_unreadable_database_returns_error(
    dataset_tmp,
):
    work = dataset_tmp / "work"
    inbox = work / "xanylabeling_data" / "inbox"
    inbox.mkdir(parents=True)
    db_path = inbox / "xanylabeling.db"
    db_path.write_bytes(b"this is not a sqlite database")
    before_tree = _tree_snapshot(work)

    result = triage.inbox_reminder(str(work), days=30, now=NOW_TEXT)
    assert result["exists"] is True
    assert result["inbox_root"] == inbox_root(str(work))
    assert result["db_path"] == str(db_path)
    assert result["days"] == 30
    assert result["total"] == 0
    assert result["by_state"] == {}
    assert result["oldest_days"] is None
    assert result["reminders"] == []
    assert result["error"]
    assert _tree_snapshot(work) == before_tree

    # An empty (0-byte) database file is reported, never initialized.
    empty_work = dataset_tmp / "empty-work"
    empty_inbox = empty_work / "xanylabeling_data" / "inbox"
    empty_inbox.mkdir(parents=True)
    empty_db = empty_inbox / "xanylabeling.db"
    empty_db.write_bytes(b"")
    empty_before = _tree_snapshot(empty_work)
    result = triage.inbox_reminder(
        str(empty_work), days=30, now=NOW_TEXT
    )
    assert result["exists"] is True
    assert result["total"] == 0
    assert result["by_state"] == {}
    assert result["oldest_days"] is None
    assert result["reminders"] == []
    assert result["error"]
    assert empty_db.read_bytes() == b""
    assert _tree_snapshot(empty_work) == empty_before


def test_inbox_reminder_v4_inbox_is_read_without_migrating(dataset_tmp):
    work = dataset_tmp / "work"
    work.mkdir()
    info = ensure_default_inbox(work_dir=str(work))
    db_path = info.db_path
    database = DatasetDatabase.open(db_path)
    try:
        database.execute("DROP TABLE image_state_audit")
        database.execute("ALTER TABLE image_file DROP COLUMN state")
        database.execute("DELETE FROM schema_migration WHERE version = 5")
        database.execute("PRAGMA user_version = 4")
    finally:
        database.close()
    before_tree = _tree_snapshot(work)

    # Read-only open cannot migrate; the helper degrades to an error instead
    # of crashing the UI or silently upgrading the user's inbox.
    result = triage.inbox_reminder(str(work), days=30, now=NOW_TEXT)
    assert result["exists"] is True
    assert result["total"] == 0
    assert result["reminders"] == []
    assert result["error"]
    assert _tree_snapshot(work) == before_tree

    check = DatasetDatabase.open(db_path, read_only=True)
    try:
        assert check.query_one("PRAGMA user_version")["user_version"] == 4
        assert not check.has_column("image_file", "state")
    finally:
        check.close()
