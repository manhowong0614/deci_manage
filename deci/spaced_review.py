"""Authenticated spaced recall rounds. Reveal, rate and resume are separate operations."""

from collections import Counter
from datetime import date, datetime, timedelta

from . import spaced_cards as cards, store as s
from .api import endpoint
from .learning_activity import ZONE, day
from .textbook_pronunciation import index as pronunciation_index, public_pronunciation

ROUND = "spaced_session"
POINTER = "spaced_pointer"
LIMIT = 8
SESSION_SECONDS = 86400


def active_state(round_, at):
    return round_["state"] == "active" and at < round_["expires_at"]


def current(at):
    identifier = s.get(POINTER, "active")
    round_ = s.get(ROUND, identifier) if identifier else None
    return round_ if round_ and active_state(round_, at) else None


def owned(identifier):
    round_ = s.get(ROUND, identifier)
    s.check(round_, "NOT_FOUND", 404)
    return round_


def view(round_, at):
    completed = len(round_["results"])
    size = len(round_["cards"])
    state = "expired" if round_["state"] == "active" and not active_state(round_, at) else round_["state"]
    result = dict(id=round_["id"], state=state, total=size, answered=completed, expires_at=round_["expires_at"],
                  remembered=sum(x["rating"] == "remembered" for x in round_["results"]),
                  forgotten=sum(x["rating"] == "forgot" for x in round_["results"]),
                  results=round_["results"] if state == "completed" else [], phase=None, card=None)
    if state != "active":
        return result
    snapshot = round_["cards"][completed]
    revealed = round_["revealed"]
    card = {"id": snapshot["id"], "en": snapshot["en"]}
    if revealed:
        card["zh"] = snapshot["zh"]
        if snapshot["entry_id"]:
            reading = public_pronunciation(snapshot["entry_id"], snapshot["en"], snapshot["zh"], pronunciation_index())
            card.update({k: reading[k] for k in ("phonetic", "audio_url", "audio_locale") if reading.get(k)})
    return dict(result, phase="revealed" if revealed else "recall", card=card)


def summary(items, at):
    today = day(at)
    due = Counter()
    reviewed = due_now = overdue = long_term = 0
    future = []
    for item in items:
        when = item["due_at"]
        due_day = day(when)
        due[max(today, due_day)] += 1
        if when <= at:
            due_now += 1
        else:
            future.append(when)
        overdue += due_day < today
        reviewed += bool(item["reviewed_at"] and day(item["reviewed_at"]) == today)
        long_term += item["step"] == len(cards.INTERVALS) - 1
    start = date.fromisoformat(today)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(7)]
    agenda = [dict(date=stamp, count=due[stamp]) for stamp in dates]
    next_at = min(future, default=None)
    return dict(day=today, server_time=at, total=len(items), due=due_now, overdue=overdue, reviewed_today=reviewed,
                long_term=long_term, next_at=next_at, next_label=label(next_at) if next_at is not None else None,
                agenda=agenda, intervals=list(cards.INTERVALS), retry_minutes=cards.RETRY_SECONDS // 60, session_limit=LIMIT)


def label(at):
    return datetime.fromtimestamp(at, ZONE).strftime("%Y-%m-%d %H:%M")


@endpoint("GET", "/spaced-review")
def spaced_overview():
    now = s.now()
    active = current(now)
    return dict(summary(cards.collection(), now), active=view(active, now) if active else None)


@endpoint("POST", "/spaced-review/sessions")
def spaced_start(body):
    now = s.now()
    if active := current(now):
        return view(active, now)
    due = sorted((item for item in cards.collection(persist_history=True) if item["due_at"] <= now),
                 key=lambda item: (item["due_at"], -item["lapses"], item["id"]))[:LIMIT]
    s.check(due, "SPACED_EMPTY", 409)
    round_ = dict(id=s.uid(), state="active", expires_at=now + SESSION_SECONDS, revealed=False, results=[],
                  cards=[{key: w[key] for key in ("id", "en", "zh", "entry_id")} for w in due])
    s.put(ROUND, round_["id"], round_)
    s.put(POINTER, "active", round_["id"])
    return view(round_, now)


@endpoint("GET", "/spaced-review/sessions/{id}")
def spaced_session(id):
    return view(owned(id), s.now())


def active_card(round_, identifier, at):
    s.check(active_state(round_, at), "SPACED_CLOSED", 409)
    snapshot = round_["cards"][len(round_["results"])]
    s.check(snapshot["id"] == identifier, "SPACED_CARD_CHANGED", 409)
    return snapshot


@endpoint("POST", "/spaced-review/sessions/{id}/reveal")
def spaced_reveal(body, id):
    now, round_ = s.now(), owned(id)
    active_card(round_, body["card_id"], now)
    if not round_["revealed"]:
        round_["revealed"] = True
        s.put(ROUND, id, round_)
    return view(round_, now)


@endpoint("POST", "/spaced-review/sessions/{id}/answer")
def spaced_answer(body, id):
    now, round_ = s.now(), owned(id)
    snapshot = active_card(round_, body["card_id"], now)
    s.check(round_["revealed"], "SPACED_NOT_REVEALED", 409)
    stored = s.get(cards.CARD, snapshot["id"])
    s.check(stored, "SPACED_CARD_CHANGED", 409)
    updated = cards.grade(stored, body["rating"], now)
    s.put(cards.CARD, updated["id"], updated)
    feedback = dict(id=updated["id"], en=snapshot["en"], rating=body["rating"], due_at=updated["due_at"],
                    next_label=label(updated["due_at"]))
    round_["results"].append(feedback)
    round_["revealed"] = False
    if len(round_["results"]) == len(round_["cards"]):
        round_["state"] = "completed"
    s.put(ROUND, id, round_)
    return dict(view(round_, now), feedback=feedback)
