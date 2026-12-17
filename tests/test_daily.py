"""Daily contest acceptance scenarios using a real app, database and virtual Shanghai clock."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
from uuid import uuid4

import pytest

from app import create_app
from deci import daily_rules as rules
from deci import store
from deci.api import signer
from deci.identity import Learner
from ext import db

GRADE = 6
DEC = rules.parse_day("2026-12-01")


def sample(day, grade=GRADE):
    questions = []
    for idx, name in enumerate(("quiet", "broad", "short", "tall"), 1):
        options = [
            dict(id=chr(97 + i), label=label) for i, label in enumerate(("正确释义", "词义甲", "词义乙", "词义丙"))
        ]
        questions.append(
            dict(
                id=f"q{idx}",
                word_id=name,
                kind="meaning",
                headword=name,
                phonetics="/test/",
                options=options,
                answer="a",
                sense="测试义项",
                explanation="请核对词义。",
            )
        )
    words = ("book", "apple", "bird")
    for idx, name in enumerate(words, 5):
        options = [dict(id=chr(97 + i), label=label) for i, label in enumerate((name, "dog", "banana", "pear"))]
        questions.append(
            dict(
                id=f"q{idx}",
                word_id=name,
                kind="listening",
                options=options,
                answer="a",
                audio_url=f"/deci/static/assets/voice/{name}.wav",
                sense="听音识词",
                explanation="请复听。",
            )
        )
    for idx, (name, keys) in enumerate((("gas", "gabsc"), ("bookkeeping", "ookkkpetingboe"), ("map", "mzap")), 8):
        if name == "bookkeeping":
            name, keys = "need", "nexed"
        questions.append(
            dict(
                id=f"q{idx}",
                word_id=name,
                kind="spelling",
                keys=list(keys),
                answer=name,
                phonetics="/test/",
                gloss="测试释义",
                sense="测试义项",
                explanation="请核对拼写。",
            )
        )
    return dict(day=day.isoformat(), grade=grade, version="v1", reviewed=True, questions=questions)


@pytest.fixture
def contest(tmp_path, monkeypatch, game_audio):
    now = [rules.midnight(DEC) + 12_000]
    monkeypatch.setattr(rules, "now_ms", lambda: now[0])
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "daily-test-key-" * 4,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "daily.db"),
        }
    )
    runner = app.test_cli_runner()
    assert runner.invoke(args=["init-deci"]).exit_code == 0
    with app.app_context():
        for i in range(1, 5):
            db.session.add(Learner(id=i, nickname=f"User {i}"))
            p = store.profile(owner=f"learner:{i}")
            p["balance"] = 860 if i < 4 else 10
            store.put("profile", "me", p, owner=f"learner:{i}")
        db.session.commit()

    def jump(day, offset=12_000):
        now[0] = rules.midnight(day) + offset

    def publish(pack):
        path = tmp_path / "pack.json"
        path.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
        return runner.invoke(args=["deci-daily-publish", str(path)])

    def close():
        result = runner.invoke(args=["deci-daily-finalize"])
        assert result.exit_code == 0, (result.output, result.exception)

    return app, now, jump, publish, close


class Player:
    def __init__(self, app, user=1):
        self.browser = app.test_client()
        with app.app_context():
            self.token = signer().dumps(dict(role="learner", id=user))

    def call(self, route="", payload=None, status=200, key=None):
        path = "/deci/v1/daily" + route
        result = self.browser.open(
            path,
            method="POST" if payload is not None else "GET",
            json=payload,
            headers={"Authorization": "Bearer " + self.token, "Idempotency-Key": key or uuid4().hex},
        )
        assert result.status_code == status, (path, result.status_code, result.json)
        return result.json

    def enroll(self, month="2026-12", grade=GRADE, status=200, confirm=True):
        return self.call("/enroll", dict(month=month, grade=grade, confirm=confirm), status)

    def start(self):
        p = self.call("/preflight")
        return self.call(
            "/rounds",
            dict(day=p["day"], grade=p["grade"], version=p["version"], media_ready=[q["id"] for q in p["audio"]]),
        )

    def action(self, r, verb, payload, status=200):
        return self.call(f"/rounds/{r['id']}/{verb}", payload, status)

    def finish(self, r, pack, now, score=10, duration=900, between=0, slow_first=None):
        for q in pack["questions"][r["answered"] :]:
            if r["next_pending"]:
                now[0] += between
                r = self.action(r, "ready", dict(number=r["answered"] + 1))
            correct = int(q["id"][1:]) <= score
            if q["kind"] == "listening":
                r = self.action(r, "played", dict(question_id=q["id"]))
            now[0] += slow_first if slow_first is not None and q["id"] == "q1" else duration
            data = dict(question_id=q["id"], submission_id=uuid4().hex)
            if q["kind"] == "spelling":
                indexes = list(enumerate(q["keys"]))
                keys = []
                for letter in q["answer"]:
                    index, _ = next(pair for pair in indexes if pair[1] == letter)
                    indexes = [pair for pair in indexes if pair[0] != index]
                    keys.append(str(index))
                data["keys"] = keys if correct else list(reversed(keys))
            else:
                data["choice_id"] = q["answer"] if correct else next(
                    option["id"] for option in q["options"] if option["id"] != q["answer"]
                )
            r = self.action(r, "answers", data)
        return r


def test_enrollment_is_explicit_atomic_and_month_scoped(contest):
    app, _, jump, _, _ = contest
    player = Player(app)
    unregistered = player.call()
    assert (unregistered["balance"], unregistered["state"], unregistered["refund_possible"]) == (
        860,
        "not_enrolled",
        True,
    )
    assert player.enroll(confirm=False, status=422)["code"] == "CONFIRM_REQUIRED"

    def simultaneous():
        return Player(app).enroll()

    with ThreadPoolExecutor(max_workers=2) as executor:
        replies = [f.result() for f in (executor.submit(simultaneous), executor.submit(simultaneous))]
    assert replies[0] == replies[1] and replies[0]["balance"] == 360
    assert player.enroll(grade=8)["grade"] == GRADE
    assert Player(app, 4).enroll(status=409)["code"] == "INSUFFICIENT_COINS"
    player.call("/rounds", dict(day="2026-12-01", grade=6, version="v1", media_ready=["q5", "q6", "q7"]), status=409)
    assert player.call()["state"] == "maintenance"
    jump(rules.parse_day("2026-12-25"))
    assert not Player(app, 2).call()["refund_possible"]
    jump(rules.parse_day("2027-01-01"))
    assert not player.call()["enrolled"]
    assert player.enroll(status=409)["code"] == "DAY_CHANGED"


def test_content_validation_preflight_same_pack_and_private_open_round(contest):
    app, now, _, publish, _ = contest
    pack = sample(DEC)
    bad = sample(DEC)
    bad["questions"][-1]["word_id"] = bad["questions"][0]["word_id"]
    assert publish(bad).exit_code != 0
    bad = sample(DEC)
    bad["questions"][8]["keys"] = ["n", "e", "d", "x"]
    assert publish(bad).exit_code != 0
    assert publish(pack).exit_code == 0
    changed = sample(DEC) | {"version": "another"}
    assert publish(changed).exit_code != 0
    a, b = Player(app), Player(app, 2)
    a.enroll()
    b.enroll()
    pre = a.call("/preflight")
    assert pre == b.call("/preflight") and len(pre["audio"]) == 3
    payload = dict(day=pre["day"], grade=pre["grade"], version=pre["version"], media_ready=["q5", "q5", "q6"])
    assert a.call("/rounds", payload, status=409)["code"] == "AUDIO_NOT_READY"
    assert a.call()["opportunities_left"] == 1
    ra, rb = a.start(), b.start()
    assert ra["question"] == rb["question"] and "answer" not in ra["question"]
    assert a.call("/rounds", payload)["id"] == ra["id"]
    b.call(f"/rounds/{ra['id']}", status=404)
    submitted = dict(question_id="q1", choice_id="a", submission_id="first-submission")
    first = a.action(ra, "answers", submitted)
    assert first["question"] is None and first["next_pending"] and "review" not in first
    assert a.action(ra, "answers", submitted)["answered"] == 1
    assert a.action(ra, "answers", submitted | {"choice_id": "b"}, 409)["code"] == "KEY_REUSED"
    assert Player(app).call(f"/rounds/{ra['id']}")["answered"] == 1
    now[0] += 4000
    new = a.action(ra, "ready", {"number": 2})
    assert new["question"]["id"] == "q2"
    now[0] += 1000
    assert a.action(ra, "ready", {"number": 2})["question_opened_ms"] == new["question_opened_ms"]
    assert a.action(ra, "abandon", {"confirm": False}, 422)["code"] == "CONFIRM_REQUIRED"
    assert a.action(ra, "abandon", {"confirm": True})["state"] == "abandoned"
    ended = a.call(f"/rounds/{ra['id']}")
    assert len(ended["review"]) == 1 and "solution" not in ended["review"][0] and ended["result"] is None
    assert a.call()["opportunities_left"] == 0


def test_scoring_milliseconds_listening_gate_and_share(contest):
    app, now, _, publish, _ = contest
    pack = sample(DEC)
    assert publish(pack).exit_code == 0
    a, b, c = (Player(app, i) for i in range(1, 4))
    for p in (a, b, c):
        p.enroll()
    ra = a.finish(a.start(), pack, now, score=10, duration=1500, slow_first=3001, between=200)
    rb = b.finish(b.start(), pack, now, score=9, duration=950)
    rc = c.finish(c.start(), pack, now, score=1, duration=450)
    assert ra["result"]["correct"] == 10 and ra["result"]["rewards"] == dict(completion=20, perfect=30, refund=0)
    assert ra["result"]["fast_correct"] == 9 and not ra["result"]["royal"]
    assert ra["result"]["elapsed_ms"] > rb["result"]["elapsed_ms"]
    assert rc["result"]["rewards"] == dict(completion=20, perfect=0, refund=0)
    assert rc["ranking"]["reason"] == "below_threshold"
    rankings = a.call("/boards?grade=6")
    assert [r["correct"] for r in rankings["items"]] == [10, 9]
    assert all(r["stars"] is None for r in rankings["items"])
    assert "owner" not in rankings["items"][0]
    review = b.call(f"/rounds/{rb['id']}?filter=wrong")["review"]
    assert len(review) == 1 and "solution" in review[0]
    card = a.action(ra, "share", {"score": True, "time": False})
    assert card["correct"] == 10 and card["elapsed_ms"] is None and "review" not in card
    assert a.action(ra, "answers", {"choice_id": "a", "question_id": "q1", "submission_id": "another-attempt"}, 409)
    with app.app_context():
        assert store.records("unit_progress", owner="learner:1") == []


def test_midnight_invalid_actions_and_cancel_do_not_reward(contest):
    app, now, jump, publish, close = contest
    pack = sample(DEC)
    assert publish(pack).exit_code == 0
    a = Player(app)
    a.enroll()
    r = a.start()
    for q in pack["questions"][:4]:
        if r["next_pending"]:
            r = a.action(r, "ready", dict(number=r["answered"] + 1))
        r = a.action(r, "answers", dict(question_id=q["id"], choice_id="a", submission_id=uuid4().hex))
    r = a.action(r, "ready", {"number": 5})
    audio_answer = dict(question_id="q5", choice_id="a", submission_id="hear-before-submit")
    assert a.action(r, "answers", audio_answer, 409)["code"] == "AUDIO_NOT_PLAYED"
    a.action(r, "played", {"question_id": "q5"})
    a.action(r, "answers", audio_answer)
    jump(DEC + timedelta(days=1))
    expired = a.call(f"/rounds/{r['id']}")
    assert expired["state"] == "expired" and expired["answered"] == 5
    assert all("solution" not in q for q in expired["review"]) and expired["result"] is None
    assert a.call()["previous_round_id"] == r["id"]
    current = sample(DEC + timedelta(days=1))
    assert publish(current).exit_code == 0
    rd = a.start()
    command = app.test_cli_runner().invoke(args=["deci-daily-cancel", current["day"], "6", "--reason", "音频故障"])
    assert command.exit_code == 0
    assert a.call(f"/rounds/{rd['id']}")["state"] == "cancelled"
    assert a.call()["balance"] == 360
    close()
    assert a.call("/boards?grade=6&day=2026-12-01")["state"] == "settled"


def test_refund_day_twelve_once_and_streak_ignores_cancelled_date(contest):
    app, now, jump, publish, _ = contest
    a = Player(app)
    a.enroll()
    for i in range(14):
        date = DEC + timedelta(days=i)
        jump(date)
        pack = sample(date)
        assert publish(pack).exit_code == 0
        if i == 1:
            assert (
                app.test_cli_runner().invoke(args=["deci-daily-cancel", pack["day"], "6", "--reason", "维护"]).exit_code
                == 0
            )
            continue
        if i == 3:
            continue
        result = a.finish(a.start(), pack, now)["result"]
        if i == 2:
            assert (result["streak"], result["shields"]) == (2, 1)
        if i == 4:
            assert (result["streak"], result["shields"], result["shield_used"]) == (3, 0, True)
        if i < 13:
            assert result["rewards"]["refund"] == 0
    assert (result["completed_days"], result["rewards"]["refund"], result["balance"]) == (12, 500, 1460 + 12 * 3 + 5 + 12)
    with app.app_context():
        ledger = store.records("ledger", owner="learner:1")
        assert sum(r["reason"] == "daily:refund:2026-12" for r in ledger) == 1
        assert [r["amount"] for r in ledger if r["reason"].startswith("checkin/") and r["reason"].count("/") == 1] == [3] * 12
        assert sorted(r["amount"] for r in ledger if r["reason"].startswith("checkin/streak/")) == [5, 12]


def test_finalists_snapshot_separate_scores_forfeiture_and_champion(contest):
    app, now, jump, publish, close = contest
    date = rules.parse_day("2026-12-24")
    jump(date)
    qualifier = sample(date)
    assert publish(qualifier).exit_code == 0
    a, b, c = (Player(app, i) for i in range(1, 4))
    for p in (a, b):
        p.enroll()
        p.finish(p.start(), qualifier, now)
    assert a.call("/boards?scope=month&grade=6")["state"] == "provisional"
    date += timedelta(days=1)
    jump(date)
    close()
    close()
    assert a.call()["qualification_paid"] and a.call()["balance"] == 470 + 3
    assert a.call("/boards?scope=final&grade=6")["items"] == []
    assert a.call("/boards?scope=month&grade=6")["state"] == "settled"
    grade_update = dict(month="2026-12", grade=7, confirm=True)
    assert b.call("/grade", grade_update, 409)["code"] == "FINAL_FORFEIT_CONFIRM"
    assert b.call("/grade", grade_update | {"accept_forfeit": True})["effective_day"] == "2026-12-26"
    assert b.call()["grade"] == 6
    assert c.enroll()["grade"] == 6  # Too late for qualification; still eligible for ordinary daily competition.
    final = sample(date)
    assert publish(final).exit_code == 0
    a.finish(a.start(), final, now, score=9)
    b.finish(b.start(), final, now, score=10)
    c.finish(c.start(), final, now, score=10, duration=500)
    assert c.call("/boards?grade=6")["me"]["rank"] == 1
    assert not c.call("/boards?scope=final_day&grade=6")["me"]
    jump(date + timedelta(days=1))
    close()
    assert b.call()["final_status"] == "forfeited" and b.call()["grade"] == 7
    assert a.call("/boards?scope=final&grade=6")["me"]["stars"] == 8
    assert [r["correct"] for r in a.call("/boards?scope=final&grade=6")["items"]] == [9]
    jump(rules.parse_day("2027-01-01"))
    close()
    close()
    assert a.call()["balance"] == 790 + 2 * 3
    assert a.call()["totems"] == [12]
    assert a.call("/boards?scope=final&grade=6&day=2026-12-31")["champion"]["stars"] == 8
    assert len(a.call("/history?month=2026-12")["items"]) == 2


def test_totem_collection_does_not_duplicate_theme_and_bonuses(contest):
    from deci.daily_settlement import apply_payout, queue

    app, _, _, _, _ = contest
    with app.app_context():
        owner = "learner:1"
        store.put("dc_collection", "totems", dict(themes=list(range(1, 12)), rewarded=False), owner=owner)
        queue(owner, "champion", "2025-01", theme=1)
        queue(owner, "champion", "2025-12", theme=12)
        queue(owner, "champion", "2026-12", theme=12)
        db.session.commit()
        rows = store.records("dc_payout", owner=rules.AWARDS)
        db.session.commit()
        for row in sorted(rows, key=lambda x: x["id"]):
            apply_payout(row)
            apply_payout(row)
        assert store.profile(owner=owner)["balance"] == 860 + 300 * 3 + 1000
        assert store.get("dc_collection", "totems", owner=owner) == dict(themes=list(range(1, 13)), rewarded=True)


def test_exact_ranking_tie_breakers():
    from deci.daily_settlement import ranked

    base = dict(correct=9, elapsed_ms=1000, submitted_ms=5000)
    result = ranked(
        [
            dict(base, round_id="z"),
            dict(base, round_id="a"),
            dict(base, submitted_ms=4999, round_id="c"),
            dict(base, elapsed_ms=999, round_id="d"),
            dict(base, correct=10, elapsed_ms=2000, round_id="e"),
        ]
    )
    assert [x["round_id"] for x in result] == ["e", "d", "c", "a", "z"]
    assert [x["stars"] for x in result] == [10, 8, 8, 5, 5]
