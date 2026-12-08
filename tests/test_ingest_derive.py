import csv
import io
import json
import sqlite3
from datetime import date

import pytest

from src import db, derive, sheet_import, store
from src.ingest import extends, ingest
from src.snapshot_validation import STRICT
from tests.conftest import snapshot_body

TODAY = date(2026, 12, 8)


def _post(conn, body, key="k1"):
    conn.execute("BEGIN IMMEDIATE")
    result = ingest(conn, key, body, STRICT, today=TODAY)
    if result.verdict == "stored":
        derive.rebuild(conn, in_transaction=True)
    conn.execute("COMMIT")
    return result


def _csv(*bodies):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=["id", "date", "value", ""])
    writer.writeheader()
    for body in bodies:
        writer.writerow({**body, "": ""})
    return out.getvalue()


def _wins(conn):
    return {
        (s["id"], s["date"]): s["data"]["todayWin"]
        for s in store.sqlite_sessions(conn)
    }


def test_journal_is_append_only(db_conn):
    _post(db_conn, snapshot_body("2026-12-08"))
    with pytest.raises(sqlite3.DatabaseError):
        db_conn.execute("UPDATE snapshots SET verdict = 'x'")
    with pytest.raises(sqlite3.DatabaseError):
        db_conn.execute("DELETE FROM snapshots")


def test_no_column_can_hold_an_ip_or_a_machine_name(db_conn):
    columns = set()
    for (table,) in db_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        columns |= {row["name"].lower() for row in db_conn.execute(f"PRAGMA table_info({table})")}
    for forbidden in ("ip", "remote_addr", "user_agent", "host", "hostname", "pc", "steam"):
        assert not any(forbidden == c or c.startswith(forbidden + "_") for c in columns), forbidden


def test_stored_duplicate_and_superseded(db_conn):
    one = snapshot_body("2026-12-08", matches=[{"ERIC": 2, "LOUIS": 8}])
    two = snapshot_body("2026-12-08", matches=[{"ERIC": 2, "LOUIS": 8}, {"ERIC": 8, "LOUIS": 1}])
    assert _post(db_conn, one).verdict == "stored"
    assert _post(db_conn, one).verdict == "duplicate"
    assert _post(db_conn, two).verdict == "stored"
    # A retry of the older photo arriving late counts for nothing.
    late = snapshot_body("2026-12-08", hour=21, matches=[{"ERIC": 2, "LOUIS": 8}])
    assert _post(db_conn, late).verdict == "superseded"
    assert _post(db_conn, late).verdict == "superseded"
    assert _wins(db_conn)[("ERIC-LOUIS", "2026-12-08")] == {"ERIC": 1, "LOUIS": 1}
    rows = db_conn.execute("SELECT verdict, COUNT(*) AS n FROM snapshots GROUP BY verdict").fetchall()
    assert {r["verdict"]: r["n"] for r in rows} == {"stored": 2, "superseded": 1}


def test_rejection_keeps_no_content_and_is_written_once(db_conn):
    bad = snapshot_body("2026-12-08", matches=[{"ERIC": 2, "JEAN": 8}], today_win={"ERIC": 0, "JEAN": 1})
    assert _post(db_conn, bad).verdict == "rejected"
    assert _post(db_conn, bad).verdict == "rejected"
    rows = db_conn.execute("SELECT * FROM snapshots").fetchall()
    assert len(rows) == 1
    assert rows[0]["value_raw"] is None and rows[0]["team_id"] is None and rows[0]["day"] is None


def test_reset_today_counter_becomes_the_photo_of_the_day(db_conn):
    _post(db_conn, snapshot_body("2026-12-08", matches=[{"ERIC": 2, "LOUIS": 8}, {"ERIC": 8, "LOUIS": 1}]))
    reset = snapshot_body("2026-12-08", hour=23, matches=[{"ERIC": 1, "LOUIS": 8}])
    assert _post(db_conn, reset).verdict == "stored"
    assert _wins(db_conn)[("ERIC-LOUIS", "2026-12-08")] == {"ERIC": 0, "LOUIS": 1}


def test_extends_rule():
    a = json.loads(snapshot_body("2026-12-08", matches=[{"ERIC": 2, "LOUIS": 8}])["value"])
    b = json.loads(snapshot_body("2026-12-08", matches=[{"ERIC": 2, "LOUIS": 8}, {"ERIC": 8, "LOUIS": 0}])["value"])
    changed = json.loads(snapshot_body("2026-12-08", matches=[{"ERIC": 3, "LOUIS": 8}, {"ERIC": 8, "LOUIS": 0}])["value"])
    assert extends(a, b)
    assert not extends(b, a)
    assert not extends(a, a)
    assert not extends(a, changed)


def test_sheet_rows_keep_their_order_and_post_only_rows_come_last(db_conn):
    first = snapshot_body("2026-12-01")
    second = snapshot_body("2026-12-02")
    sheet_import.import_csv_text(db_conn, _csv(second, first))
    _post(db_conn, snapshot_body("2026-12-08"))
    rows = derive.select_day_rows(db_conn)
    assert [r["date"] for r in rows] == ["2026-12-02", "2026-12-01", "2026-12-08"]


def test_newer_post_wins_over_the_sheet_row_then_the_sheet_catches_up(db_conn):
    one = snapshot_body("2026-12-08", matches=[{"ERIC": 2, "LOUIS": 8}])
    two = snapshot_body("2026-12-08", matches=[{"ERIC": 2, "LOUIS": 8}, {"ERIC": 8, "LOUIS": 0}])
    sheet_import.import_csv_text(db_conn, _csv(one))
    _post(db_conn, one)
    _post(db_conn, two)
    assert _wins(db_conn)[("ERIC-LOUIS", "2026-12-08")] == {"ERIC": 1, "LOUIS": 1}
    # The sheet still lags one match behind: the POST stays ahead.
    sheet_import.import_csv_text(db_conn, _csv(one))
    assert _wins(db_conn)[("ERIC-LOUIS", "2026-12-08")] == {"ERIC": 1, "LOUIS": 1}
    sheet_import.import_csv_text(db_conn, _csv(two))
    assert _wins(db_conn)[("ERIC-LOUIS", "2026-12-08")] == {"ERIC": 1, "LOUIS": 1}


def test_row_deleted_from_the_sheet_disappears_but_stays_in_the_journal(db_conn):
    kept = snapshot_body("2026-12-07")
    deleted = snapshot_body("2026-12-08")
    sheet_import.import_csv_text(db_conn, _csv(kept, deleted))
    _post(db_conn, snapshot_body("2026-12-08", matches=[{"ERIC": 2, "LOUIS": 8}, {"ERIC": 9, "LOUIS": 1}]))
    sheet_import.import_csv_text(db_conn, _csv(kept))
    assert [s["date"] for s in store.sqlite_sessions(db_conn)] == ["2026-12-07"]
    assert db_conn.execute("SELECT COUNT(*) FROM snapshots WHERE day = '2026-12-08'").fetchone()[0] == 2


def test_renamed_sheet_row_follows_the_sheet(db_conn):
    body = snapshot_body("2026-12-01")
    old_name = {**body, "id": "ERIC-LOUIS"}
    sheet_import.import_csv_text(db_conn, _csv(old_name))
    sheet_import.import_csv_text(db_conn, _csv(body))
    assert [r["id"] for r in derive.select_day_rows(db_conn)] == ["HeadHunters-ERIC-LOUIS"]


def test_rules_version_change_triggers_a_rebuild(db_conn, monkeypatch):
    _post(db_conn, snapshot_body("2026-12-08"))
    assert not derive.ensure_current(db_conn)
    monkeypatch.setattr(derive, "RULES_VERSION", "v-test")
    assert derive.ensure_current(db_conn)
    assert db_conn.execute("SELECT v FROM derived_meta WHERE k = 'rules_version'").fetchone()[0] == "v-test"


def test_migrations_are_idempotent(tmp_path):
    path = str(tmp_path / "x.db")
    conn = db.connect(path)
    assert db.migrate(conn) == len(db.MIGRATIONS)
    conn.close()
    assert db.schema_version(db.connect(path)) == len(db.MIGRATIONS)
