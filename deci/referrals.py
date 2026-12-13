"""Registration invitations and wallet credits."""
import re

from flask import g

from . import store as s
from .accounts import money
from .api import endpoint

DIRECTORY = 'referral:codes'
INVITER_COINS = 20
NEW_COINS = 10


def reward_registration(code, owner):
    if not code or not re.fullmatch(r'[a-f0-9]{32}', code):
        return
    inviter = s.get('referral_code', code, owner=DIRECTORY)
    if not inviter or inviter == owner:
        return
    s.lock(inviter)
    if s.get('referral_credit', 'signup', owner=owner):
        return
    for account, coins, role in ((inviter, INVITER_COINS, 'inviter'), (owner, NEW_COINS, 'new')):
        profile = s.profile(account)
        money(profile, coins, 'referral:'+role, owner=account)
        s.put('profile', 'me', profile, owner=account)
    receipt = dict(at=s.now(), coins=INVITER_COINS)
    s.put('referral_credit', 'signup', dict(receipt, coins=NEW_COINS), owner=owner)
    s.put('referral_earned', owner, receipt, owner=inviter)


@endpoint('GET', '/referrals')
def referral_overview():
    earned = s.records('referral_earned')
    return dict(code=s.get('referral_share', 'current'), count=len(earned),
                coins=sum(item['coins'] for item in earned), inviter_reward=INVITER_COINS,
                new_reward=NEW_COINS, welcome=s.get('referral_credit', 'signup'))


@endpoint('POST', '/referrals/share')
def referral_create_code(body):
    code = s.get('referral_share', 'current')
    if not code:
        code = s.uid()
        s.put('referral_code', code, g.owner, owner=DIRECTORY)
        s.put('referral_share', 'current', code)
    return dict(code=code)
