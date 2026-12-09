"""POST /api/snapshots: signed snapshots from the mod (docs/ingest-contract.md, §3 to §6)."""

import copy
import json
import sqlite3
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request

from . import store
from .config import normalize_game_mode
from .group_stats import build_group_stats
from .data_manager import SessionDataManager
from .db import utc_minute
from .derive import rebuild
from .ingest import REJECTED, STORED, ingest
from .live_session import build_live_session_entry
from .ratelimit import RateLimiter
from .seasons import get_current_season_id, get_season
from .signing import (
    NONCE_RETENTION_SECONDS,
    SIGNED_PATH,
    signature_matches,
    timestamp_in_window,
    well_formed_nonce,
    well_formed_signature,
)
from .snapshot_validation import STRICT

PARIS = ZoneInfo("Europe/Paris")
MAX_BODY_BYTES = 64 * 1024
RATE_LIMIT_PER_MINUTE = 30
UNAVAILABLE_RETRY_SECONDS = 30

bp = Blueprint("ingest", __name__)
ip_limiter = RateLimiter(RATE_LIMIT_PER_MINUTE, 60)
key_limiter = RateLimiter(RATE_LIMIT_PER_MINUTE, 60)


def fail(status: int, reason: str, detail: str = "", retry_after: Optional[int] = None):
    response = jsonify({"ok": False, "reason": reason, "detail": detail})
    response.status_code = status
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    return response


def unauthorized():
    return fail(401, "unauthorized", "requête non authentifiée")


@bp.route(SIGNED_PATH, methods=["POST"], strict_slashes=True)
def post_snapshot():
    wait = ip_limiter.hit(request.remote_addr or "?")
    if wait:
        return fail(429, "rate_limited", "trop de requêtes", retry_after=wait)
    if request.query_string:
        return fail(400, "bad_request", "pas de paramètres d'URL")
    length = request.content_length
    if length is None:
        return fail(400, "bad_request", "Content-Length manquant")
    if length > MAX_BODY_BYTES:
        return fail(413, "too_large", "corps supérieur à 64 Kio")
    body = request.get_data(cache=False)
    if len(body) > MAX_BODY_BYTES:
        return fail(413, "too_large", "corps supérieur à 64 Kio")

    key_id = request.headers.get("X-TS-Key", "")
    timestamp = request.headers.get("X-TS-Timestamp", "")
    nonce = request.headers.get("X-TS-Nonce", "")
    signature = request.headers.get("X-TS-Signature", "")

    try:
        conn = store.connection()
        if not _authenticated(conn, key_id, timestamp, nonce, signature, body):
            return unauthorized()
        wait = key_limiter.hit(key_id)
        if wait:
            return fail(429, "rate_limited", "trop de requêtes", retry_after=wait)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return fail(400, "bad_request", "corps illisible")
        return _ingest(conn, key_id, payload)
    except sqlite3.OperationalError:
        return fail(503, "unavailable", "base momentanément indisponible", retry_after=UNAVAILABLE_RETRY_SECONDS)
    except Exception:
        return fail(500, "error", "erreur serveur")


def _authenticated(conn, key_id, timestamp, nonce, signature, body) -> bool:
    """Key, timestamp, signature, then nonce (consumed only once the signature is valid)."""
    if not key_id or not well_formed_nonce(nonce) or not well_formed_signature(signature):
        return False
    row = conn.execute(
        "SELECT secret FROM api_keys WHERE key_id = ? AND revoked_at IS NULL", (key_id,)
    ).fetchone()
    if row is None or not timestamp_in_window(timestamp, time.time()):
        return False
    if not signature_matches(row["secret"], timestamp, nonce, body, signature):
        return False
    now = time.time()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM nonces WHERE seen_at < ?", (now - NONCE_RETENTION_SECONDS,))
        conn.execute("INSERT INTO nonces (key_id, nonce, seen_at) VALUES (?, ?, ?)", (key_id, nonce, now))
        conn.execute("UPDATE api_keys SET last_used_at = ? WHERE key_id = ?", (utc_minute(), key_id))
        conn.execute("COMMIT")
    except sqlite3.IntegrityError:
        conn.execute("ROLLBACK")
        return False
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return True


def _ingest(conn, key_id: str, payload: Any):
    today = datetime.now(PARIS).date()
    conn.execute("BEGIN IMMEDIATE")
    try:
        result = ingest(conn, key_id, payload, STRICT, today=today)
        if result.verdict == STORED:
            rebuild(conn, in_transaction=True)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    if result.verdict == REJECTED:
        return fail(result.status, result.reason, result.detail)
    sessions = store.sqlite_sessions(conn)
    return jsonify({
        "ok": True,
        "reason": result.verdict,
        **evening_payload(sessions, result.snapshot),
        "snapshot": snapshot_echo(result.snapshot),
    })


def snapshot_echo(snapshot) -> Dict[str, Any]:
    """What was received (contract §6): lets the mod compare with exactly what it sent."""
    matches = snapshot.value.get("matchsResults")
    return {
        "id": snapshot.team_id,
        "date": snapshot.day,
        "matches": len(matches) if isinstance(matches, list) else 0,
    }


def evening_payload(sessions: List[Dict[str, Any]], snapshot) -> Dict[str, Any]:
    """The evening the server attached this photo to, under the rules in force (contract §7.0)."""
    probe = {"date": snapshot.day, "data": copy.deepcopy(snapshot.value)}
    SessionDataManager.normalize_session_players(probe)
    group_id = SessionDataManager.calculate_session_id_from_players(probe)
    mode = normalize_game_mode(snapshot.value.get("mode"))
    next_day = (date.fromisoformat(snapshot.day) + timedelta(days=1)).isoformat()
    session = None
    for wanted_day in (snapshot.day, next_day):  # the midnight fix may move the evening to the next day
        session = next(
            (s for s in sessions
             if s.get("id") == group_id and s.get("mode") == mode and s.get("date") == wanted_day),
            None,
        )
        if session:
            break
    if session is None:
        return {"match_number": None, "evening": None, "season": None, "group": None}
    season = get_season(get_current_season_id(date.fromisoformat(session["date"])))
    return {
        "match_number": len(SessionDataManager.parse_matchs_results(session)),
        "evening": build_live_session_entry(sessions, session),
        "season": {"id": season["id"], "label": season["label"]} if season else None,
        "group": build_group_stats(sessions, session),
    }
