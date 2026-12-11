from copy import deepcopy

import pytest

from deci import store as s
from deci.challenge_release import CATALOG, publish_manifest
from ext import db
from game_fixtures import BOOK, UNIT
from test_animal_games import Player, app  # noqa: F401


@pytest.fixture
def tagged_unit(app):
    with app.app_context():
        edition = s.get("game_edition", [BOOK, UNIT], owner=CATALOG)
        word_by_head = {word["headword"]: word for word in edition["words"]}
        for word in word_by_head.values():
            word["word_tier"] = "core"
        book, maps, receive = [word_by_head[word] for word in ("book", "map", "receive")]
        book["word_tier"], receive["word_tier"] = "basic", "stretch"
        original = next(form for form in book["forms"] if form["game"] == "R01")
        book["forms"].append(dict(deepcopy(original), id="low-book", difficulty="easy"))
        receive["forms"].append(
            dict(
                deepcopy(original),
                id="high-receive",
                difficulty="hard",
                face=dict(prompt="配对", cards=[dict(id="book", label="receive"), dict(id="书", label="收到")]),
            )
        )
        edition["version"] = "qa-unit-levels"
        publish_manifest(edition)
        db.session.commit()
    return app


def lookup(unit, game):
    return next(entry for entry in unit["games"] if entry["id"] == game)


def test_level_lists_word_count_separately_from_playable_count(tagged_unit):
    p = Player(tagged_unit)
    data = p.call(f"books/{BOOK}/units/{UNIT}")
    assert [(x["id"], x["word_tier"], x["difficulty"]) for x in data["levels"]] == [
        ("low", "basic", "easy"),
        ("medium", "core", "normal"),
        ("high", "stretch", "hard"),
    ]
    assert sum(x["word_count"] for x in data["levels"]) == len(data["words"])
    assert lookup(data, "R01")["level_counts"] == dict(low=1, medium=1, high=1)
    assert lookup(data, "W03")["cold_level_counts"]["medium"] == 1


@pytest.mark.parametrize(
    ("level", "tier", "head"),
    [
        ("low", "basic", "book"),
        ("medium", "core", "map"),
        ("high", "stretch", "receive"),
    ],
)
def test_level_launch_locks_to_one_word_band_and_question_difficulty(tagged_unit, level, tier, head):
    p = Player(tagged_unit)
    body = dict(book_id=BOOK, unit_id=UNIT, game="R01", level=level, count=5)
    bad = p.call("rounds", dict(body, word_tier="all"), status=422)
    assert bad["code"] == "INVALID_ACTION"
    result = p.call("rounds", body)
    assert (result["level"], result["word_tier"], result["actual_count"], result["requested_count"]) == (
        level,
        tier,
        1,
        5,
    )
    assert head in {card["label"] for card in result["board"]["cards"]}


def test_unavailable_coupled_level_does_not_fall_back_to_another_band(tagged_unit):
    p = Player(tagged_unit)
    error = p.call("rounds", dict(book_id=BOOK, unit_id=UNIT, game="W01", level="medium"), status=409)
    assert error["code"] == "EMPTY_POOL"


def test_default_round_combines_bands_and_reports_a_short_round(tagged_unit):
    p = Player(tagged_unit)
    game = lookup(p.call(f"books/{BOOK}/units/{UNIT}"), "R01")
    assert game["practice"] == dict(pool=3, count=3, target=8, minimum=2, cold=False)
    result = p.start("R01")
    assert result["whole_unit"] and "level" not in result
    assert (result["actual_count"], result["requested_count"]) == (3, 8)
    assert {card["label"] for card in result["board"]["cards"]} == {"book", "书", "map", "地图", "receive", "收到"}


def test_pair_board_does_not_open_with_only_one_unambiguous_pair(tagged_unit):
    with tagged_unit.app_context():
        s.put("game_disabled", [BOOK, UNIT], ["r01-map", "high-receive"], owner=CATALOG)
        db.session.commit()
    p = Player(tagged_unit)
    game = lookup(p.call(f"books/{BOOK}/units/{UNIT}"), "R01")
    assert game["practice"] == dict(pool=1, count=0, target=8, minimum=2, cold=False)
    error = p.call("rounds", dict(book_id=BOOK, unit_id=UNIT, game="R01"), status=409)
    assert error["code"] == "EMPTY_POOL" and error["practice"] == game["practice"]


def test_whole_unit_targets_eight_and_continues_with_unpracticed_words(tagged_unit):
    from game_fixtures import make

    with tagged_unit.app_context():
        edition = s.get("game_edition", [BOOK, UNIT], owner=CATALOG)
        for index, word in enumerate(edition["words"]):
            word["forms"] = [f for f in word["forms"] if f["game"] != "R02"]
            variants = [dict(make("R02", {"accepted": ["测试释义"]}), id=f"practice-qa-{index}",
                             difficulty=("easy", "normal", "hard")[index % 3])]
            word["forms"].extend(variants)
        edition["version"] = "qa-rotation"
        publish_manifest(edition)
        total = len(edition["words"])
        db.session.commit()
    p = Player(tagged_unit)
    detail = lookup(p.call(f"books/{BOOK}/units/{UNIT}"), "R02")["practice"]
    assert detail["pool"] == total and detail["count"] == 8
    first = p.start("R02")
    original = {item["form_id"] for item in first["items"]}
    for _ in range(8):
        first = p.action(first, answer={"text": "测试释义"})["round"]
    assert p.settle(first)["correct"] == 8
    next_round = p.call("rounds", dict(source="continue", previous_id=first["id"]))
    next_forms = {item["form_id"] for item in next_round["items"]}
    assert len(next_forms - original) == min(8, total - 8)
    assert next_round["whole_unit"] and next_round["actual_count"] == 8
