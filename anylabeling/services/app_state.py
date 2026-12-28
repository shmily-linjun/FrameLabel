"""Machine-scoped application state database (fork.53).

One SQLite file per user holds the operator accounts, the known-dataset
registry, the registry audit events, the inbox transfer ledger (T31) and the
training run / image lineage audit (T33, fork.121).  Before fork.53 the file
was called ``operators.db``; it was renamed to ``platform.db`` because it now
stores dataset state as well (see
:mod:`anylabeling.services.identity.session` for the path and the migration of
the old file).

The training lineage tables live here - not in a dataset database - because a
run may be trained from a data.yaml, a classification folder or a materialized
dataset-database view, and the run record must survive later dataset edits and
deletions.  They are an append-only audit: there is no cleanup/delete API.

The schema version is stored as text in ``meta.schema_version`` (not
``PRAGMA user_version``).  Every statement is idempotent
(``CREATE ... IF NOT EXISTS``), so an existing pre-fork.53 database is upgraded
in place: the ``operator`` and ``meta`` tables stay untouched and the new
registry, ledger and training-lineage tables are added.
"""

from __future__ import annotations

import sqlite3

#: Bumped when the app-state schema changes.  ``"2"`` added the dataset
#: registry and its audit table (fork.53); ``"3"`` added the inbox transfer
#: ledger (T31, design doc §4.2.4); ``"4"`` added the training run / image
#: lineage tables (T33, fork.121).
APP_SCHEMA_VERSION = "4"

APP_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS operator (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        password_salt TEXT NOT NULL,
        password_iterations INTEGER NOT NULL,
        is_admin INTEGER NOT NULL DEFAULT 0,
        disabled INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS dataset_registry (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uuid TEXT NOT NULL UNIQUE,
        db_path TEXT NOT NULL,
        display_name TEXT NOT NULL DEFAULT '',
        root_path TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'active'
            CHECK (state IN ('active', 'missing', 'deleted')),
        delete_mode TEXT NOT NULL DEFAULT '',
        backup_path TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        last_opened_at TEXT NOT NULL DEFAULT '',
        last_opened_by INTEGER REFERENCES operator(id) ON DELETE SET NULL,
        deleted_at TEXT NOT NULL DEFAULT '',
        deleted_by INTEGER REFERENCES operator(id) ON DELETE SET NULL
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS ux_dataset_registry_path
        ON dataset_registry(db_path COLLATE NOCASE)
    """,
    """
    CREATE TABLE IF NOT EXISTS dataset_registry_event (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        registry_id INTEGER,
        uuid TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL,
        operator_id INTEGER REFERENCES operator(id) ON DELETE SET NULL,
        detail_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_dataset_registry_event_uuid
        ON dataset_registry_event(uuid, id)
    """,
    """
    CREATE TABLE IF NOT EXISTS inbox_transfer (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        transfer_uuid TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        operator_id INTEGER REFERENCES operator(id) ON DELETE SET NULL,
        operator_name TEXT NOT NULL DEFAULT '',
        source_dataset_uuid TEXT NOT NULL DEFAULT '',
        source_db_path TEXT NOT NULL DEFAULT '',
        source_image_id INTEGER NOT NULL DEFAULT 0,
        source_rel_path TEXT NOT NULL DEFAULT '',
        source_file_name TEXT NOT NULL DEFAULT '',
        content_sha256 TEXT NOT NULL DEFAULT '',
        target_dataset_uuid TEXT NOT NULL DEFAULT '',
        target_db_path TEXT NOT NULL DEFAULT '',
        target_image_id INTEGER NOT NULL DEFAULT 0,
        target_rel_path TEXT NOT NULL DEFAULT '',
        mode TEXT NOT NULL CHECK (mode IN ('move', 'copy')),
        result TEXT NOT NULL DEFAULT 'moved'
            CHECK (result IN ('moved', 'copied')),
        note TEXT NOT NULL DEFAULT '',
        details_json TEXT NOT NULL DEFAULT '{}'
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_inbox_transfer_source
        ON inbox_transfer(source_db_path COLLATE NOCASE, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_inbox_transfer_target
        ON inbox_transfer(target_db_path COLLATE NOCASE, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_inbox_transfer_source_image
        ON inbox_transfer(
            source_db_path COLLATE NOCASE, source_image_id
        )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_inbox_transfer_target_image
        ON inbox_transfer(
            target_db_path COLLATE NOCASE, target_image_id
        )
    """,
    # -- T33 (fork.121): training run / image lineage ------------------------
    # One row per training run: which dataset snapshot it consumed and which
    # model it produced.  ``snapshot_hash`` identifies the membership/label
    # fingerprint (see ``services/training/lineage.py``); ``args_json`` keeps
    # the non-sensitive training arguments; the image rows keep the per-image
    # content and label SHA-256 so a later edit can be told apart from the
    # bytes that were actually trained on.
    """
    CREATE TABLE IF NOT EXISTS training_run (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_uuid TEXT NOT NULL UNIQUE,
        framework TEXT NOT NULL DEFAULT '',
        model_name TEXT NOT NULL DEFAULT '',
        model_path TEXT NOT NULL DEFAULT '',
        exported_model_path TEXT NOT NULL DEFAULT '',
        model_config_path TEXT NOT NULL DEFAULT '',
        operator_name TEXT NOT NULL DEFAULT '',
        dataset_mode TEXT NOT NULL DEFAULT '',
        dataset_uuid TEXT NOT NULL DEFAULT '',
        dataset_path TEXT NOT NULL DEFAULT '',
        dataset_root TEXT NOT NULL DEFAULT '',
        data_yaml TEXT NOT NULL DEFAULT '',
        snapshot_hash TEXT NOT NULL DEFAULT '',
        source_fingerprint TEXT NOT NULL DEFAULT '',
        image_count INTEGER NOT NULL DEFAULT 0,
        train_count INTEGER NOT NULL DEFAULT 0,
        val_count INTEGER NOT NULL DEFAULT 0,
        test_count INTEGER NOT NULL DEFAULT 0,
        none_count INTEGER NOT NULL DEFAULT 0,
        class_count INTEGER NOT NULL DEFAULT 0,
        classes_json TEXT NOT NULL DEFAULT '[]',
        args_json TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'running'
            CHECK (status IN ('running', 'completed', 'failed', 'stopped')),
        error TEXT NOT NULL DEFAULT '',
        project_path TEXT NOT NULL DEFAULT '',
        best_weights TEXT NOT NULL DEFAULT '',
        started_at TEXT NOT NULL,
        finished_at TEXT NOT NULL DEFAULT '',
        app_version TEXT NOT NULL DEFAULT '',
        details_json TEXT NOT NULL DEFAULT '{}'
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_status
        ON training_run(status, started_at, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_started
        ON training_run(started_at, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_dataset_uuid
        ON training_run(dataset_uuid)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_dataset_path
        ON training_run(dataset_path COLLATE NOCASE)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_model_path
        ON training_run(model_path COLLATE NOCASE)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_exported_model
        ON training_run(exported_model_path COLLATE NOCASE)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_snapshot_hash
        ON training_run(snapshot_hash)
    """,
    """
    CREATE TABLE IF NOT EXISTS training_run_image (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_uuid TEXT NOT NULL
            REFERENCES training_run(run_uuid) ON DELETE CASCADE,
        ordinal INTEGER NOT NULL DEFAULT 0,
        image_path TEXT NOT NULL DEFAULT '',
        source_path TEXT NOT NULL DEFAULT '',
        image_path_key TEXT NOT NULL DEFAULT '',
        source_path_key TEXT NOT NULL DEFAULT '',
        rel_path TEXT NOT NULL DEFAULT '',
        split TEXT NOT NULL DEFAULT 'none',
        content_sha256 TEXT NOT NULL DEFAULT '',
        label_sha256 TEXT NOT NULL DEFAULT '',
        source_image_id INTEGER,
        source_rel_path TEXT NOT NULL DEFAULT '',
        source_dataset_uuid TEXT NOT NULL DEFAULT '',
        UNIQUE (run_uuid, ordinal)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_image_run
        ON training_run_image(run_uuid, ordinal)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_image_content
        ON training_run_image(content_sha256)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_image_path
        ON training_run_image(image_path_key)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_training_run_image_source_path
        ON training_run_image(source_path_key)
    """,
)


def ensure_app_schema(connection: sqlite3.Connection) -> None:
    """Create/upgrade the app-state schema in ``connection`` (idempotent)."""

    for statement in APP_SCHEMA_STATEMENTS:
        connection.execute(statement)
    connection.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        ("schema_version", APP_SCHEMA_VERSION),
    )
