"""One entry point for every snapshot, from the mod's POST or from a sheet row.

The caller owns the transaction (BEGIN IMMEDIATE ... COMMIT) so a POST or a whole sheet
import is atomic.
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, Optional

from .db import utc_minute
from .snapshot_validation import Rejected, Snapshot, validate

SHEET_SOURCE = "sheet"

STORED = "stored"
DUPLICATE = "duplicate"
SUPERSEDED = "superseded"
REJECTED = "rejected"


@dataclass
class IngestResult:
    verdict: str                      # stored | duplicate | superseded | rejected
    seq: Optional[int] = None         # journal row of this content (None when nothing is kept)
    snapshot: Optional[Snapshot] = None
    status: int = 200
    reason: str = ""
    detail: str = ""

    @property
    def accepted(self) -> bool:
        return self.verdict != REJECTED


def counters(value: Dict[str, Any]) -> Dict[tuple, float]:
    """Counters that only grow within one evening on one PC."""
    out: Dict[tuple, float] = {}
    for player, wins in (value.get("todayWin") or {}).items():
        out[("todayWin", player)] = wins
    for player, stats in (value.get("today") or {}).items():
        if isinstance(stats, dict):
            for stat in ("win", "kill", "death", "self"):
                if stat in stats:
                    out[("today", player, stat)] = stats[stat]
    return out


def extends(older: Dict[str, Any], newer: Dict[str, Any]) -> bool:
    """True when `newer` continues `older`: same first matches, no counter goes down, not identical."""
    if older == newer:
        return False
    old_matches = older.get("matchsResults") or []
    new_matches = newer.get("matchsResults") or []
    if len(new_matches) < len(old_matches) or new_matches[: len(old_matches)] != old_matches:
        return False
    new_counters = counters(newer)
    return all(new_counters.get(key, 0) >= count for key, count in counters(older).items())


def ingest(
    conn: sqlite3.Connection,
    source: str,
    body: Any,
    profile: str,
    now: Optional[datetime] = None,
    today: Optional[date] = None,
    import_run: Optional[int] = None,
) -> IngestResult:
    """Validate, deduplicate and journal one snapshot. Never writes the same refusal twice."""
    received_at = utc_minute(now)
    try:
        snapshot = validate(body, profile, today=today)
    except Rejected as refusal:
        verdict = f"{REJECTED}:{refusal.reason}"
        if not _exists(conn, refusal.content_hash, verdict):
            conn.execute(
                "INSERT INTO snapshots (source, received_at, content_hash, verdict, import_run) "
                "VALUES (?, ?, ?, ?, ?)",
                (source, received_at, refusal.content_hash, verdict, import_run),
            )
        return IngestResult(REJECTED, status=refusal.status, reason=refusal.reason, detail=refusal.detail)

    stored = conn.execute(
        "SELECT seq FROM snapshots WHERE content_hash = ? AND verdict = ?",
        (snapshot.content_hash, STORED),
    ).fetchone()
    if stored:
        return IngestResult(DUPLICATE, seq=stored["seq"], snapshot=snapshot, reason=DUPLICATE)

    if source != SHEET_SOURCE:
        # Arrival order (contract §7.1): an older photo of the same PC and day counts for nothing.
        earlier = conn.execute(
            "SELECT seq FROM snapshots WHERE content_hash = ? AND verdict = ?",
            (snapshot.content_hash, SUPERSEDED),
        ).fetchone()
        if earlier:
            return IngestResult(SUPERSEDED, seq=earlier["seq"], snapshot=snapshot, reason=SUPERSEDED)
        for row in conn.execute(
            "SELECT seq, value_canonical FROM snapshots "
            "WHERE source = ? AND team_id = ? AND day = ? AND verdict = ?",
            (source, snapshot.team_id, snapshot.day, STORED),
        ):
            if extends(snapshot.value, json.loads(row["value_canonical"])):
                seq = _insert(conn, source, received_at, snapshot, SUPERSEDED, import_run)
                return IngestResult(SUPERSEDED, seq=seq, snapshot=snapshot, reason=SUPERSEDED)

    seq = _insert(conn, source, received_at, snapshot, STORED, import_run)
    return IngestResult(STORED, seq=seq, snapshot=snapshot, reason=STORED)


def _exists(conn: sqlite3.Connection, digest: str, verdict: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM snapshots WHERE content_hash = ? AND verdict = ? LIMIT 1", (digest, verdict)
    ).fetchone() is not None


def _insert(conn, source, received_at, snapshot: Snapshot, verdict: str, import_run) -> int:
    cursor = conn.execute(
        "INSERT INTO snapshots (source, received_at, team_id, day, value_raw, value_canonical, "
        "content_hash, verdict, import_run) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            source, received_at, snapshot.team_id, snapshot.day, snapshot.value_raw,
            snapshot.value_canonical, snapshot.content_hash, verdict, import_run,
        ),
    )
    return cursor.lastrowid
