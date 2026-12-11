"""Personal, sense-specific review scheduling without changing any mastery or wallet records."""

from datetime import date, datetime, time, timedelta

from ext import db
from . import store as s
from .learning_activity import ZONE, day

CARD = "spaced_card"
BACKFILL = "spaced_backfill"
INTERVALS = (1, 2, 4, 7, 15, 30)
RETRY_SECONDS = 600


def midnight(date_):
    return int(datetime.combine(date_, time.min, ZONE).timestamp())


def next_date(at, days):
    return midnight(date.fromisoformat(day(at)) + timedelta(days=days))


def subject(w):
    entry = w.get("entry_id")
    book, unit = w.get("book_id"), w.get("unit_id")
    identity = ["entry", book, unit, entry] if entry and book and unit else ["sense", w["sense_id"]]
    return dict(id=s.digest(identity)[:32], en=w["en"].strip(), zh=w["zh"].strip(),
                entry_id=entry if identity[0] == "entry" else None, book_id=book, unit_id=unit)


def seed(w, correct, at):
    return dict(subject(w), step=0 if correct else -1, due_at=next_date(at, INTERVALS[0]) if correct else at,
                seen_at=at, seen_correct=correct, reviewed_at=None, last_rating=None, reviews=0, lapses=0)


def note_practice(w, correct, at):
    """New exposures enroll cards. Only a new mistake pulls an existing plan forward."""
    if not (w.get("en") and w.get("zh") and w["en"].strip() and w["zh"].strip()):
        return
    item = seed(w, correct, at)
    previous = s.get(CARD, item["id"])
    if previous is None:
        s.put(CARD, item["id"], item)
        return
    if at < previous["seen_at"] or at <= (previous["reviewed_at"] or 0):
        return
    if at == previous["seen_at"] and (correct or not previous["seen_correct"]):
        return
    previous.update({k: item[k] for k in ("en", "zh", "seen_at", "seen_correct")})
    if not correct:
        previous.update(step=-1, due_at=min(previous["due_at"], at))
    s.put(CARD, item["id"], previous)


def note_training(round_, content, *, items=None):
    if not content or round_["source"] == "mastery":
        return
    words = {w["id"]: w for w in content["words"]}
    for item in round_["items"] if items is None else items:
        first = item.get("first")
        w = words.get(item["word_id"])
        if w and first in ("correct", "incorrect") and not item.get("first_assisted"):
            note_practice(dict(entry_id=w["id"], en=w["headword"], zh=w["gloss_zh"],
                               book_id=round_["book_id"], unit_id=round_["unit_id"]),
                          first == "correct", item.get("submitted_at") or s.now())


def grade(item, rating, at):
    if rating == "forgot":
        return dict(item, step=-1, due_at=at + RETRY_SECONDS, reviewed_at=at,
                    last_rating=rating, reviews=item["reviews"] + 1, lapses=item["lapses"] + 1)
    step = min(item["step"] + 1, len(INTERVALS) - 1)
    return dict(item, step=step, due_at=next_date(at, INTERVALS[step]), reviewed_at=at,
                last_rating=rating, reviews=item["reviews"] + 1)


def historical():
    from .challenge_progress import edition
    from .learned_textbook import learning_records
    from .textbooks import entry_index

    for row in s.records("word"):
        if (not row.get("seen") or not row.get("spaced_eligible", True)
                or not row.get("en", "").strip() or not row.get("zh", "").strip()):
            continue
        at = row.get("last_at") or row.get("due")
        if row.get("seen_on"):
            at = midnight(date.fromisoformat(row["seen_on"]))
        yield seed(dict(row.get("word") or {}, sense_id=row["sense_id"], en=row["en"], zh=row["zh"]),
                   not row.get("wrong"), at or s.now())

    tracks = learning_records()
    # Active attempts update formal evidence before settlement. They must not appear as
    # historical completions on the first read of a new review plan.
    active_id = s.get("animal_pointer", "active")
    active = s.get("animal_round", active_id) if active_id else None
    unsettled = set()
    if active and active["state"] != "settled":
        unsettled = {(active["book_id"], active["unit_id"], bool(active.get("free_practice")),
                      item["word_id"], item.get("evidence"), item.get("submitted_at"))
                     for item in active["items"]}
    entries = {wid for sources in tracks.values() for history in sources.values() for wid in history}
    official = entry_index(entries)
    for (book, unit), sources in tracks.items():
        latest = {}
        for free, history in sources.items():
            for wid, abilities in history.items():
                for ability, state in abilities.items():
                    if at := state.get("last_at"):
                        if (book, unit, free, wid, ability, at) in unsettled:
                            continue
                        latest[wid] = max(latest.get(wid, (0, False)), (at, state.get("level") == "R0"))
        missing = latest.keys() - official.keys()
        if missing:
            content = edition(book, unit)
            fallback = {w["id"]: dict(en=w["headword"], zh=w["gloss_zh"])
                        for w in (content or {}).get("words", []) if w["id"] in missing}
        else:
            fallback = {}
        for wid, (at, wrong) in latest.items():
            item = official.get(wid) or fallback.get(wid)
            if item and item["en"].strip() and item["zh"].strip():
                yield seed(dict(item, entry_id=wid, book_id=book, unit_id=unit), not wrong, at)


def collection(*, persist_history=False):
    saved = {item["id"]: item for item in s.records(CARD)}
    if s.get(BACKFILL, "v1"):
        return list(saved.values())
    originals = {}
    for item in historical():
        previous = originals.get(item["id"])
        if previous is None or (item["seen_at"], not item["seen_correct"]) > (
                previous["seen_at"], not previous["seen_correct"]):
            originals[item["id"]] = item
    new = [item for key, item in originals.items() if key not in saved]
    if persist_history:
        # A single batched insert rather than one lookup per historic card.
        from flask import g
        db.session.add_all(s.DeciRecord(owner=g.owner, kind=CARD, digest=s.digest(item["id"]), value=item) for item in new)
        s.put(BACKFILL, "v1", True)
    return [*saved.values(), *new]
