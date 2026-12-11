"""The unit list, formal start and recovery must agree when operations change the catalog."""

import pytest

from deci import store as s
from deci.challenge_release import CATALOG
from ext import db
from game_fixtures import BOOK, UNIT
from test_animal_games import Player, app  # noqa: F401
from test_textbook_map import configure


def test_single_board_word_is_diagnostic_only_for_whole_unit(app):
    with app.app_context():
        s.put("game_disabled", [BOOK, UNIT], ["r01-map"], owner=CATALOG)
        db.session.commit()
    p = Player(app)
    data = p.call(f"books/{BOOK}/units/{UNIT}?mode=free")
    board = next(e for e in data["games"] if e["id"] == "R01")
    assert sum(board["counts"].values()) > 0
    assert board["practice"] == dict(pool=1, minimum=2, count=0, target=8, cold=False)
    assert board["available"] is False
    assert p.call("rounds", dict(game="R01", source="free", book_id=BOOK, unit_id=UNIT),
                  status=409)["code"] == "EMPTY_POOL"


@pytest.mark.parametrize("pending", [False, True])
def test_an_unpublished_round_can_be_abandoned_without_reopening_content(app, pending):
    p = Player(app)
    before = p.start("W01", source="free")
    if pending:
        p.action(before, answer={"text": "receive"})
    with app.app_context():
        s.put("game_unit_index", BOOK, {}, owner=CATALOG)
        db.session.commit()
    path = f"rounds/{before['id']}"
    assert p.call(path, status=409)["code"] == "CONTENT_UNPUBLISHED"
    assert Player(app, 2).call(path + "/abandon", {}, status=404)["code"] == "NOT_FOUND"
    assert p.call("home")["active"] is None
    result = p.call(path + "/abandon", {})
    assert result["state"] == "abandoned" and result["items"] == [] and "board" not in result
    assert p.call(path) == result
    assert p.call(path + "/settle", {}, status=409)["code"] == "WRONG_STATE"


def test_starting_another_unit_retires_withdrawn_pointer(app):
    configure(app)
    p = Player(app)
    previously = p.start("R01", source="free")
    with app.app_context():
        index = s.get("game_unit_index", BOOK, owner=CATALOG)
        del index[UNIT]
        s.put("game_unit_index", BOOK, index, owner=CATALOG)
        db.session.commit()
    latest = p.call("rounds", dict(game="R01", source="free", book_id=BOOK, unit_id="unit-2"))
    assert p.call("home")["active"]["id"] == latest["id"]
    retired = p.call(f"rounds/{previously['id']}")
    assert retired["state"] == "abandoned" and retired["items"] == [] and "board" not in retired


def test_abandoning_mastery_keeps_unseen_prompts_in_the_reserve(app):
    configure(app, reserve=True)
    p = Player(app)
    request = dict(source="mastery", book_id=BOOK, unit_id=UNIT)
    first = p.call("rounds", request)
    ids = {item["form_id"] for item in first["items"]}
    visible = first["current_form_id"]
    p.call(f"rounds/{first['id']}/abandon", {})
    second = p.call("rounds", request)
    retry = {item["form_id"] for item in second["items"]}
    assert visible not in retry and retry & ids == ids - {visible}
