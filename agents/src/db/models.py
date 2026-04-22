"""SQLite data model for GenDash — replaces in-memory DashboardState."""

import sqlite3
import uuid
from pathlib import Path
from typing import Optional

_DB_PATH: Optional[str] = None
_connection: Optional[sqlite3.Connection] = None

SCHEMA_SQL = """\
-- 1. Core Identity & Organization
CREATE TABLE IF NOT EXISTS users (
    id          TEXT PRIMARY KEY,
    email       TEXT NOT NULL UNIQUE,
    role        TEXT NOT NULL DEFAULT 'Viewer' CHECK(role IN ('Admin', 'Viewer')),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS workspaces (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    owner_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Semantic Layer (Business Glossary)
CREATE TABLE IF NOT EXISTS semantic_glossary (
    id              TEXT PRIMARY KEY,
    workspace_id    TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    table_name      TEXT NOT NULL,
    column_name     TEXT NOT NULL,
    friendly_name   TEXT,
    description     TEXT,
    is_metric       BOOLEAN NOT NULL DEFAULT 0,
    sql_expression  TEXT,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. State & Conversation Persistence
CREATE TABLE IF NOT EXISTS sessions (
    id              TEXT PRIMARY KEY,
    workspace_id    TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title           TEXT,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_active_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    generated_sql   TEXT,
    feedback        TEXT CHECK(feedback IN ('up', 'down', NULL)),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 4. Assets & Curation
CREATE TABLE IF NOT EXISTS saved_charts (
    id              TEXT PRIMARY KEY,
    workspace_id    TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    session_id      TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    title           TEXT NOT NULL,
    vega_spec       TEXT NOT NULL,  -- JSON stored as text
    executed_sql    TEXT,
    created_by      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dashboards (
    id              TEXT PRIMARY KEY,
    workspace_id    TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    title           TEXT NOT NULL,
    layout_config   TEXT,  -- JSON stored as text
    created_by      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dashboard_charts (
    dashboard_id    TEXT NOT NULL REFERENCES dashboards(id) ON DELETE CASCADE,
    chart_id        TEXT NOT NULL REFERENCES saved_charts(id) ON DELETE CASCADE,
    position_index  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (dashboard_id, chart_id)
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_sessions_workspace ON sessions(workspace_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);
CREATE INDEX IF NOT EXISTS idx_saved_charts_workspace ON saved_charts(workspace_id);
CREATE INDEX IF NOT EXISTS idx_glossary_workspace ON semantic_glossary(workspace_id);
CREATE INDEX IF NOT EXISTS idx_dashboard_charts_dashboard ON dashboard_charts(dashboard_id);
"""


def new_id() -> str:
    """Generate a new UUID string."""
    return str(uuid.uuid4())


def init_db(db_path: str = ":memory:") -> sqlite3.Connection:
    """Initialize the database, create tables, and return the connection."""
    global _DB_PATH, _connection
    _DB_PATH = db_path
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    _connection = conn
    return conn


def get_db() -> sqlite3.Connection:
    """Get the current database connection, initializing if needed."""
    global _connection
    if _connection is None:
        _connection = init_db()
    return _connection
