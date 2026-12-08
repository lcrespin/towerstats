import os
import re
from unittest.mock import patch

from src import main
from src.main import app

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _client():
    main.page_limiter.reset()
    return app.test_client()


@patch("src.main._load_sessions", lambda: [])
def test_security_headers_on_pages_and_api():
    client = _client()
    for path in ("/", "/api/live"):
        response = client.get(path)
        csp = response.headers["Content-Security-Policy"]
        assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["X-Frame-Options"] == "DENY"


def test_debug_is_off_by_default():
    assert app.debug is False


def test_errors_show_no_internal_detail():
    client = _client()
    with patch("src.main._load_sessions", side_effect=RuntimeError("chemin/secret interne")):
        page = client.get("/")
        live = client.get("/api/live")
    assert page.status_code == 500 and live.status_code == 500
    assert "chemin/secret interne" not in page.get_data(as_text=True)
    assert "chemin/secret interne" not in live.get_data(as_text=True)


def test_no_external_resource_in_templates_or_static():
    # Resources the browser loads by itself (plain <a href> links to other sites are fine).
    external = re.compile(
        r"""<(?:script|link|img|iframe|source|video|audio)\b[^>]*\b(?:src|href)\s*=\s*["']https?://"""
        r"""|@import\s+url\(\s*['"]?https?://|url\(\s*['"]?https?://"""
    )
    offenders = []
    for folder in ("templates", os.path.join("static", "css"), os.path.join("static", "js")):
        for root, _dirs, files in os.walk(os.path.join(BASE, folder)):
            for name in files:
                if name.endswith((".html", ".css", ".js")):
                    with open(os.path.join(root, name), encoding="utf-8") as f:
                        if external.search(f.read()):
                            offenders.append(name)
    assert offenders == []


def test_no_inline_script_in_templates():
    with open(os.path.join(BASE, "templates", "index.html"), encoding="utf-8") as f:
        html = f.read()
    for match in re.finditer(r"<script(?P<attrs>[^>]*)>", html):
        attrs = match.group("attrs")
        assert "src=" in attrs or 'type="application/json"' in attrs, attrs


@patch("src.main._load_sessions", lambda: [])
def test_page_rate_limit_answers_429():
    client = _client()
    for _ in range(main.PAGE_RATE_LIMIT_PER_MINUTE):
        client.get("/api/live")
    response = client.get("/api/live")
    assert response.status_code == 429 and int(response.headers["Retry-After"]) >= 1
    assert client.get("/static/css/style.css").status_code == 200
    main.page_limiter.reset()


def test_sqlite_source_without_database_is_logged_not_hidden(tmp_path, monkeypatch, caplog):
    from src import store
    monkeypatch.setenv("TOWERSTATS_SOURCE", "sqlite")
    monkeypatch.setenv("TOWERSTATS_DB", str(tmp_path / "absente.db"))
    store.reset_connection()
    with caplog.at_level("ERROR", logger="towerstats"):
        response = _client().get("/api/live")
    store.reset_connection()
    assert response.status_code == 500
    assert not (tmp_path / "absente.db").exists()
    assert "base SQLite introuvable" in caplog.text
