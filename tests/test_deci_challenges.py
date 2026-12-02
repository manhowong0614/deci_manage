"""Module 1 PRD regression vectors. The clock and isolated learner store exist only in tests."""

import copy
from datetime import datetime
import pytest
from flask import Flask, g
from deci import challenge as api
from deci import store
from deci.challenge_bank import ABILITY, candidates, grade
from deci.challenge_release import verify
from deci.qa.module_one import BOOK, unit_fixture, seed_catalog


@pytest.fixture
def learner(monkeypatch):
    app = Flask(__name__)
    state = {}
    clock = [int(datetime(2026, 12, 1, 12, tzinfo=api.ZONE).timestamp())]

    def key(kind, k, owner):
        return (owner or g.owner, kind, store.digest(k))

    def get(kind, k, default=None, owner=None):
        return copy.deepcopy(state.get(key(kind, k, owner), default))

    def put(kind, k, v, owner=None):
        state[key(kind, k, owner)] = copy.deepcopy(v)
        return v

    def records(kind, owner=None):
        return [copy.deepcopy(v) for (o, t, _), v in state.items() if (o, t) == (owner or g.owner, kind)]

    monkeypatch.setattr(store, "get", get)
    monkeypatch.setattr(store, "put", put)
    monkeypatch.setattr(store, "records", records)
    monkeypatch.setattr(store, "now", lambda: clock[0])
    with app.test_request_context():
        g.owner = "qa"
        seed_catalog()
        yield clock


def start(game="G01", count=5, **extra):
    return api.start_training(dict(book_id=BOOK, unit_id="module-1", game=game, count=count, **extra))


def submit(r, i, attempt=1, correct=True):
    form = api.read_round(r["id"])["items"][i]["form"]
    game = form["game"]
    face = form["face"]
    body = dict(action="answer", attempt=attempt, form_id=form["id"])
    if game in ("G01", "G02"):
        group = form["match"]["group"]
        board = next(b for b in r["boards"] if r["items"][i]["word_id"] in b["targets"])
        body["choice_id"] = (
            group if correct else next(o["id"] for o in board["choices"] if o["id"] in ("extra", "other"))
        )
    elif game == "G03":
        target = form["answers"][0]
        body["text"] = (
            "".join(c for c, k in zip(target, face.get("mask", "_" * len(target))) if k == "_")
            if correct
            else "z" * face.get("mask", "_").count("_")
        )
    elif game == "G05":
        body["text"] = form["answers"][0] + "。" if correct else "错误"
    elif game == "G07":
        body.update(
            meaning_id=form["solution"][0],
            evidence_id=form["solution"][1]
            if correct
            else next(x["id"] for x in face["evidence"] if x["id"] != form["solution"][1]),
        )
    elif game == "G08":
        seq = form["orders"][0]
        body.update(ordered_ids=seq if correct else seq[::-1])
    else:
        if game == "G04" and not api.read_round(r["id"])["items"][i]["played"]:
            api.training_action(dict(action="played", form_id=form["id"]), r["id"])
        body["choice_id"] = (
            form["solution"] if correct else next(x["id"] for x in face["choices"] if x["id"] != form["solution"])
        )
    return api.training_action(body, r["id"])


def finish(r, wrong=()):
    for i, item in enumerate(r["items"]):
        submit(r, i, correct=i not in wrong)
        if i in wrong:
            if i % 2:
                api.training_action(dict(action="reveal", form_id=item["form_id"]), r["id"])
            else:
                submit(r, i, 2)
    result = api.settle_training({}, r["id"])
    assert result == api.settle_training({}, r["id"])
    return result


def test_module_one_vector(learner):
    u = lambda: api.training_unit(BOOK, "module-1")
    with pytest.raises(store.Failure):
        api.training_unit(BOOK, "module-2")
    r = start()
    a = finish(r, (1, 3))
    assert (a["coins"], a["xp"], a["passed"]) == (10, 15, False)
    r = api.start_training(dict(source="continue", previous_id=r["id"]))
    assert [i["word_id"] for i in r["items"]] == ["W02", "W04", "W06", "W07", "W08"]
    assert finish(r)["balance"] == 24
    assert finish(start("G04"))["balance"] == 38
    with pytest.raises(store.Failure, match="CONFIRM_COUNT"):
        start(count=20)
    r = start(count=20, confirmed_count=14)
    assert [len(b["targets"]) for b in r["boards"]] == [13, 1]
    assert finish(r)["balance"] == 54
    r = start("G04", 0)
    assert finish(r)["balance"] == 76 and u()["metrics"]["points"] == 28
    assert api.reviews()["available"] == 0
    learner[0] += 86400
    assert api.reviews()["available"] == 28
    r = start(count=0)
    assert finish(r, (12, 13))["balance"] == 104
    r = start("G04", 0)
    for i in range(12):
        submit(r, i)
        if i == 10:
            assert not api.training_map(BOOK)["units"][1]["unlocked"]
    assert api.training_map(BOOK)["units"][1]["unlocked"]
    submit(r, 11)
    for i in (12, 13):
        submit(r, i, correct=False)
        submit(r, i, 2)
    result = api.settle_training({}, r["id"])
    assert (result["balance"], result["total_xp"], result["first_coins"], result["metrics"]["points"]) == (
        152,
        228,
        20,
        48,
    )
    assert result["primary_action"] == "next_unit"
    repeated = api.start_training(dict(source="repeat", previous_id=r["id"]))
    assert finish(repeated, (12, 13))["coins"] == 0
    learner[0] += 86400
    r = start(count=0)
    idx = next(i for i, item in enumerate(r["items"]) if item["word_id"] == "W01")
    submit(r, idx, correct=False)
    api.abandon_training({}, r["id"])
    assert u()["metrics"]["points"] == 46
    assert api.training_map(BOOK)["units"][1]["unlocked"]


@pytest.mark.parametrize("game", api.GAMES)
def test_each_game(learner, game):
    if game == "G09":
        r = api.start_training(dict(book_id=BOOK, unit_id="module-1", game=game))
    else:
        r = start(game)
    assert api.training_round(r["id"]) == r
    with pytest.raises(store.Failure, match="ACTIVE_ROUND"):
        start()
    submit(r, 0, correct=False)
    assert submit(r, 0, correct=True)["feedback"]["correct"] is False
    submit(r, 0, 2)
    for i in range(1, len(r["items"])):
        submit(r, i)
    assert api.settle_training({}, r["id"])["correct"] == len(r["items"]) - 1


def test_review_and_mistakes(learner):
    finish(start())
    learner[0] += 86400
    q = api.reviews()
    r = api.start_training(dict(source="review", revision=q["revision"]))
    assert all(i["form_id"].endswith("-1") for i in r["items"])
    a = finish(r, (0,))
    assert (a["coins"], len(a["mistakes"]), api.reviews()["available"]) == (12, 1, 0)
    with pytest.raises(store.Failure, match="REVIEW_CHANGED"):
        api.start_training(dict(source="review", revision=q["revision"]))
    r = api.start_training(dict(source="mistakes", previous_id=r["id"]))
    assert len(r["items"]) == 1
    finish(r)
    learner[0] += 86400
    assert api.reviews()["available"] == 1


def test_timeout_caps_hints(learner):
    r = start("G03")
    for i, item in enumerate(r["items"]):
        api.training_action(dict(action="hint", form_id=item["form_id"]), r["id"])
        submit(r, i)
    learner[0] += 86401
    assert api.settle_training({}, r["id"])["reason"] == "no_independent"
    assert api.training_unit(BOOK, "module-1")["metrics"]["covered"] == 0
    r = start()
    submit(r, 0)
    learner[0] += 86401
    assert api.training_round(r["id"])["state"] == "expired"
    store.put("training_daily", api.today(), dict(coins=98, xp=148))
    receipt = finish(start("G04"))
    assert (receipt["coins"], receipt["xp"], receipt["reason"]) == (2, 2, "daily_cap")


def test_release_gate(learner):
    unit = unit_fixture("module-1")
    verify(unit)
    broken = copy.deepcopy(unit)
    broken["words"][0]["forms"] = []
    with pytest.raises(ValueError):
        verify(broken)


def test_review_other_unit_and_unavailable(learner, monkeypatch):
    finish(start())
    finish(start("G04"))
    learner[0] += 86400
    for mode in ("G01", "G03"):
        r = api.start_training(dict(source="review", revision=api.reviews()["revision"]))
        assert r["game"] == mode
        finish(r)
    learner[0] += 7 * 86400
    assert api.reviews()["available"] == 10
    p = api.progress(BOOK, "module-1")
    p["clear"] = "paid"
    store.put("unit_progress", [BOOK, "module-1"], p)
    r = api.start_training(dict(book_id=BOOK, unit_id="module-2", game="G05", count=5))
    finish(r)
    r = api.start_training(dict(source="review", revision=api.reviews()["revision"], book_id=BOOK, unit_id="module-1"))
    assert len(r["items"]) == 5 and r["game"] == "G01"
    submit(r, 0)
    assert api.training_home()["active"]["id"] == r["id"]
    assert api.training_home()["last_unit"]["unit_id"] == "module-2"
    api.abandon_training({}, r["id"])
    assert api.reviews()["available"] == 9
    available = api.edition

    def without_forms(b, u):
        unit = copy.deepcopy(available(b, u))
        for w in unit["words"]:
            for f in w["forms"]:
                f["available"] = False
        return unit

    monkeypatch.setattr(api, "edition", without_forms)
    queue = api.reviews()
    assert queue["available"] == 0 and queue["unavailable"] == 9
    with pytest.raises(store.Failure, match="NOT_DUE"):
        api.start_training(dict(source="review", revision=queue["revision"]))


@pytest.mark.parametrize(
    "wrongs,passed,missing,shortfall", [((1, 3), True, [], 0), ((4, 5), False, ["U"], 0), ((1, 3, 5), False, [], 1)]
)
def test_boss_ability_matrix(learner, wrongs, passed, missing, shortfall):
    r = api.start_training(dict(book_id=BOOK, unit_id="module-1", game="G09"))
    assert len({i["word_id"] for i in r["items"]}) == 6
    receipt = finish(r, wrongs)
    assert (receipt["passed"], receipt["missing_abilities"], receipt["shortfall"]) == (passed, missing, shortfall)


def test_chinese_and_incomplete_items(learner):
    f = next(f for f in unit_fixture("module-1")["words"][1]["forms"] if f["game"] == "G05")
    assert grade(f, dict(text="  由于。 "), False)
    assert not grade(f, dict(text="我猜是由于"), False)
    with pytest.raises(store.Failure):
        grade(f, dict(text="。！"), False)
    for game, payload in [
        ("G07", {"meaning_id": "x"}),
        ("G08", {"ordered_ids": ["x", "x"]}),
        ("G04", {"choice_id": "x"}),
    ]:
        f = next(f for f in unit_fixture("module-1")["words"][0]["forms"] if f["game"] == game)
        with pytest.raises(store.Failure):
            grade(f, payload, False)


def test_settlement_at_midnight(learner):
    learner[0] = int(datetime(2026, 12, 1, 23, 59, tzinfo=api.ZONE).timestamp())
    r = start(count=5)
    for i in range(5):
        submit(r, i)
    learner[0] += 120
    receipt = api.settle_training({}, r["id"])
    p = api.progress(BOOK, "module-1")
    assert receipt["date"] == "2026-12-02" and all(
        st["M"]["first_date"] == "2026-12-01" for st in p["history"].values()
    )
    learner[0] += 86400
    assert api.settle_training({}, r["id"]) == receipt
