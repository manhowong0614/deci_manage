"""Internal checkout exercise only. There is no live merchant or charge endpoint."""
from flask import current_app, g

from ext import db
from . import store as s
from .api import endpoint
from .family import account, authorized, child_owner, me
from .membership import DAY

# Illustrative values in fen, never returned to regular accounts.
PLANS = {'month': ('30 天', 30, 1900), 'quarter': ('90 天', 90, 4900), 'year': ('365 天', 365, 14900)}
STATES = dict(pending='待模拟支付', expired='已超时', cancelled='已取消', paid='已模拟开通',
              reviewing='申请退款中', refunded='已模拟退款')
KIND = 'family_order'


def test_owners():
    ids = current_app.config.get('DECI_FAMILY_TEST_IDS', '').split(',')
    return {account(int(i)) for i in ids if i.strip().isascii() and i.strip().isdigit()}


def offers(child):
    if not {g.owner, account(child)} <= test_owners():
        return []
    return [dict(id=k, label=label, days=days, amount=amount) for k, (label, days, amount) in PLANS.items()]


def state(row):
    return 'expired' if row['status'] == 'pending' and row['expires'] <= s.now() else row['status']


def receipt(row):
    status = state(row)
    return dict(row, status=status, label=STATES[status])


def update(row, status):
    row.update(status=status, updated=s.now())
    s.put(KIND, row['id'], row, owner=account(row['parent']))
    return receipt(row)


@endpoint('GET', '/family/orders')
def family_orders():
    records = sorted(s.records(KIND), key=lambda row: (row['created'], row['id']), reverse=True)
    return dict(orders=[receipt(row) for row in records], sandbox=True, sales=False)


@endpoint('POST', '/family/orders', related_owners=child_owner)
def create_order(body):
    child = body['child']
    link = authorized(child)
    s.check(offers(child), 'ORDER_DISABLED', 403)
    plan = body['plan']
    _, days, amount = PLANS[plan]
    s.check(body['amount'] == amount, 'ORDER_CHANGED', 409)
    for row in s.records(KIND):
        if row['child'] != child or state(row) != 'pending':
            continue
        if row['plan'] == plan and row['link'] == link['id'] and row['amount'] == amount:
            return receipt(row)
        update(row, 'cancelled')
    order = dict(id=s.uid(), parent=me(), child=child, link=link['id'], plan=plan, amount=amount,
                 days=days, created=s.now(), expires=s.now()+900, sandbox=True)
    return update(order, 'pending')


def order_owners(body):
    row = s.get(KIND, body['order'])
    return [account(row['child'])] if row else []


def fulfill(row):
    link = authorized(row['child'])
    s.check(offers(row['child']), 'ORDER_DISABLED', 403)
    _, days, price = PLANS[row['plan']]
    s.check(row['link'] == link['id'] and row['amount'] == price and row['days'] == days,
            'ORDER_CHANGED', 409)
    owner = account(row['child'])
    profile = s.profile(owner)
    start = max(s.now(), profile['member_until'])
    end = start + DAY*days
    profile['member_until'] = end
    s.put('profile', 'me', profile, owner=owner)
    s.put('sandbox_grant', row['id'], dict(id=row['id'], start=start, end=end), owner=owner)
    row.update(paid_at=s.now(), valid_from=start, valid_until=end, transaction=s.uid())
    return update(row, 'paid')


@endpoint('POST', '/family/orders/action', related_owners=order_owners)
def order_action(body):
    row = s.get(KIND, body['order'])
    s.check(row and row['sandbox'], 'NOT_FOUND', 404)
    action = body['action']
    status = state(row)
    if action == 'refund':
        s.check(status in ('paid', 'reviewing'), 'ORDER_CHANGED', 409)
        return update(row, 'reviewing') if status == 'paid' else receipt(row)
    if action == 'simulate' and status == 'paid':
        return receipt(row)
    s.check(status == 'pending', 'ORDER_CHANGED', 409)
    return update(row, 'cancelled') if action == 'cancel' else fulfill(row)


def review_refund(parent, identifier, decision, note):
    """The admin route commits the refund, entitlement correction and audit atomically."""
    payer = account(parent)
    order = s.get(KIND, identifier, owner=payer)
    s.check(order and order['sandbox'], 'NOT_FOUND', 404)
    owner = account(order['child'])
    db.session.rollback()
    for key in sorted([payer, owner]):
        s.lock(key)
    row = s.get(KIND, identifier, owner=payer)
    s.check(row['status'] == 'reviewing' and decision in ('approve','reject'), 'ORDER_CHANGED', 409)
    row.update(note=note, reviewed_at=s.now())
    if decision == 'reject':
        return update(row, 'paid')
    grant = s.get('sandbox_grant', identifier, owner=owner)
    profile = s.profile(owner)
    # Remove only the remaining interval. Shift later renewals without touching prior trial time.
    remaining = max(0, grant['end'] - max(s.now(), grant['start']))
    if remaining:
        s.check(profile['member_until'] >= grant['end'], 'ORDER_CHANGED', 409)
        profile['member_until'] -= remaining
        s.put('profile', 'me', profile, owner=owner)
        for other in s.records('sandbox_grant', owner=owner):
            if other['start'] >= grant['end']:
                other.update(start=other['start']-remaining, end=other['end']-remaining)
                s.put('sandbox_grant', other['id'], other, owner=owner)
    db.session.delete(s.row('sandbox_grant', identifier, owner=owner))
    row.update(refunded_at=s.now(), revoked_seconds=remaining)
    return update(row, 'refunded')
