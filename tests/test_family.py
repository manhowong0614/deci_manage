"""Separate authenticated family accounts. No merchant calls and no real charges."""
from concurrent.futures import ThreadPoolExecutor
import os
from uuid import uuid4

from flask import g
import pytest

from deci import store as s
from deci.identity import Learner
from deci.learning_activity import stamp_event, day
from deci.teaching import retention
from ext import db
from test_admin import ROOT, browser, login, post  # noqa: F401
from test_animal_games import Player, app  # noqa: F401
from test_profile_features import send
from test_course_route import mysql_route_device  # noqa: F401

REPORT = '/family/report?child=1'
ORDERS = '/family/orders'
ACTION = ORDERS+'/action'


def bind(child, parent, identifier=1):
    code = send(child, '/family/code', {})
    join = dict(child=identifier, code=code['code'])
    send(parent, '/family/join', join)
    send(parent, '/family/join', join, status=422)
    link = next(r for r in send(child, '/family')['links'] if r['state']=='pending')
    send(parent, '/family/report?child='+str(identifier), status=403)
    send(parent, '/family/link', dict(link=link['id'], peer=identifier, action='approve'), status=403)
    send(child, '/family/link', dict(link=link['id'], peer=link['parent'], action='approve'))
    return link


def order(parent, identifier=1):
    return send(parent, ORDERS, dict(child=identifier, plan='month', amount=1900))


def test_student_privileges_only_follow_the_authorized_child(app, monkeypatch):
    from deci import member_benefits, spaced_cards
    child, parent = Player(app), Player(app, 2)
    path = '/me/privileges'
    scoped = path+'?child=1'
    now = s.now()
    monkeypatch.setattr(s, 'now', lambda: now)
    send(parent, scoped, status=403)
    link = bind(child, parent)
    send(parent, '/me/trial', {})
    send(parent, path+'?child=invalid', status=422)
    send(parent, path+'?child=1&child=2', status=422)
    normal = send(parent, scoped)
    assert normal['guardian'] and not normal['plus'] and normal['learner_id'] == 1
    assert 'weeks' not in normal and 'cards' not in normal
    assert normal['benefits'] == dict(practice=[4,6],direct=[4,6],checkin=[3,6],
                                      checkpoint=[5,10],frame='极光光环')
    with app.app_context():
        g.owner='learner:1'
        for i in (0, 6, 7, 27, 28):
            stamp_event(s.profile(), 'textbook', str(i), now-86400*i, correct=2, total=3,
                        observed=3, auto_attendance=False)
        s.put('recall_evidence','yesterday',dict(day=day(now-86400),correct=True))
        spaced_cards.note_practice(dict(en='ear',zh='耳朵',sense_id='ear-1'),False,now)
        member_benefits.keep_examples('match',[
            dict(line='pear',meaning='梨',correct=True),dict(line='EAR',meaning='耳朵',correct=False),
            dict(line='do not include sentences',meaning='句子',correct=False)])
        db.session.commit()
    expiry=send(child,'/me/trial',{})['member_until']
    report=send(parent,scoped)
    assert [w['active'] for w in report['weeks']] == [1,0,1,2]
    assert report['weeks'][-1]['recall_correct']==1
    assert report['weeks'][1]['accuracy'] is None
    assert [r['en'].lower() for r in report['cards']]==['ear','pear']
    assert send(child,path)['cards']==report['cards']
    assert not send(parent,path)['cards']
    send(child,'/family/link',dict(peer=2,link=link['id'],action='remove'))
    send(parent,scoped,status=403)
    monkeypatch.setattr(s,'now',lambda:expiry)
    expired=send(child,path)
    assert not expired['plus'] and 'weeks' not in expired and 'cards' not in expired


def test_consent_revocation_and_learning_proof(app, browser, monkeypatch):
    parent, child = Player(app, 2), Player(app)
    start = s.now()
    send(parent, REPORT, status=403)
    code = send(child, '/family/code', {})
    monkeypatch.setattr(s, 'now', lambda:start+601)
    send(parent, '/family/join', dict(child=1, code=code['code']), status=422)
    send(child, '/family/join', dict(child=1, code=send(child, '/family/code', {})['code']), status=409)
    link = bind(child, parent)
    with app.app_context():
        g.owner = 'learner:1'
        s.put('attendance', day(start-86400), dict(day=day(start-86400)))
        for offset in [0, 1, 7]:
            stamp_event(s.profile(), 'review', str(offset), start-8*86400+offset*86400,
                        correct=2, total=3, observed=3, auto_attendance=False)
        s.put('recall_evidence','key',dict(day=day(),word='ear',correct=False,confirmed=False,gap=3,skill='spell'))
        db.session.commit()
        for n in (1,7):
            assert retention(n, set()) == dict(offset=n, eligible=1, returned=1, rate=100)
    report = send(parent, REPORT)
    assert not report['offers'] and 'weak' not in report['study']
    assert report['study']['active'] == 1 and report['study']['previous_active'] == 2
    assert report['study']['recall_total'] == 1 and not report['study']['recall_correct']
    send(child, '/me/trial', {})
    assert send(parent, REPORT)['study']['weak'] == ['ear']
    send(parent, '/family/goal', dict(child=1, days=5))
    assert send(child, '/family')['study']['goal'] == 5
    send(parent, '/family/interest', dict(child=1, budget='free'))
    assert send(parent, REPORT)['budget'] == '只考虑免费'
    send(parent, '/family/interest', dict(child=1, budget='withdraw'))
    assert not send(parent, REPORT)['budget']
    send(parent, '/family/interest', dict(child=1, budget='mid'))
    assert send(parent, REPORT)['budget'] == '10–19 元'
    assert login(browser).status_code==303
    dashboard=browser.get(ROOT+'/families').get_data(as_text=True)
    assert '10–19 元（1 份）' in dashboard and '1 / 1' in dashboard
    send(parent, ORDERS, dict(child=1, plan='month', amount=1900), status=403)
    send(child, '/family/link', dict(peer=2, link=link['id'], action='remove'))
    send(parent, REPORT, status=403)
    send(parent, '/family/goal', dict(child=1, days=7), status=403)
    bind(child, parent)
    assert not send(parent, REPORT)['budget']


def test_checkout_refund_and_audit(app, browser, monkeypatch):
    parent, child = Player(app, 2), Player(app)
    app.config['DECI_FAMILY_TEST_IDS']='1,2'
    link = bind(child, parent)
    assert login(browser).status_code == 303
    assert not send(parent, ORDERS)['sales']
    assert len(send(parent, REPORT)['offers']) == 3
    send(parent, ORDERS, dict(child=1, plan='month', amount=1), status=409)
    record = order(parent)
    assert record == order(parent)
    action = dict(order=record['id'], action='simulate')
    send(child, ACTION, action, status=404)
    send(parent, ACTION, dict(action, action='cancel'))
    send(parent, ACTION, action, status=409)
    action['order'] = order(parent)['id']
    at = s.now()
    monkeypatch.setattr(s,'now',lambda:at+901)
    send(parent, ACTION, action, status=409)
    assert 'expired' in [r['status'] for r in send(parent, ORDERS)['orders']]
    trial = send(child, '/me/trial', {})['member_until']
    action['order']=order(parent)['id']
    app.config['DECI_FAMILY_TEST_IDS']='2'
    send(parent, ACTION, action, status=403)
    app.config['DECI_FAMILY_TEST_IDS']='1,2'
    paid = send(parent, ACTION, action)
    assert paid == send(parent, ACTION, action)
    assert paid['valid_until'] == trial+30*86400
    renew = order(parent)
    send(parent, ACTION, dict(order=renew['id'], action='simulate'))
    assert send(child, '/me')['member_until'] == trial+60*86400
    send(parent, ACTION, dict(action, action='refund'))
    url = '/families/2/'+paid['id']+'/refund'
    assert browser.post(ROOT+url, data={'decision':'approve','note':'test'}).status_code == 403
    page = browser.get(ROOT+'/families')
    assert page.status_code==200 and paid['id'] in page.get_data(as_text=True)
    assert post(browser,url,decision='reject',note='重新核对').status_code==303
    send(parent, ACTION, dict(action, action='refund'))
    assert post(browser,url,decision='approve',note='模拟售后').status_code==303
    assert post(browser,url,decision='approve',note='重复').status_code==409
    assert send(child, '/me')['member_until'] == trial+30*86400
    assert send(parent, REPORT)['plus']
    assert 'refunded' in [r['status'] for r in send(parent, ORDERS)['orders']]
    pending = order(parent)
    send(parent, '/family/link', dict(peer=1, link=link['id'], action='remove'))
    bind(child, parent)
    send(parent, ACTION, dict(order=pending['id'], action='simulate'), status=409)


def test_teacher_opt_in_and_small_group_privacy(app, browser):
    with app.app_context():
        db.session.add_all([Learner(nickname='anonymous') for _ in range(4)])
        db.session.commit()
    teacher = Player(app)
    share = '/teaching/share'
    key = send(teacher, share, dict(enabled=True))
    send(teacher, '/teaching/accept', key, status=409)
    for i in range(2,7):
        player = Player(app,i)
        send(player, '/teaching/accept', key)
        send(player, '/teaching/accept', key)
        with app.app_context():
            g.owner=f'learner:{i}'
            stamp_event(s.profile(), 'textbook','once',s.now(),correct=1,total=1,observed=1,auto_attendance=False)
            db.session.commit()
        stats = send(teacher,'/teaching')
        assert stats['accepted']==i-1 and stats['activated']==(5 if i==6 else None)
        assert 'anonymous' not in str(stats)
    assert login(browser).status_code == 303
    assert '5 / 5' in browser.get(ROOT+'/families').get_data(as_text=True)
    send(teacher, share, dict(enabled=False))
    send(player, '/teaching/leave', {})
    send(player, '/teaching/accept', key, status=409)
    assert send(teacher, '/teaching')['activated'] is None


def test_concurrent_simulation(app):
    child, parent = Player(app), Player(app,2)
    app.config['DECI_FAMILY_TEST_IDS']='1,2'
    bind(child, parent)
    oid = order(parent)['id']
    def replay(_):
        return send(Player(app,2), ACTION, dict(order=oid, action='simulate'))
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(replay, range(2))
    assert a == b and a['valid_until'] == send(child, '/me')['member_until']


@pytest.mark.skipif(not os.environ.get('DECI_TEST_COURSE_MYSQL_URL'), reason='MySQL connection not configured')
def test_mysql_family_in_rollback_transaction(mysql_route_device):
    from deci.admin import views
    from deci import family_orders
    app = mysql_route_device.app
    child_id = 1600000000 + int(uuid4().hex[:6], 16)
    parent_id = child_id+1
    with app.app_context():
        # A rolled-back explicit high ID would still advance a real MySQL AUTO_INCREMENT.
        # Shadow the identity table on this dedicated connection until engine.dispose().
        from sqlalchemy.schema import CreateTable
        ddl = str(CreateTable(Learner.__table__).compile(db.engine))
        db.session.execute(db.text(ddl.replace('CREATE TABLE', 'CREATE TEMPORARY TABLE', 1)))
        for uid in (child_id,parent_id):
            assert db.session.get(Learner,uid) is None
            db.session.add(Learner(id=uid,nickname='内部家庭验收'))
        db.session.commit()
    app.config['DECI_FAMILY_TEST_IDS']=f'{child_id},{parent_id}'
    child, parent = Player(app,child_id), Player(app,parent_id)
    bind(child,parent,child_id)
    record = order(parent,child_id)
    paid = send(parent,ACTION,dict(order=record['id'],action='simulate'))
    assert send(child,'/me')['member_until']==paid['valid_until']
    assert len(send(parent,f'/me/privileges?child={child_id}')['weeks'])==4
    send(parent,ACTION,dict(order=record['id'],action='refund'))
    with app.test_request_context('/deci/admin/families'):
        g.operator = type('Actor',(),{'email':'internal@example.invalid'})()
        assert record['id'] in views.family_page.__wrapped__()
        assert family_orders.review_refund(parent_id,record['id'],'approve','验收')['status']=='refunded'
        db.session.commit()
    assert send(child,'/me')['member_until']<=s.now()
    assert 'weeks' not in send(parent,f'/me/privileges?child={child_id}')


