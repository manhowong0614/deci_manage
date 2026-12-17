"""Cross-feature regression tests against the real MySQL textbook catalog."""
import importlib
import json
import os
import subprocess
from threading import Thread
from uuid import uuid4

from flask import g
from werkzeug.serving import make_server

from deci import course_route as route, desk_pk, lottery, orchard, store as s
from deci.api import signer
from deci.identity import new_learner
from ext import db
from test_course_route import Device, ROOT, mysql_route_device  # noqa: F401

PK = '/deci/v1/desk-pk'


def login_on_test_wechat(host, patch, code, referral=None):
    api = importlib.import_module('deci.api')
    patch.setattr(api, 'exchange', lambda code: s.digest(('journey-fixture', code)))
    patch.setattr(api, 'new_learner', lambda name: new_learner(name, id=-(int(uuid4().hex[:7],16)+1)))
    body = dict(code=code, device_id='test'+uuid4().hex, agreement='deci-1')
    if referral:
        body['referral_code'] = referral
    value = host.app.test_client().post('/deci/v1/sessions', json=body)
    assert value.status_code == 200, value.json
    with host.app.app_context():
        return Device(host.app, signer().loads(value.json['access_token'])['id'], host.book)


def grant_passed_lessons(device, *lessons):
    with device.app.app_context():
        g.owner = device.owner
        progress = route.state(device.book)
        progress['passed'].update({lesson:dict(at=s.now(), coin=0, xp=0) for lesson in lessons})
        s.put(route.RECORD, device.book, progress)
        db.session.commit()


def finish_mission(p, run):
    path = p.api+'/mission/rounds/'+run['id']+'/actions'
    while run['status']=='active':
        with p.app.app_context():
            g.owner=p.owner
            saved=route.state(p.book)['mission']['run']
            q=next(q for q in saved['items'] if not q['done'])
        if not run['item']['deadline']:
            run=p.call(path,dict(action='ready',revision=run['revision']))['round']
        kind=q['face']['kind']
        expected=q['answer']
        if kind=='pair':
            answer={'parts':next(pair for pair in expected if pair[0] not in q['cleared'])}
        elif kind=='order':
            label=expected[len(q['accepted'])]
            answer={'selection':next(c['id'] for c in q['face']['chips'] if c['label']==label and c['id'] not in q['accepted'])}
        else:
            answer={{'typed':'text','choice':'selection','mark':'parts'}[kind]:expected}
        run=p.call(path,dict(action='answer',revision=run['revision'],**answer))['round']
    return run


def run_journey(host, monkeypatch):
    invite=host.call('/deci/v1/referrals/share',{})['code']
    account=uuid4().hex
    friend=login_on_test_wechat(host,monkeypatch,account,invite)
    outsider=login_on_test_wechat(host,monkeypatch,uuid4().hex)
    assert login_on_test_wechat(host,monkeypatch,account,invite).owner==friend.owner
    assert host.call('/deci/v1/referrals')['count']==1
    assert host.call('/deci/v1/wallet')['balance']==20
    assert friend.call('/deci/v1/wallet')['balance']==10
    assert outsider.call('/deci/v1/wallet')['balance']==0

    today=host.call('/deci/v1/lottery')['day']
    monkeypatch.setattr(lottery,'randbelow',lambda _:7500)
    winner=host.call('/deci/v1/lottery/draw',{'day':today})
    assert winner['receipt']['prize_id']=='trial-1' and winner['trial_count']==1
    assert host.call('/deci/v1/lottery/draw',{'day':today})['receipt']==winner['receipt']
    monkeypatch.setattr(lottery,'randbelow',lambda _:9900)
    assert friend.call('/deci/v1/lottery/draw',{'day':today})['receipt']['prize_id']=='spell-hint-1'

    lesson=host.call()['next']['id']
    shelf='/deci/v1/course-route-books?progress=1'
    start=host.call(shelf)
    assert start['selected']==host.book and start['progress']=={'label':'Unit 1','done':0,'total':4,'started':False}
    mission=host.api+'/mission'
    trial=host.call(mission+'/rounds',dict(lesson_id=lesson,game='maze',mode='trial'))['run']
    assert host.call('/deci/v1/lottery')['trial_count']==1
    assert finish_mission(host,trial)['status']=='passed'
    assert host.call('/deci/v1/lottery')['trial_count']==0
    assert host.call()['done']==0
    assert host.call(mission+'/rounds',dict(lesson_id=lesson,game='maze',mode='trial'),status=409)['code']=='WELFARE_NO_TRIAL'

    chosen=friend.call(mission+'/rounds',dict(lesson_id=lesson,game='word-vault',mode='practice'))['run']
    assert chosen['mode']=='formal' and not chosen['charged'] and friend.call()['done']==0
    with friend.app.app_context():
        g.owner=friend.owner
        from deci.welfare import grant_trial
        grant_trial()
        db.session.commit()
    trial=friend.call(mission+'/rounds',dict(lesson_id=lesson,game='word-vault',mode='trial',replace=True))['run']
    action_path=mission+'/rounds/'+trial['id']+'/actions'
    trial=friend.call(action_path,dict(action='ready',revision=trial['revision']))['round']
    assert trial['item']['hint_stock']==1
    hinted=friend.call(action_path,dict(action='hint',revision=trial['revision']))['round']
    assert hinted['last']['note'] and not hinted['item'].get('hint_stock') and hinted['done']==0

    picks=host.call(mission)['groups']
    seed_count=next(row['seeds'] for row in host.call('/deci/v1/garden/orchard')['goods'] if row['id']=='apple')
    assert any(game['id']=='match' and game['advances'] for group in picks for game in group['games'])
    run=finish_mission(host,host.call(mission+'/rounds',dict(lesson_id=lesson,game='match'))['run'])
    assert run['status']=='passed'
    assert host.call()['done']==1 and run['result']['lesson_passed']
    assert host.call(shelf)['progress']=={'label':'Unit 1','done':1,'total':4,'started':True}
    stamp=[s.now()*1000]
    monkeypatch.setattr(desk_pk,'now_ms',lambda:stamp[0])
    room=host.call(PK,dict(book=host.book,lesson_id=lesson,game='maze'))
    url=PK+'/'+room['duel']['id']
    assert room['round']['item'] is None and room['duel']['duration_minutes']==30
    assert room['duel']['scope_label']=='Unit 1 · 已学范围'
    assert room['round']['status']=='waiting'
    assert room['round']['expires_at_ms']==room['duel']['expires_at']*1000
    locked=host.call()['units'][0]['lessons'][2]['id']
    assert host.call(mission+'?context=pk&lesson_id='+locked,status=409)['code']=='CHAPTER_LOCKED'
    assert outsider.call(url,status=404)['code']=='NOT_FOUND'
    entry=friend.call(url+'?view=entry')
    assert set(entry)=={'invitation'} and entry['invitation']==friend.call(url+'/invitation')
    assert not {'owner','items','round','seats','my_points','friend_points'} & entry['invitation'].keys()
    assert friend.call(url+'/join',{},status=409)['code']=='PK_NO_SHARED_LESSONS'
    grant_passed_lessons(friend, lesson)
    joined=friend.call(url+'/join',{})['duel']
    assert friend.call(url+'?view=entry')['duel']['joined']
    assert outsider.call(url+'?view=entry')=={'full':True}
    assert outsider.call(url,status=404)['code']=='NOT_FOUND'
    assert joined['scope_label']=='Unit 1 · 已学范围 · 第 1 课'
    assert outsider.call(url+'/join',{},status=409)['code']=='DUEL_FULL'
    with host.app.app_context():
        packet=s.get('desk_pk_game',room['duel']['id'],owner=desk_pk.OWNER)['items']
    order=[]
    for learner, elapsed in ((host,650),(friend,1100)):
        run=learner.call(url)['round']
        ids=[]
        for question in packet:
            assert run['item'] is None
            run=learner.call(url+'/actions',dict(action='ready',revision=run['revision']))['round']
            ids.append((run['item']['id'],run['item']['chips']))
            assert 'answer' not in run['item']
            stamp[0]+=elapsed
            run=learner.call(url+'/actions',dict(action='answer',revision=run['revision'],selection=question['answer']))['round']
        order.append(ids)
        assert run['status']=='passed'
    assert order[0]==order[1]
    done=host.call(url)['duel']
    assert done['winner']=='me' and done['my_points']==done['friend_points']
    assert (done['my_ms'],done['friend_ms'])==(650*len(packet),1100*len(packet))
    assert friend.call(PK)['items'][0]['winner']=='friend'
    assert host.call()['done']==1 and friend.call()['done']==1

    assert host.call('/deci/v1/check-in/today')['state']=='ready'
    receipt=host.call('/deci/v1/check-in/claim',{'day':today})
    assert receipt['coins_awarded']==3
    assert host.call('/deci/v1/check-in/claim',{'day':today})==receipt
    assert host.call('/deci/v1/wallet')['balance']==28
    assert next(row['seeds'] for row in host.call('/deci/v1/garden/orchard')['goods'] if row['id']=='apple')>seed_count
    assert host.call('/deci/v1/spaced-review')['total'] > 0
    review=host.api+'/review'
    plan=host.call(review+'?lesson_id='+lesson)
    assert plan['passed']==1 and plan['groups']['unseen']['count']>0
    scoped=host.call(review+'/rounds',dict(mode='unseen',lesson_id=lesson))
    new_lesson=host.call()['next']['id']
    assert host.call(review+'?lesson_id='+new_lesson)['passed']==0
    assert host.call(review+'/rounds',dict(mode='unseen',lesson_id=new_lesson),status=409)['code']=='COURSE_REVIEW_EMPTY'
    assert host.call(review+'?lesson_id='+lesson)['groups']['unseen']['active']['id']==scoped['id']
    planted=host.call('/deci/v1/garden/orchard/plots',dict(action='plant',crop='apple',plot=1))['garden']
    assert planted['plots'][0]['crop']=='apple'
    at=s.now()
    monkeypatch.setattr(s,'now',lambda:at+orchard.CROPS['apple']['seconds']+1)
    count=host.call('/deci/v1/garden/orchard/plots',dict(action='harvest',plot=1,plant_id=planted['plots'][0]['id']))
    assert count['harvested']>0

    return friend, outsider, room['duel']['id']


def test_registration_wheel_pk_course_checkin_and_farm(mysql_route_device, monkeypatch):
    run_journey(mysql_route_device, monkeypatch)


def test_live_mini_program_social_pages(mysql_route_device):
    from deci.course_route_books import BEIJING_GRADE3B, EDITION

    host = mysql_route_device
    host.call('/deci/v1/course-route-books/selection', {'book_id':host.book})
    alternate = BEIJING_GRADE3B if host.book == EDITION else EDITION
    first = Device(host.app, int(host.owner.split(':')[1]), alternate)
    friend_id = -(int(uuid4().hex[:7],16)+1)
    with host.app.app_context():
        db.session.add(new_learner('同桌测试', id=friend_id))
        db.session.commit()
    friend = Device(host.app, friend_id, alternate)
    lesson = first.call()['next']['id']
    run = first.call(first.api+'/mission/rounds',dict(game='maze',lesson_id=lesson))['run']
    report_id = finish_mission(first,run)['result']['report_id']
    for learner in (first, friend):
        grant_passed_lessons(learner, lesson)
    backend = make_server('127.0.0.1', 0, host.app)
    server = Thread(target=backend.serve_forever, daemon=True)
    server.start()
    try:
        env = {**os.environ, 'DECI_TEST_BASE':f'http://127.0.0.1:{backend.server_port}/deci/v1',
               'DECI_SOCIAL_TOKEN':host.token, 'DECI_SOCIAL_BOOK':host.book, 'DECI_SOCIAL_FRIEND':friend.token,
               'DECI_SOCIAL_REPORT':report_id}
        result = subprocess.run(['node','--test','--test-reporter=tap','tests/social-journey.cjs'], cwd=ROOT.parent/'deci_app',
                                env=env, text=True, capture_output=True, timeout=75)
        assert result.returncode==0, result.stdout+result.stderr
        assert '# pass 1' in result.stdout
    finally:
        backend.shutdown()
        server.join(3)
        backend.server_close()


def test_pk_freezes_shared_lessons_or_requires_both_to_finish_unit(mysql_route_device, monkeypatch):
    host = mysql_route_device
    friend = login_on_test_wechat(host, monkeypatch, uuid4().hex)
    unit = host.call()['units'][0]['lessons']
    first, second, third, fourth = [row['id'] for row in unit]
    options = f'{PK}/options?book={host.book}'
    assert host.call(options)['games'] == []
    payload = dict(book=host.book, lesson_id=first, game='maze', duration_minutes=10)
    assert host.call(PK, payload, status=409)['code'] == 'PK_NO_SHARED_LESSONS'
    assert host.call(PK, dict(payload, scope='unit'), status=409)['code'] == 'PK_HOST_UNIT_INCOMPLETE'
    grant_passed_lessons(host, first, second, fourth)
    grant_passed_lessons(friend, first, third)
    assert host.call(options)['learned'] == 3
    assert host.call(options+'&scope=unit')['games'] == []

    room = host.call(PK, payload)
    url = PK+'/'+room['duel']['id']
    assert room['round']['status'] == 'waiting' and room['duel']['total'] == 0
    assert host.call(url+'/actions', dict(action='ready', revision=0), status=409)['code'] == 'PK_WAITING_FOR_FRIEND'
    assert friend.call(url+'/invitation')['scope'] == 'learned'
    joined = friend.call(url+'/join', {})
    assert joined['duel']['source_lessons'] == [1]
    grant_passed_lessons(friend, second)
    assert host.call(url)['duel']['source_lessons'] == [1]
    with host.app.app_context():
        packet = desk_pk.load(room['duel']['id'])['items']
        assert all(question['lesson_numbers'] == [1] for question in packet)
        with route.material() as conn:
            rows = [row for row in desk_pk.bank.course_words(conn, host.book) if row['lesson_id'] == first]
            allowed = desk_pk.bank.clean_pool(rows, 'word', 11)
            words = {row['line'].lower() for row in allowed}
            meanings = {row['clue'] for row in allowed}
        for question in packet:
            assert question['face']['prompt'].lower() in words
            assert all(chip['label'] in meanings for chip in question['face']['chips'])

    grant_passed_lessons(host, third)
    assert host.call(options+'&scope=unit')['whole_available']
    room = host.call(PK, dict(payload, game='match', scope='unit', difficulty='hard'))
    url = PK+'/'+room['duel']['id']
    assert friend.call(url+'/join', {}, status=409)['code'] == 'PK_UNIT_INCOMPLETE'
    assert not host.call(url)['duel']['joined']
    grant_passed_lessons(friend, fourth)
    joined = friend.call(url+'/join', {})
    assert joined['duel']['source_lessons'] == [1, 2, 3, 4]
    with host.app.app_context():
        packet = desk_pk.load(room['duel']['id'])['items']
        used = {lesson for question in packet for lesson in question['lesson_numbers']}
        assert used <= {1, 2, 3, 4} and len(used) > 1
    players = [learner.call(url+'/actions', dict(action='ready', revision=0))['round'] for learner in (host, friend)]
    assert players[0]['item']['cards'] == players[1]['item']['cards']
    assert players[0]['item']['id'] == players[1]['item']['id']
    pair = packet[0]['answer'][0]
    answer = host.call(url+'/actions',dict(action='answer',revision=players[0]['revision'],parts=pair))['round']
    assert answer['item']['cleared'] == pair
    assert answer['points'] == packet[0]['pair_weight']
    assert friend.call(url)['round']['item']['cleared'] == []
    expiry = joined['duel']['expires_at']
    monkeypatch.setattr(s, 'now', lambda: expiry)
    assert host.call(url)['duel']['expired']


def test_checkin_calendar_and_streak_rewards(mysql_route_device, monkeypatch):
    from datetime import datetime

    from deci.learning_activity import STREAK_BONUSES, ZONE

    host = mysql_route_device
    start = int(datetime(2026, 12, 1, 23, 59, tzinfo=ZONE).timestamp())
    clock = [start]
    monkeypatch.setattr(s, 'now', lambda: clock[0])
    today, claim = '/deci/v1/check-in/today', '/deci/v1/check-in/claim'
    wallet = '/deci/v1/wallet'
    balance = host.call(wallet)['balance']
    for day in range(1, 15):
        clock[0] = start + 86400 * (day - 1)
        status = host.call(today)
        assert status['state'] == 'pending' and status['streak'] == day - 1
        assert status['day'] == f'2026-12-{day:02d}'
        assert len(status['calendar']) == 7 and status['calendar'][-1]['today']
        assert not status['calendar'][-1]['checked']
        if day == 1:
            assert host.call(claim, {'day': status['day']}, status=409)['code']=='NOT_ELIGIBLE'
        with host.app.app_context():
            g.owner = host.owner
            s.put('practiced', status['day'], True)
            db.session.commit()
        assert host.call(today)['state'] == 'ready'
        receipt = host.call(claim, {'day': status['day']})
        assert receipt['streak_days'] == day and receipt['bonus_coins'] == STREAK_BONUSES.get(day, 0)
        assert host.call(claim, {'day': status['day']}) == receipt
        updated = host.call(today)
        assert updated['state'] == 'claimed' and updated['calendar'][-1]['checked']
        assert [row['days'] for row in updated['milestones'] if row['reached']] == [n for n in STREAK_BONUSES if day >= n]
    assert host.call(wallet)['balance'] == balance + 14*3 + sum(STREAK_BONUSES.values())
    clock[0] += 60
    assert host.call(today)['streak'] == 14
    clock[0] += 86400
    assert host.call(today)['streak'] == 0
    assert host.call(claim, {'day': '2026-12-14'}, status=409)['code'] == 'DAY_CHANGED'


def test_dictionary_checks_across_published_books_and_respects_explicit_book(mysql_route_device):
    host = mysql_route_device
    words = '/deci/v1/dictionary/words'
    all_rows = host.call(words+'?q= A &limit=3')
    assert all_rows['editions'] >= 2 and all_rows['total'] > 3
    assert len(all_rows['items']) == 3 and all_rows['next_cursor']
    assert all(row['headword'].casefold().startswith('a') and row['book_title'] for row in all_rows['items'])
    scoped = host.call(words+'?q=a&book_slug='+host.book)
    assert scoped['editions'] == 1 and 0 < scoped['total'] < all_rows['total']
    assert all(row['book_slug']==host.book for row in scoped['items'])
    page_two = host.call(words+'?q=a&limit=3&cursor='+all_rows['next_cursor'])
    assert page_two['total'] == all_rows['total']
    assert not set(row['word_id'] for row in page_two['items']) & set(row['word_id'] for row in all_rows['items'])
