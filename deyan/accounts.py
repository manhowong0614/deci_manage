import re
import secrets

from flask import request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from deyan.models import Learner, LearningProfile, Workspace
from ext import db


AUDIENCES = {'student': '学生', 'parent': '家长', 'teacher': '老师'}
DUMMY_PASSWORD = generate_password_hash(secrets.token_urlsafe(24))


def login_identifier(raw):
    value = raw.strip()
    if len(value) > 254:
        return None
    if re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
        return 'email', value.lower()
    number = re.sub(r'[ ()-]', '', value)
    if number.startswith('00'):
        number = '+' + number[2:]
    if re.fullmatch(r'1[3-9][0-9]{9}', number):
        number = '+86'+number
    if number.startswith('+86') and not re.fullmatch(r'\+861[3-9][0-9]{9}', number):
        return None
    if re.fullmatch(r'\+[1-9][0-9]{7,14}', number):
        return 'phone', number
    return None


def password_user(identifier, password):
    if not identifier or not 10 <= len(password) <= 128:
        return None
    field, value = identifier
    user = db.session.scalar(db.select(Learner).where(getattr(Learner, field) == value))
    stored = user.password_hash if user and user.password_hash else DUMMY_PASSWORD
    return user if check_password_hash(stored, password) and user and user.password_hash else None


def new_learner(nickname, audience, **credentials):
    user = Learner(nickname=nickname, **credentials)
    db.session.add(user)
    db.session.flush()
    db.session.add_all([LearningProfile(learner_id=user.id, audience=audience),
                        Workspace(learner_id=user.id, payload={})])
    return user


def section_from_request():
    section = request.args.get('section', '')
    return section if len(section) <= 250 and re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*', section) else ''


def login_destination(section):
    parts = section.split('/')
    if (len(parts) == 3 and parts[0] == 'courses'
            and parts[1] in ('junior', 'senior') and parts[2] in ('specials', 'papers')):
        return url_for('bank.index', section=parts[2], stage=parts[1])
    if section:
        return url_for('deyan.learn', _anchor='/'+section)
    return session.get('library_next') or url_for('deyan.learn')


def sign_in_learner(user_id):
    session.clear()
    session['learner_id'] = user_id
    session['csrf'] = secrets.token_urlsafe(32)
