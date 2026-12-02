import re
import pytest
from werkzeug.security import check_password_hash
from app import create_app
from ext import db
from deyan.models import Learner, Workspace


@pytest.fixture
def app():
    application = create_app({'TESTING': True, 'SECRET_KEY': 'test-only-key-' * 4,
                              'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SESSION_COOKIE_SECURE': False})
    with application.app_context():
        db.create_all()
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


def csrf(client, path='/login'):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)


def register(client, email='student@example.com', name='学习者'):
    token = csrf(client, '/register')
    response = client.post('/register', data={'csrf_token': token, 'email': email, 'nickname': name,
                                             'password': 'Learning-is-fun-123'})
    assert response.status_code == 302
    return csrf(client, '/study')


def test_pages_and_retired_routes(app):
    client = app.test_client()
    page = client.get('/')
    assert page.status_code == 200
    assert '<span>得</span>一分知' in page.get_data(as_text=True)
    entry = client.get('/learn/').get_data(as_text=True)
    assert 'id="deyan-landing"' in entry and 'class="library-head"' not in entry
    assert all(marker in entry for marker in ('id="courses"', 'id="entry-method"', 'href="#entry-method"'))
    assert 'id="resources"' not in entry and 'club-nav-links' not in entry
    for stage in ('junior', 'senior'):
        assert f'href="/login?section=courses/{stage}/specials"' in entry
    assert 'study-radar-tutor.webp' in entry and 'data-deyan-logo="page-spine"' in entry
    assert 'landing-entry-strip' not in entry and '初高中英语 · 练专项' not in entry
    overview = client.get('/courses/senior?mode=papers').get_data(as_text=True)
    assert 'data-chosen-practice href="/login?section=courses/senior/papers"' in overview
    login = client.get('/login')
    assert login.status_code == 200 and b'auth-tutor-reading.webp' in login.data and b'data-deyan-logo="page-spine"' in login.data
    assert b'study-radar-tutor.webp' not in login.data
    assert client.get('/study').status_code == 302
    assert client.get('/api/workspace').status_code == 401
    for path in ['/manage/login', '/api/v1/canteen', '/api/v1/enterprise', '/api/v1/quiz', '/h5']:
        assert client.get(path).status_code == 404
    assert client.get('/health/ready').json['database'] == 'deyan'


def test_auth_panel_keeps_destination_and_excludes_shared_layout(app, monkeypatch):
    monkeypatch.setattr('deyan.routes.wechat_configured', lambda: True)
    client = app.test_client()
    header = {'X-Deyan-Auth-Panel': '1'}
    path = '/login?method=wechat&section=courses/senior/papers'
    assert 'auth-portrait' in client.get(path).get_data(as_text=True)
    panel = client.get(path, headers=header).json
    assert panel['lang'] == 'zh-CN'
    assert 'id="wechat-login"' in panel['html'] and '微信扫码登录' in panel['html']
    assert 'auth-portrait' not in panel['html'] and 'auth-layout' not in panel['html']
    form = client.get('/register?section=courses/senior/papers', headers=header).json
    assert 'action="/register?section=courses/senior/papers"' in form['html']
    assert '创建学习账号' in form['html'] and 'name="csrf_token"' in form['html']


def test_workspace_is_default_and_deep_links_survive_login(app):
    client = app.test_client()
    register(client)
    public_home = client.get('/').get_data(as_text=True)
    for stage in ('junior', 'senior'):
        assert f'href="/learn/banks/specials?stage={stage}"' in public_home
    assert client.get('/login').location == '/learn/'
    entry = client.get('/learn/').get_data(as_text=True)
    assert '<h1>得 · 成长</h1>' in entry and 'name="stage"' in entry
    assert client.post('/logout', headers={'X-CSRF-Token': csrf(client,'/study')}).status_code == 200
    section = 'gaokao/special/grammar'
    fields = dict(csrf_token=csrf(client), email='student@example.com', password='Learning-is-fun-123')
    target = client.post('/login', query_string={'section': section}, data=fields)
    assert target.location == '/learn/#/'+section
    assert client.get('/login?section=//example.test').location == '/learn/'


def test_public_locale_is_persistent_and_returns_only_to_local_pages(app):
    client = app.test_client()
    token = csrf(client, '/')
    zh = client.get('/').get_data(as_text=True)
    assert '注册/登录' in zh and 'wechat-support.jpg' in zh and 'deyan-public-footer' in zh
    assert 'aria-label="专属客服"' in zh and '>微信客服 · 小D</h2>' in zh
    assert all(label not in zh for label in ('资源中心','Deyan0614121','站点运行正常','data-public-site-status'))
    assert client.post('/language', data={'language':'en'}).status_code == 400
    assert client.post('/language', data={'csrf_token':token,'language':'fr'}).status_code == 400
    changed = client.post('/language',data={'csrf_token':token,'language':'en','next':'/courses/senior?mode=papers'})
    assert changed.status_code == 303 and changed.location == '/courses/senior?mode=papers'
    assert 'HttpOnly' in changed.headers['Set-Cookie'] and 'SameSite=Lax' in changed.headers['Set-Cookie']
    english = client.get('/').get_data(as_text=True)
    assert '<html lang="en"' in english and 'See how it works' in english and 'Sign up / Log in' in english
    assert 'aria-label="Dedicated support"' in english and '>WeChat support · Xiao D</h2>' in english
    assert 'Site online' not in english
    assert 'Log in with a password' in client.get('/login?method=password').get_data(as_text=True)
    assert 'How would you like to practice?' in client.get(changed.location).get_data(as_text=True)
    assert 'Who is Deyan for?' in client.get('/help').get_data(as_text=True)
    for next_url in ('https://example.test/', '//example.test/', '/\\example.test/', '/admin/'):
        assert client.post('/language',data={'csrf_token':token,'language':'zh-CN','next':next_url}).location=='/'
    assert '<html lang="zh-CN"' in client.get('/').get_data(as_text=True)


def test_password_and_login(app):
    client = app.test_client()
    token = register(client)
    with app.app_context():
        user = db.session.scalar(db.select(Learner))
        assert user.password_hash != 'Learning-is-fun-123'
        assert check_password_hash(user.password_hash, 'Learning-is-fun-123')
    assert client.post('/logout', headers={'X-CSRF-Token': token}).status_code == 200
    token = csrf(client)
    assert client.post('/login', data={'csrf_token': token, 'email': 'student@example.com', 'password': 'wrong-password'}).status_code == 400
    assert client.post('/login', data={'csrf_token': token, 'email': 'STUDENT@example.com', 'password': 'Learning-is-fun-123'}).status_code == 302


def test_persistence_conflict_and_account_isolation(app):
    alice, bob = app.test_client(), app.test_client()
    token = register(alice)
    register(bob, 'bob@example.com')
    state = {'notes': [{'id': 'one', 'title': 'Reading evidence'}], 'drafts': {'cet4': {'answers': {'1': 'B'}}}}
    result = alice.put('/api/workspace', json={'state': state, 'version': 0}, headers={'X-CSRF-Token': token})
    assert result.json == {'version': 1}
    replay = alice.put('/api/workspace', json={'state': state, 'version': 0}, headers={'X-CSRF-Token': token})
    assert replay.json == {'version': 1}
    assert alice.get('/api/workspace').json['state'] == state
    assert bob.get('/api/workspace').json == {'state': {}, 'version': 0}
    assert alice.put('/api/workspace', json={'state': {}, 'version': 0}, headers={'X-CSRF-Token': token}).status_code == 409
    assert alice.get('/api/workspace').json['state'] == state
    with app.app_context():
        assert db.session.scalar(db.select(Workspace).where(Workspace.version == 1)).payload == state


def test_csrf_validation_and_logout(app):
    client = app.test_client()
    token = register(client)
    assert client.put('/api/workspace', json={'state': {}, 'version': 0}).status_code == 400
    assert client.post('/logout').status_code == 400
    for data in [[], {'state': [], 'version': 0}, {'state': {'notes': {}}, 'version': 0},
                 {'state': {'__proto__': {}}, 'version': 0}, {'state': {}, 'version': True}]:
        assert client.put('/api/workspace', json=data, headers={'X-CSRF-Token': token}).status_code == 400
    assert client.post('/logout', headers={'X-CSRF-Token': token}).status_code == 200
    assert client.get('/api/workspace').status_code == 401


def test_template_escaping_and_duplicate_account(app):
    first, second = app.test_client(), app.test_client()
    register(first, name='<script>alert(1)</script>')
    page = first.get('/study').get_data(as_text=True)
    assert '<script>alert(1)</script>' not in page
    token = csrf(second, '/register')
    assert second.post('/register', data={'csrf_token': token, 'email': 'student@example.com', 'nickname': 'Second',
                                          'password': 'Learning-is-fun-123'}).status_code == 400


@pytest.mark.parametrize('database', ['hdjustice', 'hd_justice_manage', 'huidong_justice', 'other'])
def test_refuse_other_mysql_database(database):
    with pytest.raises(RuntimeError, match='deyan'):
        create_app({'SECRET_KEY': 'test-'*10, 'SQLALCHEMY_DATABASE_URI': f'mysql+pymysql://user:pass@localhost/{database}'})


def test_no_extra_database_bind():
    with pytest.raises(RuntimeError, match='绑定'):
        create_app({'SECRET_KEY': 'test-'*10, 'SQLALCHEMY_DATABASE_URI': 'sqlite://',
                    'SQLALCHEMY_BINDS': {'legacy': 'sqlite://'}})


def test_reject_placeholder_secret():
    with pytest.raises(RuntimeError, match='DEYAN_SECRET_KEY'):
        create_app({'SECRET_KEY': 'replace-with-a-long-random-secret-placeholder', 'SQLALCHEMY_DATABASE_URI': 'sqlite://'})
