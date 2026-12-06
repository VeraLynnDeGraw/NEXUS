import sqlite3
import unittest
import uuid

from nexus.db import connect
from nexus.errors import ConflictError, NexusError, NotFoundError, ValidationError
from nexus.registry import (
    add_server,
    get_server,
    get_server_details,
    list_servers,
    retire_server,
)
from tests.support import initialized_db


def insert_internal_server(conn, server_id, name):
    conn.execute(
        """
        INSERT INTO servers (id, name, repository_url, created_at)
        VALUES (?, ?, 'https://github.com/example/internal', '2026-01-01T00:00:00Z')
        """,
        (server_id, name),
    )


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.path = initialized_db(self)
        self.conn = connect(self.path)
        self.addCleanup(self.conn.close)

    def test_add_server_normalizes_and_records_history(self):
        server = add_server(self.conn, "  Example   Server ", "example/repo")
        uuid.UUID(server.id)
        self.assertEqual(server.name, "Example Server")
        self.assertEqual(server.repository_url, "https://github.com/example/repo")
        self.assertFalse(server.is_retired)
        self.assertEqual(server.status, "active")

        details = get_server_details(self.conn, server.id)
        self.assertEqual([event.event_type for event in details.events], ["added"])
        self.assertIsNone(details.events[0].reason)

    def test_invalid_input_does_not_create_a_row(self):
        with self.assertRaises(ValidationError):
            add_server(self.conn, "Valid Name", "not a github repository")
        self.assertEqual(list_servers(self.conn), [])

    def test_get_server_by_full_id_and_prefix(self):
        server = add_server(self.conn, "Prefix Test", "owner/repo")
        self.assertEqual(get_server(self.conn, server.id).id, server.id)
        self.assertEqual(get_server(self.conn, server.id[:8]).id, server.id)
        self.assertEqual(get_server(self.conn, server.id.upper()).id, server.id)

    def test_unknown_server_raises_not_found(self):
        with self.assertRaises(NotFoundError):
            get_server(self.conn, "deadbeef")

    def test_ambiguous_prefix_raises_instead_of_choosing(self):
        insert_internal_server(
            self.conn,
            "abcd1111-1111-4111-8111-111111111111",
            "First",
        )
        insert_internal_server(
            self.conn,
            "abcd2222-2222-4222-8222-222222222222",
            "Second",
        )
        self.conn.commit()
        with self.assertRaises(NexusError):
            get_server(self.conn, "abcd")

    def test_list_orders_active_before_retired_then_by_name(self):
        zeta = add_server(self.conn, "Zeta", "owner/zeta")
        alpha = add_server(self.conn, "alpha", "owner/alpha")
        beta = add_server(self.conn, "Beta", "owner/beta")
        retire_server(self.conn, beta.id, "obsolete")

        self.assertEqual(
            [server.name for server in list_servers(self.conn)],
            ["alpha", "Zeta", "Beta"],
        )
        self.assertEqual(zeta.status, "active")
        self.assertEqual(alpha.status, "active")

    def test_retire_preserves_record_and_history(self):
        server = add_server(self.conn, "Retire Me", "owner/retire")
        retired = retire_server(self.conn, server.id, "no longer needed")
        self.assertTrue(retired.is_retired)
        self.assertEqual(retired.retired_reason, "no longer needed")

        details = get_server_details(self.conn, server.id)
        self.assertEqual(
            [event.event_type for event in details.events],
            ["added", "retired"],
        )
        self.assertEqual(details.events[-1].reason, "no longer needed")
        self.assertEqual(len(list_servers(self.conn)), 1)

        with self.assertRaises(ConflictError):
            retire_server(self.conn, server.id, "again")

    def test_invalid_retire_reason_leaves_server_active(self):
        server = add_server(self.conn, "Still Active", "owner/active")
        with self.assertRaises(ValidationError):
            retire_server(self.conn, server.id, "bad\nreason")
        self.assertFalse(get_server(self.conn, server.id).is_retired)

    def test_identity_fields_are_immutable(self):
        server = add_server(self.conn, "Immutable", "owner/immutable")
        for sql, params in [
            ("UPDATE servers SET name = ? WHERE id = ?", ("Changed", server.id)),
            (
                "UPDATE servers SET repository_url = ? WHERE id = ?",
                ("https://github.com/other/repo", server.id),
            ),
            ("UPDATE servers SET description = ? WHERE id = ?", ("new", server.id)),
        ]:
            with self.subTest(sql=sql):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.conn.execute(sql, params)
                self.conn.rollback()

    def test_servers_cannot_be_deleted(self):
        server = add_server(self.conn, "Keep Me", "owner/keep")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("DELETE FROM servers WHERE id = ?", (server.id,))
        self.conn.rollback()
        self.assertEqual(get_server(self.conn, server.id).id, server.id)

    def test_event_history_is_append_only(self):
        server = add_server(self.conn, "History", "owner/history")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "UPDATE server_events SET reason = 'changed' WHERE server_id = ?",
                (server.id,),
            )
        self.conn.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "DELETE FROM server_events WHERE server_id = ?",
                (server.id,),
            )
        self.conn.rollback()
        self.assertEqual(len(get_server_details(self.conn, server.id).events), 1)

    def test_retired_reason_requires_retired_timestamp(self):
        server = add_server(self.conn, "Constraint", "owner/constraint")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "UPDATE servers SET retired_reason = 'why' WHERE id = ?",
                (server.id,),
            )
        self.conn.rollback()

    def test_surrogate_inputs_are_rejected(self):
        cases = [
            ("name", lambda: add_server(self.conn, "bad\udcff", "owner/repo")),
            (
                "repository",
                lambda: add_server(self.conn, "Name", "owner/\udcff"),
            ),
            (
                "description",
                lambda: add_server(
                    self.conn, "Name", "owner/repo", "bad\udcff"
                ),
            ),
        ]
        for label, call in cases:
            with self.subTest(field=label):
                with self.assertRaises(ValidationError):
                    call()
        self.assertEqual(list_servers(self.conn), [])

        server = add_server(self.conn, "Valid", "owner/valid")
        with self.assertRaises(ValidationError):
            retire_server(self.conn, server.id, "bad\udcff")
        self.assertFalse(get_server(self.conn, server.id).is_retired)

    def test_add_server_rolls_back_when_event_insert_fails(self):
        self.conn.execute(
            """
            CREATE TRIGGER force_add_event_failure
            BEFORE INSERT ON server_events
            WHEN NEW.event_type = 'added'
            BEGIN
                SELECT RAISE(ABORT, 'forced add failure');
            END
            """
        )
        self.conn.commit()

        with self.assertRaises(NexusError) as raised:
            add_server(self.conn, "Rollback Add", "owner/rollback-add")
        self.assertIn("forced add failure", str(raised.exception))
        self.assertEqual(list_servers(self.conn), [])
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM server_events").fetchone()[0],
            0,
        )

    def test_retire_server_rolls_back_when_event_insert_fails(self):
        server = add_server(self.conn, "Rollback Retire", "owner/rollback-retire")
        self.conn.execute(
            """
            CREATE TRIGGER force_retire_event_failure
            BEFORE INSERT ON server_events
            WHEN NEW.event_type = 'retired'
            BEGIN
                SELECT RAISE(ABORT, 'forced retire failure');
            END
            """
        )
        self.conn.commit()

        with self.assertRaises(NexusError) as raised:
            retire_server(self.conn, server.id, "forced")
        self.assertIn("forced retire failure", str(raised.exception))
        self.assertFalse(get_server(self.conn, server.id).is_retired)
        details = get_server_details(self.conn, server.id)
        self.assertEqual(
            [event.event_type for event in details.events], ["added"]
        )

    def test_two_connections_cannot_double_retire(self):
        conn2 = connect(self.path)
        self.addCleanup(conn2.close)
        server = add_server(self.conn, "Race", "owner/race")

        self.assertFalse(get_server(self.conn, server.id).is_retired)
        self.assertFalse(get_server(conn2, server.id).is_retired)

        retire_server(self.conn, server.id, "first")
        with self.assertRaises(ConflictError):
            retire_server(conn2, server.id, "second")

        details = get_server_details(self.conn, server.id)
        self.assertEqual(
            [event.event_type for event in details.events],
            ["added", "retired"],
        )
        self.assertEqual(details.events[-1].reason, "first")

    def test_conditional_update_blocks_stale_retirement(self):
        conn2 = connect(self.path)
        self.addCleanup(conn2.close)
        server = add_server(self.conn, "Stale", "owner/stale")
        now = "2026-01-01T00:00:00Z"

        cursor = conn2.execute(
            "UPDATE servers SET retired_at = ?, retired_reason = ? "
            "WHERE id = ? AND retired_at IS NULL",
            (now, "second", server.id),
        )
        self.assertEqual(cursor.rowcount, 1)
        conn2.execute(
            "INSERT INTO server_events "
            "(server_id, event_type, reason, created_at) "
            "VALUES (?, 'retired', ?, ?)",
            (server.id, "second", now),
        )
        conn2.commit()

        cursor = self.conn.execute(
            "UPDATE servers SET retired_at = ?, retired_reason = ? "
            "WHERE id = ? AND retired_at IS NULL",
            (now, "first", server.id),
        )
        self.assertEqual(cursor.rowcount, 0)
        self.conn.rollback()

        details = get_server_details(self.conn, server.id)
        self.assertEqual(
            [event.event_type for event in details.events],
            ["added", "retired"],
        )
        self.assertEqual(details.events[-1].reason, "second")

    def test_retirement_cannot_be_reversed_or_repeated_in_sql(self):
        server = add_server(self.conn, "One Way", "owner/oneway")
        retire_server(self.conn, server.id, "done")
        for sql in [
            "UPDATE servers SET retired_at = NULL WHERE id = ?",
            "UPDATE servers SET retired_at = '2030-01-01T00:00:00Z' WHERE id = ?",
        ]:
            with self.subTest(sql=sql):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.conn.execute(sql, (server.id,))
                self.conn.rollback()


if __name__ == "__main__":
    unittest.main()
