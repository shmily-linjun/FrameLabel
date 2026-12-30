"""Opening, creating and transacting a dataset SQLite database.

The database lives at ``<dataset root>/xanylabeling.db``.  This module only
owns connection-level concerns: PRAGMAs, schema version/application id,
transactions and online backup.  Table-level rules live in
:mod:`anylabeling.services.dataset.repository`.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Sequence
from uuid import uuid4

from .errors import DatasetError, DatasetNotFoundError
from .schema import (
    APPLICATION_ID,
    EVALUATION_MODEL_DDL,
    SCHEMA_SQL,
    SCHEMA_VERSION,
    TAG_GROUP_DDL,
)

DATABASE_FILENAME = "xanylabeling.db"
SCHEMA_DESCRIPTION = (
    "schema v7：增加 tag_group 单选图片属性（标签组）定义表"
)
MIGRATION_DESCRIPTIONS = {
    2: "image_file.content_sha256：文件内容 SHA-256，用于精确去重",
    3: "category.status/updated_by：类别启用状态（替代 in_class_list）",
    4: "evaluation_run/evaluation_image/evaluation_prediction：模型评估结果（与标注对象分表）",
    5: "image_file.state + image_state_audit：图级 triage 状态机与只追加审计（旧库有内容回填 labeling）",
    6: "evaluation_model：数据集评估模型列表（含 precision 与参数快照 config_json）",
    7: "tag_group：单选图片属性（标签组）定义（属性值仍存 image_tag）",
}

# -- schema v5: image-level triage state + append-only audit -----------------
_V5_ALTER_STATE = (
    "ALTER TABLE image_file ADD COLUMN state TEXT NOT NULL DEFAULT "
    "'unlabeled' CHECK (state IN ('unlabeled', 'labeling', 'review', "
    "'finalized', 'rejected'))"
)
_V5_BACKFILL_STATE = (
    "UPDATE image_file SET state = 'labeling' WHERE "
    "EXISTS (SELECT 1 FROM annotation_object o "
    "WHERE o.image_id = image_file.id AND o.is_deleted = 0) "
    "OR EXISTS (SELECT 1 FROM image_tag t WHERE t.image_id = image_file.id) "
    "OR EXISTS (SELECT 1 FROM object_relation r "
    "WHERE r.image_id = image_file.id) "
    "OR description <> '' "
    "OR (CASE WHEN json_valid(flags_json) THEN "
    "json_type(flags_json) = 'object' AND "
    "EXISTS (SELECT 1 FROM json_each(flags_json)) ELSE 0 END)"
)
_V5_AUDIT_TABLE = (
    "CREATE TABLE image_state_audit ("
    "id INTEGER PRIMARY KEY, "
    "image_id INTEGER NOT NULL, "
    "rel_path TEXT NOT NULL DEFAULT '', "
    "from_state TEXT NOT NULL DEFAULT '' CHECK (from_state IN ('', "
    "'unlabeled', 'labeling', 'review', 'finalized', 'rejected')), "
    "to_state TEXT NOT NULL CHECK (to_state IN ('unlabeled', 'labeling', "
    "'review', 'finalized', 'rejected')), "
    "editor TEXT NOT NULL DEFAULT '', "
    "reason TEXT NOT NULL DEFAULT '', "
    "source TEXT NOT NULL DEFAULT '', "
    "created_at TEXT NOT NULL DEFAULT "
    "(strftime('%Y-%m-%dT%H:%M:%fZ', 'now')))"
)
_V5_AUDIT_INDEXES = (
    "CREATE INDEX ix_image_state_audit_image "
    "ON image_state_audit(image_id, id)",
    "CREATE INDEX ix_image_state_audit_created "
    "ON image_state_audit(created_at)",
)
MIGRATIONS = {
    2: (
        "ALTER TABLE image_file ADD COLUMN content_sha256 TEXT NOT NULL "
        "DEFAULT ''",
        "CREATE INDEX IF NOT EXISTS ix_image_file_sha ON image_file("
        "dataset_id, content_sha256) WHERE is_deleted = 0",
    ),
    3: (
        "ALTER TABLE category ADD COLUMN status TEXT NOT NULL DEFAULT "
        "'enabled' CHECK (status IN ('enabled', 'reserved', 'disabled'))",
        "ALTER TABLE category ADD COLUMN updated_by TEXT NOT NULL DEFAULT ''",
        "UPDATE category SET status = 'disabled' WHERE in_class_list = 0",
        "ALTER TABLE category DROP COLUMN in_class_list",
    ),
    4: (
        "CREATE TABLE evaluation_run ("
        "id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE, "
        "model_key TEXT NOT NULL, model_name TEXT NOT NULL DEFAULT '', "
        "model_type TEXT NOT NULL DEFAULT '', model_path TEXT NOT NULL DEFAULT '', "
        "classes_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(classes_json)), "
        "params_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(params_json)), "
        "match_params_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(match_params_json)), "
        "snapshot_hash TEXT NOT NULL DEFAULT '', image_count INTEGER NOT NULL DEFAULT 0, "
        "status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'completed', 'failed', 'cancelled')), "
        "error TEXT NOT NULL DEFAULT '', metrics_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metrics_json)), "
        "app_version TEXT NOT NULL DEFAULT '', "
        "started_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')), "
        "finished_at TEXT, duration_ms REAL NOT NULL DEFAULT 0, "
        "model_load_ms REAL NOT NULL DEFAULT 0)",
        "CREATE INDEX ix_evaluation_run_model ON evaluation_run(model_key, id)",
        "CREATE INDEX ix_evaluation_run_status ON evaluation_run(status)",
        "CREATE TABLE evaluation_image ("
        "run_id INTEGER NOT NULL REFERENCES evaluation_run(id) ON DELETE CASCADE, "
        "image_id INTEGER NOT NULL REFERENCES image_file(id) ON DELETE CASCADE, "
        "status TEXT NOT NULL DEFAULT 'completed' CHECK (status IN ('completed', 'failed')), "
        "error TEXT NOT NULL DEFAULT '', object_count INTEGER NOT NULL DEFAULT 0, "
        "duration_ms REAL NOT NULL DEFAULT 0, "
        "result_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(result_json)), "
        "PRIMARY KEY (run_id, image_id)) WITHOUT ROWID",
        "CREATE TABLE evaluation_prediction ("
        "run_id INTEGER NOT NULL REFERENCES evaluation_run(id) ON DELETE CASCADE, "
        "image_id INTEGER NOT NULL REFERENCES image_file(id) ON DELETE CASCADE, "
        "sort_index INTEGER NOT NULL, label TEXT NOT NULL DEFAULT '', score REAL, "
        "shape_type TEXT NOT NULL DEFAULT '', "
        "payload_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(payload_json)), "
        "PRIMARY KEY (run_id, image_id, sort_index)) WITHOUT ROWID",
        "CREATE INDEX ix_evaluation_prediction_image ON evaluation_prediction(image_id)",
    ),
    5: (
        _V5_ALTER_STATE,
        _V5_BACKFILL_STATE,
        _V5_AUDIT_TABLE,
        *_V5_AUDIT_INDEXES,
    ),
    7: (
        TAG_GROUP_DDL.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1),
    ),
}


def _table_names(connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def _column_names(connection, table: str) -> set[str]:
    try:
        return {
            row[1]
            for row in connection.execute(f"PRAGMA table_info({table})")
        }
    except sqlite3.Error:
        return set()


def _v5_backfill_statement(connection, tables: set[str]) -> str | None:
    """Return the content backfill UPDATE for the tables that actually exist.

    Real v4 databases always have the full content tables, so this produces
    the same condition set as :data:`_V5_BACKFILL_STATE`.  Hand-built legacy
    fixtures may only carry part of the schema; the backfill then only looks
    at what is present instead of failing the whole migration.
    """

    conditions: list[str] = []
    object_columns = _column_names(connection, "annotation_object")
    if "annotation_object" in tables and {"image_id", "is_deleted"} <= object_columns:
        conditions.append(
            "EXISTS (SELECT 1 FROM annotation_object o "
            "WHERE o.image_id = image_file.id AND o.is_deleted = 0)"
        )
    if "image_tag" in tables and "image_id" in _column_names(
        connection, "image_tag"
    ):
        conditions.append(
            "EXISTS (SELECT 1 FROM image_tag t "
            "WHERE t.image_id = image_file.id)"
        )
    if "object_relation" in tables and "image_id" in _column_names(
        connection, "object_relation"
    ):
        conditions.append(
            "EXISTS (SELECT 1 FROM object_relation r "
            "WHERE r.image_id = image_file.id)"
        )
    image_columns = _column_names(connection, "image_file")
    if "description" in image_columns:
        conditions.append("description <> ''")
    if "flags_json" in image_columns:
        conditions.append(
            "(CASE WHEN json_valid(flags_json) THEN "
            "json_type(flags_json) = 'object' AND "
            "EXISTS (SELECT 1 FROM json_each(flags_json)) ELSE 0 END)"
        )
    if not conditions:
        return None
    return (
        "UPDATE image_file SET state = 'labeling' WHERE "
        + " OR ".join(conditions)
    )


def _apply_v5_migration(connection) -> None:
    """Apply schema v5 (ALTER + content backfill + audit table/indexes).

    The ALTER/backfill pair is guarded by the tables and columns actually
    present, so a minimal legacy fixture still upgrades while a full v4
    database gets exactly the canonical backfill from ``MIGRATIONS[5]``.
    """

    tables = _table_names(connection)
    if "image_file" in tables and "state" not in _column_names(
        connection, "image_file"
    ):
        connection.execute(_V5_ALTER_STATE)
        backfill = _v5_backfill_statement(connection, tables)
        if backfill:
            connection.execute(backfill)
    connection.execute(
        _V5_AUDIT_TABLE.replace(
            "CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1
        )
    )
    for statement in _V5_AUDIT_INDEXES:
        connection.execute(
            statement.replace(
                "CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1
            )
        )


def _apply_v6_migration(connection) -> None:
    """Apply schema v6 (pure additive evaluation_model table)."""

    connection.execute(
        EVALUATION_MODEL_DDL.replace(
            "CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1
        )
    )


def _apply_migration(connection, version: int) -> None:
    if version == 5:
        _apply_v5_migration(connection)
        return
    if version == 6:
        _apply_v6_migration(connection)
        return
    for statement in MIGRATIONS[version]:
        connection.execute(statement)


def _migrate_dataset(connection, from_version: int) -> None:
    """Apply missing schema migrations in one transaction."""

    connection.execute("BEGIN")
    try:
        for version in range(from_version + 1, SCHEMA_VERSION + 1):
            _apply_migration(connection, version)
            connection.execute(f"PRAGMA user_version = {version}")
            connection.execute(
                "INSERT INTO schema_migration (version, description) "
                "VALUES (?, ?)",
                (version, MIGRATION_DESCRIPTIONS[version]),
            )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise


class DatasetDatabase:
    """A SQLite connection bound to one dataset."""

    def __init__(self, path: Path, connection: sqlite3.Connection, read_only: bool):
        self.path = Path(path)
        self.connection = connection
        self.read_only = read_only
        self._transaction_depth = 0

    # -- lifecycle ---------------------------------------------------------
    @classmethod
    def create(
        cls,
        path: str | Path,
        *,
        name: str = "",
        task: str = "",
        description: str = "",
        app_version: str = "",
    ) -> "DatasetDatabase":
        """Create a new dataset database.

        An existing non-empty file is rejected; the caller must choose
        ``open`` (or delete the file explicitly) instead of silently
        overwriting a dataset.
        """

        target = Path(path)
        if target.exists() and target.stat().st_size > 0:
            raise DatasetError(f"dataset database already exists: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)

        connection = sqlite3.connect(str(target), isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.executescript(SCHEMA_SQL)
            connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.execute("BEGIN")
            connection.execute(
                "INSERT INTO dataset (uuid, name, description, task, app_version) "
                "VALUES (?, ?, ?, ?, ?)",
                (uuid4().hex, name, description, task, app_version),
            )
            connection.execute(
                "INSERT INTO schema_migration (version, description) VALUES (?, ?)",
                (SCHEMA_VERSION, SCHEMA_DESCRIPTION),
            )
            connection.execute("COMMIT")
        except Exception:
            connection.close()
            raise
        database = cls(target, connection, False)
        database.schema_version = SCHEMA_VERSION
        return database

    @classmethod
    def open_for_reading(
        cls,
        path: str | Path,
        *,
        immutable: bool = False,
        fallback_writable: bool = True,
    ) -> "DatasetDatabase":
        """Open for reading, falling back to a normal connection.

        A WAL database that is currently written by the labeling window (or
        another process) can refuse the ``mode=ro`` URI; the fallback keeps
        read-only callers (overview, registry validation, merge sources)
        working instead of reporting a false "cannot open" error.

        ``immutable=True`` is for side-effect-free snapshots such as the
        startup inbox reminder: when the WAL is absent or empty the file is
        opened with SQLite's ``immutable=1`` flag, so no ``-wal``/``-shm``
        sidecar is created or touched.  If the WAL holds uncheckpointed data
        the normal read-only path is used so the snapshot is not stale.

        ``fallback_writable=False`` keeps strict read-only callers (the inbox
        reminder) from opening a non-migrated or corrupt file read-write: the
        open error is raised instead of risking a file/schema modification.
        """

        target = Path(path)
        if immutable and not cls._wal_has_data(target):
            try:
                return cls.open(target, read_only=True, immutable=True)
            except Exception:
                pass
        try:
            return cls.open(path, read_only=True)
        except Exception:
            if not fallback_writable:
                raise
            return cls.open(path)

    @staticmethod
    def _wal_has_data(path: Path) -> bool:
        try:
            wal = Path(str(path) + "-wal")
            return wal.is_file() and wal.stat().st_size > 0
        except OSError:
            # Conservative: let the normal read-only path decide.
            return True

    @classmethod
    def open(
        cls,
        path: str | Path,
        *,
        read_only: bool = False,
        immutable: bool = False,
    ) -> "DatasetDatabase":
        target = Path(path)
        if not target.is_file():
            raise DatasetNotFoundError(f"dataset database not found: {target}")
        if read_only:
            uri = target.resolve().as_uri() + (
                "?mode=ro&immutable=1" if immutable else "?mode=ro"
            )
            connection = sqlite3.connect(uri, uri=True, isolation_level=None)
        else:
            connection = sqlite3.connect(str(target), isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            if not read_only:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = NORMAL")
            application_id = connection.execute(
                "PRAGMA application_id"
            ).fetchone()[0]
            if application_id != APPLICATION_ID:
                raise DatasetError(
                    "not a dataset database (application_id="
                    f"{application_id}, expected {APPLICATION_ID})"
                )
            user_version = connection.execute(
                "PRAGMA user_version"
            ).fetchone()[0]
            if user_version > SCHEMA_VERSION:
                raise DatasetError(
                    "dataset database is newer than this application "
                    f"(user_version={user_version}, supported={SCHEMA_VERSION})"
                )
            if user_version == 0:
                raise DatasetError("dataset database has no schema version")
            if not read_only and user_version < SCHEMA_VERSION:
                _migrate_dataset(connection, user_version)
        except Exception:
            connection.close()
            raise
        database = cls(target, connection, read_only)
        database.schema_version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]
        return database

    def has_column(self, table: str, column: str) -> bool:
        """Return True when ``table`` has ``column`` (old DBs may not)."""

        return any(
            row["name"] == column
            for row in self.query(f"PRAGMA table_info({table})")
        )

    def close(self) -> None:
        if self.connection is None:
            return
        try:
            if not self.read_only:
                self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        self.connection.close()
        self.connection = None

    def __enter__(self) -> "DatasetDatabase":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    # -- transactions / helpers -------------------------------------------
    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run a write transaction, nesting as a no-op."""

        if self.read_only:
            raise DatasetError("dataset database is read-only")
        if self._transaction_depth:
            self._transaction_depth += 1
            try:
                yield self.connection
            finally:
                self._transaction_depth -= 1
            return
        self.connection.execute("BEGIN IMMEDIATE")
        self._transaction_depth = 1
        try:
            yield self.connection
        except Exception:
            self.connection.execute("ROLLBACK")
            raise
        else:
            self.connection.execute("COMMIT")
        finally:
            self._transaction_depth = 0

    def execute(self, sql: str, parameters: Sequence[object] = ()) -> sqlite3.Cursor:
        return self.connection.execute(sql, parameters)

    def query(self, sql: str, parameters: Sequence[object] = ()) -> list[sqlite3.Row]:
        return self.connection.execute(sql, parameters).fetchall()

    def query_one(
        self, sql: str, parameters: Sequence[object] = ()
    ) -> sqlite3.Row | None:
        return self.connection.execute(sql, parameters).fetchone()

    def data_version(self) -> int:
        """Return SQLite's per-connection change counter.

        ``PRAGMA data_version`` changes when another connection commits to
        the database file; read-only viewers use it to detect edits made by
        the writer window without polling the dataset tables.
        """

        row = self.connection.execute("PRAGMA data_version").fetchone()
        return int(row[0]) if row is not None else 0

    def table_counts(self) -> dict[str, int]:
        tables = (
            "dataset",
            "category",
            "image_file",
            "annotation_object",
            "image_tag",
            "object_relation",
            "import_session",
            "schema_migration",
            "evaluation_run",
            "evaluation_image",
            "evaluation_prediction",
            "image_state_audit",
            "evaluation_model",
        )
        return {
            table: self.connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in tables
        }

    # -- backup ------------------------------------------------------------
    def backup_to(self, target: str | Path) -> Path:
        """Create a consistent online backup (includes WAL content)."""

        destination = Path(target)
        if destination.exists():
            raise DatasetError(f"backup target already exists: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if self.read_only:
            raise DatasetError("cannot back up a read-only connection")
        self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        try:
            self.connection.execute("VACUUM INTO ?", (str(destination),))
        except sqlite3.Error:
            if destination.exists():
                destination.unlink()
            backup = sqlite3.connect(str(destination))
            try:
                self.connection.backup(backup)
            finally:
                backup.close()
        return destination
