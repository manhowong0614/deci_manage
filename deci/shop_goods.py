"""Coin goods for learner cosmetics and practice tools."""
from flask import request
from . import store as s
from .accounts import day, money, paginate
from .api import endpoint
from .learned_textbook import has_recall_words, recall_words

# Price is per pack. Loaned PLUS cosmetics have no permanent purchase price.
SPELLING_CARD = 'spell_lens'
CATALOG_OWNER = 'catalog:shop'
GOODS = [
    dict(id='mint', title='薄荷光环', category='frame', price=60, quantity=1, description='给你的头像戴上薄荷绿光环。'),
    dict(id='sun_cap', title='晴空棒球帽', category='frame', price=80, quantity=1, description='给头像戴上一顶蓝色棒球帽。'),
    dict(id='bunny_ears', title='粉芽兔耳', category='frame', price=100, quantity=1, description='给头像换上一对粉色兔耳。'),
    dict(id='aurora', title='极光光环', category='frame', price=None, quantity=1, description='PLUS 有效时可佩戴的紫色光环。'),
    dict(id='dawn', title='晨曦手帐', category='theme', price=120, quantity=1, description='将页面和底部导航换成暖杏与蜜橙配色。'),
    dict(id='sky', title='晴空漫游', category='theme', price=90, quantity=1, description='将页面和底部导航换成晴空蓝与青柠配色。'),
    dict(id='nightfall', title='星夜手帐', category='theme', price=None, quantity=1, description='PLUS 有效时可使用的紫色主题。'),
    dict(id='recall', title='回想卡', category='tool', price=18, quantity=3, description='抽取一个已练词，先回想，再揭晓词义。'),
    dict(id=SPELLING_CARD, title='拼写提示卡', category='tool', price=12, quantity=3, in_game=True,
         description='在自由训练的拼写玩法中补出前两个缺失字母。仅用于首答前、至少还有三个可提示字母的题，不计独立首答，不用于地图。'),
    dict(id='ball', title='翠鸟绒球', category='toy', price=8, quantity=1),
]


def catalog():
    saved = {row['id']: row for row in s.records('shop_offer', owner=CATALOG_OWNER)}
    return [dict(item, enabled=True) | saved.get(item['id'], {}) for item in GOODS]


def configure(id, *, title, price, quantity, enabled):
    base = next((item for item in GOODS if item['id'] == id and item['category'] != 'toy'), None)
    s.check(base, 'NOT_FOUND', 404)
    s.check(isinstance(title, str) and 1 <= len(title.strip()) <= 25 and type(enabled) is bool)
    s.check(price is None if base['price'] is None else type(price) is int and 1 <= price <= 99999)
    s.check(type(quantity) is int and 1 <= quantity <= (99 if base['category'] == 'tool' else 1))
    s.lock(CATALOG_OWNER)
    s.put('shop_offer', id, dict(id=id, title=title.strip(), price=price, quantity=quantity, enabled=enabled), owner=CATALOG_OWNER)


def looks(profile):
    selected = dict(profile.get('shop_looks', {}))
    if profile['member_until'] <= s.now():
        for item in GOODS:
            if item['price'] is None and selected.get(item['category']) == item['id']:
                selected.pop(item['category'])
    return selected


def spelling_stock():
    return s.get('shop_stock', SPELLING_CARD, 0)


def spend_spelling_card():
    count = spelling_stock()
    s.check(count > 0, 'NO_STOCK', 409)
    s.put('shop_stock', SPELLING_CARD, count - 1)


def details(item, p, *, has_words=True):
    permanent = item['category'] in ('frame', 'theme')
    count = s.get('shop_stock', item['id'], 0)
    loan = item['price'] is None
    enabled = item['enabled']
    equipped = looks(p).get(item['category']) == item['id']
    return dict(item, permanent=permanent, count=count, plus_only=loan,
                usable=has_words and bool(count or (loan and p['member_until'] > s.now() and (enabled or equipped))),
                purchase_blocked_reason='UNAVAILABLE' if not enabled else None if has_words else 'NO_PRACTICE_WORDS',
                equipped=equipped)


def item_for(key):
    item = next((i for i in catalog() if i['id'] == key), None)
    s.check(item, 'NOT_FOUND', 404)
    return item


@endpoint('GET', '/shop/goods')
def goods():
    p = s.profile()
    has_words = has_recall_words()
    entries = [details(item, p, has_words=item['id'] != 'recall' or has_words) for item in catalog()]
    return dict(items=[item for item in entries if item['enabled'] or item['count'] or item['equipped']], balance=p['balance'],
                member_until=p['member_until'], plus=p['member_until'] > s.now(),
                trial_used=bool(p['member_until']), looks=looks(p),
                toy_claimed=bool(s.get('shop_gift', day())))


@endpoint('POST', '/shop/goods/{id}/buy')
def buy(body, id):
    item = item_for(id)
    p = s.profile()
    entry = details(item, p)
    s.check(not entry['plus_only'], 'ENTITLEMENT_REQUIRED', 403)
    s.check(item['enabled'], 'OFFER_UNAVAILABLE', 409)
    if body:
        s.check((body.get('price'), body.get('quantity')) == (item['price'], item['quantity']), 'OFFER_CHANGED', 409)
    if id == 'recall':
        s.check(has_recall_words(), 'NO_PRACTICE_WORDS', 409)
    debit = 0
    if not (entry['permanent'] and entry['count']):
        debit = item['price']
        money(p, -debit, 'shop/' + id)
        s.put('shop_stock', id, entry['count'] + item['quantity'])
        s.save_profile(p)
        identifier = s.digest(request.headers['Idempotency-Key'])
        s.put('shop_purchase', identifier,
              dict(id=identifier, item=id, title=item['title'], category=item['category'],
                   debit=debit, quantity=item['quantity'], balance_after=p['balance'], at=s.now()))
    return dict(item=details(item, p), debit=debit, balance_after=p['balance'])


@endpoint('GET', '/shop/purchases')
def purchases():
    return paginate(s.records('shop_purchase'), lambda item: (item['at'], item['id']), reverse=True)


@endpoint('POST', '/shop/goods/{id}/use')
def use(body, id):
    item = item_for(id)
    s.check(not item.get('in_game'), 'USE_IN_GAME', 409)
    p = s.profile()
    state = details(item, p)
    s.check(state['usable'], 'ENTITLEMENT_REQUIRED' if state['plus_only'] else 'NO_STOCK', 409)
    card = None
    if state['permanent']:
        p.setdefault('shop_looks', {})[item['category']] = id
        s.save_profile(p)
    else:
        if id == 'recall':
            words = recall_words()
            s.check(words, 'NO_PRACTICE_WORDS', 409)
            index = s.get('shop_card_index', 'next', 0)
            card = words[index % len(words)]
            s.put('shop_card_index', 'next', index + 1)
        s.put('shop_stock', id, state['count'] - 1)
    return dict(item=details(item, p), card=card)


@endpoint('POST', '/shop/goods/{id}/remove')
def remove_look(body, id):
    item = item_for(id)
    s.check(item['category'] in ('frame', 'theme'))
    p = s.profile()
    selected = p.get('shop_looks', {})
    if selected.get(item['category']) == id:
        selected.pop(item['category'])
        s.save_profile(p)
    return dict(looks=looks(p))


@endpoint('POST', '/shop/plus/toy')
def toy_gift(body):
    p = s.profile()
    s.check(p['member_until'] > s.now(), 'ENTITLEMENT_REQUIRED', 403)
    today = day()
    if not s.get('shop_gift', today):
        s.put('shop_stock', 'ball', s.get('shop_stock', 'ball', 0) + 1)
        s.put('shop_gift', today, True)
    return dict(count=s.get('shop_stock', 'ball'))
