"""Read side: sessions for the site, from SQLite or from the sheet CSV.

TOWERSTATS_SOURCE=csv (default) keeps the current path; =sqlite reads the derived sessions.
"""

import json
import os
import threading
from typing import Any, Dict, List, Optional

from . import db
from .data_manager import SessionDataManager
from .derive import ensure_current

SOURCE_ENV = "TOWERSTATS_SOURCE"
SOURCE_CSV = "csv"
SOURCE_SQLITE = "sqlite"
SOURCES = (SOURCE_CSV, SOURCE_SQLITE)

_lock = threading.Lock()
_conn = None
_conn_path: Optional[str] = None
_cache: Dict[str, Any] = {"build_id": None, "sessions": []}


def current_source() -> str:
    value = (os.environ.get(SOURCE_ENV) or SOURCE_CSV).strip().lower()
    return SOURCE_SQLITE if value == SOURCE_SQLITE else SOURCE_CSV


def sqlite_available() -> bool:
    """True when the SQLite base file exists (never creates it)."""
    path = db.db_path()
    return path == ":memory:" or os.path.exists(path)


def connection():
    """One shared connection per process (Gunicorn runs one worker with a few threads)."""
    global _conn, _conn_path
    path = db.db_path()
    with _lock:
        if _conn is None or _conn_path != path:
            _conn = db.connect(path)
            _conn_path = path
            ensure_current(_conn)
        return _conn


def reset_connection() -> None:
    global _conn, _conn_path
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn, _conn_path = None, None
        _cache.update(build_id=None, sessions=[])


def sqlite_sessions(conn=None) -> List[Dict[str, Any]]:
    """Derived sessions, newest first, decoded once per rebuild."""
    conn = conn or connection()
    with _lock:
        row = conn.execute("SELECT v FROM derived_meta WHERE k = 'build_id'").fetchone()
        build_id = row["v"] if row else None
        if build_id != _cache["build_id"]:
            sessions = [
                json.loads(r["session_json"])
                for r in conn.execute("SELECT session_json FROM sessions ORDER BY ord")
            ]
            _cache.update(build_id=build_id, sessions=sessions)
        # Callers may mutate sessions: hand out copies.
        return json.loads(json.dumps(_cache["sessions"]))


def csv_sessions() -> List[Dict[str, Any]]:
    manager = SessionDataManager()
    manager.load_all()
    return manager.get_sessions()


class DatabaseUnavailable(RuntimeError):
    pass


def load_sessions(source: Optional[str] = None) -> List[Dict[str, Any]]:
    """No silent fallback to the CSV: a missing or empty base is an error the logs must show.

    source: "csv" or "sqlite" chosen for this request; None = TOWERSTATS_SOURCE.
    """
    if (source or current_source()) == SOURCE_SQLITE:
        path = db.db_path()
        if path != ":memory:" and not os.path.exists(path):
            raise DatabaseUnavailable(f"TOWERSTATS_SOURCE=sqlite mais base SQLite introuvable : {path}")
        sessions = sqlite_sessions()
        if not sessions:
            raise DatabaseUnavailable(f"TOWERSTATS_SOURCE=sqlite mais aucune session en base : {path}")
        return sessions
    return csv_sessions()
