"""Completion-based attendance, coin circulation and merged family reporting."""

from datetime import timedelta
from uuid import uuid4

from flask import g

from deci import store as s
from deci.accounts import day
from deci.exchange import public_goods
from deci.learning_activity import day as learning_day
from ext import db
from test_animal_games import Player, app  # noqa: F401
from test_daily import DEC, Player as ContestPlayer, contest, sample  # noqa: F401
from test_lottery import draw, time_at
from test_profile_features import send


def test_textbook_settlement_earns_once_and_drives_exchange(app, monkeypatch):
    clock = [time_at("2026-12-03T12:00:00")]
    monkeypatch.setattr(s, "now", lambda: clock[0])
    p = Player(app)
    assert send(p, "/check-in/today")["state"] == "pending"
    draw(p, day())
    assert send(p, "/check-in/today")["state"] == "pending"
    flash = p.start("W01")
    p.action(flash, answer={"text": "receive"})
    receipt = p.settle(flash)
    assert receipt["check_in"]["new"] is True and receipt["check_in"]["xp_awarded"] == 3
    check = send(p, "/check-in/today")
    before = send(p, "/me")["growth"]["xp"]
    assert check["state"] == "claimed" and check["attendance"]["entry_id"] == receipt["check_in"]["entry_id"]
    assert p.settle(flash) == receipt
    assert send(p, "/check-in/claim", {"day": day()})["xp_after"] == before
    assert receipt["wallet"]["earned"] == 6 and receipt["wallet"]["next"]["id"] == "leaf"
    assert send(p, "/me")["growth"]["xp"] == before

    with app.app_context():
        g.owner = "learner:1"
        profile = s.profile()
        profile["balance"] = 170
        s.save_profile(profile)
        db.session.commit()
    offer = send(p, "/shop")["exchange"][0]
    route = "/shop/exchange/" + offer["id"]
    wrong = send(p, route, dict(action="redeem", price=1), status=409)
    assert wrong["code"] == "OFFER_CHANGED"
    assert send(p, route, dict(action="redeem", price=offer["price"]))["debit"] == offer["price"]
    assert send(p, route, dict(action="redeem", price=offer["price"]))["debit"] == 0
    assert send(p, route, {"action": "equip"})["equipped"]
    assert send(p, "/me/overview")["collection_badge"]["id"] == offer["id"]
    wallet = send(p, "/wallet")
    assert wallet["summary"]["spent"] == offer["price"]
    assert any(entry["label"].startswith("兑换收藏") for entry in wallet["entries"])
    clock[0] += 86400
    assert send(p, "/check-in/today")["state"] == "pending"


def test_weekly_unifies_native_and_new_activity_without_recounting(app, monkeypatch):
    clock = [time_at("2026-12-03T22:45:00")]
    monkeypatch.setattr(s, "now", lambda: clock[0])
    p = Player(app)
    assert send(p, "/me/report", status=403)["code"] == "ENTITLEMENT_REQUIRED"
    send(p, "/me/trial", {})
    game = p.start("W01")
    p.action(game, answer={"text": "ecieve"})
    p.action(game, answer={"text": "receive"})
    p.settle(game)
    with app.app_context():
        g.owner = "learner:1"
        s.put(
            "history",
            "older-pack",
            dict(round_id="older-pack", mode="review", correct=2, total=3, settled_at=s.now() - 86400),
        )
        s.put(
            "dc_round",
            "older-daily",
            dict(
                id="older-daily",
                day="2026-12-01",
                state="completed",
                result=dict(submitted_ms=(s.now() - 172800) * 1000, correct=8, total=10),
            ),
        )
        db.session.commit()
    report = send(p, "/me/report")
    assert (report["start"], report["end"]) == ("2026-11-27", "2026-12-03")
    assert (report["rounds"], report["correct"], report["total"], report["active_days"]) == (3, 10, 14, 3)
    assert {row["id"] for row in report["sources"]} == {"textbook", "review", "contest"}
    assert report["weak_count"] == 1 and report["weak_words"][0]["word"] == "receive"
    assert len(report["days"]) == 7 and report["books_count"] == 1
    assert "ecieve" not in str(report)
    assert send(p, "/me/report") == report
    assert send(Player(app, 2), "/me/report", status=403)["code"] == "ENTITLEMENT_REQUIRED"


def test_free_new_season_while_old_player_terms_are_frozen(contest, monkeypatch):
    app, now, jump, publish, _ = contest
    monkeypatch.setattr(s, "now", lambda: now[0] // 1000)
    p = ContestPlayer(app)
    old = p.enroll()
    assert old["fee"] == 500
    app.config["DECI_DAILY_FREE_FROM"] = "2026-12"
    assert p.call()["fee"] == 500 and p.call()["refund_days"] == 12
    free = ContestPlayer(app, 4)
    assert free.call()["fee"] == 0 and free.enroll()["balance"] == 10
    pack = sample(DEC)
    publish(pack)
    result = free.finish(free.start(), pack, now)["result"]
    assert result["wallet"]["earned"] > 0 and result["check_in"]["new"]
    receipt = send(Player(app, 4), "/check-in/today")
    assert receipt["state"] == "claimed" and receipt["day"] == learning_day()
    assert result["rewards"]["refund"] == 0
    jump(DEC + timedelta(days=1))
    assert free.call()["fee"] == 0 and free.call()["refund_days"] == 0


def test_owned_rotating_item_stays_equippable(app, monkeypatch):
    clock = [time_at("2026-12-03T10:00:00")]
    monkeypatch.setattr(s, "now", lambda: clock[0])
    p = Player(app)
    with app.app_context():
        g.owner = "learner:1"
        profile = s.profile()
        profile["balance"] = 500
        s.save_profile(profile)
        goods, refresh = public_goods()
        assert refresh == "2026-12-07"
        item = next(row for row in goods if row["slot"] == "treehouse")
        db.session.commit()
    path = "/shop/exchange/" + item["id"]
    send(p, path, dict(action="redeem", price=item["price"]))
    clock[0] += 7 * 86400
    after = next(row for row in send(p, "/shop")["exchange"] if row["id"] == item["id"])
    assert after["owned"] and not after["available"]
    assert send(p, path, dict(action="equip"))["equipped"]
    assert send(p, path, dict(action="unequip"))["equipped"] is False
