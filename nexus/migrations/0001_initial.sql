CREATE TABLE servers (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    repository_url TEXT NOT NULL CHECK (length(repository_url) BETWEEN 1 AND 300),
    description    TEXT CHECK (description IS NULL OR length(description) <= 1000),
    created_at     TEXT NOT NULL,
    retired_at     TEXT,
    retired_reason TEXT CHECK (retired_reason IS NULL OR length(retired_reason) <= 500),
    CHECK (retired_reason IS NULL OR retired_at IS NOT NULL)
);

CREATE TABLE server_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id  TEXT NOT NULL REFERENCES servers(id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    event_type TEXT NOT NULL CHECK (event_type IN ('added', 'retired')),
    reason     TEXT CHECK (reason IS NULL OR length(reason) <= 500),
    created_at TEXT NOT NULL
);

CREATE INDEX ix_servers_name ON servers(name COLLATE NOCASE);
CREATE INDEX ix_servers_retired ON servers(retired_at);
CREATE INDEX ix_server_events_server ON server_events(server_id, id);

CREATE TRIGGER trg_servers_no_delete
BEFORE DELETE ON servers
BEGIN
    SELECT RAISE(ABORT, 'servers cannot be deleted; retire the server instead');
END;

CREATE TRIGGER trg_servers_immutable_fields
BEFORE UPDATE ON servers
WHEN NEW.id IS NOT OLD.id
  OR NEW.name IS NOT OLD.name
  OR NEW.repository_url IS NOT OLD.repository_url
  OR NEW.description IS NOT OLD.description
  OR NEW.created_at IS NOT OLD.created_at
BEGIN
    SELECT RAISE(ABORT, 'server identity fields are immutable');
END;

CREATE TRIGGER trg_servers_no_retire_twice
BEFORE UPDATE ON servers
WHEN OLD.retired_at IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'server is already retired');
END;

CREATE TRIGGER trg_server_events_no_update
BEFORE UPDATE ON server_events
BEGIN
    SELECT RAISE(ABORT, 'server_events is append-only');
END;

CREATE TRIGGER trg_server_events_no_delete
BEFORE DELETE ON server_events
BEGIN
    SELECT RAISE(ABORT, 'server_events is append-only');
END;
