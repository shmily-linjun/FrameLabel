"""One entry point for the dataset the training window loads.

The window used to know two storage APIs: it called ``inspect_dataset()`` for a
``data.yaml`` and, in database mode, opened ``DatasetDatabase`` +
``DatasetRepository`` itself.  That made the *view* depend on the storage
layer, and a second training dialog would have had to copy the code.

:func:`open_dataset_source` hides the difference: it returns a
:class:`DatasetSource` carrying the framework-neutral snapshot, and the caller
never sees a storage API.  Errors are reported as a machine-readable
``error_kind`` because the kernel carries no translation (the dialog maps the
kind to a translated message, per the i18n rules in ``docs/开始.md``).
"""

from __future__ import annotations

import os

from .contract import DatasetSnapshot
from .readers.database import locate_dataset_database, snapshot_from_repository
from .readers.yolo import inspect_dataset

#: ``DatasetSource.error_kind`` values.
ERROR_NONE = ""
ERROR_MISSING_DATABASE = "missing_database"
ERROR_OPEN_FAILED = "open_failed"
ERROR_EMPTY_PATH = "empty_path"


class DatasetSource:
    """An opened dataset source; ``close()`` releases the database handle.

    ``repository``/``database`` stay private to the kernel: the staging code
    needs the repository, the window only needs ``snapshot``.
    """

    def __init__(
        self,
        mode: str,
        snapshot: DatasetSnapshot,
        repository=None,
        database=None,
        error_kind: str = ERROR_NONE,
    ):
        self.mode = mode
        self.snapshot = snapshot
        self.repository = repository
        self.database = database
        self.error_kind = error_kind

    @property
    def ok(self) -> bool:
        return self.error_kind == ERROR_NONE and self.snapshot.ok

    def close(self) -> None:
        database = self.database
        self.database = None
        self.repository = None
        if database is not None:
            database.close()

    def __enter__(self) -> "DatasetSource":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


def open_dataset_source(
    path: str, mode: str = "yaml", force: bool = False
) -> DatasetSource:
    """Open ``path`` as a ``"yaml"``/``"imagefolder"`` or ``"database"`` source.

    ``force`` only affects the disk reader's snapshot cache; the database
    snapshot is always read live.
    """

    text = str(path or "").strip()
    if not text:
        return DatasetSource(
            mode=mode,
            snapshot=DatasetSnapshot(error="Dataset path is empty"),
            error_kind=ERROR_EMPTY_PATH,
        )
    if mode != "database":
        return DatasetSource(
            mode=mode, snapshot=inspect_dataset(text, force=force)
        )

    database_path = locate_dataset_database(text)
    if database_path is None:
        return DatasetSource(
            mode="database",
            snapshot=DatasetSnapshot(source=text),
            error_kind=ERROR_MISSING_DATABASE,
        )
    database = None
    try:
        from ...dataset.connection import DatasetDatabase
        from ...dataset.repository import DatasetRepository

        database = DatasetDatabase.open_for_reading(database_path)
        repository = DatasetRepository(database)
        snapshot = snapshot_from_repository(repository)
    except Exception as error:  # noqa: BLE001 - surfaced to the operator
        if database is not None:
            database.close()
        return DatasetSource(
            mode="database",
            snapshot=DatasetSnapshot(
                source=os.path.abspath(database_path), error=str(error)
            ),
            error_kind=ERROR_OPEN_FAILED,
        )
    return DatasetSource(
        mode="database",
        snapshot=snapshot,
        repository=repository,
        database=database,
    )
