"""T5/fork.129: ``.xalp`` project manifest + Windows association helpers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from anylabeling.services.dataset import project_file
from anylabeling.services.dataset import xalp_association
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.repository import DatasetRepository


def make_dataset_folder(root: Path, name: str = "Project A"):
    root.mkdir(parents=True, exist_ok=True)
    database = DatasetDatabase.create(root / "xanylabeling.db", name=name)
    repository = DatasetRepository(database)
    dataset = repository.dataset()
    return database, repository, dataset


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_project_file_name_is_deterministic_and_sanitized():
    assert project_file.project_file_name("images") == "images.xalp"
    assert project_file.project_file_name("my: dataset?") == "my_ dataset_.xalp"
    assert project_file.project_file_name("") == "project.xalp"
    assert project_file.project_file_name("CON") == "CON_project.xalp"
    assert project_file.is_project_file("a/b/Project.XALP")
    assert not project_file.is_project_file("a/b/project.json")
    assert not project_file.is_project_file(None)


def test_ensure_project_file_creates_manifest_from_dataset(tmp_path):
    root = tmp_path / "dataset"
    _database, _repository, dataset = make_dataset_folder(root, "My Project")
    path, manifest = project_file.ensure_project_file(
        root,
        db_path=root / "xanylabeling.db",
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version="4.3.2+fork.129",
        now="2026-12-28T09:00:00Z",
    )
    assert path == root / "dataset.xalp"
    assert path.is_file()
    data = _read(path)
    assert data == {
        "format_version": 1,
        "project_uuid": dataset["uuid"],
        "name": "My Project",
        "database": "xanylabeling.db",
        "app_version": "4.3.2+fork.129",
        "created_at": "2026-12-28T09:00:00Z",
        "updated_at": "2026-12-28T09:00:00Z",
    }
    assert manifest == data
    # Valid JSON with a trailing newline, UTF-8.
    assert path.read_bytes().endswith(b"\n")


def test_ensure_project_file_is_idempotent_and_preserves_created_at(tmp_path):
    root = tmp_path / "dataset"
    _database, _repository, dataset = make_dataset_folder(root)
    first_path, _ = project_file.ensure_project_file(
        root,
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version="4.3.2+fork.129",
        now="2026-12-28T09:00:00Z",
    )
    first_bytes = first_path.read_bytes()
    mtime = first_path.stat().st_mtime_ns
    second_path, second_manifest = project_file.ensure_project_file(
        root,
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version="4.3.2+fork.129",
        now="2026-12-29T10:00:00Z",
    )
    assert second_path == first_path
    assert second_path.read_bytes() == first_bytes
    assert second_path.stat().st_mtime_ns == mtime
    assert second_manifest["created_at"] == "2026-12-28T09:00:00Z"
    assert second_manifest["updated_at"] == "2026-12-28T09:00:00Z"


def test_ensure_project_file_repairs_corrupt_or_stale_manifest(tmp_path):
    root = tmp_path / "dataset"
    _database, _repository, dataset = make_dataset_folder(root, "Renamed")
    project = root / "dataset.xalp"

    # Corrupt JSON: rewritten from scratch.
    project.write_text("{not json", encoding="utf-8")
    path, manifest = project_file.ensure_project_file(
        root,
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version="4.3.2+fork.129",
        now="2026-12-28T09:00:00Z",
    )
    assert path == project
    assert _read(path) == manifest
    assert manifest["name"] == "Renamed"

    # Missing fields / stale database / stale version: repaired, created_at
    # kept, unknown extra keys preserved.
    project.write_text(
        json.dumps(
            {
                "format_version": 0,
                "project_uuid": "old-uuid",
                "name": "Old Name",
                "database": "old.db",
                "created_at": "2026-01-01T00:00:00Z",
                "custom_field": {"keep": True},
            }
        ),
        encoding="utf-8",
    )
    path, manifest = project_file.ensure_project_file(
        root,
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version="4.3.2+fork.129",
        now="2026-12-28T09:00:00Z",
    )
    data = _read(path)
    assert data["format_version"] == 1
    assert data["project_uuid"] == dataset["uuid"]
    assert data["name"] == "Renamed"
    assert data["database"] == "xanylabeling.db"
    assert data["app_version"] == "4.3.2+fork.129"
    assert data["created_at"] == "2026-01-01T00:00:00Z"
    assert data["updated_at"] == "2026-12-28T09:00:00Z"
    assert data["custom_field"] == {"keep": True}
    assert manifest == data

    # Non-object JSON is also repaired.
    project.write_text("[]", encoding="utf-8")
    path, _manifest = project_file.ensure_project_file(
        root,
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version="4.3.2+fork.129",
        now="2026-12-28T09:00:00Z",
    )
    assert path == project
    assert _read(path)["name"] == "Renamed"


def test_ensure_project_file_reuses_existing_custom_name(tmp_path):
    root = tmp_path / "dataset"
    _database, _repository, dataset = make_dataset_folder(root)
    custom = root / "custom-project.xalp"
    custom.write_text("{}", encoding="utf-8")
    path, _manifest = project_file.ensure_project_file(
        root,
        name=dataset["name"],
        uuid_value=dataset["uuid"],
        app_version="4.3.2+fork.129",
        now="2026-12-28T09:00:00Z",
    )
    assert path == custom
    # No duplicate <folder>.xalp is created.
    assert project_file.find_project_file(root) == custom
    assert not (root / "dataset.xalp").exists()


def test_find_project_file_prefers_folder_name(tmp_path):
    root = tmp_path / "dataset"
    root.mkdir()
    (root / "aaa.xalp").write_text("{}", encoding="utf-8")
    assert project_file.find_project_file(root) == root / "aaa.xalp"
    preferred = root / "dataset.xalp"
    preferred.write_text("{}", encoding="utf-8")
    assert project_file.find_project_file(root) == preferred
    assert project_file.find_project_file(tmp_path / "missing") is None


def test_resolve_project_directory_and_cli_normalization(tmp_path):
    root = tmp_path / "dataset"
    root.mkdir()
    project = root / "dataset.xalp"
    project.write_text("{}", encoding="utf-8")
    assert project_file.resolve_project_directory(project) == root.resolve()
    assert project_file.resolve_project_directory(root) == root.resolve()
    missing_project = root / "missing.xalp"
    assert project_file.resolve_project_directory(missing_project) == root.resolve()

    assert project_file.normalize_cli_argv(
        ["app.py", str(project), "--work-dir", "x"]
    ) == ["app.py", "--filename", str(project), "--work-dir", "x"]
    assert project_file.normalize_cli_argv(
        ["app.py", "--filename", str(project)]
    ) == ["app.py", "--filename", str(project)]
    assert project_file.normalize_cli_argv(["app.py", "version"]) == [
        "app.py",
        "version",
    ]
    assert project_file.normalize_cli_argv(["app.py", "--help"]) == [
        "app.py",
        "--help",
    ]
    assert project_file.normalize_cli_argv(["app.py", "--filename", "a.png"]) == [
        "app.py",
        "--filename",
        "a.png",
    ]


def test_ensure_project_file_rejects_missing_folder_and_outside_database(
    tmp_path,
):
    with pytest.raises(project_file.ProjectFileError):
        project_file.ensure_project_file(tmp_path / "missing")
    root = tmp_path / "dataset"
    root.mkdir()
    with pytest.raises(project_file.ProjectFileError):
        project_file.ensure_project_file(
            root, db_path=tmp_path / "elsewhere.db", app_version="x"
        )


def test_association_command_and_entries(tmp_path):
    root = tmp_path / "dataset"
    root.mkdir()
    project = root / "dataset.xalp"
    project.write_text("{}", encoding="utf-8")

    python = tmp_path / "env" / "python.exe"
    app_script = tmp_path / "repo" / "anylabeling" / "app.py"
    command = xalp_association.build_open_command(
        python_executable=python,
        app_path=app_script,
        project_arg=str(project),
    )
    assert command == (
        f'"{python.resolve()}" "{app_script.resolve()}" "{project}"'
    )
    # Source mode uses pythonw.exe when it sits next to python.exe.
    pythonw = python.with_name("pythonw.exe")
    pythonw.parent.mkdir(parents=True)
    pythonw.write_text("", encoding="utf-8")
    command = xalp_association.build_open_command(
        python_executable=python,
        app_path=app_script,
    )
    assert command == (
        f'"{pythonw.resolve()}" "{app_script.resolve()}" "%1"'
    )

    exe = tmp_path / "X-AnyLabeling.exe"
    assert xalp_association.build_open_command(executable=exe) == (
        f'"{exe.resolve()}" "%1"'
    )

    entries = xalp_association.association_registry_entries(command)
    assert entries[".xalp"][""] == xalp_association.PROGRAM_ID
    assert entries[".xalp"]["Content Type"] == (
        xalp_association.PROJECT_CONTENT_TYPE
    )
    assert entries[xalp_association.PROGRAM_ID][""] == (
        xalp_association.PROGRAM_NAME
    )
    command_key = (
        xalp_association.PROGRAM_ID + "\\shell\\open\\command"
    )
    assert entries[command_key][""] == command

    icon = xalp_association.build_default_icon(
        python_executable=python,
        app_path=app_script,
    )
    assert icon == (
        f'"{app_script.parent / "resources" / "images" / "icon.ico"}",0'
    )
    assert xalp_association.build_default_icon(executable=exe) == (
        f'"{exe.resolve()}",0'
    )
    with_icon = xalp_association.association_registry_entries_with_icon(
        command, icon
    )
    assert with_icon[
        xalp_association.PROGRAM_ID + "\\DefaultIcon"
    ][""] == icon


class _FakeKey:
    def __init__(self, registry, path):
        self.registry = registry
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class _FakeWinreg:
    """Minimal in-memory HKCU store to exercise register/unregister."""

    HKEY_CURRENT_USER = object()
    KEY_WRITE = 1
    KEY_ALL_ACCESS = 2
    REG_SZ = 1

    def __init__(self):
        self.store = {}

    def CreateKeyEx(self, _key, sub_key, reserved=0, access=0):
        self.store.setdefault(sub_key, {})
        return _FakeKey(self, sub_key)

    def OpenKey(self, _key, sub_key, reserved=0, access=0):
        if sub_key not in self.store:
            raise OSError("missing key")
        return _FakeKey(self, sub_key)

    def SetValueEx(self, key, name, reserved, value_type, value):
        self.store[key.path][name] = value

    def QueryValueEx(self, key, name):
        values = self.store.get(key.path, {})
        if name not in values:
            raise OSError("missing value")
        return values[name], self.REG_SZ

    def DeleteKey(self, _key, sub_key):
        if sub_key not in self.store:
            raise OSError("missing key")
        prefix = sub_key + "\\"
        if any(name.startswith(prefix) for name in self.store):
            raise OSError("key has subkeys")
        del self.store[sub_key]

    def DeleteKeyEx(self, _key, sub_key, access=0, reserved=0):
        prefix = sub_key + "\\"
        removed = False
        for name in list(self.store):
            if name == sub_key or name.startswith(prefix):
                del self.store[name]
                removed = True
        if not removed:
            raise OSError("missing key")


def test_register_and_unregister_file_association_with_fake_registry(
    tmp_path, monkeypatch
):
    fake = _FakeWinreg()
    monkeypatch.setattr(xa := xalp_association, "_winreg_module", lambda: fake)
    python = tmp_path / "python.exe"
    script = tmp_path / "app.py"
    command = xa.register_file_association(
        python_executable=python,
        app_path=script,
    )
    assert command == (
        f'"{python.resolve()}" "{script.resolve()}" "%1"'
    )
    base = "Software\\Classes\\"
    assert fake.store[base + ".xalp"][""] == xa.PROGRAM_ID
    assert fake.store[
        base + xa.PROGRAM_ID + "\\shell\\open\\command"
    ][""] == command
    assert base + xa.PROGRAM_ID + "\\DefaultIcon" in fake.store
    status = xa.association_status()
    assert status["supported"] is True
    assert status["registered"] is True
    assert status["command"] == command

    assert xa.unregister_file_association() is True
    assert base + ".xalp" not in fake.store
    assert not any(
        key.startswith(base + xa.PROGRAM_ID) for key in fake.store
    )
    assert xa.unregister_file_association() is False


def test_unregister_leaves_another_programs_xalp_association(
    monkeypatch,
):
    fake = _FakeWinreg()
    base = "Software\\Classes\\"
    fake.store[base + ".xalp"] = {"": "Other.Program"}
    fake.store[base + xalp_association.PROGRAM_ID] = {"": "stale"}
    monkeypatch.setattr(
        xalp_association, "_winreg_module", lambda: fake
    )
    assert xalp_association.unregister_file_association() is True
    assert fake.store[base + ".xalp"][""] == "Other.Program"
    assert base + xalp_association.PROGRAM_ID not in fake.store
