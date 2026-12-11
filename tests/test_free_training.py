"""Free practice is not an alternate route past the map's star gates."""

from copy import deepcopy

from flask import g

from deci import store as s
from deci.catalog import GLOBAL, published_word
from deci.challenge_release import CATALOG, publish_manifest
from ext import db
from game_fixtures import BOOK, UNIT
from test_animal_games import Player, app  # noqa: F401
from test_profile_features import send


def test_free_practice_opens_locked_unit_and_its_replays_without_unlocking_map(app):
    locked = "unit-2"
    with app.app_context():
        book = s.get("book", BOOK, owner=GLOBAL)
        names = {word["en"]: word for word in book["units"][0]["words"]}
        book["units"].append(dict(id=locked, name="第二单元", words=list(names.values())))
        book["units"].append(dict(id="unit-3", name="未发布单元", words=list(names.values())))
        s.put("book", BOOK, book, owner=GLOBAL)
        manifest = deepcopy(s.get("game_edition", [BOOK, UNIT], owner=CATALOG))
        manifest.update(unit_id=locked, version="qa-free-track")
        for item in manifest["words"]:
            item["id"] = published_word(BOOK, locked, names[item["headword"]])["entry_id"]
        publish_manifest(manifest)
        db.session.commit()

    p = Player(app)
    path = f"books/{BOOK}/units/{locked}"
    body = dict(book_id=BOOK, unit_id=locked, game="W01")
    assert p.call(path, status=403)["code"] == "UNIT_LOCKED"
    assert p.call(path + "?mode=bad", status=422)["code"] == "INVALID_ACTION"
    assert p.call("rounds", body, status=403)["code"] == "UNIT_LOCKED"
    assert p.call("rounds", dict(source="map", book_id=BOOK, unit_id=locked), status=403)["code"] == "UNIT_LOCKED"
    assert p.call(f"books/{BOOK}/units/unit-3?mode=free", status=409)["code"] == "CONTENT_UNPUBLISHED"
    assert p.call("rounds", dict(body, source="free", unit_id="unit-3"), status=409)["code"] == "CONTENT_UNPUBLISHED"
    detail = p.call(path + "?mode=free")
    assert detail["free_practice"] and "stars" not in detail and "mastery" not in detail

    free = p.call("rounds", dict(body, source="free"))
    assert free["whole_unit"] and free["free_practice"]
    assert p.call("home")["active"]["id"] == free["id"]
    before = p.call(f"books/{BOOK}/map")
    assert before["current_unit"] == UNIT and before["active"] is None
    assert before["free_active"]["round_id"] == free["id"] and not before["units"][1]["unlocked"]
    p.action(free, answer={"text": "receive"})
    receipt = p.settle(free)
    assert receipt["correct"] == 1 and receipt["free_practice"] and receipt["check_in"]["new"]
    assert receipt["coins"] == 6 and receipt["first_coins"] == 0
    assert not {"stars", "next_unit", "newly_unlocked", "first_pass"} & receipt.keys()
    assert send(p, "/me/overview")["today"] == 1
    assert p.call(path + "?mode=free")["metrics"]["covered"] == 1
    after = p.call(f"books/{BOOK}/map")
    assert before["units"] == after["units"] and after["free_active"] is None
    assert all(node["star_count"] == 0 for node in after["units"])

    # Ordinary station practice can use free words, while formal review remains map-only.
    assert send(p, "/station")["eligible"]
    adopted = send(p, "/station/adopt", {})
    assert adopted["story_status"]["state"] == "ready"
    companion = send(p, "/station/sessions", {"kind": "story"})
    assert companion["questions"] and all(item["official"] == "practice" for item in companion["questions"])
    assert p.call(f"books/{BOOK}/map")["units"][1]["star_count"] == 0

    for action in ("continue", "repeat"):
        replay = p.call("rounds", dict(source=action, previous_id=free["id"]))
        assert replay["free_practice"] and replay["unit_id"] == locked
        p.call(f"rounds/{replay['id']}/abandon", {})

    with app.app_context():
        g.owner = "learner:1"
        assert not s.get("unit_progress", [BOOK, locked])
        assert not s.get("map_milestone", [BOOK, locked])


def test_free_then_map_keeps_reward_deduplication_but_map_awards_star(app):
    p = Player(app)
    free = p.start("W01", source="free")
    p.action(free, answer={"text": "receive"})
    assert p.settle(free)["base_coins"] == 6
    assert p.call(f"books/{BOOK}/map")["units"][0]["star_count"] == 0
    mapped = p.start("W01")
    p.action(mapped, answer={"text": "receive"})
    result = p.settle(mapped)
    assert result["stars"]["stars"] == 1 and result["base_coins"] == 0


def test_recall_requires_a_word_before_charging_and_uses_free_textbook_words(app):
    with app.app_context():
        g.owner = "learner:1"
        profile = s.profile()
        profile["balance"] = 20
        s.save_profile(profile)
        db.session.commit()
    p = Player(app)
    assert send(p, "/shop/goods/recall/buy", {}, status=409)["code"] == "NO_PRACTICE_WORDS"
    assert send(p, "/wallet")["balance"] == 20
    free = p.start("W01", source="free")
    p.action(free, answer={"text": "receive"})
    p.settle(free)
    receipt = send(p, "/shop/goods/recall/buy", {})
    assert receipt["debit"] == 18 and receipt["item"]["count"] == 3
    card = send(p, "/shop/goods/recall/use", {})
    assert card["card"] == {"en": "receive", "zh": "收到"} and card["item"]["count"] == 2


def test_free_listening_word_has_a_grounded_station_fallback_and_never_becomes_formal(app):
    from test_station import act

    p = Player(app)
    round_ = p.start("H01", source="free")
    p.action(round_, "play", media_id="first")
    p.action(round_, answer={"choice_id": "quiet"})
    p.action(round_, "play", media_id="second")
    p.action(round_, answer={"choice_id": "quiet"})
    assert p.settle(round_)["correct"] == 1
    assert send(p, "/station/adopt", {})["story_status"]["state"] == "ready"
    session = send(p, "/station/sessions", {"kind": "story"})
    question = next(q for q in session["questions"] if q["id"] == session["question_id"])
    assert question["official"] == "practice" and question["format"] == "choice"
    assert "quiet" in question["face"]["prompt"]
    option = next(c["id"] for c in question["face"]["choices"] if c["label"] == "安静")
    reply = act(p, session, answer={"choice_id": option})
    assert reply["feedback"]["official"] == "practice"
    assert p.call(f"books/{BOOK}/map")["units"][0]["star_count"] == 0
