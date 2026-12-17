"""Round creation, explicit replays, and the inline game catalogue."""
from contextlib import nullcontext
from copy import deepcopy
from uuid import uuid4

import pytest
from flask import Flask

from deci import course_missions as games, course_route as route, store
from deci.api import SPEC, validate
from test_animal_games import Player, app  # noqa: F401


@pytest.fixture
def materials(monkeypatch):
    policy = dict(id='b', title='课本', stage='primary', pass_percent=80)
    current = dict(id='l', unit_id='u', lesson_no=1)
    calls = []

    def candidates(conn, book, lesson, *, modes, **options):
        calls.append(tuple(modes))
        return {'maze': [dict(key=str(i), id=str(i), seconds=20, difficulty=50, weight=1,
                              face=dict(kind='choice', prompt='cat'), answer='private',
                              references=[dict(id=str(i), line='cat', clue='猫')]) for i in range(4)]}

    monkeypatch.setattr(route, 'material', lambda: nullcontext(None))
    monkeypatch.setattr(games, 'lesson_context', lambda *args: (policy, current))
    monkeypatch.setattr(games.material, 'candidates', candidates)
    monkeypatch.setattr(games, 'fresh_questions', lambda items, *args: items)
    return calls


@pytest.fixture
def lesson(monkeypatch, materials):
    saved = {'passed': {}, 'run': None}
    monkeypatch.setattr(route, 'state', lambda book: deepcopy(saved))
    monkeypatch.setattr(store, 'put', lambda family, key, value: saved.update(deepcopy(value)))
    monkeypatch.setattr(store, 'profile', lambda: dict(balance=10, member_until=0))
    monkeypatch.setattr(games, 'day', lambda: '2026-12-16')
    return saved, materials


def start(**extra):
    body = dict(lesson_id='l', game='maze', mode='formal', **extra)
    operation = SPEC['paths']['/course-route/{book}/mission/rounds']['post']
    validate(body, operation['requestBody']['content']['application/json']['schema'])
    with Flask(__name__).test_request_context('/?compact=1',method='POST'):
        response = games.start_mission(body, 'b')
    assert set(response) == {'title', 'plus', 'run'}
    assert 'answer' not in response['run']['item']
    return response['run']


def test_resume_no_regeneration_restart_revision_and_charge(lesson):
    saved, calls = lesson
    first = start()
    assert start()['id'] == first['id']
    assert calls == [('maze',)]
    ready = games.act_mission(dict(action='ready', revision=0), 'b', first['id'])['round']
    assert ready['charged']
    with pytest.raises(store.Failure) as stale:
        start(restart_id=first['id'], restart_revision=0)
    assert stale.value.payload['code'] == 'STALE_REVISION'
    assert start()['id'] == first['id']
    fresh = start(restart_id=first['id'], restart_revision=ready['revision'])
    assert fresh['id'] != first['id'] and not fresh['charged']
    assert fresh['done'] == fresh['revision'] == 0
    assert len(calls) == 2
    with pytest.raises(store.Failure):
        start(restart_id=first['id'], restart_revision=ready['revision'])
    assert saved['mission']['practice']['maze']['used'] == 1
    games.act_mission(dict(action='ready', revision=0), 'b', fresh['id'])
    assert saved['mission']['practice']['maze']['used'] == 2


def test_restart_keeps_active_round_when_out_of_attempts(lesson):
    saved, _ = lesson
    first = start()
    saved['mission']['practice']['maze'] = dict(day=games.day(), used=games.ROUNDS_PER_GAME)
    before = deepcopy(saved)
    with pytest.raises(store.Failure) as blocked:
        start(restart_id=first['id'], restart_revision=0)
    assert blocked.value.payload['code'] == 'MISSION_PRACTICE_DONE'
    assert saved == before
    assert start()['id'] == first['id']


def test_bookshelf_can_send_just_one_book_with_catalogue(monkeypatch):
    server = Flask(__name__)
    monkeypatch.setattr(route, 'material', lambda: nullcontext(None))
    monkeypatch.setattr(route.editions, 'bookshelf', lambda conn: [{'id':'a'}, {'id':'b'}])
    monkeypatch.setattr(route.editions, 'public', lambda item: item)
    monkeypatch.setattr(route.editions, 'book_choice', lambda books: 'b')
    monkeypatch.setattr(games, 'mission_menu', lambda book, context: {'book':book, 'context':context})
    with server.test_request_context('/?current=1&catalogue=1'):
        out = route.course_route_books()
        assert out['items'] == [{'id':'b'}]
        assert out['catalogue'] == {'book':'b','context':'catalogue'}
    with server.test_request_context('/?catalogue=1&book=a'):
        out = route.course_route_books()
        assert out['selected'] == 'b' and out['catalogue']['book'] == 'a'
    with server.test_request_context('/'):
        assert route.course_route_books() == {'items':[{'id':'a'}, {'id':'b'}], 'selected':'b'}


def test_http_restart_idempotent_and_scoped_to_learner(app, materials):
    first, other = Player(app), Player(app, uid=2)
    body = dict(lesson_id='l', game='maze', mode='formal')

    def send(player, data, key=None, status=200):
        result = player.client.post('/deci/v1/course-route/b/mission/rounds?compact=1', json=data,
                                    headers={'Authorization':'Bearer '+player.token,
                                             'Idempotency-Key':key or uuid4().hex})
        assert result.status_code == status, result.get_json()
        return result.get_json()

    original = send(first, body)['run']
    restart = dict(body, restart_id=original['id'], restart_revision=0)
    assert send(other, restart, status=409)['code'] == 'STALE_REVISION'
    key = uuid4().hex
    fresh = send(first, restart, key)
    assert fresh['run']['id'] != original['id']
    assert send(first, restart, key) == fresh
    assert send(first, restart, status=409)['code'] == 'STALE_REVISION'
    assert send(first, body)['run']['id'] == fresh['run']['id']
    assert len(materials) == 2
