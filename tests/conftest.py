import json
import os
import sys

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


@pytest.fixture(autouse=True)
def _fresh_page_rate_limit():
    """The whole suite makes more page requests per minute than the site allows one visitor."""
    from src import main

    main.page_limiter.reset()
    yield


@pytest.fixture
def db_conn(tmp_path, monkeypatch):
    """Fresh SQLite database, also used by the Flask app through store.connection()."""
    from src import db, ingest_api, main, store

    path = str(tmp_path / "towerstats.db")
    monkeypatch.setenv(db.DB_ENV, path)
    store.reset_connection()
    ingest_api.ip_limiter.reset()
    ingest_api.key_limiter.reset()
    main.page_limiter.reset()
    conn = store.connection()
    yield conn
    store.reset_connection()


def snapshot_body(day, hour=22, matches=None, mode="HeadHunters", today_win=None, today=None, team=None):
    """A valid {id, date, value} body for the strict profile."""
    matches = matches if matches is not None else [{"ERIC": 2, "LOUIS": 8}]
    if today_win is None:
        today_win = {"ERIC": 0, "LOUIS": 0}
        for match in matches:
            winner = max(match, key=match.get)
            today_win[winner] = today_win.get(winner, 0) + 1
    value = {
        "version": "v4",
        "date": f"{day}-{hour:02d}",
        "mode": mode,
        "matchsResults": matches,
        "todayWin": today_win,
        "totalWin": dict(today_win),
    }
    if today is not None:
        value["today"] = today
        value["total"] = today
    players = sorted(set(today_win) | set(today or {}))
    return {"id": team or f"{mode}-{'-'.join(players)}", "date": day, "value": json.dumps(value)}
