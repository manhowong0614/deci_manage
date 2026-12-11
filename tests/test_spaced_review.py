from datetime import date, timedelta
import json
from uuid import uuid4

from flask import g

from deci import spaced_cards as cards, store as s
from deci.accounts import record_word
from deci.learning_activity import day
from ext import db
from game_fixtures import BOOK
from test_animal_games import Player, app  # noqa: F401
from test_lottery import time_at
from test_profile_features import send
from vocab_fixture import BOOK as OFFICIAL_BOOK, textbook_fixture


def call(player, suffix="", body=None, *, status=200, key=None):
    response = player.client.open("/deci/v1/spaced-review" + suffix, method="GET" if body is None else "POST",
                                  json=body, headers={"Authorization": "Bearer " + player.token,
                                                      "Idempotency-Key": key or uuid4().hex})
    assert response.status_code == status, response.get_json()
    return response.get_json()


def test_wrong_train_to_review_retry_without_altering_map_or_wallet(app, monkeypatch):
    now = [time_at("2026-12-08T23:56:00")]
    monkeypatch.setattr(s, "now", lambda: now[0])
    p = Player(app)
    assert call(p)["due"] == 0 and call(p, "/sessions", {}, status=409)["code"] == "SPACED_EMPTY"
    r = p.start("W01", source="free")
    p.action(r, answer={"text": "recieve"})
    p.action(r, answer={"text": "receive"})
    assert call(p)["total"] == 0
    p.settle(r)
    assert call(p)["due"] == 1
    wallet, map_before = send(p, "/wallet"), p.call(f"books/{BOOK}/map")
    first = call(p, "/sessions", {})
    path = "/sessions/" + first["id"]
    assert first["card"]["en"] == "receive" and "zh" not in first["card"]
    assert call(p, "/sessions", {}) == first and call(p)["active"] == first
    assert call(Player(app, 2), path, status=404)["code"] == "NOT_FOUND"
    card = dict(card_id=first["card"]["id"])
    rating = dict(card, rating="forgot")
    assert call(p, path + "/answer", rating, status=409)["code"] == "SPACED_NOT_REVEALED"
    shown = call(p, path + "/reveal", card)
    assert shown["card"]["zh"] == "收到" and call(p, path)["phase"] == "revealed"
    done = call(p, path + "/answer", rating, key="remember-once")
    assert done["state"] == "completed" and done["forgotten"] == 1
    assert done["results"][0]["due_at"] == now[0] + 600
    assert call(p, path + "/answer", rating, key="remember-once") == done
    assert call(p, path + "/answer", rating, status=409)["code"] == "SPACED_CLOSED"
    assert call(p)["due"] == 0 and call(p)["agenda"][1]["count"] == 1
    now[0] += 599
    assert call(p)["due"] == 0
    now[0] += 1
    retry = call(p, "/sessions", {})
    assert retry["id"] != first["id"] and retry["card"]["id"] == card["card_id"]
    review = "/sessions/" + retry["id"]
    call(p, review + "/reveal", card)
    result = call(p, review + "/answer", dict(card, rating="remembered"))
    assert result["results"][0]["next_label"] == "2026-12-10 00:00"
    after = send(p, "/wallet")
    assert call(p)["reviewed_today"] == 1 and (after["balance"], after["entries"]) == (wallet["balance"], wallet["entries"])
    assert p.call(f"books/{BOOK}/map") == map_before


def test_correct_first_review_and_extending_to_long_interval(app, monkeypatch):
    at = time_at("2026-12-08T12:30:00")
    monkeypatch.setattr(s, "now", lambda: at)
    with app.app_context():
        g.owner = "learner:1"
        record_word(dict(sense_id="test-book", en="book", zh="书"), True)
        record_word(dict(sense_id="assisted", en="skip", zh="跳过"), True, independent=False)
        db.session.commit()
    p = Player(app)
    plan = call(p)
    assert plan["total"] == 1 and plan["agenda"][1]["count"] == 1
    with app.app_context():
        g.owner = "learner:1"
        stored = s.get(cards.CARD, cards.subject(dict(sense_id="test-book", en="book", zh="书"))["id"])
        assert stored["due_at"] == time_at("2026-12-09T00:00:00")
        assert s.get(cards.CARD, cards.subject(dict(sense_id="assisted", en="skip", zh="跳过"))["id"]) is None
        next_card = stored
        for interval in cards.INTERVALS[1:]:
            at = next_card["due_at"]
            next_card = cards.grade(next_card, "remembered", at)
            assert day(next_card["due_at"]) == (date.fromisoformat(day(at)) + timedelta(days=interval)).isoformat()
        assert next_card["step"] == 5 and cards.grade(next_card, "remembered", next_card["due_at"])["step"] == 5


def test_history_read_is_readonly_first_start_snapshots_only_eight_and_can_expire(app, monkeypatch):
    at = [time_at("2026-12-08T09:00:00")]
    monkeypatch.setattr(s, "now", lambda: at[0])
    with app.app_context():
        g.owner = "learner:1"
        for i in range(11):
            s.put("word", f"legacy-{i}", dict(sense_id=f"legacy-{i}", en=f"term-{i}", zh=f"义项-{i}",
                                             seen=1, wrong=False, seen_on="2026-12-01"))
        db.session.commit()
    p = Player(app)
    before = call(p)
    assert before["total"] == before["due"] == before["overdue"] == before["agenda"][0]["count"] == 11
    with app.app_context():
        g.owner = "learner:1"
        assert not s.records(cards.CARD) and not s.get(cards.BACKFILL, "v1")
    first = call(p, "/sessions", {})
    assert first["total"] == 8
    at[0] = first["expires_at"]
    assert call(p, "/sessions/" + first["id"])["state"] == "expired" and call(p)["active"] is None
    second = call(p, "/sessions", {})
    assert second["id"] != first["id"] and second["total"] == 8


def test_historic_review_does_not_undo_a_newer_personal_rating(app):
    when = time_at("2026-12-08T09:00:00")
    with app.app_context():
        g.owner = "learner:1"
        word = dict(sense_id="weak", en="weak", zh="弱的")
        card = cards.seed(word, False, when)
        reviewed = cards.grade(card, "remembered", when + 60)
        s.put(cards.CARD, card["id"], reviewed)
        cards.note_practice(word, False, when - 60)
        assert s.get(cards.CARD, card["id"]) == reviewed
        cards.note_practice(word, True, when + 120)
        assert s.get(cards.CARD, card["id"])["due_at"] == reviewed["due_at"]
        cards.note_practice(word, False, when + 180)
        assert s.get(cards.CARD, card["id"])["due_at"] == when + 180


def test_historical_textbook_uses_the_current_entry_and_audio_on_reveal(app, tmp_path, monkeypatch):
    when = time_at("2026-12-08T10:00:00")
    monkeypatch.setattr(s, "now", lambda: when)
    with app.app_context():
        textbook_fixture()
        g.owner = "learner:1"
        s.put("free_unit_progress", [OFFICIAL_BOOK, "u1"], dict(book_id=OFFICIAL_BOOK, unit_id="u1",
              history={"fixture-entry-1": {"M": dict(level="R0", last_at=when - 50)}}))
        db.session.commit()
    clip = "f" * 24 + ".mp3"
    app.config["DECI_TEXTBOOK_PRONUNCIATION_DIR"] = str(tmp_path)
    (tmp_path / "index.json").write_text(json.dumps(dict(format="deci-textbook-pronunciation-v1", entries={
        "fixture-entry-1": dict(headword="colour", gloss_zh="颜色", clip=clip, audio_ipa="test IPA", audio_source="synthetic",
                                audio_locale="en-GB", pronunciations=[])
    })), encoding="utf-8")
    p = Player(app)
    row = call(p, "/sessions", {})
    assert row["card"]["en"] == "colour" and "audio_url" not in row["card"]
    shown = call(p, "/sessions/" + row["id"] + "/reveal", dict(card_id=row["card"]["id"]))
    assert shown["card"]["zh"] == "颜色" and shown["card"]["audio_url"] == "/deci/textbook-audio/" + clip
