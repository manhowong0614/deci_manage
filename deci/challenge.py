"""Standalone 24-game API. Round writes run under the authenticated learner's lock."""

from copy import deepcopy
import random

import click
from flask import current_app, g
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .accounts import money
from .api import endpoint
from .challenge_bank import DIFFICULTIES, GAMES, SPECIALTIES, allowed_choice, grade, grade_speech
from .challenge_release import mastery_inventory
from .challenge_progress import (
    access,
    authorize_unit,
    award_star,
    board_pool,
    due_list,
    edition,
    gates,
    metrics,
    milestones,
    passes,
    pool,
    progress,
    record_evidence,
    specialty_metrics,
    required_by_word,
    today,
    unlocked_successor,
)
from .textbook_map import focus_plan, map_payload, mastery_status
from .learning_activity import animal_attempts, animal_source, client_reward, revise_animal_event, stamp_event
from .training_levels import (
    FORM_PROFILES,
    TRAINING_LEVELS,
    WORD_TIERS,
    level_counts,
    level_for,
    level_options,
    tier_summary,
)

ROUND = "animal_round"
POINTER = "animal_pointer"
RULES_VERSION = "1.1"
PLAYABLE = {"active", "pending"}
SPEECH_RULES = {"speech_word", "speech_slots", "speech_features"}
RATING = {"correct", "incorrect"}
ACTIONS = {
    "play": {"media_id"},
    "answer": {"answer"},
    "reveal": set(),
    "record": {"recording_ref", "clip_id", "duration_ms", "audible"},
    "compare": set(),
    "defer": set(),
    "complete": {"clip_id"},
    "hint": set(),
}


def speech_judge():
    value = current_app.config.get("DECI_SPEECH_JUDGE")
    return value if callable(value) else None


def public_game(game):
    spec = GAMES[game]
    policy = "completion" if spec.rule == "echo" or (spec.rule in SPEECH_RULES and not speech_judge()) else "scored"
    return dict(
        id=game,
        title=spec.title,
        category=game[0],
        interaction=spec.rule,
        ability=spec.ability,
        exploration=spec.ability is None,
        scoring=policy,
        difficulty_profiles=dict(zip(DIFFICULTIES, FORM_PROFILES[game])),
    )


@endpoint("GET", "/training/games")
def games():
    return dict(rules_version=RULES_VERSION, items=[public_game(game) for game in GAMES])


@endpoint("GET", "/training/books/{id}/map")
def training_map(id):
    return map_payload(id)


def eligible(unit, progress_, game, difficulty, *, cold=False, review=False, word_tier="all"):
    forms = pool(unit, progress_, game, difficulty, cold=cold, review=review, word_tier=word_tier)
    return board_pool(forms) if GAMES[game].rule == "board" else forms


@endpoint("GET", "/training/books/{book_id}/units/{unit_id}")
def training_unit(book_id, unit_id):
    unit = access(book_id, unit_id)
    p = progress(book_id, unit_id)
    recommendation, _ = focus_plan(unit, p)
    word_tiers = {w["id"]: w["word_tier"] for w in unit["words"]}

    def by_tier(game, cold=False):
        matrix = {tier: {} for tier in WORD_TIERS}
        overall = {}
        constrain = board_pool if GAMES[game].rule == "board" else lambda forms: forms
        for difficulty in DIFFICULTIES:
            forms = pool(unit, p, game, difficulty, cold=cold)
            overall[difficulty] = len(constrain(forms))
            for tier in matrix:
                matrix[tier][difficulty] = len(
                    constrain({wid: f for wid, f in forms.items() if word_tiers[wid] == tier})
                )
        return overall, matrix

    entries = []
    for game in GAMES:
        entry = public_game(game)
        entry["counts"], entry["tier_counts"] = by_tier(game)
        entry["level_counts"] = level_counts(entry["tier_counts"])
        if game == "W03":
            entry["cold_counts"], entry["cold_tier_counts"] = by_tier(game, cold=True)
            entry["cold_level_counts"] = level_counts(entry["cold_tier_counts"])
        entry["available"] = bool(sum(entry["counts"].values()) or sum(entry.get("cold_counts", {}).values()))
        entries.append(entry)
    return dict(
        book_id=book_id,
        unit_id=unit_id,
        version=unit["version"],
        word_tiers=tier_summary(unit),
        levels=level_options(unit),
        games=entries,
        metrics=metrics(unit, p),
        specialties=specialty_metrics(unit, p),
        gates=gates(unit, p),
        mastery_coverage=mastery_inventory(unit, history=p["history"]),
        stars=milestones(book_id, unit_id, p),
        recommendation=recommendation,
        mastery=mastery_status(unit, p)[0],
        words=[{k: w[k] for k in ("id", "headword", "gloss_zh", "word_tier")} for w in unit["words"]],
    )


def read_round(id):
    r = s.get(ROUND, id)
    s.check(r, "NOT_FOUND", 404)
    if r["state"] == "active" and s.now() >= r["expires_at"]:
        r["state"] = "expired"
    if r["state"] in PLAYABLE:
        authorize_unit(r["book_id"], r["unit_id"])
    return r


def active():
    rid = s.get(POINTER, "active")
    if rid:
        r = read_round(rid)
        if r["state"] in PLAYABLE:
            return r
    return None


@endpoint("GET", "/training/home")
def training_home():
    r = active()
    return dict(last_unit=s.get(POINTER, "last"), active=view(r) if r else None, review=due_list())


@endpoint("GET", "/training/reviews")
def reviews():
    return due_list()


def board_for(items, rid):
    cards = []
    for item in items:
        form = item["form"]
        mapping = {}
        for choice in form["face"]["cards"]:
            cid = s.digest([rid, form["id"], choice["id"]])[:22]
            card = dict(choice, id=cid)
            if form["game"] == "R01":
                card["side"] = "en" if choice["id"] == form["answer"]["pair"][0] else "zh"
            cards.append(card)
            mapping[choice["id"]] = cid
        item["pair"] = [mapping[x] for x in form["answer"]["pair"]]
    random.Random(rid).shuffle(cards)
    if items[0]["form"]["game"] == "R01":
        difficulty = items[0]["form"]["difficulty"]
        if difficulty == "easy":
            cards.sort(key=lambda card: card["side"])
        elif difficulty == "hard":
            # Similar lengths and word shapes cluster without revealing any pair.
            cards.sort(key=lambda card: (len(card["label"]) // 2, card["label"].casefold()))
    return cards


def score(r):
    items = r["items"]
    n = len(items)
    correct = sum(i.get("first") == "correct" for i in items)
    incorrect = sum(i.get("first") == "incorrect" for i in items)
    completed = sum(i.get("completed", False) for i in items)
    review = sum(i["status"] == "pending_review" for i in items)
    unjudged = sum(i.get("first") == "unjudged" for i in items)
    assisted = sum(i.get("assisted", False) for i in items)
    scorable = correct + incorrect
    fully_judged = n and scorable == n and not review
    return dict(
        total=n,
        correct=correct,
        incorrect=incorrect,
        judged=scorable,
        completed=completed,
        pending_review=review,
        unjudged=unjudged,
        assisted=assisted,
        game_completed=completed == n,
        accuracy=round(100 * correct / n, 1) if fully_judged else None,
        passed=(5 * correct >= 4 * n if r["source"] == "mastery" else 3 * correct >= 2 * n) if fully_judged else None,
    )


def item_view(item, *, board=False, show=False):
    form = item["form"]
    out = dict(
        form_id=form["id"],
        status=item["status"],
        first=item.get("first"),
        assisted=item.get("assisted", False),
        completed=item.get("completed", False),
    )
    if item.get("last"):
        out["last"] = item["last"]
    if show and item.get("last_feedback"):
        out["last_feedback"] = item["last_feedback"]
    if board:
        return out
    if show:
        face = deepcopy(form["face"])
        # Do not expose later-station choices or earlier materials of an assisted exercise.
        if form["game"] == "H01":
            phase = item.get("phase", 0)
            media = ("first", "second")[phase]
            face = dict(prompt=face["prompt"], choices=face["stations"][phase], media={media: face["media"][media]})
        elif form["game"] == "W03" and item.get("phase"):
            del face["choices"]
        elif (
            form["game"] == "S01"
            and form["difficulty"] == "normal"
            and (form["variant_key"] == "bundled-word-voice" or form["variant_key"].startswith("textbook-depth-audio-1-"))
            and "sample" not in item["played"]
        ):
            face["prompt"] = "先听范音，再跟读并对比。"
        out.update(
            face=face,
            phase=item.get("phase", 0),
            played=item["played"],
            speech_attempts=item.get("speech_attempts", 0),
            last=item.get("last"),
        )
        if "hint_letter" in item:
            out["hint_letter"] = item["hint_letter"]
        if "phase_first" in item:
            out["phase_first"] = item["phase_first"]
        if form["game"] == "S01":
            out.update(
                clips=list(item.get("clips", {})),
                compared=item.get("compared", False),
                kept_clip_id=item.get("kept_clip_id"),
            )
        if item["status"] in ("done", "revealed"):
            out["feedback"] = form["feedback"]
            if GAMES[form["game"]].rule not in SPEECH_RULES | {"echo"}:
                out["solution"] = form["answer"]
    return out


def view(r):
    board = "cards" in r
    current = next((i for i in r["items"] if i["status"] == "open"), None)
    feedback = r.get("shown_form")
    public = {
        k: r[k]
        for k in (
            "id",
            "book_id",
            "unit_id",
            "version",
            "rules_version",
            "game",
            "difficulty",
            "source",
            "state",
            "created_at",
            "expires_at",
            "scoring",
        )
    }
    public.update(
        actual_count=len(r["items"]),
        requested_count=r.get("count", len(r["items"])),
        word_tier=r.get("word_tier", "all"),
        has_support=any(i["form"].get("support_words") for i in r["items"]),
        cold=r["cold"],
        current_form_id=current["form"]["id"] if current and not board else None,
        items=[item_view(i, board=board, show=i is current or i["form"]["id"] == feedback) for i in r["items"]],
        score=score(r),
        result=r.get("receipt"),
        newly_unlocked=r.get("unlocked_unit"),
        first_pass="pending" if r.get("new_clear") and not r.get("receipt") else None,
    )
    if level := level_for(public["word_tier"], public["difficulty"]):
        public["level"] = level
    if board:
        cleared = [cid for i in r["items"] if i.get("completed") for cid in i["pair"]]
        public["board"] = dict(cards=r["cards"], cleared_card_ids=cleared, path_progress=len(cleared) // 2)
        if r["game"] == "R03":
            public["board"]["dimensions"] = list(
                dict.fromkeys(i["form"]["face"]["dimension"] for i in r["items"] if i["form"]["face"].get("dimension"))
            )
    return public


@endpoint("GET", "/training/rounds/{id}")
def training_round(id):
    return view(read_round(id))


def round_forms(body):
    source = body.get("source", "unit")
    word_tier = body.get("word_tier", "all")
    level = body.get("level")
    if level is not None:
        s.check(source == "unit" and level in TRAINING_LEVELS and not ({"word_tier", "difficulty"} & body.keys()))
    if source in ("map", "mastery"):
        s.check(set(body) == {"source", "book_id", "unit_id"})
        book, unit = body["book_id"], body["unit_id"]
        content = access(book, unit)
        planner = focus_plan if source == "map" else mastery_status
        plan, pairs = planner(content, progress(book, unit))
        s.check(pairs, "EMPTY_POOL", 409, recommendation=plan)
        form = pairs[0][1]
        return content, form["game"], form["difficulty"], bool(form["face"].get("cold")), len(pairs), pairs, "all"
    if source == "unit":
        s.check(not ("previous_id" in body or "revision" in body))
        book, unit, game = body.get("book_id"), body.get("unit_id"), body.get("game")
        difficulty, cold = body.get("difficulty", "normal"), body.get("cold", False)
        if level is not None:
            _, word_tier, difficulty = TRAINING_LEVELS[level]
        count = body.get("count", 5)
    elif source == "review":
        s.check("previous_id" not in body and not ({"count", "cold", "word_tier"} & body.keys()))
        listing = due_list()
        s.check(body.get("revision") == listing["revision"], "REVIEW_CHANGED", 409)
        s.check(bool(body.get("book_id")) == bool(body.get("unit_id")))
        group = next(
            (
                q
                for q in listing["units"]
                if q["available"]
                and (not body.get("book_id") or (q["book_id"], q["unit_id"]) == (body["book_id"], body["unit_id"]))
                and any(
                    (not body.get("game") or m["game"] == body["game"])
                    and (not body.get("difficulty") or m["difficulty"] == body["difficulty"])
                    for m in q["modes"]
                )
            ),
            None,
        )
        s.check(group, "NOT_DUE", 409)
        mode = next(
            m
            for m in group["modes"]
            if (not body.get("game") or m["game"] == body["game"])
            and (not body.get("difficulty") or m["difficulty"] == body["difficulty"])
        )
        book, unit, game, difficulty = group["book_id"], group["unit_id"], mode["game"], mode["difficulty"]
        cold, count = game == "W03", 10
    else:
        s.check("previous_id" in body and not (set(body) - {"source", "previous_id"}))
        previous = read_round(body["previous_id"])
        word_tier = previous.get("word_tier", "all")
        s.check(previous["state"] == "settled", "WRONG_STATE", 409)
        s.check(previous["source"] != "mastery", "WRONG_STATE", 409)
        book, unit, game, difficulty, cold, count = (
            previous[k] for k in ("book_id", "unit_id", "game", "difficulty", "cold", "count")
        )
    s.check(book and unit and game in GAMES and (not cold or game == "W03"))
    content = access(book, unit)
    p = progress(book, unit)
    forms = eligible(content, p, game, difficulty, cold=cold, review=source == "review", word_tier=word_tier)
    if source in ("repeat", "mistakes"):
        available = {f["id"]: f for w in content["words"] for f in w["forms"] if f.get("available", True)}
        pairs = []
        for item in previous["items"]:
            if source == "mistakes" and (item.get("first") != "incorrect" or item.get("first_assisted")):
                continue
            wid = item["word_id"]
            if source == "repeat":
                form = available.get(item["form"]["id"])
                s.check(form and form == item["form"], "GROUP_UNAVAILABLE", 409)
            else:
                form = forms.get(wid)
                if not form:
                    continue
            pairs.append((wid, form))
        if GAMES[game].rule == "board":
            pairs = list(board_pool(dict(pairs)).items())
    else:
        pairs = list(forms.items())[: count or len(forms)]
    s.check(pairs, "EMPTY_POOL", 409)
    return content, game, difficulty, cold, count, pairs, word_tier


@endpoint("POST", "/training/rounds")
def start_training(body):
    prior = active()
    s.check(not prior, "ACTIVE_ROUND", 409, round_id=prior["id"] if prior else None)
    content, game, difficulty, cold, count, pairs, word_tier = round_forms(body)
    rid, now = s.uid(), s.now()
    items = [dict(word_id=wid, form=deepcopy(f), status="open", played=[]) for wid, f in pairs]
    r = dict(
        id=rid,
        book_id=content["book_id"],
        unit_id=content["unit_id"],
        version=content["version"],
        rules_version=RULES_VERSION,
        game=game,
        difficulty=difficulty,
        word_tier=word_tier,
        cold=cold,
        count=count,
        source=body.get("source", "unit"),
        state="active",
        created_at=now,
        expires_at=now + 86400,
        scoring=public_game(game)["scoring"],
        items=items,
        submissions=0,
    )
    if GAMES[game].rule == "board":
        r["cards"] = board_for(items, rid)
    s.put(ROUND, rid, r)
    s.put(POINTER, "active", rid)
    s.put(POINTER, "last", dict(book_id=r["book_id"], unit_id=r["unit_id"]))
    from .catalog import catalog_book

    meta = catalog_book(r["book_id"])
    s.put("map_position", [r["book_id"], meta["version"]], dict(unit_id=r["unit_id"]))
    if r["source"] == "mastery":
        key = [r["book_id"], r["unit_id"]]
        seen = set(s.get("map_mastery_seen", key, []))
        s.put("map_mastery_seen", key, sorted(seen | {form["id"] for _, form in pairs}))
    return view(r)


def first_verdict(r, item, verdict):
    if "first" in item:
        return
    item.update(first=verdict, submitted_at=s.now(), first_assisted=item.get("assisted", False))
    if verdict in RATING:
        record_evidence(r, item, verdict)


def mark(item, verdict):
    item["last"] = verdict
    if verdict in ("correct", "completed"):
        item.update(status="done", completed=True)
    elif verdict in ("pending_review", "unjudged"):
        item["status"] = verdict
        if verdict == "pending_review":
            item["completed"] = True


def only_keys(body, *expected):
    s.check(set(body) == set(expected))


def handle_board(r, body):
    only_keys(body, "ids")
    ids = body["ids"]
    s.check(len(ids) == 2 and len(set(ids)) == 2)
    available = {c["id"] for c in r["cards"]}
    cleared = {cid for i in r["items"] if i["status"] == "done" for cid in i["pair"]}
    s.check(set(ids) <= available - cleared)
    usable = [i for i in r["items"] if i["status"] == "open"]
    if r["game"] == "R01":
        # Invalid: Chinese first, or a second English card instead of a gloss.
        item = next((i for i in usable if i["pair"][0] == ids[0]), None)
        s.check(item and any(i["pair"][1] == ids[1] for i in usable))
    else:
        item = next((i for i in usable if ids[0] in i["pair"]), None)
        if not item:
            item = next((i for i in usable if ids[1] in i["pair"]), None)
        s.check(item)
    verdict = "correct" if set(ids) == set(item["pair"]) else "incorrect"
    first_verdict(r, item, verdict)
    mark(item, verdict)
    return item, verdict


def play(item, media_id):
    form = item["form"]
    spec = GAMES[form["game"]]
    allowed = spec.media
    if spec.rule == "stations":
        allowed = (spec.media[item.get("phase", 0)],)
    s.check(media_id in allowed)
    if media_id not in item["played"]:
        item["played"].append(media_id)
    return "played"


def require_played(item, *media):
    s.check(set(media) <= set(item["played"]), "AUDIO_NOT_PLAYED", 409)


def handle_phase(r, item, answer):
    form = item["form"]
    face, key = form["face"], form["answer"]
    phase = item.get("phase", 0)
    phases = item.setdefault("phase_first", {})
    if form["game"] == "H01":
        only_keys(answer, "choice_id")
        require_played(item, ("first", "second")[phase])
        correct = allowed_choice(answer["choice_id"], face["stations"][phase]) == key["stations"][phase]
    elif phase == 0:
        only_keys(answer, "choice_id")
        correct = allowed_choice(answer["choice_id"], face["choices"]) == key["choice"]
    else:
        only_keys(answer, "text")
        correct = grade(form, answer) == "correct"
    phases.setdefault(str(phase), correct)
    if phase == 0:
        if correct:
            item["phase"] = 1
        item["last"] = "stage_completed" if correct else "incorrect"
        return item["last"]
    first_verdict(r, item, "correct" if all(phases.values()) else "incorrect")
    verdict = "correct" if correct else "incorrect"
    mark(item, verdict)
    return verdict


def answer_item(r, item, payload):
    form = item["form"]
    spec = GAMES[form["game"]]
    if spec.rule == "stations" or (spec.rule == "collocation" and not form["face"].get("cold")):
        return handle_phase(r, item, payload)
    allowed = {
        "choice": ("choice_id",),
        "fields": ("fields",),
        "open_fields": ("fields",),
        "order": ("ids",),
        "slots": ("scenes",),
        "spelling": ("text",),
        "open_text": ("text",),
        "collocation": ("text",),
    }
    if spec.rule == "interval":
        only_keys(payload, "choice_id" if "choice_id" in payload else "bounds")
    else:
        s.check(spec.rule in allowed)
        only_keys(payload, *allowed[spec.rule])
    require_played(item, *spec.media)
    verdict = grade(form, payload)
    item.pop("field_feedback", None)
    if verdict == "incorrect" and spec.rule == "fields":
        candidates = form["answer"]["combinations"]
        values = payload["fields"]
        # Pinpoint the parts that differ from the closest reviewed combination.
        closest = max(candidates, key=lambda combo: sum(values[k] == combo[k] for k in values))
        item["field_feedback"] = [k for k in values if values[k] != closest[k]]
    first_verdict(r, item, verdict)
    if verdict == "pending_review":
        item["review_answer"] = payload
        s.put(
            "animal_review",
            [r["id"], form["id"]],
            dict(round_id=r["id"], form_id=form["id"], game=form["game"], submitted_at=s.now()),
        )
    mark(item, verdict)
    return verdict


def handle_recording(r, item, body):
    spec = GAMES[r["game"]]
    if spec.rule == "echo":
        s.check("recording_ref" not in body)
        clip = body.get("clip_id")
        duration = body.get("duration_ms", 0)
        s.check(clip and clip.strip() and body.get("audible") is True and 300 <= duration <= 8000)
        clips = item.setdefault("clips", {})
        s.check(len(clips) < 2 and clip not in clips)
        clips[clip] = duration
        return "recorded"
    s.check(spec.rule in SPEECH_RULES)
    require_played(item, *spec.media)
    if r["scoring"] == "completion":
        s.check(
            "recording_ref" not in body
            and body.get("clip_id")
            and body.get("audible") is True
            and 300 <= body.get("duration_ms", 0) <= 30000
        )
        mark(item, "completed")
        return "completed"
    ref = body.get("recording_ref")
    judge = speech_judge()
    s.check(ref and set(body) == {"recording_ref"})
    s.check(judge, "SPEECH_UNAVAILABLE", 503)
    refs = item.setdefault("recording_hashes", [])
    ref_hash = s.digest(ref)
    s.check(ref_hash not in refs)
    try:
        recognition = judge(learner=g.owner, round_id=r["id"], form_id=item["form"]["id"], reference=ref)
    except (OSError, ValueError):
        recognition = None
    verdict = grade_speech(item["form"], recognition)
    refs.append(ref_hash)
    item["speech_attempts"] = len(refs)
    if verdict == "unjudged" and len(refs) < 3:
        item["last"] = verdict
        return verdict
    first_verdict(r, item, verdict)
    if verdict == "incorrect" and len(refs) >= 3:
        item.update(status="revealed", assisted=True)
    mark(item, verdict)
    return verdict


def handle_action(r, item, action, fields):
    spec = GAMES[r["game"]]
    if action == "play":
        only_keys(fields, "media_id")
        return play(item, fields["media_id"])
    if action == "answer":
        only_keys(fields, "answer")
        return answer_item(r, item, fields["answer"])
    if action == "record":
        return handle_recording(r, item, fields)
    if action == "hint":
        only_keys(fields)
        s.check(r["game"] in ("W01", "W02") and "first" not in item)
        require_played(item, *spec.media)
        form = item["form"]
        answer = form["answer"]["accepted"][0]
        mask = form["face"].get("mask", "_" * len(answer))
        position = next((i for i, ch in enumerate(mask) if ch == "_" and answer[i].isalpha()), None)
        s.check(position is not None)
        item.update(assisted=True, hint_letter=dict(index=position, letter=answer[position]))
        return "hint"
    if action == "compare":
        only_keys(fields)
        s.check(spec.rule == "echo" and item.get("clips"))
        require_played(item, "sample")
        item["compared"] = True
        return "compared"
    if action == "complete":
        only_keys(fields, "clip_id")
        clips = item.get("clips", {})
        s.check(spec.rule == "echo" and len(clips) == 2 and item.get("compared") and fields["clip_id"] in clips)
        item["kept_clip_id"] = fields["clip_id"]
        mark(item, "completed")
        return "completed"
    only_keys(fields)
    if action == "defer":
        s.check(spec.rule in SPEECH_RULES and item.get("last") == "unjudged")
        first_verdict(r, item, "unjudged")
        mark(item, "unjudged")
        return "unjudged"
    s.check(action == "reveal" and spec.rule not in SPEECH_RULES | {"echo"})
    item.update(status="revealed", assisted=True, completed=True, last="revealed")
    return "revealed"


def refresh_state(r):
    if r["state"] == "active" and all(i["status"] != "open" for i in r["items"]):
        r["state"] = "pending"


@endpoint("POST", "/training/rounds/{id}/actions")
def training_action(body, id):
    r = read_round(id)
    sid = body["submission_id"]
    token = [id, sid]
    fingerprint = s.digest(body)
    previous = s.get("animal_submission", token)
    if previous:
        s.check(previous["hash"] == fingerprint, "KEY_REUSED", 409)
        return dict(feedback=previous["feedback"], round=view(r))
    s.check(r["state"] == "active", "WRONG_STATE", 409, state=r["state"])
    # Limit total attempts without counting rejected operations or retransmissions.
    s.check(r["submissions"] < 10000, "WRONG_STATE", 409)
    action = body["action"]
    if r["source"] == "mastery":
        s.check(action == "answer")
    fields = {k: v for k, v in body.items() if k not in ("action", "submission_id", "form_id")}
    if "cards" in r:
        s.check(action == "answer" and "form_id" not in body)
        only_keys(fields, "answer")
        item, verdict = handle_board(r, fields["answer"])
    else:
        item = next(i for i in r["items"] if i["status"] == "open")
        s.check(body.get("form_id") == item["form"]["id"], "WRONG_STATE", 409)
        s.check(set(fields) <= ACTIONS[action])
        verdict = handle_action(r, item, action, fields)
        if r["source"] == "mastery":
            s.check(verdict in RATING)
            item.update(status="done", completed=True)
    r["shown_form"] = item["form"]["id"]
    refresh_state(r)
    feedback = dict(form_id=item["form"]["id"], verdict=verdict, status=item["status"], first=item.get("first"))
    if verdict == "incorrect" and item.get("field_feedback"):
        feedback["incorrect_fields"] = item["field_feedback"]
    if action == "hint":
        feedback["hint_letter"] = item["hint_letter"]
    if action == "answer" and r["game"] == "H04":
        form = item["form"]
        answer = fields["answer"]
        selection = answer.get("bounds") or next(
            c["bounds"] for c in form["face"]["segments"] if c["id"] == answer["choice_id"]
        )
        feedback["intervals"] = dict(selection=selection, target=form["answer"]["target"])
    if action == "answer" and r["game"] == "R07":
        feedback["equivalent_choice_ids"] = item["form"]["answer"]["choices"]
        feedback["explanation"] = item["form"]["feedback"]
    if item["status"] == "done" or action == "reveal":
        feedback["explanation"] = item["form"]["feedback"]
        if r["source"] != "mastery" and r["game"] in ("W01", "W02"):
            key = [r["book_id"], r["unit_id"]]
            shown = s.get("map_answer_exposure", key, {})
            s.put("map_answer_exposure", key, shown | {item["word_id"]: s.now()})
    item["last_feedback"] = feedback
    r["submissions"] += 1
    s.put(ROUND, id, r)
    s.put("animal_submission", token, dict(hash=fingerprint, feedback=feedback))
    return dict(feedback=feedback, round=view(r))


@endpoint("POST", "/training/rounds/{id}/abandon")
def abandon_training(body, id):
    r = read_round(id)
    s.check(r["state"] in ("active", "abandoned", "expired"), "WRONG_STATE", 409)
    if r["state"] == "active":
        r["state"] = "abandoned"
        s.put(ROUND, id, r)
    return view(r)


def rewards(r):
    b, u = r["book_id"], r["unit_id"]
    eligible = [i for i in r["items"] if i.get("evidence") and i["first"] in RATING]
    if not eligible:
        return dict(coins=0, base_coins=0, plus_bonus=0, xp=0, first_coins=0, first_xp=0)
    p = progress(b, u)
    day = today()
    daily = s.get("training_daily", day, dict(coins=0, xp=0))
    attempts = correct = 0
    for item in eligible:
        key = [day, b, u, item["word_id"], item["evidence"]]
        claim = s.get("training_claim", key, dict(attempt=False, correct=False))
        attempts += not claim["attempt"]
        correct += item["first"] == "correct" and not claim["correct"]
        s.put("training_claim", key, dict(attempt=True, correct=claim["correct"] or item["first"] == "correct"))
    coins = min(4 + 2 * correct, max(0, 100 - daily["coins"])) if attempts or correct else 0
    xp = min(6 + 3 * correct, max(0, 150 - daily["xp"])) if attempts or correct else 0
    s.put("training_daily", day, dict(coins=daily["coins"] + coins, xp=daily["xp"] + xp))
    requirements = required_by_word(edition(b, u))
    first = p["clear"] == "pending" and any(i["evidence"] in requirements.get(i["word_id"], []) for i in eligible)
    bonus_coins, bonus_xp = (20, 30) if first else (0, 0)
    if first:
        p["clear"] = "paid"
        s.put("unit_progress", [b, u], p)
    profile = s.profile()
    plus_bonus = coins if profile["member_until"] > s.now() else 0
    money(profile, coins + bonus_coins, "training:" + r["id"])
    money(profile, plus_bonus, "plus/training:" + r["id"])
    profile["xp"] += xp + bonus_xp
    s.save_profile(profile)
    return dict(coins=coins + plus_bonus, base_coins=coins, plus_bonus=plus_bonus,
                xp=xp, first_coins=bonus_coins, first_xp=bonus_xp)


def receipt(r, payment):
    book, unit = r["book_id"], r["unit_id"]
    content = edition(book, unit)
    p = progress(book, unit)
    next_unit = unlocked_successor(book, unit) if p["clear"] else None
    supporting = {}
    for item in r["items"]:
        for word in item["form"].get("support_words", []):
            key = (word["headword"], word["gloss_zh"], word["source"], word["role"])
            supporting[key] = dict(word, id=s.digest(key)[:22])
    return dict(
        round_id=r["id"],
        **score(r),
        **payment,
        metrics=metrics(content, p),
        specialties=specialty_metrics(content, p),
        gates=gates(content, p),
        stars=milestones(book, unit, p),
        next_unit=next_unit,
        newly_unlocked=r.get("unlocked_unit"),
        first_pass=p["clear"],
        support_words=list(supporting.values()),
    )


@endpoint("POST", "/training/rounds/{id}/settle")
def settle_training(body, id):
    r = read_round(id)
    if r["state"] == "settled":
        return r["receipt"]
    s.check(r["state"] == "pending", "WRONG_STATE", 409)
    book, unit = r["book_id"], r["unit_id"]
    p = progress(book, unit)
    if r["source"] == "mastery":
        result = score(r)
        if p["clear"] and passes(gates(edition(book, unit), p)) and result["passed"]:
            award_star(book, unit, 3, id, p)
    elif any(i.get("first") in RATING and not i.get("first_assisted") for i in r["items"]):
        award_star(book, unit, 1, id, p)
    if (
        r["source"] != "mastery"
        and not s.get("station_eligible", "textbook")
        and any(i.get("evidence") and i.get("first") in RATING and not i.get("first_assisted") for i in r["items"])
    ):
        s.put("station_eligible", "textbook", dict(round_id=id, at=s.now()))
    payment = rewards(r)
    at = s.now()
    profile = s.profile()
    check_in = stamp_event(profile, animal_source(r), id, at, **animal_attempts(r))
    if check_in:
        s.save_profile(profile)
    summary = receipt(r, payment)
    summary.update(check_in=check_in, wallet=client_reward(profile, payment["coins"] + payment["first_coins"]))
    r.update(state="settled", settled_at=at, receipt=summary)
    s.put(ROUND, id, r)
    return r["receipt"]


def reviewed_item(r, form_id):
    item = next((i for i in r["items"] if i["form"]["id"] == form_id and i["status"] == "pending_review"), None)
    s.check(item, "NOT_FOUND", 404)
    return item


def resolve_review(r, item, verdict):
    s.check(verdict in RATING)
    item.pop("review_answer")
    form_id = item["form"]["id"]
    queued = s.row("animal_review", [r["id"], form_id])
    if queued is not None:
        db.session.delete(queued)
    item.update(last=verdict, status="done" if verdict == "correct" else "reviewed", completed=True)
    if item["first"] == "pending_review":
        item["first"] = verdict
        record_evidence(r, item, verdict)
    s.log_event("animal_reviewed", round_id=r["id"], form_id=form_id, verdict=verdict)
    if r["state"] == "settled":
        # The receipt updates its grading summary after review, but an issued payment never changes.
        payment = {key: r["receipt"][key] for key in ("coins", "base_coins", "plus_bonus", "xp", "first_coins", "first_xp")
                   if key in r["receipt"]}
        r["receipt"] = dict(r["receipt"], **receipt(r, payment))
        revise_animal_event(r)
    refresh_state(r)
    s.put(ROUND, r["id"], r)


@click.command("deci-list-answer-reviews")
@click.argument("learner_id", type=int)
@with_appcontext
def list_answer_reviews(learner_id):
    """List pending open answers for one learner."""
    pending = s.records("animal_review", owner=f"learner:{learner_id}")
    for item in sorted(pending, key=lambda item: item["submitted_at"]):
        click.echo(f"{item['round_id']} {item['form_id']} {item['game']}")


@click.command("deci-review-answer")
@click.argument("learner_id", type=int)
@click.argument("round_id")
@click.argument("form_id")
@click.option("--verdict", type=click.Choice(["correct", "incorrect"]))
@with_appcontext
def review_answer(learner_id, round_id, form_id, verdict):
    """Inspect or adjudicate a learner's flagged open-text answer."""
    owner = f"learner:{learner_id}"
    g.owner = owner
    if verdict:
        s.lock(owner)
    try:
        r = read_round(round_id)
        item = reviewed_item(r, form_id)
    except s.Failure as exc:
        raise click.ClickException("回合不存在或作答已复核") from exc
    if not verdict:
        click.echo(dict(face=item["form"]["face"], submitted=item["review_answer"], rules=item["form"]["answer"]))
        return
    resolve_review(r, item, verdict)
    db.session.commit()
    click.echo("已完成复核")
