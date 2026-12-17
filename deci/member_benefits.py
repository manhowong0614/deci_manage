"""Student entitlements, with read-only access for an approved guardian."""
from datetime import date, timedelta

from flask import request

from . import family, shop_goods, spaced_cards, store as s
from .api import endpoint
from .course_missions import limits
from .course_route import COINS
from .learning_activity import EVENT, checkin_coins, day
from .textbook_games import ENGLISH
from .weekly_report import numbers


def benefits(now):
    basic = dict(member_until=0)
    plus = dict(member_until=now + 60)
    base, extra = limits(basic), limits(plus)
    frame = shop_goods.item_for('aurora')
    return dict(practice=[base['practice'], extra['practice']], direct=[base['direct'], extra['direct']],
                checkpoint=[COINS, 2 * COINS], checkin=[checkin_coins(p, now) for p in (basic, plus)],
                frame=frame['title'] if frame['enabled'] and frame.get('listed', True) else None)


def trends(owner, today):
    first = today - timedelta(days=27)
    rows = family.range_rows(EVENT, owner, first, today)
    recalls = family.range_rows('recall_evidence', owner, first, today)
    weeks = []
    for i in range(4):
        start = first + timedelta(days=7*i)
        low, high = start.isoformat(), (start + timedelta(days=6)).isoformat()
        activity = [row for row in rows if low <= row['day'] <= high]
        samples = [row for row in recalls if low <= row['day'] <= high]
        weeks.append(dict(start=low, end=high, active=len({row['day'] for row in activity}),
                          recall_total=len(samples), recall_correct=sum(r['correct'] for r in samples),
                          **numbers(activity)))
    return weeks


def keep_examples(game, answers):
    """Keep a bounded set from free practice without changing the spaced review schedule."""
    if game in ('sound-scout', 'listen-order', 'meaning-switch'):
        return
    samples = {item['en'].casefold(): item for item in s.get('coach_examples', 'recent', [])}
    for answer in answers:
        en, zh = answer['line'], answer.get('meaning')
        if ENGLISH.fullmatch(en) and zh and zh.strip():
            samples.pop(en.casefold(), None)
            samples[en.casefold()] = dict(en=en, zh=zh, weak=not answer['correct'], at=s.now())
    s.put('coach_examples', 'recent', list(samples.values())[-32:])


def practice_cards(owner, now):
    # Use the exact classroom sense, never assemble a translation from unrelated records.
    candidates = [(item['weak'], False, item['at'], item['en'], item['zh'])
                  for item in s.get('coach_examples', 'recent', [], owner=owner)]
    for card in s.records(spaced_cards.CARD, owner=owner):
        weak = card['step'] < 0 or bool(card['lapses']) or not card['seen_correct']
        candidates.append((weak, card['due_at'] <= now, card['seen_at'], card['en'], card['zh']))
    for word in s.records('word', owner=owner):
        if word.get('misses'):
            candidates.append((True, bool(word.get('wrong')), word.get('last_at') or 0,
                               word.get('en') or '', word.get('zh') or ''))
    cards, seen = [], set()
    for weak, due, _, en, zh in sorted(candidates, reverse=True):
        if not ENGLISH.fullmatch(en) or not zh.strip() or en.casefold() in seen:
            continue
        seen.add(en.casefold())
        cards.append(dict(en=en, zh=zh, weak=weak))
        if len(cards) == 5:
            break
    return cards


@endpoint('GET', '/me/privileges')
def member_privileges():
    identifier = family.me()
    guardian = 'child' in request.args
    if guardian:
        identifier = request.args.get('child', type=int)
        s.check(identifier and 0 < identifier < 2**31 and len(request.args.getlist('child')) == 1)
        family.authorized(identifier)
    owner = family.account(identifier)
    until = s.profile(owner)['member_until']
    now = s.now()
    active = until > now
    result = dict(learner_id=identifier, nickname=family.nickname(identifier), guardian=guardian,
                  plus=active, member_until=until, server_time=now, benefits=benefits(now))
    if active:
        result.update(weeks=trends(owner, date.fromisoformat(day(now))), cards=practice_cards(owner, now))
    return result
