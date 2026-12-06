import sqlite3
import unittest

from nexus.db import database_status, open_db
from nexus.errors import NexusError
from nexus.menu import run_menu
from nexus.registry import add_server, get_server, get_server_details, retire_server
from tests.support import ScriptedInput, initialized_db, temp_directory


def run_scripted(path, responses, *, color=False):
    out = ScriptedInput(responses)
    from io import StringIO

    stream = StringIO()
    code = run_menu(path, color=color, input_func=out, out=stream)
    return code, stream.getvalue(), out


class MenuStartupTests(unittest.TestCase):
    def test_header_and_all_options_are_shown(self):
        path = initialized_db(self)
        code, output, _ = run_scripted(path, ["0"])
        self.assertEqual(code, 0)
        self.assertIn("NEXUS v0.1.0", output)
        self.assertIn("Local MCP Server Registry", output)
        self.assertIn("Status   : ready  |  schema v1", output)
        self.assertIn("Registry : 0 total  |  0 active  |  0 retired", output)
        for option in [
            "1. View Registry",
            "2. Add Server",
            "3. Server Details",
            "4. Retire Server",
            "5. Database Status",
            "0. Exit",
        ]:
            self.assertIn(option, output)

    def test_missing_database_explains_how_to_initialize(self):
        path = temp_directory(self) / "nexus.db"
        code, output, _ = run_scripted(path, ["0"])
        self.assertEqual(code, 1)
        self.assertIn("Database not initialized.", output)
        self.assertIn("Run: nexus init", output)
        self.assertNotIn("1. View Registry", output)

    def test_empty_database_file_is_not_initialized(self):
        path = temp_directory(self) / "nexus.db"
        path.write_bytes(b"")
        code, output, _ = run_scripted(path, ["0"])
        self.assertEqual(code, 1)
        self.assertIn("Database exists but is not initialized.", output)

    def test_colors_are_optional(self):
        path = initialized_db(self)
        _, plain, _ = run_scripted(path, ["0"], color=False)
        _, colored, _ = run_scripted(path, ["0"], color=True)
        self.assertNotIn("\x1b[", plain)
        self.assertIn("\x1b[", colored)

    def test_eof_exits_cleanly(self):
        path = initialized_db(self)
        code, _, _ = run_scripted(path, [])
        self.assertEqual(code, 0)

    def test_eof_during_add_prompt_cancels_cleanly(self):
        path = initialized_db(self)
        code, _, _ = run_scripted(path, ["2"])
        self.assertEqual(code, 0)
        self.assertEqual(database_status(path)["counts"]["total"], 0)

    def test_eof_during_add_repository_prompt_cancels_cleanly(self):
        path = initialized_db(self)
        code, _, _ = run_scripted(path, ["2", "Only Name"])
        self.assertEqual(code, 0)
        self.assertEqual(database_status(path)["counts"]["total"], 0)

    def test_eof_during_add_description_prompt_cancels_cleanly(self):
        path = initialized_db(self)
        code, _, _ = run_scripted(path, ["2", "Name", "owner/repo"])
        self.assertEqual(code, 0)
        self.assertEqual(database_status(path)["counts"]["total"], 0)

    def test_eof_during_details_prompt_cancels_cleanly(self):
        path = initialized_db(self)
        code, _, _ = run_scripted(path, ["3"])
        self.assertEqual(code, 0)

    def test_eof_during_retire_id_prompt_cancels_cleanly(self):
        path = initialized_db(self)
        code, _, _ = run_scripted(path, ["4"])
        self.assertEqual(code, 0)

    def test_eof_during_retire_confirmation_leaves_server_active(self):
        path = initialized_db(self)
        with open_db(path) as conn:
            server = add_server(conn, "EOF Confirm", "owner/eof-confirm")
        code, _, _ = run_scripted(path, ["4", server.id[:8]])
        self.assertEqual(code, 0)
        with open_db(path) as conn:
            self.assertFalse(get_server(conn, server.id).is_retired)

    def test_database_directory_path_is_rejected(self):
        path = temp_directory(self) / "dbdir"
        path.mkdir()
        with self.assertRaises(NexusError) as raised:
            run_scripted(path, ["0"])
        self.assertIn("not a regular file", str(raised.exception))

    def test_eof_during_retire_reason_leaves_server_active(self):
        path = initialized_db(self)
        with open_db(path) as conn:
            server = add_server(conn, "EOF Retire", "owner/eof-retire")
        code, _, _ = run_scripted(path, ["4", server.id[:8], "y"])
        self.assertEqual(code, 0)
        with open_db(path) as conn:
            self.assertFalse(get_server(conn, server.id).is_retired)


class MenuWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.path = initialized_db(self)

    def test_add_server_and_view_registry(self):
        code, output, prompts = run_scripted(
            self.path,
            ["2", "Menu Server", "menu/repo", "", "1", "0"],
        )
        self.assertEqual(code, 0)
        self.assertIn("Added server 'Menu Server'", output)
        self.assertIn("Menu Server", output)
        self.assertIn("menu/repo", output)
        self.assertEqual(database_status(self.path)["counts"]["total"], 1)
        self.assertTrue(
            any(prompt.startswith("Server name:") for prompt in prompts.prompts)
        )

    def test_server_details_by_prefix(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "Detail Server", "owner/detail")
        code, output, _ = run_scripted(self.path, ["3", server.id[:8], "0"])
        self.assertEqual(code, 0)
        self.assertIn("Server Details", output)
        self.assertIn("Detail Server", output)
        self.assertIn("added", output)

    def test_retire_confirmation_can_cancel(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "Cancel Me", "owner/cancel")
        code, output, _ = run_scripted(self.path, ["4", server.id[:8], "n", "0"])
        self.assertEqual(code, 0)
        self.assertIn("Cancelled.", output)
        with open_db(self.path) as conn:
            self.assertFalse(get_server(conn, server.id).is_retired)

    def test_retire_confirmation_preserves_history(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "Retire Me", "owner/retire")
        code, output, _ = run_scripted(
            self.path,
            ["4", server.id[:8], "y", "No longer used", "0"],
        )
        self.assertEqual(code, 0)
        self.assertIn("Retired server 'Retire Me'", output)
        self.assertIn("Record and history preserved.", output)
        with open_db(self.path) as conn:
            details = get_server_details(conn, server.id)
        self.assertEqual(
            [event.event_type for event in details.events],
            ["added", "retired"],
        )
        self.assertEqual(database_status(self.path)["counts"]["retired"], 1)

    def test_retiring_an_already_retired_server_is_reported(self):
        with open_db(self.path) as conn:
            server = add_server(conn, "Already Retired", "owner/already")
            retire_server(conn, server.id, "done")
        code, output, _ = run_scripted(self.path, ["4", server.id[:8], "0"])
        self.assertEqual(code, 0)
        self.assertIn("Server is already retired.", output)

    def test_database_status_option(self):
        code, output, _ = run_scripted(self.path, ["5", "0"])
        self.assertEqual(code, 0)
        self.assertIn("Database Status", output)
        self.assertIn("Schema version  : 1", output)

    def test_unknown_option_is_reported(self):
        code, output, _ = run_scripted(self.path, ["9", "0"])
        self.assertEqual(code, 0)
        self.assertIn("Unknown option. Enter 0-5.", output)

    def test_invalid_server_id_is_reported_without_exiting(self):
        code, output, prompts = run_scripted(
            self.path, ["3", "not-a-valid-id", "0"]
        )
        self.assertEqual(code, 0)
        self.assertIn("Error:", output)
        self.assertIn("Select an option: ", prompts.prompts)

    def test_schema_preflight_failure_is_reported_without_exiting(self):
        raw = sqlite3.connect(self.path)
        try:
            raw.execute("UPDATE schema_migrations SET checksum = 'tampered'")
            raw.commit()
        finally:
            raw.close()

        code, output, prompts = run_scripted(self.path, ["1", "0"])
        self.assertEqual(code, 0)
        self.assertIn("Error:", output)
        self.assertIn("checksum mismatch", output.lower())
        self.assertIn("0. Exit", output)
        self.assertIn("Select an option: ", prompts.prompts)


if __name__ == "__main__":
    unittest.main()
