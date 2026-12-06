import os
import sqlite3
import unittest

from nexus.db import database_status, open_db
from nexus.registry import add_server
from tests.support import initialized_db, run_cli, temp_directory


class CliHelpTests(unittest.TestCase):
    def test_version(self):
        code, out, err = run_cli(["--version"])
        self.assertEqual(code, 0)
        self.assertIn("NEXUS 0.1.0", out)
        self.assertEqual(err, "")

    def test_help_lists_supported_commands(self):
        code, out, err = run_cli(["--help"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        for command in [
            "menu",
            "init",
            "status",
            "list",
            "add",
            "show",
            "retire",
        ]:
            self.assertIn(command, out)


class CliInitializationTests(unittest.TestCase):
    def test_init_then_status(self):
        path = temp_directory(self) / "nexus.db"
        code, out, err = run_cli(["--db", str(path), "init"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("Initialized database.", out)
        self.assertIn("Schema version: 1", out)
        self.assertTrue(path.is_file())

        code, out, err = run_cli(["--db", str(path), "init"])
        self.assertEqual(code, 0)
        self.assertIn("Database is up to date.", out)

        code, out, err = run_cli(["--db", str(path), "status"])
        self.assertEqual(code, 0)
        self.assertIn("Initialized     : yes", out)
        self.assertIn("Integrity       : ok", out)
        self.assertIn("Servers         : 0 total", out)

    def test_status_before_init_is_read_only(self):
        path = temp_directory(self) / "nexus.db"
        code, out, err = run_cli(["--db", str(path), "status"])
        self.assertEqual(code, 0)
        self.assertIn("Initialized     : no", out)
        self.assertIn("Run: nexus init", out)
        self.assertFalse(path.exists())

    def test_init_reports_uncreatable_database_path(self):
        parent = temp_directory(self) / "not-a-directory"
        parent.write_text("not a directory", encoding="utf-8")
        code, out, err = run_cli(["--db", str(parent / "nexus.db"), "init"])
        self.assertEqual(code, 1)
        self.assertIn("Could not create database directory", err)

    @unittest.skipIf(os.geteuid() == 0, "root can write to read-only directories")
    def test_init_reports_unwritable_database_directory(self):
        parent = temp_directory(self) / "readonly"
        parent.mkdir()
        parent.chmod(0o500)
        self.addCleanup(parent.chmod, 0o700)

        code, out, err = run_cli(["--db", str(parent / "nexus.db"), "init"])
        self.assertEqual(code, 1)
        self.assertIn("Could not open database", err)
        self.assertNotIn("Traceback", err)

    def test_status_reports_corrupt_database_without_traceback(self):
        path = temp_directory(self) / "nexus.db"
        path.write_bytes(b"not a sqlite database")
        code, out, err = run_cli(["--db", str(path), "status"])
        self.assertEqual(code, 1)
        self.assertIn("database failure", err)
        self.assertNotIn("Traceback", err)

    def test_status_reports_directory_path_clearly(self):
        path = temp_directory(self) / "dbdir"
        path.mkdir()
        code, out, err = run_cli(["--db", str(path), "status"])
        self.assertEqual(code, 1)
        self.assertIn("not a regular file", err)
        self.assertNotIn("Traceback", err)

    def test_no_command_launches_menu(self):
        path = initialized_db(self)
        code, out, err = run_cli(["--db", str(path)], stdin_text="0\n")
        self.assertEqual(code, 0)
        self.assertIn("NEXUS v0.1.0", out)
        self.assertIn("0. Exit", out)

    def test_menu_subcommand_launches_menu(self):
        path = initialized_db(self)
        code, out, err = run_cli(["--db", str(path), "menu"], stdin_text="0\n")
        self.assertEqual(code, 0)
        self.assertIn("1. View Registry", out)


class CliServerTests(unittest.TestCase):
    def setUp(self):
        self.path = initialized_db(self)
        self.db_args = ["--db", str(self.path)]

    def test_add_list_show_and_retire(self):
        code, out, err = run_cli(
            self.db_args
            + [
                "add",
                "--name",
                "CLI Server",
                "--repo",
                "cli/server",
                "--description",
                "Created by a test",
            ]
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("Added server 'CLI Server'", out)

        with open_db(self.path) as conn:
            server = add_server(conn, "Second Server", "cli/second")

        code, out, err = run_cli(self.db_args + ["list"])
        self.assertEqual(code, 0)
        self.assertIn("CLI Server", out)
        self.assertIn("Second Server", out)
        self.assertIn("active", out)

        code, out, err = run_cli(self.db_args + ["show", server.id[:8]])
        self.assertEqual(code, 0)
        self.assertIn("Server Details", out)
        self.assertIn("Second Server", out)
        self.assertIn("History", out)
        self.assertIn("added", out)

        code, out, err = run_cli(
            self.db_args + ["retire", server.id[:8], "--reason", "done", "--yes"]
        )
        self.assertEqual(code, 0)
        self.assertIn("Record and history preserved.", out)

        code, out, err = run_cli(self.db_args + ["show", server.id[:8]])
        self.assertEqual(code, 0)
        self.assertIn("Status       : retired", out)
        self.assertIn("Retire reason: done", out)
        self.assertIn("retired - done", out)

        status = database_status(self.path)
        self.assertEqual(status["counts"], {"total": 2, "active": 1, "retired": 1})

    def test_add_requires_fields_in_non_interactive_mode(self):
        code, out, err = run_cli(self.db_args + ["add"])
        self.assertEqual(code, 2)
        self.assertIn("Missing --name", err)

    def test_add_rejects_invalid_repository(self):
        code, out, err = run_cli(
            self.db_args + ["add", "--name", "Bad", "--repo", "https://gitlab.com/a/b"]
        )
        self.assertEqual(code, 2)
        self.assertIn("Only GitHub repository URLs are supported", err)
        self.assertEqual(database_status(self.path)["counts"]["total"], 0)

    def test_add_rejects_control_characters(self):
        code, out, err = run_cli(
            self.db_args + ["add", "--name", "Bad\x1b[31m", "--repo", "owner/repo"]
        )
        self.assertEqual(code, 2)
        self.assertIn("control characters", err)

    def test_add_rejects_unicode_surrogate_input(self):
        code, out, err = run_cli(
            self.db_args + ["add", "--name", "Bad\udcffName", "--repo", "owner/repo"]
        )
        self.assertEqual(code, 2)
        self.assertIn("control characters", err)
        self.assertEqual(database_status(self.path)["counts"]["total"], 0)

    def test_add_rejects_surrogate_repository(self):
        code, out, err = run_cli(
            self.db_args
            + ["add", "--name", "Bad Repo", "--repo", "owner/\udcff"]
        )
        self.assertEqual(code, 2)
        self.assertIn("control characters", err)
        self.assertEqual(database_status(self.path)["counts"]["total"], 0)

    def test_add_rejects_surrogate_description(self):
        code, out, err = run_cli(
            self.db_args
            + [
                "add",
                "--name",
                "Bad Description",
                "--repo",
                "owner/repo",
                "--description",
                "bad\udcff",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("control characters", err)
        self.assertEqual(database_status(self.path)["counts"]["total"], 0)

    def test_retire_rejects_surrogate_reason(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "Bad Reason", "owner/bad-reason")

        code, out, err = run_cli(
            self.db_args
            + ["retire", server.id[:8], "--reason", "bad\udcff", "--yes"]
        )
        self.assertEqual(code, 2)
        self.assertIn("control characters", err)

        with open_db(self.path) as conn:
            from nexus.registry import get_server

            self.assertFalse(get_server(conn, server.id).is_retired)

    def test_interactive_add_eof_cancels_cleanly(self):
        code, out, err = run_cli(
            self.db_args + ["add"],
            stdin_text="",
            interactive=True,
        )
        self.assertEqual(code, 0)
        self.assertIn("Cancelled.", err)
        self.assertEqual(database_status(self.path)["counts"]["total"], 0)

    def test_interactive_add_eof_at_repository_prompt_cancels(self):
        code, out, err = run_cli(
            self.db_args + ["add"],
            stdin_text="Only Name\n",
            interactive=True,
        )
        self.assertEqual(code, 0)
        self.assertIn("Cancelled.", err)
        self.assertEqual(database_status(self.path)["counts"]["total"], 0)

    def test_interactive_add_eof_at_description_prompt_cancels(self):
        code, out, err = run_cli(
            self.db_args + ["add"],
            stdin_text="Name\nowner/repo\n",
            interactive=True,
        )
        self.assertEqual(code, 0)
        self.assertIn("Cancelled.", err)
        self.assertEqual(database_status(self.path)["counts"]["total"], 0)

    def test_show_unknown_server(self):
        code, out, err = run_cli(self.db_args + ["show", "deadbeef"])
        self.assertEqual(code, 3)
        self.assertIn("No server found", err)

    def test_retire_requires_yes_in_non_interactive_mode(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "Confirm Me", "owner/confirm")

        code, out, err = run_cli(self.db_args + ["retire", server.id[:8]])
        self.assertEqual(code, 2)
        self.assertIn("Refusing to retire without --yes", err)

        with open_db(self.path) as conn:
            from nexus.registry import get_server

            self.assertFalse(get_server(conn, server.id).is_retired)

    def test_retire_unknown_server(self):
        code, out, err = run_cli(
            self.db_args + ["retire", "deadbeef", "--yes"]
        )
        self.assertEqual(code, 3)
        self.assertIn("No server found", err)

    def test_interactive_retire_eof_cancels_without_change(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "EOF Retire", "owner/eof-retire")

        code, out, err = run_cli(
            self.db_args + ["retire", server.id[:8]],
            stdin_text="",
            interactive=True,
        )
        self.assertEqual(code, 0)
        self.assertIn("Cancelled.", err)

        with open_db(self.path) as conn:
            from nexus.registry import get_server

            self.assertFalse(get_server(conn, server.id).is_retired)

    def test_interactive_retire_eof_at_reason_prompt_cancels(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "Reason EOF", "owner/reason-eof")

        code, out, err = run_cli(
            self.db_args + ["retire", server.id[:8]],
            stdin_text="y\n",
            interactive=True,
        )
        self.assertEqual(code, 0)
        self.assertIn("Cancelled.", err)

        with open_db(self.path) as conn:
            from nexus.registry import get_server

            self.assertFalse(get_server(conn, server.id).is_retired)

    def test_interactive_add_prompts_for_missing_values(self):
        code, out, err = run_cli(
            self.db_args + ["add"],
            stdin_text="Prompted Server\nprompt/repo\nA description\n",
            interactive=True,
        )
        self.assertEqual(code, 0)
        self.assertIn("Server name:", out)
        self.assertIn("Added server 'Prompted Server'", out)
        self.assertEqual(database_status(self.path)["counts"]["total"], 1)


class CliSchemaPreflightTests(unittest.TestCase):
    def setUp(self):
        self.path = initialized_db(self)
        self.db_args = ["--db", str(self.path)]

    def _tamper(self, sql, params=()):
        raw = sqlite3.connect(self.path)
        try:
            raw.execute(sql, params)
            raw.commit()
        finally:
            raw.close()

    def _server_count(self):
        raw = sqlite3.connect(self.path)
        try:
            return raw.execute("SELECT COUNT(*) FROM servers").fetchone()[0]
        finally:
            raw.close()

    def test_list_refuses_newer_schema(self):
        self._tamper(
            "INSERT INTO schema_migrations (version, name, checksum, applied_at) "
            "VALUES (9999, '9999_future.sql', 'checksum', '2026-01-01T00:00:00Z')"
        )
        code, out, err = run_cli(self.db_args + ["list"])
        self.assertEqual(code, 1)
        self.assertIn("newer", err.lower())
        self.assertNotIn("Traceback", err)

    def test_add_refuses_checksum_mismatch_without_writing(self):
        self._tamper("UPDATE schema_migrations SET checksum = 'tampered'")
        code, out, err = run_cli(
            self.db_args
            + ["add", "--name", "Blocked", "--repo", "owner/blocked"]
        )
        self.assertEqual(code, 1)
        self.assertIn("checksum mismatch", err.lower())
        self.assertNotIn("Traceback", err)
        self.assertEqual(self._server_count(), 0)

    def test_show_refuses_missing_trigger_without_suggesting_init(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "Protected", "owner/protected")
        self._tamper("DROP TRIGGER trg_servers_no_delete")

        code, out, err = run_cli(self.db_args + ["show", server.id[:8]])
        self.assertEqual(code, 1)
        self.assertIn("required protections", err)
        self.assertNotIn("Run: nexus init", err)
        self.assertNotIn("Traceback", err)

    def test_list_refuses_pending_migration(self):
        self._tamper("DELETE FROM schema_migrations")
        code, out, err = run_cli(self.db_args + ["list"])
        self.assertEqual(code, 1)
        self.assertIn("not up to date", err)
        self.assertNotIn("Traceback", err)

    def test_status_remains_diagnostic_after_preflight_refusal(self):
        self._tamper("UPDATE schema_migrations SET checksum = 'tampered'")
        code, out, err = run_cli(self.db_args + ["status"])
        self.assertEqual(code, 0)
        self.assertIn("Initialized     : yes", out)
        self.assertIn("Integrity       : ok", out)
        self.assertEqual(err, "")


class CliUninitializedTests(unittest.TestCase):
    def test_list_before_init_fails(self):
        path = temp_directory(self) / "nexus.db"
        code, out, err = run_cli(["--db", str(path), "list"])
        self.assertEqual(code, 1)
        self.assertIn("Run: nexus init", err)


if __name__ == "__main__":
    unittest.main()
