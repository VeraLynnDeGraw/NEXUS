import os
from pathlib import Path


def default_db_path() -> Path:
    override = os.environ.get("NEXUS_DB")
    if override:
        return Path(override).expanduser()

    data_home = os.environ.get("XDG_DATA_HOME")
    if data_home:
        base = Path(data_home).expanduser()
    else:
        base = Path.home() / ".local" / "share"
    return base / "nexus" / "nexus.db"


def resolve_db_path(value: str | None = None) -> Path:
    if value:
        return Path(value).expanduser()
    return default_db_path()
