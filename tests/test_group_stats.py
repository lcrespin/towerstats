"""`group` block of the POST response (contract §6): same numbers as the site, Louis's 6 decisions."""

import os
from unittest.mock import patch

import pytest
from flask import request

from src import group_stats, main, parity
from src.group_stats import HISTORY_LIMIT, build_group_stats, evening_winners
from src.page import build_page_context
from src.seasons import CAREER_SEASON_ID, SEASONS

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOT = os.path.join(BASE, "tests", "data", "TowerFallStat_snapshot_2026-12-08.csv")


@pytest.fixture(scope="module")
def sessions():
    return parity.load_csv_sessions(SNAPSHOT)


def _site(sessions, season_id, group_id, mode="HeadHunters"):
    url = f"/?season={season_id}&gameMode={mode}&groupId={group_id}"
    with main.app.test_request_context(url), patch("src.page.load_win_messages", lambda *a, **k: {}):
        return build_page_context(sessions, request.args)


def _expected(sessions, season_id, group_id, players):
    context, stats = _site(sessions, season_id, group_id)
    wins = {row[1]: row[2] for row in context["win_percentage_ranking"]}
    combat = {row[1]: row for row in context["kill_death_ranking"]}
    entries = stats.session_entries()
    won = {p: 0 for p in players}
    for entry in entries:
        for player in entry["players"]:
            if player["rank"] == 1 and player["today"] > 0:
                won[player["name"]] += 1
    detailed = max((row[6] for row in context["kill_death_ranking"]), default=0)
    return {
        "evenings": context["total_sessions"],
        "matches": context["total_games"],
        "detailed_matches": detailed,
        "players": {
            p: {
                "wins": wins.get(p, 0),
                "evenings_won": won[p],
                "kills": combat[p][2] if p in combat else 0,
                "deaths": combat[p][3] if p in combat else 0,
                "self_kills": combat[p][4] if p in combat else 0,
            }
            for p in players
        },
    }, entries


def _block_numbers(block):
    return {k: block[k] for k in ("evenings", "matches", "detailed_matches", "players")}


@pytest.mark.parametrize("group_id", ["DAVID-ERIC-LOUIS", "BENOIT-DAVID-ERIC-LOUIS"])
def test_same_numbers_as_the_site(sessions, group_id):
    evening = next(s for s in sessions if s["id"] == group_id and s["mode"] == "HeadHunters")
    group = build_group_stats(sessions, evening)
    players = group["players"]
    assert players == sorted(group_id.split("-"))

    expected, entries = _expected(sessions, CAREER_SEASON_ID, group_id, players)
    assert _block_numbers(group["all_time"]) == expected
    # History: every evening the site lists for this group, newest first, same wins and winners.
    site_history = sorted(entries, key=lambda e: e["date"], reverse=True)
    assert [h["date"] for h in group["history"]] == [e["date"] for e in site_history]
    for item, entry in zip(group["history"], site_history):
        assert item["wins"] == {p["name"]: p["today"] for p in sorted(entry["players"], key=lambda p: p["name"])}
        assert item["winners"] == sorted(p["name"] for p in entry["players"] if p["rank"] == 1 and p["today"] > 0)

    by_id = {s["id"]: s for s in group["seasons"]}
    for season in SEASONS:
        expected, _ = _expected(sessions, season["id"], group_id, players)
        if season["id"] in by_id:
            assert _block_numbers(by_id[season["id"]]) == expected
            assert (by_id[season["id"]]["start"], by_id[season["id"]]["end"]) == (season["start"], season["end"])
        else:
            assert expected["evenings"] == 0


def test_shape_and_order(sessions):
    evening = next(s for s in sessions if s["id"] == "DAVID-ERIC-LOUIS" and s["mode"] == "HeadHunters")
    group = build_group_stats(sessions, evening)
    assert list(group) == ["id", "mode", "mode_label", "players", "current_season", "seasons",
                           "all_time", "history", "history_truncated"]
    assert [s["id"] for s in group["seasons"]] == ["2", "1"]
    assert list(group["seasons"][0]) == ["id", "label", "start", "end", "first_evening", "last_evening",
                                         "evenings", "matches", "detailed_matches", "players"]
    for block in [*group["seasons"], group["all_time"]]:
        assert list(block["players"]) == group["players"]
        assert list(block["players"]["LOUIS"]) == ["wins", "evenings_won", "kills", "deaths", "self_kills"]
    assert list(group["history"][0]) == ["date", "matches", "wins", "winners"]
    assert group["history_truncated"] is False
    assert group["seasons"][0]["first_evening"] <= group["seasons"][0]["last_evening"]


def _session(day, wins, mode="HeadHunters", group="ERIC-LOUIS"):
    return {"id": group, "date": day, "mode": mode, "data": {"todayWin": dict(wins)}}


def test_ties_zero_wins_other_modes_and_groups():
    sessions = [
        _session("2026-09-01", {"ERIC": 3, "LOUIS": 3}),
        _session("2026-09-02", {"ERIC": 0, "LOUIS": 0}),
        _session("2026-09-03", {"ERIC": 5, "LOUIS": 1}, mode="Warlord"),
        _session("2026-09-04", {"ERIC": 5, "LOUIS": 1, "DAVID": 2}, group="DAVID-ERIC-LOUIS"),
    ]
    group = build_group_stats(sessions, sessions[0])
    assert group["history"] == [
        {"date": "2026-09-02", "matches": 0, "wins": {"ERIC": 0, "LOUIS": 0}, "winners": []},
        {"date": "2026-09-01", "matches": 6, "wins": {"ERIC": 3, "LOUIS": 3}, "winners": ["ERIC", "LOUIS"]},
    ]
    all_time = group["all_time"]
    assert (all_time["evenings"], all_time["matches"], all_time["detailed_matches"]) == (2, 6, 0)
    assert all_time["players"]["ERIC"] == {"wins": 3, "evenings_won": 1, "kills": 0, "deaths": 0, "self_kills": 0}
    assert evening_winners(sessions[1]) == []


def test_evenings_before_season_1_and_empty_current_season():
    sessions = [_session("2025-03-01", {"ERIC": 2, "LOUIS": 1}), _session("2025-07-01", {"ERIC": 0, "LOUIS": 4})]
    group = build_group_stats(sessions, sessions[1], today=None)
    # Evening of 2025-07-01 is in season 1: current_season follows the evening's date.
    assert group["current_season"] == "1"
    assert [s["id"] for s in group["seasons"]] == ["1"]
    assert group["seasons"][0]["evenings"] == 1
    assert group["all_time"]["evenings"] == 2
    assert [h["date"] for h in group["history"]] == ["2025-07-01", "2025-03-01"]

    from datetime import date
    later = build_group_stats(sessions, sessions[1], today=date(2026, 12, 9))
    assert [s["id"] for s in later["seasons"]] == ["2", "1"]
    assert later["seasons"][0]["evenings"] == 0
    assert later["seasons"][0]["first_evening"] is None
    assert later["seasons"][0]["players"]["LOUIS"]["wins"] == 0


def test_history_is_capped(monkeypatch):
    monkeypatch.setattr(group_stats, "HISTORY_LIMIT", 3)
    sessions = [_session(f"2026-09-{d:02d}", {"ERIC": 1, "LOUIS": 0}) for d in range(1, 6)]
    group = build_group_stats(sessions, sessions[0])
    assert [h["date"] for h in group["history"]] == ["2026-09-05", "2026-09-04", "2026-09-03"]
    assert group["history_truncated"] is True
    assert group["all_time"]["evenings"] == 5
    assert HISTORY_LIMIT == 500
