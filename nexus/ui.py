import os
import re
import sys
from datetime import datetime

from . import __version__
from .registry import Server, ServerDetails

_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def supports_color(stream=None) -> bool:
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def paint(text: str, code: str, enabled: bool) -> str:
    if not enabled:
        return text
    return f"\033[{code}m{text}\033[0m"


def sanitize(value: object) -> str:
    text = "" if value is None else str(value)
    text = _ANSI_RE.sub("", text)
    return _CONTROL_RE.sub("", text)


def short_id(value: str) -> str:
    return value[:8]


def format_time(value: str | None) -> str:
    if not value:
        return "-"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return sanitize(value)


def _truncate(value: object, width: int) -> str:
    text = " ".join(sanitize(value).split())
    if len(text) <= width:
        return text
    return text[: max(0, width - 3)] + "..."


def _size(bytes_value: int) -> str:
    if bytes_value < 1024:
        return f"{bytes_value} B"
    if bytes_value < 1024 * 1024:
        return f"{bytes_value / 1024:.1f} KiB"
    return f"{bytes_value / (1024 * 1024):.1f} MiB"


def _write(out, text: str = "") -> None:
    print(text, file=out or sys.stdout)


def print_header(status: dict, color: bool = False, out=None) -> None:
    out = out or sys.stdout
    line = "=" * 62
    title = paint("NEXUS", "1;36", color)
    version = paint(f"v{__version__}", "36", color)
    _write(out, line)
    _write(out, f"  {title} {version}  |  Local MCP Server Registry")
    _write(out, line)
    _write(out, f"Database : {sanitize(status['path'])}")
    if status["initialized"]:
        counts = status["counts"]
        _write(out, f"Status   : ready  |  schema v{status['schema_version']}")
        _write(
            out,
            "Registry : "
            f"{counts['total']} total  |  {counts['active']} active  |  "
            f"{counts['retired']} retired",
        )
    elif status["exists"]:
        _write(out, "Status   : database present but not initialized")
        _write(out, "Registry : 0 servers")
    else:
        _write(out, "Status   : not initialized")
        _write(out, "Registry : 0 servers")
    _write(out, "-" * 62)


def print_status(status: dict, out=None) -> None:
    out = out or sys.stdout
    _write(out, "Database Status")
    _write(out, f"  Path            : {sanitize(status['path'])}")
    _write(out, f"  Exists          : {'yes' if status['exists'] else 'no'}")
    _write(out, f"  Initialized     : {'yes' if status['initialized'] else 'no'}")
    _write(out, f"  Schema version  : {status['schema_version']}")
    _write(out, f"  Size            : {_size(status['size_bytes'])}")
    if status["integrity"] is not None:
        _write(out, f"  Integrity       : {sanitize(status['integrity'])}")
    counts = status["counts"]
    _write(out, f"  Servers         : {counts['total']} total")
    _write(out, f"  Active          : {counts['active']}")
    _write(out, f"  Retired         : {counts['retired']}")


def print_server_table(servers: list[Server], out=None) -> None:
    out = out or sys.stdout
    if not servers:
        _write(out, "No servers registered.")
        return

    headers = ("ID", "NAME", "REPOSITORY", "STATUS", "CREATED")
    rows = [
        (
            short_id(server.id),
            _truncate(server.name, 28),
            _truncate(server.repository_url.replace("https://github.com/", ""), 36),
            server.status,
            format_time(server.created_at),
        )
        for server in servers
    ]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        for index in range(len(headers))
    ]
    _write(out, "  ".join(headers[index].ljust(widths[index]) for index in range(len(headers))))
    _write(out, "  ".join("-" * width for width in widths))
    for row in rows:
        _write(out, "  ".join(row[index].ljust(widths[index]) for index in range(len(headers))))


def print_server_details(details: ServerDetails, out=None) -> None:
    out = out or sys.stdout
    server = details.server
    _write(out, "Server Details")
    _write(out, f"  ID           : {server.id}")
    _write(out, f"  Name         : {sanitize(server.name)}")
    _write(out, f"  Repository   : {sanitize(server.repository_url)}")
    _write(out, f"  Status       : {server.status}")
    _write(out, f"  Created      : {format_time(server.created_at)}")
    _write(out, f"  Retired      : {format_time(server.retired_at)}")
    if server.retired_reason:
        _write(out, f"  Retire reason: {sanitize(server.retired_reason)}")
    if server.description:
        _write(out, "  Description  :")
        for line in sanitize(server.description).splitlines():
            _write(out, f"    {line}")
    _write(out, "  History      :")
    if not details.events:
        _write(out, "    (no events)")
    for event in details.events:
        reason = f" - {sanitize(event.reason)}" if event.reason else ""
        _write(
            out,
            f"    #{event.id}  {format_time(event.created_at)}  "
            f"{event.event_type}{reason}",
        )


def print_added(server: Server, out=None) -> None:
    out = out or sys.stdout
    _write(out, f"Added server '{sanitize(server.name)}' ({short_id(server.id)}).")


def print_retired(server: Server, out=None) -> None:
    out = out or sys.stdout
    _write(out, f"Retired server '{sanitize(server.name)}' ({short_id(server.id)}).")
    _write(out, "Record and history preserved.")
