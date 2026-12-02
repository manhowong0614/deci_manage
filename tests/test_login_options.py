import base64
import hashlib
import struct
import time
from datetime import timedelta
from xml.etree.ElementTree import Element, SubElement, tostring

import pytest
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app import create_app
from deyan import wechat_api as wx
from deyan.models import Learner, WechatIdentity, WechatLogin, Workspace, utcnow
from ext import db


@pytest.fixture
def app():
    app = create_app(dict(TESTING=True, SECRET_KEY='auth-test-'*4, SQLALCHEMY_DATABASE_URI='sqlite://',
                          SESSION_COOKIE_SECURE=False, WECHAT_ENABLED=False, WECHAT_CALLBACK_ENABLED=False))
    with app.app_context():
        db.create_all()
    return app


def post(client, path, **fields):
    with client.session_transaction() as state:
        csrf = state['csrf']
    return client.post(path, data=dict(csrf_token=csrf, **fields))


def guest(app):
    client = app.test_client()
    client.get('/login')
    return client


def enable(app, monkeypatch):
    key = bytes(range(32))
    app.config.update(WECHAT_ENABLED=True, WECHAT_APP_ID='test-app', WECHAT_TOKEN='test-token',
                      WECHAT_APP_SECRET='test-only', WECHAT_ENCODING_AES_KEY=base64.b64encode(key).decode()[:-1])
    monkeypatch.setattr(wx, 'qr_ticket', lambda scene: 'https://mp.weixin.qq.com/cgi-bin/showqrcode?ticket=test')
    return key


def encrypted(data, key):
    plain = b'0123456789abcdef'+struct.pack('!I',len(data))+data+b'test-app'
    pad = padding.PKCS7(256).padder()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).encryptor()
    return base64.b64encode(encryptor.update(pad.update(plain)+pad.finalize())+encryptor.finalize()).decode()


def signed_args(cipher=None):
    stamp, nonce = str(int(time.time())), 'testnonce'
    values = ['test-token',stamp,nonce] + ([cipher] if cipher else [])
    field = 'msg_signature' if cipher else 'signature'
    return {'timestamp':stamp, 'nonce':nonce, field:hashlib.sha1(''.join(sorted(values)).encode()).hexdigest()}


def event(sender, key, scene, event_type='SCAN'):
    message = Element('xml')
    for name, value in [('MsgType','event'), ('Event',event_type), ('FromUserName',sender),
                        ('EventKey',('qrscene_' if event_type=='subscribe' else '')+scene)]:
        SubElement(message, name).text = value
    cipher = encrypted(tostring(message), key)
    outer = Element('xml')
    SubElement(outer,'Encrypt').text = cipher
    return dict(query_string=dict(signed_args(cipher), encrypt_type='aes'),
                data=tostring(outer),content_type='application/xml')


def test_callback_can_be_verified_before_login_is_enabled(app):
    client = app.test_client()
    endpoint = '/auth/wechat/callback'
    key = bytes(range(32))
    app.config.update(WECHAT_APP_ID='test-app', WECHAT_TOKEN='test-token', WECHAT_APP_SECRET='',
                      WECHAT_ENCODING_AES_KEY=base64.b64encode(key).decode()[:-1])
    plain = dict(signed_args(), echostr='verify-025')
    assert client.get(endpoint, query_string=plain).status_code == 503
    app.config['WECHAT_CALLBACK_ENABLED'] = True
    assert client.get(endpoint, query_string=plain).data == b'verify-025'
    cipher = encrypted(b'verify-025', key)
    response = client.get(endpoint, query_string=dict(signed_args(cipher), echostr=cipher))
    assert response.status_code == 200 and response.mimetype == 'text/plain' and response.data == b'verify-025'
    assert client.get(endpoint, query_string=dict(plain,signature='')).status_code == 403
    assert client.post(endpoint, **event('test-user',key,'dy_'+'1'*32)).data == b'success'
    assert post(guest(app),'/auth/wechat/start').status_code == 503


def test_password_identifiers_share_one_workspace(app):
    client = guest(app)
    assert post(client,'/auth/wechat/start').status_code == 503
    account = dict(identifier='138 0010 3800', password='my-school-password', nickname='家长', audience='parent')
    assert post(client,'/register',**account).status_code == 302
    assert post(client,'/learn/profile/sign-in',identifier='Home@sample.test',password='incorrect-test').status_code == 400
    assert post(client,'/learn/profile/sign-in',identifier='Home@sample.test',password=account['password']).status_code == 302
    for identifier in ['008613800103800','+86 138-0010-3800','HOME@sample.test']:
        client = guest(app)
        response = post(client,'/login?section=subjects/junior',identifier=identifier,password=account['password'])
        assert response.location == '/learn/#/subjects/junior'
        assert '家长' in client.get('/learn/profile').get_data(as_text=True)
    other = guest(app)
    assert post(other,'/register',**dict(account,identifier='+8613800103800')).status_code == 400
    with app.app_context():
        assert db.session.query(Workspace).count() == 1
        user = db.session.scalar(db.select(Learner))
        assert user.phone == '+8613800103800' and user.email == 'home@sample.test'


def test_wechat_first_login_follow_then_returning_scan(app, monkeypatch):
    key = enable(app, monkeypatch)
    browser, other = guest(app), guest(app)
    scene = post(browser,'/auth/wechat/start?section=subjects/gaokao').json['scene']
    assert post(browser,'/auth/wechat/status',scene=scene).json['status']=='pending'
    assert post(other,'/auth/wechat/status',scene=scene).status_code==410
    callback = app.test_client()
    signed = event('wx-test-student',key,scene,'subscribe')
    assert callback.post('/auth/wechat/callback',**signed).data==b'success'
    assert callback.post('/auth/wechat/callback',**signed).status_code==200
    first = post(browser,'/auth/wechat/status',scene=scene).json
    assert first['status']=='first_login' and other.get(first['next']).status_code==410
    completed = post(browser,first['next'],mode='create',nickname='读书人',audience='teacher')
    assert completed.location == '/learn/#/subjects/gaokao'
    assert post(browser,'/learn/profile/sign-in',identifier='reader@sample.test',password='reading-password').status_code == 302
    returning = guest(app)
    scene = post(returning,'/auth/wechat/start').json['scene']
    signed = event('wx-test-student',key,scene)
    assert callback.post('/auth/wechat/callback',**signed).status_code==200
    assert post(returning,'/auth/wechat/status',scene=scene).json['status']=='authenticated'
    assert '老师' in returning.get('/learn/profile').get_data(as_text=True)
    with app.app_context():
        assert db.session.query(Learner).count()==1 and db.session.query(WechatIdentity).count()==1


def test_wechat_link_password_and_expiry(app, monkeypatch):
    key = enable(app, monkeypatch)
    owner, browser, sender = guest(app), guest(app), app.test_client()
    assert post(owner,'/register',identifier='learner@sample.test',password='learner-password',nickname='小林').status_code==302
    scene = post(browser,'/auth/wechat/start').json['scene']
    assert sender.post('/auth/wechat/callback',data=b'<xml/>').status_code==403
    assert post(browser,'/auth/wechat/status',scene=scene).json['status']=='pending'
    sender.post('/auth/wechat/callback',**event('wx-test-reader',key,scene))
    destination = post(browser,'/auth/wechat/status',scene=scene).json['next']
    assert post(browser,destination,mode='link',identifier='learner@sample.test',password='wrong-password').status_code==400
    assert post(browser,destination,mode='link',identifier='learner@sample.test',password='learner-password').status_code==302
    assert '小林' in browser.get('/learn/profile').get_data(as_text=True)
    other = guest(app)
    old = post(other,'/auth/wechat/start').json['scene']
    latest = post(other,'/auth/wechat/start').json['scene']
    assert post(other,'/auth/wechat/status',scene=old).status_code==410
    with app.app_context():
        db.session.get(WechatLogin,latest).expires_at = utcnow()-timedelta(seconds=1)
        db.session.commit()
    assert post(other,'/auth/wechat/status',scene=latest).status_code==410


def test_ticket_uses_official_temporary_scene_and_cached_stable_token(app, monkeypatch):
    calls=[]
    def local_api(path, payload):
        calls.append((path,payload))
        if path.endswith('stable_token'):
            return dict(access_token='test-token',expires_in=7200)
        return dict(ticket='ab+/=')
    monkeypatch.setattr(wx,'api_post',local_api)
    with app.app_context():
        for scene in ['dy_test1','dy_test2']:
            assert wx.qr_ticket(scene).endswith('ticket=ab%2B%2F%3D')
    assert len(calls)==3 and calls[1][1]['action_name']=='QR_STR_SCENE'
    assert calls[2][1]['action_info']['scene']['scene_str']=='dy_test2'
