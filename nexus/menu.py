import sys
from pathlib import Path

from . import __version__
from .db import database_status, open_db
from .errors import NexusError
from .registry import add_server, get_server_details, list_servers, retire_server
from .ui import (
    print_added,
    print_header,
    print_retired,
    print_server_details,
    print_server_table,
    print_status,
    short_id,
)


def _out(out):
    return out or sys.stdout


def _prompt(input_func, text: str) -> str:
    return input_func(text).strip()


def run_menu(
    db_path: Path | str,
    *,
    color: bool = False,
    input_func=input,
    out=None,
) -> int:
    out = _out(out)
    status = database_status(db_path)
    print_header(status, color=color, out=out)

    if not status["initialized"]:
        if status["exists"]:
            print("Database exists but is not initialized.", file=out)
        else:
            print("Database not initialized.", file=out)
        print("Run: nexus init", file=out)
        return 1

    while True:
        status = database_status(db_path)
        print_header(status, color=color, out=out)
        print("1. View Registry", file=out)
        print("2. Add Server", file=out)
        print("3. Server Details", file=out)
        print("4. Retire Server", file=out)
        print("5. Database Status", file=out)
        print("0. Exit", file=out)

        try:
            choice = _prompt(input_func, "Select an option: ")
        except (EOFError, KeyboardInterrupt):
            print(file=out)
            return 0

        if choice == "0":
            return 0

        try:
            if choice == "1":
                with open_db(db_path) as conn:
                    print_server_table(list_servers(conn), out=out)
            elif choice == "2":
                name = _prompt(input_func, "Server name: ")
                repository = _prompt(
                    input_func,
                    "GitHub repository (owner/repo or https://github.com/owner/repo): ",
                )
                description = _prompt(input_func, "Description (optional): ")
                with open_db(db_path) as conn:
                    server = add_server(conn, name, repository, description or None)
                print_added(server, out=out)
            elif choice == "3":
                value = _prompt(input_func, "Server ID or prefix: ")
                with open_db(db_path) as conn:
                    details = get_server_details(conn, value)
                print_server_details(details, out=out)
            elif choice == "4":
                value = _prompt(input_func, "Server ID or prefix: ")
                with open_db(db_path) as conn:
                    details = get_server_details(conn, value)
                    print_server_details(details, out=out)
                    if details.server.is_retired:
                        print("Server is already retired.", file=out)
                        continue
                    confirm = _prompt(
                        input_func,
                        f"Retire '{details.server.name}' ({short_id(details.server.id)})? "
                        "Record and history will be preserved. [y/N]: ",
                    ).lower()
                    if confirm not in ("y", "yes"):
                        print("Cancelled.", file=out)
                        continue
                    reason = _prompt(input_func, "Reason (optional): ")
                    server = retire_server(conn, details.server.id, reason or None)
                print_retired(server, out=out)
            elif choice == "5":
                print_status(database_status(db_path), out=out)
            else:
                print("Unknown option. Enter 0-5.", file=out)
        except NexusError as exc:
            print(f"Error: {exc}", file=out)
        except (EOFError, KeyboardInterrupt):
            print(file=out)
            return 0

        print(file=out)
