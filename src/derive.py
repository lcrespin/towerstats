"""Derived tables, fully rebuilt from the journal.

Rules v2 (ingest contract §7.0): reproduce the site that reads the sheet, each mode on its own
(R3). For each (id, date) one photo counts; rows keep the sheet's order; then the site's own
corrections run (SessionDataManager.load_rows: midnight, today/total, totals).
"""

import json
import sqlite3
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from .data_manager import SessionDataManager
from .ingest import SHEET_SOURCE, STORED, extends

RULES_VERSION = "v2"  # v2: modes shown separately (contract R3)

Key = Tuple[str, str]


def select_day_rows(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Rows {id, date, value, seq} in the order the site reads them (contract §7.0)."""
    by_hash = {
        row["content_hash"]: row
        for row in conn.execute(
            "SELECT seq, source, team_id, day, value_raw, value_canonical, content_hash "
            "FROM snapshots WHERE verdict = ?",
            (STORED,),
        )
    }
    presence = [
        (row["position"], (row["team_id"], row["day"]), by_hash.get(row["content_hash"]))
        for row in conn.execute("SELECT position, team_id, day, content_hash FROM sheet_presence ORDER BY position")
    ]
    seen = {(row["team_id"], row["day"]) for row in conn.execute("SELECT team_id, day FROM sheet_seen")}
    present_keys = {key for _pos, key, _row in presence}

    posts: Dict[Key, List[sqlite3.Row]] = defaultdict(list)
    for row in by_hash.values():
        if row["source"] != SHEET_SOURCE:
            posts[(row["team_id"], row["day"])].append(row)

    def latest_post(key: Key):
        """Most recent POST photo that no photo of the same PC continues."""
        photos = posts.get(key) or []
        values = {row["seq"]: json.loads(row["value_canonical"]) for row in photos}
        live = [
            row for row in photos
            if not any(
                other["source"] == row["source"] and extends(values[row["seq"]], values[other["seq"]])
                for other in photos
            )
        ]
        return max(live, key=lambda row: row["seq"]) if live else None

    out: List[Dict[str, Any]] = []
    emitted = set()
    for _position, key, sheet_row in presence:
        if sheet_row is None:
            continue
        post = latest_post(key)
        if post is None or not _post_wins(post, sheet_row):
            out.append(_row(sheet_row, key))           # the sheet holds the latest write
        elif key not in emitted:
            out.append(_row(post, key))                # a POST is newer than the sheet row
        emitted.add(key)

    post_only = [key for key in posts if key not in present_keys and key not in seen]
    post_only.sort(key=lambda key: min(row["seq"] for row in posts[key]))
    for key in post_only:
        post = latest_post(key)
        if post is not None:
            out.append(_row(post, key))
    return out


def _post_wins(post: sqlite3.Row, sheet_row: sqlite3.Row) -> bool:
    """The newer of a POST photo and the sheet row: by continuation first, then by arrival."""
    if post["seq"] == sheet_row["seq"]:
        return False
    post_value = json.loads(post["value_canonical"])
    sheet_value = json.loads(sheet_row["value_canonical"])
    if extends(sheet_value, post_value):
        return True
    if extends(post_value, sheet_value):
        return False
    return post["seq"] > sheet_row["seq"]


def _row(row: sqlite3.Row, key: Key) -> Dict[str, Any]:
    return {"id": key[0], "date": key[1], "value": row["value_raw"], "seq": row["seq"]}


def build_sessions(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    manager = SessionDataManager()
    manager.load_rows([{"id": r["id"], "date": r["date"], "value": r["value"]} for r in rows])
    return manager.get_sessions()


def rebuild(conn: sqlite3.Connection, in_transaction: bool = False) -> Dict[str, Any]:
    """Empty and refill day_rows, sessions and derived_meta. Atomic."""
    if not in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        rows = select_day_rows(conn)
        sessions = build_sessions(rows)
        conn.execute("DELETE FROM day_rows")
        conn.execute("DELETE FROM sessions")
        conn.executemany(
            "INSERT INTO day_rows (ord, team_id, day, seq) VALUES (?, ?, ?, ?)",
            [(i, r["id"], r["date"], r["seq"]) for i, r in enumerate(rows)],
        )
        conn.executemany(
            "INSERT INTO sessions (ord, group_id, day, mode, session_json) VALUES (?, ?, ?, ?, ?)",
            [
                (i, s.get("id", ""), s.get("date", ""), s.get("mode", ""), json.dumps(s, ensure_ascii=False))
                for i, s in enumerate(sessions)
            ],
        )
        last_seq = conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM snapshots").fetchone()["m"]
        meta = {
            "rules_version": RULES_VERSION,
            "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "last_seq": str(last_seq),
            "build_id": uuid.uuid4().hex,
        }
        conn.executemany("INSERT OR REPLACE INTO derived_meta (k, v) VALUES (?, ?)", meta.items())
        if not in_transaction:
            conn.execute("COMMIT")
    except Exception:
        if not in_transaction:
            conn.execute("ROLLBACK")
        raise
    return {"rows": len(rows), "sessions": len(sessions), **meta}


def ensure_current(conn: sqlite3.Connection) -> bool:
    """Rebuild when the rules changed since the last build. Returns True if it rebuilt."""
    row = conn.execute("SELECT v FROM derived_meta WHERE k = 'rules_version'").fetchone()
    if row and row["v"] == RULES_VERSION:
        return False
    rebuild(conn)
    return True
