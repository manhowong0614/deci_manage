"""Authenticated Jinja pages and real administration transactions."""

from datetime import date, timedelta
from io import BytesIO
import json
import re

import pytest
from flask import g
from werkzeug.security import generate_password_hash

from deci import store as s
from deci.accounts import day
from deci.admin import SESSION, TTL
from deci.challenge_release import CATALOG
from deci.daily_rules import pack_record
from deci.identity import Learner, Operator
from deci.station import CATALOG as TASKS
from ext import db
from game_fixtures import BOOK, UNIT
from test_animal_games import Player, app  # noqa: F401
from test_daily import sample
from test_lottery import draw
from test_profile_features import send

ROOT = "/deci/admin"
EMAIL = "web-admin@example.invalid"
PASS = "verified admin password"
CSRF = re.compile(r'name="csrf" value="([A-Za-z0-9_-]+)"')


def token(response):
    return CSRF.search(response.get_data(as_text=True)).group(1)


@pytest.fixture
def browser(app):
    with app.app_context():
        db.session.add(Operator(email=EMAIL, password_hash=generate_password_hash(PASS)))
        db.session.commit()
    return app.test_client()


def login(browser, password=PASS):
    assert browser.get(ROOT + "/login").status_code == 200
    return browser.post(
        ROOT + "/login", data=dict(email=EMAIL, password=password, csrf=token(browser.get(ROOT + "/login")))
    )


def post(browser, url, **data):
    csrf = token(browser.get(ROOT))
    return browser.post(ROOT + url, data=dict(data, csrf=csrf))


def test_member_code_bound_to_one_learner_single_use_and_extension(browser, app, monkeypatch):
    assert login(browser).status_code == 303
    url = '/learners/1/member-code'
    player = Player(app)
    assert send(player, '/me')['learner_id'] == 1
    assert browser.post(ROOT+url, data={'days':30,'channel':'teacher'}).status_code == 403
    assert post(browser, url, days=60, channel='teacher').status_code == 422

    def issue():
        response = post(browser, url, days=30, channel='teacher')
        assert response.status_code == 200 and response.cache_control.no_store
        return re.search(r'<code>([A-Z2-9]{12})</code>',response.get_data(as_text=True))[1]

    old, code = issue(), issue()
    redeem = '/me/member-code'
    send(player, redeem, dict(code=old), status=422)
    send(Player(app, 2), redeem, dict(code=code), status=422)
    trial = send(player, '/me/trial', {})
    result = send(player, redeem, dict(code=code.lower()))
    assert result['member_until'] == trial['member_until'] + 30*86400
    send(player, redeem, dict(code=code), status=422)
    assert send(player, '/me')['member_until'] == result['member_until']
    assert '已于' in browser.get(ROOT + '/learners/1').get_data(as_text=True)
    with app.app_context():
        assert code not in str(s.records('admin_audit',owner='admin:audit'))
        assert code not in str(s.get('member_invite','current',owner='learner:1'))
    expired = issue()
    now = s.now()
    monkeypatch.setattr(s, 'now', lambda: now+7*86400)
    send(player, redeem, dict(code=expired), status=422)


def test_admin_can_open_and_renew_membership(browser, app):
    assert login(browser).status_code == 303
    valid_through = date.fromisoformat(day()) + timedelta(days=15)
    route = '/learners/1/membership'
    before = browser.get(ROOT + '/learners/1').get_data(as_text=True)
    assert '有效至（含当天，北京时间）' in before
    assert browser.post(ROOT + route, data={'valid_through': valid_through.isoformat()}).status_code == 403
    assert post(browser, route, valid_through=valid_through.isoformat()).status_code == 303
    profile = send(Player(app), '/me')
    assert date.fromisoformat(day(profile['member_until'] - 1)) == valid_through
    assert post(browser, route, valid_through=valid_through.isoformat()).status_code == 303
    assert send(Player(app), '/me')['member_until'] == profile['member_until']
    assert post(browser, route, valid_through=day()).status_code == 422
    assert not send(Player(app, 2), '/shop/goods')['plus']


def test_requires_operator_session_and_csrf_then_renders_every_workspace(app, browser):
    pages = [
        "",
        "/learners",
        "/content",
        "/daily",
        "/station",
        "/lottery",
        "/support",
        "/reviews",
        "/settings",
        "/audit",
    ]
    for path in pages:
        result = browser.get(ROOT + path)
        assert result.status_code == 302 and result.location == ROOT + "/login"
    with browser.session_transaction() as cookie:
        cookie["learner_id"] = 1
    assert browser.get(ROOT).status_code == 302
    assert browser.post(ROOT + "/login", data=dict(email=EMAIL, password=PASS)).status_code == 403
    assert login(browser, "wrong").status_code == 401
    signed = login(browser)
    assert signed.status_code == 303 and signed.location == ROOT
    for path in [*pages, "/learners/1", f"/content/books/{BOOK}", f"/content/books/{BOOK}/{UNIT}"]:
        response = browser.get(ROOT + path)
        assert response.status_code == 200, (path, response.get_data(as_text=True))
        assert "DECI 得词" in response.get_data(as_text=True)
        assert response.headers["Cache-Control"] == "no-store"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert browser.post(ROOT + "/station/task", data={"task": next(iter(TASKS)), "state": "paused"}).status_code == 403
    assert browser.get(ROOT + "/logout").status_code == 405
    assert post(browser, "/logout").status_code == 303
    assert browser.get(ROOT).status_code == 302
    with browser.session_transaction() as cookie:
        assert SESSION not in cookie and cookie["learner_id"] == 1


def test_new_session_revokes_old_and_expires(app, browser, monkeypatch):
    clock = [s.now()]
    monkeypatch.setattr(s, "now", lambda: clock[0])
    assert login(browser).status_code == 303
    other = app.test_client()
    assert login(other).status_code == 303
    assert browser.get(ROOT).status_code == 302
    assert other.get(ROOT).status_code == 200
    clock[0] += TTL
    assert other.get(ROOT).status_code == 302


def test_login_attempt_limit(app, browser, monkeypatch):
    clock = [s.now()]
    monkeypatch.setattr(s, "now", lambda: clock[0])
    for _ in range(8):
        assert login(browser, "wrong").status_code == 401
    assert login(browser).status_code == 429
    clock[0] += 601
    assert login(browser).status_code == 303


def test_publish_content_form_and_daily_from_browser(app, browser):
    assert login(browser).status_code == 303
    with app.app_context():
        raw = json.loads(app.config["TEST_MANIFEST"].read_text(encoding="utf-8"))
        raw["version"] = "admin-release-2"
    report = post(browser, "/content/import/unit_publish", manifest=(BytesIO(json.dumps(raw).encode()), "bank.json"))
    assert report.status_code == 303
    assert post(browser, "/content/import/unit_publish", document="{}").status_code == 422
    assert (
        post(
            browser,
            "/content/import/map_publish",
            document=json.dumps(
                dict(book_id=BOOK, chapters=[dict(id="new", title="新章节", theme="forest", units=[UNIT])])
            ),
        ).status_code
        == 303
    )
    first = raw["words"][0]["forms"][0]["id"]
    assert post(browser, "/content/forms", book=BOOK, unit=UNIT, form=first, state="disabled").status_code == 303
    with app.app_context():
        assert s.get("game_unit_index", BOOK, owner=CATALOG)[UNIT]["version"] == "admin-release-2"
        assert s.get("game_disabled", [BOOK, UNIT], owner=CATALOG) == [first]
        assert s.get("map_chapters", BOOK, owner=CATALOG)["chapters"][0]["title"] == "新章节"

    future = date.fromisoformat(day()) + timedelta(days=2)
    assert post(browser, "/daily/publish", document=json.dumps(sample(future))).status_code == 303
    assert post(browser, "/daily/cancel", day=future.isoformat(), grade="6", reason="素材维护").status_code == 422
    assert (
        post(
            browser, "/daily/cancel", day=future.isoformat(), grade="6", reason="素材维护", confirmed="yes"
        ).status_code
        == 303
    )
    with app.app_context():
        assert pack_record(future, 6)["state"] == "cancelled"
    logs = browser.get(ROOT + "/audit").get_data(as_text=True)
    assert all(label in logs for label in ("发布单元题库", "更新地图章节", "更新题面状态", "取消每日赛场次"))


def test_support_escapes_input_draw_summary_and_station_controls(app, browser):
    assert login(browser).status_code == 303
    player = Player(app)
    ticket = send(
        player, "/me/support", dict(kind="feedback", message="<script>alert(1)</script>", contact="test-contact")
    )
    case = ROOT + "/support/" + ticket["id"]
    body = browser.get(case).get_data(as_text=True)
    assert "test-contact" in body and "&lt;script&gt;" in body and "<script>alert(1)</script>" not in body
    assert post(browser, "/support/" + ticket["id"], expected="received", state="processing").status_code == 303
    assert post(browser, "/support/" + ticket["id"], expected="received", state="resolved").status_code == 409
    assert "处理中" in browser.get(case).get_data(as_text=True)
    assert post(browser, "/support/" + ticket["id"], expected="processing", state="resolved").status_code == 303
    visible = send(player, "/me/support?kind=feedback")["receipt"]
    assert visible["id"] == ticket["id"] and visible["status"] == "resolved"
    assert "handled_at" in visible and "contact" not in visible and "message" not in visible
    assert send(Player(app, uid=2), "/me/support?kind=feedback") == {"receipt": None}
    request = send(player, "/me/support", dict(kind="close_account", confirmation=True))
    assert post(browser, "/support/" + request["id"], expected="received", state="resolved").status_code == 303
    assert send(player, "/me/support", dict(kind="close_account", confirmation=True))["status"] == "resolved"
    assert send(player, "/me/support?kind=close_account")["receipt"]["status"] == "resolved"
    with app.app_context():
        assert db.session.get(Learner, 1)
    task = next(iter(TASKS))
    for label, state in (("已暂停", "paused"), ("可用", "enabled")):
        assert post(browser, "/station/task", task=task, state=state).status_code == 303
        assert label in browser.get(ROOT + "/station").get_data(as_text=True)
    receipt = draw(player, day())["receipt"]
    listing = browser.get(ROOT + "/lottery").get_data(as_text=True)
    assert receipt["id"] in listing and str(receipt["coins"]) in listing


def test_review_updates_the_original_learning_round(app, browser):
    assert login(browser).status_code == 303
    p = Player(app)
    r = p.start("R02")
    response = p.action(r, answer={"text": "把比赛往后挪"})
    assert response["feedback"]["verdict"] == "pending_review"
    r = response["round"]
    form = response["feedback"]["form_id"]
    listing = browser.get(ROOT + "/reviews").get_data(as_text=True)
    assert form in listing
    detail = browser.get(ROOT + "/reviews/1", query_string={"round": r["id"], "form": form})
    assert detail.status_code == 200
    assert post(browser, "/reviews/1", round=r["id"], form=form, verdict="correct").status_code == 303
    assert p.call("rounds/" + r["id"])["score"]["correct"] == 1
    with app.app_context():
        g.owner = "learner:1"
        assert not s.records("animal_review")
