"""Production requires a signed acceptance for this exact teaching catalog."""
from hashlib import sha256
import hmac
import json
from pathlib import Path
from threading import Lock

from .course_mysql import mysql_course_database


# Exclude learner activity, locks and private translation drafts. Include the
# source, decisions, physical media hashes, playable cards and saved answers.
TABLES = """
course_edition content_source content_evidence course_unit course_lesson
learning_target target_form form_phonetic target_sense lesson_target lesson_block
content_asset course_cover expression content_recording game_item game_item_solution
material_release material_release_item course_activity course_source_page
course_page_capture course_practice_text course_review_item course_example_link
course_original_example
""".split()
POLICY = 'deci.teaching.v4'
RECEIPT = 'teaching-release.json'


def catalog_hash(conn):
    if conn.execute('SELECT DATABASE()').fetchone()[0] != 'deci':
        raise ValueError('Expected deci')
    digest = sha256()
    for suffix in TABLES:
        table = 'deci_' + suffix
        fields = [r[0] for r in conn.execute(f'SHOW COLUMNS FROM {table}')
                  if r[0] not in ('reviewed_at', 'updated_at')]
        digest.update(json.dumps([table, fields]).encode())
        cols = ','.join('`' + field.replace('`', '``') + '`' for field in fields)
        # Hash on MySQL to avoid fetching the page captures over the network.
        for value, in conn.execute(f'SELECT SHA2(JSON_ARRAY({cols}),256) AS h FROM {table} ORDER BY h'):
            digest.update(bytes.fromhex(value))
    return digest.hexdigest()


def signature(secret, catalog, evidence):
    message = f'{POLICY}|{catalog}|{evidence}'.encode()
    return hmac.digest(secret.encode(), message, 'sha256').hex()


def verify_receipt(raw, secret, engine):
    data = json.loads(raw)
    expected = signature(secret, data['catalog'], data['evidence'])
    if not hmac.compare_digest(data['signature'], expected):
        raise ValueError('Invalid teaching release')
    with mysql_course_database(engine) as conn:
        conn.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
        if catalog_hash(conn) != data['catalog']:
            raise ValueError('Teaching catalog changed')


def install_gate(app):
    if app.testing or app.config['DECI_ENV'] == 'development':
        return
    from flask import jsonify, request
    from ext import db

    path = Path(app.instance_path) / RECEIPT
    verified = None
    lock = Lock()
    cache = app.extensions.get('deci_read_cache')
    prefix = cache.prefix if cache else None

    def check():
        nonlocal verified
        try:
            with lock:
                raw = path.read_bytes()
                if verified != raw:
                    verify_receipt(raw, app.config['SECRET_KEY'], db.engine)
                    if cache:
                        # An approved version must not read stale development or older release data.
                        cache.prefix = f'{prefix}:release:{sha256(raw).hexdigest()}'
                    verified = raw
            return True
        except Exception as error:
            # Never fall back to a prior success, including on database errors.
            verified = None
            app.logger.error('Teaching release blocked (%s)', type(error).__name__)
            return False

    app.extensions['teaching_gate'] = check

    @app.before_request
    def require_teaching_release():
        if request.endpoint != 'live' and not check():
            return jsonify(code='TEACHING_RELEASE_BLOCKED', message='教学内容尚未通过上线验收。'), 503


def check_startup(app):
    gate = app.extensions.get('teaching_gate')
    with app.app_context():
        if gate and not gate():
            raise RuntimeError('教学验收缺失、失效或教材已变更，禁止正式启动。')
