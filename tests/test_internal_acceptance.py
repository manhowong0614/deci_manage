"""Release checks for book isolation, corrections, day rollovers and actual reward writes."""
from datetime import timedelta

from flask import g
import pytest

from deci import course_progress, course_route, daily_rules, learning_activity, store
from deci.daily_content import prepare_issue
from ext import db
from test_course_route import mysql_route_device  # noqa: F401
from test_daily import contest, DEC  # noqa: F401
from test_social_journey import finish_mission
from tools.course_quality import validate, corrections


def test_corrected_capture_and_footer_guard():
    changes = corrections()
    for key, (before, after) in changes.items():
        assert before != after
        validate(*after)
    for word, gloss, ipa in [('Mr','先生 课程标准',''), ('Open','关闭','Close the window. 请打开'),
                             ('gift','礼物会写;白体词只做听说和读的要求。',''),('emotion','情感','ɪˈməUSn')]:
        with pytest.raises(ValueError):
            validate(word,gloss,ipa)


def test_daily_issue_skips_cancelled_boards_and_waits_until_new_year(contest):
    app, _, jump, publish, _ = contest
    first = DEC.replace(day=31)
    jump(first)
    with app.app_context():
        from deci.daily_settlement import cancel_pack
        cancel_pack(first, 2, '校对中')
        db.session.commit()
        assert len(prepare_issue()['created']) == 8
        assert prepare_issue()['created'] == []
        assert daily_rules.pack_record(first, 2)['state']=='cancelled'
        assert not daily_rules.pack_record(first + timedelta(days=1), 1)
        jump(first + timedelta(days=1), 0)
        assert len(prepare_issue()['created']) == 9
        for grade in range(1,10):
            pack = daily_rules.pack_record(first + timedelta(days=1), grade)
            assert pack['state']=='published'
            daily_rules.review_pack({k:v for k,v in pack.items() if k!='state'})


@pytest.mark.parametrize('member', [False, True])
def test_ninety_days_of_awards_and_replayed_actions(contest, member):
    app = contest[0]
    with app.app_context():
        g.owner='learner:1'
        profile = store.profile()
        profile['member_until'] = daily_rules.midnight(DEC+timedelta(days=92))//1000 if member else 0
        start, xp = profile['balance'], profile['xp']
        for n in range(1,91):
            date = DEC + timedelta(days=n-1)
            at = daily_rules.midnight(date)//1000 + 3600
            first = learning_activity.award_attendance(profile, date.isoformat(), 'contest', at)
            duplicate = learning_activity.award_attendance(profile, date.isoformat(), 'textbook', at)
            assert first['new'] and not duplicate['new']
            assert first['streak_days'] == n
            if n in (7,30,90):
                assert profile['balance']-start == n*(6 if member else 3)+(17 if n==7 else 42)
                assert profile['xp']-xp == n * learning_activity.CHECKIN_XP
            store.save_profile(profile)
            db.session.commit()
        assert len(store.records('attendance')) == 90


def test_recommendation_uses_recent_evidence_from_one_book_and_never_locks_a_skill():
    stats = {'learning': {}}
    today = '2026-12-14'
    for skill, hits, total, date in [('listen',0,8,'2026-11-30'), ('spell',0,2,today),
                                     ('phrase',8,10,today), ('recognize',2,4,'2026-12-01')]:
        course_progress.record_skill(stats['learning'], skill, hits, total, date)
    review = {}
    course_progress.record_skill(review, 'spell', 1, 2, today)
    assert course_progress.recommendations(stats, today, review) == [
        dict(skill='spell', correct=1, total=4, accuracy=25),
        dict(skill='recognize', correct=2, total=4, accuracy=50)]
    assert not course_progress.recommendations({}, today)
    for _ in range(6):
        course_progress.record_skill(stats['learning'], 'recognize', 3, 3, today)
    assert not course_progress.recommendations(stats, today)


def test_mastery_is_per_day_not_per_round_and_wrong_answer_reopens():
    progress={'passed':{}}
    run=dict(skill='spell',game='word-vault',mode='practice')
    for day,correct,expected in [('01',True,0),('01',True,0),('02',True,1),('03',False,0),('03',True,0)]:
        result=dict(answers_total=1,answers_correct=int(correct),words=[dict(line='book',correct=correct)])
        course_progress.observe(progress,run,result,'2026-12-'+day)
        summary=course_progress.summary(progress,10)
        assert summary['familiar']==expected
        assert summary['mastered']==0
    assert summary['weak']==['book'] and summary['spell']==80 and summary['listen'] is None


def test_short_checkpoint_single_recovery_preserves_first_attempt(mysql_route_device):
    p = mysql_route_device
    p.book='pep-en-senior-compulsory1-cd1b44e5'
    p.api='/deci/v1/course-route/'+p.book
    menu=p.call(p.api+'/mission')
    start=dict(lesson_id=menu['lesson']['id'],game='camera',mode='formal')
    run=p.call(p.api+'/mission/rounds',start)['run']
    assert 3 <= run['total'] <= 5
    path = p.api+'/mission/rounds/'+run['id']+'/actions'
    run=p.call(path,dict(action='ready', revision=run['revision']))['round']
    with p.app.app_context():
        g.owner=p.owner
        q=course_route.state(p.book)['mission']['run']['items'][0]
        wrong=next(c for c in q['face']['chips'] if c['label'].lower()!=q['answer'][0].lower())
    run=p.call(path,dict(action='answer',revision=run['revision'],selection=wrong['id']))['round']
    assert run['status']=='active' and run['last']['retry']
    result=finish_mission(p, run)['result']
    assert result['passed'] and result['corrected']==1
    assert result['answers_correct']==result['answers_total']-1
    assert (result['coins'],result['xp'])==(5,8) and result['lesson_passed']
    assert result['points']==result['points_total']
