import json
import sqlite3
from pathlib import Path

from anylabeling.services.dataset.schema import SCHEMA_SQL, SCHEMA_VERSION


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
        assert len(tables) == 14
        assert len(views) == 3
        assert columns == 150
        image_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(image_file)")
        }
        assert {
            "editor",
            "modified_at",
            "deleted_at",
            "content_sha256",
            "state",
        } <= image_columns
        assert "checked" not in image_columns
        assert "image_state_audit" in tables
        assert "evaluation_model" in tables
        assert "tag_group" in tables
        audit_columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(image_state_audit)"
            )
        }
        assert audit_columns == {
            "id",
            "image_id",
            "rel_path",
            "from_state",
            "to_state",
            "editor",
            "reason",
            "source",
            "created_at",
        }
        # The audit trail must survive a purged image: no foreign key.
        assert (
            connection.execute(
                "PRAGMA foreign_key_list(image_state_audit)"
            ).fetchall()
            == []
        )
        audit_indexes = {
            row[1]
            for row in connection.execute(
                "PRAGMA index_list(image_state_audit)"
            )
        }
        assert {
            "ix_image_state_audit_image",
            "ix_image_state_audit_created",
        } <= audit_indexes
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
        assert database.schema_version == SCHEMA_VERSION
    finally:
        database.close()


def test_new_database_is_current_version_with_state_and_audit(
    dataset_tmp,
):
    from anylabeling.services.dataset.connection import DatasetDatabase
    from anylabeling.services.dataset.repository import DatasetRepository

    assert SCHEMA_VERSION == 7
    path = dataset_tmp / "new.db"
    database = DatasetDatabase.create(path, name="demo")
    try:
        assert database.schema_version == SCHEMA_VERSION
        assert database.query_one("PRAGMA user_version")["user_version"] == SCHEMA_VERSION
        assert database.has_column("image_file", "state")
        repository = DatasetRepository(database)
        image_id = repository.add_image("images/a.png")
        assert repository.find_image("images/a.png")["state"] == "unlabeled"
        assert repository.get_image(image_id)["state"] == "unlabeled"
        assert repository.image_summaries()[0]["state"] == "unlabeled"
        # The state column is constrained to the five triage states.
        try:
            database.execute(
                "UPDATE image_file SET state = 'checked' WHERE id = ?",
                (image_id,),
            )
        except sqlite3.IntegrityError:
            pass
        else:  # pragma: no cover - the CHECK must reject unknown states
            raise AssertionError("image_file.state accepted an invalid state")
        # Audit to_state must be a legal state; from_state may be '' (initial).
        try:
            database.execute(
                "INSERT INTO image_state_audit (image_id, to_state) "
                "VALUES (?, 'bogus')",
                (image_id,),
            )
        except sqlite3.IntegrityError:
            pass
        else:  # pragma: no cover - the CHECK must reject unknown states
            raise AssertionError("to_state accepted an invalid state")
        database.execute(
            "INSERT INTO image_state_audit "
            "(image_id, rel_path, from_state, to_state, editor, reason, source) "
            "VALUES (?, 'images/a.png', '', 'labeling', '', 'import', 'import')",
            (image_id,),
        )
        # No foreign key: an audit row for a purged image stays insertable.
        database.execute(
            "INSERT INTO image_state_audit "
            "(image_id, rel_path, from_state, to_state, reason, source) "
            "VALUES (999999, 'gone.png', 'labeling', 'review', 'submit', 'ui')"
        )
        rows = database.query(
            "SELECT image_id, to_state FROM image_state_audit ORDER BY id"
        )
        assert [(row["image_id"], row["to_state"]) for row in rows] == [
            (image_id, "labeling"),
            (999999, "review"),
        ]
    finally:
        database.close()


def _downgrade_to_v4(database_path):
    """Turn a freshly created DB into a schema-v4 shape (no state/audit)."""

    from anylabeling.services.dataset.connection import DatasetDatabase

    database = DatasetDatabase.create(database_path, name="legacy")
    try:
        database.execute("DROP TABLE IF EXISTS evaluation_model")
        database.execute("DROP TABLE image_state_audit")
        database.execute("ALTER TABLE image_file DROP COLUMN state")
        database.execute(
            "DELETE FROM schema_migration WHERE version > 4"
        )
        database.execute(
            "INSERT INTO schema_migration (version, description) "
            "VALUES (4, 'legacy v4')"
        )
        database.execute("PRAGMA user_version = 4")
    finally:
        database.close()


def _seed_legacy_v4(path):
    """Insert v4-shaped rows that exercise every backfill condition."""

    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        connection.execute(
            "INSERT INTO category (id, dataset_id, name) "
            "VALUES (1, 1, 'cat')"
        )
        points = '{"schema_version":1,"outer":[[0,0],[1,0],[1,1],[0,1]],"holes":[]}'

        def image(rel_path, *, description="", flags_json="{}", deleted=0):
            cursor = connection.execute(
                "INSERT INTO image_file "
                "(dataset_id, rel_path, file_name, description, flags_json, "
                " is_deleted) VALUES (1, ?, ?, ?, ?, ?)",
                (rel_path, rel_path, description, flags_json, deleted),
            )
            return int(cursor.lastrowid)

        def obj(image_id, uuid, is_deleted=0):
            cursor = connection.execute(
                "INSERT INTO annotation_object "
                "(uuid, image_id, category_id, shape_type, points_json, "
                " is_deleted) VALUES (?, ?, 1, 'rectangle', ?, ?)",
                (uuid, image_id, points, is_deleted),
            )
            return int(cursor.lastrowid)

        labeled = image("labeled.png")
        obj(labeled, "obj-labeled")

        tagged = image("tagged.png")
        connection.execute(
            "INSERT INTO image_tag (image_id, tag) VALUES (?, 'tag')",
            (tagged,),
        )

        image("described.png", description="a note")
        image("flagged.png", flags_json='{"blurry": true}')
        image("empty.png")
        image("empty-flags.png", flags_json="{}")

        # A relation whose objects were all soft-deleted: still content.
        related = image("related.png")
        related_subject = obj(related, "obj-r1", is_deleted=1)
        related_object = obj(related, "obj-r2", is_deleted=1)
        connection.execute(
            "INSERT INTO object_relation "
            "(image_id, subject_object_id, object_object_id, label) "
            "VALUES (?, ?, ?, 'near')",
            (related, related_subject, related_object),
        )

        # Soft-deleted object only -> no active content.
        empty_obj = image("empty-object.png")
        obj(empty_obj, "obj-gone", is_deleted=1)

        # Trashed image with an active object: still backfilled consistently.
        trashed = image("trashed.png", deleted=1)
        obj(trashed, "obj-trashed")
        connection.commit()
    finally:
        connection.close()


def test_v4_database_migrates_to_v5_and_backfills_content_state(
    dataset_tmp,
):
    from anylabeling.services.dataset.connection import (
        DatasetDatabase,
        MIGRATION_DESCRIPTIONS,
        MIGRATIONS,
    )
    from anylabeling.services.dataset.repository import DatasetRepository

    path = dataset_tmp / "v4.db"
    _downgrade_to_v4(path)
    _seed_legacy_v4(path)

    database = DatasetDatabase.open(path)
    try:
        assert database.schema_version == SCHEMA_VERSION
        assert database.query_one("PRAGMA user_version")["user_version"] == SCHEMA_VERSION
        assert database.has_column("image_file", "state")
        # v5 migration is recorded and the audit table starts empty.
        versions = [
            row["version"] for row in database.query(
                "SELECT version FROM schema_migration ORDER BY version"
            )
        ]
        assert 5 in versions and 6 in versions and 7 in versions
        assert database.has_column("evaluation_model", "model_key")
        assert database.query_one(
            "SELECT COUNT(*) AS count FROM image_state_audit"
        )["count"] == 0
        assert MIGRATIONS[5][0].startswith("ALTER TABLE image_file ADD COLUMN state")
        assert MIGRATIONS[5][1].startswith("UPDATE image_file SET state")
        assert "image_state_audit" in MIGRATIONS[5][2]
        assert "image_file.state" in MIGRATION_DESCRIPTIONS[5]

        states = {
            row["rel_path"]: row["state"]
            for row in database.query(
                "SELECT rel_path, state FROM image_file ORDER BY id"
            )
        }
        assert states == {
            "labeled.png": "labeling",
            "tagged.png": "labeling",
            "described.png": "labeling",
            "flagged.png": "labeling",
            "empty.png": "unlabeled",
            "empty-flags.png": "unlabeled",
            "related.png": "labeling",
            "empty-object.png": "unlabeled",
            "trashed.png": "labeling",
        }

        # Constraints, foreign keys and views work after the migration.
        repository = DatasetRepository(database)
        assert repository.find_image("labeled.png")["state"] == "labeling"
        assert repository.image_summaries()[0]["state"] in {
            "labeling",
            "unlabeled",
        }
        for view in (
            "v_image_summary",
            "v_object_detail",
            "v_category_split_stats",
        ):
            database.query(f"SELECT * FROM {view}")
        assert database.query_one(
            "SELECT COUNT(*) AS count FROM v_image_summary"
        )["count"] == 8
        try:
            database.execute(
                "UPDATE image_file SET state = 'processing' WHERE id = 1"
            )
        except sqlite3.IntegrityError:
            pass
        else:  # pragma: no cover
            raise AssertionError("migrated state CHECK is missing")
        try:
            database.execute(
                "INSERT INTO annotation_object "
                "(uuid, image_id, category_id, shape_type, points_json) "
                "VALUES ('bad-fk', 999999, 1, 'rectangle', '[]')"
            )
        except sqlite3.IntegrityError:
            pass
        else:  # pragma: no cover
            raise AssertionError("foreign keys are not enforced")
        # The audit table stays usable after the migration.
        database.execute(
            "INSERT INTO image_state_audit "
            "(image_id, rel_path, from_state, to_state, editor, reason, source) "
            "VALUES (1, 'labeled.png', '', 'labeling', '', 'import', 'import')"
        )
        assert repository.get_image(1)["state"] == "labeling"
    finally:
        database.close()

def test_v5_database_migrates_to_current_creates_v6_and_v7_tables(dataset_tmp):
    from anylabeling.services.dataset.connection import DatasetDatabase
    from anylabeling.services.dataset.repository import DatasetRepository

    path = dataset_tmp / "v5_to_v6.db"
    fresh = DatasetDatabase.create(path, name="fresh")
    fresh_cols = [
        tuple(row)
        for row in fresh.query("PRAGMA table_info(evaluation_model)")
    ]
    repo = DatasetRepository(fresh)
    image_id = repo.add_image("keep.png", width=32, height=32)
    fresh.close()

    # Simulate a pre-v6 database: drop evaluation_model and roll back version.
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("DROP TABLE evaluation_model")
    conn.execute("DROP TABLE tag_group")
    conn.execute("DELETE FROM schema_migration WHERE version >= 6")
    conn.execute("PRAGMA user_version = 5")
    conn.close()

    # Read-only open on v5 must NOT migrate or create the new table.
    ro = DatasetDatabase.open(path, read_only=True)
    try:
        assert ro.query_one("PRAGMA user_version")["user_version"] == 5
        tables = {
            r["name"] for r in ro.query(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "evaluation_model" not in tables
    finally:
        ro.close()

    # Read-write open migrates v5 -> v6 and adds exact canonical table.
    db = DatasetDatabase.open(path)
    try:
        assert db.schema_version == SCHEMA_VERSION
        assert db.query_one("PRAGMA user_version")["user_version"] == SCHEMA_VERSION
        migrated_cols = [
            tuple(row)
            for row in db.query("PRAGMA table_info(evaluation_model)")
        ]
        # Compare name/type/notnull/pk columns (index positions normalized).
        assert [(c[1], c[2], c[3], c[5]) for c in migrated_cols] == [
            (c[1], c[2], c[3], c[5]) for c in fresh_cols
        ]
        versions = [
            r["version"] for r in db.query("SELECT version FROM schema_migration ORDER BY version")
        ]
        assert 6 in versions and 7 in versions
        assert db.has_column("tag_group", "options_json")
        assert db.query_one(
            "SELECT rel_path FROM image_file WHERE id = ?", (image_id,)
        )["rel_path"] == "keep.png"
    finally:
        db.close()


def test_v6_database_migrates_to_v7_creates_tag_group_without_touching_tags(
    dataset_tmp,
):
    from anylabeling.services.dataset.connection import DatasetDatabase
    from anylabeling.services.dataset.repository import DatasetRepository
    from anylabeling.services.dataset import tag_groups as tg

    path = dataset_tmp / "v6_to_v7.db"
    fresh = DatasetDatabase.create(path, name="fresh")
    fresh_cols = [
        tuple(row) for row in fresh.query("PRAGMA table_info(tag_group)")
    ]
    repo = DatasetRepository(fresh)
    image_id = repo.add_image("dated.png", width=32, height=32)
    fresh.close()

    # Simulate a schema v6 database with pre-existing tags and no tag_group.
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("DROP TABLE tag_group")
    conn.execute("DELETE FROM schema_migration WHERE version = 7")
    conn.execute("PRAGMA user_version = 6")
    conn.close()

    # Read-only open on v6 must not migrate or create tag_group; service treats
    # the missing table as "no groups configured".
    ro = DatasetDatabase.open(path, read_only=True)
    try:
        assert ro.query_one("PRAGMA user_version")["user_version"] == 6
        assert not ro.has_column("tag_group", "options_json")
        ro_repo = DatasetRepository(ro)
        assert tg.list_tag_groups(ro_repo) == []
    finally:
        ro.close()

    db = DatasetDatabase.open(path)
    try:
        assert db.schema_version == SCHEMA_VERSION == 7
        assert db.query_one("PRAGMA user_version")["user_version"] == 7
        migrated_cols = [
            tuple(row) for row in db.query("PRAGMA table_info(tag_group)")
        ]
        assert [(c[1], c[2], c[3], c[5]) for c in migrated_cols] == [
            (c[1], c[2], c[3], c[5]) for c in fresh_cols
        ]
        versions = [
            r["version"] for r in db.query("SELECT version FROM schema_migration ORDER BY version")
        ]
        assert 7 in versions
        assert db.query_one(
            "SELECT rel_path FROM image_file WHERE id = ?", (image_id,)
        )["rel_path"] == "dated.png"
        # Existing tag data is untouched by migration.
        assert tg.list_tag_groups(DatasetRepository(db)) == []
    finally:
        db.close()


def repo_add_preserved(db, image_id):
    row = db.query_one("SELECT rel_path FROM image_file WHERE id = ?", (image_id,))
    return row is not None and row["rel_path"] == "keep.png"
