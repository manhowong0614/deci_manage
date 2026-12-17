from datetime import datetime, timedelta, timezone

from flask import g

from deci import store as s
from deci.course_lab import EDITION
from deci.course_review import RECORD
from test_course_route import API, Device, seed_legacy_round, answer, app, finish, move_path  # noqa: F401

PATH=API+'/review'
ZONE=timezone(timedelta(hours=8))


def date_clock(monkeypatch,stamp):
    box=[datetime.fromisoformat(stamp).replace(tzinfo=ZONE)]
    monkeypatch.setattr(s,'now',lambda:int(box[0].timestamp()))
    return box


def counts(p):
    plan=p.call(PATH)
    return {mode:row['count'] for mode,row in plan['groups'].items()}


def first_pass(p,with_error=False):
    lesson=p.call()['next']
    seed_legacy_round(p)
    p.call(API+'/rounds',{'lesson_id':lesson['id']})
    if not with_error:
        return finish(p)
    has_error=False
    while True:
        run=p.secret()
        q=next(q for q in run['questions'] if not q['done'])
        bad=q['kind']=='spell' and not has_error
        public=p.call(move_path(run),answer(q,run,bad))['round']
        has_error |= bad
        if public['status']!='active':
            assert public['status']=='passed' and public['result']['correct']==5
            return public


def get_run(p,mode):
    with p.app.app_context():
        g.owner=p.owner
        return s.get(RECORD,EDITION)['rounds'][mode]


def path(run):
    return f"{PATH}/rounds/{run['id']}/actions"


def choices(run,wrong=False):
    q=run['cards'][run['index']]
    if q['kind']=='spell':
        return dict(action='answer',revision=run['revision'],text='zzzz' if wrong else q['answer'])
    elif q['kind']=='sentence':
        used={o['id'] for o in q['placed']}
        label=q['answer'][len(q['placed'])]
        val=next(o['id'] for o in q['options'] if o['id'] not in used and (o['label']!=label if wrong else o['label']==label))
    else:
        val=next(o['id'] for o in q['options'] if (o['id']!=q['answer'] if wrong else o['id']==q['answer']))
    return dict(action='answer',revision=run['revision'],choice=val)


def complete(p,mode):
    while True:
        run=get_run(p,mode)
        if run['state']=='completed':
            return run
        body=dict(action='next',revision=run['revision']) if run['feedback'] else choices(run)
        p.call(path(run),body)


def test_optional_queues_only_include_passed_lessons_and_never_touch_route_wallet(app,monkeypatch):
    date_clock(monkeypatch,'2026-12-11T15:00:00')
    a=Device(app);b=Device(app,2)
    assert app.test_client().get(PATH).status_code==401
    assert a.call(PATH)['passed']==0 and counts(a)==dict(wrong=0,unseen=0,due=0)
    assert a.call(PATH+'/rounds',{'mode':'unseen'},status=409)['code']=='COURSE_REVIEW_EMPTY'
    first_pass(a,with_error=True)
    assert counts(a)==dict(wrong=1,unseen=7,due=0)
    assert a.call(PATH)['next_date']=='2026-12-12'
    assert counts(b)==dict(wrong=0,unseen=0,due=0)
    assert a.call()['next']['lesson_no']==2
    # Start the next formal lesson even though uncleared reviews remain.
    seed_legacy_round(a)
    next_formal=a.call(API+'/rounds',{'lesson_id':a.call()['next']['id']})
    wallet=a.call('/deci/v1/wallet')
    review=a.call(PATH+'/rounds',{'mode':'wrong'})
    assert review['item']['kind']=='spell' and review['item']['lesson_no']==1 and review['total']==1
    assert 'answer' not in review['item'] and 'key' not in review['item']
    assert a.call(path(review),dict(action='next',revision=0),status=422)['code']=='INVALID_ACTION'
    private=get_run(a,'wrong')
    assert b.call(path(private),choices(private),status=404)['code']=='NOT_FOUND'
    receipt=a.call(path(private),choices(private),key='course-review-once')
    assert receipt['feedback']['correct'] and receipt['feedback']['next_date']=='2026-12-12'
    assert a.call(path(private),choices(private),key='course-review-once')==receipt
    assert a.call(path(private),choices(private),status=409)['code']=='STALE_REVISION'
    assert Device(app).call(PATH+'/rounds',{'mode':'wrong'})==receipt  # Same account resumes the feedback.
    assert counts(a)==dict(wrong=0,unseen=7,due=0)
    complete(a,'wrong')
    unseen=a.call(PATH+'/rounds',{'mode':'unseen'})
    assert unseen['total']==6 and unseen['item']['lesson_no']==1
    raw=get_run(a,'unseen')
    result=a.call(path(raw),choices(raw,wrong=True))
    assert result['feedback']['correct'] is False and result['feedback']['next_date'] is None
    assert counts(a)==dict(wrong=1,unseen=6,due=0)
    assert a.call()==next_formal and a.call('/deci/v1/wallet')==wallet


def test_china_midnight_then_three_and_seven_days_with_no_early_review(app,monkeypatch):
    clock=date_clock(monkeypatch,'2026-12-11T23:59:59')
    p=Device(app);first_pass(p)
    assert counts(p)['due']==0
    assert p.call(PATH+'/rounds',{'mode':'due'},status=409)['code']=='COURSE_REVIEW_EMPTY'
    clock[0]+=timedelta(seconds=1)
    assert p.call(PATH)['day']=='2026-12-12' and counts(p)['due']==6
    for date,upcoming in [('2026-12-12','2026-12-15'),('2026-12-15','2026-12-22'),('2026-12-22',None)]:
        clock[0]=datetime.fromisoformat(date).replace(tzinfo=ZONE)
        opened=p.call(PATH+'/rounds',{'mode':'due'})
        assert opened['total']==6
        done=complete(p,'due')
        assert all(r['correct'] and r['next_date']==upcoming for r in done['results'])
        evidence=p.call('/deci/v1/family')['study']
        assert evidence['recall_total']==evidence['recall_correct']>0
        assert evidence['examples'][0]['gap']=={'2026-12-12':1,'2026-12-15':3,'2026-12-22':7}[date]
        assert evidence['days'][-1]['total']==6
        assert bool(evidence['confirmed']) == (not upcoming)
        study=p.call()['study']
        assert study['familiar'] > 0 and study['familiar'] >= study['mastered']
        if upcoming:
            assert study['mastered']==0
        else:
            assert study['mastered']==study['new']>0
        assert counts(p)['due']==0 and p.call(PATH)['next_date']==upcoming
        assert p.call(PATH+'/rounds',{'mode':'due'},status=409)['code']=='COURSE_REVIEW_EMPTY'
    assert all(r['cycle_done'] for r in done['results'])
    assert p.call()['done']==1 and len(p.ledger())==1
    with app.app_context():
        from deci.course_review import reopen_misses, reviewed
        from ext import db
        g.owner=p.owner
        book=API.split('/')[-1]
        record=next(r for memory in reviewed(book)['memory'].values() for r in memory.values() if r.get('confirmed'))
        reopen_misses(book,[dict(line=record['word'],correct=False)],'2026-12-22')
        db.session.commit()
    assert counts(p)['wrong']>=1
    assert p.call()['study']['mastered']==study['mastered']-1


def test_overlapping_whole_book_and_lesson_review_only_grade_first_response(app,monkeypatch):
    clock=date_clock(monkeypatch,'2026-12-11T10:00:00')
    p=Device(app)
    lesson=p.call()['next']['id']
    first_pass(p)
    clock[0]+=timedelta(days=1)
    p.call(PATH+'/rounds',dict(mode='due'))
    whole=get_run(p,'due')
    scoped=p.call(PATH+'/rounds',dict(mode='due',lesson_id=lesson))
    with p.app.app_context():
        g.owner=p.owner
        runs=s.get(RECORD,EDITION)['rounds']
        other=next(row for row in runs.values() if row['id']==scoped['id'])
    assert whole['cards'][0]['key']==other['cards'][0]['key']
    first=p.call(path(whole),choices(whole))['feedback']
    stale=p.call(path(other),choices(other,wrong=True))['feedback']
    assert not first['previously_reviewed'] and stale['previously_reviewed']
    assert first['next_date']==stale['next_date']=='2026-12-15'
    assert p.call('/deci/v1/family')['study']['recall_total']==int(whole['cards'][0]['kind'] in ('match','spell'))
    assert counts(p)['wrong']==0


def test_missed_delayed_recall_restarts_interval_only_after_error_practice(app,monkeypatch):
    clock=date_clock(monkeypatch,'2026-12-11T20:00:00')
    p=Device(app);first_pass(p)
    clock[0]+=timedelta(days=1)
    p.call(PATH+'/rounds',{'mode':'due'})
    due=get_run(p,'due')
    target=due['cards'][0]
    assert p.call(path(due),choices(due,wrong=True))['feedback']['correct'] is False
    p.call(PATH+'/rounds',{'mode':'wrong'})
    wrong=get_run(p,'wrong')
    assert wrong['cards'][0]['key']==target['key'] and wrong['cards'][0]['kind']==target['kind']
    repaired=complete(p,'wrong')
    assert repaired['results'][0]['next_date']=='2026-12-13'
    assert not repaired['results'][0]['cycle_done']
    assert p.call(PATH)['groups']['due']['active']['id']==due['id']  # Switching categories preserves the parked session.
