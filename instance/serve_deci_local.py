"""Serve a loopback-only integration database and smoke-test the live HTTP endpoints."""
import os
from pathlib import Path
import secrets
import ssl
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.append(str(next(Path.home().glob('.cache/codex-runtimes/*/dependencies/python/lib/python*/site-packages'))))
from flask import request
from waitress import create_server
from app import create_app
from config import database_url
from sqlalchemy.engine import make_url
from sqlalchemy import text
from ext import db

# Framework Python on macOS may have no default CA bundle installed.
if sys.platform == 'darwin' and not ssl.get_default_verify_paths().cafile and Path('/etc/ssl/cert.pem').is_file():
    os.environ.setdefault('SSL_CERT_FILE', '/etc/ssl/cert.pem')

os.umask(0o077)
folder = root / 'instance'
secret = folder / 'deci-mysql-local.secret'
if not secret.exists():
    with secret.open('x') as f:
        f.write(secrets.token_urlsafe(48))
mysql_url = make_url(database_url())
if mysql_url.get_backend_name() != 'mysql' or mysql_url.database != 'deyan':
    raise SystemExit('得词联调仅允许连接 MySQL deyan。')
app = create_app(dict(SECRET_KEY=secret.read_text(),
                      SQLALCHEMY_DATABASE_URI=mysql_url,
                      SESSION_COOKIE_SECURE=False,SESSION_COOKIE_NAME='deci_local_session'))
# Local-only integration settings. Never grant cross-origin access to session cookies.
@app.after_request
def devtools_origin(response):
    if request.path.startswith('/deci/v1/') and request.headers.get('Origin') == 'https://servicewechat.com':
        response.headers['Access-Control-Allow-Origin'] = 'https://servicewechat.com'
        response.vary.add('Origin')
        if request.method == 'OPTIONS':
            response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, OPTIONS'
            response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization, Idempotency-Key'
    return response


with app.app_context():
    db.session.execute(text("SELECT entry_id FROM deyan_vocab_entry WHERE is_active=1 LIMIT 1")).first()
    print("MySQL deyan connected; textbook table readable.", flush=True)
server = create_server(app, host='127.0.0.1', port=9004, threads=4)
server.run()
