"""MySQL acceptance for current missions, one-time rewards and independent game practice."""
import json
import os
from pathlib import Path
import subprocess
from threading import Thread

import pytest
from flask import g, request
from werkzeug.serving import make_server

from deci import course_route as route
from test_course_route import mysql_route_device  # noqa: F401
from test_social_journey import finish_mission

FRONT = Path(__file__).resolve().parents[2] / 'deci_app'


def test_legacy_entry_points_share_clock_quota_and_first_pass(mysql_route_device):
    p = mysql_route_device
    mission = p.api + '/mission'
    lesson = p.call()['next']['id']

    def begin(mode, game='maze', status=200):
        return p.call(mission + '/rounds', dict(mode=mode, game=game, lesson_id=lesson), status=status)

    initial = begin('practice')['run']
    formal = p.call(mission + '/rounds/' + initial['id'] + '/actions', dict(revision=0, action='ready'))['round']
    assert formal['mode']=='formal'
    for mode in ['practice','formal','learn']:
        resumed = begin(mode)
        assert resumed['run']['id'] == formal['id']
        assert resumed['run']['item']['deadline'] == formal['item']['deadline']
        assert resumed['other_run'] is None
        group = next(row for row in resumed['groups'] if row['id'] == formal['skill'])
        assert next(game for game in group['games'] if game['id']=='maze')['remaining']==3
        assert next(game for game in group['games'] if game['id']=='match')['remaining']==4
        assert begin(mode, 'match', 409)['code'] == 'MISSION_SWITCH'
    assert p.call(mission + '?run_id=' + formal['id'])['run']['item'] == formal['item']
    assert p.call(mission + '?run_id=missing')['run'] is None
    result = finish_mission(p, formal)['result']
    assert result['lesson_passed'] and (result['xp'],result['coins']) == (8,5)
    assert begin('practice',status=409)['code']=='CHAPTER_LOCKED'
    lesson = p.call()['next']['id']
    second = begin('learn')['run']
    assert second['id'] != formal['id'] and second['lesson']['id'] == lesson
    assert len(p.ledger())==1


def test_challenge_reward_upgrade_shop(mysql_route_device):
    p = mysql_route_device
    baseline = p.call()
    assert baseline['total'] == 28 and baseline['done'] == 0
    for step in range(28):
        menu = p.call(p.api + '/mission')
        assert menu['games_needed']==1
        choices = [game['id'] for group in menu['groups'] for game in group['games'] if game['advances']]
        game = next((name for name in ('maze','mine','courier','comic','claw') if name in choices), choices[0])
        data = dict(lesson_id=menu['lesson']['id'], mode='learn', game=game)
        run = p.call(p.api + '/mission/rounds', data)['run']
        result = finish_mission(p, run)['result']
        assert result['passed'] and result['lesson_passed']
        assert (result['coins'], result['xp']) == (5, 8)
        print('completed',step+1,flush=True)
    final = p.call()
    assert final['next'] is None and final['done'] == 28 and all(u['star_count']==2 for u in final['units'])
    assert len(p.ledger()) == 28 and final['balance'] == baseline['balance'] + 140
    assert final['study']['xp'] == 224 and final['study']['coins'] == 140
    assert result['book_complete'] and result['growth']['level'] > 1
    offer = p.call('/deci/v1/shop')['exchange'][0]
    endpoint = '/deci/v1/shop/exchange/' + offer['id']
    action = dict(action='redeem', price=offer['price'])
    assert p.call(endpoint, action)['debit'] == offer['price']
    assert p.call(endpoint, action)['debit'] == 0
    assert p.call(endpoint, dict(action='equip'))['equipped']
    assert p.call()['balance'] == final['balance'] - offer['price']


@pytest.mark.parametrize('game', ['maze','sorting'])
def test_first_lesson_and_whole_book_game_handlers(mysql_route_device, game):
    p = mysql_route_device
    @p.app.get('/deci/v1/_test/current-choice')
    def expected():
        assert request.headers['Authorization'] == 'Bearer ' + p.token
        g.owner = p.owner
        run = route.state(p.book)['mission']['run']
        assert run['mode'] == ('formal' if game=='maze' else 'practice')
        return dict(id=next(q for q in run['items'] if not q['done'])['answer'])

    server = make_server('127.0.0.1', 0, p.app)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        env = {**os.environ, 'DECI_TEST_BASE':f'http://127.0.0.1:{server.server_port}/deci/v1',
               'DECI_ROUTE_TEST_TOKEN':p.token, 'DECI_FREE_TEST_CASE':json.dumps(dict(book=p.book, game=game))}
        process = subprocess.run(['node','--test','--test-reporter=tap','--test-name-pattern=从游戏大厅选择单项',
                                  'tests/course-acceptance.cjs'], cwd=FRONT, env=env, text=True,
                                 encoding='utf-8', capture_output=True, timeout=80)
        assert process.returncode == 0 and '# pass 1' in process.stdout,process.stdout+process.stderr
        assert len(p.ledger()) == (1 if game=='maze' else 0)
    finally:
        server.shutdown()
        worker.join(3)
        server.server_close()
