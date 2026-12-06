import os
import sqlite3
import stat
import unittest
from pathlib import Path

import nexus.db as db
from nexus.db import (
    _split_statements,
    connect,
    database_status,
    init_db,
    open_db,
    schema_version,
)
from nexus.errors import DatabaseNotInitialized, NexusError
from nexus.registry import add_server
from tests.support import initialized_db, temp_directory


class InitializationTests(unittest.TestCase):
    def test_init_creates_schema_and_is_idempotent(self):
        path = temp_directory(self) / "nexus.db"
        first = init_db(path)
        self.assertTrue(first["created"])
        self.assertEqual(first["version"], 1)

        second = init_db(path)
        self.assertFalse(second["created"])
        self.assertEqual(second["version"], 1)

        with open_db(path) as conn:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            triggers = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger'"
                )
            }
            self.assertTrue({"servers", "server_events", "schema_migrations"} <= tables)
            self.assertEqual(
                triggers,
                {
                    "trg_servers_no_delete",
                    "trg_servers_immutable_fields",
                    "trg_servers_no_retire_twice",
                    "trg_server_events_no_update",
                    "trg_server_events_no_delete",
                },
            )
            self.assertEqual(schema_version(conn), 1)

    def test_connect_requires_initialized_database(self):
        path = temp_directory(self) / "missing.db"
        with self.assertRaises(DatabaseNotInitialized):
            connect(path)
        with self.assertRaises(DatabaseNotInitialized):
            with open_db(path):
                pass
        self.assertFalse(path.exists())

    def test_status_of_missing_database(self):
        path = temp_directory(self) / "missing.db"
        status = database_status(path)
        self.assertFalse(status["exists"])
        self.assertFalse(status["initialized"])
        self.assertEqual(status["schema_version"], 0)
        self.assertEqual(status["counts"], {"total": 0, "active": 0, "retired": 0})

    def test_status_reports_counts_and_integrity(self):
        path = initialized_db(self)
        empty = database_status(path)
        self.assertTrue(empty["initialized"])
        self.assertEqual(empty["integrity"], "ok")
        self.assertEqual(empty["counts"]["total"], 0)

        with open_db(path) as conn:
            add_server(conn, "Server One", "owner/one")

        populated = database_status(path)
        self.assertEqual(populated["counts"], {"total": 1, "active": 1, "retired": 0})
        self.assertGreater(populated["size_bytes"], 0)

    def test_refuses_changed_migration_checksum(self):
        path = initialized_db(self)
        with open_db(path) as conn:
            conn.execute("UPDATE schema_migrations SET checksum = 'tampered'")
            conn.commit()
        with self.assertRaises(NexusError):
            init_db(path)

    def test_refuses_database_with_newer_migration(self):
        path = initialized_db(self)
        with open_db(path) as conn:
            conn.execute(
                """
                INSERT INTO schema_migrations (version, name, checksum, applied_at)
                VALUES (9999, '9999_future.sql', 'checksum', '2026-01-01T00:00:00Z')
                """
            )
            conn.commit()
        with self.assertRaises(NexusError):
            init_db(path)


class SchemaPreflightTests(unittest.TestCase):
    def setUp(self):
        self.path = initialized_db(self)

    def test_connect_accepts_valid_schema(self):
        conn = connect(self.path)
        try:
            self.assertEqual(schema_version(conn), 1)
        finally:
            conn.close()

    def test_connect_sets_safety_pragmas(self):
        conn = connect(self.path)
        try:
            self.assertEqual(
                conn.execute("PRAGMA foreign_keys").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("PRAGMA busy_timeout").fetchone()[0], 5000
            )
        finally:
            conn.close()

    def test_connect_refuses_non_file_path(self):
        path = temp_directory(self) / "dbdir"
        path.mkdir()
        with self.assertRaises(NexusError) as raised:
            connect(path)
        self.assertIn("not a regular file", str(raised.exception))

    def test_database_status_refuses_non_file_path(self):
        path = temp_directory(self) / "dbdir"
        path.mkdir()
        with self.assertRaises(NexusError) as raised:
            database_status(path)
        self.assertIn("not a regular file", str(raised.exception))

    def test_connect_refuses_newer_schema(self):
        with open_db(self.path) as conn:
            conn.execute(
                """
                INSERT INTO schema_migrations (version, name, checksum, applied_at)
                VALUES (9999, '9999_future.sql', 'checksum', '2026-01-01T00:00:00Z')
                """
            )
            conn.commit()

        with self.assertRaises(NexusError) as raised:
            connect(self.path)
        self.assertIn("newer", str(raised.exception).lower())

    def test_connect_refuses_checksum_mismatch_without_writing(self):
        with open_db(self.path) as conn:
            conn.execute("UPDATE schema_migrations SET checksum = 'tampered'")
            conn.commit()

        with self.assertRaises(NexusError) as raised:
            connect(self.path)
        self.assertIn("checksum mismatch", str(raised.exception).lower())

        raw = sqlite3.connect(self.path)
        try:
            checksum = raw.execute(
                "SELECT checksum FROM schema_migrations WHERE version = 1"
            ).fetchone()[0]
        finally:
            raw.close()
        self.assertEqual(checksum, "tampered")

    def test_connect_refuses_missing_trigger_without_repairing(self):
        with open_db(self.path) as conn:
            conn.execute("DROP TRIGGER trg_servers_no_delete")
            conn.commit()

        with self.assertRaises(NexusError) as raised:
            connect(self.path)
        message = str(raised.exception)
        self.assertIn("required protections", message)
        self.assertNotIn("Run: nexus init", message)

        raw = sqlite3.connect(self.path)
        try:
            trigger = raw.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'trigger' AND name = 'trg_servers_no_delete'"
            ).fetchone()
        finally:
            raw.close()
        self.assertIsNone(trigger)

    def test_connect_refuses_pending_migration(self):
        with open_db(self.path) as conn:
            conn.execute("DELETE FROM schema_migrations")
            conn.commit()

        with self.assertRaises(NexusError) as raised:
            connect(self.path)
        self.assertIn("not up to date", str(raised.exception))

    def test_connect_refuses_missing_required_table(self):
        with open_db(self.path) as conn:
            conn.execute("DROP TABLE server_events")
            conn.commit()

        with self.assertRaises(DatabaseNotInitialized):
            connect(self.path)

    def test_connect_reports_uncreatable_parent(self):
        parent = temp_directory(self) / "not-a-directory"
        parent.write_text("not a directory", encoding="utf-8")

        with self.assertRaises(NexusError) as raised:
            connect(parent / "nexus.db", create=True, require_schema=False)
        self.assertIn("Could not create database directory", str(raised.exception))


class PermissionTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "requires POSIX permissions")
    @unittest.skipIf(os.geteuid() == 0, "root can bypass permission checks")
    def test_database_files_and_parent_use_restrictive_modes(self):
        base = temp_directory(self)
        path = base / "nested" / "nexus.db"
        init_db(path)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

        conn = connect(path)
        try:
            conn.execute("PRAGMA wal_autocheckpoint = 0")
            add_server(conn, "Permission Check", "owner/permission")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            for suffix in ("-wal", "-shm"):
                sidecar = Path(f"{path}{suffix}")
                self.assertTrue(sidecar.exists(), msg=f"missing {sidecar}")
                self.assertEqual(
                    stat.S_IMODE(sidecar.stat().st_mode), 0o600
                )
        finally:
            conn.close()


class StatementSplitTests(unittest.TestCase):
    def test_splits_trigger_body_as_one_statement(self):
        sql = """
CREATE TABLE sample (value TEXT);
CREATE TRIGGER sample_guard
BEFORE DELETE ON sample
BEGIN
    SELECT RAISE(ABORT, 'cannot; delete');
END;
CREATE INDEX sample_value ON sample(value);
"""
        statements = _split_statements(sql)
        self.assertEqual(len(statements), 3)
        self.assertTrue(statements[1].startswith("CREATE TRIGGER sample_guard"))
        self.assertTrue(statements[1].endswith("END;"))

    def test_rejects_incomplete_sql(self):
        for sql in ["CREATE TABLE sample (value TEXT)", "SELECT 1; SELECT"]:
            with self.subTest(sql=sql):
                with self.assertRaises(NexusError):
                    _split_statements(sql)


class MigrationAtomicityTests(unittest.TestCase):
    def test_failed_migration_leaves_no_partial_schema(self):
        directory = temp_directory(self)
        migrations = directory / "migrations"
        migrations.mkdir()
        (migrations / "0001_initial.sql").write_text(
            "CREATE TABLE partial_table (id INTEGER);\n"
            "INSERT INTO table_that_does_not_exist VALUES (1);\n",
            encoding="utf-8",
        )
        path = directory / "nexus.db"

        original = db.MIGRATIONS_DIR
        db.MIGRATIONS_DIR = migrations
        self.addCleanup(setattr, db, "MIGRATIONS_DIR", original)

        with self.assertRaises(sqlite3.Error):
            init_db(path)

        conn = sqlite3.connect(path)
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            applied = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        finally:
            conn.close()

        self.assertNotIn("partial_table", tables)
        self.assertIn("schema_migrations", tables)
        self.assertEqual(applied, 0)

        db.MIGRATIONS_DIR = original
        result = init_db(path)
        self.assertEqual(result["version"], 1)
        with open_db(path) as conn:
            self.assertIsNotNone(
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'servers'"
                ).fetchone()
            )


if __name__ == "__main__":
    unittest.main()
