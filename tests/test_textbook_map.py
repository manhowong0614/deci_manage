"""Exercise the map through real action, review and settlement APIs."""

from copy import deepcopy
from datetime import timedelta
import json

from flask import g

from deci import store
from deci.catalog import GLOBAL
from deci.challenge_bank import normalize
from deci.challenge_progress import today
from deci.challenge_release import CATALOG, verify
from ext import db
from game_fixtures import BOOK, UNIT
from test_animal_games import ORDINARY, Player, app  # supplied isolated catalogue fixture


def map_view(player):
    return player.call(f"books/{BOOK}/map")


def unit_view(player):
    return player.call(f"books/{BOOK}/units/{UNIT}")


def configure(app, *, extras=False, reserve=False):
    with app.app_context():
        g.owner = "learner:1"
        book = store.get("book", BOOK, owner=GLOBAL)
        book["units"].append(dict(id="unit-2", name="下一单元", words=book["units"][0]["words"]))
        store.put("book", BOOK, book, owner=GLOBAL)
        content = store.get("game_edition", [BOOK, UNIT], owner=CATALOG)
        target = next(w["id"] for w in content["words"] if w["headword"] == "borrow")
        others = [w["id"] for w in content["words"] if w["id"] != target]
        history = {w["id"]: {a: dict(level="P2", due="2099-01-01") for a in "MFU"} for w in content["words"]}
        if extras:
            content["specialty_targets"] = dict(contrast=[target, *others[:4]], derivation=[])
            for wid in others[:3]:
                history[wid]["contrast"] = dict(level="P2", due="2099-01-01")
            history[target]["contrast"] = dict(
                level="P1", due=today(), first_form="contrast-before", first_variant=["R06", "before"]
            )
        if reserve:
            for w in content["words"][:5]:
                for n in range(2):
                    w["forms"].append(
                        dict(
                            id=f"held-{n}-{w['id'][-16:]}",
                            game="W01",
                            difficulty="hard",
                            variant_key=f"held-{n}",
                            mastery_only=True,
                            face=dict(prompt=f"独立保留题 {n + 1}：{w['gloss_zh']}"),
                            answer=dict(accepted=[normalize(w["headword"])]),
                            feedback="核对本词拼写。",
                        )
                    )
        verify(content)
        index = store.get("game_unit_index", BOOK, {}, owner=CATALOG)
        index["unit-2"] = index[UNIT]
        store.put("game_unit_index", BOOK, index, owner=CATALOG)
        store.put("game_edition", [BOOK, UNIT], content, owner=CATALOG)
        other = dict(deepcopy(content), unit_id="unit-2")
        store.put("game_edition", [BOOK, "unit-2"], other, owner=CATALOG)
        p = dict(book_id=BOOK, unit_id=UNIT, history=history, clear="paid" if reserve else None)
        store.put("unit_progress", [BOOK, UNIT], p)
        db.session.commit()
    return {
        f["id"]: f["answer"]["accepted"][0] for word in content["words"] for f in word["forms"] if f.get("mastery_only")
    }


def test_chapters_count_and_resume_position(app, tmp_path):
    p = Player(app)
    snapshot = map_view(p)
    assert snapshot["progress"]["mastered"] == 0
    assert snapshot["progress"]["total"] == snapshot["units"][0]["total"]
    chapter = snapshot["chapters"][0]
    assert chapter["units"] == [UNIT] and snapshot["current_unit"] == UNIT
    assert snapshot["units"][0]["star_count"] == 0
    manifest = tmp_path / "map.json"
    manifest.write_text(
        json.dumps(dict(book_id=BOOK, chapters=[dict(id="island", title="海岛", theme="island", units=[UNIT])])),
        encoding="utf-8",
    )
    result = app.test_cli_runner().invoke(args=["deci-configure-map", str(manifest)])
    assert result.exit_code == 0, result.output
    assert map_view(p)["chapters"][0]["theme"] == "island"
    round_ = p.start("W01")
    assert map_view(p)["active"]["round_id"] == round_["id"]
    r = p.action(round_, answer=ORDINARY["W01"])["round"]
    receipt = p.settle(r)
    assert receipt["stars"]["stars"] == 1 and receipt["next_unit"] is None


def test_specialty_gap_controls_unlock_and_never_relocks(app):
    configure(app, extras=True)
    p = Player(app)
    first, second = map_view(p)["units"]
    assert first["gates"]["unit"]["passed"]
    assert second["unlock_gap"]["contrast"]["missing"] == 1
    assert second["unlock_coverage"] == first["mastery_coverage"] == unit_view(p)["mastery_coverage"]
    assert not second["unlock_gap"]["derivation"]["applicable"]
    assert second["recommendation"]["ability"] == "contrast"
    rejected = p.call(f"books/{BOOK}/units/unit-2", status=403)
    assert rejected["code"] == "UNIT_LOCKED" and "words" not in rejected
    assert rejected["gates"]["unit"]["missing"] == 0
    assert p.call("rounds", dict(source="map", book_id=BOOK, unit_id="unit-2"), status=403)["code"] == "UNIT_LOCKED"

    first_round = p.call("rounds", dict(source="map", book_id=BOOK, unit_id=UNIT))
    assert first_round["game"] == "R06"
    # Abandon with another item still open after earning two stars.
    with app.app_context():
        g.owner = "learner:1"
        r = store.get("animal_round", first_round["id"])
        second_item = deepcopy(r["items"][0])
        second_item["form"]["id"] = "extra-unanswered"
        r["items"].append(second_item)
        store.put("animal_round", r["id"], r)
        db.session.commit()
    update = p.action(first_round, answer=ORDINARY["R06"])["round"]
    assert update["newly_unlocked"] == "unit-2" and update["first_pass"] == "pending"
    one, two = map_view(p)["units"]
    assert one["star_count"] == 2 and one["clear"] == "pending" and two["unlocked"]
    p.call(f"rounds/{first_round['id']}/abandon", {})
    round_ = p.start("R07")
    r = p.action(round_, answer=ORDINARY["R07"])["round"]
    receipt = p.settle(r)
    assert receipt["next_unit"] == "unit-2" and receipt["first_coins"] == 20 and receipt["first_xp"] == 30
    assert p.settle(r) == receipt
    round_ = p.start("R06")
    p.action(round_, answer={"fields": {"first": "lend", "second": "lend"}})
    r = p.action(round_, "reveal")["round"]
    assert p.settle(r)["first_coins"] == 0
    one, two = map_view(p)["units"]
    assert one["needs_consolidation"] and one["star_count"] == 2 and two["unlocked"]


def test_missing_applicable_material_stays_in_denominator(app):
    configure(app, extras=True)
    with app.app_context():
        content = store.get("game_edition", [BOOK, UNIT], owner=CATALOG)
        for w in content["words"]:
            for f in w["forms"]:
                if f["game"] == "R06":
                    f["available"] = False
        store.put("game_edition", [BOOK, UNIT], content, owner=CATALOG)
        db.session.commit()
    first, second = map_view(Player(app))["units"]
    assert second["unlock_gap"]["contrast"]["total"] == 5 and not second["unlocked"]
    assert first["recommendation"]["unavailable"]["contrast"] >= 1


def test_reserved_mastery_disallows_hints_and_requires_four_of_five(app):
    answers = configure(app, reserve=True)
    p = Player(app)
    meta = unit_view(p)
    assert meta["mastery"]["state"] == "ready" and meta["mastery"]["correct_required"] == 4
    assert not next(m for m in meta["games"] if m["id"] == "W01")["counts"]["hard"]

    def attempt(right):
        r = p.call("rounds", dict(source="mastery", book_id=BOOK, unit_id=UNIT))
        original = {i["form_id"] for i in r["items"]}
        assert r["actual_count"] == 5
        p.action(r, "hint", status=422)
        p.action(r, "reveal", status=422)
        for i in range(5):
            item = next(x for x in r["items"] if x["status"] == "open")
            r = p.action(r, answer={"text": answers[item["form_id"]] if i < right else "incorrect-answer"})["round"]
        return p.settle(r), original

    failed, before = attempt(3)
    won, after = attempt(4)
    assert not failed["passed"] and failed["stars"]["stars"] == 2
    assert won["passed"] and won["stars"]["stars"] == 3
    assert before.isdisjoint(after) and won["coins"] == won["xp"] == 0
    assert unit_view(p)["mastery"]["state"] == "earned"
