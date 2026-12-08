"""Validate one snapshot ({id, date, value}) against the ingest contract (§5).

Two profiles: 'strict' for the mod's POST, 'historique' for sheet rows. Anonymity rules
(allowed keys at two levels, approved player names) are identical in both.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from .config import DEFAULT_GAME_MODE, INGEST_MODES, canonical_player_name
from .data_manager import SessionDataManager

STRICT = "strict"
HISTORIQUE = "historique"

BODY_KEYS = {"id", "date", "value"}
VALUE_KEYS = {"version", "date", "mode", "matchsResults", "todayWin", "totalWin", "today", "total"}
PLAYER_STAT_KEYS = {"win", "kill", "death", "self", "killFrom", "killBy"}
NUMBER_STATS = ("win", "kill", "death", "self")

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_VALUE_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(-\d{2})?$")
_SHEET_MODE_RE = re.compile(r"^[A-Za-z0-9/ ]{1,40}$")
MAX_NAME_LENGTH = 40


@dataclass
class Snapshot:
    team_id: str
    day: str
    value: Dict[str, Any]
    value_raw: str
    value_canonical: str
    content_hash: str


class Rejected(Exception):
    """Refusal with the contract's HTTP status and reason; content_hash identifies it in the journal."""

    def __init__(self, status: int, reason: str, detail: str, content_hash: str):
        super().__init__(detail)
        self.status = status
        self.reason = reason
        self.detail = detail
        self.content_hash = content_hash


def canonical_value(value: Dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(team_id: str, day: str, value: Dict[str, Any]) -> str:
    """Duplicate key (§7.1): same id, same date, same canonical value."""
    payload = json.dumps(
        {"id": team_id, "date": day, "value": value},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _is_count(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate(body: Any, profile: str, today: Optional[date] = None) -> Snapshot:
    """Return the accepted snapshot, or raise Rejected."""
    raw_hash = hashlib.sha256(
        json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()

    if not isinstance(body, dict) or set(body.keys()) != BODY_KEYS:
        raise Rejected(400, "bad_request", "le corps doit avoir exactement id, date et value", raw_hash)
    team_id, day, value_raw = body["id"], body["date"], body["value"]
    if not all(isinstance(x, str) for x in (team_id, day, value_raw)):
        raise Rejected(400, "bad_request", "id, date et value doivent être des chaînes", raw_hash)
    try:
        value = json.loads(value_raw)
    except (ValueError, RecursionError):
        raise Rejected(400, "bad_request", "value n'est pas un JSON valide", raw_hash)

    if not isinstance(value, dict):
        raise Rejected(422, "invalid_snapshot", "value doit être un objet", raw_hash)
    digest = content_hash(team_id, day, value)

    def reject(status: int, reason: str, detail: str):
        raise Rejected(status, reason, detail, digest)

    unknown = set(value.keys()) - VALUE_KEYS
    if unknown:
        reject(422, "invalid_snapshot", "clé non autorisée dans value")

    names = _collect_names(value, reject)
    for name in names:
        if not isinstance(name, str) or len(name) > MAX_NAME_LENGTH or canonical_player_name(name) is None:
            reject(422, "players_not_allowed", "joueur hors de la liste approuvée")

    mode = value.get("mode")
    if profile == STRICT:
        if value.get("version") != "v4":
            reject(422, "invalid_snapshot", "version attendue : v4")
        if mode not in INGEST_MODES:
            reject(422, "unknown_mode", "mode inconnu")
        if not value.get("matchsResults"):
            reject(422, "invalid_snapshot", "matchsResults vide")
    else:
        if "version" in value and not isinstance(value["version"], str):
            reject(422, "invalid_snapshot", "version invalide")
        if mode is not None and (not isinstance(mode, str) or not _SHEET_MODE_RE.match(mode)):
            reject(422, "unknown_mode", "mode invalide")

    _check_consistency(team_id, day, value, profile, today, reject)

    return Snapshot(
        team_id=team_id,
        day=day,
        value=value,
        value_raw=value_raw,
        value_canonical=canonical_value(value),
        content_hash=digest,
    )


def _collect_names(value: Dict[str, Any], reject) -> List[Any]:
    """Every player name in the snapshot; also checks the shape of each block."""
    names: List[Any] = []

    date_text = value.get("date")
    if not isinstance(date_text, str) or not _VALUE_DATE_RE.match(date_text):
        reject(422, "invalid_snapshot", "value.date invalide")
    for key in ("version", "mode"):
        if key in value and not isinstance(value[key], str):
            reject(422, "invalid_snapshot", f"{key} invalide")

    for key in ("todayWin", "totalWin"):
        block = value.get(key, {})
        if not isinstance(block, dict) or not all(_is_count(v) for v in block.values()):
            reject(422, "invalid_snapshot", f"{key} invalide")
        names.extend(block.keys())
    if "todayWin" not in value:
        reject(422, "invalid_snapshot", "todayWin manquant")

    matches = value.get("matchsResults", [])
    if not isinstance(matches, list):
        reject(422, "invalid_snapshot", "matchsResults invalide")
    for match in matches:
        if not isinstance(match, dict) or not all(_is_count(v) for v in match.values()):
            reject(422, "invalid_snapshot", "matchsResults invalide")
        names.extend(match.keys())

    for key in ("today", "total"):
        block = value.get(key, {})
        if not isinstance(block, dict):
            reject(422, "invalid_snapshot", f"{key} invalide")
        for player, stats in block.items():
            names.append(player)
            if not isinstance(stats, dict) or set(stats.keys()) - PLAYER_STAT_KEYS:
                reject(422, "invalid_snapshot", f"stats de joueur invalides dans {key}")
            for stat in NUMBER_STATS:
                if stat in stats and not _is_count(stats[stat]):
                    reject(422, "invalid_snapshot", f"{stat} invalide dans {key}")
            for field in ("killFrom", "killBy"):
                counts = stats.get(field, {})
                if not isinstance(counts, dict) or not all(_is_count(v) for v in counts.values()):
                    reject(422, "invalid_snapshot", f"{field} invalide dans {key}")
            names.extend(stats.get("killBy", {}).keys())
            for source in stats.get("killFrom", {}).keys():
                # Same rule as the site (SessionDataManager._filter_kill_counts): a cause, or a player.
                if not isinstance(source, str) or len(source) > MAX_NAME_LENGTH:
                    reject(422, "invalid_snapshot", "cause de mort invalide")
                if not SessionDataManager._is_kill_source(source):
                    names.append(source)
    return names


def team_players(value: Dict[str, Any]) -> List[str]:
    players = set(value.get("todayWin", {}).keys()) | set(value.get("today", {}).keys())
    return sorted(players)


def _check_consistency(team_id: str, day: str, value: Dict[str, Any], profile: str, today, reject) -> None:
    if not _DAY_RE.match(day):
        reject(422, "inconsistent", "date invalide")
    if value["date"][:10] != day:
        reject(422, "inconsistent", "date différente de value.date")
    players = "-".join(team_players(value))
    if not players:
        reject(422, "invalid_snapshot", "aucun joueur")
    mode = value.get("mode") or DEFAULT_GAME_MODE
    expected = {f"{mode}-{players}"}
    if profile != STRICT:
        expected.add(players)  # rows written before the mode prefix existed
    if team_id not in expected:
        reject(422, "inconsistent", "id ne correspond pas au mode et aux joueurs")
    if profile == STRICT:
        today = today or date.today()
        if day not in (today.isoformat(), (today - timedelta(days=1)).isoformat()):
            reject(422, "inconsistent", "date hors de la veille et du jour")
