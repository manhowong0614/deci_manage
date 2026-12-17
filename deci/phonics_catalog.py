"""Serve only approved, recorded textbook words with current, validated phonics plans."""

from collections import defaultdict
import json
import re

from flask import g, jsonify, request
from . import phonics as ph, store as s
from .api import endpoint
from .course_game_material import course_words
from .course_lab import database, preview, require
from .course_route import material
from .course_route_books import load_bookshelf
from .phonics_store import load, sources


def catalog(conn, edition):
    if not re.fullmatch(r"[a-z0-9-]{1,120}", edition):
        return None
    books = load_bookshelf(conn, edition)
    if not books:
        return None
    book = books[0]
    rules = {key: label for key, label in conn.execute("SELECT id,label FROM deci_phonics_rule ORDER BY difficulty,id")}
    sounds = {
        key: dict(ipa=ipa, clip=clip, tip=tip)
        for key, ipa, clip, tip in conn.execute("SELECT id,ipa,clip_key,tip FROM deci_phoneme")
        if ph.PHONES.get(key) == ipa and clip == "ph-" + key
    }
    keys = {form: key for form, key, _, _ in sources(conn, edition)}
    eligible = {}
    for row in load(conn, "deci_word_phonics", "id", keys.values(), "id,word,ipa,status,version"):
        if row["status"] == "approved" or (row["status"] == "verified" and row["version"] == ph.VERSION):
            eligible[row["id"]] = row
    chunks = defaultdict(list)
    for part in load(conn, "deci_phonics_segment", "plan_id", eligible):
        chunks[part["plan_id"]].append(part)
    parts = {}
    for key, rows in chunks.items():
        plan = eligible[key]
        try:
            seq = [
                dict(
                    letter=r["grapheme"],
                    positions=json.loads(r["positions_json"]),
                    phones=json.loads(r["phones_json"]),
                    rule=r["rule_id"],
                )
                for r in sorted(rows, key=lambda r: r["seq"])
            ]
            phones = [k for part in seq for k in part["phones"]]
            if (
                all(p["rule"] in rules for p in seq)
                and ph.validate(plan["word"], phones, seq)
                and "".join(sounds[k]["ipa"] for k in phones) == plan["ipa"]
            ):
                parts[key] = seq
        except (ValueError, KeyError, TypeError, IndexError):
            continue
    items, units, seen = [], {}, set()
    for row in course_words(conn, edition):
        key = keys.get(row["form_id"])
        unit = row["unit_no"]
        label = book["unit_labels"].get(str(unit)) or f"Unit {unit}"
        units[unit] = dict(no=unit, label=label)
        if key not in parts or not row["audio"] or (unit, key) in seen:
            continue
        plan = eligible[key]
        if row["line"].lower() != plan["word"]:
            continue
        seen.add((unit, key))
        items.append(
            dict(
                id=key,
                word=plan["word"],
                surface=row["line"],
                zh=row["clue"],
                unit=unit,
                audio=row["audio"],
                ipa=plan["ipa"],
                parts=parts[key],
            )
        )
    return dict(book=edition, title=book["title"], units=list(units.values()), items=items, rules=rules, sounds=sounds)


@preview.get("/phonics")
def view():
    with database() as conn:
        data = catalog(conn, request.args.get("book", ""))
        require(data is not None, "NOT_FOUND", "这本教材暂未开放，请切换教材。", 404)
        return jsonify(data)


def allowed_ids(book):
    with material() as conn:
        data = catalog(conn, book)
        s.check(data is not None, "NOT_FOUND", 404)
        return {row["id"] for row in data["items"]}


@endpoint("GET", "/me/phonics/{book}")
def read_progress(book):
    valid = allowed_ids(book)
    return dict(learner_id=int(g.owner.split(":")[1]), words=sorted(valid.intersection(s.get("phonics", book, []))))


@endpoint("PUT", "/me/phonics/{book}")
def write_progress(body, book):
    owner = int(g.owner.split(":")[1])
    s.check(body["learner_id"] == owner, "SESSION_EXPIRED", 401)
    requested = set(body["words"])
    valid = allowed_ids(book)
    s.check(requested <= valid, "INVALID_ACTION", 422)
    old = set(s.get("phonics", book, []))
    if not requested <= old:
        s.put("phonics", book, sorted(old | requested))
    return dict(learner_id=owner, words=sorted((old | requested) & valid))
