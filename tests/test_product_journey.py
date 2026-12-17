"""A real sequence of authenticated API calls across independent product surfaces."""

from deci import lottery, store as s
from game_fixtures import BOOK
from test_animal_games import Player, app  # noqa: F401
from test_lottery import draw, time_at
from test_profile_features import send
from test_station import act


def test_training_rewards_can_fund_recall_and_unlock_station_without_map_stars(app, monkeypatch):
    monkeypatch.setattr(s, "now", lambda: time_at("2026-12-08T14:00:00"))
    monkeypatch.setattr(lottery, "randbelow", lambda _: 7100)
    p = Player(app)
    starting = send(p, "/wallet")["balance"]
    prize = draw(p, "2026-12-08", key="journey-first-draw")["receipt"]
    assert prize["coins"] == 60
    assert send(p, "/check-in/today")["state"] == "pending"
    send(p, "/me/trial", {})
    round_ = p.start("H01", source="free")
    for sound in ("first", "second"):
        p.action(round_, "play", media_id=sound)
        p.action(round_, answer={"choice_id": "quiet"})
    settled = p.settle(round_)
    assert p.settle(round_) == settled and settled["check_in"]["new"]
    assert send(p, "/check-in/today")["state"] == "claimed"
    assert send(p, "/station/adopt", {})["story_status"]["state"] == "ready"
    story = send(p, "/station/sessions", {"kind": "story"})
    item = next(x for x in story["questions"] if x["id"] == story["question_id"])
    correct = next(x for x in item["face"]["choices"] if x["label"] == "安静")
    assert act(p, story, answer={"choice_id": correct["id"]})["feedback"]["official"] == "practice"
    purchase = send(p, "/shop/goods/recall/buy", {})
    used = send(p, "/shop/goods/recall/use", {})
    assert purchase["debit"] == 18 and used["card"]["en"] == "quiet" and used["item"]["count"] == 2
    wallet = send(p, "/wallet")
    assert wallet["balance"] == starting + sum(row["amount"] for row in wallet["entries"])
    assert sum(row["reason"].startswith("lottery:") for row in wallet["entries"]) == 1
    assert sum(row["reason"].startswith("checkin/") for row in wallet["entries"]) == 1
    assert send(p, "/me/report")["active_days"] == 1
    assert all(node["star_count"] == 0 for node in p.call(f"books/{BOOK}/map")["units"])
