"""Read learned textbook vocabulary without promoting free practice to map evidence."""

from . import store as s
from .challenge_progress import edition


def learning_records(book=None):
    grouped = {}
    for free, kind in ((False, "unit_progress"), (True, "free_unit_progress")):
        for row in s.records(kind):
            key = row["book_id"], row["unit_id"]
            if (book is None or key[0] == book) and row["history"]:
                grouped.setdefault(key, {})[free] = row["history"]
    return grouped


def recent_book(records):
    latest = max(
        ((state.get("last_at", 0), book)
         for (book, _), tracks in records.items() for history in tracks.values()
         for states in history.values() for state in states.values()),
        default=(0, None),
    )
    return latest[1]


def learned_words(content, records):
    combined = {}
    for history in records.values():
        for wid, abilities in history.items():
            for ability, state in abilities.items():
                at = state.get("last_at", 0)
                if not at or state.get("level", "N0") == "N0":
                    continue
                selected = combined.setdefault(wid, {})
                if at >= selected.get(ability, {}).get("last_at", 0):
                    selected[ability] = state
    words = [word for word in content["words"] if word["id"] in combined]
    return combined, words


def recall_items():
    for row in s.records('shop_recall_word'):
        yield 0, row['at'], row['en'], row['zh']
    for row in s.records("word"):
        if row.get("seen") and row["en"].strip() and row["zh"].strip():
            yield row.get("misses", 0), row.get("last_at", 0), row["en"], row["zh"]
    for (book, unit), tracks in learning_records().items():
        content = edition(book, unit)
        if not content:
            continue
        history, known = learned_words(content, tracks)
        for word in known:
            states = history[word["id"]].values()
            yield (sum(state["level"] == "R0" for state in states), max(state["last_at"] for state in states),
                   word["headword"], word["gloss_zh"])


def has_recall_words():
    return next(recall_items(), None) is not None


def recall_words():
    words = {}
    for wrong, at, en, zh in recall_items():
        key = en.strip().casefold(), zh.strip()
        existing = words.get(key)
        if existing is None or (wrong, at) > (existing[0], existing[1]):
            words[key] = wrong, at, en, zh
    ranked = sorted(words.values(), key=lambda value: (-value[0], -value[1], value[2], value[3]))
    return [dict(en=en, zh=zh) for _, _, en, zh in ranked]
