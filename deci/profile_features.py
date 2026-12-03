"""Authenticated dashboard, editable profile, support inbox and sign-out."""

from datetime import date, timedelta
import json
import unicodedata

import click
from flask import g, request, session
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .accounts import day, me
from .exchange import wearing
from .api import endpoint
from .identity import Learner


SUPPORT_OWNER = "support:deci"
SUPPORT_KINDS = ("feedback", "partner", "author", "close_account")


@endpoint("PUT", "/me/profile")
def edit_profile(body):
    s.check(bool(body))
    if "nickname" in body:
        name = body["nickname"].strip()
        s.check(name and not any(unicodedata.category(c).startswith("C") for c in name), "INVALID_NICKNAME")
        db.session.get(Learner, int(g.owner.split(":")[1])).nickname = name
    if "avatar" in body:
        profile = s.profile()
        profile["avatar"] = body["avatar"]
        s.save_profile(profile)
    account = me()
    return {key: account[key] for key in ("nickname", "avatar")}


@endpoint("GET", "/me/overview")
def overview():
    current = day()
    dates = {x["day"] for x in s.records("attendance")}
    streak_day = date.fromisoformat(current)
    if current not in dates:
        streak_day -= timedelta(days=1)
    consecutive = 0
    while streak_day.isoformat() in dates:
        consecutive += 1
        streak_day -= timedelta(days=1)

    covered, mastered, today_words = set(), set(), set()
    rows = s.records("word")
    for row in rows:
        key = row["sense_id"]
        if row.get("seen"):
            covered.add(key)
        if row.get("dictionary_mastered"):
            mastered.add(key)
        if row.get("seen_on") == current:
            today_words.add(key)
    units = s.records("unit_progress")
    for unit in units:
        for key, abilities in unit["history"].items():
            if any(state.get("last_at") for state in abilities.values()):
                covered.add(key)
            if any(state.get("last_at") and day(state["last_at"]) == current for state in abilities.values()):
                today_words.add(key)
    # The textbook service owns the definition of mastery.
    textbook_mastered = sum((unit.get("metrics") or {}).get("mastered", 0) for unit in units)
    badges = [item for item in s.records("story") if item.get("solved")]
    awards = len(s.records("station_award")) + len(badges)
    equipped = wearing("badge")
    return dict(
        learned=len(covered),
        mastered=len(mastered) + textbook_mastered,
        today=len(today_words),
        streak=consecutive,
        achievements=awards,
        collection_badge=equipped and {k: equipped[k] for k in ("id", "title", "icon")},
        saved=sum(bool(r.get("saved")) for r in rows),
        wrong=sum(bool(r.get("wrong")) for r in rows),
    )


@endpoint("POST", "/me/session/revoke")
def revoke_session(body):
    grant = getattr(g, "mini_session", None)
    if grant:
        s.put("mini_session", grant["device"], dict(nonce=None, at=s.now()))
    elif session.get("learner_id"):
        session.pop("learner_id", None)
    return {"signed_out": True}


@endpoint("POST", "/me/support")
def support(body):
    kind = body["kind"]
    message = body.get("message", "").strip()
    contact = body.get("contact", "").strip()
    if kind == "close_account":
        s.check(body.get("confirmation") is True, "CONFIRM_REQUIRED")
        previous = s.get("support_pending", kind)
        if previous:
            return previous
    else:
        s.check(len(message) >= 4, "SUPPORT_MESSAGE_REQUIRED")
        if kind == "partner":
            s.check(contact, "SUPPORT_CONTACT_REQUIRED")
        previous = s.get("support_throttle", "latest", 0)
        s.check(s.now() >= previous + 12, "SUPPORT_SLOW_DOWN", 429)
    receipt = dict(id=s.uid(), kind=kind, status="received", at=s.now())
    s.put(
        "support_inbox",
        receipt["id"],
        dict(receipt, owner=g.owner, message=message, contact=contact),
        owner=SUPPORT_OWNER,
    )
    s.put("support_latest", kind, receipt["id"])
    if kind == "close_account":
        s.put("support_pending", kind, receipt)
    else:
        s.put("support_throttle", "latest", s.now())
    return receipt


@endpoint("GET", "/me/support")
def support_status():
    kind = request.args.get("kind")
    s.check(kind in SUPPORT_KINDS, "INVALID_ACTION", 422)
    latest = s.get("support_latest", kind)
    if not latest and kind == "close_account":
        latest = s.get("support_pending", kind, {}).get("id")
    item = s.get("support_inbox", latest, owner=SUPPORT_OWNER) if latest else None
    if item is None or item["owner"] != g.owner:
        return {"receipt": None}
    return {"receipt": {k: item[k] for k in ("id", "kind", "status", "at", "handled_at") if k in item}}


@click.command("deci-support-inbox")
@click.option("--kind", type=click.Choice(["feedback", "partner", "author", "close_account"]))
@with_appcontext
def support_inbox(kind):
    """Read received requests on an authorized operations host."""
    requests = s.records("support_inbox", owner=SUPPORT_OWNER)
    for item in sorted(requests, key=lambda x: x["at"], reverse=True):
        if not kind or item["kind"] == kind:
            click.echo(json.dumps(item, ensure_ascii=False))
