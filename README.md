# NEXUS

NEXUS 0.1 is a local-first, terminal-only registry for MCP server records.

This version **records registry data only**. It does not fetch repository
contents, execute repository code, connect to MCP servers, invoke tools, store
credentials, modify client configurations, or grant client access. A record in
NEXUS is not an authorization decision.

Inspection, identity resolution, registration, governance, and client
associations are intentionally not implemented in 0.1. They are kept as separate
future concepts and do not appear as menu actions or database features here.

## Requirements

- Python 3.10 or newer (verified with Python 3.14.10)
- SQLite through Python's standard-library `sqlite3` module, with WAL support
- A POSIX-style filesystem for `0600` database and `0700` directory permissions
- A terminal for the interactive menu; direct CLI commands work without one

No third-party packages are required.

## Setup

From the repository root:

```bash
python3 --version
python3 -m nexus --version
```

Initialize the database:

```bash
python3 -m nexus init
```

The default database is:

```text
~/.local/share/nexus/nexus.db
```

Override it with `NEXUS_DB` or `--db`:

```bash
NEXUS_DB=./nexus.db python3 -m nexus init
python3 -m nexus --db ./nexus.db status
```

### Clean checkout

NEXUS does not depend on this working directory, the user's real home
directory, an existing database, or any local configuration. To verify an
isolated copy, use a fresh `HOME` and `XDG_DATA_HOME` so the default database is
kept outside your real home directory:

```bash
mkdir -p /tmp/nexus-checkout
cp -a . /tmp/nexus-checkout/NEXUS
cd /tmp/nexus-checkout/NEXUS

export HOME=/tmp/nexus-checkout/home
export XDG_DATA_HOME=/tmp/nexus-checkout/data
export NO_COLOR=1
mkdir -p "$HOME" "$XDG_DATA_HOME"

python3 -m nexus --version
python3 -m nexus init
python3 -m nexus add --name "Clean Checkout" --repo owner/repo
python3 -m nexus list
```

The automated suite performs the same verification in a temporary staging copy.

## Launch

Interactive menu:

```bash
python3 -m nexus
# or
python3 -m nexus menu
```

Optional checkout-local launcher:

```bash
chmod +x bin/nexus
./bin/nexus --version
./bin/nexus
```

To use the short `nexus` command from the checkout:

```bash
export PATH="$PWD/bin:$PATH"
nexus --version
```

## Commands

```text
nexus                     Launch the interactive menu
nexus menu                Launch the interactive menu
nexus init                Initialize or migrate the database
nexus status              Show database status and registry counts
nexus list                List registered servers
nexus add                 Add a server
nexus show <id>           Show server details and history
nexus retire <id>         Retire a server; record and history are preserved
nexus --help              Show command help
nexus --version           Show version
```

Global options:

```text
--db PATH                 Use a specific SQLite database
--no-color                Disable terminal colors
```

### Add a server

Non-interactive:

```bash
python3 -m nexus add \
  --name "Example Server" \
  --repo "https://github.com/example/example-server" \
  --description "Local registry record"
```

`--repo` accepts either `owner/repo` or an `https://github.com/owner/repo` URL.
Only GitHub repository URLs are accepted. URLs containing credentials, query
strings, fragments, or subpaths are rejected.

Interactive:

```bash
python3 -m nexus add
```

### List and inspect

```bash
python3 -m nexus list
python3 -m nexus show 1234abcd
```

`show` accepts a full UUID or a unique prefix of at least four characters.

### Retire

```bash
python3 -m nexus retire 1234abcd --reason "No longer used" --yes
```

Retirement sets `retired_at` and records a retirement event. The server row and
all history remain in the database. There is no hard-delete command.

Without `--yes`, retirement requires an interactive confirmation.

### Status

```bash
python3 -m nexus status
```

Shows the database path, initialization state, schema version, file size,
integrity result, and total/active/retired counts.

## Interactive menu

```text
1. View Registry
2. Add Server
3. Server Details
4. Retire Server
5. Database Status
0. Exit
```

The header shows the NEXUS version, database status, and registry counts.
Colors are used only when the output is a terminal and `NO_COLOR` is not set.
Otherwise output is plain text.

## Database

The database uses forward-only SQL migrations stored in
`nexus/migrations/`. `nexus init` is idempotent and applies pending migrations.
The schema records:

- `servers` — current stable server record and retirement state
- `server_events` — append-only added/retired history
- `schema_migrations` — applied migration versions and checksums

Database triggers prevent deleting servers, mutating server identity fields,
retiring twice, and changing or deleting event history.

Before using the database for normal commands, NEXUS verifies the applied
migration version, migration checksums, and required protection triggers. A
newer, incomplete, altered, or unprotected schema is refused with a controlled
error. `nexus status` remains a read-only diagnostic and can still report on a
database that normal commands refuse.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Tests create isolated temporary databases and never initialize or modify the
default database. They do not require network access, MCP connections, external
tools, or third-party packages. The suite includes a clean staging-copy smoke
test that runs with temporary `HOME` and `XDG_DATA_HOME` values and verifies the
real default database is unchanged.

## Project layout

```text
NEXUS/
├── bin/nexus
├── nexus/
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py
│   ├── config.py
│   ├── db.py
│   ├── errors.py
│   ├── menu.py
│   ├── migrations/0001_initial.sql
│   ├── registry.py
│   ├── ui.py
│   └── validation.py
├── tests/
│   ├── __init__.py
│   ├── support.py
│   ├── test_clean_checkout.py
│   ├── test_cli.py
│   ├── test_config.py
│   ├── test_database.py
│   ├── test_menu.py
│   ├── test_registry.py
│   ├── test_security.py
│   └── test_validation.py
├── .gitignore
├── LICENSE
└── README.md
```

## Security notes

- User input is validated and rendered as plain text with control characters
  and Unicode surrogate code points rejected.
- Normal commands refuse newer, altered, incomplete, or unprotected schemas;
  `nexus status` remains a diagnostic.
- Repository URLs are validated but never fetched.
- No credentials are collected or stored.
- No client configuration files are read or written.
- No MCP connections are made.
- No permission or access-control claim is made.
