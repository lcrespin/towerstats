"""Deterministic site outputs, to prove a data source reproduces the current site exactly.

Used by scripts/capture_reference.py (reference capture), by `python -m src.cli compare`
and by tests/test_reference_parity.py. Nothing here changes how the site behaves.
"""

import contextlib
import hashlib
import json
import random
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, Iterator, List
from unittest.mock import patch
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")

# Fixed messages so pages never read the messages sheet during a comparison.
FIXED_WIN_MESSAGES = {"LOUIS": ["Message fixe."], "ERIC": ["Message fixe."]}
RANDOM_SEED = 1234

SessionsLoader = Callable[[], List[Dict[str, Any]]]


def load_csv_sessions(path: str) -> List[Dict[str, Any]]:
    """Sessions exactly as the current site builds them from a CSV file."""
    from .data_manager import SessionDataManager

    manager = SessionDataManager(local_file=path)
    manager.load_all()
    return manager.get_sessions()


def default_now(sessions: List[Dict[str, Any]]) -> datetime:
    """Half an hour after the latest sheet write, so the live card is active."""
    from .data_manager import SessionDataManager

    latest = None
    for session in sessions:
        raw = str((session.get("data") or {}).get("date") or "")
        day, hour = SessionDataManager.parse_date_with_hour(raw)
        if day is None:
            continue
        written = datetime(day.year, day.month, day.day, hour, tzinfo=PARIS)
        if latest is None or written > latest:
            latest = written
    return (latest or datetime(2026, 1, 1, 21, tzinfo=PARIS)) + timedelta(minutes=30)


@contextlib.contextmanager
def frozen_site(loader: SessionsLoader, now: datetime) -> Iterator[Any]:
    """Flask test client whose clock, randomness, messages and sessions are fixed."""
    from . import main as site

    now = now.astimezone(PARIS)

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(now.year, now.month, now.day)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)

    with contextlib.ExitStack() as stack:
        stack.enter_context(patch("src.seasons.date", FrozenDate))
        stack.enter_context(patch("src.live_session.date", FrozenDate))
        stack.enter_context(patch("src.live_session.datetime", FrozenDateTime))
        stack.enter_context(patch("src.page.load_win_messages", lambda *a, **k: FIXED_WIN_MESSAGES))
        stack.enter_context(patch.object(site, "_load_sessions", lambda *a, **k: loader()))
        stack.enter_context(patch.object(site.page_limiter, "hit", lambda key: None))
        # The source menu is not data: pages are compared without it (references predate it).
        stack.enter_context(patch.object(site, "_source_switch", lambda: None))
        yield site.app.test_client()


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_jsonable(v) for v in value)
    if isinstance(value, float):
        return round(value, 9)
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return f"<{type(value).__name__}>"


def canonical_json(value: Any) -> str:
    return json.dumps(_jsonable(value), sort_keys=True, ensure_ascii=False, indent=1)


def query_grid(sessions: List[Dict[str, Any]]) -> List[str]:
    """Page URLs to compare: every season x mode, top groups, a few sessions and dates."""
    from .config import available_game_modes
    from .data_manager import SessionDataManager
    from .seasons import SEASONS, CAREER_SEASON_ID

    urls = ["/"]
    season_ids = [s["id"] for s in SEASONS] + [CAREER_SEASON_ID]
    for mode in available_game_modes(sessions):
        mode_sessions = SessionDataManager.filter_sessions_by_game_mode(sessions, mode)
        groups = SessionDataManager.sorted_group_ids_by_session_count(mode_sessions)[:3]
        for season in season_ids:
            for group in [None, *groups]:
                query = {"season": season, "gameMode": mode}
                if group:
                    query["groupId"] = group
                urls.append("/?" + urlencode(query))
        newest = sorted(mode_sessions, key=lambda s: s.get("date", ""), reverse=True)[:3]
        for session in newest:
            urls.append("/?" + urlencode({
                "gameMode": mode,
                "sessionId": SessionDataManager.format_session_select_id(session),
            }))
    urls.append("/?" + urlencode({"season": CAREER_SEASON_ID, "dateStart": "2026-01-01", "dateEnd": "2026-06-30"}))
    return urls


def site_outputs(loader: SessionsLoader, now: datetime) -> Dict[str, str]:
    """Name -> text of every compared output: sessions, live API, page contexts and HTML."""
    from flask import request as flask_request

    from .page import build_page_context

    sessions = loader()
    outputs: Dict[str, str] = {"sessions.json": canonical_json(sessions)}
    with frozen_site(loader, now) as client:
        random.seed(RANDOM_SEED)
        live = client.get("/api/live")
        outputs["live.json"] = canonical_json({"status": live.status_code, "body": live.get_json()})
        for index, url in enumerate(query_grid(sessions)):
            random.seed(RANDOM_SEED)
            with client.application.test_request_context(url):
                context, _stats = build_page_context(loader(), flask_request.args)
            random.seed(RANDOM_SEED)
            page = client.get(url)
            outputs[f"context_{index:03d}.json"] = canonical_json({"url": url, "context": context})
            outputs[f"page_{index:03d}.html"] = f"{url}\n{page.status_code}\n" + page.get_data(as_text=True)
    return outputs


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
