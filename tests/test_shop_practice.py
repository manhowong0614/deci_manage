"""Exercise storefront purchases and practice entitlements through their HTTP entry points."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
from threading import Thread
from uuid import uuid4

from flask import g
from werkzeug.serving import make_server

from deci import store as s, textbook_games
from deci.course_route_books import BEIJING_GRADE3B
from ext import db
from test_animal_games import Player, app  # noqa: F401
from test_course_route import mysql_route_device  # noqa: F401
from test_social_journey import finish_mission


ROOT = '/deci/v1'
START = '/free-practice/rounds'


def api(player, path, body=None, key=None, status=200):
    response = player.client.open(ROOT + path, method='GET' if body is None else 'POST', json=body,
                                  headers={'Authorization': 'Bearer ' + player.token,
                                           'Idempotency-Key': key or uuid4().hex})
    assert response.status_code == status, response.json
    return response.json


def test_daily_limits_by_account_game_and_beijing_day(app, monkeypatch):
    clock = [int(datetime(2026, 12, 12, 23, 59, tzinfo=timezone(timedelta(hours=8))).timestamp())]
    monkeypatch.setattr(s, 'now', lambda: clock[0])

    def build(game, book, level, *, owner):
        if book == 'missing-book':
            raise s.Failure('GAME_BOOK', 404)
        return {'items': [game, book], 'level': level}

    monkeypatch.setattr(textbook_games, 'build_game_round', build)
    first, second = Player(app), Player(app, 2)
    body = dict(game='question-order', book='first-book', level=1)
    anonymous = app.test_client()
    assert anonymous.post(ROOT + START, json=body).status_code == 401
    assert anonymous.get(ROOT + '/writing/game-round', query_string=body).status_code == 403
    api(first, START, {**body, 'book': 'missing-book'}, status=404)
    opening = api(first, START, body, key='lost-response-key')
    assert opening['remaining'] == 1
    assert api(first, START, body, key='lost-response-key') == opening
    assert api(first, START, {**body, 'book': 'second-book'})['remaining'] == 0
    assert api(first, START, body, status=403)['code'] == 'DAILY_GAME_LIMIT'
    assert api(first, START, {**body, 'game': 'double-context'})['remaining'] == 1
    assert api(second, START, body)['remaining'] == 1
    clock[0] += 60
    assert api(first, START, body)['remaining'] == 1
    until = api(first, '/me/trial', {})['member_until']
    for _ in range(4):
        assert api(first, START, body)['remaining'] is None
    assert all(v is None for v in api(first, '/free-practice/limits')['games'].values())
    clock[0] = until
    assert api(first, START, body)['remaining'] == 1


def test_concurrent_openings_cannot_exceed_limit(app, monkeypatch):
    monkeypatch.setattr(textbook_games, 'build_game_round', lambda *args, **kwargs: {'items': ['question']})
    token = Player(app).token

    def start(_):
        with app.test_client() as client:
            return client.post(ROOT + START, json={'game': 'listen-order', 'book': 'book'},
                               headers={'Authorization': 'Bearer ' + token,
                                        'Idempotency-Key': uuid4().hex}).status_code

    with ThreadPoolExecutor(max_workers=5) as executor:
        assert Counter(executor.map(start, range(5))) == {200: 2, 403: 3}


def test_shop_catalog_art_and_all_tools_against_mysql(mysql_route_device):
    p = mysql_route_device
    root = ROOT + '/writing'
    call = lambda endpoint, body=None, **kw: p.call(ROOT + endpoint, body, **kw)
    with p.app.app_context():
        g.owner = p.owner
        profile = s.profile()
        profile.update(balance=1000, member_until=s.now()+86400)
        s.save_profile(profile)
        db.session.commit()
    catalog = call('/shop/goods')['items']
    assert Counter(row['category'] for row in catalog) == {'frame': 10, 'theme': 2, 'tool': 6}
    assert len({row['image_url'] for row in catalog}) == 18
    for row in catalog:
        assert row['image_url'].startswith(ROOT + '/shop/art/')
    for book in (p.book, BEIJING_GRADE3B):
        for game in sorted(textbook_games.LIMITED_GAMES):
            opened = call(START, {'game': game, 'book': book, 'level': 2})
            assert opened['remaining'] is None and len(opened['items']) == 6
            attempt = dict(ticket=opened['items'][0]['ticket'], answer='wrong-answer')
            with p.app.test_client() as client:
                assert client.post(root + '/game-check', json=attempt).status_code == 403
            assert call('/free-practice/check', attempt)['verdict'] == 'review'
    frame = 'forest_scout'
    call('/shop/goods/' + frame + '/buy', {})
    call('/shop/goods/' + frame + '/use', {})
    equipped = call('/me')
    assert equipped['avatar_url'] == next(row['image_url'] for row in catalog if row['id'] == frame)
    assert equipped['avatar_title'] == '森林斥候'
    call('/shop/goods/dawn/buy', {})
    call('/shop/goods/dawn/use', {})
    assert call('/me')['shop_looks']['theme'] == 'dawn'
    for tool, game in [('spell_lens', 'word-vault'), ('choice_hint', 'maze'), ('order_hint', 'blocks'),
                       ('answer_retry', 'maze')]:
        call('/shop/goods/' + tool + '/buy', {})
        with p.app.test_client() as client:
            face = client.get(root + '/game-round', query_string={'game': game, 'book': p.book}).json['items'][0]
            feedback = client.post(root + '/game-check', json=dict(ticket=face['ticket'], answer='wrong-answer')).json
        body = {'ticket': face['ticket']}
        if tool == 'answer_retry':
            call('/shop/tools/' + tool, body, status=409)
            body['proof'] = feedback['retry_proof']
        used = call('/shop/tools/' + tool, body, key='deduplicated-' + tool)
        assert used['count'] == 2
        assert call('/shop/tools/' + tool, body, key='deduplicated-' + tool) == used
        assert call('/shop/tools/' + tool, body, status=409)['code'] == 'TOOL_ALREADY_USED'
        if tool == 'spell_lens':
            assert used['hint'] == feedback['answer'][:2]
        elif tool == 'choice_hint':
            wrong = next(chip['label'] for chip in face['chips'] if chip['id'] == used['hint'])
            assert wrong != feedback['answer']
        elif tool == 'order_hint':
            assert used['hint'] == feedback['answer'].split()[0]
        else:
            assert used['hint'] is True

    call('/shop/goods/match_hint/buy', {})
    with p.app.test_client() as client:
        board = client.get(root + '/match-board', query_string={'book': p.book}).json
        call('/free-practice/match-completed', {'ticket': board['round']['token']}, status=409)
        compass = call('/shop/tools/match_hint', {'ticket': board['round']['token']})
        assert compass['count'] == 2 and len(compass['hint']) == 2
        round_id = board['round']['id']
        assert call('/shop/tools?round_id=' + round_id)['match_active'] == compass['hint']
        assert call('/shop/tools/match_hint', {'ticket': board['round']['token']}) == compass
        all_pairs = [[card['id'] for card in board['round']['cards'] if card['label'] == word[card['side']]]
                     for word in board['lesson']['words']]
        other_pair = next(ids for ids in all_pairs if set(compass['hint']).isdisjoint(ids))
        shuffled = client.post(root + '/match-board', json={'token': board['round']['token'], 'ids': other_pair}).json
        assert shuffled['verdict'] == 'correct'
        assert call('/shop/tools/match_hint', {'ticket': shuffled['round']['token']}) == compass
        matched = client.post(root + '/match-board', json={'token': shuffled['round']['token'], 'ids': compass['hint']}).json
        assert matched['verdict'] == 'correct'
        latest = matched['round']
        for word in board['lesson']['words']:
            cards = [card['id'] for card in latest['cards'] if not card['cleared'] and
                     card['label'] == word[card['side']]]
            if cards:
                latest = client.post(root + '/match-board', json={'token': latest['token'], 'ids': cards}).json['round']
    assert latest['complete']
    call('/free-practice/match-completed', {'ticket': latest['token']})
    call('/shop/goods/recall/buy', {})
    card = call('/shop/goods/recall/use', {})
    assert card['item']['count'] == 2
    assert (card['card']['en'], card['card']['zh']) in {(w['en'], w['zh']) for w in board['lesson']['words']}

    route = p.call()
    assert route['reward']['coins'] == 10
    lesson = route['next']['id']
    mission = p.api + '/mission'
    for group in p.call(mission)['groups']:
        if group['required']:
            game = 'match' if group['id'] == 'recognize' else 'word-vault'
            run = finish_mission(p, p.call(mission+'/rounds', dict(lesson_id=lesson, game=game))['run'])
            assert run['status'] == 'passed'
    reward = run['result']
    assert reward['passed'] and reward['coins'] == 10
    assert [entry['amount'] for entry in p.ledger()] == [10]


def test_match_store_return_and_compass_ui(mysql_route_device):
    player = mysql_route_device
    mini = Path(__file__).resolve().parents[2] / 'deci_app'
    with player.app.app_context():
        g.owner = player.owner
        s.save_profile(dict(s.profile(), balance=30))
        db.session.commit()
    server = make_server('127.0.0.1', 0, player.app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        subprocess.run(['node', 'tests/mall-match.cjs'], cwd=mini, check=True, timeout=45,
                       env=dict(os.environ, DECI_TEST_TOKEN=player.token, DECI_TEST_BOOK=player.book,
                                DECI_TEST_BASE=f'http://127.0.0.1:{server.server_port}/deci/v1'))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

