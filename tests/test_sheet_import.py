import os

import pytest

from src import sheet_import, store
from src.sheet_import import SheetImportError

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SNAPSHOT = os.path.join(DATA, "TowerFallStat_snapshot_2026-10-03.csv")


def _text(path=SNAPSHOT):
    with open(path, encoding="utf-8") as f:
        return f.read()


def test_second_import_writes_nothing_new(db_conn):
    first = sheet_import.import_csv_text(db_conn, _text())
    rows_after_first = db_conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
    second = sheet_import.import_csv_text(db_conn, _text())
    assert first["stored"] > 0 and second["stored"] == 0
    assert second["duplicate"] == first["stored"]
    assert db_conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0] == rows_after_first


def test_refused_rows_keep_no_names(db_conn):
    sheet_import.import_csv_text(db_conn, _text())
    rejected = db_conn.execute(
        "SELECT team_id, day, value_raw, value_canonical FROM snapshots WHERE verdict LIKE 'rejected:%'"
    ).fetchall()
    assert rejected
    assert all(tuple(row) == (None, None, None, None) for row in rejected)


@pytest.mark.parametrize("bad_csv", ["", "a,b\n1,2\n", "id,date,value\n"])
def test_failed_import_keeps_the_previous_sheet_state(db_conn, bad_csv):
    sheet_import.import_csv_text(db_conn, _text())
    before = store.sqlite_sessions(db_conn)
    with pytest.raises(SheetImportError):
        sheet_import.import_csv_text(db_conn, bad_csv)
    assert store.sqlite_sessions(db_conn) == before
    last = db_conn.execute("SELECT ok, error FROM sheet_imports ORDER BY run DESC LIMIT 1").fetchone()
    assert last["ok"] == 0 and last["error"]
