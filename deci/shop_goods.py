"""Coin goods for the learner's kingfisher and personal revision cards."""
from . import store as s
from .accounts import day, money
from .api import endpoint

# Price is per pack. Loaned PLUS cosmetics have no permanent purchase price.
GOODS = [
    dict(id='mint', title='薄荷光环', category='frame', price=60, quantity=1),
    dict(id='aurora', title='极光光环', category='frame', price=None, quantity=1),
    dict(id='dawn', title='晨曦手帐', category='theme', price=120, quantity=1),
    dict(id='nightfall', title='星夜手帐', category='theme', price=None, quantity=1),
    dict(id='recall', title='回想卡', category='tool', price=18, quantity=3),
    dict(id='ball', title='翠鸟绒球', category='toy', price=8, quantity=1),
]


def looks(profile):
    selected = dict(profile.get('shop_looks', {}))
    if profile['member_until'] <= s.now():
        for item in GOODS:
            if item['price'] is None and selected.get(item['category']) == item['id']:
                selected.pop(item['category'])
    return selected


def details(item, p):
    permanent = item['category'] in ('frame', 'theme')
    count = s.get('shop_stock', item['id'], 0)
    loan = item['price'] is None
    return dict(item, permanent=permanent, count=count, plus_only=loan,
                usable=bool(count or (loan and p['member_until'] > s.now())),
                equipped=looks(p).get(item['category']) == item['id'])


def item_for(key):
    item = next((i for i in GOODS if i['id'] == key), None)
    s.check(item, 'NOT_FOUND', 404)
    return item


@endpoint('GET', '/shop/goods')
def goods():
    p = s.profile()
    return dict(items=[details(item, p) for item in GOODS], balance=p['balance'],
                member_until=p['member_until'], plus=p['member_until'] > s.now(),
                trial_used=bool(p['member_until']), looks=looks(p),
                toy_claimed=bool(s.get('shop_gift', day())))


@endpoint('POST', '/shop/goods/{id}/buy')
def buy(body, id):
    item = item_for(id)
    p = s.profile()
    entry = details(item, p)
    s.check(not entry['plus_only'], 'ENTITLEMENT_REQUIRED', 403)
    debit = 0
    if not (entry['permanent'] and entry['count']):
        debit = item['price']
        money(p, -debit, 'shop/' + id)
        s.put('shop_stock', id, entry['count'] + item['quantity'])
        s.save_profile(p)
    return dict(item=details(item, p), debit=debit, balance_after=p['balance'])


@endpoint('POST', '/shop/goods/{id}/use')
def use(body, id):
    item = item_for(id)
    p = s.profile()
    state = details(item, p)
    s.check(state['usable'], 'ENTITLEMENT_REQUIRED' if state['plus_only'] else 'NO_STOCK', 409)
    card = None
    if state['permanent']:
        p.setdefault('shop_looks', {})[item['category']] = id
        s.save_profile(p)
    else:
        if id == 'recall':
            words = sorted(s.records('word'), key=lambda w: (-w['misses'], w['sense_id']))
            s.check(words, 'NO_PRACTICE_WORDS', 409)
            index = s.get('shop_card_index', 'next', 0)
            word = words[index % len(words)]
            card = dict(en=word['en'], zh=word['zh'])
            s.put('shop_card_index', 'next', index + 1)
        s.put('shop_stock', id, state['count'] - 1)
    return dict(item=details(item, p), card=card)


@endpoint('POST', '/shop/plus/toy')
def toy_gift(body):
    p = s.profile()
    s.check(p['member_until'] > s.now(), 'ENTITLEMENT_REQUIRED', 403)
    today = day()
    if not s.get('shop_gift', today):
        s.put('shop_stock', 'ball', s.get('shop_stock', 'ball', 0) + 1)
        s.put('shop_gift', today, True)
    return dict(count=s.get('shop_stock', 'ball'))
