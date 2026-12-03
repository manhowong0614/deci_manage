from copy import deepcopy

import pytest
from flask import g

from deci import store as s
from deci.challenge_extensions import authored_extensions, word_senses
from deci.challenge_release import CATALOG, publish_manifest, verify
from deci.challenge_textbooks import compose, make_form
from ext import db
from game_fixtures import BOOK, UNIT
from test_animal_games import Player, app  # noqa: F401


def source(wid, head, gloss):
    return dict(
        entry_id=wid,
        headword=head,
        gloss_zh=gloss,
        record_status="glossary_only",
        allow_spelling=True,
        accepted_spellings=[head],
        card={},
    )


def test_extension_fills_a_relation_but_does_not_add_a_new_word():
    unit = compose("book", "unit", [source("a", "wide", "宽的"), source("b", "light", "光")], {}, {})
    verify(unit)
    assert [w["headword"] for w in unit["words"]] == ["wide", "light"]
    wide, light = unit["words"]
    form = next(f for f in wide["forms"] if f["game"] == "R03" and f["difficulty"] == "normal")
    assert [w["headword"] for w in form["support_words"]] == ["narrow"]
    assert all(f["game"] != "R03" for f in light["forms"])
    wrong = deepcopy(unit)
    invalid = next(f for f in wrong["words"][0]["forms"] if f["id"] == form["id"])
    invalid["answer"]["pair"] = ["b", "foil0"]
    with pytest.raises(ValueError, match="主考词"):
        verify(wrong)

    mixed = compose("b", "u", [source("h", "heavy", "重的"), source("l", "light", "光")], {}, {})
    verify(mixed)
    paired = next(f for f in mixed["words"][0]["forms"] if f["game"] == "R03")
    assert [(w["headword"], w["gloss_zh"]) for w in paired["support_words"]] == [("light", "轻的")]


def test_support_provenance_only_appears_after_settlement_and_is_not_learning_evidence(app):
    with app.app_context():
        edition = s.get("game_edition", [BOOK, UNIT], owner=CATALOG)
        primary = next(w for w in edition["words"] if w["headword"] == "borrow")
        primary_id = primary["id"]
        primary["forms"] = [f for f in primary["forms"] if f["game"] != "R06"]
        authored = list(
            authored_extensions(
                source(primary_id, "borrow", "借入"), ["借入"], word_senses(edition["words"]), make_form
            )
        )
        primary["forms"].extend(f for f in authored if f["game"] == "R06")
        edition["version"] = "qa-extension"
        publish_manifest(edition)
        db.session.commit()
    p = Player(app)
    unit = p.call(f"books/{BOOK}/units/{UNIT}")
    assert "lend" not in {w["headword"] for w in unit["words"]}
    round_ = p.start("R06")
    assert round_["actual_count"] == 1 and round_["has_support"] is True
    assert "support_words" not in str(round_) and "得词题材词表" not in str(round_)
    answered = p.action(round_, answer={"fields": {"first": "a", "second": "b"}})["round"]
    result = p.settle(answered)
    assert {"headword", "gloss_zh", "role", "source", "id"} == set(result["support_words"][0])
    assert (result["support_words"][0]["headword"], result["support_words"][0]["role"]) == ("lend", "contrast")
    assert result["correct"] == 1
    with app.app_context():
        g.owner = "learner:1"
        progress = s.get("unit_progress", [BOOK, UNIT])
        assert set(progress["history"]) == {primary_id}
        assert progress["history"][primary_id]["contrast"]["level"] == "P1"
