import json
from datetime import date

import pytest

from src.snapshot_validation import HISTORIQUE, STRICT, Rejected, validate
from tests.conftest import snapshot_body

TODAY = date(2026, 12, 8)


def _reason(body, profile=STRICT, today=TODAY):
    with pytest.raises(Rejected) as info:
        validate(body, profile, today=today)
    return info.value.status, info.value.reason


def _with_value(body, **changes):
    value = json.loads(body["value"])
    for key, new in changes.items():
        if new is None:
            value.pop(key, None)
        else:
            value[key] = new
    return {**body, "value": json.dumps(value)}


def test_valid_strict_snapshot_is_accepted():
    snap = validate(snapshot_body("2026-12-08"), STRICT, today=TODAY)
    assert snap.team_id == "HeadHunters-ERIC-LOUIS"
    assert len(snap.content_hash) == 64


def test_body_must_have_exactly_three_string_fields():
    body = snapshot_body("2026-12-08")
    assert _reason({**body, "extra": "x"}) == (400, "bad_request")
    assert _reason({"id": body["id"], "date": body["date"]}) == (400, "bad_request")
    assert _reason({**body, "value": "{not json"}) == (400, "bad_request")
    assert _reason([body]) == (400, "bad_request")


def test_unknown_top_level_key_is_refused():
    body = _with_value(snapshot_body("2026-12-08"), pcName="SALON")
    assert _reason(body) == (422, "invalid_snapshot")


def test_unknown_player_stat_key_is_refused_in_both_profiles():
    today = {"LOUIS": {"win": 1, "kill": 8, "death": 2, "self": 0, "killFrom": {}, "killBy": {}, "steamId": 1}}
    body = snapshot_body("2026-12-08", today=today, today_win={"ERIC": 0, "LOUIS": 1})
    assert _reason(body) == (422, "invalid_snapshot")
    assert _reason(body, HISTORIQUE) == (422, "invalid_snapshot")


@pytest.mark.parametrize("where", ["todayWin", "matchsResults", "killBy", "killFrom", "id"])
def test_unapproved_player_anywhere_refuses_the_whole_snapshot(where):
    today_win = {"ERIC": 0, "LOUIS": 1}
    matches = [{"ERIC": 2, "LOUIS": 8}]
    today = {"LOUIS": {"win": 1, "kill": 8, "death": 2, "self": 0, "killFrom": {"Arrow": 2}, "killBy": {"ERIC": 2}}}
    team = None
    if where == "todayWin":
        today_win["JEAN"] = 0
    elif where == "matchsResults":
        matches = [{"ERIC": 2, "LOUIS": 8, "JEAN": 1}]
    elif where == "killBy":
        today["LOUIS"]["killBy"]["JEAN"] = 1
    elif where == "killFrom":
        today["LOUIS"]["killFrom"]["JEAN"] = 1  # all capitals: a name, not a cause
    elif where == "id":
        team = "HeadHunters-ERIC-JEAN"
    body = snapshot_body("2026-12-08", matches=matches, today_win=today_win, today=today, team=team)
    status, reason = _reason(body)
    assert status == 422
    assert reason in ("players_not_allowed", "inconsistent")


def test_alias_is_an_approved_name():
    body = snapshot_body("2026-12-08", matches=[{"ALEXANDRE": 3, "LOUIS": 1}], today_win={"ALEXANDRE": 1, "LOUIS": 0})
    assert validate(body, STRICT, today=TODAY).team_id == "HeadHunters-ALEXANDRE-LOUIS"


def test_kill_causes_follow_the_site_rule():
    today = {"LOUIS": {"win": 1, "kill": 1, "death": 0, "self": 0, "killFrom": {"Arrow": 1, "SpikeBall": 1}, "killBy": {}}}
    body = snapshot_body("2026-12-08", today=today, today_win={"ERIC": 0, "LOUIS": 1})
    validate(body, STRICT, today=TODAY)


def test_strict_profile_rules():
    body = snapshot_body("2026-12-08")
    assert _reason(_with_value(body, version="v3")) == (422, "invalid_snapshot")
    assert _reason(_with_value(snapshot_body("2026-12-08", mode="Volley"))) == (422, "unknown_mode")
    assert _reason(_with_value(body, matchsResults=[])) == (422, "invalid_snapshot")
    assert _reason(snapshot_body("2026-12-06")) == (422, "inconsistent")
    validate(snapshot_body("2026-12-07", hour=23), STRICT, today=TODAY)


def test_historique_profile_accepts_old_rows():
    old = {"id": "DAVID-ERIC-LOUIS", "date": "2025-06-02", "value": json.dumps({
        "todayWin": {"ERIC": 18, "DAVID": 6, "LOUIS": 8},
        "totalWin": {"ERIC": 18, "DAVID": 6, "LOUIS": 8},
        "date": "2025-06-02-23",
    })}
    assert validate(old, HISTORIQUE).team_id == "DAVID-ERIC-LOUIS"
    assert _reason(old, STRICT)[0] == 422


def test_id_and_date_must_match_the_value():
    body = snapshot_body("2026-12-08")
    assert _reason({**body, "id": "13-ERIC-LOUIS"}) == (422, "inconsistent")
    assert _reason({**body, "date": "2026-12-07"}) == (422, "inconsistent")


def test_same_content_reformatted_has_the_same_hash():
    body = snapshot_body("2026-12-08")
    pretty = {**body, "value": json.dumps(json.loads(body["value"]), indent=2)}
    assert validate(body, STRICT, today=TODAY).content_hash == validate(pretty, STRICT, today=TODAY).content_hash
