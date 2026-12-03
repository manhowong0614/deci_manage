"""Profile behavior with isolated storage. No outgoing WeChat calls."""

from datetime import datetime
from uuid import uuid4

from cryptography.fernet import Fernet
from flask import g

from deci import api as auth, store as s
from deci import learning_reminders as reminders
from deci.challenge_progress import ZONE
from ext import db
from test_animal_games import Player, app  # noqa: F401
from test_station import setup_learned


def send(player, path, body=None, method=None, status=200):
    rv = player.client.open(
        "/deci/v1" + path,
        method=method or ("GET" if body is None else "POST"),
        json=body,
        headers={"Authorization": "Bearer " + player.token, "Idempotency-Key": uuid4().hex},
    )
    assert rv.status_code == status, rv.get_json()
    return rv.get_json()


def login(app, monkeypatch):
    monkeypatch.setattr(auth, "exchange", lambda code: s.digest(["mini", "person"]))
    client = app.test_client()
    payload = {"code": "wechat-code", "device_id": "testdeviceidentifierabcdef123"}
    wrong = client.post("/deci/v1/sessions", json={**payload, "agreement": "old"})
    assert wrong.status_code == 422
    p = Player(app)
    p.token = client.post("/deci/v1/sessions", json={**payload, "agreement": auth.AGREEMENT}).get_json()["access_token"]
    return p, payload


def test_consent_profile_preferences_and_logout(app, monkeypatch):
    p, payload = login(app, monkeypatch)
    me = send(p, "/me")
    assert me["nickname"] == "得词学习者" and me["preferences"]["daily_goal"] == 10
    result = send(p, "/me/profile", {"nickname": "学词小鹿", "avatar": "owl"}, "PUT")
    assert result == {"nickname": "学词小鹿", "avatar": "owl"}
    assert send(p, "/me/profile", {"nickname": "\t\n"}, "PUT", 422)["code"] == "INVALID_NICKNAME"
    send(p, "/me/preferences", {"daily_goal": 20, "game_sound": False, "voice_style": "calm"}, "PUT")
    assert send(p, "/me")["preferences"]["game_sound"] is False
    assert send(p, "/me")["preferences"]["daily_goal"] == 20
    assert send(p, "/me/overview")["today"] == 0
    assert send(p, "/me/session/revoke", {}) == {"signed_out": True}
    send(p, "/me", status=401)
    p.token = p.client.post("/deci/v1/sessions", json={**payload, "agreement": auth.AGREEMENT}).get_json()[
        "access_token"
    ]
    assert send(p, "/me")["nickname"] == "学词小鹿"
    assert send(p, "/me")["preferences"]["daily_goal"] == 20


def test_feedback_and_closure_are_real_requests_not_immediate_deletion(app, monkeypatch):
    p = Player(app)
    bad = send(p, "/me/support", dict(kind="partner", message="合作试点介绍"), status=422)
    assert bad["code"] == "SUPPORT_CONTACT_REQUIRED"
    ticket = send(p, "/me/support", dict(kind="feedback", message="建议加入更多的词形练习"))
    send(p, "/me/support", dict(kind="close_account"), status=422)
    close = send(p, "/me/support", dict(kind="close_account", confirmation=True))
    assert close == send(p, "/me/support", dict(kind="close_account", confirmation=True))
    assert send(p, "/me")["nickname"] == "first"
    with app.app_context():
        assert s.get("support_inbox", ticket["id"], owner="support:deci")["message"].startswith("建议")
        assert s.get("support_inbox", close["id"], owner="support:deci")["status"] == "received"


def test_invite_only_duel_same_deck_first_answer_and_no_textbook_award(app, monkeypatch):
    host, guest, third = Player(app), Player(app, 2), Player(app)
    with app.app_context():
        from deci.identity import new_learner

        third_id = new_learner("第三人").id
        db.session.commit()
    third = Player(app, third_id)
    setup_learned(app, tasks=True)
    assert send(host, "/friends/duels") == {"duel": None}
    a = send(host, "/friends/duels", {})
    root = "/friends/duels/" + a["id"]
    assert send(guest, root, status=404)["code"] == "NOT_FOUND"
    b = send(guest, root + "/join", {})
    assert a["current"] == b["current"] and "key" not in a["current"]
    assert send(third, root + "/join", {}, status=409)["code"] == "DUEL_FULL"
    for player, state in ((host, a), (guest, b)):
        for _ in range(5):
            q = state["current"]
            result = send(player, root + "/answers", {"question_id": q["id"], "choice_id": q["choices"][0]["id"]})
            assert (
                send(player, root + "/answers", {"question_id": q["id"], "choice_id": q["choices"][1]["id"]}) == result
            )
            state = result
    finished = send(host, root)
    assert finished["finished"] and finished["score"] == finished["friend_score"]
    assert send(guest, "/friends/duels")["duel"]["finished"]
    assert send(host, "/me")["balance"] == send(guest, "/me")["balance"] == 0


def test_wechat_reminder_only_after_checkin_and_stores_encrypted_recipient(app, monkeypatch):
    p, payload = login(app, monkeypatch)
    assert not send(p, "/me/reminder")["available"]
    app.config.update(
        DECI_REMINDER_TEMPLATE="fixture-template",
        DECI_REMINDER_DATA='{"thing1":"回得词学单词"}',
        DECI_CONFIG_KEY=Fernet.generate_key(),
    )
    now = int(datetime(2026, 12, 3, 18, tzinfo=ZONE).timestamp())
    monkeypatch.setattr(s, "now", lambda: now)
    b = dict(code=payload["code"], day="2026-12-03")
    assert send(p, "/me/reminder", b, status=409)["code"] == "REMINDER_CHECKIN"
    monkeypatch.setattr(reminders, "wechat_openid", lambda code: ("mini", "person"))
    with app.app_context():
        identity = db.session.get(s.DeciIdentity, s.digest(["mini", "person"]))
        g.owner = f"learner:{identity.learner_id}"
        s.put("attendance", "2026-12-03", dict(day="2026-12-03"))
        db.session.commit()
    receipt = send(p, "/me/reminder", b)
    assert receipt["day"] == "2026-12-04" and send(p, "/me/reminder", b) == receipt
    with app.app_context():
        saved = s.get("reminder_queue", receipt["id"], owner=reminders.QUEUE)
        assert "person" not in saved["recipient"]
    monkeypatch.setattr(s, "now", lambda: now + 86400)
    delivered = []
    monkeypatch.setattr(reminders, "credentials", lambda: ("sample", "sample"))

    def platform(url, data=None):
        if data:
            delivered.append(data)
            return {}
        return {"access_token": "testing"}

    monkeypatch.setattr(reminders, "platform_json", platform)
    runner = app.test_cli_runner()
    assert runner.invoke(args=["deci-send-study-reminders"]).exit_code == 0
    assert runner.invoke(args=["deci-send-study-reminders"]).exit_code == 0
    assert [item["touser"] for item in delivered] == ["person"]
    with app.app_context():
        saved = s.get("reminder_queue", receipt["id"], owner=reminders.QUEUE)
        assert saved["status"] == "sent" and "recipient" not in saved
