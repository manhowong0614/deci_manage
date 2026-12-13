"""Exercise scoring, transitions and genuine lesson pools with isolated accounts."""
from collections import Counter
import json
import math
import os
import subprocess
from threading import Thread

from flask import g
from werkzeug.serving import make_server

from deci import course_difficulty as scoring, course_mission_items as bank, course_missions as missions
from deci import course_route as route, store as s
from ext import db
from test_course_route import ROOT, mysql_route_device  # noqa: F401


def test_complexity_uses_language_and_operations_instead_of_question_count():
    short = scoring.rate({'kind':'choice','chips':[{'id':'a','label':'cat'},{'id':'b','label':'dog'}]},
                         'a', 'cat', '小学')
    complex_question = {'kind':'order', 'chips':[], 'clips':['source-audio']}
    words = 'Although the measurements were incomplete the researchers repeated the experiment'.split()
    long = scoring.rate(complex_question, words, ' '.join(words), '大学英语')
    assert long['difficulty'] > short['difficulty']
    assert long['weight'] > short['weight']
    assert long['seconds'] > short['seconds']
    assert scoring.stage_key('大学公共英语') == 'university'
    assert [scoring.threshold(stage) for stage in ('小学','初中','高中','大学英语')] == [80,82,85,87]
    assert scoring.threshold('初中', 90) == 90
    paper = [dict(short)] * 7 + [long]
    a, b, c, d = [scoring.assessment(stage,paper) for stage in scoring.STAGES]
    assert a['points_total'] == b['points_total'] == c['points_total'] == d['points_total']
    assert a['points_needed'] <= b['points_needed'] <= c['points_needed'] <= d['points_needed']
    assert d['hard_needed'] == math.ceil(long['weight'] * .6)
    assert len(bank.PUBLISHED_MODES) == 29
    assert set(bank.MODES) - set(bank.PUBLISHED_MODES) == {'question-order', 'picture-reporter', 'word-label'}


def test_published_books_have_gated_material_for_every_checkpoint(mysql_route_device):
    p = mysql_route_device
    counts = Counter()
    checked = set()
    with p.app.app_context(), route.material() as conn:
        for book in route.editions.bookshelf(conn):
            for lesson in route.catalog(conn,book['id']):
                actual = bank.candidates(conn,book,lesson,salt=lesson['id'])
                required = bank.required_skills(scoring.stage_key(book['stage']), actual, lesson)
                assert len(required) == 2, (book['id'], lesson['title'], required, list(actual))
                counts.update(actual.keys())
                for mode in actual.keys() - checked:
                    q = dict(actual[mode][0], accepted=[], cleared=[])
                    answer = q['answer']
                    kind = q['face']['kind']
                    if mode in bank.COMPARISONS:
                        assert missions.adjudicate(q, {'text':'compared' if kind == 'speak' else 'This is practice'}, True) == (True,True)
                    elif kind in ('pair','order'):
                        for index, part in enumerate(answer):
                            if kind == 'pair':
                                action = {'parts':part}
                            else:
                                chip = next(c for c in q['face']['chips'] if c['label'] == part and c['id'] not in q['accepted'])
                                action = {'selection':chip['id']}
                            assert missions.adjudicate(q, action, False) == (True,index == len(answer)-1)
                    else:
                        field = {'mark':'parts','typed':'text','choice':'selection'}[kind]
                        assert missions.adjudicate(q, {field:answer}, False) == (True,True)
                    checked.add(mode)
    assert set(counts) == set(bank.PUBLISHED_MODES)


def test_wrong_order_or_pair_leaves_only_confirmed_steps():
    chips = [dict(id=str(i), label=label) for i, label in enumerate(('I', 'learn', 'English'))]
    order = dict(face={'kind':'order','chips':chips}, answer=['I','learn','English'], accepted=[])
    assert missions.adjudicate(order, {'selection':'0'}, False) == (True,False)
    assert missions.adjudicate(order, {'selection':'2'}, False) == (False,False)
    assert order['accepted'] == ['0']
    assert missions.adjudicate(order, {'selection':'1'}, False) == (True,False)
    assert missions.adjudicate(order, {'selection':'2'}, False) == (True,True)

    pair = dict(face={'kind':'pair'}, answer=[['en1','zh1'],['en2','zh2'],['en3','zh3']], cleared=[])
    assert missions.adjudicate(pair, {'parts':['en1','zh1']}, False) == (True,False)
    assert missions.adjudicate(pair, {'parts':['en2','zh3']}, False) == (False,False)
    assert pair['cleared'] == ['en1','zh1']
    pair.update(pair_weight=2, done=False, references=[{'id':number} for number in range(3)])
    assert missions.adjudicate(pair, {'parts':['en2','zh3']}, False) == (False,False)
    assert missions.item_points(pair) == (2, 2)
    assert missions.adjudicate(pair, {'parts':['en2','zh2']}, False) == (True,False)
    assert missions.adjudicate(pair, {'parts':['en3','zh3']}, False) == (True,True)
    assert missions.item_points(pair) == (4, 0)


def test_grade_gate_attempt_switch_timeout_repair_and_first_pass(mysql_route_device, monkeypatch):
    p = mysql_route_device
    now = [1797062400]
    monkeypatch.setattr(s,'now',lambda:now[0])
    mission = p.api+'/mission'
    course = p.call()
    baseline = course['balance']
    first = course['next']['id']
    assert p.call(p.api+'/rounds',{'lesson_id':first},status=409)['code']=='MISSION_REQUIRED'
    menu = p.call(mission)
    core = [g for g in menu['groups'] if g['required']]
    assert menu['ready'] and len(core) == 2 and menu['pass_percent'] == 80
    recognize=next(g for g in core if g['id']=='recognize')
    spell=next(g for g in core if g['id']=='spell')
    assert {'match','maze'} <= {g['id'] for g in recognize['games']}

    def start(game,mode='formal',replace=False,status=200):
        return p.call(mission+'/rounds',dict(lesson_id=first,game=game,mode=mode,replace=replace),status=status)

    def step(run,action,**args):
        return p.call(mission+'/rounds/'+run['id']+'/actions',dict(revision=run['revision'],action=action,**args))['round']

    def secret():
        with p.app.app_context():
            g.owner=p.owner
            return route.state(p.book)['mission']['run']

    def finish(run,timeout=False):
        while run['status']=='active':
            q=next(item for item in secret()['items'] if not item['done'])
            if not run['item']['deadline']:
                run=step(run,'ready')
            assert 'answer' not in run['item'] and run['item']['seconds'] >= 8
            if timeout:
                now[0]=run['item']['deadline']
                run=step(run,'expire')
                continue
            answer=q['answer']
            kind=q['face']['kind']
            if kind=='pair':
                pair=next(pair for pair in answer if pair[0] not in q['cleared'])
                run=step(run,'answer',parts=pair)
            elif kind=='order':
                chip=next(chip['id'] for chip in q['face']['chips'] if chip['label']==answer[len(q['accepted'])]
                          and chip['id'] not in q['accepted'])
                run=step(run,'answer',selection=chip)
            elif kind=='choice':
                run=step(run,'answer',selection=answer)
            elif kind=='mark':
                run=step(run,'answer',parts=answer)
            else:
                run=step(run,'answer',text=answer)
        return run

    trial=start('maze')['run']
    assert not trial['charged'] and trial['item']['deadline'] is None
    assert start('match',status=409)['code']=='MISSION_SWITCH'
    current=start('match',replace=True)['run']
    assert current['id'] != trial['id']
    current=step(current,'ready')
    assert 'review_words' not in current['item'] and 'compass_stock' not in current['item']
    for action in ('compass', 'replay'):
        path = mission+'/rounds/'+current['id']+'/actions'
        assert p.call(path, dict(action=action,revision=current['revision']), status=409)['code'] == 'TOOL_UNAVAILABLE'
    first_skill=next(g for g in p.call(mission)['groups'] if g['id']=='recognize')
    assert first_skill['remaining']==3 and first_skill['direct_remaining']==2
    assert finish(current,timeout=True)['status']=='failed'
    assert finish(start('maze')['run'],timeout=True)['status']=='failed'
    assert finish(start('match')['run'],timeout=True)['status']=='failed'
    assert start('match',status=409)['code']=='MISSION_REPAIR_REQUIRED'
    group=next(g for g in p.call(mission)['groups'] if g['id']=='recognize')
    repairs=[g for g in group['games'] if g['repair_available']]
    assert group['needs_repair'] and repairs
    assert finish(start(repairs[0]['id'],mode='repair')['run'])['status']=='passed'
    assert finish(start('match')['run'])['status']=='passed'
    assert p.call()['next']['id']==first and p.call()['balance']==baseline
    assert start('maze',status=409)['code']=='MISSION_MANDATORY'
    menu=p.call(mission)
    assert next(g for g in menu['groups'] if g['id']=='recognize')['passed']
    game=next(g['id'] for g in spell['games'] if not g['comparison'])
    completed=finish(start(game)['run'])
    assert completed['status']=='passed'
    assert completed['result']['lesson_passed'] and completed['result']['coins']==5
    report = p.call('/deci/v1/course-reports/'+completed['result']['report_id'])
    assert report['mine'] and report['points'] == completed['result']['points'] and 'owner' not in report
    final=p.call()
    assert final['done']==1 and final['next']['id']!=first and final['balance']==baseline+5
    assert len(p.ledger())==1


def test_real_mission_page_connects_course_picker_clock_and_pair_cards(mysql_route_device):
    device = mysql_route_device
    with device.app.app_context(), route.material() as conn:
        words = bank.clean_pool(bank.course_words(conn, device.book), 'word', 11)
        pairs = {row['line']:row['meaning'] for row in bank.games.eligible_match_pairs(words)}
    backend = make_server('127.0.0.1', 0, device.app)
    worker = Thread(target=backend.serve_forever, daemon=True)
    worker.start()
    env = {**os.environ, 'DECI_TEST_BASE':f'http://127.0.0.1:{backend.server_port}/deci/v1',
           'DECI_ROUTE_TEST_TOKEN':device.token, 'DECI_MISSION_TEST_CASE':json.dumps(dict(book=device.book, pairs=pairs))}
    try:
        result = subprocess.run(['node','--test','--test-name-pattern=实时验证','tests/course-route.cjs'],
                                cwd=ROOT.parent/'deci_app', env=env, text=True, capture_output=True, timeout=50)
        assert result.returncode == 0, result.stdout + result.stderr
        assert '# pass 1' in result.stdout
    finally:
        backend.shutdown()
        worker.join(3)
        backend.server_close()


def test_unit_match_unlocks_with_award_and_covers_every_pair(mysql_route_device):
    from test_social_journey import finish_mission, grant_passed_lessons

    p = mysql_route_device
    unit = p.call()['units'][0]
    lessons = [row['id'] for row in unit['lessons']]
    rounds = p.api+'/mission/rounds'
    review = dict(lesson_id=lessons[0], unit_id=unit['id'], game='match', mode='unit-match')
    assert p.call(rounds, review, status=409)['code'] == 'UNIT_MATCH_LOCKED'

    grant_passed_lessons(p, *lessons[:-1])
    menu = p.call(p.api+'/mission')
    mandatory = [next(game['id'] for game in group['games'] if not game['comparison'] and not game['book_practice'])
                 for group in menu['groups'] if group['required']]
    for game in mandatory:
        run = finish_mission(p, p.call(rounds, dict(lesson_id=lessons[-1], game=game))['run'])
        assert run['status'] == 'passed'
    receipt = run['result']
    assert receipt['coins'] == 5 and receipt['lesson_passed'] and receipt['unit_complete']
    assert receipt['unit_stars'] == 2 and receipt['unit_progress'] == {'done':4,'total':4}
    assert receipt['answers_correct'] == receipt['answers_total']

    balance = p.call()['balance']
    started = p.call(rounds, review)['run']
    assert p.call(rounds, review)['run']['id'] == started['id']
    assert p.call(p.api+'/mission?context=unit-match')['run']['id'] == started['id']
    with p.app.app_context():
        g.owner = p.owner
        saved = route.state(p.book)['unit_match']
        actual_sizes = sorted(len(q['answer']) for q in saved['items'])
    if p.book == route.editions.BEIJING_GRADE3B:
        assert actual_sizes == [7,7,8]
    with p.app.app_context():
        g.owner = p.owner
        s.put('shop_stock', 'match_hint', 2)
        db.session.commit()
    path = rounds+'/'+started['id']+'/actions'
    def step(current, action, **args):
        return p.call(path, dict(action=action, revision=current['revision'], **args))['round']
    current = step(started, 'ready')
    assert len(current['item']['review_words']) == len(current['item']['cards'])//2
    assert current['item']['compass_stock'] == 2
    marked = step(current, 'compass')
    pair = marked['item']['compass_pair']
    assert len(pair) == 2 and marked['item']['compass_stock'] == 1
    repeated = step(marked, 'compass')
    assert repeated['item']['compass_pair'] == pair and repeated['item']['compass_stock'] == 1
    current = step(repeated, 'answer', parts=pair)
    assert current['item']['compass_pair'] == [] and current['item']['cleared'] == pair
    current = step(current, 'replay')
    assert current['id'] == started['id'] and current['done'] == 0
    assert current['item']['cleared'] == [] and current['item']['compass_stock'] == 1
    while current['status'] == 'active':
        if not current['item']['deadline']:
            current = step(current, 'ready')
        with p.app.app_context():
            g.owner = p.owner
            question = missions.active_item(route.state(p.book)['unit_match'])
            pair = next(pair for pair in question['answer'] if pair[0] not in question['cleared'])
        current = step(current, 'answer', parts=pair)
        if current['status'] == 'active' and not current['item']['deadline']:
            assert current['item']['compass_pair'] == []
    assert current['result']['answers_total'] == sum(actual_sizes)
    assert current['result']['answers_correct'] == sum(actual_sizes)
    assert current['result']['coins'] == 0 and not current['result']['lesson_passed']
    assert p.call()['balance'] == balance
    restarted = p.call(rounds, review)['run']
    assert restarted['id'] != started['id'] and restarted['done'] == 0
    assert restarted['item']['compass_stock'] == 1
    backend = make_server('127.0.0.1', 0, p.app)
    worker = Thread(target=backend.serve_forever, daemon=True)
    worker.start()
    fixture = dict(book=p.book, unit=unit['id'], lesson=lessons[0])
    env = {**os.environ, 'DECI_TEST_BASE':f'http://127.0.0.1:{backend.server_port}/deci/v1',
           'DECI_ROUTE_TEST_TOKEN':p.token, 'DECI_UNIT_MATCH_TEST_CASE':json.dumps(fixture)}
    try:
        result = subprocess.run(['node','--test','--test-name-pattern=连续分组','tests/course-route.cjs'],
                                cwd=ROOT.parent/'deci_app', env=env, text=True, capture_output=True, timeout=50)
        assert result.returncode == 0 and '# pass 1' in result.stdout, result.stdout + result.stderr
    finally:
        backend.shutdown()
        worker.join(3)
        backend.server_close()


def test_catalogue_lists_all_games_and_keeps_whole_book_practice_out_of_official_score(mysql_route_device):
    p = mysql_route_device
    known = {route.editions.EDITION, route.editions.BEIJING_GRADE3B}
    for book in known:
        view = p.call(f'/deci/v1/course-route/{book}/mission?context=catalogue')
        assert {game['id'] for group in view['groups'] for game in group['games']} == set(bank.PUBLISHED_MODES)
    plan = p.call(p.api + '/mission?context=catalogue')
    game = next(game['id'] for group in plan['groups'] for game in group['games']
                if game['book_practice'] and not game['comparison'])
    payload = dict(lesson_id=plan['lesson']['id'], game=game)
    start = p.api + '/mission/rounds'
    assert p.call(start, payload, status=409)['code'] == 'MISSION_NO_MATERIAL'
    run = p.call(start, dict(payload, mode='practice'))['run']
    assert run['mode'] == 'practice' and run['item']
    p.call(f"{start}/{run['id']}/actions", dict(action='ready', revision=run['revision']))
    assert p.call()['done'] == 0
    updated = p.call(p.api + '/mission?context=catalogue')
    assert updated['run']['charged']
    available = lambda view: next(row['practice_left'] for group in view['groups'] for row in group['games'] if row['id']==game)
    assert updated['limits'] == {'direct':3,'formal':4,'practice':2}
    assert available(updated) == 1
    with p.app.app_context():
        g.owner = p.owner
        progress = route.state(p.book)
        progress['mission']['practice'][game] = missions.day()
        s.put(route.RECORD, p.book, progress)
        db.session.commit()
    assert available(p.call(p.api + '/mission?context=catalogue')) == 1
    with p.app.app_context():
        g.owner = p.owner
        progress = route.state(p.book)
        progress['mission']['run']['status'] = 'failed'
        progress['mission']['practice'][game] = dict(day=missions.day(),used=2)
        s.put(route.RECORD, p.book, progress)
        db.session.commit()
    assert p.call(start, dict(payload,mode='practice'),status=409)['code'] == 'MISSION_PRACTICE_DONE'
    with p.app.app_context():
        g.owner = p.owner
        profile = s.profile()
        profile['member_until'] = s.now() + 86400
        s.save_profile(profile)
        db.session.commit()
    updated = p.call(p.api + '/mission?context=catalogue')
    assert updated['plus'] and updated['limits'] == {'direct':5,'formal':6,'practice':4}
    assert available(updated) == 2
    member_run = p.call(start, dict(payload,mode='practice'))['run']
    p.call(f"{start}/{member_run['id']}/actions", dict(action='ready', revision=member_run['revision']))
    assert available(p.call(p.api + '/mission?context=catalogue')) == 1
