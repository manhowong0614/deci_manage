"""Regression checks for the one-issue scheduler and the reviewed local pool."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from deci import daily_content as content, daily_rules as rules, daily_settlement as boards
from run_web import daily_worker
from test_daily import DEC, Player, contest, sample  # noqa: F401


def test_challenge_and_boards_follow_the_same_shanghai_issue(contest):
    app, now, jump, _, _ = contest
    p = Player(app)
    p.enroll()
    with app.app_context():
        content.prepare_issue()
    home = p.call()
    assert home["server_now_ms"] == now[0]
    assert home["issue"] == p.call("/boards")["issue"] == "20261201"
    assert p.call("/preflight")["day"] == home["day"]
    jump(DEC + timedelta(days=1), 0)
    assert p.call()["state"] == p.call("/boards")["state"] == "maintenance"
    assert p.call("/boards?day=2026-12-01")["issue"] == "20261201"
    with app.app_context():
        content.prepare_issue()
    assert p.call()["state"] == "ready"
    assert p.call()["issue"] == p.call("/boards")["issue"] == "20261202"
    assert p.call("/preflight")["day"] == "2026-12-02"


def test_cli_read_only_then_preserves_reviewed_versions(contest):
    app, _, _, publish, _ = contest
    runner = app.test_cli_runner()
    assert publish(sample(DEC)).exit_code == 0
    cmd = ["deci-daily-prepare"]
    check = runner.invoke(args=cmd + ["--dry-run"])
    assert check.exit_code == 0 and "预检待补 8" in check.output
    with app.app_context():
        assert rules.pack_record(DEC, 1) is None
    issued = runner.invoke(args=cmd)
    assert issued.exit_code == 0 and "新增 8" in issued.output
    with app.app_context():
        assert rules.pack_record(DEC, 6) == dict(sample(DEC), state="published")
        assert rules.pack_record(DEC + timedelta(days=1), 1) is None


def test_concurrent_retries_publish_one_complete_issue(contest):
    app = contest[0]

    def run(_):
        with app.app_context():
            return len(content.prepare_issue()["created"])

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sorted(pool.map(run, range(3))) == [0, 0, 9]


def test_no_partial_issue_when_recording_is_broken(contest, monkeypatch):
    original = content.build_pack

    def generate(day, grade, vocab):
        if grade == 8:
            raise ValueError("损坏的音频")
        return original(day, grade, vocab)

    with contest[0].app_context():
        monkeypatch.setattr(content, "build_pack", generate)
        with pytest.raises(ValueError, match="音频"):
            content.prepare_issue()
        assert not any(rules.pack_record(DEC, grade) for grade in rules.GRADES)
        monkeypatch.setattr(content, "build_pack", original)
        assert len(content.prepare_issue()["created"]) == 9


def test_repeatable_rotation_varies_skill_and_hides_spelling(game_audio):
    vocab = content.bundled_vocab()
    for grade in rules.GRADES:
        coverage = Counter()
        previous = {}
        for day in rules.days(DEC, DEC + timedelta(days=29)):
            pack = content.build_pack(day, grade, vocab)
            assert pack == content.build_pack(day, grade, vocab)
            qs = pack["questions"]
            words = {q["word_id"]: q["kind"] for q in qs}
            assert all(previous.get(word) != skill for word, skill in words.items())
            assert previous.keys().isdisjoint(words)
            previous = words
            coverage.update(words.items())
            spelling = {q["answer"] for q in qs if q["kind"] == "spelling"}
            other = {o["label"] for q in qs if q["kind"] == "listening" for o in q["options"]}
            assert spelling.isdisjoint(other)
            for kind in ("meaning", "listening"):
                labels = [o["label"] for q in qs if q["kind"] == kind for o in q["options"]]
                assert len(labels) == len(set(labels))
            answer_slots = Counter(q["answer"] for q in qs if "options" in q)
            assert sorted(answer_slots.values()) == [1, 2, 2, 2]
        assert len(coverage) == 90
        assert all(value == rules.FORMAT[skill] for (_, skill), value in coverage.items())


def test_new_question_bank_plays_from_preflight_to_ranking(contest):
    app, now, jump, _, _ = contest
    p = Player(app)
    p.enroll(grade=1)
    for grade in rules.GRADES:
        day = DEC + timedelta(days=grade-1)
        jump(day)
        with app.app_context():
            content.prepare_issue()
            pack = rules.pack_record(day, grade)
        if grade < 9:
            p.call('/grade', dict(month='2026-12',grade=grade+1,confirm=True,accept_forfeit=False))
        home = p.call()
        assert home['grade'] == grade
        for media in p.call('/preflight')['audio']:
            with app.test_client().get(media['url']) as clip:
                assert clip.status_code == 200 and clip.data[:4] == b'RIFF'
        result = p.finish(p.start(),pack,now,score=10)
        assert result['result']['correct']==10
        board = p.call('/boards')
        assert board['issue']==home['issue'] and board['me']['rank']==1


def test_worker_retries_failure_and_wakes_at_shanghai_midnight(contest, monkeypatch):
    app, _, jump, _, _ = contest
    jump(DEC, 86400000 - 150000)
    calls = []
    real = content.prepare_issue

    def prepare():
        calls.append(rules.day_at(rules.now_ms()))
        if len(calls) == 1:
            raise OSError()
        return real()

    monkeypatch.setattr(content, "prepare_issue", prepare)
    monkeypatch.setattr(boards, "finalize", lambda _: pytest.fail("settlement disabled"))

    class Stop:
        waits = []

        def is_set(self):
            return len(self.waits) >= 4

        def wait(self, seconds):
            self.waits.append(seconds)
            jump(DEC, rules.now_ms() - rules.midnight(DEC) + int(seconds * 1000))

    daily_worker(app, Stop(), prepare=True, settle=False)
    assert Stop.waits == [60, 60, 30, 60]
    assert calls == [DEC, DEC, DEC + timedelta(days=1)]
