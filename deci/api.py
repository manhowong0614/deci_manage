"""HTTP contract, session authentication, validation and atomic write handling."""
from functools import wraps
import hmac
import json
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

import click
from flask import Blueprint, current_app, g, jsonify, request, session
from flask.cli import with_appcontext
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy.exc import SQLAlchemyError

from .identity import Learner, Operator, new_learner
from ext import db
from . import store as s
from .mini_program import MiniProgramConfig, credentials
from .image_assets import resolve_payload

api = Blueprint('deci_api', __name__, url_prefix='/deci/v1')
ROOT = Path(__file__).parent
SPEC = json.loads((ROOT/'docs/openapi.json').read_text(encoding="utf-8"))


def validate(value, spec):
    if '$ref' in spec:
        return validate(value, SPEC['components']['schemas'][spec['$ref'].split('/')[-1]])
    if value is None and spec.get('nullable'):
        return
    types = {'object':dict, 'array':list, 'string':str, 'integer':int, 'boolean':bool}
    s.check(type(value) is types[spec['type']])
    if 'enum' in spec:
        s.check(value in spec['enum'])
    if isinstance(value, dict):
        props = spec.get('properties', {})
        extra = spec.get('additionalProperties', False)
        s.check(all(k in value for k in spec.get('required', [])) and (extra or value.keys() <= props.keys()))
        for key, val in value.items():
            if key in props:
                validate(val, props[key])
            elif isinstance(extra, dict):
                validate(val, extra)
    elif isinstance(value, list):
        s.check(spec.get('minItems', 0) <= len(value) <= spec.get('maxItems', 4096))
        for val in value:
            validate(val, spec['items'])
    elif type(value) is int:
        s.check(spec.get('minimum', -2**31) <= value <= spec.get('maximum', 2**31-1))
    elif isinstance(value, str):
        s.check(spec.get('minLength', 0) <= len(value) <= spec.get('maxLength', 8192))


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='deci-api-v1')


def identify(staff):
    auth = request.headers.get('Authorization')
    if auth:
        try:
            scheme, token = auth.split(' ', 1)
            s.check(scheme.lower() == 'bearer', 'SESSION_EXPIRED', 401)
            identity = signer().loads(token, max_age=7200)
        except (BadData, ValueError):
            raise s.Failure('SESSION_EXPIRED', 401) from None
        role, user = identity['role'], identity['id']
        if staff:
            allowed = ('editor','publisher') if request.method == 'PUT' else ('publisher',)
            s.check(role in allowed and db.session.get(Operator, user), 'STAFF_REQUIRED', 403)
        else:
            s.check(role == 'learner' and db.session.get(Learner, user), 'SESSION_EXPIRED', 401)
            if identity.get('device'):
                grant = s.get('mini_session', identity['device'], {}, owner=f'learner:{user}')
                s.check(grant.get('nonce') == identity.get('nonce'), 'SESSION_EXPIRED', 401)
                g.mini_session = identity
        return f'staff:{user}' if staff else f'learner:{user}'
    s.check(not staff, 'STAFF_REQUIRED', 403)
    user = session.get('learner_id')
    s.check(user and db.session.get(Learner, user), 'SESSION_EXPIRED', 401)
    if request.method != 'GET':
        csrf = session.get('csrf')
        s.check(csrf and hmac.compare_digest(csrf.encode(), request.headers.get('X-CSRF-Token','').encode()),
                'CSRF_REQUIRED', 403)
    return f'learner:{user}'


def endpoint(method, path, *, related_owners=None):
    operation = SPEC['paths'][path][method.lower()]
    route = path.replace('{','<').replace('}','>')
    def decorate(fn):
        @api.route(route, methods=[method])
        @wraps(fn)
        def handler(**params):
            public = path == '/sessions'
            staff = path.startswith('/admin/')
            if not public and path != "/rules/current":
                g.owner = identify(staff)
            for p in operation.get('parameters', []):
                if p['in'] == 'query' and p['name'] in request.args:
                    validate(request.args[p['name']], p['schema'])
            if method == 'GET':
                return jsonify(resolve_payload(fn(**params)))
            body = request.get_json(silent=True) if request.get_data() else {}
            validate(body, operation.get('requestBody', {}).get('content', {}).get('application/json', {}).get(
                'schema', {'type':'object'}))
            if public:
                result = fn(body, **params)
            else:
                key = request.headers.get('Idempotency-Key', '')
                s.check(8 <= len(key) <= 128, 'INVALID_IDEMPOTENCY_KEY')
                owners = set(related_owners(body, **params)) if related_owners else set()
                owners.add('catalog' if staff else g.owner)
                # Resolve relationship IDs before resetting the read snapshot, then lock all
                # affected owners in the same order for either direction of a shared write.
                db.session.rollback()
                for owner in sorted(owners):
                    s.lock(owner)
                grant = getattr(g, 'mini_session', None)
                if grant:
                    fresh = s.get('mini_session', grant['device'], {})
                    s.check(fresh.get('nonce') == grant['nonce'], 'SESSION_EXPIRED', 401)
                fingerprint = s.digest([method, request.path, body])
                if path == '/check-in/claim':
                    from .accounts import day
                    s.check(body['day']==day(),'DAY_CHANGED',409)
                prior = s.get('request', key)
                if prior:
                    s.check(prior['hash'] == fingerprint, 'KEY_REUSED', 409)
                    return jsonify(resolve_payload(prior['response']))
                if related_owners:
                    s.check(set(related_owners(body, **params)) <= owners, 'STALE_REVISION', 409)
                result = fn(body, **params)
                s.put('request', key, dict(hash=fingerprint, response=result, at=s.now()))
            db.session.commit()
            return jsonify(resolve_payload(result))
        return fn
    return decorate


@api.errorhandler(s.Failure)
def failed(exc):
    db.session.rollback()
    return jsonify(exc.payload), exc.status


@api.errorhandler(SQLAlchemyError)
def unavailable(exc):
    db.session.rollback()
    current_app.logger.error('Deci database error: %s', type(exc).__name__)
    return jsonify(code='DATABASE_UNAVAILABLE', message='学习服务暂时不可用。'), 503


@api.get('/openapi.json')
def openapi():
    return jsonify(SPEC)


@api.get('/training-guide')
def training_guide():
    from flask import Response
    return Response((ROOT/'docs/24款游戏开发对接.md').read_text(encoding="utf-8"), mimetype='text/plain')


AGREEMENT = 'deci-1'


def wechat_openid(code):
    appid, secret = credentials()
    query = urlencode(dict(appid=appid, secret=secret, js_code=code, grant_type='authorization_code'))
    try:
        with urlopen('https://api.weixin.qq.com/sns/jscode2session?'+query, timeout=6) as resp:
            reply = json.load(resp)
    except (URLError, TimeoutError, ValueError):
        raise s.Failure('WECHAT_UNAVAILABLE', 503) from None
    s.check(isinstance(reply,dict) and isinstance(reply.get('openid'),str) and reply['openid'],
            'INVALID_LOGIN_CODE', 401)
    return appid, reply['openid']


def exchange(code):
    return s.digest(wechat_openid(code))


@endpoint('POST','/sessions')
def login(body):
    s.check(0 < len(body['code']) <= 256)
    device = body.get('device_id')
    agreement = body.get('agreement')
    s.check(bool(device) == bool(agreement))
    if device:
        s.check(agreement == AGREEMENT and device.isalnum(), 'AGREEMENT_REQUIRED', 422)
    link_id = None
    if body.get('link_current'):
        s.check(not request.headers.get('Authorization'), 'WEB_SESSION_REQUIRED', 403)
        identify(False)
        link_id = session['learner_id']
        db.session.rollback()
    subject = exchange(body['code'])
    s.lock('wx:'+subject)
    if link_id is not None:
        s.lock(f'learner:{link_id}')
        linked = db.session.scalar(db.select(s.DeciIdentity).where(s.DeciIdentity.learner_id==link_id))
        s.check(not linked or linked.subject==subject,'IDENTITY_CONFLICT',409)
    identity = db.session.get(s.DeciIdentity, subject)
    s.check(not identity or link_id is None or identity.learner_id==link_id,'IDENTITY_CONFLICT',409)
    fresh_account = not identity and link_id is None
    if not identity:
        learner_id = link_id or new_learner('得词学习者').id
        identity = s.DeciIdentity(subject=subject, learner_id=learner_id)
        db.session.add(identity)
    claims = dict(role='learner', id=identity.learner_id)
    if device:
        owner = f'learner:{identity.learner_id}'
        if link_id is None:
            s.lock(owner)
        nonce = s.uid()
        s.put('mini_session', device, dict(nonce=nonce, at=s.now()), owner=owner)
        if not s.get('agreement', agreement, owner=owner):
            s.put('agreement', agreement, dict(version=agreement, accepted_at=s.now()), owner=owner)
        if fresh_account and body.get('referral_code'):
            from .referrals import reward_registration
            reward_registration(body['referral_code'], owner)
        claims.update(device=device, nonce=nonce)
    token = signer().dumps(claims)
    return dict(access_token=token, expires_at=s.now()+7200)


@click.command('deci-staff-token')
@click.argument('email')
@click.option('--role', type=click.Choice(['editor','publisher']), required=True)
@with_appcontext
def staff_token(email, role):
    operator = db.session.scalar(db.select(Operator).where(Operator.email == email))
    if not operator:
        raise click.ClickException('未找到运营账号')
    click.echo(signer().dumps(dict(role=role, id=operator.id)))


@click.command('init-deci')
@with_appcontext
def init_deci():
    for model in (Learner, Operator, s.DeciLock, s.DeciRecord, s.DeciIdentity, MiniProgramConfig):
        model.__table__.create(db.engine, checkfirst=True)
    click.echo('Deci schema ready.')
