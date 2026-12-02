from datetime import datetime, timedelta, timezone
import hashlib
import re

from flask import request
from flask.sessions import SecureCookieSessionInterface
from sqlalchemy import case, update
from sqlalchemy.exc import IntegrityError

from ext import db
from deyan.models import LoginThrottle


class PortalSessions(SecureCookieSessionInterface):
    """Allow both sites to stay signed in independently in the same browser."""
    def get_cookie_name(self, app):
        if request.path.split('/', 2)[1] == 'admin':
            return 'deyan_operator_session'
        return super().get_cookie_name(app)

    def get_cookie_path(self, app):
        if request.path.split('/', 2)[1] == 'admin':
            return '/admin'
        return super().get_cookie_path(app)


def valid_credentials(email, password):
    return (len(email) <= 254 and re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)
            and 10 <= len(password) <= 128)


def allow_attempt(scope, limit=20):
    key = hashlib.sha256(f'{scope}:{request.remote_addr}'.encode()).hexdigest()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(minutes=15)
    def increment():
        expired = LoginThrottle.started_at < cutoff
        result = db.session.execute(update(LoginThrottle).where(
            LoginThrottle.key == key, expired | (LoginThrottle.attempts < limit),
        ).values(attempts=case((expired, 1), else_=LoginThrottle.attempts+1),
                 started_at=case((expired, now), else_=LoginThrottle.started_at)))
        db.session.commit()
        return result.rowcount == 1
    if db.session.get(LoginThrottle, key):
        return increment()
    db.session.add(LoginThrottle(key=key, attempts=1, started_at=now))
    try:
        db.session.commit()
        return True
    except IntegrityError:
        db.session.rollback()
        return increment()
