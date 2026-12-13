"""The Animal Station: companion, stories, companion review, tasks and lasting projects."""

from datetime import date, timedelta

from flask import current_app, request

from . import store as s
from .api import endpoint
from .challenge import rewards
from .challenge_progress import today
from .companion_growth import did_formal_practice, snapshot as learning_milestones
from .exchange import wearing
from .learning_activity import animal_attempts, stamp_event
from .station_catalog import (
    PROJECTS,
    SKILLS,
    SOUVENIRS,
    STORIES,
    STORY_ORDER,
    TRIAL,
    TYPE_GATE,
    TYPE_NAMES,
    VERSION,
    catalog,
    evaluate,
    solutions,
)
from .station_review import (
    assess,
    feedback,
    formal_answer,
    is_withdrawn,
    keys,
    known_term,
    learned_units,
    plan_questions,
    source_key,
)

CATALOG = catalog()
STATION = "station_profile"
SESSION = "station_session"
RATED = ("correct", "incorrect")
MAX_ATTEMPTS = 2
MAX_TASK_OPERATIONS = 80


def state():
    return s.get(STATION, "lili")


def save(profile):
    s.put(STATION, "lili", profile)


def profile_required():
    profile = state()
    s.check(profile, "NOT_ELIGIBLE", 403)
    return profile


def eligible():
    if s.get("station_eligible", "textbook") or did_formal_practice():
        return True
    # Older profiles already have authoritative receipts and need not replay a textbook round.
    for r in s.records("animal_round"):
        if (
            r["state"] == "settled"
            and r["source"] != "mastery"
            and any(
                item.get("evidence") and item.get("first") in RATED and not item.get("first_assisted")
                for item in r["items"]
            )
        ):
            return True
    return False


def tomorrow(day):
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def week(day):
    value = date.fromisoformat(day).isocalendar()
    return f"{value.year}-{value.week:02d}"


def plan_start(code):
    return dict(
        code=code,
        stage=0,
        last_date=None,
        exposed=[],
        stage_seen={},
        last_key=None,
        attempts={},
        started_at=s.now(),
        completed_at=None,
        version=VERSION,
    )


def remember_exposure(plan, session, day):
    exposure = set().union(
        *(keys(item) | ({item["scene_key"]} if item.get("scene_key") else set()) for item in session["items"])
    )
    plan["stage_seen"] = {day: sorted(set(plan["stage_seen"].get(day, [])) | exposure)}
    plan["exposed"] = sorted(set(plan["exposed"]) | exposure)


def active_session(profile):
    return s.get(SESSION, profile["active"]) if profile.get("active") else None


def get_session(id):
    session = s.get(SESSION, id)
    s.check(session, "NOT_FOUND", 404)
    return session


def paused(session=None):
    if current_app.config.get("DECI_STATION_PAUSED"):
        return True
    if session:
        if is_withdrawn(session):
            return True
        controls = s.get("station_control", "live", {}, owner="station:catalog")
        return session["kind"] == "task" and session["task"]["id"] in controls.get("paused_tasks", [])
    return False


def shared_day(profile, day, session):
    if day in profile["days"]:
        return False
    record = dict(day=day, kind=session["kind"], session_id=session["id"], at=s.now())
    profile["days"][day] = record
    s.put("station_day", day, record)
    return True


def story_status(profile, *, learned=None, count=True):
    code = profile["story"]
    plan = profile["plans"].get(code)
    if not plan:
        following = next((code for code in STORY_ORDER if code not in profile["plans"]), None)
        return dict(state="choose" if following else "completed", next_plan=following)
    day = today()
    next_day = tomorrow(plan["last_date"]) if plan["last_date"] else day
    if day in profile["days"]:
        next_day = max(next_day, tomorrow(day))
    if next_day > day:
        return dict(state="waiting", next_day=next_day)
    if plan["attempts"].get(day, 0) >= MAX_ATTEMPTS:
        return dict(state="attempts_finished", next_day=tomorrow(day))
    if paused():
        return dict(state="paused")
    if not count:
        return dict(state="ready")
    _, items, _ = plan_questions(plan, learned=learned)
    return dict(state="ready" if items else "no_items", count=len(items))


def enabled_types(profile):
    completed = {code for code, plan in profile["plans"].items() if plan["completed_at"] is not None}
    return [kind for kind, code in TYPE_GATE.items() if code in completed]


def project_preview(profile):
    selected = profile["project"]
    if not selected:
        return None
    data = profile["projects"].get(selected, dict(slots=[], finished_at=None))
    if data["finished_at"]:
        return None
    kind = PROJECTS[selected]["types"][len(data["slots"])]
    return dict(code=selected, slot=len(data["slots"]), type=kind)


def known_tasks(profile, *, learned=None):
    """Filter authored meanings through the current learner and avoid cosmetic rerolls."""
    book, units = learned if learned is not None else learned_units()
    allowed = enabled_types(profile)
    equipped = set(profile["skills"])
    day = today()
    exposed = set(profile["task_seen"].get(week(day), []))
    recent = set(profile["recent_tasks"])
    disabled = set(s.get("station_control", "live", {}, owner="station:catalog").get("paused_tasks", []))
    matches = {}
    for unit, history, words, _ in units:
        for w in words:
            term = w["headword"].casefold()
            if not known_term(w, term):
                continue
            evidence = [history[w["id"]].get(key, {}) for key in ("M", "U")]
            qualified = [item for item in evidence if item.get("last_at")]
            if not qualified:
                continue
            priority = min(
                0 if item.get("due") and item["due"] <= day else 1 if item["level"] == "R0" else 2 for item in qualified
            )
            match = (priority, unit["unit_id"], w["id"])
            if term not in matches or match < matches[term]:
                matches[term] = match
    results, reasons = [], set()
    for task in CATALOG.values():
        if task["type"] not in allowed:
            continue
        if task["id"] in disabled:
            reasons.add("paused")
        elif task["term"] not in matches:
            reasons.add("meaning_not_learned")
        elif task["signature"] in (exposed | recent):
            reasons.add("signature_seen")
        elif not any(
            evaluate(task, a, equipped, [c["id"] for c in task["world"].get("clues", [])])[0] == "correct"
            for a in solutions(task)
        ):
            reasons.add("skill_missing")
        else:
            rank, uid, wid = matches[task["term"]]
            results.append(dict(task=task, rank=rank, book_id=book, unit_id=uid, word_id=wid))
    results.sort(key=lambda item: (item["rank"], s.digest([week(day), profile["id"], item["task"]["signature"]])))
    return results, reasons


def recommendations(profile, *, learned=None, sticky=None):
    results, reasons = known_tasks(profile, learned=learned)
    project = project_preview(profile)
    if project:
        project_data = profile["projects"].get(project["code"], {})
        if any(slot["day"] == today() for slot in project_data.get("slots", [])):
            project = None
    upcoming = [dict(entry, project=None) for entry in results]
    selected = []
    sticky = profile.get("board", []) if sticky is None else sticky
    if project:
        relevant = [entry for entry in upcoming if entry["task"]["type"] == project["type"]]
        priority = next((entry for entry in relevant if entry["task"]["id"] == profile.get("project_card")), None)
        if priority is None:
            priority = next((entry for entry in relevant if entry["task"]["id"] not in sticky), None)
        if priority is None and relevant:
            priority = relevant[0]
        if priority:
            priority["project"] = dict(project)
            selected.append(priority)
    by_id = {x["task"]["id"]: x for x in upcoming}
    for entry in (by_id[k] for k in sticky if k in by_id):
        if entry not in selected and len(selected) < 3:
            selected.append(entry)
    for diversify in (True, False):
        for entry in upcoming:
            if len(selected) == 3:
                break
            if entry in selected:
                continue
            if diversify and any(x["task"]["type"] == entry["task"]["type"] for x in selected):
                continue
            selected.append(entry)
    return selected, reasons


def public_card(entry):
    task = entry["task"]
    return dict(
        id=task["id"],
        type=task["type"],
        title=task["title"],
        kind=TYPE_NAMES[task["type"]],
        instruction=task["instruction"],
        project=entry["project"],
        minutes="2–4",
    )


def remember_board(profile, entries):
    profile["board"] = [entry["task"]["id"] for entry in entries]
    profile["project_card"] = next((entry["task"]["id"] for entry in entries if entry["project"]), None)


def view(profile=None, *, estimate=True):
    if profile is None:
        return dict(adopted=False, eligible=eligible(), name="小得", preview=STORIES["C01"])
    active = active_session(profile)
    learned = learned_units()
    code = profile["story"]
    status = story_status(profile, learned=learned, count=estimate and active is None)
    if active and active["kind"] == "story":
        status.update(state="paused" if paused(active) else "continue", count=len(active["items"]))
    cards, reasons = (
        recommendations(profile, learned=learned) if enabled_types(profile) and not paused() else ([], set())
    )
    equipped = wearing("treehouse")
    return dict(
        adopted=True,
        eligible=True,
        id=profile["id"],
        name="小得",
        decoration=equipped and {key: equipped[key] for key in ("id", "title", "icon")},
        content_version=VERSION,
        learned_book=learned[0],
        days=len(profile["days"]),
        day=today(),
        day_counted=today() in profile["days"],
        story=code,
        stage=profile["plans"][code]["stage"] if code else None,
        story_status=status,
        plans=[
            dict(
                code=code,
                title=story["title"],
                steps=story["steps"],
                artifact=story["artifact"],
                stage=profile["plans"].get(code, {}).get("stage", 0),
                status="active"
                if profile["story"] == code
                else "completed"
                if code in profile["plans"]
                else "available"
                if code == status.get("next_plan")
                else "locked",
            )
            for code, story in STORIES.items()
        ],
        awards=list(profile["awards"].values()),
        skills=profile["skills"],
        latest_action=profile["latest_action"],
        try_seen=profile["try_seen"],
        trial=TRIAL,
        board=[public_card(entry) for entry in cards],
        types=enabled_types(profile),
        no_match=sorted(reasons) if not cards else [],
        replacement_left=profile.get("replaced_on") != today(),
        active_session=active["id"] if active else None,
        active_kind=active["kind"] if active else None,
        projects=[
            dict(
                code=key,
                title=value["title"],
                stages=value["stages"],
                facility=value["facility"],
                selected=key == profile["project"],
                **profile["projects"].get(key, dict(slots=[], finished_at=None)),
            )
            for key, value in PROJECTS.items()
        ],
        projects_unlocked="C03" in profile["awards"],
        keepsakes=profile["keepsakes"],
        keepsake_options={kind: SOUVENIRS[kind] for kind, value in profile["keepsakes"].items() if value is None},
    )


@endpoint("GET", "/station")
def station_home():
    return {**view(state()),'learning_milestones':learning_milestones()}


@endpoint("POST", "/station/adopt")
def station_adopt(body):
    profile = state()
    if profile:
        return view(profile)
    s.check(eligible(), "NOT_ELIGIBLE", 403)
    profile = dict(
        id=s.uid(),
        adopted_at=s.now(),
        role_code="LILI",
        story="C01",
        plans={"C01": plan_start("C01")},
        active=None,
        days={},
        awards={},
        skills={},
        latest_action=None,
        try_seen=False,
        project=None,
        projects={},
        keepsakes={},
        task_seen={},
        recent_tasks=[],
        board=[],
    )
    save(profile)
    return view(profile)


@endpoint("POST", "/station/trial")
def station_trial(body):
    profile = profile_required()
    action = body["action"]
    s.check(set(body) == ({"action", "choice_id"} if action == "choose" else {"action"}))
    event = "TRY_START" if action == "start" else "TRY_ACTION"
    result = dict(action=action, passed=False)
    if action == "choose":
        s.check(body["choice_id"] in ("roof", "open"))
        result.update(
            passed=body["choice_id"] == "roof",
            moment="临时提灯放到了低台" if body["choice_id"] == "roof" else "露天路不在屋檐下，可以再选",
        )
        if result["passed"]:
            profile["try_seen"] = True
            save(profile)
            s.log_event("TRY_FINISH", passed=True)
    elif action == "skip":
        profile["try_seen"] = True
        save(profile)
    s.log_event(event, action=action, passed=result["passed"])
    return result


@endpoint("POST", "/station/plans")
def station_plan(body):
    profile = profile_required()
    s.check(not active_session(profile), "STATION_ACTIVE", 409, session_id=profile["active"])
    code = body["code"]
    if profile["story"] == code:
        return view(profile)
    s.check(
        not profile["story"] and code == next((c for c in STORY_ORDER if c not in profile["plans"]), None),
        "SESSION_STALE",
        409,
    )
    profile.update(story=code)
    profile["plans"][code] = plan_start(code)
    save(profile)
    return view(profile)


@endpoint("POST", "/station/board")
def station_board(body):
    profile = profile_required()
    s.check(not paused(), "CONTENT_PAUSED", 409)
    offered, reasons = recommendations(profile)
    if "replace_id" in body:
        s.check(profile.get("replaced_on") != today(), "DAY_ALREADY_COUNTED", 409)
        chosen = next((i for i in offered if i["task"]["id"] == body["replace_id"]), None)
        s.check(chosen, "SESSION_STALE", 409)
        before = set(x["task"]["id"] for x in offered)
        seen = profile["task_seen"].setdefault(week(today()), [])
        seen.append(chosen["task"]["signature"])
        profile["project_card"] = next((x["task"]["id"] for x in offered if x["project"] and x is not chosen), None)
        preserved = [x["task"]["id"] for x in offered if x is not chosen]
        after, _ = recommendations(profile, sticky=preserved)
        s.check(any(x["task"]["id"] not in before for x in after), "NO_ELIGIBLE_ITEM", 409)
        profile["replaced_on"] = today()
        offered = after
    remember_board(profile, offered)
    if not offered:
        s.log_event("TASK_NO_MATCH", reasons=sorted(reasons))
    save(profile)
    return view(profile)


@endpoint("POST", "/station/projects")
def station_project(body):
    profile = profile_required()
    s.check("C03" in profile["awards"], "NOT_ELIGIBLE", 403)
    code = body["code"]
    selected = code if code != "none" else None
    if selected == profile["project"]:
        return view(profile)
    before, _ = recommendations(profile)
    regular = [entry["task"]["id"] for entry in before if entry["project"] is None]
    profile["board"] = regular[:2] if selected else regular
    profile["project_card"] = None
    profile["project"] = selected
    if code != "none":
        profile["projects"].setdefault(code, dict(slots=[], finished_at=None))
    offered, _ = recommendations(profile)
    remember_board(profile, offered)
    s.log_event("PROJECT_CHOOSE", project=profile["project"])
    save(profile)
    return view(profile)


@endpoint("POST", "/station/keepsakes")
def station_keepsake(body):
    profile = profile_required()
    kind, value = body["type"], body["item"]
    s.check(kind in profile["keepsakes"] and value in SOUVENIRS[kind], "NOT_ELIGIBLE", 403)
    if profile["keepsakes"][kind] is None:
        profile["keepsakes"][kind] = value
        save(profile)
    return view(profile)


def story_view(session):
    stage, code = session["stage"], session["code"]
    questions = []
    current = next((item for item in session["items"] if not item["done"]), None)
    for item in session["items"]:
        question = dict(
            id=item["id"],
            mode=item["mode"],
            key=item["id"] == session["key"],
            done=item["done"],
            official=item["official"],
            tried=item.get("first") is not None,
            last=item.get("last"),
        )
        if current is item:
            question.update(
                face=item["face"],
                format="choice"
                if "choice_solution" in item
                else {
                    "R02": "text",
                    "R05": "fields",
                    "R06": "fields",
                    "R07": "choice",
                    "R08": "fields",
                    "W01": "text",
                    "W03": "text",
                    "W04": "slots",
                }[item["form"]["game"]],
            )
            if question['format']=='text' and item['form']['game'] in ('W01','W03'):
                lengths={len(value.strip()) for value in item['form']['answer']['accepted']}
                if len(lengths)==1:
                    question['answer_length']=lengths.pop()
        questions.append(question)
    ordinary = session["kind"] == "review"
    return dict(
        code=code,
        stage=stage,
        title="同伴复习" if ordinary else STORIES[code]["title"],
        step="已学词回练" if ordinary else STORIES[code]["steps"][stage],
        questions=questions,
        question_id=current["id"] if current else None,
        total=len(questions),
        attempt=session["attempt"],
        display_mode="scene" if any(i["mode"] == "scene" for i in questions) else "companion_review",
    )


def task_view(session, profile):
    task = session["task"]
    world = task["world"]
    facility = task["facility"]
    facility = facility if facility and profile["projects"].get(facility, {}).get("finished_at") is not None else None
    mode = session.get("facility_state") or ({"platform": "ground", "shelter": "carried"}.get(facility))
    if "clues" in world:
        world = dict(
            world,
            clues=[
                dict(
                    id=c["id"],
                    label=c["label"],
                    skill=c["skill"],
                    detail=c["trait"] if c["id"] in session["inspected"] else None,
                    observation=f"从高处回看这个记号：{c['trait']}"
                    if mode == "upper" and c["id"] in session["inspected"]
                    else None,
                )
                for c in world["clues"]
            ],
        )
    elif "edges" in world:
        world = dict(world, edges=[{k: v for k, v in edge.items() if k != "tags"} for edge in world["edges"]])
    elif "slots" in world:
        world = dict(world, slots=[dict(id=slot["id"], label=slot["label"]) for slot in world["slots"]])
    return dict(
        task_id=task["id"],
        type=task["type"],
        title=task["title"],
        instruction=task["instruction"],
        world=world,
        skills=session["skills"],
        used_help=session["assisted"],
        facility=facility,
        facility_state=mode,
        project=session["project"],
        draft=session.get("draft", {}),
        last=session.get("last"),
    )


def session_view(session, profile=None):
    profile = profile or profile_required()
    status = "paused" if session["state"] == "active" and paused(session) else session["state"]
    data = dict(
        id=session["id"],
        kind=session["kind"],
        state=status,
        version=session["version"],
        snapshot=session.get("receipt"),
    )
    content = task_view(session, profile) if session["kind"] == "task" else story_view(session)
    return data | content


@endpoint("GET", "/station/sessions/{id}")
def station_session(id):
    return session_view(get_session(id))


@endpoint("POST", "/station/sessions")
def station_open(body):
    profile = profile_required()
    kind = body.get("kind", "story")
    s.check(set(body) == ({"kind", "task_id"} if kind == "task" else ({"kind"} if "kind" in body else set())))
    old = active_session(profile)
    if old:
        if old["kind"] == kind and (kind != "task" or old["task"]["id"] == body["task_id"]):
            return session_view(old, profile)
        raise s.Failure("STATION_ACTIVE", 409, session_id=old["id"])
    s.check(not paused(), "CONTENT_PAUSED", 409)
    day = today()
    session = dict(id=s.uid(), kind=kind, state="active", version=VERSION, opened_at=s.now(), day=day, operations=0)
    if kind == "review":
        plan = plan_start("C01")
        book, items, key = plan_questions(plan, ordinary=True)
        s.check(items, "NO_ELIGIBLE_ITEM", 409)
        for item in items:
            item.update(done=False, correct=False, official="practice")
        session.update(code="C01", stage=0, items=items, key=key, attempt=1, book_id=book, formal=None)
    elif kind == "story":
        status = story_status(profile, count=False)
        if status["state"] == "waiting":
            raise s.Failure("DAY_ALREADY_COUNTED", 409, next_day=status["next_day"])
        s.check(status["state"] != "attempts_finished", "STATION_ATTEMPTS", 409, next_day=tomorrow(day))
        s.check(status["state"] == "ready", "SESSION_STALE", 409)
        plan = profile["plans"][profile["story"]]
        book, items, key = plan_questions(plan)
        s.check(items, "NO_ELIGIBLE_ITEM", 409)
        for item in items:
            item.update(done=False, correct=False, official="candidate" if item["guaranteed_formal"] else "practice")
        session.update(
            code=plan["code"],
            stage=plan["stage"],
            version=plan["version"],
            items=items,
            key=key,
            book_id=book,
            attempt=plan["attempts"].get(day, 0) + 1,
            formal=None,
        )
        remember_exposure(plan, session, day)
    else:
        entries, reasons = recommendations(profile)
        selected = next((i for i in entries if i["task"]["id"] == body["task_id"]), None)
        s.check(selected, "NO_ELIGIBLE_ITEM", 409, reasons=sorted(reasons))
        task = selected["task"]
        session.update(
            task=task,
            word_id=selected["word_id"],
            book_id=selected["book_id"],
            project=selected["project"],
            skills=[k for k in task["skills"] if k in profile["skills"]],
            inspected=[],
            assisted=False,
            attempts=0,
            first_pass=None,
        )
        profile["task_seen"].setdefault(week(day), []).append(task["signature"])
        profile["task_seen"] = {
            key: ids
            for key, ids in profile["task_seen"].items()
            if key >= week((date.fromisoformat(day) - timedelta(days=21)).isoformat())
        }
        remember_board(profile, [i for i in entries if i is not selected])
    profile["active"] = session["id"]
    s.put(SESSION, session["id"], session)
    save(profile)
    return session_view(session, profile)


def close_session(profile, session, receipt):
    session.update(state="settled", receipt=receipt)
    if profile["active"] == session["id"]:
        profile["active"] = None
    s.put("station_record", session["id"], receipt)
    s.put(SESSION, session["id"], session)
    save(profile)


def story_finish(profile, session):
    code, stage, day = session["code"], session["stage"], today()
    plan = profile["plans"][code]
    s.check(profile["story"] == code and plan["stage"] == stage, "SESSION_STALE", 409)
    key = next(i for i in session["items"] if i["id"] == session["key"])
    credited = sum(i["correct"] if stage < 2 else i.get("first") == "correct" for i in session["items"])
    needed = (2 * len(session["items"]) + 2) // 3
    key_ok = key["correct"] if stage < 2 else key.get("first") == "correct"
    passed = credited >= needed and key_ok and day not in profile["days"]
    distinct = shared_day(profile, day, session) if passed else False
    plan["attempts"][day] = plan["attempts"].get(day, 0) + 1
    remember_exposure(plan, session, day)
    artifact = None
    action = None
    if distinct:
        plan.update(stage=stage + 1, last_date=day, stage_seen={}, last_key=source_key(key["unit_id"], key["word_id"]))
        action = STORIES[code]["steps"][stage]
        profile["latest_action"] = dict(label=action, day=day, code=code, stage=stage + 1)
        if stage == 2:
            plan["completed_at"] = s.now()
            profile["story"] = None
            story = STORIES[code]
            award = dict(artifact=story["artifact"], skill=story["skill"], card=story["title"], day=day)
            profile["awards"][code] = award
            s.put("station_award", code, award)
            profile["skills"][story["skill"]] = dict(label=SKILLS[story["skill"]], level="learned", uses=[])
            artifact = award
    textbook = rewards(session["formal"]) if session["formal"] else None
    if textbook:
        formal = session["formal"]
        learner = s.profile()
        _check_in = stamp_event(learner, "review", formal["id"], s.now(), **animal_attempts(formal))
        if _check_in:
            s.save_profile(learner)
            textbook["check_in"] = _check_in
    receipt = dict(
        id=session["id"],
        kind="story",
        code=code,
        stage=stage + 1,
        day=day,
        passed=passed,
        correct=credited,
        needed=needed,
        total=len(session["items"]),
        key_correct=key_ok,
        growth_day=distinct,
        days=len(profile["days"]),
        action=action,
        artifact=artifact,
        textbook=textbook,
        next_day=tomorrow(day) if distinct else None,
        retry=not passed and day not in profile["days"] and plan["attempts"][day] < MAX_ATTEMPTS,
        reason=None
        if passed
        else "daily_limit"
        if day in profile["days"]
        else "key_incorrect"
        if not key_ok
        else "not_enough_correct",
    )
    close_session(profile, session, receipt)
    return receipt


def task_finish(profile, session, used):
    task = session["task"]
    day = today()
    independent = not session["assisted"]
    increase = shared_day(profile, day, session) if independent else False
    if increase:
        for name in used:
            skill = profile["skills"][name]
            if any(r["session_id"] == session["id"] for r in skill["uses"]):
                continue
            skill["uses"].append(dict(day=day, type=task["type"], session_id=session["id"]))
            pairs = skill["uses"]
            if any(a["day"] != b["day"] and a["type"] != b["type"] for a in pairs for b in pairs):
                skill["level"] = "independent"
            else:
                skill["level"] = "helping"
    profile["recent_tasks"] = [task["signature"], *filter(lambda id: id != task["signature"], profile["recent_tasks"])][
        :5
    ]
    if independent:
        profile["keepsakes"].setdefault(task["type"], None)
    project = session["project"]
    milestone = None
    if independent and project:
        code, slot = project["code"], project["slot"]
        p = profile["projects"][code]
        if len(p["slots"]) == slot and all(x["day"] != day and x["session_id"] != session["id"] for x in p["slots"]):
            milestone = dict(project=code, step=PROJECTS[code]["stages"][slot], day=day, session_id=session["id"])
            p["slots"].append(milestone)
            if len(p["slots"]) == len(PROJECTS[code]["stages"]):
                p["finished_at"] = s.now()
                milestone["artifact"] = PROJECTS[code]["title"]
            s.log_event("PROJECT_MILESTONE", project=code, slot=slot)
    profile["latest_action"] = dict(label=task["title"], day=day, task_id=task["id"])
    receipt = dict(
        id=session["id"],
        kind="task",
        type=task["type"],
        task_id=task["id"],
        version=task["version"],
        title=task["title"],
        day=day,
        passed=True,
        first_pass=session["first_pass"],
        independent=independent,
        growth_day=increase,
        days=len(profile["days"]),
        used_skills=used,
        project=milestone,
        action=session["draft"],
    )
    close_session(profile, session, receipt)
    return receipt


def process_story(profile, session, body):
    action = body["action"]
    s.check(action in ("answer", "reveal"))
    item = next((i for i in session["items"] if not i["done"]), None)
    s.check(item and item["id"] == body.get("question_id"), "SESSION_STALE", 409)
    stage = session["stage"]
    if action == "reveal":
        s.check("answer" not in body)
        item.update(
            done=True,
            correct=False,
            last="revealed",
            revealed=True,
            official="practice" if not item.get("first") else item["official"],
        )
        result = "revealed"
    else:
        s.check("answer" in body)
        result = assess(item, body["answer"])
        first = "first" not in item
        if first:
            item["first"] = result
            formal = formal_answer(session, item, result, s.now())
            if formal:
                session["formal"] = formal
                item["official"] = "recorded"
            else:
                item["official"] = "practice"
        item["last"] = result
        item["correct"] = result == "correct"
        item["done"] = item["correct"] or stage == 2 or not first
    reply = dict(code=result, official=item["official"])
    if item["done"]:
        reply["explanation"] = feedback(item)
    if all(i["done"] for i in session["items"]):
        if session["kind"] == "review":
            correct = sum(i["correct"] for i in session["items"])
            close_session(
                profile,
                session,
                dict(
                    id=session["id"],
                    kind="review",
                    day=today(),
                    title="同伴复习",
                    correct=correct,
                    total=len(session["items"]),
                    passed=True,
                    growth_day=False,
                    days=len(profile["days"]),
                ),
            )
        else:
            story_finish(profile, session)
    return reply


def process_task(profile, session, body):
    task = session["task"]
    action = body["action"]
    if action == "inspect":
        s.check(task["type"] == "investigate")
        clue = next((c for c in task["world"]["clues"] if c["id"] == body.get("choice_id")), None)
        s.check(clue and (not clue["skill"] or clue["skill"] in session["skills"]))
        session["inspected"] = sorted(set(session["inspected"]) | {clue["id"]})
        return dict(code="inspected")
    if action == "facility":
        value = body.get("choice_id")
        code = task["facility"]
        s.check(code and profile["projects"].get(code, {}).get("finished_at") is not None, "NOT_ELIGIBLE", 403)
        s.check(value in (("ground", "upper") if code == "platform" else ("parked", "carried")))
        session["facility_state"] = value
        s.log_event("FACILITY_ACTION", project=code, session_id=session["id"])
        return dict(code="facility_changed")
    if action == "reveal":
        session["assisted"] = True
        allowed = next(
            (
                a
                for a in solutions(task)
                if evaluate(task, a, session["skills"], [c["id"] for c in task["world"].get("clues", [])])[0]
                == "correct"
            ),
            None,
        )
        return dict(code="revealed", example=allowed)
    s.check(action in ("answer", "draft") and "answer" in body)
    selection = body["answer"]
    allowed_keys = {"route": {"ids", "skill"}, "build": {"fields"}, "investigate": {"ids", "choice_id"}}[task["type"]]
    s.check(set(selection) <= allowed_keys)
    if task["type"] == "route" and session.get("facility_state") == "parked" and action == "answer":
        return dict(code="basket_parked")
    session["draft"] = selection
    if action == "draft":
        return dict(code="saved")
    verdict, used = evaluate(task, selection, session["skills"], session["inspected"])
    if verdict != "incomplete":
        session["attempts"] += 1
        if session["first_pass"] is None:
            session["first_pass"] = verdict == "correct"
    session["last"] = verdict
    if verdict == "correct":
        task_finish(profile, session, used)
    return dict(code=verdict)


@endpoint("POST", "/station/sessions/{id}/actions")
def station_action(body, id):
    profile = profile_required()
    session = get_session(id)
    key = [id, body["submission_id"]]
    prior = s.get("station_submission", key)
    fingerprint = s.digest(body)
    if prior:
        s.check(prior["hash"] == fingerprint, "KEY_REUSED", 409)
        return dict(session=session_view(session, profile), feedback=prior["feedback"])
    s.check(session["state"] == "active" and profile["active"] == id, "SESSION_STALE", 409)
    s.check(not paused(session), "CONTENT_PAUSED", 409)
    s.check(session["operations"] < MAX_TASK_OPERATIONS, "SESSION_STALE", 409)
    action = body["action"]
    for name in ("question_id", "choice_id", "answer"):
        required = (
            (name == "question_id" and session["kind"] != "task")
            or (name == "choice_id" and action in ("inspect", "facility"))
            or (name == "answer" and action in ("answer", "draft"))
        )
        s.check((name in body) == required)
    handler = process_task if session["kind"] == "task" else process_story
    reply = handler(profile, session, body)
    session["operations"] += 1
    s.put(SESSION, id, session)
    s.put("station_submission", key, dict(hash=fingerprint, feedback=reply))
    s.log_event(
        "STATION_ACTION",
        session_id=id,
        kind=session["kind"],
        action=action,
        result=reply["code"],
        question_id=body.get("question_id"),
    )
    return dict(session=session_view(session, profile), feedback=reply)


@endpoint("POST", "/station/sessions/{id}/settle")
def station_settle(body, id):
    session = get_session(id)
    s.check(session["state"] == "settled", "WRONG_STATE", 409)
    return session["receipt"]


@endpoint("POST", "/station/sessions/{id}/abandon")
def station_abandon(body, id):
    profile = profile_required()
    session = get_session(id)
    if session["state"] == "abandoned":
        return session_view(session, profile)
    s.check(session["state"] == "active" and profile["active"] == id, "SESSION_STALE", 409)
    if session["kind"] == "story":
        day = today()
        plan = profile["plans"][session["code"]]
        plan["attempts"][day] = plan["attempts"].get(day, 0) + 1
        remember_exposure(plan, session, day)
        if session["formal"]:
            # Granted first-answer evidence remains; normal training also does not pay an unfinished round.
            session["formal"] = None
    session["state"] = "abandoned"
    profile["active"] = None
    s.put(SESSION, id, session)
    save(profile)
    return session_view(session, profile)


@endpoint("GET", "/station/history")
def station_history():
    profile = profile_required()
    data = sorted(s.records("station_record"), key=lambda r: (r["day"], r["id"]), reverse=True)
    cursor = request.args.get("cursor")
    if cursor:
        position = next((i + 1 for i, r in enumerate(data) if r["id"] == cursor), None)
        s.check(position is not None, "INVALID_CURSOR")
        data = data[position:]
    return dict(
        days=len(profile["days"]),
        awards=list(profile["awards"].values()),
        items=data[:30],
        next_cursor=data[29]["id"] if len(data) > 30 else None,
    )
