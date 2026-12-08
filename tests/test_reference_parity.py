"""Non-regression: the CSV path and the SQLite path both give the captured references.

References were captured on the unmodified code (scripts/capture_reference.py).
The full comparison (every page context and HTML) is marked slow:
    .\\.venv\\Scripts\\python.exe -m pytest -q -m "not slow"   # quick run
"""

import copy
import glob
import json
import os
from datetime import datetime

import pytest

from src import db, parity, sheet_import, store

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOTS = sorted(glob.glob(os.path.join(BASE, "tests", "data", "TowerFallStat_snapshot_*.csv")))
REFERENCE = os.path.join(BASE, "tests", "reference")


def _reference(path):
    folder = os.path.join(REFERENCE, os.path.splitext(os.path.basename(path))[0])
    with open(os.path.join(folder, "digests.json"), encoding="utf-8") as f:
        meta = json.load(f)
    texts = {}
    for name in ("sessions.json", "live.json"):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            texts[name] = f.read()
    return meta, texts


def _loader(source, path, tmp_path):
    if source == "csv":
        sessions = parity.load_csv_sessions(path)
        return lambda: copy.deepcopy(sessions)
    conn = db.connect(str(tmp_path / "parity.db"))
    with open(path, encoding="utf-8") as f:
        sheet_import.import_csv_text(conn, f.read())
    sessions = store.sqlite_sessions(conn)
    conn.close()
    store.reset_connection()
    return lambda: copy.deepcopy(sessions)


def _ids(paths):
    return [os.path.basename(p)[23:33] for p in paths]


@pytest.mark.parametrize("source", ["csv", "sqlite"])
@pytest.mark.parametrize("path", SNAPSHOTS, ids=_ids(SNAPSHOTS))
def test_sessions_and_live_match_reference(source, path, tmp_path):
    meta, texts = _reference(path)
    loader = _loader(source, path, tmp_path)
    assert parity.canonical_json(loader()) == texts["sessions.json"]
    now = datetime.fromisoformat(meta["now"])
    with parity.frozen_site(loader, now) as client:
        live = client.get("/api/live")
    assert parity.canonical_json({"status": live.status_code, "body": live.get_json()}) == texts["live.json"]


@pytest.mark.slow
@pytest.mark.parametrize("source", ["csv", "sqlite"])
@pytest.mark.parametrize("path", SNAPSHOTS, ids=_ids(SNAPSHOTS))
def test_every_output_matches_reference(source, path, tmp_path):
    meta, _texts = _reference(path)
    loader = _loader(source, path, tmp_path)
    outputs = parity.site_outputs(loader, datetime.fromisoformat(meta["now"]))
    digests = {name: parity.digest(text) for name, text in outputs.items()}
    differing = sorted(n for n in set(digests) | set(meta["digests"]) if digests.get(n) != meta["digests"].get(n))
    assert differing == []
