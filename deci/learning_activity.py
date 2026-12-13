"""Idempotent learning-day awards and privacy-minimal learning events."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import store as s

ZONE = ZoneInfo("Asia/Shanghai")
EVENT = "learning_completion"
CHECKIN_XP = 3
STREAK_BONUSES = {3: 5, 7: 12, 14: 25}
RATED = ("correct", "incorrect")


def day(at=None):
    return datetime.fromtimestamp(s.now() if at is None else at, ZONE).date().isoformat()


def checkin_coins(profile, at):
    return 6 if profile.get("member_until", 0) > at else 3


def attendance_days():
    return {receipt['day'] for receipt in s.records('attendance')}


def streak_from(days, last):
    count = 0
    while last.isoformat() in days:
        count += 1
        last -= timedelta(days=1)
    return count


def attendance_progress(current, claimed):
    today = date.fromisoformat(current)
    days = attendance_days()
    streak = streak_from(days, today if claimed else today-timedelta(days=1))
    dates = [(today-timedelta(days=offset)).isoformat() for offset in range(6,-1,-1)]
    return dict(streak=streak, calendar=[dict(day=d,label=d[5:].replace('-','/'),checked=d in days,today=d==current) for d in dates],
                milestones=[dict(days=n,coins=coins,reached=streak>=n) for n,coins in STREAK_BONUSES.items()])


def award_attendance(profile, current, source, at):
    """Caller owns the learner write lock and commits wallet, progression and receipt together."""
    from .accounts import money

    previous = s.get("attendance", current)
    if previous:
        return dict(previous, new=False)
    coins = checkin_coins(profile, at)
    streak = 1 + streak_from(attendance_days(), date.fromisoformat(current)-timedelta(days=1))
    bonus = STREAK_BONUSES.get(streak, 0)
    money(profile, coins, "checkin/" + current)
    if bonus:
        money(profile, bonus, 'checkin/streak/' + current)
    profile["xp"] += CHECKIN_XP
    receipt = dict(
        day=current,
        coins_awarded=coins,
        bonus_coins=bonus,
        streak_days=streak,
        xp_awarded=CHECKIN_XP,
        reward_kind="xp",
        xp_after=profile["xp"],
        entry_id=s.uid(),
        source=source,
        at=at,
    )
    s.put("attendance", current, receipt)
    return dict(receipt, new=True)


def animal_attempts(round_):
    graded = [item for item in round_["items"] if item.get("first") in RATED and not item.get("first_assisted")]
    pending = [
        item for item in round_["items"] if item.get("first") == "pending_review" and not item.get("first_assisted")
    ]
    oral = [
        item
        for item in round_["items"]
        if round_.get("scoring") == "completion"
        and item.get("completed")
        and not item.get("assisted")
        and item.get("clips")
    ]
    return dict(
        correct=sum(i["first"] == "correct" for i in graded),
        total=len(graded),
        observed=len(graded) + len(pending) + len(oral),
        book_id=round_["book_id"],
    )


def animal_source(round_):
    return "review" if round_["source"] in ("review", "mistakes") else "textbook"


def stamp_event(profile, source, ref, at, *, correct, total, observed, book_id=None, auto_attendance=True):
    if observed <= 0:
        return None
    key = [source, ref]
    if s.get(EVENT, key):
        return None
    current = day(at)
    s.put(
        EVENT,
        key,
        dict(
            id=ref, source=source, day=current, at=at, correct=correct, total=total, observed=observed, book_id=book_id
        ),
    )
    s.put("practiced", current, True)
    if auto_attendance:
        return award_attendance(profile, current, source, at)


def revise_animal_event(round_):
    key = [animal_source(round_), round_["id"]]
    event = s.get(EVENT, key)
    if event:
        s.put(EVENT, key, dict(event, **animal_attempts(round_)))


def client_reward(profile, earned):
    from .exchange import next_exchange

    return dict(earned=earned, balance=profile["balance"], next=next_exchange(profile["balance"]))
