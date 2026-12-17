from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor

from flask import g

from deci import store as s
from deci.companion_growth import FIRST_REVIEW, RECORD, passed_review
from deci.course_lab import EDITION
from test_course_review import PATH, choices, complete, date_clock, first_pass, get_run, path
from test_course_route import Device, app  # noqa: F401


GROWTH='/deci/v1/companion/growth'


def test_learning_unlocks_cheer_only_after_successful_due_review(app,monkeypatch):
    clock=date_clock(monkeypatch,'2026-12-11T23:59:59')
    a,b,device_two=Device(app),Device(app,2),Device(app)
    assert app.test_client().get(GROWTH).status_code==401
    assert not a.call(GROWTH)['cheer']
    first_pass(a)
    wallet=a.call('/deci/v1/wallet')
    xp=a.call('/deci/v1/me')['growth']
    lesson_view=a.call()
    complete_if_open=a.call(PATH+'/rounds',{'mode':'unseen'})
    assert complete_if_open['state']=='active'
    assert complete(a,'unseen')['state']=='completed' and not a.call(GROWTH)['cheer']

    clock[0]+=timedelta(seconds=1)
    a.call(PATH+'/rounds',{'mode':'due'})
    while True:
        run=get_run(a,'due')
        if run['state']=='completed':
            break
        body=dict(action='next',revision=run['revision']) if run['feedback'] else choices(run,wrong=True)
        assert 'companion_award' not in a.call(path(run),body)
    assert not a.call(GROWTH)['cheer']
    a.call(PATH+'/rounds',{'mode':'wrong'})
    complete(a,'wrong')
    assert not a.call(GROWTH)['cheer']

    clock[0]+=timedelta(days=1)
    a.call(PATH+'/rounds',{'mode':'due'})
    while True:
        run=get_run(a,'due')
        if run['feedback'] and run['index']==len(run['cards'])-1:
            break
        body=dict(action='next',revision=run['revision']) if run['feedback'] else choices(run)
        assert 'companion_award' not in a.call(path(run),body)
    assert not device_two.call(GROWTH)['cheer']
    finishing=dict(action='next',revision=run['revision'])
    with ThreadPoolExecutor(2) as pool:
        receipts=list(pool.map(lambda device:device.call(path(run),finishing,key='shared-cheer'),[a,device_two]))
    assert receipts[0]==receipts[1]
    award=receipts[0]['companion_award']
    assert award['id']==FIRST_REVIEW and award['book_id']==EDITION
    a.call(path(run),finishing,status=409)

    clock[0]+=timedelta(days=3)
    a.call(PATH+'/rounds',{'mode':'due'})
    assert 'companion_award' not in complete(a,'due')
    with app.app_context():
        g.owner=a.owner
        assert s.records(RECORD)==[award]
    assert device_two.call(GROWTH)['cheer']
    assert a.call('/deci/v1/station')['learning_milestones']==a.call(GROWTH)
    assert not b.call(GROWTH)['cheer']
    wallet_after=a.call('/deci/v1/wallet')
    # Delayed recall updates familiarity, but does not award a second lesson clear.
    assert lesson_view['study']['familiar'] == 0
    assert a.call() == dict(lesson_view, study=dict(lesson_view['study'], familiar=len(run['cards'])))
    assert a.call('/deci/v1/me')['growth']==xp
    assert [wallet_after[k] for k in ('balance','entries')]==[wallet[k] for k in ('balance','entries')]


def test_cheer_requires_at_least_eighty_percent_on_a_completed_due_group():
    run=dict(mode='due',state='completed',cards=list(range(5)),results=[dict(correct=n<4) for n in range(5)])
    assert passed_review(run)
    assert not passed_review(dict(run,state='active'))
    assert not passed_review(dict(run,mode='wrong'))
    run['results'][3]['correct']=False
    assert not passed_review(run)


def test_older_qualifying_review_is_preserved_when_the_next_opens(app,monkeypatch):
    clock=date_clock(monkeypatch,'2026-12-11T23:59:59')
    a=Device(app)
    first_pass(a)
    clock[0]+=timedelta(seconds=1)
    a.call(PATH+'/rounds',{'mode':'due'})
    completed=complete(a,'due')
    award=completed['companion_award']
    # Model a completed review made before the companion milestone existed.
    from deci.course_review import RECORD as REVIEW
    with app.app_context():
        g.owner=a.owner
        state=s.get(REVIEW,EDITION)
        del state['rounds']['due']['companion_award']
        s.put(REVIEW,EDITION,state)
        s.db.session.delete(s.row(RECORD,FIRST_REVIEW))
        s.db.session.commit()
    assert a.call(GROWTH)['cheer']
    clock[0]+=timedelta(days=3)
    a.call(PATH+'/rounds',{'mode':'due'})
    assert a.call(GROWTH)['cheer']
    assert a.call(GROWTH)['milestones'][1]['at']==award['at']
    assert 'companion_award' not in complete(a,'due')
