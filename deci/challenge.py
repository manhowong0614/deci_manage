"""Standalone 24-game API. Round writes run under the authenticated learner's lock."""

from copy import deepcopy
import random

import click
from flask import g
from flask.cli import with_appcontext

from ext import db
from . import store as s
from . import chapter_route, shop_goods, unit_practice
from .spaced_cards import note_training
from .accounts import money
from .api import endpoint
from .challenge_bank import GAMES, SPECIALTIES, allowed_choice, grade, grade_speech
from .challenge_progress import (
    access,
    award_star,
    board_pool,
    due_list,
    edition,
    gates,
    metrics,
    milestones,
    passes,
    progress,
    record_evidence,
    specialty_metrics,
    required_by_word,
    today,
    unlocked_successor,
)
from .textbook_map import focus_plan, mastery_status, remember_visible_mastery_form
from .learning_activity import animal_attempts, animal_source, client_reward, revise_animal_event, stamp_event
from .training_catalog import RULES_VERSION, SPEECH_RULES, public_game, speech_judge
from .training_levels import TRAINING_LEVELS, level_for
from .training_round_state import POINTER, ROUND, abandon, active, catalog_block, owned_round, read_round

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
    "tool_hint": set(),
}


def hint_positions(item):
    form = item["form"]
    answer = form["answer"]["accepted"][0]
    mask = form["face"].get("mask", "_" * len(answer))
    return [(i, ch) for i, ch in enumerate(answer) if i < len(mask) and mask[i] == "_" and ch.isalpha()]


def can_use_spelling_card(r, item):
    return (
        r["source"] == "free"
        and r["game"] in ("W01", "W02")
        and item is not None
        and item.get("first") is None
        and not item.get("tool_hint_letter")
        and all(key in item["played"] for key in GAMES[r["game"]].media)
        and len(hint_positions(item)) >= 3
    )


@endpoint("GET", "/training/home")
def training_home():
    r = active()
    return dict(last_unit=s.get(POINTER, "last"), active=view(r) if r else None, review=due_list())


@endpoint("GET", "/training/reviews")
def reviews():
    return due_list()


def board_for(items, rid, *, whole_unit=False):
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
        difficulty = "normal" if whole_unit else items[0]["form"]["difficulty"]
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
        if "tool_hint_letter" in item:
            out["tool_hint_letter"] = item["tool_hint_letter"]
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
    if r.get("whole_unit"):
        public["whole_unit"] = True
    if r.get("free_practice"):
        public["free_practice"] = True
    if r.get("route_step"):
        public["route_step"] = r["route_step"]
    if r.get("closed_by_catalog"):
        return dict(public, current_form_id=None, items=[])
    if r["state"] == "active" and can_use_spelling_card(r, current):
        public["spelling_card_count"] = shop_goods.spelling_stock()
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
    free = source == "free"
    word_tier = body.get("word_tier", "all")
    level = body.get("level")
    if free:
        s.check(not ({"level", "word_tier", "difficulty"} & body.keys()))
    whole_unit = source in ("unit", "free") and level is None and word_tier == "all" and "difficulty" not in body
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
        return content, form["game"], form["difficulty"], bool(form["face"].get("cold")), len(pairs), pairs, "all", False, False, plan.get("route_step")
    if source in ("unit", "free"):
        s.check(not ("previous_id" in body or "revision" in body))
        book, unit, game = body.get("book_id"), body.get("unit_id"), body.get("game")
        difficulty, cold = body.get("difficulty", "normal"), body.get("cold", False)
        if level is not None:
            _, word_tier, difficulty = TRAINING_LEVELS[level]
        count = (body.get("count") or unit_practice.TARGET) if whole_unit else body.get("count", 5)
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
        whole_unit = previous.get("whole_unit", False)
        free = previous.get("free_practice", False)
        s.check(previous["state"] == "settled", "WRONG_STATE", 409)
        s.check(previous["source"] != "mastery", "WRONG_STATE", 409)
        book, unit, game, difficulty, cold, count = (
            previous[k] for k in ("book_id", "unit_id", "game", "difficulty", "cold", "count")
        )
    s.check(book and unit and game in GAMES and (not cold or game == "W03"))
    content = access(book, unit, free_practice=free)
    p = progress(book, unit, free_practice=free)
    if whole_unit:
        order = unit_practice.rotations(book, unit, free_practice=free).get(game, ())
        mode = body.get("cold") if source in ("unit", "free") else None if source == "continue" else cold
        practice, forms = unit_practice.plan(content, p, game, order, count=count, cold=mode)
        if source in ("unit", "free", "continue"):
            s.check(practice["count"], "EMPTY_POOL", 409, practice=practice)
            cold = practice["cold"]
    else:
        forms = unit_practice.eligible(content, p, game, difficulty, cold=cold,
                                       review=source == "review", word_tier=word_tier)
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
    if whole_unit:
        difficulties = {form["difficulty"] for _, form in pairs}
        difficulty = next(iter(difficulties)) if len(difficulties) == 1 else "normal"
    return content, game, difficulty, cold, count, pairs, word_tier, whole_unit, free, None


@endpoint("POST", "/training/rounds")
def start_training(body):
    prior = active(retire_withdrawn=True)
    s.check(not prior, "ACTIVE_ROUND", 409, round_id=prior["id"] if prior else None)
    content, game, difficulty, cold, count, pairs, word_tier, whole_unit, free, route_step = round_forms(body)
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
    if whole_unit:
        r["whole_unit"] = True
    if free:
        r["free_practice"] = True
    if route_step:
        r["route_step"] = route_step
    if GAMES[game].rule == "board":
        r["cards"] = board_for(items, rid, whole_unit=whole_unit)
    s.put(ROUND, rid, r)
    s.put(POINTER, "active", rid)
    if not free:
        s.put(POINTER, "last", dict(book_id=r["book_id"], unit_id=r["unit_id"]))
        from .catalog import catalog_book

        meta = catalog_book(r["book_id"])
        s.put("map_position", [r["book_id"], meta["version"]], dict(unit_id=r["unit_id"]))
    remember_visible_mastery_form(r)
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
    if action in ("hint", "tool_hint"):
        only_keys(fields)
        s.check(r["game"] in ("W01", "W02") and "first" not in item)
        require_played(item, *spec.media)
        positions = hint_positions(item)
        s.check(positions)
        if action == "tool_hint":
            s.check(can_use_spelling_card(r, item), "TOOL_UNAVAILABLE", 409)
            shop_goods.spend_spelling_card()
            extra, letter = positions[1]
            item["tool_hint_letter"] = dict(index=extra, letter=letter)
        position, letter = positions[0]
        item.update(assisted=True, hint_letter=dict(index=position, letter=letter))
        return action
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
    no_help = r["source"] == "mastery" or r.get("route_step", {}).get("phase") == "challenge"
    if no_help:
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
        if no_help:
            s.check(verdict in RATING)
            item.update(status="done", completed=True)
    r["shown_form"] = item["form"]["id"]
    refresh_state(r)
    remember_visible_mastery_form(r)
    feedback = dict(form_id=item["form"]["id"], verdict=verdict, status=item["status"], first=item.get("first"))
    if verdict == "incorrect" and item.get("field_feedback"):
        feedback["incorrect_fields"] = item["field_feedback"]
    if action in ("hint", "tool_hint"):
        feedback["hint_letter"] = item["hint_letter"]
    if action == "tool_hint":
        feedback["tool_hint_letter"] = item["tool_hint_letter"]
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
    r = owned_round(id)
    withdrawn = bool(catalog_block(r))
    s.check(withdrawn or r["state"] in ("active", "abandoned", "expired"), "WRONG_STATE", 409)
    if withdrawn or r["state"] == "active":
        abandon(r, withdrawn=withdrawn)
    return view(r)


def rewards(r):
    b, u = r["book_id"], r["unit_id"]
    eligible = [i for i in r["items"] if i.get("evidence") and i["first"] in RATING]
    if not eligible:
        return dict(coins=0, base_coins=0, plus_bonus=0, xp=0, first_coins=0, first_xp=0)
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
    first = False
    if not r.get("free_practice"):
        p = progress(b, u)
        if p["clear"] == "pending":
            requirements = required_by_word(edition(b, u))
            first = any(i["evidence"] in requirements.get(i["word_id"], []) for i in eligible)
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


def receipt(r, payment, content):
    book, unit = r["book_id"], r["unit_id"]
    free = r.get("free_practice", False)
    p = progress(book, unit, free_practice=free)
    supporting = {}
    for item in r["items"]:
        for word in item["form"].get("support_words", []):
            key = (word["headword"], word["gloss_zh"], word["source"], word["role"])
            supporting[key] = dict(word, id=s.digest(key)[:22])
    summary = dict(
        round_id=r["id"],
        **score(r),
        **payment,
        metrics=metrics(content, p),
        support_words=list(supporting.values()),
    )
    if free:
        return dict(summary, free_practice=True)
    if r.get("route_result"):
        summary['route_result'] = r['route_result']
    return dict(summary, specialties=specialty_metrics(content, p), gates=gates(content, p),
                stars=milestones(book, unit, p),
                next_unit=unlocked_successor(book, unit) if p["clear"] else None,
                newly_unlocked=r.get("unlocked_unit"), first_pass=p["clear"])


@endpoint("POST", "/training/rounds/{id}/settle")
def settle_training(body, id):
    r = read_round(id)
    if r["state"] == "settled":
        return r["receipt"]
    s.check(r["state"] == "pending", "WRONG_STATE", 409)
    book, unit = r["book_id"], r["unit_id"]
    content = edition(book, unit)
    if r["source"] == "mastery":
        p = progress(book, unit)
        result = score(r)
        if p["clear"] and passes(gates(edition(book, unit), p)) and result["passed"]:
            award_star(book, unit, 3, id, p)
    elif r.get("route_step"):
        r['route_result'] = chapter_route.settle(content, r)
    elif not chapter_route.stages(content) and not r.get("free_practice") and any(i.get("first") in RATING and not i.get("first_assisted") for i in r["items"]):
        award_star(book, unit, 1, id, progress(book, unit))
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
    note_training(r, content)
    summary = receipt(r, payment, content)
    summary.update(check_in=check_in, wallet=client_reward(profile, payment["coins"] + payment["first_coins"]))
    unit_practice.remember(r)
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
    first_review = item["first"] == "pending_review"
    if first_review:
        item["first"] = verdict
        record_evidence(r, item, verdict)
    s.log_event("animal_reviewed", round_id=r["id"], form_id=form_id, verdict=verdict)
    if r["state"] == "settled":
        # The receipt updates its grading summary after review, but an issued payment never changes.
        payment = {key: r["receipt"][key] for key in ("coins", "base_coins", "plus_bonus", "xp", "first_coins", "first_xp")
                   if key in r["receipt"]}
        content = edition(r["book_id"], r["unit_id"])
        if first_review:
            note_training(r, content, items=[item])
        r["receipt"] = dict(r["receipt"], **receipt(r, payment, content))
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
