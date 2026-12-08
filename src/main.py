"""Flask app; display_stats is the Cloud Run / functions-framework entry."""

import functions_framework  # type: ignore
from flask import Flask, render_template, request, jsonify  # type: ignore
import io
import os
import random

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

BASE_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

app = Flask(__name__, 
            template_folder=os.path.join(BASE_PATH, 'templates'),
            static_folder=os.path.join(BASE_PATH, 'static'))

app.config['MAX_CONTENT_LENGTH'] = MAX_BODY_BYTES
app.register_blueprint(ingest_blueprint)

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
    """Corrected sessions, from the sheet CSV or SQLite (TOWERSTATS_SOURCE=csv|sqlite)."""
    return store.load_sessions()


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
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    return jsonify(get_live_status_payload(sessions))


@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def flask_display_stats(path):
    """Homepage: load sessions, assemble page context, render the template."""
    try:
        sessions = _load_sessions()
    except Exception as e:
        return render_template('error.html', error_message=str(e)), 500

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
