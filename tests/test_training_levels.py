"""Vocabulary scope and gameplay difficulty must be independently selectable."""

from collections import Counter
from copy import deepcopy

import pytest

from deci.challenge_bank import DIFFICULTIES, GAMES, grade
from deci.challenge_release import verify
from deci.challenge_textbooks import compose, coverage
from deci.training_levels import FORM_PROFILES, WORD_TIERS, word_levels
from test_animal_games import Player, app  # noqa: F401
from game_fixtures import BOOK, UNIT


def test_relative_vocabulary_bands_are_deterministic_and_editorial_bands_win():
    words = [
        dict(id="b", headword="pen", gloss_zh="钢笔"),
        dict(id="a", headword="responsibility", gloss_zh="责任；职责"),
        dict(id="c", headword="take into consideration", gloss_zh="把……纳入考虑"),
    ]
    assert word_levels(words) == {"b": "basic", "a": "core", "c": "stretch"}
    words[0]["word_tier"] = "stretch"
    assert word_levels(words)["b"] == "stretch"


def test_unit_reports_matrix_and_round_keeps_the_exact_selected_word_tier(app):
    p = Player(app)
    unit = p.call(f"books/{BOOK}/units/{UNIT}")
    assert {item["id"] for item in unit["word_tiers"]} == set(WORD_TIERS)
    assert sum(item["count"] for item in unit["word_tiers"]) == len(unit["words"])
    assert {game["id"] for game in unit["games"] if len(game["difficulty_profiles"]) == 3} == set(GAMES)
    w01 = next(row for row in unit["games"] if row["id"] == "W01")
    word_tier = next(word["word_tier"] for word in unit["words"] if word["headword"] == "receive")
    assert w01["tier_counts"][word_tier] == dict(easy=0, normal=1, hard=0)
    wrong = next(t for t in WORD_TIERS if t != word_tier)
    body = dict(book_id=BOOK, unit_id=UNIT, game="W01", difficulty="normal", count=5)
    assert p.call("rounds", dict(body, word_tier=wrong), status=409)["code"] == "EMPTY_POOL"
    p.call("rounds", dict(body, word_tier="invalid"), status=422)
    r = p.call("rounds", dict(body, word_tier=word_tier))
    assert (r["word_tier"], r["difficulty"], r["actual_count"]) == (word_tier, "normal", 1)
    p.action(r, answer={"text": "receive"})
    p.settle(r)
    replay = p.call("rounds", dict(source="repeat", previous_id=r["id"]))
    assert replay["word_tier"] == word_tier and replay["actual_count"] == 1


def approved(id, head, gloss):
    return dict(
        entry_id=id,
        headword=head,
        gloss_zh=gloss,
        record_status="glossary_only",
        allow_spelling=True,
        accepted_spellings=[head],
        card={},
    )


def test_source_generated_levels_are_real_questions_and_gaps_are_explicit():
    raw = [approved("a", "book", "书本"), approved("b", "complicated", "繁杂"), approved("c", "be aware of", "意识到")]
    for row in raw:
        row["card"] = {"examples": []}
    raw[0]["card"]["examples"] = [
        dict(en="Read a book on the train today.", zh="今天在火车上读一本书。", origin="deyan_original"),
        dict(en="Please put the book back on the shelf.", zh="请把书放回书架。", origin="deyan_original"),
    ]
    pack = compose("b", "u", raw, {}, {})
    assert len(FORM_PROFILES) == 24 and set(GAMES) == set(FORM_PROFILES)
    verify(pack)
    first = pack["words"][0]
    forms = {(f["game"], f["difficulty"]): f for f in first["forms"]}
    for game in ("R01", "R02", "S01", "W01", "W02", "W04"):
        assert all((game, level) in forms for level in DIFFICULTIES)
    easy = forms["W04", "easy"]
    hard = forms["W04", "hard"]
    assert len(easy["face"]["scenes"][0]["slots"]) == 1
    assert len(hard["face"]["scenes"]) == 2
    assert grade(easy, {"scenes": [easy["answer"]["scenes"][0][0]]}) == "correct"
    assert grade(hard, {"scenes": [row[0] for row in hard["answer"]["scenes"]]}) == "correct"
    assert forms["W02", "normal"]["face"]["prompt"] != forms["W02", "hard"]["face"]["prompt"]
    assert "book" not in forms["S01", "hard"]["face"]["prompt"]
    report = coverage(pack, "senior")
    assert report["vocabulary"] == dict(Counter(w["word_tier"] for w in pack["words"]))
    assert not any(count for row in report["coverage"]["H02"].values() for count in row.values())


def test_editorial_material_can_override_a_tier_but_cannot_clone_all_levels():
    raw = [approved("a", "book", "书本")]
    annotated = compose("b", "u", raw, {}, {}, authored=[{"id": "a", "word_tier": "basic"}])
    assert annotated["words"][0]["word_tier"] == "basic"
    word = annotated["words"][0]
    normal = next(f for f in word["forms"] if (f["game"], f["difficulty"]) == ("R02", "normal"))
    extra = dict(deepcopy(normal), difficulty="hard", id="editor-1")
    word["forms"].append(extra)
    with pytest.raises(ValueError, match="同一题面"):
        verify(annotated)
