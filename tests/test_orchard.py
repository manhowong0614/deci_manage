"""Orchard HTTP and mini-program flows, including cross-account settlement."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
from threading import Thread
from uuid import uuid4

from flask import g
from werkzeug.serving import make_server

from deci import orchard, store as s
from deci.accounts import day
from deci.course_route_books import BEIJING_GRADE3B
from deci.identity import Learner
from ext import db
from test_animal_games import app  # noqa: F401
from test_course_route import Device, mysql_route_device  # noqa: F401


ROOT = '/deci/v1/garden/orchard'


def call(device, resource='', body=None, **options):
    return device.call(ROOT + resource, body, **options)


def connect(host, guest):
    code = call(host, '/invites', {})['id']
    return call(guest, '/invites/' + code + '/accept', {})['id']


def crop(garden, name):
    return next(item for item in garden['goods'] if item['id'] == name)


def make_learner(app):
    with app.app_context():
        learner = Learner(id=-(int(uuid4().hex[:7], 16) + 1), nickname='果园好友测试')
        db.session.add(learner)
        db.session.commit()
        return Device(app, learner.id)


def test_old_garden_migration_keeps_harvests_crops_and_decorations(app):
    owner = Device(app)
    ready = s.now() - 1
    with app.app_context():
        g.owner = owner.owner
        previous = dict(harvested=5, seeds_spent=1, stamps=['2026-12-01', '2026-12-02', '2026-12-03'],
                        plots={'3': dict(id='old-plant', en='bird', zh='鸟', ready_at=ready)})
        s.put('word_garden', 'me', previous)
        db.session.commit()
    garden = call(owner)
    assert (len(garden['plots']), crop(garden, 'apple')['stock']) == (3, 5)
    assert garden['decorations'] == [dict(title='花边小径', icon='🌼')]
    plant = garden['plots'][2]
    assert (plant['id'], plant['word'], plant['meaning'], plant['count']) == ('old-plant', 'bird', '鸟', 1)
    assert not plant['can_steal']
    body = dict(action='harvest', plot=3, plant_id=plant['id'])
    result = call(owner, '/plots', body, key='recover-harvest')
    assert result['harvested'] == 1
    assert call(owner, '/plots', body, key='recover-harvest') == result
    assert call(owner, '/plots', body, status=409)['code'] == 'ORCHARD_PLOT_CHANGED'
    assert crop(call(owner), 'apple')['stock'] == 6
    for resource, body in (('/garden', None), ('/garden/plant', {}), ('/garden/care', {})):
        assert owner.call('/deci/v1' + resource, body, status=404)['code'] == 'NOT_FOUND'


def test_friends_cannot_duplicate_the_same_harvest(app, monkeypatch):
    at = [1797000000]
    monkeypatch.setattr(s, 'now', lambda: at[0])
    host, first, second = Device(app), Device(app, 2), make_learner(app)
    link1, link2 = connect(host, first), connect(host, second)
    assert call(second, '/friends/' + link1, status=403)['code'] == 'ORCHARD_FRIEND_REQUIRED'
    garden = call(host, '/plots', dict(action='plant', plot=1, crop='apple'))['garden']
    body = dict(action='steal', plot=1, plant_id=garden['plots'][0]['id'])
    assert call(first, '/friends/' + link1 + '/plots', body, status=409)['code'] == 'ORCHARD_NOT_READY'
    at[0] += orchard.CROPS['apple']['seconds']

    def steal(pair):
        device, link = pair
        with app.test_client() as client:
            response = client.post(ROOT + '/friends/' + link + '/plots', json=body,
                                   headers={'Authorization': 'Bearer ' + device.token,
                                            'Idempotency-Key': uuid4().hex})
            return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert Counter(pool.map(steal, [(first, link1), (second, link2)])) == {200: 1, 409: 1}
    assert sum(crop(call(device), 'apple')['stock'] for device in (first, second)) == 1
    garden = call(host)
    assert garden['plots'][0]['count'] == 2
    assert [visit['action'] for visit in garden['visits']] == ['steal']
    assert call(host, '/plots', dict(body, action='harvest'))['harvested'] == 2
    sale = dict(action='sell', crop='apple', count=2)
    receipt = call(host, '/market', sale, key='recover-sale')
    assert receipt['coins'] == 4
    assert call(host, '/market', sale, key='recover-sale') == receipt
    assert call(host, '/market', sale, status=409)['code'] == 'ORCHARD_STOCK_CHANGED'
    wallet = host.call('/deci/v1/wallet')
    assert (wallet['balance'], wallet['entries'][0]['label']) == (4, '农场出售收成')
    assert call(host, '/market', dict(action='expand'), status=409)['code'] == 'INSUFFICIENT_COINS'
    assert len(call(host)['plots']) == 2
    call(host, '/friends/' + link1 + '/remove', {})
    assert call(first, '/friends/' + link1, status=403)['code'] == 'ORCHARD_FRIEND_REQUIRED'
    assert len(call(host)['friends']) == 1
    assert call(first)['friends'] == []


def test_invites_are_explicit_and_expire(app, monkeypatch):
    at = [1797000000]
    monkeypatch.setattr(s, 'now', lambda: at[0])
    host, guest = Device(app), Device(app, 2)
    code = call(host, '/invites', {})['id']
    assert call(guest, '/invites/' + code) == dict(name='first', friend_id=None)
    assert call(guest)['friends'] == []
    assert call(host, '/invites/' + code + '/accept', {}, status=409)['code'] == 'ORCHARD_OWN_INVITE'
    at[0] += orchard.INVITE_TTL
    assert call(guest, '/invites/' + code + '/accept', {}, status=404)['code'] == 'ORCHARD_INVITE_EXPIRED'
    assert call(guest)['friends'] == []


def test_buy_fertilizer_and_grow_a_second_crop_from_sales(app, monkeypatch):
    clock = [1797000000]
    monkeypatch.setattr(s, 'now', lambda: clock[0])
    owner = Device(app)

    def grow(crop_id, plot):
        garden = call(owner, '/plots', dict(action='plant', plot=plot, crop=crop_id))['garden']
        plant = garden['plots'][plot - 1]
        clock[0] = plant['ready_at']
        taken = call(owner, '/plots', dict(action='harvest', plot=plot, plant_id=plant['id']))
        return call(owner, '/market', dict(action='sell', crop=crop_id, count=taken['harvested']))['garden']

    assert grow('apple', 1)['balance'] == 6
    call(owner, '/market', dict(action='buy_seed', crop='pear'))
    assert grow('pear', 2)['balance'] == 17
    bag = call(owner, '/market', dict(action='buy_fertilizer'))['garden']
    assert (bag['fertilizer'], bag['balance']) == (2, 14)


def test_order_stock_and_daily_rewards_settle_once_per_beijing_day(app, monkeypatch):
    clock = [1797120000]
    monkeypatch.setattr(s, 'now', lambda: clock[0])
    owner = Device(app)
    today = day()
    offers = orchard.daily_offers(today)
    sale = offers[0]
    body = dict(id=sale['id'], day=today)
    assert call(owner, '/daily/claim', dict(day=today), status=409)['code'] == 'ORCHARD_DAILY_INCOMPLETE'
    assert call(owner, '/orders', body, status=409)['code'] == 'ORCHARD_STOCK_CHANGED'
    with app.app_context():
        g.owner = owner.owner
        garden = orchard.state()
        garden['stock'] = dict(sale['items'])
        s.put(orchard.RECORD, 'me', garden)
        db.session.commit()
    plant = call(owner, '/plots', dict(action='plant', plot=1, crop='apple'))['garden']['plots'][0]
    clock[0] = plant['ready_at']
    call(owner, '/plots', dict(action='harvest', plot=1, plant_id=plant['id']))
    before = call(owner)
    assert before['daily']['complete'] == 2
    order = call(owner, '/orders', body, key='farm-order-retry')
    assert order['coins'] == sale['coins']
    assert call(owner, '/orders', body, key='farm-order-retry') == order
    assert call(owner, '/orders', body, status=409)['code'] == 'ORCHARD_ORDER_DONE'
    for key, qty in sale['items'].items():
        assert crop(order['garden'], key)['stock'] == crop(before, key)['stock'] - qty
    daily = order['garden']['daily']
    assert daily['complete'] == len(daily['tasks'])
    claim = call(owner, '/daily/claim', dict(day=today), key='farm-reward-retry')
    assert claim['reward'] == dict(coins=3, fertilizer=1)
    assert claim['garden']['fertilizer'] == before['fertilizer'] + 1
    assert call(owner, '/daily/claim', dict(day=today), key='farm-reward-retry') == claim
    assert call(owner, '/daily/claim', dict(day=today), status=409)['code'] == 'ORCHARD_DAILY_CLAIMED'
    assert owner.call('/deci/v1/wallet')['balance'] == sale['coins'] + 3
    clock[0] += 86400
    assert call(owner)['daily']['complete'] == 0
    assert not call(owner)['daily']['claimed']
    assert [item['id'] for item in call(owner)['orders']] != [offer['id'] for offer in offers]
    assert call(owner, '/orders', body, status=409)['code'] == 'DAY_CHANGED'
    assert call(owner, '/daily/claim', dict(day=today), status=409)['code'] == 'DAY_CHANGED'


def test_mini_orchard_closed_loop_mysql(mysql_route_device, monkeypatch):
    player = mysql_route_device
    friend = make_learner(player.app)
    monkeypatch.setitem(orchard.CROPS['apple'], 'seconds', 22)
    monkeypatch.setitem(orchard.CROPS['orange'], 'seconds', 10)
    monkeypatch.setattr(orchard, 'WATER_SECONDS', 5)
    monkeypatch.setattr(orchard, 'FERTILIZER_SECONDS', 5)
    monkeypatch.setattr(orchard, 'daily_offers', lambda _: orchard.ORDERS[:3])
    mini = Path(__file__).resolve().parents[2] / 'deci_app'
    server = make_server('127.0.0.1', 0, player.app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        subprocess.run(['node', 'tests/garden-flow.cjs'], cwd=mini, check=True, timeout=185,
                       env=dict(os.environ, DECI_TEST_TOKEN=player.token, DECI_TEST_FRIEND_TOKEN=friend.token,
                                DECI_TEST_BOOK=BEIJING_GRADE3B,
                                DECI_TEST_BASE=f'http://127.0.0.1:{server.server_port}/deci/v1'))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
