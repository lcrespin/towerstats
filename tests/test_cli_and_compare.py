import copy
import os
from datetime import date, datetime

from src import cli, derive, parity, store
from src.ingest import ingest
from src.snapshot_validation import STRICT
from tests.conftest import snapshot_body

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOT = os.path.join(BASE, "tests", "data", "TowerFallStat_snapshot_2026-10-03.csv")


def test_keys_create_list_revoke(db_conn, capsys, monkeypatch):
    path = os.environ["TOWERSTATS_DB"]
    assert cli.main(["--db", path, "keys", "create"]) == 0
    created = capsys.readouterr().out
    secret = created.strip().splitlines()[-1].split(": ")[-1]
    assert "k1" in created and len(secret) == 64
    assert cli.main(["--db", path, "keys", "create"]) == 0
    assert "k2" in capsys.readouterr().out
    assert cli.main(["--db", path, "keys", "list"]) == 0
    listing = capsys.readouterr().out
    assert "k1" in listing and "k2" in listing and secret not in listing
    assert cli.main(["--db", path, "keys", "revoke", "k1"]) == 0
    assert cli.main(["--db", path, "keys", "revoke", "k1"]) == 1
    capsys.readouterr()
    cli.main(["--db", path, "keys", "list"])
    assert "révoquée" in capsys.readouterr().out


def _small_grid(monkeypatch):
    monkeypatch.setattr(parity, "query_grid", lambda sessions: ["/"])


def test_compare_identical_then_ahead_then_real_difference(db_conn, monkeypatch, capsys):
    _small_grid(monkeypatch)
    path = os.environ["TOWERSTATS_DB"]
    assert cli.main(["--db", path, "import-sheet", "--file", SNAPSHOT]) == 0
    csv_loader = cli._csv_loader(SNAPSHOT)
    now = parity.default_now(csv_loader())
    sqlite_loader = lambda: store.sqlite_sessions(db_conn)  # noqa: E731

    report = cli.compare(csv_loader, sqlite_loader, now, cli.ahead_session_keys(db_conn))
    assert report["differing_outputs"] == []

    # A POST photo the sheet does not show yet: reported as "ahead", not as an error.
    db_conn.execute("BEGIN IMMEDIATE")
    ingest(db_conn, "k1", snapshot_body("2026-10-02", hour=21), STRICT, today=date(2026, 10, 2))
    derive.rebuild(db_conn, in_transaction=True)
    db_conn.execute("COMMIT")
    report = cli.compare(csv_loader, sqlite_loader, now, cli.ahead_session_keys(db_conn))
    assert report["differing_sessions"] and report["only_ahead"]

    # A real difference on the CSV side is an error.
    broken = copy.deepcopy(csv_loader())
    broken[0]["data"]["todayWin"] = {k: v + 1 for k, v in broken[0]["data"]["todayWin"].items()}
    report = cli.compare(lambda: copy.deepcopy(broken), sqlite_loader, now, cli.ahead_session_keys(db_conn))
    assert report["differing_outputs"] and not report["only_ahead"]
