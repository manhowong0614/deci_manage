"""Two-party family consent. Read only the selected learner's aggregate evidence."""
from datetime import date, timedelta
import hmac
import secrets

from flask import g, request

from ext import db
from . import store as s
from .api import api, endpoint
from .identity import Learner
from .learning_activity import day, EVENT
from .membership import ALPHABET
from .weekly_report import numbers, read

BUDGET = dict(free='只考虑免费', low='1–9 元', mid='10–19 元', high='20–29 元', more='30 元及以上')


@api.after_request
def private_family_data(response):
    if request.path.startswith(('/deci/v1/family', '/deci/v1/teaching', '/deci/v1/me/privileges')):
        response.cache_control.no_store = True
    return response


def account(identifier):
    return f'learner:{identifier}'


def me():
    return int(g.owner.split(':')[1])


def active(link):
    return link and (link['state'] == 'approved' or link['expires'] > s.now())


def links():
    return [item for item in s.records('family_link') if active(item)]


def save(link):
    for identifier, peer in ((link['child'], link['parent']), (link['parent'], link['child'])):
        s.put('family_link', peer, link, owner=account(identifier))


def child_owner(body):
    return [account(body['child'])]


def authorized(child):
    link = s.get('family_link', child)
    s.check(link and link['parent'] == me() and link['state'] == 'approved', 'FAMILY_DENIED', 403)
    return link


def nickname(identifier):
    learner = db.session.get(Learner, identifier)
    return learner.nickname if learner else '已停用账号'


def range_rows(kind, owner, first, today):
    return read(kind, 'day', first.isoformat(), (today + timedelta(days=1)).isoformat(), numeric=False, owner=owner)


def evidence(owner, detail=True):
    today = date.fromisoformat(day())
    start = today - timedelta(days=6)
    first = start.isoformat()
    rows = range_rows(EVENT, owner, start - timedelta(days=7), today)
    current = [r for r in rows if r['day'] >= first]
    prior = [r for r in rows if r['day'] < first]
    days = []
    for offset in range(7):
        label = (start + timedelta(days=offset)).isoformat()
        days.append(dict(day=label, **numbers([r for r in current if r['day'] == label])))
    recalls = range_rows('recall_evidence', owner, start, today)
    weak = {r['word'] for r in recalls if not r['correct']}
    confirmed = {r['word'] for r in recalls if r['confirmed']} - weak
    objective = sum(1 for r in recalls if r['correct'])
    if weak:
        tip = '先看错词，遮住答案让孩子试一遍，隔天再回到教材复测。'
    elif recalls:
        tip = '今天选一个复测答对的词，让孩子换个句子说一说。'
    elif current:
        tip = '完成一关后，隔天去教材复习做一次到期复测，看看还能记住哪些词。'
    else:
        tip = '一起选好正在学的教材，先完成一局喜欢的游戏。'
    result = dict(start=first, end=today.isoformat(), **numbers(current),
                  days=days, active=sum(bool(r['observed']) for r in days),
                  previous_active=len({r['day'] for r in prior}), goal=s.get('family_goal', 'week', 4, owner=owner),
                  recall_total=len(recalls), recall_correct=objective, confirmed=len(confirmed),
                  weak_count=len(weak), tip=tip)
    if detail:
        result.update(prior=numbers(prior), weak=sorted(weak)[:6], examples=sorted(
            recalls, key=lambda r: (r['day'], r['gap']), reverse=True)[:6])
    return result


@endpoint('GET', '/family')
def family_home():
    family = []
    for link in links():
        peer = link['parent'] if link['child'] == me() else link['child']
        family.append(dict(link, peer=peer, nickname=nickname(peer) if link['state'] == 'approved' else '等待双方核对'))
    return dict(id=me(), links=family, study=evidence(g.owner), server_time=s.now())


@endpoint('POST', '/family/code')
def family_code(body):
    code = ''.join(secrets.choice(ALPHABET) for _ in range(10))
    expires = s.now() + 600
    s.put('family_token', 'current', dict(digest=s.digest(code), expires=expires))
    return dict(child=me(), code=code, expires=expires)


@endpoint('POST', '/family/join', related_owners=child_owner)
def family_join(body):
    child = body['child']
    owner = account(child)
    token = s.get('family_token', 'current', owner=owner)
    s.check(token and token['expires'] > s.now() and
            hmac.compare_digest(token['digest'], s.digest(body['code'].upper().strip())), 'FAMILY_CODE')
    s.check(child != me() and not active(s.get('family_link', child)), 'FAMILY_LINK', 409)
    s.check(sum(r['parent'] == me() for r in links()) < 6 and
            sum(r['child'] == child and active(r) for r in s.records('family_link', owner=owner)) < 2,
            'FAMILY_LIMIT', 409)
    link = dict(id=s.uid(), child=child, parent=me(), state='pending', expires=s.now()+600)
    save(link)
    s.put('family_token', 'current', None, owner=owner)
    return dict(state=link['state'])


@endpoint('POST', '/family/link', related_owners=lambda body: [account(body['peer'])])
def family_link(body):
    peer = body['peer']
    link = s.get('family_link', peer)
    s.check(active(link) and link['id'] == body['link'], 'FAMILY_DENIED', 403)
    if body['action'] == 'approve':
        s.check(me() == link['child'] and link['state'] == 'pending', 'FAMILY_DENIED', 403)
        link.update(state='approved', approved_at=s.now())
        save(link)
    else:
        db.session.delete(s.row('family_link', peer))
        db.session.delete(s.row('family_link', me(), owner=account(peer)))
        row = s.row('family_interest', link['child'], owner=account(link['parent']))
        if row:
            db.session.delete(row)
    s.log_event('family_' + body['action'], link=link['id'])
    return dict(ok=True)


@endpoint('GET', '/family/report')
def child_report():
    from .family_orders import offers
    identifier = request.args.get('child', type=int)
    s.check(identifier and 0 < identifier < 2**31)
    authorized(identifier)
    owner = account(identifier)
    until = s.profile(owner)['member_until']
    plus = until > s.now()
    budget = s.get('family_interest', identifier, {}).get('budget')
    return dict(id=identifier, nickname=nickname(identifier), member_until=until, plus=plus,
                study=evidence(owner, detail=plus), offers=offers(identifier),
                budget=BUDGET.get(budget), budgets=[dict(id=k, label=v) for k, v in BUDGET.items()])


@endpoint('POST', '/family/goal', related_owners=child_owner)
def family_goal(body):
    authorized(body['child'])
    s.put('family_goal', 'week', body['days'], owner=account(body['child']))
    return dict(days=body['days'])


@endpoint('POST', '/family/interest', related_owners=child_owner)
def family_interest(body):
    authorized(body['child'])
    budget = body['budget']
    if budget != 'withdraw':
        s.put('family_interest', body['child'], dict(child=body['child'], budget=budget, at=s.now()))
    else:
        row = s.row('family_interest', body['child'])
        if row:
            db.session.delete(row)
    return dict(budget=BUDGET.get(budget))
