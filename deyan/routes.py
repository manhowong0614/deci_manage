import json
from datetime import datetime, timezone
from functools import wraps

from flask import Blueprint, abort, current_app, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from ext import db
from deyan.models import Workspace
from deyan.identities import allow_attempt
from deyan.accounts import (AUDIENCES, login_destination, login_identifier, new_learner,
                            password_user, section_from_request, sign_in_learner)
from deyan.wechat_api import wechat_configured
from deyan.public_locale import COOKIE_NAME, LANGUAGES, learner_ui, public_locale, return_path, translate as t

bp = Blueprint('deyan', __name__)


@bp.app_context_processor
def public_language_context():
    return {'public_lang': public_locale(), 't': t, 'ui': learner_ui}


@bp.post('/language')
def set_language():
    language = request.form.get('language')
    if language not in LANGUAGES:
        abort(400)
    response = redirect(return_path(request.form.get('next')), code=303)
    response.set_cookie(COOKIE_NAME, language, max_age=365*24*60*60, httponly=True,
                        secure=current_app.config['SESSION_COOKIE_SECURE'], samesite='Lax')
    return response


def authenticated(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.learner:
            if request.path.startswith('/api/'):
                return jsonify(error='请先登录学习空间。'), 401
            if request.blueprint in ('library','bank','study','vocabulary') and request.method == 'GET':
                destination = request.full_path.rstrip('?')
                session['library_next'] = destination if len(destination)<=650 else request.path
            return redirect(url_for('deyan.login'))
        return view(*args, **kwargs)
    return wrapped


def bootstrap():
    workspace = db.session.scalar(db.select(Workspace).where(Workspace.learner_id == g.learner.id)) if g.learner else None
    return {'user': {'id': g.learner.id, 'name': g.learner.nickname, 'audience': g.learner.audience} if g.learner else None,
            'state': workspace.payload if workspace else {}, 'version': workspace.version if workspace else 0,
            'csrf': session['csrf']}


@bp.get('/')
def home():
    return workspace_page('welcome')


@bp.get('/courses')
def courses():
    return render_template('deyan/public_page.html', public_page='courses', page_title=t('课程空间','Courses'))


@bp.get('/courses/<stage>')
def course_overview(stage):
    stages = {
        'junior': (t('初中英语','Junior English'), t('七至九年级','Grades 7–9'),
                   t('阅读理解、听力、词汇与语法等中考题型。','Middle-school exam practice for reading, listening, vocabulary, and grammar.'),
                   t('中考模拟卷与完整答题卡。','Middle-school mock exams with a complete answer sheet.')),
        'senior': (t('高中英语','Senior English'), t('高一至高三','Grades 10–12'),
                   t('高考阅读、完形、语法填空与写作等专项。','Gaokao practice for reading, cloze, grammar, and writing.'),
                   t('高考真题模拟，练习整卷节奏。','Practice pacing with full-length Gaokao papers and mock exams.')),
    }
    if stage not in stages:
        abort(404)
    mode = request.args.get('mode')
    if mode not in ('specials','papers'):
        mode = None
    return render_template('deyan/public_page.html', public_page='overview', page_title=stages[stage][0],
                           course_stage=stage, course_info=stages[stage], course_mode=mode)


@bp.get('/practice')
def experience():
    return render_template('deyan/public_page.html', public_page='experience', page_title=t('学习体验','Try it'))


@bp.get('/help')
def help_page():
    return render_template('deyan/public_page.html', public_page='help', page_title=t('帮助中心','Help center'))


def workspace_page(initial_route):
    if not g.learner:
        session.pop('library_next', None)
    return render_template('deyan/app.html', bootstrap=bootstrap(), initial_route=initial_route)


@bp.get('/learn/', strict_slashes=False)
def learn():
    # Bookmarked filters from the previous catalog URL still open those results.
    filters = {key: request.args[key] for key in ('q', 'kind', 'track', 'page') if key in request.args}
    if filters:
        return redirect(url_for('library.index', **filters))
    if g.learner:
        from deyan.study import learning_page
        return learning_page()
    return workspace_page('welcome')


@bp.get('/study')
def study():
    if not g.learner:
        # Browsers carry the original exercise fragment across this redirect.
        return redirect(url_for('deyan.learn'))
    return workspace_page('today')


def auth_page(register=False):
    section = section_from_request()
    destination = login_destination(section)
    if g.learner:
        return redirect(destination)
    configured = wechat_configured()
    method = request.args.get('method', 'wechat' if configured else 'password')
    password_mode = register or request.method == 'POST' or method != 'wechat'
    error, status = '', 200
    if request.method == 'POST':
        identifier = login_identifier(request.form.get('identifier', request.form.get('email', '')))
        password = request.form.get('password', '')
        nickname = request.form.get('nickname', '').strip()
        audience = request.form.get('audience', 'student')
        if not allow_attempt('learning'):
            error, status = t('尝试次数较多，请 15 分钟后再试。','Too many attempts. Try again in 15 minutes.'), 429
        elif not identifier or not 10 <= len(password) <= 128:
            error = t('请输入有效邮箱或手机号，以及 10–128 位密码。','Enter a valid email or phone number and a password of 10–128 characters.')
        elif register and audience not in AUDIENCES:
            error = t('请选择学生、家长或老师身份。','Choose student, parent, or teacher.')
        elif register and not 1 <= len(nickname) <= 30:
            error = t('请输入 1–30 字的学习昵称。','Enter a display name of 1–30 characters.')
        elif register:
            kind, value = identifier
            try:
                user = new_learner(nickname, audience, password_hash=generate_password_hash(password), **{kind:value})
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                error = t('这个邮箱或手机号已注册，请直接登录。','This email or phone number is already registered. Log in instead.')
        else:
            user = password_user(identifier, password)
            if not user:
                error = t('账号或密码不正确。','The account or password is incorrect.')
        if not error:
            sign_in_learner(user.id)
            return redirect(destination)
        if status == 200:
            status = 400
    title = (t('注册','Sign up') if register else t('登录','Log in')) + ' · ' + t('得言学习端','Deyan')
    panel = dict(register=register,section=section,password_mode=password_mode,wechat_ready=configured,error=error)
    if request.method=='GET' and request.headers.get('X-Deyan-Auth-Panel')=='1':
        return jsonify(html=render_template('deyan/_auth_panel.html',**panel),title=title,lang=public_locale()), status
    return render_template('deyan/auth.html',page_title=title,**panel), status


@bp.route('/login', methods=['GET', 'POST'])
def login():
    return auth_page()


@bp.route('/register', methods=['GET', 'POST'])
def register():
    return auth_page(register=True)


@bp.post('/logout')
@authenticated
def logout():
    session.clear()
    return jsonify(ok=True)


@bp.get('/api/workspace')
@authenticated
def get_workspace():
    data = bootstrap()
    return jsonify(state=data['state'], version=data['version'])


def valid_state(state):
    if not isinstance(state, dict):
        return False
    for name in ('history', 'collections', 'books', 'articles', 'notes', 'folders', 'messages'):
        if name in state and not isinstance(state[name], list):
            return False
    for name in ('profile', 'drafts', 'wordStatus', 'likes', 'comments', 'papers'):
        if name in state and not isinstance(state[name], dict):
            return False
    def safe(value, depth=0):
        if depth > 35:
            return False
        if isinstance(value, dict):
            return all(k not in ('__proto__', 'constructor', 'prototype') and safe(v, depth+1) for k,v in value.items())
        if isinstance(value, list):
            return all(safe(v, depth+1) for v in value)
        return value is None or isinstance(value, (str, int, float, bool))
    return safe(state)


@bp.put('/api/workspace')
@authenticated
def save_workspace():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or type(data.get('version')) is not int or not valid_state(data.get('state')):
        return jsonify(error='学习记录格式不正确。'), 400
    state = data['state']
    try:
        encoded = json.dumps(state, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError):
        return jsonify(error='学习记录格式不正确。'), 400
    if len(encoded.encode('utf-8')) > 6 * 1024 * 1024:
        return jsonify(error='学习记录超过 6 MB，请导出备份并清理过大的图片。'), 413
    result = db.session.execute(update(Workspace).where(
        Workspace.learner_id == g.learner.id, Workspace.version == data['version'],
    ).values(payload=state, version=data['version']+1, updated_at=datetime.now(timezone.utc).replace(tzinfo=None)))
    if result.rowcount != 1:
        db.session.rollback()
        # A response can be lost after commit. Repeating the same snapshot is
        # idempotent; only a different snapshot constitutes a write conflict.
        current = db.session.scalar(db.select(Workspace).where(Workspace.learner_id == g.learner.id))
        if current and current.version > data['version'] and current.payload == state:
            return jsonify(version=current.version)
        return jsonify(error='另一页面已更新学习记录。请先导出当前记录，再刷新以载入最新版本。'), 409
    db.session.commit()
    return jsonify(version=data['version']+1)
