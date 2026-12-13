"""Farm production, market orders, daily work and opt-in visits between learners."""
from datetime import date

from flask import g

from ext import db
from . import store as s
from .accounts import day, money
from .api import endpoint
from .identity import Learner
from .learned_textbook import recall_words

RECORD = 'orchard'
FRIEND = 'orchard_friend'
INVITES = 'orchard:invites'
CROPS = {
    'apple': dict(name='苹果', icon='🍎', seconds=45, yield_count=3, seed_price=2, sale_price=2),
    'orange': dict(name='橙子', icon='🍊', seconds=90, yield_count=4, seed_price=3, sale_price=2),
    'pear': dict(name='梨', icon='🍐', seconds=180, yield_count=5, seed_price=4, sale_price=3),
    'strawberry': dict(name='草莓', icon='🍓', seconds=75, yield_count=3, seed_price=3, sale_price=3),
    'corn': dict(name='玉米', icon='🌽', seconds=120, yield_count=4, seed_price=4, sale_price=3),
    'carrot': dict(name='胡萝卜', icon='🥕', seconds=60, yield_count=3, seed_price=2, sale_price=2),
}
LEGACY_DECORATIONS = ((3, '花边小径', '🌼'), (7, '小小风车', '🎐'), (14, '彩虹花园', '🌈'))
ORDERS = (
    dict(id='picnic', name='啾啾的野餐篮', icon='🐦', items={'apple': 2, 'orange': 1}, coins=9),
    dict(id='supper', name='桃桃的晚饭', icon='🐿️', items={'corn': 2, 'carrot': 1}, coins=12),
    dict(id='dessert', name='小得的果盘', icon='🐱', items={'pear': 1, 'strawberry': 2}, coins=13),
    dict(id='share', name='伙伴分享盒', icon='🎁', items={'apple': 1, 'carrot': 2}, coins=10),
)
DAILY_TASKS = (('planted', '播种 1 次'), ('harvested', '收获 1 次'), ('delivered', '交付 1 份订单'))
DAILY_REWARD = dict(coins=3, fertilizer=1)
WATER_SECONDS = 10
FERTILIZER_SECONDS = 20
FERTILIZER_PRICE = 3
LAND_PRICE = 12
MAX_LAND = 4
INVITE_TTL = 3 * 86400


def state(owner=None):
    orchard = s.get(RECORD, 'me', owner=owner)
    if orchard is not None:
        return orchard
    legacy = s.get('word_garden', 'me', {}, owner=owner)
    harvested = legacy.get('harvested', 0)
    plots = {
        index: dict(id=row['id'], crop='apple', ready_at=row['ready_at'], count=1,
                    watered=bool(row.get('watered_on')), word=row['en'], meaning=row['zh'])
        for index, row in legacy.get('plots', {}).items()
    }
    stamps = len(set(legacy.get('stamps', [])))
    return dict(plots=plots, land=3 if harvested >= 3 or '3' in plots else 2,
                stock={'apple': harvested}, seeds={}, practice_spent=legacy.get('seeds_spent', 0),
                fertilizer=1, visits=[], decorations=[dict(title=title, icon=icon)
                    for days, title, icon in LEGACY_DECORATIONS if stamps >= days])


def practice_seeds(orchard, learned):
    return max(0, 1 + len(learned) // 5 - orchard['practice_spent'])


def wallet_seeds(orchard, learned):
    return practice_seeds(orchard, learned) + orchard['seeds'].get('apple', 0)


def seed_progress(orchard, learned):
    return dict(seeds=wallet_seeds(orchard, learned), words_to_seed=5 - len(learned) % 5)


def name(owner):
    learner = db.session.get(Learner, int(owner.split(':')[1]))
    return learner.nickname if learner else '农场伙伴'


def plot_view(row, index, at):
    if not row:
        return dict(index=index, status='empty')
    crop = CROPS[row['crop']]
    count = row['count'] - int(bool(row.get('weeds'))) - int(bool(row.get('stolen')))
    return dict(index=index, id=row['id'], crop=row['crop'], name=crop['name'], icon=crop['icon'],
                status='ready' if at >= row['ready_at'] else 'growing', ready_at=row['ready_at'],
                count=count, watered=bool(row.get('watered')), fertilized=bool(row.get('fertilized')),
                weeds=bool(row.get('weeds')), weed_placed=bool(row.get('weed_placed')),
                can_steal=count > 1 and not row.get('stolen'),
                word=row.get('word', row['crop']), meaning=row.get('meaning', crop['name']))


def view(orchard, owner):
    at = s.now()
    return dict(at=at, name=name(owner), plots=[plot_view(orchard['plots'].get(str(i)), i, at)
                for i in range(1, orchard['land'] + 1)], decorations=orchard['decorations'],
                demo=bool(orchard.get('demo')))


def activity(orchard, today):
    prior = orchard.get('activity', {})
    return prior if prior.get('day') == today else dict(day=today, planted=0, harvested=0, orders=[], claimed=False)


def daily_offers(today):
    start = date.fromisoformat(today).toordinal() % len(ORDERS)
    return (ORDERS + ORDERS)[start:start + 3]


def order_view(orchard, work):
    result = []
    for offer in daily_offers(work['day']):
        items = [dict(crop=crop, name=CROPS[crop]['name'], icon=CROPS[crop]['icon'],
                      needed=qty, stock=orchard['stock'].get(crop, 0)) for crop, qty in offer['items'].items()]
        done = offer['id'] in work['orders']
        result.append(dict(id=offer['id'], name=offer['name'], icon=offer['icon'], coins=offer['coins'], items=items,
                           done=done, ready=not done and all(item['stock'] >= item['needed'] for item in items)))
    return result


def tasks_view(work):
    done = dict(planted=bool(work['planted']), harvested=bool(work['harvested']), delivered=bool(work['orders']))
    tasks = [dict(id=key, title=label, done=done[key]) for key, label in DAILY_TASKS]
    return dict(day=work['day'], tasks=tasks, complete=sum(done.values()), claimed=work['claimed'], reward=DAILY_REWARD)


def home_view(orchard):
    learned = recall_words()
    progress = seed_progress(orchard, learned)
    goods = [
        dict(id=crop, **details, stock=orchard['stock'].get(crop, 0),
             seeds=progress['seeds'] if crop == 'apple' else orchard['seeds'].get(crop, 0))
        for crop, details in CROPS.items()
    ]
    work = activity(orchard, day())
    return dict(view(orchard, g.owner), balance=s.profile()['balance'], goods=goods,
                fertilizer=orchard['fertilizer'], fertilizer_price=FERTILIZER_PRICE,
                land_price=LAND_PRICE, max_land=MAX_LAND, water_seconds=WATER_SECONDS,
                fertilizer_seconds=FERTILIZER_SECONDS, words_to_seed=progress['words_to_seed'],
                friends=[dict(id=item['id'], name=name(item['owner'])) for item in s.records(FRIEND)],
                visits=orchard['visits'], daily=tasks_view(work), orders=order_view(orchard, work))


def invite_row(id):
    return s.get('orchard_invite', id, owner=INVITES)


def active_invite(id):
    invite = invite_row(id)
    s.check(invite and invite['expires_at'] > s.now(), 'ORCHARD_INVITE_EXPIRED', 404)
    return invite


def invite_owners(body, id):
    invite = invite_row(id)
    return [invite['owner']] if invite else []


def friend_owners(body, id):
    link = s.get(FRIEND, id)
    return [link['owner']] if link else []


def friend_owner(id):
    link = s.get(FRIEND, id)
    s.check(link, 'ORCHARD_FRIEND_REQUIRED', 403)
    return link['owner']


def record_visit(orchard, action, crop):
    orchard['visits'] = [dict(id=s.uid(), at=s.now(), name=name(g.owner), action=action, crop=crop)
                         ] + orchard['visits'][:29]


def plot_row(orchard, body):
    row = orchard['plots'].get(str(body['plot']))
    s.check(row and row['id'] == body.get('plant_id'), 'ORCHARD_PLOT_CHANGED', 409)
    return row


def tend(row, action):
    ready = row['ready_at'] <= s.now()
    if action == 'water':
        s.check(not ready and not row.get('watered'), 'ORCHARD_WATER_UNAVAILABLE', 409)
        row['watered'] = True
        row['ready_at'] = max(s.now(), row['ready_at'] - WATER_SECONDS)
    elif action == 'weed':
        s.check(row.get('weeds'), 'ORCHARD_NO_WEEDS', 409)
        row['weeds'] = False
    elif action == 'add_weeds':
        s.check(not ready and row['count'] > 1 and not row.get('weed_placed'), 'ORCHARD_WEEDS_UNAVAILABLE', 409)
        row.update(weeds=True, weed_placed=True)


def plant(orchard, body):
    index = str(body['plot'])
    s.check(body['plot'] <= orchard['land'] and index not in orchard['plots'],
            'ORCHARD_PLOT_CHANGED', 409)
    crop = body.get('crop')
    s.check(crop in CROPS)
    seeds = orchard['seeds']
    if crop == 'apple' and practice_seeds(orchard, recall_words()):
        orchard['practice_spent'] += 1
    else:
        s.check(seeds.get(crop, 0) > 0, 'ORCHARD_NO_SEEDS', 409)
        seeds[crop] -= 1
    orchard['plots'][index] = dict(id=s.uid(), crop=crop, ready_at=s.now() + CROPS[crop]['seconds'],
                                  count=CROPS[crop]['yield_count'])


def add_stock(orchard, crop, count):
    orchard['stock'][crop] = orchard['stock'].get(crop, 0) + count


@endpoint('GET', '/garden/orchard')
def orchard_home():
    return home_view(state())


@endpoint('POST', '/garden/orchard/plots')
def own_plot(body):
    orchard = state()
    action = body['action']
    count = 0
    if action == 'plant':
        plant(orchard, body)
    else:
        row = plot_row(orchard, body)
        if action == 'harvest':
            s.check(s.now() >= row['ready_at'], 'ORCHARD_NOT_READY', 409)
            count = plot_view(row, body['plot'], s.now())['count']
            add_stock(orchard, row['crop'], count)
            del orchard['plots'][str(body['plot'])]
        elif action == 'fertilize':
            now = s.now()
            s.check(orchard['fertilizer'] > 0 and now < row['ready_at'] and not row.get('fertilized'),
                    'ORCHARD_FERTILIZER_UNAVAILABLE', 409)
            orchard['fertilizer'] -= 1
            row.update(fertilized=True, ready_at=max(now, row['ready_at'] - FERTILIZER_SECONDS))
        else:
            tend(row, action)
    if action in ('plant', 'harvest'):
        work = activity(orchard, day())
        work['planted' if action == 'plant' else 'harvested'] += 1
        orchard['activity'] = work
    s.put(RECORD, 'me', orchard)
    return dict(garden=home_view(orchard), harvested=count)


@endpoint('POST', '/garden/orchard/market')
def market(body):
    orchard, profile = state(), s.profile()
    action, crop = body['action'], body.get('crop')
    count = body.get('count')
    if action == 'expand':
        s.check(orchard['land'] < MAX_LAND, 'ORCHARD_MAX_LAND', 409)
        delta = -LAND_PRICE
        orchard['land'] += 1
    elif action == 'buy_fertilizer':
        delta = -FERTILIZER_PRICE
        orchard['fertilizer'] += 1
    else:
        s.check(crop in CROPS)
        if action == 'buy_seed':
            delta = -CROPS[crop]['seed_price']
            orchard['seeds'][crop] = orchard['seeds'].get(crop, 0) + 1
        else:
            s.check(count is not None and count <= orchard['stock'].get(crop, 0),
                    'ORCHARD_STOCK_CHANGED', 409)
            delta = CROPS[crop]['sale_price'] * count
            add_stock(orchard, crop, -count)
    money(profile, delta, 'orchard/' + action)
    s.save_profile(profile)
    s.put(RECORD, 'me', orchard)
    return dict(garden=home_view(orchard), coins=delta)


@endpoint('POST', '/garden/orchard/orders')
def deliver_order(body):
    today = day()
    s.check(body['day'] == today, 'DAY_CHANGED', 409)
    orchard, profile = state(), s.profile()
    work = activity(orchard, today)
    order = next((offer for offer in daily_offers(today) if offer['id'] == body['id']), None)
    s.check(order is not None, 'ORCHARD_ORDER_CHANGED', 409)
    s.check(order['id'] not in work['orders'], 'ORCHARD_ORDER_DONE', 409)
    s.check(all(orchard['stock'].get(crop, 0) >= qty for crop, qty in order['items'].items()),
            'ORCHARD_STOCK_CHANGED', 409)
    for crop, qty in order['items'].items():
        add_stock(orchard, crop, -qty)
    work['orders'].append(order['id'])
    orchard['activity'] = work
    money(profile, order['coins'], 'orchard/order')
    s.save_profile(profile)
    s.put(RECORD, 'me', orchard)
    return dict(garden=home_view(orchard), coins=order['coins'])


@endpoint('POST', '/garden/orchard/daily/claim')
def claim_daily(body):
    today = day()
    s.check(body['day'] == today, 'DAY_CHANGED', 409)
    orchard, profile = state(), s.profile()
    work = activity(orchard, today)
    s.check(not work['claimed'], 'ORCHARD_DAILY_CLAIMED', 409)
    s.check(work['planted'] and work['harvested'] and work['orders'], 'ORCHARD_DAILY_INCOMPLETE', 409)
    work['claimed'] = True
    orchard['activity'] = work
    orchard['fertilizer'] += DAILY_REWARD['fertilizer']
    money(profile, DAILY_REWARD['coins'], 'orchard/daily')
    s.save_profile(profile)
    s.put(RECORD, 'me', orchard)
    return dict(garden=home_view(orchard), reward=DAILY_REWARD)


@endpoint('POST', '/garden/orchard/invites')
def create_invite(body):
    current = s.get('orchard_invite_code', 'active')
    if current and current['expires_at'] > s.now():
        return current
    current = dict(id=s.uid(), expires_at=s.now() + INVITE_TTL)
    s.put('orchard_invite', current['id'], dict(current, owner=g.owner), owner=INVITES)
    return s.put('orchard_invite_code', 'active', current)


@endpoint('GET', '/garden/orchard/invites/{id}')
def invite_details(id):
    invite = active_invite(id)
    host = invite['owner']
    s.check(host != g.owner, 'ORCHARD_OWN_INVITE', 409)
    friend_id = s.digest(sorted((host, g.owner)))[:32]
    return dict(name=name(host), friend_id=friend_id if s.get(FRIEND, friend_id) else None)


@endpoint('POST', '/garden/orchard/invites/{id}/accept', related_owners=invite_owners)
def accept_invite(body, id):
    host = active_invite(id)['owner']
    s.check(host != g.owner, 'ORCHARD_OWN_INVITE', 409)
    friend_id = s.digest(sorted((host, g.owner)))[:32]
    s.put(FRIEND, friend_id, dict(id=friend_id, owner=host))
    s.put(FRIEND, friend_id, dict(id=friend_id, owner=g.owner), owner=host)
    return dict(id=friend_id, name=name(host))


@endpoint('GET', '/garden/orchard/friends/{id}')
def friend_orchard(id):
    owner = friend_owner(id)
    return view(state(owner), owner)


@endpoint('POST', '/garden/orchard/friends/{id}/remove', related_owners=friend_owners)
def remove_friend(body, id):
    owner = friend_owner(id)
    db.session.delete(s.row(FRIEND, id))
    db.session.delete(s.row(FRIEND, id, owner=owner))
    return dict(removed=True)


@endpoint('POST', '/garden/orchard/friends/{id}/plots', related_owners=friend_owners)
def friend_plot(body, id):
    owner = friend_owner(id)
    orchard = state(owner)
    row = plot_row(orchard, body)
    action = body['action']
    if action == 'steal':
        plot = plot_view(row, body['plot'], s.now())
        s.check(plot['status'] == 'ready', 'ORCHARD_NOT_READY', 409)
        s.check(plot['can_steal'], 'ORCHARD_STEAL_UNAVAILABLE', 409)
        row['stolen'] = True
        own = state()
        add_stock(own, row['crop'], 1)
        s.put(RECORD, 'me', own)
    else:
        tend(row, action)
    record_visit(orchard, action, CROPS[row['crop']]['name'])
    s.put(RECORD, 'me', orchard, owner=owner)
    return dict(friend=view(orchard, owner), garden=home_view(state()))
