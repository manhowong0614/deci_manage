"""Idempotent learning-day awards and privacy-minimal learning events."""

from datetime import datetime
from zoneinfo import ZoneInfo

from . import store as s

ZONE = ZoneInfo("Asia/Shanghai")
EVENT = "learning_completion"
CHECKIN_XP = 3
RATED = ("correct", "incorrect")


def day(at=None):
    return datetime.fromtimestamp(s.now() if at is None else at, ZONE).date().isoformat()


def checkin_coins(profile, at):
    return 6 if profile.get("member_until", 0) > at else 3


def award_attendance(profile, current, source, at):
    """Caller owns the learner write lock and commits wallet, progression and receipt together."""
    from .accounts import money

    previous = s.get("attendance", current)
    if previous:
        return dict(previous, new=False)
    coins = checkin_coins(profile, at)
    money(profile, coins, "checkin/" + current)
    profile["xp"] += CHECKIN_XP
    receipt = dict(
        day=current,
        coins_awarded=coins,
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


def stamp_event(profile, source, ref, at, *, correct, total, observed, book_id=None):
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
    return award_attendance(profile, current, source, at)


def revise_animal_event(round_):
    key = [animal_source(round_), round_["id"]]
    event = s.get(EVENT, key)
    if event:
        s.put(EVENT, key, dict(event, **animal_attempts(round_)))


def client_reward(profile, earned):
    from .exchange import next_exchange

    return dict(earned=earned, balance=profile["balance"], next=next_exchange(profile["balance"]))
