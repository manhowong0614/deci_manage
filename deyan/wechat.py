import hashlib
import re
import secrets
from datetime import timedelta

from flask import Blueprint, Response, abort, current_app, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

from deyan import wechat_api as wx
from deyan.accounts import AUDIENCES, login_destination, login_identifier, new_learner, password_user, section_from_request, sign_in_learner
from deyan.identities import allow_attempt
from deyan.models import WechatIdentity, WechatLogin, utcnow
from ext import db

wechat = Blueprint('wechat', __name__, url_prefix='/auth/wechat')


def now():
    return utcnow().replace(tzinfo=None)


def browser_key():
    return hashlib.sha256(session['csrf'].encode()).hexdigest()


@wechat.post('/start')
def start():
    destination = login_destination(section_from_request())
    if g.learner:
        return jsonify(status='authenticated', next=destination)
    if not wx.wechat_configured():
        return jsonify(error='微信扫码尚未开通，请使用密码登录。'), 503
    if not allow_attempt('wechat-ticket', limit=20):
        return jsonify(error='二维码申请较频繁，请稍后再试。'), 429
    scene = 'dy_'+secrets.token_hex(16)
    try:
        image = wx.qr_ticket(scene)
    except wx.WechatUnavailable:
        return jsonify(error='微信暂未返回二维码，请刷新或使用密码登录。'), 503
    owner = browser_key()
    current = now()
    db.session.execute(delete(WechatLogin).where(WechatLogin.expires_at <= current))
    db.session.execute(update(WechatLogin).where(
        WechatLogin.owner == owner, WechatLogin.consumed.is_(False)).values(consumed=True))
    db.session.add(WechatLogin(scene=scene, owner=owner, destination=destination,
                               expires_at=current+timedelta(seconds=wx.QR_LIFETIME)))
    db.session.commit()
    return jsonify(status='pending', scene=scene, image=image, expires_in=wx.QR_LIFETIME)


@wechat.route('/callback', methods=['GET','POST'])
def callback():
    if not wx.callback_configured():
        abort(503)
    args = request.args
    if request.method == 'GET':
        echo = args.get('echostr', '')
        if not echo or len(echo) > 2048:
            abort(400)
        secure = 'msg_signature' in args
        if not wx.verified_signature(args, echo if secure else None):
            abort(403)
        try:
            return Response(wx.decrypt(echo) if secure else echo, mimetype='text/plain')
        except ValueError:
            abort(400)
    data = request.stream.read(65537)
    if len(data) > 65536:
        abort(413)
    try:
        encrypted = wx.xml_message(data).findtext('Encrypt')
        if not encrypted or not wx.verified_signature(args, encrypted):
            abort(403)
        message = wx.xml_message(wx.decrypt(encrypted))
    except ValueError:
        abort(400)
    if message.findtext('MsgType') == 'event' and wx.wechat_configured():
        event = message.findtext('Event', '').lower()
        key = message.findtext('EventKey', '')
        scene = key[8:] if event == 'subscribe' and key.startswith('qrscene_') else key if event == 'scan' else ''
        sender = message.findtext('FromUserName', '')
        if re.fullmatch('dy_[0-9a-f]{32}', scene) and 1 <= len(sender) <= 128:
            identity = hashlib.sha256((current_app.config['WECHAT_APP_ID']+'\0'+sender).encode()).hexdigest()
            db.session.execute(update(WechatLogin).where(
                WechatLogin.scene == scene, WechatLogin.consumed.is_(False),
                WechatLogin.expires_at > now(), WechatLogin.identity_key.is_(None)).values(identity_key=identity))
            db.session.commit()
    return Response('success', mimetype='text/plain')


def available(scene):
    return (WechatLogin.scene == scene, WechatLogin.owner == browser_key(),
            WechatLogin.consumed.is_(False), WechatLogin.expires_at > now())


def claim(flow):
    return db.session.execute(update(WechatLogin).where(*available(flow.scene),
        WechatLogin.identity_key == flow.identity_key).values(consumed=True),
        execution_options={'synchronize_session':False}).rowcount == 1


@wechat.post('/status')
def status():
    if g.learner:
        return jsonify(status='authenticated', next=login_destination(section_from_request()))
    flow = db.session.scalar(db.select(WechatLogin).where(*available(request.form.get('scene',''))))
    if not flow:
        return jsonify(status='expired'), 410
    if not flow.identity_key:
        return jsonify(status='pending')
    identity = db.session.get(WechatIdentity, flow.identity_key)
    if not identity:
        return jsonify(status='first_login', next=url_for('wechat.complete', scene=flow.scene))
    if not claim(flow):
        return jsonify(status='expired'), 410
    destination, user_id = flow.destination, identity.learner_id
    db.session.commit()
    sign_in_learner(user_id)
    return jsonify(status='authenticated', next=destination)


@wechat.route('/complete/<scene>', methods=['GET','POST'])
def complete(scene):
    if g.learner:
        return redirect(url_for('deyan.learn'))
    flow = db.session.scalar(db.select(WechatLogin).where(*available(scene), WechatLogin.identity_key.is_not(None)))
    if not flow:
        return render_template('deyan/wechat_complete.html', expired=True), 410
    mode = request.form.get('mode') if request.method == 'POST' else request.args.get('mode', 'create')
    if mode not in ('create', 'link'):
        abort(400)
    def page(error='', code=200):
        return render_template('deyan/wechat_complete.html', scene=scene, mode=mode, error=error), code
    if request.method == 'GET':
        return page()
    user = None
    if mode == 'link':
        if not allow_attempt('learning'):
            return page('尝试次数较多，请稍后再试。', 429)
        user = password_user(login_identifier(request.form.get('identifier','')), request.form.get('password',''))
        if not user:
            return page('账号或密码不正确。', 400)
    else:
        nickname = request.form.get('nickname','').strip()
        audience = request.form.get('audience')
        if not 1 <= len(nickname) <= 30 or audience not in AUDIENCES:
            return page('请填写 1–30 字的学习昵称，并选择学习身份。', 400)
    destination = flow.destination
    if not claim(flow):
        return render_template('deyan/wechat_complete.html', expired=True), 410
    identity = db.session.get(WechatIdentity, flow.identity_key)
    if identity:
        if user and identity.learner_id != user.id:
            db.session.rollback()
            return page('这个微信已关联其他学习账号。', 409)
        user_id = identity.learner_id
    else:
        user = user or new_learner(nickname, audience)
        user_id = user.id
        db.session.add(WechatIdentity(key=flow.identity_key, learner_id=user_id))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return page('微信关联状态已更新，请重新扫码并确认账号。', 409)
    sign_in_learner(user_id)
    return redirect(destination)
