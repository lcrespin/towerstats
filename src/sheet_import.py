"""Import the published sheet CSV (read-only) through the same ingest() as the POST.

Never writes to the sheet and never calls its Apps Script. Duplicate rows leave nothing in
the journal, only the run counters (sheet_imports). A failed run leaves sheet_presence as it
was, so nothing disappears by accident.
"""

import csv
import io
import sqlite3
import urllib.request
from datetime import datetime, timezone
from typing import Dict, Optional

from .config import CSV_URL
from .derive import rebuild
from .ingest import DUPLICATE, REJECTED, SHEET_SOURCE, STORED, SUPERSEDED, ingest
from .snapshot_validation import HISTORIQUE

CSV_COLUMNS = ("id", "date", "value")
FETCH_TIMEOUT_SECONDS = 30


class SheetImportError(Exception):
    pass


def fetch_csv_text(url: Optional[str] = None, path: Optional[str] = None) -> str:
    if path:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    with urllib.request.urlopen(url or CSV_URL, timeout=FETCH_TIMEOUT_SECONDS) as response:
        return response.read().decode("utf-8")


def import_csv_text(conn: sqlite3.Connection, csv_text: str, now: Optional[datetime] = None) -> Dict[str, int]:
    """One import run, atomic: journal new rows, replace the sheet state, rebuild derived tables."""
    now = now or datetime.now(timezone.utc)
    started = now.strftime("%Y-%m-%dT%H:%MZ")
    conn.execute("BEGIN IMMEDIATE")
    try:
        run = conn.execute("INSERT INTO sheet_imports (started_at) VALUES (?)", (started,)).lastrowid
        reader = csv.DictReader(io.StringIO(csv_text))
        if not reader.fieldnames or not all(col in reader.fieldnames for col in CSV_COLUMNS):
            raise SheetImportError("colonnes id, date, value absentes du CSV")
        counts = {"rows_seen": 0, STORED: 0, DUPLICATE: 0, SUPERSEDED: 0, REJECTED: 0}
        presence = []
        for position, row in enumerate(reader):
            if not row.get("value"):
                continue  # the site skips empty rows too
            counts["rows_seen"] += 1
            body = {key: row.get(key) or "" for key in CSV_COLUMNS}
            result = ingest(conn, SHEET_SOURCE, body, HISTORIQUE, now=now, import_run=run)
            counts[result.verdict] += 1
            if result.accepted:
                presence.append((position, result.snapshot.team_id, result.snapshot.day,
                                 result.snapshot.content_hash))
        if counts["rows_seen"] == 0:
            raise SheetImportError("CSV sans aucune ligne")

        conn.execute("DELETE FROM sheet_presence")
        conn.executemany(
            "INSERT INTO sheet_presence (position, team_id, day, content_hash) VALUES (?, ?, ?, ?)",
            presence,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO sheet_seen (team_id, day) VALUES (?, ?)",
            [(team, day) for _pos, team, day, _hash in presence],
        )
        rebuild(conn, in_transaction=True)
        conn.execute(
            "UPDATE sheet_imports SET finished_at = ?, ok = 1, rows_seen = ?, stored = ?, "
            "duplicates = ?, superseded = ?, rejected = ? WHERE run = ?",
            (
                datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), counts["rows_seen"],
                counts[STORED], counts[DUPLICATE], counts[SUPERSEDED], counts[REJECTED], run,
            ),
        )
        conn.execute("COMMIT")
    except Exception as error:
        conn.execute("ROLLBACK")
        _record_failure(conn, started, error)
        raise
    return {"run": run, **counts}


def _record_failure(conn: sqlite3.Connection, started: str, error: Exception) -> None:
    detail = type(error).__name__ if not isinstance(error, SheetImportError) else str(error)
    try:
        conn.execute(
            "INSERT INTO sheet_imports (started_at, finished_at, ok, error) VALUES (?, ?, 0, ?)",
            (started, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), detail[:200]),
        )
    except sqlite3.Error:
        pass
