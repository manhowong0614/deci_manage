"""Integration coverage for PLUS, textbook rewards and learning-day attendance."""

from flask import g

from deci import store as s
from deci.learning_activity import day
from ext import db
from test_animal_games import Player, app  # noqa: F401
from test_lottery import time_at
from test_profile_features import send


def test_plus_adds_only_the_received_base_reward_and_replays_after_expiry(app, monkeypatch):
    clock = [time_at("2026-12-03T10:00:00")]
    monkeypatch.setattr(s, "now", lambda: clock[0])
    p = Player(app)
    with app.app_context():
        g.owner = "learner:1"
        profile = s.profile()
        profile.update(balance=60, member_until=clock[0] + 60)
        s.save_profile(profile)
        s.put("training_daily", day(), dict(coins=98, xp=0))
        db.session.commit()

    assert send(p, "/check-in/today")["coin_reward"] == 6
    round_ = p.start("W01")
    p.action(round_, answer={"text": "receive"})
    receipt = p.settle(round_)
    assert (receipt["base_coins"], receipt["plus_bonus"], receipt["coins"]) == (2, 2, 4)
    assert receipt["check_in"]["coins_awarded"] == 6
    assert receipt["wallet"]["earned"] == 4

    assert send(p, "/shop/goods")["balance"] == 70
    assert send(p, "/shop/goods/mint/buy", {})["debit"] == 60
    assert send(p, "/shop/goods/mint/buy", {})["debit"] == 0
    assert send(p, "/shop/goods/aurora/use", {})["item"]["equipped"]
    assert send(p, "/shop/plus/toy", {}) == send(p, "/shop/plus/toy", {}) == {"count": 1}

    clock[0] += 61
    assert p.settle(round_) == receipt
    assert send(p, "/check-in/claim", {"day": day()})["coins_awarded"] == 6
    assert send(p, "/check-in/today")["coin_reward"] == 6
    shop = send(p, "/shop/goods")
    assert not shop["plus"] and shop["looks"] == {} and shop["balance"] == 10
    assert send(p, "/shop/plus/toy", {}, status=403)["code"] == "ENTITLEMENT_REQUIRED"
    entries = send(p, "/wallet")["entries"]
    for prefix, amount in [("plus/training:", 2), ("checkin/", 6), ("shop/", -60)]:
        assert [item["amount"] for item in entries if item["reason"].startswith(prefix)] == [amount]


def test_manual_claim_uses_same_daily_receipt_and_legacy_stays_unchanged(app, monkeypatch):
    clock = [time_at("2026-12-03T10:00:00")]
    monkeypatch.setattr(s, "now", lambda: clock[0])
    p = Player(app)
    previous = dict(day=day(), xp_awarded=3, xp_after=3, reward_kind="xp")
    with app.app_context():
        g.owner = "learner:1"
        s.put("attendance", day(), previous)
        db.session.commit()
    assert send(p, "/check-in/today")["coin_reward"] == 0
    assert send(p, "/check-in/claim", {"day": day()}) == previous
    assert send(p, "/shop/goods")["balance"] == 0

    clock[0] += 86400
    with app.app_context():
        g.owner = "learner:1"
        s.put("practiced", day(), True)
        db.session.commit()
    assert send(p, "/check-in/today")["state"] == "ready"
    claim = send(p, "/check-in/claim", {"day": day()})
    assert claim["coins_awarded"] == 3
    assert send(p, "/check-in/claim", {"day": day()}) == claim
    round_ = p.start("W01")
    p.action(round_, answer={"text": "receive"})
    receipt = p.settle(round_)
    assert (receipt["base_coins"], receipt["plus_bonus"], receipt["coins"]) == (6, 0, 6)
    assert not receipt["check_in"]["new"]
    assert send(p, "/shop/goods")["balance"] == 9
