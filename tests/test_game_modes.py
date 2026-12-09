"""Rules v2 (contract R3): each mode on its own; HeadHunters only for rows without a mode."""

from datetime import date

import pytest

from src import derive, main, parity, store
from src.config import available_game_modes, game_mode_label, normalize_game_mode
from src.ingest import ingest
from src.snapshot_validation import STRICT
from tests.conftest import snapshot_body

TODAY = date(2026, 12, 8)


def test_normalize_keeps_the_row_mode():
    assert normalize_game_mode(None) == "HeadHunters"
    assert normalize_game_mode("") == "HeadHunters"
    assert normalize_game_mode("Power/Power") == "Power/Power"
    assert normalize_game_mode("TeamDeathmatch") == "TeamDeathmatch"
    assert normalize_game_mode("Mod/Nouveau mode") == "Mod/Nouveau mode"
    assert normalize_game_mode("<script>") == "HeadHunters"


def test_labels():
    assert game_mode_label("TeamDeathmatch") == "Team Deathmatch"
    assert game_mode_label("Warlord") == "Warlord"
    assert game_mode_label("Soccer/SOCCER") == "Soccer"
    assert game_mode_label("Mod/RespawnPlus") == "Respawn Plus"


def test_menu_lists_head_hunters_then_modes_present():
    sessions = [{"mode": "Warlord"}, {"mode": "13"}, {"mode": "Zeta/Zeta"}]
    assert list(available_game_modes(sessions)) == ["HeadHunters", "13", "Warlord", "Zeta/Zeta"]
    assert list(available_game_modes([])) == ["HeadHunters"]


@pytest.mark.parametrize("mode", ["TeamDeathmatch", "Warlord"])
def test_new_modes_are_accepted_and_never_counted_as_head_hunters(db_conn, mode, monkeypatch):
    for body in (snapshot_body("2026-12-08", mode=mode), snapshot_body("2026-12-08", hour=21)):
        db_conn.execute("BEGIN IMMEDIATE")
        assert ingest(db_conn, "k1", body, STRICT, today=TODAY).verdict == "stored"
        derive.rebuild(db_conn, in_transaction=True)
        db_conn.execute("COMMIT")
    modes = sorted(s["mode"] for s in store.sqlite_sessions(db_conn))
    assert modes == sorted(["HeadHunters", mode])

    monkeypatch.setattr("src.page.load_win_messages", lambda *a, **k: parity.FIXED_WIN_MESSAGES)
    monkeypatch.setenv(store.SOURCE_ENV, store.SOURCE_SQLITE)
    client = main.app.test_client()
    page = client.get("/?season=all").get_data(as_text=True)
    assert f'<option value="{mode}"' in page
    mode_page = client.get(f"/?season=all&gameMode={mode}").get_data(as_text=True)
    assert f"Mode : {game_mode_label(mode)}" in mode_page


def test_unknown_mode_in_url_falls_back_to_default(db_conn, monkeypatch):
    monkeypatch.setattr("src.page.load_win_messages", lambda *a, **k: parity.FIXED_WIN_MESSAGES)
    from src.page import build_page_context
    sessions = [{"id": "ERIC-LOUIS", "date": "2026-12-08", "mode": "HeadHunters",
                 "data": {"todayWin": {"ERIC": 1, "LOUIS": 0}}}]
    with main.app.test_request_context("/?gameMode=Warlord"):
        from flask import request
        context, _ = build_page_context(sessions, request.args)
    assert context["selected_game_mode"] == "HeadHunters"
