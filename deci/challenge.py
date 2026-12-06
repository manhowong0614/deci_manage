"""Textbook challenges V2. All learner writes share the API's per-profile transaction lock."""

from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo
from flask import current_app, g

from . import store as s
from .accounts import money
from .catalog import catalog_book
from .api import endpoint
from .challenge_bank import (
    ABILITY,
    CAPACITY,
    DIFFICULTIES,
    GAMES,
    SLOTS,
    POINTS,
    advance,
    boards,
    boss,
    candidates,
    grade,
    priority,
    select,
)
from .challenge_release import CATALOG
from .dictionary import word_recordings

ZONE = ZoneInfo("Asia/Shanghai")


def today():
    return datetime.fromtimestamp(s.now(), ZONE).date().isoformat()


def edition(b, u):
    unit = s.get("unit_edition", [b, u], owner=CATALOG)
    if unit:
        disabled = set(s.get("unit_disabled", [b, u], [], owner=CATALOG))
        for w in unit["words"]:
            for f in w["forms"]:
                if f["id"] in disabled:
                    f["available"] = False
    return unit


def progress(b, u):
    return s.get("unit_progress", [b, u], dict(book_id=b, unit_id=u, history={}, clear=None))


def metrics(unit, p):
    words = unit["words"]
    history = p["history"]
    levels = [[history.get(w["id"], {}).get(a, {}).get("level", "N0") for a in unit["abilities"]] for w in words]
    points = sum(POINTS[v] for row in levels for v in row)
    maximum = len(words) * len(unit["abilities"]) * 2
    return dict(
        total=len(words),
        covered=sum(any(x.get("last_at") for x in history.get(w["id"], {}).values()) for w in words),
        mastered=sum(all(v == "P2" for v in row) for row in levels),
        points=points,
        max_points=maximum,
        percent=round(100 * points / maximum + 1e-10, 1) if maximum else 0,
    )


def map_rows(b, *, optional=False):
    meta = catalog_book(b)
    if optional and not meta:
        return []
    s.check(meta, "NOT_FOUND", 404)
    result = []
    previous = None
    headers = s.get("unit_index", b, {}, owner=CATALOG)
    saved = {p["unit_id"]: p for p in s.records("unit_progress") if p["book_id"] == b}
    for row in meta["units"]:
        u = row["id"]
        published = u in headers
        p = saved.get(u, {})
        values = p.get("metrics") or dict(
            total=headers.get(u, {}).get("total", row["word_count"]), covered=0, mastered=0, percent=0
        )
        missing = 0 if previous is None else max(0, (4 * previous["total"] + 4) // 5 - previous["mastered"])
        unlocked = bool(published and (not previous or previous["clear"]))
        previous = dict(
            unit_id=u,
            title=row["name"],
            published=published,
            unlocked=unlocked,
            clear=p.get("clear"),
            prerequisite=result[-1]["unit_id"] if result else None,
            missing=missing,
            **values,
        )
        result.append(previous)
    return result


def access(b, u):
    nodes = map_rows(b)
    idx = next((i for i, row in enumerate(nodes) if row["unit_id"] == u), None)
    s.check(idx is not None, "NOT_FOUND", 404)
    node = nodes[idx]
    s.check(node["published"], "CONTENT_UNPUBLISHED", 409)
    s.check(node["unlocked"], "UNIT_LOCKED", 403, prerequisite=node["prerequisite"], missing=node["missing"])
    return (
        edition(b, u),
        progress(b, u),
        nodes[idx + 1]["unit_id"] if idx + 1 < len(nodes) and nodes[idx + 1]["published"] else None,
    )


@endpoint("GET", "/training/books/{id}/map")
def training_map(id):
    return dict(book_id=id, units=map_rows(id))


def unit_recording(word, recordings):
    source = recordings.get(word.get("source_word_id"))
    if source:
        return source
    for form in word["forms"]:
        if form["game"] == "G04" and form.get("available", True):
            face = form["face"]
            if any(c["id"] == form["solution"] and c["label"].casefold() == word["headword"].casefold()
                   for c in face["choices"]):
                return face["audio_url"]
    return None


@endpoint("GET", "/training/books/{book_id}/units/{unit_id}")
def training_unit(book_id, unit_id):
    unit, p, _ = access(book_id, unit_id)
    h = p["history"]
    counts = {}
    for game in GAMES[:-1]:
        counts[game] = {d: len(candidates(unit, h, game, d, today())) for d in DIFFICULTIES}
    counts["G09"] = {"normal": len(boss(unit, h, today()))}
    missing_slots = (
        [] if counts["G09"]["normal"] else [mode for mode in SLOTS if not candidates(unit, h, mode, "normal", today())]
    )
    m = metrics(unit, p)
    recordings = word_recordings(w.get("source_word_id") for w in unit["words"])
    return dict(
        boss_unavailable_reason=None
        if counts["G09"]["normal"]
        else dict(missing_slots=missing_slots, required_distinct=6),
        book_id=book_id,
        unit_id=unit_id,
        version=unit["version"],
        abilities=unit["abilities"],
        words=[
            {
                **{k: w[k] for k in ("id", "headword", "gloss_zh", "source_word_id") if k in w},
                "audio_url": unit_recording(w, recordings),
                "abilities": h.get(w["id"], {}),
            }
            for w in unit["words"]
        ],
        metrics=m,
        counts=counts,
        boss_recommended=m["covered"] == m["total"] and counts["G09"]["normal"] == 6,
    )


def read_round(rid):
    r = s.get("training_round", rid)
    s.check(r and r["unit_id"] in s.get("unit_index", r["book_id"], {}, owner=CATALOG), "NOT_FOUND", 404)
    if r["state"] == "active" and s.now() >= r["expires_at"]:
        r["state"] = "expired"
    return r


def active():
    rid = s.get("training_pointer", "active")
    if rid:
        try:
            r = read_round(rid)
        except s.Failure as exc:
            if exc.status == 404:
                return None
            raise
        if r["state"] in ("active", "pending"):
            return r


def view(r):
    public = {k: v for k, v in r.items() if k not in ("items", "receipt", "initial", "unlock_at_start")}
    public["items"] = []
    for item in r["items"]:
        q = item["form"]
        out = {k: v for k, v in item.items() if k not in ("form", "replies")}
        out.update(form_id=q["id"], game=q["game"], ability=ABILITY[q["game"]], face=q["face"])
        if item["status"] in ("resolved", "reveal"):
            out["feedback"] = q["feedback"]
            if q["game"] in CAPACITY:
                out["solution"] = q["match"]["group"]
            else:
                out["solution"] = next(q[k] for k in ("answers", "orders", "solution") if k in q)
        public["items"].append(out)
    answered = [i for i in r["items"] if "correct" in i]
    public.update(
        resolved=sum(i["status"] == "resolved" for i in r["items"]),
        answered=len(answered),
        correct=sum(i["correct"] for i in answered),
        actual_count=len(r["items"]),
        accuracy=round(100 * sum(i["correct"] for i in answered) / len(answered), 1) if answered else None,
        result=r.get("receipt"),
    )
    return public


@endpoint("GET", "/training/home")
def training_home():
    r = active()
    last = s.get("training_pointer", "last")
    if last and last["unit_id"] not in s.get("unit_index", last["book_id"], {}, owner=CATALOG):
        last = None
    if not last:
        profile = s.profile()
        selected = profile["books"].get(profile["stage"] or "primary")
        if selected:
            first = next((node for node in map_rows(selected, optional=True) if node["unlocked"]), None)
            if first:
                last = dict(book_id=selected, unit_id=first["unit_id"])
    current_app.logger.info("deci_review_home owner=%s", g.owner)
    return dict(
        qa_book_id=None,
        last_unit=last,
        active=view(r) if r else None,
        review=due_summary(),
    )


@endpoint("GET", "/training/rounds/{id}")
def training_round(id):
    return view(read_round(id))


def due_rows(only=None):
    result = []
    maps = {}
    for p in s.records("unit_progress"):
        b, u = p["book_id"], p["unit_id"]
        if only and (b, u) != only:
            continue
        if b not in maps:
            maps[b] = map_rows(b, optional=True)
        idx = next((i for i, row in enumerate(maps[b]) if row["unit_id"] == u and row["unlocked"]), None)
        if idx is None:
            continue
        unit = edition(b, u)
        pools = {}
        for order, w in enumerate(unit["words"]):
            for a in unit["abilities"]:
                state = p["history"].get(w["id"], {}).get(a, {})
                if not state.get("due") or state["due"] > today():
                    continue
                modes = []
                for d in DIFFICULTIES:
                    for g in GAMES[:-1]:
                        if ABILITY[g] != a:
                            continue
                        if (g, d) not in pools:
                            pools[g, d] = candidates(unit, p["history"], g, d, today(), review=True)
                        if w["id"] in pools[g, d]:
                            modes.append((g, d))
                result.append(
                    dict(
                        book_id=b,
                        unit_id=u,
                        word_id=w["id"],
                        ability=a,
                        due=state["due"],
                        level=state["level"],
                        order=(state["due"], state["level"], b, idx, order, "MFU".index(a)),
                        modes=modes,
                    )
                )
    return sorted(result, key=lambda x: x["order"])


def due_summary():
    groups = {}
    rows = due_rows()
    for row in rows:
        key = (row["book_id"], row["unit_id"])
        group = groups.setdefault(key, dict(book_id=key[0], unit_id=key[1], available=0, unavailable=0, abilities={}))
        status = "available" if row["modes"] else "unavailable"
        group[status] += 1
        group["abilities"].setdefault(row["ability"], dict(available=0, unavailable=0))[status] += 1
    stable = [[r[k] for k in ("book_id", "unit_id", "word_id", "ability", "due", "level", "modes")] for r in rows]
    return dict(
        available=sum(bool(r["modes"]) for r in rows),
        unavailable=sum(not r["modes"] for r in rows),
        units=list(groups.values()),
        revision=s.digest(stable),
    )


@endpoint("GET", "/training/reviews")
def reviews():
    current_app.logger.info("deci_review_list owner=%s", g.owner)
    return due_summary()


@endpoint("POST", "/training/rounds")
def start_training(body):
    prior = active()
    s.check(
        not prior, "ACTIVE_ROUND", 409, round_id=prior["id"] if prior else None, state=prior["state"] if prior else None
    )
    source = body.get("source", "unit")
    b, u = body.get("book_id"), body.get("unit_id")
    game, d = body.get("game", "G01"), body.get("difficulty", "normal")
    size = body.get("count", 10)
    original = None
    if source in ("repeat", "mistakes", "continue"):
        original = read_round(body.get("previous_id", ""))
        s.check(original["state"] == "settled", "WRONG_STATE", 409)
        b, u, game, d, size = [original[k] for k in ("book_id", "unit_id", "game", "difficulty", "count")]
        s.check(source != "continue" or game != "G09", "CHOOSE_GAME", 409)
    if source == "review":
        s.check(bool(b) == bool(u))
        s.check(body.get("revision") == due_summary()["revision"], "REVIEW_CHANGED", 409)
        due = [r for r in due_rows((b, u) if b else None) if r["modes"]]
        s.check(due, "NOT_DUE", 409)
        first = due[0]
        b, u = first["book_id"], first["unit_id"]
        game, d = first["modes"][0]
    s.check(b and u)
    unit, p, next_unit = access(b, u)
    h = p["history"]
    pool = {} if game == "G09" else candidates(unit, h, game, d, today(), review=source == "review")
    last = s.get("training_last", [b, u, game], [])
    if source in ("repeat", "mistakes"):
        pairs = []
        for old in original["items"]:
            wid = old["word_id"]
            mode = old["form"]["game"]
            if source == "mistakes" and (
                old.get("correct") is not False
                or old.get("hint")
                or h.get(wid, {}).get(ABILITY[mode], {}).get("level") != "R0"
            ):
                continue
            found = candidates(unit, h, mode, d, today()).get(wid)
            if source == "mistakes" and found is None:
                continue
            s.check(found, "GROUP_UNAVAILABLE", 409)
            pairs.append((wid, found))
        s.check(source != "mistakes" or game != "G09")
    elif source == "review":
        pairs = [
            (r["word_id"], pool[r["word_id"]])
            for r in due
            if r["book_id"] == b and r["unit_id"] == u and r["ability"] == first["ability"] and (game, d) in r["modes"]
        ][:10]
    elif game == "G09":
        size = 6
        s.check(d == "normal" and ("count" not in body))
        pairs = boss(unit, h, today())
    else:
        s.check(size in (0, 5, 10, 20))
        n = min(size or len(pool), len(pool))
        s.check(n > 0, "EMPTY_POOL", 409)
        s.check(not size or n == size or body.get("confirmed_count") == n, "CONFIRM_COUNT", 409, actual_count=n)
        pairs = [(w, pool[w]) for w in select(pool, h, game, today(), n, last)]
    s.check(pairs, "EMPTY_POOL", 409)
    rid = s.uid()
    items = [dict(word_id=w, form=deepcopy(f), status="open", hint=False, played=False, replies={}) for w, f in pairs]
    r = dict(
        id=rid,
        book_id=b,
        unit_id=u,
        version=unit["version"],
        source=source,
        game=game,
        difficulty=d,
        count=6 if game == "G09" else size,
        state="active",
        created_at=s.now(),
        expires_at=s.now() + 86400,
        items=items,
        boards=boards(pairs, game, d, rid),
        next_unit=next_unit,
        new_clear=False,
        initial={
            w: sum(POINTS[h.get(w, {}).get(a, {}).get("level", "N0")] for a in unit["abilities"]) for w, _ in pairs
        },
    )
    s.put("training_round", rid, r)
    s.put("training_pointer", "active", rid)
    if source not in ("review", "mistakes"):
        s.put("training_pointer", "last", dict(book_id=b, unit_id=u))
    s.log_event("training_start", round_id=rid, book_id=b, unit_id=u, source=source)
    return view(r)


def allowed_item(r, item):
    unresolved = [i for i in r["items"] if i["status"] != "resolved"]
    if r["game"] in CAPACITY:
        live = {i["word_id"] for i in unresolved}
        board = next(b for b in r["boards"] if live.intersection(b["targets"]))
        locked = next((i for i in unresolved if i["status"] != "open"), None)
        s.check(item["word_id"] in board["targets"] and (not locked or locked == item), "WRONG_STATE", 409)
        used = {
            i["form"]["match"]["group"]
            for i in r["items"]
            if i["status"] == "resolved" and i["word_id"] in board["targets"]
        }
        return [o["id"] for o in board["choices"] if o["id"] not in used]
    s.check(unresolved and unresolved[0] == item, "WRONG_STATE", 409)
    return None


def evidence(r, item, correct):
    b, u, wid = r["book_id"], r["unit_id"], item["word_id"]
    form = item["form"]
    unit = edition(b, u)
    p = progress(b, u)
    a = ABILITY[form["game"]]
    word = p["history"].setdefault(wid, {})
    old = word.get(a, dict(level="N0"))
    state = advance(old, correct, form["id"], s.now(), today(), [form["game"], form["variant_key"]])
    state.setdefault("by_game", {})[form["game"]] = form["id"]
    word[a] = state
    m = metrics(unit, p)
    p["metrics"] = m
    if not p["clear"] and 5 * m["mastered"] >= 4 * m["total"] and m["total"]:
        p["clear"] = "pending"
        r["new_clear"] = True
        s.log_event("training_unit_clear", book_id=b, unit_id=u, round_id=r["id"])
    s.put("unit_progress", [b, u], p)
    s.log_event(
        "training_evidence",
        round_id=r["id"],
        word_id=wid,
        form_id=form["id"],
        ability=a,
        before=old["level"],
        after=state["level"],
        correct=correct,
    )


@endpoint("POST", "/training/rounds/{id}/actions")
def training_action(body, id):
    r = read_round(id)
    item = next((i for i in r["items"] if i["form"]["id"] == body["form_id"]), None)
    s.check(item, "NOT_FOUND", 404)
    kind = body["action"]
    form = item["form"]
    if kind == "answer":
        attempt = body.get("attempt")
        s.check(attempt in (1, 2))
        accepted = item["replies"].get(str(attempt))
        if accepted:
            return dict(feedback=accepted, round=view(r))
    s.check(r["state"] == "active", "WRONG_STATE", 409, state=r["state"])
    options = allowed_item(r, item)
    if kind == "played":
        s.check(form["game"] == "G04" and item["status"] in ("open", "retry"))
        item["played"] = True
    elif kind == "hint":
        s.check(form["game"] == "G03" and r["game"] != "G09" and item["status"] == "open")
        target = form["answers"][0]
        mask = form["face"].get("mask", "".join("_" if c.isalpha() else c for c in target))
        available = [i for i, c in enumerate(mask) if c == "_" and i not in body.get("filled_positions", [])]
        s.check(mask.count("_") > 1 and (item["hint"] or available))
        if not item["hint"]:
            i = available[0]
            item.update(hint=True, hint_letter=dict(index=i, letter=target[i]))
    elif kind == "reveal":
        s.check(item["status"] in ("retry", "reveal"), "WRONG_STATE", 409)
        item["status"] = "resolved"
    else:
        s.check((attempt, item["status"]) in ((1, "open"), (2, "retry")), "WRONG_STATE", 409)
        correct = grade(form, body, item["played"], options)
        if attempt == 1:
            item["correct"] = correct
            if not item["hint"]:
                evidence(r, item, correct)
            else:
                b, u = r["book_id"], r["unit_id"]
                p = progress(b, u)
                w = p["history"].setdefault(item["word_id"], {})
                state = w.setdefault(ABILITY[form["game"]], dict(level="N0"))
                state.setdefault("by_game", {})[form["game"]] = form["id"]
                s.put("unit_progress", [b, u], p)
        item["last_answer"] = {
            k: body[k]
            for k in ("choice_id", "meaning_id", "evidence_id", "ordered_ids", "text", "attempt")
            if k in body
        }
        item["status"] = "resolved" if correct else "retry" if attempt == 1 else "reveal"
        item["replies"][str(attempt)] = dict(attempt=attempt, correct=correct, status=item["status"], hint=item["hint"])
    if all(i["status"] == "resolved" for i in r["items"]):
        r["state"] = "pending"
    s.put("training_round", id, r)
    return dict(feedback=item["replies"].get(str(body.get("attempt"))), round=view(r))


@endpoint("POST", "/training/rounds/{id}/abandon")
def abandon_training(body, id):
    r = read_round(id)
    s.check(r["state"] in ("active", "abandoned", "expired"), "WRONG_STATE", 409)
    if r["state"] == "active":
        r["state"] = "abandoned"
    s.put("training_round", id, r)
    return view(r)


@endpoint("POST", "/training/rounds/{id}/settle")
def settle_training(body, id):
    r = read_round(id)
    if r["state"] == "settled":
        return r["receipt"]
    s.check(r["state"] == "pending", "WRONG_STATE", 409)
    b, u = r["book_id"], r["unit_id"]
    unit, p = edition(b, u), progress(b, u)
    day = today()
    daily = s.get("training_daily", day, dict(coins=0, xp=0))
    independent = [i for i in r["items"] if not i["hint"]]
    attempts = correct = 0
    for i in independent:
        key = [day, b, u, i["word_id"], ABILITY[i["form"]["game"]]]
        claim = s.get("training_claim", key, dict(attempt=False, correct=False))
        attempts += not claim["attempt"]
        correct += i["correct"] and not claim["correct"]
        claim.update(attempt=True, correct=claim["correct"] or i["correct"])
        s.put("training_claim", key, claim)
    coins = 4 + 2 * correct if attempts or correct else 0
    xp = 6 + 3 * correct if attempts or correct else 0
    paid_coins = min(coins, 100 - daily["coins"])
    paid_xp = min(xp, 150 - daily["xp"])
    daily.update(coins=daily["coins"] + paid_coins, xp=daily["xp"] + paid_xp)
    s.put("training_daily", day, daily)
    first = bool(independent and p["clear"] == "pending")
    if first:
        p["clear"] = "paid"
        s.put("unit_progress", [b, u], p)
    profile = s.profile()
    bonus_coins, bonus_xp = (20, 30) if first else (0, 0)
    plus_bonus = paid_coins if profile["member_until"] > s.now() else 0
    money(profile, paid_coins + bonus_coins, "training:" + id)
    money(profile, plus_bonus, "plus/training:" + id)
    profile["xp"] += paid_xp + bonus_xp
    s.save_profile(profile)
    if independent:
        s.put("practiced", day, True)
    n = len(r["items"])
    correct_count = sum(i["correct"] for i in r["items"])
    missing = []
    if r["game"] == "G09":
        missing = [a for a in "MFU" if not any(i["correct"] and ABILITY[i["form"]["game"]] == a for i in independent)]
    passed = 3 * correct_count >= 2 * n and not missing
    history = p["history"]
    growth = []
    mistakes = []
    for i in r["items"]:
        wid = i["word_id"]
        ability = ABILITY[i["form"]["game"]]
        if (
            sum(POINTS[history.get(wid, {}).get(a, {}).get("level", "N0")] for a in unit["abilities"])
            > r["initial"][wid]
        ):
            growth.append(wid)
        if not i["hint"] and not i["correct"] and history[wid][ability]["level"] == "R0":
            mistakes.append(dict(word_id=wid, ability=ability))
    s.put("training_last", [b, u, r["game"]], [i["word_id"] for i in r["items"]])
    recommendation = None
    for game in GAMES[:-1]:
        pool = candidates(unit, history, game, r["difficulty"], day)
        groups = priority(pool, history, ABILITY[game], day)
        rank = next((idx for idx, g in enumerate(groups[:3]) if g), 3)
        if game == r["game"] and rank < 3:
            recommendation = (rank, game)
            break
        if pool and (recommendation is None or (rank, game) < recommendation):
            recommendation = (rank, game)
    action = "continue"
    if r["source"] == "review":
        action = "review" if due_summary()["available"] else "unit"
    elif r["game"] == "G09":
        action = "unit"
    elif recommendation and recommendation[1] != r["game"] and recommendation[0] < 3:
        action = "choose_game"
    if r["new_clear"]:
        action = "next_unit" if r["next_unit"] else "map"
    reason = (
        "no_independent"
        if not independent
        else "already_claimed"
        if not (attempts or correct)
        else "daily_cap"
        if paid_coins < coins or paid_xp < xp
        else "awarded"
    )
    receipt = dict(
        round_id=id,
        date=day,
        book_id=b,
        unit_id=u,
        total=n,
        correct=correct_count,
        passed=passed,
        accuracy=round(100 * correct_count / n, 1),
        missing_abilities=missing,
        shortfall=max(0, (2 * n + 2) // 3 - correct_count),
        attempts_claimed=attempts,
        correct_claimed=correct,
        coins=paid_coins + plus_bonus,
        base_coins=paid_coins,
        plus_bonus=plus_bonus,
        xp=paid_xp,
        first_coins=bonus_coins,
        first_xp=bonus_xp,
        balance=profile["balance"],
        total_xp=profile["xp"],
        reason=reason,
        metrics=metrics(unit, p),
        growth_words=growth,
        mistakes=mistakes,
        primary_action=action,
        recommended_game=recommendation[1] if recommendation else None,
        next_unit=r["next_unit"] if p["clear"] else None,
    )
    r.update(state="settled", receipt=receipt)
    s.put("training_round", id, r)
    s.log_event("training_settled", round_id=id, coins=paid_coins + bonus_coins, xp=paid_xp + bonus_xp)
    return receipt
