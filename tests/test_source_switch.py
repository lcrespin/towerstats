"""Source picked from the site (filters panel): ?source=csv|sqlite, kept in a cookie."""

import glob
import os

import pytest

from src import db, main, parity, sheet_import, store

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOT = sorted(glob.glob(os.path.join(BASE, "tests", "data", "TowerFallStat_snapshot_*.csv")))[-1]


@pytest.fixture
def site(monkeypatch):
    """Client whose CSV path is a local file; records which source served each request."""
    calls = []
    csv = parity.load_csv_sessions(SNAPSHOT)

    def fake_csv():
        calls.append("csv")
        return [dict(s) for s in csv]

    real_sqlite = store.sqlite_sessions

    def spy_sqlite(conn=None):
        calls.append("sqlite")
        return real_sqlite(conn)

    monkeypatch.setattr(store, "csv_sessions", fake_csv)
    monkeypatch.setattr(store, "sqlite_sessions", spy_sqlite)
    monkeypatch.setattr("src.page.load_win_messages", lambda *a, **k: parity.FIXED_WIN_MESSAGES)
    monkeypatch.delenv(store.SOURCE_ENV, raising=False)
    return main.app.test_client(), calls


@pytest.fixture
def filled_db(db_conn):
    with open(SNAPSHOT, encoding="utf-8") as f:
        sheet_import.import_csv_text(db_conn, f.read())
    return db_conn


def test_default_is_env_source_and_menu_is_shown(site, filled_db):
    client, calls = site
    page = client.get("/").get_data(as_text=True)
    assert calls == ["csv"]
    assert 'id="source-select" name="source"' in page
    assert '<option value="csv" selected' in page
    assert "Source : " not in page


def test_choice_is_kept_in_a_cookie_for_pages_and_live(site, filled_db):
    client, calls = site
    response = client.get("/?source=sqlite")
    assert response.status_code == 200
    assert main.SOURCE_COOKIE + "=sqlite" in response.headers["Set-Cookie"]
    page = response.get_data(as_text=True)
    assert '<option value="sqlite" selected' in page
    assert "Source : Base SQLite" in page
    assert "&amp;source=csv" in page  # "Réinitialiser" also goes back to the default source
    assert client.get("/?season=all").status_code == 200
    assert client.get("/api/live").status_code == 200
    assert calls == ["sqlite", "sqlite", "sqlite"]

    client.get("/?source=csv")
    client.get("/")
    assert calls[-2:] == ["csv", "csv"]


def test_both_sources_render_the_same_numbers(site, filled_db):
    client, _calls = site
    marker = 'class="active-filters-banner'
    csv_page = client.get("/?source=csv").get_data(as_text=True)
    sqlite_page = client.get("/?source=sqlite").get_data(as_text=True)
    assert marker not in csv_page and marker in sqlite_page
    for text in (csv_page, sqlite_page):
        assert "Saison 2" in text
    assert csv_page.count("sessions ·") == sqlite_page.count("sessions ·")


def test_missing_base_falls_back_to_default_without_error(site, tmp_path, monkeypatch):
    client, calls = site
    monkeypatch.setenv(db.DB_ENV, str(tmp_path / "absente.db"))
    store.reset_connection()
    response = client.get("/?source=sqlite")
    assert response.status_code == 200
    assert calls == ["csv"]
    assert not (tmp_path / "absente.db").exists()
    assert "(indisponible)" in response.get_data(as_text=True)


def test_unknown_source_is_ignored(site, filled_db):
    client, calls = site
    response = client.get("/?source=autre")
    assert response.status_code == 200
    assert "Set-Cookie" not in response.headers
    assert calls == ["csv"]
