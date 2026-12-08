"""Flask app; display_stats is the Cloud Run / functions-framework entry."""

import functions_framework  # type: ignore
from flask import Flask, g, render_template, request, jsonify  # type: ignore
import io
import logging
import os
import random

from werkzeug.middleware.proxy_fix import ProxyFix  # type: ignore

from . import store
from .data_manager import SessionDataManager  # noqa: F401  (tests patch src.main.SessionDataManager)
from .config import (
    get_player_color,
    get_player_portrait,
    PLAYER_TO_PORTRAIT,
)
from .page import build_page_context
from .live_session import get_live_status_payload
from .ingest_api import MAX_BODY_BYTES, bp as ingest_blueprint
from .ratelimit import RateLimiter

BASE_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

app = Flask(__name__, 
            template_folder=os.path.join(BASE_PATH, 'templates'),
            static_folder=os.path.join(BASE_PATH, 'static'))

app.config['MAX_CONTENT_LENGTH'] = MAX_BODY_BYTES
app.register_blueprint(ingest_blueprint)

# Behind Caddy only (Gunicorn listens on 127.0.0.1): trust one proxy hop for the client IP,
# which is used in memory for rate limiting and never stored.
if os.environ.get('TOWERSTATS_PROXY') == '1':
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

logger = logging.getLogger('towerstats')

PAGE_RATE_LIMIT_PER_MINUTE = 240
page_limiter = RateLimiter(PAGE_RATE_LIMIT_PER_MINUTE, 60)

CONTENT_SECURITY_POLICY = '; '.join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "frame-ancestors 'none'",
    "base-uri 'none'",
    "form-action 'self'",
])
SECURITY_HEADERS = {
    'Content-Security-Policy': CONTENT_SECURITY_POLICY,
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
    'Cross-Origin-Opener-Policy': 'same-origin',
}


@app.before_request
def limit_page_rate():
    """Per-IP page limit (POST /api/snapshots has its own, stricter limits)."""
    if request.path.startswith('/static/') or request.path == '/api/snapshots':
        return None
    wait = page_limiter.hit(request.remote_addr or '?')
    if wait:
        response = jsonify({'ok': False, 'reason': 'rate_limited', 'detail': ''})
        response.status_code = 429
        response.headers['Retry-After'] = str(wait)
        return response
    return None


@app.after_request
def add_security_headers(response):
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


# Data source chosen from the site (filters panel): ?source=csv|sqlite, kept in a cookie.
# Without a choice, TOWERSTATS_SOURCE applies.
SOURCE_COOKIE = 'towerstats_source'
SOURCE_LABELS = {store.SOURCE_CSV: 'Feuille Google (CSV)', store.SOURCE_SQLITE: 'Base SQLite'}


def _request_source():
    """Source for this request: ?source=, then the cookie, then TOWERSTATS_SOURCE."""
    if 'data_source' in g:
        return g.data_source
    default = store.current_source()
    wanted = (request.args.get('source') or request.cookies.get(SOURCE_COOKIE) or '').strip().lower()
    source = wanted if wanted in store.SOURCES else default
    # A visitor's choice never lands on a missing base (the default still fails loudly).
    if source == store.SOURCE_SQLITE and source != default and not store.sqlite_available():
        source = default
    g.data_source = source
    return source


@app.after_request
def remember_source(response):
    """Keep the source picked in the filters panel for the following pages and /api/live."""
    if (request.args.get('source') or '').strip().lower() in store.SOURCES and 'data_source' in g:
        response.set_cookie(SOURCE_COOKIE, g.data_source, max_age=365 * 24 * 3600,
                            httponly=True, samesite='Lax', secure=request.is_secure)
    return response


def _source_switch():
    """Template data for the source menu of the filters panel."""
    current = _request_source()
    return {
        'current': current,
        'current_label': SOURCE_LABELS[current],
        'default': store.current_source(),
        'sqlite_available': store.sqlite_available(),
        'labels': SOURCE_LABELS,
    }


@app.context_processor
def inject_source_switch():
    return {'source_switch': _source_switch() if request else None}

app.jinja_env.globals['get_player_color'] = get_player_color
app.jinja_env.globals['get_player_portrait'] = get_player_portrait
app.jinja_env.globals['player_portraits'] = PLAYER_TO_PORTRAIT


@app.template_filter('random_choice')
def random_choice_filter(seq):
    """Return a random item from the sequence, or '' if empty/missing."""
    if not seq:
        return ''
    return random.choice(seq)


@app.template_filter('capitalize_first')
def capitalize_first_filter(s):
    """Capitalize the first character of the string; leave the rest unchanged."""
    if not s:
        return ''
    return s[0].upper() + s[1:]


def _load_sessions():
    """Corrected sessions, from the sheet CSV or SQLite (choice of the visitor, else TOWERSTATS_SOURCE)."""
    return store.load_sessions(_request_source())


def _api_error(status, reason):
    return jsonify({'ok': False, 'reason': reason, 'detail': ''}), status


@app.errorhandler(404)
@app.errorhandler(405)
def not_found(error):
    """JSON 404 under /api/ (contract: any other path than /api/snapshots); default page elsewhere."""
    if request.path.startswith('/api/'):
        return _api_error(404, 'not_found')
    return error


@app.errorhandler(413)
def too_large(error):
    if request.path.startswith('/api/'):
        return _api_error(413, 'too_large')
    return error


@app.route('/api/live')
def live_session_api():
    """JSON snapshot of the current live session, if any."""
    try:
        sessions = _load_sessions()
    except Exception:
        logger.exception('live: chargement des sessions impossible')
        return jsonify({'error': 'données indisponibles'}), 500
    return jsonify(get_live_status_payload(sessions))


@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def flask_display_stats(path):
    """Homepage: load sessions, assemble page context, render the template."""
    try:
        sessions = _load_sessions()
    except Exception:
        logger.exception('page: chargement des sessions impossible')
        return render_template('error.html'), 500

    template_data, stats_manager = build_page_context(sessions, request.args)
    return render_template('index.html', **template_data, stats_manager=stats_manager)


# Cloud Run / functions-framework calls this with a Flask Request, not WSGI.
@functions_framework.http
def display_stats(request):
    """Adapt a functions-framework Request into Flask's WSGI dispatch."""
    environ = {
        'REQUEST_METHOD': request.method,
        'PATH_INFO': request.path,
        'QUERY_STRING': request.query_string.decode() if request.query_string else '',
        'wsgi.input': io.BytesIO(request.get_data()),
        'CONTENT_LENGTH': str(len(request.get_data())),
        'CONTENT_TYPE': request.content_type or '',
        'SERVER_NAME': request.host.split(':')[0] if request.host else 'localhost',
        'SERVER_PORT': request.host.split(':')[1] if ':' in request.host else '80',
        'wsgi.version': (1, 0),
        'wsgi.url_scheme': request.scheme,
        'wsgi.errors': None,
        'wsgi.multithread': False,
        'wsgi.multiprocess': True,
        'wsgi.run_once': False,
    }
    for key, value in request.headers:
        environ[f'HTTP_{key.upper().replace("-", "_")}'] = value

    with app.request_context(environ):
        return app.full_dispatch_request()
