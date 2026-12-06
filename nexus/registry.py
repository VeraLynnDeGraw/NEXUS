import sqlite3
import uuid
from dataclasses import dataclass

from .db import utc_now
from .errors import ConflictError, NexusError, NotFoundError
from .validation import (
    normalize_repository_url,
    validate_description,
    validate_name,
    validate_reason,
    validate_server_id_prefix,
)


@dataclass(frozen=True)
class Server:
    id: str
    name: str
    repository_url: str
    description: str | None
    created_at: str
    retired_at: str | None
    retired_reason: str | None

    @property
    def is_retired(self) -> bool:
        return self.retired_at is not None

    @property
    def status(self) -> str:
        return "retired" if self.is_retired else "active"


@dataclass(frozen=True)
class ServerEvent:
    id: int
    event_type: str
    reason: str | None
    created_at: str


@dataclass(frozen=True)
class ServerDetails:
    server: Server
    events: tuple[ServerEvent, ...]


def _to_server(row: sqlite3.Row) -> Server:
    return Server(
        id=row["id"],
        name=row["name"],
        repository_url=row["repository_url"],
        description=row["description"],
        created_at=row["created_at"],
        retired_at=row["retired_at"],
        retired_reason=row["retired_reason"],
    )


def _to_event(row: sqlite3.Row) -> ServerEvent:
    return ServerEvent(
        id=int(row["id"]),
        event_type=row["event_type"],
        reason=row["reason"],
        created_at=row["created_at"],
    )


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN retired_at IS NULL THEN 1 ELSE 0 END), 0) AS active,
            COALESCE(SUM(CASE WHEN retired_at IS NOT NULL THEN 1 ELSE 0 END), 0) AS retired
        FROM servers
        """
    ).fetchone()
    return {
        "total": int(row["total"]),
        "active": int(row["active"]),
        "retired": int(row["retired"]),
    }


def resolve_server_id(conn: sqlite3.Connection, value: str) -> str:
    prefix = validate_server_id_prefix(value)
    row = conn.execute("SELECT id FROM servers WHERE id = ?", (prefix,)).fetchone()
    if row is not None:
        return row["id"]

    rows = conn.execute(
        "SELECT id FROM servers WHERE id LIKE ? ORDER BY id LIMIT 10",
        (prefix + "%",),
    ).fetchall()
    if not rows:
        raise NotFoundError(f"No server found matching '{prefix}'.")
    if len(rows) > 1:
        matches = ", ".join(row["id"][:8] for row in rows)
        raise NexusError(
            f"Server ID prefix '{prefix}' is ambiguous. Matches: {matches}"
        )
    return rows[0]["id"]


def add_server(
    conn: sqlite3.Connection,
    name: str | None,
    repository_url: str | None,
    description: str | None = None,
) -> Server:
    clean_name = validate_name(name)
    clean_url = normalize_repository_url(repository_url)
    clean_description = validate_description(description)
    server_id = str(uuid.uuid4())
    now = utc_now()

    try:
        with conn:
            conn.execute(
                """
                INSERT INTO servers
                    (id, name, repository_url, description, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (server_id, clean_name, clean_url, clean_description, now),
            )
            conn.execute(
                """
                INSERT INTO server_events (server_id, event_type, reason, created_at)
                VALUES (?, 'added', NULL, ?)
                """,
                (server_id, now),
            )
    except sqlite3.IntegrityError as exc:
        raise NexusError(f"Could not add server: {exc}") from exc

    return get_server(conn, server_id)


def list_servers(conn: sqlite3.Connection) -> list[Server]:
    rows = conn.execute(
        """
        SELECT id, name, repository_url, description, created_at,
               retired_at, retired_reason
        FROM servers
        ORDER BY
            CASE WHEN retired_at IS NULL THEN 0 ELSE 1 END,
            name COLLATE NOCASE,
            created_at
        """
    ).fetchall()
    return [_to_server(row) for row in rows]


def get_server(conn: sqlite3.Connection, value: str) -> Server:
    server_id = resolve_server_id(conn, value)
    row = conn.execute(
        """
        SELECT id, name, repository_url, description, created_at,
               retired_at, retired_reason
        FROM servers
        WHERE id = ?
        """,
        (server_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"No server found with ID {server_id}.")
    return _to_server(row)


def list_server_events(conn: sqlite3.Connection, server_id: str) -> list[ServerEvent]:
    rows = conn.execute(
        """
        SELECT id, event_type, reason, created_at
        FROM server_events
        WHERE server_id = ?
        ORDER BY id
        """,
        (server_id,),
    ).fetchall()
    return [_to_event(row) for row in rows]


def get_server_details(conn: sqlite3.Connection, value: str) -> ServerDetails:
    server = get_server(conn, value)
    return ServerDetails(
        server=server,
        events=tuple(list_server_events(conn, server.id)),
    )


def retire_server(
    conn: sqlite3.Connection,
    value: str,
    reason: str | None = None,
) -> Server:
    server = get_server(conn, value)
    if server.is_retired:
        raise ConflictError(f"Server '{server.name}' is already retired.")

    clean_reason = validate_reason(reason)
    now = utc_now()

    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE servers
                SET retired_at = ?, retired_reason = ?
                WHERE id = ? AND retired_at IS NULL
                """,
                (now, clean_reason, server.id),
            )
            if cursor.rowcount != 1:
                raise ConflictError(f"Server '{server.name}' is already retired.")
            conn.execute(
                """
                INSERT INTO server_events (server_id, event_type, reason, created_at)
                VALUES (?, 'retired', ?, ?)
                """,
                (server.id, clean_reason, now),
            )
    except sqlite3.IntegrityError as exc:
        raise NexusError(f"Could not retire server: {exc}") from exc

    return get_server(conn, server.id)
