from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Thread
import json
import os
import sqlite3
import subprocess
from uuid import uuid4

from flask import current_app, g
import pytest
from flask_sqlalchemy.session import Session

from app import create_app
from deci import course_route as formal, store as s
from deci.api import signer
from deci.course_lab import EDITION
from deci.course_route import RECORD, material, summary_cards
from deci.course_route_books import BEIJING_GRADE3B
from deci.identity import Learner
from ext import db
from werkzeug.serving import make_server


ROOT=Path(__file__).resolve().parents[1]
BOOK_DB=ROOT/'instance/deci-course-lab.sqlite3'
API=f'/deci/v1/course-route/{EDITION}'


def route_app(tmp_path,course_db=None):
    app=create_app(dict(TESTING=True,SECRET_KEY='formal-course-route-test-secret-0001',
                        DECI_COURSE_LAB_DB=str(course_db or tmp_path/'deci-course-lab.sqlite3'),
                        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'account.sqlite3').as_posix()}"))
    result=app.test_cli_runner().invoke(args=['init-deci'])
    assert result.exit_code==0,(result.output,result.exception)
    with app.app_context():
        db.session.add_all([Learner(nickname='route-user'),Learner(nickname='other-user')]);db.session.commit()
    return app


class Device:
    def __init__(self,app,user=1,book=EDITION):
        self.app=app
        self.owner=f'learner:{user}'
        self.book=book
        self.api=f'/deci/v1/course-route/{book}'
        with app.app_context():
            # Distinct signed sessions simulate independent clients of the same account.
            self.token=signer().dumps(dict(role='learner',id=user,client=uuid4().hex))

    def call(self,path=None,body=None,key=None,status=200):
        with self.app.test_client() as client:
            response=client.open(path or self.api,method='GET' if body is None else 'POST',json=body,
                                 headers={'Authorization':'Bearer '+self.token,'Idempotency-Key':key or uuid4().hex})
            assert response.status_code==status,response.json
            return response.json

    def secret(self):
        with self.app.app_context():
            g.owner=self.owner
            return s.get(RECORD,self.book)['run']

    def ledger(self):
        with self.app.app_context():
            g.owner=self.owner
            return [x for x in s.records('ledger') if x['reason'].startswith('course-route:')]


@pytest.fixture
def app(tmp_path):
    if not BOOK_DB.is_file():
        pytest.skip('import the Beijing Grade 3 course into instance/deci-course-lab.sqlite3 first')
    copied=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(BOOK_DB.as_uri()+'?mode=ro',uri=True) as source, sqlite3.connect(copied) as target:
        source.backup(target)
    return route_app(tmp_path,copied)


@pytest.fixture
def mysql_route_device(monkeypatch):
    uri = os.environ.get('DECI_TEST_COURSE_MYSQL_URL')
    if not uri:
        pytest.skip('Set DECI_TEST_COURSE_MYSQL_URL to the imported MySQL course database.')
    app = create_app(dict(TESTING=True, SECRET_KEY=uuid4().hex, SQLALCHEMY_DATABASE_URI=uri, DECI_REDIS_URL=''))
    with app.app_context():
        engine = db.engine
    assert engine.dialect.name == 'mysql'
    user = -(int(uuid4().hex[:7], 16) + 1)
    original_get_bind = Session.get_bind
    try:
        with engine.connect() as connection, monkeypatch.context() as patch:
            transaction = connection.begin()

            def test_account_bind(session, *args, **kwargs):
                if current_app._get_current_object() is app:
                    return connection
                return original_get_bind(session, *args, **kwargs)

            # Give API commits their normal ORM semantics while keeping all test-user
            # writes inside the outer transaction. Course reads still use the real engine.
            patch.setattr(Session, 'get_bind', test_account_bind)
            patch.setitem(db.session.session_factory.kw, 'join_transaction_mode', 'create_savepoint')
            try:
                with app.app_context():
                    assert db.session.get(Learner, user) is None
                    db.session.add(Learner(id=user, nickname='整册闯关测试'))
                    db.session.commit()
                yield Device(app, user, os.environ.get('DECI_TEST_COURSE_BOOK', EDITION))
            finally:
                assert transaction.is_active
                transaction.rollback()
                assert connection.execute(db.select(Learner.id).where(Learner.id == user)).scalar() is None
    finally:
        engine.dispose()


def seed_legacy_round(device):
    with device.app.app_context():
        g.owner=device.owner
        progress=formal.state(device.book)
        with material() as conn:
            policy=formal.editions.book_policy(conn,device.book)
            lesson=formal.next_lesson(formal.catalog(conn,device.book),progress)
            history=progress.get('history',{}).get(lesson['id'],{})
            progress['run']=formal.build_round(conn,lesson,history.get('records',{}),policy)
        s.put(RECORD,device.book,progress)
        db.session.commit()


def answer(question,run,wrong=False):
    kind=question['kind']
    result=dict(revision=run['revision'],action=kind)
    if kind=='match':
        right=question['answer']
        if wrong:
            right=next(q['answer'] for q in run['questions'] if q['kind']=='match' and q!=question and not q['done'])
        return dict(**result,cards=[question['en'],right])
    if kind=='spell':
        return dict(**result,text='zzzzz' if wrong else question['answer'])
    if kind=='phrase':
        return dict(**result,choice=question['answer'])
    placed={o['id'] for o in question['placed']}
    expect=question['answer'][len(placed)]
    tile=next(o for o in question['options'] if o['id'] not in placed and o['label']==expect)
    return dict(**result,choice=tile['id'])


def move_path(run):
    book=run['lesson']['id'].split('/',1)[0]
    return f"/deci/v1/course-route/{book}/rounds/{run['id']}/actions"


def finish(p,fail=False,hold_final=False):
    missed=set()
    while True:
        run=p.secret()
        q=next(q for q in run['questions'] if not q['done'])
        bad=fail and q['kind'] in ('match','spell') and q['kind'] not in missed
        if bad:
            missed.add(q['kind'])
        body=answer(q,run,bad)
        if (hold_final and sum(not question['done'] for question in run['questions']) == 1
                and (q['kind'] != 'sentence' or len(q['placed']) + 1 == len(q['answer']))):
            return move_path(run),body
        public=p.call(move_path(run),body)['round']
        if public['status']!='active':
            return public


def test_unit_rollover_keeps_continue_action_and_resets_only_unit_count():
    lessons = [dict(id='one',unit_id='a',unit_no=1),dict(id='two',unit_id='b',unit_no=2)]
    book = dict(unit_labels={'1':'Welcome Unit', '2':'Unit 1'})
    state = dict(passed={})
    assert formal.unit_progress(book,lessons,state) == dict(label='Welcome Unit',done=0,total=1,started=False)
    state['mission'] = dict(passed={'recognize': True})
    assert formal.unit_progress(book,lessons,state)['started']
    state = dict(passed={'one':{}})
    assert formal.unit_progress(book,lessons,state) == dict(label='Unit 1',done=0,total=1,started=True)
    state['passed']['two'] = {}
    assert formal.unit_progress(book,lessons,state) == dict(label='Unit 1',done=1,total=1,started=True)


def test_route_closed_with_no_course_and_requires_account(tmp_path):
    app=route_app(tmp_path)
    p=Device(app)
    assert p.call(status=404)['code']=='COURSE_ROUTE_NOT_READY'
    assert app.test_client().get(API).status_code==401
    assert app.test_client().post(API+'/rounds',json={'lesson_id':'anything'}).status_code==401


def test_two_devices_resume_fail_retry_and_award_only_one_first_pass(app,monkeypatch):
    monkeypatch.setattr(s,'now',lambda:1796971800)
    a,b,other=Device(app),Device(app),Device(app,2)
    plan=a.call(); first=plan['next']; base=plan['balance']
    later=plan['units'][1]['lessons'][0]
    assert plan['done']==0 and plan['units'][1]['status']=='locked'
    assert a.call(API+'/rounds',{'lesson_id':later['id']},status=409)['code']=='CHAPTER_LOCKED'
    assert a.call(API+'/rounds',{'lesson_id':first['id']},status=409)['code']=='MISSION_REQUIRED'
    seed_legacy_round(a)
    run=a.call(API+'/rounds',{'lesson_id':first['id']})['round']
    assert run==b.call()['round'] and run==b.call(API+'/rounds',{'lesson_id':first['id']})['round']
    assert len(run['item']['cards'])==4 and 'questions' not in run and 'answer' not in run['item']
    assert run['selection']==dict(new=6,remedial=0,revisit=0) and 'eligible' not in run
    hidden=a.secret()
    assert other.call(move_path(run),answer(hidden['questions'][0],hidden),status=404)['code']=='NOT_FOUND'
    failed=finish(a,fail=True)
    assert failed['status']=='failed' and failed['result']['correct']==4 and failed['result']['coins']==0
    assert failed['result']['coverage']['seen']==6
    assert failed['result']['coverage']['skills']['match']['seen']==2
    assert failed['result']['coverage']['skills']['spell']['seen']==2
    before={q['key']:q for q in a.secret()['questions']}
    assert b.call()['balance']==base and b.call()['next']['id']==first['id'] and not a.ledger()
    seed_legacy_round(b)
    attempt=b.call(API+'/rounds',{'lesson_id':first['id']})['round']
    assert attempt['id']!=run['id']
    assert attempt['selection']==dict(new=2,remedial=2,revisit=2)
    after={q['key']:q for q in a.secret()['questions']}
    wrong={key:q['kind'] for key,q in before.items() if q['first'] is False}
    assert wrong=={key:after[key]['kind'] for key in wrong}
    assert {q['kind'] for key,q in after.items() if key not in before}=={'match','spell'}
    path,body=finish(a,hold_final=True)
    def race(args):
        player,key=args
        with app.test_client() as client:
            result=client.post(path,json=body,headers={'Authorization':'Bearer '+player.token,'Idempotency-Key':key})
            return result.status_code,result.json,key
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts=list(pool.map(race,[(a,'route-finish-a'),(b,'route-finish-b')]))
    assert sorted(res[0] for res in receipts)==[200,409]
    _,receipt,key=next(r for r in receipts if r[0]==200)
    assert receipt['round']['result']['coins']==5 and receipt['round']['result']['xp']==8
    assert not receipt['round']['result']['unit_complete']
    assert a.call(path,body,key=key)==receipt
    assert len(b.ledger())==1 and b.call()['balance']==base+5
    assert receipt['round']['result']['coverage']['seen']==8
    entry=b.call('/deci/v1/wallet')['entries'][0]
    assert entry['amount']==5 and entry['label']=='教材关卡首通'
    with app.app_context():
        g.owner=a.owner
        assert s.profile()['xp']==8
        history=s.get(RECORD,EDITION)['history'][first['id']]
        assert history['attempts']==2
        assert all(history['records'][key]==dict(tries=2,last=2,due=False) for key in wrong)
    assert other.call()['done']==0 and other.call()['balance']==plan['balance']
    assert a.call(API+'/rounds',{'lesson_id':first['id']},status=409)['code']=='CHAPTER_LOCKED'


def test_preview_results_cannot_settle_or_unlock_formal_route(app):
    account=Device(app)
    before=account.call()
    with app.test_client() as client:
        board=client.post('/deci/v1/course-preview/rounds',json={'start_key':'separate-free-game-local'}).json
        pairs={'hello':'你好（问候语）','what':'什么','your':'你的；你们的','name':'名字',
               'nice':'令人愉快的，令人高兴的','meet':'见到，看到'}
        ids={c['label']:c['id'] for c in board['cards']}
        for idx,(en,zh) in enumerate(pairs.items()):
            board=client.post(f"/deci/v1/course-preview/rounds/{board['id']}/actions",
                              json={'kind':'match','request_key':f'free-test-match-{idx:03}','ids':[ids[en],ids[zh]]}).json['round']
        assert board['complete']
    assert account.call()==before and not account.ledger()


@pytest.mark.parametrize('legacy_status',['active','failed'])
def test_existing_round_keeps_cards_and_last_old_errors_still_shape_retry(app,legacy_status):
    p=Device(app)
    start={'lesson_id':p.call()['next']['id']}
    seed_legacy_round(p)
    before=p.call(API+'/rounds',start)['round']
    if legacy_status=='failed':
        assert finish(p,fail=True)['status']=='failed'
    # Represent a record saved before the selection feature existed.
    with app.app_context():
        g.owner=p.owner
        progress=s.get(RECORD,EDITION)
        progress.pop('history',None)
        old=progress['run']
        for key in ('selection','eligible','history_recorded'):
            old.pop(key,None)
        for q in old['questions']:
            q.pop('key',None)
        if old['result']:
            old['result'].pop('coverage',None)
        s.put(RECORD,EDITION,progress)
        db.session.commit()
    if legacy_status=='active':
        resumed=p.call(API+'/rounds',start)['round']
        assert resumed['id']==before['id'] and resumed['item']==before['item']
        assert finish(p,fail=True)['status']=='failed'
    assert p.call(API+'/rounds',start,status=409)['code']=='MISSION_REQUIRED'
    assert p.call()['next']['id']==start['lesson_id']


def test_real_book_end_to_end_eight_units_twenty_eight_checkpoints(mysql_route_device):
    p=mysql_route_device
    plan=p.call()
    assert [u['total'] for u in plan['units']]==[4,4,4,2,4,4,4,2]
    assert plan['done']==0 and plan['coverage']['loaded']==plan['coverage']['planned']==28
    unlocked=[]
    awards=[]
    start_balance=plan['balance']
    for no in range(1,29):
        assert plan['next']['lesson_no']==no
        seed_legacy_round(p)
        stage=p.call(p.api+'/rounds',{'lesson_id':plan['next']['id']})['round']
        assert stage['total']>=2 and stage['needed']==(stage['total']*plan['rules']['pass_percent']+99)//100
        assert stage['selection']==dict(new=stage['total'],remedial=0,revisit=0)
        path,body=finish(p,hold_final=True)
        key=uuid4().hex
        receipt=p.call(path,body,key=key)
        result=receipt['round']['result']
        assert result['passed'] and result['coins']==5 and result['xp']==8
        if no in (4,28):
            assert p.call(path,body,key=key)==receipt
            assert p.call(path,body,status=409)['code']=='STALE_REVISION'
        awards.extend((no, award['title']) for award in result.get('companion_awards', []))
        if result['unit_complete'] and not result['book_complete']:
            unlocked.append(result['next']['unit_no'])
        plan=p.call()
        assert plan['done']==no
        assert plan['balance']==start_balance+5*no
    assert unlocked==list(range(2,9))
    assert awards==[(4,'树屋叶灯'),(28,'全册纪念徽章')]
    assert plan['round']['result']['book_complete'] and plan['next'] is None
    assert all(unit['status']=='passed' and unit['star_count']==2 for unit in plan['units'])
    ledger=p.ledger()
    assert len(ledger)==28 and sum(entry['amount'] for entry in ledger)==140
    with p.app.app_context():
        g.owner=p.owner
        assert s.profile()['xp']==224
    growth=p.call('/deci/v1/companion/growth')
    assert growth['leaf_lamp'] and [badge['book_id'] for badge in growth['badges']]==[p.book]


def test_miniprogram_real_route(request,monkeypatch):
    if os.environ.get('DECI_TEST_COURSE_MYSQL_URL'):
        monkeypatch.setenv('DECI_TEST_COURSE_BOOK',BEIJING_GRADE3B)
        device=request.getfixturevalue('mysql_route_device')
    else:
        device=Device(request.getfixturevalue('app'))
    first=device.call()['next']
    seed_legacy_round(device)
    device.call(device.api+'/rounds',{'lesson_id':first['id']})
    run=device.secret()
    with device.app.app_context(), material() as conn:
        pairs=dict(summary_cards(conn,first))
    case=dict(book=device.book,pairs=pairs,questions=run['questions'])
    ui=ROOT.parent/'deci_app'
    backend=make_server('127.0.0.1',0,device.app)
    worker=Thread(target=backend.serve_forever,daemon=True);worker.start()
    env={**os.environ,'DECI_TEST_BASE':f'http://127.0.0.1:{backend.server_port}/deci/v1',
         'DECI_ROUTE_TEST_TOKEN':device.token,'DECI_ROUTE_TEST_CASE':json.dumps(case)}
    try:
        result=subprocess.run(['node','--test','--test-reporter=tap','--test-name-pattern=正式关卡页面连真实服务','tests/course-acceptance.cjs'],cwd=ui,env=env,text=True,
                              encoding='utf-8',capture_output=True,timeout=50)
        assert result.returncode==0,result.stdout+result.stderr
        assert '# pass 1' in result.stdout
    finally:
        backend.shutdown();worker.join(3);backend.server_close()
