"""Invite-only asynchronous word duels. Practice scores never affect learning records."""

import re

from flask import g

from . import store as s
from .api import endpoint
from .challenge_progress import edition, map_rows
from .challenge_textbooks import gloss_parts
from .station_review import textbook_book

OWNER = "friend:duels"
TTL = 3 * 86400
QUESTION_COUNT = 5


def pack():
    book = textbook_book()
    s.check(book, "DUEL_NO_MATERIAL", 409)
    rows = map_rows(book, optional=True)
    unit = s.profile().get("units", {}).get(book)
    first = sorted((r for r in rows if r["unlocked"]), key=lambda row: row["unit_id"] != unit)
    for node in first:
        content = edition(book, node["unit_id"])
        reviewed = []
        if not content:
            continue
        for word in content["words"]:
            forms = [f for f in word["forms"] if f["game"] == "R01" and f.get("available", True)]
            meanings = set(gloss_parts(word["gloss_zh"]))
            if not forms or not meanings:
                continue
            form = forms[0]
            labels = {c["id"]: c["label"] for c in form["face"]["cards"]}
            correct = labels.get(form["answer"]["pair"][1])
            if correct:
                reviewed.append((word["headword"], correct, meanings | set(gloss_parts(correct))))
        questions, names = [], set()
        salt = s.uid()
        reviewed.sort(key=lambda item: s.digest([salt, item[0], item[1]]))
        for word, correct, equivalents in reviewed:
            if word.casefold() in names:
                continue
            options = [correct]
            for head, wrong, meanings in reviewed:
                if head.casefold() != word.casefold() and not equivalents & meanings and wrong not in options:
                    options.append(wrong)
                if len(options) == 3:
                    break
            if len(options) != 3:
                continue
            choices = sorted([dict(id=s.uid()[:16], label=label) for label in options], key=lambda c: c["id"])
            key = next(choice["id"] for choice in choices if choice["label"] == correct)
            questions.append(dict(id=s.uid()[:22], prompt=word, choices=choices, key=key))
            names.add(word.casefold())
            if len(questions) == QUESTION_COUNT:
                return questions
    raise s.Failure("DUEL_NO_MATERIAL", 409)


def load(id):
    s.check(re.fullmatch(r"[0-9a-f]{32}", id), "NOT_FOUND", 404)
    data = s.get("duel", id, owner=OWNER)
    s.check(data, "NOT_FOUND", 404)
    return data


def public(data):
    seats = data["players"]
    mine = seats.get(g.owner)
    s.check(mine is not None, "NOT_FOUND", 404)
    friend = next((p for owner, p in seats.items() if owner != g.owner), None)
    total = len(data["questions"])
    done = len(mine) == total
    finished = done and friend is not None and len(friend) == total
    expired = s.now() >= data["expires_at"]
    current = data["questions"][len(mine)] if not done and not expired else None
    return dict(
        id=data["id"],
        joined=friend is not None,
        done=done,
        finished=finished,
        expired=expired,
        total=total,
        answered=len(mine),
        score=sum(mine.values()) if done else None,
        friend_score=sum(friend.values()) if finished else None,
        current={k: v for k, v in current.items() if k != "key"} if current else None,
        expires_at=data["expires_at"],
    )


@endpoint("GET", "/friends/duels")
def latest_duel():
    last = s.get("duel_last", "id")
    result = s.get("duel", last, owner=OWNER) if last else None
    return {"duel": public(result) if result else None}


@endpoint("POST", "/friends/duels")
def create_duel(body):
    last = s.get("duel_host", "last")
    if last:
        previous = s.get("duel", last, owner=OWNER)
        if previous and s.now() < previous["expires_at"] and len(previous["players"]) == 1:
            s.put("duel_last", "id", last)
            return public(previous)
    questions = pack()
    data = dict(id=s.uid(), questions=questions, players={g.owner: {}}, expires_at=s.now() + TTL)
    s.put("duel", data["id"], data, owner=OWNER)
    s.put("duel_host", "last", data["id"])
    s.put("duel_last", "id", data["id"])
    return public(data)


@endpoint("GET", "/friends/duels/{id}")
def duel_details(id):
    return public(load(id))


@endpoint("POST", "/friends/duels/{id}/join")
def join_duel(body, id):
    s.check(re.fullmatch(r"[0-9a-f]{32}", id), "NOT_FOUND", 404)
    s.lock("duel:" + id)
    data = load(id)
    players = data["players"]
    if g.owner not in players:
        s.check(s.now() < data["expires_at"], "DUEL_EXPIRED", 409)
        s.check(len(players) < 2, "DUEL_FULL", 409)
        players[g.owner] = {}
        s.put("duel", id, data, owner=OWNER)
    s.put("duel_last", "id", id)
    return public(data)


@endpoint("POST", "/friends/duels/{id}/answers")
def answer_duel(body, id):
    s.check(re.fullmatch(r"[0-9a-f]{32}", id), "NOT_FOUND", 404)
    s.lock("duel:" + id)
    data = load(id)
    view = public(data)
    filled = data["players"][g.owner]
    target = body["question_id"]
    if target in filled:
        return view
    s.check(not view["expired"] and view["current"] and view["current"]["id"] == target, "WRONG_STATE", 409)
    question = data["questions"][len(filled)]
    s.check(body["choice_id"] in {c["id"] for c in question["choices"]})
    filled[target] = body["choice_id"] == question["key"]
    s.put("duel", id, data, owner=OWNER)
    return public(data)
