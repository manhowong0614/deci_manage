"""Textbook mastery, specialist progress and scheduled review for the 24 games."""

from datetime import datetime
from zoneinfo import ZoneInfo

from . import store as s
from .catalog import catalog_book
from .challenge_bank import DIFFICULTIES, GAMES, POINTS, SPECIALTIES, advance, independent_form, normalize
from .challenge_release import CATALOG
from .training_levels import prepare_levels

ZONE = ZoneInfo("Asia/Shanghai")


def today(at=None):
    return datetime.fromtimestamp(s.now() if at is None else at, ZONE).date().isoformat()


def edition(book, unit):
    current = s.get("game_edition", [book, unit], owner=CATALOG)
    if current:
        prepare_levels(current)
        disabled = set(s.get("game_disabled", [book, unit], [], owner=CATALOG))
        for word in current["words"]:
            for form in word["forms"]:
                if form["id"] in disabled:
                    form["available"] = False
    return current


def progress_kind(free_practice):
    return "free_unit_progress" if free_practice else "unit_progress"


def progress(book, unit, *, free_practice=False):
    return s.get(progress_kind(free_practice), [book, unit], dict(book_id=book, unit_id=unit, history={}, clear=None))


def specialty_targets(unit):
    # Older editions never scheduled C/D as required. New editions can declare applicability even with no forms.
    configured = unit.get("specialty_targets", {})
    return {a: set(configured.get(a, [])) for a in SPECIALTIES}


def required_by_word(unit):
    targets = specialty_targets(unit)
    return {w["id"]: list(unit["abilities"]) + [a for a in SPECIALTIES if w["id"] in targets[a]] for w in unit["words"]}


def metrics(unit, p):
    history = p["history"]
    requirements = required_by_word(unit)
    rows = [
        [history.get(wid, {}).get(a, {}).get("level", "N0") for a in abilities]
        for wid, abilities in requirements.items()
    ]
    total = len(rows)
    mastered = sum(all(level == "P2" for level in row) for row in rows)
    points = sum(POINTS[level] for row in rows for level in row)
    maximum = sum(map(len, rows)) * 2
    return dict(
        total=total,
        mastered=mastered,
        points=points,
        max_points=maximum,
        percent=round(100 * points / maximum, 1) if maximum else 0,
        covered=sum(any(history.get(w["id"], {}).get(a, {}).get("last_at") for a in "MFU") for w in unit["words"]),
    )


def specialty_metrics(unit, p):
    result = {}
    for ability, targets in specialty_targets(unit).items():
        mastered = sum(p["history"].get(wid, {}).get(ability, {}).get("level") == "P2" for wid in targets)
        result[ability] = dict(
            **threshold(mastered, len(targets), applicable=bool(targets)),
        )
    return result


def threshold(mastered, total, *, applicable=True):
    return dict(
        total=total,
        mastered=mastered,
        applicable=applicable,
        missing=max(0, (4 * total + 4) // 5 - mastered),
        passed=bool(total) and 5 * mastered >= 4 * total if applicable else None,
    )


def gates(unit, p):
    m = metrics(unit, p)
    return {"unit": threshold(m["mastered"], m["total"]), **specialty_metrics(unit, p)}


def passes(gate):
    return all(item["passed"] for item in gate.values() if item["applicable"])


def milestones(book, unit, p=None):
    p = progress(book, unit) if p is None else p
    result = s.get("map_milestone", [book, unit], dict(stars=0, earned={}))
    if p["clear"]:
        result["stars"] = max(result["stars"], 2)
    return result


def award_star(book, unit, level, round_id, p=None):
    # Fetch persisted state directly, since a just-written historical clear already implies two displayed stars.
    stored = s.get("map_milestone", [book, unit], dict(stars=0, earned={}))
    if p is not None and p["clear"] and level == 1:
        level = 2
    if level > stored["stars"]:
        for n in range(stored["stars"] + 1, level + 1):
            stored["earned"][str(n)] = dict(round_id=round_id, at=s.now())
        stored["stars"] = level
        s.put("map_milestone", [book, unit], stored)


def map_rows(book, *, optional=False, meta=None):
    meta = meta if meta is not None else catalog_book(book)
    if optional and not meta:
        return []
    s.check(meta, "NOT_FOUND", 404)
    index = s.get("game_unit_index", book, {}, owner=CATALOG)
    result = []
    for row in meta["units"]:
        uid = row["id"]
        p = progress(book, uid)
        previous = result[-1] if result else None
        missing = max(0, (4 * previous["total"] + 4) // 5 - previous["mastered"]) if previous else 0
        unit_index = index.get(uid)
        total = unit_index["total"] if unit_index else row["word_count"]
        values = p.get("metrics") or dict(total=total, covered=0, mastered=0, percent=0)
        result.append(
            dict(
                unit_id=uid,
                title=row["name"],
                published=uid in index,
                unlocked=bool(unit_index and total and (previous is None or bool(previous["clear"]))),
                prerequisite=previous["unit_id"] if previous else None,
                clear=p["clear"],
                missing=missing,
                **values,
            )
        )
    return result


def authorize_unit(book, unit, *, free_practice=False):
    """Check access without reading other units' progress or the frozen question bank."""
    meta = catalog_book(book)
    nodes = meta["units"] if meta else []
    position = next((i for i, row in enumerate(nodes) if row["id"] == unit), None)
    s.check(position is not None, "NOT_FOUND", 404)
    index = s.get("game_unit_index", book, {}, owner=CATALOG)
    s.check(unit in index and index[unit]["total"], "CONTENT_UNPUBLISHED", 409)
    if position and not free_practice:
        prerequisite = nodes[position - 1]["id"]
        before = progress(book, prerequisite)
        if before["clear"]:
            return
        previous = edition(book, prerequisite)
        gap = gates(previous, before) if previous else None
        raise s.Failure(
            "UNIT_LOCKED",
            403,
            prerequisite=prerequisite,
            missing=gap["unit"]["missing"] if gap else (4 * nodes[position - 1]["word_count"] + 4) // 5,
            gates=gap,
        )


def access(book, unit, *, free_practice=False):
    authorize_unit(book, unit, free_practice=free_practice)
    content = edition(book, unit)
    s.check(content and content["words"], "CONTENT_UNPUBLISHED", 409)
    return content


def unlocked_successor(book, unit):
    meta = catalog_book(book)
    nodes = meta["units"] if meta else []
    following = next((nodes[i + 1]["id"] for i, row in enumerate(nodes[:-1]) if row["id"] == unit), None)
    index = s.get("game_unit_index", book, {}, owner=CATALOG)
    return following if following in index and index[following]["total"] else None


def review_kind(state, today_value):
    if state.get("level") == "R0":
        return "correction"
    if state.get("due") and state["due"] <= today_value:
        return "scheduled"
    return None


def pool(unit, p, game, difficulty, *, cold=False, review=False, word_tier="all", practice_order=()):
    ability = GAMES[game].ability
    today_value = today()
    order = {wid: index for index, wid in enumerate(practice_order)}
    selected = []
    for word in unit["words"]:
        if word_tier != "all" and word["word_tier"] != word_tier:
            continue
        wid = word["id"]
        state = p["history"].get(wid, {}).get(ability, {})
        kind = review_kind(state, today_value)
        if review and kind is None:
            continue
        forms = [
            f
            for f in word["forms"]
            if f["game"] == game
            and (difficulty is None or f["difficulty"] == difficulty)
            and f.get("available", True)
            and not f.get("mastery_only", False)
            and bool(f["face"].get("cold")) == cold
        ]
        if review:
            forms = [f for f in forms if independent_form(f)]
        if kind == "scheduled" and state.get("level") == "P1":
            alternate = [
                f
                for f in forms
                if f["id"] != state["first_form"] and [game, f["variant_key"]] != state.get("first_variant")
            ]
            forms = alternate if alternate or review else forms
        if forms:
            if difficulty is None:
                # Start with accessible forms, then grow difficulty as independent evidence accumulates.
                preference = (
                    ("hard", "normal", "easy") if state.get("level") == "P2" else
                    ("normal", "easy", "hard") if state.get("level") == "P1" else
                    ("easy", "normal", "hard")
                )
                forms.sort(key=lambda f: preference.index(f["difficulty"]))
            recent = state.get("by_game", {}).get(game)
            chosen = next((f for f in forms if f["id"] != recent), forms[0])
            rank = 0 if kind == "correction" else 1 if kind else 2 if not state.get("last_at") else 3
            if difficulty is None:
                priority = (rank if rank < 2 else 2, order.get(wid, -1), state.get("last_at", 0))
            else:
                priority = (rank, state.get("last_at", 0))
            selected.append((priority, wid, chosen))
    selected.sort(key=lambda x: x[0])
    return {wid: form for _, wid, form in selected}


def board_pool(forms):
    """Avoid duplicate visible labels so selected cards cannot have two apparent partners."""
    labels = set()
    result = {}
    for wid, form in forms.items():
        candidate = {normalize(c["label"], chinese=True) for c in form["face"]["cards"]}
        if candidate.isdisjoint(labels):
            result[wid] = form
            labels |= candidate
    return result


def due_list():
    groups = []
    signatures = []
    maps = {}
    today_value = today()
    for p in s.records("unit_progress"):
        book, unit = p["book_id"], p["unit_id"]
        targets = {
            (wid, a): kind
            for wid, abilities in p["history"].items()
            for a, state in abilities.items()
            if a and (kind := review_kind(state, today_value))
        }
        if not targets:
            continue
        if book not in maps:
            maps[book] = {n["unit_id"] for n in map_rows(book, optional=True) if n["unlocked"]}
        if unit not in maps[book]:
            continue
        content = edition(book, unit)
        if not content:
            continue
        modes = []
        visible = set()
        for game, spec in GAMES.items():
            if not spec.ability:
                continue
            for difficulty in DIFFICULTIES:
                choices = pool(content, p, game, difficulty, cold=game == "W03", review=True)
                if spec.rule == "board":
                    choices = board_pool(choices)
                if choices:
                    keys = {(wid, spec.ability) for wid in choices}
                    visible.update(keys)
                    modes.append(dict(game=game, difficulty=difficulty, count=len(choices),
                                      **review_counts(targets, keys)))
                    signatures.append(
                        [
                            book,
                            unit,
                            content["version"],
                            game,
                            difficulty,
                            [[wid, f["id"]] for wid, f in choices.items()],
                        ]
                    )
        groups.append(dict(
            book_id=book, unit_id=unit, available=len(visible), unavailable=len(targets.keys() - visible),
            modes=sorted(modes, key=lambda row: not row["correction"]),
            **review_counts(targets, visible),
        ))
    groups.sort(key=lambda row: (not row["correction"], row["book_id"], row["unit_id"]))
    return dict(
        available=sum(row["available"] for row in groups),
        unavailable=sum(row["unavailable"] for row in groups),
        correction=sum(row["correction"] for row in groups),
        scheduled=sum(row["scheduled"] for row in groups),
        units=groups,
        revision=s.digest([groups, sorted(signatures)]),
    )


def review_counts(targets, visible):
    correction = sum(targets[key] == "correction" for key in visible)
    return dict(correction=correction, scheduled=len(visible) - correction)


def record_evidence(round_, item, verdict):
    if (
        round_["source"] == "mastery"
        or item.get("evidence")
        or item.get("first_assisted")
        or not independent_form(item["form"])
    ):
        return
    b, u, wid = round_["book_id"], round_["unit_id"], item["word_id"]
    form = item["form"]
    ability = GAMES[form["game"]].ability
    free = round_.get("free_practice", False)
    p = progress(b, u, free_practice=free)
    old = p["history"].setdefault(wid, {}).get(ability, {})
    at = item["submitted_at"]
    # A human review of an older answer must not roll back a newer learning result.
    if old.get("last_at", 0) > at:
        return
    p["history"][wid][ability] = advance(old, verdict == "correct", form, at, today(at))
    item["evidence"] = ability
    content = s.get("game_edition", [b, u], owner=CATALOG)
    if content:
        if verdict == "incorrect" and old.get("level") != "R0" and not free:
            word = next((word["headword"] for word in content["words"] if word["id"] == wid), None)
            if word:
                from .inbox import word_added
                word_added('training_wrong', s.digest([b, u, wid]), word)
        from .chapter_route import stages
        p["metrics"] = metrics(content, p)
        if not free and not stages(content) and not p["clear"] and passes(gates(content, p)):
            p["clear"] = "pending"
            round_["new_clear"] = True
            round_["unlocked_unit"] = unlocked_successor(b, u)
            award_star(b, u, 2, round_["id"])
    s.put(progress_kind(free), [b, u], p)
