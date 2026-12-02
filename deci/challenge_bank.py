"""Reviewed unit editions, variant selection and judgement for the nine textbook challenges."""

from datetime import date, timedelta
import random
import unicodedata

from . import store as s

DIFFICULTIES = ("normal", "easy", "hard")
ABILITY = dict(G01="M", G02="U", G03="F", G04="F", G05="M", G06="U", G07="U", G08="U", boss_choice="M")
SLOTS = ("G05", "boss_choice", "G04", "G03", "G07", "G08")
GAMES = tuple(k for k in ABILITY if k.startswith("G")) + ("G09",)
CAPACITY = {"G01": dict(easy=10, normal=13, hard=15), "G02": dict(easy=4, normal=6, hard=8)}
POINTS = dict(N0=0, R0=0, P1=1, P2=2)


def norm(text, chinese=False):
    result = " ".join(unicodedata.normalize("NFKC", text).strip().split())
    if chinese:
        return result.rstrip("。！？；：，.!?;:,").rstrip()
    return result.lower().replace("’", "'").replace("‘", "'")


def advance(old, correct, form, at, today, variant):
    state = dict(old)
    state.update(last_at=at, last_form=form)
    if not correct:
        state.update(level="R0", error_at=at, error_form=form, first_date=None, first_form=None, due=None)
    elif old["level"] in ("N0", "R0"):
        state.update(
            level="P1",
            first_date=today,
            first_form=form,
            first_variant=variant,
            due=(date.fromisoformat(today) + timedelta(days=1)).isoformat(),
        )
    elif old["due"] <= today and (
        old["level"] == "P2" or (form != old["first_form"] and variant != old.get("first_variant"))
    ):
        state.update(level="P2", due=(date.fromisoformat(today) + timedelta(days=7)).isoformat())
    return state


def candidates(unit, history, game, difficulty, today, *, review=False):
    pool = {}
    for word in unit["words"]:
        wid = word["id"]
        state = history.get(wid, {}).get(ABILITY[game], {})
        due = bool(state.get("due") and state["due"] <= today)
        forms = [
            q for q in word["forms"] if q["game"] == game and q["difficulty"] == difficulty and q.get("available", True)
        ]
        if due and state["level"] == "P1":
            different = [
                q
                for q in forms
                if q["id"] != state["first_form"] and [game, q["variant_key"]] != state.get("first_variant")
            ]
            forms = different if different or review else forms
        if forms:
            last = state.get("by_game", {}).get(game)
            pool[wid] = next((q for q in forms if q["id"] != last), forms[0])
    return pool


def priority(pool, history, ability, today, previous=()):
    groups = [[], [], [], []]
    for wid in pool:
        st = history.get(wid, {}).get(ability, {})
        if st.get("level") == "R0":
            groups[0].append((st["error_at"], wid))
        elif st.get("due") and st["due"] <= today:
            groups[1].append((st["due"], wid))
        elif not st.get("last_at"):
            groups[2].append((0, wid))
        else:
            groups[3].append(((wid in previous, st["last_at"]), wid))
    return [[w for _, w in sorted(group, key=lambda x: x[0])] for group in groups]


def select(pool, history, game, today, n, previous):
    wrong, due, new, rest = priority(pool, history, ABILITY[game], today, previous)
    revisit = wrong + due
    cutoff = n // 2
    return (revisit[:cutoff] + new + revisit[cutoff:] + rest)[:n]


def boss(unit, history, today):
    pools = [candidates(unit, history, k, "normal", today) for k in SLOTS]
    ordered = [sum(priority(pool, history, ABILITY[k], today), []) for k, pool in zip(SLOTS, pools)]

    def feasible(start, used):
        matched = {}

        def assign(slot, seen):
            for wid in ordered[slot]:
                if wid in used or wid in seen:
                    continue
                seen.add(wid)
                if wid not in matched or assign(matched[wid], seen):
                    matched[wid] = slot
                    return True
            return False

        return all(assign(slot, set()) for slot in range(start, len(SLOTS)))

    chosen = []
    used = set()
    for slot, options in enumerate(ordered):
        wid = next((w for w in options if w not in used and feasible(slot + 1, used | {w})), None)
        if wid is None:
            return []
        used.add(wid)
        chosen.append((wid, pools[slot][wid]))
    return chosen


def boards(pairs, game, difficulty, seed):
    """Each approved option's group identifies equivalent answers across the board."""
    if game not in CAPACITY:
        return []
    result, selected, groups, distractors = [], [], set(), {}
    rng = random.Random(seed)

    def finish():
        opts = [q["match"] for _, q in selected] + [next(iter(distractors.values()))]
        rng.shuffle(opts)
        result.append(
            dict(targets=[w for w, _ in selected], choices=[dict(id=o["group"], label=o["label"]) for o in opts])
        )

    for wid, q in pairs:
        group = q["match"]["group"]
        allowed = {d["group"]: d for d in q["distractors"] if d["group"] != group}
        common = {k: v for k, v in distractors.items() if k in allowed and k != group}
        if selected and (len(selected) >= CAPACITY[game][difficulty] or group in groups or not common):
            finish()
            selected, groups = [], set()
        distractors = common if selected else allowed
        selected.append((wid, q))
        groups.add(group)
    if selected:
        finish()
    return result


def grade(form, answer, played, board_choices=None):
    game, face = form["game"], form["face"]
    if game in ("G03", "G05"):
        value = answer.get("text")
        s.check(isinstance(value, str) and 0 < len(value) <= 80)
        if game == "G03" and form["difficulty"] != "hard":
            mask = face["mask"]
            s.check(len(value) == mask.count("_") and all(c.isalpha() for c in value))
            letters = iter(value)
            value = "".join(next(letters) if c == "_" else c for c in mask)
        value = norm(value, game == "G05")
        s.check(value)
        return value in [norm(a, game == "G05") for a in form["answers"]]
    if game == "G04":
        s.check(played, "AUDIO_NOT_PLAYED", 409)
    if game == "G08":
        ids = answer.get("ordered_ids", [])
        chunks = {item["id"]: item["label"] for item in face["chunks"]}
        s.check(len(ids) == len(chunks) and set(ids) == chunks.keys())
        labels = [chunks[i] for i in ids]
        return any(labels == [chunks[i] for i in seq] for seq in form["orders"])
    if game == "G07":
        meaning, evidence = answer.get("meaning_id"), answer.get("evidence_id")
        s.check(meaning in [x["id"] for x in face["meanings"]] and evidence in [x["id"] for x in face["evidence"]])
        return [meaning, evidence] == form["solution"]
    choice = answer.get("choice_id")
    options = board_choices if board_choices is not None else [x["id"] for x in face["choices"]]
    s.check(choice in options)
    return choice == (form["match"]["group"] if game in CAPACITY else form["solution"])
