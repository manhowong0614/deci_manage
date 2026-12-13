"""Coin goods for learner cosmetics and practice tools."""
from io import BytesIO
from cryptography.fernet import InvalidToken
from flask import current_app, g, request, send_file, url_for
from itsdangerous import BadData
from . import store as s
from .accounts import day, money, paginate
from .api import api, endpoint
from .course_oss import digest, oss_transport
from .learned_textbook import has_recall_words, recall_words

# Price is per pack. Loaned PLUS cosmetics have no permanent purchase price.
SPELLING_CARD = 'spell_lens'
CATALOG_OWNER = 'catalog:shop'
GOODS = [
    dict(id='mint', title='薄荷光环', category='frame', price=60, quantity=1, description='给你的头像戴上薄荷绿光环。'),
    dict(id='sun_cap', title='晴空棒球帽', category='frame', price=80, quantity=1, description='给头像戴上一顶蓝色棒球帽。'),
    dict(id='bunny_ears', title='粉芽兔耳', category='frame', price=100, quantity=1, description='给头像换上一对粉色兔耳。'),
    dict(id='aurora', title='极光光环', category='frame', price=None, quantity=1, description='PLUS 有效时可佩戴的紫色光环。'),
    dict(id='forest_scout', title='森林斥候', category='frame', price=85, quantity=1, description='换上树叶斗篷的小得头像。'),
    dict(id='honey_bear', title='蜂蜜熊帽', category='frame', price=80, quantity=1, description='换上戴蜂蜜熊帽的小得头像。'),
    dict(id='rain_petal', title='雨后花瓣', category='frame', price=95, quantity=1, description='换上花瓣雨帽的小得头像。'),
    dict(id='stargazer', title='星空观察员', category='frame', price=110, quantity=1, description='换上戴星星夜帽的小得头像。'),
    dict(id='acorn_friend', title='橡果伙伴', category='frame', price=90, quantity=1, description='换上橡果贝雷帽的小得头像。'),
    dict(id='snow_scarf', title='雪日围巾', category='frame', price=100, quantity=1, description='换上戴暖暖围巾的小得头像。'),
    dict(id='dawn', title='晨曦手帐', category='theme', price=120, quantity=1, description='将页面和底部导航换成暖杏与蜜橙配色。'),
    dict(id='sky', title='晴空漫游', category='theme', price=90, quantity=1, description='将页面和底部导航换成晴空蓝与青柠配色。'),
    dict(id='nightfall', title='星夜手帐', category='theme', price=None, quantity=1, listed=False, description='PLUS 有效时可使用的紫色主题。'),
    dict(id='recall', title='回想卡', category='tool', price=18, quantity=3, description='抽取一个已练词，先回想，再揭晓词义。'),
    dict(id=SPELLING_CARD, title='拼写提示卡', category='tool', price=12, quantity=3, in_game='word-vault',
         description='在自由选练的单词密码门里查看前两个字母。'),
    dict(id='match_hint', title='配对罗盘', category='tool', price=18, quantity=3, in_game='match', description='在单词消消乐中标出一组还没消除的中英文卡片。'),
    dict(id='choice_hint', title='选项橡皮', category='tool', price=15, quantity=3, in_game='maze', description='在自由选练的选择题中划掉一个错误选项。'),
    dict(id='order_hint', title='排序路标', category='tool', price=18, quantity=3, in_game='blocks', description='在自由选练的排序题中找出第一块词片。'),
    dict(id='answer_retry', title='再试券', category='tool', price=15, quantity=3, in_game='maze', description='自由选练答错时，可在查看答案前重答一次。'),
    dict(id='ball', title='翠鸟绒球', category='toy', price=8, quantity=1, listed=False),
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
    spend_tool(SPELLING_CARD)


def spend_tool(id):
    count = s.get('shop_stock', id, 0)
    s.check(count > 0, 'NO_STOCK', 409)
    s.put('shop_stock', id, count - 1)
    return count - 1


def art_url(id):
    media = s.get('shop_art', id, owner=CATALOG_OWNER) if id else None
    return url_for('deci_api.shop_art', id=id, rev=media['sha256'][:12]) if media else None


def avatar_view(id):
    default = next((item['title'] for item in GOODS if item['id'] == id and item['category'] == 'frame'), None)
    offer = s.get('shop_offer', id, {}, owner=CATALOG_OWNER) if default else {}
    return dict(avatar_url=art_url(id), avatar_title=offer.get('title', default))


@api.get('/shop/art/<id>')
def shop_art(id):
    s.check(any(item['id'] == id and item.get('listed', True) for item in GOODS), 'NOT_FOUND', 404)
    media = s.get('shop_art', id, owner=CATALOG_OWNER)
    s.check(media, 'NOT_FOUND', 404)
    try:
        data = oss_transport().read(media['oss_key'], media['size'])
        if digest(data) != media['sha256']:
            raise ValueError('Shop image checksum mismatch')
    except Exception as error:
        current_app.logger.warning('Shop OSS read failed (%s)', type(error).__name__)
        raise s.Failure('SHOP_ART_UNAVAILABLE', 503) from None
    return send_file(BytesIO(data), mimetype=media['mime'], etag=media['sha256'], conditional=True, max_age=86400)


def details(item, p, *, has_words=True):
    permanent = item['category'] in ('frame', 'theme')
    count = s.get('shop_stock', item['id'], 0)
    loan = item['price'] is None
    enabled = item['enabled']
    equipped = looks(p).get(item['category']) == item['id']
    loan_available = loan and p['member_until'] > s.now() and (equipped or enabled and item.get('listed', True))
    return dict(item, permanent=permanent, count=count, plus_only=loan, image_url=art_url(item['id']),
                usable=has_words and bool(count or loan_available),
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
    return dict(items=[item for item in entries if (item.get('listed', True) and item['enabled']) or item['count'] or item['equipped']], balance=p['balance'],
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


@endpoint('GET', '/shop/tools')
def tools_stock():
    stock = {item['id']: s.get('shop_stock', item['id'], 0) for item in GOODS if item.get('in_game')}
    if round_id := request.args.get('round_id'):
        stock['match_active'] = s.get('shop_match_hint', round_id, [])
    return stock


def use_match_compass(ticket):
    from .textbook_games import signed_match_board

    board = signed_match_board(ticket)
    cleared = set(board['cleared'])
    active = s.get('shop_match_hint', board['id'], [])
    if active and not cleared.intersection(active):
        return dict(hint=active, count=s.get('shop_stock', 'match_hint', 0))
    pair = next((pair for pair in board['pairs'] if pair['en'] not in cleared), None)
    s.check(pair, 'TOOL_UNAVAILABLE', 409)
    hint = [pair['en'], pair['zh']]
    previous = s.get('shop_tool_use', s.digest(['match_hint', [board['id'], board['cleared']]]))
    count = s.get('shop_stock', 'match_hint', 0) if previous else spend_tool('match_hint')
    s.put('shop_match_hint', board['id'], hint)
    return dict(hint=hint, count=count)


@endpoint('POST', '/shop/tools/{id}')
def use_in_game(body, id):
    from .textbook_games import LIMITED_GAMES, checked_ticket, signer

    ticket = body['ticket']
    if id == 'match_hint':
        return use_match_compass(ticket)
    hint = None
    try:
        item, content = checked_ticket(ticket)
        if item['g'] in LIMITED_GAMES:
            s.check(item.get('owner') == s.digest(g.owner), 'ACCOUNT_ROUND_REQUIRED', 403)
        required_kind = {SPELLING_CARD: 'typed', 'choice_hint': 'choice', 'order_hint': 'order'}.get(id)
        if required_kind and content.get('kind') == required_kind:
            hint = content['hint']
        if id == 'answer_retry' and content.get('kind') in ('typed', 'choice', 'order', 'mark'):
            proof = signer().loads(body.get('proof', ''), max_age=3600)
            if proof == ['retry', s.digest(ticket)]:
                hint = True
    except (BadData, InvalidToken, ValueError):
        raise s.Failure('TOOL_UNAVAILABLE', 409) from None
    s.check(hint is not None, 'TOOL_UNAVAILABLE', 409)
    use_id = s.digest([id, ticket])
    s.check(not s.get('shop_tool_use', use_id), 'TOOL_ALREADY_USED', 409)
    count = spend_tool(id)
    s.put('shop_tool_use', use_id, True)
    return dict(hint=hint, count=count)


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
