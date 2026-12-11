"""Verify the new PRD API with a published isolated textbook and real transactions."""

from copy import deepcopy
import json
from uuid import uuid4

import pytest
from flask import g

from app import create_app
from deci import store
from deci.api import signer
from deci.catalog import GLOBAL
from deci.challenge_bank import GAMES, validate_form
from deci.challenge_release import CATALOG
from deci.challenge_progress import metrics, today
from deci.identity import Learner
from ext import db

from game_fixtures import BOOK, UNIT, catalog, forms


@pytest.fixture
def app(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "animal-api-test" * 4,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "animal.db"),
        }
    )
    runner = app.test_cli_runner()
    assert runner.invoke(args=["init-deci"]).exit_code == 0
    with app.app_context():
        db.session.add_all([Learner(nickname="first"), Learner(nickname="second")])
        release = catalog()
        db.session.commit()
    manifest = tmp_path / "release.json"
    manifest.write_text(json.dumps(release, ensure_ascii=False), encoding="utf-8")
    result = runner.invoke(args=["deci-publish-unit", str(manifest)])
    assert result.exit_code == 0, (result.output, result.exception)
    app.config["TEST_MANIFEST"] = manifest
    return app


class Player:
    def __init__(self, app, uid=1):
        self.client = app.test_client()
        with app.app_context():
            self.token = signer().dumps(dict(role="learner", id=uid))

    def call(self, path, data=None, status=200, key=None):
        response = self.client.open(
            "/deci/v1/training/" + path,
            method="POST" if data is not None else "GET",
            json=data,
            headers={"Authorization": "Bearer " + self.token, "Idempotency-Key": key or uuid4().hex},
        )
        assert response.status_code == status, response.get_json()
        return response.get_json()

    def start(self, game, **kw):
        return self.call("rounds", dict(book_id=BOOK, unit_id=UNIT, game=game, **kw))

    def action(self, r, action="answer", status=200, sid=None, **fields):
        payload = dict(action=action, submission_id=sid or uuid4().hex, **fields)
        if r.get("current_form_id"):
            payload["form_id"] = r["current_form_id"]
        return self.call(f"rounds/{r['id']}/actions", payload, status)

    def settle(self, r):
        return self.call(f"rounds/{r['id']}/settle", {})


def test_catalog_and_unavailable_release(app):
    p = Player(app)
    listing = p.call("games")
    assert [x["id"] for x in listing["items"]] == list(GAMES)
    assert len(listing["items"]) == 24
    assert sum(x["exploration"] for x in listing["items"]) == 14
    assert {x["id"] for x in listing["items"] if x["scoring"] == "completion"} == {"S01", "S02", "S03", "S04"}
    info = p.call(f"books/{BOOK}/units/{UNIT}")
    assert all(g["available"] and g["counts"]["normal"] for g in info["games"])
    p.call("rounds", dict(book_id=BOOK, unit_id=UNIT, game="G01"), status=422)
    p.call("rounds", dict(book_id=BOOK, unit_id=UNIT, game="H01", difficulty="hard"), status=409)
    assert "24" in p.client.get("/deci/v1/training-guide").get_data(as_text=True)


def test_board_completion_separate_from_score_and_cannot_replay(app):
    p = Player(app)
    r = p.start("R01")
    assert r["actual_count"] == 2 and r["board"]["path_progress"] == 0
    ids = {c["label"]: c["id"] for c in r["board"]["cards"]}
    p.action(r, answer={"ids": [ids["书"], ids["book"]]}, status=422)
    bad = p.action(r, answer={"ids": [ids["book"], ids["地图"]]}, sid="same-bad-pair")
    assert bad["feedback"]["first"] == "incorrect"
    assert bad["round"]["board"]["path_progress"] == 0
    again = p.action(r, answer={"ids": [ids["book"], ids["地图"]]}, sid="same-bad-pair")
    assert bad == again
    p.action(r, answer={"ids": [ids["book"], ids["书"]]}, sid="same-bad-pair", status=409)
    r = p.action(r, answer={"ids": [ids["book"], ids["书"]]})["round"]
    p.action(r, answer={"ids": [ids["book"], ids["书"]]}, status=422)
    r = p.action(r, answer={"ids": [ids["map"], ids["地图"]]})["round"]
    outcome = p.settle(r)
    assert outcome == p.settle(r)
    assert (outcome["game_completed"], outcome["passed"], outcome["correct"], outcome["incorrect"]) == (
        True,
        False,
        1,
        1,
    )
    assert r["board"]["path_progress"] == 2
    wrong = p.call("rounds", dict(source="mistakes", previous_id=r["id"]))
    assert wrong["actual_count"] == 1 and {c["label"] for c in wrong["board"]["cards"]} == {"book", "书"}


def test_two_station_first_answers_and_frozen_media(app):
    p = Player(app)
    r = p.start("H01")
    rid = r["id"]
    assert set(r["items"][0]["face"]["media"]) == {"first"}
    p.action(r, answer={"choice_id": "quiet"}, status=409)
    p.action(r, "play", media_id="second", status=422)
    p.action(r, "play", media_id="first")
    p.action(r, answer={"choice_id": "quite"})
    r = p.action(r, answer={"choice_id": "quiet"})["round"]
    assert r["items"][0]["phase"] == 1 and r["score"]["judged"] == 0
    assert p.call(f"rounds/{rid}") == r
    assert Player(app, 2).call(f"rounds/{rid}", status=404)["code"] == "NOT_FOUND"
    result = app.test_cli_runner().invoke(args=["deci-form-availability", BOOK, UNIT, "h01-a", "disable"])
    assert result.exit_code == 0
    p.action(r, answer={"choice_id": "quiet"}, status=409)
    p.action(r, "play", media_id="second")
    r = p.action(r, answer={"choice_id": "quiet"})["round"]
    result = p.settle(r)
    assert result["game_completed"] and result["incorrect"] == 1
    assert p.call("rounds", dict(book_id=BOOK, unit_id=UNIT, game="H01"), status=409)["code"] == "EMPTY_POOL"


ORDINARY = {
    "H02": {"choice_id": "dock_a"},
    "H03": {"choice_id": "bout"},
    "H04": {"bounds": [1080, 1920]},
    "H05": {"fields": dict(object="key", reference="notebook", relation="under")},
    "R02": {"text": "延迟。"},
    "R04": {"fields": dict(position="went", lemma="go")},
    "R05": {"fields": dict(meaning="deal", evidence="response")},
    "R06": {"fields": dict(first="borrow", second="lend")},
    "R07": {"choice_id": "delay"},
    "R08": {"fields": dict(affix="less", meaning="without")},
    "R09": {"ids": ["vehicle", "bus", "school bus"]},
    "W01": {"text": "eceive"},
    "W02": {"text": "receive"},
    "W04": {"scenes": [dict(object="me", link="from", action="waking")]},
    "W05": {"text": "Heavy rain prevented us from going out."},
    "W06": {"fields": dict(first="cost-effective", second="easy to implement")},
}


@pytest.mark.parametrize(("game", "answer"), ORDINARY.items())
def test_deterministic_rule_accepts_reviewed_variant(app, game, answer):
    p = Player(app)
    r = p.start(game)
    if "prompt" in r["items"][0]["face"].get("media", {}):
        p.action(r, answer=answer, status=409)
        p.action(r, "play", media_id="prompt")
    out = p.action(r, answer=answer)
    assert out["feedback"]["verdict"] == "correct"
    assert out["round"]["state"] == "pending"
    score = p.settle(out["round"])
    assert score["passed"] and score["game_completed"]
    if GAMES[game].ability is None:
        assert score["coins"] == score["first_coins"] == 0


WRONG = {
    "H02": {"choice_id": "dock_b"},
    "H03": {"choice_id": "a"},
    "H04": {"bounds": [1100, 2100]},
    "H05": {"fields": dict(object="key", reference="notebook", relation="over")},
    "R02": {"text": "提前"},
    "R04": {"fields": dict(position="home", lemma="go")},
    "R05": {"fields": dict(meaning="deal", evidence="company")},
    "R06": {"fields": dict(first="borrow", second="borrow")},
    "R07": {"choice_id": "sell"},
    "R08": {"fields": dict(affix="less", meaning="with")},
    "R09": {"ids": ["school bus", "bus", "vehicle"]},
    "W01": {"text": "ecieve"},
    "W02": {"text": "recieve"},
    "W04": {"scenes": [dict(object="me", link="to", action="wake")]},
    "W05": {"text": "Heavy rain allowed us to go out."},
    "W06": {"fields": dict(first="cost-effective", second="cost-effective")},
}


@pytest.mark.parametrize("game", WRONG)
def test_wrong_first_answer_is_recoverable_and_not_replaced(app, game):
    p = Player(app)
    r = p.start(game)
    if "prompt" in r["items"][0]["face"].get("media", {}):
        p.action(r, "play", media_id="prompt")
    p.action(r, answer={}, status=422)
    first = p.action(r, answer=WRONG[game], sid="reliable-submit")
    assert first["feedback"]["verdict"] == "incorrect"
    assert first == p.action(r, answer=WRONG[game], sid="reliable-submit")
    assert first["round"] == p.call(f"rounds/{r['id']}")
    fixed = p.action(r, answer=ORDINARY[game])
    assert fixed["feedback"]["verdict"] == "correct"
    result = p.settle(fixed["round"])
    assert (result["incorrect"], result["correct"], result["game_completed"]) == (1, 0, True)


def test_panda_reversed_pair_and_exploration(app):
    p = Player(app)
    r = p.start("R03")
    ids = {card["label"]: card["id"] for card in r["board"]["cards"]}
    bad = p.action(r, answer={"ids": [ids["wide"], ids["blue"]]})["round"]
    r = p.action(bad, answer={"ids": [ids["narrow"], ids["wide"]]})["round"]
    result = p.settle(r)
    assert r["board"]["path_progress"] == 1 and len(r["board"]["cleared_card_ids"]) == 2
    assert result["incorrect"] == 1 and result["coins"] == result["first_coins"] == 0


def test_phases_and_cold_evidence_are_separate(app):
    p = Player(app)
    r = p.start("W03")
    out = p.action(r, answer={"choice_id": "progress"})["round"]
    assert "choices" not in out["items"][0]["face"]
    p.action(out, answer={"choice_id": "progress"}, status=422)
    r = p.action(out, answer={"text": "make progress"})["round"]
    assert p.settle(r)["coins"] == 0
    r = p.start("W03", cold=True)
    assert "choices" not in r["items"][0]["face"]
    r = p.action(r, answer={"text": "make progress"})["round"]
    assert p.settle(r)["coins"] > 0


def test_unknown_open_answer_is_reviewed_without_repaying(app):
    p = Player(app)
    r = p.start("W05")
    unknown = p.action(r, answer={"text": "The storm kept us at home."})
    assert unknown["feedback"]["verdict"] == "pending_review"
    outcome = p.settle(unknown["round"])
    assert outcome["game_completed"] and outcome["pending_review"] == 1 and outcome["passed"] is None
    cmd = ["deci-review-answer", "1", r["id"], r["current_form_id"]]
    runner = app.test_cli_runner()
    assert r["id"] in runner.invoke(args=["deci-list-answer-reviews", "1"]).output
    assert "The storm kept us at home." in runner.invoke(args=cmd).output
    result = runner.invoke(args=cmd + ["--verdict", "correct"])
    assert result.exit_code == 0, (result.output, result.exception)
    final = p.settle(r)
    assert final["correct"] == 1 and final["passed"] and final["coins"] == outcome["coins"]
    assert runner.invoke(args=["deci-list-answer-reviews", "1"]).output == ""
    assert runner.invoke(args=cmd + ["--verdict", "correct"]).exit_code != 0


def test_reviewed_retries_do_not_overwrite_first_wrong_answer(app):
    p = Player(app)
    r = p.start("W05")
    p.action(r, answer=WRONG["W05"])
    revised = p.action(r, answer={"text": "The storm kept our whole family at home."})
    assert revised["feedback"]["first"] == "incorrect"
    assert p.settle(r)["passed"] is None
    result = app.test_cli_runner().invoke(
        args=["deci-review-answer", "1", r["id"], r["current_form_id"], "--verdict", "correct"]
    )
    assert result.exit_code == 0
    outcome = p.settle(r)
    assert (outcome["correct"], outcome["incorrect"], outcome["pending_review"]) == (0, 1, 0)


def test_new_audited_sentence_frame_and_acoustic_boundaries(app):
    p = Player(app)
    r = p.start("W05")
    assert (
        p.action(r, answer={"text": "The storm prevented us from leaving the house."})["feedback"]["verdict"]
        == "correct"
    )
    p.settle(r)
    r = p.start("H04")
    p.action(r, "play", media_id="prompt")
    p.action(r, answer={"bounds": [1800, 1200]}, status=422)
    out = p.action(r, answer={"choice_id": "b"})
    assert out["feedback"]["intervals"] == {"selection": [1200, 1800], "target": [1200, 1800]}


def test_spelling_hint_and_exploration_do_not_unlock_or_award(app):
    p = Player(app)
    r = p.start("W01")
    hint = p.action(r, "hint")
    assert hint["feedback"]["hint_letter"] == {"index": 1, "letter": "e"}
    r = p.action(r, answer={"text": "receive"})["round"]
    result = p.settle(r)
    assert result["correct"] == result["assisted"] == 1
    assert result["coins"] == result["metrics"]["mastered"] == 0


def test_echo_only_records_private_local_completion(app):
    p = Player(app)
    r = p.start("S01")
    p.action(r, "complete", clip_id="a", status=422)
    p.action(r, "record", clip_id="a", duration_ms=299, audible=True, status=422)
    p.action(r, "record", clip_id="a", duration_ms=1200, audible=False, status=422)
    p.action(r, "record", clip_id="a", duration_ms=1200, audible=True)
    p.action(r, "play", media_id="sample")
    p.action(r, "compare")
    p.action(r, "record", clip_id="b", duration_ms=1000, audible=True)
    r = p.action(r, "complete", clip_id="b")["round"]
    result = p.settle(r)
    assert result["completed"] == 1 and result["judged"] == 0 and result["passed"] is None


@pytest.mark.parametrize("game", ["S02", "S03", "S04"])
def test_speech_default_is_unscored_and_rejects_client_grade(app, game):
    p = Player(app)
    r = p.start(game)
    assert r["scoring"] == "completion"
    p.action(r, answer={"text": "supported answer"}, status=422)
    if game == "S03":
        p.action(r, "play", media_id="prompt")
    r = p.action(r, "record", clip_id="client-id", duration_ms=1000, audible=True)["round"]
    assert p.settle(r)["passed"] is None


def test_calibrated_speech_treats_unreliable_as_unjudged_and_preserves_first(app):
    recognition = {"known": dict(reliable=True, transcript="an umbrella")}
    app.config["DECI_SPEECH_JUDGE"] = lambda **kw: recognition.get(kw["reference"])
    p = Player(app)
    r = p.start("S02")
    r = p.action(r, "record", recording_ref="noise1")["round"]
    assert r["state"] == "active" and r["items"][0]["first"] is None
    p.action(r, "record", recording_ref="noise2")
    r = p.action(r, "record", recording_ref="known")["round"]
    assert p.settle(r)["passed"]
    r = p.start("S02")
    for ref in ("a", "b", "c"):
        r = p.action(r, "record", recording_ref=ref)["round"]
    result = p.settle(r)
    assert result["unjudged"] == 1 and result["incorrect"] == 0 and result["passed"] is None


def test_speech_uses_reviewed_semantics(app):
    results = {
        "map": dict(
            reliable=True,
            transcript="It's across from the school.",
            slots=dict(destination="library", reference="school", relation="across from"),
        ),
        "forbidden": dict(reliable=True, transcript="Umbrellas keep you dry.", features=["head", "dry"]),
        "features": dict(
            reliable=True, transcript="It opens above your head and keeps you dry.", features=["head", "dry"]
        ),
    }
    app.config["DECI_SPEECH_JUDGE"] = lambda **kw: results[kw["reference"]]
    p = Player(app)
    r = p.start("S03")
    p.action(r, "play", media_id="prompt")
    assert p.settle(p.action(r, "record", recording_ref="map")["round"])["correct"] == 1
    r = p.start("S04")
    assert p.action(r, "record", recording_ref="forbidden")["feedback"]["verdict"] == "incorrect"
    result = p.settle(p.action(r, "record", recording_ref="features")["round"])
    assert result["game_completed"] and result["incorrect"] == 1


def test_review_uses_new_variant_without_adding_specialties_to_core(app, monkeypatch):
    instant = store.now()
    clock = [instant]
    monkeypatch.setattr(store, "now", lambda: clock[0])
    p = Player(app)
    r = p.start("R01")
    old_id = r["items"][0]["form_id"]
    ids = {c["label"]: c["id"] for c in r["board"]["cards"]}
    r = p.action(r, answer={"ids": [ids["book"], ids["书"]]})["round"]
    r = p.action(r, answer={"ids": [ids["map"], ids["地图"]]})["round"]
    p.settle(r)
    clock[0] += 86400
    due = p.call("reviews")
    assert (due["available"], due["unavailable"]) == (1, 1)
    round_ = p.call("rounds", dict(source="review", revision=due["revision"], game="R01"))
    assert round_["actual_count"] == 1 and round_["items"][0]["form_id"] != old_id
    ids = {c["label"]: c["id"] for c in round_["board"]["cards"]}
    p.settle(p.action(round_, answer={"ids": [ids["book"], ids["书"]]})["round"])
    unit = p.call(f"books/{BOOK}/units/{UNIT}")
    assert unit["metrics"]["mastered"] == 0
    assert set(unit["specialties"]) == {"contrast", "derivation"}


def test_textbook_wrong_answer_is_ready_for_correction_before_due_day(app, monkeypatch):
    clock = [store.now()]
    monkeypatch.setattr(store, "now", lambda: clock[0])
    p = Player(app)
    start = p.start("R01")
    assert p.call("reviews")["available"] == 0
    ids = {c["label"]: c["id"] for c in start["board"]["cards"]}
    mistake = p.action(start, answer={"ids": [ids["book"], ids["地图"]]})
    assert mistake["feedback"]["first"] == "incorrect"
    # Complete the game without letting a retry erase the wrong first answer.
    for en, zh in (("book", "书"), ("map", "地图")):
        start = p.action(start, answer={"ids": [ids[en], ids[zh]]})["round"]
    p.settle(start)
    listing = p.call("reviews")
    assert (listing["correction"], listing["scheduled"], listing["available"]) == (1, 0, 1)
    assert p.call("home")["review"] == listing
    corrected = p.call("rounds", dict(source="review", revision=listing["revision"], game="R01"))
    assert corrected["actual_count"] == 1
    clean_ids = {c["label"]: c["id"] for c in corrected["board"]["cards"]}
    p.settle(p.action(corrected, answer={"ids": [clean_ids["book"], clean_ids["书"]]})["round"])
    assert p.call("reviews")["available"] == 0
    assert p.call("rounds", dict(source="review", revision=listing["revision"]), status=409)["code"] == "REVIEW_CHANGED"
    with app.app_context():
        g.owner = "learner:1"
        content = store.get("game_edition", [BOOK, UNIT], owner=CATALOG)
        book = next(word for word in content["words"] if word["headword"] == "book")
        state = store.get("unit_progress", [BOOK, UNIT])["history"][book["id"]]["M"]
        assert state["level"] == "P1" and state["due"] > today()
    clock[0] += 86400
    next_day = p.call("reviews")
    assert (next_day["correction"], next_day["scheduled"]) == (0, 1)
    retest = p.call("rounds", dict(source="review", revision=next_day["revision"], game="R01"))
    assert retest["items"][0]["form_id"] != corrected["items"][0]["form_id"]
    retest_ids = {c["label"]: c["id"] for c in retest["board"]["cards"]}
    p.settle(p.action(retest, answer={"ids": [retest_ids["book"], retest_ids["书"]]})["round"])
    with app.app_context():
        g.owner = "learner:1"
        assert store.get("unit_progress", [BOOK, UNIT])["history"][book["id"]]["M"]["level"] == "P2"


def test_release_rejects_inconsistent_media_and_invalid_contract(app):
    broken = deepcopy(forms()["H01"])
    broken["face"]["media"]["second"] = broken["face"]["media"]["first"]
    with pytest.raises(ValueError, match="录音"):
        validate_form(broken)
    manifest = app.config["TEST_MANIFEST"]
    contents = json.loads(manifest.read_text(encoding="utf-8"))
    contents["words"][0]["forms"][0]["face"]["secret_answer"] = "quiet"
    manifest.write_text(json.dumps(contents, ensure_ascii=False), encoding="utf-8")
    result = app.test_cli_runner().invoke(args=["deci-publish-unit", str(manifest)])
    assert result.exit_code != 0
    with app.app_context():
        assert store.get("game_edition", [BOOK, UNIT], owner=CATALOG)["version"] == "qa-1"


def test_textbook_80_percent_unlock_and_reward_are_independent_of_exploration(app):
    with app.app_context():
        g.owner = "learner:1"
        book = store.get("book", BOOK, owner=GLOBAL)
        book["units"].append(dict(id="unit-2", name="下一单元", words=book["units"][0]["words"]))
        store.put("book", BOOK, book, owner=GLOBAL)
        index = store.get("game_unit_index", BOOK, owner=CATALOG)
        index["unit-2"] = index[UNIT]
        store.put("game_unit_index", BOOK, index, owner=CATALOG)
        content = store.get("game_edition", [BOOK, UNIT], owner=CATALOG)
        total = len(content["words"])
        threshold = (4 * total + 4) // 5
        word = next(w for w in content["words"] if w["headword"] == "book")
        prior = [w for w in content["words"] if w != word][: threshold - 1]
        history = {w["id"]: {a: dict(level="P2", due="2099-01-01") for a in "MFU"} for w in prior}
        history[word["id"]] = dict(
            M=dict(level="P1", due=today(), first_form="r01-a", first_variant=["R01", "a"]),
            F=dict(level="P2"),
            U=dict(level="P2"),
        )
        p = dict(book_id=BOOK, unit_id=UNIT, clear=None, history=history)
        p["metrics"] = metrics(content, p)
        store.put("unit_progress", [BOOK, UNIT], p)
        db.session.commit()
    player = Player(app)
    assert not player.call(f"books/{BOOK}/map")["units"][1]["unlocked"]
    exploring = player.start("R03")
    ids = {c["label"]: c["id"] for c in exploring["board"]["cards"]}
    player.action(exploring, answer={"ids": [ids["narrow"], ids["wide"]]})
    assert player.settle(exploring)["first_coins"] == 0
    assert not player.call(f"books/{BOOK}/map")["units"][1]["unlocked"]
    round_ = player.start("R01")
    assert round_["items"][0]["form_id"] == "r01-alt"
    ids = {c["label"]: c["id"] for c in round_["board"]["cards"]}
    player.action(round_, answer={"ids": [ids["book"], ids["书"]]})
    player.action(round_, answer={"ids": [ids["map"], ids["地图"]]})
    result = player.settle(round_)
    assert result["metrics"]["mastered"] == threshold and result["first_coins"] == 20
    assert player.settle(round_) == result
    assert player.call(f"books/{BOOK}/map")["units"][1]["unlocked"]
