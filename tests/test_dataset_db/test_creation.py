"""Empty dataset creation service (fork.101)."""

from __future__ import annotations

from anylabeling.services.dataset.connection import (
    DATABASE_FILENAME,
    DatasetDatabase,
)
from anylabeling.services.dataset.creation import (
    DatasetCreationError,
    create_empty_dataset,
)
from anylabeling.services.dataset.repository import DatasetRepository


def test_create_empty_dataset_in_empty_folder(dataset_tmp):
    folder = dataset_tmp / "empty"
    folder.mkdir()
    created = create_empty_dataset(folder, app_version="4.3.2+fork.101")
    assert created == str(folder.resolve())
    database_path = folder / DATABASE_FILENAME
    assert database_path.is_file()
    database = DatasetDatabase.open(database_path)
    try:
        repository = DatasetRepository(database)
        assert repository.dataset()["name"] == "empty"
        assert repository.list_images() == []
    finally:
        database.close()


def test_create_empty_dataset_rejects_non_empty_folder(dataset_tmp):
    folder = dataset_tmp / "nonempty"
    folder.mkdir()
    (folder / "note.txt").write_text("keep", encoding="utf-8")
    try:
        create_empty_dataset(folder)
    except DatasetCreationError as error:
        assert error.code == "not_empty"
    else:  # pragma: no cover - failure message below
        raise AssertionError("non-empty folder must be rejected")
    assert not (folder / DATABASE_FILENAME).exists()
    assert (folder / "note.txt").read_text(encoding="utf-8") == "keep"


def test_create_empty_dataset_rejects_existing_database(dataset_tmp):
    folder = dataset_tmp / "existing"
    folder.mkdir()
    create_empty_dataset(folder)
    try:
        create_empty_dataset(folder)
    except DatasetCreationError as error:
        assert error.code == "dataset_exists"
    else:  # pragma: no cover - failure message below
        raise AssertionError("existing dataset must not be overwritten")


def test_create_empty_dataset_allows_non_image_files_for_open_path(
    dataset_tmp,
):
    folder = dataset_tmp / "no-images"
    folder.mkdir()
    (folder / "readme.txt").write_text("hello", encoding="utf-8")
    created = create_empty_dataset(folder, require_empty=False)
    assert created == str(folder.resolve())
    assert (folder / DATABASE_FILENAME).is_file()
    assert (folder / "readme.txt").read_text(encoding="utf-8") == "hello"
