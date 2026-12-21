"""Create empty dataset containers (fork.101).

An empty dataset is a valid database (one ``dataset`` row, zero images).
Creation is kept separate from the merge service so the labeling window,
dataset center and folder-open path share one implemented rule.
"""

from __future__ import annotations

from pathlib import Path

from .connection import DATABASE_FILENAME, DatasetDatabase
from .errors import DatasetError


class DatasetCreationError(DatasetError):
    """Raised when an empty dataset cannot be created."""

    def __init__(self, message="", code=""):
        super().__init__(message)
        self.code = code


def create_empty_dataset(
    folder,
    *,
    name: str = "",
    app_version: str = "",
    require_empty: bool = True,
) -> str:
    """Create ``<folder>/xanylabeling.db`` without images.

    ``require_empty=True`` is used by the explicit "new empty dataset"
    action; the folder-open path passes ``False`` because a directory may
    contain non-image files while still being opened as an empty dataset.
    Existing databases are never overwritten.
    """

    folder_path = Path(folder)
    if not folder_path.exists():
        raise DatasetCreationError(
            f"folder does not exist: {folder}", code="missing"
        )
    if not folder_path.is_dir():
        raise DatasetCreationError(
            f"not a folder: {folder}", code="not_folder"
        )
    database_path = folder_path / DATABASE_FILENAME
    if database_path.exists():
        raise DatasetCreationError(
            f"dataset database already exists: {database_path}",
            code="dataset_exists",
        )
    try:
        entries = list(folder_path.iterdir())
    except OSError as error:
        raise DatasetCreationError(
            f"cannot read folder {folder_path}: {error}", code="unreadable"
        ) from error
    if require_empty and entries:
        raise DatasetCreationError(
            f"folder is not empty: {folder_path}", code="not_empty"
        )
    try:
        database = DatasetDatabase.create(
            database_path,
            name=name or folder_path.name or "dataset",
            app_version=app_version,
        )
        database.close()
    except Exception as error:  # noqa: BLE001 - surfaced to the operator
        try:
            for suffix in ("", "-wal", "-shm"):
                candidate = Path(str(database_path) + suffix)
                if candidate.exists():
                    candidate.unlink()
        except OSError:
            pass
        raise DatasetCreationError(
            f"cannot create dataset: {error}", code="create_failed"
        ) from error
    return str(folder_path.resolve())
