import hashlib
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .errors import DatabaseNotInitialized, NexusError

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
_MIGRATION_RE = re.compile(r"^(\d{4})_([A-Za-z0-9_]+)\.sql$")
_REQUIRED_TABLES = ("servers", "server_events", "schema_migrations")
_REQUIRED_TRIGGERS = (
    "trg_servers_no_delete",
    "trg_servers_immutable_fields",
    "trg_servers_no_retire_twice",
    "trg_server_events_no_update",
    "trg_server_events_no_delete",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _require_schema(conn: sqlite3.Connection) -> None:
    if any(not _table_exists(conn, name) for name in _REQUIRED_TABLES):
        raise DatabaseNotInitialized(
            "Database is not initialized. Run: nexus init"
        )


def connect(
    path: Path | str,
    *,
    create: bool = False,
    require_schema: bool = True,
) -> sqlite3.Connection:
    path = Path(path).expanduser()
    if create:
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise NexusError(
                f"Could not create database directory {path.parent}: {exc}"
            ) from exc
    elif not path.is_file():
        if path.exists():
            raise NexusError(f"Database path is not a regular file: {path}")
        raise DatabaseNotInitialized(
            f"Database not found at {path}. Run: nexus init"
        )

    try:
        conn = sqlite3.connect(str(path), timeout=5.0)
    except sqlite3.Error as exc:
        raise NexusError(f"Could not open database: {exc}") from exc

    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")

    if require_schema:
        try:
            _require_schema(conn)
            _preflight_schema(conn)
        except Exception:
            conn.close()
            raise

    if create:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    return conn


@contextmanager
def open_db(path: Path | str):
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()


def _ensure_schema_migrations(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            checksum TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )


def _load_migrations() -> list[tuple[int, str, str]]:
    migrations: list[tuple[int, str, str]] = []
    versions: set[int] = set()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        match = _MIGRATION_RE.fullmatch(path.name)
        if not match:
            raise NexusError(f"Invalid migration filename: {path.name}")
        version = int(match.group(1))
        if version in versions:
            raise NexusError(f"Duplicate migration version: {version}")
        versions.add(version)
        migrations.append((version, path.name, path.read_text(encoding="utf-8")))
    return migrations


def _migration_checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _preflight_schema(conn: sqlite3.Connection) -> None:
    """Validate migrations and required protections without writing."""
    migrations = _load_migrations()
    known = {version: (name, sql) for version, name, sql in migrations}
    rows = conn.execute(
        "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
    ).fetchall()
    applied = {int(row["version"]): row for row in rows}

    unknown = sorted(set(applied) - set(known))
    if unknown:
        raise NexusError(
            "Database schema is newer than this program. "
            f"Unknown migration version(s): {', '.join(map(str, unknown))}"
        )

    expected_version = max(known) if known else 0
    applied_version = max(applied) if applied else 0
    if applied_version < expected_version:
        raise NexusError("Database schema is not up to date. Run: nexus init")

    missing = sorted(
        version
        for version in known
        if version <= applied_version and version not in applied
    )
    if missing:
        raise NexusError(
            "Database migration history is incomplete. Run: nexus init"
        )

    for version, row in sorted(applied.items()):
        name, sql = known[version]
        if row["checksum"] != _migration_checksum(sql):
            raise NexusError(
                f"Migration checksum mismatch for {name}. "
                "Refusing to use the database."
            )

    existing_triggers = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        )
    }
    missing_triggers = [
        name for name in _REQUIRED_TRIGGERS if name not in existing_triggers
    ]
    if missing_triggers:
        raise NexusError(
            "Database schema is missing required protections: "
            f"{', '.join(missing_triggers)}. Refusing to use the database."
        )


def _split_statements(sql: str) -> list[str]:
    """Split SQL without using executescript, preserving trigger bodies."""
    statements: list[str] = []
    buffer: list[str] = []
    for char in sql:
        buffer.append(char)
        if char == ";":
            candidate = "".join(buffer)
            if sqlite3.complete_statement(candidate):
                statement = candidate.strip()
                if statement:
                    statements.append(statement)
                buffer.clear()
    remainder = "".join(buffer).strip()
    if remainder:
        raise NexusError("Migration contains an incomplete SQL statement.")
    return statements


def init_db(path: Path | str) -> dict:
    path = Path(path).expanduser()
    created = not path.exists()
    conn = connect(path, create=True, require_schema=False)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        _ensure_schema_migrations(conn)

        applied_rows = conn.execute(
            "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
        ).fetchall()
        applied = {int(row["version"]): row for row in applied_rows}

        migrations = _load_migrations()
        known_versions = {version for version, _, _ in migrations}
        newer = sorted(set(applied) - known_versions)
        if newer:
            raise NexusError(
                "Database schema is newer than this program. "
                f"Unknown migration version(s): {', '.join(map(str, newer))}"
            )

        for version, name, sql in migrations:
            checksum = _migration_checksum(sql)
            if version in applied:
                if applied[version]["checksum"] != checksum:
                    raise NexusError(
                        f"Migration checksum mismatch for {name}. "
                        "Refusing to modify the database."
                    )
                continue

            conn.execute("BEGIN IMMEDIATE")
            try:
                for statement in _split_statements(sql):
                    conn.execute(statement)
                conn.execute(
                    """
                    INSERT INTO schema_migrations (version, name, checksum, applied_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (version, name, checksum, utc_now()),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

        version = schema_version(conn)
        conn.execute(f"PRAGMA user_version = {version}")
        conn.commit()
    finally:
        conn.close()

    try:
        os.chmod(path, 0o600)
    except OSError:
        pass

    return {"path": str(path), "created": created, "version": version}


def schema_version(conn: sqlite3.Connection) -> int:
    if not _table_exists(conn, "schema_migrations"):
        return 0
    row = conn.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
    return int(row["version"]) if row and row["version"] is not None else 0


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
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


def database_status(path: Path | str) -> dict:
    path = Path(path).expanduser()
    result = {
        "path": str(path),
        "exists": path.is_file(),
        "initialized": False,
        "schema_version": 0,
        "counts": {"total": 0, "active": 0, "retired": 0},
        "size_bytes": 0,
        "integrity": None,
    }
    if path.exists() and not path.is_file():
        raise NexusError(f"Database path is not a regular file: {path}")
    if not path.is_file():
        return result

    try:
        conn = connect(path, require_schema=False)
    except NexusError:
        raise
    except sqlite3.Error as exc:
        raise NexusError(f"Database could not be read: {exc}") from exc

    try:
        result["schema_version"] = schema_version(conn)
        result["initialized"] = _table_exists(conn, "servers") and _table_exists(
            conn, "schema_migrations"
        )
        if result["initialized"]:
            result["counts"] = _counts(conn)
        result["size_bytes"] = path.stat().st_size
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            result["integrity"] = integrity[0] if integrity else None
        except sqlite3.Error:
            result["integrity"] = "error"
    finally:
        conn.close()

    return result
