"""Source flash review for the station, with a narrow bridge to textbook evidence."""

from . import store as s
from .catalog import catalog_book
from .challenge_bank import GAMES, grade, independent_form, normalize
from .challenge_progress import authorize_unit, edition, map_rows, progress, record_evidence, required_by_word, today
from .challenge_textbooks import gloss_parts
from .learned_textbook import learned_words, learning_records, recent_book
from .station_catalog import MAPPINGS, SCENES, VERSION

SUPPORTED = {"R01", "R02", "R05", "R06", "R07", "R08", "W01", "W03", "W04"}


def textbook_book():
    user = s.profile()
    selected = user["books"].get(user["stage"] or "primary")
    if selected:
        return selected
    return recent_book(learning_records()) or s.get("animal_pointer", "last", {}).get("book_id")


def learned_units():
    book = textbook_book()
    if not book or not catalog_book(book):
        return None, []
    units = []
    records = learning_records(book)
    for node in map_rows(book, optional=True):
        tracks = records.get((book, node["unit_id"]))
        if not node["published"] or not tracks:
            continue
        content = edition(book, node["unit_id"])
        if not content:
            continue
        history, learned = learned_words(content, tracks)
        if learned:
            units.append((content, history, learned, tracks.get(False, {}) if node["unlocked"] else {}))
    return book, units


def known_term(word, term):
    if normalize(word["headword"]) != term or term not in MAPPINGS:
        return False
    return bool(set(gloss_parts(word["gloss_zh"])) & {normalize(x, chinese=True) for x in MAPPINGS[term]})


def source_key(unit, word):
    return f"{unit}:{word}"


def keys(item):
    form = item["form"]
    key = source_key(item["unit_id"], item["word_id"])
    return {key + ":" + form["id"], key + ":" + form["game"] + ":" + form["variant_key"]}


def formal_due(state, form, required):
    ability = GAMES[form["game"]].ability
    return (
        ability in required
        and independent_form(form)
        and not form.get("mastery_only")
        and state.get("level") in ("P1", "P2")
        and bool(state.get("due"))
        and state["due"] <= today()
        and (
            state["level"] == "P2"
            or (
                bool(state.get("first_date"))
                and state["first_date"] < today()
                and form["id"] != state.get("first_form")
                and [form["game"], form["variant_key"]] != state.get("first_variant")
            )
        )
    )


def card_choice(form, peers, target, *, textbook_gloss=False):
    if textbook_gloss:
        meanings = gloss_parts(target["gloss_zh"])
        if not meanings:
            return None, None
        correct = meanings[0]
    else:
        pairs = {c["id"]: c["label"] for c in form["face"]["cards"]}
        correct = pairs[form["answer"]["pair"][1]]
    options = [correct]
    aliases = set(gloss_parts(target["gloss_zh"])) | {normalize(correct, chinese=True)}
    for word in peers:
        if normalize(word["headword"]) == normalize(target["headword"]):
            continue
        meanings = gloss_parts(word["gloss_zh"])
        label = meanings[0] if meanings and not aliases.intersection(meanings) else None
        if label and label not in options:
            options.append(label)
        if len(options) == 3:
            break
    if len(options) < 2:
        return None, None
    choices = sorted(
        (dict(id=s.digest([form["id"], label])[:12], label=label) for label in options), key=lambda x: x["id"]
    )
    answer = next(option["id"] for option in choices if option["label"] == correct)
    return dict(prompt=f"选出「{target['headword']}」的词义。", choices=choices), answer


def practice_item(unit, word, form, *, form_id=None):
    return dict(id=s.digest([unit["book_id"], unit["unit_id"], word["id"], form_id or form["id"]])[:26],
                book_id=unit["book_id"], unit_id=unit["unit_id"], word_id=word["id"], form=form,
                content_version=unit["version"], face=form["face"], mode="review", guaranteed_formal=False)


def supported(form):
    game = form["game"]
    return (
        game in SUPPORTED
        and form.get("available", True)
        and not form.get("mastery_only")
        and (game != "W03" or form["face"].get("cold"))
    )


def plan_questions(plan, *, learned=None, ordinary=False):
    book, units = learned if learned is not None else learned_units()
    stage, code = plan["stage"], plan["code"]
    rejected = set(plan.get("exposed", []) if stage == 2 else plan.get("stage_seen", {}).get(today(), []))
    recent_key = plan.get("last_key")
    scene = SCENES[code, stage]
    found = []
    for order, (unit, history, words, map_history) in enumerate(units):
        uid = unit["unit_id"]
        required = required_by_word(unit)
        for idx, word in enumerate(words):
            wid = word["id"]
            states = history[wid]
            before = len(found)
            repeat = source_key(uid, wid) == recent_key
            for form in word["forms"]:
                if not supported(form):
                    continue
                ability = GAMES[form["game"]].ability
                official = map_history.get(wid, {}).get(ability, {})
                evidence = official if official.get("due") and official["due"] <= today() else states.get(ability, {})
                item = practice_item(unit, word, form)
                if keys(item) & rejected:
                    continue
                if form["game"] == "R01":
                    item["face"], item["choice_solution"] = card_choice(form, unit["words"], word)
                    if item["face"] is None:
                        continue
                formal = not ordinary and form["game"] != "R01" and formal_due(official, form, required[wid])
                item["guaranteed_formal"] = formal
                item["formal_state"] = s.digest(official) if formal else None
                wrong_at = max((v.get("error_at", 0) for v in states.values() if v.get("level") == "R0"), default=0)
                if evidence.get("due") and evidence["due"] <= today():
                    rank = (0, evidence["due"], -wrong_at, order, idx)
                elif wrong_at:
                    rank = (1, "", -wrong_at, order, idx)
                else:
                    rank = (2, "", 0, order, idx)
                # Prefer ready-to-render single-step formats at an equal learning priority.
                priority_format = 0 if formal else 1 if form["game"] in ("R01", "W01") else 2
                found.append((rank, not repeat if stage == 2 else False, priority_format, item, word))
            if len(found) == before:
                for anchor in word["forms"]:
                    if not anchor.get("available", True) or anchor.get("mastery_only"):
                        continue
                    item = practice_item(unit, word, anchor, form_id="textbook-gloss:" + anchor["id"])
                    if keys(item) & rejected:
                        continue
                    face, solution = card_choice(anchor, unit["words"], word, textbook_gloss=True)
                    if face:
                        item.update(face=face, choice_solution=solution, textbook_gloss=word["gloss_zh"])
                        found.append(((2, "", 0, order, idx), not repeat if stage == 2 else False, 3, item, word))
                        break
    found.sort(key=lambda record: (record[0][:3], record[1], record[0][3:5], record[2]))
    selected, used = [], set()
    for _, _, _, item, word in found:
        wid = source_key(item["unit_id"], item["word_id"])
        if wid in used:
            continue
        used.add(wid)
        selected.append((item, word))
        if len(selected) == 3:
            break
    if not selected:
        return book, [], None

    # Only one official item per station round, and never replace its approved face with scenery.
    formal_seen = False
    for item, _ in selected:
        if item["guaranteed_formal"]:
            if formal_seen:
                item["guaranteed_formal"] = False
            formal_seen = True
    key_index = next(
        (
            i
            for i, (item, word) in enumerate(selected)
            if (
                not ordinary
                and not item["guaranteed_formal"]
                and known_term(word, scene[0])
                and source_key(item["unit_id"], item["word_id"]) + f":scene:{code}:{stage}:{VERSION}" not in rejected
            )
        ),
        None,
    )
    if key_index is not None:
        item, _ = selected[key_index]
        correct_id = "a"
        choices = [dict(id=key, label=value) for key, value in zip(("a", "b"), scene[2])]
        if int(item["id"][0], 16) % 2:
            choices.reverse()
        item.update(
            mode="scene",
            face=dict(prompt=scene[1], choices=choices),
            choice_solution=correct_id,
            scene_key=source_key(item["unit_id"], item["word_id"]) + f":scene:{code}:{stage}:{VERSION}",
        )
    else:
        key_index = 0
    return book, [item for item, _ in selected], selected[key_index][0]["id"]


def assess(item, body):
    if "choice_solution" in item:
        selection = body.get("choice_id")
        s.check(set(body) == {"choice_id"} and selection in {c["id"] for c in item["face"]["choices"]})
        return "correct" if selection == item["choice_solution"] else "incorrect"
    rule = GAMES[item["form"]["game"]].rule
    payload = {
        "open_text": "text",
        "spelling": "text",
        "collocation": "text",
        "choice": "choice_id",
        "fields": "fields",
        "slots": "scenes",
    }[rule]
    s.check(set(body) == {payload})
    return grade(item["form"], body)


def feedback(item):
    if item["mode"] == "scene":
        return "正确的位置是：" + next(
            c["label"] for c in item["face"]["choices"] if c["id"] == item["choice_solution"]
        )
    return item.get("textbook_gloss") or item["form"]["feedback"]


def formal_answer(session, item, verdict, at):
    """Only honor a still-current entitlement, then invoke the original grading ledger."""
    if verdict not in ("correct", "incorrect") or not item["guaranteed_formal"] or item["mode"] != "review":
        return None
    b, u, wid = item["book_id"], item["unit_id"], item["word_id"]
    if textbook_book() != b:
        return None
    try:
        authorize_unit(b, u)
    except s.Failure:
        return None
    unit = edition(b, u)
    if not unit or unit["version"] != item["content_version"]:
        return None
    form = next((f for w in unit["words"] if w["id"] == wid for f in w["forms"] if f == item["form"]), None)
    state = progress(b, u)["history"].get(wid, {}).get(GAMES[item["form"]["game"]].ability, {})
    if not form or item["formal_state"] != s.digest(state) or not formal_due(state, form, required_by_word(unit)[wid]):
        return None
    witness = dict(word_id=wid, form=form, first=verdict, submitted_at=at, first_assisted=False)
    ledger = dict(source="review", id=session["id"] + "-textbook", book_id=b, unit_id=u, items=[witness])
    record_evidence(ledger, witness, verdict)
    return ledger if witness.get("evidence") else None


def is_withdrawn(session):
    if session["kind"] == "task":
        return False
    for item in session["items"]:
        disabled = s.get("game_disabled", [item["book_id"], item["unit_id"]], [], owner="challenge:catalog")
        if item["form"]["id"] in disabled:
            return True
    return False
