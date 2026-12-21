import json
import sqlite3
from pathlib import Path

from anylabeling.services.dataset.schema import SCHEMA_SQL


def _normalized_master(connection):
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    ).fetchall()
    return [
        (row[0], row[1], row[2], " ".join((row[3] or "").split()))
        for row in rows
    ]


def _columns(connection):
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    return {
        table: [
            (row[1], row[2], row[3], row[4])
            for row in connection.execute(f"PRAGMA table_info({table})")
        ]
        for table in tables
    }


def test_package_schema_matches_design_asset():
    design_path = (
        Path(__file__).resolve().parents[2]
        / "docs"
        / "dev"
        / "db_design_assets"
        / "schema.sql"
    )
    design_sql = design_path.read_text(encoding="utf-8")

    packaged = sqlite3.connect(":memory:")
    design = sqlite3.connect(":memory:")
    try:
        packaged.executescript(SCHEMA_SQL)
        design.executescript(design_sql)
        assert _normalized_master(packaged) == _normalized_master(design)
        assert _columns(packaged) == _columns(design)
    finally:
        packaged.close()
        design.close()


def test_package_schema_has_expected_shape():
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(SCHEMA_SQL)
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        ]
        views = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='view'"
            )
        ]
        columns = sum(
            len(connection.execute(f"PRAGMA table_info({table})").fetchall())
            for table in tables
        )
        assert len(tables) == 11
        assert len(views) == 3
        assert columns == 121
        image_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(image_file)")
        }
        assert {"editor", "modified_at", "deleted_at", "content_sha256"} <= image_columns
        assert "checked" not in image_columns
        category_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(category)")
        }
        assert {"status", "updated_by"} <= category_columns
        assert "in_class_list" not in category_columns
        index_sql = connection.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE type='index' AND name='ux_image_file_rel_path'"
        ).fetchone()[0]
        assert "COLLATE NOCASE" in index_sql
    finally:
        connection.close()


def test_v2_database_is_migrated_to_the_category_status(dataset_tmp):
    """A schema v2 category table gains status/updated_by, loses in_class_list."""

    from anylabeling.services.dataset.connection import DatasetDatabase
    from anylabeling.services.dataset.schema import APPLICATION_ID

    path = dataset_tmp / "old.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        f"""
        PRAGMA application_id = {APPLICATION_ID};
        PRAGMA user_version = 2;
        CREATE TABLE schema_migration (
            version     INTEGER PRIMARY KEY,
            description TEXT NOT NULL DEFAULT '',
            applied_at  TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO schema_migration (version, description, applied_at)
            VALUES (2, 'v2', '');
        CREATE TABLE category (
            id            INTEGER PRIMARY KEY,
            dataset_id    INTEGER NOT NULL,
            name          TEXT    NOT NULL,
            color         TEXT,
            sort_index    INTEGER NOT NULL DEFAULT 0,
            in_class_list INTEGER NOT NULL DEFAULT 1,
            description   TEXT    NOT NULL DEFAULT '',
            is_deleted    INTEGER NOT NULL DEFAULT 0,
            created_at    TEXT    NOT NULL DEFAULT '',
            updated_at    TEXT    NOT NULL DEFAULT ''
        );
        INSERT INTO category (dataset_id, name, in_class_list)
            VALUES (1, 'keep', 1);
        INSERT INTO category (dataset_id, name, in_class_list)
            VALUES (1, 'hidden', 0);
        """
    )
    connection.commit()
    connection.close()

    database = DatasetDatabase.open(str(path))
    try:
        columns = [
            row["name"] for row in database.query("PRAGMA table_info(category)")
        ]
        assert "status" in columns
        assert "updated_by" in columns
        assert "in_class_list" not in columns
        rows = {
            row["name"]: row["status"]
            for row in database.query("SELECT name, status FROM category")
        }
        assert rows == {"keep": "enabled", "hidden": "disabled"}
        assert database.schema_version == 4
    finally:
        database.close()
