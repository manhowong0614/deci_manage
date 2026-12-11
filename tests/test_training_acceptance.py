from copy import deepcopy

import pytest

from deci.challenge_bank import GAMES
from deci.training_acceptance import matrix_cases
from deci.training_levels import TRAINING_LEVELS
from game_fixtures import forms


def specimen(game, level):
    fixture = forms()[game]
    if level == "high" and game == "R04":
        fixture["face"]["fields"]["form"] = [{"id": "past", "label": "went"}, {"id": "base", "label": "go"}]
        fixture["answer"]["combinations"][0]["form"] = "past"
    if level == "high" and game == "W01":
        fixture["face"].pop("mask", None)
    if level == "high" and game == "W04":
        second = dict(deepcopy(fixture["face"]["scenes"][0]), prompt="另一个完整语境")
        fixture["face"]["scenes"].append(second)
        fixture["answer"]["scenes"].append(deepcopy(fixture["answer"]["scenes"][0]))
    return fixture


def unit_with_forms(mapping):
    words, original = [], []
    for level, rows in mapping.items():
        _, tier, difficulty = TRAINING_LEVELS[level]
        for n, form in enumerate(rows):
            wid = f"{level}-{n}"
            words.append(dict(id=wid, headword=wid, gloss_zh="测试词", word_tier=tier,
                              forms=[dict(deepcopy(form), id=f"{wid}-form", difficulty=difficulty)]))
            original.append(dict(entry_id=wid, headword=wid))
    key = ("book", "u1")
    return ({"book": {"units": [{"id": "u1"}]}}, {key: original},
            {key: dict(book_id="book", unit_id="u1", words=words)})


@pytest.mark.parametrize("game", GAMES)
@pytest.mark.parametrize("level", TRAINING_LEVELS)
def test_all_games_use_the_requested_curricular_level(game, level):
    books, source, editions = unit_with_forms({stage: [specimen(game, stage)] for stage in TRAINING_LEVELS})
    cases, vocabulary = matrix_cases(books, source, editions, {})
    assert len(cases) == 72 and not vocabulary
    case = next(c for c in cases if (c["game"], c["level"]) == (game, level))
    assert case["state"] == "ready"
    assert case["sample"][0]["word_id"] == f"{level}-0"


def test_matrix_separates_empty_word_tier_missing_form_and_broken_form():
    books, source, editions = unit_with_forms({"low": [forms()["R01"]], "high": [forms()["H02"]]})
    high = editions["book", "u1"]["words"][1]
    high["forms"][0]["face"]["choices"] = []
    cases, problems = matrix_cases(books, source, editions, {})
    summary = {(c["game"], c["level"]): c["state"] for c in cases}
    assert summary["R01", "low"] == "ready"
    assert summary["H02", "low"] == "missing_form"
    assert summary["H02", "medium"] == "missing_words"
    assert summary["H02", "high"] == "invalid_form"
    assert not problems


def test_matrix_rejects_a_primary_word_not_in_the_formal_unit():
    books, source, editions = unit_with_forms({"low": [forms()["R01"]]})
    source["book", "u1"][0]["entry_id"] = "different-source-id"
    cases, problems = matrix_cases(books, source, editions, {})
    assert next(c for c in cases if c["game"] == "R01" and c["level"] == "low")["state"] == "invalid_form"
    assert problems[0]["missing"] == [("different-source-id", "low-0")]
