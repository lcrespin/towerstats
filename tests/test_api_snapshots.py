import json
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from src import db, ingest_api
from src.main import app
from src.signing import sign
from tests.conftest import snapshot_body

SECRET = "s" * 64
PARIS = ZoneInfo("Europe/Paris")


@pytest.fixture
def client(db_conn):
    db_conn.execute("INSERT INTO api_keys (key_id, secret, created_at) VALUES ('k1', ?, ?)", (SECRET, db.utc_minute()))
    return app.test_client()


def _today():
    return datetime.now(PARIS).date().isoformat()


def _post(client, body, key="k1", secret=SECRET, timestamp=None, nonce=None, path="/api/snapshots", raw=None, headers=None):
    data = raw if raw is not None else json.dumps(body).encode("utf-8")
    timestamp = timestamp or str(int(time.time()))
    nonce = nonce or secrets.token_hex(16)
    all_headers = {
        "Content-Type": "application/json; charset=utf-8",
        "X-TS-Key": key,
        "X-TS-Timestamp": timestamp,
        "X-TS-Nonce": nonce,
        "X-TS-Signature": sign(secret, timestamp, nonce, data),
    }
    all_headers.update(headers or {})
    return client.post(path, data=data, headers=all_headers)


def test_stored_then_duplicate_with_the_same_response_shape(client):
    body = snapshot_body(_today())
    first = _post(client, body)
    assert first.status_code == 200
    payload = first.get_json()
    assert payload["ok"] is True and payload["reason"] == "stored"
    assert payload["match_number"] == 1
    assert payload["evening"]["date"] == _today()
    assert payload["season"]["id"] and payload["season"]["label"]
    retry = _post(client, body)  # new timestamp and nonce, same body
    assert retry.status_code == 200
    assert retry.get_json()["reason"] == "duplicate"
    assert set(retry.get_json()) == set(payload)


def test_superseded_photo_answers_200(client):
    longer = snapshot_body(_today(), matches=[{"ERIC": 2, "LOUIS": 8}, {"ERIC": 9, "LOUIS": 1}])
    shorter = snapshot_body(_today(), matches=[{"ERIC": 2, "LOUIS": 8}])
    assert _post(client, longer).get_json()["reason"] == "stored"
    response = _post(client, shorter)
    assert response.status_code == 200 and response.get_json()["reason"] == "superseded"


def test_every_200_echoes_the_received_snapshot(client):
    longer = snapshot_body(_today(), matches=[{"ERIC": 2, "LOUIS": 8}, {"ERIC": 9, "LOUIS": 1}])
    shorter = snapshot_body(_today(), matches=[{"ERIC": 2, "LOUIS": 8}])
    responses = [_post(client, longer), _post(client, longer), _post(client, shorter)]
    assert [r.get_json()["reason"] for r in responses] == ["stored", "duplicate", "superseded"]
    expected = [2, 2, 1]
    for response, matches in zip(responses, expected):
        assert response.get_json()["snapshot"] == {"id": longer["id"], "date": _today(), "matches": matches}


@pytest.mark.parametrize("case", ["unknown_key", "revoked", "bad_signature", "old_timestamp", "bad_nonce", "replayed_nonce", "missing_header"])
def test_every_auth_failure_gives_the_same_401(client, db_conn, case):
    body = snapshot_body(_today())
    kwargs = {}
    if case == "unknown_key":
        kwargs["key"] = "k9"
    elif case == "revoked":
        db_conn.execute("UPDATE api_keys SET revoked_at = 'x' WHERE key_id = 'k1'")
    elif case == "bad_signature":
        kwargs["secret"] = "other"
    elif case == "old_timestamp":
        kwargs["timestamp"] = str(int(time.time()) - 301)
    elif case == "bad_nonce":
        kwargs["nonce"] = "not-a-nonce"
    elif case == "replayed_nonce":
        kwargs["nonce"] = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
        assert _post(client, body, **kwargs).status_code == 200
    elif case == "missing_header":
        kwargs["headers"] = {"X-TS-Signature": ""}
    response = _post(client, body, **kwargs)
    assert response.status_code == 401
    assert response.get_json() == {"ok": False, "reason": "unauthorized", "detail": "requête non authentifiée"}


def test_too_large_body(client):
    response = _post(client, None, raw=b"{" + b" " * (64 * 1024) + b"}")
    assert response.status_code == 413
    assert response.get_json()["reason"] == "too_large"


def test_other_path_and_query_string(client):
    body = snapshot_body(_today())
    assert _post(client, body, path="/api/snapshots/").status_code == 404
    assert _post(client, body, path="/api/other").get_json()["reason"] == "not_found"
    assert _post(client, body, path="/api/snapshots?x=1").status_code == 400


def test_unreadable_body_is_400(client):
    assert _post(client, None, raw=b"\xff\xfe").status_code == 400
    assert _post(client, {"id": "x"}).status_code == 400


@pytest.mark.parametrize("change,reason", [
    ({"matches": [{"ERIC": 2, "JEAN": 8}], "today_win": {"ERIC": 0, "JEAN": 1}}, "players_not_allowed"),
    ({"mode": "Volley"}, "unknown_mode"),
    ({"matches": []}, "invalid_snapshot"),
    ({"team": "13-ERIC-LOUIS"}, "inconsistent"),
])
def test_content_refusals_are_422(client, change, reason):
    response = _post(client, snapshot_body(_today(), **change))
    assert response.status_code == 422
    assert response.get_json()["reason"] == reason


def test_rate_limit_answers_429_with_retry_after(client):
    body = snapshot_body(_today())
    for _ in range(ingest_api.RATE_LIMIT_PER_MINUTE):
        _post(client, body)
    response = _post(client, body)
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) >= 1


def test_errors_never_leak_a_trace(client, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("secret internals")
    monkeypatch.setattr(ingest_api, "ingest", boom)
    response = _post(client, snapshot_body(_today()))
    assert response.status_code == 500
    assert "secret internals" not in response.get_data(as_text=True)


def test_database_busy_answers_503_with_retry_after(client, monkeypatch):
    import sqlite3

    def busy(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(ingest_api, "ingest", busy)
    response = _post(client, snapshot_body(_today()))
    assert response.status_code == 503
    assert response.headers["Retry-After"] == str(ingest_api.UNAVAILABLE_RETRY_SECONDS)


def test_every_200_carries_the_group_block(client):
    longer = snapshot_body(_today(), matches=[{"ERIC": 2, "LOUIS": 8}, {"ERIC": 9, "LOUIS": 1}])
    shorter = snapshot_body(_today(), matches=[{"ERIC": 2, "LOUIS": 8}])
    responses = [_post(client, longer), _post(client, longer), _post(client, shorter)]
    assert [r.get_json()["reason"] for r in responses] == ["stored", "duplicate", "superseded"]
    for response in responses:
        group = response.get_json()["group"]
        assert (group["id"], group["mode"], group["players"]) == ("ERIC-LOUIS", "HeadHunters", ["ERIC", "LOUIS"])
        assert group["all_time"]["evenings"] == 1 and group["all_time"]["matches"] == 2
        assert group["history"] == [{"date": _today(), "matches": 2, "wins": {"ERIC": 1, "LOUIS": 1},
                                     "winners": ["ERIC", "LOUIS"]}]
        assert group["seasons"][0]["id"] == group["current_season"]


def test_group_is_null_when_there_is_no_evening():
    from src.ingest_api import evening_payload
    from src.snapshot_validation import validate
    snapshot = validate(snapshot_body(_today()), "strict", datetime.now(PARIS).date())
    assert evening_payload([], snapshot)["group"] is None
