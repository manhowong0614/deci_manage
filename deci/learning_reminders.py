"""One-time WeChat study reminders after a confirmed check-in."""

from datetime import date, datetime, timedelta
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import click
from flask import current_app, g
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .accounts import day
from .api import endpoint, wechat_openid
from .challenge_progress import ZONE
from .mini_program import cipher, credentials

QUEUE = "reminder:queue"


def settings():
    template = current_app.config.get("DECI_REMINDER_TEMPLATE", "")
    try:
        payload = json.loads(current_app.config.get("DECI_REMINDER_DATA", "") or "{}")
    except (TypeError, ValueError):
        return "", {}
    ready = bool(
        template
        and isinstance(payload, dict)
        and payload
        and all(isinstance(key, str) and isinstance(value, str) for key, value in payload.items())
    )
    return (template, payload) if ready else ("", {})


def tomorrow():
    return (date.fromisoformat(day()) + timedelta(days=1)).isoformat()


@endpoint("GET", "/me/reminder")
def reminder():
    template, _ = settings()
    upcoming = s.get("reminder_user", tomorrow())
    return dict(
        available=bool(template),
        template_id=template or None,
        checkin=bool(s.get("attendance", day())),
        scheduled=upcoming is not None,
        day=day(),
        send_day=tomorrow(),
    )


@endpoint("POST", "/me/reminder")
def subscribe(body):
    template, _ = settings()
    s.check(template, "REMINDER_UNCONFIGURED", 503)
    s.check(body["day"] == day(), "DAY_CHANGED", 409)
    s.check(s.get("attendance", day()), "REMINDER_CHECKIN", 409)
    send_day = tomorrow()
    existing = s.get("reminder_user", send_day)
    if existing:
        return existing

    appid, openid = wechat_openid(body["code"])
    identity = db.session.get(s.DeciIdentity, s.digest([appid, openid]))
    s.check(identity is not None and g.owner == f"learner:{identity.learner_id}", "SESSION_EXPIRED", 401)
    encrypted = cipher().encrypt(openid.encode()).decode()
    queued = dict(id=s.uid(), day=send_day, status="scheduled")
    s.put("reminder_queue", queued["id"], dict(queued, recipient=encrypted, template=template), owner=QUEUE)
    return s.put("reminder_user", send_day, queued)


def platform_json(url, data=None):
    raw = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
    req = Request(url, data=raw, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=8) as response:
        answer = json.load(response)
    if answer.get("errcode"):
        raise ValueError("WeChat rejected the request")
    return answer


@click.command("deci-send-study-reminders")
@with_appcontext
def send_reminders():
    """Send due one-time subscriptions. Schedule on the application host."""
    template, payload = settings()
    if not template:
        raise click.ClickException("尚未配置消息模板和字段。")
    if datetime.fromtimestamp(s.now(), ZONE).hour < 18:
        return
    s.lock(QUEUE)
    queue = s.records("reminder_queue", owner=QUEUE)
    due = []
    for item in queue:
        if item["day"] < day() and item["status"] == "scheduled":
            item.pop("recipient", None)
            item["status"] = "expired"
            s.put("reminder_queue", item["id"], item, owner=QUEUE)
        elif item["day"] == day() and item["status"] == "scheduled" and item["template"] == template:
            due.append(item)
    if not due:
        db.session.commit()
        click.echo("无待发送的提醒。")
        return
    try:
        appid, secret = credentials()
        request = urlencode(dict(grant_type="client_credential", appid=appid, secret=secret))
        token = platform_json("https://api.weixin.qq.com/cgi-bin/token?" + request)["access_token"]
    except Exception:
        db.session.rollback()
        raise click.ClickException("获取微信凭据失败，提醒未发送。") from None

    # Commit each claim before sending. An uncertain delivery is not attempted twice.
    for item in due:
        fresh = s.get("reminder_queue", item["id"], owner=QUEUE)
        if fresh and fresh["status"] == "scheduled":
            encrypted = fresh.pop("recipient")
            fresh["status"] = "attempted"
            s.put("reminder_queue", item["id"], fresh, owner=QUEUE)
            db.session.commit()
            try:
                openid = cipher().decrypt(encrypted.encode()).decode()
                platform_json(
                    "https://api.weixin.qq.com/cgi-bin/message/subscribe/send?" + urlencode(dict(access_token=token)),
                    dict(
                        touser=openid,
                        template_id=template,
                        page="pages/home/home",
                        data={key: dict(value=value) for key, value in payload.items()},
                    ),
                )
                fresh["status"] = "sent"
            except Exception:
                fresh["status"] = "delivery_unknown"
            s.lock(QUEUE)
            s.put("reminder_queue", item["id"], fresh, owner=QUEUE)
            db.session.commit()
        s.lock(QUEUE)
    db.session.commit()
    click.echo("本次提醒处理完成。")
