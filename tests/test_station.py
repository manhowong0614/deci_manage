"""Animal station invariants using the actual textbook and idempotent API."""

from collections import defaultdict
from copy import deepcopy
from datetime import datetime
from uuid import uuid4

from flask import g

from deci import station, store as s
from deci.challenge_progress import ZONE, edition, progress
from deci.challenge_release import CATALOG
from deci.station_catalog import SKILLS, evaluate, signature, solutions
from ext import db
from game_fixtures import BOOK, UNIT, make
from test_animal_games import Player, app  # noqa: F401


def at(monkeypatch, value):
    stamp = int(datetime.fromisoformat(value).replace(tzinfo=ZONE).timestamp())
    monkeypatch.setattr(s, "now", lambda: stamp)
    return stamp


def send(player, path="", body=None, *, status=200, key=None):
    response = player.client.open(
        "/deci/v1/station" + path,
        method="GET" if body is None else "POST",
        json=body,
        headers={"Authorization": "Bearer " + player.token, "Idempotency-Key": key or uuid4().hex},
    )
    assert response.status_code == status, response.get_json()
    return response.get_json()


def act(player, session, action="answer", **data):
    body = dict(action=action, submission_id=uuid4().hex, **data)
    if session.get("question_id"):
        body["question_id"] = session["question_id"]
    return send(player, f"/sessions/{session['id']}/actions", body)


def snapshot(app, kind, key):
    with app.app_context():
        g.owner = "learner:1"
        return s.get(kind, key)


def textbook_round(player):
    r = player.start("R01", count=2)
    by_label = {c["label"]: c["id"] for c in r["board"]["cards"]}
    for a, b in (("book", "书"), ("map", "地图")):
        r = player.action(r, answer={"ids": [by_label[a], by_label[b]]})["round"]
    return player.settle(r)


def setup_learned(app, *, tasks=False, formal=False):
    """Add clearly scoped fixtures for multiple reviewed forms and genuine learned meanings."""
    with app.app_context():
        g.owner = "learner:1"
        content = edition(BOOK, UNIT)
        p = progress(BOOK, UNIT)
        p["history"] = {}
        s.put("animal_pointer", "last", dict(book_id=BOOK, unit_id=UNIT))
        candidates = (
            dict(under="在下面", across="穿过", beside="在旁边", behind="在后面", avoid="避开", stripe="条纹")
            if tasks
            else dict(apple="苹果", orange="橙子", pear="梨")
        )
        for key, (word, gloss) in enumerate(candidates.items()):
            wid = f"station-w{key}"
            variants = [
                dict(
                    make("W01", {"accepted": [word]}, mask=word[0] + "_" * (len(word) - 1)),
                    id=f"{wid}-spell",
                    variant_key="spelling",
                ),
                dict(make("R02", {"accepted": [gloss]}), id=f"{wid}-read", variant_key="read"),
                dict(
                    make("R01", {"pair": [word, gloss]}, cards=[dict(id=t, label=t) for t in (word, gloss)]),
                    id=f"{wid}-match",
                    variant_key="meaning-cards",
                ),
            ]
            content["words"].append(dict(id=wid, headword=word, gloss_zh=gloss, forms=variants))
            p["history"][wid] = {"M": dict(level="P2", last_at=s.now() - 500000)}
            if formal and key == 0:
                p["history"][wid]["M"] = dict(
                    level="P1",
                    last_at=s.now() - 500000,
                    first_form="old",
                    first_variant=["R01", "old"],
                    first_date="2026-11-30",
                    due="2026-12-01",
                )
        s.put("unit_progress", [BOOK, UNIT], p)
        s.put("game_edition", [BOOK, UNIT], content, owner=CATALOG)
        s.put("station_eligible", "textbook", dict(round_id="fixture", at=s.now()))
        db.session.commit()


def answer_for(app, session):
    stored = snapshot(app, station.SESSION, session["id"])
    item = next(i for i in stored["items"] if i["id"] == session["question_id"])
    return (
        {"choice_id": item["choice_solution"]}
        if "choice_solution" in item
        else {"text": item["form"]["answer"]["accepted"][0]}
    )


def pass_story(app, player):
    r = send(player, "/sessions", {"kind": "story"})
    assert r == send(player, "/sessions", {"kind": "story"}) == send(player, "/sessions/" + r["id"])
    while r["state"] == "active":
        r = act(player, r, answer=answer_for(app, r))["session"]
    return r


def test_preview_and_adopt_after_real_textbook_round(app):
    p = Player(app)
    other = Player(app, 2)
    assert send(p)["eligible"] is False
    assert send(p, "/adopt", {}, status=403)["code"] == "NOT_ELIGIBLE"
    assert snapshot(app, station.STATION, "lili") is None
    assert textbook_round(p)["correct"] == 2
    assert send(p)["eligible"] is True and not send(other)["eligible"]
    first = send(p, "/adopt", {})
    assert first["id"] == send(p, "/adopt", {})["id"]
    assert first["story"] == "C01" and first["days"] == 0
    assert send(p, "/trial", {"action": "choose", "choice_id": "roof"})["passed"]
    assert not send(p)["day_counted"] and send(p)["try_seen"]
    assert not send(other)["adopted"]


def test_three_days_new_third_stage_and_midnight_replay(app, monkeypatch):
    p = Player(app)
    at(monkeypatch, "2026-12-01T23:58:00")
    setup_learned(app)
    before = snapshot(app, "unit_progress", [BOOK, UNIT])
    send(p, "/adopt", {})
    forms = set()
    for when, stage in (("2026-12-01T23:59:59", 1), ("2026-12-03T01:00:00", 2), ("2026-12-04T01:00:00", 3)):
        at(monkeypatch, when)
        r = pass_story(app, p)
        receipt = r["snapshot"]
        assert (receipt["day"], receipt["stage"], receipt["growth_day"], receipt["correct"]) == (
            when[:10],
            stage,
            True,
            3,
        )
        item_ids = {i["form"]["id"] for i in snapshot(app, station.SESSION, r["id"])["items"]}
        if stage == 3:
            assert not item_ids.intersection(forms)
        forms.update(item_ids)
        if stage < 3:
            assert send(p, "/sessions", {"kind": "story"}, status=409)["code"] == "DAY_ALREADY_COUNTED"
        if stage == 1:
            at(monkeypatch, "2026-12-02T00:00:00")
            assert send(p, "/sessions/" + r["id"] + "/settle", {}) == receipt
    assert send(p)["skills"]["climb"]["level"] == "learned"
    assert send(p)["story_status"] == {"state": "choose", "next_plan": "C02"}
    assert send(p, "/plans", {"code": "C02"})["story"] == "C02"
    assert send(p)["story_status"]["state"] == "waiting"
    history = send(p, "/history")
    assert history["days"] == 3 and len(history["awards"]) == 1 and len(history["items"]) == 3
    assert snapshot(app, "unit_progress", [BOOK, UNIT]) == before
    assert snapshot(app, "profile", "me") is None


def test_only_authorized_first_answer_counts_for_textbook(app, monkeypatch):
    p = Player(app)
    at(monkeypatch, "2026-12-02T10:00:00")
    setup_learned(app, formal=True)
    send(p, "/adopt", {})
    r = send(p, "/sessions", {"kind": "story"})
    seen = 0
    while r["state"] == "active":
        data = act(p, r, answer=answer_for(app, r))
        seen += data["feedback"]["official"] == "recorded"
        r = data["session"]
    assert seen == 1 and r["snapshot"]["textbook"]["coins"] > 0
    assert snapshot(app, "unit_progress", [BOOK, UNIT])["history"]["station-w0"]["M"]["level"] == "P2"
    assert send(p, "/sessions/" + r["id"] + "/settle", {}) == r["snapshot"]


def test_board_world_resume_project_and_no_double_growth(app, monkeypatch):
    p = Player(app)
    at(monkeypatch, "2026-12-02T10:00:00")
    setup_learned(app, tasks=True)
    send(p, "/adopt", {})
    with app.app_context():
        g.owner = "learner:1"
        profile = station.state()
        for code, skill in zip(("C01", "C02", "C03"), SKILLS):
            profile["plans"][code] = dict(station.plan_start(code), stage=3, completed_at=s.now())
            profile["skills"][skill] = dict(label=SKILLS[skill], level="learned", uses=[])
            profile["awards"][code] = dict(artifact=code, skill=skill)
        profile["story"] = None
        station.save(profile)
        db.session.commit()
    home = send(p, "/projects", {"code": "shelter"})
    assert len(home["board"]) == 3
    first = home["board"][0]
    assert first["project"]["code"] == "shelter"
    original = {x["id"] for x in home["board"]}
    rpl = send(p, "/board", {"replace_id": home["board"][-1]["id"]})
    assert {x["id"] for x in rpl["board"]}.intersection(original) == original - {home["board"][-1]["id"]}
    home = rpl
    task = station.CATALOG[first["id"]]
    r = send(p, "/sessions", {"kind": "task", "task_id": first["id"]})
    answer = solutions(task)[0]
    assert act(p, r, "draft", answer=answer)["session"]["draft"] == answer
    assert send(p, "/sessions/" + r["id"])["draft"] == answer
    send(p, "/projects", {"code": "platform"})
    result = act(p, r, answer=answer)["session"]["snapshot"]
    assert result["growth_day"] and result["project"]["project"] == "shelter"
    home = send(p, "/projects", {"code": "shelter"})
    assert home["projects"][1]["slots"][0]["session_id"] == r["id"]
    options = home["keepsake_options"]["route"]
    assert send(p, "/keepsakes", {"type": "route", "item": options[0]})["keepsakes"]["route"] == options[0]
    assert send(p, "/keepsakes", {"type": "route", "item": options[1]})["keepsakes"]["route"] == options[0]
    at(monkeypatch, "2026-12-03T10:00:00")
    work = send(p)["board"][0]
    assert work["project"]["code"] == "shelter" and work["type"] == "build"
    r = send(p, "/sessions", {"kind": "task", "task_id": work["id"]})
    done = act(p, r, answer=solutions(station.CATALOG[work["id"]])[0])["session"]["snapshot"]
    assert done["project"]["artifact"] == "树屋避雨角"
    home = send(p)
    route = next(c for c in home["board"] if c["type"] == "route")
    r = send(p, "/sessions", {"kind": "task", "task_id": route["id"]})
    assert r["facility"] == "shelter"
    act(p, r, "facility", choice_id="parked")
    a = solutions(station.CATALOG[route["id"]])[0]
    assert act(p, r, answer=a)["feedback"]["code"] == "basket_parked"
    act(p, r, "facility", choice_id="carried")
    assert not act(p, r, answer=a)["session"]["snapshot"]["growth_day"]
    assert send(p)["days"] == 2


def test_eighteen_structurally_distinct_variants_and_open_route_alternatives():
    families = defaultdict(list)
    all_tasks = station.CATALOG.values()
    assert len(all_tasks) == len({t["signature"] for t in all_tasks}) == 18
    for task in all_tasks:
        approved = solutions(task)
        assert approved
        families[(task["type"], task["family"])].append({s.digest(a) for a in approved})
        renamed = deepcopy(task)
        renamed.update(title="same task with another skin", family="other name")
        assert signature(renamed) == task["signature"]
        for valid in approved:
            clues = [c["id"] for c in task["world"].get("clues", [])]
            assert evaluate(task, valid, SKILLS, clues)[0] == "correct"
            if task["type"] == "investigate":
                assert evaluate(task, valid, SKILLS)[0] == "unseen_evidence"
    assert len(families) == 9
    assert all(len(pair) == 2 and pair[0] != pair[1] for pair in families.values())
    assert any(task["type"] == "route" and len(solutions(task)) >= 2 for task in all_tasks)


def test_short_retry_and_generic_review_never_spends_growth(app, monkeypatch):
    p = Player(app)
    at(monkeypatch, "2026-12-02T23:58:00")
    setup_learned(app, formal=True)
    send(p, "/adopt", {})
    baseline = snapshot(app, "unit_progress", [BOOK, UNIT])
    review = send(p, "/sessions", {"kind": "review"})
    while review["state"] == "active":
        reply = act(p, review, answer=answer_for(app, review))
        assert reply["feedback"]["official"] == "practice"
        review = reply["session"]
    assert review["snapshot"]["kind"] == "review" and not review["snapshot"]["growth_day"]
    assert snapshot(app, "unit_progress", [BOOK, UNIT]) == baseline
    assert snapshot(app, "profile", "me") is None

    story = send(p, "/sessions", {"kind": "story"})
    attempts = []
    while story["state"] == "active":
        q = next(q for q in story["questions"] if q["id"] == story["question_id"])
        if q["key"]:
            body = dict(submission_id=uuid4().hex, question_id=q["id"], action="reveal")
            attempts.append((story["id"], body))
            at(monkeypatch, "2026-12-03T00:00:05")
            reply = send(p, f"/sessions/{story['id']}/actions", body)
            assert reply["feedback"]["code"] == "revealed"
            story = reply["session"]
        else:
            story = act(p, story, answer=answer_for(app, story))["session"]
    assert (story["snapshot"]["passed"], story["snapshot"]["reason"]) == (False, "key_incorrect")
    sid, body = attempts[0]
    assert send(p, f"/sessions/{sid}/actions", body)["session"] == story
    first = {i["form"]["id"] for i in snapshot(app, station.SESSION, sid)["items"]}
    retry = send(p, "/sessions", {"kind": "story"})
    second = {i["form"]["id"] for i in snapshot(app, station.SESSION, retry["id"])["items"]}
    assert not first.intersection(second)
    assert retry["attempt"] == 2
