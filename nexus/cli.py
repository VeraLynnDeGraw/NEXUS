import argparse
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .config import resolve_db_path
from .db import database_status, init_db, open_db
from .errors import NexusError, ValidationError
from .menu import run_menu
from .registry import add_server, get_server_details, list_servers, retire_server
from .ui import (
    print_added,
    print_retired,
    print_server_details,
    print_server_table,
    print_status,
    short_id,
    supports_color,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nexus",
        description="NEXUS 0.1 - local MCP server registry.",
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        help="SQLite database path (default: NEXUS_DB or the local data directory).",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable terminal colors.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"NEXUS {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("menu", help="Launch the interactive menu.")
    subparsers.add_parser("init", help="Initialize or migrate the database.")
    subparsers.add_parser("status", help="Show database status and registry counts.")
    subparsers.add_parser("list", help="List registered servers.")

    add_parser = subparsers.add_parser("add", help="Add a server.")
    add_parser.add_argument("--name", help="Server name.")
    add_parser.add_argument(
        "--repo",
        help="GitHub repository as owner/repo or https://github.com/owner/repo.",
    )
    add_parser.add_argument("--description", help="Optional description.")

    show_parser = subparsers.add_parser("show", help="Show server details and history.")
    show_parser.add_argument("id", help="Full server ID or a unique prefix.")

    retire_parser = subparsers.add_parser(
        "retire",
        help="Retire a server while preserving its record and history.",
    )
    retire_parser.add_argument("id", help="Full server ID or a unique prefix.")
    retire_parser.add_argument("--reason", help="Optional retirement reason.")
    retire_parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm retirement without an interactive prompt.",
    )

    return parser


def _ask(prompt: str) -> str:
    return input(prompt).strip()


def _is_interactive() -> bool:
    return bool(sys.stdin.isatty())


def _print_init(result: dict) -> None:
    print(f"Database: {result['path']}")
    if result["created"]:
        print("Initialized database.")
    else:
        print("Database is up to date.")
    print(f"Schema version: {result['version']}")


def _cmd_init(db_path: Path) -> int:
    result = init_db(db_path)
    _print_init(result)
    return 0


def _cmd_status(db_path: Path) -> int:
    status = database_status(db_path)
    print_status(status)
    if not status["initialized"]:
        print()
        print("Run: nexus init")
    return 0


def _cmd_list(db_path: Path) -> int:
    with open_db(db_path) as conn:
        print_server_table(list_servers(conn))
    return 0


def _cmd_add(db_path: Path, args: argparse.Namespace) -> int:
    with open_db(db_path) as conn:
        name = args.name
        repository = args.repo
        description = args.description

        if name is None:
            if not _is_interactive():
                raise ValidationError("Missing --name.")
            name = _ask("Server name: ")
        if repository is None:
            if not _is_interactive():
                raise ValidationError("Missing --repo.")
            repository = _ask(
                "GitHub repository (owner/repo or https://github.com/owner/repo): "
            )
        if description is None and _is_interactive():
            description = _ask("Description (optional): ") or None

        server = add_server(conn, name, repository, description)
    print_added(server)
    return 0


def _cmd_show(db_path: Path, args: argparse.Namespace) -> int:
    with open_db(db_path) as conn:
        print_server_details(get_server_details(conn, args.id))
    return 0


def _cmd_retire(db_path: Path, args: argparse.Namespace) -> int:
    with open_db(db_path) as conn:
        details = get_server_details(conn, args.id)
        print_server_details(details)
        if details.server.is_retired:
            raise NexusError(f"Server '{details.server.name}' is already retired.")

        if not args.yes:
            if not _is_interactive():
                raise ValidationError(
                    "Refusing to retire without --yes in non-interactive mode."
                )
            answer = _ask(
                f"Retire '{details.server.name}' "
                f"({short_id(details.server.id)})? "
                "Record and history will be preserved. [y/N]: "
            ).lower()
            if answer not in ("y", "yes"):
                print("Cancelled.")
                return 0

        reason = args.reason
        if reason is None and _is_interactive():
            reason = _ask("Reason (optional): ") or None

        server = retire_server(conn, details.server.id, reason)
    print_retired(server)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0

    db_path = resolve_db_path(args.db)
    color = supports_color(sys.stdout) and not args.no_color

    try:
        if args.command in (None, "menu"):
            return run_menu(db_path, color=color)
        if args.command == "init":
            return _cmd_init(db_path)
        if args.command == "status":
            return _cmd_status(db_path)
        if args.command == "list":
            return _cmd_list(db_path)
        if args.command == "add":
            return _cmd_add(db_path, args)
        if args.command == "show":
            return _cmd_show(db_path, args)
        if args.command == "retire":
            return _cmd_retire(db_path, args)
        parser.error(f"unknown command: {args.command}")
        return 2
    except NexusError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code
    except sqlite3.Error as exc:
        print(f"Error: database failure: {exc}", file=sys.stderr)
        return 1
    except EOFError:
        print("Cancelled.", file=sys.stderr)
        return 0
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
