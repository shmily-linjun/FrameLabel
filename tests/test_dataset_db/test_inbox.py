"""Default inbox dataset and destination picker tests (T31)."""

from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from anylabeling.services.dataset.connection import (
    DATABASE_FILENAME,
    DatasetDatabase,
)
from anylabeling.services.dataset.inbox import (
    INBOX_DIR_PARTS,
    INBOX_DISPLAY_NAME,
    InboxError,
    InboxInfo,
    ensure_default_inbox,
    inbox_db_path,
    inbox_root,
    is_inbox_path,
    list_project_datasets,
)
from anylabeling.services.dataset.registry import RegistryStore
from anylabeling.services.dataset.repository import DatasetRepository


def _make_dataset(folder: Path, name: str) -> Path:
    database = DatasetDatabase.create(
        os.path.join(str(folder), DATABASE_FILENAME), name=name
    )
    database.close()
    return folder / DATABASE_FILENAME


class _FakeRegistry:
    """Minimal registry double supporting only the documented methods."""

    def __init__(self, entries=None, *, with_get=False, with_list=True):
        self.entries = list(entries or [])
        self.add_calls = []
        self._with_get = with_get
        self._with_list = with_list

    def add_from_folder(self, folder, display_name=""):
        self.add_calls.append((folder, display_name))
        db_path = os.path.join(folder, DATABASE_FILENAME)
        check = RegistryStore.check_dataset(db_path)
        entry = {
            "uuid": check.uuid or f"fake-{len(self.entries) + 1}",
            "db_path": db_path,
            "root_path": folder,
            "display_name": display_name or check.name,
            "state": "active",
            "last_opened_at": "",
        }
        self.entries.append(entry)
        return SimpleNamespace(**entry)

    def get_by_path(self, db_path):
        if not self._with_get:
            raise AttributeError("get_by_path")
        for entry in self.entries:
            candidate = (
                entry.get("db_path", "")
                if isinstance(entry, dict)
                else getattr(entry, "db_path", "")
            )
            if os.path.normcase(candidate) == os.path.normcase(db_path):
                return (
                    SimpleNamespace(**entry)
                    if isinstance(entry, dict)
                    else entry
                )
        return None

    def list(self):
        if not self._with_list:
            raise AttributeError("list")
        return [
            SimpleNamespace(**entry) if isinstance(entry, dict) else entry
            for entry in self.entries
        ]


def test_inbox_locations_and_default_work_directory(dataset_tmp, monkeypatch):
    work = dataset_tmp / "work"
    work.mkdir()
    expected_root = work / "xanylabeling_data" / "inbox"
    assert Path(inbox_root(str(work))) == expected_root
    assert Path(inbox_db_path(str(work))) == expected_root / "xanylabeling.db"
    assert INBOX_DIR_PARTS == ("xanylabeling_data", "inbox")

    # Default work directory comes from anylabeling.config at call time.
    monkeypatch.setattr("anylabeling.config._work_directory", str(work))
    assert Path(inbox_root()) == expected_root
    assert Path(inbox_db_path()) == expected_root / "xanylabeling.db"
    assert is_inbox_path(str(expected_root))

    # An unset work directory falls back to the user home directory.
    monkeypatch.setattr("anylabeling.config._work_directory", None)
    home_root = Path(os.path.expanduser("~")) / "xanylabeling_data" / "inbox"
    assert Path(inbox_root()) == home_root

    with pytest.raises(InboxError):
        inbox_root("   ")


def test_is_inbox_path_normalizes_and_avoids_relative_false_positives(
    dataset_tmp, monkeypatch
):
    work = dataset_tmp / "work"
    work.mkdir()
    root = Path(inbox_root(str(work)))
    root.mkdir(parents=True)
    root.joinpath("xanylabeling.db").write_bytes(b"")
    image = root / "images" / "a.jpg"
    image.parent.mkdir()
    image.write_bytes(b"x")

    assert is_inbox_path(str(root), str(work))
    assert is_inbox_path(str(root) + os.sep, str(work))
    assert is_inbox_path(root, str(work))
    assert is_inbox_path(str(root / "xanylabeling.db"), str(work))
    assert is_inbox_path(str(image), str(work))
    assert is_inbox_path(str(root / ".." / "inbox"), str(work))
    assert is_inbox_path(root / "not-there-yet.jpg", str(work))
    if os.name == "nt":
        assert is_inbox_path(str(root).upper(), str(work))
        assert is_inbox_path(
            str(root / "xanylabeling.db").upper(), str(work)
        )

    # Sibling names sharing a prefix and the work directory itself are not
    # the inbox.
    assert not is_inbox_path(str(root) + "2", str(work))
    assert not is_inbox_path(str(root / ".." / "inbox-old"), str(work))
    assert not is_inbox_path(str(work), str(work))
    assert not is_inbox_path(
        str(root / ".." / "inbox" / ".." / "inbox2"), str(work)
    )

    # A relative path is resolved against the CWD, never guessed from
    # work_dir: the repo root is not this test's inbox.
    assert not is_inbox_path("xanylabeling_data/inbox", str(work))
    monkeypatch.chdir(work)
    assert is_inbox_path("xanylabeling_data/inbox", str(work))
    assert is_inbox_path("xanylabeling_data/inbox/xanylabeling.db", str(work))
    # With the default work directory pointed at the CWD it also matches
    # without an explicit work_dir argument.
    monkeypatch.setattr("anylabeling.config._work_directory", str(work))
    assert is_inbox_path("xanylabeling_data/inbox")

    assert not is_inbox_path(None, str(work))
    assert not is_inbox_path("", str(work))
    assert not is_inbox_path(object(), str(work))


def test_ensure_default_inbox_materializes_once_and_keeps_existing_state(
    dataset_tmp,
):
    work = dataset_tmp / "work"
    root = Path(inbox_root(str(work)))
    root.mkdir(parents=True)
    note = root / "readme.txt"
    note.write_text("keep me", encoding="utf-8")

    first = ensure_default_inbox(
        work_dir=str(work), app_version="4.3.2+fork.114"
    )
    assert isinstance(first, InboxInfo)
    assert first.is_new is True
    assert first.display_name == INBOX_DISPLAY_NAME
    assert first.root == str(root)
    assert first.db_path == str(root / DATABASE_FILENAME)
    assert first.uuid
    assert Path(first.db_path).is_file()
    assert note.read_text(encoding="utf-8") == "keep me"
    # No platform database is created when no registry is passed.
    assert not (work / "platform.db").exists()

    database = DatasetDatabase.open(first.db_path, read_only=True)
    try:
        repository = DatasetRepository(database)
        dataset = repository.dataset()
        assert dataset["name"] == INBOX_DISPLAY_NAME
        assert dataset["uuid"] == first.uuid
        assert dataset["app_version"] == "4.3.2+fork.114"
        assert repository.list_images() == []
    finally:
        database.close()

    # A second call validates the existing database instead of recreating it.
    database = DatasetDatabase.open(first.db_path)
    try:
        repository = DatasetRepository(database)
        image_path = root / "images" / "kept.jpg"
        image_path.parent.mkdir(parents=True)
        image_path.write_bytes(b"kept-bytes")
        repository.add_image("images/kept.jpg", split="none")
    finally:
        database.close()

    second = ensure_default_inbox(work_dir=str(work))
    assert second.is_new is False
    assert second.uuid == first.uuid
    assert second.db_path == first.db_path
    assert second.root == first.root
    assert note.read_text(encoding="utf-8") == "keep me"
    database = DatasetDatabase.open(second.db_path, read_only=True)
    try:
        assert len(DatasetRepository(database).list_images()) == 1
    finally:
        database.close()


def test_ensure_default_inbox_rejects_corrupt_empty_and_foreign_databases(
    dataset_tmp,
):
    cases = {
        "garbage": b"this is not a sqlite database at all",
        "empty": b"",
    }
    for name, payload in cases.items():
        work = dataset_tmp / name
        root = Path(inbox_root(str(work)))
        root.mkdir(parents=True)
        db_path = root / DATABASE_FILENAME
        db_path.write_bytes(payload)
        before = db_path.read_bytes()
        with pytest.raises(InboxError):
            ensure_default_inbox(work_dir=str(work))
        assert db_path.read_bytes() == before, name

    # A valid SQLite file that is not a dataset database is not overwritten.
    work = dataset_tmp / "foreign"
    root = Path(inbox_root(str(work)))
    root.mkdir(parents=True)
    db_path = root / DATABASE_FILENAME
    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute("CREATE TABLE other (id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO other (id) VALUES (42)")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(InboxError):
        ensure_default_inbox(work_dir=str(work))
    connection = sqlite3.connect(str(db_path))
    try:
        values = [
            row[0]
            for row in connection.execute("SELECT id FROM other")
        ]
    finally:
        connection.close()
    assert values == [42]
    assert not (root / DATABASE_FILENAME).with_suffix(".db-wal").exists()


def test_ensure_default_inbox_creates_missing_folder_and_rejects_file(
    dataset_tmp,
):
    work = dataset_tmp / "work"
    work.mkdir()
    info = ensure_default_inbox(work_dir=str(work))
    assert info.is_new is True
    assert Path(info.root).is_dir()

    # If the inbox path itself is a regular file, nothing is created.
    other = dataset_tmp / "file-root"
    inbox = Path(inbox_root(str(other)))
    inbox.parent.mkdir(parents=True)
    inbox.write_text("not a folder", encoding="utf-8")
    with pytest.raises(InboxError):
        ensure_default_inbox(work_dir=str(other))
    assert inbox.read_text(encoding="utf-8") == "not a folder"


def test_ensure_default_inbox_registers_in_real_registry_without_opening(
    dataset_tmp,
):
    work = dataset_tmp / "work"
    work.mkdir()
    platform = work / "platform.db"
    registry = RegistryStore(str(platform))

    info = ensure_default_inbox(
        work_dir=str(work),
        registry=registry,
        app_version="4.3.2+fork.114",
    )
    entries = registry.list()
    assert len(entries) == 1
    entry = entries[0]
    assert entry.uuid == info.uuid
    assert os.path.normcase(entry.db_path) == os.path.normcase(info.db_path)
    assert os.path.normcase(entry.root_path) == os.path.normcase(info.root)
    assert entry.display_name == INBOX_DISPLAY_NAME
    assert entry.state == "active"
    # Registration must not "open" the inbox.
    assert entry.last_opened_at == ""
    actions = [event["action"] for event in registry.events(entry.uuid)]
    assert actions == ["add"]
    assert "open" not in actions

    # Idempotent: the existing entry is reused, no second add event.
    info2 = ensure_default_inbox(work_dir=str(work), registry=registry)
    assert info2.is_new is False
    assert info2.uuid == info.uuid
    assert len(registry.list()) == 1
    actions = [event["action"] for event in registry.events(entry.uuid)]
    assert actions == ["add"]

    # The inbox is never offered as a project dataset destination.
    assert list_project_datasets(registry, work_dir=str(work)) == []

    # A project dataset is offered, and the inbox stays excluded.
    project = _make_dataset(work / "project", "Project")
    project_entry = registry.add_from_folder(str(work / "project"), "Project")
    assert project_entry.uuid != info.uuid
    listed = list_project_datasets(registry, work_dir=str(work))
    assert [row["uuid"] for row in listed] == [project_entry.uuid]
    assert listed[0]["db_path"] == str(project)
    assert listed[0]["root_path"] == str(work / "project")
    assert listed[0]["display_name"] == "Project"


def test_ensure_default_inbox_fake_registry_tolerates_methods(dataset_tmp):
    # Only list() + add_from_folder(): the inbox is found through list().
    work = dataset_tmp / "fake-list"
    work.mkdir()
    fake = _FakeRegistry()
    first = ensure_default_inbox(work_dir=str(work), registry=fake)
    assert len(fake.add_calls) == 1
    assert fake.add_calls[0] == (str(Path(inbox_root(str(work)))), INBOX_DISPLAY_NAME)
    assert len(fake.entries) == 1
    assert fake.entries[0]["uuid"] == first.uuid

    second = ensure_default_inbox(work_dir=str(work), registry=fake)
    assert second.uuid == first.uuid
    assert len(fake.add_calls) == 1
    assert len(fake.entries) == 1

    # get_by_path() is preferred when present.
    work = dataset_tmp / "fake-get"
    work.mkdir()
    fake = _FakeRegistry(with_get=True)
    ensure_default_inbox(work_dir=str(work), registry=fake)
    ensure_default_inbox(work_dir=str(work), registry=fake)
    assert len(fake.add_calls) == 1

    # A fake without any lookup method still registers via add_from_folder.
    work = dataset_tmp / "fake-add-only"
    work.mkdir()

    class _AddOnly:
        def __init__(self):
            self.calls = []

        def add_from_folder(self, folder, display_name=""):
            self.calls.append((folder, display_name))
            return {"uuid": "added-uuid"}

    add_only = _AddOnly()
    ensure_default_inbox(work_dir=str(work), registry=add_only)
    assert len(add_only.calls) == 1

    # A fake with no registration capability at all is tolerated; the uuid
    # still comes from the dataset row.
    work = dataset_tmp / "fake-none"
    work.mkdir()

    class _NoRegistry:
        pass

    info = ensure_default_inbox(work_dir=str(work), registry=_NoRegistry())
    assert info.uuid

    # A lookup raising an exception falls back to add_from_folder.
    work = dataset_tmp / "fake-raising"
    work.mkdir()

    class _RaisingLookup(_FakeRegistry):
        def list(self):
            raise RuntimeError("boom")

    raising = _RaisingLookup()
    ensure_default_inbox(work_dir=str(work), registry=raising)
    assert len(raising.add_calls) == 1


def test_ensure_default_inbox_repairs_stale_registry_state(dataset_tmp):
    work = dataset_tmp / "work"
    work.mkdir()
    root = str(Path(inbox_root(str(work))))
    info = ensure_default_inbox(work_dir=str(work))

    # A stale "missing" entry for the same database gets reactivated when the
    # registry supports add()/set_state().
    class _StaleRegistry:
        def __init__(self):
            self.entries = [
                {
                    "uuid": info.uuid,
                    "db_path": info.db_path,
                    "root_path": root,
                    "display_name": INBOX_DISPLAY_NAME,
                    "state": "missing",
                    "last_opened_at": "",
                }
            ]
            self.added = 0

        def get_by_path(self, db_path):
            return SimpleNamespace(**self.entries[0])

        def list(self):
            return [SimpleNamespace(**entry) for entry in self.entries]

        def add(self, uuid, db_path, display_name="", root_path=""):
            self.added += 1
            self.entries[0].update(
                uuid=uuid,
                db_path=db_path,
                display_name=display_name,
                root_path=root_path,
                state="active",
            )
            return SimpleNamespace(**self.entries[0])

    stale = _StaleRegistry()
    ensure_default_inbox(work_dir=str(work), registry=stale)
    assert stale.added == 1
    assert stale.entries[0]["state"] == "active"

    # A stale entry with a different uuid (database recreated at the same
    # path) is replaced when remove_record/add_from_folder exist.
    work = dataset_tmp / "recreated"
    work.mkdir()
    fresh = ensure_default_inbox(work_dir=str(work))

    class _ReplaceRegistry(_FakeRegistry):
        def __init__(self, entries):
            super().__init__(entries, with_get=True)
            self.removed = []

        def remove_record(self, uuid):
            self.removed.append(uuid)

    old = {
        "uuid": "old-uuid",
        "db_path": fresh.db_path,
        "root_path": fresh.root,
        "display_name": INBOX_DISPLAY_NAME,
        "state": "deleted",
        "last_opened_at": "",
    }
    registry = _ReplaceRegistry([old])
    ensure_default_inbox(work_dir=str(work), registry=registry)
    assert registry.removed == ["old-uuid"]
    assert len(registry.add_calls) == 1
    assert registry.entries[-1]["uuid"] == fresh.uuid
    assert registry.entries[-1]["state"] == "active"


def _fake_dataset_entries(dataset_tmp):
    """Create real dataset databases and a fake registry with fixed times."""

    root = dataset_tmp / "datasets"
    root.mkdir()
    names = {
        "a": ("Alpha", ""),
        "b": ("beta", "2026-12-27T10:00:00+08:00"),
        "c": ("Gamma", "2026-12-27T12:00:00+08:00"),
        "d": ("Alpha 2", "2026-12-27T12:00:00+08:00"),
    }
    entries = []
    for key, (display_name, last_opened_at) in names.items():
        folder = root / key
        folder.mkdir()
        _make_dataset(folder, display_name)
        entries.append(
            {
                "uuid": f"u-{key}",
                "db_path": str(folder / DATABASE_FILENAME),
                "root_path": str(folder),
                "display_name": display_name,
                "last_opened_at": last_opened_at,
                "state": "active",
            }
        )
    return entries


def test_list_project_datasets_sorts_filters_and_limits(dataset_tmp):
    entries = _fake_dataset_entries(dataset_tmp)
    registry = _FakeRegistry(entries, with_get=True)

    listed = list_project_datasets(registry, work_dir=str(dataset_tmp))
    # 12:00 ties sort by display name; empty last_opened_at comes last.
    assert [row["display_name"] for row in listed] == [
        "Alpha 2",
        "Gamma",
        "beta",
        "Alpha",
    ]
    assert [row["uuid"] for row in listed] == ["u-d", "u-c", "u-b", "u-a"]
    assert all(
        set(row) == {
            "uuid",
            "db_path",
            "root_path",
            "display_name",
            "last_opened_at",
        }
        for row in listed
    )
    assert all(
        isinstance(value, str) for row in listed for value in row.values()
    )

    assert [row["uuid"] for row in list_project_datasets(
        registry, work_dir=str(dataset_tmp), limit=2
    )] == ["u-d", "u-c"]
    assert list_project_datasets(
        registry, work_dir=str(dataset_tmp), limit=0
    ) == []
    assert len(list_project_datasets(
        registry, work_dir=str(dataset_tmp), limit=None
    )) == 4

    # Filters: missing database files, non-active states and the inbox are out.
    entries[0]["last_opened_at"] = "2026-12-27T13:00:00+08:00"
    entries[1]["state"] = "missing"
    entries[2]["state"] = "deleted"
    os.unlink(entries[3]["db_path"])
    inbox_work = dataset_tmp / "inbox-work"
    inbox_work.mkdir()
    inbox = ensure_default_inbox(work_dir=str(inbox_work))
    entries.append(
        {
            "uuid": "inbox-uuid",
            "db_path": inbox.db_path,
            "root_path": inbox.root,
            "display_name": INBOX_DISPLAY_NAME,
            "last_opened_at": "2026-12-27T23:00:00+08:00",
            "state": "active",
        }
    )
    # Case-variant inbox path (Windows registry paths are case-insensitive).
    entries.append(
        {
            "uuid": "inbox-case",
            "db_path": inbox.db_path.upper(),
            "root_path": inbox.root.upper(),
            "display_name": INBOX_DISPLAY_NAME,
            "last_opened_at": "2026-12-27T22:00:00+08:00",
            "state": "active",
        }
    )
    listed = list_project_datasets(registry, work_dir=str(inbox_work))
    assert [row["uuid"] for row in listed] == ["u-a"]

    # Entries as plain attribute objects are supported as well; a missing
    # state defaults to active, and empty root/name fall back to the paths.
    object_registry = _FakeRegistry(
        [
            SimpleNamespace(
                uuid="obj-1",
                db_path=entries[0]["db_path"],
                root_path="",
                display_name="",
                last_opened_at="",
                state="active",
            )
        ]
    )
    rows = list_project_datasets(object_registry, work_dir=str(inbox_work))
    assert len(rows) == 1
    assert rows[0]["uuid"] == "obj-1"
    assert rows[0]["root_path"] == str(Path(entries[0]["db_path"]).parent)
    assert rows[0]["display_name"] == "a"

    minimal = _FakeRegistry(
        [
            {
                "uuid": "no-state",
                "db_path": entries[0]["db_path"],
                "root_path": entries[0]["root_path"],
                "display_name": "No State",
                "last_opened_at": "",
            }
        ]
    )
    assert [
        row["uuid"]
        for row in list_project_datasets(minimal, work_dir=str(inbox_work))
    ] == ["no-state"]


def test_list_project_datasets_degrades_without_touching_platform_db(
    dataset_tmp, monkeypatch
):
    def _forbidden(*args, **kwargs):  # pragma: no cover - must not be called
        raise AssertionError("the real platform DB must not be consulted")

    monkeypatch.setattr(
        "anylabeling.services.identity.session.default_database_path",
        _forbidden,
    )
    work = dataset_tmp / "work"
    work.mkdir()
    assert list_project_datasets(None, work_dir=str(work)) == []

    class _NoList:
        pass

    assert list_project_datasets(_NoList(), work_dir=str(work)) == []

    class _NotCallable:
        list = []

    assert list_project_datasets(_NotCallable(), work_dir=str(work)) == []

    class _Raising:
        def list(self):
            raise RuntimeError("registry broken")

    assert list_project_datasets(_Raising(), work_dir=str(work)) == []

    class _NoneList:
        def list(self):
            return None

    assert list_project_datasets(_NoneList(), work_dir=str(work)) == []

    class _BadList:
        def list(self):
            return 42

    assert list_project_datasets(_BadList(), work_dir=str(work)) == []

    # An empty registry with no entries yields nothing; no platform DB exists.
    assert list_project_datasets(
        _FakeRegistry(), work_dir=str(work)
    ) == []
    assert not (work / "platform.db").exists()
    assert not (work / "xanylabeling_data" / "inbox").exists()


def test_list_project_datasets_with_real_registry_orders_by_last_opened(
    dataset_tmp,
):
    work = dataset_tmp / "work"
    work.mkdir()
    platform = work / "platform.db"
    registry = RegistryStore(str(platform))
    ensure_default_inbox(work_dir=str(work), registry=registry)
    first_folder = work / "first"
    second_folder = work / "second"
    first_folder.mkdir()
    second_folder.mkdir()
    _make_dataset(first_folder, "First")
    _make_dataset(second_folder, "Second")
    first = registry.add_from_folder(str(first_folder), "First")
    second = registry.add_from_folder(str(second_folder), "Second")
    # Only the second dataset has been opened.
    registry.touch(second.uuid)

    listed = list_project_datasets(registry, work_dir=str(work))
    assert [row["uuid"] for row in listed] == [second.uuid, first.uuid]
    assert listed[0]["last_opened_at"]
    assert listed[1]["last_opened_at"] == ""


def test_ensure_default_inbox_does_not_use_tempfile_platform_state(
    dataset_tmp,
):
    """Sanity: a work-dir inbox never writes outside the work directory."""

    work = dataset_tmp / "isolated"
    work.mkdir()
    with tempfile.TemporaryDirectory() as expected_home:
        assert Path(work).resolve() != Path(expected_home).resolve()
        info = ensure_default_inbox(work_dir=str(work))
        children = sorted(p.name for p in work.iterdir())
    assert children == ["xanylabeling_data"]
    assert Path(info.db_path).is_file()
