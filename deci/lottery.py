"""One free daily wheel draw with atomic coin settlement."""

from datetime import date, datetime, time, timedelta
from secrets import randbelow

from . import store as s
from .accounts import day, money
from .api import endpoint
from .challenge_progress import ZONE

ODDS_VERSION = "wheel-1"
DRAW_KIND = "lottery_draw"
SCALE = 10_000
# Keep the display order clockwise from twelve o'clock. Angles are visual only.
PRIZES = (
    dict(id="coins-6", coins=6, chance_bp=4000, color="#ffae1b"),
    dict(id="coins-10", coins=10, chance_bp=3000, color="#4869f6"),
    dict(id="coins-16", coins=16, chance_bp=2000, color="#fb89b2"),
    dict(id="coins-30", coins=30, chance_bp=800, color="#2dc98d"),
    dict(id="coins-60", coins=60, chance_bp=200, color="#a167f6"),
)
assert sum(prize["chance_bp"] for prize in PRIZES) == SCALE


def select_prize(ticket):
    if not 0 <= ticket < SCALE:
        raise ValueError("Out-of-range lottery ticket.")
    for prize in PRIZES:
        if ticket < prize["chance_bp"]:
            return prize
        ticket -= prize["chance_bp"]
    raise AssertionError("Lottery odds do not cover all tickets.")


def next_midnight(value):
    tomorrow = date.fromisoformat(value) + timedelta(days=1)
    return int(datetime.combine(tomorrow, time.min, tzinfo=ZONE).timestamp())


def lottery_state(stamp, current, profile, receipt):
    return dict(
        day=current,
        server_time=stamp,
        next_at=next_midnight(current),
        balance=profile["balance"],
        can_draw=receipt is None,
        odds_version=ODDS_VERSION,
        prizes=list(PRIZES),
        receipt=receipt,
    )


@endpoint("GET", "/lottery")
def lottery_home():
    stamp = s.now()
    current = day(stamp)
    return lottery_state(stamp, current, s.profile(), s.get(DRAW_KIND, current))


@endpoint("POST", "/lottery/draw")
def lottery_draw(body):
    # The shared API wrapper takes the learner write lock before entering here.
    stamp = s.now()
    current = day(stamp)
    s.check(body["day"] == current, "DAY_CHANGED", 409, day=current)
    profile = s.profile()
    receipt = s.get(DRAW_KIND, current)
    if receipt is None:
        prize = select_prize(randbelow(SCALE))
        money(profile, prize["coins"], "lottery:" + current)
        s.save_profile(profile)
        receipt = dict(
            id=s.uid(),
            day=current,
            prize_id=prize["id"],
            coins=prize["coins"],
            balance_after=profile["balance"],
            drawn_at=stamp,
            odds_version=ODDS_VERSION,
        )
        s.put(DRAW_KIND, current, receipt)
    return lottery_state(stamp, current, profile, receipt)
