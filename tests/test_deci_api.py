"""Exercise the published contract through the real application and database."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from uuid import uuid4

import pytest
from app import create_app
from deci import api as auth
from deci import store
from deci.api import SPEC, signer
from deci.catalog import CHAPTERS, WORDS
from deci.identity import Learner, Operator
from ext import db


@pytest.fixture
def app(tmp_path):
    app = create_app(dict(TESTING=True, SECRET_KEY='deci-test-secret-key'*3,
                          SQLALCHEMY_DATABASE_URI='sqlite:///'+str(tmp_path/'deci.db')))
    with app.app_context():
        db.create_all()
        db.session.add_all([Learner(nickname='A'),Learner(nickname='B'),
                            Operator(email='editor@example.com',password_hash='test')])
        db.session.commit()
    return app


class Client:
    def __init__(self, app, id=1, role='learner'):
        self.client = app.test_client()
        with app.app_context():
            self.token = signer().dumps(dict(id=id,role=role))

    def call(self, path, body=None, method=None, status=200, key=None):
        response = self.client.open('/deci/v1'+path,method=method or ('POST' if body is not None else 'GET'),
                                    json=body,headers={'Authorization':'Bearer '+self.token,
                                                       'Idempotency-Key':key or uuid4().hex})
        assert response.status_code==status, (path,response.status_code,response.json)
        return response.json

    def start(self, mode='spell', chapter='primary-1'):
        return self.call('/rounds',dict(source='chapter',mode=mode,chapter=chapter))


def finish(client, r, misses=0):
    path = '/rounds/'+r['id']
    glossary = {w['zh']:w['en'] for w in WORDS.values()}
    while r['status']=='active':
        body = dict(revision=r['revision'])
        if 'board' in r:
            cards = [c for c in r['board'] if not c['matched']]
            first = next(c for c in cards if c['side']=='zh')
            other = next(c for c in cards if c['side']=='en' and c['label']==glossary[first['label']])
            body['card_ids'] = [first['id'],other['id']]
        else:
            q = r['current']
            body['item_id'] = q['id']
            if q['kind']=='spell':
                body['text'] = 'incorrect' if r['done']<misses else glossary[q['gloss']]
            elif q['kind']=='flash':
                body['self_known'] = True
            elif q['kind']=='order':
                w = next(w for w in WORDS.values() if w['translation']==q['prompt'])
                body['ordered_ids'] = [next(c['id'] for c in q['chunks'] if c['label']==t) for t in w['chunks']]
            else:
                body['choice_id'] = q['choices'][0]['id']
        r = client.call(path+'/answers',body)['round']
    return r


def test_contract_and_authentication(app,monkeypatch):
    client = app.test_client()
    contract = client.get('/deci/v1/openapi.json').json
    assert contract == SPEC
    assert contract["paths"]["/me/support"]["get"]["operationId"] == "supportStatus"
    adapter = app.url_map.bind('localhost')
    for path,methods in contract['paths'].items():
        route = path
        for param in ['round_id','chapter','sense_id','id','plan_id','item_id','book_id','unit_id','slug']:
            route = route.replace('{'+param+'}','example')
        for method in methods:
            endpoint,_ = adapter.match('/deci/v1'+route,method=method.upper())
            assert endpoint.startswith('deci_api.')
    assert client.get('/deci/v1/rules/current').status_code==200
    rejected = client.get('/deci/v1/me')
    assert (rejected.status_code, rejected.json['code']) == (401, 'SESSION_EXPIRED')
    assert client.post('/deci/v1/sessions',json={'code':'test'}).status_code==503
    monkeypatch.setattr(auth,'exchange',lambda code:'x'*64)
    first = client.post('/deci/v1/sessions',json={'code':'test'}).json
    assert client.get('/deci/v1/me',headers={'Authorization':'Bearer '+first['access_token']}).json['balance']==0
    with client.session_transaction() as session:
        session.update(learner_id=1,csrf='token')
    headers = {'Idempotency-Key':'prefs-key'}
    prefs = dict(theme='pink',light='night',motion='quiet')
    path = '/deci/v1/me/preferences'
    rejected = client.put(path,json=prefs,headers=headers)
    assert (rejected.status_code, rejected.json['code']) == (403, 'CSRF_REQUIRED')
    headers['X-CSRF-Token']='token'
    assert client.put(path,json=prefs,headers=headers).json==prefs
    assert client.put(path,json=dict(prefs,theme='blue'),headers=headers).json['code']=='KEY_REUSED'
    assert client.get('/deci/v1/me').json['preferences']==dict(
        prefs, game_sound=True, background_music=True, encouragement=True, voice_style='auto', daily_goal=10)


def test_scoring_discovery_wallet_and_recovery(app,monkeypatch):
    clock = [1780000000]
    monkeypatch.setattr(store,'now',lambda:clock[0])
    a = Client(app)
    assert a.call('/map')['guest']
    a.call('/me/stage',{'stage':'primary'},'PUT')
    a.call('/rounds',dict(source='chapter',chapter='primary-2',mode='spell'),status=403)
    r = a.start()
    path = '/rounds/'+r['id']
    assert a.call('/rounds/active')==a.call(path)==r
    assert len(a.call(path+'/preview')['words'])==len(a.call('/chapters/primary-1/preview')['words'])==8
    assert Client(app,2).call(path,status=404)['code']=='NOT_FOUND'
    a.call('/me/stage',{'stage':'junior'},'PUT',status=409)
    r = a.call(path+'/prediction',dict(revision=0,choice_id=None))
    q = r['current']
    a.call(path+'/answers',dict(revision=0,item_id=q['id'],text='oops'),status=409)
    r = finish(a,r,2)
    assert len(r['clues'])==2
    # Independent sessions submit the final revision simultaneously.
    gate = Barrier(2)
    def settle(_):
        device = Client(app)
        gate.wait(timeout=5)
        return device.call(path+'/settle',{'revision':r['revision']})
    with ThreadPoolExecutor(2) as pool:
        first, again = list(pool.map(settle,range(2)))
    assert first==again
    assert (first['stars'],first['gain_xp'],first['coin_delta'],first['next_chapter'])==(2,60,17,'primary-2')
    assert a.call('/map')['chapters'][1]['unlocked']
    assert len(a.call('/words?filter=wrong')['items'])==2
    w = a.call('/words?filter=seen')['items'][0]
    a.call('/words/'+w['sense_id']+'/bookmark',dict(saved=True),'PUT')
    assert a.call('/words?filter=saved')['items'][0]['sense_id']==w['sense_id']
    assert a.call('/leaderboard/personal')['items'][0]['correct']==6
    a.call('/me/report',status=403)
    a.call('/me/trial',{})
    clock[0]+=1
    assert a.call('/me/report')['correct']==6
    m = CHAPTERS['primary-1']['mystery']
    choice = next(c['id'] for c in r['hypotheses'] if c['label']==m['hypotheses'][m['solution']])
    assert a.call(path+'/discovery',dict(choice_id=choice,evidence_ids=[]))['saved_note'] is False
    assert a.call(path+'/discovery',dict(choice_id=choice,evidence_ids=m['required_evidence']))['saved_note']
    assert 'transfer' not in a.call('/notebook')['items'][0]
    a.call('/notebook/primary-1/transfer',dict(choice_id='early'),status=409)
    assert a.call('/shop')['items'][0]['price']==15
    assert a.call('/shop/leaf/redeem',{})['balance_after']==5
    assert a.call('/shop/leaf/redeem',{})['debit']==0
    story = a.call('/shop/leaf/story')
    assert a.call('/shop/leaf/answer',dict(choice_id=story['choices'][0]['id']))['equipped']
    entries = a.call('/wallet')['entries']
    assert len(entries)==3
    assert [entry['amount'] for entry in entries if entry['reason'].startswith('checkin/')]==[3]
    today = a.call('/check-in/today')
    assert today['state']=='claimed'
    assert today['coin_reward']==3
    assert a.call('/check-in/claim',dict(day=today['day']),key='daily-key')['xp_after']==63
    assert a.call('/check-in/claim',dict(day=today['day']))['xp_after']==63
    clock[0]+=86400
    assert a.call('/check-in/claim',dict(day=today['day']),key='daily-key',status=409)['code']=='DAY_CHANGED'
    transfer = a.call('/notebook')['items'][0]['transfer']
    correct = m['transfer']['choices'][m['transfer']['correct']]
    option = next(c['id'] for c in transfer['choices'] if c['label']==correct)
    assert a.call('/notebook/primary-1/transfer',dict(choice_id=option))['done']


@pytest.mark.parametrize('mode',['clear','pair','listen','context','order','flash','article','gauntlet'])
def test_game_modes(app,mode):
    a = Client(app)
    r = a.start(mode)
    path = '/rounds/'+r['id']
    if mode=='pair':
        hint = a.call(path+'/hint',dict(revision=0))
        r = hint['round']
        assert len(hint['revealed_cards'])==2 and r['hint_left']==2
    if mode in ('listen','gauntlet'):
        q = r['current']
        audio = a.client.get(q['audio'],headers={'Authorization':'Bearer '+a.token})
        assert audio.status_code==200 and audio.data.startswith(b'RIFF')
    r = finish(a,r)
    reward = a.call(path+'/settle',dict(revision=r['revision']))
    assert reward['total']==8
    if mode=='flash':
        assert reward['stars']==reward['gain_xp']==reward['coin_delta']==0
    if mode=='pair':
        assert reward['independent']==7


def test_publish_freeze_and_clinic(app):
    a = Client(app)
    editor = Client(app,role='editor')
    publisher = Client(app,role='publisher')
    r = a.start()
    release = a.call('/rules/current')
    rule = deepcopy(release['chapters']['0-0'])
    rule.update(count=10,pool=[0,1])
    body = dict(rule=rule,expected_version=1)
    a.call('/admin/rules/0-0/publish',body,status=403)
    editor.call('/admin/rules/0-0/publish',body,status=403)
    publisher.call('/admin/rules/0-0/publish',body)
    publisher.call('/admin/rules/0-0/publish',body,status=409)
    assert a.call('/chapters/primary-1/preview')['draw_count']==10
    path = '/rounds/'+r['id']
    r = finish(a,r,3)
    reward = a.call(path+'/settle',dict(revision=r['revision']))
    assert reward['gain_xp']==50 and reward['rule_version']==1
    offer = a.call('/clinic/preview')['offer']
    assert len(offer['words'])==3
    path = '/clinic/'+offer['plan_id']
    assert a.call(path+'/redeem',{})['debit']==12
    assert a.call(path+'/redeem',{})['debit']==0
    items = a.call(path)['items']
    result = a.call(path+'/attempts',dict(answers=[dict(item_id=i['item_id'],input='incorrect') for i in items]))
    assert result['correct']==0 and result['total']==3
    r = a.start()
    assert r['total']==10
    a.call('/rounds/'+r['id']+'/abandon',dict(revision=0))
    assert a.call('/rounds/active') is None
    book = dict(expected_revision=0,stage='primary',volume='上册',edition='练习册',grade='三年级',
                units=[dict(id='unit',name='第一单元',words=[dict(en='rabbit',zh='兔子')])])
    draft = editor.call('/admin/books/book/draft',book,'PUT')
    publisher.call('/admin/books/book/publish',dict(expected_revision=draft['revision']))
    assert 'book' in [b['id'] for b in a.call('/books')['items']]
    a.call('/me/book',dict(book_id='book'),'PUT')
    r = a.call('/rounds',dict(source='book',mode='book',book_id='book',unit_id='unit',group=0))
    r = finish(a,r)
    assert a.call('/rounds/'+r['id']+'/settle',dict(revision=r['revision']))['gain_xp']==0


def test_expiry_and_due_review(app,monkeypatch):
    clock = [1780000000]
    monkeypatch.setattr(store,'now',lambda:clock[0])
    a = Client(app)
    r = a.start()
    path = '/rounds/'+r['id']
    q = r['current']
    a.call(path+'/answers',dict(revision=0,item_id=q['id'],text='incorrect'))
    clock[0] += 86400
    assert a.call(path)['status']=='expired'
    a.call(path+'/settle',dict(revision=1),status=410)
    for attempt in range(2):
        r = a.call('/rounds',dict(mode='review',source='wrong'))
        assert r['total']==1
        q = r['current']
        correct = next(w['zh'] for w in WORDS.values() if w['en']==q['prompt'])
        pick = next(c['id'] for c in q['choices'] if c['label']==correct)
        path = '/rounds/'+r['id']
        r = a.call(path+'/answers',dict(revision=0,item_id=q['id'],choice_id=pick))['round']
        reward = a.call(path+'/settle',dict(revision=r['revision']))
        assert reward['coin_delta']==reward['gain_xp']==reward['stars']==0
        if attempt==0:
            empty = a.call('/rounds',dict(mode='review',source='wrong'),status=422)
            assert empty['due_at']==clock[0]+86400
            clock[0]+=86400
    assert not a.call('/words?filter=wrong')['items']


def test_published_thresholds_and_repeat_differences(app):
    a = Client(app)
    publisher = Client(app,role='publisher')
    release = a.call('/rules/current')
    rule = dict(release['chapters']['0-0'], pool=[0,1], count=10, tiers=[
        dict(min=n,stars=stars,xp=xp,coins=coins) for n,stars,xp,coins in
        [(0,1,0,0),(4,1,25,4),(7,2,60,10),(10,3,90,15)]])
    publisher.call('/admin/rules/0-0/publish',dict(expected_version=1,rule=rule))
    for n,xp,coins in [(7,60,15),(7,0,0),(10,30,5),(4,0,0)]:
        r = finish(a,a.start(),10-n)
        reward = a.call('/rounds/'+r['id']+'/settle',dict(revision=r['revision']))
        assert (reward['independent'],reward['gain_xp'],reward['coin_delta'])==(n,xp,coins)


def test_explicit_web_binding_respects_session_and_existing_identity(app,monkeypatch):
    monkeypatch.setattr(auth,'exchange',lambda code:store.digest(code))
    c = app.test_client()
    with c.session_transaction() as session:
        session.update(learner_id=1,csrf='token')
    payload = dict(code='one',link_current=True)
    rejected = c.post('/deci/v1/sessions',json=payload)
    assert (rejected.status_code, rejected.json['code']) == (403, 'CSRF_REQUIRED')
    headers = {'X-CSRF-Token':'token'}
    linked = c.post('/deci/v1/sessions',json=payload,headers=headers)
    assert linked.status_code==200
    with app.app_context():
        assert signer().loads(linked.json['access_token'])['id']==1
    with c.session_transaction() as session:
        session['learner_id']=2
    rejected = c.post('/deci/v1/sessions',json=payload,headers=headers)
    assert (rejected.status_code, rejected.json['code']) == (409, 'IDENTITY_CONFLICT')


def test_existing_textbook_words_and_rounds(app):
    from vocab_fixture import BOOK, textbook_fixture
    a = Client(app)
    assert a.call('/words',status=503)['code']=='TEXTBOOK_SOURCE_UNAVAILABLE'
    assert a.call('/books')['items']==[]
    with app.app_context():
        textbook_fixture()
    rows = a.call('/words')['items']
    assert [w['en'] for w in rows]==['colour','a few']
    assert rows[0]['book_id']==BOOK and rows[0]['entry_id']=='fixture-entry-1'
    assert a.call('/words?filter=seen')['items']==[]
    assert a.call('/words?unit_id=missing')['items']==[]
    assert a.call('/words?q=颜色')['items']==[rows[0]]
    a.call('/words/'+rows[0]['sense_id']+'/bookmark',dict(saved=True),'PUT')
    assert a.call('/words')['items'][0]['saved']
    assert a.call('/words?filter=saved')['items'][0]['sense_id']==rows[0]['sense_id']
    assert a.call('/books')['items'][0]['id']==BOOK
    a.call('/me/stage',dict(stage='senior'),'PUT')
    unit = a.call('/books')['items'][0]['units'][0]
    assert unit['word_count']==2 and unit['groups']==1
    a.call('/me/book',dict(book_id=BOOK),'PUT')
    r = a.call('/rounds',dict(source='book',mode='book',book_id=BOOK,unit_id=unit['id'],group=0))
    assert {w['en'] for w in a.call('/rounds/'+r['id']+'/preview')['words']}=={'colour','a few'}
    q = r['current']
    answer = a.call('/rounds/'+r['id']+'/answers',dict(revision=0,item_id=q['id'],choice_id=q['choices'][0]['id']))
    assert answer['word']['sense_id'] in {w['sense_id'] for w in rows}
    assert a.call('/words?filter=seen')['items'][0]['sense_id']==answer['word']['sense_id']


def test_dictionary_modules_limit_scope_and_unlock_on_mastery(app, monkeypatch):
    from sqlalchemy import text
    from deci.dictionary import MODULES

    slug = 'WaiYanSheChuZhong_5'
    modules = [
        dict(id='module-1', title='Module 1', words=['w1', 'w3', 'w5', 'w7', 'w9']),
        dict(id='module-2', title='Module 2', words=['w2', 'w4', 'w6', 'w8', 'w10']),
    ]
    monkeypatch.setitem(MODULES, slug, modules)
    with app.app_context():
        db.session.execute(text('CREATE TABLE deci_vocab_book (book_slug TEXT, title_zh TEXT)'))
        db.session.execute(text("INSERT INTO deci_vocab_book VALUES (:slug, '九年级上册'), ('other', '另一本')"), {'slug': slug})
        db.session.execute(text('CREATE TABLE deci_vocab_word (word_id INTEGER PRIMARY KEY, book_slug TEXT, word_slug TEXT, headword TEXT, audio_oss_key TEXT)'))
        db.session.execute(text('CREATE TABLE deci_vocab_translation (translation_id INTEGER PRIMARY KEY, word_slug TEXT, gloss_zh TEXT)'))
        for i in range(1, 38):
            db.session.execute(text('INSERT INTO deci_vocab_word (word_id,book_slug,word_slug,headword) VALUES (:i,:book,:w,:w)'),
                               dict(i=i, book='other' if i == 37 else slug, w=f'w{i}'))
            db.session.execute(text('INSERT INTO deci_vocab_translation VALUES (:i,:w,:w)'), dict(i=i,w=f'w{i}'))
        db.session.commit()
    client = Client(app)
    client.call('/me/book', dict(book_id=None, dictionary_slug=slug), method='PUT')
    path = f'/dictionary/books/{slug}/modules'
    roster = client.call(path)
    assert roster['total'] == 36
    assert [(n['kind'], n['total'], n['unlocked']) for n in roster['modules']] == [
        ('module',5,True), ('module',5,False), ('group',24,False), ('group',2,False)]
    payload = dict(source='dictionary', dictionary_slug=slug, mode='flash', module_id='module-2')
    assert client.call('/rounds', payload, status=403)['code'] == 'CHAPTER_LOCKED'
    assert client.call('/rounds', dict(payload,dictionary_slug='other'), status=403)['code'] == 'BOOK_REQUIRED'
    r = client.call('/rounds', dict(payload,module_id='module-1'))
    url = '/rounds/' + r['id']
    assert {w['en'] for w in client.call(url+'/preview')['words']} == set(modules[0]['words'])
    for count in range(5):
        r = client.call(url+'/answers', dict(revision=r['revision'],item_id=r['current']['id'],
                                              self_known=count < 4))['round']
        node = client.call(path)['modules'][1]
        assert node['unlocked'] == (count >= 3)
    client.call(url+'/settle', dict(revision=r['revision']))
    for mode in ('clear','pair','spell','flash'):
        r = client.call('/rounds',dict(payload,mode=mode))
        url = '/rounds/' + r['id']
        assert {w['en'] for w in client.call(url+'/preview')['words']} == set(modules[1]['words'])
        client.call(url+'/abandon', dict(revision=r['revision']))
    assert Client(app, id=2).call(path)['mastered'] == 0
