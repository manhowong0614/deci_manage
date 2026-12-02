"""Official-account QR tickets and verification of WeChat's encrypted event envelopes."""
import base64
import hashlib
import hmac
import json
import re
import struct
import time
from http.client import HTTPException, HTTPSConnection
from threading import Lock
from urllib.parse import urlencode
from xml.etree import ElementTree

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from flask import current_app

QR_LIFETIME = 300
token_lock = Lock()


class WechatUnavailable(Exception):
    pass


def callback_configured():
    config = current_app.config
    return bool((config.get('WECHAT_ENABLED') or config.get('WECHAT_CALLBACK_ENABLED')) and
                config.get('WECHAT_APP_ID') and config.get('WECHAT_TOKEN') and
                re.fullmatch(r'[A-Za-z0-9+/]{43}', config.get('WECHAT_ENCODING_AES_KEY', '')))


def wechat_configured():
    config = current_app.config
    return bool(config.get('WECHAT_ENABLED') and config.get('WECHAT_APP_SECRET') and callback_configured())


def api_post(path, payload):
    connection = HTTPSConnection('api.weixin.qq.com', timeout=5)
    try:
        connection.request('POST', path, json.dumps(payload).encode(), {'Content-Type':'application/json'})
        response = connection.getresponse()
        if response.status != 200:
            raise WechatUnavailable()
        result = json.loads(response.read(65536))
        if not isinstance(result, dict):
            raise WechatUnavailable()
        return result
    except (OSError, HTTPException, ValueError) as error:
        raise WechatUnavailable() from error
    finally:
        connection.close()


def access_token(rejected=None):
    app = current_app._get_current_object()
    with token_lock:
        token, expiry = app.extensions.get('wechat_access_token', ('', 0))
        if token and token != rejected and time.monotonic() < expiry:
            return token
        result = api_post('/cgi-bin/stable_token', {
            'grant_type':'client_credential', 'appid':app.config['WECHAT_APP_ID'],
            'secret':app.config['WECHAT_APP_SECRET'], 'force_refresh': bool(rejected and token == rejected)})
        token = result.get('access_token')
        lifetime = result.get('expires_in')
        if not isinstance(token, str) or not token or not isinstance(lifetime, int) or lifetime <= 0:
            raise WechatUnavailable()
        app.extensions['wechat_access_token'] = (token, time.monotonic()+max(1, lifetime-120))
        return token


def qr_ticket(scene):
    payload = {'expire_seconds':QR_LIFETIME, 'action_name':'QR_STR_SCENE',
               'action_info':{'scene':{'scene_str':scene}}}
    token = access_token()
    def issue(value):
        return api_post('/cgi-bin/qrcode/create?'+urlencode({'access_token':value}), payload)
    result = issue(token)
    if result.get('errcode') in (40014, 42001):
        result = issue(access_token(rejected=token))
    ticket = result.get('ticket')
    if not isinstance(ticket, str) or not ticket:
        raise WechatUnavailable()
    return 'https://mp.weixin.qq.com/cgi-bin/showqrcode?'+urlencode({'ticket':ticket})


def verified_signature(args, encrypted=None):
    stamp, nonce = args.get('timestamp',''), args.get('nonce','')
    if not re.fullmatch('[0-9]{1,12}', stamp) or abs(time.time()-int(stamp)) > 300 or not 1 <= len(nonce) <= 128:
        return False
    pieces = [current_app.config['WECHAT_TOKEN'], stamp, nonce]
    if encrypted is not None:
        pieces.append(encrypted)
    signature = args.get('msg_signature' if encrypted is not None else 'signature', '')
    if not re.fullmatch('[0-9a-f]{40}', signature):
        return False
    digest = hashlib.sha1(''.join(sorted(pieces)).encode()).hexdigest()
    return hmac.compare_digest(digest, signature)


def decrypt(encrypted):
    key = base64.b64decode(current_app.config['WECHAT_ENCODING_AES_KEY']+'=', validate=True)
    ciphertext = base64.b64decode(encrypted, validate=True)
    decryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).decryptor()
    padded = decryptor.update(ciphertext)+decryptor.finalize()
    unpadder = padding.PKCS7(256).unpadder()
    message = unpadder.update(padded)+unpadder.finalize()
    if len(message) < 20:
        raise ValueError('Incomplete envelope')
    end = 20+struct.unpack('!I', message[16:20])[0]
    if not hmac.compare_digest(message[end:], current_app.config['WECHAT_APP_ID'].encode()):
        raise ValueError('Different recipient')
    return message[20:end]


def xml_message(data):
    text = data.decode('utf-8')
    if '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper():
        raise ValueError('Invalid document')
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as error:
        raise ValueError('Invalid message') from error
    if root.tag != 'xml':
        raise ValueError('Invalid envelope')
    return root
