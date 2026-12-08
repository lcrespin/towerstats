"""SQLite storage: raw journal (append-only), keys, nonces, sheet state, derived tables.

Layer 1 (never updated nor deleted): snapshots.
Layer 2 (dropped and rebuilt by src.derive): day_rows, sessions, derived_meta.
"""

import os
import sqlite3
from datetime import datetime, timezone
from typing import Optional

BASE_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_ENV = "TOWERSTATS_DB"
DEFAULT_DB_PATH = os.path.join(BASE_PATH, "instance", "towerstats.db")

MIGRATIONS = [
    # 1: journal, keys, nonces, sheet state, derived tables.
    """
    CREATE TABLE snapshots (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL,
        received_at TEXT NOT NULL,
        team_id TEXT,
        day TEXT,
        value_raw TEXT,
        value_canonical TEXT,
        content_hash TEXT NOT NULL,
        verdict TEXT NOT NULL,
        import_run INTEGER
    );
    CREATE UNIQUE INDEX snapshots_stored_hash ON snapshots(content_hash) WHERE verdict = 'stored';
    CREATE INDEX snapshots_team_day ON snapshots(team_id, day);
    CREATE INDEX snapshots_hash ON snapshots(content_hash);
    CREATE TRIGGER snapshots_no_update BEFORE UPDATE ON snapshots
        BEGIN SELECT RAISE(ABORT, 'snapshots: journal en ajout seul'); END;
    CREATE TRIGGER snapshots_no_delete BEFORE DELETE ON snapshots
        BEGIN SELECT RAISE(ABORT, 'snapshots: journal en ajout seul'); END;

    CREATE TABLE api_keys (
        key_id TEXT PRIMARY KEY,
        secret TEXT NOT NULL,
        created_at TEXT NOT NULL,
        revoked_at TEXT,
        last_used_at TEXT
    );

    CREATE TABLE nonces (
        key_id TEXT NOT NULL,
        nonce TEXT NOT NULL,
        seen_at REAL NOT NULL,
        PRIMARY KEY (key_id, nonce)
    );

    CREATE TABLE sheet_imports (
        run INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        ok INTEGER NOT NULL DEFAULT 0,
        rows_seen INTEGER NOT NULL DEFAULT 0,
        stored INTEGER NOT NULL DEFAULT 0,
        duplicates INTEGER NOT NULL DEFAULT 0,
        superseded INTEGER NOT NULL DEFAULT 0,
        rejected INTEGER NOT NULL DEFAULT 0,
        error TEXT
    );

    CREATE TABLE sheet_presence (
        position INTEGER PRIMARY KEY,
        team_id TEXT NOT NULL,
        day TEXT NOT NULL,
        content_hash TEXT NOT NULL
    );

    CREATE TABLE sheet_seen (
        team_id TEXT NOT NULL,
        day TEXT NOT NULL,
        PRIMARY KEY (team_id, day)
    );

    CREATE TABLE day_rows (
        ord INTEGER PRIMARY KEY,
        team_id TEXT NOT NULL,
        day TEXT NOT NULL,
        seq INTEGER NOT NULL REFERENCES snapshots(seq)
    );

    CREATE TABLE sessions (
        ord INTEGER PRIMARY KEY,
        group_id TEXT NOT NULL,
        day TEXT NOT NULL,
        mode TEXT NOT NULL,
        session_json TEXT NOT NULL
    );

    CREATE TABLE derived_meta (
        k TEXT PRIMARY KEY,
        v TEXT NOT NULL
    );
    """,
]


def db_path(path: Optional[str] = None) -> str:
    return path or os.environ.get(DB_ENV) or DEFAULT_DB_PATH


def utc_minute(now: Optional[datetime] = None) -> str:
    """UTC timestamp truncated to the minute (anonymity: no finer time is stored)."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return current.replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%MZ")


def connect(path: Optional[str] = None) -> sqlite3.Connection:
    """Open (and create or migrate) the database. Transactions are explicit (BEGIN ... COMMIT)."""
    target = db_path(path)
    is_new = target != ":memory:" and not os.path.exists(target)
    if target != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    conn = sqlite3.connect(target, isolation_level=None, timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    if target != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        if is_new:
            try:
                os.chmod(target, 0o600)
            except OSError:
                pass
    migrate(conn)
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    return row["v"] or 0


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, each in its own transaction. Returns the schema version."""
    current = schema_version(conn)
    for number, script in enumerate(MIGRATIONS, start=1):
        if number <= current:
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in _split_sql(script):
                conn.execute(statement)
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (number,))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        current = number
    return current


def _split_sql(script: str):
    """Split a migration into statements, keeping trigger bodies (BEGIN ... END;) whole."""
    statements, buffer = [], []
    for line in script.strip().splitlines():
        buffer.append(line)
        candidate = "\n".join(buffer).strip()
        if candidate.endswith(";") and sqlite3.complete_statement(candidate):
            statements.append(candidate)
            buffer = []
    if "\n".join(buffer).strip():
        statements.append("\n".join(buffer).strip())
    return statements
