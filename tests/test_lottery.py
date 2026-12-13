"""Daily lottery odds, atomic coin credit and cross-device replay."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import uuid4

import pytest
from flask import g

from deci import lottery, store as s
from deci.challenge_progress import ZONE
from ext import db
from test_animal_games import Player, app  # noqa: F401


def time_at(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=ZONE).timestamp())


def draw(player, day, *, key=None, status=200):
    response = player.client.post(
        "/deci/v1/lottery/draw",
        json={"day": day},
        headers={"Authorization": "Bearer " + player.token, "Idempotency-Key": key or uuid4().hex},
    )
    assert response.status_code == status, response.json
    return response.json


def status_of(player, path="/lottery"):
    response = player.client.get("/deci/v1" + path, headers={"Authorization": "Bearer " + player.token})
    assert response.status_code == 200, response.json
    return response.json


@pytest.mark.parametrize(
    ("ticket", "prize"),
    [
        (0, "coins-6"), (2899, "coins-6"), (2900, "coins-10"),
        (4999, "coins-10"), (5000, "coins-16"), (6399, "coins-16"),
        (6400, "coins-30"), (7049, "coins-30"), (7050, "coins-60"), (7199, "coins-60"),
        (7200, "trial-1"), (9199, "trial-1"), (9200, "spell-hint-1"), (9999, "spell-hint-1"),
    ],
)
def test_exact_weight_boundaries(ticket, prize):
    assert lottery.select_prize(ticket)["id"] == prize


def test_same_day_receipt_wallet_and_date_cutover(app, monkeypatch):
    now = [time_at("2026-12-03T23:59:59")]
    monkeypatch.setattr(s, "now", lambda: now[0])
    monkeypatch.setattr(lottery, "randbelow", lambda _: 7100)
    p = Player(app)
    other = Player(app, 2)
    assert app.test_client().get("/deci/v1/lottery").status_code == 401
    start = status_of(p)
    assert start["balance"] == 0 and start["receipt"] is None and start["can_draw"]
    assert start["next_at"] == now[0] + 1
    key = "one-draw-key"
    done = draw(p, start["day"], key=key)
    assert done["receipt"]["coins"] == 60 and not done["can_draw"] and done["balance"] == 60
    assert draw(p, start["day"], key=key) == draw(p, start["day"]) == status_of(p)
    assert status_of(other)["can_draw"]
    wallet = status_of(p, "/wallet")
    assert wallet["balance"] == 60
    assert [(e["reason"], e["amount"]) for e in wallet["entries"]] == [("lottery:2026-12-03", 60)]
    now[0] += 1
    assert draw(p, start["day"], key=key) == done
    assert draw(p, start["day"], status=409)["code"] == "DAY_CHANGED"
    new = status_of(p)
    assert new["can_draw"] and new["day"] == "2026-12-04"
    assert draw(p, new["day"])["balance"] == 120


def test_concurrent_devices_share_one_draw(app, monkeypatch):
    monkeypatch.setattr(s, "now", lambda: time_at("2026-12-03T12:00:00"))
    calls = []

    def rng(size):
        calls.append(size)
        return 5500

    monkeypatch.setattr(lottery, "randbelow", rng)
    players = [Player(app) for _ in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(pool.map(lambda p: draw(p, "2026-12-03")["receipt"], players))
    assert len({item["id"] for item in receipts}) == 1 and calls == [lottery.SCALE]
    assert status_of(players[0], "/wallet")["balance"] == 16


def test_no_credit_or_count_if_settlement_rolls_back(app, monkeypatch):
    monkeypatch.setattr(s, "now", lambda: time_at("2026-12-03T12:00:00"))
    p = Player(app)
    write = s.put

    def fail(kind, key, value, owner=None):
        if kind == lottery.DRAW_KIND:
            raise s.Failure("DATABASE_UNAVAILABLE", 503)
        return write(kind, key, value, owner)

    with monkeypatch.context() as failure:
        failure.setattr(s, "put", fail)
        draw(p, "2026-12-03", status=503)
    assert status_of(p)["can_draw"]
    assert status_of(p, "/wallet")["balance"] == 0 and not status_of(p, "/wallet")["entries"]
    with app.app_context():
        g.owner = "learner:1"
        assert not s.records(lottery.DRAW_KIND)
        db.session.rollback()
